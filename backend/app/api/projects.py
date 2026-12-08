"""Project state import/export, relink check, and yt-dlp update endpoint (SPEC 3.3, 3.6, 7)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.config import SCHEMA_DIR
from app.jobs.manager import JobManager, get_job_manager
from app.positions import positions
from app.storage.project_store import (
    load_project_state,
    save_project_state,
    verify_relink_fingerprint,
)

router = APIRouter(prefix="/api", tags=["projects"])


class RelinkCheckRequest(BaseModel):
    expected_fingerprint: dict[str, Any]
    actual_fingerprint: dict[str, Any]


@router.get("/positions")
def get_positions_dict() -> dict[str, Any]:
    return {"positions": positions()}


@router.get("/projects/state")
def export_project_state(
    project_id: str = Query(...),
    mgr: JobManager = Depends(get_job_manager),
) -> dict[str, Any]:
    state = load_project_state(project_id, base_dir=mgr.base_dir)
    if state is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return state


@router.post("/projects/state")
def import_project_state(
    state: dict[str, Any],
    mgr: JobManager = Depends(get_job_manager),
) -> dict[str, Any]:
    with open(SCHEMA_DIR / "project_state.schema.json", encoding="utf-8") as f:
        schema = json.load(f)
    try:
        jsonschema.validate(instance=state, schema=schema)
    except jsonschema.ValidationError as exc:
        raise HTTPException(status_code=422, detail=f"Invalid project_state: {exc.message}") from exc

    path = save_project_state(state, base_dir=mgr.base_dir)
    return {"ok": True, "project_id": state["project_id"], "path": str(path), "state": state}


@router.post("/projects/relink-check")
def relink_check(req: RelinkCheckRequest) -> dict[str, Any]:
    return verify_relink_fingerprint(req.expected_fingerprint, req.actual_fingerprint)


@router.post("/tools/ytdlp-update")
def update_ytdlp() -> dict[str, Any]:
    from app.ingest.youtube_loader import update_yt_dlp

    return update_yt_dlp()
