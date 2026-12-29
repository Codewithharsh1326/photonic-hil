# Arduino Nano ESP32-S3: Optical Receiver & Quantized INT8 Readout

This directory contains the Arduino IDE 2.x firmware (`esp32_spsa_cal/esp32_spsa_cal.ino`) and auto-generated INT8 readout weights (`esp32_spsa_cal/readout_weights.h`) for the **Arduino Nano ESP32-S3 (`ABX00083`)**.

## Role in the Closed-Loop HIL System

1. **Live Physical Optical Readout (`A0` / `GPIO1`):**
   Samples the Vishay BPW34 PIN photodiode + LM358 transimpedance amplifier (TIA) + `1 kΩ / 0.22 µF` RC low-pass filter using the ESP32-S3's 12-bit ADC (`ADC_11db`, 16-sample averaging).
2. **On-Chip Quantized INT8 Linear Readout:**
   Executes integer dot-products (`int8_t READOUT_W[10][8]` + `int32_t READOUT_B[10]`) directly on the ESP32-S3 to classify incoming 8-mode optical vectors without floating-point matrix multiplies.
3. **Pin Contention Safety:**
   Explicitly sets `D5` (`GPIO8`) to high-impedance `INPUT` mode on boot so it can never fight `FPGA_IO17` on the BC547 laser driver base.

---

## USB-CDC Serial Protocol (115200 Baud, Newline-Terminated)

| Host Command (PC → ESP32-S3) | Response (ESP32-S3 → PC) | Description |
| :--- | :--- | :--- |
| `R\n` | `<millivolts>\n` (e.g., `1423`) | Returns 16-sample averaged BPW34 + LM358 voltage in mV |
| `I,v0,v1,v2,v3,v4,v5,v6,v7\n` | `<class_id>\n` (e.g., `0`..`9`) | Runs INT8 linear readout on 8 signed `int8` MZI activations |

You can test the firmware directly in Arduino IDE's **Serial Monitor** (115200 baud, Newline ending) by typing `R` and pressing Enter.

---

## Analog Front-End Wiring & Pre-Flight Multimeter Checks

Full schematic: [`../docs/images/optical_frontend_schematic.png`](../docs/images/optical_frontend_schematic.png) | Board pinout: [`../Pin_Layout/ABX00083-full-pinout.pdf`](../Pin_Layout/ABX00083-full-pinout.pdf)

- **Power LM358 from `3V3` (Pin 8 → `3V3`, Pin 4 → `GND`)** with a `10 µF` electrolytic decoupling cap across `3V3` and `GND` (stripe `-` to `GND`). This guarantees `V_out <= 1.9 V`, making it physically impossible to over-voltage the ESP32-S3 ADC.
- **BPW34 Orientation:** Anode (`+`, contact tab side) to `GND`; Cathode (`-`) to LM358 Pin 2 (`-`). If the voltage stays stuck at `0 mV`, flip the photodiode pins.
- **10 kΩ Potentiometer:** Connect the **wiper (middle)** and **one outer pin** between LM358 Pin 2 and Pin 1. Pre-set to **~5–6 kΩ** with a multimeter before powering on.
- **RC Low-Pass Filter:** Place a `1 kΩ` resistor from LM358 Pin 1 to Nano `A0`, and a `0.22 µF` capacitor from `A0` to `GND` (`f_c ≈ 723 Hz`) to smooth the ForgeFPGA's 12.2 kHz laser PWM into clean DC.

---

## Build & Upload (Arduino IDE 2.x)

1. Regenerate fresh weights if you retrained the PC model:
   ```bash
   cd pc_sim && python3 export_hw.py
   cp ../hardware_exports/readout_weights.h ../esp32_cal/esp32_spsa_cal/readout_weights.h
   ```
2. Open `esp32_cal/esp32_spsa_cal/esp32_spsa_cal.ino` in Arduino IDE 2.x.
3. Select **Board → Arduino ESP32 Boards → Arduino Nano ESP32** and your `/dev/ttyACM*` port.
4. Click **Upload**.

---

## Verified Hardware Results

- **Standalone Optical Verification (`test_ckt/`):** `0 mV` dark floor, `47–62 mV` ambient baseline, `1890–1897 mV` direct 650 nm laser peak on 3.3 V LM358.
- **Live 300-Step HIL Run:** Tracked real laser thermal droop smoothly from **`1.503 V` down to `1.371 V`** with zero ADC clipping, while matching PC-side predictions on `readout_weights.h` (`READOUT_W_SCALE = 0.03054079`).
