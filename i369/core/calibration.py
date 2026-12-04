"""Calibration from raw logger readings to engineering units.

Two methods:
  * linear: piecewise-linear interpolation through up to 10 points, with
    the end segments extended beyond the calibrated range;
  * poly: least-squares polynomial of order 1..5.
"""
from __future__ import annotations

import datetime as _dt
import uuid
from dataclasses import dataclass, field, asdict

import numpy as np
from numpy.polynomial import Polynomial

MAX_POINTS = 10
MAX_ORDER = 5
METHOD_LINEAR = "linear"
METHOD_POLY = "poly"


class CalibrationError(ValueError):
    pass


@dataclass
class CalPoint:
    applied: float
    raw: float
    direction: str = "up"  # "up" or "down"


@dataclass
class Calibration:
    method: str = METHOD_LINEAR
    order: int = 1
    unit: str = ""
    points: list[CalPoint] = field(default_factory=list)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8].upper())
    date: str = field(default_factory=lambda: _dt.date.today().isoformat())
    operator: str = ""
    reference: str = ""
    temperature: str = ""
    notes: str = ""
    due_date: str = ""
    # fitted state
    poly_coef: list[float] = field(default_factory=list)  # in normalised domain
    poly_domain: list[float] = field(default_factory=list)
    lin_x: list[float] = field(default_factory=list)
    lin_y: list[float] = field(default_factory=list)

    # ---- fitting -------------------------------------------------------
    def fit(self) -> "Calibration":
        pts = self.points
        if len(pts) < 2:
            raise CalibrationError("at least 2 points are needed")
        for d in ("up", "down"):
            if sum(1 for p in pts if (p.direction == "down") == (d == "down")) > MAX_POINTS:
                raise CalibrationError(f"at most {MAX_POINTS} points per direction")
        if self.method == METHOD_LINEAR:
            self._fit_linear()
        elif self.method == METHOD_POLY:
            self._fit_poly()
        else:
            raise CalibrationError(f"unknown method {self.method!r}")
        return self

    def _fit_linear(self) -> None:
        # average up/down readings taken at the same applied value
        groups: dict[float, list[float]] = {}
        for p in self.points:
            groups.setdefault(float(p.applied), []).append(float(p.raw))
        xs = np.array([np.mean(v) for v in groups.values()])
        ys = np.array(list(groups.keys()))
        order = np.argsort(xs)
        xs, ys = xs[order], ys[order]
        if len(xs) < 2:
            raise CalibrationError("at least 2 different applied values are needed")
        if np.any(np.diff(xs) == 0):
            raise CalibrationError("two points have the same raw reading")
        self.lin_x, self.lin_y = xs.tolist(), ys.tolist()

    def _fit_poly(self) -> None:
        if not 1 <= self.order <= MAX_ORDER:
            raise CalibrationError(f"order must be 1 to {MAX_ORDER}")
        x = np.array([p.raw for p in self.points], dtype=float)
        y = np.array([p.applied for p in self.points], dtype=float)
        if len(np.unique(x)) < self.order + 1:
            raise CalibrationError(f"order {self.order} needs at least {self.order + 1} different points")
        p = Polynomial.fit(x, y, self.order)
        self.poly_coef = p.coef.tolist()
        self.poly_domain = p.domain.tolist()

    @property
    def is_fitted(self) -> bool:
        return bool(self.lin_x) if self.method == METHOD_LINEAR else bool(self.poly_coef)

    # ---- applying ------------------------------------------------------
    def apply(self, raw):
        if not self.is_fitted:
            self.fit()
        r = np.asarray(raw, dtype=float)
        if self.method == METHOD_LINEAR:
            xs, ys = np.asarray(self.lin_x), np.asarray(self.lin_y)
            out = np.interp(r, xs, ys)
            lo_slope = (ys[1] - ys[0]) / (xs[1] - xs[0])
            hi_slope = (ys[-1] - ys[-2]) / (xs[-1] - xs[-2])
            out = np.where(r < xs[0], ys[0] + (r - xs[0]) * lo_slope, out)
            out = np.where(r > xs[-1], ys[-1] + (r - xs[-1]) * hi_slope, out)
        else:
            out = self._poly()(r)
        return float(out) if np.ndim(out) == 0 else out

    def _poly(self) -> Polynomial:
        return Polynomial(self.poly_coef, domain=self.poly_domain, window=[-1, 1])

    def raw_coefficients(self) -> list[float]:
        """Polynomial coefficients a0..an in terms of the raw reading."""
        if self.method != METHOD_POLY:
            return []
        return self._poly().convert().coef.tolist()

    def raw_range(self) -> tuple[float, float]:
        rs = [p.raw for p in self.points]
        return (min(rs), max(rs)) if rs else (0.0, 0.0)

    def in_range(self, raw: float, margin: float = 0.02) -> bool:
        lo, hi = self.raw_range()
        span = (hi - lo) or 1.0
        return lo - margin * span <= raw <= hi + margin * span

    def is_overdue(self, today: _dt.date | None = None) -> bool:
        if not self.due_date:
            return False
        try:
            due = _dt.date.fromisoformat(self.due_date)
        except ValueError:
            return False
        return (today or _dt.date.today()) > due

    # ---- statistics ----------------------------------------------------
    def full_scale(self) -> float:
        ys = [abs(p.applied) for p in self.points]
        return max(ys) if ys else 1.0

    def residuals(self) -> list[dict]:
        fs = self.full_scale() or 1.0
        rows = []
        for p in self.points:
            calc = float(self.apply(p.raw))
            err = calc - p.applied
            rows.append({
                "applied": p.applied, "raw": p.raw, "direction": p.direction,
                "computed": calc, "error": err, "error_pct_fs": 100.0 * err / fs,
            })
        return rows

    def r_squared(self) -> float:
        y = np.array([p.applied for p in self.points], dtype=float)
        yhat = np.array([self.apply(p.raw) for p in self.points], dtype=float)
        ss_res = float(np.sum((y - yhat) ** 2))
        ss_tot = float(np.sum((y - y.mean()) ** 2))
        return 1.0 - ss_res / ss_tot if ss_tot else 1.0

    def max_error_pct_fs(self) -> float:
        rows = self.residuals()
        return max(abs(r["error_pct_fs"]) for r in rows) if rows else 0.0

    def hysteresis_pct_fs(self) -> float:
        """Largest up/down difference at the same applied value, % of full scale."""
        ups = {p.applied: p.raw for p in self.points if p.direction == "up"}
        worst = 0.0
        for p in self.points:
            if p.direction == "down" and p.applied in ups:
                d = abs(self.apply(p.raw) - self.apply(ups[p.applied]))
                worst = max(worst, d)
        return 100.0 * worst / (self.full_scale() or 1.0)

    def describe(self) -> str:
        if self.method == METHOD_LINEAR:
            return f"{len(self.lin_x) or len(self.points)}-point linearisation"
        return f"Polynomial order {self.order}"

    # ---- serialisation -------------------------------------------------
    def to_dict(self) -> dict:
        d = asdict(self)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Calibration":
        d = dict(d)
        d["points"] = [CalPoint(**p) for p in d.get("points", [])]
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in d.items() if k in known})
