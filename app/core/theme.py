"""Dark/light themes: colour tokens, Qt palette and application stylesheet."""
from __future__ import annotations

from dataclasses import dataclass, fields

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication


@dataclass(frozen=True)
class Palette:
    name: str
    bg: str            # window background
    surface: str       # panels (sidebar, tab bars)
    surface_alt: str   # inputs, tables
    hover: str
    selected: str
    border: str
    border_strong: str
    text: str
    text_muted: str
    text_disabled: str
    accent: str
    accent_hover: str
    accent_text: str
    danger: str
    success: str
    warning: str
    info: str
    var_color: str     # {{variable}} highlight
    primary: str       # main call-to-action (Send, Save in dialogs)
    primary_hover: str
    success_bg: str    # status pills
    warning_bg: str
    danger_bg: str
    info_bg: str
    # code editor (JSON / XML / HTML) colours
    code_bg: str
    line_number: str
    syn_key: str
    syn_string: str
    syn_number: str
    syn_keyword: str
    syn_punct: str
    syn_tag: str
    syn_attr: str
    syn_attr_value: str
    syn_comment: str
    # HTTP method colours
    m_get: str
    m_post: str
    m_put: str
    m_patch: str
    m_delete: str
    m_head: str
    m_options: str


DARK = Palette(
    name="dark",
    bg="#212121", surface="#1c1c1c", surface_alt="#262626", hover="#2b2b2b", selected="#333333",
    border="#303030", border_strong="#444444",
    text="#ffffff", text_muted="#a6a6a6", text_disabled="#6b6b6b",
    accent="#ff6c37", accent_hover="#ff8456", accent_text="#ffffff",
    danger="#f2665a", success="#6bdd9a", warning="#ffc74e", info="#74aef6", var_color="#ff8456",
    primary="#097bed", primary_hover="#2b8ef0",
    success_bg="#183224", warning_bg="#3b2f12", danger_bg="#3d1d1a", info_bg="#16283f",
    code_bg="#212121", line_number="#858585",
    syn_key="#9cdcfe", syn_string="#ce9178", syn_number="#b5cea8", syn_keyword="#569cd6", syn_punct="#d4d4d4",
    syn_tag="#569cd6", syn_attr="#9cdcfe", syn_attr_value="#ce9178", syn_comment="#6a9955",
    m_get="#6bdd9a", m_post="#ffe47e", m_put="#74aef6", m_patch="#c0a8e1",
    m_delete="#f79a8e", m_head="#6bdd9a", m_options="#f15eb0",
)

LIGHT = Palette(
    name="light",
    bg="#ffffff", surface="#ffffff", surface_alt="#ffffff", hover="#f2f2f2", selected="#ededed",
    border="#ededed", border_strong="#d9d9d9",
    text="#212121", text_muted="#6b6b6b", text_disabled="#a6a6a6",
    accent="#ff6c37", accent_hover="#e85a26", accent_text="#ffffff",
    danger="#b70700", success="#007f31", warning="#ad7a03", info="#0265d2", var_color="#d4501d",
    primary="#097bed", primary_hover="#0265d2",
    success_bg="#e5ffef", warning_bg="#fff8e5", danger_bg="#ffebe7", info_bg="#e7f0ff",
    code_bg="#ffffff", line_number="#237893",
    syn_key="#a31515", syn_string="#0451a5", syn_number="#098658", syn_keyword="#0451a5", syn_punct="#212121",
    syn_tag="#800000", syn_attr="#e50000", syn_attr_value="#0000ff", syn_comment="#008000",
    m_get="#007f31", m_post="#ad7a03", m_put="#0053b8", m_patch="#623497",
    m_delete="#8e1a10", m_head="#007f31", m_options="#a61468",
)

THEMES = {"dark": DARK, "light": LIGHT}


class ThemeManager(QObject):
    """Holds the active palette and re-styles the application on change."""

    changed = Signal(object)  # Palette

    def __init__(self, name: str = "dark"):
        super().__init__()
        self._palette = THEMES.get(name, DARK)

    @property
    def palette(self) -> Palette:
        return self._palette

    @property
    def name(self) -> str:
        return self._palette.name

    def method_color(self, method: str) -> str:
        return getattr(self._palette, f"m_{method.lower()}", self._palette.text_muted)

    def set_theme(self, name: str) -> None:
        self._palette = THEMES.get(name, DARK)
        self.apply()
        self.changed.emit(self._palette)

    def toggle(self) -> str:
        self.set_theme("light" if self.name == "dark" else "dark")
        return self.name

    def apply(self, app: QApplication | None = None) -> None:
        app = app or QApplication.instance()
        if app is None:
            return
        p = self._palette
        qp = QPalette()
        roles = {
            QPalette.ColorRole.Window: p.bg, QPalette.ColorRole.WindowText: p.text,
            QPalette.ColorRole.Base: p.surface_alt, QPalette.ColorRole.AlternateBase: p.surface,
            QPalette.ColorRole.Text: p.text, QPalette.ColorRole.Button: p.surface,
            QPalette.ColorRole.ButtonText: p.text, QPalette.ColorRole.Highlight: p.selected,
            QPalette.ColorRole.HighlightedText: p.text, QPalette.ColorRole.ToolTipBase: p.surface_alt,
            QPalette.ColorRole.ToolTipText: p.text, QPalette.ColorRole.PlaceholderText: p.text_disabled,
            QPalette.ColorRole.Link: p.info, QPalette.ColorRole.Mid: p.border,
        }
        for role, color in roles.items():
            qp.setColor(role, QColor(color))
        for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
            qp.setColor(QPalette.ColorGroup.Disabled, role, QColor(p.text_disabled))
        app.setPalette(qp)
        app.setStyleSheet(build_stylesheet(p))


def build_stylesheet(p: Palette) -> str:
    tokens = {f.name: getattr(p, f.name) for f in fields(p)}
    return _QSS.format(**tokens)


# Widgets opt into variants with ``setProperty("variant", "...")`` / objectName.
_QSS = """
* {{ outline: none; }}
QWidget {{ color: {text}; }}
QMainWindow, QDialog {{ background: {bg}; }}
QToolTip {{ background: {surface_alt}; color: {text}; border: 1px solid {border_strong}; padding: 4px 6px; }}

/* ---------- panels ---------- */
#Sidebar, #TopBar, #RightPanel {{ background: {surface}; }}
#TopBar {{ border-bottom: 1px solid {border}; }}
#Sidebar {{ border-right: 1px solid {border}; }}
#SidebarHeader {{ background: {surface}; border-bottom: 1px solid {border}; }}
#AppTitle {{ font-size: 14px; font-weight: 600; }}
#SectionTitle {{ font-weight: 600; font-size: 12px; color: {text_muted}; }}
QLabel[muted="true"] {{ color: {text_muted}; }}
QLabel#Breadcrumb {{ color: {text_muted}; }}
QLabel#EmptyTitle {{ font-size: 16px; font-weight: 600; }}
QLabel#EmptyText {{ color: {text_muted}; }}
QFrame#Divider {{ background: {border}; max-height: 1px; min-height: 1px; border: none; }}

QSplitter::handle {{ background: {border}; }}
QSplitter::handle:horizontal {{ width: 1px; }}
QSplitter::handle:vertical {{ height: 1px; }}
QSplitter::handle:hover {{ background: {accent}; }}

/* ---------- inputs ---------- */
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox {{
    background: {surface_alt}; border: 1px solid {border}; border-radius: 4px;
    padding: 5px 8px; selection-background-color: {accent}; selection-color: {accent_text};
}}
QPlainTextEdit, QTextEdit {{ padding: 4px; }}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 1px solid {border_strong};
}}
QLineEdit:disabled {{ color: {text_disabled}; }}
QLineEdit#UrlInput {{ padding: 7px 10px; border-radius: 0px;
    border-top-right-radius: 4px; border-bottom-right-radius: 4px; }}
QLineEdit#SearchInput {{ padding: 5px 8px; }}

QComboBox {{
    background: {surface_alt}; border: 1px solid {border}; border-radius: 4px; padding: 5px 8px;
    min-height: 18px;
}}
QComboBox:hover {{ border-color: {border_strong}; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox QAbstractItemView {{
    background: {surface_alt}; border: 1px solid {border_strong}; selection-background-color: {hover};
    selection-color: {text}; padding: 4px; outline: none;
}}
QComboBox#MethodCombo {{ font-weight: 700; border-radius: 0px; border-top-left-radius: 4px;
    border-bottom-left-radius: 4px; border-right: none; padding: 7px 10px; min-width: 92px; }}

QCheckBox, QRadioButton {{ spacing: 6px; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 14px; height: 14px; }}
QCheckBox::indicator {{ border: 1px solid {border_strong}; border-radius: 3px; background: {surface_alt}; }}
QCheckBox::indicator:checked {{ background: {accent}; border-color: {accent};
    image: url(ss:check-white.svg); }}
QRadioButton::indicator {{ width: 16px; height: 16px; border: 1px solid {border_strong}; border-radius: 8px;
    background: {surface_alt}; }}
QRadioButton::indicator:checked {{ image: url(ss:{name}-radio-on.svg); border: none; background: transparent; }}

/* ---------- buttons ---------- */
QPushButton {{
    background: {surface_alt}; border: 1px solid {border_strong}; border-radius: 4px;
    padding: 6px 14px; min-height: 18px;
}}
QPushButton:hover {{ background: {hover}; }}
QPushButton:pressed {{ background: {selected}; }}
QPushButton:disabled {{ color: {text_disabled}; border-color: {border}; }}
QPushButton[variant="primary"] {{ background: {primary}; color: #ffffff; border: 1px solid {primary};
    font-weight: 600; }}
QPushButton[variant="primary"]:hover {{ background: {primary_hover}; border-color: {primary_hover}; }}
QPushButton[variant="primary"]:disabled {{ background: {selected}; border-color: {selected};
    color: {text_disabled}; }}
QPushButton[variant="danger"] {{ background: {danger}; color: #ffffff; border: 1px solid {danger}; }}
QPushButton[variant="flat"] {{ background: transparent; border: 1px solid transparent; padding: 4px 8px; }}
QPushButton[variant="flat"]:hover {{ background: {hover}; }}
QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 4px; }}
QToolButton:hover {{ background: {hover}; }}
QToolButton:pressed, QToolButton:checked {{ background: {selected}; }}
QToolButton::menu-indicator {{ image: none; width: 0px; }}
QToolButton#AccountButton {{ font-size: 13px; font-weight: 500; padding: 4px 8px; }}

/* ---------- trees / tables ---------- */
QTreeView, QTreeWidget, QListView, QListWidget {{
    background: {surface}; border: none; padding: 2px 0px;
    selection-background-color: {selected}; selection-color: {text}; show-decoration-selected: 1;
}}
QTreeView::item, QListView::item {{ padding: 4px 2px; border: none; }}
QTreeView::item:hover, QListView::item:hover {{ background: {hover}; }}
QTreeView::item:selected, QListView::item:selected {{ background: {selected}; color: {text}; }}
QTreeView::branch {{ background: transparent; }}
QTreeView::branch:has-children:!has-siblings:closed, QTreeView::branch:closed:has-children:has-siblings {{
    image: url(ss:{name}-chevron-right.svg); }}
QTreeView::branch:open:has-children:!has-siblings, QTreeView::branch:open:has-children:has-siblings {{
    image: url(ss:{name}-chevron-down.svg); }}

QTableView, QTableWidget {{
    background: {surface_alt}; border: 1px solid {border}; border-radius: 4px;
    gridline-color: {border}; selection-background-color: {hover}; selection-color: {text};
}}
QTableView::item {{ padding: 2px 6px; }}
QHeaderView::section {{
    background: {surface}; color: {text_muted}; border: none; border-right: 1px solid {border};
    border-bottom: 1px solid {border}; padding: 6px 8px; font-weight: 600; font-size: 12px;
}}
QTableCornerButton::section {{ background: {surface}; border: none; }}
QTableView::indicator {{ width: 14px; height: 14px; border: 1px solid {border_strong}; border-radius: 3px;
    background: {surface_alt}; }}
QTableView::indicator:checked {{ background: {accent}; border-color: {accent}; image: url(ss:check-white.svg); }}
QTableView QLineEdit {{ border: none; border-radius: 0px; padding: 0px 6px; background: {surface_alt}; }}
QTableView QComboBox {{ border: none; border-radius: 0px; background: transparent; }}

/* ---------- tabs ---------- */
QTabWidget::pane {{ border: none; }}
QTabBar {{ qproperty-drawBase: 0; }}
QTabBar::tab {{
    background: transparent; color: {text_muted}; padding: 8px 14px; border: none;
    border-bottom: 2px solid transparent;
}}
QTabBar::tab:hover {{ color: {text}; }}
QTabBar::tab:selected {{ color: {text}; border-bottom: 2px solid {accent}; }}
QTabBar::close-button {{ image: url(ss:{name}-close.svg); subcontrol-position: right; margin: 2px; }}
QTabBar::close-button:hover {{ background: {selected}; border-radius: 3px; }}

QTabWidget#RequestTabs > QTabBar {{ background: {surface}; }}
QTabWidget#RequestTabs > QTabBar::tab {{
    background: {surface}; border-right: 1px solid {border}; border-bottom: 1px solid {border};
    border-top: 2px solid transparent; padding: 8px 10px 8px 12px; min-width: 120px; max-width: 220px;
}}
QTabWidget#RequestTabs > QTabBar::tab:selected {{ background: {bg}; border-top: 2px solid {accent};
    border-bottom: 1px solid {bg}; }}
QTabWidget#RequestTabs > QTabBar::tab:hover:!selected {{ background: {hover}; }}

/* ---------- menus ---------- */
QMenuBar {{ background: {surface}; }}
QMenuBar::item:selected {{ background: {hover}; }}
QMenu {{ background: {surface_alt}; border: 1px solid {border_strong}; padding: 4px; border-radius: 6px; }}
QMenu::item {{ padding: 6px 24px 6px 10px; border-radius: 4px; }}
QMenu::item:selected {{ background: {hover}; }}
QMenu::item:disabled {{ color: {text_disabled}; }}
QMenu::separator {{ height: 1px; background: {border}; margin: 4px 6px; }}
QMenu::icon {{ padding-left: 6px; }}

/* ---------- scrollbars ---------- */
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle {{ background: {border_strong}; border-radius: 4px; min-height: 24px; min-width: 24px; }}
QScrollBar::handle:vertical {{ margin: 2px 2px; }}
QScrollBar::handle:horizontal {{ margin: 2px 2px; }}
QScrollBar::handle:hover {{ background: {text_disabled}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QStatusBar {{ background: {surface}; border-top: 1px solid {border}; color: {text_muted}; }}
QStatusBar::item {{ border: none; }}
QMessageBox QLabel {{ min-width: 280px; }}
"""
