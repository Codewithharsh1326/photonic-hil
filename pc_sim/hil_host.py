import argparse
import json
import time
import urllib.request
import numpy as np
import torch
import matplotlib.pyplot as plt
from mzi_mesh import HybridPhotonicNet

try:
    import serial
except ImportError:
    serial = None


def push_to_gui(acc, step_k, drift_vec, bias_vec, rtt_ms=2.0, adc_v=1.0, probs=None):
    payload = json.dumps({
        "accuracy": float(acc),
        "rttMs": float(rtt_ms),
        "seqId": int(step_k),
        "crcErrors": 0,
        "adcVolts": float(adc_v),
        "rmsResidual": float(((drift_vec + bias_vec) ** 2).mean().sqrt().item()),
        "thermalDrift": drift_vec.detach().cpu().tolist(),
        "spsaBias": bias_vec.detach().cpu().tolist(),
        "classProbs": probs if probs is not None else [0.94, 0.02, 0.02, 0.02],
    }).encode("utf-8")
    try:
        req = urllib.request.Request(
            "http://localhost:3000/api/telemetry",
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(req, timeout=0.15)
    except Exception:
        pass  # Keep HIL loop running even if GUI isn't open


def crc8(data: bytes) -> int:
    c = 0
    for b in data:
        c ^= b
        for _ in range(8):
            c = ((c << 1) ^ 0x07) & 0xFF if (c & 0x80) else (c << 1) & 0xFF
    return c


def send_phase_packet(shrike_ser, phase_bytes: bytes):
    """Send framed 6-bit phase packet [0xAA, 0x55, LEN, PAYLOAD..., CRC8] to Shrike Lite."""
    hdr = bytes([0xAA, 0x55, len(phase_bytes)])
    pkt = hdr + phase_bytes + bytes([crc8(phase_bytes)])
    try:
        shrike_ser.write(pkt)
        return shrike_ser.read(len(phase_bytes))
    except Exception:
        return b""


def read_esp32_adc_volts(esp_ser, default_v=1.0) -> float:
    """Poll Arduino Nano ESP32-S3 for live BPW34 + LM358 TIA voltage (in Volts)."""
    if esp_ser is None:
        return default_v
    try:
        esp_ser.reset_input_buffer()
        esp_ser.write(b"R\n")
        line = esp_ser.readline().decode("utf-8", errors="ignore").strip()
        if line:
            return int(line) / 1000.0
    except Exception:
        pass
    return default_v


def query_esp32_readout(esp_ser, mzi_vec_float) -> int | None:
    """Send one 8-mode MZI vector to ESP32-S3 for on-chip INT8 classification."""
    if esp_ser is None:
        return None
    try:
        q = np.clip(np.round(mzi_vec_float * 32.0), -127, 127).astype(int)
        cmd = "I," + ",".join(str(v) for v in q) + "\n"
        esp_ser.write(cmd.encode("utf-8"))
        line = esp_ser.readline().decode("utf-8", errors="ignore").strip()
        return int(line) if line else None
    except Exception:
        return None


def forward_with_optical_channel(model, X_val, opt_gain=1.0, use_opt_feedback=False):
    """Run MZI mesh; optionally inject live physical optical link gain on mode 0."""
    h = model.mzi(X_val, quantize=True)
    if use_opt_feedback:
        h = h.clone()
        h[:, 0] = h[:, 0] * opt_gain
    return model.readout(h), h


def run_spsa_calibration_loop(
    model,
    X_val,
    y_val,
    steps=80,
    shrike_ser=None,
    esp_ser=None,
    use_opt_feedback=False,
    target_v=1.0,
):
    """Runs dual-USB closed-loop SPSA thermal drift recovery."""
    device = next(model.parameters()).device
    num_mzis = model.mzi.num_mzis
    bias = torch.zeros(num_mzis, device=device)
    loss_fn = torch.nn.CrossEntropyLoss()
    acc_history = []
    adc_history = []
    last_adc_v = target_v

    for k in range(1, steps + 1):
        t0 = time.perf_counter()

        # Floored SPSA schedule so perturbations always cross 6-bit phase bins
        ak = max(0.35 / (k ** 0.35), 0.05)
        ck = max(0.20 / (k ** 0.101), 0.12)
        delta = torch.randint(0, 2, (num_mzis,), device=device).float() * 2.0 - 1.0

        # Physical optical link gain from the live BPW34 photodiode reading
        opt_gain = float(np.clip(last_adc_v / max(target_v, 0.1), 0.1, 2.0))

        # + perturbation
        model.mzi.apply_calibration_bias(bias + ck * delta)
        with torch.no_grad():
            logits_p, _ = forward_with_optical_channel(model, X_val, opt_gain, use_opt_feedback)
            loss_plus = loss_fn(logits_p, y_val).item()

        # - perturbation
        model.mzi.apply_calibration_bias(bias - ck * delta)
        with torch.no_grad():
            logits_m, _ = forward_with_optical_channel(model, X_val, opt_gain, use_opt_feedback)
            loss_minus = loss_fn(logits_m, y_val).item()

        # SPSA gradient estimate (2 evaluations per step)
        ghat = (loss_plus - loss_minus) / (2.0 * ck * delta)
        bias = bias - ak * ghat
        model.mzi.apply_calibration_bias(bias)

        # 1. Push quantized 6-bit phases to Shrike Lite (updates ForgeFPGA LUT & laser_pwm)
        if shrike_ser is not None:
            q6 = np.clip(((bias.cpu().numpy() + np.pi) / (2 * np.pi) * 63).astype(np.uint8), 0, 63)
            send_phase_packet(shrike_ser, q6.tobytes())
            time.sleep(0.015)  # Allow LM358 TIA + RC filter to settle

        # 2. Read live BPW34 optical voltage back from ESP32-S3
        adc_v = read_esp32_adc_volts(esp_ser, default_v=last_adc_v)
        last_adc_v = adc_v
        adc_history.append(adc_v)

        # Pick a sample to inspect (cycles through all test vectors)
        sample_idx = (k - 1) % len(X_val)

        opt_gain = float(np.clip(adc_v / max(target_v, 0.1), 0.1, 2.0))
        with torch.no_grad():
            logits, h_out = forward_with_optical_channel(model, X_val, opt_gain, use_opt_feedback)
            preds = logits.argmax(dim=1)
            acc = (preds == y_val).float().mean().item() * 100.0
            probs = torch.softmax(logits[sample_idx, :4], dim=0).cpu().tolist()

        true_cls = int(y_val[sample_idx].item())
        pc_cls = int(preds[sample_idx].item())

        # 3. ESP32 on-chip INT8 readout check on the same sample
        esp_cls = query_esp32_readout(esp_ser, h_out[sample_idx].cpu().numpy())

        rtt_ms = (time.perf_counter() - t0) * 1000.0
        acc_history.append(acc)

        if k % 5 == 0 or k == 1:
            if esp_cls is not None:
                match = "OK" if esp_cls == true_cls else "MISS"
                cls_str = (
                    f" | Sample #{sample_idx:02d} -> "
                    f"True: {true_cls} | PC: {pc_cls} | ESP32: {esp_cls} [{match}]"
                )
            else:
                cls_str = f" | Sample #{sample_idx:02d} -> True: {true_cls} | PC: {pc_cls}"

            print(
                f"Step {k:03d} | Acc: {acc:6.2f}% | BPW34: {adc_v:.3f} V "
                f"| RTT: {rtt_ms:5.1f} ms{cls_str}"
            )

        # 4. Push live telemetry to hil_gui dashboard
        push_to_gui(
            acc=acc,
            step_k=k,
            drift_vec=model.mzi.drift_theta,
            bias_vec=bias,
            rtt_ms=rtt_ms,
            adc_v=adc_v,
            probs=probs,
        )

    return acc_history, adc_history


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shrike-port", type=str, default=None, help="Shrike Lite port e.g. /dev/ttyACM0")
    ap.add_argument("--esp-port", type=str, default=None, help="ESP32-S3 port e.g. /dev/ttyACM1")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--drift", type=float, default=0.35, help="Injected thermal drift std (rad)")
    ap.add_argument("--steps", type=int, default=300)
    ap.add_argument("--target-v", type=float, default=1.0, help="Nominal BPW34 voltage in Volts")
    ap.add_argument(
        "--optical-feedback",
        action="store_true",
        help="Couple live BPW34 optical voltage directly into MZI mode 0",
    )
    args = ap.parse_args()

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = HybridPhotonicNet().to(device)
    model.load_state_dict(torch.load("../hardware_exports/trained_model.pt", map_location=device))
    model.eval()

    X_val = torch.tensor(np.load("../hardware_exports/test_inputs.npy"), dtype=torch.float32, device=device)
    with torch.no_grad():
        y_val = model(X_val, quantize=True).argmax(dim=1)

    model.mzi.set_thermal_drift(drift_std=args.drift, seed=7)
    with torch.no_grad():
        drifted_acc = (model(X_val).argmax(dim=1) == y_val).float().mean().item() * 100.0
    print(f"[HIL] Accuracy after {args.drift} rad thermal drift: {drifted_acc:.2f}%")

    shrike_ser, esp_ser = None, None
    if args.shrike_port and serial is not None:
        shrike_ser = serial.Serial(args.shrike_port, args.baud, timeout=0.05, write_timeout=0.05)
        time.sleep(0.5)
        shrike_ser.reset_input_buffer()
        shrike_ser.reset_output_buffer()
        print(f"[HIL] Shrike Lite connected on {args.shrike_port}")

    if args.esp_port and serial is not None:
        esp_ser = serial.Serial(args.esp_port, args.baud, timeout=0.1, write_timeout=0.1)
        time.sleep(1.0)
        esp_ser.reset_input_buffer()
        esp_ser.reset_output_buffer()
        print(f"[HIL] ESP32-S3 connected on {args.esp_port}")

    try:
        hist, _ = run_spsa_calibration_loop(
            model,
            X_val,
            y_val,
            steps=args.steps,
            shrike_ser=shrike_ser,
            esp_ser=esp_ser,
            use_opt_feedback=args.optical_feedback,
            target_v=args.target_v,
        )
    finally:
        if shrike_ser:
            shrike_ser.close()
        if esp_ser:
            esp_ser.close()

    plt.figure(figsize=(7, 4))
    plt.plot(range(1, len(hist) + 1), hist, linewidth=2)
    plt.axhline(drifted_acc, color="r", linestyle="--", label=f"Drifted baseline ({drifted_acc:.1f}%)")
    plt.title("Closed-Loop SPSA Thermal Drift Recovery (Dual-USB HIL)")
    plt.xlabel("SPSA Calibration Step")
    plt.ylabel("Accuracy (%)")
    plt.legend()
    plt.grid(True, alpha=0.3)
    plt.tight_layout()
    plt.savefig("../hardware_exports/hil_recovery.png", dpi=150)
    print("[HIL] Saved ../hardware_exports/hil_recovery.png")


if __name__ == "__main__":
    main()