"""Small reusable widgets and helpers."""
from __future__ import annotations

from typing import Callable, Iterable

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, QToolButton,
    QVBoxLayout, QWidget,
)

from app.core import icons

METHOD_ABBREVIATIONS = {"DELETE": "DEL", "OPTIONS": "OPT"}
BADGE_SIZE = QSize(40, 16)


def method_badge(method: str, color: str, size: QSize = BADGE_SIZE) -> QIcon:
    """Fixed-width coloured method label (``GET``, ``POST`` ...) as an icon."""
    app = QApplication.instance()
    ratio = app.devicePixelRatio() if app else 1.0
    pm = QPixmap(int(size.width() * ratio), int(size.height() * ratio))
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    font = QFont()
    font.setPixelSize(10)
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QColor(color))
    label = METHOD_ABBREVIATIONS.get(method.upper(), method.upper())
    painter.drawText(QRectF(0, 0, size.width(), size.height()),
                     Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)
    painter.end()
    return QIcon(pm)


def tool_button(icon_name: str, tooltip: str, color: str, on_click: Callable | None = None,
                size: int = 16) -> QToolButton:
    btn = QToolButton()
    btn.setIcon(icons.icon(icon_name, color, size))
    btn.setIconSize(QSize(size, size))
    btn.setToolTip(tooltip)
    btn.setAutoRaise(True)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.setProperty("icon_name", icon_name)
    if on_click:
        btn.clicked.connect(on_click)
    return btn


def button(text: str, variant: str | None = None, on_click: Callable | None = None) -> QPushButton:
    btn = QPushButton(text)
    if variant:
        btn.setProperty("variant", variant)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    if on_click:
        btn.clicked.connect(on_click)
    return btn


def divider() -> QFrame:
    line = QFrame()
    line.setObjectName("Divider")
    line.setFrameShape(QFrame.Shape.NoFrame)
    return line


def recolor_tool_buttons(root: QWidget, color: str) -> None:
    """Repaint every icon-font tool button under ``root`` (theme switches)."""
    for btn in root.findChildren(QToolButton):
        name = btn.property("icon_name")
        if name:
            btn.setIcon(icons.icon(name, color, btn.iconSize().width()))


def confirm(parent: QWidget, title: str, text: str, ok_text: str = "Delete",
            destructive: bool = True, informative: str = "") -> bool:
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    if informative:
        box.setInformativeText(informative)
    box.setIcon(QMessageBox.Icon.Warning if destructive else QMessageBox.Icon.Question)
    ok = box.addButton(ok_text, QMessageBox.ButtonRole.AcceptRole)
    if destructive:
        ok.setProperty("variant", "danger")
    cancel = box.addButton(QMessageBox.StandardButton.Cancel)
    box.setDefaultButton(cancel)
    box.exec()
    return box.clickedButton() is ok


def show_error(parent: QWidget, title: str, text: str) -> None:
    QMessageBox.critical(parent, title, text)


class EmptyState(QWidget):
    """Centered icon + title + text + optional action buttons."""

    def __init__(self, icon_name: str, title: str, text: str,
                 actions: Iterable[tuple[str, Callable, str | None]] = (), parent: QWidget | None = None):
        super().__init__(parent)
        self._icon_name = icon_name
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.addStretch(1)
        self.icon_label = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.icon_label)
        title_label = QLabel(title, objectName="EmptyTitle", alignment=Qt.AlignmentFlag.AlignCenter)
        title_label.setWordWrap(True)
        layout.addWidget(title_label)
        text_label = QLabel(text, objectName="EmptyText", alignment=Qt.AlignmentFlag.AlignCenter)
        text_label.setWordWrap(True)
        layout.addWidget(text_label)
        row = QHBoxLayout()
        row.addStretch(1)
        for label, callback, variant in actions:
            row.addWidget(button(label, variant, callback))
        row.addStretch(1)
        layout.addSpacing(8)
        layout.addLayout(row)
        layout.addStretch(2)

    def set_icon_color(self, color: str) -> None:
        self.icon_label.setPixmap(icons.pixmap(self._icon_name, color, 48))
