"""i369 device drivers: Modbus-RTU polling and high-speed active upload.

Raw values are the logger's own measurement values (float registers). The
software calibration maps these raw values to engineering units.
"""
from __future__ import annotations

import struct
import time
from typing import Protocol

from . import modbus as mb
from . import registers as R


class SerialLike(Protocol):
    timeout: float | None

    def write(self, data: bytes) -> int: ...
    def read(self, size: int = 1) -> bytes: ...
    def reset_input_buffer(self) -> None: ...
    def close(self) -> None: ...
    @property
    def in_waiting(self) -> int: ...


class DeviceError(Exception):
    pass


USB_HINTS = ("485", "FTDI", "FT232", "CH340", "CH341", "CH343", "CH9102", "CP210", "PL2303", "USB")
NOT_ADAPTER_HINTS = ("BLUETOOTH", "BTHENUM", "MODEM", "INTEL(R) ACTIVE MANAGEMENT", "AMT SOL")


def port_rank(description: str, hwid: str = "") -> int:
    """0 = USB serial adapter, 1 = other, 2 = Bluetooth/modem links (never the logger)."""
    text = f"{description} {hwid}".upper()
    if any(k in text for k in NOT_ADAPTER_HINTS):
        return 2
    if any(k in text for k in USB_HINTS) or "VID:PID" in text or "VID_" in text:
        return 0
    return 1


def is_usb_port(description: str, hwid: str = "") -> bool:
    return port_rank(description, hwid) == 0


def list_ports() -> list[tuple[str, str]]:
    """(device, description) for each serial port: USB adapters first, Bluetooth links last."""
    try:
        from serial.tools import list_ports as lp
    except ImportError:  # pragma: no cover
        return []
    ranked = []
    for p in lp.comports():
        desc = p.description or p.device
        num = "".join(ch for ch in p.device if ch.isdigit())
        ranked.append(((port_rank(desc, p.hwid or ""), int(num) if num else 0, p.device), (p.device, desc)))
    ranked.sort(key=lambda r: r[0])
    return [r[1] for r in ranked]


class PortError(ConnectionError):
    """A serial port problem, with a message that tells the user what to do."""


def port_error_message(port: str, exc: BaseException, available: list[tuple[str, str]] | None = None) -> str:
    text = str(exc)
    avail = available if available is not None else list_ports()
    names = ", ".join(f"{d} ({desc})" for d, desc in avail) or "none"
    if isinstance(exc, FileNotFoundError) or "FileNotFoundError" in text or "could not find" in text.lower() \
            or "No such file" in text:
        return (f"{port} is not on this computer right now.\n\n"
                f"Ports found: {names}.\n\n"
                "Choose the USB-RS485 adapter's port from the list (press ↻ to rescan). If it is not listed, "
                "unplug and replug the adapter, then check Device Manager › Ports (COM & LPT). "
                "If the adapter shows a yellow warning there, install its driver (CH340, CP210x, FTDI or PL2303).")
    if isinstance(exc, PermissionError) or "PermissionError" in text or "Access is denied" in text:
        return (f"{port} is in use by another program.\n\n"
                "Close other software that uses the logger or the port (another copy of this app, a terminal "
                "or Modbus tool), then press Connect again.")
    return f"Could not open {port}: {text}"


def open_serial(port: str, baud: int, stop_bits: int = 1, timeout: float = 0.2):
    import serial

    try:
        ser = serial.Serial(port=port, baudrate=baud, bytesize=8, parity="N",
                            stopbits=serial.STOPBITS_TWO if stop_bits == 2 else serial.STOPBITS_ONE,
                            timeout=timeout, write_timeout=1.0)
    except (serial.SerialException, OSError) as e:
        raise PortError(port_error_message(port, e)) from e
    try:  # Linux only; Windows latency is set in the adapter driver
        ser.set_low_latency_mode(True)
    except Exception:
        pass
    return ser


class ModbusDevice:
    """Talks Modbus-RTU to the logger over a serial port (USB-RS485)."""

    def __init__(self, ser: SerialLike, address: int = 1, channels: int = 9):
        self.ser = ser
        self.address = address
        self.channels = channels
        self.errors = 0
        self.last_error = ""
        self.port_failed = False  # the port itself failed (not just no reply)
        self._last_io = 0.0
        self.retries = 2  # for parameter reads/writes and commands (not live polling)

    # -- low level ------------------------------------------------------
    def _gap(self) -> float:
        """Modbus needs 3.5 silent characters between frames; at least 2 ms so the logger can recover."""
        baud = getattr(self.ser, "baudrate", 19200) or 19200
        return max(0.002, 3.5 * 11 / float(baud))

    def _transact(self, req: bytes, resp_len: int) -> bytes:
        wait = self._last_io + self._gap() - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            return self._transact_once(req, resp_len)
        finally:
            self._last_io = time.monotonic()

    def _retry(self, fn):
        last = None
        for attempt in range(self.retries + 1):
            try:
                return fn()
            except (DeviceError, mb.ModbusError) as e:
                if self.port_failed:
                    raise
                last = e
                time.sleep(0.02 * (attempt + 1))
        raise last

    def _transact_once(self, req: bytes, resp_len: int) -> bytes:
        try:
            self.ser.reset_input_buffer()
            self.ser.write(req)
        except Exception as e:  # serial.SerialTimeoutException, SerialException, OSError
            self.errors += 1
            self.port_failed = True
            if "timeout" in str(e).lower():
                raise DeviceError("the port did not accept data (write timeout). This is usually not the "
                                  "USB-RS485 adapter, for example a Bluetooth serial port.") from e
            raise DeviceError(f"port error: {e}") from e
        data = self._read_exact(5)
        if len(data) == 5 and data[1] & 0x80:
            raise mb.ModbusError(f"device exception {data[2]}")
        data += self._read_exact(resp_len - len(data))
        if len(data) != resp_len:
            self.errors += 1
            raise DeviceError("no reply from logger (check port, baud rate and address)")
        return data

    def _read_exact(self, n: int) -> bytes:
        buf = b""
        deadline = time.monotonic() + max(0.05, (self.ser.timeout or 0.2))
        while len(buf) < n and time.monotonic() < deadline:
            chunk = self.ser.read(n - len(buf))
            if chunk:
                buf += chunk
        return buf

    def read_registers(self, start: int, count: int) -> bytes:
        frame = self._transact(mb.read_request(self.address, start, count), mb.read_response_length(count))
        try:
            return mb.parse_read_response(frame, self.address, count)
        except mb.ModbusError:
            self.errors += 1
            raise

    def write_registers(self, start: int, payload: bytes) -> None:
        frame = self._transact(mb.write_request(self.address, start, payload), mb.WRITE_RESPONSE_LENGTH)
        mb.parse_write_response(frame, self.address, start, len(payload) // 2)

    # -- values ---------------------------------------------------------
    def read_raw(self) -> list[float]:
        payload = self.read_registers(R.MEASURE_FLOAT_BASE, 2 * self.channels)
        return mb.decode_floats(payload)

    def read_param(self, float_address: int) -> float:
        return self._retry(lambda: mb.decode_floats(self.read_registers(float_address, 2))[0])

    def write_param(self, float_address: int, value: float) -> None:
        self._retry(lambda: self.write_registers(float_address, mb.encode_float(value)))

    def read_channel_params(self, channel: int) -> dict[int, float]:
        """Channel scaling block (zero point .. sensor range), read in long mode."""
        start = R.channel_param_long_address(channel, 0)
        longs = self._retry(lambda: mb.decode_longs(self.read_registers(start, R.CH_BLOCK_LEN)))
        out = {2 * i: float(v) for i, v in enumerate(longs)}
        out[R.CH_SENSITIVITY] /= R.SENSITIVITY_LONG_SCALE
        return out

    def write_long_param(self, long_address: int, value: int) -> None:
        self._retry(lambda: self.write_registers(long_address, mb.encode_long(int(value))))

    def digital_calibrate(self, channel: int, sensitivity_mvv: float, sensor_range: int,
                          hw_full: int | None = None, hw_zero: int | None = None) -> None:
        """Manual section 6.5: write sensitivity, then sensor range, then command 20+n.

        hw_full / hw_zero optionally restore the channel's hardware reference first
        (digital calibration has nothing to scale from while hardware full is 0).
        """
        if hw_zero is not None:
            self.write_long_param(R.channel_param_long_address(channel, R.CH_HW_ZERO), int(hw_zero))
        if hw_full is not None:
            self.write_long_param(R.channel_param_long_address(channel, R.CH_HW_FULL), int(hw_full))
        self.write_long_param(R.channel_param_long_address(channel, R.CH_SENSITIVITY),
                              round(sensitivity_mvv * R.SENSITIVITY_LONG_SCALE))
        self.write_long_param(R.channel_param_long_address(channel, R.CH_SENSOR_RANGE), int(sensor_range))
        self.command(R.CMD_DIGITAL_CAL_BASE + channel)

    def command(self, code: int) -> None:
        self._retry(lambda: self.write_registers(R.COMMAND, mb.encode_long(code)))

    def zero(self, channel: int | None = None) -> None:
        self.command(R.CMD_ZERO_ALL if channel is None else R.CMD_ZERO_BASE + channel)

    def factory_reset(self) -> None:
        self.command(R.CMD_FACTORY_RESET)

    def ping(self) -> bool:
        try:
            self.read_param(R.DECIMALS)
            self.last_error = ""
            return True
        except (DeviceError, mb.ModbusError) as e:
            self.last_error = str(e)
            return False

    def detect_channels(self, reads: int = 5) -> int:
        """Guess the variant: modules whose 3 channels read exactly 0 every time are absent."""
        old = self.channels
        self.channels = R.MAX_CHANNELS
        try:
            seen = [False] * R.MAX_CHANNELS
            for _ in range(reads):
                for i, v in enumerate(self.read_raw()):
                    if v != 0.0:
                        seen[i] = True
                time.sleep(0.02)
        finally:
            self.channels = old
        modules = 0
        for m in range(3):
            if any(seen[3 * m: 3 * m + 3]):
                modules = m + 1
        return max(1, modules) * R.CHANNELS_PER_MODULE

    # -- acquisition API -------------------------------------------------
    def read_samples(self) -> list[tuple[float, list[float]]]:
        return [(time.monotonic(), self.read_raw())]

    def close(self) -> None:
        try:
            self.ser.close()
        except Exception:
            pass


class ActiveUploadParser:
    """Parses 32-bit active-upload frames: 9 x int32 big-endian + 1 byte additive checksum."""

    FRAME = 37

    def __init__(self, decimals: int = 0):
        self.scale = 10.0 ** -decimals
        self.buf = bytearray()
        self.bad = 0

    @staticmethod
    def frame_ok(fr: bytes) -> bool:
        return (sum(fr[:36]) & 0xFF) == fr[36]

    def feed(self, data: bytes) -> list[list[float]]:
        self.buf += data
        out = []
        F = self.FRAME
        while len(self.buf) >= F:
            fr = bytes(self.buf[:F])
            if self.frame_ok(fr):
                vals = struct.unpack(">9i", fr[:36])
                out.append([v * self.scale for v in vals])
                del self.buf[:F]
            else:
                del self.buf[0]
                self.bad += 1
        return out


class StreamDevice(ModbusDevice):
    """High-speed mode: the logger streams 32-bit frames at the send interval."""

    def __init__(self, ser: SerialLike, address: int = 1, channels: int = 9, interval_s: float = 0.01):
        super().__init__(ser, address, channels)
        self.interval_s = max(0.001, interval_s)
        self.parser: ActiveUploadParser | None = None
        self.streaming = False
        self._t_next = 0.0

    def start_stream(self) -> None:
        decimals = int(round(self.read_param(R.DECIMALS)))
        self.write_param(R.SEND_INTERVAL, self.interval_s)
        self.write_param(R.RS485_MODE, R.MODE_UPLOAD_32)
        self.parser = ActiveUploadParser(decimals)
        self.ser.reset_input_buffer()
        self.streaming = True
        self._t_next = time.monotonic()

    def stop_stream(self) -> None:
        if not self.streaming:
            return
        self.streaming = False
        # The logger keeps streaming, so retry the mode write a few times.
        for _ in range(5):
            try:
                self.write_param(R.RS485_MODE, R.MODE_MODBUS)
                return
            except (DeviceError, mb.ModbusError):
                time.sleep(0.05)

    def run_command(self, fn):
        """Pause the stream, run a Modbus command, resume."""
        was = self.streaming
        if was:
            self.stop_stream()
        try:
            return fn()
        finally:
            if was:
                self.start_stream()

    def read_samples(self) -> list[tuple[float, list[float]]]:
        if not self.streaming:
            return super().read_samples()
        n = getattr(self.ser, "in_waiting", 0) or 1
        frames = self.parser.feed(self.ser.read(n))
        out = []
        now = time.monotonic()
        for f in frames:
            # device-paced timestamps, re-synced if they drift behind arrival time
            if self._t_next > now or now - self._t_next > 0.5:
                self._t_next = now
            out.append((self._t_next, f[: self.channels]))
            self._t_next += self.interval_s
        return out

    def close(self) -> None:
        try:
            self.stop_stream()
        finally:
            super().close()
