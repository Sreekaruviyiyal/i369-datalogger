"""A software i369 logger that answers Modbus-RTU and active-upload exactly
like the hardware. Used for demos, development and tests."""
from __future__ import annotations

import math
import random
import struct
import threading
import time

from . import modbus as mb
from . import registers as R


class FakeI369Serial:
    def __init__(self, address: int = 1, channels: int = 9, noise: float = 0.0005, seed: int | None = None):
        self.address = address
        self.channels = channels
        self.timeout = 0.2
        self.noise = noise
        self.rng = random.Random(seed)
        self.t0 = time.monotonic()
        self.regs: dict[int, float] = {
            R.DECIMALS: 3, R.SEND_INTERVAL: 0.01, R.RS485_MODE: R.MODE_MODBUS,
            R.ZERO_RANGE: 10, R.STABILITY_RANGE: 2, R.ZERO_TRACKING: 2,
            R.FILTER_MODE: 1, R.FILTER_COEFF: 8, R.RS485_BAUD: 6,
        }
        self.long_regs: dict[int, int] = {R.CAL_WEIGHT: 0}
        for ch in range(1, R.MAX_CHANNELS + 1):
            for off, v in ((R.CH_ZERO_POINT, 1000), (R.CH_COEFFICIENT, 50000), (R.CH_SENSITIVITY, 20000),
                           (R.CH_HW_FULL, 0), (R.CH_HW_ZERO, 0), (R.CH_SENSOR_RANGE, 10000)):
                self.long_regs[R.channel_param_long_address(ch, off)] = v
        self.offsets = [0.0] * R.MAX_CHANNELS
        self.signal_override: list[float] | None = None
        self.commands: list[int] = []
        self._out = bytearray()
        self._lock = threading.Lock()
        self._next_frame = 0.0
        self.closed = False

    # -- signal model: mV/V-like readings ------------------------------
    def signal(self, ch: int, t: float) -> float:
        if ch >= self.channels:
            return 0.0
        if self.signal_override is not None:
            return self.signal_override[ch] - self.offsets[ch]
        amp = 0.4 + 0.2 * ch
        f = 0.05 + 0.03 * ch
        v = 1.0 + amp * math.sin(2 * math.pi * f * t + ch) + 0.1 * ch
        return v + self.rng.gauss(0, self.noise) - self.offsets[ch]

    def values(self) -> list[float]:
        """Logger readings (counts / 100) for an mV/V-like signal."""
        t = time.monotonic() - self.t0
        k = R.DEFAULT_COUNTS_PER_MVV / R.COUNTS_PER_READING
        return [self.signal(i, t) * k for i in range(R.MAX_CHANNELS)]

    # -- serial API -----------------------------------------------------
    @property
    def in_waiting(self) -> int:
        self._pump_stream()
        return len(self._out)

    def reset_input_buffer(self) -> None:
        with self._lock:
            self._out.clear()

    def close(self) -> None:
        self.closed = True

    def write(self, data: bytes) -> int:
        reply = self._handle(bytes(data))
        if reply:
            with self._lock:
                self._out += reply
        return len(data)

    def read(self, size: int = 1) -> bytes:
        self._pump_stream()
        with self._lock:
            if not self._out and self.streaming:
                pass
            chunk = bytes(self._out[:size])
            del self._out[:size]
        if not chunk:
            time.sleep(0.0005)
        return chunk

    @property
    def streaming(self) -> bool:
        return int(self.regs.get(R.RS485_MODE, 0)) == R.MODE_UPLOAD_32

    def _pump_stream(self) -> None:
        if not self.streaming:
            return
        now = time.monotonic()
        iv = max(0.001, float(self.regs[R.SEND_INTERVAL]))
        if self._next_frame == 0.0 or now - self._next_frame > 1.0:
            self._next_frame = now
        dec = int(self.regs[R.DECIMALS])
        with self._lock:
            while self._next_frame <= now:
                vals = [int(round(v * 10 ** dec)) for v in self.values()]
                body = struct.pack(">9i", *vals)
                self._out += body + bytes([sum(body) & 0xFF])
                self._next_frame += iv

    # -- Modbus handling --------------------------------------------------
    def _handle(self, req: bytes) -> bytes:
        if len(req) < 8 or not mb.check_crc(req) or req[0] != self.address:
            return b""
        fc = req[1]
        start, count = struct.unpack(">HH", req[2:6])
        if fc == 0x03:
            payload = b""
            for i in range(count // 2):
                payload += self._read_value(start + 2 * i)
            return mb.with_crc(bytes([self.address, 0x03, len(payload)]) + payload)
        if fc == 0x10:
            data = req[7:7 + req[6]]
            for i in range(count // 2):
                self._write_value(start + 2 * i, data[4 * i: 4 * i + 4])
            return mb.with_crc(struct.pack(">BBHH", self.address, 0x10, start, count))
        return mb.with_crc(bytes([self.address, fc | 0x80, 1]))

    def _read_value(self, addr: int) -> bytes:
        if R.MEASURE_FLOAT_BASE <= addr < R.MEASURE_FLOAT_BASE + 18:
            return mb.encode_float(self.values()[(addr - R.MEASURE_FLOAT_BASE) // 2])
        if R.MEASURE_LONG_BASE <= addr < R.MEASURE_LONG_BASE + 18:
            dec = int(self.regs[R.DECIMALS])
            return mb.encode_long(round(self.values()[(addr - R.MEASURE_LONG_BASE) // 2] * 10 ** dec))
        if addr in self.long_regs:
            return mb.encode_long(self.long_regs[addr])
        return mb.encode_float(float(self.regs.get(addr, 0.0)))

    def _write_value(self, addr: int, raw: bytes) -> None:
        if addr == R.COMMAND:
            code = struct.unpack(">i", raw)[0]
            self.commands.append(code)
            vals = self.values()
            if 1 <= code <= 9:
                self.offsets[code - 1] += vals[code - 1] / (R.DEFAULT_COUNTS_PER_MVV / R.COUNTS_PER_READING)
            elif code == R.CMD_ZERO_ALL:
                for i in range(self.channels):
                    self.offsets[i] += vals[i] / (R.DEFAULT_COUNTS_PER_MVV / R.COUNTS_PER_READING)
            elif 51 <= code <= 69 and code % 10:
                ch = code % 10
                off = R.CH_HW_ZERO if code < 60 else R.CH_HW_FULL
                self.long_regs[R.channel_param_long_address(ch, off)] = round(vals[ch - 1] * R.COUNTS_PER_READING)
            elif code == R.CMD_FACTORY_RESET:
                self.offsets = [0.0] * R.MAX_CHANNELS
            return
        if addr in self.long_regs:
            self.long_regs[addr] = struct.unpack(">i", raw)[0]
            return
        self.regs[addr] = struct.unpack(">f", raw)[0]
        if addr == R.RS485_MODE:
            self._next_frame = 0.0
