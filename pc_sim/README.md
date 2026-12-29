# PC Photonic Physics Simulator, QAT Trainer & Dual-USB HIL Host (`pc_sim/`)

Pure PyTorch + CUDA simulation and Hardware-in-the-Loop (HIL) control stack for the **8×8 Clements Mach-Zehnder Interferometer (MZI) Mesh**. Written without fragile external photonics dependencies so it runs cleanly on modern CUDA toolkits (tested on Ubuntu 24.04 LTS, PyTorch 2.15, CUDA 13.2, RTX 5070 Ti).

## Files Overview

| Script | Purpose |
| :--- | :--- |
| `mzi_mesh.py` | Differentiable 8×8 Clements MZI mesh (28 MZIs across 8 alternating layers), 6-bit $\cos^2(\theta/2)$ Straight-Through Estimator (STE) quantizer, Gaussian thermal drift, and nearest-neighbor crosstalk (`crosstalk_alpha`). |
| `train_qat.py` | Projects MNIST (`28×28`) to 8 PCA optical modes, trains `HybridPhotonicNet` with 6-bit QAT for 20 epochs, sweeps thermal drift from `0.0` to `0.5 rad`, and saves `hardware_exports/trained_model.pt` and `hardware_exports/drift_curve.png`. |
| `export_hw.py` | Exports the 64×8-bit inverse-cosine LUT (`inv_cos_lut.mem`), INT8 quantized readout weights (`readout_weights.h`), and 32 golden test vectors (`test_inputs.npy`, `test_mzi_out.npy`, `test_vectors.json`). |
| `hil_host.py` | Dual-USB closed-loop SPSA calibration host connecting the PC to both the Shrike Lite (`--shrike-port`) and Arduino Nano ESP32-S3 (`--esp-port`), coupling live BPW34 voltage into MZI Mode 0 (`--optical-feedback`) and pushing 20 Hz telemetry to `hil_gui/`. |
| `protocol.py` | Shared 64-byte little-endian binary HIL frame spec with `0xAA 0x55` sync word and CRC-16/CCITT-FALSE checksum. |

---

## Why Floored SPSA Is Used (`hil_host.py`)

An 8×8 Clements mesh has **28 MZIs**. Standard coordinate descent requires 56+ evaluations per step, whereas **Simultaneous Perturbation Stochastic Approximation (SPSA)** perturbs all 28 phases simultaneously with a random $\pm 1$ vector and estimates the gradient in just **2 evaluations per step**:

$$\hat{g}_k = \frac{\mathcal{L}(\mathbf{b}_k + c_k \boldsymbol{\Delta}_k) - \mathcal{L}(\mathbf{b}_k - c_k \boldsymbol{\Delta}_k)}{2 c_k \boldsymbol{\Delta}_k}$$

Because the optical phase shifters are quantized to **6 bits** (`~0.05 rad` nominal bin width), letting $c_k$ decay too far causes both $+c_k$ and $-c_k$ to round into the same bin (`loss_plus == loss_minus`), stalling recovery around ~53%. Flooring the gains:

```python
ak = max(0.35 / (k ** 0.35), 0.05)
ck = max(0.20 / (k ** 0.101), 0.12)
```

guarantees every perturbation crosses at least two quantization bins and reliably recovers accuracy from **21.88% to 84.38% peak (81.25% at step 300)**.

---

## Commands

```bash
cd pc_sim

# 1. Verify GPU / MZI forward pass
python3 mzi_mesh.py

# 2. Train 6-bit QAT model & plot drift curve
python3 train_qat.py

# 3. Export FPGA LUT & ESP32 INT8 weights
python3 export_hw.py

# 4. Run offline SPSA recovery (no hardware required)
python3 hil_host.py --drift 0.35 --steps 300

# 5. Run live Dual-USB HIL closed loop with physical optical feedback
python3 hil_host.py \
  --shrike-port /dev/ttyACM0 \
  --esp-port /dev/ttyACM1 \
  --drift 0.35 \
  --steps 300 \
  --optical-feedback
```

---

## Summary of Verified Results

- **4-Class MNIST 6-bit QAT Baseline (`results/drift_sweep.csv`):** **96.75%** clean → **88.02%** with $\alpha = 0.02$ crosstalk → **42.93% ± 3.93%** at `0.50 rad` drift + crosstalk.
- **10-Class Dual-USB Live HIL Recovery (`hardware_exports/hil_recovery.png`):** **21.88%** drifted (`0.35 rad`) → **84.38%** peak / **81.25%** final at Step 300 with **~25–30 ms RTT** and live physical BPW34 optical feedback (`1.503 V → 1.371 V`).
