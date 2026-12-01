"""CRUD, tree building, ordering, moving and duplication for collections,
nested folders and saved requests."""
from __future__ import annotations

import json
from typing import Optional

from app.core.database import Database, get_db, utcnow
from app.models.collection import Collection, TreeNode
from app.models.folder import Folder
from app.models.request import ApiRequest, kv_list_to_json


class CollectionServiceError(Exception):
    pass


class CollectionService:
    def __init__(self, db: Database | None = None):
        self._db = db

    @property
    def db(self) -> Database:
        return self._db or get_db()

    # ============================================================ collections
    def list_collections(self) -> list[Collection]:
        rows = self.db.fetchall("SELECT * FROM collections ORDER BY sort_order, id")
        return [Collection.from_row(r) for r in rows]

    def get_collection(self, collection_id: int) -> Optional[Collection]:
        row = self.db.fetchone("SELECT * FROM collections WHERE id = ?", (collection_id,))
        return Collection.from_row(row) if row else None

    def create_collection(self, name: str, description: str = "") -> Collection:
        name = _clean_name(name, "New Collection")
        order = self.db.scalar("SELECT COALESCE(MAX(sort_order), -1) + 1 FROM collections")
        now = utcnow()
        new_id = self.db.insert(
            "INSERT INTO collections(name, description, sort_order, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (name, description or "", order, now, now),
        )
        return self.get_collection(new_id)  # type: ignore[return-value]

    def update_collection(self, collection_id: int, name: str | None = None,
                          description: str | None = None) -> Collection:
        current = self._require_collection(collection_id)
        self._check_writable(collection_id)
        self.db.execute(
            "UPDATE collections SET name = ?, description = ?, updated_at = ? WHERE id = ?",
            (
                _clean_name(name, current.name) if name is not None else current.name,
                description if description is not None else current.description,
                utcnow(),
                collection_id,
            ),
        )
        return self.get_collection(collection_id)  # type: ignore[return-value]

    def delete_collection(self, collection_id: int) -> None:
        self.db.execute("DELETE FROM collections WHERE id = ?", (collection_id,))

    def duplicate_collection(self, collection_id: int) -> Collection:
        source = self._require_collection(collection_id)
        with self.db.transaction():
            copy = self.create_collection(f"{source.name} Copy", source.description)
            self._copy_children(collection_id, None, copy.id, None)  # type: ignore[arg-type]
            # Place the duplicate directly after its source.
            self.move_collection(copy.id, self._collection_index(collection_id) + 1)  # type: ignore[arg-type]
        return self.get_collection(copy.id)  # type: ignore[return-value]

    def move_collection(self, collection_id: int, position: int) -> None:
        ids = [r["id"] for r in self.db.fetchall("SELECT id FROM collections ORDER BY sort_order, id")]
        self._reorder("collections", ids, collection_id, position)

    def _collection_index(self, collection_id: int) -> int:
        ids = [r["id"] for r in self.db.fetchall("SELECT id FROM collections ORDER BY sort_order, id")]
        return ids.index(collection_id) if collection_id in ids else len(ids)

    def shared_role(self, collection_id: int | None) -> str:
        """``owner``/``editor``/``viewer`` for shared collections, ``""`` for local ones."""
        if collection_id is None:
            return ""
        return self.db.scalar("SELECT role FROM cloud_links WHERE collection_id = ?", (collection_id,)) or ""

    def _check_writable(self, collection_id: int | None) -> None:
        if self.shared_role(collection_id) == "viewer":
            col = self.get_collection(collection_id)  # type: ignore[arg-type]
            raise CollectionServiceError(
                f"You have view-only access to \u201c{col.name if col else 'this collection'}\u201d. "
                "Ask the owner for edit access.")

    def _require_collection(self, collection_id: int) -> Collection:
        col = self.get_collection(collection_id)
        if col is None:
            raise CollectionServiceError(f"Collection {collection_id} does not exist")
        return col

    # ================================================================ folders
    def get_folder(self, folder_id: int) -> Optional[Folder]:
        row = self.db.fetchone("SELECT * FROM folders WHERE id = ?", (folder_id,))
        return Folder.from_row(row) if row else None

    def list_folders(self, collection_id: int, parent_folder_id: int | None = None) -> list[Folder]:
        rows = self.db.fetchall(
            "SELECT * FROM folders WHERE collection_id = ? AND parent_folder_id IS ? "
            "ORDER BY sort_order, id",
            (collection_id, parent_folder_id),
        )
        return [Folder.from_row(r) for r in rows]

    def create_folder(self, collection_id: int, name: str, parent_folder_id: int | None = None,
                      description: str = "") -> Folder:
        self._require_collection(collection_id)
        self._check_writable(collection_id)
        if parent_folder_id is not None:
            parent = self.get_folder(parent_folder_id)
            if parent is None or parent.collection_id != collection_id:
                raise CollectionServiceError("Parent folder does not belong to this collection")
        order = self.db.scalar(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM folders "
            "WHERE collection_id = ? AND parent_folder_id IS ?",
            (collection_id, parent_folder_id),
        )
        now = utcnow()
        new_id = self.db.insert(
            "INSERT INTO folders(collection_id, parent_folder_id, name, description, sort_order, "
            "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (collection_id, parent_folder_id, _clean_name(name, "New Folder"), description or "",
             order, now, now),
        )
        return self.get_folder(new_id)  # type: ignore[return-value]

    def update_folder(self, folder_id: int, name: str | None = None,
                      description: str | None = None) -> Folder:
        current = self.get_folder(folder_id)
        if current is None:
            raise CollectionServiceError(f"Folder {folder_id} does not exist")
        self._check_writable(current.collection_id)
        self.db.execute(
            "UPDATE folders SET name = ?, description = ?, updated_at = ? WHERE id = ?",
            (
                _clean_name(name, current.name) if name is not None else current.name,
                description if description is not None else current.description,
                utcnow(),
                folder_id,
            ),
        )
        return self.get_folder(folder_id)  # type: ignore[return-value]

    def delete_folder(self, folder_id: int) -> None:
        folder = self.get_folder(folder_id)
        if folder is not None:
            self._check_writable(folder.collection_id)
        self.db.execute("DELETE FROM folders WHERE id = ?", (folder_id,))

    def descendant_folder_ids(self, folder_id: int) -> list[int]:
        rows = self.db.fetchall(
            # UNION (not UNION ALL) also terminates on a corrupted parent cycle.
            "WITH RECURSIVE sub(id) AS (SELECT id FROM folders WHERE id = ? "
            "UNION SELECT f.id FROM folders f JOIN sub ON f.parent_folder_id = sub.id) "
            "SELECT id FROM sub",
            (folder_id,),
        )
        return [r["id"] for r in rows]

    def move_folder(self, folder_id: int, collection_id: int, parent_folder_id: int | None,
                    position: int | None = None) -> Folder:
        """Move a folder (and its whole subtree) under a new parent.

        ``position`` is the index among the destination's sibling folders;
        ``None`` appends at the end.
        """
        folder = self.get_folder(folder_id)
        if folder is None:
            raise CollectionServiceError(f"Folder {folder_id} does not exist")
        self._require_collection(collection_id)
        self._check_writable(folder.collection_id)
        self._check_writable(collection_id)
        subtree = self.descendant_folder_ids(folder_id)
        if parent_folder_id is not None:
            if parent_folder_id in subtree:
                raise CollectionServiceError("A folder cannot be moved into itself or its subfolders")
            parent = self.get_folder(parent_folder_id)
            if parent is None or parent.collection_id != collection_id:
                raise CollectionServiceError("Destination folder does not belong to the collection")

        with self.db.transaction():
            if folder.collection_id != collection_id:
                marks = ",".join("?" * len(subtree))
                self.db.execute(f"UPDATE folders SET collection_id = ? WHERE id IN ({marks})",
                                (collection_id, *subtree))
                self.db.execute(f"UPDATE requests SET collection_id = ? WHERE folder_id IN ({marks})",
                                (collection_id, *subtree))
            self.db.execute(
                "UPDATE folders SET parent_folder_id = ?, updated_at = ? WHERE id = ?",
                (parent_folder_id, utcnow(), folder_id),
            )
            siblings = [r["id"] for r in self.db.fetchall(
                "SELECT id FROM folders WHERE collection_id = ? AND parent_folder_id IS ? "
                "ORDER BY sort_order, id", (collection_id, parent_folder_id))]
            self._reorder("folders", siblings, folder_id, position)
        return self.get_folder(folder_id)  # type: ignore[return-value]

    def duplicate_folder(self, folder_id: int) -> Folder:
        source = self.get_folder(folder_id)
        if source is None:
            raise CollectionServiceError(f"Folder {folder_id} does not exist")
        with self.db.transaction():
            copy = self.create_folder(source.collection_id, f"{source.name} Copy",
                                      source.parent_folder_id, source.description)
            self._copy_children(source.collection_id, folder_id, source.collection_id, copy.id)
            siblings = [f.id for f in self.list_folders(source.collection_id, source.parent_folder_id)]
            self._reorder("folders", siblings, copy.id, siblings.index(folder_id) + 1)  # type: ignore[arg-type]
        return self.get_folder(copy.id)  # type: ignore[return-value]

    def folder_path(self, folder_id: int | None) -> list[Folder]:
        """Ancestors from the collection root down to ``folder_id``."""
        path: list[Folder] = []
        seen: set[int] = set()
        while folder_id is not None and folder_id not in seen:
            seen.add(folder_id)
            folder = self.get_folder(folder_id)
            if folder is None:
                break
            path.append(folder)
            folder_id = folder.parent_folder_id
        return list(reversed(path))

    # =============================================================== requests
    def get_request(self, request_id: int) -> Optional[ApiRequest]:
        row = self.db.fetchone("SELECT * FROM requests WHERE id = ?", (request_id,))
        return ApiRequest.from_row(row) if row else None

    def list_requests(self, collection_id: int, folder_id: int | None = None) -> list[ApiRequest]:
        rows = self.db.fetchall(
            "SELECT * FROM requests WHERE collection_id = ? AND folder_id IS ? ORDER BY sort_order, id",
            (collection_id, folder_id),
        )
        return [ApiRequest.from_row(r) for r in rows]

    def create_request(self, request: ApiRequest) -> ApiRequest:
        if request.collection_id is None:
            raise CollectionServiceError("A request must belong to a collection")
        self._require_collection(request.collection_id)
        self._check_writable(request.collection_id)
        if request.folder_id is not None:
            folder = self.get_folder(request.folder_id)
            if folder is None or folder.collection_id != request.collection_id:
                raise CollectionServiceError("Folder does not belong to the collection")
        order = self.db.scalar(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM requests "
            "WHERE collection_id = ? AND folder_id IS ?",
            (request.collection_id, request.folder_id),
        )
        now = utcnow()
        new_id = self.db.insert(
            "INSERT INTO requests(collection_id, folder_id, name, description, method, url, headers, "
            "query_params, authorization, body_type, body, sort_order, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                request.collection_id, request.folder_id,
                _clean_name(request.name, "Untitled Request"), request.description,
                request.method.upper(), request.url,
                kv_list_to_json(request.headers), kv_list_to_json(request.query_params),
                json.dumps(request.authorization), request.body_type, request.body,
                order, now, now,
            ),
        )
        return self.get_request(new_id)  # type: ignore[return-value]

    def update_request(self, request: ApiRequest) -> ApiRequest:
        existing = self.get_request(request.id) if request.id is not None else None
        if existing is None:
            raise CollectionServiceError("Request does not exist")
        self._check_writable(existing.collection_id)
        self.db.execute(
            "UPDATE requests SET name = ?, description = ?, method = ?, url = ?, headers = ?, "
            "query_params = ?, authorization = ?, body_type = ?, body = ?, updated_at = ? "
            "WHERE id = ?",
            (
                _clean_name(request.name, "Untitled Request"), request.description,
                request.method.upper(), request.url,
                kv_list_to_json(request.headers), kv_list_to_json(request.query_params),
                json.dumps(request.authorization), request.body_type, request.body,
                utcnow(), request.id,
            ),
        )
        return self.get_request(request.id)  # type: ignore[return-value]

    def rename_request(self, request_id: int, name: str) -> ApiRequest:
        existing = self.get_request(request_id)
        if existing is not None:
            self._check_writable(existing.collection_id)
        self.db.execute("UPDATE requests SET name = ?, updated_at = ? WHERE id = ?",
                        (_clean_name(name, "Untitled Request"), utcnow(), request_id))
        return self.get_request(request_id)  # type: ignore[return-value]

    def delete_request(self, request_id: int) -> None:
        existing = self.get_request(request_id)
        if existing is not None:
            self._check_writable(existing.collection_id)
        self.db.execute("DELETE FROM requests WHERE id = ?", (request_id,))

    def duplicate_request(self, request_id: int) -> ApiRequest:
        source = self.get_request(request_id)
        if source is None:
            raise CollectionServiceError("Request does not exist")
        clone = source.copy()
        clone.id = None
        clone.name = f"{source.name} Copy"
        with self.db.transaction():
            created = self.create_request(clone)
            siblings = [r.id for r in self.list_requests(source.collection_id, source.folder_id)]  # type: ignore[arg-type]
            self._reorder("requests", siblings, created.id, siblings.index(request_id) + 1)  # type: ignore[arg-type]
        return self.get_request(created.id)  # type: ignore[return-value]

    def move_request(self, request_id: int, collection_id: int, folder_id: int | None,
                     position: int | None = None) -> ApiRequest:
        req = self.get_request(request_id)
        if req is None:
            raise CollectionServiceError("Request does not exist")
        self._require_collection(collection_id)
        self._check_writable(req.collection_id)
        self._check_writable(collection_id)
        if folder_id is not None:
            folder = self.get_folder(folder_id)
            if folder is None or folder.collection_id != collection_id:
                raise CollectionServiceError("Destination folder does not belong to the collection")
        with self.db.transaction():
            self.db.execute(
                "UPDATE requests SET collection_id = ?, folder_id = ?, updated_at = ? WHERE id = ?",
                (collection_id, folder_id, utcnow(), request_id),
            )
            siblings = [r["id"] for r in self.db.fetchall(
                "SELECT id FROM requests WHERE collection_id = ? AND folder_id IS ? "
                "ORDER BY sort_order, id", (collection_id, folder_id))]
            self._reorder("requests", siblings, request_id, position)
        return self.get_request(request_id)  # type: ignore[return-value]

    def requests_in(self, collection_id: int, folder_id: int | None = None) -> list[ApiRequest]:
        """All requests under a collection/folder, depth-first in display order."""
        result: list[ApiRequest] = []

        def walk(fid: int | None) -> None:
            for sub in self.list_folders(collection_id, fid):
                walk(sub.id)
            result.extend(self.list_requests(collection_id, fid))

        # Display order shows folders before requests at every level.
        walk(folder_id)
        return result

    # =================================================================== tree
    def build_tree(self) -> list[TreeNode]:
        """Whole sidebar tree in three queries."""
        collections = self.list_collections()
        folder_rows = self.db.fetchall("SELECT * FROM folders ORDER BY sort_order, id")
        request_rows = self.db.fetchall(
            "SELECT id, collection_id, folder_id, name, method, url, description "
            "FROM requests ORDER BY sort_order, id")

        roles = {r["collection_id"]: r["role"] for r in self.db.fetchall(
            "SELECT collection_id, role FROM cloud_links")}
        folder_nodes: dict[int, TreeNode] = {}
        roots: dict[int, TreeNode] = {}
        for col in collections:
            roots[col.id] = TreeNode("collection", col.id, col.name, col.id,  # type: ignore[arg-type]
                                     description=col.description, shared_role=roles.get(col.id, ""))
        for row in folder_rows:
            folder_nodes[row["id"]] = TreeNode("folder", row["id"], row["name"], row["collection_id"],
                                               row["parent_folder_id"], description=row["description"])
        for node in folder_nodes.values():
            parent = folder_nodes.get(node.parent_folder_id) if node.parent_folder_id else roots.get(node.collection_id)
            if parent is not None:
                parent.children.append(node)
        for row in request_rows:
            node = TreeNode("request", row["id"], row["name"], row["collection_id"], row["folder_id"],
                            method=row["method"], url=row["url"], description=row["description"])
            parent = folder_nodes.get(row["folder_id"]) if row["folder_id"] else roots.get(row["collection_id"])
            if parent is not None:
                parent.children.append(node)
        return [roots[c.id] for c in collections]  # type: ignore[index]

    def location_choices(self) -> list[tuple[str, int, int | None, int]]:
        """Flattened (label, collection_id, folder_id, depth) for save dialogs."""
        out: list[tuple[str, int, int | None, int]] = []

        def walk(node: TreeNode, depth: int) -> None:
            if node.kind == "collection":
                out.append((node.name, node.collection_id, None, depth))
            elif node.kind == "folder":
                out.append((node.name, node.collection_id, node.id, depth))
            else:
                return
            for child in node.children:
                walk(child, depth + 1)

        for root in self.build_tree():
            walk(root, 0)
        return out

    # ================================================================= search
    def search(self, query: str, limit: int = 50) -> list[TreeNode]:
        like = f"%{query.strip()}%"
        out: list[TreeNode] = []
        for row in self.db.fetchall(
                "SELECT * FROM collections WHERE name LIKE ? OR description LIKE ? ORDER BY name LIMIT ?",
                (like, like, limit)):
            out.append(TreeNode("collection", row["id"], row["name"], row["id"], description=row["description"]))
        for row in self.db.fetchall(
                "SELECT * FROM folders WHERE name LIKE ? OR description LIKE ? ORDER BY name LIMIT ?",
                (like, like, limit)):
            out.append(TreeNode("folder", row["id"], row["name"], row["collection_id"], row["parent_folder_id"],
                                description=row["description"]))
        for row in self.db.fetchall(
                "SELECT id, collection_id, folder_id, name, method, url, description FROM requests "
                "WHERE name LIKE ? OR url LIKE ? OR description LIKE ? ORDER BY name LIMIT ?",
                (like, like, like, limit)):
            out.append(TreeNode("request", row["id"], row["name"], row["collection_id"], row["folder_id"],
                                method=row["method"], url=row["url"], description=row["description"]))
        return out

    # ================================================================ helpers
    def _reorder(self, table: str, sibling_ids: list[int], item_id: int, position: int | None) -> None:
        ids = [i for i in sibling_ids if i != item_id]
        if position is None or position > len(ids):
            position = len(ids)
        ids.insert(max(0, position), item_id)
        self.db.executemany(f"UPDATE {table} SET sort_order = ? WHERE id = ?",
                            [(index, i) for index, i in enumerate(ids)])

    def _copy_children(self, src_collection: int, src_folder: int | None,
                       dst_collection: int, dst_folder: int | None) -> None:
        for folder in self.list_folders(src_collection, src_folder):
            new_folder = self.create_folder(dst_collection, folder.name, dst_folder, folder.description)
            self._copy_children(src_collection, folder.id, dst_collection, new_folder.id)
        for req in self.list_requests(src_collection, src_folder):
            clone = req.copy()
            clone.id, clone.collection_id, clone.folder_id = None, dst_collection, dst_folder
            self.create_request(clone)


def _clean_name(name: str | None, fallback: str) -> str:
    name = (name or "").strip()
    return name or fallback
