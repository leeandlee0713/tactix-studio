"""A short *edited* broadcast: wide shot -> close-up -> logo wipe -> slow replay -> logo wipe -> wide shot.

Built from ``broadcast_video.render`` (the tactical camera, with a score bug) plus generated close-up and wipe
frames, so the broadcast pipeline's shot classifier, overlay mask, hold logic and imputation can be checked
end to end. Truth JSON maps every output second back to the wide-shot ground truth (or null).

Usage::

    python -m tests.fixtures.synthetic.broadcast_match out.mp4 out_truth.json
"""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import cv2
import numpy as np

from tests.fixtures.synthetic.broadcast_video import render

FPS = 25


def _read_all(p: Path) -> list[np.ndarray]:
    cap = cv2.VideoCapture(str(p))
    out = []
    while True:
        ok, img = cap.read()
        if not ok:
            break
        out.append(img)
    cap.release()
    return out


def _closeup(w: int, h: int, n: int) -> list[np.ndarray]:
    rng = np.random.default_rng(3)
    frames = []
    for i in range(n):
        img = np.zeros((h, w, 3), np.uint8)
        img[:] = (40, 60, 70)
        crowd = rng.integers(20, 120, size=(h // 8, w // 8, 3), dtype=np.uint8)
        img[: int(h * 0.75)] = cv2.GaussianBlur(cv2.resize(crowd, (w, h), interpolation=cv2.INTER_NEAREST), (31, 31), 0)[: int(h * 0.75)]
        img[int(h * 0.75) :] = (60, 140, 60)
        cx = w // 2 + int(20 * np.sin(i / 8))
        cv2.rectangle(img, (cx - w // 8, int(h * 0.18)), (cx + w // 8, h), (45, 40, 200), -1)  # shirt
        cv2.circle(img, (cx, int(h * 0.12)), h // 10, (150, 180, 220), -1)  # head
        frames.append(img)
    return frames


def _wipe(w: int, h: int, n: int) -> list[np.ndarray]:
    out = []
    for i in range(n):
        img = np.zeros((h, w, 3), np.uint8)
        img[:] = (200, 90, 30)
        cv2.circle(img, (w // 2, h // 2), int(h * (0.2 + 0.4 * i / max(1, n - 1))), (250, 250, 250), -1)
        out.append(img)
    return out


def _zoom(img: np.ndarray, k: float) -> np.ndarray:
    h, w = img.shape[:2]
    cw, ch = int(w / k), int(h / k)
    x0, y0 = (w - cw) // 2, (h - ch) // 2 + int(h * 0.05)
    return cv2.resize(img[y0 : y0 + ch, x0 : x0 + cw], (w, h), interpolation=cv2.INTER_LINEAR)


def build(out_mp4: Path, out_json: Path, wide_sec: float = 36.0) -> dict:
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "wide.mp4"
        src_truth = Path(td) / "wide.json"
        render(src, src_truth, seconds=wide_sec)
        wide = _read_all(src)
        truth = json.loads(src_truth.read_text())
    h, w = wide[0].shape[:2]
    a_end = int(16 * FPS)
    plan: list[tuple[str, list[np.ndarray], list[int | None]]] = [
        ("MAIN_WIDE", wide[:a_end], list(range(a_end))),
        ("CLOSEUP", _closeup(w, h, 5 * FPS), [None] * (5 * FPS)),
        ("WIPE", _wipe(w, h, 10), [None] * 10),
        # slow-motion replay of 10-14 s, zoomed in
        ("REPLAY", [_zoom(wide[10 * FPS + i // 2], 1.5) for i in range(8 * FPS)], [None] * (8 * FPS)),
        ("WIPE", _wipe(w, h, 10), [None] * 10),
        ("MAIN_WIDE", wide[a_end:], list(range(a_end, len(wide)))),
    ]
    proc = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", str(FPS), "-i", "-",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "23", str(out_mp4)],
        stdin=subprocess.PIPE,
    )
    segments = []
    frame_map: list[int | None] = []
    t = 0.0
    for kind, frames, idx in plan:
        for f in frames:
            proc.stdin.write(f.tobytes())
        segments.append({"kind": kind, "start": round(t, 3), "end": round(t + len(frames) / FPS, 3)})
        t += len(frames) / FPS
        frame_map += idx
    proc.stdin.close()
    proc.wait()
    out = {"fps": FPS, "width": w, "height": h, "segments": segments, "frame_map": frame_map, "wide_truth": truth["frames"]}
    out_json.write_text(json.dumps(out))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_mp4", type=Path)
    ap.add_argument("out_json", type=Path)
    a = ap.parse_args()
    build(a.out_mp4, a.out_json)


if __name__ == "__main__":
    main()
