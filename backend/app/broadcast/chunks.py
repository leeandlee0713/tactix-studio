"""tactix.broadcast/1 storage: <job>/broadcast/meta.json and chunk_XXXX.json.gz (gzip JSON, served as-is)."""
from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

SCHEMA = "tactix.broadcast/1"


def broadcast_dir(job_dir: Path) -> Path:
    d = job_dir / "broadcast"
    d.mkdir(parents=True, exist_ok=True)
    return d


def chunk_path(job_dir: Path, idx: int) -> Path:
    return broadcast_dir(job_dir) / f"chunk_{idx:04d}.json.gz"


def write_chunk(job_dir: Path, idx: int, t_start: float, t_end: float, frames: list[dict[str, Any]]) -> Path:
    payload = {"schema": SCHEMA, "chunk_idx": idx, "t_start": round(t_start, 3), "t_end": round(t_end, 3), "frames": frames}
    p = chunk_path(job_dir, idx)
    tmp = p.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=6) as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    tmp.replace(p)
    return p


def read_chunk(job_dir: Path, idx: int) -> dict[str, Any] | None:
    p = chunk_path(job_dir, idx)
    if not p.exists():
        return None
    with gzip.open(p, "rt", encoding="utf-8") as f:
        return json.load(f)


def write_meta(job_dir: Path, meta: dict[str, Any]) -> None:
    p = broadcast_dir(job_dir) / "meta.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"schema": SCHEMA, **meta}, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def read_meta(job_dir: Path) -> dict[str, Any] | None:
    p = broadcast_dir(job_dir) / "meta.json"
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))
