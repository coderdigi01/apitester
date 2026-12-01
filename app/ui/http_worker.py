"""Runs :func:`app.services.http_service.execute` on a pooled worker thread so
the UI never blocks; the result is delivered back on the GUI thread."""
from __future__ import annotations

import threading
from typing import Mapping

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from app.models.request import ApiRequest
from app.services import http_service
from app.services.http_service import HttpOptions, HttpResponse


class _Signals(QObject):
    finished = Signal(object)  # HttpResponse


class HttpTask(QRunnable):
    def __init__(self, request: ApiRequest, options: HttpOptions, variables: Mapping[str, str] | None = None):
        super().__init__()
        self.setAutoDelete(True)
        self.request = request
        self.options = options
        self.variables = dict(variables or {})
        self.cancel_event = threading.Event()
        self.signals = _Signals()  # owned by the caller-side reference, not the thread

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            result = http_service.execute(self.request, self.options, self.variables, self.cancel_event)
        except Exception as exc:  # noqa: BLE001 - never let a worker die silently
            result = HttpResponse(method=self.request.method, error=f"Unexpected error: {exc}")
        self.signals.finished.emit(result)


def start(task: HttpTask) -> None:
    QThreadPool.globalInstance().start(task)
