# Optical Transceiver Bring-Up Test (`test_ckt/`)

Standalone breadboard verification sketch (`sketch_dec26a/sketch_dec26a.ino`) and assembly photos used to validate the **HW-493 650 nm laser driver** and **Vishay BPW34 + LM358 transimpedance amplifier** before integrating the Vicharak Shrike Lite FPGA.

## What This Test Does

1. Drives the BC547 NPN base directly from Arduino Nano ESP32 **`D5` (`GPIO8`)** through a `1 kΩ` resistor, toggling the 650 nm laser ON and OFF every 200 ms.
2. Reads the LM358 Pin 1 output (powered safely from **`3V3`**) on **`A0` (`GPIO1`)** using 16-sample averaging.
3. Prints CSV rows (`Ambient_mV,LaserON_mV,Delta_mV`) at 115200 baud for Arduino IDE's Serial Monitor or Serial Plotter.

> **Important:** After verifying the optics with this sketch and moving the `1 kΩ` BC547 base resistor over to Shrike Lite **`FPGA_IO17`**, disconnect `D5` and upload `esp32_cal/esp32_spsa_cal/esp32_spsa_cal.ino` (which keeps `D5` in high-Z `INPUT` mode).

---

## Verified Bench Measurements

| Test Condition | `Ambient_mV` | `LaserON_mV` | `Delta_mV` | Observation |
| :--- | :---: | :---: | :---: | :--- |
| **Sensor Covered (Dark Floor)** | `0` | `0` | `0` | No DC offset or op-amp oscillation |
| **Ambient Room Light** | `47 – 62` | `47 – 62` | `0` | Quiet baseline noise floor |
| **Laser Aimed at BPW34** | `17 – 24` | `1890 – 1897` | **`+1870 – +1879`** | Crisp switching; hits LM358 3.3 V rail ceiling (~1.90 V) |

**Key Hardware Finding:** Because the LM358 is not rail-to-rail, its maximum output on a 3.3 V supply saturates at **~1.90 V**. For the live analog PWM HIL run, the `10 kΩ` feedback potentiometer was tuned so the illuminated reading stayed inside **`1.37 – 1.50 V`** (strictly linear, zero top-end clipping).
