"""Broadcast (90-minute) pipeline pieces: imputation, geometry, field of view, smoothing, shots, API."""
from __future__ import annotations

import gzip
import json
import time
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.broadcast.fov import fov_polygon
from app.broadcast.geometry import clip_to_pitch, convex_hull, point_in_polygon, push_outside
from app.broadcast.imputation import FORMATION_SLOTS, FormationImputer, make_imputer
from app.broadcast.overlay_mask import OverlayMaskBuilder, default_mask
from app.broadcast.pipeline import _fill_ball_gaps, detect_periods, replay_events
from app.broadcast.shots import FrameFeat, classify_shots, merge_segments, split_shots
from app.broadcast.smoothing import smooth_homographies

FOV = [(30.0, 0.0), (75.0, 0.0), (65.0, 62.0), (40.0, 62.0)]


def test_formation_slots_shared_with_browser() -> None:
    assert {"4-3-3", "4-2-3-1", "3-4-2-1"} <= set(FORMATION_SLOTS)
    assert all(len(v) == 11 and v[0][0] == "GK" for v in FORMATION_SLOTS.values())


def test_imputer_fills_eleven_outside_the_view() -> None:
    imp = FormationImputer()
    observed = [
        {"id": 1, "team": "home", "x": 50.0, "y": 30.0, "slot": -1, "status": "observed", "confidence": 0.9},
        {"id": 2, "team": "home", "x": 55.0, "y": 40.0, "slot": -1, "status": "observed", "confidence": 0.9},
        {"id": 3, "team": "home", "x": 45.0, "y": 20.0, "slot": 6, "status": "observed", "confidence": 0.9},
    ]
    out = imp.impute(10.0, "home", "4-3-3", True, observed, (52.0, 34.0), FOV)
    assert len(out) + len(observed) == 11
    assert all(p["status"] == "inferred" and 0.15 <= p["confidence"] <= 0.85 for p in out)
    assert all(not point_in_polygon((p["x"], p["y"]), FOV) for p in out)
    assert all(0 <= p["x"] <= 105 and 0 <= p["y"] <= 68 for p in out)
    assert all(o["slot"] > 0 for o in observed), "outfield players never take the goalkeeper slot"
    assert len({o["slot"] for o in observed} | {p["slot"] for p in out}) == 11


def test_imputer_memory_raises_confidence_and_plugin_registry() -> None:
    imp = make_imputer()
    seen = [{"id": 7, "team": "away", "x": 20.0, "y": 10.0, "slot": 2, "status": "observed", "confidence": 0.9}]
    imp.impute(0.0, "away", "3-4-2-1", False, seen, None, None)
    later = imp.impute(2.0, "away", "3-4-2-1", False, [], None, FOV)
    p2 = next(p for p in later if p["slot"] == 2)
    assert p2["confidence"] > 0.4 and p2["id"] == 7


def test_geometry_helpers() -> None:
    hull = convex_hull([(0, 0), (10, 0), (10, 10), (0, 10), (5, 5)])
    assert len(hull) == 4
    clipped = clip_to_pitch([(-10, -10), (120, -10), (120, 80), (-10, 80)])
    assert sorted(clipped) == sorted([(0.0, 0.0), (105.0, 0.0), (105.0, 68.0), (0.0, 68.0)])
    assert not point_in_polygon(push_outside((52, 30), FOV), FOV)


def test_fov_polygon_from_homography() -> None:
    # image 1050x680 mapped 1:10 onto the pitch: the view is the whole pitch
    H = np.array([[0.1, 0, 0], [0, 0.1, 0], [0, 0, 1.0]])
    poly = fov_polygon(H, 1050, 680)
    assert poly is not None and len(poly) == 4
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    assert min(xs) < 1 and max(xs) > 104 and min(ys) < 1 and max(ys) > 67
    # cutting the bottom 25 % (a caption band) shrinks the view
    poly2 = fov_polygon(H, 1050, 680, bottom_cut=0.25)
    assert max(p[1] for p in poly2) < 52


def test_smoothing_rejects_a_spike() -> None:
    base = np.array([[0.1, 0, 0], [0, 0.1, 0], [0, 0, 1.0]])
    hs = []
    for i in range(10):
        h = base.copy()
        h[0, 2] = i * 0.2  # slow pan
        hs.append(h)
    spike = base.copy()
    spike[0, 2] = 40.0
    hs[5] = spike
    sm, conf = smooth_homographies(hs, [0.85] * 10, [0] * 10, 1000, 600)
    assert conf[5] == pytest.approx(0.3)  # rejected, then filled from neighbours
    assert abs(sm[5][0, 2] - 1.0) < 1.0


def _feat(t: float, grass: float, blob: float, top: float = 0.15, cut: bool = False) -> FrameFeat:
    return FrameFeat(t, grass, top, blob, cut)


def test_shot_classification_rules() -> None:
    feats = [_feat(i * 0.2, 0.85, 0.08, cut=(i == 0)) for i in range(100)]  # wide 0-20
    feats += [_feat(20 + i * 0.2, 0.3, 0.4, cut=(i == 0)) for i in range(25)]  # close-up 20-25
    feats += [_feat(25 + i * 0.2, 0.0, 0.0, cut=(i == 0)) for i in range(2)]  # logo wipe 0.4 s
    feats += [_feat(25.4 + i * 0.2, 0.8, 0.1, cut=(i == 0)) for i in range(40)]  # replay 8 s
    feats += [_feat(33.4 + i * 0.2, 0.0, 0.0, cut=(i == 0)) for i in range(2)]
    feats += [_feat(33.8 + i * 0.2, 0.85, 0.08, cut=(i == 0)) for i in range(50)]
    feats += [_feat(43.8 + i * 0.2, 0.1, 0.0, cut=(i == 0)) for i in range(20)]  # crowd
    feats += [_feat(47.8 + i * 0.2, 0.7, 0.2, top=0.5, cut=(i == 0)) for i in range(20)]  # low angle
    segs = merge_segments(classify_shots(split_shots(feats, 51.8)))
    assert [s["shot_type"] for s in segs] == ["MAIN_WIDE", "CLOSEUP", "REPLAY", "MAIN_WIDE", "OTHER", "LOW_ANGLE"]
    ev = replay_events(segs)
    assert ev and ev[0]["t"] == pytest.approx(17.0)


def test_periods_and_ball_gaps() -> None:
    segs = [{"start": 0, "end": 2700, "shot_type": "MAIN_WIDE"}, {"start": 2700, "end": 3000, "shot_type": "OTHER"}, {"start": 3000, "end": 5700, "shot_type": "MAIN_WIDE"}]
    p = detect_periods(segs, 5700, None)
    assert [q["period"] for q in p] == [1, 2] and p[1]["start"] == 3000
    assert len(detect_periods(segs[:1], 600, None)) == 1
    frames = [{"t": i * 0.2, "shot_type": "MAIN_WIDE", "players": [1], "ball": None} for i in range(5)]
    frames[0]["ball"] = {"x": 10, "y": 10, "status": "observed", "confidence": 0.9}
    frames[4]["ball"] = {"x": 14, "y": 10, "status": "observed", "confidence": 0.9}
    _fill_ball_gaps(frames)
    assert frames[2]["ball"]["status"] == "inferred" and frames[2]["ball"]["x"] == pytest.approx(12)


def test_overlay_mask_learns_a_still_scoreboard() -> None:
    rng = np.random.default_rng(1)
    b = OverlayMaskBuilder(min_frames=10)
    for i in range(40):
        img = rng.integers(0, 255, (360, 640, 3), dtype=np.uint8)
        img[200:] = (40, 150, 40)
        img[10:40, 20:200] = (30, 30, 30)  # scoreboard
        b.add(i * 0.2, img)
    m = b.build()
    assert m.learned and m.contains(100, 25, 640, 360) and not m.contains(400, 300, 640, 360)
    assert default_mask().contains(10, 10, 1920, 1080)


def _tiny_video(path: Path, seconds: int = 8) -> None:
    w, h = 640, 360
    vw = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (w, h))
    for i in range(seconds * 10):
        img = np.zeros((h, w, 3), np.uint8)
        img[:] = (50, 140, 50)
        cv2.line(img, (0, 80), (w, 80), (240, 240, 240), 2)
        for k in range(6):
            x = 60 + k * 90 + (i % 20)
            col = (40, 40, 200) if k % 2 else (200, 200, 200)
            cv2.rectangle(img, (x, 180), (x + 10, 212), col, -1)
        vw.write(img)
    vw.release()


def test_api_analyze_status_meta_chunks(tmp_path: Path) -> None:
    from app.jobs import manager as mgr_mod
    from app.jobs.manager import JobManager
    from app.main import app

    mgr = JobManager(base_dir=tmp_path)
    app.dependency_overrides[mgr_mod.get_job_manager] = lambda: mgr
    try:
        client = TestClient(app)
        assert client.post("/api/jobs/analyze", data={"mode": "x"}).status_code == 400
        assert client.post("/api/jobs/analyze", data={"home_formation": "9-9-9"}, files={"file": ("a.mp4", b"0", "video/mp4")}).status_code == 400
        vid = tmp_path / "TEST_중계화면.mp4"
        _tiny_video(vid)
        with open(vid, "rb") as f:
            r = client.post("/api/jobs/analyze", data={"mode": "broadcast_90m", "sample_fps": "5", "chunk_sec": "60", "away_formation": "4-2-3-1"}, files={"file": ("TEST_중계화면.mp4", f, "video/mp4")})
        assert r.status_code == 200, r.text
        job_id = r.json()["job_id"]
        st = {}
        for _ in range(240):
            st = client.get(f"/api/jobs/{job_id}/status").json()
            if st["stage"] in ("done", "error", "cancelled"):
                break
            time.sleep(0.25)
        assert st["stage"] == "done", st
        assert st["chunks_ready"] == 1 and st["completed_chunks"] == [0]
        meta = client.get(f"/api/jobs/{job_id}/meta").json()
        assert meta["schema"] == "tactix.broadcast/1" and meta["n_chunks"] == 1
        assert meta["teams"]["away"]["formation"] == "4-2-3-1"
        ch = client.get(f"/api/jobs/{job_id}/chunks/0")
        assert ch.status_code == 200
        body = ch.json()  # httpx decodes Content-Encoding: gzip
        assert body["chunk_idx"] == 0 and len(body["frames"]) >= 35
        assert all(set(f) >= {"t", "shot_type", "homography_confidence", "fov_polygon", "ball", "players"} for f in body["frames"])
        assert client.get(f"/api/jobs/{job_id}/chunks/5").status_code == 425
    finally:
        app.dependency_overrides.clear()
