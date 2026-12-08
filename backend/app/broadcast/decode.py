"""FFmpeg frame sampling (5-10 fps) without decoding every frame in Python; OpenCV fallback.

``iter_frames`` yields (t_seconds, bgr) at ``fps`` with optional downscale. FFmpeg's fps filter picks frames by
presentation time, so t = index / fps (plus the start offset) is exact for constant-rate sampling.
"""
from __future__ import annotations

import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import numpy as np

from app.ingest.frame_stream import iter_sampled_frames, probe_video


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def _out_size(width: int, height: int, max_width: int | None) -> tuple[int, int]:
    if not max_width or width <= max_width:
        return width - width % 2, height - height % 2
    h = int(round(height * max_width / width))
    return max_width - max_width % 2, h - h % 2


def iter_frames(video: Path, fps: float = 5.0, max_width: int | None = None, use_ffmpeg: bool | None = None) -> Iterator[tuple[float, np.ndarray]]:
    info = probe_video(video)
    w, h = _out_size(int(info["width"] or 1280), int(info["height"] or 720), max_width)
    if use_ffmpeg is None:
        use_ffmpeg = ffmpeg_available()
    if use_ffmpeg:
        cmd = [
            "ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(video),
            "-vf", f"fps={fps},scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-",
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=w * h * 3 * 4)
        n = 0
        size = w * h * 3
        try:
            assert proc.stdout is not None
            while True:
                buf = proc.stdout.read(size)
                if len(buf) < size:
                    break
                yield round(n / fps, 4), np.frombuffer(buf, np.uint8).reshape(h, w, 3).copy()
                n += 1
        finally:
            proc.kill()
            proc.wait()
        if n > 0:
            return
    import cv2

    for sf in iter_sampled_frames(video, sample_fps=fps):
        img = sf.image
        if img.shape[1] != w:
            img = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA)
        yield sf.t, img
