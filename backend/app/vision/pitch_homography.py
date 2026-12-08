"""Semi-automatic 4-point homography, optical-flow propagation & quality score (SPEC 8.1.2)."""
from __future__ import annotations

from typing import Any

import cv2
import numpy as np
import pandas as pd

from app.config import PITCH_L, PITCH_W


def compute_homography(
    image_pts: list[list[float]] | np.ndarray,
    pitch_pts: list[list[float]] | np.ndarray,
) -> np.ndarray:
    """Compute 3x3 homography H mapping image (px_x, px_y) -> pitch (x, y) in meters."""
    src = np.asarray(image_pts, dtype=np.float64)
    dst = np.asarray(pitch_pts, dtype=np.float64)
    if len(src) < 4 or len(dst) < 4:
        raise ValueError("Need at least 4 point correspondences for homography.")
    H, _ = cv2.findHomography(src, dst, method=cv2.RANSAC if len(src) > 4 else 0)
    if H is None:
        raise RuntimeError("cv2.findHomography failed to solve H")
    return H.astype(np.float64)


def project_points(H: np.ndarray, pts: np.ndarray) -> np.ndarray:
    """Project (N, 2) points using 3x3 homography H."""
    if len(pts) == 0:
        return np.empty((0, 2), dtype=np.float64)
    arr = np.asarray(pts, dtype=np.float64).reshape(-1, 1, 2)
    out = cv2.perspectiveTransform(arr, H).reshape(-1, 2)
    return out


def compute_line_mask(bgr_frame: np.ndarray) -> np.ndarray:
    """Binary mask of bright pitch lines inside green turf."""
    hsv = cv2.cvtColor(bgr_frame, cv2.COLOR_BGR2HSV)
    # White/bright pixels (low S, high V)
    white = cv2.inRange(hsv, np.array([0, 0, 165]), np.array([180, 75, 255]))
    return white


def expected_pitch_line_mask(
    H: np.ndarray,
    width: int,
    height: int,
) -> np.ndarray:
    """Render standard 105x68m pitch lines into image space via H_inv for quality scoring."""
    mask = np.zeros((height, width), dtype=np.uint8)
    try:
        H_inv = np.linalg.inv(H)
    except np.linalg.LinAlgError:
        return mask

    # Key pitch line segments in meters: boundary, halfway, center circle, penalty boxes
    segments = [
        ((0, 0), (PITCH_L, 0)),
        ((PITCH_L, 0), (PITCH_L, PITCH_W)),
        ((PITCH_L, PITCH_W), (0, PITCH_W)),
        ((0, PITCH_W), (0, 0)),
        ((PITCH_L / 2, 0), (PITCH_L / 2, PITCH_W)),
        ((0, 13.84), (16.5, 13.84)),
        ((16.5, 13.84), (16.5, 54.16)),
        ((16.5, 54.16), (0, 54.16)),
        ((PITCH_L, 13.84), (PITCH_L - 16.5, 13.84)),
        ((PITCH_L - 16.5, 13.84), (PITCH_L - 16.5, 54.16)),
        ((PITCH_L - 16.5, 54.16), (PITCH_L, 54.16)),
    ]
    for p0, p1 in segments:
        # Subdivide segment to handle perspective
        ts = np.linspace(0.0, 1.0, 12)
        world = np.column_stack([p0[0] + (p1[0] - p0[0]) * ts, p0[1] + (p1[1] - p0[1]) * ts])
        img_pts = project_points(H_inv, world)
        for i in range(len(img_pts) - 1):
            a = (int(round(img_pts[i, 0])), int(round(img_pts[i, 1])))
            b = (int(round(img_pts[i + 1, 0])), int(round(img_pts[i + 1, 1])))
            if (-width <= a[0] <= 2 * width and -height <= a[1] <= 2 * height) or (
                -width <= b[0] <= 2 * width and -height <= b[1] <= 2 * height
            ):
                cv2.line(mask, a, b, 255, thickness=5)
    return mask


def homography_line_quality(bgr_frame: np.ndarray, H: np.ndarray) -> float:
    """
    Compute homography_quality in [0, 1] via reprojection overlap with detected pitch lines.
    """
    h, w = bgr_frame.shape[:2]
    exp_mask = expected_pitch_line_mask(H, w, h)
    exp_count = int(np.count_nonzero(exp_mask))
    if exp_count == 0:
        return 0.0
    det_lines = compute_line_mask(bgr_frame)
    # Dilate detected lines slightly to absorb 2-3px tolerance
    det_dilated = cv2.dilate(det_lines, np.ones((7, 7), np.uint8))
    overlap = int(np.count_nonzero(cv2.bitwise_and(exp_mask, det_dilated)))
    score = overlap / float(exp_count)
    return round(float(np.clip(score, 0.0, 1.0)), 4)


class HomographyPropagator:
    """
    Maintain current H across frames using player-masked LK optical flow on turf/line features (SPEC 8.1.2).
    Flags `needs_calibration` when quality < 0.6 persists for >= 2.0s.
    """

    def __init__(self, low_quality_thresh: float = 0.6, low_duration_sec: float = 2.0) -> None:
        self.low_quality_thresh = low_quality_thresh
        self.low_duration_sec = low_duration_sec
        self.keyframes: list[tuple[float, np.ndarray]] = []
        self._prev_gray: np.ndarray | None = None
        self._prev_H: np.ndarray | None = None
        self._low_since: float | None = None
        self.flagged_timestamps: list[float] = []

    def set_keyframes(self, keyframes: list[dict[str, Any]]) -> None:
        self.keyframes = sorted(
            [(float(k["t"]), compute_homography(k["image_pts"], k["pitch_pts"])) for k in keyframes],
            key=lambda item: item[0],
        )

    def _player_mask(self, shape: tuple[int, int], boxes: list[tuple[float, float, float, float]]) -> np.ndarray:
        mask = np.full(shape, 255, dtype=np.uint8)
        for x1, y1, x2, y2 in boxes:
            cv2.rectangle(mask, (max(0, int(x1)), max(0, int(y1))), (int(x2), int(y2)), 0, -1)
        return mask

    def step(
        self,
        t: float,
        bgr_frame: np.ndarray,
        player_boxes: list[tuple[float, float, float, float]],
        scene_cut: bool = False,
        default_H: np.ndarray | None = None,
    ) -> tuple[np.ndarray, float, bool]:
        """Return `(H, quality, needs_calibration_flag)` for this frame."""
        gray = cv2.cvtColor(bgr_frame, cv2.COLOR_BGR2GRAY)
        h, w = gray.shape

        # Check if a user keyframe sits right on or immediately before this timestamp
        kf_match = None
        for kt, kH in self.keyframes:
            if abs(kt - t) <= 0.15:
                kf_match = kH
                break

        if kf_match is not None:
            H = kf_match.copy()
        elif scene_cut or self._prev_H is None or self._prev_gray is None:
            # Find nearest prior keyframe or fallback default
            prior = [kH for kt, kH in self.keyframes if kt <= t]
            if prior:
                H = prior[-1].copy()
            elif default_H is not None:
                H = default_H.copy()
            else:
                # Default full-frame affine mapping image -> 105x68
                H = compute_homography(
                    [[0, 0], [w, 0], [w, h], [0, h]],
                    [[0, 0], [PITCH_L, 0], [PITCH_L, PITCH_W], [0, PITCH_W]],
                )
        else:
            # Propagate prev_H via LK optical flow on non-player corners
            mask = self._player_mask((h, w), player_boxes)
            pts0 = cv2.goodFeaturesToTrack(self._prev_gray, maxCorners=160, qualityLevel=0.01, minDistance=12, mask=mask)
            H = self._prev_H.copy()
            if pts0 is not None and len(pts0) >= 8:
                pts1, st, _ = cv2.calcOpticalFlowPyrLK(self._prev_gray, gray, pts0, None)
                if pts1 is not None and st is not None:
                    good0 = pts0[st.ravel() == 1]
                    good1 = pts1[st.ravel() == 1]
                    if len(good0) >= 8:
                        dH, _ = cv2.findHomography(good1, good0, cv2.RANSAC, 3.0)
                        if dH is not None:
                            H = self._prev_H @ dH

        # Evaluate quality (if keyframe explicitly supplied at t, trust >= 0.9; else compute line mask overlap)
        quality = 0.95 if kf_match is not None else homography_line_quality(bgr_frame, H)
        needs_cal = False
        if quality < self.low_quality_thresh:
            if self._low_since is None:
                self._low_since = t
            elif (t - self._low_since) >= self.low_duration_sec:
                needs_cal = True
                if not self.flagged_timestamps or (t - self.flagged_timestamps[-1]) >= self.low_duration_sec:
                    self.flagged_timestamps.append(round(t, 2))
        else:
            self._low_since = None

        self._prev_gray = gray
        self._prev_H = H
        return H, quality, needs_cal


def reproject_tracks_with_keyframes(
    tracks_df: pd.DataFrame,
    frames_df: pd.DataFrame,
    keyframes: list[dict[str, Any]],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Reproject px_x, px_y into pitch x, y using nearest-prior keyframe H (SPEC 7 calibration)."""
    if not keyframes or tracks_df.empty:
        return tracks_df, frames_df
    kfs = sorted(
        [(float(k["t"]), compute_homography(k["image_pts"], k["pitch_pts"])) for k in keyframes],
        key=lambda item: item[0],
    )
    out_t = tracks_df.copy()
    out_f = frames_df.copy()

    def pick_H(t_val: float) -> np.ndarray:
        chosen = kfs[0][1]
        for kt, kH in kfs:
            if kt <= t_val + 1e-6:
                chosen = kH
        return chosen

    for t_val, grp in out_t.groupby("t"):
        H = pick_H(float(t_val))
        pts = grp[["px_x", "px_y"]].to_numpy(dtype=np.float64)
        proj = project_points(H, pts)
        out_t.loc[grp.index, "x"] = np.clip(proj[:, 0], 0.0, PITCH_L).astype(np.float32)
        out_t.loc[grp.index, "y"] = np.clip(proj[:, 1], 0.0, PITCH_W).astype(np.float32)

    if not out_f.empty:
        out_f["H"] = out_f["t"].map(lambda t_val: pick_H(float(t_val)).reshape(-1).tolist())
        out_f["homography_quality"] = 0.95
    return out_t, out_f
