"""Ball candidate filtering, jump rejection, short-gap interpolation, airborne flag (SPEC 8.1.4) and
re-detection around the predicted position (TactiX v3, 1-4). Defaults follow PHASE_CONFIG:
38 m/s fastest believable ball, gaps up to 0.5 s interpolated."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import cv2
import numpy as np

from app.vision.detectors.base import Detection


@dataclass
class BallTrackPoint:
    t: float
    x: float
    y: float
    px_x: float
    px_y: float
    conf: float
    interpolated: bool
    airborne_suspected: bool


def clean_and_interpolate_ball(
    timestamps: list[float],
    candidates_per_frame: list[list[tuple[float, float, float, float, float, float]]],
    max_speed_mps: float = 38.0,
    max_interp_gap_sec: float = 0.5,
) -> list[BallTrackPoint | None]:
    """
    `candidates_per_frame[i]` is a list of `(x_m, y_m, px_x, px_y, box_size_px, conf)`.
    1) Remove stationary false positives (appearing in >22% frames at same pixel cell, like FCY trackBall).
    2) Reject physically impossible jumps (> 38 m/s, about 137 km/h).
    3) Linearly interpolate gaps <= 0.5s (`interpolated=True`).
    4) Flag `airborne_suspected=True` when box size >= 1.5x median or trajectory bends sharply.
    """
    n = len(timestamps)
    if n == 0:
        return []

    # 1. Stationary noise removal
    freq: dict[tuple[int, int], int] = {}
    for cs in candidates_per_frame:
        seen = {(int(round(c[2] / 8.0)), int(round(c[3] / 8.0))) for c in cs}
        for cell in seen:
            freq[cell] = freq.get(cell, 0) + 1
    lim = max(5, int(n * 0.22))

    filtered: list[tuple[float, float, float, float, float, float] | None] = []
    sizes: list[float] = []
    for cs in candidates_per_frame:
        kept = [c for c in cs if freq.get((int(round(c[2] / 8.0)), int(round(c[3] / 8.0))), 0) < lim]
        if not kept:
            filtered.append(None)
        else:
            best = max(kept, key=lambda c: c[5])
            filtered.append(best)
            sizes.append(best[4])

    med_size = float(np.median(sizes)) if sizes else 10.0

    # 2. Reject impossible jumps (> max_speed_mps)
    cleaned: list[tuple[float, float, float, float, float, float] | None] = [None] * n
    last_valid_idx: int | None = None
    for i, cand in enumerate(filtered):
        if cand is None:
            continue
        if last_valid_idx is not None:
            prev = cleaned[last_valid_idx]
            assert prev is not None
            dt = max(1e-3, timestamps[i] - timestamps[last_valid_idx])
            dist = float(np.hypot(cand[0] - prev[0], cand[1] - prev[1]))
            if (dist / dt) > max_speed_mps:
                continue
        cleaned[i] = cand
        last_valid_idx = i

    # 3. Linearly interpolate gaps <= max_interp_gap_sec
    out: list[BallTrackPoint | None] = [None] * n
    for i, c in enumerate(cleaned):
        if c is not None:
            airborne = c[4] >= (1.5 * med_size) if med_size > 0 else False
            out[i] = BallTrackPoint(
                t=timestamps[i],
                x=c[0],
                y=c[1],
                px_x=c[2],
                px_y=c[3],
                conf=c[5],
                interpolated=False,
                airborne_suspected=airborne,
            )

    last_idx = -1
    for i in range(n):
        if out[i] is None:
            continue
        if last_idx >= 0 and (i - last_idx) > 1:
            gap_sec = timestamps[i] - timestamps[last_idx]
            if gap_sec <= max_interp_gap_sec + 1e-6:
                a = out[last_idx]
                b = out[i]
                assert a is not None and b is not None
                for j in range(last_idx + 1, i):
                    alpha = (timestamps[j] - a.t) / max(1e-6, (b.t - a.t))
                    out[j] = BallTrackPoint(
                        t=timestamps[j],
                        x=a.x + (b.x - a.x) * alpha,
                        y=a.y + (b.y - a.y) * alpha,
                        px_x=a.px_x + (b.px_x - a.px_x) * alpha,
                        px_y=a.px_y + (b.px_y - a.px_y) * alpha,
                        conf=min(a.conf, b.conf) * 0.8,
                        interpolated=True,
                        airborne_suspected=a.airborne_suspected or b.airborne_suspected,
                    )
        last_idx = i

    # 4. Sharp trajectory bend check -> airborne_suspected
    for i in range(1, n - 1):
        p0, p1, p2 = out[i - 1], out[i], out[i + 1]
        if p0 is None or p1 is None or p2 is None:
            continue
        v1 = np.array([p1.x - p0.x, p1.y - p0.y])
        v2 = np.array([p2.x - p1.x, p2.y - p1.y])
        n1, n2 = float(np.linalg.norm(v1)), float(np.linalg.norm(v2))
        if n1 > 0.8 and n2 > 0.8:
            cos_a = float(np.dot(v1, v2) / (n1 * n2))
            if cos_a < 0.0:  # > 90 deg bend at speed
                p1.airborne_suspected = True

    return out


class BallROIPredictor:
    """Constant-velocity prediction of the ball in pixels, and a second look around that spot.

    A far ball is a few pixels wide and the frame-wide detector often misses it. When it does, crop a
    window at full resolution around where the ball should be and look for a small, round, bright
    blob with turf around it.
    """

    def __init__(self, max_age_sec: float = 0.5, roi_px: int = 96) -> None:
        self.max_age = max_age_sec
        self.roi = roi_px
        self.hist: deque[tuple[float, float, float]] = deque(maxlen=3)

    def reset(self) -> None:
        self.hist.clear()

    def predict(self, t: float) -> tuple[float, float] | None:
        if not self.hist or t - self.hist[-1][0] > self.max_age:
            return None
        if len(self.hist) == 1:
            return self.hist[-1][1], self.hist[-1][2]
        (t0, u0, v0), (t1, u1, v1) = self.hist[-2], self.hist[-1]
        dt = max(1e-3, t1 - t0)
        return u1 + (u1 - u0) / dt * (t - t1), v1 + (v1 - v0) / dt * (t - t1)

    def update(self, t: float, cands: list[tuple[float, float, float]]) -> None:
        """cands: (u, v, conf). Keeps the one nearest the prediction (or the most confident)."""
        if not cands:
            return
        p = self.predict(t)
        if p is not None:
            best = min(cands, key=lambda c: (c[0] - p[0]) ** 2 + (c[1] - p[1]) ** 2)
        else:
            best = max(cands, key=lambda c: c[2])
        self.hist.append((t, best[0], best[1]))

    def redetect(self, bgr: np.ndarray, t: float) -> Detection | None:
        p = self.predict(t)
        if p is None:
            return None
        h, w = bgr.shape[:2]
        r = self.roi // 2
        x0, y0 = int(max(0, p[0] - r)), int(max(0, p[1] - r))
        x1, y1 = int(min(w, p[0] + r)), int(min(h, p[1] + r))
        if x1 - x0 < 8 or y1 - y0 < 8:
            return None
        crop = bgr[y0:y1, x0:x1]
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        white = cv2.inRange(hsv, np.array([0, 0, 170]), np.array([180, 70, 255]))
        green = cv2.inRange(hsv, np.array([28, 40, 30]), np.array([92, 255, 255]))
        n, _, stats, cent = cv2.connectedComponentsWithStats(white, connectivity=8)
        best, best_d = None, float("inf")
        for i in range(1, n):
            bx, by, bw, bh, area = stats[i]
            if not (2 <= bw <= 16 and 2 <= bh <= 16 and 0.5 <= bh / max(1, bw) <= 2.0 and area >= 3):
                continue
            ring = green[max(0, by - 3) : by + bh + 3, max(0, bx - 3) : bx + bw + 3]
            if ring.size == 0 or (ring > 0).mean() < 0.35:
                continue
            cu, cv = cent[i][0] + x0, cent[i][1] + y0
            d = (cu - p[0]) ** 2 + (cv - p[1]) ** 2
            if d < best_d:
                best, best_d = (int(bx) + x0, int(by) + y0, int(bw), int(bh)), d
        if best is None:
            return None
        bx, by, bw, bh = best
        return Detection(float(bx), float(by), float(bx + bw), float(by + bh), 0.45, "ball")
