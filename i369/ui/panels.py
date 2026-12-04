"""Connection, logging and channel set-up panels."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal, QTime, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QRadioButton, QSpinBox,
    QTableWidget, QTableWidgetItem, QTimeEdit, QVBoxLayout, QWidget,
)

from ..core import rates
from ..core import registers as R
from ..core.device import is_usb_port, list_ports, port_rank
from ..core.project import ConnectionSettings, LoggingSettings, Project
from ..core.sensors import SensorLibrary
from .common import ColorButton


class ConnectionPanel(QWidget):
    connectRequested = Signal()
    disconnectRequested = Signal()
    detectRequested = Signal()
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        f = QFormLayout(self)
        self.port = QComboBox(); self.port.setEditable(True)
        refresh = QPushButton("↻"); refresh.setFixedWidth(30); refresh.setToolTip("Refresh port list")
        refresh.clicked.connect(self.refresh_ports)
        pr = QHBoxLayout(); pr.addWidget(self.port, 1); pr.addWidget(refresh)
        self.baud = QComboBox()
        for b in R.BAUD_RATES:
            self.baud.addItem(str(b), b)
        self.fmt = QComboBox(); self.fmt.addItem("8N1", 1); self.fmt.addItem("8N2", 2)
        self.address = QSpinBox(); self.address.setRange(1, 128)
        self.mode = QComboBox()
        self.mode.addItem("Standard (Modbus polling)", rates.MODE_POLLING)
        self.mode.addItem("High-speed (streaming)", rates.MODE_STREAM)
        self.mode.setToolTip("High-speed mode switches the logger to active upload for rates above 100 samples/s.")
        self.sim = QCheckBox("Use built-in simulator (no hardware)")
        self.variant = QComboBox()
        for v in R.VARIANTS:
            self.variant.addItem(f"{v} channels", v)
        self.detect = QPushButton("Detect"); self.detect.clicked.connect(self.detectRequested)
        vr = QHBoxLayout(); vr.addWidget(self.variant, 1); vr.addWidget(self.detect)
        self.connect_btn = QPushButton("Connect")
        self.connect_btn.setCheckable(True)
        self.connect_btn.clicked.connect(self._toggle)
        self.status = QLabel("Disconnected")
        self.status.setWordWrap(True)
        f.addRow("Port", pr); f.addRow("Baud rate", self.baud); f.addRow("Format", self.fmt)
        f.addRow("Address", self.address); f.addRow("Mode", self.mode); f.addRow("", self.sim)
        f.addRow("Logger", vr); f.addRow(self.connect_btn); f.addRow(self.status)
        for w in (self.baud, self.fmt, self.mode, self.variant):
            w.currentIndexChanged.connect(self.changed)
        self.sim.toggled.connect(self._sim_toggled)
        self._known: list[tuple[str, str]] = []
        self.refresh_ports()
        # rescan while disconnected so plugging or replugging the adapter shows up by itself
        self._scan = QTimer(self)
        self._scan.timeout.connect(self._auto_refresh)
        self._scan.start(2000)

    def _auto_refresh(self):
        if self.connect_btn.isChecked() or self.port.view().isVisible():
            return
        if list_ports() != self._known:
            self.refresh_ports()

    def _sim_toggled(self, on):
        self.port.setEnabled(not on)
        self.changed.emit()

    def _toggle(self, checked):
        (self.connectRequested if checked else self.disconnectRequested).emit()

    def set_connected(self, on: bool):
        self.connect_btn.setChecked(on)
        self.connect_btn.setText("Disconnect" if on else "Connect")
        for w in (self.port, self.baud, self.fmt, self.address, self.mode, self.sim, self.variant, self.detect):
            w.setEnabled(not on)
        if not on:
            self.port.setEnabled(not self.sim.isChecked())

    def refresh_ports(self) -> list[tuple[str, str]]:
        """Rescan; keep the chosen port if it is still there, else pick the USB adapter."""
        cur = self.port_name()
        ports = list_ports()
        self._known = ports
        self.port.blockSignals(True)
        self.port.clear()
        for dev, desc in ports:
            self.port.addItem(f"{dev}  ({desc})", dev)
        i = self.port.findData(cur) if cur else -1
        if i >= 0:
            self.port.setCurrentIndex(i)
        elif ports:
            usb = [k for k, (_d, desc) in enumerate(ports) if is_usb_port(desc)]
            self.port.setCurrentIndex(usb[0] if usb else 0)
        # gray out ports that cannot be the logger (Bluetooth links)
        for k, (_d, desc) in enumerate(ports):
            if port_rank(desc) == 2:
                self.port.setItemData(k, "Bluetooth or modem link: not the USB-RS485 adapter", Qt.ToolTipRole)
        else:
            self.port.setEditText("")
        self.port.blockSignals(False)
        if self.port.currentIndex() >= 0:  # the edit text is not updated while signals are blocked
            self.port.setEditText(self.port.itemText(self.port.currentIndex()))
        self._show_port_hint(cur, ports)
        return ports

    def _show_port_hint(self, wanted: str, ports):
        if self.connect_btn.isChecked() or self.sim.isChecked():
            return
        if not ports:
            self.status.setText("No COM ports found. Plug in the USB-RS485 adapter; if it still does not "
                                "appear, check its driver in Device Manager › Ports (COM & LPT).")
        elif wanted and wanted != self.port_name():
            self.status.setText(f"{wanted} is no longer present; selected {self.port_name()} instead.")
        elif self.status.text().startswith(("No COM ports", "COM", "/dev")) or "no longer present" in self.status.text():
            self.status.setText("Disconnected")

    def port_name(self) -> str:
        data = self.port.currentData()
        text = self.port.currentText().split("  (")[0].strip()
        return data if data and self.port.currentText().startswith(str(data)) else text

    def available_ports(self) -> list[str]:
        return [d for d, _ in self._known]

    def load(self, c: ConnectionSettings, variant: int):
        if c.port:
            i = self.port.findData(c.port)
            if i >= 0:
                self.port.setCurrentIndex(i)
            else:  # saved port missing: fall back to what is plugged in now
                self.port.setEditText(c.port)
                self.refresh_ports()
        self.baud.setCurrentIndex(max(0, self.baud.findData(c.baud)))
        self.fmt.setCurrentIndex(max(0, self.fmt.findData(c.stop_bits)))
        self.address.setValue(c.address)
        self.mode.setCurrentIndex(max(0, self.mode.findData(c.mode)))
        self.sim.setChecked(c.simulator)
        self.variant.setCurrentIndex(max(0, self.variant.findData(variant)))

    def store(self, c: ConnectionSettings) -> int:
        c.port = self.port_name(); c.baud = self.baud.currentData(); c.stop_bits = self.fmt.currentData()
        c.address = self.address.value(); c.mode = self.mode.currentData(); c.simulator = self.sim.isChecked()
        return self.variant.currentData()


class LoggingPanel(QWidget):
    startRequested = Signal()
    stopRequested = Signal()
    rateChanged = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        rate_box = QGroupBox("Sampling")
        rf = QFormLayout(rate_box)
        self.by_rate = QRadioButton("Sampling rate"); self.by_interval = QRadioButton("Time interval")
        self.by_rate.setChecked(True)
        rr = QHBoxLayout(); rr.addWidget(self.by_rate); rr.addWidget(self.by_interval)
        self.rate = QDoubleSpinBox(); self.rate.setRange(1, 320); self.rate.setDecimals(0)
        self.rate.setSuffix(" samples/s"); self.rate.setSpecialValueText("below 1 sample/s")
        self.interval = QDoubleSpinBox(); self.interval.setRange(1, 1e7); self.interval.setDecimals(0)
        self.iunit = QComboBox(); self.iunit.addItems(list(rates.INTERVAL_UNITS))
        ir = QHBoxLayout(); ir.addWidget(self.interval, 1); ir.addWidget(self.iunit)
        self.max_lbl = QLabel()
        self.max_lbl.setWordWrap(True)
        self.max_lbl.setStyleSheet("color:#555")
        note = QLabel("Sets how often data is written to the log file and added to the charts. "
                      "Live readings always update every 100 ms.")
        note.setWordWrap(True); note.setStyleSheet("color:#555")
        rf.addRow(rr); rf.addRow("Rate", self.rate); rf.addRow("Interval", ir); rf.addRow(note); rf.addRow(self.max_lbl)
        lay.addWidget(rate_box)

        file_box = QGroupBox("Log file (CSV)")
        ff = QFormLayout(file_box)
        self.folder = QLineEdit()
        browse = QPushButton("…"); browse.setFixedWidth(30); browse.clicked.connect(self._browse)
        fr = QHBoxLayout(); fr.addWidget(self.folder, 1); fr.addWidget(browse)
        self.prefix = QLineEdit()
        self.include_raw = QCheckBox("Include raw values")
        self.delim = QComboBox(); self.delim.addItem("Comma ,", ","); self.delim.addItem("Semicolon ;", ";")
        self.decimal = QComboBox(); self.decimal.addItem("Point .", "."); self.decimal.addItem("Comma ,", ",")
        self.datefmt = QComboBox()
        for label, fmt in (("2026-12-03 10:30:00.123456", "%Y-%m-%d %H:%M:%S.%f"),
                           ("03/12/2026 10:30:00", "%d/%m/%Y %H:%M:%S"),
                           ("12/03/2026 10:30:00", "%m/%d/%Y %H:%M:%S")):
            self.datefmt.addItem(label, fmt)
        ff.addRow("Folder", fr); ff.addRow("File name prefix", self.prefix); ff.addRow("", self.include_raw)
        ff.addRow("Delimiter", self.delim); ff.addRow("Decimal", self.decimal); ff.addRow("Date format", self.datefmt)
        lay.addWidget(file_box)

        trig = QGroupBox("Triggers")
        tf = QFormLayout(trig)
        self.start_mode = QComboBox()
        for label, key in (("Manual", "manual"), ("When channel rises above", "value"), ("At clock time", "time")):
            self.start_mode.addItem(label, key)
        self.start_ch = QSpinBox(); self.start_ch.setRange(1, 9); self.start_ch.setPrefix("Ch")
        self.start_val = QDoubleSpinBox(); self.start_val.setRange(-1e9, 1e9); self.start_val.setDecimals(4)
        self.start_time = QTimeEdit(); self.start_time.setDisplayFormat("HH:mm:ss")
        sr = QHBoxLayout(); sr.addWidget(self.start_ch); sr.addWidget(self.start_val, 1); sr.addWidget(self.start_time)
        self.stop_mode = QComboBox()
        for label, key in (("Manual", "manual"), ("After duration", "duration"), ("When channel falls below", "value")):
            self.stop_mode.addItem(label, key)
        self.stop_dur = QDoubleSpinBox(); self.stop_dur.setRange(0.1, 1e7); self.stop_dur.setSuffix(" s")
        self.stop_ch = QSpinBox(); self.stop_ch.setRange(1, 9); self.stop_ch.setPrefix("Ch")
        self.stop_val = QDoubleSpinBox(); self.stop_val.setRange(-1e9, 1e9); self.stop_val.setDecimals(4)
        st = QHBoxLayout(); st.addWidget(self.stop_dur); st.addWidget(self.stop_ch); st.addWidget(self.stop_val, 1)
        tf.addRow("Start", self.start_mode); tf.addRow("", sr); tf.addRow("Stop", self.stop_mode); tf.addRow("", st)
        lay.addWidget(trig)
        self.start_mode.currentIndexChanged.connect(self._trigger_ui)
        self.stop_mode.currentIndexChanged.connect(self._trigger_ui)

        self.run_btn = QPushButton("● Start logging")
        self.run_btn.setCheckable(True)
        self.run_btn.setStyleSheet("QPushButton{font-weight:600; padding:8px}")
        self.run_btn.clicked.connect(lambda on: (self.startRequested if on else self.stopRequested).emit())
        self.state = QLabel("Not logging")
        self.state.setWordWrap(True)
        lay.addWidget(self.run_btn); lay.addWidget(self.state); lay.addStretch(1)

        self._max = 100.0
        self._rate = 1.0
        self._sync = False
        self.by_rate.toggled.connect(self._mode_ui)
        self.rate.valueChanged.connect(self._rate_edited)
        self.interval.valueChanged.connect(self._interval_edited)
        self.iunit.currentIndexChanged.connect(self._unit_changed)
        self._mode_ui()
        self._trigger_ui()

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Log folder", self.folder.text())
        if d:
            self.folder.setText(d)

    def _trigger_ui(self):
        sm, tm = self.start_mode.currentData(), self.stop_mode.currentData()
        self.start_ch.setVisible(sm == "value"); self.start_val.setVisible(sm == "value")
        self.start_time.setVisible(sm == "time")
        self.stop_dur.setVisible(tm == "duration")
        self.stop_ch.setVisible(tm == "value"); self.stop_val.setVisible(tm == "value")

    def _mode_ui(self):
        r = self.by_rate.isChecked()
        self.rate.setEnabled(r); self.interval.setEnabled(not r); self.iunit.setEnabled(not r)
        self._sync = True
        self.rate.setMinimum(1 if r else 0)
        self._sync = False
        if r and self._rate < 1:
            self._apply(1.0)
        elif not r:
            self.set_rate(self._rate)

    def rate_value(self) -> float:
        """The logging rate in samples/s (may be below 1 when set by interval)."""
        return self._rate

    def set_limit(self, max_rate: float, baud: int, mode: str):
        self._max = max_rate
        mode_txt = "high-speed" if mode == rates.MODE_STREAM else "standard"
        self.max_lbl.setText(f"Maximum for {baud} baud, {mode_txt} mode: {max_rate:g} samples/s "
                             f"(interval {1000.0 / max_rate:.2f} ms).")
        if self._rate > max_rate:
            self.set_rate(max_rate, clamped=True)

    def _rate_edited(self, v):
        if self._sync:
            return
        self._apply(v)

    def _interval_edited(self, v):
        if self._sync:
            return
        self._apply(rates.interval_to_rate(v, self.iunit.currentText()))

    def _unit_changed(self):
        self.set_rate(self._rate)

    def _apply(self, rate_hz):
        clamped = rate_hz > self._max
        self.set_rate(min(rate_hz, self._max), clamped=clamped)
        self.rateChanged.emit(self._rate)

    def set_rate(self, rate_hz: float, clamped: bool = False):
        self._sync = True
        self._rate = max(rates.MIN_RATE, float(rate_hz))
        self.rate.setValue(self._rate if self._rate >= 1 else self.rate.minimum())
        self.interval.setValue(rates.rate_to_interval(self._rate, self.iunit.currentText()))
        self._sync = False
        if clamped:
            self.max_lbl.setText(self.max_lbl.text().split("  Capped")[0] + "  Capped to the maximum.")

    def load(self, s: LoggingSettings):
        self.iunit.setCurrentText(s.interval_unit)
        self.set_rate(s.rate_hz)
        self.by_rate.setChecked(s.entry_mode == "rate"); self.by_interval.setChecked(s.entry_mode != "rate")
        self.folder.setText(s.folder); self.prefix.setText(s.file_prefix); self.include_raw.setChecked(s.include_raw)
        self.delim.setCurrentIndex(max(0, self.delim.findData(s.delimiter)))
        self.decimal.setCurrentIndex(max(0, self.decimal.findData(s.decimal)))
        self.datefmt.setCurrentIndex(max(0, self.datefmt.findData(s.date_format)))
        self.start_mode.setCurrentIndex(max(0, self.start_mode.findData(s.start_trigger)))
        self.start_ch.setValue(s.start_channel); self.start_val.setValue(s.start_value)
        self.start_time.setTime(QTime.fromString(s.start_time, "HH:mm:ss"))
        self.stop_mode.setCurrentIndex(max(0, self.stop_mode.findData(s.stop_trigger)))
        self.stop_dur.setValue(s.stop_duration_s); self.stop_ch.setValue(s.stop_channel); self.stop_val.setValue(s.stop_value)

    def store(self, s: LoggingSettings):
        s.entry_mode = "rate" if self.by_rate.isChecked() else "interval"
        s.rate_hz = self._rate; s.interval_unit = self.iunit.currentText()
        s.folder = self.folder.text(); s.file_prefix = self.prefix.text() or "i369_log"
        s.include_raw = self.include_raw.isChecked(); s.delimiter = self.delim.currentData()
        s.decimal = self.decimal.currentData(); s.date_format = self.datefmt.currentData()
        s.start_trigger = self.start_mode.currentData(); s.start_channel = self.start_ch.value()
        s.start_value = self.start_val.value(); s.start_time = self.start_time.time().toString("HH:mm:ss")
        s.stop_trigger = self.stop_mode.currentData(); s.stop_duration_s = self.stop_dur.value()
        s.stop_channel = self.stop_ch.value(); s.stop_value = self.stop_val.value()

    def set_running(self, on: bool):
        self.run_btn.setChecked(on)
        self.run_btn.setText("■ Stop logging" if on else "● Start logging")


class ChannelTable(QWidget):
    changed = Signal()
    tareRequested = Signal(int)
    clearTareRequested = Signal(int)
    calibrateRequested = Signal(int)
    deviceZeroRequested = Signal(int)

    COLS = ["On", "Name", "Sensor", "Calibration", "Unit", "Decimals", "Colour", "Raw (mV/V)", "Value",
            "", "", "", ""]

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.Stretch)
        h.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        lay.addWidget(self.table)
        self.hint = QLabel("Pick a sensor from the sensor library, then the calibration to use. "
                           "Channels without a sensor show the bridge signal in mV/V.")
        self.hint.setStyleSheet("color:#555")
        lay.addWidget(self.hint)
        self.project: Project | None = None
        self._building = False

    def rebuild(self, project: Project, library: SensorLibrary):
        self._building = True
        self.project = project
        t = self.table
        t.clearContents()
        t.setRowCount(0)
        t.setRowCount(project.variant)
        sensors = library.all()
        for r in range(project.variant):
            ch = r + 1
            c = project.channels[r]
            on = QCheckBox(); on.setChecked(c.enabled)
            on.toggled.connect(lambda v, i=r: self._set(i, "enabled", v))
            t.setCellWidget(r, 0, on)
            name = QLineEdit(c.name)
            name.editingFinished.connect(lambda i=r, w=name: self._set(i, "name", w.text()))
            t.setCellWidget(r, 1, name)
            sensor = QComboBox(); sensor.addItem("— none (raw) —", "")
            for s in sensors:
                cal = s.active
                sensor.addItem(f"{s.label()}" + ("" if cal else "  [not calibrated]"), s.id)
            sensor.setCurrentIndex(max(0, sensor.findData(c.sensor_id)))
            sensor.currentIndexChanged.connect(lambda _i, i=r, w=sensor: self._sensor(i, w.currentData(), library))
            t.setCellWidget(r, 2, sensor)
            s = library.get(c.sensor_id)
            calc = QComboBox()
            if s and s.calibrations:
                act = s.active
                calc.addItem(f"Sensor's active ({act.id}, {act.date})" if act else "Sensor's active", "")
                for cal in reversed(s.calibrations):
                    calc.addItem(f"{cal.id}  {cal.date}  [{cal.unit}]", cal.id)
                calc.setCurrentIndex(max(0, calc.findData(c.calibration_id)))
            else:
                calc.addItem("— none —", ""); calc.setEnabled(False)
            calc.currentIndexChanged.connect(lambda _i, i=r, w=calc: self._calibration(i, w.currentData(), library))
            t.setCellWidget(r, 3, calc)
            unit = QComboBox()
            if s:
                unit.addItems(project.units.names_for(s.sensor_type))
                unit.setCurrentText(c.unit or (s.active.unit if s.active else ""))
            else:
                unit.addItem("mV/V"); unit.setEnabled(False)
            unit.currentTextChanged.connect(lambda v, i=r: self._unit(i, v))
            t.setCellWidget(r, 4, unit)
            dec = QSpinBox(); dec.setRange(0, 8); dec.setValue(c.decimals)
            dec.valueChanged.connect(lambda v, i=r: self._set(i, "decimals", v))
            t.setCellWidget(r, 5, dec)
            col = ColorButton(c.color)
            col.colorChanged.connect(lambda v, i=r: self._set(i, "color", v))
            t.setCellWidget(r, 6, col)
            for k in (7, 8):
                it = QTableWidgetItem("—"); it.setFlags(Qt.ItemIsEnabled)
                it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                t.setItem(r, k, it)
            for k, (text, sig, tip) in enumerate((
                    ("Tare", self.tareRequested, "Software zero: subtract the current value"),
                    ("Clear tare", self.clearTareRequested, "Remove the software tare"),
                    ("Zero logger", self.deviceZeroRequested, "Zero this channel inside the logger"),
                    ("Calibrate…", self.calibrateRequested, "Calibrate the sensor on this channel"))):
                b = QPushButton(text); b.setToolTip(tip)
                b.clicked.connect(lambda _=False, s=sig, chn=ch: s.emit(chn))
                t.setCellWidget(r, 9 + k, b)
        self._building = False

    def _set(self, i, attr, v):
        if self._building:
            return
        setattr(self.project.channels[i], attr, v)
        self.changed.emit()

    def _sensor(self, i, sensor_id, library):
        if self._building:
            return
        c = self.project.channels[i]
        c.sensor_id = sensor_id
        c.calibration_id = ""
        s = library.get(sensor_id)
        c.unit = (s.active.unit if s and s.active else (s.capacity_unit if s else "mV/V")) or "mV/V"
        c.tare = 0.0
        if s and (not c.name.strip() or c.name.startswith("Channel ")):
            c.name = s.name
        # rebuild after this signal returns: the combo box that sent it is replaced
        QTimer.singleShot(0, lambda: (self.rebuild(self.project, library), self.changed.emit()))

    def _calibration(self, i, cal_id, library):
        if self._building:
            return
        c = self.project.channels[i]
        c.calibration_id = cal_id or ""
        s = library.get(c.sensor_id)
        cal = next((x for x in s.calibrations if x.id == cal_id), None) if s else None
        cal = cal or (s.active if s else None)
        if cal and cal.unit:
            c.unit = cal.unit
        c.tare = 0.0
        QTimer.singleShot(0, lambda: (self.rebuild(self.project, library), self.changed.emit()))

    def _unit(self, i, unit):
        if self._building:
            return
        self.project.channels[i].unit = unit
        self.project.channels[i].tare = 0.0
        self.changed.emit()

    def show_values(self, raws: dict[int, float], values: dict[int, float], decimals: dict[int, int]):
        for r in range(self.table.rowCount()):
            ch = r + 1
            if ch in raws:
                self.table.item(r, 7).setText(f"{raws[ch]:.6g}")
                self.table.item(r, 8).setText(f"{values[ch]:.{decimals.get(ch, 3)}f}")


CHANNEL_PARAMS = [
    ("Zero point", R.CH_ZERO_POINT), ("Coefficient", R.CH_COEFFICIENT), ("Sensitivity (mV/V)", R.CH_SENSITIVITY),
    ("Hardware full", R.CH_HW_FULL), ("Hardware zero", R.CH_HW_ZERO), ("Sensor range", R.CH_SENSOR_RANGE),
]


class DeviceParamsDialog(QDialog):
    """Read and write the logger's filter and zero settings, and show each channel's internal scaling."""

    def __init__(self, read_fn, write_fn, parent=None, channels: int = 9, raw_fn=None,
                 chan_fn=None, digital_cal_fn=None, command_fn=None):
        super().__init__(parent)
        self.setWindowTitle("Logger parameters")
        self.resize(820, 640)
        self.read_fn, self.write_fn = read_fn, write_fn
        self.channels, self.raw_fn = channels, raw_fn
        self.chan_fn, self.digital_cal_fn, self.command_fn = chan_fn, digital_cal_fn, command_fn
        outer = QVBoxLayout(self)
        box = QGroupBox("Channel scaling inside the logger (read only)")
        bl = QVBoxLayout(box)
        self.ch_table = QTableWidget(channels, len(CHANNEL_PARAMS) + 1)
        self.ch_table.setHorizontalHeaderLabels([n for n, _ in CHANNEL_PARAMS] + ["Live (mV/V)"])
        self.ch_table.setVerticalHeaderLabels([f"Ch{i + 1}" for i in range(channels)])
        self.ch_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        bl.addWidget(self.ch_table)
        copy = QPushButton("Copy table"); copy.clicked.connect(self._copy)
        bl.addWidget(copy, 0, Qt.AlignRight)
        outer.addWidget(box, 1)
        if digital_cal_fn is not None:
            dbox = QGroupBox("Digital calibration inside the logger (manual section 6.5)")
            dv = QVBoxLayout(dbox)
            dl = QHBoxLayout(); dv.addLayout(dl)
            self.dc_channel = QComboBox()
            for i in range(channels):
                self.dc_channel.addItem(f"Ch{i + 1}", i + 1)
            self.dc_sens = QDoubleSpinBox(); self.dc_sens.setRange(0.5, 10.0); self.dc_sens.setDecimals(4)
            self.dc_sens.setValue(2.0); self.dc_sens.setSuffix(" mV/V")
            self.dc_range = QSpinBox(); self.dc_range.setRange(100, 999999); self.dc_range.setValue(10000)
            self.dc_range.setToolTip("The reading the logger shows when the sensor gives its full rated output.")
            dc = QPushButton("Apply digital calibration"); dc.clicked.connect(self._digital_cal)
            for w in (QLabel("Channel"), self.dc_channel, QLabel("Sensitivity"), self.dc_sens,
                      QLabel("Full-scale reading"), self.dc_range, dc):
                dl.addWidget(w)
            if command_fn is not None:
                hl = QHBoxLayout(); dv.addLayout(hl)
                hz = QPushButton("Save hardware zero (sensor released)")
                hz.clicked.connect(lambda: self._hw_save(R.CMD_HW_ZERO_SAVE_BASE, "Hardware zero"))
                hf = QPushButton("Save hardware full (sensor at full output)")
                hf.clicked.connect(lambda: self._hw_save(R.CMD_HW_FULL_SAVE_BASE, "Hardware full"))
                hl.addWidget(QLabel("Capture the sensor's real signal:")); hl.addWidget(hz); hl.addWidget(hf)
            outer.addWidget(dbox)
        gbox = QGroupBox("Filter and zero settings")
        outer.addWidget(gbox)
        f = QFormLayout(gbox)
        self.spins = {}
        for label, (addr, lo, hi) in R.EDITABLE_PARAMS.items():
            s = QDoubleSpinBox(); s.setRange(lo, hi); s.setDecimals(0)
            self.spins[addr] = s
            f.addRow(label, s)
        row = QHBoxLayout()
        rb = QPushButton("Read from logger"); rb.clicked.connect(self.read_all)
        wb = QPushButton("Write to logger"); wb.clicked.connect(self.write_all)
        row.addWidget(rb); row.addWidget(wb)
        f.addRow(row)
        bb = QDialogButtonBox(QDialogButtonBox.Close); bb.rejected.connect(self.reject)
        outer.addWidget(bb)
        self.read_all()

    def read_all(self):
        try:
            for addr, s in self.spins.items():
                s.setValue(self.read_fn(addr))
            raws = self.raw_fn() if self.raw_fn else {}
            for i in range(self.channels):
                vals = self.chan_fn(i + 1) if self.chan_fn else \
                    {off: self.read_fn(R.channel_param_address(i + 1, off)) for _n, off in CHANNEL_PARAMS}
                for j, (_n, off) in enumerate(CHANNEL_PARAMS):
                    self.ch_table.setItem(i, j, QTableWidgetItem(f"{vals[off]:.6g}"))
                r = raws.get(i + 1)
                self.ch_table.setItem(i, len(CHANNEL_PARAMS), QTableWidgetItem("" if r is None else f"{r:.6g}"))
        except Exception as e:
            QMessageBox.warning(self, "Logger parameters", f"Could not read parameters: {e}")

    def _hw_save(self, base: int, what: str):
        ch = self.dc_channel.currentData()
        if QMessageBox.question(self, what, f"Store Ch{ch}'s present input signal as its {what.lower()} "
                                f"inside the logger?", QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            self.command_fn(base + ch)
        except Exception as e:
            QMessageBox.warning(self, what, f"{what} save failed: {e}")
            return
        self.read_all()

    def _digital_cal(self):
        ch = self.dc_channel.currentData()
        sens, rng = self.dc_sens.value(), self.dc_range.value()
        hw = {}
        try:
            cur = self.chan_fn(ch) if self.chan_fn else {}
        except Exception:
            cur = {}
        if cur.get(R.CH_HW_FULL, 1) == 0:
            ans = QMessageBox.question(
                self, "Digital calibration",
                f"Ch{ch} has Hardware full = 0, which a factory reset can leave behind. The logger's digital "
                f"calibration scales from this reference, so it cannot work while it is 0.\n\n"
                f"Restore the manual's factory reference first (Hardware zero {R.FACTORY_HW_ZERO}, "
                f"Hardware full {R.FACTORY_HW_FULL})?",
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
            if ans == QMessageBox.Cancel:
                return
            if ans == QMessageBox.Yes:
                hw = {"hw_full": R.FACTORY_HW_FULL, "hw_zero": R.FACTORY_HW_ZERO}
        if QMessageBox.question(
                self, "Digital calibration",
                f"Set Ch{ch} to {sens:.4f} mV/V and full-scale reading {rng}, then run the logger's digital "
                f"calibration? The channel's previous calibration inside the logger is replaced.",
                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            self.digital_cal_fn(ch, sens, rng, **hw)
        except Exception as e:
            QMessageBox.warning(self, "Digital calibration", f"Digital calibration failed: {e}")
            return
        self.read_all()
        try:
            after = self.chan_fn(ch) if self.chan_fn else {}
        except Exception:
            after = {}
        state = "  ".join(f"{n}: {after[off]:.6g}" for n, off in CHANNEL_PARAMS if off in after)
        QMessageBox.information(self, "Digital calibration",
                                f"Command sent. Ch{ch} in the logger now reads back:\n{state}\n\n"
                                f"Release the sensor and zero Ch{ch}. At full rated output it should then read "
                                f"about {rng} (the logger's display decimals still apply).")

    def _copy(self):
        from PySide6.QtWidgets import QApplication
        t = self.ch_table
        rows = ["\t".join(["Channel"] + [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())])]
        for r in range(t.rowCount()):
            rows.append("\t".join([f"Ch{r + 1}"] + [(t.item(r, c).text() if t.item(r, c) else "")
                                                   for c in range(t.columnCount())]))
        QApplication.clipboard().setText("\n".join(rows))

    def write_all(self):
        try:
            for addr, s in self.spins.items():
                self.write_fn(addr, s.value())
            QMessageBox.information(self, "Logger parameters", "Parameters written.")
        except Exception as e:
            QMessageBox.warning(self, "Logger parameters", f"Could not write parameters: {e}")
