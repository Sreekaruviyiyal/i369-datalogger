"""Minimal Modbus-RTU frame helpers for the i369 logger.

The logger supports function 0x03 (read holding registers) and 0x10 (write
multiple registers). Every value is 32 bits, big-endian, occupying two
registers, either as an IEEE-754 float or as a signed 32-bit integer ("long").
"""
from __future__ import annotations

import struct


class ModbusError(Exception):
    pass


def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc


def with_crc(body: bytes) -> bytes:
    c = crc16(body)
    return body + bytes((c & 0xFF, c >> 8))


def check_crc(frame: bytes) -> bool:
    if len(frame) < 4:
        return False
    c = crc16(frame[:-2])
    return frame[-2] == (c & 0xFF) and frame[-1] == (c >> 8)


def read_request(address: int, start: int, count: int) -> bytes:
    return with_crc(struct.pack(">BBHH", address, 0x03, start, count))


def read_response_length(count: int) -> int:
    return 5 + 2 * count


def parse_read_response(frame: bytes, address: int, count: int) -> bytes:
    """Validate a 0x03 response and return the register payload bytes."""
    if len(frame) >= 5 and frame[1] & 0x80:
        raise ModbusError(f"device exception code {frame[2]}")
    if len(frame) != read_response_length(count):
        raise ModbusError(f"bad response length {len(frame)}")
    if not check_crc(frame):
        raise ModbusError("CRC error")
    if frame[0] != address or frame[1] != 0x03 or frame[2] != 2 * count:
        raise ModbusError("unexpected response header")
    return frame[3:-2]


def write_request(address: int, start: int, payload: bytes) -> bytes:
    if len(payload) % 2:
        raise ValueError("payload must be a whole number of registers")
    count = len(payload) // 2
    return with_crc(struct.pack(">BBHHB", address, 0x10, start, count, len(payload)) + payload)


WRITE_RESPONSE_LENGTH = 8


def parse_write_response(frame: bytes, address: int, start: int, count: int) -> None:
    if len(frame) >= 5 and frame[1] & 0x80:
        raise ModbusError(f"device exception code {frame[2]}")
    if len(frame) != WRITE_RESPONSE_LENGTH or not check_crc(frame):
        raise ModbusError("bad write response")
    a, fc, s, n = struct.unpack(">BBHH", frame[:6])
    if (a, fc, s, n) != (address, 0x10, start, count):
        raise ModbusError("unexpected write response")


def decode_floats(payload: bytes) -> list[float]:
    n = len(payload) // 4
    return list(struct.unpack(f">{n}f", payload[: 4 * n]))


def decode_longs(payload: bytes) -> list[int]:
    n = len(payload) // 4
    return list(struct.unpack(f">{n}i", payload[: 4 * n]))


def encode_float(value: float) -> bytes:
    return struct.pack(">f", value)


def encode_long(value: int) -> bytes:
    return struct.pack(">i", int(value))
