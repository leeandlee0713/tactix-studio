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


def _extract_pitch_hull(bgr_frame: np.ndarray) -> tuple[np.ndarray | None, float]:
    """Extract the largest green-turf convex hull and its area fraction of the frame."""
    h, w = bgr_frame.shape[:2]
    hsv = cv2.cvtColor(bgr_frame, cv2.COLOR_BGR2HSV)
    grass = cv2.inRange(hsv, np.array([25, 25, 30]), np.array([95, 255, 255]))
    grass = cv2.morphologyEx(grass, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    grass = cv2.morphologyEx(grass, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))
    cnts, _ = cv2.findContours(grass, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return None, 0.0
    largest = max(cnts, key=cv2.contourArea)
    hull = cv2.convexHull(largest)
    area_ratio = float(cv2.contourArea(hull)) / float(max(1, h * w))
    return hull, area_ratio


def homography_turf_quality(bgr_frame: np.ndarray, H: np.ndarray) -> float:
    """Measure IoU between the green pitch hull and the 105x68m pitch projected by H^-1."""
    h, w = bgr_frame.shape[:2]
    hull, area_ratio = _extract_pitch_hull(bgr_frame)
    if hull is None or area_ratio < 0.15:
        return 0.0
    try:
        H_inv = np.linalg.inv(H)
    except np.linalg.LinAlgError:
        return 0.0
    world_corners = np.array([[0.0, 0.0], [PITCH_L, 0.0], [PITCH_L, PITCH_W], [0.0, PITCH_W]], dtype=np.float64)
    img_corners = project_points(H_inv, world_corners)
    if not np.all(np.isfinite(img_corners)):
        return 0.0
    quad = np.clip(np.round(img_corners), [-w, -h], [2 * w, 2 * h]).astype(np.int32)
    quad_mask = np.zeros((h, w), dtype=np.uint8)
    cv2.fillConvexPoly(quad_mask, quad, 255)
    hull_mask = np.zeros((h, w), dtype=np.uint8)
    cv2.fillConvexPoly(hull_mask, hull.astype(np.int32), 255)
    union = int(np.count_nonzero(cv2.bitwise_or(quad_mask, hull_mask)))
    if union == 0:
        return 0.0
    inter = int(np.count_nonzero(cv2.bitwise_and(quad_mask, hull_mask)))
    return round(float(inter / union), 4)


def estimate_pitch_quad_homography(
    bgr_frame: np.ndarray,
) -> tuple[np.ndarray, list[list[float]], list[list[float]], float] | None:
    """
    Automatically fit a 4-point perspective homography from the dominant green turf trapezoid.
    Evaluates multiple geometric quadrilateral candidates (sum/diff extremes, top/bottom bands,
    weighted trapezoid corners, and approxPolyDP) and selects the highest-IoU valid quad.
    Returns `(H, image_pts, pitch_pts, turf_iou)` or None when no reliable pitch is visible.
    """
    h, w = bgr_frame.shape[:2]
    hull, area_ratio = _extract_pitch_hull(bgr_frame)
    if hull is None or area_ratio < 0.18:
        return None
    pts = hull.reshape(-1, 2).astype(np.float64)
    if len(pts) < 4:
        return None

    hull_mask = np.zeros((h, w), dtype=np.uint8)
    cv2.fillConvexPoly(hull_mask, hull.astype(np.int32), 255)
    nx, ny = pts[:, 0] / max(1.0, float(w)), pts[:, 1] / max(1.0, float(h))

    candidates: list[np.ndarray] = [
        # 1. Standard normalized sum/diff corners
        np.array(
            [
                pts[int(np.argmin(nx + ny))],
                pts[int(np.argmax(nx - ny))],
                pts[int(np.argmax(nx + ny))],
                pts[int(np.argmin(nx - ny))],
            ],
            dtype=np.float64,
        ),
        # 2. Perspective trapezoid (top corners favor small y, bottom corners favor outer x+y)
        np.array(
            [
                pts[int(np.argmin(nx + 2.5 * ny))],
                pts[int(np.argmax(nx - 2.5 * ny))],
                pts[int(np.argmax(nx + ny))],
                pts[int(np.argmin(nx - ny))],
            ],
            dtype=np.float64,
        ),
    ]

    # 3. Top/bottom band extremes
    ys = pts[:, 1]
    y_min, y_max = float(ys.min()), float(ys.max())
    span = max(1.0, y_max - y_min)
    top_pts = pts[ys <= y_min + 0.18 * span]
    bot_pts = pts[ys >= y_max - 0.18 * span]
    if len(top_pts) >= 2 and len(bot_pts) >= 2:
        candidates.append(
            np.array(
                [
                    top_pts[int(np.argmin(top_pts[:, 0]))],
                    top_pts[int(np.argmax(top_pts[:, 0]))],
                    bot_pts[int(np.argmax(bot_pts[:, 0]))],
                    bot_pts[int(np.argmin(bot_pts[:, 0]))],
                ],
                dtype=np.float64,
            )
        )
        candidates.append(
            np.array(
                [
                    top_pts[int(np.argmin(top_pts[:, 0]))],
                    top_pts[int(np.argmax(top_pts[:, 0]))],
                    pts[int(np.argmax(nx + ny))],
                    pts[int(np.argmin(nx - ny))],
                ],
                dtype=np.float64,
            )
        )

    # 4. Polygon approximation down to 4 vertices
    peri = cv2.arcLength(hull, True)
    for eps in (0.02, 0.03, 0.05, 0.08):
        ap = cv2.approxPolyDP(hull, eps * peri, True).reshape(-1, 2).astype(np.float64)
        if len(ap) == 4:
            cx, cy = ap.mean(axis=0)
            angles = np.arctan2(ap[:, 1] - cy, ap[:, 0] - cx)
            ordered = ap[np.argsort(angles)]
            tl_idx = int(np.argmin(ordered[:, 0] / max(1.0, float(w)) + ordered[:, 1] / max(1.0, float(h))))
            candidates.append(np.roll(ordered, -tl_idx, axis=0))
            break

    best_quad: np.ndarray | None = None
    best_iou = 0.0
    for q in candidates:
        if float(cv2.contourArea(q.astype(np.float32))) < 0.12 * h * w:
            continue
        qm = np.zeros((h, w), dtype=np.uint8)
        cv2.fillConvexPoly(qm, np.round(q).astype(np.int32), 255)
        union = int(np.count_nonzero(cv2.bitwise_or(qm, hull_mask)))
        if union == 0:
            continue
        iou = float(np.count_nonzero(cv2.bitwise_and(qm, hull_mask))) / float(union)
        if iou > best_iou:
            best_iou = iou
            best_quad = q

    if best_quad is None or best_iou < 0.62:
        return None

    pitch_pts = [[0.0, 0.0], [float(PITCH_L), 0.0], [float(PITCH_L), float(PITCH_W)], [0.0, float(PITCH_W)]]
    try:
        H = compute_homography(best_quad, pitch_pts)
    except Exception:
        return None
    turf_iou = homography_turf_quality(bgr_frame, H)
    if turf_iou < 0.62:
        return None
    image_pts = [[round(float(p[0]), 1), round(float(p[1]), 1)] for p in best_quad]
    return H, image_pts, pitch_pts, turf_iou


class HomographyPropagator:
    """
    Maintain current H across frames using player-masked LK optical flow on turf/line features (SPEC 8.1.2).
    Flags `needs_calibration` when quality < 0.6 persists for >= 2.0s.
    """

    def __init__(self, low_quality_thresh: float = 0.6, low_duration_sec: float = 2.0) -> None:
        self.low_quality_thresh = low_quality_thresh
        self.low_duration_sec = low_duration_sec
        self.keyframes: list[tuple[float, np.ndarray]] = []
        self.auto_keyframes: list[dict[str, Any]] = []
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
            # Find nearest prior keyframe, auto-fit green pitch trapezoid, or fallback default
            prior = [kH for kt, kH in self.keyframes if kt <= t]
            if prior:
                H = prior[-1].copy()
            elif default_H is not None:
                H = default_H.copy()
            else:
                auto = estimate_pitch_quad_homography(bgr_frame)
                if auto is not None:
                    H, img_pts, p_pts, _ = auto
                    if not self.auto_keyframes or abs(t - self.auto_keyframes[-1]["t"]) >= 2.0:
                        self.auto_keyframes.append({"t": round(float(t), 2), "image_pts": img_pts, "pitch_pts": p_pts})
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

        # Evaluate quality: trust explicit keyframe >= 0.9, otherwise combine pitch-line & green-turf alignment
        if kf_match is not None:
            quality = 0.95
        else:
            line_q = homography_line_quality(bgr_frame, H)
            turf_q = homography_turf_quality(bgr_frame, H)
            if turf_q >= 0.62:
                quality = max(line_q, round(float(np.clip(0.90 * turf_q + 0.15 * line_q + 0.05, 0.0, 0.95)), 4))
            else:
                # Re-anchor once if LK flow drifted off the visible pitch
                auto_re = estimate_pitch_quad_homography(bgr_frame) if not self.keyframes else None
                if auto_re is not None:
                    H, img_pts, p_pts, re_turf = auto_re
                    line_q = homography_line_quality(bgr_frame, H)
                    quality = max(line_q, round(float(np.clip(0.90 * re_turf + 0.15 * line_q + 0.05, 0.0, 0.95)), 4))
                    if not self.auto_keyframes or abs(t - self.auto_keyframes[-1]["t"]) >= 2.0:
                        self.auto_keyframes.append({"t": round(float(t), 2), "image_pts": img_pts, "pitch_pts": p_pts})
                else:
                    quality = line_q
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
