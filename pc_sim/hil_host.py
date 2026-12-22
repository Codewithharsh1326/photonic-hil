"""Week 4 scaffold: USB-CDC Hardware-in-the-Loop (HIL) host bridge for Shrike Lite.

Supports `--loopback` mode for offline packet verification in Week 1, and full
pyserial USB-CDC framing once the RP2040 MicroPython bridge is flashed in Week 2.
"""

from __future__ import annotations

import argparse
import time
from typing import Optional

from protocol import FRAME_SIZE, HilPacket, MsgType, pack_phase_vector


class HilHostBridge:
    """Manages framed 64-byte USB-CDC transfers between the PyTorch simulator and Shrike Lite."""

    def __init__(
        self,
        port: str = "/dev/ttyACM0",
        baudrate: int = 115200,
        timeout: float = 0.5,
        loopback: bool = False,
    ) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.loopback = loopback
        self._seq = 0
        self._ser = None

    def open(self) -> None:
        if self.loopback:
            return
        import serial

        self._ser = serial.Serial(self.port, self.baudrate, timeout=self.timeout)
        self._ser.reset_input_buffer()
        self._ser.reset_output_buffer()

    def close(self) -> None:
        if self._ser is not None:
            self._ser.close()
            self._ser = None

    def __enter__(self) -> "HilHostBridge":
        self.open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def exchange_phase_frame(self, theta_q, phi_q) -> Optional[HilPacket]:
        """Sends a 64-byte PHASE_CMD frame and waits for a 64-byte response frame."""
        frame = pack_phase_vector(theta_q, phi_q, seq_id=self._seq)
        self._seq = (self._seq + 1) & 0xFF

        if self.loopback:
            return HilPacket.unpack(frame)

        assert self._ser is not None, "Call open() or use as a context manager first."
        self._ser.write(frame)
        self._ser.flush()
        rx = self._ser.read(FRAME_SIZE)
        if len(rx) != FRAME_SIZE:
            raise TimeoutError(f"Short read from {self.port}: {len(rx)}/{FRAME_SIZE} bytes")
        return HilPacket.unpack(rx)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="HIL USB-CDC Host Bridge")
    parser.add_argument("--port", type=str, default="/dev/ttyACM0", help="RP2040 USB-CDC port.")
    parser.add_argument("--baud", type=int, default=115200, help="Serial baudrate.")
    parser.add_argument(
        "--loopback",
        action="store_true",
        help="Run offline 64-byte CRC loopback benchmark without hardware attached.",
    )
    parser.add_argument("--frames", type=int, default=100, help="Number of test frames to send.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    theta_q = [i % 64 for i in range(28)]
    phi_q = [(i * 2) % 64 for i in range(28)]

    t0 = time.perf_counter()
    with HilHostBridge(port=args.port, baudrate=args.baud, loopback=args.loopback) as bridge:
        for _ in range(args.frames):
            pkt = bridge.exchange_phase_frame(theta_q, phi_q)
            assert pkt is not None and pkt.msg_type in (MsgType.PHASE_CMD, MsgType.ACK, MsgType.SPSA_BIAS)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    mode = "loopback" if args.loopback else args.port
    print(f"Verified {args.frames} x 64-byte CRC-16 frames ({mode}) in {elapsed_ms:.2f} ms")


if __name__ == "__main__":
    main()
