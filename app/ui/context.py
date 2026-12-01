"""Objects shared by every UI component: services, settings, theme and the
application-wide signal bus."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from PySide6.QtCore import QObject, Signal

from app.core.settings import Settings
from app.core.theme import ThemeManager
from app.services.collection_service import CollectionService


class SignalBus(QObject):
    """Decouples the sidebar, tabs and main window from each other."""

    tree_changed = Signal()                 # collections/folders/requests structure changed
    request_saved = Signal(int)             # request id
    request_renamed = Signal(int, str)      # request id, new name
    requests_deleted = Signal(object)       # set[int] of request ids that no longer exist
    open_request = Signal(int)              # ask the workspace to open a saved request
    new_request_in = Signal(object, object)  # collection_id, folder_id (both may be None)
    status_message = Signal(str)
    request_sent = Signal(object, object)   # ApiRequest, HttpResponse
    requests_changed = Signal(object)       # set[int] of request ids updated by sync


@dataclass
class AppContext:
    settings: Settings
    theme: ThemeManager
    collections: CollectionService = field(default_factory=CollectionService)
    bus: SignalBus = field(default_factory=SignalBus)
    sync: Any = None  # SyncManager (accounts + shared collections); None in some tests

    def variables(self) -> dict[str, str]:
        """Values for ``{{variable}}`` substitution (environments are Phase 4)."""
        return {}
