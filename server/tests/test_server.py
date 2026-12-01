import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apitester_server.main import create_app  # noqa: E402

DOC = {"name": "Shop", "description": "", "folders": {}, "requests": {}}


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(str(tmp_path / "s.db")))


def signup(client, email, password="password123", name=""):
    r = client.post("/auth/register", json={"email": email, "password": password, "name": name})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_register_login_logout(client):
    h = signup(client, "Alice@Example.com", name="Alice")
    assert client.get("/auth/me", headers=h).json()["email"] == "alice@example.com"
    assert client.post("/auth/register", json={"email": "alice@example.com", "password": "password123"}
                       ).status_code == 409
    assert client.post("/auth/register", json={"email": "bad", "password": "password123"}).status_code == 422
    assert client.post("/auth/register", json={"email": "x@y.io", "password": "short"}).status_code == 422
    assert client.post("/auth/login", json={"email": "alice@example.com", "password": "nope"}).status_code == 401
    r = client.post("/auth/login", json={"email": "ALICE@example.com", "password": "password123"})
    assert r.status_code == 200
    token_h = {"Authorization": f"Bearer {r.json()['token']}"}
    assert client.post("/auth/logout", headers=token_h).status_code == 204
    assert client.get("/auth/me", headers=token_h).status_code == 401
    assert client.get("/auth/me").status_code == 401


def test_login_throttle(client):
    signup(client, "a@b.io")
    for _ in range(10):
        client.post("/auth/login", json={"email": "a@b.io", "password": "wrong-pass"})
    assert client.post("/auth/login", json={"email": "a@b.io", "password": "password123"}).status_code == 429


def test_password_is_not_stored_in_clear(client):
    signup(client, "a@b.io", password="supersecret1")
    row = client.app.state.store.one("SELECT password_hash FROM users")
    assert "supersecret1" not in row["password_hash"] and row["password_hash"].startswith("scrypt$")


def test_collection_lifecycle_versions_and_conflict(client):
    alice = signup(client, "alice@x.io")
    created = client.post("/collections", json={"document": DOC}, headers=alice).json()
    cid = created["id"]
    assert created["version"] == 1 and created["role"] == "owner"
    doc = {**DOC, "name": "Shop v2"}
    r = client.put(f"/collections/{cid}", json={"document": doc, "base_version": 1}, headers=alice)
    assert r.json()["version"] == 2 and r.json()["name"] == "Shop v2"
    stale = client.put(f"/collections/{cid}", json={"document": DOC, "base_version": 1}, headers=alice)
    assert stale.status_code == 409 and stale.json()["version"] == 2 and stale.json()["document"]["name"] == "Shop v2"
    assert client.get(f"/collections/{cid}", headers=alice).json()["document"]["name"] == "Shop v2"
    assert client.put(f"/collections/{cid}", json={"document": {"oops": 1}, "base_version": 2},
                      headers=alice).status_code == 422


def test_sharing_roles(client):
    alice, bob, carol = signup(client, "alice@x.io"), signup(client, "bob@x.io"), signup(client, "carol@x.io")
    cid = client.post("/collections", json={"document": DOC}, headers=alice).json()["id"]
    assert client.get(f"/collections/{cid}", headers=bob).status_code == 404
    assert client.post(f"/collections/{cid}/members", json={"email": "nobody@x.io"}, headers=alice).status_code == 404
    assert client.post(f"/collections/{cid}/members", json={"email": "bob@x.io", "role": "editor"},
                       headers=alice).status_code == 200
    assert client.post(f"/collections/{cid}/members", json={"email": "carol@x.io", "role": "viewer"},
                       headers=alice).status_code == 200
    # Only the owner can share.
    assert client.post(f"/collections/{cid}/members", json={"email": "carol@x.io"}, headers=bob).status_code == 403
    assert [c["role"] for c in client.get("/collections", headers=bob).json()] == ["editor"]
    # Editor can write, viewer cannot.
    assert client.put(f"/collections/{cid}", json={"document": DOC, "base_version": 1}, headers=bob).status_code == 200
    assert client.put(f"/collections/{cid}", json={"document": DOC, "base_version": 2},
                      headers=carol).status_code == 403
    members = client.get(f"/collections/{cid}/members", headers=carol).json()
    assert [(m["email"], m["role"]) for m in members][0] == ("alice@x.io", "owner")
    # Viewer leaves; owner cannot leave; owner removes the editor.
    carol_id = next(m["user_id"] for m in members if m["email"] == "carol@x.io")
    bob_id = next(m["user_id"] for m in members if m["email"] == "bob@x.io")
    alice_id = next(m["user_id"] for m in members if m["email"] == "alice@x.io")
    assert client.delete(f"/collections/{cid}/members/{carol_id}", headers=carol).status_code == 204
    assert client.delete(f"/collections/{cid}/members/{alice_id}", headers=alice).status_code == 422
    assert client.delete(f"/collections/{cid}/members/{alice_id}", headers=bob).status_code == 403
    assert client.delete(f"/collections/{cid}/members/{bob_id}", headers=alice).status_code == 204
    assert client.get(f"/collections/{cid}", headers=bob).status_code == 404
    # Only the owner deletes.
    assert client.delete(f"/collections/{cid}", headers=alice).status_code == 204
    assert client.get("/collections", headers=alice).json() == []
