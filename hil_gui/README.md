# Real-Time HIL Benchtop Dashboard (`hil_gui/`)

Express + WebSocket real-time darkroom instrumentation dashboard for the **8×8 Clements MZI Hybrid Photonic Accelerator**. Works standalone in built-in **`SIMULATOR`** mode and automatically switches to **`LIVE_HIL`** mode whenever `pc_sim/hil_host.py` streams live hardware frames.

## Features

- **Darkroom Benchtop UI:** Asymmetric hardware control rack, 4-KPI telemetry strip (Accuracy, RMS Phase Residual, RTT Latency, BPW34 Optical Voltage), and HiDPI Canvas 2D scientific renderers.
- **Interactive 8×8 Clements Waveguide Schematic:** Displays all 8 optical waveguides (`W0..W7`) and 28 MZIs across 8 alternating layers. Click any MZI block to inspect nominal $\theta / \phi$, 6-bit phase code, thermal drift, SPSA bias, and toggle a single-heater fault (`+0.55 rad`).
- **Closed-Loop SPSA Tuning & Presets:** Live sliders for thermal drift $\sigma$, neighbor crosstalk $\alpha$, and SPSA learning rate $\eta$, plus one-click presets (`Clean 96.7%`, `0.5 rad Crash`, `SPSA Lock-In`, `LUT Bypass`).
- **Live 64-Byte HIL Wire-Frame Inspector:** Color-coded hex dump matching `pc_sim/protocol.py` (`AA 55` sync, type/seq, 28 $\theta$ + 28 $\phi$ codes, flags, and CRC-16/CCITT).
- **Hardware Readout & Optical Link Scope:** Real-time softmax readout bars, event log, ForgeFPGA inverse-cosine LUT operating-point cursor, and HW-493 → Vishay BPW34 12-bit ADC oscilloscope with 3.3 V clamp indicator.
- **Session Capture:** Record live telemetry in the browser and export `photonic_hil_session_*.csv` or save PNG snapshots of the accuracy/SPSA trace.

---

## Quickstart

```bash
cd hil_gui
npm install
npm start
```

Open **`http://localhost:3000`**.

---

## Live Dual-USB Hardware Integration (`SIMULATOR` → `LIVE_HIL`)

`pc_sim/hil_host.py` automatically pushes each calibration step to `POST http://localhost:3000/api/telemetry`. On the first packet, `server.js` switches the UI to **`LIVE_HIL`** mode (and cleanly reverts to `SIMULATOR` if no packets arrive for >3 seconds).

### Telemetry JSON Schema (`POST /api/telemetry`)
```json
{
  "accuracy": 84.38,
  "rttMs": 28.0,
  "seqId": 240,
  "crcErrors": 0,
  "adcVolts": 1.387,
  "rmsResidual": 0.112,
  "thermalDrift": [0.0, "... (28 floats)"],
  "spsaBias": [0.0, "... (28 floats)"],
  "classProbs": [0.91, 0.04, 0.03, 0.02]
}
```
