"""Job manager: pipeline orchestration, stage progress, WebSocket broadcast, cancellation (SPEC 7)."""
from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.analytics.engine import compute_tactical_metrics
from app.config import DATA_DIR
from app.storage.parquet_store import load_all_tracks_and_frames, write_all_chunks
from app.storage.project_store import (
    compute_sha256,
    default_project_state,
    load_metrics,
    load_project_state,
    project_dir,
    save_metrics,
    save_project_state,
)

STAGES = [
    "downloading",
    "decoding",
    "scene_cut",
    "homography",
    "detection",
    "tracking",
    "team_classification",
    "analytics",
    "done",
]


@dataclass
class JobRecord:
    job_id: str
    project_id: str
    stage: str = "decoding"
    progress: float = 0.0
    chunk: int = 0
    chunks_total: int = 1
    eta_sec: int = 0
    message: str = ""
    needs_calibration_at: list[float] = field(default_factory=list)
    cancelled: bool = False
    error: str | None = None
    video_path: Path | None = None
    task: asyncio.Task | None = None
    subscribers: set[asyncio.Queue] = field(default_factory=set)

    def to_status_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "project_id": self.project_id,
            "stage": self.stage,
            "progress": round(float(self.progress), 4),
            "chunk": self.chunk,
            "chunks_total": self.chunks_total,
            "eta_sec": self.eta_sec,
            "message": self.message,
            "needs_calibration_at": self.needs_calibration_at,
            "error": self.error,
        }


class JobManager:
    def __init__(self, base_dir: Path | None = None) -> None:
        self.base_dir = base_dir or DATA_DIR
        self.jobs: dict[str, JobRecord] = {}
        self.project_to_job: dict[str, str] = {}

    def _index_path(self) -> Path:
        p = self.base_dir / "jobs_index.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def _persist_index(self) -> None:
        data = {
            jid: {
                "job_id": j.job_id,
                "project_id": j.project_id,
                "stage": j.stage,
                "progress": j.progress,
                "chunk": j.chunk,
                "chunks_total": j.chunks_total,
                "message": j.message,
                "video_path": str(j.video_path) if j.video_path else None,
            }
            for jid, j in self.jobs.items()
        }
        with open(self._index_path(), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def get_job(self, job_id: str) -> JobRecord | None:
        if job_id in self.jobs:
            return self.jobs[job_id]
        # Lazy reload from disk index if restarted
        idx_path = self._index_path()
        if idx_path.exists():
            with open(idx_path, encoding="utf-8") as f:
                raw = json.load(f)
            if job_id in raw:
                r = raw[job_id]
                rec = JobRecord(
                    job_id=r["job_id"],
                    project_id=r["project_id"],
                    stage=r["stage"],
                    progress=r["progress"],
                    chunk=r.get("chunk", 1),
                    chunks_total=r.get("chunks_total", 1),
                    message=r.get("message", ""),
                    video_path=Path(r["video_path"]) if r.get("video_path") else None,
                )
                self.jobs[job_id] = rec
                self.project_to_job[rec.project_id] = job_id
                return rec
        return None

    async def emit(self, job: JobRecord, **updates: Any) -> None:
        for k, v in updates.items():
            setattr(job, k, v)
        payload = {
            "stage": job.stage,
            "progress": round(float(job.progress), 4),
            "chunk": job.chunk,
            "chunks_total": job.chunks_total,
            "eta_sec": job.eta_sec,
            "message": job.message,
        }
        if job.needs_calibration_at:
            payload["needs_calibration_at"] = job.needs_calibration_at
        for q in list(job.subscribers):
            await q.put(payload)
        self._persist_index()

    def subscribe(self, job_id: str) -> asyncio.Queue | None:
        job = self.get_job(job_id)
        if not job:
            return None
        q: asyncio.Queue = asyncio.Queue()
        job.subscribers.add(q)
        return q

    def unsubscribe(self, job_id: str, q: asyncio.Queue) -> None:
        job = self.jobs.get(job_id)
        if job and q in job.subscribers:
            job.subscribers.remove(q)

    def cancel_job(self, job_id: str) -> bool:
        job = self.get_job(job_id)
        if not job:
            return False
        job.cancelled = True
        job.stage = "cancelled"
        job.message = "Job cancelled by user"
        if job.task and not job.task.done():
            job.task.cancel()
        self._persist_index()
        return True

    async def start_local_video_job(self, video_path: Path, filename: str) -> JobRecord:
        job_id = str(uuid.uuid4())
        project_id = str(uuid.uuid4())
        sha = compute_sha256(video_path)
        state = default_project_state(
            project_id=project_id,
            source_type="local",
            local_meta={"filename": filename, "path_hint": str(video_path)},
            fingerprint={"duration_sec": 0.0, "fps": 25.0, "width": 1920, "height": 1080, "sha256": sha},
            job_id=job_id,
        )
        save_project_state(state, base_dir=self.base_dir)
        job = JobRecord(job_id=job_id, project_id=project_id, stage="decoding", video_path=video_path)
        self.jobs[job_id] = job
        self.project_to_job[project_id] = job_id
        self._persist_index()

        async def _run() -> None:
            try:
                from app.vision.pipeline import run_video_pipeline

                await run_video_pipeline(self, job, video_path)
            except asyncio.CancelledError:
                await self.emit(job, stage="cancelled", message="취소됨")
            except Exception as exc:
                await self.emit(job, stage="error", error=str(exc), message=str(exc))

        job.task = asyncio.create_task(_run())
        return job

    async def start_youtube_job(self, url: str, start_sec: float, end_sec: float) -> JobRecord:
        job_id = str(uuid.uuid4())
        project_id = str(uuid.uuid4())
        state = default_project_state(
            project_id=project_id,
            source_type="youtube",
            youtube_meta={"video_id": url, "start_sec": start_sec, "end_sec": end_sec, "format_id": None},
            fingerprint={"duration_sec": max(0.0, end_sec - start_sec), "fps": 25.0, "width": 1920, "height": 1080, "sha256": None},
            job_id=job_id,
        )
        save_project_state(state, base_dir=self.base_dir)
        job = JobRecord(job_id=job_id, project_id=project_id, stage="downloading")
        self.jobs[job_id] = job
        self.project_to_job[project_id] = job_id
        self._persist_index()

        async def _run() -> None:
            try:
                from app.ingest.youtube_loader import download_youtube_section
                from app.vision.pipeline import run_video_pipeline

                await self.emit(job, stage="downloading", progress=0.05, message="유튜브에서 구간을 받는 중")
                pdir = project_dir(project_id, base_dir=self.base_dir)
                dl_res = await asyncio.to_thread(download_youtube_section, url, start_sec, end_sec, pdir / "source")
                job.video_path = dl_res["path"]
                st = load_project_state(project_id, base_dir=self.base_dir) or state
                st["source"]["youtube"]["video_id"] = dl_res["video_id"]
                st["source"]["youtube"]["format_id"] = dl_res.get("format_id")
                save_project_state(st, base_dir=self.base_dir)
                await run_video_pipeline(self, job, dl_res["path"])
            except asyncio.CancelledError:
                await self.emit(job, stage="cancelled", message="취소됨")
            except Exception as exc:
                await self.emit(job, stage="error", error=str(exc), message=str(exc))

        job.task = asyncio.create_task(_run())
        return job

    async def start_broadcast_job(self, opts: Any, video_path: Path | None = None, url: str | None = None, start_sec: float = 0.0, end_sec: float | None = None) -> JobRecord:
        """90-minute broadcast analysis (app.broadcast): chunks appear under <project>/broadcast/ while it runs."""
        job_id = str(uuid.uuid4())
        project_id = str(uuid.uuid4())
        state = default_project_state(
            project_id=project_id,
            source_type="youtube" if url else "local",
            youtube_meta={"video_id": url, "start_sec": start_sec, "end_sec": end_sec or 0.0, "format_id": None} if url else None,
            local_meta={"filename": video_path.name if video_path else "", "path_hint": str(video_path or "")} if not url else None,
            fingerprint={"duration_sec": 0.0, "fps": 25.0, "width": 1920, "height": 1080, "sha256": None},
            job_id=job_id,
        )
        state["broadcast"] = {"mode": opts.mode}
        save_project_state(state, base_dir=self.base_dir)
        job = JobRecord(job_id=job_id, project_id=project_id, stage="downloading" if url else "decoding", video_path=video_path)
        self.jobs[job_id] = job
        self.project_to_job[project_id] = job_id
        self._persist_index()
        loop = asyncio.get_running_loop()

        def progress(stage: str, prog: float, chunk: int, total: int, msg: str) -> None:
            el = max(0.0, loop.time() - started)
            eta = int(el / max(0.05, prog) * (1.0 - prog)) if prog > 0.02 else 0
            asyncio.run_coroutine_threadsafe(
                self.emit(job, stage=stage, progress=prog, chunk=chunk, chunks_total=total, eta_sec=eta, message=msg), loop
            )

        started = loop.time()

        async def _run() -> None:
            from app.broadcast.pipeline import BroadcastCancelled, run_broadcast

            try:
                vp = video_path
                if url:
                    from app.ingest.youtube_loader import download_youtube_section

                    await self.emit(job, stage="downloading", progress=0.01, message="유튜브에서 영상을 받는 중")
                    pdir0 = project_dir(project_id, base_dir=self.base_dir)
                    dl = await asyncio.to_thread(download_youtube_section, url, start_sec, end_sec if end_sec else start_sec + 6 * 3600, pdir0 / "source")
                    vp = dl["path"]
                    job.video_path = vp
                    self._persist_index()
                assert vp is not None
                pdir = project_dir(project_id, base_dir=self.base_dir)
                await asyncio.to_thread(run_broadcast, vp, pdir, job_id, opts, progress, lambda: job.cancelled)
                await self.emit(job, stage="done", progress=1.0, eta_sec=0, message="분석 완료")
            except (asyncio.CancelledError, BroadcastCancelled):
                await self.emit(job, stage="cancelled", message="취소됨")
            except Exception as exc:
                await self.emit(job, stage="error", error=str(exc), message=str(exc))

        job.task = asyncio.create_task(_run())
        return job

    def create_dataset_job(
        self,
        tracks_df: Any,
        frames_df: Any,
        dataset_name: str = "synthetic-4-4-2",
        project_state_override: dict[str, Any] | None = None,
    ) -> tuple[JobRecord, dict[str, Any]]:
        """Persist dataset tracking frames and immediately compute tactical metrics (Phase 0 / Demo)."""
        job_id = str(uuid.uuid4())
        project_id = str(uuid.uuid4())
        pdir = project_dir(project_id, base_dir=self.base_dir)

        dur = float(frames_df["t"].max() - frames_df["t"].min()) if not frames_df.empty else 0.0
        state = default_project_state(
            project_id=project_id,
            source_type="dataset",
            dataset_name=dataset_name,
            fingerprint={"duration_sec": round(dur, 3), "fps": 10.0, "width": 1920, "height": 1080, "sha256": None},
            job_id=job_id,
        )
        if project_state_override:
            for k, v in project_state_override.items():
                if k != "project_id":
                    state[k] = v

        metrics, enriched = compute_tactical_metrics(
            tracks_df, frames_df, project_state=state, return_enriched_tracks=True
        )
        # Seed default roster entries from computed players
        if not state["roster"]:
            for team in ("home", "away"):
                for p in metrics["teams"][team]["player_avg_positions"]:
                    state["roster"].append(
                        {
                            "player_key": p["player_key"],
                            "track_ids": p["track_ids"],
                            "team": team,
                            "number": p["jersey_num"],
                            "number_source": "dataset" if p["jersey_num"] is not None else "default",
                            "name": p.get("name", ""),
                            "position_override": None,
                        }
                    )

        n_chunks = write_all_chunks(pdir, enriched, frames_df)
        save_project_state(state, base_dir=self.base_dir)
        save_metrics(project_id, metrics, base_dir=self.base_dir)

        job = JobRecord(
            job_id=job_id,
            project_id=project_id,
            stage="done",
            progress=1.0,
            chunk=n_chunks,
            chunks_total=max(1, n_chunks),
            message="분석 완료",
        )
        self.jobs[job_id] = job
        self.project_to_job[project_id] = job_id
        self._persist_index()
        return job, metrics

    def recalculate_job(self, job_id: str, patch: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """Apply id_merges, roster, periods without re-running CV (SPEC 7)."""
        job = self.get_job(job_id)
        if not job:
            return None
        pdir = project_dir(job.project_id, base_dir=self.base_dir)
        state = load_project_state(job.project_id, base_dir=self.base_dir)
        if state is None:
            return None

        if patch:
            for key in ("id_merges", "roster", "periods", "teams", "pitch", "ui"):
                if key in patch and patch[key] is not None:
                    state[key] = patch[key]

        tracks_df, frames_df = load_all_tracks_and_frames(pdir)
        metrics, enriched = compute_tactical_metrics(
            tracks_df, frames_df, project_state=state, return_enriched_tracks=True
        )
        write_all_chunks(pdir, enriched, frames_df)
        save_project_state(state, base_dir=self.base_dir)
        save_metrics(job.project_id, metrics, base_dir=self.base_dir)
        return metrics

    def get_result(self, job_id: str) -> dict[str, Any] | None:
        job = self.get_job(job_id)
        if not job:
            return None
        metrics = load_metrics(job.project_id, base_dir=self.base_dir)
        state = load_project_state(job.project_id, base_dir=self.base_dir)
        return {"job": job.to_status_dict(), "metrics": metrics, "project_state": state}


_DEFAULT_MANAGER: JobManager | None = None


def get_job_manager() -> JobManager:
    global _DEFAULT_MANAGER
    if _DEFAULT_MANAGER is None:
        _DEFAULT_MANAGER = JobManager()
    return _DEFAULT_MANAGER
