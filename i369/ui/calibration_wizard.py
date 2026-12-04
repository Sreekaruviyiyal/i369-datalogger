"""Calibration wizard: capture up to 10 points, fit, review, save."""
from __future__ import annotations

import datetime as dt
from typing import Callable

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QDate, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
    QSpinBox, QSplitter, QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget,
)

from ..core.calibration import (
    MAX_ORDER, MAX_POINTS, METHOD_LINEAR, METHOD_POLY, CalPoint, Calibration, CalibrationError,
)
from ..core.sensors import Sensor
from ..core.units import UnitRegistry

RawSource = Callable[[int, float], np.ndarray]  # (channel, seconds) -> recent raw samples


class CalibrationWizard(QDialog):
    COLS = ["Use", "Applied value", "Raw reading", "Direction", "Std dev", ""]

    def __init__(self, sensor: Sensor, units: UnitRegistry, channels: list[int], channel_names: dict[int, str],
                 raw_source: RawSource | None, base: Calibration | None = None, default_channel: int | None = None,
                 parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Calibrate: {sensor.label()}")
        self.resize(1000, 720)
        self.sensor = sensor
        self.raw_source = raw_source
        self.result_cal: Calibration | None = None
        self._capture_row = -1

        root = QVBoxLayout(self)
        top = QHBoxLayout()
        setup = QGroupBox("Setup")
        sf = QFormLayout(setup)
        self.channel = QComboBox()
        self.channel.addItem("No live capture (type values)", 0)
        for ch in channels:
            self.channel.addItem(f"Ch{ch}: {channel_names.get(ch, '')}", ch)
        if default_channel:
            self.channel.setCurrentIndex(max(0, self.channel.findData(default_channel)))
        self.method = QComboBox()
        self.method.addItem(f"{MAX_POINTS}-point linearisation", METHOD_LINEAR)
        self.method.addItem("Polynomial (least squares)", METHOD_POLY)
        self.order = QSpinBox(); self.order.setRange(1, MAX_ORDER); self.order.setValue(2)
        self.unit = QComboBox(); self.unit.addItems(units.names_for(sensor.sensor_type))
        self.capture_s = QDoubleSpinBox(); self.capture_s.setRange(0.2, 30); self.capture_s.setValue(2.0); self.capture_s.setSuffix(" s")
        self.descending = QCheckBox("Add descending points (hysteresis)")
        self.live = QLabel("Live (mV/V): —")
        self.live.setStyleSheet("font-size:16px; font-weight:600")
        sf.addRow("Live channel", self.channel)
        sf.addRow("Method", self.method)
        sf.addRow("Polynomial order", self.order)
        sf.addRow("Unit of applied values", self.unit)
        sf.addRow("Capture average over", self.capture_s)
        sf.addRow("", self.descending)
        sf.addRow(self.live)
        top.addWidget(setup, 1)

        meta = QGroupBox("Record")
        mf = QFormLayout(meta)
        self.operator = QLineEdit(); self.reference = QLineEdit(); self.temperature = QLineEdit()
        self.due = QDateEdit(QDate.currentDate().addYears(1)); self.due.setCalendarPopup(True)
        self.due.setDisplayFormat("yyyy-MM-dd")
        self.notes = QLineEdit()
        mf.addRow("Operator", self.operator)
        mf.addRow("Reference standard", self.reference)
        mf.addRow("Temperature", self.temperature)
        mf.addRow("Next due date", self.due)
        mf.addRow("Notes", self.notes)
        top.addWidget(meta, 1)
        root.addLayout(top)

        split = QSplitter(Qt.Horizontal)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        split.addWidget(self.table)
        right = QWidget(); rl = QVBoxLayout(right); rl.setContentsMargins(0, 0, 0, 0)
        self.plot = pg.PlotWidget(); self.plot.showGrid(x=True, y=True, alpha=0.3)
        self.plot.setLabel("bottom", "Raw reading")
        self.err_plot = pg.PlotWidget(); self.err_plot.showGrid(x=True, y=True, alpha=0.3)
        self.err_plot.setLabel("left", "Error (% FS)"); self.err_plot.setLabel("bottom", "Applied")
        self.summary = QTextEdit(); self.summary.setReadOnly(True); self.summary.setMaximumHeight(150)
        rl.addWidget(self.plot, 2); rl.addWidget(self.err_plot, 1); rl.addWidget(self.summary)
        split.addWidget(right)
        split.setSizes([480, 520])
        root.addWidget(split, 1)

        btns = QHBoxLayout()
        self.fit_btn = QPushButton("Fit and check")
        self.fit_btn.clicked.connect(self.do_fit)
        btns.addWidget(self.fit_btn)
        btns.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.do_save); bb.rejected.connect(self.reject)
        btns.addWidget(bb)
        root.addLayout(btns)

        self.method.currentIndexChanged.connect(self._method_changed)
        self.descending.toggled.connect(self._build_rows)
        self._build_rows()
        self.table.itemChanged.connect(self._auto_use)
        self._method_changed()
        if base is not None:
            self._load(base)

        self._live_timer = QTimer(self)
        self._live_timer.timeout.connect(self._update_live)
        self._live_timer.start(250)
        self._cap_timer = QTimer(self)
        self._cap_timer.setSingleShot(True)
        self._cap_timer.timeout.connect(self._finish_capture)

    # -- table ------------------------------------------------------------
    def _build_rows(self):
        old = self._read_rows(all_rows=True)
        n = MAX_POINTS * (2 if self.descending.isChecked() else 1)
        self.table.setRowCount(n)
        for r in range(n):
            direction = "up" if r < MAX_POINTS else "down"
            use = QTableWidgetItem(); use.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            use.setCheckState(Qt.Unchecked)
            self.table.setItem(r, 0, use)
            self.table.setItem(r, 1, QTableWidgetItem(""))
            self.table.setItem(r, 2, QTableWidgetItem(""))
            d = QTableWidgetItem(direction); d.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(r, 3, d)
            sd = QTableWidgetItem(""); sd.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(r, 4, sd)
            b = QPushButton("Capture")
            b.clicked.connect(lambda _=False, row=r: self.start_capture(row))
            self.table.setCellWidget(r, 5, b)
        for r, (use, a, raw, _d) in enumerate(old[:n]):
            self._set_row(r, use, a, raw)

    def _auto_use(self, item):
        if item.column() in (1, 2) and item.text().strip() and self.table.item(item.row(), 0):
            self.table.item(item.row(), 0).setCheckState(Qt.Checked)

    def _set_row(self, r, use, applied, raw):
        self.table.blockSignals(True)
        self.table.item(r, 0).setCheckState(Qt.Checked if use else Qt.Unchecked)
        self.table.item(r, 1).setText("" if applied is None else f"{applied:g}")
        self.table.item(r, 2).setText("" if raw is None else f"{raw:.7g}")
        self.table.blockSignals(False)

    def _read_rows(self, all_rows=False):
        rows = []
        for r in range(self.table.rowCount()):
            def num(c):
                it = self.table.item(r, c)
                try:
                    return float(it.text().replace(",", ".")) if it and it.text().strip() else None
                except ValueError:
                    return None
            use = self.table.item(r, 0).checkState() == Qt.Checked if self.table.item(r, 0) else False
            d = self.table.item(r, 3).text() if self.table.item(r, 3) else "up"
            rows.append((use, num(1), num(2), d))
        return rows if all_rows else [x for x in rows if x[0] and x[1] is not None and x[2] is not None]

    def _load(self, cal: Calibration):
        self.method.setCurrentIndex(self.method.findData(cal.method))
        self.order.setValue(cal.order)
        if cal.unit:
            self.unit.setCurrentText(cal.unit)
        if any(p.direction == "down" for p in cal.points):
            self.descending.setChecked(True)
        ups = [p for p in cal.points if p.direction != "down"]
        downs = [p for p in cal.points if p.direction == "down"]
        for i, p in enumerate(ups[:MAX_POINTS]):
            self._set_row(i, True, p.applied, p.raw)
        for i, p in enumerate(downs[:MAX_POINTS]):
            self._set_row(MAX_POINTS + i, True, p.applied, p.raw)
        self.operator.setText(cal.operator); self.reference.setText(cal.reference)
        self.temperature.setText(cal.temperature); self.notes.setText(cal.notes)
        if cal.due_date:
            self.due.setDate(QDate.fromString(cal.due_date, "yyyy-MM-dd"))

    def _method_changed(self):
        self.order.setEnabled(self.method.currentData() == METHOD_POLY)

    # -- capture ----------------------------------------------------------
    def _update_live(self):
        ch = self.channel.currentData()
        if not ch or self.raw_source is None:
            self.live.setText("Live (mV/V): —")
            return
        r = self.raw_source(ch, 0.5)
        if len(r):
            self.live.setText(f"Live (mV/V): {r.mean():.6g}   (noise {r.std():.2g})")

    def start_capture(self, row: int):
        ch = self.channel.currentData()
        if not ch or self.raw_source is None:
            QMessageBox.information(self, "Capture", "Choose a live channel, or type the raw value into the table.")
            return
        self._capture_row = row
        for r in range(self.table.rowCount()):
            self.table.cellWidget(r, 5).setEnabled(False)
        self.table.cellWidget(row, 5).setText("Capturing…")
        self._cap_timer.start(int(self.capture_s.value() * 1000))

    def _finish_capture(self):
        row = self._capture_row
        r = self.raw_source(self.channel.currentData(), self.capture_s.value())
        for i in range(self.table.rowCount()):
            self.table.cellWidget(i, 5).setEnabled(True)
            self.table.cellWidget(i, 5).setText("Capture")
        if len(r) == 0:
            QMessageBox.warning(self, "Capture", "No data received. Check that the logger is connected.")
            return
        applied = self._read_rows(all_rows=True)[row][1]
        self._set_row(row, True, applied, float(r.mean()))
        self.table.item(row, 4).setText(f"{r.std():.3g} (n={len(r)})")

    # -- fit ---------------------------------------------------------------
    def _build_cal(self) -> Calibration:
        rows = self._read_rows()
        cal = Calibration(method=self.method.currentData(), order=self.order.value(), unit=self.unit.currentText(),
                          points=[CalPoint(applied=a, raw=raw, direction=d) for _u, a, raw, d in rows],
                          operator=self.operator.text(), reference=self.reference.text(),
                          temperature=self.temperature.text(), notes=self.notes.text(),
                          due_date=self.due.date().toString("yyyy-MM-dd"), date=dt.date.today().isoformat())
        return cal.fit()

    def do_fit(self) -> Calibration | None:
        try:
            cal = self._build_cal()
        except CalibrationError as e:
            QMessageBox.warning(self, "Calibration", str(e))
            return None
        rows = cal.residuals()
        x = np.array([p.raw for p in cal.points]); y = np.array([p.applied for p in cal.points])
        self.plot.clear()
        self.plot.setLabel("left", f"Applied ({cal.unit})")
        self.plot.plot(x, y, pen=None, symbol="o", symbolBrush="#d62728", name="points")
        xs = np.linspace(x.min(), x.max(), 300)
        self.plot.plot(xs, cal.apply(xs), pen=pg.mkPen("#1f77b4", width=2))
        self.err_plot.clear()
        self.err_plot.plot([r["applied"] for r in rows], [r["error_pct_fs"] for r in rows], pen=None, symbol="o")
        self.err_plot.addLine(y=0, pen=pg.mkPen("#999"))
        emax = max([abs(r["error_pct_fs"]) for r in rows] + [0.01]) * 1.3
        self.err_plot.setYRange(-emax, emax)
        lines = [f"<b>{cal.describe()}</b>, {len(cal.points)} points, unit {cal.unit}",
                 f"R² = {cal.r_squared():.8f}",
                 f"Max error = {cal.max_error_pct_fs():.4f} % of full scale ({cal.full_scale():g} {cal.unit})"]
        if any(p.direction == "down" for p in cal.points):
            lines.append(f"Hysteresis = {cal.hysteresis_pct_fs():.4f} % FS")
        if cal.method == METHOD_POLY:
            coef = cal.raw_coefficients()
            lines.append("y = " + " + ".join(f"({c:.9g})·x^{i}" if i else f"{c:.9g}" for i, c in enumerate(coef)))
        self.summary.setHtml("<br>".join(lines))
        return cal

    def do_save(self):
        cal = self.do_fit()
        if cal is None:
            return
        self.result_cal = cal
        self.accept()
