"""Project state persistence, sha256 relink, and YouTube drift check (SPEC 3.6 & 6.3)."""
from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path
from typing import Any

from app.config import DATA_DIR, PITCH_L, PITCH_W, SCHEMA_VERSION


def project_dir(project_id: str, base_dir: Path | None = None) -> Path:
    root = base_dir or DATA_DIR
    d = root / "projects" / project_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def compute_sha256(file_path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            buf = f.read(chunk_size)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


def default_project_state(
    project_id: str | None = None,
    source_type: str = "local",
    youtube_meta: dict[str, Any] | None = None,
    local_meta: dict[str, Any] | None = None,
    dataset_name: str | None = None,
    fingerprint: dict[str, Any] | None = None,
    job_id: str | None = None,
) -> dict[str, Any]:
    pid = project_id or str(uuid.uuid4())
    fp = fingerprint or {"duration_sec": 0.0, "fps": 25.0, "width": 1920, "height": 1080, "sha256": None}
    return {
        "schema_version": SCHEMA_VERSION,
        "project_id": pid,
        "source": {
            "type": source_type,
            "youtube": youtube_meta,
            "local": local_meta,
            "dataset": dataset_name,
            "fingerprint": fp,
        },
        "pitch": {"length_m": PITCH_L, "width_m": PITCH_W},
        "periods": [{"period": 1, "start_sec": 0.0, "end_sec": float(fp.get("duration_sec", 0.0)), "home_attack_direction": "ltr"}],
        "calibration": {"keyframes": []},
        "teams": {
            "home": {"name": "Home", "color": "#22e1ff"},
            "away": {"name": "Away", "color": "#ff5d8f"},
        },
        "roster": [],
        "id_merges": [],
        "telestration_layers": [],
        "ui": {
            "board_overlays": ["avg_formation", "line_gaps"],
            "playback_rate": 1.0,
            "label_mode": "number",
        },
        "artifacts": {
            "tracks_dir": "tracks/",
            "metrics": "tactical_metrics.json",
            "job_id": job_id,
        },
    }


def save_project_state(state: dict[str, Any], base_dir: Path | None = None) -> Path:
    pid = state["project_id"]
    pdir = project_dir(pid, base_dir=base_dir)
    out = pdir / "project_state.json"
    with open(out, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    return out


def load_project_state(project_id: str, base_dir: Path | None = None) -> dict[str, Any] | None:
    p = project_dir(project_id, base_dir=base_dir) / "project_state.json"
    if not p.exists():
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save_metrics(project_id: str, metrics: dict[str, Any], base_dir: Path | None = None) -> Path:
    pdir = project_dir(project_id, base_dir=base_dir)
    out = pdir / "tactical_metrics.json"
    with open(out, "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)
    return out


def load_metrics(project_id: str, base_dir: Path | None = None) -> dict[str, Any] | None:
    p = project_dir(project_id, base_dir=base_dir) / "tactical_metrics.json"
    if not p.exists():
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def verify_relink_fingerprint(
    expected_fp: dict[str, Any],
    actual_fp: dict[str, Any],
) -> dict[str, Any]:
    """
    Check SPEC 3.6 relink rules:
    - Local file: sha256 match
    - YouTube re-download: warn if duration_sec differs by >= 0.1s or fps differs
    """
    warnings: list[str] = []
    sha_exp = expected_fp.get("sha256")
    sha_act = actual_fp.get("sha256")
    sha_match = (sha_exp == sha_act) if (sha_exp and sha_act) else None
    if sha_match is False:
        warnings.append("SHA-256 mismatch: selected local file differs from original video.")

    dur_diff = abs(float(expected_fp.get("duration_sec", 0.0)) - float(actual_fp.get("duration_sec", 0.0)))
    fps_diff = abs(float(expected_fp.get("fps", 0.0)) - float(actual_fp.get("fps", 0.0)))
    needs_offset = dur_diff >= 0.1 or fps_diff >= 0.1
    if needs_offset:
        warnings.append(
            f"Video fingerprint drift detected (duration diff={dur_diff:.2f}s, fps diff={fps_diff:.2f}). Offset calibration recommended."
        )
    return {
        "ok": (sha_match is not False) and not needs_offset,
        "sha256_match": sha_match,
        "duration_diff_sec": round(dur_diff, 3),
        "needs_offset_correction": needs_offset,
        "warnings": warnings,
    }
