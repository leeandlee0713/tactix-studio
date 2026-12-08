"""WebSocket progress streaming for jobs (SPEC 7)."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.jobs.manager import get_job_manager

router = APIRouter(tags=["ws"])


@router.websocket("/ws/jobs/{job_id}")
async def job_progress_ws(websocket: WebSocket, job_id: str) -> None:
    mgr = get_job_manager()
    job = mgr.get_job(job_id)
    if not job:
        await websocket.close(code=4404)
        return
    await websocket.accept()
    q = mgr.subscribe(job_id)
    try:
        # Send immediate snapshot
        await websocket.send_json(
            {
                "stage": job.stage,
                "progress": round(float(job.progress), 4),
                "chunk": job.chunk,
                "chunks_total": job.chunks_total,
                "eta_sec": job.eta_sec,
                "message": job.message,
            }
        )
        if job.stage in ("done", "error", "cancelled"):
            return
        while True:
            assert q is not None
            msg = await asyncio.wait_for(q.get(), timeout=30.0)
            await websocket.send_json(msg)
            if msg.get("stage") in ("done", "error", "cancelled"):
                break
    except (WebSocketDisconnect, asyncio.TimeoutError):
        pass
    finally:
        if q is not None:
            mgr.unsubscribe(job_id, q)
