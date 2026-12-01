"""Application settings: theme and HTTP options."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLabel, QLineEdit,
    QSpinBox, QVBoxLayout, QWidget,
)

from app.core import fonts

from app.ui.context import AppContext


class SettingsDialog(QDialog):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None):
        super().__init__(parent)
        self.ctx = ctx
        s = ctx.settings
        self.setWindowTitle("Settings")
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)

        layout.addWidget(QLabel("Appearance", objectName="SectionTitle"))
        form = QFormLayout()
        self.theme = QComboBox()
        self.theme.addItem("Dark", "dark")
        self.theme.addItem("Light", "light")
        self.theme.setCurrentIndex(0 if ctx.theme.name == "dark" else 1)
        form.addRow("Theme", self.theme)
        self.editor_font_size = QSpinBox()
        self.editor_font_size.setRange(9, 28)
        self.editor_font_size.setSuffix(" px")
        self.editor_font_size.setValue(int(s.get("editor_font_size", fonts.DEFAULT_CODE_SIZE)))
        form.addRow("Code font size", self.editor_font_size)
        layout.addLayout(form)

        layout.addSpacing(6)
        layout.addWidget(QLabel("Requests", objectName="SectionTitle"))
        form = QFormLayout()
        self.timeout = QDoubleSpinBox()
        self.timeout.setRange(0, 3600)
        self.timeout.setDecimals(1)
        self.timeout.setSuffix(" s")
        self.timeout.setSpecialValueText("No timeout")
        self.timeout.setValue(float(s.get("request_timeout", 30.0) or 0))
        form.addRow("Request timeout", self.timeout)
        self.verify_ssl = QCheckBox("Verify SSL certificates")
        self.verify_ssl.setChecked(bool(s.get("verify_ssl", True)))
        form.addRow("", self.verify_ssl)
        self.follow_redirects = QCheckBox("Automatically follow redirects")
        self.follow_redirects.setChecked(bool(s.get("follow_redirects", True)))
        form.addRow("", self.follow_redirects)
        self.proxy_enabled = QCheckBox("Use a proxy")
        self.proxy_enabled.setChecked(bool(s.get("proxy_enabled", False)))
        form.addRow("", self.proxy_enabled)
        self.proxy_url = QLineEdit(s.get("proxy_url", ""))
        self.proxy_url.setPlaceholderText("http://user:pass@proxy.local:8080")
        form.addRow("Proxy URL", self.proxy_url)
        layout.addLayout(form)
        self.proxy_enabled.toggled.connect(self.proxy_url.setEnabled)
        self.proxy_url.setEnabled(self.proxy_enabled.isChecked())

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setProperty("variant", "primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addSpacing(8)
        layout.addWidget(buttons)

    def accept(self) -> None:
        self.ctx.settings.update({
            "request_timeout": self.timeout.value(),
            "verify_ssl": self.verify_ssl.isChecked(),
            "follow_redirects": self.follow_redirects.isChecked(),
            "proxy_enabled": self.proxy_enabled.isChecked(),
            "proxy_url": self.proxy_url.text().strip(),
            "editor_font_size": self.editor_font_size.value(),
        })
        fonts.set_code_size(self.editor_font_size.value())
        # Re-applying the theme also refreshes fonts in every open editor.
        self.ctx.theme.set_theme(self.theme.currentData())
        super().accept()
