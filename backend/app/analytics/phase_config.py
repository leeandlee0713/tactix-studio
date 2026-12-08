"""PHASE_CONFIG: fixed thresholds of the v3 tactical engine (metres and seconds, FPS independent).

The values live in shared/phase_config.json so the browser engine reads exactly the same numbers.
"""
from __future__ import annotations

import json
from typing import Any

from app.config import SHARED_DIR


def _load() -> dict[str, Any]:
    with open(SHARED_DIR / "phase_config.json", encoding="utf-8") as f:
        raw = json.load(f)
    cfg = {k: v for k, v in raw.items() if not k.startswith("_")}
    for k in ("settled_width_range_m", "settled_length_range_m"):
        cfg[k] = tuple(cfg[k])
    return cfg


PHASE_CONFIG: dict[str, Any] = _load()


def phase_config(overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = dict(PHASE_CONFIG)
    if overrides:
        cfg.update(overrides)
    return cfg
