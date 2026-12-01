"""Spreadsheet-style key/value editor used for params, headers and form bodies.

The table always keeps one empty trailing row; typing into it appends a new
row. Each row has an enable checkbox and a delete button. A *Bulk Edit* mode
switches to a plain ``key:value`` text representation (``//`` disables a row).
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QPlainTextEdit,
    QStackedWidget, QStyledItemDelegate, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout,
    QWidget,
)

from app.core import icons
from app.models.request import KeyValue
from app.ui.widgets import button

COL_ENABLED, COL_KEY = 0, 1


class _PlaceholderDelegate(QStyledItemDelegate):
    """Paints grey placeholder text in empty cells of the trailing row."""

    def __init__(self, table: "KeyValueTable"):
        super().__init__(table)
        self.table = table

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        placeholder = self.table.placeholder_for(index.row(), index.column())
        if placeholder and not index.data():
            painter.save()
            painter.setPen(option.palette.color(QPalette.ColorRole.PlaceholderText))
            rect = option.rect.adjusted(8, 0, -4, 0)
            painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, placeholder)
            painter.restore()

    def createEditor(self, parent, option, index):
        editor = super().createEditor(parent, option, index)
        if hasattr(editor, "setFrame"):
            editor.setFrame(False)
        return editor


class KeyValueTable(QTableWidget):
    changed = Signal()

    def __init__(self, with_type: bool = False, key_placeholder: str = "Key",
                 value_placeholder: str = "Value", parent: QWidget | None = None):
        super().__init__(parent)
        self.with_type = with_type
        self._muted = "#888888"
        self._loading = False
        self.columns = ["", "Key"] + (["Type"] if with_type else []) + ["Value", "Description", ""]
        self.col_type = 2 if with_type else -1
        self.col_value = 3 if with_type else 2
        self.col_desc = self.col_value + 1
        self.col_delete = self.col_desc + 1
        self._placeholders = {COL_KEY: key_placeholder, self.col_value: value_placeholder,
                              self.col_desc: "Description"}

        self.setColumnCount(len(self.columns))
        self.setHorizontalHeaderLabels(self.columns)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(32)
        self.setShowGrid(True)
        self.setWordWrap(False)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.setEditTriggers(
            QAbstractItemView.EditTrigger.CurrentChanged | QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.SelectedClicked | QAbstractItemView.EditTrigger.AnyKeyPressed
            | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.setItemDelegate(_PlaceholderDelegate(self))
        header = self.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(COL_ENABLED, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(self.col_delete, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(self.col_desc, QHeaderView.ResizeMode.Stretch)
        if with_type:
            header.setSectionResizeMode(self.col_type, QHeaderView.ResizeMode.Fixed)
            self.setColumnWidth(self.col_type, 80)
        self.setColumnWidth(COL_ENABLED, 34)
        self.setColumnWidth(self.col_delete, 34)
        self.setColumnWidth(COL_KEY, 220)
        self.setColumnWidth(self.col_value, 260)
        self.itemChanged.connect(self._on_item_changed)
        self.cellDoubleClicked.connect(self._on_double_click)
        self.set_items([])

    # ------------------------------------------------------------------ API
    def set_items(self, items: list[KeyValue]) -> None:
        self._loading = True
        self.setRowCount(0)
        for item in items:
            self._append_row(item)
        self._append_row(None)
        self._loading = False

    def items(self) -> list[KeyValue]:
        out: list[KeyValue] = []
        for row in range(self.rowCount()):
            kv = self._row_value(row)
            if not kv.is_blank() or (self.with_type and kv.type == "file" and kv.key):
                out.append(kv)
        return out

    def placeholder_for(self, row: int, col: int) -> str:
        return self._placeholders.get(col, "") if row == self.rowCount() - 1 else ""

    def set_icon_color(self, color: str) -> None:
        self._muted = color
        for row in range(self.rowCount()):
            btn = self.cellWidget(row, self.col_delete)
            if isinstance(btn, QToolButton):
                btn.setIcon(icons.icon("delete", color, 14))

    # -------------------------------------------------------------- internals
    def _append_row(self, kv: KeyValue | None) -> None:
        was_loading = self._loading
        self._loading = True
        row = self.rowCount()
        self.insertRow(row)
        check = QTableWidgetItem()
        check.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
        check.setCheckState(Qt.CheckState.Checked if (kv is None or kv.enabled) else Qt.CheckState.Unchecked)
        self.setItem(row, COL_ENABLED, check)
        self.setItem(row, COL_KEY, QTableWidgetItem(kv.key if kv else ""))
        self.setItem(row, self.col_value, QTableWidgetItem(kv.value if kv else ""))
        self.setItem(row, self.col_desc, QTableWidgetItem(kv.description if kv else ""))
        if self.with_type:
            combo = QComboBox()
            combo.addItems(["Text", "File"])
            combo.setCurrentIndex(1 if kv and kv.type == "file" else 0)
            combo.currentIndexChanged.connect(lambda _=0, c=combo: self._on_type_changed(c))
            self.setCellWidget(row, self.col_type, combo)
            self._style_value_cell(row, kv.type if kv else "text")
        if kv is not None:
            self._add_delete_button(row)
        self._loading = was_loading

    def _add_delete_button(self, row: int) -> None:
        btn = QToolButton()
        btn.setAutoRaise(True)
        btn.setIcon(icons.icon("delete", self._muted, 14))
        btn.setIconSize(QSize(14, 14))
        btn.setToolTip("Remove row")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(lambda _=False, b=btn: self._remove_row_of(b))
        self.setCellWidget(row, self.col_delete, btn)

    def _remove_row_of(self, widget: QWidget) -> None:
        for row in range(self.rowCount() - 1):
            if self.cellWidget(row, self.col_delete) is widget:
                self.removeRow(row)
                self.changed.emit()
                return

    def _row_value(self, row: int) -> KeyValue:
        def text(col: int) -> str:
            item = self.item(row, col)
            return item.text() if item else ""

        check = self.item(row, COL_ENABLED)
        kv_type = "text"
        if self.with_type:
            combo = self.cellWidget(row, self.col_type)
            kv_type = "file" if isinstance(combo, QComboBox) and combo.currentIndex() == 1 else "text"
        return KeyValue(key=text(COL_KEY), value=text(self.col_value),
                        enabled=bool(check and check.checkState() == Qt.CheckState.Checked),
                        description=text(self.col_desc), type=kv_type)

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._loading:
            return
        row = item.row()
        if row == self.rowCount() - 1 and item.column() != COL_ENABLED and item.text():
            self._add_delete_button(row)
            self._append_row(None)
        self.changed.emit()

    def _on_type_changed(self, combo: QComboBox) -> None:
        for row in range(self.rowCount()):
            if self.cellWidget(row, self.col_type) is combo:
                kv_type = "file" if combo.currentIndex() == 1 else "text"
                self._style_value_cell(row, kv_type)
                if kv_type == "file":
                    self._choose_file(row)
                if not self._loading:
                    self.changed.emit()
                return

    def _style_value_cell(self, row: int, kv_type: str) -> None:
        item = self.item(row, self.col_value)
        if item is None:
            return
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if kv_type != "file":
            flags |= Qt.ItemFlag.ItemIsEditable
            item.setToolTip("")
        else:
            item.setToolTip("Double-click to choose a file")
        item.setFlags(flags)

    def _on_double_click(self, row: int, col: int) -> None:
        if self.with_type and col == self.col_value and self._row_value(row).type == "file":
            self._choose_file(row)

    def _choose_file(self, row: int) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose file to upload")
        if path:
            self.item(row, self.col_value).setText(path)  # triggers itemChanged


class KeyValueEditor(QWidget):
    """Table plus a bulk-edit text mode."""

    changed = Signal()

    def __init__(self, title: str = "", with_type: bool = False, key_placeholder: str = "Key",
                 value_placeholder: str = "Value", parent: QWidget | None = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        bar = QHBoxLayout()
        self.title = QLabel(title, objectName="SectionTitle")
        bar.addWidget(self.title)
        bar.addStretch(1)
        self.bulk_button = button("Bulk Edit", "flat", self._toggle_bulk)
        bar.addWidget(self.bulk_button)
        layout.addLayout(bar)

        self.stack = QStackedWidget()
        self.table = KeyValueTable(with_type, key_placeholder, value_placeholder)
        self.bulk = QPlainTextEdit()
        self.bulk.setPlaceholderText("Rows are separated by new lines\nKeys and values are separated by :\n"
                                     "Prepend // to any row you want to add but keep disabled")
        self.stack.addWidget(self.table)
        self.stack.addWidget(self.bulk)
        layout.addWidget(self.stack, 1)
        self.table.changed.connect(self.changed)
        self.bulk.textChanged.connect(self._on_bulk_changed)
        self.with_type = with_type
        if with_type:
            self.bulk_button.hide()  # file rows cannot be expressed in bulk text

    def set_items(self, items: list[KeyValue]) -> None:
        self.table.set_items(items)
        if self.stack.currentIndex() == 1:
            self._fill_bulk()

    def items(self) -> list[KeyValue]:
        if self.stack.currentIndex() == 1:
            return parse_bulk(self.bulk.toPlainText())
        return self.table.items()

    def set_icon_color(self, color: str) -> None:
        self.table.set_icon_color(color)

    def _toggle_bulk(self) -> None:
        if self.stack.currentIndex() == 0:
            self._fill_bulk()
            self.stack.setCurrentIndex(1)
            self.bulk_button.setText("Key-Value Edit")
        else:
            self.table.set_items(parse_bulk(self.bulk.toPlainText()))
            self.stack.setCurrentIndex(0)
            self.bulk_button.setText("Bulk Edit")

    def _fill_bulk(self) -> None:
        self.bulk.blockSignals(True)
        self.bulk.setPlainText(format_bulk(self.table.items()))
        self.bulk.blockSignals(False)

    def _on_bulk_changed(self) -> None:
        if self.stack.currentIndex() == 1:
            self.changed.emit()


def format_bulk(items: list[KeyValue]) -> str:
    return "\n".join(f"{'' if kv.enabled else '//'}{kv.key}:{kv.value}" for kv in items)


def parse_bulk(text: str) -> list[KeyValue]:
    out: list[KeyValue] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        enabled = True
        if line.lstrip().startswith("//"):
            enabled = False
            line = line.lstrip()[2:]
        key, sep, value = line.partition(":")
        out.append(KeyValue(key=key.strip(), value=value.strip() if sep else "", enabled=enabled))
    return out
