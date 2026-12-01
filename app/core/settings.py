"""Typed application settings persisted in the SQLite ``settings`` table."""
from __future__ import annotations

import json
from typing import Any, Callable

from app.core.database import Database, get_db

DEFAULTS: dict[str, Any] = {
    "theme": "light",
    "editor_font_size": 13,
    "request_timeout": 30.0,          # seconds; 0 disables the timeout
    "verify_ssl": True,
    "follow_redirects": True,
    "proxy_enabled": False,
    "proxy_url": "",
    "history_limit": 500,
    "active_environment_id": None,
    "sidebar_width": 300,
    "right_panel_visible": False,
    "right_panel_width": 320,
    "session_tabs": [],
    "window_size": None,
}


class Settings:
    """Key/value settings with defaults and change listeners."""

    def __init__(self, db: Database | None = None):
        self._db = db
        self._cache: dict[str, Any] = {}
        self._listeners: list[Callable[[str, Any], None]] = []
        self.reload()

    @property
    def db(self) -> Database:
        return self._db or get_db()

    def reload(self) -> None:
        self._cache = dict(DEFAULTS)
        for row in self.db.fetchall("SELECT key, value FROM settings"):
            try:
                self._cache[row["key"]] = json.loads(row["value"])
            except (TypeError, ValueError):
                continue

    def get(self, key: str, default: Any = None) -> Any:
        if key in self._cache:
            return self._cache[key]
        return DEFAULTS.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._cache[key] = value
        self.db.execute(
            "INSERT INTO settings(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, json.dumps(value)),
        )
        for listener in list(self._listeners):
            listener(key, value)

    def update(self, values: dict[str, Any]) -> None:
        with self.db.transaction():
            for key, value in values.items():
                self.set(key, value)

    def bind(self, listener: Callable[[str, Any], None]) -> None:
        self._listeners.append(listener)

    def as_dict(self) -> dict[str, Any]:
        return dict(self._cache)
