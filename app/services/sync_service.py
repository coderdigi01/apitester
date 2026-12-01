"""Synchronisation of shared collections with the sync server.

A shared collection travels as a *document*::

    {"name": str, "description": str,
     "folders":  {uuid: {"parent": uuid|None, "name", "description", "sort_order"}},
     "requests": {uuid: {"folder": uuid|None, "name", "description", "method", "url",
                         "headers", "query_params", "authorization", "body_type", "body",
                         "sort_order"}}}

Each local link remembers the last document both sides agreed on (*base*).
A sync merges ``base``, the local export and the server copy item-by-item
(three-way merge), pushes the result with optimistic concurrency (the server
rejects stale versions) and applies it locally – keeping local row ids so
open tabs stay attached.

The engine is split into a *network phase* (safe on a worker thread) and a
*finalize phase* that touches the local database and must run on the UI
thread, so edits made while the network call was in flight are not lost.
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from typing import Any

from app.core.database import Database, utcnow
from app.services.cloud_client import CloudClient, CloudConflict

EMPTY_DOCUMENT: dict[str, Any] = {"name": "", "description": "", "folders": {}, "requests": {}}
REQUEST_FIELDS = ("name", "description", "method", "url", "body_type", "body", "sort_order")


# ============================================================== documents
def export_document(db: Database, collection_id: int) -> dict[str, Any]:
    col = db.fetchone("SELECT * FROM collections WHERE id = ?", (collection_id,))
    if col is None:
        raise ValueError(f"Collection {collection_id} does not exist")
    folder_rows = db.fetchall("SELECT * FROM folders WHERE collection_id = ?", (collection_id,))
    folder_uuid = {r["id"]: r["uuid"] for r in folder_rows}
    folders = {
        r["uuid"]: {"parent": folder_uuid.get(r["parent_folder_id"]), "name": r["name"],
                    "description": r["description"] or "", "sort_order": r["sort_order"]}
        for r in folder_rows
    }
    requests = {}
    for r in db.fetchall("SELECT * FROM requests WHERE collection_id = ?", (collection_id,)):
        entry = {k: r[k] for k in REQUEST_FIELDS}
        entry["description"] = entry["description"] or ""
        entry["folder"] = folder_uuid.get(r["folder_id"])
        for key in ("headers", "query_params", "authorization"):
            try:
                entry[key] = json.loads(r[key] or "null")
            except ValueError:
                entry[key] = None
        requests[r["uuid"]] = entry
    return {"name": col["name"], "description": col["description"] or "", "folders": folders,
            "requests": requests}


def normalize(doc: dict[str, Any]) -> dict[str, Any]:
    """Repair structural problems: missing sections, orphans and folder cycles."""
    doc = copy.deepcopy(doc)
    doc.setdefault("name", "Shared Collection")
    doc.setdefault("description", "")
    folders = doc.setdefault("folders", {})
    requests = doc.setdefault("requests", {})
    for f in folders.values():
        if f.get("parent") not in folders:
            f["parent"] = None
    for key, f in folders.items():
        seen, walk = {key}, f.get("parent")
        while walk is not None:
            if walk in seen:          # cycle → detach this folder to the root
                f["parent"] = None
                break
            seen.add(walk)
            walk = folders[walk].get("parent")
    for r in requests.values():
        if r.get("folder") not in folders:
            r["folder"] = None
    return doc


def merge(base: dict, local: dict, remote: dict) -> dict:
    """Three-way merge. For every field/item: whoever changed it relative to
    ``base`` wins; if both changed, the local (current editor's) version wins,
    except that an edit always beats a deletion."""
    out: dict[str, Any] = {}
    for key in ("name", "description"):
        out[key] = local.get(key) if local.get(key) != base.get(key) else remote.get(key)
    for section in ("folders", "requests"):
        b, l, r = base.get(section, {}), local.get(section, {}), remote.get(section, {})
        merged = {}
        for item in set(b) | set(l) | set(r):
            bi, li, ri = b.get(item), l.get(item), r.get(item)
            local_changed, remote_changed = li != bi, ri != bi
            if local_changed and not remote_changed:
                value = li
            elif remote_changed and not local_changed:
                value = ri
            elif not local_changed:
                value = bi
            elif li is None:          # deleted here, edited there → keep the edit
                value = ri
            else:                     # edited here (deleted or edited there) → keep ours
                value = li
            if value is not None:
                merged[item] = copy.deepcopy(value)
        out[section] = merged
    return normalize(out)


def apply_document(db: Database, collection_id: int, doc: dict) -> set[int]:
    """Make the local collection equal to ``doc``. Returns ids of deleted requests."""
    doc = normalize(doc)
    now = utcnow()
    with db.transaction():
        db.execute("UPDATE collections SET name = ?, description = ?, updated_at = ? WHERE id = ?",
                   (doc["name"] or "Shared Collection", doc["description"], now, collection_id))
        folder_ids: dict[str, int] = {}
        for key, f in doc["folders"].items():
            row = db.fetchone("SELECT id FROM folders WHERE uuid = ?", (key,))
            if row:
                folder_ids[key] = row["id"]
                db.execute("UPDATE folders SET collection_id = ?, name = ?, description = ?, sort_order = ?, "
                           "updated_at = ? WHERE id = ?",
                           (collection_id, f["name"], f.get("description", ""), f.get("sort_order", 0), now,
                            row["id"]))
            else:
                folder_ids[key] = db.insert(
                    "INSERT INTO folders(collection_id, parent_folder_id, name, description, sort_order, uuid, "
                    "created_at, updated_at) VALUES (?, NULL, ?, ?, ?, ?, ?, ?)",
                    (collection_id, f["name"], f.get("description", ""), f.get("sort_order", 0), key, now, now))
        for key, f in doc["folders"].items():
            db.execute("UPDATE folders SET parent_folder_id = ? WHERE id = ?",
                       (folder_ids.get(f["parent"]) if f["parent"] else None, folder_ids[key]))

        for key, r in doc["requests"].items():
            values = (
                collection_id, folder_ids.get(r.get("folder")) if r.get("folder") else None,
                r.get("name") or "Untitled Request", r.get("description", ""), (r.get("method") or "GET").upper(),
                r.get("url", ""), json.dumps(r.get("headers") or []), json.dumps(r.get("query_params") or []),
                json.dumps(r.get("authorization") or {"type": "none"}), r.get("body_type") or "none",
                r.get("body") or "", r.get("sort_order", 0), now,
            )
            row = db.fetchone("SELECT id FROM requests WHERE uuid = ?", (key,))
            if row:
                db.execute("UPDATE requests SET collection_id = ?, folder_id = ?, name = ?, description = ?, "
                           "method = ?, url = ?, headers = ?, query_params = ?, authorization = ?, body_type = ?, "
                           "body = ?, sort_order = ?, updated_at = ? WHERE id = ?", (*values, row["id"]))
            else:
                db.insert("INSERT INTO requests(collection_id, folder_id, name, description, method, url, headers, "
                          "query_params, authorization, body_type, body, sort_order, updated_at, uuid) "
                          "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (*values, key))

        deleted = {row["id"] for row in db.fetchall(
            "SELECT id, uuid FROM requests WHERE collection_id = ?", (collection_id,))
            if row["uuid"] not in doc["requests"]}
        for request_id in deleted:
            db.execute("DELETE FROM requests WHERE id = ?", (request_id,))
        for row in db.fetchall("SELECT id, uuid FROM folders WHERE collection_id = ?", (collection_id,)):
            if row["uuid"] not in doc["folders"]:
                db.execute("DELETE FROM folders WHERE id = ?", (row["id"],))
    return deleted


def request_ids_by_uuid(db: Database, uuids: set[str]) -> set[int]:
    if not uuids:
        return set()
    marks = ",".join("?" * len(uuids))
    return {r["id"] for r in db.fetchall(f"SELECT id FROM requests WHERE uuid IN ({marks})", tuple(uuids))}


# ================================================================== links
@dataclass
class Link:
    collection_id: int
    remote_id: str
    role: str
    owner_email: str = ""
    remote_version: int = 0
    base_document: dict = field(default_factory=lambda: copy.deepcopy(EMPTY_DOCUMENT))
    last_synced_at: str | None = None


class LinkStore:
    def __init__(self, db: Database):
        self.db = db

    @staticmethod
    def _from_row(row) -> Link:
        return Link(row["collection_id"], row["remote_id"], row["role"], row["owner_email"],
                    row["remote_version"], json.loads(row["base_document"] or "{}"), row["last_synced_at"])

    def get(self, collection_id: int) -> Link | None:
        row = self.db.fetchone("SELECT * FROM cloud_links WHERE collection_id = ?", (collection_id,))
        return self._from_row(row) if row else None

    def by_remote(self, remote_id: str) -> Link | None:
        row = self.db.fetchone("SELECT * FROM cloud_links WHERE remote_id = ?", (remote_id,))
        return self._from_row(row) if row else None

    def all(self) -> list[Link]:
        return [self._from_row(r) for r in self.db.fetchall("SELECT * FROM cloud_links ORDER BY collection_id")]

    def save(self, link: Link) -> None:
        self.db.execute(
            "INSERT INTO cloud_links(collection_id, remote_id, role, owner_email, remote_version, base_document, "
            "last_synced_at) VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(collection_id) DO UPDATE SET "
            "remote_id = excluded.remote_id, role = excluded.role, owner_email = excluded.owner_email, "
            "remote_version = excluded.remote_version, base_document = excluded.base_document, "
            "last_synced_at = excluded.last_synced_at",
            (link.collection_id, link.remote_id, link.role, link.owner_email, link.remote_version,
             json.dumps(link.base_document), link.last_synced_at))

    def delete(self, collection_id: int) -> None:
        self.db.execute("DELETE FROM cloud_links WHERE collection_id = ?", (collection_id,))


# ================================================================= engine
@dataclass
class SyncResult:
    """Output of the network phase for one linked collection."""
    collection_id: int
    remote_id: str
    local_snapshot: dict | None = None
    merged: dict | None = None
    version: int = 0
    role: str = ""
    owner_email: str = ""
    removed: bool = False           # deleted on the server or access revoked
    name: str = ""


@dataclass
class SyncPlan:
    results: list[SyncResult] = field(default_factory=list)
    new_remote: list[dict] = field(default_factory=list)   # {"summary": ..., "document": ...}


@dataclass
class FinalizeReport:
    deleted_request_ids: set[int] = field(default_factory=set)
    changed_request_ids: set[int] = field(default_factory=set)
    added_collections: list[str] = field(default_factory=list)
    removed_collections: list[str] = field(default_factory=list)
    changed: bool = False


class SyncEngine:
    def __init__(self, db: Database, client: CloudClient):
        self.db = db
        self.client = client
        self.links = LinkStore(db)

    # -------------------------------------------------------------- network
    def run_network_phase(self) -> SyncPlan:
        summaries = {s["id"]: s for s in self.client.list_collections()}
        plan = SyncPlan()
        linked: set[str] = set()
        for link in self.links.all():
            linked.add(link.remote_id)
            summary = summaries.get(link.remote_id)
            if summary is None:
                plan.results.append(SyncResult(link.collection_id, link.remote_id, removed=True,
                                               name=link.base_document.get("name", "")))
                continue
            local = export_document(self.db, link.collection_id)
            plan.results.append(self._sync_one(link, local, summary))
        for remote_id, summary in summaries.items():
            if remote_id not in linked:
                data = self.client.get_collection(remote_id)
                plan.new_remote.append({"summary": summary, "document": data["document"],
                                        "version": data["version"]})
        return plan

    def _sync_one(self, link: Link, local: dict, summary: dict) -> SyncResult:
        base = normalize(link.base_document)
        role = summary["role"]
        owner = (summary.get("owner") or {}).get("email", "")
        if summary["version"] == link.remote_version:
            remote, version = base, link.remote_version
        else:
            data = self.client.get_collection(link.remote_id)
            remote, version = normalize(data["document"]), data["version"]
        if role == "viewer":
            merged = remote
        else:
            merged = merge(base, local, remote)
            for _attempt in range(5):
                if merged == remote:
                    break
                try:
                    version = self.client.update_collection(link.remote_id, merged, version)["version"]
                    break
                except CloudConflict as conflict:
                    remote, version = normalize(conflict.document), conflict.version
                    merged = merge(base, local, remote)
        return SyncResult(link.collection_id, link.remote_id, local, merged, version, role, owner)

    def upload(self, collection_id: int) -> Link:
        """Share a local collection: create it on the server and link it."""
        document = export_document(self.db, collection_id)
        summary = self.client.create_collection(document)
        link = Link(collection_id, summary["id"], "owner", (summary.get("owner") or {}).get("email", ""),
                    summary["version"], document, utcnow())
        self.links.save(link)
        return link

    # ------------------------------------------------------------- finalize
    def finalize(self, plan: SyncPlan) -> FinalizeReport:
        report = FinalizeReport()
        for result in plan.results:
            if self.links.get(result.collection_id) is None:
                continue  # unlinked meanwhile (left / deleted)
            if result.removed:
                self.links.delete(result.collection_id)   # keep the data as a local copy
                report.removed_collections.append(result.name)
                report.changed = True
                continue
            local_now = export_document(self.db, result.collection_id)
            final = result.merged
            if local_now != result.local_snapshot and result.role != "viewer":
                # Edits made while we were talking to the server win on top of the merge.
                final = merge(result.local_snapshot, local_now, result.merged)
            if final != local_now:
                report.deleted_request_ids |= apply_document(self.db, result.collection_id, final)
                changed = {k for k, v in final["requests"].items() if local_now["requests"].get(k) not in (None, v)}
                report.changed_request_ids |= request_ids_by_uuid(self.db, changed)
                report.changed = True
            self.links.save(Link(result.collection_id, result.remote_id, result.role, result.owner_email,
                                 result.version, result.merged, utcnow()))
        for item in plan.new_remote:
            summary = item["summary"]
            if self.links.by_remote(summary["id"]) is not None:
                continue
            collection_id = self.db.insert(
                "INSERT INTO collections(name, description, sort_order, created_at, updated_at) VALUES "
                "(?, '', (SELECT COALESCE(MAX(sort_order), -1) + 1 FROM collections), ?, ?)",
                (summary["name"], utcnow(), utcnow()))
            apply_document(self.db, collection_id, item["document"])
            self.links.save(Link(collection_id, summary["id"], summary["role"],
                                 (summary.get("owner") or {}).get("email", ""), item["version"],
                                 normalize(item["document"]), utcnow()))
            report.added_collections.append(summary["name"])
            report.changed = True
        return report

    def remove_local(self, collection_id: int) -> set[int]:
        """Delete a collection (and its link) from this computer only."""
        ids = {r["id"] for r in self.db.fetchall("SELECT id FROM requests WHERE collection_id = ?",
                                                 (collection_id,))}
        self.db.execute("DELETE FROM collections WHERE id = ?", (collection_id,))
        return ids
