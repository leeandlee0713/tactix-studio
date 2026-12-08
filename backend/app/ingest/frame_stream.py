"""Chunked frame stream generator preserving video PTS timestamps (SPEC 3.4 & 3.5)."""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np


@dataclass
class SampledFrame:
    t: float
    frame_idx: int
    image: np.ndarray


def probe_video(video_path: Path) -> dict[str, Any]:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open video file: {video_path}")
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        duration = total_frames / fps if fps > 0 and total_frames > 0 else 0.0
        return {"fps": fps, "frame_count": total_frames, "width": w, "height": h, "duration_sec": round(duration, 3)}
    finally:
        cap.release()


def iter_sampled_frames(
    video_path: Path,
    sample_fps: float = 10.0,
) -> Iterator[SampledFrame]:
    """Yield one SampledFrame at a time without buffering raw video images in RAM (SPEC 3.4)."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open video file: {video_path}")
    try:
        native_fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        if native_fps <= 0:
            native_fps = 25.0
        step = max(1, int(round(native_fps / max(0.5, sample_fps))))
        frame_idx = 0
        while True:
            ok, img = cap.read()
            if not ok:
                break
            if frame_idx % step == 0:
                pos_msec = float(cap.get(cv2.CAP_PROP_POS_MSEC) or 0.0)
                t = pos_msec / 1000.0 if pos_msec > 0 or frame_idx == 0 else (frame_idx / native_fps)
                yield SampledFrame(t=round(t, 4), frame_idx=frame_idx, image=img)
            frame_idx += 1
    finally:
        cap.release()


def iter_frame_chunks(
    video_path: Path,
    sample_fps: float = 10.0,
    chunk_sec: float = 240.0,
) -> Iterator[tuple[int, list[SampledFrame]]]:
    """
    Yield `(chunk_idx, frames)` in bounded-memory chunks without loading full video to RAM.
    Uses CAP_PROP_POS_MSEC for PTS-accurate timestamps.
    """
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open video file: {video_path}")
    try:
        native_fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        if native_fps <= 0:
            native_fps = 25.0
        step = max(1, int(round(native_fps / max(0.5, sample_fps))))

        chunk_idx = 0
        chunk_buf: list[SampledFrame] = []
        next_boundary = chunk_sec
        frame_idx = 0

        while True:
            ok, img = cap.read()
            if not ok:
                break
            if frame_idx % step == 0:
                pos_msec = float(cap.get(cv2.CAP_PROP_POS_MSEC) or 0.0)
                t = pos_msec / 1000.0 if pos_msec > 0 or frame_idx == 0 else (frame_idx / native_fps)
                while t >= next_boundary and chunk_buf:
                    yield chunk_idx, chunk_buf
                    chunk_buf = []
                    chunk_idx += 1
                    next_boundary += chunk_sec
                chunk_buf.append(SampledFrame(t=round(t, 4), frame_idx=frame_idx, image=img))
            frame_idx += 1

        if chunk_buf:
            yield chunk_idx, chunk_buf
    finally:
        cap.release()
