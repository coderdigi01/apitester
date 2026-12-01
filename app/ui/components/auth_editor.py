"""Authorization tab: No Auth, Basic, Bearer Token and API Key."""
from __future__ import annotations

import copy
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QStackedWidget, QVBoxLayout, QWidget,
)

from app.models.request import AUTH_TYPE_LABELS, AUTH_TYPES


def _page(description: str) -> tuple[QWidget, QFormLayout]:
    page = QWidget()
    outer = QVBoxLayout(page)
    outer.setContentsMargins(0, 0, 0, 0)
    hint = QLabel(description)
    hint.setProperty("muted", True)
    hint.setWordWrap(True)
    outer.addWidget(hint)
    form = QFormLayout()
    form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    form.setHorizontalSpacing(16)
    form.setVerticalSpacing(10)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    outer.addLayout(form)
    outer.addStretch(1)
    return page, form


def _secret_field() -> QLineEdit:
    field = QLineEdit()
    field.setEchoMode(QLineEdit.EchoMode.Password)
    toggle = QAction("Show", field)
    toggle.setCheckable(True)
    toggle.setToolTip("Show / hide")
    toggle.toggled.connect(lambda on: field.setEchoMode(
        QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password))
    field.addAction(toggle, QLineEdit.ActionPosition.TrailingPosition)
    return field


class AuthEditor(QWidget):
    changed = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._loading = False
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(24)

        left = QVBoxLayout()
        type_label = QLabel("Auth Type", objectName="SectionTitle")
        left.addWidget(type_label)
        self.type_combo = QComboBox()
        for t in AUTH_TYPES:
            self.type_combo.addItem(AUTH_TYPE_LABELS[t], t)
        self.type_combo.setMinimumWidth(180)
        left.addWidget(self.type_combo)
        left.addStretch(1)
        layout.addLayout(left)

        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)

        none_page, _ = _page("This request does not use any authorization.")
        self.stack.addWidget(none_page)

        basic_page, form = _page("The Authorization header will be generated from the username and password.")
        self.basic_user = QLineEdit(placeholderText="Username")
        self.basic_pass = _secret_field()
        self.basic_pass.setPlaceholderText("Password")
        form.addRow("Username", self.basic_user)
        form.addRow("Password", self.basic_pass)
        self.stack.addWidget(basic_page)

        bearer_page, form = _page("The token is sent in the header as \"Authorization: Bearer <token>\".")
        self.bearer_token = _secret_field()
        self.bearer_token.setPlaceholderText("Token")
        form.addRow("Token", self.bearer_token)
        self.stack.addWidget(bearer_page)

        apikey_page, form = _page("The key/value pair is added to the request headers or query string.")
        self.api_key = QLineEdit(placeholderText="Key, e.g. X-API-Key")
        self.api_value = _secret_field()
        self.api_value.setPlaceholderText("Value")
        self.api_in = QComboBox()
        self.api_in.addItem("Header", "header")
        self.api_in.addItem("Query Params", "query")
        form.addRow("Key", self.api_key)
        form.addRow("Value", self.api_value)
        form.addRow("Add to", self.api_in)
        self.stack.addWidget(apikey_page)

        self.type_combo.currentIndexChanged.connect(self._on_type)
        for field in (self.basic_user, self.basic_pass, self.bearer_token, self.api_key, self.api_value):
            field.textChanged.connect(self._emit)
        self.api_in.currentIndexChanged.connect(self._emit)

    def _on_type(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        self._emit()

    def _emit(self, *_args) -> None:
        if not self._loading:
            self.changed.emit()

    def set_auth(self, auth: dict[str, Any] | None) -> None:
        auth = copy.deepcopy(auth or {"type": "none"})
        self._loading = True
        try:
            auth_type = auth.get("type", "none")
            index = AUTH_TYPES.index(auth_type) if auth_type in AUTH_TYPES else 0
            self.type_combo.setCurrentIndex(index)
            self.stack.setCurrentIndex(index)
            basic = auth.get("basic", {})
            self.basic_user.setText(basic.get("username", ""))
            self.basic_pass.setText(basic.get("password", ""))
            self.bearer_token.setText(auth.get("bearer", {}).get("token", ""))
            apikey = auth.get("apikey", {})
            self.api_key.setText(apikey.get("key", ""))
            self.api_value.setText(apikey.get("value", ""))
            self.api_in.setCurrentIndex(1 if apikey.get("in") == "query" else 0)
        finally:
            self._loading = False

    def auth(self) -> dict[str, Any]:
        auth_type = self.type_combo.currentData()
        if auth_type == "basic":
            return {"type": "basic", "basic": {"username": self.basic_user.text(),
                                               "password": self.basic_pass.text()}}
        if auth_type == "bearer":
            return {"type": "bearer", "bearer": {"token": self.bearer_token.text()}}
        if auth_type == "apikey":
            return {"type": "apikey", "apikey": {"key": self.api_key.text(), "value": self.api_value.text(),
                                                 "in": self.api_in.currentData()}}
        return {"type": "none"}
