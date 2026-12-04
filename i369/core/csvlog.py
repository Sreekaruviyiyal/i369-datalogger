"""CSV data logging, written continuously while a test runs."""
from __future__ import annotations

import csv
import datetime as dt
import os
import time
from dataclasses import dataclass

from .. import APP_NAME, __version__

FLUSH_EVERY_S = 1.0


@dataclass
class ColumnInfo:
    channel: int
    name: str
    unit: str
    sensor: str = ""
    serial: str = ""
    calibration: str = ""


class CsvLogger:
    def __init__(self, path: str, columns: list[ColumnInfo], *, include_raw: bool = False,
                 delimiter: str = ",", decimal: str = ".", date_format: str = "%Y-%m-%d %H:%M:%S.%f",
                 decimals: list[int] | None = None, meta: dict | None = None):
        self.path = path
        self.columns = columns
        self.include_raw = include_raw
        self.delimiter = delimiter
        self.decimal = decimal
        self.date_format = date_format
        self.decimals = decimals or [6] * len(columns)
        self.rows = 0
        self._last_flush = time.monotonic()
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        self._f = open(path, "w", newline="", encoding="utf-8-sig")
        self._w = csv.writer(self._f, delimiter=delimiter)
        self._write_header(meta or {})

    def _write_header(self, meta: dict) -> None:
        w = self._w
        w.writerow([f"# {APP_NAME} v{__version__}"])
        for k, v in meta.items():
            w.writerow([f"# {k}", v])
        w.writerow(["# Started", dt.datetime.now().isoformat(timespec="seconds")])
        for c in self.columns:
            w.writerow([f"# Channel {c.channel}", c.name, c.unit, c.sensor, c.serial, c.calibration])
        head = ["Timestamp", "Elapsed (s)"] + [f"{c.name} [{c.unit}]" for c in self.columns]
        if self.include_raw:
            head += [f"{c.name} [raw]" for c in self.columns]
        w.writerow(head)

    def _num(self, v: float, nd: int) -> str:
        s = f"{v:.{nd}f}"
        return s.replace(".", self.decimal) if self.decimal != "." else s

    def write(self, wall_time: float, elapsed: float, values, raws=None) -> None:
        ts = dt.datetime.fromtimestamp(wall_time).strftime(self.date_format)
        row = [ts, self._num(elapsed, 4)] + [self._num(v, nd) for v, nd in zip(values, self.decimals)]
        if self.include_raw and raws is not None:
            row += [self._num(r, 6) for r in raws]
        self._w.writerow(row)
        self.rows += 1
        now = time.monotonic()
        if now - self._last_flush >= FLUSH_EVERY_S:
            self.flush()
            self._last_flush = now

    def flush(self) -> None:
        self._f.flush()
        try:
            os.fsync(self._f.fileno())
        except OSError:
            pass

    def close(self) -> None:
        if not self._f.closed:
            self.flush()
            self._f.close()


def read_log(path: str) -> dict:
    """Read an i369 CSV log back for review. Returns names, units, elapsed, data columns."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        sample = f.read(4096)
        f.seek(0)
        delim = ";" if sample.count(";") > sample.count(",") else ","
        rows = list(csv.reader(f, delimiter=delim))
    meta, header_idx = {}, None
    for i, r in enumerate(rows):
        if r and r[0].startswith("#"):
            meta[r[0][1:].strip()] = r[1:]
            continue
        if r and r[0] == "Timestamp":
            header_idx = i
            break
    if header_idx is None:
        raise ValueError("no data header found")
    header = rows[header_idx]
    decimal_comma = delim == ";"
    names = header[2:]
    elapsed, cols = [], [[] for _ in names]
    for r in rows[header_idx + 1:]:
        if len(r) < 2:
            continue
        conv = [float(x.replace(",", ".") if decimal_comma else x) for x in r[1:]]
        elapsed.append(conv[0])
        for j, v in enumerate(conv[1:len(names) + 1]):
            cols[j].append(v)
    return {"meta": meta, "names": names, "elapsed": elapsed, "columns": cols}
