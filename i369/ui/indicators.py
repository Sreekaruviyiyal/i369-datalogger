"""Customisable digital indicator tiles."""
from __future__ import annotations

import math
from dataclasses import asdict

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFontComboBox, QFormLayout, QFrame,
    QGridLayout, QHBoxLayout, QLabel, QMenu, QSpinBox, QVBoxLayout, QWidget,
)

from ..core.project import IndicatorStyle
from .common import ColorButton


class IndicatorTile(QFrame):
    styleRequested = Signal(int)
    tareRequested = Signal(int)

    def __init__(self, channel: int, parent=None):
        super().__init__(parent)
        self.channel = channel
        self.style_: IndicatorStyle = IndicatorStyle()
        self.decimals = 3
        self.peak = -math.inf
        self.valley = math.inf
        self.name_lbl = QLabel()
        self.value_lbl = QLabel("----")
        self.unit_lbl = QLabel()
        self.extra_lbl = QLabel()
        self.value_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.unit_lbl.setAlignment(Qt.AlignLeft | Qt.AlignBottom)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.addWidget(self.name_lbl)
        row = QHBoxLayout()
        row.addWidget(self.value_lbl, 1)
        row.addWidget(self.unit_lbl)
        lay.addLayout(row, 1)
        lay.addWidget(self.extra_lbl)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.setMinimumSize(160, 90)

    def mouseDoubleClickEvent(self, e):
        self.styleRequested.emit(self.channel)

    def _menu(self, pos):
        m = QMenu(self)
        m.addAction("Style…", lambda: self.styleRequested.emit(self.channel))
        m.addAction("Reset peak/valley", self.reset_peaks)
        m.addAction("Tare channel", lambda: self.tareRequested.emit(self.channel))
        m.exec(self.mapToGlobal(pos))

    def reset_peaks(self):
        self.peak, self.valley = -math.inf, math.inf
        self.extra_lbl.setText("")

    def configure(self, name: str, unit: str, decimals: int, style: IndicatorStyle):
        self.style_ = style
        self.decimals = decimals
        self.name_lbl.setText(name)
        self.unit_lbl.setText(unit)
        s = style
        self.name_lbl.setVisible(s.show_label)
        self.unit_lbl.setVisible(s.show_unit)
        self.extra_lbl.setVisible(s.show_peak or s.show_valley)
        for lbl, size in ((self.name_lbl, s.label_size), (self.unit_lbl, s.unit_size),
                          (self.extra_lbl, max(8, s.label_size - 1))):
            f = QFont(s.font_family, size)
            lbl.setFont(f)
        vf = QFont(s.font_family, s.value_size)
        vf.setBold(s.bold)
        self.value_lbl.setFont(vf)
        self._apply_colors(alarm=False)

    def _apply_colors(self, alarm: bool):
        s = self.style_
        bg = s.alarm_bg if alarm else s.bg
        self.setStyleSheet(
            f"IndicatorTile {{ background:{bg}; border:{s.border_width}px solid {s.border}; border-radius:6px; }}"
            f"QLabel {{ background:transparent; border:none; }}")
        self.value_lbl.setStyleSheet(f"color:{s.fg}")
        self.unit_lbl.setStyleSheet(f"color:{s.fg}")
        self.name_lbl.setStyleSheet(f"color:{s.label_fg}")
        self.extra_lbl.setStyleSheet(f"color:{s.label_fg}")
        self._alarm = alarm

    def set_value(self, v: float | None, warning: str = ""):
        if v is None or not math.isfinite(v):
            self.value_lbl.setText("----")
            return
        self.value_lbl.setText(f"{v:.{self.decimals}f}")
        self.peak = max(self.peak, v)
        self.valley = min(self.valley, v)
        s = self.style_
        parts = []
        if s.show_peak:
            parts.append(f"Max {self.peak:.{self.decimals}f}")
        if s.show_valley:
            parts.append(f"Min {self.valley:.{self.decimals}f}")
        if s.show_peak and s.show_valley:
            parts.append(f"P-P {self.peak - self.valley:.{self.decimals}f}")
        self.extra_lbl.setText("   ".join(parts))
        alarm = s.alarm_enabled and (v < s.alarm_low or v > s.alarm_high)
        if alarm != getattr(self, "_alarm", False):
            self._apply_colors(alarm)
        self.setToolTip(warning)


class IndicatorBoard(QWidget):
    styleRequested = Signal(int)
    tareRequested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.grid = QGridLayout(self)
        self.grid.setSpacing(8)
        self.tiles: dict[int, IndicatorTile] = {}

    def rebuild(self, channels: list[int], columns: int, info: dict[int, tuple[str, str, int, IndicatorStyle]]):
        for t in self.tiles.values():
            t.setParent(None)
            t.deleteLater()
        self.tiles.clear()
        columns = max(1, columns)
        for i, ch in enumerate(channels):
            tile = IndicatorTile(ch)
            tile.configure(*info[ch])
            tile.styleRequested.connect(self.styleRequested)
            tile.tareRequested.connect(self.tareRequested)
            self.grid.addWidget(tile, i // columns, i % columns)
            self.tiles[ch] = tile
        for r in range(self.grid.rowCount()):
            self.grid.setRowStretch(r, 1)

    def update_values(self, values: dict[int, float], warnings: dict[int, str]):
        for ch, tile in self.tiles.items():
            tile.set_value(values.get(ch), warnings.get(ch, ""))

    def reset_peaks(self):
        for t in self.tiles.values():
            t.reset_peaks()


class StyleDialog(QDialog):
    def __init__(self, style: IndicatorStyle, title: str, parent=None, decimals: int = 3):
        super().__init__(parent)
        self.setWindowTitle(f"Indicator style: {title}")
        s = style
        f = QFormLayout(self)
        self.decimals = self._spin(decimals, 0, 8)
        f.addRow("Decimal places", self.decimals)
        self.font = QFontComboBox()
        self.font.setCurrentFont(QFont(s.font_family))
        self.value_size = self._spin(s.value_size, 6, 200)
        self.label_size = self._spin(s.label_size, 6, 72)
        self.unit_size = self._spin(s.unit_size, 6, 100)
        self.bold = QCheckBox("Bold value"); self.bold.setChecked(s.bold)
        self.fg = ColorButton(s.fg); self.bg = ColorButton(s.bg)
        self.label_fg = ColorButton(s.label_fg); self.border = ColorButton(s.border)
        self.border_width = self._spin(s.border_width, 0, 10)
        self.show_label = QCheckBox("Show name"); self.show_label.setChecked(s.show_label)
        self.show_unit = QCheckBox("Show unit"); self.show_unit.setChecked(s.show_unit)
        self.show_peak = QCheckBox("Show peak (max)"); self.show_peak.setChecked(s.show_peak)
        self.show_valley = QCheckBox("Show valley (min)"); self.show_valley.setChecked(s.show_valley)
        self.alarm = QCheckBox("Alarm when outside limits"); self.alarm.setChecked(s.alarm_enabled)
        self.alarm_low = self._dspin(s.alarm_low); self.alarm_high = self._dspin(s.alarm_high)
        self.alarm_bg = ColorButton(s.alarm_bg)
        self.apply_all = QCheckBox("Apply to all channels")
        f.addRow("Font", self.font)
        f.addRow("Value size", self.value_size)
        f.addRow("Name size", self.label_size)
        f.addRow("Unit size", self.unit_size)
        f.addRow("", self.bold)
        f.addRow("Value colour (FG)", self.fg)
        f.addRow("Background (BG)", self.bg)
        f.addRow("Name colour", self.label_fg)
        f.addRow("Border colour", self.border)
        f.addRow("Border width", self.border_width)
        for w in (self.show_label, self.show_unit, self.show_peak, self.show_valley, self.alarm):
            f.addRow("", w)
        f.addRow("Alarm low", self.alarm_low)
        f.addRow("Alarm high", self.alarm_high)
        f.addRow("Alarm background", self.alarm_bg)
        f.addRow("", self.apply_all)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        f.addRow(bb)

    @staticmethod
    def _spin(v, lo, hi):
        s = QSpinBox(); s.setRange(lo, hi); s.setValue(int(v)); return s

    @staticmethod
    def _dspin(v):
        s = QDoubleSpinBox(); s.setRange(-1e9, 1e9); s.setDecimals(4); s.setValue(float(v)); return s

    def result_style(self) -> IndicatorStyle:
        return IndicatorStyle(
            font_family=self.font.currentFont().family(), value_size=self.value_size.value(),
            label_size=self.label_size.value(), unit_size=self.unit_size.value(), bold=self.bold.isChecked(),
            fg=self.fg.color(), bg=self.bg.color(), label_fg=self.label_fg.color(), border=self.border.color(),
            border_width=self.border_width.value(), show_label=self.show_label.isChecked(),
            show_unit=self.show_unit.isChecked(), show_peak=self.show_peak.isChecked(),
            show_valley=self.show_valley.isChecked(), alarm_enabled=self.alarm.isChecked(),
            alarm_low=self.alarm_low.value(), alarm_high=self.alarm_high.value(), alarm_bg=self.alarm_bg.color(),
        )


def copy_style(s: IndicatorStyle) -> IndicatorStyle:
    return IndicatorStyle(**asdict(s))
