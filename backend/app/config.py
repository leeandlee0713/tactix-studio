"""Shared configuration and paths."""
from __future__ import annotations

import copy
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
SHARED_DIR = REPO_ROOT / "shared"
SCHEMA_DIR = SHARED_DIR / "schemas"
CONFIG_DIR = REPO_ROOT / "config"
DATA_DIR = Path(os.environ.get("TACTIX_DATA_DIR", REPO_ROOT / "data"))

SCHEMA_VERSION = "2.0.0"
PITCH_L = 105.0
PITCH_W = 68.0


@lru_cache(maxsize=1)
def _load_analytics_yaml() -> dict[str, Any]:
    with open(CONFIG_DIR / "analytics.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def analytics_config(overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return a deep copy of config/analytics.yaml merged with optional overrides."""
    cfg = copy.deepcopy(_load_analytics_yaml())
    if overrides:
        _deep_merge(cfg, overrides)
    return cfg


def _deep_merge(dst: dict, src: dict) -> None:
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _deep_merge(dst[k], v)
        else:
            dst[k] = v
