# Electro-Optical Hybrid Photonic Accelerator (Hardware-in-the-Loop)

[![Platform](https://img.shields.io/badge/Host-Ubuntu%2024.04%20%7C%20PyTorch%20%2B%20CUDA-76B900?style=flat-square)](pc_sim/)
[![FPGA](https://img.shields.io/badge/FPGA-Renesas%20ForgeFPGA%20SLG47910V-6366F1?style=flat-square)](fpga_shrike/)
[![MCU](https://img.shields.io/badge/Edge%20MCU-Arduino%20Nano%20ESP32--S3-00979D?style=flat-square)](esp32_cal/)
[![UI](https://img.shields.io/badge/Dashboard-Node.js%20%2B%20WebSocket-F59E0B?style=flat-square)](hil_gui/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square)](LICENSE)

A complete, desk-sized **Hardware-in-the-Loop (HIL) Electro-Optical Hybrid AI Accelerator** with **closed-loop thermal drift calibration**, built across an **NVIDIA RTX 5070 Ti (Ubuntu 24.04)**, a **Vicharak Shrike Lite (Renesas ForgeFPGA SLG47910V + RP2040)**, an **Arduino Nano ESP32-S3**, and a **physical 650 nm free-space laser/photodiode link**.

> **TL;DR — What does this project prove?**
> Silicon photonic AI chips multiply matrices passively with light, but thermal drift collapses accuracy within seconds. In this closed-loop testbench, **0.35 rad of injected thermal drift + crosstalk crushes classification accuracy down to 21.88%**. Using a 2-evaluation-per-step **SPSA** controller closed through a real **ForgeFPGA pre-distortion LUT**, a **650 nm laser beam**, and an **ESP32-S3 INT8 receiver**, accuracy recovers live to **84–87.5% peak** across 300-step hardware runs with **zero offline retraining** and **~28 ms dual-USB RTT**.

---

## Table of Contents (Index)

1. [What Is Silicon Photonic AI?](#1-plain-english-primer-what-is-silicon-photonic-ai)
2. [What Is Happening in This Project (System Architecture)](#2-what-is-happening-in-this-project-system-architecture)
3. [Real Hardware & Bill of Materials (BOM)](#3-real-hardware--bill-of-materials-bom)
4. [Measured Experimental Results](#4-measured-experimental-results)
   - [4.1 Pre-Calibration Thermal Drift Baseline (4-Class MNIST QAT)](#41-pre-calibration-thermal-drift-baseline-4-class-mnist-qat)
   - [4.2 Live 300-Step Dual-USB HIL Recovery & Physical Laser Droop](#42-live-300-step-dual-usb-hil-recovery--physical-laser-droop)
   - [4.3 Standalone Optical Transceiver Bench Verification](#43-standalone-optical-transceiver-bench-verification)
5. [Complete Pin-to-Pin Wiring Guide](#5-complete-pin-to-pin-wiring-guide)
   - [5.1 Vicharak Shrike Lite (RP2040 ↔ ForgeFPGA SLG47910V)](#51-vicharak-shrike-lite-rp2040--forgefpga-slg47910v)
   - [5.2 Breadboard Optical Transceiver & Arduino Nano ESP32-S3](#52-breadboard-optical-transceiver--arduino-nano-esp32-s3)
6. [Build & Run It Yourself (Step-by-Step)](#6-build--run-it-yourself-step-by-step)
7. [Real-Time Darkroom Benchtop Dashboard (`hil_gui/`)](#7-real-time-darkroom-benchtop-dashboard-hil_gui)
8. [Repository Structure & Sub-Documentation](#8-repository-structure--sub-documentation)
9. [Engineering Lessons & Troubleshooting](#9-engineering-lessons--troubleshooting)
10. [FAQ (Curious Questions Answered)](#10-faq-curious-questions-answered)

---

## 1. What Is Silicon Photonic AI?

In standard digital AI chips (GPUs, TPUs, FPGAs), matrix multiplication ($Y = W \cdot X$) consumes most of the chip's power because millions of transistors switch back and forth to perform Multiply-Accumulate (MAC) operations.

In **silicon photonics**, light does that math passively as it travels through microscopic waveguides etched on silicon. The core building block is a **Mach-Zehnder Interferometer (MZI)** — if you come from an electronics/RF background, an MZI is simply a **directional coupler + voltage-controlled phase shifter for light**:

![Mach-Zehnder Interferometer Explained and FPGA Pre-Distortion](docs/images/mzi_explained.svg)

![Mach-Zehnder Interferometer Explained and FPGA Pre-Distortion](docs/images/mzi.png)

1. **Split:** Incoming light (representing an input activation $X$) splits 50:50 into two parallel waveguides.
2. **Phase Shift:** A tiny resistive micro-heater warms one arm slightly, slowing the light in that arm by a phase angle $\theta$. That heater voltage acts as the **neural network weight $W$**.
3. **Recombine:** The two beams recombine. Depending on their phase difference, they interfere constructively (bright) or destructively (dark), and a photodetector converts the brightness into a voltage.

Wire 28 of these MZIs into an **8×8 Clements Mesh** (8 optical waveguides across 8 alternating layers), and light flowing across the chip computes an 8×8 matrix-vector multiply at the speed of light:

![8x8 Clements MZI Photonic Mesh and Thermal Crosstalk](docs/images/clements_mesh_8x8.svg)

### Why Photonics Needs Mixed-Signal ECE Engineers
Real photonic chips behave like finicky analog/RF hardware and suffer from two fundamental impairments:
- **Non-Linearity ($\cos^2$ Transfer Curve):** Doubling the heater voltage does not double optical output — intensity follows $\cos^2(\theta/2)$. Just like Digital Pre-Distortion (DPD) in an RF power amplifier, an adjacent **FPGA lookup table** must pre-warp control codes so the optical response becomes linear.
- **Thermal Drift & Crosstalk:** Because weights are stored as tiny heaters sitting microns apart, heat leaks into neighboring MZIs ($\Delta\theta_i = \alpha(\theta_{i-1} + \theta_{i+1})$) and ambient temperature shifts the operating point. Within seconds, classification accuracy crashes.

---

## 2. What Is Happening in This Project (System Architecture)

Fabricating a custom silicon photonics ASIC costs tens of thousands of dollars. Instead, this project builds a **Hardware-in-the-Loop (HIL)** testbench where every chip performs the exact role it does in commercial photonic accelerators (like Lightmatter or Q.ANT):

![3-Device Dual-USB Hardware-in-the-Loop Architecture](docs/images/system_architecture.svg)

| Device | Role in the Photonic System | Why It Fits This Exact Chip |
| :--- | :--- | :--- |
| **Host PC** (Ubuntu 24.04, RTX 5070 Ti) | **Photonic Physics Engine, QAT Trainer & SPSA Host** | Simulates the differentiable 8×8 Clements MZI mesh (28 MZIs) in pure PyTorch + CUDA, injects controllable thermal drift & crosstalk, runs the 2-eval/step SPSA optimizer, and hosts the Node.js dashboard. |
| **Vicharak Shrike Lite** (SLG47910V + RP2040) | **Digital Pre-Distortion (DPD) LUT, Hardware ReLU & Laser PWM** | The SLG47910V has 1,120 5-input LUTs and 32 kb BRAM — too small for a CNN, but ideal for a 64×8 inverse-cosine LUT, single-cycle INT8 ReLU comparator, and deterministic 12 kHz hardware PWM on `FPGA_IO17`. The RP2040 bridges USB-CDC to internal SPI0. |
| **Physical Free-Space Optics** (~₹158 / $2) | **Real-World Non-Linear Optical Channel** | Replaces one simulated channel with physical light: an HW-493 650 nm laser diode driven through a BC547 NPN switch shines across open air (or a diffuser) onto a BPW34 silicon PIN photodiode + LM358 transimpedance amplifier. |
| **Arduino Nano ESP32-S3** | **Optical Receiver (12-bit ADC) & Edge INT8 Readout** | Samples the live BPW34 + LM358 voltage on `A0`, runs the quantized INT8 dense readout layer (`readout_weights.h`) on-chip, and sends readings back over USB-CDC to close the feedback loop. |

### How the Closed Loop Works on Every Iteration (~28 ms RTT)
1. **Perturb (SPSA):** Instead of nudging all 28 MZIs one by one (which would take 56+ passes per step), **Simultaneous Perturbation Stochastic Approximation (SPSA)** perturbs *all 28 phase biases simultaneously* with a random $\pm 1$ vector and estimates the entire 28-D gradient in just **2 evaluations**.
2. **Pre-Distort & Transmit (Shrike Lite):** `pc_sim/hil_host.py` sends quantized 6-bit phase codes (`0..63`) in a CRC-8 framed USB packet to the RP2040, which clocks them over SPI0 into the ForgeFPGA. The FPGA maps them through its inverse-cosine LUT and updates the 12 kHz PWM duty cycle on `FPGA_IO17`, modulating the physical 650 nm laser.
3. **Detect & Classify (ESP32-S3):** Light hits the BPW34 photodiode, gets amplified by the LM358 TIA, smoothed by the RC low-pass filter, and digitized by `A0` on the Arduino Nano ESP32-S3. The PC polls `R` (live mV) and `I,v0..v7` (on-chip INT8 predicted class), feeds the real optical gain back into MZI Mode 0 (`--optical-feedback`), and pushes a telemetry frame to `http://localhost:3000/api/telemetry`.

---

## 3. Real Hardware & Bill of Materials (BOM)

You only need **two specialty optical components** (~₹158 / $2) beyond the dev boards and standard breadboard parts:

![Real Benchtop Optical Parts](docs/images/real_photonics_parts.png)

| Component | Role | Approx. Cost (INR) | Notes |
| :--- | :--- | :---: | :--- |
| **Host PC (Linux / Windows)** | PyTorch MZI simulator & Node.js GUI | Existing | Tested on Ubuntu 24.04 LTS + RTX 5070 Ti (CPU also works) |
| **Vicharak Shrike Lite** | RP2040 + Renesas ForgeFPGA SLG47910V | Existing | 1,120 5-input LUTs, 32 kb BRAM, 3.3 V GPIO |
| **Arduino Nano ESP32-S3** | 12-bit ADC optical receiver + INT8 readout | Existing | `ABX00083` ([full pinout PDF](Pin_Layout/ABX00083-full-pinout.pdf)) |
| **HW-493 / KY-008 650 nm Laser Module** | Optical source (TX) | ₹32 | `<5 mW` red dot laser; Pin `-` = GND, Pin `S` = +5 V |
| **Vishay BPW34 Silicon PIN Photodiode** | Optical detector (RX) | ₹126 | Unfiltered 430–1100 nm, 7.5 mm² active area, 2 nA dark current |
| **LM358 Dual Op-Amp IC** | Transimpedance amplifier (TIA) | Parts bin | Powered from **3.3 V** so output physically clamps $\le 1.9\text{ V}$ |
| **BC547 NPN Transistor + 1N4007 Diode** | Laser low-side PWM switch + reverse protection | Parts bin | 1N4007 drops ~0.7 V and blocks accidental polarity swap |
| **10 kΩ Pot, 2× 1 kΩ Resistors, 10 µF & 0.22 µF Caps** | TIA gain tuning, power decoupling & RC filter | Parts bin | Matte tape or clear plastic pouch works as a free optical diffuser |

<p align="center">
  <img src="docs/images/benchtop_prototype.jpg" alt="Breadboard Optical Benchtop Prototype" width="680"/>
  <br/><em>Assembled breadboard transceiver showing the Arduino Nano ESP32-S3, BC547 laser driver, HW-493 650 nm laser, Vishay BPW34 photodiode, 10 kΩ gain pot, and LM358 TIA.</em>
</p>

---

## 4. Measured Experimental Results

All plots and CSVs below are genuine outputs preserved in [`results/`](results/) and [`hardware_exports/`](hardware_exports/).

### 4.1 Pre-Calibration Thermal Drift Baseline (4-Class MNIST QAT)

Before enabling closed-loop calibration, the 8×8 Clements MZI mesh was trained with 6-bit $\cos^2(\phi)$ Quantization-Aware Training (QAT) and INT8 readout quantization on 4-class PCA-projected MNIST (`results/drift_sweep.csv`).

![Pre-Calibration Thermal Drift Sweep](results/thermal_drift_curve.png)

| Injected Drift $\sigma$ (rad) | Drift Only ($\alpha = 0$) | Drift + Crosstalk ($\alpha = 0.02$) | Accuracy Loss (w/ Crosstalk) |
| :---: | :---: | :---: | :---: |
| `0.00` | **96.75%** | **88.02%** | -8.73 pp (crosstalk alone) |
| `0.10` | 95.82% ± 0.23% | 83.86% ± 2.48% | -12.89 pp |
| `0.20` | 90.38% ± 0.74% | 75.65% ± 2.80% | -21.10 pp |
| `0.25` | 85.52% ± 2.14% | 67.27% ± 3.93% | -29.48 pp |
| `0.35` | 72.89% ± 2.18% | 58.69% ± 2.94% | -38.06 pp |
| `0.50` | **53.06% ± 4.97%** | **42.93% ± 3.93%** | **-53.83 pp** |

*(The 10-class MNIST QAT drift sweep used for the final dual-USB HIL checkpoint is also saved in [`hardware_exports/drift_curve.png`](hardware_exports/drift_curve.png).)*

---

### 4.2 Live 300-Step Dual-USB HIL Recovery & Physical Laser Droop

Running the full 3-device closed loop (`python3 hil_host.py --shrike-port /dev/ttyACM0 --esp-port /dev/ttyACM1 --drift 0.35 --steps 300 --optical-feedback`) on the 10-class model with **0.35 rad** injected thermal drift + crosstalk + live BPW34 optical coupling:

![Live 300-Step Dual-USB HIL SPSA Thermal Drift Recovery](hardware_exports/hil_recovery.png)

| Metric | Measured Value | Notes |
| :--- | :--- | :--- |
| **Drifted Baseline Accuracy** | **21.88%** | Immediately after `0.35 rad` thermal drift + neighbor crosstalk |
| **Peak Recovered Accuracy** | **84.38% – 87.50%** | **+62.5 to +65.6 pp** live recovery (`hil_recovery.png` peaks at 87.5%; trace below peaks at 84.38%) |
| **Final Accuracy (Step 300)** | **81.25%** | Zero offline retraining; live 6-bit quantized phase updates |
| **Dual-USB Loop Latency (RTT)** | **25.0 – 30.4 ms** | Steady ~35 Hz closed loop across both USB-CDC boards (zero stalls) |
| **Live BPW34 Optical Channel** | **1.503 V → 1.371 V** | Real physical thermal droop of the 650 nm laser over 300 steps compensated live |
| **On-Chip ESP32-S3 INT8 Check** | **Matches PC logits** | Verified sample-by-sample (`True` vs `PC` vs `ESP32`) on `readout_weights.h` |

<details>
<summary>Click to view sample terminal trace from the verified 300-step hardware run</summary>

```text
[HIL] Accuracy after 0.35 rad thermal drift: 21.88%
[HIL] Shrike Lite connected on /dev/ttyACM0
[HIL] ESP32-S3 connected on /dev/ttyACM1
Step 001 | Acc:  15.62% | BPW34: 1.503 V | RTT:  49.5 ms | ESP32_Cls: 1
Step 050 | Acc:  43.75% | BPW34: 1.472 V | RTT:  28.5 ms | ESP32_Cls: 7
Step 100 | Acc:  68.75% | BPW34: 1.449 V | RTT:  28.4 ms | ESP32_Cls: 1
Step 150 | Acc:  71.88% | BPW34: 1.423 V | RTT:  25.1 ms | ESP32_Cls: 0
Step 200 | Acc:  75.00% | BPW34: 1.403 V | RTT:  29.3 ms | ESP32_Cls: 0
Step 240 | Acc:  84.38% | BPW34: 1.387 V | RTT:  28.0 ms | ESP32_Cls: 0
Step 300 | Acc:  81.25% | BPW34: 1.371 V | RTT:  25.4 ms | ESP32_Cls: 0
```
</details>

---

### 4.3 Standalone Optical Transceiver Bench Verification

Before integrating the FPGA, the analog front end was verified using [`test_ckt/sketch_dec26a/sketch_dec26a.ino`](test_ckt/sketch_dec26a/sketch_dec26a.ino) (detailed in [`test_ckt/README.md`](test_ckt/README.md)):

| Optical Condition | Measured `A0` Voltage | Takeaway |
| :--- | :---: | :--- |
| **Dark Floor** (BPW34 covered) | **0 mV** | Zero op-amp DC offset or oscillation |
| **Ambient Room Light** (Laser OFF) | **47 – 62 mV** | Clean, quiet baseline |
| **Direct 650 nm Laser** (100% DC, LM358 @ 3.3 V) | **1890 – 1897 mV** | ~1.87 V swing; confirms LM358 rail ceiling (~$V_{CC} - 1.4\text{ V}$) |
| **Tuned Linear Region** (Pot + 12 kHz PWM + RC filter) | **1371 – 1503 mV** | Safely below 1.9 V ceiling for distortion-free analog feedback |

---

## 5. Complete Pin-to-Pin Wiring Guide

> **Laser & ADC Safety:** Never look directly into the 650 nm laser beam or glossy reflections. Always power the LM358 from the Nano's **`3V3`** pin (not `VUSB` 5 V) so the amplifier output can never exceed 3.3 V and damage the ESP32-S3 ADC.

### 5.1 Vicharak Shrike Lite (RP2040 ↔ ForgeFPGA SLG47910V)

Reference board pinout: [`Pin_Layout/image.png`](Pin_Layout/image.png). In Renesas Go Configure Software Hub (`GPLauncher`), map the ports of `fpga_shrike/rtl/photonic_dpd_top.v` exactly as below (note **`spi_cs_n` on `FPGA_IO18`**):

| Verilog Port | ForgeFPGA Pin | Connected To (RP2040 / External) | Direction / Notes |
| :--- | :---: | :--- | :--- |
| `clk` (+ `clk_en`) | Internal OSC / `FPGA_IO00` | On-chip 50 MHz clock | `clkbuf_inhibit`, `clk_en = 1'b1` |
| `spi_sck` | `FPGA_IO01` | RP2040 `RP_IO18` (SPI0 SCK) | Jumper wire on Shrike header |
| `spi_mosi` | `FPGA_IO02` | RP2040 `RP_IO19` (SPI0 TX) | Jumper wire on Shrike header |
| `spi_miso` (+ `spi_miso_en`) | `FPGA_IO07` | RP2040 `RP_IO16` (SPI0 RX) | Tri-stated when `spi_cs_n == 1` |
| `spi_cs_n` | **`FPGA_IO18`** | **RP2040 `RP_IO17` (SPI0 CSn)** | Active-low chip select |
| `laser_pwm` (+ `laser_pwm_en`) | `FPGA_IO17` | `1 kΩ` → **BC547 Base** | 12.2 kHz deterministic PWM TX |
| `led` (+ `led_en`) | `FPGA_IO16` | On-board FPGA status LED | ~1.5 Hz heartbeat blink |
| `GND` | Any Shrike `GND` | **Breadboard Common `GND`** | **Required** so FPGA PWM switches BC547 |

### 5.2 Breadboard Optical Transceiver & Arduino Nano ESP32-S3

![Breadboard Optical Transceiver Circuit Schematic](docs/images/optical_frontend_schematic.svg)

| Nano ESP32-S3 Pin | Function | Exact Breadboard Connection |
| :--- | :--- | :--- |
| **`VUSB`** | +5 V Laser Supply | `1N4007` Anode → Cathode (silver band) → HW-493 Laser **`S`** pin |
| **`3V3`** | Safe Op-Amp Rail | LM358 **Pin 8** + `10 µF` decoupling cap (`+` long leg) |
| **`A0`** (`GPIO1`) | 12-bit Optical ADC | Output of `1 kΩ` / `0.22 µF` RC filter from LM358 **Pin 1** |
| **`D5`** (`GPIO8`) | Unused in HIL mode | **Disconnected** (kept `INPUT` high-Z in firmware; `FPGA_IO17` drives BC547) |
| **`GND`** | Common Ground | LM358 **Pin 4 & Pin 3**, BPW34 **Anode**, `10 µF` (`-`), `0.22 µF` (`-`), BC547 **Emitter**, Shrike **`GND`** |

- **BC547 Orientation** (flat face toward you, legs down): **Left = Collector** (to Laser `-`), **Middle = Base** (to `1 kΩ` from `FPGA_IO17`), **Right = Emitter** (to `GND`).
- **10 kΩ Potentiometer**: Wire the **middle pin (wiper)** and **one outer pin** across LM358 Pin 2 and Pin 1. Pre-set to **~5–6 kΩ** with a multimeter before powering on.

---

## 6. Build & Run It Yourself (Step-by-Step)

### Prerequisites (Ubuntu 24.04 LTS)
```bash
sudo apt update && sudo apt install -y git python3-venv python3-pip iverilog gtkwave
sudo usermod -aG dialout,plugdev $USER   # Re-login once for non-root /dev/ttyACM* access
```

### Step 1: Set Up Python Environment & Train the Photonic Model
```bash
python3 -m venv .venv && source .venv/bin/activate
# Install PyTorch matching your CUDA version (or CPU wheel if no NVIDIA GPU)
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu132
pip install -r requirements.txt

cd pc_sim
python3 mzi_mesh.py       # Quick GPU/CPU sanity check
python3 train_qat.py      # Downloads MNIST, trains 6-bit QAT model & plots drift_curve.png
python3 export_hw.py      # Generates inv_cos_lut.mem, readout_weights.h & test_inputs.npy
```

### Step 2: Flash Vicharak Shrike Lite (ForgeFPGA + RP2040)
A pre-compiled bitstream (`fpga_shrike/rtl/photonic_dpd_top.bin`, mapped with `spi_cs_n -> FPGA_IO18`) is already included, or you can re-synthesize `fpga_shrike/rtl/photonic_dpd_top.v` in Renesas Go Configure Software Hub (`GPLauncher`). See [`fpga_shrike/README.md`](fpga_shrike/README.md) for simulation and synthesis steps.
```bash
# Upload bitstream & USB-to-SPI bridge to RP2040
mpremote cp fpga_shrike/rtl/photonic_dpd_top.bin :photonic_dpd_top.bin
mpremote cp fpga_shrike/rp2040/main.py :main.py
mpremote reset
```

### Step 3: Flash Arduino Nano ESP32-S3
1. Open `esp32_cal/esp32_spsa_cal/esp32_spsa_cal.ino` in **Arduino IDE 2.x** (ensure `readout_weights.h` sits in the same folder).
2. Select **Tools → Board → Arduino ESP32 Boards → Arduino Nano ESP32** and your board's `/dev/ttyACM*` port.
3. Click **Upload**. (See [`esp32_cal/README.md`](esp32_cal/README.md) for standalone serial test commands.)

### Step 4: Launch the Live Dashboard & Run the Closed-Loop HIL Testbench
1. **Identify your two USB ports:**
   ```bash
   ls -l /dev/serial/by-id/
   ```
2. **Terminal 1 — Start the Benchtop UI:**
   ```bash
   cd hil_gui
   npm install
   npm start
   ```
   Open **`http://localhost:3000`** in your browser.
3. **Terminal 2 — Run the Dual-USB Closed Loop:**
   ```bash
   source .venv/bin/activate
   cd pc_sim
   python3 hil_host.py \
     --shrike-port /dev/ttyACM0 \
     --esp-port /dev/ttyACM1 \
     --drift 0.35 \
     --steps 300 \
     --optical-feedback
   ```
   *(Swap `ttyACM0`/`ttyACM1` if your boards enumerated in reverse order. Aim the 650 nm laser at the BPW34 until `BPW34:` reads `~1.0–1.5 V`, then slip a piece of tracing paper or clear plastic into the beam to watch the dashboard and loop react live.)*

---

## 7. Real-Time Darkroom Benchtop Dashboard (`hil_gui/`)

The Express + WebSocket instrument UI runs out of the box in standalone **`SIMULATOR`** mode and automatically switches to **`LIVE_HIL`** mode the instant `pc_sim/hil_host.py` pushes JSON frames to `POST http://localhost:3000/api/telemetry`:

- **4-KPI Strip:** Live classification accuracy, RMS phase residual, dual-USB round-trip latency (ms), and BPW34 optical voltage (V).
- **Interactive 8×8 Clements Waveguide Schematic:** Click any of the 28 MZI blocks to inspect its phase code, thermal drift, SPSA bias, or inject a `+0.55 rad` single-heater fault.
- **Hardware Inspectors:** Live ForgeFPGA inverse-cosine LUT operating cursor, BPW34 photodiode oscilloscope, 4-class softmax readout bars, and 64-byte wire-frame hex dump.
- **Session Capture:** Export recorded sessions to CSV or save PNG traces straight from the browser.

Full dashboard documentation: [`hil_gui/README.md`](hil_gui/README.md).

---

## 8. Repository Structure & Sub-Documentation

```text
hybrid-photonic-hil/
├── README.md                              # Main guide, primer, results & build instructions (this file)
├── LICENSE                                # MIT License
├── requirements.txt                       # Python dependencies
├── docs/images/                           # Photonics diagrams, circuit schematics & bench photos
├── pc_sim/                                # PyTorch MZI simulator, QAT trainer, exporter & HIL host
│   ├── README.md                          # Detailed simulator, SPSA math & protocol guide
│   ├── mzi_mesh.py                        # 8x8 Clements MZI mesh + 6-bit cos^2 STE + drift/crosstalk
│   ├── train_qat.py                       # QAT training & thermal drift sweep
│   ├── export_hw.py                       # Generates inv_cos_lut.mem & readout_weights.h
│   ├── hil_host.py                        # Dual-USB closed-loop SPSA runner + GUI telemetry pusher
│   └── protocol.py                        # 64-byte binary CRC-16/CCITT HIL frame specification
├── fpga_shrike/                           # Vicharak Shrike Lite (Renesas ForgeFPGA + RP2040)
│   ├── README.md                          # ForgeFPGA pad rules, pin mapping (FPGA_IO18) & flashing
│   ├── rtl/
│   │   ├── photonic_dpd_top.v             # SLG47910V top-level RTL (LUT + ReLU + 12 kHz PWM + SPI)
│   │   ├── tb_photonic_dpd.v              # Icarus Verilog testbench
│   │   └── photonic_dpd_top.bin           # Pre-compiled bitstream (spi_cs_n -> FPGA_IO18)
│   └── rp2040/main.py                     # MicroPython flasher + USB-CDC <-> SPI0 bridge
├── esp32_cal/                             # Arduino Nano ESP32-S3 firmware
│   ├── README.md                          # Serial protocol, INT8 readout & analog front-end checks
│   └── esp32_spsa_cal/
│       ├── esp32_spsa_cal.ino             # Dual-USB BPW34 ADC reader + INT8 classifier
│       └── readout_weights.h              # Auto-exported INT8 dense readout weights
├── hil_gui/                               # Real-time Node.js + WebSocket benchtop dashboard
│   ├── README.md                          # Dashboard features & telemetry API docs
│   ├── server.js                          # Express + WebSocket telemetry server
│   └── public/                            # Darkroom Canvas 2D UI (index.html, styles.css, app.js)
├── test_ckt/                              # Standalone optical bring-up test & breadboard photos
│   ├── README.md                          # Analog bench verification log & tuning notes
│   └── sketch_dec26a/sketch_dec26a.ino    # Laser blink + BPW34 Delta_mV test sketch
├── Pin_Layout/                            # Hardware reference pinouts (Shrike Lite & Nano ESP32)
├── hardware_exports/                      # Trained model, LUT .mem, INT8 .h, test vectors & plots
└── results/                               # Week 1 4-class drift sweep CSV, checkpoint & curve
```

---

## 9. Engineering Lessons & Troubleshooting

Four real hardware bugs encountered and solved while building this testbench:

1. **The `0x03` (`Ctrl-C`) USB Serial Freeze on RP2040:**
   MicroPython listens for byte `0x03` on `sys.stdin` as a keyboard interrupt by default. Whenever a 6-bit phase byte or CRC equaled `3`, it silently killed `main.py` and caused 6–14 second USB write stalls. Adding `micropython.kbd_intr(-1)` at the top of `fpga_shrike/rp2040/main.py` eliminated stalls completely (steady ~28 ms RTT across 300+ consecutive steps).
2. **SPSA Quantization Stalling at ~53%:**
   With standard decaying SPSA gains, perturbations eventually fell below 1 LSB of the 6-bit phase quantizer (`~0.05 rad`), causing both `+ck` and `-ck` evaluations to land in the same bin (`loss_plus == loss_minus`). Flooring the schedule (`ak >= 0.05`, `ck >= 0.12`) immediately broke the stall and drove recovery to **84.38%**.
3. **195 kHz PWM Attenuation & ADC Aliasing:**
   An unprescaled 8-bit PWM counter at 50 MHz switches at ~195 kHz, which the BC547 and LM358 attenuate heavily while the ESP32 ADC aliases against it. Prescaling the Verilog PWM counter to 12 bits (~12.2 kHz) and adding a `1 kΩ + 0.22 µF` RC low-pass filter (`f_c ≈ 723 Hz`) on `A0` yielded a rock-solid analog readout.
4. **LM358 Non-Rail-to-Rail Saturation (`1.90 V` Ceiling):**
   Powering the LM358 from `3.3 V` safely protects the ESP32-S3 ADC, but caps output swing around `1.90 V`. Lowering the 10 kΩ feedback pot slightly so the laser peaks at `1.3–1.5 V` keeps the receiver strictly inside its linear region.

---

## 10. FAQ (Curious Questions Answered)

**Q: Is this running an entire neural network inside a 1,120-LUT FPGA?**
No — and real photonic processors don't either. Trying to fit a CNN into 1,120 LUTs hits a logic wall immediately. In real photonic accelerators, the optical mesh handles the heavy matrix multiply while the adjacent FPGA handles high-speed deterministic timing, non-linear LUT pre-distortion, and activation thresholding.

**Q: Why use SPSA instead of standard backpropagation or coordinate descent?**
On a physical photonic chip, you cannot backpropagate gradients through real analog waveguides and noisy photodetectors without a perfect digital twin. Coordinate descent works without gradients, but perturbing 28 MZIs one by one takes 56+ forward passes per step. **SPSA** perturbs all 28 MZIs simultaneously and estimates the gradient in just **2 evaluations per step**, regardless of whether the mesh has 28 or 2,800 MZIs.

**Q: Can I run this project without buying the FPGA or ESP32-S3?**
Yes! Both `pc_sim/hil_host.py` (without `--shrike-port` / `--esp-port`) and `hil_gui/` (`npm start`) work completely offline in simulator mode so you can explore the 8×8 Clements mesh, thermal drift curves, and live SPSA recovery on any laptop.

**Q: Why connect both boards to the PC over USB instead of wiring SPI directly between the ESP32-S3 and Shrike Lite?**
The Dual-USB architecture keeps the breadboard minimal (zero extra inter-board SPI wires) while letting `hil_host.py` log synchronized RTT latency, compare PC vs. ESP32-S3 INT8 predictions side-by-side, and stream live BPW34 voltages straight into the browser dashboard. Direct hardware SPI between `ESP32-S3` and `Shrike Lite` is a straightforward next step using the shared 64-byte frame spec in `pc_sim/protocol.py`.

---

## Author & License

Built by **Harsh Patel** ([@Codewithharsh1326](https://github.com/Codewithharsh1326)). Released under the [MIT License](LICENSE).
