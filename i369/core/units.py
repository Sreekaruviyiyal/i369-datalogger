"""Sensor types and engineering units.

Each sensor type has a base unit; every other unit is defined by
value_in_base = value * factor + offset.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict


@dataclass
class Unit:
    name: str
    factor: float = 1.0
    offset: float = 0.0
    custom: bool = False

    def to_base(self, v):
        return v * self.factor + self.offset

    def from_base(self, v):
        return (v - self.offset) / self.factor


SENSOR_TYPES = {
    "Load cell": [
        Unit("N", 1.0), Unit("kN", 1000.0), Unit("kgf", 9.80665), Unit("tf", 9806.65),
        Unit("lbf", 4.4482216152605), Unit("gf", 0.00980665),
    ],
    "Torque sensor": [
        Unit("N·m", 1.0), Unit("kN·m", 1000.0), Unit("N·cm", 0.01), Unit("kgf·m", 9.80665),
        Unit("lbf·ft", 1.3558179483314004), Unit("lbf·in", 0.1129848290276167),
    ],
    "Displacement sensor": [
        Unit("µm", 0.001), Unit("mm", 1.0), Unit("cm", 10.0), Unit("in", 25.4),
    ],
    "Pressure transducer": [
        Unit("kPa", 1.0), Unit("bar", 100.0), Unit("MPa", 1000.0), Unit("psi", 6.894757293168361),
    ],
    "Generic bridge": [
        Unit("mV/V", 1.0), Unit("raw", 1.0),
    ],
}

SENSOR_TYPE_NAMES = list(SENSOR_TYPES)


@dataclass
class UnitRegistry:
    """Built-in units plus user-defined ones, per sensor type."""

    custom: dict[str, list[Unit]] = field(default_factory=dict)

    def units_for(self, sensor_type: str) -> list[Unit]:
        return list(SENSOR_TYPES.get(sensor_type, SENSOR_TYPES["Generic bridge"])) + list(
            self.custom.get(sensor_type, [])
        )

    def names_for(self, sensor_type: str) -> list[str]:
        return [u.name for u in self.units_for(sensor_type)]

    def get(self, sensor_type: str, name: str) -> Unit:
        for u in self.units_for(sensor_type):
            if u.name == name:
                return u
        raise KeyError(f"unit {name!r} not defined for {sensor_type}")

    def convert(self, value, sensor_type: str, from_unit: str, to_unit: str):
        if from_unit == to_unit:
            return value
        return self.get(sensor_type, to_unit).from_base(self.get(sensor_type, from_unit).to_base(value))

    def add_custom(self, sensor_type: str, unit: Unit) -> None:
        unit.custom = True
        lst = self.custom.setdefault(sensor_type, [])
        lst[:] = [u for u in lst if u.name != unit.name] + [unit]

    def to_dict(self) -> dict:
        return {t: [asdict(u) for u in us] for t, us in self.custom.items()}

    @classmethod
    def from_dict(cls, d: dict | None) -> "UnitRegistry":
        reg = cls()
        for t, us in (d or {}).items():
            for u in us:
                reg.add_custom(t, Unit(**u))
        return reg
