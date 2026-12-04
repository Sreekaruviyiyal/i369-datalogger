"""Multiple configurable charts (pyqtgraph)."""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QSpinBox,
    QToolButton, QVBoxLayout, QWidget,
)
from PySide6.QtCore import Qt

from ..core.project import ChartConfig

pg.setConfigOptions(antialias=True, background="w", foreground="k")


class ChartWidget(QWidget):
    configRequested = Signal(object)
    removeRequested = Signal(object)

    def __init__(self, cfg: ChartConfig, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        bar = QHBoxLayout()
        self.title = QLabel()
        self.title.setStyleSheet("font-weight:600")
        bar.addWidget(self.title, 1)
        for text, tip, slot in (("⚙", "Chart settings", lambda: self.configRequested.emit(self)),
                                ("PNG", "Save chart image", self.save_png),
                                ("✕", "Remove chart", lambda: self.removeRequested.emit(self))):
            b = QToolButton(); b.setText(text); b.setToolTip(tip); b.clicked.connect(slot)
            bar.addWidget(b)
        lay.addLayout(bar)
        self.plot = pg.PlotWidget()
        lay.addWidget(self.plot, 1)
        self.vb2: pg.ViewBox | None = None
        self.curves: dict[int, pg.PlotDataItem] = {}
        self.curves2: dict[int, pg.PlotDataItem] = {}
        self.cursor = pg.TextItem(anchor=(0, 1), color="k")
        self.vline = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen("#999", style=Qt.DashLine))
        self.setMinimumHeight(220)
        self.plot.scene().sigMouseMoved.connect(self._mouse)

    def apply(self, cfg: ChartConfig, names: dict[int, str], units: dict[int, str], colors: dict[int, str]):
        self.cfg = cfg
        self.title.setText(cfg.title)
        pi = self.plot.getPlotItem()
        pi.clear()
        if self.vb2 is not None:
            pi.scene().removeItem(self.vb2)
            pi.hideAxis("right")
            self.vb2 = None
        if cfg.x_source == 0 and cfg.time_format == "clock":
            pi.setAxisItems({"bottom": pg.DateAxisItem(orientation="bottom")})
        else:
            pi.setAxisItems({"bottom": pg.AxisItem(orientation="bottom")})
        pi.showGrid(x=cfg.grid, y=cfg.grid, alpha=0.3)
        if cfg.legend:
            pi.addLegend(offset=(10, 10))
        xlabel = {"s": "Time (s)", "min": "Time (min)", "clock": "Clock time"}[cfg.time_format] \
            if cfg.x_source == 0 else f"{names.get(cfg.x_source, '')} ({units.get(cfg.x_source, '')})"
        pi.setLabel("bottom", xlabel)
        yu = sorted({units.get(c, "") for c in cfg.y_channels})
        pi.setLabel("left", ", ".join(u for u in yu if u))
        self.curves = {}
        for ch in cfg.y_channels:
            pen = pg.mkPen(colors.get(ch, "#000"), width=cfg.line_width)
            c = pi.plot([], [], pen=pen, name=f"{names.get(ch, ch)} [{units.get(ch, '')}]")
            c.setClipToView(True)
            c.setDownsampling(auto=True, method="peak")
            self.curves[ch] = c
        self.curves2 = {}
        if cfg.y2_channels:
            self.vb2 = pg.ViewBox()
            pi.showAxis("right")
            pi.scene().addItem(self.vb2)
            pi.getAxis("right").linkToView(self.vb2)
            self.vb2.setXLink(pi)
            pi.vb.sigResized.connect(lambda: self.vb2.setGeometry(pi.vb.sceneBoundingRect()))
            pi.getAxis("right").setLabel(", ".join(sorted({units.get(c, "") for c in cfg.y2_channels})))
            for ch in cfg.y2_channels:
                c = pg.PlotDataItem([], [], pen=pg.mkPen(colors.get(ch, "#000"), width=cfg.line_width, style=Qt.DashLine),
                                    name=f"{names.get(ch, ch)} [{units.get(ch, '')}] (right)")
                self.vb2.addItem(c)
                if cfg.legend and pi.legend is not None:
                    pi.legend.addItem(c, c.name())
                self.curves2[ch] = c
        if cfg.auto_y:
            pi.enableAutoRange(axis="y")
        else:
            pi.setYRange(cfg.y_min, cfg.y_max, padding=0)
        pi.addItem(self.vline, ignoreBounds=True)
        pi.addItem(self.cursor, ignoreBounds=True)

    def _mouse(self, pos):
        pi = self.plot.getPlotItem()
        if not pi.sceneBoundingRect().contains(pos):
            return
        p = pi.vb.mapSceneToView(pos)
        self.vline.setPos(p.x())
        self.cursor.setText(f"x={p.x():.4g}  y={p.y():.4g}")
        self.cursor.setPos(p.x(), p.y())

    def update_data(self, t, wall, values, review: bool):
        cfg = self.cfg
        if len(t) == 0:
            for c in list(self.curves.values()) + list(self.curves2.values()):
                c.setData([], [])
            return
        if not review and cfg.window_s > 0:
            i0 = np.searchsorted(t, t[-1] - cfg.window_s)
            t, wall, values = t[i0:], wall[i0:], values[i0:]
        if cfg.x_source == 0:
            x = wall if cfg.time_format == "clock" else (t / 60.0 if cfg.time_format == "min" else t)
        else:
            x = values[:, cfg.x_source - 1]
        for ch, c in self.curves.items():
            c.setData(x, values[:, ch - 1])
        for ch, c in self.curves2.items():
            c.setData(x, values[:, ch - 1])
        if self.vb2 is not None:
            self.vb2.enableAutoRange(axis="y")

    def save_png(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save chart image", f"{self.cfg.title}.png", "PNG image (*.png)")
        if path:
            self.plot.grab().save(path, "PNG")


class ChartDialog(QDialog):
    def __init__(self, cfg: ChartConfig, channels: list[int], names: dict[int, str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Chart settings")
        f = QFormLayout(self)
        self.title = QLineEdit(cfg.title)
        self.x = QComboBox()
        self.x.addItem("Time", 0)
        for ch in channels:
            self.x.addItem(f"Ch{ch}: {names[ch]}", ch)
        self.x.setCurrentIndex(max(0, self.x.findData(cfg.x_source)))
        self.tfmt = QComboBox()
        for label, key in (("Seconds", "s"), ("Minutes", "min"), ("Clock time", "clock")):
            self.tfmt.addItem(label, key)
        self.tfmt.setCurrentIndex(max(0, self.tfmt.findData(cfg.time_format)))
        self.y = self._chan_list(channels, names, cfg.y_channels)
        self.y2 = self._chan_list(channels, names, cfg.y2_channels)
        self.auto = QCheckBox("Auto-scale Y"); self.auto.setChecked(cfg.auto_y)
        self.ymin = QDoubleSpinBox(); self.ymin.setRange(-1e12, 1e12); self.ymin.setDecimals(4); self.ymin.setValue(cfg.y_min)
        self.ymax = QDoubleSpinBox(); self.ymax.setRange(-1e12, 1e12); self.ymax.setDecimals(4); self.ymax.setValue(cfg.y_max)
        self.window = QDoubleSpinBox(); self.window.setRange(0, 86400); self.window.setSuffix(" s"); self.window.setValue(cfg.window_s)
        self.window.setToolTip("Scrolling time window; 0 shows everything recorded")
        self.width = QSpinBox(); self.width.setRange(1, 8); self.width.setValue(cfg.line_width)
        self.grid = QCheckBox("Grid"); self.grid.setChecked(cfg.grid)
        self.legend = QCheckBox("Legend"); self.legend.setChecked(cfg.legend)
        f.addRow("Title", self.title)
        f.addRow("X axis", self.x)
        f.addRow("Time format", self.tfmt)
        f.addRow("Y axis (left)", self.y)
        f.addRow("Y axis (right)", self.y2)
        f.addRow("", self.auto)
        f.addRow("Y min", self.ymin)
        f.addRow("Y max", self.ymax)
        f.addRow("Time window", self.window)
        f.addRow("Line width", self.width)
        f.addRow("", self.grid)
        f.addRow("", self.legend)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        f.addRow(bb)

    @staticmethod
    def _chan_list(channels, names, selected):
        lw = QListWidget()
        lw.setMaximumHeight(140)
        for ch in channels:
            it = QListWidgetItem(f"Ch{ch}: {names[ch]}")
            it.setData(Qt.UserRole, ch)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if ch in selected else Qt.Unchecked)
            lw.addItem(it)
        return lw

    @staticmethod
    def _checked(lw):
        return [lw.item(i).data(Qt.UserRole) for i in range(lw.count()) if lw.item(i).checkState() == Qt.Checked]

    def result_config(self) -> ChartConfig:
        return ChartConfig(
            title=self.title.text() or "Chart", x_source=self.x.currentData(), time_format=self.tfmt.currentData(),
            y_channels=self._checked(self.y), y2_channels=self._checked(self.y2), auto_y=self.auto.isChecked(),
            y_min=self.ymin.value(), y_max=self.ymax.value(), window_s=self.window.value(),
            line_width=self.width.value(), grid=self.grid.isChecked(), legend=self.legend.isChecked(),
        )
