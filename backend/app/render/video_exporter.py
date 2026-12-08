"""MP4 video exporter drawing telestration layers via H_inv with shared styles.json (SPEC 8.4)."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pandas as pd

from app.config import BACKEND_DIR
from app.vision.pitch_homography import project_points


def _load_styles() -> dict[str, Any]:
    with open(BACKEND_DIR / "app" / "render" / "styles.json", encoding="utf-8") as f:
        return json.load(f)


def _hex_to_bgr(hex_str: str) -> tuple[int, int, int]:
    h = hex_str.lstrip("#")
    if len(h) != 6:
        return (255, 225, 34)
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return (b, g, r)


def draw_telestration_on_frame(
    frame: np.ndarray,
    t: float,
    layers: list[dict[str, Any]],
    H: np.ndarray,
    frame_tracks: pd.DataFrame,
    styles: dict[str, Any] | None = None,
) -> np.ndarray:
    """Draw all active telestration layers at timestamp `t` onto `frame` using H_inv."""
    st = styles or _load_styles()
    out = frame.copy()
    try:
        H_inv = np.linalg.inv(H)
    except np.linalg.LinAlgError:
        H_inv = np.eye(3, dtype=np.float64)

    track_pos: dict[int, tuple[float, float, float, float]] = {}
    if not frame_tracks.empty:
        for row in frame_tracks.itertuples():
            track_pos[int(row.track_id)] = (float(row.x), float(row.y), float(row.px_x), float(row.px_y))

    def to_px(pitch_pts: list[tuple[float, float]]) -> np.ndarray:
        return project_points(H_inv, np.asarray(pitch_pts, dtype=np.float64))

    for layer in layers:
        if not (float(layer.get("t_start", 0.0)) <= t <= float(layer.get("t_end", 0.0))):
            continue
        ltype = layer.get("type", "ring")
        lstyle = layer.get("style", {})
        color = _hex_to_bgr(lstyle.get("color", st["cyan"]))
        width = max(1, int(round(float(lstyle.get("width", 3)))))

        if ltype in ("ring", "spotlight"):
            tid = layer.get("target", {}).get("track_id")
            if tid is not None and int(tid) in track_pos:
                mx, my, _, _ = track_pos[int(tid)]
            elif layer.get("anchor"):
                mx, my = float(layer["anchor"]["x"]), float(layer["anchor"]["y"])
            else:
                continue
            rad_m = float(lstyle.get("radius_m", 1.8))
            angles = np.linspace(0, 2 * np.pi, 24, endpoint=False)
            ring_world = [(mx + rad_m * np.cos(a), my + rad_m * np.sin(a)) for a in angles]
            pts_px = np.round(to_px(ring_world)).astype(np.int32)
            if ltype == "spotlight":
                overlay = out.copy()
                cv2.fillPoly(overlay, [pts_px], color)
                cv2.addWeighted(overlay, 0.25, out, 0.75, 0, out)
            cv2.polylines(out, [pts_px], isClosed=True, color=color, thickness=width, lineType=cv2.LINE_AA)

        elif ltype == "pitch_text" and layer.get("anchor"):
            pt = to_px([(float(layer["anchor"]["x"]), float(layer["anchor"]["y"]))])[0]
            cx, cy = int(round(pt[0])), int(round(pt[1]))
            txt = str(layer.get("text", ""))
            cv2.putText(out, txt, (cx, cy), cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2, cv2.LINE_AA)

        elif ltype == "distance_line":
            tids = layer.get("target", {}).get("track_ids", [])
            pts_w: list[tuple[float, float]] = []
            for tid in tids[:2]:
                if int(tid) in track_pos:
                    pts_w.append((track_pos[int(tid)][0], track_pos[int(tid)][1]))
            if len(pts_w) < 2 and layer.get("points") and len(layer["points"]) >= 2:
                pts_w = [(float(p["x"]), float(p["y"])) for p in layer["points"][:2]]
            if len(pts_w) == 2:
                pts_px = np.round(to_px(pts_w)).astype(np.int32)
                p0, p1 = tuple(pts_px[0]), tuple(pts_px[1])
                cv2.line(out, p0, p1, color, width, cv2.LINE_AA)
                dist_m = float(np.hypot(pts_w[1][0] - pts_w[0][0], pts_w[1][1] - pts_w[0][1]))
                mid = ((p0[0] + p1[0]) // 2, (p0[1] + p1[1]) // 2 - 6)
                cv2.putText(out, f"{dist_m:.1f}m", mid, cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 2, cv2.LINE_AA)

        elif ltype in ("block_line", "arrow", "polygon"):
            pts_src = layer.get("points", [])
            tids = layer.get("target", {}).get("track_ids", [])
            if tids:
                pts_w = [(track_pos[int(tid)][0], track_pos[int(tid)][1]) for tid in tids if int(tid) in track_pos]
            else:
                pts_w = [(float(p["x"]), float(p["y"])) for p in pts_src]
            if len(pts_w) >= 2:
                pts_px = np.round(to_px(pts_w)).astype(np.int32)
                if ltype == "polygon":
                    overlay = out.copy()
                    cv2.fillPoly(overlay, [pts_px], color)
                    cv2.addWeighted(overlay, float(lstyle.get("opacity", 0.25)), out, 1.0 - float(lstyle.get("opacity", 0.25)), 0, out)
                    cv2.polylines(out, [pts_px], isClosed=True, color=color, thickness=width, lineType=cv2.LINE_AA)
                elif ltype == "arrow":
                    if len(pts_px) > 2:  # curved arrow: polyline with the head on the last segment
                        cv2.polylines(out, [pts_px[:-1]], isClosed=False, color=color, thickness=width, lineType=cv2.LINE_AA)
                        cv2.arrowedLine(out, tuple(pts_px[-2]), tuple(pts_px[-1]), color, width, cv2.LINE_AA, tipLength=0.9)
                    else:
                        cv2.arrowedLine(out, tuple(pts_px[0]), tuple(pts_px[-1]), color, width, cv2.LINE_AA, tipLength=0.18)
                else:
                    cv2.polylines(out, [pts_px], isClosed=False, color=color, thickness=width, lineType=cv2.LINE_AA)

    return out


def export_video_with_telestration(
    video_path: Path | None,
    tracks_df: pd.DataFrame,
    frames_df: pd.DataFrame,
    layers: list[dict[str, Any]],
    output_path: Path,
    fps: float = 25.0,
    width: int = 1280,
    height: int = 720,
) -> dict[str, Any]:
    """Render MP4 with telestration layers overlaid via OpenCV (and optional FFmpeg H.264 re-encode)."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    styles = _load_styles()

    H_by_t: dict[float, np.ndarray] = {}
    if not frames_df.empty and "H" in frames_df.columns:
        for row in frames_df.itertuples():
            H_by_t[float(row.t)] = np.asarray(row.H, dtype=np.float64).reshape(3, 3)

    tracks_by_t = {float(k): g for k, g in tracks_df.groupby("t")} if not tracks_df.empty else {}
    ts_sorted = sorted(H_by_t.keys() or tracks_by_t.keys())

    tmp_out = output_path.with_suffix(".raw.mp4")
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")

    if video_path and video_path.exists():
        cap = cv2.VideoCapture(str(video_path))
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or width)
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or height)
        v_fps = float(cap.get(cv2.CAP_PROP_FPS) or fps)
        writer = cv2.VideoWriter(str(tmp_out), fourcc, v_fps, (w, h))
        frames_written = 0
        idx = 0
        try:
            while True:
                ok, frame = cap.read()
                if not ok:
                    break
                t = float(cap.get(cv2.CAP_PROP_POS_MSEC) or 0.0) / 1000.0
                if t == 0.0 and idx > 0:
                    t = idx / max(1.0, v_fps)
                nearest_t = min(ts_sorted, key=lambda tv: abs(tv - t)) if ts_sorted else 0.0
                H = H_by_t.get(nearest_t, np.eye(3, dtype=np.float64))
                ft = tracks_by_t.get(nearest_t, pd.DataFrame())
                rendered = draw_telestration_on_frame(frame, t, layers, H, ft, styles=styles)
                writer.write(rendered)
                frames_written += 1
                idx += 1
        finally:
            cap.release()
            writer.release()
    else:
        # Synthetic dark pitch canvas fallback when exporting dataset-only projects
        writer = cv2.VideoWriter(str(tmp_out), fourcc, fps, (width, height))
        frames_written = 0
        base_canvas = np.full((height, width, 3), _hex_to_bgr(styles["board"]["pitch"]), dtype=np.uint8)
        default_H = cv2.getPerspectiveTransform(
            np.array([[0, 0], [width, 0], [width, height], [0, height]], dtype=np.float32),
            np.array([[0, 0], [105, 0], [105, 68], [0, 68]], dtype=np.float32),
        )
        try:
            for t in ts_sorted or [0.0]:
                H = H_by_t.get(t, default_H)
                ft = tracks_by_t.get(t, pd.DataFrame())
                rendered = draw_telestration_on_frame(base_canvas, t, layers, H, ft, styles=styles)
                writer.write(rendered)
                frames_written += 1
        finally:
            writer.release()

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        proc = subprocess.run(
            [ffmpeg, "-y", "-i", str(tmp_out), "-c:v", "libx264", "-pix_fmt", "yuv420p", str(output_path)],
            capture_output=True,
            check=False,
        )
        if proc.returncode == 0 and output_path.exists():
            tmp_out.unlink(missing_ok=True)
            return {"frames_written": frames_written, "encoder": "ffmpeg-h264"}

    tmp_out.replace(output_path)
    return {"frames_written": frames_written, "encoder": "opencv-mp4v"}
