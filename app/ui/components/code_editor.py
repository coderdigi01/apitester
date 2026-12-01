"""Code editor with line numbers, syntax highlighting (JSON, XML/HTML) and
find support, built on ``QPlainTextEdit`` + ``QSyntaxHighlighter``.

(QScintilla has no maintained PySide6 binding.)
"""
from __future__ import annotations

import json
import re

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import (
    QColor, QFont, QKeyEvent, QPainter, QSyntaxHighlighter, QTextCharFormat, QTextCursor, QTextDocument,
    QTextFormat,
)
from PySide6.QtWidgets import QPlainTextEdit, QTextEdit, QWidget

from app.core import fonts
from app.core.theme import Palette

_STRING = r'"(?:[^"\\\n]|\\.)*"'
_KEY_RE = re.compile(_STRING + r"(?=\s*:)")
_STRING_RE = re.compile(_STRING)
_NUMBER_RE = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b")
_KEYWORD_RE = re.compile(r"\b(?:true|false|null)\b")
_PUNCT_RE = re.compile(r"[{}\[\],:]")
_VARIABLE_RE = re.compile(r"\{\{[^{}\s]+\}\}")

_TAG_RE = re.compile(r"</?[\w:.-]+|/?>|<\?[\w:-]+|\?>|<!DOCTYPE|<!doctype")
_ATTR_RE = re.compile(r"(?<=\s)[\w:.-]+(?=\s*=)")
_ATTR_VALUE_RE = re.compile(r"=\s*(\"[^\"]*\"|'[^']*')")
_COMMENT_START, _COMMENT_END = "<!--", "-->"
MAX_MATCHES = 5000


def monospace_font(size: int | None = None) -> QFont:
    return fonts.code_font(size)


class CodeHighlighter(QSyntaxHighlighter):
    """Highlights JSON or markup (XML/HTML); ``{{variables}}`` in every mode."""

    def __init__(self, document: QTextDocument, palette: Palette, language: str = "json"):
        super().__init__(document)
        self.language = language
        self.set_palette(palette)

    def set_palette(self, p: Palette) -> None:
        def fmt(color: str, bold: bool = False, italic: bool = False) -> QTextCharFormat:
            f = QTextCharFormat()
            f.setForeground(QColor(color))
            if bold:
                f.setFontWeight(QFont.Weight.DemiBold)
            f.setFontItalic(italic)
            return f

        self.formats = {
            "key": fmt(p.syn_key), "string": fmt(p.syn_string), "number": fmt(p.syn_number),
            "keyword": fmt(p.syn_keyword), "punct": fmt(p.syn_punct), "variable": fmt(p.var_color, True),
            "tag": fmt(p.syn_tag), "attr": fmt(p.syn_attr), "attr_value": fmt(p.syn_attr_value),
            "comment": fmt(p.syn_comment, italic=True),
        }
        self.rehighlight()

    def set_language(self, language: str) -> None:
        if language != self.language:
            self.language = language
            self.rehighlight()

    def highlightBlock(self, text: str) -> None:  # noqa: N802 (Qt API)
        self.setCurrentBlockState(0)
        if self.language == "json":
            for regex, name in ((_PUNCT_RE, "punct"), (_NUMBER_RE, "number"), (_KEYWORD_RE, "keyword"),
                                (_STRING_RE, "string"), (_KEY_RE, "key")):
                for m in regex.finditer(text):
                    self.setFormat(m.start(), m.end() - m.start(), self.formats[name])
        elif self.language in ("xml", "html"):
            for m in _TAG_RE.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), self.formats["tag"])
            for m in _ATTR_RE.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), self.formats["attr"])
            for m in _ATTR_VALUE_RE.finditer(text):
                self.setFormat(m.start(1), m.end(1) - m.start(1), self.formats["attr_value"])
            self._highlight_comments(text)
        for m in _VARIABLE_RE.finditer(text):
            self.setFormat(m.start(), m.end() - m.start(), self.formats["variable"])

    def _highlight_comments(self, text: str) -> None:
        """Multi-line ``<!-- -->`` comments (block state 1 = inside a comment)."""
        start = 0 if self.previousBlockState() == 1 else text.find(_COMMENT_START)
        while start >= 0:
            end = text.find(_COMMENT_END, start)
            if end < 0:
                self.setCurrentBlockState(1)
                length = len(text) - start
            else:
                length = end - start + len(_COMMENT_END)
            self.setFormat(start, length, self.formats["comment"])
            start = text.find(_COMMENT_START, start + length)


# Backwards-compatible name used elsewhere.
JsonHighlighter = CodeHighlighter


class _LineNumberArea(QWidget):
    def __init__(self, editor: "CodeEditor"):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.editor.line_number_width(), 0)

    def paintEvent(self, event) -> None:  # noqa: N802
        self.editor.paint_line_numbers(event)


class CodeEditor(QPlainTextEdit):
    def __init__(self, palette: Palette, language: str = "json", read_only: bool = False,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self._palette = palette
        self._matches: list[QTextCursor] = []
        self.setObjectName("CodeEditor")
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setReadOnly(read_only)
        self.highlighter = CodeHighlighter(self.document(), palette, language)
        self._gutter = _LineNumberArea(self)
        self.blockCountChanged.connect(self._update_gutter_width)
        self.updateRequest.connect(self._update_gutter)
        self.apply_font()
        self._apply_colors()

    # ----------------------------------------------------------------- theme
    def apply_font(self) -> None:
        font = fonts.code_font()
        self.setFont(font)
        self.document().setDefaultFont(font)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 2)
        self._update_gutter_width()

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.highlighter.set_palette(palette)
        self.apply_font()
        self._apply_colors()
        self._gutter.update()

    def _apply_colors(self) -> None:
        p = self._palette
        self.setStyleSheet(f"QPlainTextEdit#CodeEditor {{ background: {p.code_bg}; color: {p.syn_punct}; }}")

    def set_language(self, language: str) -> None:
        self.highlighter.set_language(language)

    # ----------------------------------------------------------------- gutter
    def line_number_width(self) -> int:
        digits = max(2, len(str(self.blockCount())))
        return 22 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_gutter_width(self, *_args) -> None:
        self.setViewportMargins(self.line_number_width(), 0, 0, 0)

    def _update_gutter(self, rect: QRect, dy: int) -> None:
        if dy:
            self._gutter.scroll(0, dy)
        else:
            self._gutter.update(0, rect.y(), self._gutter.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_gutter_width()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        cr = self.contentsRect()
        self._gutter.setGeometry(QRect(cr.left(), cr.top(), self.line_number_width(), cr.height()))

    def paint_line_numbers(self, event) -> None:
        painter = QPainter(self._gutter)
        painter.fillRect(event.rect(), QColor(self._palette.code_bg))
        painter.setPen(QColor(self._palette.line_number))
        painter.setFont(self.font())
        block = self.firstVisibleBlock()
        number = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())
        width = self._gutter.width() - 14
        height = self.fontMetrics().height()
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                painter.drawText(0, top, width, height, Qt.AlignmentFlag.AlignRight, str(number + 1))
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            number += 1
        painter.end()

    # ----------------------------------------------------------------- editing
    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if self.isReadOnly():
            return super().keyPressEvent(event)
        key = event.key()
        if key == Qt.Key.Key_Tab and not event.modifiers():
            self.insertPlainText("  ")
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers():
            line = self.textCursor().block().text()[: self.textCursor().positionInBlock()]
            indent = re.match(r"\s*", line).group(0)
            if line.rstrip().endswith(("{", "[")):
                indent += "  "
            super().keyPressEvent(event)
            self.insertPlainText(indent)
            return
        super().keyPressEvent(event)

    def format_json(self) -> bool:
        """Pretty-print the content if it is valid JSON. Returns success."""
        try:
            data = json.loads(self.toPlainText())
        except ValueError:
            return False
        cursor = self.textCursor()
        cursor.select(cursor.SelectionType.Document)
        cursor.insertText(json.dumps(data, indent=2, ensure_ascii=False))
        return True

    # ------------------------------------------------------------------- find
    def highlight_matches(self, term: str) -> int:
        """Highlight every occurrence of ``term`` (case-insensitive). Returns count."""
        self._matches = []
        selections = []
        if term:
            fmt = QTextCharFormat()
            fmt.setBackground(QColor(self._palette.warning_bg))
            fmt.setProperty(QTextFormat.Property.FullWidthSelection, False)
            cursor = QTextCursor(self.document())
            while len(self._matches) < MAX_MATCHES:
                cursor = self.document().find(term, cursor)
                if cursor.isNull():
                    break
                self._matches.append(QTextCursor(cursor))
                sel = QTextEdit.ExtraSelection()
                sel.cursor = QTextCursor(cursor)
                sel.format = fmt
                selections.append(sel)
        self.setExtraSelections(selections)
        return len(self._matches)

    def find_next(self, term: str, backward: bool = False) -> int:
        """Move the selection to the next match; returns its 1-based index or 0."""
        if not term:
            return 0
        flags = QTextDocument.FindFlag.FindBackward if backward else QTextDocument.FindFlag(0)
        if not self.find(term, flags):
            cursor = self.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.End if backward else QTextCursor.MoveOperation.Start)
            self.setTextCursor(cursor)
            if not self.find(term, flags):
                return 0
        position = self.textCursor().selectionStart()
        for index, match in enumerate(self._matches, start=1):
            if match.selectionStart() == position:
                return index
        return 0
