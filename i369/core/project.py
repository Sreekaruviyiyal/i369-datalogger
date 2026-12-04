"""Project file: every setting needed to recall a test set-up."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict

from .. import __version__
from .registers import MAX_CHANNELS
from .units import UnitRegistry

PROJECT_VERSION = 1
PROJECT_EXT = ".i369proj"

DEFAULT_COLORS = ["#1f77b4", "#d62728", "#2ca02c", "#ff7f0e", "#9467bd",
                  "#8c564b", "#e377c2", "#17becf", "#7f7f7f"]


@dataclass
class ConnectionSettings:
    port: str = ""
    baud: int = 19200  # logger factory setting
    stop_bits: int = 1  # N81 or N82
    address: int = 1
    mode: str = "polling"  # "polling" or "stream"
    simulator: bool = False
    timeout_ms: int = 200
    # Logger counts that equal 1 mV/V. Assumption agreed with SreeKa: the factory
    # hardware-full span of 202700 counts = 1.3 mV/V. Adjust under Device > mV/V scale.
    counts_per_mvv: float = 202700 / 1.3


@dataclass
class IndicatorStyle:
    font_family: str = "Segoe UI"
    value_size: int = 36
    label_size: int = 12
    unit_size: int = 14
    bold: bool = True
    fg: str = "#00e676"
    bg: str = "#101418"
    label_fg: str = "#cfd8dc"
    border: str = "#37474f"
    border_width: int = 1
    show_label: bool = True
    show_unit: bool = True
    show_peak: bool = False
    show_valley: bool = False
    alarm_enabled: bool = False
    alarm_low: float = 0.0
    alarm_high: float = 0.0
    alarm_bg: str = "#b71c1c"


@dataclass
class ChannelConfig:
    enabled: bool = True
    name: str = ""
    sensor_id: str = ""
    calibration_id: str = ""  # "" = the sensor's active calibration
    unit: str = "mV/V"
    decimals: int = 3
    color: str = "#1f77b4"
    tare: float = 0.0
    style: IndicatorStyle = field(default_factory=IndicatorStyle)


@dataclass
class ChartConfig:
    title: str = "Chart"
    x_source: int = 0  # 0 = time, n = channel n
    time_format: str = "s"  # "s", "min", "clock"
    y_channels: list[int] = field(default_factory=lambda: [1])
    y2_channels: list[int] = field(default_factory=list)
    auto_y: bool = True
    y_min: float = 0.0
    y_max: float = 100.0
    window_s: float = 60.0
    line_width: int = 2
    grid: bool = True
    legend: bool = True


@dataclass
class LoggingSettings:
    entry_mode: str = "rate"  # "rate" or "interval"
    rate_hz: float = 10.0
    interval_unit: str = "ms"
    folder: str = ""
    file_prefix: str = "i369_log"
    include_raw: bool = False
    delimiter: str = ","
    decimal: str = "."
    date_format: str = "%Y-%m-%d %H:%M:%S.%f"
    start_trigger: str = "manual"  # manual | value | time
    start_channel: int = 1
    start_value: float = 0.0
    start_time: str = "00:00:00"
    stop_trigger: str = "manual"  # manual | duration | value
    stop_duration_s: float = 60.0
    stop_channel: int = 1
    stop_value: float = 0.0


@dataclass
class Project:
    name: str = "Untitled"
    variant: int = 9
    connection: ConnectionSettings = field(default_factory=ConnectionSettings)
    channels: list[ChannelConfig] = field(default_factory=list)
    indicator_columns: int = 3
    charts: list[ChartConfig] = field(default_factory=lambda: [ChartConfig(title="All channels", y_channels=[1, 2, 3])])
    logging: LoggingSettings = field(default_factory=LoggingSettings)
    units: UnitRegistry = field(default_factory=UnitRegistry)
    embedded_sensors: list[dict] = field(default_factory=list)
    window_state: str = ""
    window_geometry: str = ""

    def __post_init__(self):
        if not self.channels:
            self.channels = [ChannelConfig(name=f"Channel {i + 1}", color=DEFAULT_COLORS[i])
                             for i in range(MAX_CHANNELS)]

    @property
    def active_channels(self) -> list[int]:
        """1-based channel numbers that are in the variant and enabled."""
        return [i + 1 for i, c in enumerate(self.channels[: self.variant]) if c.enabled]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["units"] = self.units.to_dict()
        d["format"] = "i369-project"
        d["version"] = PROJECT_VERSION
        d["app_version"] = __version__
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Project":
        def build(klass, data):
            known = klass.__dataclass_fields__
            return klass(**{k: v for k, v in (data or {}).items() if k in known})

        chans = []
        for cd in d.get("channels", []):
            c = build(ChannelConfig, {k: v for k, v in cd.items() if k != "style"})
            c.style = build(IndicatorStyle, cd.get("style"))
            chans.append(c)
        p = cls(
            name=d.get("name", "Untitled"),
            variant=int(d.get("variant", 9)),
            connection=build(ConnectionSettings, d.get("connection")),
            channels=chans,
            indicator_columns=int(d.get("indicator_columns", 3)),
            charts=[build(ChartConfig, c) for c in d.get("charts", [])],
            logging=build(LoggingSettings, d.get("logging")),
            units=UnitRegistry.from_dict(d.get("units")),
            embedded_sensors=d.get("embedded_sensors", []),
            window_state=d.get("window_state", ""),
            window_geometry=d.get("window_geometry", ""),
        )
        while len(p.channels) < MAX_CHANNELS:
            i = len(p.channels)
            p.channels.append(ChannelConfig(name=f"Channel {i + 1}", color=DEFAULT_COLORS[i]))
        return p

    def save(self, path: str) -> None:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, indent=2, ensure_ascii=False)
        os.replace(tmp, path)

    @classmethod
    def load(cls, path: str) -> "Project":
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("format") != "i369-project":
            raise ValueError("not an i369 project file")
        return cls.from_dict(data)
