"""Unit & quality gate tests for Vision pipeline & MP4 telestration export (SPEC 9 Phase 1 & 2)."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pandas as pd

from app.ingest.scene_cut import SceneCutDetector
from app.render.video_exporter import draw_telestration_on_frame
from app.vision.ball import clean_and_interpolate_ball
from app.vision.ocr.parseq import OCRReading, TrackJerseyVoter
from app.vision.pitch_homography import HomographyPropagator, compute_homography, project_points
from app.vision.team_classifier import TeamClassifier, extract_torso_lab


def _make_pitch_frame(shift_x: float = 0.0) -> np.ndarray:
    img = np.full((360, 640, 3), (38, 130, 48), dtype=np.uint8)  # green turf
    # White boundary & halfway lines shifted by shift_x
    x0, x1 = int(40 + shift_x), int(600 + shift_x)
    cv2.rectangle(img, (x0, 30), (x1, 330), (245, 245, 245), 2)
    cv2.line(img, ((x0 + x1) // 2, 30), ((x0 + x1) // 2, 330), (245, 245, 245), 2)
    cv2.circle(img, ((x0 + x1) // 2, 180), 40, (245, 245, 245), 2)
    return img


def test_scene_cut_detector() -> None:
    det = SceneCutDetector()
    pitch = _make_pitch_frame()
    cut1, _, grass1 = det.update(pitch)
    assert cut1 is False and grass1 > 0.7

    # Closeup non-grass frame -> scene_cut = True
    closeup = np.full((360, 640, 3), (50, 50, 180), dtype=np.uint8)
    cut2, _, grass2 = det.update(closeup)
    assert cut2 is True and grass2 < 0.4


def test_homography_reprojection_error_and_needs_calibration() -> None:
    img_pts = [[40, 30], [600, 30], [600, 330], [40, 330]]
    pitch_pts = [[0, 0], [105, 0], [105, 68], [0, 68]]
    H = compute_homography(img_pts, pitch_pts)
    proj = project_points(H, np.array([[320, 180]], dtype=np.float64))
    err = float(np.hypot(proj[0, 0] - 52.5, proj[0, 1] - 34.0))
    assert err <= 1.5

    # Propagator with keyframe at t=0
    prop = HomographyPropagator(low_quality_thresh=0.6, low_duration_sec=2.0)
    prop.set_keyframes([{"t": 0.0, "image_pts": img_pts, "pitch_pts": pitch_pts}])
    f0 = _make_pitch_frame(0.0)
    _, hq0, needs0 = prop.step(0.0, f0, [])
    assert hq0 >= 0.9 and needs0 is False

    # Bad frames for >2s trigger needs_calibration
    bad_frame = np.zeros((360, 640, 3), dtype=np.uint8)
    for t in [1.0, 2.0, 3.2]:
        _, _, needs = prop.step(t, bad_frame, [])
    assert needs is True
    assert len(prop.flagged_timestamps) >= 1


def test_team_classification_accuracy() -> None:
    clf = TeamClassifier()
    img = _make_pitch_frame()
    # Draw 10 blue-jersey boxes and 10 red-jersey boxes
    blue_boxes = []
    red_boxes = []
    for i in range(10):
        x = 60 + i * 45
        cv2.rectangle(img, (x, 90), (x + 24, 150), (220, 60, 30), -1)  # BGR blue
        blue_boxes.append((x, 90, x + 24, 150))
        cv2.rectangle(img, (x, 200), (x + 24, 260), (40, 40, 220), -1)  # BGR red
        red_boxes.append((x, 200, x + 24, 260))

    for b in blue_boxes[:5] + red_boxes[:5]:
        feat = extract_torso_lab(img, b)
        assert feat is not None
        clf.add_sample(feat)
    assert clf.fit() is True

    preds_b = [clf.predict(extract_torso_lab(img, b), "player", i + 1) for i, b in enumerate(blue_boxes)]
    preds_r = [clf.predict(extract_torso_lab(img, b), "player", i + 101) for i, b in enumerate(red_boxes)]
    # One cluster must match blue and the other red with >= 0.95 accuracy
    acc = max(
        (sum(p == "home" for p in preds_b) + sum(p == "away" for p in preds_r)) / 20.0,
        (sum(p == "away" for p in preds_b) + sum(p == "home" for p in preds_r)) / 20.0,
    )
    assert acc >= 0.95


def test_ball_jump_rejection_and_interpolation() -> None:
    # v3: gaps up to 0.5 s are filled, balls faster than 38 m/s are rejected
    ts = [0.0, 0.1, 0.2, 0.3, 0.4]
    cands = [
        [(20.0, 30.0, 200, 300, 10, 0.9)],
        [(22.0, 30.0, 220, 300, 10, 0.9)],
        [],  # short gap -> interpolate
        [(90.0, 30.0, 900, 300, 10, 0.9)],  # 68 m in 0.2 s (> 38 m/s) -> rejected
        [(26.0, 30.0, 260, 300, 10, 0.9)],
    ]
    res = clean_and_interpolate_ball(ts, cands)
    assert res[2] is not None and res[2].interpolated is True
    assert abs(res[2].x - (22.0 + (26.0 - 22.0) / 3.0)) < 0.1
    assert res[3] is not None and res[3].interpolated is True


def test_ocr_track_voter_conflict_resolution() -> None:
    voter = TrackJerseyVoter()
    voter.add_observation("home", 1, OCRReading(7, 0.9))
    voter.add_observation("home", 1, OCRReading(7, 0.85))
    voter.add_observation("home", 2, OCRReading(7, 0.6))  # Lower-score duplicate on same team -> held
    resolved = voter.resolve_all()
    assert resolved[("home", 1)][0] == 7
    assert ("home", 2) not in resolved


def test_telestration_export_pixel_accuracy() -> None:
    img = np.zeros((360, 640, 3), dtype=np.uint8)
    H = compute_homography([[40, 30], [600, 30], [600, 330], [40, 330]], [[0, 0], [105, 0], [105, 68], [0, 68]])
    layers = [
        {
            "id": "t1",
            "type": "arrow",
            "t_start": 0.0,
            "t_end": 5.0,
            "points": [{"x": 52.5, "y": 34.0}, {"x": 75.0, "y": 34.0}],
            "style": {"color": "#22e1ff", "width": 3},
        }
    ]
    rendered = draw_telestration_on_frame(img, 1.0, layers, H, pd.DataFrame())
    # Expected pixel at (52.5, 34.0) is (320, 180); verify cyan pixels exist within +-3px
    patch = rendered[177:184, 317:324]
    assert np.max(patch) > 100
