# MicroPython Bridge for Vicharak Shrike Lite (RP2040 -> Renesas ForgeFPGA)
import sys
import time
import micropython
from machine import Pin, SPI

# Disable Ctrl-C (0x03) on USB-CDC so raw binary 6-bit phase bytes do not kill the bridge
micropython.kbd_intr(-1)

try:
    import shrike
except ImportError:
    shrike = None

BITSTREAM = "photonic_dpd_top.bin"

# Flash FPGA on boot if bitstream exists
if shrike is not None:
    try:
        shrike.flash(BITSTREAM)
        print("[RP2040] Flashed", BITSTREAM)
    except Exception as e:
        print("[RP2040] Flash skipped:", e)

# SPI0 on Shrike Lite RP2040 header (RP_IO18=SCK, RP_IO19=TX/MOSI, RP_IO16=RX/MISO, RP_IO17=CSn)
spi = SPI(0, baudrate=1_000_000, polarity=0, phase=0,
          sck=Pin(18), mosi=Pin(19), miso=Pin(16))
cs = Pin(17, Pin.OUT, value=1)


def crc8(buf):
    c = 0
    for b in buf:
        c ^= b
        for _ in range(8):
            c = ((c << 1) ^ 0x07) & 0xFF if (c & 0x80) else (c << 1) & 0xFF
    return c


def xfer_fpga(payload: bytes) -> bytes:
    rx = bytearray(len(payload))
    cs.value(0)
    spi.write_readinto(payload, rx)
    cs.value(1)
    return bytes(rx)


# Main framed USB-CDC <-> SPI bridge loop
stdin = sys.stdin.buffer
stdout = sys.stdout.buffer

while True:
    b0 = stdin.read(1)
    if not b0 or b0[0] != 0xAA:
        continue
    b1 = stdin.read(1)
    if not b1 or b1[0] != 0x55:
        continue
    length_b = stdin.read(1)
    if not length_b:
        continue
    n = length_b[0]
    payload = stdin.read(n)
    rx_crc = stdin.read(1)
    if not payload or not rx_crc or len(payload) != n:
        continue
    if crc8(payload) != rx_crc[0]:
        continue

    resp = xfer_fpga(payload)
    stdout.write(resp)
