"""Create/edit dialog for collections and folders (name + description)."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QLabel, QLineEdit, QPlainTextEdit, QVBoxLayout, QWidget,
)


class NameDescriptionDialog(QDialog):
    def __init__(self, title: str, name: str = "", description: str = "", ok_text: str = "Save",
                 name_label: str = "Name", parent: QWidget | None = None, show_description: bool = True):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(8)
        layout.addWidget(QLabel(name_label, objectName="SectionTitle"))
        self.name_input = QLineEdit(name)
        self.name_input.selectAll()
        layout.addWidget(self.name_input)
        self.description_input = QPlainTextEdit(description)
        self.description_input.setPlaceholderText("Add a description (optional)")
        self.description_input.setFixedHeight(110)
        if show_description:
            layout.addSpacing(6)
            layout.addWidget(QLabel("Description", objectName="SectionTitle"))
            layout.addWidget(self.description_input)
        else:
            self.description_input.hide()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setText(ok_text)
        self.ok_button.setProperty("variant", "primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addSpacing(8)
        layout.addWidget(buttons)
        self.name_input.textChanged.connect(lambda t: self.ok_button.setEnabled(bool(t.strip())))
        self.ok_button.setEnabled(bool(name.strip()))
        self.name_input.setFocus()

    def values(self) -> tuple[str, str]:
        return self.name_input.text().strip(), self.description_input.toPlainText().strip()

    @classmethod
    def ask(cls, parent: QWidget, title: str, name: str = "", description: str = "", ok_text: str = "Save",
            name_label: str = "Name", show_description: bool = True) -> tuple[str, str] | None:
        dialog = cls(title, name, description, ok_text, name_label, parent, show_description)
        return dialog.values() if dialog.exec() == QDialog.DialogCode.Accepted else None
