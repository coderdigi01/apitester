from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Folder:
    id: int | None = None
    collection_id: int = 0
    parent_folder_id: int | None = None
    name: str = "New Folder"
    description: str = ""
    sort_order: int = 0
    created_at: str = ""
    updated_at: str = ""

    @classmethod
    def from_row(cls, row) -> "Folder":
        return cls(
            id=row["id"],
            collection_id=row["collection_id"],
            parent_folder_id=row["parent_folder_id"],
            name=row["name"],
            description=row["description"] or "",
            sort_order=row["sort_order"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
