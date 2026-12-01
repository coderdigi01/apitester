"""Sidebar tree of collections → nested folders → requests.

The widget only *displays* data and reports user intent through signals;
:class:`~app.ui.components.sidebar.CollectionsPanel` performs the operations.
Drag and drop is validated here and reported as a semantic move
(destination parent + index among same-kind siblings).
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QDragMoveEvent, QDropEvent, QKeyEvent, QKeySequence
from PySide6.QtWidgets import QAbstractItemView, QTreeWidget, QTreeWidgetItem

from app.core import icons
from app.core.theme import ThemeManager
from app.models.collection import TreeNode
from app.ui.widgets import BADGE_SIZE, method_badge

KIND_ROLE = Qt.ItemDataRole.UserRole
ID_ROLE = Qt.ItemDataRole.UserRole + 1
COLLECTION_ROLE = Qt.ItemDataRole.UserRole + 2
PARENT_ROLE = Qt.ItemDataRole.UserRole + 3  # parent folder id (folders/requests)
METHOD_ROLE = Qt.ItemDataRole.UserRole + 4
SHARED_ROLE = Qt.ItemDataRole.UserRole + 5  # owner/editor/viewer for shared collections

Indicator = QAbstractItemView.DropIndicatorPosition


def item_key(item: QTreeWidgetItem) -> str:
    return f"{item.data(0, KIND_ROLE)}:{item.data(0, ID_ROLE)}"


class CollectionTree(QTreeWidget):
    request_activated = Signal(int)                         # open request
    context_requested = Signal(object, QPoint)              # item | None, global pos
    rename_committed = Signal(str, int, str)                # kind, id, new name
    move_requested = Signal(str, int, int, object, object)  # kind, id, collection_id, folder_id, position
    collection_reorder_requested = Signal(int, int)         # collection id, position
    delete_requested = Signal(object)                       # item
    rename_requested = Signal(object)                       # item

    def __init__(self, theme: ThemeManager, parent=None):
        super().__init__(parent)
        self.theme = theme
        self._populating = False
        self._drag_item: QTreeWidgetItem | None = None
        self._filter = ""
        self.setHeaderHidden(True)
        self.setIndentation(14)
        self.setUniformRowHeights(True)
        self.setIconSize(QSize(BADGE_SIZE.width(), 16))
        self.setAnimated(False)
        self.setExpandsOnDoubleClick(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(
            lambda pos: self.context_requested.emit(self.itemAt(pos), self.viewport().mapToGlobal(pos)))
        self.itemActivated.connect(self._on_activated)
        self.itemClicked.connect(self._on_clicked)
        self.itemChanged.connect(self._on_item_changed)

    @property
    def is_populating(self) -> bool:
        return self._populating

    # ============================================================== populate
    def populate(self, roots: list[TreeNode], expanded: set[str], selected: str | None) -> None:
        self._populating = True
        self.setUpdatesEnabled(False)
        try:
            self.clear()
            for root in roots:
                self.addTopLevelItem(self._make_item(root))
            # Expansion only sticks once items are attached to the view.
            for item in self.iter_items():
                if item.childCount() and item_key(item) in expanded:
                    item.setExpanded(True)
            self._apply_filter()
            if selected:
                found = self.find_item(selected)
                if found is not None:
                    self.setCurrentItem(found)
                    self.scrollToItem(found)
        finally:
            self.setUpdatesEnabled(True)
            self._populating = False

    def _make_item(self, node: TreeNode) -> QTreeWidgetItem:
        item = QTreeWidgetItem([node.name])
        item.setData(0, KIND_ROLE, node.kind)
        item.setData(0, ID_ROLE, node.id)
        item.setData(0, COLLECTION_ROLE, node.collection_id)
        item.setData(0, PARENT_ROLE, node.parent_folder_id)
        item.setData(0, METHOD_ROLE, node.method)
        item.setData(0, SHARED_ROLE, node.shared_role)
        flags = (Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEditable
                 | Qt.ItemFlag.ItemIsDragEnabled)
        if node.kind != "request":
            flags |= Qt.ItemFlag.ItemIsDropEnabled
        item.setFlags(flags)
        tooltip = node.name
        if node.kind == "request" and node.url:
            tooltip += f"\n{node.method} {node.url}"
        if node.shared_role:
            tooltip += f"\nShared · your role: {node.shared_role.title()}"
        if node.description:
            tooltip += f"\n\n{node.description}"
        item.setToolTip(0, tooltip)
        self._decorate(item)
        for child in node.children:
            item.addChild(self._make_item(child))
        return item

    def _decorate(self, item: QTreeWidgetItem) -> None:
        palette = self.theme.palette
        kind = item.data(0, KIND_ROLE)
        if kind == "request":
            method = item.data(0, METHOD_ROLE) or "GET"
            item.setIcon(0, method_badge(method, self.theme.method_color(method)))
        elif kind == "folder":
            item.setIcon(0, icons.icon("folder-outline", palette.text_muted))
        else:
            role = item.data(0, SHARED_ROLE)
            name = "lock" if role == "viewer" else "team" if role else "layers"
            item.setIcon(0, icons.icon(name, palette.info if role else palette.text_muted))

    def refresh_icons(self) -> None:
        self._populating = True  # icon updates emit itemChanged; not a rename
        try:
            for item in self.iter_items():
                self._decorate(item)
        finally:
            self._populating = False

    # ================================================================ lookup
    def iter_items(self):
        stack = [self.topLevelItem(i) for i in reversed(range(self.topLevelItemCount()))]
        while stack:
            item = stack.pop()
            yield item
            stack.extend(item.child(i) for i in reversed(range(item.childCount())))

    def find_item(self, key: str) -> QTreeWidgetItem | None:
        return next((i for i in self.iter_items() if item_key(i) == key), None)

    def expanded_keys(self) -> set[str]:
        return {item_key(i) for i in self.iter_items() if i.isExpanded()}

    def selected_key(self) -> str | None:
        item = self.currentItem()
        return item_key(item) if item else None

    def reveal(self, key: str) -> None:
        item = self.find_item(key)
        if item is None:
            return
        parent = item.parent()
        while parent is not None:
            parent.setExpanded(True)
            parent = parent.parent()
        self.setCurrentItem(item)
        self.scrollToItem(item)

    # ================================================================ filter
    def set_filter(self, text: str) -> None:
        self._filter = text.strip().lower()
        self._apply_filter()

    def _apply_filter(self) -> int:
        """Hide non-matching items (ancestors of matches stay visible)."""
        needle = self._filter

        def visit(item: QTreeWidgetItem) -> bool:
            child_match = False
            for i in range(item.childCount()):
                child_match = visit(item.child(i)) or child_match
            own = not needle or needle in item.text(0).lower()
            visible = own or child_match
            item.setHidden(not visible)
            if needle and child_match:
                item.setExpanded(True)
            return visible

        return sum(visit(self.topLevelItem(i)) for i in range(self.topLevelItemCount()))

    # ============================================================== editing
    def start_rename(self, item: QTreeWidgetItem) -> None:
        self.setCurrentItem(item)
        self.editItem(item, 0)

    def _on_item_changed(self, item: QTreeWidgetItem, _column: int) -> None:
        if self._populating:
            return
        self.rename_committed.emit(item.data(0, KIND_ROLE), item.data(0, ID_ROLE), item.text(0))

    def _on_activated(self, item: QTreeWidgetItem, _column: int) -> None:
        if item.data(0, KIND_ROLE) == "request":
            self.request_activated.emit(item.data(0, ID_ROLE))

    def _on_clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        # Single click opens requests, like other API clients.
        if item.data(0, KIND_ROLE) == "request":
            self.request_activated.emit(item.data(0, ID_ROLE))

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        item = self.currentItem()
        if item is not None and self.state() != QAbstractItemView.State.EditingState:
            if event.key() == Qt.Key.Key_F2:
                self.rename_requested.emit(item)
                return
            if event.key() == Qt.Key.Key_Delete or event.matches(QKeySequence.StandardKey.Delete) or (
                    event.key() == Qt.Key.Key_Backspace
                    and event.modifiers() & Qt.KeyboardModifier.ControlModifier):
                self.delete_requested.emit(item)
                return
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if item.data(0, KIND_ROLE) == "request":
                    self.request_activated.emit(item.data(0, ID_ROLE))
                else:
                    item.setExpanded(not item.isExpanded())
                return
        super().keyPressEvent(event)

    # ========================================================= drag and drop
    def startDrag(self, supported_actions) -> None:  # noqa: N802
        self._drag_item = self.currentItem()
        super().startDrag(supported_actions)
        self._drag_item = None

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:  # noqa: N802
        super().dragMoveEvent(event)
        if self._resolve_drop(event.position().toPoint()) is None:
            event.ignore()
        else:
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        target = self._resolve_drop(event.position().toPoint())
        # We never let Qt move the items itself; the model is rebuilt from the DB.
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()
        if target is None or self._drag_item is None:
            return
        src = self._drag_item
        kind, src_id = src.data(0, KIND_ROLE), src.data(0, ID_ROLE)
        if kind == "collection":
            self.collection_reorder_requested.emit(src_id, target[2])
        else:
            collection_id, folder_id, position = target
            self.move_requested.emit(kind, src_id, collection_id, folder_id, position)

    def _resolve_drop(self, pos: QPoint):
        """Translate the drop position into ``(collection_id, folder_id, position)``
        for folders/requests or ``(None, None, index)`` for collections.
        Returns None for an invalid drop."""
        src = self._drag_item
        if src is None:
            return None
        kind = src.data(0, KIND_ROLE)
        target = self.itemAt(pos)
        indicator = self.dropIndicatorPosition()

        if kind == "collection":
            if target is None:
                return None, None, self.topLevelItemCount()
            while target.parent() is not None:
                target = target.parent()
            if target is src:
                return None
            index = self.indexOfTopLevelItem(target)
            src_index = self.indexOfTopLevelItem(src)
            if indicator == Indicator.BelowItem or (indicator == Indicator.OnItem and src_index < index):
                index += 1
            if src_index < index:
                index -= 1
            return None, None, index

        if target is None or target is src:
            return None
        # A folder may not be dropped inside its own subtree.
        walk = target
        while walk is not None:
            if walk is src:
                return None
            walk = walk.parent()

        target_kind = target.data(0, KIND_ROLE)
        if indicator == Indicator.OnItem and target_kind != "request":
            folder_id = target.data(0, ID_ROLE) if target_kind == "folder" else None
            return target.data(0, COLLECTION_ROLE), folder_id, None
        if indicator == Indicator.OnViewport:
            return None
        if target_kind == "collection":
            # Above/below a collection row: only "into" makes sense.
            if indicator == Indicator.BelowItem and target.isExpanded():
                return target.data(0, COLLECTION_ROLE), None, 0
            return None

        parent = target.parent()
        parent_kind = parent.data(0, KIND_ROLE)
        folder_id = parent.data(0, ID_ROLE) if parent_kind == "folder" else None
        siblings = [parent.child(i) for i in range(parent.childCount())
                    if parent.child(i).data(0, KIND_ROLE) == kind and parent.child(i) is not src]
        below = indicator in (Indicator.BelowItem, Indicator.OnItem)
        if target_kind == kind:
            position = siblings.index(target) + (1 if below else 0)
        elif kind == "request":   # dropped next to a folder: requests follow folders
            position = 0
        else:                     # folder dropped next to a request: folders precede requests
            position = len(siblings)
        return parent.data(0, COLLECTION_ROLE), folder_id, position
