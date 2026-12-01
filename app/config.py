"""Application-wide constants and platform-aware filesystem locations.

Nothing here imports Kivy, so it is safe to use from services, tests and
packaging scripts. All paths are computed at runtime from the OS conventions;
no operating-system-specific path is hard-coded.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "API Tester"
APP_ID = "APITester"  # directory-safe identifier
APP_VERSION = "1.0.0"
BUNDLE_IDENTIFIER = "com.apitester.desktop"

IS_WINDOWS = sys.platform.startswith("win")
IS_MACOS = sys.platform == "darwin"
IS_FROZEN = getattr(sys, "frozen", False)


def resource_root() -> Path:
    """Directory that contains the ``app`` package resources.

    When frozen by PyInstaller, data files are unpacked under ``sys._MEIPASS``.
    """
    if IS_FROZEN and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "app"  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent


RESOURCES_DIR = resource_root() / "resources"
FONTS_DIR = RESOURCES_DIR / "fonts"
ICONS_DIR = RESOURCES_DIR / "icons"
MIGRATIONS_DIR = resource_root() / "database" / "migrations"
ICON_FONT = FONTS_DIR / "materialdesignicons-webfont.ttf"


def user_data_dir() -> Path:
    """Per-user writable data directory following each OS's conventions.

    * Windows: ``%APPDATA%\\APITester``
    * macOS:   ``~/Library/Application Support/APITester``
    * Linux:   ``$XDG_DATA_HOME/APITester`` (``~/.local/share``)

    ``APITESTER_DATA_DIR`` overrides the location (used by tests).
    """
    override = os.environ.get("APITESTER_DATA_DIR")
    if override:
        base = Path(override)
    elif IS_WINDOWS:
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / APP_ID
    elif IS_MACOS:
        base = Path.home() / "Library" / "Application Support" / APP_ID
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / APP_ID
    base.mkdir(parents=True, exist_ok=True)
    return base


def database_path() -> Path:
    return user_data_dir() / "apitester.db"


def kivy_home() -> Path:
    path = user_data_dir() / "kivy"
    path.mkdir(parents=True, exist_ok=True)
    return path


def downloads_dir() -> Path:
    candidate = Path.home() / "Downloads"
    return candidate if candidate.is_dir() else Path.home()
