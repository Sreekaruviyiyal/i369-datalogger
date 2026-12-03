"""Background acquisition thread with a command queue and auto-reconnect."""
from __future__ import annotations

import collections
import concurrent.futures as cf
import queue
import threading
import time
from typing import Callable

from . import modbus as mb
from .device import DeviceError, ModbusDevice, StreamDevice

Sample = tuple[float, float, list[float]]  # (elapsed s, wall clock, raw values)


class Acquisition:
    def __init__(self, device_factory: Callable[[], ModbusDevice], rate_hz: float,
                 stream: bool = False, max_buffer: int = 200_000):
        self.device_factory = device_factory
        self.rate_hz = rate_hz
        self.stream = stream
        self.samples: collections.deque[Sample] = collections.deque(maxlen=max_buffer)
        self.device: ModbusDevice | None = None
        self.errors = 0
        self.last_error = ""
        self.connected = False
        self.reconnects = 0
        self._cmds: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._t0_mono = 0.0
        self._t0_wall = 0.0

    # -- control --------------------------------------------------------
    def start(self) -> None:
        self.device = self.device_factory()
        self._configure()
        self.connected = True
        self._t0_mono = time.monotonic()
        self._t0_wall = time.time()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="i369-acquisition", daemon=True)
        self._thread.start()

    def _configure(self) -> None:
        if isinstance(self.device, StreamDevice) and self.stream:
            self.device.interval_s = 1.0 / self.rate_hz
            self.device.start_stream()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
        if self.device:
            self.device.close()
        self.connected = False

    def set_rate(self, rate_hz: float) -> None:
        def apply():
            self.rate_hz = rate_hz
            if isinstance(self.device, StreamDevice) and self.device.streaming:
                self.device.stop_stream()
                self.device.interval_s = 1.0 / rate_hz
                self.device.start_stream()
        self.submit(apply)

    def submit(self, fn: Callable) -> cf.Future:
        """Run fn in the acquisition thread (so the serial port is never shared)."""
        fut: cf.Future = cf.Future()
        self._cmds.put((fn, fut))
        return fut

    def device_call(self, fn: Callable[[ModbusDevice], object]) -> cf.Future:
        def run():
            dev = self.device
            if isinstance(dev, StreamDevice):
                return dev.run_command(lambda: fn(dev))
            return fn(dev)
        return self.submit(run)

    def drain(self) -> list[Sample]:
        out = []
        while self.samples:
            out.append(self.samples.popleft())
        return out

    # -- thread ---------------------------------------------------------
    def _run_commands(self) -> None:
        while True:
            try:
                fn, fut = self._cmds.get_nowait()
            except queue.Empty:
                return
            try:
                fut.set_result(fn())
            except Exception as e:  # report to the caller
                fut.set_exception(e)

    def _push(self, t_mono: float, raws: list[float]) -> None:
        el = t_mono - self._t0_mono
        self.samples.append((el, self._t0_wall + el, raws))

    def _run(self) -> None:
        next_t = time.monotonic()
        consecutive = 0
        while not self._stop.is_set():
            self._run_commands()
            streaming = isinstance(self.device, StreamDevice) and self.device.streaming
            try:
                for t, raws in self.device.read_samples():
                    self._push(t, raws)
                consecutive = 0
                self.connected = True
            except (DeviceError, mb.ModbusError, OSError) as e:
                self.errors += 1
                consecutive += 1
                self.last_error = str(e)
                if consecutive >= 5:
                    self.connected = False
                    self._reconnect()
                    consecutive = 0
            if streaming:
                time.sleep(0.002)
                continue
            period = 1.0 / self.rate_hz
            next_t += period
            delay = next_t - time.monotonic()
            if delay > 0:
                self._stop.wait(min(delay, 0.25)) if delay > 0.25 else time.sleep(delay)
                # long intervals: keep serving commands while waiting
                while not self._stop.is_set() and time.monotonic() < next_t:
                    self._run_commands()
                    self._stop.wait(min(0.05, max(0.0, next_t - time.monotonic())))
            else:
                next_t = time.monotonic()

    def _reconnect(self) -> None:
        try:
            self.device.close()
        except Exception:
            pass
        while not self._stop.is_set():
            self._stop.wait(1.0)
            try:
                self.device = self.device_factory()
                self._configure()
                self.reconnects += 1
                self.connected = True
                return
            except Exception as e:
                self.last_error = str(e)
