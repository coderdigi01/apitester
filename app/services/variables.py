"""``{{variable}}`` substitution helpers (environments plug values in later)."""
from __future__ import annotations

import re
from typing import Iterable, Mapping

VARIABLE_RE = re.compile(r"\{\{\s*([^{}\s]+?)\s*\}\}")


def substitute(text: str, variables: Mapping[str, str], max_depth: int = 5) -> str:
    """Replace ``{{name}}`` placeholders; unknown names are left untouched.
    Values may reference other variables (resolved up to ``max_depth`` levels)."""
    if not text or "{{" not in text:
        return text
    for _ in range(max_depth):
        new = VARIABLE_RE.sub(lambda m: str(variables.get(m.group(1), m.group(0))), text)
        if new == text:
            break
        text = new
    return text


def find_variables(text: str) -> list[str]:
    return VARIABLE_RE.findall(text or "")


def unresolved(texts: Iterable[str], variables: Mapping[str, str]) -> list[str]:
    missing: list[str] = []
    for text in texts:
        for name in find_variables(substitute(text, variables)):
            if name not in missing:
                missing.append(name)
    return missing
