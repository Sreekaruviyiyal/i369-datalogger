"""Sensor library dialog: sensors, calibration history, import/export, reports."""
from __future__ import annotations

import copy
import uuid

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QHeaderView, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
    QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..core.sensors import Sensor, SensorLibrary, export_calibration, import_calibration
from ..core.units import SENSOR_TYPE_NAMES, UnitRegistry
from .calibration_wizard import CalibrationWizard
from .report import save_report_pdf


class SensorLibraryDialog(QDialog):
    def __init__(self, library: SensorLibrary, units: UnitRegistry, wizard_args: dict, parent=None,
                 select_id: str | None = None):
        super().__init__(parent)
        self.setWindowTitle("Sensor library")
        self.resize(1050, 620)
        self.lib = library
        self.units = units
        self.wizard_args = wizard_args
        self.current: Sensor | None = None
        self._loading = False

        split = QSplitter(Qt.Horizontal)
        left = QWidget(); ll = QVBoxLayout(left); ll.setContentsMargins(0, 0, 0, 0)
        self.list = QListWidget()
        self.list.currentItemChanged.connect(self._select)
        ll.addWidget(self.list, 1)
        row = QHBoxLayout()
        for text, slot in (("New", self.new_sensor), ("Duplicate", self.duplicate), ("Delete", self.delete)):
            b = QPushButton(text); b.clicked.connect(slot); row.addWidget(b)
        ll.addLayout(row)
        split.addWidget(left)

        right = QWidget(); rl = QVBoxLayout(right)
        box = QGroupBox("Sensor details")
        f = QFormLayout(box)
        self.name = QLineEdit(); self.type = QComboBox(); self.type.addItems(SENSOR_TYPE_NAMES)
        self.make = QLineEdit(); self.model = QLineEdit(); self.serial = QLineEdit()
        self.capacity = QDoubleSpinBox(); self.capacity.setRange(0, 1e9); self.capacity.setDecimals(4)
        self.cap_unit = QComboBox()
        self.rated = QDoubleSpinBox(); self.rated.setRange(0, 100); self.rated.setDecimals(4); self.rated.setSuffix(" mV/V")
        self.notes = QLineEdit()
        cap = QHBoxLayout(); cap.addWidget(self.capacity, 1); cap.addWidget(self.cap_unit)
        f.addRow("Name", self.name); f.addRow("Type", self.type); f.addRow("Make", self.make)
        f.addRow("Model", self.model); f.addRow("Serial no.", self.serial); f.addRow("Capacity", cap)
        f.addRow("Rated output", self.rated); f.addRow("Notes", self.notes)
        rl.addWidget(box)
        for w in (self.name, self.make, self.model, self.serial, self.notes):
            w.textEdited.connect(self._save_fields)
        for w in (self.capacity, self.rated):
            w.valueChanged.connect(self._save_fields)
        self.type.currentTextChanged.connect(self._type_changed)
        self.cap_unit.currentTextChanged.connect(self._save_fields)

        cbox = QGroupBox("Calibrations (the active one is used for measurement)")
        cl = QVBoxLayout(cbox)
        self.cals = QTableWidget(0, 8)
        self.cals.setHorizontalHeaderLabels(["Active", "ID", "Date", "Method", "Unit", "Points", "Max err % FS", "Due"])
        self.cals.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.cals.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.cals.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.cals.doubleClicked.connect(self.edit_cal)
        cl.addWidget(self.cals)
        brow = QHBoxLayout()
        for text, slot in (("New calibration…", self.new_cal), ("Edit / recalibrate…", self.edit_cal),
                           ("Set active", self.set_active), ("Delete", self.delete_cal),
                           ("Export…", self.export_cal), ("Import…", self.import_cal), ("Report PDF…", self.report)):
            b = QPushButton(text); b.clicked.connect(slot); brow.addWidget(b)
        cl.addLayout(brow)
        rl.addWidget(cbox, 1)
        close = QPushButton("Close"); close.clicked.connect(self.accept)
        rl.addWidget(close, 0, Qt.AlignRight)
        split.addWidget(right)
        split.setSizes([280, 770])
        QVBoxLayout(self).addWidget(split)
        self._refresh_list(select_id)

    # -- list -------------------------------------------------------------
    def _refresh_list(self, select_id=None):
        self.list.blockSignals(True)
        self.list.clear()
        sel_row = 0
        for i, s in enumerate(self.lib.all()):
            it = QListWidgetItem(f"{s.label()}  ·  {s.sensor_type}")
            it.setData(Qt.UserRole, s.id)
            self.list.addItem(it)
            if s.id == select_id:
                sel_row = i
        self.list.blockSignals(False)
        if self.list.count():
            self.list.setCurrentRow(sel_row)
            self._select(self.list.currentItem(), None)
        else:
            self.current = None

    def _select(self, item, _prev):
        self.current = self.lib.get(item.data(Qt.UserRole)) if item else None
        s = self.current
        if not s:
            return
        self._loading = True
        self.name.setText(s.name); self.type.setCurrentText(s.sensor_type); self.make.setText(s.make)
        self.model.setText(s.model); self.serial.setText(s.serial); self.capacity.setValue(s.capacity)
        self._fill_units(); self.cap_unit.setCurrentText(s.capacity_unit)
        self.rated.setValue(s.rated_output); self.notes.setText(s.notes)
        self._loading = False
        self._refresh_cals()

    def _fill_units(self):
        self.cap_unit.blockSignals(True)
        self.cap_unit.clear()
        self.cap_unit.addItems(self.units.names_for(self.type.currentText()))
        self.cap_unit.blockSignals(False)

    def _type_changed(self, _t):
        if self._loading:
            return
        self._fill_units()
        self._save_fields()

    def _save_fields(self, *_):
        s = self.current
        if not s or self._loading:
            return
        s.name = self.name.text(); s.sensor_type = self.type.currentText(); s.make = self.make.text()
        s.model = self.model.text(); s.serial = self.serial.text(); s.capacity = self.capacity.value()
        s.capacity_unit = self.cap_unit.currentText(); s.rated_output = self.rated.value(); s.notes = self.notes.text()
        it = self.list.currentItem()
        if it:
            it.setText(f"{s.label()}  ·  {s.sensor_type}")
        self.lib.save()

    def new_sensor(self):
        s = self.lib.add(Sensor(name="New sensor"))
        self.lib.save()
        self._refresh_list(s.id)
        self.name.setFocus(); self.name.selectAll()

    def duplicate(self):
        if not self.current:
            return
        s = copy.deepcopy(self.current)
        s.id = uuid.uuid4().hex[:10].upper(); s.name += " (copy)"; s.serial = ""
        self.lib.add(s); self.lib.save(); self._refresh_list(s.id)

    def delete(self):
        if not self.current:
            return
        if QMessageBox.question(self, "Delete sensor", f"Delete {self.current.label()} and all its calibrations?") \
                == QMessageBox.Yes:
            self.lib.remove(self.current.id); self.lib.save(); self._refresh_list()

    # -- calibrations -------------------------------------------------------
    def _refresh_cals(self):
        s = self.current
        self.cals.setRowCount(0)
        if not s:
            return
        active = s.active
        for c in reversed(s.calibrations):
            r = self.cals.rowCount(); self.cals.insertRow(r)
            try:
                err = f"{c.max_error_pct_fs():.4f}"
            except Exception:
                err = "—"
            due = c.due_date + (" (overdue)" if c.is_overdue() else "")
            vals = ["●" if active and c.id == active.id else "", c.id, c.date, c.describe(), c.unit,
                    str(len(c.points)), err, due]
            for col, v in enumerate(vals):
                it = QTableWidgetItem(v); it.setData(Qt.UserRole, c.id)
                self.cals.setItem(r, col, it)

    def _selected_cal(self):
        s = self.current
        row = self.cals.currentRow()
        if not s or row < 0:
            return None
        cid = self.cals.item(row, 1).data(Qt.UserRole)
        return next((c for c in s.calibrations if c.id == cid), None)

    def _wizard(self, base=None):
        if not self.current:
            QMessageBox.information(self, "Calibration", "Create or select a sensor first.")
            return
        w = CalibrationWizard(self.current, self.units, base=base, parent=self, **self.wizard_args)
        if w.exec() and w.result_cal:
            self.current.add_calibration(w.result_cal)
            self.lib.save()
            self._refresh_cals()

    def new_cal(self):
        self._wizard()

    def edit_cal(self, *_):
        c = self._selected_cal()
        self._wizard(base=c)

    def set_active(self):
        c = self._selected_cal()
        if c:
            self.current.active_calibration = c.id; self.lib.save(); self._refresh_cals()

    def delete_cal(self):
        c = self._selected_cal()
        if c and QMessageBox.question(self, "Delete calibration", f"Delete calibration {c.id}?") == QMessageBox.Yes:
            self.current.calibrations.remove(c)
            if self.current.active_calibration == c.id:
                self.current.active_calibration = ""
            self.lib.save(); self._refresh_cals()

    def export_cal(self):
        c = self._selected_cal()
        if not c:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export calibration", f"{self.current.name}_{c.id}.i369cal",
                                              "i369 calibration (*.i369cal)")
        if path:
            export_calibration(self.current, c, path)

    def import_cal(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import calibration", "", "i369 calibration (*.i369cal *.json)")
        if not path:
            return
        try:
            meta, cal = import_calibration(path)
        except Exception as e:
            QMessageBox.warning(self, "Import", str(e))
            return
        target = self.lib.get(meta.get("id"))
        if target is None:
            target = self.lib.add(Sensor.from_dict(dict(meta, calibrations=[])))
        if all(c.id != cal.id for c in target.calibrations):
            target.add_calibration(cal)
        self.lib.save()
        self._refresh_list(target.id)

    def report(self):
        c = self._selected_cal()
        if not c:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save calibration report", f"Calibration_{self.current.name}_{c.id}.pdf",
                                              "PDF (*.pdf)")
        if path:
            save_report_pdf(self.current, c, path)
