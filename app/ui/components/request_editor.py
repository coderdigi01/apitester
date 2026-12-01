"""Editor for a single request: name, method, URL, params, auth, headers, body."""
from __future__ import annotations

import json

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QLineEdit, QMenu, QPlainTextEdit, QSplitter, QTabWidget,
    QToolButton, QVBoxLayout, QWidget,
)

from app.core import icons
from app.core.theme import Palette
from app.models.request import HTTP_METHODS, ApiRequest
from app.services.url_utils import params_from_url, url_with_params
from app.ui.components.auth_editor import AuthEditor
from app.ui.components.body_editor import BodyEditor
from app.ui import http_worker
from app.services.http_service import HttpOptions, HttpResponse
from app.ui.components.key_value_table import KeyValueEditor
from app.ui.components.response_viewer import ResponseViewer
from app.ui.context import AppContext
from app.ui.widgets import button, tool_button

TAB_PARAMS, TAB_AUTH, TAB_HEADERS, TAB_BODY, TAB_DOCS = range(5)


class RequestEditor(QWidget):
    dirty_changed = Signal(bool)
    meta_changed = Signal()          # name / method changed (tab title + icon)
    save_requested = Signal(bool)    # save_as flag
    sending_changed = Signal(bool)

    def __init__(self, ctx: AppContext, request: ApiRequest, parent: QWidget | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self.request = request
        self._baseline = ""
        self._dirty = False
        self._loading = False
        self._syncing_params = False
        self._task: http_worker.HttpTask | None = None
        self._recheck = QTimer(self, singleShot=True, interval=0)
        self._recheck.timeout.connect(self._check_dirty)
        self._build()
        self.load(request)
        ctx.theme.changed.connect(self.apply_theme)
        self.apply_theme(ctx.theme.palette)

    # ================================================================= layout
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 8)
        root.setSpacing(10)

        # ----- breadcrumb + name + save
        header = QHBoxLayout()
        header.setSpacing(4)
        self.breadcrumb = QLabel(objectName="Breadcrumb")
        header.addWidget(self.breadcrumb)
        self.name_input = QLineEdit(objectName="NameInput")
        self.name_input.setPlaceholderText("Request name")
        self.name_input.setFrame(False)
        self.name_input.setMinimumWidth(160)
        header.addWidget(self.name_input, 1)
        self.save_button = button("Save", None, lambda: self.save_requested.emit(False))
        self.save_button.setToolTip("Save request (Ctrl+S)")
        header.addWidget(self.save_button)
        self.more_button = tool_button("dots", "More actions", "#888")
        self.more_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.more_button)
        menu.addAction("Save As…", lambda: self.save_requested.emit(True))
        self.more_button.setMenu(menu)
        header.addWidget(self.more_button)
        root.addLayout(header)

        # ----- method + URL
        url_row = QHBoxLayout()
        url_row.setSpacing(0)
        self.method_combo = QComboBox(objectName="MethodCombo")
        self.method_combo.addItems(HTTP_METHODS)
        self.method_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        url_row.addWidget(self.method_combo)
        self.url_input = QLineEdit(objectName="UrlInput")
        self.url_input.setPlaceholderText("Enter URL, e.g. {{base_url}}/api/users")
        self.url_input.setClearButtonEnabled(True)
        url_row.addWidget(self.url_input, 1)
        url_row.addSpacing(8)
        self.send_button = button("Send", "primary", self.send)
        self.send_button.setToolTip("Send request (Ctrl+Enter)")
        self.send_button.setMinimumWidth(96)
        self.send_button.setFixedHeight(36)
        url_row.addWidget(self.send_button)
        root.addLayout(url_row)

        # ----- configuration tabs (response pane is added below in the splitter)
        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.setChildrenCollapsible(False)
        self.tabs = QTabWidget(objectName="ConfigTabs")
        self.tabs.setDocumentMode(True)
        self.params = KeyValueEditor("Query Params")
        self.auth = AuthEditor()
        self.headers = KeyValueEditor("Headers", key_placeholder="Header", value_placeholder="Value")
        self.body = BodyEditor(self.ctx.theme.palette)
        self.description = QPlainTextEdit()
        self.description.setPlaceholderText("Describe what this request does, expected inputs, notes…")
        for widget, title in ((self.params, "Params"), (self.auth, "Authorization"),
                              (self.headers, "Headers"), (self.body, "Body"),
                              (self.description, "Description")):
            page = QWidget()
            lay = QVBoxLayout(page)
            lay.setContentsMargins(0, 10, 0, 0)
            lay.addWidget(widget)
            self.tabs.addTab(page, title)
        self.splitter.addWidget(self.tabs)
        self.response_viewer = ResponseViewer(self.ctx.theme.palette)
        self.response_viewer.cancel_requested.connect(self.cancel)
        self.splitter.addWidget(self.response_viewer)
        self.splitter.setSizes([280, 420])
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        root.addWidget(self.splitter, 1)

        # ----- signals
        self.name_input.textChanged.connect(self._on_meta_changed)
        self.method_combo.currentTextChanged.connect(self._on_method_changed)
        self.url_input.textEdited.connect(self._on_url_edited)
        self.url_input.returnPressed.connect(self.send)
        self.url_input.textChanged.connect(self._changed)
        self.params.changed.connect(self._on_params_changed)
        self.headers.changed.connect(self._changed)
        self.auth.changed.connect(self._changed)
        self.body.changed.connect(self._changed)
        self.body.error.connect(self.ctx.bus.status_message)
        self.description.textChanged.connect(self._changed)

    # ================================================================ public
    def load(self, request: ApiRequest) -> None:
        self._loading = True
        try:
            self.request = request.copy()
            self.name_input.setText(request.name)
            self.method_combo.setCurrentText(request.method.upper())
            self.url_input.setText(request.url)
            self.params.set_items(request.query_params)
            self.headers.set_items(request.headers)
            self.auth.set_auth(request.authorization)
            self.body.set_body(request.body_type, request.body)
            self.description.setPlainText(request.description)
        finally:
            self._loading = False
        self._baseline = self.current_request().content_signature()
        self._update_method_color()
        self.refresh_breadcrumb()
        self._update_tab_labels()
        self._set_dirty(False)

    def current_request(self) -> ApiRequest:
        req = ApiRequest(
            id=self.request.id, collection_id=self.request.collection_id, folder_id=self.request.folder_id,
            name=self.name_input.text().strip() or "Untitled Request",
            description=self.description.toPlainText(),
            method=self.method_combo.currentText(), url=self.url_input.text().strip(),
            headers=self.headers.items(), query_params=self.params.items(),
            authorization=self.auth.auth(), body_type=self.body.body_type(), body=self.body.body(),
        )
        req.created_at, req.updated_at = self.request.created_at, self.request.updated_at
        return req

    @property
    def request_id(self) -> int | None:
        return self.request.id

    @property
    def is_dirty(self) -> bool:
        return self._dirty

    def title(self) -> str:
        return self.name_input.text().strip() or "Untitled Request"

    def method(self) -> str:
        return self.method_combo.currentText()

    def mark_saved(self, saved: ApiRequest) -> None:
        """Adopt the persisted request as the new clean baseline."""
        self.request = saved.copy()
        self._baseline = self.current_request().content_signature()
        self.refresh_breadcrumb()
        self._set_dirty(self.current_request().content_signature() != self._baseline)

    def apply_external_rename(self, name: str) -> None:
        """The request was renamed elsewhere (sidebar) – keep other edits dirty."""
        self.request.name = name
        baseline = json.loads(self._baseline)
        baseline["name"] = name
        self._baseline = json.dumps(baseline, sort_keys=True)
        self.name_input.blockSignals(True)
        self.name_input.setText(name)
        self.name_input.blockSignals(False)
        self.meta_changed.emit()
        self._check_dirty()

    def apply_external_location(self, saved: ApiRequest) -> None:
        self.request.collection_id, self.request.folder_id = saved.collection_id, saved.folder_id
        self.refresh_breadcrumb()

    def detach(self) -> None:
        """The saved request was deleted: keep the content as an unsaved draft."""
        self.request.id = None
        self.request.collection_id = self.request.folder_id = None
        self.refresh_breadcrumb()
        self._baseline = ""
        self._check_dirty()

    def restore_draft(self, draft: ApiRequest) -> None:
        """Load unsaved edits on top of the saved baseline (session restore)."""
        baseline = self._baseline
        keep = (self.request.id, self.request.collection_id, self.request.folder_id)
        self.load(draft)
        self.request.id, self.request.collection_id, self.request.folder_id = keep
        self._baseline = baseline
        self.refresh_breadcrumb()
        self._check_dirty()

    def refresh_breadcrumb(self) -> str:
        parts: list[str] = []
        if self.request.collection_id is not None:
            col = self.ctx.collections.get_collection(self.request.collection_id)
            if col:
                parts.append(col.name)
                parts += [f.name for f in self.ctx.collections.folder_path(self.request.folder_id)]
        text = " / ".join(parts)
        self.breadcrumb.setText(f"{text} / " if text else "")
        self.breadcrumb.setVisible(bool(text))
        return text

    # ================================================================ sending
    @property
    def is_sending(self) -> bool:
        return self._task is not None

    def send(self) -> None:
        """Send the request on a worker thread (or cancel if one is running)."""
        if self._task is not None:
            self.cancel()
            return
        task = http_worker.HttpTask(self.current_request(), HttpOptions.from_settings(self.ctx.settings),
                                    self.ctx.variables())
        task.signals.finished.connect(lambda result, t=task: self._on_finished(t, result))
        self._task = task
        self.response_viewer.show_loading()
        self._set_sending(True)
        http_worker.start(task)

    def cancel(self) -> None:
        task, self._task = self._task, None
        if task is None:
            return
        task.cancel()  # the worker stops at the next chunk; its late result is ignored
        self.response_viewer.show_response(HttpResponse(cancelled=True, error="Request cancelled"))
        self._set_sending(False)

    def _on_finished(self, task: "http_worker.HttpTask", result: HttpResponse) -> None:
        if task is not self._task:
            return  # cancelled or superseded
        self._task = None
        self._set_sending(False)
        self.response_viewer.show_response(result)
        self.ctx.bus.request_sent.emit(task.request, result)
        if result.ok:
            self.ctx.bus.status_message.emit(
                f"{result.status_code} {result.reason} — {result.method} {result.url}")

    def _set_sending(self, sending: bool) -> None:
        self.send_button.setText("Cancel" if sending else "Send")
        self.send_button.setProperty("variant", None if sending else "primary")
        self.send_button.style().unpolish(self.send_button)
        self.send_button.style().polish(self.send_button)
        self.sending_changed.emit(sending)

    def focus_url(self) -> None:
        self.url_input.setFocus()
        self.url_input.selectAll()

    def apply_theme(self, palette: Palette) -> None:
        self.body.set_palette(palette)
        self.response_viewer.set_palette(palette)
        for editor in (self.params, self.headers):
            editor.set_icon_color(palette.text_muted)
        self.body.set_icon_color(palette.text_muted)
        self.more_button.setIcon(icons.icon("dots", palette.text_muted))
        self._update_method_color()
        self.name_input.setStyleSheet(
            f"QLineEdit#NameInput {{ background: transparent; border: 1px solid transparent; "
            f"font-weight: 600; padding: 3px 4px; }}"
            f"QLineEdit#NameInput:hover {{ border: 1px solid {palette.border}; }}"
            f"QLineEdit#NameInput:focus {{ border: 1px solid {palette.border_strong}; "
            f"background: {palette.surface_alt}; }}")

    # ============================================================== internals
    def _changed(self, *_args) -> None:
        if not self._loading:
            self._recheck.start()

    def _on_meta_changed(self, *_args) -> None:
        if not self._loading:
            self.meta_changed.emit()
        self._changed()

    def _on_method_changed(self, *_args) -> None:
        self._update_method_color()
        self._on_meta_changed()

    def _update_method_color(self) -> None:
        palette = self.ctx.theme
        for i, method in enumerate(HTTP_METHODS):
            self.method_combo.setItemData(i, QColor(palette.method_color(method)), Qt.ItemDataRole.ForegroundRole)
        color = palette.method_color(self.method_combo.currentText())
        self.method_combo.setStyleSheet(f"QComboBox#MethodCombo {{ color: {color}; }}")

    def _on_url_edited(self, text: str) -> None:
        if self._syncing_params:
            return
        self._syncing_params = True
        try:
            self.params.set_items(params_from_url(text, self.params.items()))
        finally:
            self._syncing_params = False
        self._changed()

    def _on_params_changed(self) -> None:
        if not self._syncing_params and not self._loading:
            self._syncing_params = True
            try:
                pos = self.url_input.cursorPosition()
                self.url_input.setText(url_with_params(self.url_input.text(), self.params.items()))
                self.url_input.setCursorPosition(min(pos, len(self.url_input.text())))
            finally:
                self._syncing_params = False
        self._changed()

    def _update_tab_labels(self) -> None:
        def label(base: str, count: int) -> str:
            return f"{base} ({count})" if count else base

        self.tabs.setTabText(TAB_PARAMS, label("Params", sum(1 for p in self.params.items() if p.enabled)))
        self.tabs.setTabText(TAB_HEADERS, label("Headers", sum(1 for h in self.headers.items() if h.enabled)))
        auth_type = self.auth.auth().get("type")
        self.tabs.setTabText(TAB_AUTH, "Authorization" + (" •" if auth_type != "none" else ""))
        self.tabs.setTabText(TAB_BODY, "Body" + (" •" if self.body.body_type() != "none" else ""))

    def _check_dirty(self) -> None:
        self._update_tab_labels()
        self._set_dirty(self.current_request().content_signature() != self._baseline)

    def _set_dirty(self, dirty: bool) -> None:
        if dirty != self._dirty:
            self._dirty = dirty
            self.dirty_changed.emit(dirty)
