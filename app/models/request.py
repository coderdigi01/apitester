"""API request model shared by the editor, persistence and HTTP layers."""
from __future__ import annotations

import copy
import json
from dataclasses import asdict, dataclass, field
from typing import Any

HTTP_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]
BODY_TYPES = ["none", "json", "raw", "form-data", "urlencoded", "binary"]
BODY_TYPE_LABELS = {
    "none": "None",
    "json": "JSON",
    "raw": "Raw Text",
    "form-data": "Form Data",
    "urlencoded": "URL Encoded",
    "binary": "Binary File",
}
AUTH_TYPES = ["none", "basic", "bearer", "apikey"]
AUTH_TYPE_LABELS = {
    "none": "No Auth",
    "basic": "Basic Auth",
    "bearer": "Bearer Token",
    "apikey": "API Key",
}


@dataclass
class KeyValue:
    key: str = ""
    value: str = ""
    enabled: bool = True
    description: str = ""
    type: str = "text"  # form-data rows may be "file"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "KeyValue":
        return cls(
            key=str(data.get("key", "") or ""),
            value=str(data.get("value", "") if data.get("value") is not None else ""),
            enabled=bool(data.get("enabled", not data.get("disabled", False))),
            description=str(data.get("description", "") or ""),
            type=str(data.get("type", "text") or "text"),
        )

    def is_blank(self) -> bool:
        return not self.key and not self.value


def kv_list_from_json(raw: str | list | None) -> list[KeyValue]:
    if raw is None or raw == "":
        return []
    data = json.loads(raw) if isinstance(raw, str) else raw
    return [KeyValue.from_dict(item) for item in data if isinstance(item, dict)]


def kv_list_to_json(items: list[KeyValue]) -> str:
    return json.dumps([asdict(i) for i in items if not i.is_blank()])


def default_auth() -> dict[str, Any]:
    return {"type": "none"}


@dataclass
class ApiRequest:
    id: int | None = None
    collection_id: int | None = None
    folder_id: int | None = None
    name: str = "Untitled Request"
    description: str = ""
    method: str = "GET"
    url: str = ""
    headers: list[KeyValue] = field(default_factory=list)
    query_params: list[KeyValue] = field(default_factory=list)
    authorization: dict[str, Any] = field(default_factory=default_auth)
    body_type: str = "none"
    # For json/raw: the text. For form-data/urlencoded: JSON list of KeyValue.
    # For binary: the file path.
    body: str = ""
    sort_order: int = 0
    created_at: str = ""
    updated_at: str = ""

    # ------------------------------------------------------------ conversions
    @classmethod
    def from_row(cls, row) -> "ApiRequest":
        try:
            auth = json.loads(row["authorization"] or "{}") or default_auth()
        except ValueError:
            auth = default_auth()
        return cls(
            id=row["id"],
            collection_id=row["collection_id"],
            folder_id=row["folder_id"],
            name=row["name"],
            description=row["description"] or "",
            method=row["method"],
            url=row["url"],
            headers=kv_list_from_json(row["headers"]),
            query_params=kv_list_from_json(row["query_params"]),
            authorization=auth,
            body_type=row["body_type"],
            body=row["body"] or "",
            sort_order=row["sort_order"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "collection_id": self.collection_id,
            "folder_id": self.folder_id,
            "name": self.name,
            "description": self.description,
            "method": self.method,
            "url": self.url,
            "headers": [asdict(h) for h in self.headers],
            "query_params": [asdict(p) for p in self.query_params],
            "authorization": copy.deepcopy(self.authorization),
            "body_type": self.body_type,
            "body": self.body,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ApiRequest":
        return cls(
            id=data.get("id"),
            collection_id=data.get("collection_id"),
            folder_id=data.get("folder_id"),
            name=data.get("name") or "Untitled Request",
            description=data.get("description") or "",
            method=(data.get("method") or "GET").upper(),
            url=data.get("url") or "",
            headers=kv_list_from_json(data.get("headers") or []),
            query_params=kv_list_from_json(data.get("query_params") or []),
            authorization=copy.deepcopy(data.get("authorization") or default_auth()),
            body_type=data.get("body_type") or "none",
            body=data.get("body") or "",
        )

    def copy(self) -> "ApiRequest":
        clone = ApiRequest.from_dict(self.to_dict())
        clone.sort_order = self.sort_order
        clone.created_at, clone.updated_at = self.created_at, self.updated_at
        return clone

    def content_signature(self) -> str:
        """Stable fingerprint of user-editable content (for dirty tracking)."""
        data = self.to_dict()
        for k in ("id", "collection_id", "folder_id"):
            data.pop(k, None)
        data["headers"] = [h for h in data["headers"] if h["key"] or h["value"]]
        data["query_params"] = [p for p in data["query_params"] if p["key"] or p["value"]]
        return json.dumps(data, sort_keys=True)

    # ---------------------------------------------------------- body helpers
    def body_fields(self) -> list[KeyValue]:
        if self.body_type in ("form-data", "urlencoded"):
            try:
                return kv_list_from_json(self.body or "[]")
            except ValueError:
                return []
        return []
