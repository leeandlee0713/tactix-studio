"""Run the broadcast pipeline on a file without the server.

    python -m app.broadcast.cli TEST_중계화면.mp4 out_dir [--fps 5] [--chunk-sec 300] [--home 4-3-3] [--away 4-2-3-1]

Writes out_dir/broadcast/meta.json and chunk_XXXX.json.gz (the same files the API serves).
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from app.broadcast.pipeline import BroadcastOptions, run_broadcast


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("video", type=Path)
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--mode", default="broadcast_90m", choices=["broadcast_90m", "tactical_cam"])
    ap.add_argument("--fps", type=float, default=5.0)
    ap.add_argument("--chunk-sec", type=float, default=300.0)
    ap.add_argument("--home", default="4-3-3")
    ap.add_argument("--away", default="4-3-3")
    ap.add_argument("--second-half-start", type=float, default=None)
    a = ap.parse_args()
    a.out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()

    def progress(stage: str, prog: float, chunk: int, total: int, msg: str) -> None:
        sys.stdout.write(f"\r[{stage:9s}] {prog * 100:5.1f}%  {msg[:60]:60s}")
        sys.stdout.flush()

    meta = run_broadcast(
        a.video, a.out_dir, a.video.stem,
        BroadcastOptions(mode=a.mode, sample_fps=a.fps, chunk_sec=a.chunk_sec, home_formation=a.home, away_formation=a.away, second_half_start=a.second_half_start),
        progress,
    )
    print()
    s = meta["summary"]
    print(f"done in {time.monotonic() - t0:.0f}s · {meta['n_chunks']} chunks · tactical {s['main_wide_ratio']:.0%} · observed {s['observed_ratio']} · homography {s['mean_homography_confidence']}")
    for seg in meta["segments"]:
        print(f"  {seg['start']:8.1f} - {seg['end']:8.1f}  {seg['shot_type']}")


if __name__ == "__main__":
    main()
