"""Multiple open request tabs: open/new/save/close, dirty tracking and
session persistence."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QMessageBox, QStackedWidget, QTabWidget, QWidget

from app.core import icons
from app.models.request import ApiRequest
from app.services.collection_service import CollectionServiceError
from app.ui.components.request_editor import RequestEditor
from app.ui.context import AppContext
from app.ui.dialogs.location_dialog import LocationDialog
from app.ui.widgets import BADGE_SIZE, EmptyState, method_badge, show_error, tool_button


class RequestWorkspace(QStackedWidget):
    """Shows the tab widget, or an empty state when no request is open."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self.tabs = QTabWidget(objectName="RequestTabs")
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.setElideMode(Qt.TextElideMode.ElideRight)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setIconSize(BADGE_SIZE)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(lambda *_: self._sync_view())
        self.new_tab_button = tool_button("plus", "New request (Ctrl+N)", "#888", lambda: self.new_request())
        self.tabs.setCornerWidget(self.new_tab_button, Qt.Corner.TopRightCorner)

        self.empty = EmptyState(
            "api", "No request open",
            "Create a new request, or open one from a collection in the sidebar.",
            [("New Request", lambda: self.new_request(), "primary")])
        self.addWidget(self.empty)
        self.addWidget(self.tabs)

        ctx.bus.request_renamed.connect(self._on_renamed)
        ctx.bus.requests_deleted.connect(self._on_deleted)
        ctx.bus.requests_changed.connect(self._on_changed_remotely)
        ctx.bus.tree_changed.connect(self._on_tree_changed)
        ctx.bus.open_request.connect(self.open_request)
        ctx.bus.new_request_in.connect(lambda c, f: self.new_request(c, f))
        ctx.theme.changed.connect(lambda *_: self._apply_theme())
        self._apply_theme()
        self._sync_view()

    # ================================================================ access
    def editors(self) -> list[RequestEditor]:
        return [self.tabs.widget(i) for i in range(self.tabs.count())]  # type: ignore[misc]

    def current_editor(self) -> RequestEditor | None:
        widget = self.tabs.currentWidget()
        return widget if isinstance(widget, RequestEditor) else None

    def find_tab(self, request_id: int) -> int:
        for i, editor in enumerate(self.editors()):
            if editor.request_id == request_id:
                return i
        return -1

    # ============================================================== open/new
    def open_request(self, request_id: int) -> RequestEditor | None:
        index = self.find_tab(request_id)
        if index >= 0:
            self.tabs.setCurrentIndex(index)
            return self.editors()[index]
        request = self.ctx.collections.get_request(request_id)
        if request is None:
            show_error(self, "Request not found", "The request no longer exists.")
            return None
        return self._add_editor(request)

    def new_request(self, collection_id: int | None = None, folder_id: int | None = None,
                    request: ApiRequest | None = None) -> RequestEditor:
        draft = request or ApiRequest(collection_id=collection_id, folder_id=folder_id)
        editor = self._add_editor(draft)
        editor.focus_url()
        return editor

    def _add_editor(self, request: ApiRequest) -> RequestEditor:
        editor = RequestEditor(self.ctx, request)
        index = self.tabs.addTab(editor, "")
        editor.dirty_changed.connect(lambda *_e, ed=editor: self._update_tab(ed))
        editor.meta_changed.connect(lambda ed=editor: self._update_tab(ed))
        editor.save_requested.connect(lambda save_as, ed=editor: self.save(ed, save_as))
        self._update_tab(editor)
        self.tabs.setCurrentIndex(index)
        self._sync_view()
        return editor

    # ================================================================== save
    def save_current(self, save_as: bool = False) -> bool:
        editor = self.current_editor()
        return self.save(editor, save_as) if editor else False

    def save(self, editor: RequestEditor, save_as: bool = False) -> bool:
        request = editor.current_request()
        svc = self.ctx.collections
        try:
            if request.id is not None and not save_as and svc.get_request(request.id) is not None:
                saved = svc.update_request(request)
                renamed = saved.name != editor.request.name
            else:
                dialog = LocationDialog(
                    self.ctx, "Save Request" if not save_as else "Save Request As", "Save",
                    ask_name=True, name=request.name if not save_as else f"{request.name} Copy",
                    initial=(request.collection_id, request.folder_id), parent=self)
                if dialog.exec() != LocationDialog.DialogCode.Accepted:
                    return False
                request.id = None
                request.name = dialog.request_name()
                request.collection_id, request.folder_id = dialog.location()
                saved = svc.create_request(request)
                renamed = False
                if save_as and editor.request_id is not None:
                    # Save As keeps the original tab untouched and opens the copy.
                    self.ctx.bus.tree_changed.emit()
                    self._add_editor(saved)
                    self.ctx.bus.status_message.emit(f"Saved “{saved.name}”")
                    return True
        except CollectionServiceError as exc:
            show_error(self, "Could not save request", str(exc))
            return False
        if editor.request_id != saved.id:
            editor.load(saved)
        else:
            editor.mark_saved(saved)
        self._update_tab(editor)
        self.ctx.bus.tree_changed.emit()
        if renamed:
            self.ctx.bus.request_renamed.emit(saved.id, saved.name)
        self.ctx.bus.request_saved.emit(saved.id)
        self.ctx.bus.status_message.emit(f"Saved “{saved.name}”")
        return True

    # ================================================================= close
    def close_tab(self, index: int, force: bool = False) -> bool:
        editor = self.tabs.widget(index)
        if not isinstance(editor, RequestEditor):
            return False
        if editor.is_dirty and not force:
            self.tabs.setCurrentIndex(index)
            box = QMessageBox(self)
            box.setWindowTitle("Unsaved changes")
            box.setIcon(QMessageBox.Icon.Warning)
            box.setText(f"Do you want to save the changes you made to “{editor.title()}”?")
            box.setInformativeText("Your changes will be lost if you don't save them.")
            save = box.addButton("Save", QMessageBox.ButtonRole.AcceptRole)
            discard = box.addButton("Don't Save", QMessageBox.ButtonRole.DestructiveRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(save)
            box.exec()
            clicked = box.clickedButton()
            if clicked is save:
                if not self.save(editor):
                    return False
            elif clicked is not discard:
                return False
        editor.cancel()
        self.tabs.removeTab(self.tabs.indexOf(editor))
        editor.deleteLater()
        self._sync_view()
        return True

    def close_current(self) -> None:
        if self.tabs.count():
            self.close_tab(self.tabs.currentIndex())

    def close_others(self, keep_index: int) -> None:
        keep = self.tabs.widget(keep_index)
        for editor in list(self.editors()):
            if editor is not keep and not self.close_tab(self.tabs.indexOf(editor)):
                return

    def cycle(self, step: int) -> None:
        if self.tabs.count() > 1:
            self.tabs.setCurrentIndex((self.tabs.currentIndex() + step) % self.tabs.count())

    # =============================================================== session
    def session_state(self) -> dict:
        tabs = []
        for editor in self.editors():
            entry: dict = {"id": editor.request_id}
            if editor.is_dirty or editor.request_id is None:
                draft = editor.current_request()
                entry["draft"] = draft.to_dict()
            tabs.append(entry)
        return {"tabs": tabs, "current": self.tabs.currentIndex()}

    def restore_session(self, state: dict | None) -> None:
        if not state:
            return
        for entry in state.get("tabs", []):
            draft = ApiRequest.from_dict(entry["draft"]) if entry.get("draft") else None
            saved = self.ctx.collections.get_request(entry["id"]) if entry.get("id") else None
            if saved is not None:
                editor = self._add_editor(saved)
                if draft is not None:
                    editor.restore_draft(draft)
            elif draft is not None:
                draft.id = None
                if draft.collection_id and not self.ctx.collections.get_collection(draft.collection_id):
                    draft.collection_id = draft.folder_id = None
                editor = self._add_editor(draft)
                if entry.get("id"):
                    editor.detach()
        current = state.get("current", 0)
        if 0 <= current < self.tabs.count():
            self.tabs.setCurrentIndex(current)
        self._sync_view()

    # ============================================================ bus events
    def _on_renamed(self, request_id: int, name: str) -> None:
        index = self.find_tab(request_id)
        if index >= 0:
            editor = self.editors()[index]
            if editor.title() != name:
                editor.apply_external_rename(name)

    def _on_deleted(self, request_ids: set) -> None:
        for editor in list(self.editors()):
            if editor.request_id in request_ids:
                if editor.is_dirty:
                    editor.detach()  # keep unsaved work as a draft
                    self._update_tab(editor)
                else:
                    self.close_tab(self.tabs.indexOf(editor), force=True)

    def _on_changed_remotely(self, request_ids: set) -> None:
        """A teammate changed requests we have open: refresh tabs without local edits."""
        for editor in self.editors():
            if editor.request_id in request_ids and not editor.is_dirty:
                saved = self.ctx.collections.get_request(editor.request_id)
                if saved is not None:
                    editor.load(saved)
                    self._update_tab(editor)

    def _on_tree_changed(self) -> None:
        for editor in self.editors():
            if editor.request_id is not None:
                saved = self.ctx.collections.get_request(editor.request_id)
                if saved is not None:
                    editor.apply_external_location(saved)
            else:
                editor.refresh_breadcrumb()
            self._update_tab(editor)

    # ================================================================ visuals
    def _update_tab(self, editor: RequestEditor) -> None:
        index = self.tabs.indexOf(editor)
        if index < 0:
            return
        title = editor.title()
        self.tabs.setTabText(index, f"{title}  ●" if editor.is_dirty else title)
        self.tabs.setTabIcon(index, method_badge(editor.method(), self.ctx.theme.method_color(editor.method())))
        path = editor.refresh_breadcrumb()
        tip = f"{path} / {title}" if path else f"{title} (unsaved)"
        self.tabs.setTabToolTip(index, tip)

    def _apply_theme(self) -> None:
        palette = self.ctx.theme.palette
        self.new_tab_button.setIcon(icons.icon("plus", palette.text_muted))
        self.new_tab_button.setIconSize(QSize(16, 16))
        self.empty.set_icon_color(palette.text_disabled)
        for editor in self.editors():
            self._update_tab(editor)

    def _sync_view(self) -> None:
        self.setCurrentWidget(self.tabs if self.tabs.count() else self.empty)
