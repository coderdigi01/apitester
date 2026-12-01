"""Pick a destination collection/folder — used by *Save As* and *Move to*."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from app.core import icons
from app.models.collection import TreeNode
from app.ui.context import AppContext
from app.ui.dialogs.name_dialog import NameDescriptionDialog
from app.ui.widgets import button, show_error

ROLE = Qt.ItemDataRole.UserRole


class LocationDialog(QDialog):
    """Returns ``(collection_id, folder_id)`` and optionally a request name."""

    def __init__(self, ctx: AppContext, title: str, ok_text: str, *, ask_name: bool = False,
                 name: str = "", initial: tuple[int | None, int | None] = (None, None),
                 excluded_folders: set[int] | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self.excluded = excluded_folders or set()
        self.setWindowTitle(title)
        self.resize(520, 520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(8)

        self.name_input = QLineEdit(name)
        if ask_name:
            layout.addWidget(QLabel("Request name", objectName="SectionTitle"))
            layout.addWidget(self.name_input)
            layout.addSpacing(6)
        else:
            self.name_input.hide()

        header = QHBoxLayout()
        header.addWidget(QLabel("Save to" if ask_name else "Destination", objectName="SectionTitle"))
        header.addStretch(1)
        header.addWidget(button("New Collection", "flat", self._new_collection))
        self.new_folder_btn = button("New Folder", "flat", self._new_folder)
        header.addWidget(self.new_folder_btn)
        layout.addLayout(header)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(16)
        self.tree.setIconSize(QSize(16, 16))
        self.tree.setObjectName("LocationTree")
        layout.addWidget(self.tree, 1)

        self.path_label = QLabel()
        self.path_label.setProperty("muted", True)
        layout.addWidget(self.path_label)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setText(ok_text)
        self.ok_button.setProperty("variant", "primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.tree.currentItemChanged.connect(lambda *_: self._update_state())
        self.tree.itemDoubleClicked.connect(lambda *_: self.ok_button.isEnabled() and self.accept())
        self.name_input.textChanged.connect(lambda *_: self._update_state())
        self.ask_name = ask_name
        self._populate(initial)
        (self.name_input if ask_name else self.tree).setFocus()

    # --------------------------------------------------------------- building
    def _populate(self, select: tuple[int | None, int | None]) -> None:
        self.tree.clear()
        muted = self.ctx.theme.palette.text_muted
        target_item = None

        def add(node: TreeNode, parent_item) -> None:
            nonlocal target_item
            if node.kind == "request":
                return
            item = QTreeWidgetItem([node.name])
            folder_id = node.id if node.kind == "folder" else None
            item.setData(0, ROLE, (node.collection_id, folder_id))
            item.setIcon(0, icons.icon("layers" if node.kind == "collection" else "folder-outline", muted))
            if folder_id in self.excluded:
                item.setDisabled(True)
                item.setToolTip(0, "A folder cannot be moved into itself")
            if parent_item is None:
                self.tree.addTopLevelItem(item)
            else:
                parent_item.addChild(item)
            if (node.collection_id, folder_id) == select:
                target_item = item
            if folder_id in self.excluded:
                return  # do not offer descendants of an excluded folder
            for child in node.children:
                add(child, item)

        for root in self.ctx.collections.build_tree():
            add(root, None)
        self.tree.expandAll()
        if target_item is not None:
            self.tree.setCurrentItem(target_item)
            self.tree.scrollToItem(target_item)
        self._update_state()

    def _update_state(self) -> None:
        item = self.tree.currentItem()
        valid = item is not None and not item.isDisabled()
        if self.ask_name and not self.name_input.text().strip():
            valid = False
        self.ok_button.setEnabled(valid)
        self.new_folder_btn.setEnabled(item is not None and not item.isDisabled())
        if item is not None:
            parts = []
            walk = item
            while walk is not None:
                parts.append(walk.text(0))
                walk = walk.parent()
            self.path_label.setText(" / ".join(reversed(parts)))
        else:
            self.path_label.setText("Select a collection or folder")

    def _new_collection(self) -> None:
        result = NameDescriptionDialog.ask(self, "New Collection", "New Collection", ok_text="Create")
        if result:
            col = self.ctx.collections.create_collection(*result)
            self.ctx.bus.tree_changed.emit()
            self._populate((col.id, None))

    def _new_folder(self) -> None:
        item = self.tree.currentItem()
        if item is None:
            return
        collection_id, folder_id = item.data(0, ROLE)
        result = NameDescriptionDialog.ask(self, "New Folder", "New Folder", ok_text="Create")
        if result:
            try:
                folder = self.ctx.collections.create_folder(collection_id, result[0], folder_id, result[1])
            except Exception as exc:  # noqa: BLE001 - surface any persistence error
                show_error(self, "Could not create folder", str(exc))
                return
            self.ctx.bus.tree_changed.emit()
            self._populate((collection_id, folder.id))

    # ------------------------------------------------------------------ result
    def location(self) -> tuple[int, int | None]:
        return self.tree.currentItem().data(0, ROLE)

    def request_name(self) -> str:
        return self.name_input.text().strip()
