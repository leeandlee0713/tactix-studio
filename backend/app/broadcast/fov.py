"""Camera field of view on the pitch: image border (minus overlay bands) projected with the image->pitch H."""
from __future__ import annotations

import numpy as np

from app.broadcast.geometry import PITCH_L, PITCH_W, Pt, clip_to_pitch, convex_hull


def fov_polygon(H: np.ndarray, width: int, height: int, top_cut: float = 0.0, bottom_cut: float = 0.0, steps: int = 12) -> list[Pt] | None:
    """Pitch polygon seen by the camera. ``top_cut``/``bottom_cut`` (0..1) drop scoreboard / caption bands.

    Points above the horizon (w <= 0 or projecting absurdly far) are skipped, so a tilted wide shot still
    gives the visible trapezoid. Returns None when fewer than 3 valid points remain.
    """
    y0 = height * top_cut
    y1 = height * (1.0 - bottom_cut)
    us = np.linspace(0, width - 1, steps)
    vs = np.linspace(y0, y1 - 1, steps)
    border = [(u, y0) for u in us] + [(width - 1, v) for v in vs] + [(u, y1 - 1) for u in us[::-1]] + [(0.0, v) for v in vs[::-1]]
    pts: list[Pt] = []
    for u, v in border:
        w = H[2, 0] * u + H[2, 1] * v + H[2, 2]
        if w <= 1e-9:
            continue
        x = (H[0, 0] * u + H[0, 1] * v + H[0, 2]) / w
        y = (H[1, 0] * u + H[1, 1] * v + H[1, 2]) / w
        if -3 * PITCH_L < x < 4 * PITCH_L and -3 * PITCH_W < y < 4 * PITCH_W:
            pts.append((float(x), float(y)))
    if len(pts) < 3:
        return None
    hull = clip_to_pitch(convex_hull(pts))
    if len(hull) < 3:
        return None
    return [(round(x, 2), round(y, 2)) for x, y in simplify(hull, 4)]


def simplify(poly: list[Pt], target: int = 4) -> list[Pt]:
    """Drop the vertices that change the area least until ``target`` remain (keeps the trapezoid shape)."""
    pts = list(poly)

    def area_tri(a: Pt, b: Pt, c: Pt) -> float:
        return abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])) / 2

    while len(pts) > target:
        k = min(range(len(pts)), key=lambda i: area_tri(pts[i - 1], pts[i], pts[(i + 1) % len(pts)]))
        pts.pop(k)
    return pts
