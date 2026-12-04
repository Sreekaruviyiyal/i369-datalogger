"""Sampling-rate limits for the USB-RS485 link.

The figures are estimates from frame sizes and are capped at the logger's
own maximum of 320 samples/s. They are to be confirmed on real hardware.
"""
from __future__ import annotations

import math

from .registers import DEVICE_MAX_RATE

MODE_POLLING = "polling"
MODE_STREAM = "stream"

TURNAROUND_S = 0.002  # device reply delay + USB adapter latency at 1 ms
POLL_SAFETY = 0.8
POLLING_HARD_CAP = 100.0
MIN_RATE = 1.0 / 3600.0  # one sample per hour


def char_time(baud: int, stop_bits: int = 1) -> float:
    return (1 + 8 + stop_bits) / float(baud)


def poll_cycle_time(baud: int, channels: int, stop_bits: int = 1) -> float:
    req = 8
    resp = 5 + 4 * channels
    ct = char_time(baud, stop_bits)
    return (req + resp) * ct + 2 * 3.5 * ct + TURNAROUND_S


def max_rate(baud: int, mode: str, channels: int = 9, stop_bits: int = 1) -> float:
    """Highest whole number of samples/s (all channels) the link supports."""
    if mode == MODE_STREAM:
        frame = 37 * char_time(baud, stop_bits)
        rate = 1.0 / frame
        return float(min(DEVICE_MAX_RATE, math.floor(rate)))
    rate = POLL_SAFETY / poll_cycle_time(baud, channels, stop_bits)
    return float(min(POLLING_HARD_CAP, DEVICE_MAX_RATE, math.floor(rate)))


def clamp_rate(rate_hz: float, baud: int, mode: str, channels: int = 9) -> tuple[float, bool]:
    """Return (rate, was_clamped)."""
    top = max_rate(baud, mode, channels)
    if rate_hz > top:
        return top, True
    if rate_hz < MIN_RATE:
        return MIN_RATE, True
    return rate_hz, False


INTERVAL_UNITS = {"ms": 0.001, "s": 1.0, "min": 60.0}


def interval_to_rate(value: float, unit: str) -> float:
    seconds = value * INTERVAL_UNITS[unit]
    return 1.0 / seconds if seconds > 0 else float("inf")


def rate_to_interval(rate_hz: float, unit: str) -> float:
    return (1.0 / rate_hz) / INTERVAL_UNITS[unit]
