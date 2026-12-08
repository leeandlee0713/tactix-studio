"""Position abbreviation ↔ Korean dictionary (shared/positions.json)."""
from __future__ import annotations

import json
from functools import lru_cache

from app.config import SHARED_DIR


@lru_cache(maxsize=1)
def positions() -> dict[str, dict]:
    with open(SHARED_DIR / "positions.json", encoding="utf-8") as f:
        return json.load(f)["positions"]


def position_ko(abbr: str | None) -> str:
    if not abbr:
        return ""
    entry = positions().get(abbr)
    return entry["ko"] if entry else abbr
