"""Fixed 64-byte binary framing protocol shared by PC (Python), RP2040 (MicroPython), and ESP32-S3 (C++).

Packet layout (64 bytes total, little-endian):
  Bytes  0..1  : Sync word (0xAA, 0x55)
  Byte   2     : Message type (MsgType enum)
  Byte   3     : Sequence ID (0..255 rolling counter)
  Bytes  4..59 : 56-byte payload (28 theta + 28 phi codes, or telemetry/activations)
  Bytes 60..61 : Flags / reserved (uint16)
  Bytes 62..63 : CRC-16/CCITT-FALSE over bytes 0..61
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import IntEnum
from typing import Sequence

FRAME_SIZE = 64
PAYLOAD_SIZE = 56
SYNC_BYTES = b"\xAA\x55"
_HEADER_FMT = "<2sBB"
_FOOTER_FMT = "<HH"


class MsgType(IntEnum):
    PHASE_CMD = 0x01       # PC or ESP32 -> Shrike: 56 phase codes (28 theta + 28 phi)
    ACT_FRAME = 0x02       # PC -> Shrike -> ESP32: quantized optical port activations
    SPSA_BIAS = 0x03       # ESP32 -> Shrike -> PC: 56 signed int8 phase bias offsets
    TELEMETRY = 0x04       # Board -> PC: status, ADC reading, or confidence score
    ACK = 0x06             # Generic acknowledgment


def crc16_ccitt(data: bytes, init: int = 0xFFFF) -> int:
    """Computes CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF, no reflection)."""
    crc = init
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


@dataclass(frozen=True)
class HilPacket:
    msg_type: MsgType
    seq_id: int
    payload: bytes
    flags: int = 0

    def pack(self) -> bytes:
        if len(self.payload) > PAYLOAD_SIZE:
            raise ValueError(f"Payload exceeds {PAYLOAD_SIZE} bytes: {len(self.payload)}")
        padded = self.payload.ljust(PAYLOAD_SIZE, b"\x00")
        body = struct.pack(_HEADER_FMT, SYNC_BYTES, int(self.msg_type), self.seq_id & 0xFF)
        body += padded
        body += struct.pack("<H", self.flags & 0xFFFF)
        crc = crc16_ccitt(body)
        return body + struct.pack("<H", crc)

    @classmethod
    def unpack(cls, frame: bytes) -> "HilPacket":
        if len(frame) != FRAME_SIZE:
            raise ValueError(f"Expected {FRAME_SIZE}-byte frame, got {len(frame)}")
        sync, msg_type, seq_id = struct.unpack_from(_HEADER_FMT, frame, 0)
        if sync != SYNC_BYTES:
            raise ValueError(f"Invalid sync header: {sync.hex()}")
        flags, rx_crc = struct.unpack_from(_FOOTER_FMT, frame, 60)
        calc_crc = crc16_ccitt(frame[:62])
        if rx_crc != calc_crc:
            raise ValueError(f"CRC mismatch: expected 0x{calc_crc:04X}, got 0x{rx_crc:04X}")
        payload = frame[4:60]
        return cls(msg_type=MsgType(msg_type), seq_id=seq_id, payload=payload, flags=flags)


def pack_phase_vector(theta_q: Sequence[int], phi_q: Sequence[int], seq_id: int = 0) -> bytes:
    """Packs 28 theta + 28 phi unsigned 8-bit phase codes into a 64-byte PHASE_CMD frame."""
    if len(theta_q) != 28 or len(phi_q) != 28:
        raise ValueError("Expected 28 theta and 28 phi codes for an 8x8 Clements MZI mesh")
    payload = bytes(int(v) & 0xFF for v in theta_q) + bytes(int(v) & 0xFF for v in phi_q)
    return HilPacket(msg_type=MsgType.PHASE_CMD, seq_id=seq_id, payload=payload).pack()
