from __future__ import annotations

import re


def normalize_name(name: str) -> str:
    value = name.strip()
    value = re.sub(r"\s+", " ", value)
    value = value.replace("_", " ")
    return value


def canonicalize_entity(name: str, aliases: list[str] | None = None) -> str:
    base = normalize_name(name)
    if aliases:
        alias_map = {normalize_name(a).lower(): base for a in aliases}
        return alias_map.get(base.lower(), base)
    return base
