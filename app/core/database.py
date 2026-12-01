"""SQLite access layer with versioned migrations and transaction helpers."""
from __future__ import annotations

import logging
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Optional

from app import config

log = logging.getLogger(__name__)

_MIGRATION_RE = re.compile(r"^(\d+)_.*\.sql$")


def utcnow() -> str:
    """ISO-8601 UTC timestamp matching the SQL default format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class Database:
    """Thin wrapper around a single SQLite connection.

    The connection is shared between the UI thread and worker threads (history
    writes, collection runner), so access is serialised with a re-entrant lock.
    """

    def __init__(self, path: Path | str, migrations_dir: Path | None = None):
        self.path = str(path)
        self.migrations_dir = Path(migrations_dir or config.MIGRATIONS_DIR)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._tx_depth = 0
        self._conn.execute("PRAGMA foreign_keys = ON")
        if self.path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA synchronous = NORMAL")

    # ------------------------------------------------------------------ queries
    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, tuple(params))

    def executemany(self, sql: str, seq: Iterable[Iterable[Any]]) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.executemany(sql, seq)

    def fetchone(self, sql: str, params: Iterable[Any] = ()) -> Optional[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, tuple(params)).fetchone()

    def fetchall(self, sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, tuple(params)).fetchall()

    def scalar(self, sql: str, params: Iterable[Any] = ()) -> Any:
        row = self.fetchone(sql, params)
        return row[0] if row else None

    def insert(self, sql: str, params: Iterable[Any] = ()) -> int:
        with self._lock:
            return int(self._conn.execute(sql, tuple(params)).lastrowid)

    @contextmanager
    def transaction(self) -> Iterator["Database"]:
        """Atomic block; nested calls become savepoints."""
        with self._lock:
            depth = self._tx_depth
            name = f"sp_{depth}"
            if depth == 0:
                self._conn.execute("BEGIN IMMEDIATE")
            else:
                self._conn.execute(f"SAVEPOINT {name}")
            self._tx_depth += 1
            try:
                yield self
            except BaseException:
                self._tx_depth -= 1
                if depth == 0:
                    self._conn.execute("ROLLBACK")
                else:
                    self._conn.execute(f"ROLLBACK TO {name}")
                    self._conn.execute(f"RELEASE {name}")
                raise
            else:
                self._tx_depth -= 1
                if depth == 0:
                    self._conn.execute("COMMIT")
                else:
                    self._conn.execute(f"RELEASE {name}")

    # --------------------------------------------------------------- migrations
    def current_version(self) -> int:
        self.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
        )
        return int(self.scalar("SELECT COALESCE(MAX(version), 0) FROM schema_migrations") or 0)

    def available_migrations(self) -> list[tuple[int, Path]]:
        found = []
        for path in self.migrations_dir.glob("*.sql"):
            match = _MIGRATION_RE.match(path.name)
            if match:
                found.append((int(match.group(1)), path))
        return sorted(found)

    def migrate(self) -> int:
        """Apply pending migrations in order. Returns the resulting version."""
        current = self.current_version()
        for version, path in self.available_migrations():
            if version <= current:
                continue
            log.info("Applying migration %s", path.name)
            sql = path.read_text(encoding="utf-8")
            with self.transaction():
                for statement in _split_sql(sql):
                    self._conn.execute(statement)
                self.execute(
                    "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
                    (version, path.name, utcnow()),
                )
            current = version
        return current

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def _split_sql(script: str) -> list[str]:
    """Split a migration script into statements (executescript would commit)."""
    statements, buf = [], []
    for line in script.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        buf.append(line)
        candidate = "\n".join(buf)
        if stripped.endswith(";") and sqlite3.complete_statement(candidate):
            statements.append(candidate)
            buf = []
    if buf and "\n".join(buf).strip():
        statements.append("\n".join(buf))
    return statements


_db: Optional[Database] = None


def get_db() -> Database:
    """Process-wide database (created and migrated on first use)."""
    global _db
    if _db is None:
        _db = Database(config.database_path())
        _db.migrate()
    return _db


def set_db(db: Optional[Database]) -> None:
    """Override the process-wide database (tests, restore)."""
    global _db
    _db = db
