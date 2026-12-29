import os
import math
import json
import numpy as np
import torch
from mzi_mesh import HybridPhotonicNet


def generate_inv_cos_lut(out_path):
    """Generate 64-entry 8-bit inverse-cosine pre-distortion LUT for ForgeFPGA BRAM.
    Maps linear 6-bit target intensity k in [0..63] to pre-distorted 8-bit drive [0..255]:
        phi = 2 * arccos(sqrt(k / 63)) / pi  -> scaled to 0..255
    """
    entries = []
    for k in range(64):
        y = k / 63.0
        phi_norm = (2.0 / math.pi) * math.acos(math.sqrt(y))
        val = int(round(phi_norm * 255.0))
        val = max(0, min(255, val))
        entries.append(val)

    with open(out_path, "w") as f:
        for v in entries:
            f.write(f"{v:02X}\n")
    print(f"[Export] Wrote 64x8-bit LUT -> {out_path}")
    return entries


def export_esp32_header(model, out_path):
    """Quantize readout linear layer to INT8 and write C header for Arduino Nano ESP32-S3."""
    W = model.readout.weight.detach().cpu().numpy()  # [10, 8]
    b = model.readout.bias.detach().cpu().numpy()    # [10]

    w_scale = float(np.max(np.abs(W)) / 127.0) + 1e-8
    W_q = np.clip(np.round(W / w_scale), -127, 127).astype(np.int8)
    b_q = np.round(b / w_scale).astype(np.int32)

    with open(out_path, "w") as f:
        f.write("#ifndef READOUT_WEIGHTS_H\n#define READOUT_WEIGHTS_H\n\n")
        f.write("#include <stdint.h>\n\n")
        f.write("#define NUM_MODES 8\n")
        f.write("#define NUM_CLASSES 10\n")
        f.write(f"static const float READOUT_W_SCALE = {w_scale:.8f}f;\n\n")
        f.write("static const int8_t READOUT_W[NUM_CLASSES][NUM_MODES] = {\n")
        for row in W_q:
            f.write("  {" + ", ".join(str(int(v)) for v in row) + "},\n")
        f.write("};\n\n")
        f.write("static const int32_t READOUT_B[NUM_CLASSES] = {\n  ")
        f.write(", ".join(str(int(v)) for v in b_q))
        f.write("\n};\n\n#endif\n")
    print(f"[Export] Wrote ESP32 INT8 weights -> {out_path}")


def main():
    os.makedirs("../hardware_exports", exist_ok=True)
    generate_inv_cos_lut("../hardware_exports/inv_cos_lut.mem")

    model_path = "../hardware_exports/trained_model.pt"
    model = HybridPhotonicNet()
    if os.path.exists(model_path):
        model.load_state_dict(torch.load(model_path, map_location="cpu"))
        print(f"[Export] Loaded {model_path}")
    else:
        print("[Export] WARNING: trained_model.pt not found, exporting random init weights.")

    export_esp32_header(model, "../hardware_exports/readout_weights.h")
    # Also copy directly into esp32_cal/ so Arduino IDE picks it up immediately
    export_esp32_header(model, "../esp32_cal/readout_weights.h")

    # Export 32 test vectors for HIL verification
    torch.manual_seed(0)
    x_sample = torch.randn(32, 8)
    with torch.no_grad():
        h_sample = model.mzi(x_sample, quantize=True)
        y_sample = model.readout(h_sample).argmax(dim=1)

    np.save("../hardware_exports/test_inputs.npy", x_sample.numpy())
    np.save("../hardware_exports/test_mzi_out.npy", h_sample.numpy())
    with open("../hardware_exports/test_vectors.json", "w") as f:
        json.dump({
            "inputs": x_sample[:4].tolist(),
            "mzi_out": h_sample[:4].tolist(),
            "preds": y_sample[:4].tolist(),
        }, f, indent=2)
    print("[Export] Wrote test vectors to ../hardware_exports/")


if __name__ == "__main__":
    main()
