# Week 3: Arduino Nano ESP32-S3 Readout & SPSA Calibration

This directory holds the Week 3 Arduino IDE 2.x firmware for the Arduino Nano ESP32-S3.

## Planned Contents

- Copy `../hardware_exports/readout_weights.h` into the sketch folder to deploy the trained INT8 readout classifier (`photonic_readout_argmax()`).
- Implement the closed-loop SPSA (Simultaneous Perturbation Stochastic Approximation) calibration routine, perturbing all 56 phase-bias offsets simultaneously with a random +/-1 vector so each gradient estimate takes 2 evaluations regardless of mesh size.
- Exchange 64-byte CRC-16 frames (`MsgType.SPSA_BIAS` and `MsgType.ACT_FRAME`) with the Shrike Lite over SPI.
- Optional single-channel physical optical link: read the Vishay BPW34 + LM358 TIA voltage via the ESP32-S3 12-bit ADC (clamped below 3.3 V).
