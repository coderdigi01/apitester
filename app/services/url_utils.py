"""Two-way synchronisation between the URL's query string and the Params table.

Values are kept verbatim (no percent-encoding/decoding) so that ``{{vars}}``
and already-encoded text survive round trips exactly as typed.
"""
from __future__ import annotations

from app.models.request import KeyValue


def split_url(url: str) -> tuple[str, str | None, str | None]:
    """Return ``(base, query, fragment)``; query/fragment are None if absent."""
    fragment = None
    if "#" in url:
        url, fragment = url.split("#", 1)
    if "?" in url:
        base, query = url.split("?", 1)
        return base, query, fragment
    return url, None, fragment


def parse_query(query: str | None) -> list[tuple[str, str]]:
    if not query:
        return []
    pairs = []
    for part in query.split("&"):
        if part == "":
            continue
        key, _, value = part.partition("=")
        pairs.append((key, value))
    return pairs


def build_query(params: list[KeyValue]) -> str:
    parts = []
    for p in params:
        if not p.enabled or (not p.key and not p.value):
            continue
        parts.append(f"{p.key}={p.value}" if p.value != "" else p.key)
    return "&".join(parts)


def url_with_params(url: str, params: list[KeyValue]) -> str:
    base, _query, fragment = split_url(url)
    query = build_query(params)
    out = base + (f"?{query}" if query else "")
    if fragment is not None:
        out += f"#{fragment}"
    return out


def params_from_url(url: str, existing: list[KeyValue]) -> list[KeyValue]:
    """Rebuild the params list after the URL was edited.

    Enabled rows are replaced in order by the URL's pairs, disabled rows keep
    their position (they are not represented in the URL), surplus pairs are
    appended and surplus enabled rows are dropped.
    """
    pairs = parse_query(split_url(url)[1])
    result: list[KeyValue] = []
    index = 0
    for row in existing:
        if not row.enabled:
            result.append(row)
            continue
        if index < len(pairs):
            key, value = pairs[index]
            result.append(KeyValue(key=key, value=value, enabled=True, description=row.description))
            index += 1
    for key, value in pairs[index:]:
        result.append(KeyValue(key=key, value=value, enabled=True))
    return result
