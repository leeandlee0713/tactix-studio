"""Small 2D helpers shared by the field-of-view and imputation modules (pitch metres)."""
from __future__ import annotations

import math

PITCH_L = 105.0
PITCH_W = 68.0

Pt = tuple[float, float]


def point_in_polygon(p: Pt, poly: list[Pt]) -> bool:
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > p[1]) != (yj > p[1]) and p[0] < (xj - xi) * (p[1] - yi) / (yj - yi + 1e-12) + xi:
            inside = not inside
        j = i
    return inside


def nearest_on_boundary(p: Pt, poly: list[Pt]) -> tuple[Pt, float]:
    best: tuple[Pt, float] = (poly[0], math.inf)
    for i in range(len(poly)):
        a = poly[i]
        b = poly[(i + 1) % len(poly)]
        abx, aby = b[0] - a[0], b[1] - a[1]
        L = abx * abx + aby * aby or 1e-9
        u = max(0.0, min(1.0, ((p[0] - a[0]) * abx + (p[1] - a[1]) * aby) / L))
        q = (a[0] + u * abx, a[1] + u * aby)
        d = math.hypot(p[0] - q[0], p[1] - q[1])
        if d < best[1]:
            best = (q, d)
    return best


def clamp_pitch(p: Pt, margin: float = 0.5) -> Pt:
    return (min(PITCH_L - margin, max(margin, p[0])), min(PITCH_W - margin, max(margin, p[1])))


def push_outside(p: Pt, poly: list[Pt] | None, margin: float = 1.0) -> Pt:
    """A point inside the camera view is moved just outside it (we would have seen the player), then kept on the pitch."""
    out = clamp_pitch(p)
    if not poly or len(poly) < 3 or not point_in_polygon(out, poly):
        return out
    q, _ = nearest_on_boundary(out, poly)
    dx, dy = q[0] - out[0], q[1] - out[1]
    n = math.hypot(dx, dy) or 1.0
    xs = [v[0] for v in poly]
    cands = [(q[0] + dx / n * margin, q[1] + dy / n * margin), (min(xs) - margin, out[1]), (max(xs) + margin, out[1])]
    best, best_d = None, math.inf
    for c in cands:
        cc = clamp_pitch(c)
        if point_in_polygon(cc, poly):
            continue
        d = math.hypot(cc[0] - out[0], cc[1] - out[1])
        if d < best_d:
            best, best_d = cc, d
    return best or out


def convex_hull(points: list[Pt]) -> list[Pt]:
    pts = sorted(set(points))
    if len(pts) <= 2:
        return pts

    def cross(o: Pt, a: Pt, b: Pt) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[Pt] = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: list[Pt] = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def clip_to_pitch(poly: list[Pt]) -> list[Pt]:
    """Sutherland-Hodgman clip of a polygon to the pitch rectangle."""
    def clip(pts: list[Pt], inside, inter) -> list[Pt]:
        out: list[Pt] = []
        for i in range(len(pts)):
            cur, prev = pts[i], pts[i - 1]
            if inside(cur):
                if not inside(prev):
                    out.append(inter(prev, cur))
                out.append(cur)
            elif inside(prev):
                out.append(inter(prev, cur))
        return out

    def ix(x0: float):
        return lambda a, b: (x0, a[1] + (b[1] - a[1]) * (x0 - a[0]) / ((b[0] - a[0]) or 1e-12))

    def iy(y0: float):
        return lambda a, b: (a[0] + (b[0] - a[0]) * (y0 - a[1]) / ((b[1] - a[1]) or 1e-12), y0)

    pts = list(poly)
    for inside, inter in (
        (lambda p: p[0] >= 0.0, ix(0.0)),
        (lambda p: p[0] <= PITCH_L, ix(PITCH_L)),
        (lambda p: p[1] >= 0.0, iy(0.0)),
        (lambda p: p[1] <= PITCH_W, iy(PITCH_W)),
    ):
        if not pts:
            break
        pts = clip(pts, inside, inter)
    return pts
