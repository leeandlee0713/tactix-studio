"""REST endpoints for jobs, tracks, calibration, recalculation, and video export (SPEC 7)."""
from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.jobs.manager import JobManager, get_job_manager
from app.storage.parquet_store import load_all_tracks_and_frames, query_tracks_range, write_all_chunks
from app.storage.project_store import load_project_state, project_dir, save_project_state

router = APIRouter(prefix="/api/jobs", tags=["jobs"])

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".webm"}
ALLOWED_MIMES = {"video/mp4", "video/quicktime", "video/x-matroska", "video/x-msvideo", "video/webm", "application/octet-stream"}
MAX_UPLOAD_BYTES = 4 * 1024 * 1024 * 1024  # 4 GB (SPEC 3.7)


class YoutubeJobRequest(BaseModel):
    url: str
    start_sec: float = 0.0
    end_sec: float = 300.0


class CalibrationRequest(BaseModel):
    t: float
    image_pts: list[list[float]]
    pitch_pts: list[list[float]]


class RecalculateRequest(BaseModel):
    id_merges: list[dict[str, Any]] | None = None
    roster: list[dict[str, Any]] | None = None
    periods: list[dict[str, Any]] | None = None
    teams: dict[str, Any] | None = None
    pitch: dict[str, Any] | None = None
    ui: dict[str, Any] | None = None


class ExportVideoRequest(BaseModel):
    layers: list[dict[str, Any]] | None = None
    fps: float | None = None
    output_name: str | None = None


@router.post("/upload")
async def upload_video(
    file: UploadFile = File(...),
    mgr: JobManager = Depends(get_job_manager),
) -> dict[str, Any]:
    filename = file.filename or "upload.mp4"
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"Unsupported video extension: {ext}")
    if file.content_type and file.content_type not in ALLOWED_MIMES:
        raise HTTPException(status_code=400, detail=f"Unsupported MIME type: {file.content_type}")

    upload_dir = mgr.base_dir / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest = upload_dir / f"{uuid.uuid4()}{ext}"

    total = 0
    with open(dest, "wb") as out:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_UPLOAD_BYTES:
                out.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="Upload exceeds 4GB limit")
            out.write(chunk)

    job = await mgr.start_local_video_job(dest, filename)
    return {"job_id": job.job_id, "project_id": job.project_id, "stage": job.stage}


@router.post("/youtube")
async def create_youtube_job(
    req: YoutubeJobRequest,
    mgr: JobManager = Depends(get_job_manager),
) -> dict[str, Any]:
    if not req.url.strip():
        raise HTTPException(status_code=400, detail="URL is required")
    if req.end_sec <= req.start_sec:
        raise HTTPException(status_code=400, detail="end_sec must be greater than start_sec")
    job = await mgr.start_youtube_job(req.url.strip(), req.start_sec, req.end_sec)
    return {"job_id": job.job_id, "project_id": job.project_id, "stage": job.stage}


@router.post("/demo")
def create_demo_job(
    formation: str = Query("4-4-2"),
    duration_sec: float = Query(30.0, ge=10.0, le=120.0),
    mgr: JobManager = Depends(get_job_manager),
) -> dict[str, Any]:
    """Load an instant synthetic match demo (Phase 0 without video)."""
    from tests.fixtures.synthetic.generator import FORMATIONS, generate_synthetic_match

    if formation not in FORMATIONS:
        raise HTTPException(status_code=400, detail=f"Unknown formation: {formation}")
    match = generate_synthetic_match(
        formation=formation,
        duration_sec=duration_sec,
        fps=10.0,
        occlusion_ratio=0.15,
        noise_m=0.8,
        seed=42,
    )
    job, metrics = mgr.create_dataset_job(
        match.tracks_df,
        match.frames_df,
        dataset_name=f"demo-{formation}",
        project_state_override={"periods": match.ground_truth["periods"]},
    )
    return {"job_id": job.job_id, "project_id": job.project_id, "stage": job.stage, "metrics": metrics}


@router.get("/{job_id}")
def get_job_status(job_id: str, mgr: JobManager = Depends(get_job_manager)) -> dict[str, Any]:
    job = mgr.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job.to_status_dict()


@router.delete("/{job_id}")
def cancel_job(job_id: str, mgr: JobManager = Depends(get_job_manager)) -> dict[str, Any]:
    if not mgr.cancel_job(job_id):
        raise HTTPException(status_code=404, detail="Job not found")
    return {"job_id": job_id, "stage": "cancelled"}


@router.get("/{job_id}/result")
def get_job_result(job_id: str, mgr: JobManager = Depends(get_job_manager)) -> dict[str, Any]:
    res = mgr.get_result(job_id)
    if not res:
        raise HTTPException(status_code=404, detail="Job not found")
    return res


@router.get("/{job_id}/tracks")
def get_job_tracks(
    job_id: str,
    from_sec: float | None = Query(None, alias="from"),
    to_sec: float | None = Query(None, alias="to"),
    mgr: JobManager = Depends(get_job_manager),
) -> dict[str, Any]:
    job = mgr.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    pdir = project_dir(job.project_id, base_dir=mgr.base_dir)
    rows = query_tracks_range(pdir, t_from=from_sec, t_to=to_sec)
    return {"job_id": job_id, "count": len(rows), "tracks": rows}


@router.post("/{job_id}/calibration")
def apply_calibration(
    job_id: str,
    req: CalibrationRequest,
    mgr: JobManager = Depends(get_job_manager),
) -> dict[str, Any]:
    if len(req.image_pts) < 4 or len(req.pitch_pts) < 4 or len(req.image_pts) != len(req.pitch_pts):
        raise HTTPException(status_code=400, detail="At least 4 matching image_pts and pitch_pts required")
    job = mgr.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    pdir = project_dir(job.project_id, base_dir=mgr.base_dir)
    state = load_project_state(job.project_id, base_dir=mgr.base_dir)
    if state is None:
        raise HTTPException(status_code=404, detail="Project state not found")

    kfs = [k for k in state["calibration"]["keyframes"] if abs(float(k["t"]) - req.t) > 1e-3]
    kfs.append({"t": float(req.t), "image_pts": req.image_pts, "pitch_pts": req.pitch_pts})
    kfs.sort(key=lambda k: k["t"])
    state["calibration"]["keyframes"] = kfs

    from app.vision.pitch_homography import reproject_tracks_with_keyframes

    tracks_df, frames_df = load_all_tracks_and_frames(pdir)
    if not tracks_df.empty:
        tracks_df, frames_df = reproject_tracks_with_keyframes(tracks_df, frames_df, kfs)
        write_all_chunks(pdir, tracks_df, frames_df)

    save_project_state(state, base_dir=mgr.base_dir)
    metrics = mgr.recalculate_job(job_id)
    return {"job_id": job_id, "keyframes": kfs, "metrics": metrics}


@router.post("/{job_id}/recalculate")
def recalculate_job(
    job_id: str,
    req: RecalculateRequest,
    mgr: JobManager = Depends(get_job_manager),
) -> dict[str, Any]:
    metrics = mgr.recalculate_job(job_id, patch=req.model_dump(exclude_none=True))
    if metrics is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"job_id": job_id, "metrics": metrics}


@router.post("/{job_id}/export-video")
def export_telestration_video(
    job_id: str,
    req: ExportVideoRequest,
    mgr: JobManager = Depends(get_job_manager),
) -> dict[str, Any]:
    job = mgr.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    pdir = project_dir(job.project_id, base_dir=mgr.base_dir)
    state = load_project_state(job.project_id, base_dir=mgr.base_dir)
    if state is None:
        raise HTTPException(status_code=404, detail="Project state not found")
    layers = req.layers if req.layers is not None else state.get("telestration_layers", [])
    tracks_df, frames_df = load_all_tracks_and_frames(pdir)

    from app.render.video_exporter import export_video_with_telestration

    out_name = req.output_name or "telestrated.mp4"
    out_path = pdir / "exports" / out_name
    result = export_video_with_telestration(
        video_path=job.video_path,
        tracks_df=tracks_df,
        frames_df=frames_df,
        layers=layers,
        output_path=out_path,
        fps=req.fps or float(state["source"]["fingerprint"].get("fps", 25.0) or 25.0),
    )
    return {
        "job_id": job_id,
        "output_path": str(out_path),
        "download_url": f"/api/jobs/{job_id}/export-video/{out_name}",
        **result,
    }


@router.get("/{job_id}/export-video/{filename}")
def download_exported_video(
    job_id: str,
    filename: str,
    mgr: JobManager = Depends(get_job_manager),
) -> FileResponse:
    job = mgr.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    safe_name = Path(filename).name
    p = project_dir(job.project_id, base_dir=mgr.base_dir) / "exports" / safe_name
    if not p.exists():
        raise HTTPException(status_code=404, detail="Exported file not found")
    return FileResponse(p, media_type="video/mp4", filename=safe_name)


@router.get("/{job_id}/video")
def get_job_source_video(job_id: str, mgr: JobManager = Depends(get_job_manager)) -> FileResponse:
    job = mgr.get_job(job_id)
    if not job or not job.video_path or not job.video_path.exists():
        raise HTTPException(status_code=404, detail="Source video not found")
    return FileResponse(job.video_path)


class TeamSetupRequest(BaseModel):
    home_key: str  # "team_a" | "team_b": which recognised shirt colour is 'our team'


def _team_setup_payload(state: dict[str, Any]) -> dict[str, Any]:
    ts = state.get("team_setup") or {}
    pal = ts.get("palette") or {}
    crops = (ts.get("colors") or {}).get("sample_crops_base64") or {}
    return {
        "ready": bool(pal),
        "home_key": ts.get("home_key"),
        "confirmed": bool(ts.get("confirmed")),
        "teams": [
            {"key": k, "hex": (pal.get(k) or {}).get("hex"), "share": (pal.get(k) or {}).get("share"), "thumbs": crops.get(k, [])}
            for k in ("team_a", "team_b")
            if k in pal
        ],
        "referee": {
            "hex": ((ts.get("colors") or {}).get("referee") or {}).get("hex"),
            "thumbs": crops.get("referee", []),
        },
        "roster_summary": ts.get("roster_summary"),
    }


@router.get("/{job_id}/preview-teams")
def preview_teams(job_id: str, mgr: JobManager = Depends(get_job_manager)) -> dict[str, Any]:
    """The two shirt colours recognised so far (with thumbnails) and the excluded referee colour.

    Available as soon as the first wide shots have been sampled (job stage "teams_ready"), while the
    analysis keeps running.
    """
    job = mgr.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    state = load_project_state(job.project_id, base_dir=mgr.base_dir)
    if state is None:
        raise HTTPException(status_code=404, detail="Project state not found")
    return {"job_id": job_id, **_team_setup_payload(state)}


@router.post("/{job_id}/team-setup")
def set_team_setup(job_id: str, req: TeamSetupRequest, mgr: JobManager = Depends(get_job_manager)) -> dict[str, Any]:
    """Make the chosen shirt colour 'our team' (home). Swaps home/away labels if needed and recomputes."""
    if req.home_key not in ("team_a", "team_b"):
        raise HTTPException(status_code=400, detail="home_key must be team_a or team_b")
    job = mgr.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    state = load_project_state(job.project_id, base_dir=mgr.base_dir)
    if state is None:
        raise HTTPException(status_code=404, detail="Project state not found")
    ts = state.setdefault("team_setup", {})
    current = ts.get("home_key") or "team_a"
    swap = current != req.home_key
    pdir = project_dir(job.project_id, base_dir=mgr.base_dir)
    if swap:
        tracks_df, frames_df = load_all_tracks_and_frames(pdir)
        if not tracks_df.empty:
            tm = tracks_df["team"].copy()
            tracks_df.loc[tm == "home", "team"] = "away"
            tracks_df.loc[tm == "away", "team"] = "home"
            if "visible_home" in frames_df.columns:
                frames_df[["visible_home", "visible_away"]] = frames_df[["visible_away", "visible_home"]].to_numpy()
            write_all_chunks(pdir, tracks_df, frames_df)
        # roster entries and merges are keyed by team: swap them too
        for r in state.get("roster", []):
            if r.get("team") in ("home", "away"):
                r["team"] = "away" if r["team"] == "home" else "home"
        for m in state.get("id_merges", []):
            if m.get("team") in ("home", "away"):
                m["team"] = "away" if m["team"] == "home" else "home"
        colors = ts.get("colors") or {}
        colors["home"], colors["away"] = colors.get("away"), colors.get("home")
        crops = colors.get("sample_crops_base64") or {}
        crops["home"], crops["away"] = crops.get("away", []), crops.get("home", [])
    ts["home_key"] = req.home_key
    ts["confirmed"] = True
    pal = ts.get("palette") or {}
    away_key = "team_b" if req.home_key == "team_a" else "team_a"
    for side, key in (("home", req.home_key), ("away", away_key)):
        hx = (pal.get(key) or {}).get("hex")
        if hx and state.get("teams", {}).get(side) is not None:
            state["teams"][side]["color"] = hx
    save_project_state(state, base_dir=mgr.base_dir)
    # Chosen while the video is still being analysed: the pipeline picks the choice up when it
    # assigns teams, so there is nothing to recalculate yet (partial tracks would only be overwritten).
    job_now = mgr.get_job(job_id)
    finished = job_now is None or job_now.stage in ("done", "needs_calibration")
    metrics = mgr.recalculate_job(job_id) if finished else None
    return {"job_id": job_id, "swapped": swap, **_team_setup_payload(state), "metrics": metrics}
