"""Broadcast main-camera model for uncalibrated TV footage (Python twin of frontend/src/engine/camera.ts
and the clip-level part of visionCore.ts).

A TV wide shot comes from one camera behind the near touchline that pans, tilts and zooms. Mapping the
whole picture onto the whole pitch (the old default) makes every player slide when the camera pans.
Here we estimate, per sampled frame:

* the far touchline (first white line under the grass edge, RANSAC),
* pitch-marking pixels (thin white lines on grass),
* player heights from detector boxes,

and then solve where the camera stands (rig), and its pan/tilt/zoom per frame, so that the touchline
lands on y = 0, player heights agree and the markings fall on a standard 105 x 68 pitch.

Pitch coordinates follow SPEC: x = length 0..105, y = width 0..68, y = 0 is the far touchline.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import cv2
import numpy as np

from app.config import PITCH_L, PITCH_W

TACTICAL_MIN_GRASS = 0.35  # wide tactical shot: at least this share of the picture is turf
REPROJ_MAX_M = 1.8  # mean metres from visible markings to the drawn pitch; above = pose not trusted
IN_PLAY_MARGIN_M = 0.5  # people further than this outside the lines are not players on the pitch
LINE_COST_MAX = 1.4  # mean metres from visible markings to the drawn pitch, above = wrong touchline
BODY_H = 1.76  # height of a full-body detector box (m): ~1.8 m players, minus the hair/crown the colour mask misses


@dataclass
class Rig:
    cam_x: float = 52.5
    dist: float = 32.0
    height: float = 21.0


@dataclass
class Pose:
    f: float
    pan: float
    tilt: float
    cx: float
    cy: float


def _axes(p: Pose) -> tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]:
    cp, sp = math.cos(p.pan), math.sin(p.pan)
    ct, st = math.cos(p.tilt), math.sin(p.tilt)
    fwd = (sp * ct, -cp * ct, -st)
    right = (cp, sp, 0.0)
    down = (
        right[1] * fwd[2] - right[2] * fwd[1],
        right[2] * fwd[0] - right[0] * fwd[2],
        right[0] * fwd[1] - right[1] * fwd[0],
    )
    return fwd, right, down


def pixel_to_ground(rig: Rig, p: Pose, u: float, v: float, z: float = 0.0) -> tuple[float, float] | None:
    fwd, right, down = _axes(p)
    du, dv = u - p.cx, v - p.cy
    d0 = fwd[0] * p.f + right[0] * du + down[0] * dv
    d1 = fwd[1] * p.f + right[1] * du + down[1] * dv
    d2 = fwd[2] * p.f + right[2] * du + down[2] * dv
    if d2 >= -1e-9:
        return None
    cz = rig.height
    s = (z - cz) / d2
    return rig.cam_x + s * d0, PITCH_W + rig.dist + s * d1


def world_to_pixel(rig: Rig, p: Pose, x: float, y: float, z: float = 0.0) -> tuple[float, float] | None:
    fwd, right, down = _axes(p)
    d = (x - rig.cam_x, y - (PITCH_W + rig.dist), z - rig.height)
    zc = d[0] * fwd[0] + d[1] * fwd[1] + d[2] * fwd[2]
    if zc <= 1e-6:
        return None
    xr = d[0] * right[0] + d[1] * right[1] + d[2] * right[2]
    yd = d[0] * down[0] + d[1] * down[1] + d[2] * down[2]
    return p.cx + p.f * xr / zc, p.cy + p.f * yd / zc


def homography_from_pose(rig: Rig, p: Pose, width: int, height: int) -> np.ndarray | None:
    """3x3 H mapping full-resolution pixels -> pitch metres."""
    hz = p.cy - p.f * math.tan(p.tilt)
    top = max(hz + (height - hz) * 0.15, 0.0)
    img = [(width * 0.05, top), (width * 0.95, top), (width * 0.95, float(height)), (width * 0.05, float(height))]
    ground = []
    for u, v in img:
        g = pixel_to_ground(rig, p, u, v)
        if g is None:
            return None
        ground.append(g)
    return cv2.getPerspectiveTransform(np.float32(img), np.float32(ground)).astype(np.float64)


def _solve_from(rig: Rig, f: float, cx: float, cy: float, width: int, line: tuple[float, float], pan: float, tilt: float) -> tuple[float, float, bool]:
    a, s = line
    obs = [(u, a + s * u) for u in (cx - width * 0.3, cx + width * 0.3)]

    def resid(pn: float, tl: float) -> tuple[float, float] | None:
        pose = Pose(f, pn, tl, cx, cy)
        out = []
        for u, v in obs:
            g = pixel_to_ground(rig, pose, u, v)
            if g is None:
                return None
            back = world_to_pixel(rig, pose, g[0], 0.0)
            if back is None:
                return None
            out.append(back[1] - v)
        return out[0], out[1]

    for _ in range(30):
        r = resid(pan, tilt)
        if r is None:
            tilt += 0.02
            continue
        if abs(r[0]) + abs(r[1]) < 0.05:
            return pan, tilt, True
        e = 1e-4
        rp = resid(pan + e, tilt)
        rt = resid(pan, tilt + e)
        if rp is None or rt is None:
            tilt += 0.01
            continue
        j00, j01 = (rp[0] - r[0]) / e, (rt[0] - r[0]) / e
        j10, j11 = (rp[1] - r[1]) / e, (rt[1] - r[1]) / e
        det = j00 * j11 - j01 * j10
        if abs(det) < 1e-9:
            break
        dp = max(-0.15, min(0.15, (j11 * r[0] - j01 * r[1]) / det))
        dt = max(-0.15, min(0.15, (-j10 * r[0] + j00 * r[1]) / det))
        pan -= dp
        tilt -= dt
    r = resid(pan, tilt)
    return pan, tilt, r is not None and abs(r[0]) + abs(r[1]) < 2


def solve_pan_tilt(
    rig: Rig, f: float, cx: float, cy: float, width: int, line: tuple[float, float], init: tuple[float, float] | None = None
) -> tuple[float, float, bool]:
    v_c = line[0] + line[1] * cx
    tilt0 = math.atan2(rig.height, rig.dist + PITCH_W) - math.atan2(v_c - cy, f)
    starts = ([init] if init else []) + [((init or (0.0, 0.0))[0], tilt0), (0.0, tilt0), (0.35, tilt0), (-0.35, tilt0)]
    last = (starts[0][0], starts[0][1], False)
    for pn, tl in starts:
        pan, tilt, ok = _solve_from(rig, f, cx, cy, width, line, pn, tl)
        if ok and abs(pan) < 1.25 and 0.005 < tilt < 1.3:
            return pan, tilt, True
        last = (pan, tilt, False)
    return last


# ---------------------------------------------------------------------------------------------
# Per-frame observation


@dataclass
class FrameObs:
    t: float
    usable: bool
    cut: bool
    touchline: tuple[float, float] | None  # v = a + s*u (full-res px)
    line_pts: np.ndarray = field(default_factory=lambda: np.empty((0, 2)))
    players: list[tuple[float, float, float]] = field(default_factory=list)  # foot u, foot v, height px (0 = unknown)
    shift: tuple[float, float] | None = None


def _ransac_line(pts: np.ndarray, tol: float, min_inliers: int, rng: np.random.Generator) -> tuple[float, float, int] | None:
    n = len(pts)
    if n < min_inliers:
        return None
    best: tuple[float, float, int] | None = None
    for _ in range(160):
        i, j = rng.integers(0, n, 2)
        if abs(pts[j, 0] - pts[i, 0]) < n * 0.15:
            continue
        s = (pts[j, 1] - pts[i, 1]) / (pts[j, 0] - pts[i, 0])
        if abs(s) > 0.6:
            continue
        a = pts[i, 1] - s * pts[i, 0]
        cnt = int(np.count_nonzero(np.abs(pts[:, 1] - (a + s * pts[:, 0])) <= tol))
        if best is None or cnt > best[2]:
            best = (a, s, cnt)
    if best is None or best[2] < min_inliers:
        return None
    inl = np.abs(pts[:, 1] - (best[0] + best[1] * pts[:, 0])) <= tol
    s, a = np.polyfit(pts[inl, 0], pts[inl, 1], 1)
    return float(a), float(s), int(inl.sum())


def _highpass(img: np.ndarray) -> np.ndarray:
    p = np.pad(img, 2, mode="edge")
    h, w = img.shape
    return 4 * img - p[2 : 2 + h, 0:w] - p[2 : 2 + h, 4 : 4 + w] - p[0:h, 2 : 2 + w] - p[4 : 4 + h, 2 : 2 + w]


def _block_shift(a: np.ndarray, b: np.ndarray, rx: int = 24, ry: int = 10) -> tuple[float, float] | None:
    """How far the turf texture moved from `a` to `b` (coarse px, NaN = ignore). Integer block matching."""
    A, B = _highpass(a), _highpass(b)
    h, w = A.shape
    best, best_sc = None, float("inf")
    min_cnt = w * h * 0.15
    for dy in range(-ry, ry + 1):
        ya0, ya1 = max(0, -dy), min(h, h - dy)
        for dx in range(-rx, rx + 1):
            xa0, xa1 = max(0, -dx), min(w, w - dx)
            d = np.abs(A[ya0:ya1, xa0:xa1] - B[ya0 + dy : ya1 + dy, xa0 + dx : xa1 + dx])
            ok = ~np.isnan(d)
            cnt = int(ok.sum())
            if cnt < min_cnt:
                continue
            sc = float(d[ok].sum()) / cnt
            if sc < best_sc:
                best, best_sc = (float(dx), float(dy)), sc
    return best


class FrameObserver:
    """Turns BGR frames into :class:`FrameObs` at a fixed analysis width."""

    def __init__(self, analysis_width: int = 640) -> None:
        self.aw = analysis_width
        self._prev_small: np.ndarray | None = None
        self._prev_hist: np.ndarray | None = None
        self._rng = np.random.default_rng(12345)
        self.observations: list[FrameObs] = []

    def observe(self, t: float, bgr: np.ndarray, boxes: list[tuple[float, float, float, float]]) -> FrameObs:
        H0, W0 = bgr.shape[:2]
        aw = min(self.aw, W0)
        ah = max(90, int(round(H0 * aw / W0)))
        scale = W0 / aw
        small = cv2.resize(bgr, (aw, ah), interpolation=cv2.INTER_AREA)
        b = small[..., 0].astype(np.int16)
        g = small[..., 1].astype(np.int16)
        r = small[..., 2].astype(np.int16)
        mx = np.maximum(np.maximum(r, g), b)
        mn = np.minimum(np.minimum(r, g), b)
        sat = (mx - mn) / np.maximum(mx, 1)
        grass = (mx >= 35) & (g >= r) & (g >= b * 0.95) & (sat > 0.16)
        white = (~grass) & (mn > 150) & ((mx - mn) < 60)
        grass_ratio = float(grass.mean())

        # Top edge of the pitch per column (walk up from the bottom, allow short interruptions)
        run = max(4, int(round(ah * 0.02)))
        csum = np.vstack([np.zeros((1, aw), np.int32), np.cumsum(grass, axis=0, dtype=np.int32)])
        ok = np.zeros((ah, aw), bool)
        ok[: ah - run + 1] = (csum[run:] - csum[: ah - run + 1]) >= run * 0.6
        gap_allow = int(round(ah * 0.06))
        top = np.full(aw, ah, np.int32)
        last_good = np.full(aw, -1, np.int32)
        stopped = np.zeros(aw, bool)
        for y in range(ah - 1, -1, -1):
            row_ok = ok[y] & ~stopped
            last_good = np.where(row_ok, y, last_good)
            gap = (last_good >= 0) & (last_good - y > gap_allow)
            never = (last_good < 0) & ((ah - y) > ah * 0.5)
            stopped |= gap | never
        has = last_good >= 0
        top[has] = last_good[has]
        top[grass[::2].sum(axis=0) < (ah / 2) * 0.1] = ah
        k = 7
        pad = np.pad(top, k, mode="edge")
        top = np.median(np.lib.stride_tricks.sliding_window_view(pad, 2 * k + 1), axis=1).astype(np.int32)

        # Far touchline candidates
        cols = np.where((top > 1) & (top < ah * 0.85))[0]
        touchline = None
        if len(cols) > aw * 0.35:
            lum = small.astype(np.int16).sum(axis=2)
            band = int(round(ah * 0.08))
            pts = []
            found = np.zeros(aw, bool)
            for dy in range(0, band + 1):
                ys = top[cols] + dy
                valid = (ys < ah - 3) & ~found[cols]
                if not valid.any():
                    continue
                c = cols[valid]
                yv = ys[valid]
                below = lum[np.minimum(ah - 1, yv + 3), c]
                px = small[yv, c].astype(np.int16)
                chroma = px.max(axis=1) - px.min(axis=1)
                is_line = white[yv, c] | ((lum[yv, c] > below + 90) & (chroma < 70))
                grass_above = (yv - 1 > top[c]) & (grass[np.maximum(0, yv - 1), c] | grass[np.maximum(0, yv - 2), c])
                hit = is_line & grass_above
                for cc, yy in zip(c[hit], yv[hit]):
                    pts.append((cc, yy + 0.5))
                found[c[hit]] = True
            if pts:
                P = np.array(pts, np.float64)
                fit = _ransac_line(P, 1.6, int(aw * 0.15), self._rng)
                if fit:
                    rest = P[np.abs(P[:, 1] - (fit[0] + fit[1] * P[:, 0])) > 1.6]
                    fit2 = _ransac_line(rest, 1.6, int(aw * 0.15), self._rng)
                    if fit2 and abs(fit2[1]) < abs(fit[1]):
                        fit = fit2
                    touchline = (fit[0] * scale, fit[1])

        # Pitch-marking pixels: white with grass close on both sides across the line
        R = 2
        gp = np.pad(grass, R)
        up = np.zeros_like(grass)
        dn = np.zeros_like(grass)
        lf = np.zeros_like(grass)
        rt = np.zeros_like(grass)
        for d in range(1, R + 1):
            up |= gp[R - d : R - d + ah, R : R + aw]
            dn |= gp[R + d : R + d + ah, R : R + aw]
            lf |= gp[R : R + ah, R - d : R - d + aw]
            rt |= gp[R : R + ah, R + d : R + d + aw]
        line_like = white & ((up & dn) | (lf & rt))
        line_like &= np.arange(ah)[:, None] > (top[None, :] + 1)
        ys, xs = np.nonzero(line_like)
        if len(xs) > 300:
            idx = np.linspace(0, len(xs) - 1, 300).astype(int)
            ys, xs = ys[idx], xs[idx]
        line_pts = np.column_stack([(xs + 0.5) * scale, (ys + 0.5) * scale]) if len(xs) else np.empty((0, 2))

        # Shot change (colour histogram) and coarse camera shift
        hist = cv2.calcHist([small], [0, 1, 2], None, [4, 4, 4], [0, 256, 0, 256, 0, 256]).ravel()
        hist /= max(1.0, hist.sum())
        cut = self._prev_hist is not None and float(np.abs(hist - self._prev_hist).sum()) > 0.5
        self._prev_hist = hist
        # Coarse image of the turf only (players, crowd and sky masked out) so camera motion is not
        # confused with player motion.
        gw = 160
        gh = max(1, int(round(gw * ah / aw)))
        keep = (grass | white) & (np.arange(ah)[:, None] >= top[None, :])
        gray = cv2.resize(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (gw, gh), interpolation=cv2.INTER_AREA).astype(np.float32)
        keep_s = cv2.resize(keep.astype(np.uint8), (gw, gh), interpolation=cv2.INTER_NEAREST).astype(bool)
        gray[~keep_s] = np.nan
        shift = None
        if self._prev_small is not None and not cut and self._prev_small.shape == gray.shape:
            m = _block_shift(self._prev_small, gray)
            if m is not None:
                f = (aw / gw) * scale
                shift = (m[0] * f, m[1] * f)
        self._prev_small = gray

        # Players from detector boxes: feet and body height (unknown when the head is cut by the pitch edge)
        players = []
        for x1, y1, x2, y2 in boxes:
            cu = (x1 + x2) / 2
            col = int(min(aw - 1, max(0, cu / scale)))
            cut_top = y1 / scale <= top[col] + 1
            players.append((cu, y2, 0.0 if cut_top else (y2 - y1)))
        tall = [p for p in players if p[2] / scale > ah * 0.3]
        close_up = len(players) > 0 and len(tall) >= max(1, len(players) * 0.5)
        usable = grass_ratio >= TACTICAL_MIN_GRASS and not close_up
        obs = FrameObs(t=t, usable=usable, cut=cut, touchline=touchline if usable else None, line_pts=line_pts if usable else np.empty((0, 2)), players=players if usable else [], shift=shift)
        self.observations.append(obs)
        return obs


# ---------------------------------------------------------------------------------------------
# Clip level


def _height_resid(rig: Rig, pose: Pose, players: list[tuple[float, float, float]]) -> list[float]:
    out = []
    for u, v, hpx in players:
        if hpx <= 0:
            continue
        gpt = pixel_to_ground(rig, pose, u, v)
        if gpt is None or not (-3 <= gpt[0] <= PITCH_L + 3 and -3 <= gpt[1] <= PITCH_W + 3):
            continue
        head = world_to_pixel(rig, pose, gpt[0], gpt[1], BODY_H)
        if head is None:
            continue
        pred = v - head[1]
        if pred > 1:
            out.append(math.log(hpx / pred))
    return out


def _solve_zoom(rig: Rig, o: FrameObs, width: int, cx: float, cy: float, prev: tuple[float, float]) -> tuple[float, float, float, float] | None:
    """Bisection on log(f) for the zoom where player heights agree. Returns (f, pan, tilt, spread)."""
    if o.touchline is None:
        return None
    tall = [p for p in o.players if p[2] > 0]
    if len(tall) < 3:
        return None

    def evaluate(f: float) -> tuple[float, float, float] | None:
        pan, tilt, ok = solve_pan_tilt(rig, f, cx, cy, width, o.touchline, prev)
        if not ok:
            return None
        res = _height_resid(rig, Pose(f, pan, tilt, cx, cy), tall)
        if len(res) < 3:
            return None
        return float(np.median(res)), pan, tilt

    lo, hi = math.log(width * 0.55), math.log(width * 10.0)
    rlo, rhi = evaluate(math.exp(lo)), evaluate(math.exp(hi))
    if rlo is None or rhi is None or not (rlo[0] > 0 >= rhi[0]):
        return None
    for _ in range(14):
        mid = (lo + hi) / 2
        rm = evaluate(math.exp(mid))
        if rm is None:
            return None
        if rm[0] > 0:
            lo = mid
        else:
            hi = mid
    f = math.exp((lo + hi) / 2)
    pan, tilt, ok = solve_pan_tilt(rig, f, cx, cy, width, o.touchline, prev)
    if not ok:
        return None
    res = np.array(_height_resid(rig, Pose(f, pan, tilt, cx, cy), tall))
    spread = float(np.median(np.abs(res - np.median(res)))) if len(res) else 0.5
    return f, pan, tilt, spread


def distance_to_marking(x: float, y: float) -> float:
    def seg(x1: float, y1: float, x2: float, y2: float) -> float:
        dx, dy = x2 - x1, y2 - y1
        L = dx * dx + dy * dy
        t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / L)) if L else 0.0
        return math.hypot(x - (x1 + t * dx), y - (y1 + t * dy))

    d = min(
        seg(0, 0, PITCH_L, 0),
        seg(0, PITCH_W, PITCH_L, PITCH_W),
        seg(0, 0, 0, PITCH_W),
        seg(PITCH_L, 0, PITCH_L, PITCH_W),
        seg(52.5, 0, 52.5, PITCH_W),
        abs(math.hypot(x - 52.5, y - 34) - 9.15),
    )
    for gx, s in ((0.0, 1.0), (PITCH_L, -1.0)):
        d = min(
            d,
            seg(gx + s * 16.5, 13.84, gx + s * 16.5, 54.16),
            seg(gx, 13.84, gx + s * 16.5, 13.84),
            seg(gx, 54.16, gx + s * 16.5, 54.16),
            seg(gx + s * 5.5, 24.84, gx + s * 5.5, 43.16),
            seg(gx, 24.84, gx + s * 5.5, 24.84),
            seg(gx, 43.16, gx + s * 5.5, 43.16),
        )
        if (s > 0 and x > 16.5) or (s < 0 and x < PITCH_L - 16.5):
            d = min(d, abs(math.hypot(x - (gx + s * 11), y - 34) - 9.15))
    return d


def _line_cost(rig: Rig, pose: Pose, pts: np.ndarray) -> float | None:
    if len(pts) < 20:
        return None
    tot = 0.0
    for u, v in pts[:: max(1, len(pts) // 120)]:
        gpt = pixel_to_ground(rig, pose, float(u), float(v))
        if gpt is None:
            continue
        if not (-5 <= gpt[0] <= PITCH_L + 5 and -5 <= gpt[1] <= PITCH_W + 5):
            tot += 2.0
        else:
            tot += min(2.0, distance_to_marking(gpt[0], gpt[1]))
    n = len(pts[:: max(1, len(pts) // 120)])
    return tot / n if n else None


def estimate_rig(obs: list[FrameObs], width: int, height: int, max_frames: int = 30) -> Rig:
    cx, cy = width / 2, height / 2
    cand = [o for o in obs if o.usable and o.touchline is not None and sum(1 for p in o.players if p[2] > 0) >= 5]
    if len(cand) < 3:
        return Rig()
    pick = cand[:: max(1, len(cand) // max_frames)][:max_frames]

    def cost(rig: Rig) -> float:
        prev = (0.0, math.atan2(rig.height, rig.dist + PITCH_W * 0.6))
        tot = 0.0
        for o in pick:
            z = _solve_zoom(rig, o, width, cx, cy, prev)
            if z is None:
                tot += 2.0
                continue
            prev = (z[1], z[2])
            lc = _line_cost(rig, Pose(z[0], z[1], z[2], cx, cy), o.line_pts)
            tot += (lc if lc is not None else 1.0) + z[3] * 2
        return tot / len(pick)

    # The cost is sharp in camera height, so the coarse grid can land next to the true valley: refine
    # around the three best coarse cells, then once more around the winner.
    scored: list[tuple[float, Rig]] = []
    for h in (10, 14, 18, 22, 27, 33, 40):
        for d in (10, 16, 22, 30, 38, 48, 60):
            rg = Rig(52.5, d, h)
            scored.append((cost(rg), rg))
    scored.sort(key=lambda cr: cr[0])
    best_c, best = scored[0]
    seen = {(best.dist, best.height)}
    for _, coarse in scored[:3]:
        for dh in (-3, -1.5, 0, 1.5, 3):
            for dd in (-5, -2.5, 0, 2.5, 5):
                rg = Rig(52.5, max(5.0, coarse.dist + dd), max(6.0, coarse.height + dh))
                if (rg.dist, rg.height) in seen:
                    continue
                seen.add((rg.dist, rg.height))
                c = cost(rg)
                if c < best_c:
                    best, best_c = rg, c
    fine = best
    for dh in (-0.75, 0, 0.75):
        for dd in (-1.25, 0, 1.25):
            rg = Rig(52.5, max(5.0, fine.dist + dd), max(6.0, fine.height + dh))
            if (rg.dist, rg.height) in seen:
                continue
            seen.add((rg.dist, rg.height))
            c = cost(rg)
            if c < best_c:
                best, best_c = rg, c
    return best


def estimate_poses(obs: list[FrameObs], width: int, height: int, rig: Rig, stride: int = 1) -> list[tuple[Pose | None, str]]:
    """Pose per observation. Solves every `stride`-th usable frame and interpolates the rest."""
    cx, cy = width / 2, height / 2
    n = len(obs)
    f_raw: list[float | None] = [None] * n
    prev = (0.0, math.atan2(rig.height, rig.dist + PITCH_W * 0.6))
    for i in range(0, n, stride):
        o = obs[i]
        if not o.usable:
            continue
        z = _solve_zoom(rig, o, width, cx, cy, prev)
        if z is None or z[3] > 0.12:
            continue
        f_raw[i] = z[0]
        prev = (z[1], z[2])
    known = [v for v in f_raw if v is not None]
    f_clip = float(np.median(known)) if known else width * 1.6
    for i, v in enumerate(f_raw):
        if v is not None and not (f_clip / 1.6 <= v <= f_clip * 1.6):
            f_raw[i] = None
    idx_known = [i for i, v in enumerate(f_raw) if v is not None]
    f_s = np.full(n, f_clip)
    if idx_known:
        f_s = np.interp(np.arange(n), idx_known, [f_raw[i] for i in idx_known])
        k = 7
        f_s = np.array([np.median(f_s[max(0, i - k) : i + k + 1]) for i in range(n)])

    pan: list[float | None] = [None] * n
    tilt: list[float | None] = [None] * n
    prev = (0.0, math.atan2(rig.height, rig.dist + PITCH_W * 0.6))
    for i in range(0, n, stride):
        o = obs[i]
        if not o.usable or o.touchline is None:
            continue
        p, t, ok = solve_pan_tilt(rig, float(f_s[i]), cx, cy, width, o.touchline, prev)
        if ok:
            # Near a corner the goal line or an ad board can pass for the touchline. Such a solution
            # throws the visible markings off the pitch drawing, so leave the frame to camera motion.
            lc = _line_cost(rig, Pose(float(f_s[i]), p, t, cx, cy), o.line_pts)
            ok = lc is None or lc <= LINE_COST_MAX
        if ok:
            pan[i], tilt[i] = p, t
            prev = (p, t)

    src = ["touchline" if p is not None else "none" for p in pan]

    # Frames without a trusted touchline follow the measured camera motion from the nearest solved
    # frames, forward and backward, blended by distance so both ends meet.
    def step(i: int) -> tuple[float, float] | None:
        sh = obs[i].shift
        if sh is None or not obs[i].usable or obs[i].cut:
            return None
        # content moved right (dx > 0) => camera turned left
        return -math.atan2(sh[0], f_s[i]), math.atan2(sh[1], f_s[i])

    fwd_p, fwd_t = list(pan), list(tilt)
    for i in range(1, n):
        if fwd_p[i] is not None or fwd_p[i - 1] is None:
            continue
        m = step(i)
        if m is not None:
            fwd_p[i] = fwd_p[i - 1] + m[0]
            fwd_t[i] = fwd_t[i - 1] + m[1]
    bwd_p, bwd_t = list(pan), list(tilt)
    for i in range(n - 2, -1, -1):
        if bwd_p[i] is not None or bwd_p[i + 1] is None:
            continue
        m = step(i + 1)
        if m is not None:
            bwd_p[i] = bwd_p[i + 1] - m[0]
            bwd_t[i] = bwd_t[i + 1] - m[1]
    solved_p, solved_t = list(pan), list(tilt)
    for i in range(n):
        if pan[i] is not None or not obs[i].usable:
            continue
        fa, ba = fwd_p[i], bwd_p[i]
        if fa is not None and ba is not None:
            lft = i
            while lft >= 0 and solved_p[lft] is None:
                lft -= 1
            rgt = i
            while rgt < n and solved_p[rgt] is None:
                rgt += 1
            wr = (i - lft) / max(1, rgt - lft)
            pan[i] = fa * (1 - wr) + ba * wr
            # vertical texture shift is too coarse to integrate; tilt barely moves, so interpolate it
            tilt[i] = solved_t[lft] * (1 - wr) + solved_t[rgt] * wr if lft >= 0 and rgt < n else fwd_t[i] * (1 - wr) + bwd_t[i] * wr
        elif fa is not None:
            pan[i], tilt[i] = fa, fwd_t[i]
        elif ba is not None:
            pan[i], tilt[i] = ba, bwd_t[i]
        else:
            continue
        src[i] = "motion"

    def smooth(vals: list[float | None]) -> list[float | None]:
        out: list[float | None] = []
        for i, v in enumerate(vals):
            if v is None:
                out.append(None)
                continue
            b = [vals[j] for j in range(max(0, i - 2), min(n, i + 3)) if vals[j] is not None]
            out.append(float(np.mean(b)))
        return out

    pan_s, tilt_s = smooth(pan), smooth(tilt)
    out: list[tuple[Pose | None, str]] = []
    for i in range(n):
        if not obs[i].usable or pan_s[i] is None:
            out.append((None, "none"))
        else:
            out.append((Pose(float(f_s[i]), pan_s[i], tilt_s[i], cx, cy), src[i]))
    return out


def _refine_on_lines(rig: Rig, pose: Pose, pts: np.ndarray, cost: float) -> tuple[Pose, float]:
    """Nudge tilt and pan so the visible markings land on the drawn pitch.

    Frames posed from camera motion alone drift in tilt (the vertical texture shift is coarse), which
    throws the far side of the picture metres off. A small search on the marking cost pulls it back.
    """
    best, best_c = pose, cost

    def try_(p: Pose) -> None:
        nonlocal best, best_c
        c = _line_cost(rig, p, pts)
        if c is not None and c < best_c:
            best, best_c = p, c

    for step, span in ((math.radians(0.5), 6), (math.radians(0.1), 5)):
        base = best
        for k in range(-span, span + 1):
            try_(Pose(base.f, base.pan, base.tilt + k * step, base.cx, base.cy))
        base = best
        for k in range(-3, 4):
            try_(Pose(base.f, base.pan + k * step, base.tilt, base.cx, base.cy))
    return best, best_c


# ---------------------------------------------------------------------------------------------
# Pipeline hook

QUALITY = {"touchline": 0.85, "motion": 0.65}


def apply_camera_model(
    obs: list[FrameObs],
    width: int,
    height: int,
    chunks: list[tuple[int, list[dict], list[dict]]],
    min_posed_ratio: float = 0.3,
) -> dict | None:
    """Re-project every row of `chunks` (in place) with the per-frame camera pose.

    Rows need ``t``, ``px_x`` and ``px_y``; frame rows get ``H``, ``homography_quality`` and
    ``is_tactical_shot``. A frame is a tactical (wide) shot when turf covers >= 35 % of it, it is not a
    close-up, a pose was found and the visible markings land within REPROJ_MAX_M of the drawn pitch.
    Rows on other frames (replays, close-ups, bench shots, captions) are dropped, and so are people
    more than 0.5 m outside the lines (crowd, staff, substitutes, ball kids, camera crew).
    Ball rows are skipped here; the caller re-projects ball candidates with :func:`homography_at`.
    Returns a summary, or None when the clip does not look like a broadcast wide shot.
    """
    if len(obs) < 5:
        return None
    rig = estimate_rig(obs, width, height)
    stride = max(1, len(obs) // 1500)
    poses = estimate_poses(obs, width, height, rig, stride=stride)
    by_t: dict[float, tuple[np.ndarray, str]] = {}
    rejected_reproj = 0
    for o, (pose, src) in zip(obs, poses):
        if pose is None:
            continue
        if len(o.line_pts) >= 40:
            lc = _line_cost(rig, pose, o.line_pts)
            if src == "motion" and lc is not None and lc > 0.5:
                pose, lc = _refine_on_lines(rig, pose, o.line_pts, lc)
            if lc is not None and lc > REPROJ_MAX_M:
                rejected_reproj += 1
                continue
        Hm = homography_from_pose(rig, pose, width, height)
        if Hm is not None:
            by_t[round(o.t, 4)] = (Hm, src)
    posed = len(by_t) / len(obs)
    if posed < min_posed_ratio:
        return None

    lo_x, hi_x = -IN_PLAY_MARGIN_M, PITCH_L + IN_PLAY_MARGIN_M
    lo_y, hi_y = -IN_PLAY_MARGIN_M, PITCH_W + IN_PLAY_MARGIN_M
    off_pitch = 0
    for _, p_rows, f_rows in chunks:
        for fr in f_rows:
            hit = by_t.get(round(float(fr["t"]), 4))
            fr["is_tactical_shot"] = hit is not None
            if hit is None:
                fr["homography_quality"] = 0.0
            else:
                fr["H"] = hit[0].reshape(-1).tolist()
                fr["homography_quality"] = QUALITY[hit[1]]
        kept = []
        for r in p_rows:
            if r.get("cls") == "ball":
                continue
            hit = by_t.get(round(float(r["t"]), 4))
            if hit is None:
                continue
            g = _apply_h(hit[0], float(r["px_x"]), float(r["px_y"]))
            if g is None:
                continue
            if not (lo_x <= g[0] <= hi_x and lo_y <= g[1] <= hi_y):
                off_pitch += 1
                continue
            r["x"] = float(np.clip(g[0], 0.0, PITCH_L))
            r["y"] = float(np.clip(g[1], 0.0, PITCH_W))
            kept.append(r)
        p_rows[:] = kept

    n_touch = sum(1 for _, s in poses if s == "touchline")
    return {
        "method": "broadcast_camera",
        "rig": {"cam_x": rig.cam_x, "dist": rig.dist, "height": rig.height},
        "posed_ratio": round(posed, 3),
        "touchline_ratio": round(n_touch / len(obs), 3),
        "tactical_ratio": round(posed, 3),
        "rejected_reprojection": rejected_reproj,
        "removed_off_pitch_rows": off_pitch,
        "_h_by_t": by_t,
    }


def _apply_h(Hm: np.ndarray, u: float, v: float) -> tuple[float, float] | None:
    w = Hm[2, 0] * u + Hm[2, 1] * v + Hm[2, 2]
    if abs(w) < 1e-9:
        return None
    return (Hm[0, 0] * u + Hm[0, 1] * v + Hm[0, 2]) / w, (Hm[1, 0] * u + Hm[1, 1] * v + Hm[1, 2]) / w
