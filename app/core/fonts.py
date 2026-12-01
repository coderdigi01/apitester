"""Bundled typography: Inter for the interface, IBM Plex Mono for code.

Both are SIL Open Font License fonts shipped in ``app/resources/fonts``. If a
font cannot be loaded the platform's default UI / fixed-width font is used.
Sizes are in pixels so they look the same on Windows and macOS.
"""
from __future__ import annotations

import logging

from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

from app import config

log = logging.getLogger(__name__)

UI_FAMILY = "Inter"
CODE_FAMILY = "IBM Plex Mono"
UI_FILES = ["Inter-Regular.ttf", "Inter-Medium.ttf", "Inter-SemiBold.ttf", "Inter-Bold.ttf"]
CODE_FILES = ["IBMPlexMono-Regular.ttf", "IBMPlexMono-Medium.ttf", "IBMPlexMono-SemiBold.ttf",
              "IBMPlexMono-Bold.ttf"]

DEFAULT_UI_SIZE = 13
DEFAULT_CODE_SIZE = 13

_loaded: dict[str, bool] = {}
_code_size = DEFAULT_CODE_SIZE


def load_bundled_fonts() -> None:
    for family, files in ((UI_FAMILY, UI_FILES), (CODE_FAMILY, CODE_FILES)):
        ok = True
        for name in files:
            if QFontDatabase.addApplicationFont(str(config.FONTS_DIR / name)) < 0:
                log.warning("Could not load font %s", name)
                ok = False
        _loaded[family] = ok and family in QFontDatabase.families()


def ui_font(size: int = DEFAULT_UI_SIZE, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    font = QFont(UI_FAMILY) if _loaded.get(UI_FAMILY) else QFontDatabase.systemFont(
        QFontDatabase.SystemFont.GeneralFont)
    font.setPixelSize(size)
    font.setWeight(weight)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return font


def code_font(size: int | None = None) -> QFont:
    if _loaded.get(CODE_FAMILY):
        font = QFont(CODE_FAMILY)
    else:
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setFixedPitch(True)
    font.setPixelSize(size or _code_size)
    return font


def set_code_size(size: int) -> None:
    global _code_size
    _code_size = max(9, min(28, int(size)))


def code_size() -> int:
    return _code_size


def apply_app_font(app: QApplication | None = None, size: int = DEFAULT_UI_SIZE) -> None:
    app = app or QApplication.instance()
    if app is not None:
        app.setFont(ui_font(size))
