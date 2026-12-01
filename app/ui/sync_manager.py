"""Account session + background synchronisation of shared collections.

All server calls run one at a time on a worker thread (a serial job queue);
their results are applied on the UI thread. Sync runs automatically a moment
after local edits, every 30 seconds, and on demand.
"""
from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal

from app.core.database import Database
from app.services.cloud_client import (
    DEFAULT_SERVER_URL, CloudAuthError, CloudClient, CloudError, CloudOffline,
)
from app.services.sync_service import FinalizeReport, LinkStore, SyncEngine

log = logging.getLogger(__name__)

PERIODIC_MS = 30_000
DEBOUNCE_MS = 1_500


class _Signals(QObject):
    done = Signal(object, object)  # result, exception


class _Job(QRunnable):
    def __init__(self, fn: Callable[[], Any]):
        super().__init__()
        self.fn = fn
        self.signals = _Signals()

    def run(self) -> None:
        try:
            result, error = self.fn(), None
        except Exception as exc:  # noqa: BLE001 - delivered to the UI thread
            result, error = None, exc
        self.signals.done.emit(result, error)


@dataclass
class _Queued:
    work: Callable[[], Any]
    on_done: Callable[[Any], None] | None
    on_error: Callable[[Exception], None] | None


class SyncManager(QObject):
    account_changed = Signal(object)        # user dict or None
    status_changed = Signal(str, str)       # state ("idle"|"syncing"|"offline"|"error"|"signed_out"), text
    synced = Signal(object)                 # FinalizeReport

    def __init__(self, ctx, db: Database, parent: QObject | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self.db = db
        self.links = LinkStore(db)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._queue: deque[_Queued] = deque()
        self._busy = False
        self._running_job: _Job | None = None
        self._sync_queued = False
        self._applying = False
        self.state, self.status_text = "signed_out", "Not signed in"

        self._debounce = QTimer(self, singleShot=True, interval=DEBOUNCE_MS)
        self._debounce.timeout.connect(self.sync_now)
        self._periodic = QTimer(self, interval=PERIODIC_MS)
        self._periodic.timeout.connect(self.sync_now)
        ctx.bus.tree_changed.connect(self._on_local_change)
        ctx.bus.request_saved.connect(lambda *_: self._on_local_change())
        if self.is_signed_in:
            self._set_status("idle", "Signed in")
            self._periodic.start()
            QTimer.singleShot(500, self.sync_now)

    # ================================================================ session
    @property
    def server_url(self) -> str:
        return self.ctx.settings.get("cloud_server_url") or DEFAULT_SERVER_URL

    @property
    def user(self) -> dict | None:
        return self.ctx.settings.get("cloud_user") if self.ctx.settings.get("cloud_token") else None

    @property
    def is_signed_in(self) -> bool:
        return bool(self.ctx.settings.get("cloud_token"))

    def client(self) -> CloudClient:
        return CloudClient(self.server_url, self.ctx.settings.get("cloud_token"))

    def sign_in(self, server_url: str, email: str, password: str, name: str = "", create: bool = False,
                on_done: Callable | None = None, on_error: Callable | None = None) -> None:
        server_url = server_url.strip().rstrip("/") or DEFAULT_SERVER_URL
        if "://" not in server_url:
            server_url = "http://" + server_url

        def work():
            client = CloudClient(server_url)
            try:
                return client.register(email, password, name) if create else client.login(email, password)
            finally:
                client.close()

        def done(data):
            self.ctx.settings.update({"cloud_server_url": server_url, "cloud_token": data["token"],
                                      "cloud_user": data["user"]})
            self.account_changed.emit(data["user"])
            self._set_status("idle", "Signed in")
            self._periodic.start()
            self.sync_now()
            if on_done:
                on_done(data["user"])

        self._submit(work, done, on_error, handle_auth=False)

    def sign_out(self, on_done: Callable | None = None, on_error: Callable | None = None) -> None:
        """Sync pending changes, end the session and remove shared collections
        from this computer (they come back on the next sign-in)."""
        token = self.ctx.settings.get("cloud_token")

        def work():
            client = CloudClient(self.server_url, token)
            try:
                engine = SyncEngine(self.db, client)
                plan = engine.run_network_phase() if self.links.all() else None
                return plan
            finally:
                client.close()

        def done(plan):
            if plan is not None:
                SyncEngine(self.db, self.client()).finalize(plan)
            self._finish_sign_out(token)
            if on_done:
                on_done()

        self._submit(work, done, on_error)

    def force_sign_out(self) -> None:
        """Sign out without syncing (offline); local edits to shared collections are discarded."""
        self._finish_sign_out(self.ctx.settings.get("cloud_token"))

    def _finish_sign_out(self, token: str | None) -> None:
        if token:
            def work():
                client = CloudClient(self.server_url, token)
                try:
                    client.logout()
                except CloudError:
                    pass  # best effort
                finally:
                    client.close()
            self._submit(work, None, None, handle_auth=False)
        removed: set[int] = set()
        engine = SyncEngine(self.db, self.client())
        for link in self.links.all():
            removed |= engine.remove_local(link.collection_id)
        self.ctx.settings.update({"cloud_token": None, "cloud_user": None})
        self._periodic.stop()
        self._set_status("signed_out", "Not signed in")
        self.account_changed.emit(None)
        self._emit_changes(FinalizeReport(deleted_request_ids=removed, changed=True))

    # =================================================================== sync
    def _on_local_change(self) -> None:
        if not self._applying and self.is_signed_in and self.links.all():
            self._debounce.start()

    def sync_now(self) -> None:
        if not self.is_signed_in:
            return
        if self._sync_queued:
            return
        self._sync_queued = True
        self._set_status("syncing", "Syncing…")
        client = self.client()

        def work():
            try:
                return SyncEngine(self.db, client).run_network_phase()
            finally:
                client.close()

        def done(plan):
            self._sync_queued = False
            report = SyncEngine(self.db, self.client()).finalize(plan)
            self._set_status("idle", "All changes synced")
            if report.changed:
                self._emit_changes(report)
                for name in report.added_collections:
                    self.ctx.bus.status_message.emit(f"“{name}” was shared with you")
                for name in report.removed_collections:
                    self.ctx.bus.status_message.emit(
                        f"You no longer have access to “{name}” — kept as a local copy")
            self.synced.emit(report)

        def failed(exc):
            self._sync_queued = False

        self._submit(work, done, failed)

    def _emit_changes(self, report: FinalizeReport) -> None:
        self._applying = True
        try:
            if report.deleted_request_ids:
                self.ctx.bus.requests_deleted.emit(report.deleted_request_ids)
            if report.changed_request_ids:
                self.ctx.bus.requests_changed.emit(report.changed_request_ids)
            self.ctx.bus.tree_changed.emit()
        finally:
            self._applying = False

    # ============================================================ collections
    def share(self, collection_id: int, on_done: Callable | None = None, on_error: Callable | None = None) -> None:
        """Upload a local collection so it can be shared (you become the owner)."""
        client = self.client()

        def work():
            try:
                return SyncEngine(self.db, client).upload(collection_id)
            finally:
                client.close()

        def done(link):
            self._emit_changes(FinalizeReport(changed=True))
            if on_done:
                on_done(link)

        self._submit(work, done, on_error)

    def call(self, fn: Callable[[CloudClient], Any], on_done: Callable | None = None,
             on_error: Callable | None = None) -> None:
        """Run an arbitrary client call (members list, invite …) in the queue."""
        client = self.client()

        def work():
            try:
                return fn(client)
            finally:
                client.close()

        self._submit(work, on_done, on_error)

    def delete_shared(self, collection_id: int, on_done: Callable | None = None,
                      on_error: Callable | None = None) -> None:
        """Owner: delete for everyone. Member: leave. Then remove locally."""
        link = self.links.get(collection_id)
        if link is None:
            return
        my_id = (self.user or {}).get("id")

        def fn(client: CloudClient):
            if link.role == "owner":
                client.delete_collection(link.remote_id)
            else:
                client.leave(link.remote_id, my_id)

        def done(_):
            removed = SyncEngine(self.db, self.client()).remove_local(collection_id)
            self._emit_changes(FinalizeReport(deleted_request_ids=removed, changed=True))
            if on_done:
                on_done()

        self.call(fn, done, on_error)

    def remove_local_copy(self, collection_id: int) -> None:
        removed = SyncEngine(self.db, self.client()).remove_local(collection_id)
        self._emit_changes(FinalizeReport(deleted_request_ids=removed, changed=True))

    # ================================================================= queue
    def _submit(self, work, on_done, on_error, handle_auth: bool = True) -> None:
        self._queue.append(_Queued(work, on_done, lambda exc: self._handle_error(exc, on_error, handle_auth)))
        self._pump()

    def _pump(self) -> None:
        if self._busy or not self._queue:
            return
        item = self._queue.popleft()
        self._busy = True
        job = _Job(item.work)
        self._running_job = job  # keep the QObject alive until it reports back

        def finished(result, error):
            self._busy = False
            self._running_job = None
            try:
                if error is None:
                    if item.on_done:
                        item.on_done(result)
                elif item.on_error:
                    item.on_error(error)
            finally:
                self._pump()

        job.signals.done.connect(finished)
        self._pool.start(job)

    def _handle_error(self, exc: Exception, callback, handle_auth: bool) -> None:
        if not handle_auth:   # sign-in attempts report errors only to their dialog
            if callback:
                callback(exc)
            return
        if isinstance(exc, CloudAuthError):
            log.info("Session expired")
            self.ctx.settings.update({"cloud_token": None})
            self._periodic.stop()
            self._set_status("signed_out", "Session expired — please sign in again")
            self.account_changed.emit(None)
        elif isinstance(exc, CloudOffline):
            self._set_status("offline", "Offline — changes will sync when the server is reachable")
        elif isinstance(exc, CloudError):
            self._set_status("error", str(exc))
        else:
            log.exception("Sync job failed", exc_info=exc)
            self._set_status("error", f"Sync failed: {exc}")
        if callback:
            callback(exc)

    def _set_status(self, state: str, text: str) -> None:
        self.state, self.status_text = state, text
        self.status_changed.emit(state, text)

    def wait_idle(self, timeout_ms: int = 10_000) -> bool:
        """Testing helper: process events until the queue is drained."""
        from PySide6.QtCore import QCoreApplication, QElapsedTimer

        timer = QElapsedTimer()
        timer.start()
        while (self._busy or self._queue) and timer.elapsed() < timeout_ms:
            QCoreApplication.processEvents()
            self._pool.waitForDone(10)
        QCoreApplication.processEvents()
        return not (self._busy or self._queue)
