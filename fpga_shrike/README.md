# Vicharak Shrike Lite: ForgeFPGA (`SLG47910V`) RTL & RP2040 Bridge

This directory contains the synthesizable Verilog RTL for the **Renesas ForgeFPGA (SLG47910V)** (1,120 5-input LUTs, 32 kb BRAM), its Icarus Verilog testbench, the pre-compiled bitstream, and the **RP2040 MicroPython** USB-CDC ↔ SPI0 bridge.

## What Runs on the Shrike Lite

1. **64×8-bit Inverse-Cosine Pre-Distortion LUT (`photonic_dpd_top.v`):**
   Maps linear 6-bit intensity targets (`0..63`) to 8-bit pre-distorted phase drive values (`0xFF` down to `0x00`), canceling the natural $\cos^2(\theta/2)$ non-linearity of a Mach-Zehnder Interferometer.
2. **Single-Cycle Hardware INT8 ReLU / Threshold Block:**
   When SPI bit 7 is set (`Mode 1`), the FPGA checks the MSB sign bit in a single clock cycle and clamps negative activations to `0`.
3. **Deterministic 12.2 kHz Laser PWM (`FPGA_IO17`):**
   A 12-bit prescaled counter (`pwm_cnt[11:4] < pwm_duty`, ~12.2 kHz at 50 MHz) modulates the external HW-493 650 nm laser diode through a BC547 NPN switch.
4. **RP2040 USB-to-SPI Bridge (`rp2040/main.py`):**
   Flashes `photonic_dpd_top.bin` to the ForgeFPGA on boot via `shrike.flash()`, parses CRC-8 framed USB-CDC packets (`[0xAA, 0x55, LEN, PAYLOAD..., CRC8]`), and clocks them into the FPGA over SPI0 at 1 MHz.

---

## Renesas ForgeFPGA (`SLG47910V`) Verilog Pad Rules

The SLG47910V does **not** support standard bidirectional `inout` pins. Renesas Go Configure Software Hub (Yosys-based) requires explicit attributes and active-high output-enable signals:

- `(* top *)`: Marks the top-level module (`photonic_dpd_top`).
- `(* iopad_external_pin, clkbuf_inhibit *) input clk` paired with `(* iopad_external_pin *) output clk_en = 1'b1`: Routes the clock without inserting an unsupported global clock buffer.
- `(* iopad_external_pin *)`: Required on every external top-level pad.
- **Explicit `*_en` Output Enables:** Every output port (`spi_miso`, `laser_pwm`, `led`) requires a companion `*_en` port. For SPI, `assign spi_miso_en = ~spi_cs_n;` cleanly tri-states MISO when deselected.

---

## Verified Pin Mapping (Shrike Lite)

Reference diagram: [`../Pin_Layout/image.png`](../Pin_Layout/image.png)

| Verilog Port | ForgeFPGA Pin | Connected To | Function |
| :--- | :---: | :--- | :--- |
| `clk` / `clk_en` | Internal OSC / `FPGA_IO00` | On-chip clock | 50 MHz system clock |
| `spi_sck` | `FPGA_IO01` | RP2040 `RP_IO18` (SPI0 SCK) | SPI Mode 0 clock (1 MHz) |
| `spi_mosi` | `FPGA_IO02` | RP2040 `RP_IO19` (SPI0 TX) | Master-Out Slave-In |
| `spi_miso` / `spi_miso_en` | `FPGA_IO07` | RP2040 `RP_IO16` (SPI0 RX) | Master-In Slave-Out |
| `spi_cs_n` | `FPGA_IO18` | RP2040 `RP_IO17` (SPI0 CSn) | Active-low chip select |
| `laser_pwm` / `laser_pwm_en` | `FPGA_IO17` | `1 kΩ` → BC547 Base | 12.2 kHz laser PWM TX |
| `led` / `led_en` | `FPGA_IO16` | On-board FPGA LED | Heartbeat (~1.5 Hz) |
| `GND` | Any `GND` pin | Breadboard Common `GND` | Shared reference with Nano ESP32 |

### SPI Command Byte Format (Mode 0: CPOL=0, CPHA=0)
- **Bit 7 = `0` (Mode 0 — DPD LUT + Laser PWM):** Bits `[5:0]` index the 64-entry inverse-cosine LUT, update `pwm_duty`, and return the 8-bit pre-distorted value on MISO.
- **Bit 7 = `1` (Mode 1 — Hardware ReLU):** Bits `[6:0]` pass through a single-cycle sign check (`0` if negative, positive value otherwise).

---

## Simulation, Synthesis & Flashing

### 1. Pre-Synthesis Simulation (Icarus Verilog)
```bash
cd fpga_shrike/rtl
iverilog -o sim.vvp photonic_dpd_top.v tb_photonic_dpd.v
vvp sim.vvp
gtkwave tb_photonic_dpd.vcd   # Optional waveform viewer
```

### 2. Synthesis (Renesas Go Configure Software Hub)
1. Open `GPLauncher` and target **SLG47910V**.
2. Import `fpga_shrike/rtl/photonic_dpd_top.v`.
3. Map the external pins using the table above (**ensure `spi_cs_n` is mapped to `FPGA_IO18`**).
4. Run synthesis and export `photonic_dpd_top.bin`. *(A ready-to-flash `.bin` is already included in `fpga_shrike/rtl/photonic_dpd_top.bin`.)*

### 3. Flash RP2040 MicroPython Bridge
```bash
mpremote cp fpga_shrike/rtl/photonic_dpd_top.bin :photonic_dpd_top.bin
mpremote cp fpga_shrike/rp2040/main.py :main.py
mpremote reset
```

---

## Verified Hardware Results & Critical Fix

- **Binary `0x03` (`Ctrl-C`) Fix:** `rp2040/main.py` calls `micropython.kbd_intr(-1)` on startup. Without this line, any quantized phase byte equal to `3` triggers a MicroPython keyboard interrupt and freezes USB transfers for 6–14 seconds. With it enabled, 300+ consecutive frames complete at **25–30 ms RTT** with zero stalls.
- **PWM Frequency Tuning:** Slowing `pwm_cnt` from 8 bits (~195 kHz) to 12 bits (~12.2 kHz) eliminated transistor/LM358 attenuation and stabilized the BPW34 optical readout from erratic `0.03–0.16 V` aliasing to a smooth `1.37–1.50 V` linear trace.
