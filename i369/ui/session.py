"""Live data model shared by the UI: channel processing and the data store."""
from __future__ import annotations

import numpy as np

from ..core.calibration import Calibration
from ..core.project import Project
from ..core.registers import MAX_CHANNELS
from ..core.sensors import SensorLibrary


class ChannelProcessor:
    """raw -> calibrated value in the calibration unit -> display unit -> minus tare."""

    def __init__(self, project: Project, library: SensorLibrary, ch: int):
        cfg = project.channels[ch - 1]
        self.ch = ch
        self.cfg = cfg
        self.sensor = library.get(cfg.sensor_id)
        self.cal: Calibration | None = None
        if self.sensor:
            chosen = [c for c in self.sensor.calibrations if c.id == cfg.calibration_id]
            self.cal = chosen[0] if chosen else self.sensor.active
        self.sensor_type = self.sensor.sensor_type if self.sensor else "Generic bridge"
        self.units = project.units
        self.factor = 1.0
        self.offset = 0.0
        if self.cal and self.cal.unit and cfg.unit and cfg.unit != self.cal.unit:
            try:
                u_from = self.units.get(self.sensor_type, self.cal.unit)
                u_to = self.units.get(self.sensor_type, cfg.unit)
                # v_to = (v_from*f_from + o_from - o_to)/f_to
                self.factor = u_from.factor / u_to.factor
                self.offset = (u_from.offset - u_to.offset) / u_to.factor
            except KeyError:
                pass

    @property
    def unit(self) -> str:
        if self.cal:
            return self.cfg.unit or self.cal.unit
        return "mV/V"

    def untared(self, raw):
        v = self.cal.apply(raw) if self.cal else np.asarray(raw, dtype=float)
        return v * self.factor + self.offset

    def value(self, raw):
        return self.untared(raw) - self.cfg.tare

    def warnings(self, raw: float) -> list[str]:
        w = []
        if self.cal is None and self.sensor is not None:
            w.append("sensor has no calibration")
        if self.cal is not None:
            if self.cal.is_overdue():
                w.append(f"calibration {self.cal.id} is past its due date")
            if not self.cal.in_range(raw):
                w.append("reading is outside the calibrated range")
        return w


class DataStore:
    """Ring buffer of the most recent samples (time, values, raws)."""

    def __init__(self, capacity: int = 400_000):
        self.capacity = capacity
        self.t = np.zeros(capacity)
        self.wall = np.zeros(capacity)
        self.v = np.zeros((capacity, MAX_CHANNELS))
        self.r = np.zeros((capacity, MAX_CHANNELS))
        self.n = 0  # total appended
        self.review_name = ""

    def clear(self) -> None:
        self.n = 0
        self.review_name = ""

    def append(self, t, wall, values, raws) -> None:
        k = len(t)
        if k == 0:
            return
        if k >= self.capacity:
            t, wall, values, raws = t[-self.capacity:], wall[-self.capacity:], values[-self.capacity:], raws[-self.capacity:]
            k = self.capacity
        idx = (np.arange(self.n, self.n + k)) % self.capacity
        self.t[idx] = t
        self.wall[idx] = wall
        self.v[idx] = values
        self.r[idx] = raws
        self.n += k

    @property
    def size(self) -> int:
        return min(self.n, self.capacity)

    def _order(self, count: int) -> np.ndarray:
        count = min(count, self.size)
        return np.arange(self.n - count, self.n) % self.capacity

    def last(self, count: int):
        idx = self._order(count)
        return self.t[idx], self.wall[idx], self.v[idx], self.r[idx]

    def window(self, seconds: float | None):
        if self.size == 0:
            e = np.zeros(0)
            return e, e, np.zeros((0, MAX_CHANNELS)), np.zeros((0, MAX_CHANNELS))
        t, wall, v, r = self.last(self.size)
        if seconds:
            i0 = np.searchsorted(t, t[-1] - seconds)
            return t[i0:], wall[i0:], v[i0:], r[i0:]
        return t, wall, v, r

    def recent_raw(self, ch: int, seconds: float) -> np.ndarray:
        t, _, _, r = self.window(seconds)
        return r[:, ch - 1]
