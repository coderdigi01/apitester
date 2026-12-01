import sqlite3

import pytest

from app.core.database import Database
from app.core.settings import Settings


def test_migrations_create_schema_and_are_idempotent(db):
    tables = {r["name"] for r in db.fetchall("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"collections", "folders", "requests", "environments", "environment_variables",
            "request_history", "settings", "schema_migrations"} <= tables
    version = db.current_version()
    assert version >= 1
    assert db.migrate() == version  # re-running applies nothing


def test_foreign_keys_enforced(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO folders(collection_id, name) VALUES (999, 'x')")


def test_transaction_rolls_back(db):
    with pytest.raises(RuntimeError):
        with db.transaction():
            db.execute("INSERT INTO collections(name) VALUES ('a')")
            raise RuntimeError
    assert db.scalar("SELECT COUNT(*) FROM collections") == 0


def test_nested_transaction_savepoint(db):
    with db.transaction():
        db.execute("INSERT INTO collections(name) VALUES ('outer')")
        with pytest.raises(ValueError):
            with db.transaction():
                db.execute("INSERT INTO collections(name) VALUES ('inner')")
                raise ValueError
    assert [r["name"] for r in db.fetchall("SELECT name FROM collections")] == ["outer"]


def test_settings_roundtrip(db):
    s = Settings(db)
    assert s.get("theme") == "light"
    s.set("theme", "dark")
    s.set("session_tabs", [1, 2])
    fresh = Settings(db)
    assert fresh.get("theme") == "dark"
    assert fresh.get("session_tabs") == [1, 2]


def test_reopen_file_database(tmp_path):
    path = tmp_path / "x.db"
    a = Database(path)
    a.migrate()
    a.execute("INSERT INTO collections(name) VALUES ('persisted')")
    a.close()
    b = Database(path)
    b.migrate()
    assert b.scalar("SELECT name FROM collections") == "persisted"
    b.close()
