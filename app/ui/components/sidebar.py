"""Left sidebar: icon rail + panels. Phase 2 provides the Collections panel,
which owns every collection/folder/request operation (context menus, dialogs,
drag-and-drop moves) and keeps the tree in sync with SQLite."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup, QHBoxLayout, QLineEdit, QMenu, QStackedWidget, QToolButton, QTreeWidgetItem,
    QVBoxLayout, QWidget, QLabel,
)

from app.core import icons
from app.models.request import ApiRequest
from app.services.collection_service import CollectionServiceError
from app.ui.components.collection_tree import (
    COLLECTION_ROLE, ID_ROLE, KIND_ROLE, PARENT_ROLE, SHARED_ROLE, CollectionTree,
)
from app.ui.context import AppContext
from app.ui.dialogs.location_dialog import LocationDialog
from app.ui.dialogs.name_dialog import NameDescriptionDialog
from app.ui.widgets import EmptyState, confirm, recolor_tool_buttons, show_error, tool_button


class CollectionsPanel(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self.svc = ctx.collections
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QWidget(objectName="SidebarHeader")
        hl = QVBoxLayout(header)
        hl.setContentsMargins(12, 10, 8, 10)
        hl.setSpacing(8)
        top = QHBoxLayout()
        top.addWidget(QLabel("Collections", objectName="AppTitle"))
        top.addStretch(1)
        self.add_button = tool_button("plus", "New collection (Ctrl+Shift+N)", "#888", self.new_collection)
        top.addWidget(self.add_button)
        hl.addLayout(top)
        self.filter_input = QLineEdit(objectName="SearchInput")
        self.filter_input.setPlaceholderText("Filter collections")
        self.filter_input.setClearButtonEnabled(True)
        self._filter_action = self.filter_input.addAction(
            icons.icon("search", "#888"), QLineEdit.ActionPosition.LeadingPosition)
        hl.addWidget(self.filter_input)
        layout.addWidget(header)

        self.stack = QStackedWidget()
        self.tree = CollectionTree(ctx.theme)
        self.empty = EmptyState("collections", "No collections yet",
                                "Collections group related requests into folders.",
                                [("Create Collection", self.new_collection, "primary")])
        self.no_match = EmptyState("search", "No matches", "No collection, folder or request matches the filter.")
        self.stack.addWidget(self.tree)
        self.stack.addWidget(self.empty)
        self.stack.addWidget(self.no_match)
        layout.addWidget(self.stack, 1)

        self.filter_input.textChanged.connect(self._on_filter)
        self.tree.request_activated.connect(ctx.bus.open_request)
        self.tree.context_requested.connect(self._show_context_menu)
        self.tree.rename_committed.connect(self._on_rename_committed)
        self.tree.rename_requested.connect(self.tree.start_rename)
        self.tree.delete_requested.connect(self.delete_item)
        self.tree.move_requested.connect(self._on_move)
        self.tree.collection_reorder_requested.connect(self._on_collection_reorder)
        self.tree.itemExpanded.connect(lambda *_: self._persist_expanded())
        self.tree.itemCollapsed.connect(lambda *_: self._persist_expanded())
        ctx.bus.tree_changed.connect(self.refresh)
        ctx.theme.changed.connect(lambda *_: self.apply_theme())

        self._expanded: set[str] = set(ctx.settings.get("tree_expanded", []) or [])
        self.apply_theme()
        self.refresh()

    # ================================================================ refresh
    def refresh(self) -> None:
        self.tree.populate(self.svc.build_tree(), self._expanded, self.tree.selected_key())
        self._update_view()

    def _update_view(self) -> None:
        if self.tree.topLevelItemCount() == 0:
            self.stack.setCurrentWidget(self.empty)
        elif self.filter_input.text().strip() and not any(
                not self.tree.topLevelItem(i).isHidden() for i in range(self.tree.topLevelItemCount())):
            self.stack.setCurrentWidget(self.no_match)
        else:
            self.stack.setCurrentWidget(self.tree)

    def _on_filter(self, text: str) -> None:
        self.tree.set_filter(text)
        if not text.strip():
            self.refresh()  # restore the user's expansion state
        self._update_view()

    def _persist_expanded(self) -> None:
        if not self.tree.is_populating and not self.filter_input.text().strip():
            self._expanded = self.tree.expanded_keys()
            self.ctx.settings.set("tree_expanded", sorted(self._expanded))

    def apply_theme(self) -> None:
        palette = self.ctx.theme.palette
        recolor_tool_buttons(self, palette.text_muted)
        self._filter_action.setIcon(icons.icon("search", palette.text_disabled))
        self.empty.set_icon_color(palette.text_disabled)
        self.no_match.set_icon_color(palette.text_disabled)
        self.tree.refresh_icons()

    def reveal(self, kind: str, item_id: int) -> None:
        self.tree.reveal(f"{kind}:{item_id}")

    # ========================================================== context menu
    def _show_context_menu(self, item: QTreeWidgetItem | None, pos: QPoint) -> None:
        self.build_context_menu(item).exec(pos)

    def build_context_menu(self, item: QTreeWidgetItem | None) -> QMenu:
        muted = self.ctx.theme.palette.text_muted
        menu = QMenu(self)

        def add(text: str, icon_name: str | None, slot, shortcut: str = "") -> None:
            action = menu.addAction(icons.icon(icon_name, muted) if icon_name else icons.icon("dots", "#0000"),
                                    text, slot)
            if shortcut:
                action.setShortcut(shortcut)
                action.setShortcutVisibleInContextMenu(True)

        def add_if(enabled: bool, *args) -> None:
            add(*args)
            menu.actions()[-1].setEnabled(enabled)

        if item is None:
            add("New Collection", "plus", self.new_collection)
            return menu
        kind = item.data(0, KIND_ROLE)
        role = self.svc.shared_role(item.data(0, COLLECTION_ROLE))
        writable = role != "viewer"
        if kind in ("collection", "folder"):
            add_if(writable, "Add Request", "plus", lambda: self.add_request(item))
            add_if(writable, "Add Folder", "folder-plus", lambda: self.add_folder(item))
            menu.addSeparator()
            add_if(writable, "Rename", "pencil", lambda: self.tree.start_rename(item), "F2")
            add_if(writable, "Edit Name && Description…", None, lambda: self.edit_details(item))
            if kind == "collection":
                add("Duplicate", "copy", lambda: self.duplicate(item))   # a copy is always local + editable
                if self.ctx.sync is not None:
                    menu.addSeparator()
                    add("Share…" if not role else "Sharing && Members…", "share", lambda: self.share(item))
            else:
                add_if(writable, "Duplicate", "copy", lambda: self.duplicate(item))
                add_if(writable, "Move to…", "move", lambda: self.move_with_dialog(item))
        else:
            add("Open", "file", lambda: self.ctx.bus.open_request.emit(item.data(0, ID_ROLE)))
            menu.addSeparator()
            add_if(writable, "Rename", "pencil", lambda: self.tree.start_rename(item), "F2")
            add_if(writable, "Duplicate", "copy", lambda: self.duplicate(item))
            add_if(writable, "Move to…", "move", lambda: self.move_with_dialog(item))
        menu.addSeparator()
        if kind == "collection" and role:
            label = "Delete for Everyone" if role == "owner" else "Leave Collection"
            add(label, "delete", lambda: self.delete_item(item), "Del")
        else:
            add_if(writable or kind == "collection", "Delete", "delete", lambda: self.delete_item(item), "Del")
        return menu

    def share(self, item: QTreeWidgetItem) -> None:
        from app.ui.dialogs.share_dialog import ShareDialog

        ShareDialog(self.ctx, item.data(0, ID_ROLE), self).exec()

    # ============================================================= actions
    def _selected_parent(self) -> tuple[int | None, int | None]:
        item = self.tree.currentItem()
        if item is None:
            return None, None
        kind = item.data(0, KIND_ROLE)
        if kind == "collection":
            return item.data(0, ID_ROLE), None
        if kind == "folder":
            return item.data(0, COLLECTION_ROLE), item.data(0, ID_ROLE)
        return item.data(0, COLLECTION_ROLE), item.data(0, PARENT_ROLE)

    def new_collection(self) -> None:
        result = NameDescriptionDialog.ask(self, "New Collection", "New Collection", ok_text="Create")
        if not result:
            return
        col = self.svc.create_collection(*result)
        self._expanded.add(f"collection:{col.id}")
        self.ctx.bus.tree_changed.emit()
        self.reveal("collection", col.id)
        self.ctx.bus.status_message.emit(f"Created collection “{col.name}”")

    def add_folder(self, item: QTreeWidgetItem) -> None:
        kind = item.data(0, KIND_ROLE)
        collection_id = item.data(0, COLLECTION_ROLE)
        parent_id = item.data(0, ID_ROLE) if kind == "folder" else None
        result = NameDescriptionDialog.ask(self, "New Folder", "New Folder", ok_text="Create")
        if not result:
            return
        try:
            folder = self.svc.create_folder(collection_id, result[0], parent_id, result[1])
        except CollectionServiceError as exc:
            show_error(self, "Could not create folder", str(exc))
            return
        self._expanded.update({f"{kind}:{item.data(0, ID_ROLE)}", f"folder:{folder.id}"})
        item.setExpanded(True)
        self.ctx.bus.tree_changed.emit()
        self.reveal("folder", folder.id)

    def add_request(self, item: QTreeWidgetItem) -> None:
        kind = item.data(0, KIND_ROLE)
        collection_id = item.data(0, COLLECTION_ROLE)
        folder_id = item.data(0, ID_ROLE) if kind == "folder" else None
        try:
            req = self.svc.create_request(ApiRequest(collection_id=collection_id, folder_id=folder_id,
                                                     name="New Request"))
        except CollectionServiceError as exc:
            show_error(self, "Could not create request", str(exc))
            return
        item.setExpanded(True)
        self.ctx.bus.tree_changed.emit()
        self.reveal("request", req.id)
        self.ctx.bus.open_request.emit(req.id)

    def edit_details(self, item: QTreeWidgetItem) -> None:
        kind, item_id = item.data(0, KIND_ROLE), item.data(0, ID_ROLE)
        current = self.svc.get_collection(item_id) if kind == "collection" else self.svc.get_folder(item_id)
        if current is None:
            return
        result = NameDescriptionDialog.ask(self, f"Edit {kind.title()}", current.name, current.description)
        if not result:
            return
        try:
            if kind == "collection":
                self.svc.update_collection(item_id, *result)
            else:
                self.svc.update_folder(item_id, *result)
        except CollectionServiceError as exc:
            show_error(self, "Could not save", str(exc))
            return
        self.ctx.bus.tree_changed.emit()

    def _on_rename_committed(self, kind: str, item_id: int, name: str) -> None:
        name = name.strip()
        current = {"collection": self.svc.get_collection, "folder": self.svc.get_folder,
                   "request": self.svc.get_request}[kind](item_id)
        if current is None:
            return
        if not name or name == current.name:
            self.refresh()  # restore the old label for empty names
            return
        try:
            if kind == "collection":
                self.svc.update_collection(item_id, name=name)
            elif kind == "folder":
                self.svc.update_folder(item_id, name=name)
            else:
                self.svc.rename_request(item_id, name)
                self.ctx.bus.request_renamed.emit(item_id, name)
        except CollectionServiceError as exc:
            self.refresh()
            show_error(self, "Could not rename", str(exc))
            return
        self.ctx.bus.tree_changed.emit()

    def duplicate(self, item: QTreeWidgetItem) -> None:
        kind, item_id = item.data(0, KIND_ROLE), item.data(0, ID_ROLE)
        try:
            if kind == "collection":
                created = self.svc.duplicate_collection(item_id)
            elif kind == "folder":
                created = self.svc.duplicate_folder(item_id)
            else:
                created = self.svc.duplicate_request(item_id)
        except CollectionServiceError as exc:
            show_error(self, "Could not duplicate", str(exc))
            return
        self.ctx.bus.tree_changed.emit()
        self.reveal(kind, created.id)
        self.ctx.bus.status_message.emit(f"Duplicated as “{created.name}”")

    def move_with_dialog(self, item: QTreeWidgetItem) -> None:
        kind, item_id = item.data(0, KIND_ROLE), item.data(0, ID_ROLE)
        excluded = set(self.svc.descendant_folder_ids(item_id)) if kind == "folder" else set()
        parent_folder = item.data(0, PARENT_ROLE)
        dialog = LocationDialog(self.ctx, f"Move “{item.text(0)}”", "Move",
                                initial=(item.data(0, COLLECTION_ROLE), parent_folder),
                                excluded_folders=excluded, parent=self)
        if dialog.exec() == LocationDialog.DialogCode.Accepted:
            collection_id, folder_id = dialog.location()
            self._on_move(kind, item_id, collection_id, folder_id, None)

    def _on_move(self, kind: str, item_id: int, collection_id: int, folder_id, position) -> None:
        try:
            if kind == "folder":
                self.svc.move_folder(item_id, collection_id, folder_id, position)
            else:
                self.svc.move_request(item_id, collection_id, folder_id, position)
        except CollectionServiceError as exc:
            show_error(self, "Could not move item", str(exc))
            return
        parent_key = f"folder:{folder_id}" if folder_id else f"collection:{collection_id}"
        self._expanded.add(parent_key)
        self.ctx.bus.tree_changed.emit()
        self.reveal(kind, item_id)

    def _on_collection_reorder(self, collection_id: int, position: int) -> None:
        self.svc.move_collection(collection_id, position)
        self.ctx.bus.tree_changed.emit()
        self.reveal("collection", collection_id)

    def delete_item(self, item: QTreeWidgetItem) -> None:
        kind, item_id = item.data(0, KIND_ROLE), item.data(0, ID_ROLE)
        name = item.text(0)
        if kind == "collection" and item.data(0, SHARED_ROLE):
            self._delete_shared(item_id, name, item.data(0, SHARED_ROLE))
            return
        if kind == "request":
            request_ids = {item_id}
            detail = "This request will be permanently deleted."
        else:
            request_ids = set()
            folders = 0
            stack = [item]
            while stack:
                node = stack.pop()
                for i in range(node.childCount()):
                    child = node.child(i)
                    if child.data(0, KIND_ROLE) == "request":
                        request_ids.add(child.data(0, ID_ROLE))
                    else:
                        folders += 1
                        stack.append(child)
            parts = []
            if folders:
                parts.append(f"{folders} folder{'s' if folders != 1 else ''}")
            if request_ids:
                parts.append(f"{len(request_ids)} request{'s' if len(request_ids) != 1 else ''}")
            detail = ("It contains " + " and ".join(parts) + ", which will also be deleted."
                      if parts else f"The {kind} is empty.")
        if not confirm(self, f"Delete {kind}", f"Delete {kind} “{name}”?",
                       informative=detail + " This cannot be undone."):
            return
        try:
            if kind == "collection":
                self.svc.delete_collection(item_id)
            elif kind == "folder":
                self.svc.delete_folder(item_id)
            else:
                self.svc.delete_request(item_id)
        except CollectionServiceError as exc:
            show_error(self, f"Could not delete {kind}", str(exc))
            return
        self.ctx.bus.requests_deleted.emit(request_ids)
        self.ctx.bus.tree_changed.emit()
        self.ctx.bus.status_message.emit(f"Deleted {kind} “{name}”")


    def _delete_shared(self, collection_id: int, name: str, role: str) -> None:
        sync = self.ctx.sync
        if sync is None or not sync.is_signed_in:
            if confirm(self, "Remove shared collection", f"Remove \u201c{name}\u201d from this computer?",
                       "Remove", informative="You are signed out, so it stays shared on the server. "
                                             "Unsynced changes on this computer will be lost."):
                if sync is not None:
                    sync.remove_local_copy(collection_id)
                else:
                    self.svc.delete_collection(collection_id)
                    self.ctx.bus.tree_changed.emit()
            return
        if role == "owner":
            ok = confirm(self, "Delete shared collection", f"Delete \u201c{name}\u201d for everyone?",
                         "Delete for Everyone",
                         informative="It will be removed from the server and from every member's sidebar. "
                                     "This cannot be undone.")
        else:
            ok = confirm(self, "Leave collection", f"Leave \u201c{name}\u201d?", "Leave",
                         informative="It will be removed from this computer. The owner can invite you again.")
        if ok:
            sync.delete_shared(collection_id,
                               on_done=lambda: self.ctx.bus.status_message.emit(
                                   f"{'Deleted' if role == 'owner' else 'Left'} \u201c{name}\u201d"),
                               on_error=lambda exc: show_error(self, "Could not complete", str(exc)))


class Sidebar(QWidget):
    """Icon rail on the far left + stacked panels."""

    panel_changed = Signal(int)

    def __init__(self, ctx: AppContext, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.ctx = ctx
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.rail = QWidget(objectName="Rail")
        self.rail.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.rail_layout = QVBoxLayout(self.rail)
        self.rail_layout.setContentsMargins(6, 8, 6, 8)
        self.rail_layout.setSpacing(4)
        self.rail_layout.addStretch(1)
        self.rail_group = QButtonGroup(self)
        self.rail_group.setExclusive(True)
        layout.addWidget(self.rail)

        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)

        self.collections = CollectionsPanel(ctx)
        self.add_panel("collections", "Collections", self.collections)
        ctx.theme.changed.connect(lambda *_: self._apply_theme())
        self._apply_theme()

    def add_panel(self, icon_name: str, title: str, widget: QWidget) -> None:
        btn = QToolButton()
        btn.setCheckable(True)
        btn.setToolTip(title)
        btn.setProperty("icon_name", icon_name)
        btn.setIconSize(QSize(20, 20))
        btn.setFixedSize(36, 36)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        index = self.stack.addWidget(widget)
        self.rail_group.addButton(btn, index)
        self.rail_layout.insertWidget(self.rail_layout.count() - 1, btn)
        btn.clicked.connect(lambda: self.show_panel(index))
        if index == 0:
            btn.setChecked(True)
        self._apply_theme()

    def show_panel(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        self.rail_group.button(index).setChecked(True)
        self.panel_changed.emit(index)

    def _apply_theme(self) -> None:
        p = self.ctx.theme.palette
        self.rail.setStyleSheet(
            f"QWidget#Rail {{ background: {p.surface}; border-right: 1px solid {p.border}; }}"
            f"QWidget#Rail QToolButton:checked {{ background: {p.selected}; }}")
        for btn in self.rail_group.buttons():
            btn.setIcon(icons.icon(btn.property("icon_name"), p.text_muted, 20))
