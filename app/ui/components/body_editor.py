"""Body tab: none, form-data, x-www-form-urlencoded, JSON, raw text, binary."""
from __future__ import annotations

import json
import os

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QButtonGroup, QFileDialog, QHBoxLayout, QLabel, QRadioButton, QStackedWidget, QVBoxLayout, QWidget,
)

from app.core.theme import Palette
from app.models.request import KeyValue, kv_list_from_json, kv_list_to_json
from app.ui.components.code_editor import CodeEditor
from app.ui.components.key_value_table import KeyValueEditor
from app.ui.widgets import button

# (body_type, radio label) in display order
BODY_OPTIONS = [
    ("none", "none"),
    ("form-data", "form-data"),
    ("urlencoded", "x-www-form-urlencoded"),
    ("json", "JSON"),
    ("raw", "raw"),
    ("binary", "binary"),
]


class BodyEditor(QWidget):
    changed = Signal()
    error = Signal(str)

    def __init__(self, palette: Palette, parent: QWidget | None = None):
        super().__init__(parent)
        self._loading = False
        self._binary_path = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(8)

        bar = QHBoxLayout()
        bar.setSpacing(14)
        self.group = QButtonGroup(self)
        self.radios: dict[str, QRadioButton] = {}
        for index, (body_type, label) in enumerate(BODY_OPTIONS):
            radio = QRadioButton(label)
            self.group.addButton(radio, index)
            self.radios[body_type] = radio
            bar.addWidget(radio)
        bar.addStretch(1)
        self.beautify = button("Beautify", "flat", self._beautify)
        self.beautify.setToolTip("Format JSON")
        bar.addWidget(self.beautify)
        layout.addLayout(bar)

        self.stack = QStackedWidget()
        none_label = QLabel("This request does not have a body")
        none_label.setProperty("muted", True)
        none_label.setAlignment(none_label.alignment())
        self.form_data = KeyValueEditor(with_type=True)
        self.urlencoded = KeyValueEditor()
        self.json_editor = CodeEditor(palette, "json")
        self.json_editor.setPlaceholderText('{\n  "key": "value"\n}')
        self.raw_editor = CodeEditor(palette, "text")
        self.raw_editor.setPlaceholderText("Raw request body")

        binary = QWidget()
        bl = QHBoxLayout(binary)
        bl.setContentsMargins(0, 0, 0, 0)
        self.binary_label = QLabel("No file selected")
        self.binary_label.setProperty("muted", True)
        bl.addWidget(button("Select File", None, self._pick_binary))
        bl.addWidget(self.binary_label, 1)
        self.binary_clear = button("Clear", "flat", lambda: self._set_binary(""))
        bl.addWidget(self.binary_clear)
        binary_wrap = QWidget()
        bw = QVBoxLayout(binary_wrap)
        bw.setContentsMargins(0, 0, 0, 0)
        bw.addWidget(binary)
        bw.addStretch(1)

        self.pages = {"none": none_label, "form-data": self.form_data, "urlencoded": self.urlencoded,
                      "json": self.json_editor, "raw": self.raw_editor, "binary": binary_wrap}
        for body_type, _ in BODY_OPTIONS:
            self.stack.addWidget(self.pages[body_type])
        layout.addWidget(self.stack, 1)

        self.group.idToggled.connect(self._on_toggled)
        self.form_data.changed.connect(self._emit)
        self.urlencoded.changed.connect(self._emit)
        self.json_editor.textChanged.connect(self._emit)
        self.raw_editor.textChanged.connect(self._emit)
        self.set_body("none", "")

    # ------------------------------------------------------------------- API
    def body_type(self) -> str:
        return BODY_OPTIONS[max(0, self.group.checkedId())][0]

    def body(self) -> str:
        t = self.body_type()
        if t == "json":
            return self.json_editor.toPlainText()
        if t == "raw":
            return self.raw_editor.toPlainText()
        if t == "form-data":
            return kv_list_to_json(self.form_data.items())
        if t == "urlencoded":
            return kv_list_to_json(self.urlencoded.items())
        if t == "binary":
            return self._binary_path
        return ""

    def set_body(self, body_type: str, body: str) -> None:
        self._loading = True
        try:
            if body_type not in self.radios:
                body_type = "none"
            fields: list[KeyValue] = []
            if body_type in ("form-data", "urlencoded"):
                try:
                    fields = kv_list_from_json(body or "[]")
                except ValueError:
                    fields = []
            self.form_data.set_items(fields if body_type == "form-data" else [])
            self.urlencoded.set_items(fields if body_type == "urlencoded" else [])
            self.json_editor.setPlainText(body if body_type == "json" else "")
            self.raw_editor.setPlainText(body if body_type == "raw" else "")
            self._set_binary(body if body_type == "binary" else "")
            self.radios[body_type].setChecked(True)
            self._sync_page()
        finally:
            self._loading = False

    def set_palette(self, palette: Palette) -> None:
        self.json_editor.set_palette(palette)
        self.raw_editor.set_palette(palette)

    def set_icon_color(self, color: str) -> None:
        self.form_data.set_icon_color(color)
        self.urlencoded.set_icon_color(color)

    # ------------------------------------------------------------- internals
    def _on_toggled(self, _id: int, checked: bool) -> None:
        if not checked:
            return
        # Carry text across JSON <-> raw so switching is not destructive.
        t = self.body_type()
        if t == "json" and not self.json_editor.toPlainText() and self.raw_editor.toPlainText():
            self.json_editor.setPlainText(self.raw_editor.toPlainText())
        elif t == "raw" and not self.raw_editor.toPlainText() and self.json_editor.toPlainText():
            self.raw_editor.setPlainText(self.json_editor.toPlainText())
        self._sync_page()
        self._emit()

    def _sync_page(self) -> None:
        t = self.body_type()
        self.stack.setCurrentWidget(self.pages[t])
        self.beautify.setVisible(t == "json")

    def _emit(self, *_args) -> None:
        if not self._loading:
            self.changed.emit()

    def _beautify(self) -> None:
        if not self.json_editor.format_json():
            try:
                json.loads(self.json_editor.toPlainText())
            except ValueError as exc:
                self.error.emit(f"Invalid JSON: {exc}")

    def _pick_binary(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select file to send as the request body")
        if path:
            self._set_binary(path)
            self._emit()

    def _set_binary(self, path: str) -> None:
        changed = path != self._binary_path
        self._binary_path = path
        if path:
            size = os.path.getsize(path) if os.path.exists(path) else None
            suffix = f"  ({size:,} bytes)" if size is not None else "  (file not found)"
            self.binary_label.setText(path + suffix)
        else:
            self.binary_label.setText("No file selected")
        self.binary_clear.setVisible(bool(path))
        if changed:
            self._emit()
