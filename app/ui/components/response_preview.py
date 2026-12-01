"""*Preview* mode for responses.

* HTML  → rendered page (Qt WebEngine when available, JavaScript disabled,
  link navigation blocked; falls back to ``QTextBrowser``).
* Images (incl. SVG) → the image.
* PDF   → the document (Qt PDF).
* JSON  → collapsible tree of keys / values / types.
* Anything else → plain text.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt, QUrl
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QHeaderView, QLabel, QPlainTextEdit, QScrollArea, QStackedWidget, QTextBrowser, QTreeWidget,
    QTreeWidgetItem, QWidget,
)

from app.core import fonts
from app.core.theme import Palette
from app.services.http_service import HttpResponse

log = logging.getLogger(__name__)

HTML_INLINE_LIMIT = 1_500_000  # setHtml() is limited to ~2 MB; larger pages go through a temp file


def webengine_available() -> bool:
    if os.environ.get("APITESTER_NO_WEBENGINE"):
        return False
    try:
        import PySide6.QtWebEngineWidgets  # noqa: F401
        return True
    except Exception:  # noqa: BLE001 - optional component
        return False


def preview_kind(response: HttpResponse) -> str:
    ct = response.content_type
    if ct.startswith("image/"):
        return "image"
    if ct == "application/pdf" or response.body[:5] == b"%PDF-":
        return "pdf"
    lang = response.language()
    if lang == "html":
        return "html"
    if lang == "json":
        try:
            json.loads(response.text())
            return "json"
        except ValueError:
            return "text"
    return "text"


def _type_name(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return f"array [{len(value)}]"
    return f"object {{{len(value)}}}"


def _summary(value) -> str:
    if isinstance(value, (dict, list)):
        return ""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value.replace("\r", "\\r").replace("\n", "\\n")
    return json.dumps(value)


class JsonTree(QTreeWidget):
    """Lazily populated tree – children are created on first expand."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setColumnCount(3)
        self.setHeaderLabels(["Key", "Value", "Type"])
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(False)
        header = self.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(False)
        self.setColumnWidth(0, 260)
        self.itemExpanded.connect(self._populate)
        self._palette: Palette | None = None
        # Pending children per item. Kept on the Python side: storing dicts in item
        # data would convert them to QVariantMap, which re-orders keys alphabetically.
        self._lazy: dict[QTreeWidgetItem, object] = {}

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette

    def load(self, data) -> None:
        self._lazy.clear()
        self.clear()
        root = self._make_item("(root)", data)
        self.addTopLevelItem(root)
        root.setExpanded(True)

    def _make_item(self, key: str, value) -> QTreeWidgetItem:
        item = QTreeWidgetItem([key, _summary(value), _type_name(value)])
        item.setToolTip(1, _summary(value)[:2000])
        item.setFont(0, fonts.code_font())
        item.setFont(1, fonts.code_font())
        p = self._palette
        if p is not None:
            item.setForeground(0, QColor(p.syn_key))
            color = (p.syn_string if isinstance(value, str) else p.syn_number
                     if isinstance(value, (int, float)) and not isinstance(value, bool)
                     else p.syn_keyword)
            item.setForeground(1, QColor(color))
            item.setForeground(2, QColor(p.text_muted))
        if isinstance(value, (dict, list)) and value:
            self._lazy[item] = value
            item.addChild(QTreeWidgetItem(["…"]))  # placeholder so the arrow shows
        return item

    def _populate(self, item: QTreeWidgetItem) -> None:
        value = self._lazy.pop(item, None)
        if value is None:
            return
        item.takeChildren()
        entries = value.items() if isinstance(value, dict) else ((f"[{i}]", v) for i, v in enumerate(value))
        item.addChildren([self._make_item(str(k), v) for k, v in entries])


class _BlockedNavigationPage:  # created lazily so WebEngine is only imported when used
    @staticmethod
    def create(parent):
        from PySide6.QtWebEngineCore import QWebEnginePage

        class Page(QWebEnginePage):
            def acceptNavigationRequest(self, url, nav_type, is_main_frame):  # noqa: N802
                # Allow the initial load only; clicking links does not leave the preview.
                return nav_type != QWebEnginePage.NavigationType.NavigationTypeLinkClicked

        return Page(parent)


class ResponsePreview(QStackedWidget):
    def __init__(self, palette: Palette, parent: QWidget | None = None):
        super().__init__(parent)
        self._palette = palette
        self._html_view: QWidget | None = None
        self._pdf_view = None
        self._pdf_doc = None
        self._pdf_buffer = None
        self._temp_html: str | None = None

        self.image_label = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.image_scroll = QScrollArea()
        self.image_scroll.setWidgetResizable(True)
        self.image_scroll.setWidget(self.image_label)
        self.json_tree = JsonTree()
        self.json_tree.set_palette(palette)
        self.text_view = QPlainTextEdit()
        self.text_view.setReadOnly(True)
        self.text_view.setFont(fonts.code_font())
        self.message = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.message.setProperty("muted", True)
        for w in (self.image_scroll, self.json_tree, self.text_view, self.message):
            self.addWidget(w)

    # ------------------------------------------------------------------ API
    def show_response(self, response: HttpResponse) -> str:
        kind = preview_kind(response)
        try:
            getattr(self, f"_show_{kind}")(response)
        except Exception as exc:  # noqa: BLE001 - a broken body must not break the UI
            log.warning("Preview failed: %s", exc)
            self.message.setText(f"Preview is not available for this response ({exc}).")
            self.setCurrentWidget(self.message)
            return "message"
        return kind

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.json_tree.set_palette(palette)

    # --------------------------------------------------------------- kinds
    def _show_image(self, response: HttpResponse) -> None:
        pixmap = QPixmap()
        if not pixmap.loadFromData(response.body):
            raise ValueError("the image could not be decoded")
        self.image_label.setPixmap(pixmap)
        self.setCurrentWidget(self.image_scroll)

    def _show_json(self, response: HttpResponse) -> None:
        self.json_tree.load(json.loads(response.text()))
        self.setCurrentWidget(self.json_tree)

    def _show_text(self, response: HttpResponse) -> None:
        self.text_view.setPlainText(response.text()[:5_000_000])
        self.setCurrentWidget(self.text_view)

    def _show_html(self, response: HttpResponse) -> None:
        view = self._ensure_html_view()
        html = response.text()
        if hasattr(view, "setHtml") and not isinstance(view, QTextBrowser):
            if len(response.body) <= HTML_INLINE_LIMIT:
                view.setHtml(html, QUrl(response.url))
            else:
                self._cleanup_temp()
                fd, path = tempfile.mkstemp(suffix=".html", prefix="apitester-preview-")
                with os.fdopen(fd, "wb") as fh:
                    fh.write(response.body)
                self._temp_html = path
                view.load(QUrl.fromLocalFile(path))
        else:
            view.setHtml(html)
        self.setCurrentWidget(view)

    def _show_pdf(self, response: HttpResponse) -> None:
        from PySide6.QtPdf import QPdfDocument
        from PySide6.QtPdfWidgets import QPdfView

        if self._pdf_view is None:
            self._pdf_doc = QPdfDocument(self)
            self._pdf_view = QPdfView(self)
            self._pdf_view.setPageMode(QPdfView.PageMode.MultiPage)
            self._pdf_view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
            self._pdf_view.setDocument(self._pdf_doc)
            self.addWidget(self._pdf_view)
        self._pdf_buffer = QBuffer(self)
        self._pdf_buffer.setData(QByteArray(response.body))
        self._pdf_buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        self._pdf_doc.load(self._pdf_buffer)
        self.setCurrentWidget(self._pdf_view)

    # ------------------------------------------------------------- helpers
    def _ensure_html_view(self) -> QWidget:
        if self._html_view is not None:
            return self._html_view
        if webengine_available():
            try:
                from PySide6.QtWebEngineCore import QWebEngineSettings
                from PySide6.QtWebEngineWidgets import QWebEngineView

                view = QWebEngineView(self)
                view.setPage(_BlockedNavigationPage.create(view))
                settings = view.settings()
                settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, False)
                settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, False)
                settings.setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, False)
                self._html_view = view
            except Exception as exc:  # noqa: BLE001
                log.warning("WebEngine unavailable, using basic HTML preview: %s", exc)
        if self._html_view is None:
            browser = QTextBrowser(self)
            browser.setOpenLinks(False)
            self._html_view = browser
        self.addWidget(self._html_view)
        return self._html_view

    def _cleanup_temp(self) -> None:
        if self._temp_html and os.path.exists(self._temp_html):
            try:
                os.remove(self._temp_html)
            except OSError:
                pass
        self._temp_html = None

    def deleteLater(self) -> None:  # noqa: N802
        self._cleanup_temp()
        super().deleteLater()
