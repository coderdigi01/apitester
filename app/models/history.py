from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


@dataclass
class HistoryEntry:
    id: int | None = None
    request_id: int | None = None
    method: str = "GET"
    url: str = ""
    request_data: dict[str, Any] | None = None
    response_status: int | None = None
    response_time: float | None = None
    response_size: int | None = None
    response_data: dict[str, Any] | None = None
    created_at: str = ""

    @classmethod
    def from_row(cls, row, include_response: bool = False) -> "HistoryEntry":
        def _load(raw):
            if not raw:
                return None
            try:
                return json.loads(raw)
            except ValueError:
                return None

        keys = row.keys()
        return cls(
            id=row["id"],
            request_id=row["request_id"],
            method=row["method"],
            url=row["url"],
            request_data=_load(row["request_data"]) if "request_data" in keys else None,
            response_status=row["response_status"],
            response_time=row["response_time"],
            response_size=row["response_size"],
            response_data=_load(row["response_data"]) if include_response and "response_data" in keys else None,
            created_at=row["created_at"],
        )
