"""Response pane: status pill, time, size, body (JSON/XML/HTML/Text/Raw or
Preview), headers, cookies, find, wrap, copy and save; plus empty, loading
and error states."""
from __future__ import annotations

import json
import os
import re
from urllib.parse import urlsplit
from xml.dom import minidom

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QProgressBar,
    QPushButton, QStackedWidget, QTabBar, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout,
    QWidget,
)

from app import config
from app.core import icons
from app.core.theme import Palette
from app.services.http_service import HttpResponse, format_duration, format_size
from app.ui.components.code_editor import CodeEditor
from app.ui.components.response_preview import ResponsePreview
from app.ui.widgets import button

HIGHLIGHT_LIMIT = 1_000_000       # characters; larger bodies are shown without highlighting
DISPLAY_LIMIT = 5_000_000         # characters shown in the editor; save the response for the rest
FORMATS = ["JSON", "XML", "HTML", "Text", "Raw"]
TAB_BODY, TAB_COOKIES, TAB_HEADERS = range(3)
EXTENSIONS = {"application/json": ".json", "text/html": ".html", "application/xml": ".xml", "text/xml": ".xml",
              "text/plain": ".txt", "text/csv": ".csv", "image/png": ".png", "image/jpeg": ".jpg",
              "image/gif": ".gif", "image/svg+xml": ".svg", "image/webp": ".webp", "application/pdf": ".pdf"}


def _table(columns: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(columns))
    table.setHorizontalHeaderLabels(columns)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(30)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setWordWrap(False)
    header = table.horizontalHeader()
    header.setHighlightSections(False)
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    header.setStretchLastSection(True)
    return table


def _icon_button(icon_name: str, tooltip: str, checkable: bool = False) -> QToolButton:
    btn = QToolButton()
    btn.setProperty("icon_name", icon_name)
    btn.setToolTip(tooltip)
    btn.setCheckable(checkable)
    btn.setAutoRaise(True)
    btn.setIconSize(QSize(16, 16))
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    return btn


def detect_format(response: HttpResponse) -> str:
    lang = response.language()
    return {"json": "JSON", "xml": "XML", "html": "HTML"}.get(lang, "Text")


def format_body(response: HttpResponse, fmt: str) -> tuple[str, str]:
    """Return ``(text, highlighter language)`` for a body format."""
    text = response.text()
    if fmt == "Raw":
        return text, "text"
    if fmt == "JSON":
        try:
            return json.dumps(json.loads(text), indent=2, ensure_ascii=False), "json"
        except ValueError:
            return text, "json"
    if fmt == "XML":
        try:
            pretty = minidom.parseString(response.body).toprettyxml(indent="  ")
            return "\n".join(line for line in pretty.splitlines() if line.strip()), "xml"
        except Exception:  # noqa: BLE001 - not well-formed XML: show as-is
            return text, "xml"
    if fmt == "HTML":
        return text, "html"
    return text, "text"


class ResponseViewer(QWidget):
    cancel_requested = Signal()

    def __init__(self, palette: Palette, parent: QWidget | None = None):
        super().__init__(parent)
        self._palette = palette
        self.response: HttpResponse | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.setSpacing(0)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack)
        self._build_empty()
        self._build_loading()
        self._build_error()
        self._build_response()
        self.set_palette(palette)
        self.show_empty()

    # ================================================================ build
    def _build_empty(self) -> None:
        self.empty_page = QWidget()
        el = QVBoxLayout(self.empty_page)
        el.addStretch(1)
        self.empty_icon = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        el.addWidget(self.empty_icon)
        hint = QLabel("Enter the URL and click Send to get a response", alignment=Qt.AlignmentFlag.AlignCenter)
        hint.setProperty("muted", True)
        el.addWidget(hint)
        el.addStretch(2)
        self.stack.addWidget(self.empty_page)

    def _build_loading(self) -> None:
        self.loading_page = QWidget()
        ll = QVBoxLayout(self.loading_page)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(3)
        ll.addWidget(self.progress)
        ll.addStretch(1)
        sending = QLabel("Sending request…", alignment=Qt.AlignmentFlag.AlignCenter)
        sending.setProperty("muted", True)
        ll.addWidget(sending)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(button("Cancel", None, self.cancel_requested.emit))
        row.addStretch(1)
        ll.addLayout(row)
        ll.addStretch(2)
        self.stack.addWidget(self.loading_page)

    def _build_error(self) -> None:
        self.error_page = QWidget()
        erl = QVBoxLayout(self.error_page)
        erl.addStretch(1)
        self.error_icon = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        erl.addWidget(self.error_icon)
        self.error_title = QLabel(objectName="EmptyTitle", alignment=Qt.AlignmentFlag.AlignCenter)
        erl.addWidget(self.error_title)
        self.error_text = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.error_text.setWordWrap(True)
        erl.addWidget(self.error_text)
        self.error_detail = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.error_detail.setProperty("muted", True)
        self.error_detail.setWordWrap(True)
        self.error_detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        erl.addWidget(self.error_detail)
        erl.addStretch(2)
        self.stack.addWidget(self.error_page)

    def _build_response(self) -> None:
        self.response_page = QWidget()
        rl = QVBoxLayout(self.response_page)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(6)

        # ----- Body | Cookies | Headers            200 OK • 356 ms • 5.23 KB   Save Response
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.section_tabs = QTabBar()
        self.section_tabs.setDrawBase(False)
        self.section_tabs.setExpanding(False)
        for title in ("Body", "Cookies", "Headers"):
            self.section_tabs.addTab(title)
        bar.addWidget(self.section_tabs)
        bar.addStretch(1)
        self.status_label = QLabel()
        self.status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.status_label.setFixedHeight(22)
        self.time_label = QLabel()
        self.size_label = QLabel()
        self._dots = [QLabel("•"), QLabel("•")]
        bar.addWidget(self.status_label)
        bar.addWidget(self._dots[0])
        bar.addWidget(self.time_label)
        bar.addWidget(self._dots[1])
        bar.addWidget(self.size_label)
        bar.addSpacing(8)
        self.save_button = QPushButton("Save Response")
        self.save_button.setProperty("variant", "flat")
        self.save_button.setProperty("icon_name", "download")
        self.save_button.setToolTip("Save the response body to a file")
        self.save_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_button.clicked.connect(self.download)
        bar.addWidget(self.save_button)
        rl.addLayout(bar)

        self.sections = QStackedWidget()

        # ----- body: [{ } JSON ▾] [Preview]                 wrap  search  copy
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(6)
        tools = QHBoxLayout()
        tools.setSpacing(6)
        self.format_combo = QComboBox(objectName="FormatCombo")
        for fmt in FORMATS:
            self.format_combo.addItem(fmt)
        self.format_combo.setToolTip("Body format")
        self.format_combo.setMinimumWidth(96)
        tools.addWidget(self.format_combo)
        self.preview_button = QPushButton("Preview")
        self.preview_button.setCheckable(True)
        self.preview_button.setProperty("variant", "flat")
        self.preview_button.setProperty("icon_name", "eye-outline")
        self.preview_button.setToolTip("Preview: rendered HTML, images, PDFs, or a JSON tree")
        self.preview_button.setCursor(Qt.CursorShape.PointingHandCursor)
        tools.addWidget(self.preview_button)
        self.content_type_label = QLabel()
        self.content_type_label.setProperty("muted", True)
        tools.addSpacing(6)
        tools.addWidget(self.content_type_label)
        tools.addStretch(1)
        self.wrap_button = _icon_button("wrap", "Wrap lines", checkable=True)
        self.search_button = _icon_button("search", "Find in response (Ctrl+F)", checkable=True)
        self.copy_button = _icon_button("copy", "Copy response body")
        for b in (self.wrap_button, self.search_button, self.copy_button):
            tools.addWidget(b)
        bl.addLayout(tools)

        # find bar
        self.find_bar = QWidget()
        fl = QHBoxLayout(self.find_bar)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(4)
        self.find_input = QLineEdit(placeholderText="Find in response")
        self.find_input.setClearButtonEnabled(True)
        self.find_count = QLabel()
        self.find_count.setProperty("muted", True)
        self.find_prev = _icon_button("chevron-up", "Previous match (Shift+Enter)")
        self.find_next = _icon_button("chevron-down", "Next match (Enter)")
        self.find_close = _icon_button("close", "Close (Esc)")
        fl.addWidget(self.find_input, 1)
        fl.addWidget(self.find_count)
        for b in (self.find_prev, self.find_next, self.find_close):
            fl.addWidget(b)
        self.find_bar.hide()
        bl.addWidget(self.find_bar)

        self.notice = QLabel()
        self.notice.setProperty("muted", True)
        self.notice.hide()
        bl.addWidget(self.notice)
        self.body_stack = QStackedWidget()
        self.body_editor = CodeEditor(self._palette, "json", read_only=True)
        self.preview = ResponsePreview(self._palette)
        self.body_stack.addWidget(self.body_editor)
        self.body_stack.addWidget(self.preview)
        bl.addWidget(self.body_stack, 1)
        self.sections.addWidget(body)

        # ----- cookies / headers
        self.cookies_table = _table(["Name", "Value", "Domain", "Path", "Expires", "HttpOnly", "Secure"])
        self.cookies_table.setColumnWidth(0, 160)
        self.cookies_table.setColumnWidth(1, 260)
        self.headers_table = _table(["Key", "Value"])
        self.headers_table.setColumnWidth(0, 260)
        self.sections.addWidget(self.cookies_table)
        self.sections.addWidget(self.headers_table)
        rl.addWidget(self.sections, 1)
        self.stack.addWidget(self.response_page)

        # ----- signals
        self.section_tabs.currentChanged.connect(self.sections.setCurrentIndex)
        self.format_combo.currentTextChanged.connect(lambda _t: self._on_format_changed())
        self.preview_button.toggled.connect(lambda _on: self._render_body())
        self.wrap_button.toggled.connect(self._toggle_wrap)
        self.copy_button.clicked.connect(self.copy_body)
        self.search_button.toggled.connect(self._toggle_find)
        self.find_input.textChanged.connect(self._on_find_text)
        self.find_input.returnPressed.connect(lambda: self._find_step(False))
        self.find_next.clicked.connect(lambda: self._find_step(False))
        self.find_prev.clicked.connect(lambda: self._find_step(True))
        self.find_close.clicked.connect(lambda: self.search_button.setChecked(False))
        QShortcut(QKeySequence.StandardKey.Find, self, activated=lambda: self.search_button.setChecked(True),
                  context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        QShortcut(QKeySequence("Shift+Return"), self.find_input, activated=lambda: self._find_step(True),
                  context=Qt.ShortcutContext.WidgetShortcut)
        QShortcut(QKeySequence("Escape"), self.find_bar, activated=lambda: self.search_button.setChecked(False),
                  context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.wrap_button.setChecked(True)  # long tokens wrap by default

    # ================================================================ states
    def show_empty(self) -> None:
        self.response = None
        self.stack.setCurrentWidget(self.empty_page)

    def show_loading(self) -> None:
        self.stack.setCurrentWidget(self.loading_page)

    def show_response(self, response: HttpResponse) -> None:
        self.response = response
        if not response.ok:
            self._show_error(response)
            return
        self._render_meta()
        self.section_tabs.setTabText(TAB_HEADERS, f"Headers ({len(response.headers)})")
        self.section_tabs.setTabText(TAB_COOKIES, f"Cookies ({len(response.cookies)})" if response.cookies
                                     else "Cookies")
        self._fill_table(self.headers_table, response.headers)
        self._fill_table(self.cookies_table, [
            (c["name"], c["value"], c["domain"], c["path"], c["expires"], "Yes" if c["http_only"] else "",
             "Yes" if c["secure"] else "") for c in response.cookies])
        self.content_type_label.setText(response.content_type)
        self.format_combo.blockSignals(True)
        self.format_combo.setCurrentText(detect_format(response))
        self.format_combo.blockSignals(False)
        # Images and PDFs are only meaningful as a preview.
        if response.content_type.startswith("image/") or response.content_type == "application/pdf":
            self.preview_button.setChecked(True)
        self._render_body()
        self.stack.setCurrentWidget(self.response_page)

    def _render_meta(self) -> None:
        response, p = self.response, self._palette
        code = response.status_code
        if code < 300:
            fg, bg = p.success, p.success_bg
        elif code < 400:
            fg, bg = p.info, p.info_bg
        elif code < 500:
            fg, bg = p.warning, p.warning_bg
        else:
            fg, bg = p.danger, p.danger_bg
        self.status_label.setText(f"{code} {response.reason}".strip())
        self.status_label.setStyleSheet(
            f"QLabel {{ color: {fg}; background: {bg}; border-radius: 4px; padding: 2px 6px; font-weight: 600; }}")
        self.status_label.setToolTip(f"{response.http_version}  {response.method} {response.url}")
        self.time_label.setText(format_duration(response.elapsed_ms))
        self.time_label.setToolTip("Total time to receive the full response")
        self.size_label.setText(format_size(response.total_size))
        self.size_label.setToolTip(f"Body: {format_size(response.body_size)}\n"
                                   f"Headers: {format_size(response.headers_size)}")
        for label in (self.time_label, self.size_label, *self._dots):
            label.setStyleSheet(f"QLabel {{ color: {p.text_muted}; }}")

    def _show_error(self, response: HttpResponse) -> None:
        p = self._palette
        if response.cancelled:
            self.error_icon.setPixmap(icons.pixmap("stop", p.text_disabled, 40))
            self.error_title.setText("Request cancelled")
            self.error_text.setText("")
            self.error_detail.setText("")
        else:
            self.error_icon.setPixmap(icons.pixmap("alert", p.danger, 40))
            self.error_title.setText("Could not send request")
            self.error_text.setText(response.error)
            self.error_detail.setText(response.error_detail)
        self.stack.setCurrentWidget(self.error_page)

    # ================================================================== body
    def _on_format_changed(self) -> None:
        if self.preview_button.isChecked():
            self.preview_button.setChecked(False)  # picking a text format leaves preview mode
        else:
            self._render_body()

    def _render_body(self) -> None:
        response = self.response
        if response is None or not response.ok:
            return
        self.notice.hide()
        previewing = self.preview_button.isChecked()
        self.format_combo.setEnabled(not previewing)
        self.wrap_button.setEnabled(not previewing)
        self.search_button.setEnabled(not previewing)
        if previewing:
            self.search_button.setChecked(False)
            self.preview.show_response(response)
            self.body_stack.setCurrentWidget(self.preview)
            return
        self.body_stack.setCurrentWidget(self.body_editor)
        if response.is_binary() and response.language() == "text":
            self.body_editor.set_language("text")
            self.body_editor.setPlainText(
                f"Binary response ({response.content_type or 'unknown type'}, {format_size(response.body_size)}).\n"
                "Use Preview to view it or Save Response to store it.")
            return
        text, language = format_body(response, self.format_combo.currentText())
        notices = []
        if response.truncated:
            notices.append("The response exceeded 100 MB and was truncated.")
        if len(text) > DISPLAY_LIMIT:
            text = text[:DISPLAY_LIMIT]
            notices.append(f"Showing the first {DISPLAY_LIMIT // 1_000_000} MB — use Save Response for the rest.")
        if len(text) > HIGHLIGHT_LIMIT and language != "text":
            language = "text"
            notices.append("Syntax highlighting is off for large responses.")
        self.body_editor.set_language(language)
        self.body_editor.setPlainText(text)
        if notices:
            self.notice.setText("  ".join(notices))
            self.notice.show()
        if self.find_bar.isVisible():
            self._on_find_text(self.find_input.text())

    def _toggle_wrap(self, on: bool) -> None:
        self.body_editor.setLineWrapMode(
            CodeEditor.LineWrapMode.WidgetWidth if on else CodeEditor.LineWrapMode.NoWrap)

    @staticmethod
    def _fill_table(table: QTableWidget, rows: list[tuple]) -> None:
        table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                item = QTableWidgetItem(str(value))
                item.setToolTip(str(value))
                table.setItem(r, c, item)

    # ================================================================== find
    def _toggle_find(self, on: bool) -> None:
        self.find_bar.setVisible(on)
        if on:
            self.find_input.setFocus()
            self.find_input.selectAll()
            self._on_find_text(self.find_input.text())
        else:
            self.body_editor.highlight_matches("")
            self.find_count.setText("")

    def _on_find_text(self, text: str) -> None:
        count = self.body_editor.highlight_matches(text)
        self.find_count.setText("" if not text else (f"{count} match{'es' if count != 1 else ''}"
                                                     if count else "No results"))

    def _find_step(self, backward: bool) -> None:
        term = self.find_input.text()
        total = len(self.body_editor._matches)
        index = self.body_editor.find_next(term, backward)
        if index:
            self.find_count.setText(f"{index} of {total}")

    # =============================================================== actions
    def copy_body(self) -> None:
        if self.response and self.response.ok:
            text = self.body_editor.toPlainText() if self.body_stack.currentWidget() is self.body_editor \
                else self.response.text()
            QGuiApplication.clipboard().setText(text)

    def suggested_filename(self) -> str:
        response = self.response
        name = os.path.basename(urlsplit(response.url).path.rstrip("/")) if response else ""
        name = re.sub(r"[^\w.\-]", "_", name) or "response"
        ext = EXTENSIONS.get(response.content_type if response else "", "")
        if ext and not name.endswith(ext):
            name += ext
        return name

    def download(self) -> None:
        if not (self.response and self.response.ok):
            return
        default = str(config.downloads_dir() / self.suggested_filename())
        path, _ = QFileDialog.getSaveFileName(self, "Save response", default)
        if path:
            with open(path, "wb") as fh:
                fh.write(self.response.body)

    # ================================================================= theme
    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.body_editor.set_palette(palette)
        self.preview.set_palette(palette)
        self.empty_icon.setPixmap(icons.pixmap("send", palette.text_disabled, 40))
        for widget in self.findChildren(QToolButton) + self.findChildren(QPushButton):
            name = widget.property("icon_name")
            if name:
                widget.setIcon(icons.icon(name, palette.text_muted, 16))
        self.progress.setStyleSheet(
            f"QProgressBar {{ border: none; background: transparent; }}"
            f"QProgressBar::chunk {{ background: {palette.primary}; }}")
        checked = (f"QPushButton:checked, QToolButton:checked {{ background: {palette.selected}; "
                   f"border-radius: 4px; }}")
        self.response_page.setStyleSheet(checked)
        for i, fmt in enumerate(FORMATS):
            self.format_combo.setItemIcon(i, icons.icon("code" if fmt in ("JSON", "XML", "HTML") else "format",
                                                        palette.text_muted, 14))
        if self.response is not None and self.response.ok:
            self._render_meta()
            self._render_body()
