"""Broadcast (90-minute) job API: analyze, status, meta, chunks. Cancel = DELETE /api/jobs/{id} (jobs.py)."""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from app.broadcast.chunks import chunk_path, read_meta
from app.broadcast.imputation import FORMATION_SLOTS
from app.broadcast.pipeline import BroadcastOptions
from app.jobs.manager import JobManager, get_job_manager
from app.storage.project_store import project_dir

router = APIRouter(prefix="/api/jobs", tags=["broadcast"])

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".ts"}
MAX_UPLOAD_BYTES = 8 * 1024 * 1024 * 1024  # a 90-minute 1080p broadcast can pass 4 GB


@router.post("/analyze")
async def analyze(
    file: UploadFile | None = File(None),
    youtube_url: str | None = Form(None),
    mode: str = Form("broadcast_90m"),
    sample_fps: float = Form(5.0),
    chunk_sec: float = Form(300.0),
    home_formation: str = Form("4-3-3"),
    away_formation: str = Form("4-3-3"),
    home_key: str | None = Form(None),
    second_half_start: float | None = Form(None),
    start_sec: float = Form(0.0),
    end_sec: float | None = Form(None),
    mgr: JobManager = Depends(get_job_manager),
) -> dict[str, Any]:
    if mode not in ("broadcast_90m", "tactical_cam"):
        raise HTTPException(400, "mode must be broadcast_90m or tactical_cam")
    if not (1.0 <= sample_fps <= 10.0):
        raise HTTPException(400, "sample_fps must be between 1 and 10")
    if not (60.0 <= chunk_sec <= 600.0):
        raise HTTPException(400, "chunk_sec must be between 60 and 600")
    for f in (home_formation, away_formation):
        if f not in FORMATION_SLOTS:
            raise HTTPException(400, f"unknown formation {f}; one of {sorted(FORMATION_SLOTS)}")
    if (file is None) == (not youtube_url):
        raise HTTPException(400, "send either a video file or youtube_url")
    opts = BroadcastOptions(
        mode=mode,
        sample_fps=sample_fps,
        chunk_sec=chunk_sec,
        home_formation=home_formation,
        away_formation=away_formation,
        home_key=home_key if home_key in ("team_a", "team_b") else None,
        second_half_start=second_half_start,
        title=(file.filename if file else youtube_url),
    )
    if youtube_url:
        job = await mgr.start_broadcast_job(opts, url=youtube_url.strip(), start_sec=start_sec, end_sec=end_sec)
        return {"job_id": job.job_id, "project_id": job.project_id, "stage": job.stage}

    assert file is not None
    ext = Path(file.filename or "upload.mp4").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, f"Unsupported video extension: {ext}")
    upload_dir = mgr.base_dir / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest = upload_dir / f"{uuid.uuid4()}{ext}"
    total = 0
    with open(dest, "wb") as out:
        while chunk := await file.read(4 * 1024 * 1024):
            total += len(chunk)
            if total > MAX_UPLOAD_BYTES:
                out.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(413, "Upload exceeds 8GB limit")
            out.write(chunk)
    job = await mgr.start_broadcast_job(opts, video_path=dest)
    return {"job_id": job.job_id, "project_id": job.project_id, "stage": job.stage}


def _job_dir(job_id: str, mgr: JobManager) -> Path:
    job = mgr.get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return project_dir(job.project_id, base_dir=mgr.base_dir)


@router.get("/{job_id}/status")
def status(job_id: str, mgr: JobManager = Depends(get_job_manager)) -> dict[str, Any]:
    job = mgr.get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    meta = read_meta(project_dir(job.project_id, base_dir=mgr.base_dir)) or {}
    return {
        **job.to_status_dict(),
        "chunks_ready": meta.get("chunks_ready", 0),
        "n_chunks": meta.get("n_chunks"),
        "completed_chunks": list(range(meta.get("chunks_ready", 0))),
    }


@router.get("/{job_id}/meta")
def meta(job_id: str, mgr: JobManager = Depends(get_job_manager)) -> dict[str, Any]:
    m = read_meta(_job_dir(job_id, mgr))
    if m is None:
        raise HTTPException(409, "아직 화면 종류를 나누는 중이에요")
    return m


@router.get("/{job_id}/chunks/{idx}")
def chunk(job_id: str, idx: int, mgr: JobManager = Depends(get_job_manager)):
    p = chunk_path(_job_dir(job_id, mgr), idx)
    if not p.exists():
        return JSONResponse({"detail": "chunk not ready", "chunk_idx": idx}, status_code=425)
    # stored gzip JSON, sent as-is: the browser decompresses it (Content-Encoding)
    return FileResponse(p, media_type="application/json", headers={"Content-Encoding": "gzip", "Cache-Control": "public, max-age=3600"})
