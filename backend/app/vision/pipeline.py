"""Chunked end-to-end CV pipeline connecting ingest -> vision -> Parquet -> analytics (SPEC 7 & 8.1)."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.analytics.engine import compute_tactical_metrics
from app.config import PITCH_L, PITCH_W
from app.ingest.frame_stream import iter_sampled_frames, probe_video
from app.ingest.scene_cut import SceneCutDetector
from app.jobs.manager import JobManager, JobRecord
from app.storage.parquet_store import write_chunk
from app.storage.project_store import load_project_state, project_dir, save_metrics, save_project_state
from app.vision.ball import clean_and_interpolate_ball
from app.vision.detectors.rtdetr import RTDETRDetector
from app.vision.id_resolver import TrackSummary, propose_id_merges
from app.vision.ocr.parseq import ParseqJerseyOCR, TrackJerseyVoter
from app.vision.broadcast_camera import FrameObserver, _apply_h, apply_camera_model
from app.vision.team_roster import assign_roster, fit_palette, palette_preview, torso_feature
from app.vision.ball import BallROIPredictor
from app.vision.pitch_homography import HomographyPropagator, project_points
from app.vision.team_classifier import TeamClassifier, extract_torso_lab
from app.vision.trackers.bytetrack import ByteTrackAdapter


def process_video_sync(
    video_path: Path,
    project_dir_path: Path,
    state: dict[str, Any],
    sample_fps: float = 10.0,
    chunk_sec: float = 240.0,
    progress_cb: Any = None,
) -> dict[str, Any]:
    """Synchronous chunked CV processor (usable in tests or background thread)."""
    info = probe_video(video_path)
    state["source"]["fingerprint"].update(
        {
            "duration_sec": info["duration_sec"],
            "fps": info["fps"],
            "width": info["width"],
            "height": info["height"],
        }
    )
    if state.get("periods"):
        state["periods"][0]["end_sec"] = info["duration_sec"]

    cut_det = SceneCutDetector()
    detector = RTDETRDetector()
    tracker = ByteTrackAdapter(frame_rate=max(1, int(round(sample_fps))))
    homog = HomographyPropagator()
    kfs = state.get("calibration", {}).get("keyframes", [])
    if kfs:
        homog.set_keyframes(kfs)

    # Without user calibration, model the broadcast camera (pan/tilt/zoom) instead of mapping the
    # whole frame onto the whole pitch; positions are recomputed from pixels after the pass.
    observer = None if kfs else FrameObserver()

    team_clf = TeamClassifier()
    ocr = ParseqJerseyOCR()
    voter = TrackJerseyVoter()

    chunks_data: list[tuple[int, list[dict[str, Any]], list[dict[str, Any]]]] = []
    # v3: shirt colours (team palette), per-row features, ball candidates for re-projection
    shirt_samples: list[tuple[np.ndarray, np.ndarray]] = []
    palette = None
    row_feats: dict[int, Any] = {}
    home_key = (state.get("team_setup") or {}).get("home_key")
    ball_roi = BallROIPredictor()
    all_ball_cands: list[tuple[float, list[tuple[float, float, float, float, float, float]]]] = []
    # Buffer first 30s samples to fit team K-means
    fitted = False
    early_feats: list[np.ndarray] = []

    est_chunks = max(1, int(np.ceil(max(1.0, info["duration_sec"]) / chunk_sec)))
    est_frames = max(1, int(round(max(1.0, info["duration_sec"]) * sample_fps)))

    chunk_idx = 0
    next_boundary = chunk_sec
    timestamps: list[float] = []
    raw_player_rows: list[dict[str, Any]] = []
    ball_cands_per_frame: list[list[tuple[float, float, float, float, float, float]]] = []
    frame_meta_rows: list[dict[str, Any]] = []

    def _flush_chunk(c_idx: int) -> None:
        cleaned_balls = clean_and_interpolate_ball(timestamps, ball_cands_per_frame)
        for bp in cleaned_balls:
            if bp is not None:
                raw_player_rows.append(
                    {
                        "t": bp.t,
                        "period": 1,
                        "track_id": -1,
                        "role_slot": -1,
                        "jersey_num": -1,
                        "cls": "ball",
                        "team": "none",
                        "x": bp.x,
                        "y": bp.y,
                        "px_x": bp.px_x,
                        "px_y": bp.px_y,
                        "conf": bp.conf,
                        "interpolated": bp.interpolated,
                        "airborne_suspected": bp.airborne_suspected,
                    }
                )
        chunks_data.append((c_idx, list(raw_player_rows), list(frame_meta_rows)))
        timestamps.clear()
        raw_player_rows.clear()
        ball_cands_per_frame.clear()
        frame_meta_rows.clear()

    for f_i, sf in enumerate(iter_sampled_frames(video_path, sample_fps=sample_fps)):
        t = sf.t
        img = sf.image
        while t >= next_boundary and timestamps:
            _flush_chunk(chunk_idx)
            chunk_idx += 1
            next_boundary += chunk_sec

        timestamps.append(t)
        if progress_cb and (f_i % 20 == 0):
            frac = min(1.0, (f_i + 1) / est_frames)
            progress_cb("tracking", min(0.82, 0.1 + 0.72 * frac), chunk_idx + 1, est_chunks)

        is_cut, _, _ = cut_det.update(img)
        if is_cut:
            tracker.reset()

        dets = detector.detect(img)
        p_boxes = [(d.x1, d.y1, d.x2, d.y2) for d in dets if d.cls != "ball"]
        H, hq, _ = homog.step(t, img, p_boxes, scene_cut=is_cut)
        if observer is not None:
            ob = observer.observe(t, img, p_boxes)
            if ob.cut and not is_cut:
                # shot change seen by the colour histogram: start tracks afresh
                is_cut = True
                tracker.reset()

        tracked = tracker.update(dets)

        frame_labs: list[tuple[int, str, np.ndarray | None, tuple[float, float, float, float]]] = []
        for td in tracked:
            box = (td.det.x1, td.det.y1, td.det.x2, td.det.y2)
            lab = extract_torso_lab(img, box)
            if not fitted and td.det.cls == "player" and lab is not None:
                early_feats.append(lab)
                team_clf.add_sample(lab)
            feat, crop = torso_feature(img, box)
            if feat is not None and palette is None and len(shirt_samples) < 400:
                shirt_samples.append((feat, crop))
            frame_labs.append((td.track_id, td.det.cls, lab, box))
            row_feats[td.track_id] = feat

            if td.det.cls == "player":
                x1, y1, x2, y2 = [max(0, int(v)) for v in box]
                crop = img[y1 : y1 + max(1, int((y2 - y1) * 0.6)), x1:x2]
                if ocr.is_eligible(td.det.height, crop):
                    reading = ocr.read_crop(crop)
                    if reading is not None:
                        voter.add_observation("home", td.track_id, reading)

        if not fitted and (t >= 30.0 or len(early_feats) >= 24):
            fitted = team_clf.fit()
        if palette is None and len(shirt_samples) >= 60 and (t >= 20.0 or len(shirt_samples) >= 400):
            palette = fit_palette([f for f, _ in shirt_samples])
            if palette is not None:
                _publish_team_preview(state, palette, shirt_samples, home_key)
                if progress_cb:
                    progress_cb("teams_ready", min(0.82, 0.1 + 0.72 * min(1.0, (f_i + 1) / est_frames)), chunk_idx + 1, est_chunks)

        vis_h = 0
        vis_a = 0
        if tracked:
            bcs = np.array([td.det.bottom_center for td in tracked], dtype=np.float64)
            pitch_pts = project_points(H, bcs)
            for td, px_pt, (_, _, lab, _) in zip(tracked, pitch_pts, frame_labs):
                px_x, px_y = td.det.bottom_center
                mx = float(np.clip(px_pt[0], 0.0, PITCH_L))
                my = float(np.clip(px_pt[1], 0.0, PITCH_W))
                tm = team_clf.predict(lab, cls_name=td.det.cls, track_id=td.track_id) if fitted else ("home" if td.det.cls == "goalkeeper" else "none")
                if td.det.cls == "player":
                    if tm == "home":
                        vis_h += 1
                    elif tm == "away":
                        vis_a += 1
                raw_player_rows.append(
                    {
                        "t": t,
                        "period": 1,
                        "track_id": td.track_id,
                        "role_slot": -1,
                        "jersey_num": -1,
                        "cls": td.det.cls,
                        "team": tm,
                        "x": mx,
                        "y": my,
                        "px_x": px_x,
                        "px_y": px_y,
                        "conf": td.det.conf,
                        "interpolated": False,
                        "airborne_suspected": False,
                        "_feat": row_feats.get(td.track_id),
                    }
                )
        row_feats.clear()

        b_dets = [d for d in dets if d.cls == "ball"]
        if not b_dets and not is_cut:
            # far balls are often missed: look again at full resolution around the predicted position
            re = ball_roi.redetect(img, t)
            if re is not None:
                b_dets = [re]
        if is_cut:
            ball_roi.reset()
        b_list: list[tuple[float, float, float, float, float, float]] = []
        if b_dets:
            b_centers = np.array([d.center for d in b_dets], dtype=np.float64)
            b_pitch = project_points(H, b_centers)
            for bd, bp in zip(b_dets, b_pitch):
                cx, cy = bd.center
                b_list.append(
                    (
                        float(np.clip(bp[0], 0.0, PITCH_L)),
                        float(np.clip(bp[1], 0.0, PITCH_W)),
                        cx,
                        cy,
                        max(bd.x2 - bd.x1, bd.y2 - bd.y1),
                        bd.conf,
                    )
                )
        ball_cands_per_frame.append(b_list)
        ball_roi.update(t, [(c[2], c[3], c[5]) for c in b_list])
        all_ball_cands.append((t, b_list))

        frame_meta_rows.append(
            {
                "t": t,
                "scene_cut": is_cut,
                "homography_quality": hq,
                "H": H.reshape(-1).tolist(),
                "visible_home": vis_h,
                "visible_away": vis_a,
            }
        )

    if timestamps:
        _flush_chunk(chunk_idx)

    camera_summary: dict[str, Any] | None = None
    h_by_t = None
    if observer is not None:
        camera_summary = apply_camera_model(observer.observations, info["width"], info["height"], chunks_data)
        if camera_summary is not None:
            h_by_t = camera_summary.pop("_h_by_t")
            state.setdefault("calibration", {})["auto_camera"] = camera_summary
    if h_by_t is not None:
        _rebuild_ball_rows(chunks_data, all_ball_cands, h_by_t)

    # v3: shirt-colour teams, goalkeepers, referees, 11-per-team cap and re-identification
    roster_summary = None
    if palette is None and len(shirt_samples) >= 6:
        palette = fit_palette([f for f, _ in shirt_samples])
        if palette is not None:
            _publish_team_preview(state, palette, shirt_samples, home_key)
    if palette is not None:
        # the user may have picked 'our team' while the analysis was running
        try:
            disk = load_project_state(state["project_id"])
            dts = (disk or {}).get("team_setup") or {}
            if dts.get("confirmed") and dts.get("home_key") in ("team_a", "team_b"):
                home_key = dts["home_key"]
                state.setdefault("team_setup", {})["confirmed"] = True
        except Exception:
            pass
        all_rows = [r for _, p_rows, _ in chunks_data for r in p_rows]
        roster_summary = assign_roster(all_rows, palette, home=home_key)
        kept_ids = {id(r) for r in all_rows}
        for _, p_rows, f_rows in chunks_data:
            p_rows[:] = [r for r in p_rows if id(r) in kept_ids]
            counts: dict[tuple[float, str], int] = {}
            for r in p_rows:
                if r.get("cls") in ("player", "goalkeeper"):
                    k = (round(float(r["t"]), 4), r["team"])
                    counts[k] = counts.get(k, 0) + 1
            for fr in f_rows:
                ft = round(float(fr["t"]), 4)
                fr["visible_home"] = counts.get((ft, "home"), 0)
                fr["visible_away"] = counts.get((ft, "away"), 0)
        ts = state.setdefault("team_setup", {})
        ts["home_key"] = roster_summary["home"]
        pal = ts.get("palette", {})
        if ts.get("colors") and pal:
            away_key = "team_b" if roster_summary["home"] == "team_a" else "team_a"
            ts["colors"]["home"] = pal.get(roster_summary["home"])
            ts["colors"]["away"] = pal.get(away_key)
            crops = ts["colors"].get("sample_crops_base64", {})
            crops["home"] = crops.get(roster_summary["home"], [])
            crops["away"] = crops.get(away_key, [])
        ts["roster_summary"] = {k: v for k, v in roster_summary.items() if k != "home"}
    else:
        for _, p_rows, _ in chunks_data:
            for r in p_rows:
                r.pop("_feat", None)

    # Late K-means fit if <24 samples were seen before 30s
    if not fitted:
        fitted = team_clf.fit()

    resolved_jerseys = voter.resolve_all()

    all_t_dfs: list[pd.DataFrame] = []
    all_f_dfs: list[pd.DataFrame] = []
    for chunk_idx, p_rows, f_rows in chunks_data:
        t_df = pd.DataFrame(p_rows)
        f_df = pd.DataFrame(f_rows)
        if not t_df.empty:
            # Apply track-level team majority vote and resolved jersey numbers
            for idx_row, row in t_df[t_df["cls"] != "ball"].iterrows():
                tid = int(row["track_id"])
                maj_team = str(row["team"]) if roster_summary is not None else team_clf.track_majority_team(tid, fallback=str(row["team"]))
                t_df.at[idx_row, "team"] = maj_team
                j_info = resolved_jerseys.get((maj_team, tid)) or resolved_jerseys.get(("home", tid))
                if j_info is not None:
                    t_df.at[idx_row, "jersey_num"] = j_info[0]
        write_chunk(project_dir_path, chunk_idx, t_df, f_df)
        all_t_dfs.append(t_df)
        all_f_dfs.append(f_df)

    full_tracks = pd.concat(all_t_dfs, ignore_index=True) if all_t_dfs else pd.DataFrame()
    full_frames = pd.concat(all_f_dfs, ignore_index=True) if all_f_dfs else pd.DataFrame()

    # Propose ID merges (auto-merge high-conf jersey matches)
    if not full_tracks.empty:
        summaries: list[TrackSummary] = []
        for (tm, tid), grp in full_tracks[full_tracks["cls"] == "player"].groupby(["team", "track_id"]):
            g = grp.sort_values("t")
            j_vals = g[g["jersey_num"] > 0]["jersey_num"]
            j_num = int(j_vals.mode().iloc[0]) if not j_vals.empty else None
            summaries.append(
                TrackSummary(
                    track_id=int(tid),
                    team=str(tm),
                    t_start=float(g["t"].iloc[0]),
                    t_end=float(g["t"].iloc[-1]),
                    start_pos=(float(g["x"].iloc[0]), float(g["y"].iloc[0])),
                    end_pos=(float(g["x"].iloc[-1]), float(g["y"].iloc[-1])),
                    jersey_num=j_num,
                    jersey_conf=0.9 if j_num is not None else 0.0,
                    role_slot=-1,
                )
            )
        merge_info = propose_id_merges(summaries)
        if merge_info["auto_merges"]:
            state["id_merges"].extend(merge_info["auto_merges"])

    metrics, enriched = compute_tactical_metrics(
        full_tracks, full_frames, project_state=state, return_enriched_tracks=True
    )
    if not enriched.empty and chunks_data:
        # Rewrite chunks with enriched role_slot
        from app.storage.parquet_store import write_all_chunks

        write_all_chunks(project_dir_path, enriched, full_frames)

    # Persist auto-detected pitch keyframe when user hasn't supplied manual keyframes yet. Skipped when the
    # broadcast camera model placed the players: the turf trapezoid shows only the part of the pitch the
    # camera sees, so storing it as a keyframe would pin a panning camera to one view again.
    if camera_summary is None and not state.get("calibration", {}).get("keyframes") and homog.auto_keyframes:
        state.setdefault("calibration", {})["keyframes"] = [homog.auto_keyframes[0]]

    save_project_state(state)
    save_metrics(state["project_id"], metrics)
    return {
        "metrics": metrics,
        "needs_calibration_at": (
            homog.flagged_timestamps
            if camera_summary is None or camera_summary["touchline_ratio"] < 0.5
            else []
        ),
        "camera": camera_summary,
    }


async def run_video_pipeline(
    mgr: JobManager,
    job: JobRecord,
    video_path: Path,
) -> None:
    pdir = project_dir(job.project_id, base_dir=mgr.base_dir)
    state = load_project_state(job.project_id, base_dir=mgr.base_dir) or {}
    loop = asyncio.get_running_loop()

    def _progress_cb(stage: str, prog: float, chunk: int, total: int) -> None:
        asyncio.run_coroutine_threadsafe(
            mgr.emit(job, stage=stage, progress=prog, chunk=chunk, chunks_total=total, message=f"Processing chunk {chunk}/{total}"),
            loop,
        )

    await mgr.emit(job, stage="decoding", progress=0.08, message="Opening video stream")
    res = await asyncio.to_thread(
        process_video_sync,
        video_path,
        pdir,
        state,
        10.0,
        240.0,
        _progress_cb,
    )
    save_project_state(state, base_dir=mgr.base_dir)
    save_metrics(job.project_id, res["metrics"], base_dir=mgr.base_dir)

    if res["needs_calibration_at"]:
        await mgr.emit(
            job,
            stage="needs_calibration",
            progress=0.9,
            needs_calibration_at=res["needs_calibration_at"],
            message="경기장 자동 인식이 불안정합니다. '위치 맞추기' 탭에서 영상 속 경기장 지점을 4곳 이상 찍어 맞춰 주세요.",
        )
    else:
        await mgr.emit(job, stage="done", progress=1.0, message="분석 완료")


def _publish_team_preview(state: dict[str, Any], palette: Any, samples: list, home_key: str | None) -> None:
    """Store the recognised colours (+ shirt thumbnails) so the app can ask which one is 'our team'."""
    prev = palette_preview(palette, samples, home_key or "team_a")
    hexes = {t["key"]: {"hex": t["hex"], "share": t["share"]} for t in prev["teams"]}
    crops = {t["key"]: t["thumbs"] for t in prev["teams"]}
    ref = prev["excluded"][0] if prev["excluded"] else None
    hk = home_key or "team_a"
    ak = "team_b" if hk == "team_a" else "team_a"
    ts = state.setdefault("team_setup", {})
    ts["palette"] = hexes
    ts["colors"] = {
        "home": hexes[hk],
        "away": hexes[ak],
        "referee": {"hex": ref["hex"]} if ref else None,
        "sample_crops_base64": {
            "home": crops[hk],
            "away": crops[ak],
            "referee": ref["thumbs"] if ref else [],
            "team_a": crops["team_a"],
            "team_b": crops["team_b"],
        },
    }
    ts.setdefault("home_key", home_key)
    ts.setdefault("confirmed", False)
    try:
        save_project_state(state)
    except Exception:  # the preview is best effort; the final state is saved at the end
        pass


def _rebuild_ball_rows(chunks_data: list, all_ball_cands: list, h_by_t: dict) -> None:
    """Project ball candidates with the per-frame camera pose, then gate (38 m/s) and fill gaps (0.5 s)."""
    ts: list[float] = []
    cands: list[list[tuple[float, float, float, float, float, float]]] = []
    for t, cl in all_ball_cands:
        hit = h_by_t.get(round(float(t), 4))
        out = []
        if hit is not None:
            for _, _, u, v, size, conf in cl:
                g = _apply_h(hit[0], u, v)
                if g is not None and -0.5 <= g[0] <= PITCH_L + 0.5 and -0.5 <= g[1] <= PITCH_W + 0.5:
                    out.append((float(np.clip(g[0], 0, PITCH_L)), float(np.clip(g[1], 0, PITCH_W)), u, v, size, conf))
        ts.append(t)
        cands.append(out)
    cleaned = clean_and_interpolate_ball(ts, cands)
    chunk_of_t: dict[float, list] = {}
    for _, p_rows, f_rows in chunks_data:
        for fr in f_rows:
            chunk_of_t[round(float(fr["t"]), 4)] = p_rows
    for bp in cleaned:
        if bp is None:
            continue
        target = chunk_of_t.get(round(float(bp.t), 4))
        if target is None:
            continue
        target.append(
            {
                "t": bp.t,
                "period": 1,
                "track_id": -1,
                "role_slot": -1,
                "jersey_num": -1,
                "cls": "ball",
                "team": "none",
                "x": bp.x,
                "y": bp.y,
                "px_x": bp.px_x,
                "px_y": bp.px_y,
                "conf": bp.conf,
                "interpolated": bp.interpolated,
                "airborne_suspected": bp.airborne_suspected,
            }
        )
