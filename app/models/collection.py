from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Collection:
    id: int | None = None
    name: str = "New Collection"
    description: str = ""
    sort_order: int = 0
    created_at: str = ""
    updated_at: str = ""

    @classmethod
    def from_row(cls, row) -> "Collection":
        return cls(
            id=row["id"],
            name=row["name"],
            description=row["description"] or "",
            sort_order=row["sort_order"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )


@dataclass
class TreeNode:
    """A node of the sidebar tree (collection, folder or request)."""

    kind: str  # "collection" | "folder" | "request"
    id: int
    name: str
    collection_id: int
    parent_folder_id: int | None = None
    method: str = ""
    url: str = ""
    description: str = ""
    shared_role: str = ""  # owner/editor/viewer for shared collections
    children: list["TreeNode"] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.id}"
