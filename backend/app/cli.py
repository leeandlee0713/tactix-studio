"""Command-line analysis with an optional visual check.

    python -m app.cli analyze match.mp4 --fps 5 --out out/ --debug-overlay

Writes out/tactical_metrics.json and, with --debug-overlay, PNG frames in out/debug/ that show what the
analysis believed at that moment:

* the pitch outline as the camera model sees it (if it is off the real lines, positions are off too),
* a ring and badge per person in their team colour (H = home, A = away, GK), referees crossed out,
* the ball with its speed in m/s,
* each team's current phase.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

PHASE_SHORT = {
    "in_possession": "attack",
    "out_of_possession": "defence",
    "attacking_transition": "att. transition",
    "defensive_transition": "def. transition",
    "dead_ball": "dead ball",
}


def _hex_to_bgr(h: str | None, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    if not h or len(h) != 7:
        return fallback
    r, g, b = int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)
    return b, g, r


def _label(img: np.ndarray, text: str, org: tuple[int, int], color: tuple[int, int, int], scale: float = 0.5) -> None:
    (w, h), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, 1)
    x, y = org
    cv2.rectangle(img, (x - 2, y - h - 4), (x + w + 2, y + 3), (20, 20, 20), -1)
    cv2.putText(img, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, color, 1, cv2.LINE_AA)


def write_debug_overlays(video: Path, tracks, frames, metrics: dict, state: dict, out_dir: Path, n_frames: int = 12) -> list[Path]:
    from app.analytics.frames import infer_attack_directions
    from app.analytics.phases import TacticalPhaseAnalyzer
    from app.config import PITCH_L, PITCH_W
    from app.ingest.frame_stream import iter_sampled_frames

    out_dir.mkdir(parents=True, exist_ok=True)
    fm = frames.sort_values("t").reset_index(drop=True)
    if fm.empty:
        return []
    home_dirs = infer_attack_directions(tracks, state.get("periods"))
    res = TacticalPhaseAnalyzer().analyze(tracks, fm, home_dirs)
    t_idx = {round(float(t), 4): i for i, t in enumerate(res.t)}
    pick = set(np.linspace(0, len(fm) - 1, min(n_frames, len(fm))).astype(int).tolist())
    want = {round(float(fm.loc[i, "t"]), 4) for i in pick}
    colors = (state.get("team_setup") or {}).get("colors") or {}
    col = {
        "home": _hex_to_bgr((colors.get("home") or {}).get("hex"), (255, 225, 34)),
        "away": _hex_to_bgr((colors.get("away") or {}).get("hex"), (143, 93, 255)),
    }
    fps = 1.0 / float(np.median(np.diff(fm["t"]))) if len(fm) > 1 else 5.0
    by_t = {t: g for t, g in tracks.groupby(tracks["t"].round(4))}
    outline = np.array([[0, 0], [PITCH_L, 0], [PITCH_L, PITCH_W], [0, PITCH_W]], dtype=np.float64)
    halfway = np.array([[PITCH_L / 2, 0], [PITCH_L / 2, PITCH_W]], dtype=np.float64)
    written = []
    for sf in iter_sampled_frames(video, sample_fps=fps):
        key = round(float(sf.t), 4)
        if key not in want:
            continue
        img = sf.image.copy()
        row = fm[fm["t"].round(4) == key]
        tactical = bool(row["is_tactical_shot"].iloc[0]) if "is_tactical_shot" in row.columns and not row.empty else True
        if not row.empty and tactical:
            H = np.array(row["H"].iloc[0], dtype=np.float64).reshape(3, 3)
            try:
                Hi = np.linalg.inv(H)
                poly = cv2.perspectiveTransform(outline.reshape(-1, 1, 2), Hi).reshape(-1, 2)
                cv2.polylines(img, [poly.astype(np.int32)], True, (168, 214, 98), 2, cv2.LINE_AA)
                hw = cv2.perspectiveTransform(halfway.reshape(-1, 1, 2), Hi).reshape(-1, 2)
                cv2.line(img, tuple(hw[0].astype(int)), tuple(hw[1].astype(int)), (168, 214, 98), 1, cv2.LINE_AA)
            except np.linalg.LinAlgError:
                pass
        g = by_t.get(key)
        if g is not None:
            for r in g.itertuples(index=False):
                u, v = int(r.px_x), int(r.px_y)
                if r.cls == "ball":
                    k = t_idx.get(key)
                    sp = float(res.ball_speed[k]) if k is not None else 0.0
                    cv2.circle(img, (u, v), 7, (255, 255, 255), 2, cv2.LINE_AA)
                    _label(img, f"ball {sp:.1f} m/s", (u + 9, v - 6), (255, 255, 255))
                elif r.cls == "referee":
                    cv2.ellipse(img, (u, v), (12, 5), 0, 0, 360, (0, 230, 255), 1, cv2.LINE_AA)
                    cv2.line(img, (u - 8, v - 30), (u + 8, v - 14), (0, 0, 255), 2)
                    cv2.line(img, (u + 8, v - 30), (u - 8, v - 14), (0, 0, 255), 2)
                    _label(img, "REF excluded", (u - 30, v - 34), (0, 230, 255), 0.4)
                elif r.team in ("home", "away"):
                    c = col[r.team]
                    cv2.ellipse(img, (u, v), (12, 5), 0, 0, 360, c, 2, cv2.LINE_AA)
                    tag = ("H" if r.team == "home" else "A") + ("-GK" if r.cls == "goalkeeper" else "")
                    _label(img, tag, (u - 6, v + 18), c, 0.4)
        k = t_idx.get(key)
        y = 24
        _label(img, f"t={sf.t:6.1f}s  {'wide shot' if tactical else 'NOT a wide shot: excluded'}", (12, y), (240, 240, 240))
        for tm in ("home", "away"):
            y += 24
            ph = res.phases[tm][k] if k is not None else "-"
            owner = res.confirmed_owner[k] if k is not None else None
            _label(img, f"{tm}: {PHASE_SHORT.get(ph, ph)}{'  (ball)' if owner == tm else ''}", (12, y), col[tm])
        p = out_dir / f"overlay_{sf.t:07.2f}.png"
        cv2.imwrite(str(p), img)
        written.append(p)
    return written


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    an = sub.add_parser("analyze", help="analyse a video file")
    an.add_argument("video", type=Path)
    an.add_argument("--fps", type=float, default=5.0, help="frames analysed per second (default 5)")
    an.add_argument("--out", type=Path, default=Path("tactix_out"))
    an.add_argument("--debug-overlay", action="store_true", help="also save annotated sample frames to OUT/debug/")
    an.add_argument("--overlay-frames", type=int, default=12)
    args = ap.parse_args(argv)

    args.out.mkdir(parents=True, exist_ok=True)
    data_dir = Path(tempfile.mkdtemp(prefix="tactix_cli_"))
    os.environ["TACTIX_DATA_DIR"] = str(data_dir)
    import app.storage.project_store as ps

    ps.DATA_DIR = data_dir
    from app.storage.parquet_store import load_all_tracks_and_frames
    from app.storage.project_store import default_project_state, project_dir
    from app.vision.pipeline import process_video_sync

    state = default_project_state("cli")
    pdir = project_dir("cli")

    def progress(stage: str, prog: float, chunk: int, total: int) -> None:
        print(f"\r{stage:>14} {prog * 100:5.1f}%", end="", file=sys.stderr, flush=True)

    res = process_video_sync(args.video, pdir, state, sample_fps=args.fps, progress_cb=progress)
    print(file=sys.stderr)
    metrics = res["metrics"]
    (args.out / "tactical_metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"metrics -> {args.out / 'tactical_metrics.json'}")
    if args.debug_overlay:
        tracks, frames = load_all_tracks_and_frames(pdir)
        files = write_debug_overlays(args.video, tracks, frames, metrics, state, args.out / "debug", args.overlay_frames)
        print(f"{len(files)} overlay frames -> {args.out / 'debug'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
