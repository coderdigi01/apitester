"""Sign in / create account on the team sync server."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget,
)

from app.services.cloud_client import DEFAULT_SERVER_URL, CloudOffline
from app.ui.context import AppContext
from app.ui.widgets import button


class LoginDialog(QDialog):
    def __init__(self, ctx: AppContext, create: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self.create = create
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(10)

        self.title = QLabel(objectName="EmptyTitle")
        layout.addWidget(self.title)
        self.subtitle = QLabel()
        self.subtitle.setProperty("muted", True)
        self.subtitle.setWordWrap(True)
        layout.addWidget(self.subtitle)

        form = QFormLayout()
        form.setVerticalSpacing(10)
        self.server_input = QLineEdit(ctx.settings.get("cloud_server_url") or DEFAULT_SERVER_URL)
        self.server_input.setPlaceholderText("https://sync.example.com")
        self.server_input.setToolTip("Address of your team's API Tester sync server")
        self.name_input = QLineEdit(placeholderText="Your name")
        self.email_input = QLineEdit(placeholderText="you@company.com")
        last_user = ctx.settings.get("cloud_user") or {}
        self.email_input.setText(last_user.get("email", ""))
        self.password_input = QLineEdit(placeholderText="Password")
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Server", self.server_input)
        self.name_label = QLabel("Name")
        form.addRow(self.name_label, self.name_input)
        form.addRow("Email", self.email_input)
        form.addRow("Password", self.password_input)
        layout.addLayout(form)

        self.error_label = QLabel()
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet(f"color: {ctx.theme.palette.danger};")
        self.error_label.hide()
        layout.addWidget(self.error_label)

        row = QHBoxLayout()
        self.switch_button = QPushButton()
        self.switch_button.setProperty("variant", "flat")
        self.switch_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.switch_button.clicked.connect(lambda: self._set_mode(not self.create))
        row.addWidget(self.switch_button)
        row.addStretch(1)
        row.addWidget(button("Cancel", None, self.reject))
        self.submit_button = button("Sign In", "primary", self._submit)
        self.submit_button.setDefault(True)
        row.addWidget(self.submit_button)
        layout.addSpacing(6)
        layout.addLayout(row)

        for field in (self.email_input, self.password_input, self.name_input, self.server_input):
            field.returnPressed.connect(self._submit)
        self._set_mode(create)
        (self.password_input if self.email_input.text() else self.email_input).setFocus()

    def _set_mode(self, create: bool) -> None:
        self.create = create
        self.setWindowTitle("Create Account" if create else "Sign In")
        self.title.setText("Create your account" if create else "Sign in to share collections")
        self.subtitle.setText(
            "Accounts live on your team's sync server. Use at least 8 characters for the password."
            if create else "Sign in to your team's sync server to share collections and see the ones "
                           "shared with you.")
        self.name_label.setVisible(create)
        self.name_input.setVisible(create)
        self.submit_button.setText("Create Account" if create else "Sign In")
        self.switch_button.setText("I already have an account" if create else "Create an account")
        self.error_label.hide()

    def _submit(self) -> None:
        email, password = self.email_input.text().strip(), self.password_input.text()
        if not email or not password:
            return self._show_error("Enter your email and password.")
        if self.create and len(password) < 8:
            return self._show_error("The password must be at least 8 characters.")
        self._set_busy(True)
        self.ctx.sync.sign_in(self.server_input.text(), email, password, self.name_input.text().strip(),
                              create=self.create, on_done=lambda _user: self.accept(), on_error=self._on_error)

    def _on_error(self, exc: Exception) -> None:
        self._set_busy(False)
        if isinstance(exc, CloudOffline):
            self._show_error(f"{exc}. Check the server address and that the server is running.")
        else:
            self._show_error(str(exc))

    def _show_error(self, text: str) -> None:
        self.error_label.setText(text)
        self.error_label.show()

    def _set_busy(self, busy: bool) -> None:
        for widget in (self.server_input, self.name_input, self.email_input, self.password_input,
                       self.submit_button, self.switch_button):
            widget.setEnabled(not busy)
        if busy:
            self.error_label.hide()
            self.submit_button.setText("Please wait…")
        else:
            self.submit_button.setText("Create Account" if self.create else "Sign In")
