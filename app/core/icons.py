"""Icons rendered from the bundled Material Design Icons font.

Glyphs are painted into pixmaps in the requested colour, so icons follow the
active theme. The few SVGs the stylesheet needs (checkbox tick, tree chevrons,
tab close) are written into the user cache directory, one file per theme, and
referenced from QSS through the ``ss:`` search-path prefix.
"""
from __future__ import annotations

import logging
from functools import lru_cache

from PySide6.QtCore import QDir, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

from app import config

log = logging.getLogger(__name__)

GLYPHS = {
    "plus": "\U000f0415",
    "folder": "\U000f024b",
    "folder-open": "\U000f0770",
    "folder-outline": "\U000f0256",
    "folder-plus": "\U000f0257",
    "file": "\U000f09ee",
    "chevron-right": "\U000f0142",
    "chevron-down": "\U000f0140",
    "close": "\U000f0156",
    "search": "\U000f0349",
    "cog": "\U000f0493",
    "moon": "\U000f0594",
    "sun": "\U000f05a8",
    "history": "\U000f02da",
    "delete": "\U000f09e7",
    "pencil": "\U000f0cb6",
    "copy": "\U000f018f",
    "save": "\U000f0818",
    "download": "\U000f01da",
    "upload": "\U000f0552",
    "import": "\U000f02fa",
    "export": "\U000f0207",
    "send": "\U000f048a",
    "stop": "\U000f04db",
    "dots": "\U000f01d8",
    "play": "\U000f040a",
    "eye": "\U000f0208",
    "eye-off": "\U000f0209",
    "check": "\U000f012c",
    "alert": "\U000f05d6",
    "info": "\U000f02fd",
    "earth": "\U000f01e7",
    "layers": "\U000f09fe",
    "arrow-up": "\U000f005d",
    "arrow-down": "\U000f0045",
    "code": "\U000f0169",
    "dock-right": "\U000f10ab",
    "dock-left": "\U000f10aa",
    "format": "\U000f0262",
    "runner": "\U000f0411",
    "api": "\U000f109b",
    "broom": "\U000f00e2",
    "keyboard": "\U000f097b",
    "collections": "\U000f1143",
    "move": "\U000f1246",
    "wrap": "\U000f05b6",
    "eye-outline": "\U000f06d0",
    "chevron-up": "\U000f0143",
    "tree": "\U000f0645",
    "account": "\U000f0b55",
    "team": "\U000f000f",
    "share": "\U000f1514",
    "cloud-sync": "\U000f12d6",
    "logout": "\U000f0343",
    "lock": "\U000f0341",
    "cloud-off": "\U000f0164",
    "cloud-check": "\U000f1bec",
    "account-plus": "\U000f0801",
}

_family: str | None = None


def _icon_family() -> str | None:
    global _family
    if _family is None:
        font_id = QFontDatabase.addApplicationFont(str(config.ICON_FONT))
        families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
        _family = families[0] if families else ""
        if not _family:
            log.warning("Icon font could not be loaded from %s", config.ICON_FONT)
    return _family or None


def pixmap(name: str, color: str, size: int = 16) -> QPixmap:
    app = QApplication.instance()
    ratio = app.devicePixelRatio() if app else 1.0
    pm = QPixmap(int(size * ratio), int(size * ratio))
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.GlobalColor.transparent)
    family = _icon_family()
    glyph = GLYPHS.get(name)
    if family and glyph:
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        font = QFont(family)
        font.setPixelSize(size)
        painter.setFont(font)
        painter.setPen(QColor(color))
        painter.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, glyph)
        painter.end()
    return pm


@lru_cache(maxsize=512)
def icon(name: str, color: str, size: int = 16) -> QIcon:
    return QIcon(pixmap(name, color, size))


# ------------------------------------------------------------ stylesheet SVGs
_SVGS = {
    "check-white.svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
                       '<path fill="#ffffff" d="M9 16.2 4.8 12l-1.4 1.4L9 19 21 7l-1.4-1.4z"/></svg>',
    "chevron-right.svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
                         '<path fill="{muted}" d="M8.6 16.6 13.2 12 8.6 7.4 10 6l6 6-6 6z"/></svg>',
    "chevron-down.svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
                        '<path fill="{muted}" d="M7.4 8.6 12 13.2l4.6-4.6L18 10l-6 6-6-6z"/></svg>',
    "radio-on.svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
                    '<circle cx="8" cy="8" r="7.5" fill="#ff6c37"/><circle cx="8" cy="8" r="3" fill="#ffffff"/>'
                    '<!-- {muted} --></svg>',
    "close.svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
                 '<path fill="{muted}" d="M19 6.4 17.6 5 12 10.6 6.4 5 5 6.4 10.6 12 5 17.6 6.4 19 '
                 '12 13.4 17.6 19 19 17.6 13.4 12z"/></svg>',
}


def install_stylesheet_assets(themes: dict) -> None:
    """Write per-theme stylesheet SVGs and register the ``ss:`` search path.

    File names carry the theme name (``dark-close.svg``) so Qt's pixmap cache
    never serves an icon in the previous theme's colour.
    """
    target = config.user_data_dir() / "cache" / "style"
    target.mkdir(parents=True, exist_ok=True)
    for theme_name, palette in themes.items():
        for filename, svg in _SVGS.items():
            out = filename if "{muted}" not in svg else f"{theme_name}-{filename}"
            (target / out).write_text(svg.replace("{muted}", palette.text_muted), encoding="utf-8")
    QDir.setSearchPaths("ss", [str(target)])
