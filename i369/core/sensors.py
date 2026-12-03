"""Sensor library: the sensors a user owns and their calibrations."""
from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass, field

from .calibration import Calibration

LIBRARY_VERSION = 1
LIBRARY_EXT = ".i369lib"


@dataclass
class Sensor:
    name: str = "New sensor"
    sensor_type: str = "Load cell"
    make: str = ""
    model: str = ""
    serial: str = ""
    capacity: float = 0.0
    capacity_unit: str = ""
    rated_output: float = 2.0  # mV/V
    notes: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10].upper())
    calibrations: list[Calibration] = field(default_factory=list)
    active_calibration: str = ""

    @property
    def active(self) -> Calibration | None:
        for c in self.calibrations:
            if c.id == self.active_calibration:
                return c
        return self.calibrations[-1] if self.calibrations else None

    def add_calibration(self, cal: Calibration, make_active: bool = True) -> None:
        self.calibrations.append(cal)
        if make_active:
            self.active_calibration = cal.id

    def label(self) -> str:
        s = self.name
        if self.serial:
            s += f" (S/N {self.serial})"
        return s

    def to_dict(self) -> dict:
        return {
            "id": self.id, "name": self.name, "sensor_type": self.sensor_type, "make": self.make,
            "model": self.model, "serial": self.serial, "capacity": self.capacity,
            "capacity_unit": self.capacity_unit, "rated_output": self.rated_output,
            "notes": self.notes, "active_calibration": self.active_calibration,
            "calibrations": [c.to_dict() for c in self.calibrations],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Sensor":
        d = dict(d)
        cals = [Calibration.from_dict(c) for c in d.pop("calibrations", [])]
        known = {f for f in cls.__dataclass_fields__}
        s = cls(**{k: v for k, v in d.items() if k in known})
        s.calibrations = cals
        return s


class SensorLibrary:
    def __init__(self, path: str | None = None):
        self.path = path
        self.sensors: dict[str, Sensor] = {}

    def add(self, sensor: Sensor) -> Sensor:
        self.sensors[sensor.id] = sensor
        return sensor

    def remove(self, sensor_id: str) -> None:
        self.sensors.pop(sensor_id, None)

    def get(self, sensor_id: str | None) -> Sensor | None:
        return self.sensors.get(sensor_id) if sensor_id else None

    def all(self) -> list[Sensor]:
        return sorted(self.sensors.values(), key=lambda s: s.name.lower())

    def merge(self, sensors: list[Sensor]) -> int:
        """Add sensors (or newer calibrations) that this library does not have."""
        added = 0
        for s in sensors:
            mine = self.sensors.get(s.id)
            if mine is None:
                self.add(s)
                added += 1
                continue
            ids = {c.id for c in mine.calibrations}
            for c in s.calibrations:
                if c.id not in ids:
                    mine.calibrations.append(c)
                    added += 1
        return added

    def to_dict(self) -> dict:
        return {"format": "i369-sensor-library", "version": LIBRARY_VERSION,
                "sensors": [s.to_dict() for s in self.all()]}

    def save(self, path: str | None = None) -> None:
        path = path or self.path
        if not path:
            raise ValueError("no library path")
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
        self.path = path

    @classmethod
    def load(cls, path: str) -> "SensorLibrary":
        lib = cls(path)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            for sd in data.get("sensors", []):
                lib.add(Sensor.from_dict(sd))
        return lib


def export_calibration(sensor: Sensor, cal: Calibration, path: str) -> None:
    data = {"format": "i369-calibration", "version": 1, "sensor": {
        k: v for k, v in sensor.to_dict().items() if k != "calibrations"}, "calibration": cal.to_dict()}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def import_calibration(path: str) -> tuple[dict, Calibration]:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if data.get("format") != "i369-calibration":
        raise ValueError("not an i369 calibration file")
    return data["sensor"], Calibration.from_dict(data["calibration"])
