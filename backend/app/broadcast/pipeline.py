"""Broadcast (90-minute) pipeline: two passes over the video, chunked JSON out.

Pass 1 (fast, 640 px): shot features + cuts -> shots and their types; overlay (scoreboard / banner) mask.
Pass 2 (full analysis width): MAIN_WIDE frames only -> detection (overlay filtered) -> ByteTrack (reset per
shot) -> broadcast camera model per chunk -> smoothed homography + confidence -> camera field of view ->
team classes -> slot re-ID -> off-screen imputation -> one gzip JSON chunk every ``chunk_sec``.

Chunks are written as soon as they are done, so the app can start playback while the rest is processed.
"""
from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from app.broadcast.chunks import write_chunk, write_meta
from app.broadcast.decode import iter_frames
from app.broadcast.fov import fov_polygon
from app.broadcast.imputation import FORMATION_SLOTS, make_imputer
from app.broadcast.overlay_mask import OverlayMask, OverlayMaskBuilder
from app.broadcast.reid import SlotReID, side_of, team_class
from app.broadcast.shots import ShotFeatureExtractor, classify_shots, merge_segments, split_shots
from app.broadcast.smoothing import smooth_homographies
from app.ingest.frame_stream import probe_video
from app.vision.broadcast_camera import QUALITY, FrameObserver, _apply_h, apply_camera_model
from app.vision.detectors.rtdetr import RTDETRDetector
from app.vision.team_roster import feature_to_hex, fit_palette, torso_feature
from app.vision.trackers.bytetrack import ByteTrackAdapter

ProgressCb = Callable[[str, float, int, int, str], None]


class BroadcastCancelled(Exception):
    pass


@dataclass
class BroadcastOptions:
    mode: str = "broadcast_90m"  # or "tactical_cam": every frame is treated as the tactical camera
    sample_fps: float = 5.0
    chunk_sec: float = 300.0
    home_formation: str = "4-3-3"
    away_formation: str = "4-3-3"
    home_key: str | None = None  # "team_a" | "team_b" (palette order); None = team_a
    second_half_start: float | None = None
    max_width: int = 1280
    imputer: str | None = None
    title: str | None = None
    detector: Any = None  # injectable for tests


@dataclass
class _Frame:
    t: float
    shot_i: int
    shot_type: str
    rows: list[dict[str, Any]] = field(default_factory=list)
    balls: list[tuple[float, float, float]] = field(default_factory=list)


def detect_periods(segments: list[dict], duration: float, second_half_start: float | None) -> list[dict]:
    b: float | None = second_half_start
    if b is None and duration > 80 * 60:
        cands = [s for s in segments if s["shot_type"] != "MAIN_WIDE" and s["end"] - s["start"] >= 60 and 0.35 * duration < s["start"] < 0.65 * duration]
        b = max(cands, key=lambda s: s["end"] - s["start"])["end"] if cands else duration / 2
    if b is None or b <= 0 or b >= duration:
        return [{"period": 1, "start": 0.0, "end": round(duration, 2), "home_attack_direction": "ltr"}]
    return [
        {"period": 1, "start": 0.0, "end": round(b, 2), "home_attack_direction": "ltr"},
        {"period": 2, "start": round(b, 2), "end": round(duration, 2), "home_attack_direction": "rtl"},
    ]


def replay_events(segments: list[dict]) -> list[dict]:
    """A replay means something happened just before the director cut away: mark the last tactical moment."""
    out = []
    for i, s in enumerate(segments):
        if s["shot_type"] != "REPLAY":
            continue
        j = i - 1
        while j >= 0 and segments[j]["shot_type"] not in ("MAIN_WIDE",):
            j -= 1
        if j >= 0:
            t = max(0.0, segments[j]["end"] - 3.0)
            if not out or t - out[-1]["t"] > 30:
                out.append({"t": round(t, 1), "label": "주요 장면", "kind": "replay"})
    return out


def run_broadcast(
    video: Path,
    job_dir: Path,
    job_id: str,
    opts: BroadcastOptions | None = None,
    progress: ProgressCb | None = None,
    cancelled: Callable[[], bool] = lambda: False,
) -> dict[str, Any]:
    opts = opts or BroadcastOptions()
    fps = opts.sample_fps
    info = probe_video(video)
    duration = float(info["duration_sec"] or 0.0)
    t_start = time.monotonic()

    def emit(stage: str, prog: float, chunk: int, total: int, msg: str) -> None:
        if progress:
            progress(stage, prog, chunk, total, msg)

    # ---------------- pass 1: shots and overlay mask -------------------------------------------
    fx = ShotFeatureExtractor()
    ob = OverlayMaskBuilder()
    feats = []
    for i, (t, img) in enumerate(iter_frames(video, fps=fps, max_width=640)):
        if i % 50 == 0:
            if cancelled():
                raise BroadcastCancelled()
            emit("shots", 0.02 + 0.18 * min(1.0, t / max(1.0, duration)), 0, 1, "화면 종류(중계/클로즈업/리플레이) 나누는 중")
        f = fx(t, img)
        feats.append(f)
        if f.grass > 0.35 and i % 3 == 0:
            ob.add(t, img)
    if not feats:
        raise RuntimeError("영상에서 프레임을 읽지 못했어요")
    duration = max(duration, feats[-1].t + 1.0 / fps)
    shots = split_shots(feats, duration)
    if opts.mode == "tactical_cam":
        for s in shots:
            s.shot_type = "MAIN_WIDE"
    else:
        shots = classify_shots(shots)
    from app.broadcast.shots import shot_type_at

    mask: OverlayMask = ob.build(lambda t: shot_type_at(shots, t) == "MAIN_WIDE")
    segments = merge_segments(shots)
    periods = detect_periods(segments, duration, opts.second_half_start)
    n_chunks = max(1, math.ceil(duration / opts.chunk_sec))
    events = [{"t": p["start"], "label": "전반 시작" if p["period"] == 1 else "후반 시작", "kind": "period"} for p in periods] + replay_events(segments)
    wide_sec = sum(s["end"] - s["start"] for s in segments if s["shot_type"] == "MAIN_WIDE")
    meta: dict[str, Any] = {
        "job_id": job_id,
        "mode": opts.mode,
        "title": opts.title or video.name,
        "duration_sec": round(duration, 2),
        "sample_fps": fps,
        "chunk_sec": opts.chunk_sec,
        "n_chunks": n_chunks,
        "chunks_ready": 0,
        "periods": periods,
        "segments": segments,
        "non_tactical_segments": [s for s in segments if s["shot_type"] != "MAIN_WIDE"],
        "teams": {
            "home": {"name": "우리팀", "color": "#22e1ff", "formation": opts.home_formation},
            "away": {"name": "상대팀", "color": "#ff5d8f", "formation": opts.away_formation},
        },
        "events": sorted(events, key=lambda e: e["t"]),
        "overlay_mask": {"learned": mask.learned, "coverage": round(mask.coverage(), 3), "top_cut": mask.top_cut, "bottom_cut": mask.bottom_cut},
        "summary": {"main_wide_ratio": round(wide_sec / max(1e-6, duration), 3), "observed_ratio": None, "mean_homography_confidence": None, "imputer": None},
    }
    write_meta(job_dir, meta)

    # ---------------- pass 2: tactical frames ---------------------------------------------------
    detector = opts.detector or RTDETRDetector()
    tracker = ByteTrackAdapter(frame_rate=max(1, int(round(fps))))
    reid = SlotReID()
    imputer = make_imputer(opts.imputer)
    meta["summary"]["imputer"] = imputer.name
    home_key = opts.home_key or "team_a"
    state: dict[str, Any] = {"palette": None, "shirts": [], "home_ltr": None, "obs": 0, "slots": 0, "hc": [], "W": 0, "H": 0}
    period_b = periods[1]["start"] if len(periods) > 1 else math.inf

    def period_of(t: float) -> int:
        return 1 if t < period_b else 2

    def home_ltr_at(t: float) -> bool:
        base = state["home_ltr"] if state["home_ltr"] is not None else True
        return base if period_of(t) == 1 else not base

    def finalize(cidx: int, buf: list[_Frame], observer: FrameObserver) -> None:
        W, Hh = state["W"], state["H"]
        if state["palette"] is None and len(state["shirts"]) >= 30:
            state["palette"] = fit_palette(state["shirts"][:800])
            if state["palette"] is not None:
                away_key = "team_b" if home_key == "team_a" else "team_a"
                idx = {"team_a": 0, "team_b": 1}
                meta["teams"]["home"]["color"] = feature_to_hex(state["palette"].team_centers[idx[home_key]])
                meta["teams"]["away"]["color"] = feature_to_hex(state["palette"].team_centers[idx[away_key]])
        palette = state["palette"]
        mw = [fr for fr in buf if fr.shot_type == "MAIN_WIDE"]
        by_t: dict[float, tuple[np.ndarray, str]] = {}
        if len(observer.observations) >= 5 and W:
            scratch = [{"t": r["t"], "px_x": r["px_x"], "px_y": r["px_y"], "cls": "player"} for fr in mw for r in fr.rows]
            summ = apply_camera_model(observer.observations, W, Hh, [(cidx, scratch, [{"t": fr.t} for fr in mw])])
            if summ is not None:
                by_t = summ["_h_by_t"]
        hs = [by_t[round(fr.t, 4)][0] if round(fr.t, 4) in by_t else None for fr in mw]
        hc = [QUALITY[by_t[round(fr.t, 4)][1]] if round(fr.t, 4) in by_t else 0.0 for fr in mw]
        sm, sc = smooth_homographies(hs, hc, [fr.shot_i for fr in mw], W or 1, Hh or 1) if mw else ([], [])
        H_of = {id(fr): (h, c) for fr, h, c in zip(mw, sm, sc)}

        # pitch positions + team classes
        placed: dict[int, list[dict[str, Any]]] = {}
        for fr in mw:
            Hm, _ = H_of[id(fr)]
            if Hm is None:
                continue
            ps = []
            for r in fr.rows:
                g = _apply_h(Hm, r["px_x"], r["px_y"])
                if g is None or not (-1.5 <= g[0] <= 106.5 and -1.5 <= g[1] <= 69.5):
                    continue  # crowd, staff, substitutes
                ps.append({**r, "x": float(np.clip(g[0], 0, 105)), "y": float(np.clip(g[1], 0, 68))})
            placed[id(fr)] = ps
        if state["home_ltr"] is None and palette is not None:
            xs = {"HOME": [], "AWAY": []}
            for ps in placed.values():
                for p in ps:
                    c = team_class(palette, p.get("_feat"), p["x"], p["y"], home_key, True, p["cls"])
                    if c in xs:
                        xs[c].append(p["x"])
            if len(xs["HOME"]) > 50 and len(xs["AWAY"]) > 50:
                mid_t = buf[len(buf) // 2].t
                ltr_now = float(np.mean(xs["HOME"])) < float(np.mean(xs["AWAY"]))
                state["home_ltr"] = ltr_now if period_of(mid_t) == 1 else not ltr_now
                for p in periods:
                    p["home_attack_direction"] = ("ltr" if state["home_ltr"] else "rtl") if p["period"] == 1 else ("rtl" if state["home_ltr"] else "ltr")

        frames: list[dict[str, Any]] = []
        for fr in buf:
            per = period_of(fr.t)
            base = {"t": round(fr.t, 2), "period": per, "shot_type": fr.shot_type, "homography_confidence": 0.0, "fov_polygon": None, "ball": None, "players": []}
            if fr.shot_type != "MAIN_WIDE" or id(fr) not in placed:
                if fr.shot_type == "MAIN_WIDE" and id(fr) in H_of:
                    base["homography_confidence"] = H_of[id(fr)][1]
                frames.append(base)
                continue
            Hm, conf_h = H_of[id(fr)]
            state["hc"].append(conf_h)
            fov = fov_polygon(Hm, W, Hh, mask.top_cut, mask.bottom_cut)
            ltr = home_ltr_at(fr.t)
            by_team: dict[str, list[dict[str, Any]]] = {"home": [], "away": []}
            for p in placed[id(fr)]:
                c = team_class(palette, p.get("_feat"), p["x"], p["y"], home_key, ltr, p["cls"])
                side = side_of(c)
                if side is None:
                    continue  # referees are not drawn on the board
                is_gk = c.startswith("GK_")
                slot = 0 if is_gk else reid.slot_for(side, p["track_id"])
                by_team[side].append(
                    {
                        "id": -1,
                        "team": side,
                        "role": "GK" if is_gk else "PLAYER",
                        "slot": slot if not (slot == 0 and not is_gk) else -1,
                        "jersey": -1,
                        "x": round(p["x"], 2),
                        "y": round(p["y"], 2),
                        "status": "observed",
                        "confidence": round(float(min(1.0, p["conf"]) * (0.5 + 0.5 * conf_h)), 2),
                        "_track": p["track_id"],
                    }
                )
            ball = None
            if fr.balls:
                bc = []
                for bu, bv, bconf in fr.balls:
                    g = _apply_h(Hm, bu, bv)
                    if g is not None and 0 <= g[0] <= 105 and 0 <= g[1] <= 68:
                        bc.append((bconf, g))
                if bc:
                    bconf, g = max(bc)
                    ball = {"x": round(g[0], 2), "y": round(g[1], 2), "status": "observed", "confidence": round(float(bconf), 2)}
            players: list[dict[str, Any]] = []
            for side in ("home", "away"):
                obs = sorted(by_team[side], key=lambda q: -q["confidence"])[:11]
                gks = [q for q in obs if q["role"] == "GK"]
                for extra in gks[1:]:
                    extra["role"], extra["slot"] = "PLAYER", -1
                SlotReID.dedupe(obs)
                form = opts.home_formation if side == "home" else opts.away_formation
                team_ltr = ltr if side == "home" else not ltr
                inferred = imputer.impute(fr.t, side, form, team_ltr, obs, (ball["x"], ball["y"]) if ball else None, fov)
                tmpl = FORMATION_SLOTS.get(form) or FORMATION_SLOTS["4-3-3"]
                for q in obs:
                    s = int(q.get("slot", -1))
                    reid.observe(side, q.pop("_track"), s)
                    q["id"] = ((100 if side == "home" else 200) + s) if s >= 0 else -1
                    if s >= 0:
                        q["position"] = tmpl[s][0]
                players += obs + inferred
                state["obs"] += len(obs)
                state["slots"] += 11
            frames.append({**base, "homography_confidence": conf_h, "fov_polygon": [list(p) for p in fov] if fov else None, "ball": ball, "players": players})
        _fill_ball_gaps(frames)
        write_chunk(job_dir, cidx, cidx * opts.chunk_sec, min(duration, (cidx + 1) * opts.chunk_sec), frames)
        meta["chunks_ready"] = cidx + 1
        meta["summary"]["observed_ratio"] = round(state["obs"] / max(1, state["slots"]), 3)
        meta["summary"]["mean_homography_confidence"] = round(float(np.mean(state["hc"])), 3) if state["hc"] else None
        write_meta(job_dir, meta)

    shot_i = 0
    prev_shot = -1
    cur = 0
    buf: list[_Frame] = []
    observer = FrameObserver()
    for i, (t, img) in enumerate(iter_frames(video, fps=fps, max_width=opts.max_width)):
        if i % 25 == 0 and cancelled():
            raise BroadcastCancelled()
        cidx = min(n_chunks - 1, int(t // opts.chunk_sec))
        if cidx != cur:
            finalize(cur, buf, observer)
            cur, buf, observer = cidx, [], FrameObserver()
        while shot_i + 1 < len(shots) and t >= shots[shot_i].end:
            shot_i += 1
        st = shots[shot_i].shot_type
        fr = _Frame(t, shot_i, st)
        state["H"], state["W"] = img.shape[:2]
        if st == "MAIN_WIDE":
            if shot_i != prev_shot:
                tracker.reset()
                reid.new_shot()
                prev_shot = shot_i
            dets = detector.detect(img)
            dets = [d for d in dets if not mask.contains(*(d.center if d.cls == "ball" else d.bottom_center), state["W"], state["H"])]
            people = [d for d in dets if d.cls != "ball"]
            observer.observe(t, img, [(d.x1, d.y1, d.x2, d.y2) for d in people])
            for td in tracker.update(people):
                box = (td.det.x1, td.det.y1, td.det.x2, td.det.y2)
                feat, _ = torso_feature(img, box)
                if feat is not None and state["palette"] is None and len(state["shirts"]) < 800:
                    state["shirts"].append(feat)
                u, v = td.det.bottom_center
                fr.rows.append({"t": t, "track_id": td.track_id, "cls": td.det.cls, "px_x": u, "px_y": v, "conf": td.det.conf, "_feat": feat})
            fr.balls = [(d.center[0], d.center[1], d.conf) for d in dets if d.cls == "ball"]
        buf.append(fr)
        if i % 25 == 0:
            frac = min(1.0, t / max(1.0, duration))
            el = time.monotonic() - t_start
            prog = 0.2 + 0.78 * frac
            eta = int(el / max(0.05, prog) * (1 - prog))
            emit("tracking", prog, cur + 1, n_chunks, f"{cur + 1}/{n_chunks} 구간 · 남은 시간 약 {max(1, eta // 60)}분")
            if progress:
                state["eta"] = eta
    if buf:
        finalize(cur, buf, observer)
    emit("done", 1.0, n_chunks, n_chunks, "분석 완료")
    return meta


def _fill_ball_gaps(frames: list[dict[str, Any]], max_gap: float = 1.5) -> None:
    """Short gaps in the ball between two observed positions are linearly inferred (status 'inferred')."""
    seen = [i for i, f in enumerate(frames) if f["ball"] is not None]
    for a, b in zip(seen, seen[1:]):
        ta, tb = frames[a]["t"], frames[b]["t"]
        if b - a < 2 or tb - ta > max_gap:
            continue
        ba, bb = frames[a]["ball"], frames[b]["ball"]
        for k in range(a + 1, b):
            if frames[k]["shot_type"] != "MAIN_WIDE" or not frames[k]["players"]:
                continue
            u = (frames[k]["t"] - ta) / (tb - ta)
            frames[k]["ball"] = {"x": round(ba["x"] + u * (bb["x"] - ba["x"]), 2), "y": round(ba["y"] + u * (bb["y"] - ba["y"]), 2), "status": "inferred", "confidence": 0.4}
