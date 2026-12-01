import pytest

from app.models.request import ApiRequest, KeyValue
from app.services.collection_service import CollectionService, CollectionServiceError


@pytest.fixture
def svc(db):
    return CollectionService(db)


def test_collection_crud(svc):
    a = svc.create_collection("  API  ", "desc")
    assert a.name == "API" and a.description == "desc"
    b = svc.create_collection("")
    assert b.name == "New Collection"
    svc.update_collection(a.id, name="Renamed", description="d2")
    assert svc.get_collection(a.id).name == "Renamed"
    assert [c.id for c in svc.list_collections()] == [a.id, b.id]
    svc.delete_collection(a.id)
    assert [c.id for c in svc.list_collections()] == [b.id]


def test_nested_folders_and_cascade_delete(svc, db):
    col = svc.create_collection("C")
    f1 = svc.create_folder(col.id, "F1")
    f2 = svc.create_folder(col.id, "F2", parent_folder_id=f1.id)
    svc.create_request(ApiRequest(collection_id=col.id, folder_id=f2.id, name="R"))
    assert [f.name for f in svc.folder_path(f2.id)] == ["F1", "F2"]
    svc.delete_folder(f1.id)
    assert db.scalar("SELECT COUNT(*) FROM folders") == 0
    assert db.scalar("SELECT COUNT(*) FROM requests") == 0


def test_folder_in_other_collection_rejected(svc):
    a, b = svc.create_collection("A"), svc.create_collection("B")
    fa = svc.create_folder(a.id, "FA")
    with pytest.raises(CollectionServiceError):
        svc.create_folder(b.id, "x", parent_folder_id=fa.id)


def test_request_roundtrip(svc):
    col = svc.create_collection("C")
    req = ApiRequest(collection_id=col.id, name="Users", method="post", url="{{base_url}}/users",
                     headers=[KeyValue("Accept", "application/json"), KeyValue("", "")],
                     query_params=[KeyValue("page", "1", enabled=False)],
                     authorization={"type": "bearer", "bearer": {"token": "t"}},
                     body_type="json", body='{"a": 1}')
    saved = svc.create_request(req)
    loaded = svc.get_request(saved.id)
    assert loaded.method == "POST"
    assert [(h.key, h.value) for h in loaded.headers] == [("Accept", "application/json")]
    assert loaded.query_params[0].enabled is False
    assert loaded.authorization["bearer"]["token"] == "t"
    loaded.url = "https://x"
    svc.update_request(loaded)
    assert svc.get_request(saved.id).url == "https://x"


def test_move_folder_prevents_cycles_and_moves_subtree_across_collections(svc):
    a, b = svc.create_collection("A"), svc.create_collection("B")
    f1 = svc.create_folder(a.id, "F1")
    f2 = svc.create_folder(a.id, "F2", f1.id)
    r = svc.create_request(ApiRequest(collection_id=a.id, folder_id=f2.id, name="R"))
    with pytest.raises(CollectionServiceError):
        svc.move_folder(f1.id, a.id, f2.id)
    with pytest.raises(CollectionServiceError):
        svc.move_folder(f1.id, a.id, f1.id)
    svc.move_folder(f1.id, b.id, None)
    assert svc.get_folder(f2.id).collection_id == b.id
    assert svc.get_request(r.id).collection_id == b.id


def test_reorder_folders_and_requests(svc):
    col = svc.create_collection("C")
    f = [svc.create_folder(col.id, n) for n in "ABC"]
    svc.move_folder(f[2].id, col.id, None, 0)
    assert [x.name for x in svc.list_folders(col.id)] == ["C", "A", "B"]
    r = [svc.create_request(ApiRequest(collection_id=col.id, name=n)) for n in "xyz"]
    svc.move_request(r[0].id, col.id, None, 2)
    assert [x.name for x in svc.list_requests(col.id)] == ["y", "z", "x"]
    svc.move_request(r[1].id, col.id, f[0].id)
    assert [x.name for x in svc.list_requests(col.id, f[0].id)] == ["y"]


def test_reorder_collections(svc):
    cols = [svc.create_collection(n) for n in "ABC"]
    svc.move_collection(cols[0].id, 2)
    assert [c.name for c in svc.list_collections()] == ["B", "C", "A"]


def test_duplicate_collection_deep_copies(svc):
    col = svc.create_collection("Orig", "d")
    f1 = svc.create_folder(col.id, "F1")
    f2 = svc.create_folder(col.id, "F2", f1.id)
    svc.create_request(ApiRequest(collection_id=col.id, folder_id=f2.id, name="deep", url="u"))
    svc.create_request(ApiRequest(collection_id=col.id, name="top"))
    svc.create_collection("After")
    dup = svc.duplicate_collection(col.id)
    assert dup.name == "Orig Copy"
    assert [c.name for c in svc.list_collections()] == ["Orig", "Orig Copy", "After"]
    tree = {n.id: n for n in svc.build_tree()}[dup.id]
    assert [c.name for c in tree.children] == ["F1", "top"]
    assert tree.children[0].children[0].children[0].name == "deep"
    # Source untouched.
    assert len(svc.requests_in(col.id)) == 2


def test_duplicate_folder_and_request_placed_after_source(svc):
    col = svc.create_collection("C")
    a = svc.create_folder(col.id, "A")
    svc.create_folder(col.id, "B")
    svc.create_request(ApiRequest(collection_id=col.id, folder_id=a.id, name="r"))
    dup = svc.duplicate_folder(a.id)
    assert [f.name for f in svc.list_folders(col.id)] == ["A", "A Copy", "B"]
    assert [r.name for r in svc.list_requests(col.id, dup.id)] == ["r"]
    r1 = svc.create_request(ApiRequest(collection_id=col.id, name="one"))
    svc.create_request(ApiRequest(collection_id=col.id, name="two"))
    svc.duplicate_request(r1.id)
    assert [r.name for r in svc.list_requests(col.id)] == ["one", "one Copy", "two"]


def test_tree_order_and_search(svc):
    col = svc.create_collection("Shop")
    f = svc.create_folder(col.id, "Orders")
    svc.create_request(ApiRequest(collection_id=col.id, name="Root req"))
    svc.create_request(ApiRequest(collection_id=col.id, folder_id=f.id, name="List orders", url="/orders"))
    tree = svc.build_tree()
    assert [c.kind for c in tree[0].children] == ["folder", "request"]
    hits = svc.search("order")
    assert {(h.kind, h.name) for h in hits} == {("folder", "Orders"), ("request", "List orders")}
    labels = [(lbl, depth) for lbl, _, _, depth in svc.location_choices()]
    assert labels == [("Shop", 0), ("Orders", 1)]
