# Week 2: Vicharak Shrike Lite (ForgeFPGA SLG47910V + RP2040)

This directory holds the Week 2 FPGA RTL and RP2040 MicroPython bridge.

## Planned Contents

- `rtl/`: Verilog modules for Renesas Go Configure Software Hub targeting the SLG47910V (1,120 5-input LUTs, 32 kb BRAM):
  - BRAM inverse-cosine pre-distortion LUT initialized from `../hardware_exports/inv_cos_lut.mem`
  - Single-cycle hardware INT8 ReLU / threshold comparator
  - Internal SPI slave interface to the RP2040
- `rp2040/`: MicroPython scripts (managed via VS Code MicroPico or `mpremote`):
  - Startup bitstream loader (`shrike.flash("pre_distort.bin")`)
  - USB-CDC to internal SPI bridge forwarding 64-byte CRC-16 frames defined in `../pc_sim/protocol.py`
