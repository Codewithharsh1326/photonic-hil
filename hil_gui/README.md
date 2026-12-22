# Real-Time HIL Benchtop Dashboard (`hil_gui/`)

Express + WebSocket real-time instrumentation dashboard for the 8x8 Clements MZI Hybrid Photonic Accelerator.

## Features

- **Darkroom Benchtop UI:** Asymmetric hardware control rack + 4-KPI telemetry strip + HiDPI Canvas 2D scientific renderers (`Space Grotesk` + `IBM Plex Mono`).
- **Interactive 8x8 Clements Waveguide Schematic:** Displays all 8 optical waveguides (`W0..W7`) and 28 MZIs across 8 alternating layers. Click any MZI block to inspect nominal $\theta / \phi$, 6-bit phase code, thermal drift, SPSA bias, and toggle a single-heater fault (`+0.55 rad`).
- **Closed-Loop SPSA Tuning & Presets:** Live sliders for thermal drift $\sigma$, neighbor crosstalk $\alpha$, and SPSA learning rate $\eta$, plus one-click presets (`Clean 96.7%`, `0.5 rad Crash`, `SPSA Lock-In`, `LUT Bypass`).
- **Live 64-Byte HIL Wire Frame Inspector:** Color-coded real-time hex dump matching `pc_sim/protocol.py` (`AA 55` sync, type/seq, 28 $\theta$ + 28 $\phi$ codes, flags, and CRC-16/CCITT).
- **ESP32-S3 INT8 Readout & Optical Link Scope:** Real-time 4-class softmax readout bars, instrument event log, ForgeFPGA BRAM LUT live operating-point cursor, and KY-008 -> BPW34 12-bit ADC oscilloscope with 3.3 V clamp band.
- **Session Capture:** Record live telemetry directly in the browser and export `photonic_hil_session_*.csv` or save a PNG snapshot of the accuracy/SPSA trace.

## Quickstart

```bash
cd hil_gui
npm install
npm start
```

Open `http://localhost:3000`.

## Week 4 Live Hardware Hookup

Push live hardware telemetry from `pc_sim/hil_host.py` to `POST http://localhost:3000/api/telemetry` to automatically switch the dashboard from `SIMULATOR` to `LIVE_HIL` mode:

```python
import json, urllib.request

payload = json.dumps({
    "accuracy": 94.5,
    "rttMs": 2.05,
    "seqId": 18,
    "crcErrors": 0,
    "adcVolts": 2.14,
    "rmsResidual": 0.055,
    "thermalDrift": [0.0] * 28,
    "spsaBias": [0.0] * 28,
    "classProbs": [0.94, 0.02, 0.02, 0.02],
}).encode("utf-8")

req = urllib.request.Request(
    "http://localhost:3000/api/telemetry",
    data=payload,
    headers={"Content-Type": "application/json"},
)
urllib.request.urlopen(req, timeout=0.2)
```
