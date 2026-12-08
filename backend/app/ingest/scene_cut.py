"""Scene cut & non-pitch close-up/replay detector (SPEC 8.1.1)."""
from __future__ import annotations

import cv2
import numpy as np


def compute_grass_ratio(bgr_frame: np.ndarray) -> float:
    """Fraction of pixels falling in pitch green HSV range."""
    hsv = cv2.cvtColor(bgr_frame, cv2.COLOR_BGR2HSV)
    # Green turf: H in [30..90] (OpenCV 0..179), S >= 35, V >= 35
    mask = cv2.inRange(hsv, np.array([28, 30, 30]), np.array([92, 255, 255]))
    return float(np.count_nonzero(mask)) / float(mask.size or 1)


def _hsv_hist(bgr_frame: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(bgr_frame, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [30, 32], [0, 180, 0, 256])
    cv2.normalize(hist, hist)
    return hist


class SceneCutDetector:
    """Detect hard camera cuts via HSV histogram Bhattacharyya distance + grass ratio (<40%)."""

    def __init__(self, hist_threshold: float = 0.45, min_grass_ratio: float = 0.40) -> None:
        self.hist_threshold = hist_threshold
        self.min_grass_ratio = min_grass_ratio
        self._prev_hist: np.ndarray | None = None

    def update(self, bgr_frame: np.ndarray) -> tuple[bool, float, float]:
        """Return `(scene_cut, hist_dist, grass_ratio)`."""
        grass = compute_grass_ratio(bgr_frame)
        hist = _hsv_hist(bgr_frame)
        dist = 0.0
        cut = False
        if self._prev_hist is not None:
            dist = float(cv2.compareHist(self._prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA))
            if dist >= self.hist_threshold:
                cut = True
        if grass < self.min_grass_ratio:
            cut = True
        self._prev_hist = hist
        return cut, round(dist, 4), round(grass, 4)
