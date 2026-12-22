# Hybrid Photonic Accelerator HIL

Hardware-in-the-Loop (HIL) electro-optical hybrid accelerator with closed-loop thermal drift calibration, partitioned across an NVIDIA RTX 5070 Ti (Linux physics simulator), a Vicharak Shrike Lite (Renesas ForgeFPGA SLG47910V + RP2040), and an Arduino Nano ESP32-S3.

**Current Stage:** Week 1 complete (PC-side differentiable 8x8 Clements MZI simulator, 6-bit photonic-aware QAT, thermal drift benchmark, 64-byte HIL packet protocol, and hardware artifact exporter). Weeks 2 through 4 bring up the ForgeFPGA RTL, RP2040 USB-to-SPI bridge, ESP32-S3 SPSA controller, and optional physical laser/photodiode link.

## System Architecture

Silicon photonic matrix multipliers compute linear layers passively with light using a mesh of Mach-Zehnder Interferometers (MZIs), but real photonic hardware suffers from two analog impairments: a non-linear $\cos^2(\phi)$ phase-to-intensity transfer curve and thermal phase drift plus nearest-neighbor crosstalk. This project treats the problem as a closed-loop mixed-signal control system and assigns each board to the role that fits its physical resource budget.

```mermaid
flowchart LR
    PC["Host PC (RTX 5070 Ti)<br/>8x8 Clements MZI Mesh<br/>Thermal Drift & Crosstalk"]
    RP["Shrike Lite RP2040<br/>USB-CDC <-> SPI Bridge<br/>64-Byte CRC-16 Frames"]
    FPGA["ForgeFPGA SLG47910V<br/>32 kb BRAM Inv-Cos LUT<br/>Single-Cycle INT8 ReLU"]
    ESP["Arduino Nano ESP32-S3<br/>INT8 Dense Readout<br/>Closed-Loop SPSA Control"]
    OPT["Optional Optical Link<br/>KY-008 650 nm Laser -> Diffuser -> BPW34 + TIA"]

    PC <-->|"USB-CDC (64B)"| RP
    RP <-->|"Internal SPI"| FPGA
    FPGA <-->|"SPI"| ESP
    FPGA -.->|"PWM (TX)"| OPT
    OPT -.->|"12-bit ADC (RX)"| ESP
```

### Hardware Partitioning

| Device | Role in the HIL Loop | Why It Fits the Hardware |
| :--- | :--- | :--- |
| **Host PC** (Zephyrus G16, RTX 5070 Ti, Ubuntu 24.04) | Photonic plant simulator & QAT trainer | Runs a differentiable 8x8 Clements MZI mesh (28 MZIs, 56 phase shifters) in pure PyTorch with CUDA 13.2, injecting thermal drift and crosstalk on demand. |
| **Vicharak Shrike Lite** (SLG47910V + RP2040) | Digital Pre-Distortion (DPD) + hardware ReLU | Fits comfortably inside 1,120 5-input LUTs and 32 kb BRAM. The BRAM inverse-cosine LUT linearizes the $\cos^2(\phi)$ drive curve, and a single-cycle comparator applies ReLU + INT8 clamping. |
| **Arduino Nano ESP32-S3** | Edge readout + SPSA calibration controller | Runs the final INT8 linear readout layer and a Simultaneous Perturbation Stochastic Approximation (SPSA) feedback loop that estimates gradients in 2 evaluations per step regardless of mesh size. |
| **Optional Physical Optical Link** (under INR 500) | Single-channel real-world validation | KY-008 650 nm laser diode driven by ForgeFPGA PWM (through an NPN switch), matte diffuser, and a Vishay BPW34 PIN photodiode + LM358 transimpedance amplifier into the ESP32-S3 12-bit ADC. |

## Repository Structure

```text
photonic-hil/
├── README.md
├── requirements.txt
├── .gitignore
├── pc_sim/
│   ├── __init__.py
│   ├── mzi_mesh.py          # Differentiable 8x8 Clements MZI mesh, cos^2 STE QAT, drift & crosstalk
│   ├── train_qat.py         # Photonic-aware QAT training + 0.0 to 0.5 rad thermal drift sweep
│   ├── export_hw.py         # Exports inv_cos_lut.mem, readout_weights.h, and test_vectors.npy
│   ├── protocol.py          # Shared 64-byte binary HIL frame specification with CRC-16/CCITT
│   └── hil_host.py          # Week 4 USB-CDC host bridge (includes offline --loopback test mode)
├── fpga_shrike/
│   ├── README.md            # Week 2 bring-up notes (SLG47910V RTL + RP2040 MicroPython)
│   ├── rtl/                 # Verilog modules (BRAM inverse-cosine LUT + INT8 ReLU + SPI slave)
│   └── rp2040/              # MicroPython bootloader & USB-CDC to SPI packet forwarder
├── esp32_cal/
│   └── README.md            # Week 3 bring-up notes (Arduino IDE 2.x INT8 readout + SPSA loop)
├── hardware_exports/        # Generated .mem LUTs, .h weight headers, and golden test vectors
└── results/                 # Trained PyTorch checkpoints, drift sweep CSVs, and benchmark plots
```

## Week 1 Methodology

1. **8x8 Clements MZI Mesh (`pc_sim/mzi_mesh.py`):** Implements 28 two-port MZIs arranged in 8 alternating layers (4 even layers of 4 MZIs, 4 odd layers of 3 MZIs). Each MZI applies a 2x2 unitary Givens-like optical transfer matrix parameterized by internal phase $\theta \in [0, \pi]$ and external phase $\phi \in [0, 2\pi]$.
2. **Photonic-Aware 6-Bit QAT:** A Straight-Through Estimator (STE) maps continuous phases through the non-linear $u = \cos^2(\theta / 2)$ intensity curve, uniformly quantizes $u$ to 64 levels (6 bits), and maps back to effective phase. This models the exact quantization distortion that the ForgeFPGA BRAM LUT pre-distorts in Week 2.
3. **Thermal Drift & Crosstalk Injection:** Forward passes accept live `drift_std` (Gaussian phase noise in radians) and `crosstalk_alpha` (nearest-neighbor thermal leakage $\Delta \theta _ i = \alpha (\theta _ {i-1} + \theta _ {i+1})$), plus persistent drift and SPSA calibration bias buffers for Week 3/4 HIL experiments.
4. **Hardware Export (`pc_sim/export_hw.py`):** Generates three synchronized handoff files:
   - `hardware_exports/inv_cos_lut.mem`: Verilog `$readmemh` hex table (64-entry 6-bit and 256-entry 8-bit) for the SLG47910V BRAM.
   - `hardware_exports/readout_weights.h`: C/C++ header with INT8 readout weights, scales, biases, nominal 6-bit phase codes, and an inline `photonic_readout_argmax()` helper for the Arduino Nano ESP32-S3.
   - `hardware_exports/test_vectors.npy`: 100 golden samples (PCA inputs, MZI outputs, ForgeFPGA post-ReLU INT8 activations, logits, and labels) for bit-exact hardware verification.

## Quickstart (Stage 1: PC Simulator)

Tested on Ubuntu 24.04 LTS with PyTorch 2.15 + CUDA 13.2 in `ml-env`.

### 1. Install Python Dependencies

Activate your existing CUDA PyTorch environment (`ml-env`) and install the remaining packages:

```bash
source ~/ml-env/bin/activate
pip install -r requirements.txt
```

Verify GPU access:

```bash
python3 -c "import torch; print(torch.__version__, '| CUDA:', torch.cuda.is_available(), '| GPU:', torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'None')"
```

### 2. Run a Quick MZI Mesh Smoke Test

```bash
python3 pc_sim/mzi_mesh.py
```

### 3. Train 6-Bit Photonic QAT & Run the Thermal Drift Sweep

Default run uses 4-class PCA-reduced MNIST (`0 1 2 3` projected to 8 optical input ports) so clean accuracy lands in the 90 to 96% range and degrades sharply toward 50 to 65% at 0.5 rad drift:

```bash
python3 pc_sim/train_qat.py --dataset mnist --classes 0 1 2 3 --epochs 25 --crosstalk 0.02
```

Other options:
- Fashion-MNIST: `python3 pc_sim/train_qat.py --dataset fashion --classes 0 1 2 3`
- Offline synthetic benchmark (no dataset download): `python3 pc_sim/train_qat.py --dataset synthetic --epochs 20`

Outputs written to `results/`:
- `results/photonic_qat_ckpt.pt`
- `results/drift_sweep.csv`
- `results/thermal_drift_curve.png`

### 4. Export Hardware Artifacts for Weeks 2 and 3

```bash
python3 pc_sim/export_hw.py --ckpt results/photonic_qat_ckpt.pt --out-dir hardware_exports
```

### 5. Verify the 64-Byte HIL Framing Protocol (Offline Loopback)

```bash
python3 pc_sim/hil_host.py --loopback --frames 100
```

## 64-Byte Binary HIL Packet Spec (`pc_sim/protocol.py`)

Locking the packet layout early prevents driver rewrites during Week 4 multi-board integration.

| Byte Offset | Size | Field | Description |
| :--- | :--- | :--- | :--- |
| `0..1` | 2 B | `sync` | Fixed sync header `0xAA 0x55` |
| `2` | 1 B | `msg_type` | `0x01` `PHASE_CMD`, `0x02` `ACT_FRAME`, `0x03` `SPSA_BIAS`, `0x04` `TELEMETRY`, `0x06` `ACK` |
| `3` | 1 B | `seq_id` | Rolling sequence counter (`0..255`) |
| `4..59` | 56 B | `payload` | 28 `theta` + 28 `phi` phase codes (or activations / SPSA offsets) |
| `60..61` | 2 B | `flags` | Reserved bitfield (`uint16`, little-endian) |
| `62..63` | 2 B | `crc16` | CRC-16/CCITT-FALSE (`poly=0x1021`, `init=0xFFFF`) over bytes `0..61` |

## 4-Week Execution Roadmap

- [x] **Week 1 (PC Simulator & QAT):** Differentiable 8x8 Clements MZI mesh in pure PyTorch, 6-bit $\cos^2(\phi)$ QAT, thermal drift failure curve, 64-byte CRC protocol, and FPGA/ESP32 artifact exporter.
- [ ] **Week 2 (Shrike Lite Bring-Up):** Synthesize BRAM inverse-cosine LUT + INT8 ReLU comparator in Renesas Go Configure Software Hub (SLG47910V) and flash the RP2040 MicroPython USB-to-SPI bridge.
- [ ] **Week 3 (ESP32-S3 Calibration Firmware):** Deploy `readout_weights.h` in Arduino IDE 2.x on the Arduino Nano ESP32-S3 and implement the 2-evaluation SPSA closed-loop phase-bias controller over SPI.
- [ ] **Week 4 (Full HIL Integration & Physical Optical Link):** Connect all three boards end-to-end, log latency and drift-recovery curves, and validate single-channel pre-distortion and drift compensation on the KY-008 + Vishay BPW34 optical link.
