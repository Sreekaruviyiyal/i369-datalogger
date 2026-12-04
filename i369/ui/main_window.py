"""Main window: ties the panels, the acquisition engine and the data store together."""
from __future__ import annotations

import datetime as dt
import json
import os
import time

import numpy as np
from PySide6.QtCore import QByteArray, QSettings, QStandardPaths, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDockWidget, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QMainWindow,
    QMessageBox, QPushButton, QScrollArea, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from .. import APP_NAME, COMPANY, __version__
from ..core import rates
from ..core import registers as R
from ..core.acquisition import Acquisition
from ..core.csvlog import ColumnInfo, CsvLogger, read_log
from ..core.device import ModbusDevice, StreamDevice, open_serial, port_rank
from ..core.project import PROJECT_EXT, ChartConfig, Project
from ..core.registers import MAX_CHANNELS
from ..core.sensors import LIBRARY_EXT, Sensor, SensorLibrary
from ..core.simulator import FakeI369Serial
from ..core.triggers import TriggerState
from .calibration_wizard import CalibrationWizard
from .charts import ChartDialog, ChartWidget
from .common import app_icon, asset
from .indicators import IndicatorBoard, StyleDialog, copy_style
from .panels import ChannelTable, ConnectionPanel, DeviceParamsDialog, LoggingPanel
from .sensor_library import SensorLibraryDialog
from .session import ChannelProcessor, DataStore

UI_MS = 25
READOUT_TICKS = 4  # live readings every 100 ms
LIVE_RATE = 10.0  # samples/s read for live readings


def data_dir() -> str:
    d = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)
    os.makedirs(d, exist_ok=True)
    return d


def default_log_dir() -> str:
    docs = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or os.path.expanduser("~")
    return os.path.join(docs, "i369 Logs")


class FullScreenIndicators(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent, Qt.Window)
        self.setWindowTitle(f"{APP_NAME}: indicators")
        self.setWindowIcon(app_icon())
        self.board = IndicatorBoard()
        lay = QVBoxLayout(self)
        lay.addWidget(self.board)
        self.setStyleSheet("background:#0b0f12")

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Escape, Qt.Key_F11):
            self.close()
        else:
            super().keyPressEvent(e)


class MainWindow(QMainWindow):
    def __init__(self, library_path: str | None = None, project_path: str | None = None, restore_last: bool = True):
        super().__init__()
        self.setWindowIcon(app_icon())
        self.resize(1400, 860)
        self.settings = QSettings()
        self.library = SensorLibrary.load(library_path or os.path.join(data_dir(), "SensorLibrary" + LIBRARY_EXT))
        self.project = Project()
        self.project_path: str | None = None
        self._saved_json = ""
        self.store = DataStore()  # samples at the logging interval: charts and review
        self.live = DataStore(capacity=50_000)  # every sample read: live readings and calibration capture
        self._next_rec = None
        self.acq: Acquisition | None = None
        self.fake: FakeI369Serial | None = None
        self.processors: dict[int, ChannelProcessor] = {}
        self.last_raw: dict[int, float] = {}
        self.last_val: dict[int, float] = {}
        self.logger: CsvLogger | None = None
        self.log_state = "idle"  # idle | armed | logging
        self.log_t0 = 0.0
        self.trigger: TriggerState | None = None
        self.review: dict | None = None
        self.paused = False
        self.fullscreen: FullScreenIndicators | None = None
        self.chart_widgets: list[ChartWidget] = []
        self._tick_n = 0

        self._build_ui()
        self._build_menus()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(UI_MS)

        path = project_path
        if path is None and restore_last and self.settings.value("reopen_last", True, type=bool):
            last = self.recent()[:1]
            path = last[0] if last and os.path.exists(last[0]) else None
        if path:
            self.open_project(path)
        else:
            self.apply_project()

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)

        ind = QWidget(); il = QVBoxLayout(ind)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Columns"))
        self.ind_cols = QSpinBox(); self.ind_cols.setRange(1, 9)
        self.ind_cols.valueChanged.connect(self._ind_cols_changed)
        bar.addWidget(self.ind_cols)
        for text, slot in (("Tare all", self.tare_all), ("Reset peaks", lambda: self.board.reset_peaks()),
                           ("Style all…", lambda: self.edit_style(None)), ("Full screen", self.show_fullscreen)):
            b = QPushButton(text); b.clicked.connect(slot); bar.addWidget(b)
        bar.addStretch(1)
        il.addLayout(bar)
        self.board = IndicatorBoard()
        self.board.styleRequested.connect(self.edit_style)
        self.board.tareRequested.connect(self.tare)
        il.addWidget(self.board, 1)
        self.tabs.addTab(ind, "Indicators")

        ch = QWidget(); cl = QVBoxLayout(ch)
        cbar = QHBoxLayout()
        add = QPushButton("+ Add chart"); add.clicked.connect(self.add_chart); cbar.addWidget(add)
        cbar.addWidget(QLabel("Columns"))
        self.chart_cols = QSpinBox(); self.chart_cols.setRange(1, 3); self.chart_cols.setValue(1)
        self.chart_cols.valueChanged.connect(self._layout_charts)
        cbar.addWidget(self.chart_cols)
        self.pause_box = QCheckBox("Pause"); self.pause_box.toggled.connect(lambda v: setattr(self, "paused", v))
        cbar.addWidget(self.pause_box)
        self.review_lbl = QLabel(""); self.review_lbl.setStyleSheet("color:#b26a00; font-weight:600")
        cbar.addWidget(self.review_lbl)
        cbar.addStretch(1)
        cl.addLayout(cbar)
        scroll = QScrollArea(); scroll.setWidgetResizable(True)
        self.chart_host = QWidget(); self.chart_grid = QGridLayout(self.chart_host)
        scroll.setWidget(self.chart_host)
        cl.addWidget(scroll, 1)
        self.tabs.addTab(ch, "Charts")

        self.channel_table = ChannelTable()
        self.channel_table.changed.connect(self.channels_changed)
        self.channel_table.tareRequested.connect(self.tare)
        self.channel_table.clearTareRequested.connect(self.clear_tare)
        self.channel_table.calibrateRequested.connect(self.calibrate_channel)
        self.channel_table.deviceZeroRequested.connect(self.device_zero)
        self.tabs.addTab(self.channel_table, "Channels")

        self.conn = ConnectionPanel()
        self.conn.connectRequested.connect(self.connect_device)
        self.conn.disconnectRequested.connect(self.disconnect_device)
        self.conn.detectRequested.connect(self.detect_variant)
        self.conn.changed.connect(self._conn_changed)
        d1 = QDockWidget("Connection", self); d1.setObjectName("dock_connection"); d1.setWidget(self.conn)
        self.addDockWidget(Qt.LeftDockWidgetArea, d1)
        self.logp = LoggingPanel()
        self.logp.startRequested.connect(self.start_logging)
        self.logp.stopRequested.connect(self.stop_logging)
        self.logp.rateChanged.connect(self._rate_changed)
        d2 = QDockWidget("Logging", self); d2.setObjectName("dock_logging"); d2.setWidget(self.logp)
        self.addDockWidget(Qt.LeftDockWidgetArea, d2)
        self.docks = (d1, d2)

        sb = self.statusBar()
        self.st_conn = QLabel("Disconnected"); self.st_rate = QLabel(""); self.st_log = QLabel("")
        for w in (self.st_conn, self.st_rate, self.st_log):
            sb.addPermanentWidget(w)

    def _build_menus(self):
        m = self.menuBar()
        f = m.addMenu("&File")
        self._act(f, "&New project", self.new_project, QKeySequence.New)
        self._act(f, "&Open project…", self.open_project_dialog, QKeySequence.Open)
        self.recent_menu = f.addMenu("Open &recent")
        self._act(f, "&Save project", self.save_project, QKeySequence.Save)
        self._act(f, "Save project &as…", self.save_project_as, QKeySequence.SaveAs)
        f.addSeparator()
        self._act(f, "Open log for &review…", self.open_review)
        self._act(f, "&Close review", self.close_review)
        f.addSeparator()
        self.reopen_act = QAction("Reopen last project on start", self, checkable=True)
        self.reopen_act.setChecked(self.settings.value("reopen_last", True, type=bool))
        self.reopen_act.toggled.connect(lambda v: self.settings.setValue("reopen_last", v))
        f.addAction(self.reopen_act)
        f.addSeparator()
        self._act(f, "E&xit", self.close, QKeySequence.Quit)
        d = m.addMenu("&Device")
        self._act(d, "&Connect / disconnect", lambda: self.conn.connect_btn.click(), "F5")
        self._act(d, "Zero &all channels in logger", lambda: self.device_zero(None))
        self._act(d, "Logger &parameters…", self.device_params)
        self._act(d, "mV/V &scale…", self.edit_mvv_scale)
        self._act(d, "Restore logger &factory settings…", self.factory_reset)
        s = m.addMenu("&Sensors")
        self._act(s, "Sensor &library…", self.open_library, "Ctrl+L")
        self._act(s, "Add &custom unit…", self.add_custom_unit)
        v = m.addMenu("&View")
        for dock in self.docks:
            v.addAction(dock.toggleViewAction())
        self._act(v, "Full-screen &indicators", self.show_fullscreen, "F11")
        h = m.addMenu("&Help")
        self._act(h, "&About", self.about)
        self._refresh_recent()

    def _act(self, menu, text, slot, shortcut=None):
        a = QAction(text, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        a.triggered.connect(slot)
        menu.addAction(a)
        return a

    # ------------------------------------------------------------ project
    def apply_project(self):
        p = self.project
        self.setWindowTitle(f"{p.name} - {APP_NAME}")
        self.conn.load(p.connection, p.variant)
        self.logp.load(p.logging)
        if not p.logging.folder:
            self.logp.folder.setText(default_log_dir())
        self.ind_cols.blockSignals(True); self.ind_cols.setValue(p.indicator_columns); self.ind_cols.blockSignals(False)
        if p.window_geometry:
            self.restoreGeometry(QByteArray.fromBase64(p.window_geometry.encode()))
        if p.window_state:
            self.restoreState(QByteArray.fromBase64(p.window_state.encode()))
        self._conn_changed()
        self.chart_widgets_clear()
        self.channels_changed(rebuild_table=True)

    def collect_project(self) -> Project:
        p = self.project
        p.variant = self.conn.store(p.connection)
        self.logp.store(p.logging)
        p.indicator_columns = self.ind_cols.value()
        p.charts = [w.cfg for w in self.chart_widgets]
        used = {c.sensor_id for c in p.channels if c.sensor_id}
        p.embedded_sensors = [self.library.get(i).to_dict() for i in used if self.library.get(i)]
        p.window_geometry = bytes(self.saveGeometry().toBase64()).decode()
        p.window_state = bytes(self.saveState().toBase64()).decode()
        return p

    def _project_json(self) -> str:
        d = self.collect_project().to_dict()
        d.pop("window_geometry", None); d.pop("window_state", None)
        return json.dumps(d, sort_keys=True)

    def maybe_save(self) -> bool:
        if self._project_json() == self._saved_json:
            return True
        r = QMessageBox.question(self, APP_NAME, "Save changes to the project?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return self.save_project()
        return r == QMessageBox.Discard

    def new_project(self):
        if not self.maybe_save():
            return
        self.project = Project()
        self.project_path = None
        self.apply_project()
        self._saved_json = self._project_json()

    def open_project_dialog(self):
        if not self.maybe_save():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Open project", self._last_dir(), f"i369 project (*{PROJECT_EXT})")
        if path:
            self.open_project(path)

    def open_project(self, path: str):
        try:
            p = Project.load(path)
        except Exception as e:
            QMessageBox.warning(self, "Open project", f"Could not open {path}:\n{e}")
            return
        if p.embedded_sensors:
            if self.library.merge([Sensor.from_dict(s) for s in p.embedded_sensors]):
                self.library.save()
        self.project = p
        self.project_path = path
        self.apply_project()
        self._add_recent(path)
        self._saved_json = self._project_json()

    def save_project(self) -> bool:
        if not self.project_path:
            return self.save_project_as()
        p = self.collect_project()
        try:
            p.save(self.project_path)
        except OSError as e:
            QMessageBox.warning(self, "Save project", str(e))
            return False
        self._saved_json = self._project_json()
        self._add_recent(self.project_path)
        self.statusBar().showMessage(f"Saved {self.project_path}", 4000)
        return True

    def save_project_as(self) -> bool:
        path, _ = QFileDialog.getSaveFileName(self, "Save project", os.path.join(self._last_dir(), self.project.name + PROJECT_EXT),
                                              f"i369 project (*{PROJECT_EXT})")
        if not path:
            return False
        if not path.endswith(PROJECT_EXT):
            path += PROJECT_EXT
        self.project.name = os.path.splitext(os.path.basename(path))[0]
        self.project_path = path
        self.setWindowTitle(f"{self.project.name} - {APP_NAME}")
        return self.save_project()

    def recent(self) -> list[str]:
        v = self.settings.value("recent", [])
        return [v] if isinstance(v, str) else list(v or [])

    def _add_recent(self, path):
        r = [path] + [x for x in self.recent() if x != path]
        self.settings.setValue("recent", r[:8])
        self._refresh_recent()

    def _refresh_recent(self):
        self.recent_menu.clear()
        for p in self.recent():
            self.recent_menu.addAction(p, lambda _=False, x=p: (self.maybe_save() and self.open_project(x)))

    def _last_dir(self):
        r = self.recent()
        return os.path.dirname(r[0]) if r else os.path.expanduser("~")

    # ----------------------------------------------------------- channels
    def channel_names(self) -> dict[int, str]:
        return {i + 1: (c.name or f"Channel {i + 1}") for i, c in enumerate(self.project.channels)}

    def channels_changed(self, rebuild_table: bool = False):
        p = self.project
        self.processors = {ch: ChannelProcessor(p, self.library, ch) for ch in range(1, MAX_CHANNELS + 1)}
        if rebuild_table:
            self.channel_table.rebuild(p, self.library)
        active = p.active_channels
        info = {ch: (self.channel_names()[ch], self.processors[ch].unit, p.channels[ch - 1].decimals,
                     p.channels[ch - 1].style) for ch in active}
        self.board.rebuild(active, p.indicator_columns, info)
        if self.fullscreen:
            self.fullscreen.board.rebuild(active, p.indicator_columns, info)
        self._rebuild_charts()

    def _ind_cols_changed(self, v):
        self.project.indicator_columns = v
        self.channels_changed()

    def edit_style(self, ch: int | None):
        p = self.project
        base = p.channels[(ch or 1) - 1].style
        dlg = StyleDialog(base, self.channel_names()[ch] if ch else "all channels", self,
                          decimals=p.channels[(ch or 1) - 1].decimals)
        if ch is None:
            dlg.apply_all.setChecked(True)
        if dlg.exec():
            st = dlg.result_style()
            targets = range(1, MAX_CHANNELS + 1) if dlg.apply_all.isChecked() else [ch]
            for t in targets:
                p.channels[t - 1].style = copy_style(st)
                p.channels[t - 1].decimals = dlg.decimals.value()
            self.channels_changed(rebuild_table=True)

    def show_fullscreen(self):
        if self.fullscreen is None:
            self.fullscreen = FullScreenIndicators()
            self.fullscreen.board.styleRequested.connect(self.edit_style)
            self.fullscreen.board.tareRequested.connect(self.tare)
        self.channels_changed()
        self.fullscreen.showFullScreen()

    def tare(self, ch: int):
        if ch in self.last_raw:
            proc = self.processors[ch]
            self.project.channels[ch - 1].tare = float(proc.untared(self.last_raw[ch]))

    def tare_all(self):
        for ch in self.project.active_channels:
            self.tare(ch)

    def clear_tare(self, ch: int):
        self.project.channels[ch - 1].tare = 0.0

    def calibrate_channel(self, ch: int):
        sensor = self.library.get(self.project.channels[ch - 1].sensor_id)
        if sensor is None:
            QMessageBox.information(self, "Calibrate", "Assign a sensor to this channel first. "
                                    "The sensor library will open so you can create one.")
            self.open_library()
            return
        w = CalibrationWizard(sensor, self.project.units, base=sensor.active, default_channel=ch, parent=self,
                              **self._wizard_args())
        if w.exec() and w.result_cal:
            sensor.add_calibration(w.result_cal)
            self.library.save()
            self.project.channels[ch - 1].unit = w.result_cal.unit
            self.project.channels[ch - 1].calibration_id = w.result_cal.id
            self.project.channels[ch - 1].tare = 0.0
            self.channels_changed(rebuild_table=True)

    def _wizard_args(self) -> dict:
        return {"channels": list(range(1, self.project.variant + 1)), "channel_names": self.channel_names(),
                "raw_source": self.live.recent_raw}

    def open_library(self):
        dlg = SensorLibraryDialog(self.library, self.project.units, self._wizard_args(), self)
        dlg.exec()
        self.channels_changed(rebuild_table=True)

    def add_custom_unit(self):
        from PySide6.QtWidgets import QComboBox, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLineEdit
        from ..core.units import SENSOR_TYPE_NAMES, SENSOR_TYPES, Unit
        dlg = QDialog(self); dlg.setWindowTitle("Add custom unit")
        f = QFormLayout(dlg)
        typ = QComboBox(); typ.addItems(SENSOR_TYPE_NAMES)
        name = QLineEdit()
        factor = QDoubleSpinBox(); factor.setRange(1e-12, 1e12); factor.setDecimals(9); factor.setValue(1.0)
        offset = QDoubleSpinBox(); offset.setRange(-1e12, 1e12); offset.setDecimals(9)
        base = QLabel()
        typ.currentTextChanged.connect(lambda t: base.setText(f"1 new unit = factor × {SENSOR_TYPES[t][0].name} + offset"))
        typ.currentTextChanged.emit(typ.currentText())
        f.addRow("Sensor type", typ); f.addRow("Unit name", name); f.addRow("Factor", factor); f.addRow("Offset", offset)
        f.addRow(base)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept); bb.rejected.connect(dlg.reject); f.addRow(bb)
        if dlg.exec() and name.text().strip():
            self.project.units.add_custom(typ.currentText(), Unit(name.text().strip(), factor.value(), offset.value()))
            self.channels_changed(rebuild_table=True)

    # ------------------------------------------------------------- charts
    def _rebuild_charts(self):
        cfgs = [w.cfg for w in self.chart_widgets] if self.chart_widgets else list(self.project.charts)
        for w in self.chart_widgets:
            w.setParent(None); w.deleteLater()
        self.chart_widgets = []
        for cfg in cfgs:
            w = ChartWidget(cfg)
            w.configRequested.connect(self.configure_chart)
            w.removeRequested.connect(self.remove_chart)
            self.chart_widgets.append(w)
            self._apply_chart(w, cfg)
        self.project.charts = cfgs
        self._layout_charts()

    def _chart_meta(self):
        if self.review:
            return self.review["names"], self.review["units"], {i + 1: c.color for i, c in enumerate(self.project.channels)}
        names = self.channel_names()
        units = {ch: p.unit for ch, p in self.processors.items()}
        colors = {i + 1: c.color for i, c in enumerate(self.project.channels)}
        return names, units, colors

    def _apply_chart(self, w: ChartWidget, cfg: ChartConfig):
        names, units, colors = self._chart_meta()
        w.apply(cfg, names, units, colors)

    def _layout_charts(self):
        cols = self.chart_cols.value()
        for i, w in enumerate(self.chart_widgets):
            self.chart_grid.addWidget(w, i // cols, i % cols)

    def add_chart(self):
        act = self.project.active_channels
        cfg = ChartConfig(title=f"Chart {len(self.chart_widgets) + 1}", y_channels=act[:1])
        dlg = ChartDialog(cfg, list(range(1, self.project.variant + 1)), self.channel_names(), self)
        if dlg.exec():
            self.project.charts = [w.cfg for w in self.chart_widgets] + [dlg.result_config()]
            self.chart_widgets_clear()
            self._rebuild_charts()

    def chart_widgets_clear(self):
        for w in self.chart_widgets:
            w.setParent(None); w.deleteLater()
        self.chart_widgets = []

    def configure_chart(self, w: ChartWidget):
        dlg = ChartDialog(w.cfg, list(range(1, self.project.variant + 1)), self.channel_names(), self)
        if dlg.exec():
            w.cfg = dlg.result_config()
            self._apply_chart(w, w.cfg)
            self.project.charts = [x.cfg for x in self.chart_widgets]

    def remove_chart(self, w: ChartWidget):
        self.chart_widgets.remove(w)
        w.setParent(None); w.deleteLater()
        self.project.charts = [x.cfg for x in self.chart_widgets]
        self._layout_charts()

    # ---------------------------------------------------------- device
    def _conn_changed(self):
        v = self.conn.variant.currentData()
        if v and v != self.project.variant and not self.acq:
            self.project.variant = v
            self.channels_changed(rebuild_table=True)
        mode = self.conn.mode.currentData()
        baud = self.conn.baud.currentData()
        self.logp.set_limit(rates.max_rate(baud, mode, self.conn.variant.currentData()), baud, mode)

    def _device_factory(self):
        c = self.project.connection
        n = self.project.variant
        cls = StreamDevice if c.mode == rates.MODE_STREAM else ModbusDevice
        if c.simulator:
            if self.fake is None or self.fake.channels != n:
                self.fake = FakeI369Serial(address=c.address, channels=n)
            ser = self.fake
        else:
            ser = open_serial(c.port, c.baud, c.stop_bits, timeout=c.timeout_ms / 1000.0)
        dev = cls(ser, c.address, n) if cls is ModbusDevice else cls(ser, c.address, n, 1.0 / self._acq_rate())
        if not dev.ping() and not c.simulator and not dev.port_failed:
            # FR-02: the logger may be set to another baud rate; try the others before giving up
            for baud in (19200, 115200, 9600, 57600, 38400, 4800, 2400):
                if baud == c.baud:
                    continue
                try:
                    ser.baudrate = baud
                except Exception:
                    break
                if dev.ping():
                    self._found_baud = baud
                    c.baud = baud
                    return dev
        if dev.port_failed:
            dev.close()
            raise ConnectionError(f"Could not use {c.port}: {dev.last_error}\n\n"
                                  "Choose the USB-RS485 adapter's port (for example USB-SERIAL CH340/CH343, "
                                  "FTDI or CP210x).")
        if not dev.ping():
            dev.close()
            raise ConnectionError(
                f"The port {'(simulator)' if c.simulator else c.port} opened, but the logger did not answer.\n\n"
                f"Check: the logger is powered; A/B (D+/D-) wires are not swapped; baud rate ({c.baud}), "
                f"format and address ({c.address}) match the logger (factory setting 19200, 8N1, address 1).")
        return dev

    def connect_device(self):
        self.close_review()
        if not self.conn.sim.isChecked():
            wanted = self.conn.port_name()
            ports = self.conn.refresh_ports()  # always rescan: Windows may have renumbered the adapter
            if not ports:
                QMessageBox.warning(self, "Connect", "No COM ports were found.\n\nPlug in the USB-RS485 adapter. "
                                    "If it still does not appear, open Device Manager › Ports (COM & LPT); "
                                    "a yellow warning there means its driver (CH340, CP210x, FTDI or PL2303) "
                                    "needs installing.")
                self.conn.set_connected(False)
                return
            if wanted and wanted not in self.conn.available_ports():
                self.statusBar().showMessage(f"{wanted} is not present; trying {self.conn.port_name()}", 8000)
            desc = dict(ports).get(self.conn.port_name(), "")
            if port_rank(desc) == 2:
                usb = [d for d, ds in ports if port_rank(ds) == 0]
                hint = f" The USB adapter looks like {usb[0]} ({dict(ports)[usb[0]]})." if usb else ""
                if QMessageBox.question(self, "Connect", f"{self.conn.port_name()} is a {desc}, not a USB-RS485 "
                                        f"adapter.{hint}\n\nConnect to {self.conn.port_name()} anyway?") \
                        != QMessageBox.Yes:
                    if usb:
                        self.conn.port.setCurrentIndex(self.conn.port.findData(usb[0]))
                    self.conn.set_connected(False)
                    return
        self.project.variant = self.conn.store(self.project.connection)
        c = self.project.connection
        if not c.simulator and not c.port:
            QMessageBox.warning(self, "Connect", "Choose the COM port of the USB-RS485 adapter.")
            self.conn.set_connected(False)
            return
        if c.mode == rates.MODE_STREAM and not c.simulator:
            if QMessageBox.question(self, "High-speed mode",
                                    "High-speed mode switches the logger to streaming (active upload). "
                                    "The software switches it back to Modbus when you disconnect.\n\nContinue?") \
                    != QMessageBox.Yes:
                self.conn.set_connected(False)
                return
        self.acq = Acquisition(self._device_factory, self._acq_rate(), stream=c.mode == rates.MODE_STREAM)
        try:
            self.acq.start()
        except Exception as e:
            self.acq = None
            self.conn.set_connected(False)
            QMessageBox.warning(self, "Connect", str(e) or f"Could not connect: {e!r}")
            return
        self.store.clear(); self.live.clear(); self._next_rec = None
        self.channels_changed(rebuild_table=True)
        if getattr(self, "_found_baud", None):
            self.conn.baud.setCurrentIndex(self.conn.baud.findData(self._found_baud))
            self.statusBar().showMessage(f"Logger found at {self._found_baud} baud", 8000)
            self._found_baud = None
            self._rate_changed(self.logp.rate_value())
        self.conn.set_connected(True)
        self.conn.status.setText("Connected" + (" to simulator" if c.simulator else f" on {c.port}"))

    def disconnect_device(self):
        if self.log_state != "idle":
            self.stop_logging()
        if self.acq:
            self.acq.stop()
            self.acq = None
        self.conn.set_connected(False)
        self.conn.status.setText("Disconnected")

    def _acq_rate(self) -> float:
        """Read the logger at least LIVE_RATE times a second, whatever the logging interval."""
        c = self.project.connection
        rate, _ = rates.clamp_rate(max(self.logp.rate_value(), LIVE_RATE), c.baud, c.mode, self.project.variant)
        return rate

    def _rate_changed(self, rate):
        self._next_rec = None
        if self.acq:
            self.acq.set_rate(self._acq_rate())

    def _decimate(self, t):
        """Indices of samples to keep at the logging interval."""
        interval = 1.0 / max(self.logp.rate_value(), 1e-9)
        tol = 0.25 / max(self._acq_rate(), 1e-9)
        keep = []
        for i, ti in enumerate(t):
            if self._next_rec is None or ti + tol >= self._next_rec:
                keep.append(i)
                nxt = (ti if self._next_rec is None else self._next_rec) + interval
                self._next_rec = nxt if nxt > ti else ti + interval
        return keep

    def detect_variant(self):
        self.project.variant = self.conn.store(self.project.connection)
        try:
            dev = self._device_factory()
            n = dev.detect_channels()
            dev.close()
        except Exception as e:
            QMessageBox.warning(self, "Detect", f"Could not detect the logger:\n{e}")
            return
        self.conn.variant.setCurrentIndex(self.conn.variant.findData(n))
        self.project.variant = n
        self.channels_changed(rebuild_table=True)
        QMessageBox.information(self, "Detect", f"Found an i369 with {n} channels.")

    def _device_call(self, fn, what: str):
        if not self.acq:
            QMessageBox.information(self, what, "Connect to the logger first.")
            return None
        try:
            return self.acq.device_call(fn).result(timeout=5)
        except Exception as e:
            QMessageBox.warning(self, what, f"{what} failed: {e}")
            return None

    def device_zero(self, ch: int | None):
        self._device_call(lambda d: d.zero(ch), "Zero")

    def device_params(self):
        if not self.acq:
            QMessageBox.information(self, "Logger parameters", "Connect to the logger first.")
            return
        rd = lambda a: self.acq.device_call(lambda d: d.read_param(a)).result(timeout=5)
        wr = lambda a, v: self.acq.device_call(lambda d: d.write_param(a, v)).result(timeout=5)
        call = lambda fn: self.acq.device_call(fn).result(timeout=10)
        DeviceParamsDialog(rd, wr, self, channels=self.project.variant, raw_fn=lambda: dict(self.last_raw),
                           chan_fn=lambda ch: call(lambda d: d.read_channel_params(ch)),
                           digital_cal_fn=lambda ch, s, r, **hw: call(lambda d: d.digital_calibrate(ch, s, r, **hw)),
                           command_fn=lambda code: call(lambda d: d.command(code))).exec()

    def edit_mvv_scale(self):
        from PySide6.QtWidgets import QInputDialog
        c = self.project.connection
        v, ok = QInputDialog.getDouble(
            self, "mV/V scale",
            "Logger ADC counts equal to 1 mV/V.\n"
            f"Default {R.DEFAULT_COUNTS_PER_MVV:.1f} assumes 202700 counts = 1.3 mV/V.\n"
            "Change it only after checking with a known mV/V source.",
            c.counts_per_mvv, 1000, 1e8, 1)
        if ok:
            c.counts_per_mvv = v
            self.statusBar().showMessage(f"mV/V scale set to {v:.1f} counts per mV/V", 6000)

    def factory_reset(self):
        if QMessageBox.warning(self, "Factory settings",
                               "Restore the logger's factory settings? The logger's own calibration will be lost.",
                               QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes:
            self._device_call(lambda d: d.factory_reset(), "Factory reset")

    # --------------------------------------------------------- logging
    def start_logging(self):
        if not self.acq:
            QMessageBox.information(self, "Logging", "Connect to the logger first.")
            self.logp.set_running(False)
            return
        self.logp.store(self.project.logging)
        s = self.project.logging
        folder = s.folder or default_log_dir()
        path = os.path.join(folder, f"{s.file_prefix}_{dt.datetime.now():%Y%m%d_%H%M%S}.csv")
        cols = []
        for ch in self.project.active_channels:
            proc = self.processors[ch]
            sen = proc.sensor
            cal = proc.cal
            cols.append(ColumnInfo(ch, self.channel_names()[ch], proc.unit, sen.name if sen else "",
                                   sen.serial if sen else "", f"{cal.id} ({cal.date})" if cal else "none"))
        c = self.project.connection
        meta = {"Project": self.project.name, "Logger": f"i369, {self.project.variant} channels",
                "Connection": "simulator" if c.simulator else f"{c.port} {c.baud} baud, address {c.address}",
                "Sampling rate (samples/s)": f"{self.logp.rate_value():g}"}
        try:
            self.logger = CsvLogger(path, cols, include_raw=s.include_raw, delimiter=s.delimiter, decimal=s.decimal,
                                    date_format=s.date_format,
                                    decimals=[self.project.channels[ch - 1].decimals for ch in self.project.active_channels],
                                    meta=meta)
        except OSError as e:
            QMessageBox.warning(self, "Logging", f"Cannot create the log file:\n{e}")
            self.logp.set_running(False)
            return
        self.trigger = TriggerState(s)
        self.trigger.arm()
        self.log_state = "armed" if s.start_trigger != "manual" else "logging"
        self.log_t0 = None
        self.logp.set_running(True)

    def stop_logging(self):
        if self.logger:
            self.logger.close()
            msg = f"Saved {self.logger.rows} rows to {self.logger.path}"
            self.logp.state.setText(msg)
            self.statusBar().showMessage(msg, 8000)
        self.logger = None
        self.log_state = "idle"
        self.logp.set_running(False)

    def _log_samples(self, t, wall, vals, raws):
        active = self.project.active_channels
        idx = [ch - 1 for ch in active]
        for i in range(len(t)):
            row = {ch: vals[i, ch - 1] for ch in active}
            if self.log_state == "armed":
                if self.trigger.should_start(row):
                    self.log_state = "logging"
                else:
                    continue
            if self.log_t0 is None:
                self.log_t0 = t[i]
            el = t[i] - self.log_t0
            self.logger.write(wall[i], el, vals[i, idx], raws[i, idx])
            if self.trigger.should_stop(el, row):
                self.stop_logging()
                return

    # ---------------------------------------------------------- review
    def open_review(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open log", self.logp.folder.text(), "CSV log (*.csv)")
        if not path:
            return
        try:
            log = read_log(path)
        except Exception as e:
            QMessageBox.warning(self, "Open log", f"Could not read {path}:\n{e}")
            return
        if self.acq:
            self.disconnect_device()
        chans = [int(k.split()[1]) for k in log["meta"] if k.startswith("Channel ")]
        n = len(log["elapsed"])
        vals = np.zeros((n, MAX_CHANNELS))
        names, units = {}, {}
        for j, ch in enumerate(chans[: len(log["columns"])]):
            vals[:, ch - 1] = log["columns"][j]
            m = log["meta"][f"Channel {ch}"]
            names[ch], units[ch] = (m[0] if m else f"Channel {ch}"), (m[1] if len(m) > 1 else "")
        t = np.array(log["elapsed"])
        try:
            start = dt.datetime.fromisoformat(log["meta"]["Started"][0]).timestamp()
        except Exception:
            start = time.time()
        self.store.clear()
        self.store.append(t, start + t, vals, np.zeros_like(vals))
        self.review = {"names": names, "units": units, "path": path}
        self.review_lbl.setText(f"Reviewing {os.path.basename(path)}")
        self.store.review_name = path
        self._rebuild_charts()
        self._draw_charts()
        self.tabs.setCurrentIndex(1)

    def close_review(self):
        if self.review:
            self.review = None
            self.review_lbl.setText("")
            self.store.clear()
            self._rebuild_charts()

    # ------------------------------------------------------------ loop
    def tick(self):
        self._tick_n += 1
        acq = self.acq
        if acq:
            samples = acq.drain()
            if samples:
                k = len(samples)
                t = np.fromiter((s[0] for s in samples), float, k)
                wall = np.fromiter((s[1] for s in samples), float, k)
                raws = np.zeros((k, MAX_CHANNELS))
                for i, s in enumerate(samples):
                    raws[i, : len(s[2])] = s[2]
                raws = R.reading_to_mvv(raws, self.project.connection.counts_per_mvv)
                vals = np.zeros_like(raws)
                for ch in self.project.active_channels:
                    vals[:, ch - 1] = self.processors[ch].value(raws[:, ch - 1])
                self.live.append(t, wall, vals, raws)
                for ch in self.project.active_channels:
                    self.last_raw[ch] = float(raws[-1, ch - 1])
                    self.last_val[ch] = float(vals[-1, ch - 1])
                keep = self._decimate(t)
                if keep:
                    t, wall, vals, raws = t[keep], wall[keep], vals[keep], raws[keep]
                    self.store.append(t, wall, vals, raws)
                    if self.logger:
                        self._log_samples(t, wall, vals, raws)
        if self._tick_n % READOUT_TICKS == 0:
            self._update_readouts()
        if self._tick_n % 2 == 0 and not self.paused and not self.review and self.tabs.currentIndex() == 1:
            self._draw_charts()

    def _draw_charts(self):
        wins = [c.window_s for c in self.project.charts] or [60.0]
        span = None if (self.review or 0 in wins) else max(wins)
        t, wall, v, _r = self.store.window(span)
        for w in self.chart_widgets:
            w.update_data(t, wall, v, review=bool(self.review))

    def _update_readouts(self):
        warn = {}
        for ch, raw in self.last_raw.items():
            ws = self.processors[ch].warnings(raw)
            if ws:
                warn[ch] = "; ".join(ws)
        self.board.update_values(self.last_val, warn)
        if self.fullscreen and self.fullscreen.isVisible():
            self.fullscreen.board.update_values(self.last_val, warn)
        if self.tabs.currentIndex() == 2:
            self.channel_table.show_values(self.last_raw, self.last_val,
                                           {i + 1: c.decimals for i, c in enumerate(self.project.channels)})
        acq = self.acq
        if acq:
            t, *_ = self.live.window(1.0)
            actual = max(0, len(t) - 1) / (t[-1] - t[0]) if len(t) > 1 else 0.0
            state = "Connected" if acq.connected else "Reconnecting…"
            self.st_conn.setText(f"{state}  |  errors {acq.errors}")
            self.st_rate.setText(f"{actual:.1f} samples/s")
            if acq.last_error and not acq.connected:
                self.conn.status.setText(f"Lost connection: {acq.last_error}. Retrying…")
            elif acq.connected:
                self.conn.status.setText("Connected" + (" to simulator" if self.project.connection.simulator
                                                        else f" on {self.project.connection.port}"))
        else:
            self.st_conn.setText("Disconnected")
            self.st_rate.setText("")
        if self.log_state == "logging" and self.logger:
            self.st_log.setText(f"● Logging {self.logger.rows} rows")
            self.logp.state.setText(f"Logging to {self.logger.path}\n{self.logger.rows} rows")
        elif self.log_state == "armed":
            self.st_log.setText("Waiting for start trigger")
            self.logp.state.setText("Armed: waiting for the start trigger")
        else:
            self.st_log.setText("")

    # ------------------------------------------------------------- misc
    def about(self):
        box = QMessageBox(self)
        box.setWindowTitle(f"About {APP_NAME}")
        box.setIconPixmap(QPixmap(asset("i369.png")).scaled(96, 96, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        box.setText(f"<h3>{APP_NAME}</h3><p>Version {__version__}</p>"
                    f"<p>Software for the {COMPANY} i369 multi-channel bridge datalogger "
                    f"(3, 6 and 9 channels).</p><p>© {dt.date.today().year} {COMPANY}</p>")
        box.exec()

    def closeEvent(self, e):
        if not self.maybe_save():
            e.ignore()
            return
        self.disconnect_device()
        if self.fullscreen:
            self.fullscreen.close()
        self.library.save()
        e.accept()
