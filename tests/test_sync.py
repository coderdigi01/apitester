"""End-to-end sync tests: two users with separate local databases sharing a
collection through the real sync server (in-process via TestClient)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from fastapi.testclient import TestClient  # noqa: E402

from apitester_server.main import create_app  # noqa: E402
from app.core.database import Database  # noqa: E402
from app.models.request import ApiRequest  # noqa: E402
from app.services.cloud_client import CloudClient, CloudAuthError  # noqa: E402
from app.services.collection_service import CollectionService, CollectionServiceError  # noqa: E402
from app.services.sync_service import SyncEngine, export_document, merge, normalize  # noqa: E402


class Device:
    """One user on one computer: local DB + services + cloud client."""

    def __init__(self, tmp_path, name, http):
        self.db = Database(tmp_path / f"{name}.db")
        self.db.migrate()
        self.svc = CollectionService(self.db)
        self.client = CloudClient("http://testserver", http=http)
        self.engine = SyncEngine(self.db, self.client)

    def signup(self, email):
        self.user = self.client.register(email, "password123")["user"]
        return self

    def sync(self):
        return self.engine.finalize(self.engine.run_network_phase())

    def names(self, collection_id):
        return sorted(r.name for r in self.svc.requests_in(collection_id))


@pytest.fixture
def server(tmp_path):
    return create_app(str(tmp_path / "server.db"))


@pytest.fixture
def alice(tmp_path, server):
    return Device(tmp_path, "alice", TestClient(server)).signup("alice@x.io")


@pytest.fixture
def bob(tmp_path, server):
    return Device(tmp_path, "bob", TestClient(server)).signup("bob@x.io")


@pytest.fixture
def carol(tmp_path, server):
    return Device(tmp_path, "carol", TestClient(server)).signup("carol@x.io")


@pytest.fixture
def shared(alice, bob):
    col = alice.svc.create_collection("Shop", "shared api")
    orders = alice.svc.create_folder(col.id, "Orders")
    alice.svc.create_request(ApiRequest(collection_id=col.id, folder_id=orders.id, name="List", url="/orders"))
    alice.svc.create_request(ApiRequest(collection_id=col.id, name="Health", method="HEAD"))
    link = alice.engine.upload(col.id)
    alice.client.add_member(link.remote_id, "bob@x.io", "editor")
    report = bob.sync()
    assert report.added_collections == ["Shop"]
    bob_col = bob.svc.list_collections()[0]
    return col.id, bob_col.id, link.remote_id


def test_share_downloads_full_tree(alice, bob, shared):
    a_id, b_id, _ = shared
    assert bob.svc.get_collection(b_id).description == "shared api"
    assert bob.names(b_id) == ["Health", "List"]
    assert [f.name for f in bob.svc.list_folders(b_id)] == ["Orders"]
    assert bob.svc.shared_role(b_id) == "editor" and alice.svc.shared_role(a_id) == "owner"
    assert export_document(alice.db, a_id) == export_document(bob.db, b_id)


def test_concurrent_edits_to_different_requests_merge(alice, bob, shared):
    a_id, b_id, _ = shared
    a_list = next(r for r in alice.svc.requests_in(a_id) if r.name == "List")
    a_list.url = "/orders?page=1"
    alice.svc.update_request(a_list)
    b_health = next(r for r in bob.svc.requests_in(b_id) if r.name == "Health")
    b_health.name = "Health check"
    bob.svc.update_request(b_health)
    bob.svc.create_request(ApiRequest(collection_id=b_id, name="Create order", method="POST"))

    alice.sync()     # pushes alice's edit
    bob.sync()       # conflict on version → merge → push both
    report = alice.sync()   # pulls bob's edits
    assert alice.names(a_id) == bob.names(b_id) == ["Create order", "Health check", "List"]
    assert next(r for r in bob.svc.requests_in(b_id) if r.name == "List").url == "/orders?page=1"
    assert report.changed_request_ids  # the renamed request was reported for open tabs
    assert export_document(alice.db, a_id) == export_document(bob.db, b_id)


def test_deletes_moves_and_rename_propagate(alice, bob, shared):
    a_id, b_id, _ = shared
    b_health = next(r for r in bob.svc.requests_in(b_id) if r.name == "Health")
    bob.svc.delete_request(b_health.id)
    b_list = next(r for r in bob.svc.requests_in(b_id) if r.name == "List")
    archive = bob.svc.create_folder(b_id, "Archive")
    bob.svc.move_request(b_list.id, b_id, archive.id)
    bob.svc.update_collection(b_id, name="Shop API")
    bob.sync()
    a_health_id = next(r.id for r in alice.svc.requests_in(a_id) if r.name == "Health")
    report = alice.sync()
    assert a_health_id in report.deleted_request_ids
    assert alice.svc.get_collection(a_id).name == "Shop API"
    archive_a = next(f for f in alice.svc.list_folders(a_id) if f.name == "Archive")
    assert [r.name for r in alice.svc.list_requests(a_id, archive_a.id)] == ["List"]


def test_local_ids_are_stable_across_syncs(alice, bob, shared):
    a_id, b_id, _ = shared
    before = {r.name: r.id for r in alice.svc.requests_in(a_id)}
    b_list = next(r for r in bob.svc.requests_in(b_id) if r.name == "List")
    b_list.method = "POST"
    bob.svc.update_request(b_list)
    bob.sync()
    alice.sync()
    after = {r.name: r.id for r in alice.svc.requests_in(a_id)}
    assert before == after
    assert alice.svc.get_request(after["List"]).method == "POST"


def test_viewer_is_read_only_but_receives_updates(alice, carol, shared):
    a_id, _, remote_id = shared
    alice.client.add_member(remote_id, "carol@x.io", "viewer")
    carol.sync()
    c_id = carol.svc.list_collections()[0].id
    with pytest.raises(CollectionServiceError, match="view-only"):
        carol.svc.create_request(ApiRequest(collection_id=c_id, name="nope"))
    with pytest.raises(CollectionServiceError):
        carol.svc.update_collection(c_id, name="hack")
    alice.svc.create_request(ApiRequest(collection_id=a_id, name="New from Alice"))
    alice.sync()
    carol.sync()
    assert "New from Alice" in carol.names(c_id)


def test_revoked_access_keeps_local_copy(alice, bob, shared):
    _, b_id, remote_id = shared
    bob_user_id = bob.user["id"]
    alice.client.remove_member(remote_id, bob_user_id)
    report = bob.sync()
    assert report.removed_collections == ["Shop"]
    assert bob.svc.get_collection(b_id) is not None       # data kept
    assert bob.svc.shared_role(b_id) == ""                  # now a local collection
    bob.svc.create_request(ApiRequest(collection_id=b_id, name="mine now"))  # writable again


def test_edit_during_network_phase_is_not_lost(alice, bob, shared):
    a_id, b_id, _ = shared
    bob.svc.create_request(ApiRequest(collection_id=b_id, name="From Bob"))
    bob.sync()
    plan = alice.engine.run_network_phase()                      # fetched Bob's change
    alice.svc.create_request(ApiRequest(collection_id=a_id, name="Typed meanwhile"))
    alice.engine.finalize(plan)
    assert {"From Bob", "Typed meanwhile"} <= set(alice.names(a_id))
    alice.sync()                                                  # pushes the in-flight edit
    bob.sync()
    assert "Typed meanwhile" in bob.names(b_id)


def test_owner_delete_and_session_expiry(alice, bob, shared):
    _, b_id, remote_id = shared
    alice.client.delete_collection(remote_id)
    assert bob.sync().removed_collections == ["Shop"]
    alice.client.logout()
    with pytest.raises(CloudAuthError):
        alice.client.list_collections()


def test_merge_rules():
    base = {"name": "A", "description": "", "folders": {},
            "requests": {"r1": {"name": "one", "folder": None}, "r2": {"name": "two", "folder": None}}}
    local = {**base, "requests": {"r1": {"name": "one-local", "folder": None}}}            # edit r1, delete r2
    remote = {**base, "name": "B", "requests": {"r2": {"name": "two-remote", "folder": None}}}  # delete r1, edit r2
    merged = merge(base, local, remote)
    assert merged["name"] == "B"
    assert merged["requests"]["r1"]["name"] == "one-local"   # edit beats delete
    assert merged["requests"]["r2"]["name"] == "two-remote"  # edit beats delete


def test_normalize_breaks_cycles_and_orphans():
    doc = {"name": "x", "folders": {"a": {"parent": "b"}, "b": {"parent": "a"}, "c": {"parent": "gone"}},
           "requests": {"r": {"folder": "missing"}}}
    out = normalize(doc)
    assert out["folders"]["c"]["parent"] is None
    assert None in (out["folders"]["a"]["parent"], out["folders"]["b"]["parent"])
    assert out["requests"]["r"]["folder"] is None


def test_conflict_between_fetch_and_push_is_retried(alice, bob, shared, monkeypatch):
    a_id, b_id, _ = shared
    alice.svc.create_request(ApiRequest(collection_id=a_id, name="Alice racing"))
    bob.svc.create_request(ApiRequest(collection_id=b_id, name="Bob racing"))
    original = bob.client.update_collection
    calls = []

    def racing_update(remote_id, document, base_version):
        if not calls:           # Alice pushes right after Bob fetched → Bob's PUT gets 409
            calls.append(1)
            alice.sync()
        return original(remote_id, document, base_version)

    monkeypatch.setattr(bob.client, "update_collection", racing_update)
    bob.sync()
    alice.sync()
    assert {"Alice racing", "Bob racing"} <= set(alice.names(a_id))
    assert set(alice.names(a_id)) == set(bob.names(b_id))
