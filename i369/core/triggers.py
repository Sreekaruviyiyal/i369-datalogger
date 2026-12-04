"""Start and stop triggers for logging."""
from __future__ import annotations

import datetime as dt

from .project import LoggingSettings


class TriggerState:
    def __init__(self, s: LoggingSettings):
        self.s = s
        self.armed = False
        self._prev_start = None
        self._prev_stop = None

    def arm(self) -> None:
        self.armed = True
        self._prev_start = None
        self._prev_stop = None

    def should_start(self, values: dict[int, float], now: dt.datetime | None = None) -> bool:
        s = self.s
        if s.start_trigger == "manual":
            return True
        if s.start_trigger == "time":
            now = now or dt.datetime.now()
            try:
                t = dt.time.fromisoformat(s.start_time)
            except ValueError:
                return True
            return now.time() >= t
        v = values.get(s.start_channel)
        if v is None:
            return False
        prev, self._prev_start = self._prev_start, v
        return prev is not None and prev < s.start_value <= v

    def should_stop(self, elapsed: float, values: dict[int, float]) -> bool:
        s = self.s
        if s.stop_trigger == "duration":
            return elapsed >= s.stop_duration_s
        if s.stop_trigger == "value":
            v = values.get(s.stop_channel)
            if v is None:
                return False
            prev, self._prev_stop = self._prev_stop, v
            return prev is not None and prev > s.stop_value >= v
        return False
