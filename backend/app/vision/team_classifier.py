"""Upper-body Lab K-means (k=2) team classifier with grass removal & track voting (SPEC 8.1.5)."""
from __future__ import annotations

from collections import defaultdict

import cv2
import numpy as np
from sklearn.cluster import KMeans


def extract_torso_lab(bgr_frame: np.ndarray, box: tuple[float, float, float, float]) -> np.ndarray | None:
    """Extract median Lab color of upper-body jersey after masking out green turf."""
    h_img, w_img = bgr_frame.shape[:2]
    x1, y1, x2, y2 = [int(round(v)) for v in box]
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(w_img, x2), min(h_img, y2)
    bw, bh = x2 - x1, y2 - y1
    if bw < 4 or bh < 6:
        return None
    # Upper-body crop (15%..55% height, 20%..80% width)
    ty1 = y1 + int(bh * 0.15)
    ty2 = y1 + int(bh * 0.55)
    tx1 = x1 + int(bw * 0.20)
    tx2 = x1 + int(bw * 0.80)
    crop = bgr_frame[ty1:ty2, tx1:tx2]
    if crop.size == 0:
        return None

    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    green = cv2.inRange(hsv, np.array([28, 30, 30]), np.array([92, 255, 255]))
    fg_mask = green == 0
    lab = cv2.cvtColor(crop, cv2.COLOR_BGR2Lab)
    pixels = lab[fg_mask]
    if len(pixels) < 5:
        pixels = lab.reshape(-1, 3)
    return np.median(pixels, axis=0).astype(np.float64)


class TeamClassifier:
    """Fit Lab K-means(k=2) on early player torso samples, classify, and lock per track via majority vote."""

    def __init__(self, outlier_sigma: float = 3.0) -> None:
        self.outlier_sigma = outlier_sigma
        self._samples: list[np.ndarray] = []
        self._centers: np.ndarray | None = None
        self._center_stds: np.ndarray | None = None
        self._track_votes: dict[int, dict[str, int]] = defaultdict(lambda: defaultdict(int))

    def add_sample(self, lab_feat: np.ndarray) -> None:
        self._samples.append(lab_feat)

    def fit(self) -> bool:
        if len(self._samples) < 4:
            return False
        X = np.vstack(self._samples)
        km = KMeans(n_clusters=2, n_init=10, random_state=42)
        labels = km.fit_predict(X)
        self._centers = km.cluster_centers_
        stds = []
        for k in (0, 1):
            pts = X[labels == k]
            if len(pts) > 1:
                dists = np.linalg.norm(pts - self._centers[k], axis=1)
                stds.append(max(8.0, float(np.std(dists))))
            else:
                stds.append(18.0)
        self._center_stds = np.array(stds, dtype=np.float64)
        return True

    def predict(self, lab_feat: np.ndarray | None, cls_name: str = "player", track_id: int | None = None) -> str:
        if cls_name == "referee":
            return "none"
        if lab_feat is None or self._centers is None:
            return "home" if cls_name == "goalkeeper" else "none"
        d0 = float(np.linalg.norm(lab_feat - self._centers[0]))
        d1 = float(np.linalg.norm(lab_feat - self._centers[1]))
        assert self._center_stds is not None
        if cls_name == "player":
            # Check far outlier (likely mislabeled referee)
            if d0 > self.outlier_sigma * self._center_stds[0] and d1 > self.outlier_sigma * self._center_stds[1]:
                return "none"
        team = "home" if d0 <= d1 else "away"
        if track_id is not None and track_id >= 0:
            self._track_votes[int(track_id)][team] += 1
        return team

    def track_majority_team(self, track_id: int, fallback: str = "none") -> str:
        votes = self._track_votes.get(int(track_id))
        if not votes:
            return fallback
        return max(votes.items(), key=lambda kv: kv[1])[0]
