"""Shared UI helpers."""
from __future__ import annotations

import os

from PySide6.QtCore import Signal
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import QColorDialog, QPushButton

ASSETS = os.path.join(os.path.dirname(os.path.dirname(__file__)), "assets")


def asset(name: str) -> str:
    return os.path.join(ASSETS, name)


def app_icon() -> QIcon:
    icon = QIcon(asset("i369.ico"))
    if icon.isNull():
        icon = QIcon(asset("i369.png"))
    return icon


class ColorButton(QPushButton):
    colorChanged = Signal(str)

    def __init__(self, color: str = "#000000", parent=None):
        super().__init__(parent)
        self.setFixedWidth(56)
        self._color = color
        self._paint()
        self.clicked.connect(self._pick)

    def color(self) -> str:
        return self._color

    def setColor(self, color: str) -> None:
        self._color = color
        self._paint()

    def _paint(self) -> None:
        self.setStyleSheet(f"background:{self._color}; border:1px solid #888; min-height:18px;")
        self.setToolTip(self._color)

    def _pick(self) -> None:
        c = QColorDialog.getColor(QColor(self._color), self, "Choose colour")
        if c.isValid():
            self.setColor(c.name())
            self.colorChanged.emit(self._color)
