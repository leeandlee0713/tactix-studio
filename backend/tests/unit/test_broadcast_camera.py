"""Broadcast camera model: geometry round trips and an end-to-end check on a synthetic TV clip.

The old default mapped the whole picture onto the whole pitch, so a panning camera made every
player slide (median error ~27 m on this clip). The camera model must keep errors to a couple of metres.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from app.ingest.frame_stream import iter_sampled_frames
from app.vision.broadcast_camera import (
    FrameObserver,
    Pose,
    Rig,
    apply_camera_model,
    pixel_to_ground,
    solve_pan_tilt,
    world_to_pixel,
)
from app.vision.detectors.rtdetr import RTDETRDetector
from tests.fixtures.synthetic.broadcast_video import render

W, H = 1280, 720


def test_pixel_ground_round_trip() -> None:
    rig = Rig(52.5, 30.0, 20.0)
    pose = Pose(1900.0, math.radians(-14), math.radians(19), W / 2, H / 2)
    for x, y in [(30.0, 10.0), (52.5, 34.0), (80.0, 55.0)]:
        px = world_to_pixel(rig, pose, x, y)
        assert px is not None
        g = pixel_to_ground(rig, pose, *px)
        assert g is not None
        assert abs(g[0] - x) < 1e-6 and abs(g[1] - y) < 1e-6


def test_pan_tilt_from_far_touchline() -> None:
    rig = Rig(52.5, 30.0, 20.0)
    true = Pose(2000.0, math.radians(12), math.radians(18), W / 2, H / 2)
    a = world_to_pixel(rig, true, 20.0, 0.0)
    b = world_to_pixel(rig, true, 70.0, 0.0)
    assert a and b
    s = (b[1] - a[1]) / (b[0] - a[0])
    line = (a[1] - s * a[0], s)
    pan, tilt, ok = solve_pan_tilt(rig, true.f, true.cx, true.cy, W, line)
    assert ok
    assert abs(math.degrees(pan - true.pan)) < 0.2
    assert abs(math.degrees(tilt - true.tilt)) < 0.2


@pytest.fixture(scope="module")
def tv_clip(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict]:
    d = tmp_path_factory.mktemp("tv")
    mp4, js = d / "clip.mp4", d / "truth.json"
    render(mp4, js, seconds=16.0)
    return mp4, json.loads(js.read_text())


def test_panning_clip_positions_within_a_few_metres(tv_clip: tuple[Path, dict]) -> None:
    mp4, truth = tv_clip
    det = RTDETRDetector()
    obs = FrameObserver()
    rows: list[dict] = []
    frames: list[dict] = []
    for sf in iter_sampled_frames(mp4, sample_fps=5.0):
        boxes = [(d.x1, d.y1, d.x2, d.y2) for d in det.detect(sf.image) if d.cls != "ball"]
        obs.observe(sf.t, sf.image, boxes)
        frames.append({"t": sf.t, "H": [], "homography_quality": 0.0})
        for x1, y1, x2, y2 in boxes:
            rows.append({"t": sf.t, "px_x": (x1 + x2) / 2, "px_y": y2, "x": 0.0, "y": 0.0})

    summary = apply_camera_model(obs.observations, W, H, [(0, rows, frames)])
    assert summary is not None and summary["posed_ratio"] > 0.9
    assert all(f["homography_quality"] > 0.5 for f in frames)

    by_t = {round(f["t"], 2): f for f in truth["frames"]}
    errs = []
    for r in rows:
        tf = by_t.get(round(r["t"], 2))
        if not tf:
            continue
        tp = np.array([[p["u"], p["v"], p["x"], p["y"]] for p in tf["players"]])
        d = np.hypot(tp[:, 0] - r["px_x"], tp[:, 1] - r["px_y"])
        k = int(d.argmin())
        if d[k] < 25:
            errs.append(math.hypot(tp[k, 2] - r["x"], tp[k, 3] - r["y"]))
    assert len(errs) > 200
    assert float(np.median(errs)) < 2.0
