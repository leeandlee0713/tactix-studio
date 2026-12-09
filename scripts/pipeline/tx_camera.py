"""Broadcast main-camera calibration for Stage 1 (CPU only, no learned keypoint model).

The main TV camera stands near the halfway line, behind the near touchline and above it. With that
position fixed per match, every frame is explained by only three numbers: pan, tilt and field of view.
We fit those to the white pitch lines (chamfer distance on a distance transform, coarse grid + Nelder-Mead),
then refine the homography with RANSAC on matched line-intersection keypoints and smooth it over time
with an EMA. Frames that the main-camera model cannot explain (behind-goal angles, close-ups,
most replays) fail the fit, which doubles as a "not MAIN_WIDE" filter.
"""
from __future__ import annotations

import math

import cv2
import numpy as np

from tx_common import PITCH_L, PITCH_W

WORK_W, WORK_H = 640, 360


def configure(frame_w: int, frame_h: int, work_w: int = 640) -> None:
    """Work resolution keeps the video's aspect ratio (square pixels are assumed by the camera model)."""
    global WORK_W, WORK_H
    WORK_W = int(work_w)
    WORK_H = int(round(work_w * frame_h / max(1, frame_w) / 2) * 2)
TRUNC = 12.0  # px, distance-transform truncation at work resolution


# ----------------------------------------------------------------------------- pitch model
def _arc(cx, cy, rad, a0, a1, step=0.5):
    n = max(4, int(abs(a1 - a0) * rad / step))
    a = np.linspace(a0, a1, n)
    return np.stack([cx + rad * np.cos(a), cy + rad * np.sin(a)], 1)


def _seg(p, q, step=0.5):
    n = max(2, int(math.hypot(q[0] - p[0], q[1] - p[1]) / step) + 1)
    t = np.linspace(0, 1, n)[:, None]
    return np.array(p)[None] * (1 - t) + np.array(q)[None] * t


def pitch_polylines(step=0.5) -> list[np.ndarray]:
    L, W = PITCH_L, PITCH_W
    cy = W / 2
    pl = [_seg((0, 0), (L, 0), step), _seg((0, W), (L, W), step), _seg((0, 0), (0, W), step),
          _seg((L, 0), (L, W), step), _seg((L / 2, 0), (L / 2, W), step), _arc(L / 2, cy, 9.15, 0, 2 * math.pi, step)]
    for side in (0, 1):
        sx = (lambda x: x) if side == 0 else (lambda x: L - x)
        pb = [(sx(0), cy - 20.16), (sx(16.5), cy - 20.16), (sx(16.5), cy + 20.16), (sx(0), cy + 20.16)]
        ga = [(sx(0), cy - 9.16), (sx(5.5), cy - 9.16), (sx(5.5), cy + 9.16), (sx(0), cy + 9.16)]
        for box in (pb, ga):
            pl += [_seg(box[0], box[1], step), _seg(box[1], box[2], step), _seg(box[2], box[3], step)]
        # penalty arc: part of r=9.15 around the spot that lies outside the box
        spot = sx(11.0)
        da = math.acos(5.5 / 9.15)
        if side == 0:
            pl.append(_arc(spot, cy, 9.15, -da, da, step))
        else:
            pl.append(_arc(spot, cy, 9.15, math.pi - da, math.pi + da, step))
    return pl


def pitch_keypoints() -> np.ndarray:
    L, W = PITCH_L, PITCH_W
    cy = W / 2
    k = [(0, 0), (L, 0), (0, W), (L, W), (L / 2, 0), (L / 2, W), (L / 2, cy - 9.15), (L / 2, cy + 9.15)]
    for x0, x1 in ((0, 16.5), (L, L - 16.5)):
        k += [(x0, cy - 20.16), (x0, cy + 20.16), (x1, cy - 20.16), (x1, cy + 20.16)]
    for x0, x1 in ((0, 5.5), (L, L - 5.5)):
        k += [(x0, cy - 9.16), (x0, cy + 9.16), (x1, cy - 9.16), (x1, cy + 9.16)]
    return np.array(k, float)


POLYS_FINE = pitch_polylines(0.5)
SAMPLES = np.concatenate(pitch_polylines(1.0), 0)
KEYPOINTS = pitch_keypoints()


# ----------------------------------------------------------------------------- camera
def _rot(pan, tilt):
    th, ph = np.radians(pan), np.radians(tilt)
    st, ct, sp, cp = np.sin(th), np.cos(th), np.sin(ph), np.cos(ph)
    right = np.stack([ct, st, np.zeros_like(st)], -1)
    down = np.stack([-st * sp, ct * sp, -cp], -1)
    fwd = np.stack([st * cp, -ct * cp, -sp], -1)
    return right, down, fwd


def project_many(params: np.ndarray, pts: np.ndarray, cam: tuple[float, float, float]):
    """params (C,3) = pan, tilt, hfov in degrees; pts (N,2) metres -> u, v, zc each (C,N) at work resolution."""
    right, down, fwd = _rot(params[:, 0], params[:, 1])
    f = (WORK_W / 2) / np.tan(np.radians(params[:, 2]) / 2)
    vx = pts[None, :, 0] - cam[0]
    vy = pts[None, :, 1] - cam[1]
    vz = -cam[2]
    xc = right[:, 0:1] * vx + right[:, 1:2] * vy
    yc = down[:, 0:1] * vx + down[:, 1:2] * vy + down[:, 2:3] * vz
    zc = fwd[:, 0:1] * vx + fwd[:, 1:2] * vy + fwd[:, 2:3] * vz
    zs = np.where(zc > 0.5, zc, np.nan)
    u = WORK_W / 2 + f[:, None] * xc / zs
    v = WORK_H / 2 + f[:, None] * yc / zs
    return u, v


def H_from_params(p, cam) -> np.ndarray:
    """World (metres, z=0) -> work-resolution image homography."""
    right, down, fwd = _rot(np.array([p[0]]), np.array([p[1]]))
    R = np.stack([right[0], down[0], fwd[0]], 0)
    f = (WORK_W / 2) / math.tan(math.radians(p[2]) / 2)
    K = np.array([[f, 0, WORK_W / 2], [0, f, WORK_H / 2], [0, 0, 1.0]])
    C = np.array(cam, float)
    M = np.stack([R[:, 0], R[:, 1], -R @ C], 1)
    H = K @ M
    return H / H[2, 2]


def apply_H(H, pts):
    pts = np.asarray(pts, float).reshape(-1, 2)
    hom = np.concatenate([pts, np.ones((len(pts), 1))], 1) @ H.T
    w = hom[:, 2:3]
    w = np.where(np.abs(w) < 1e-9, 1e-9, w)
    return hom[:, :2] / w, hom[:, 2]


# ----------------------------------------------------------------------------- image features
def line_features(bgr: np.ndarray, block: np.ndarray, person_boxes) -> dict:
    """bgr at any size -> work-res white-line mask, field mask, green ratio, distance transform."""
    img = cv2.resize(bgr, (WORK_W, WORK_H), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    green = cv2.inRange(hsv, (30, 40, 35), (95, 255, 255))
    green[block > 0] = 0
    valid = max(1, int((block == 0).sum()))
    green_ratio = float((green > 0).sum()) / valid
    field = cv2.morphologyEx(green, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (25, 25)))
    cnts, _ = cv2.findContours(field, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    field = np.zeros_like(field)
    if cnts:
        c = max(cnts, key=cv2.contourArea)
        if cv2.contourArea(c) > 0.05 * WORK_W * WORK_H:
            cv2.drawContours(field, [c], -1, 255, -1)
            field = cv2.erode(field, np.ones((5, 5), np.uint8))
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    tophat = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    lines = ((tophat > 8) & (hsv[..., 1] < 150) & (field > 0)).astype(np.uint8)
    lines[block > 0] = 0
    sx, sy = WORK_W / bgr.shape[1], WORK_H / bgr.shape[0]
    for (x1, y1, x2, y2) in person_boxes:
        pad = 3
        lines[max(0, int(y1 * sy) - pad):int(y2 * sy) + pad, max(0, int(x1 * sx) - pad):int(x2 * sx) + pad] = 0
    n, lab, stats, _ = cv2.connectedComponentsWithStats(lines, connectivity=8)
    keep = np.zeros(n, bool)
    keep[1:] = stats[1:, cv2.CC_STAT_AREA] >= 12
    lines = keep[lab].astype(np.uint8)
    dt = cv2.distanceTransform((1 - lines).astype(np.uint8) * 255, cv2.DIST_L2, 3)
    dt = np.minimum(dt, TRUNC).astype(np.float32)
    ys, xs = np.nonzero(lines)
    if len(xs) > 1500:
        sel = np.random.default_rng(0).choice(len(xs), 1500, replace=False)
        xs, ys = xs[sel], ys[sel]
    return {"lines": lines, "field": field, "green_ratio": green_ratio, "dt": dt,
            "line_px": np.stack([xs, ys], 1), "n_line_px": int(lines.sum()), "block": block}


# ----------------------------------------------------------------------------- scoring
def _m2i(u, v, feat):
    """model->image chamfer for (C,N) projections. Returns mean truncated distance and visible count."""
    dt, block = feat["dt"], feat["block"]
    ok = np.isfinite(u) & np.isfinite(v) & (u >= 0) & (u < WORK_W - 1) & (v >= 0) & (v < WORK_H - 1)
    ui = np.where(ok, u, 0).astype(np.int32)
    vi = np.where(ok, v, 0).astype(np.int32)
    ok &= block[vi, ui] == 0
    d = np.where(ok, dt[vi, ui], 0.0)
    n = ok.sum(1)
    return d.sum(1) / np.maximum(n, 1), n


def _render(H, block):
    canvas = np.zeros((WORK_H, WORK_W), np.uint8)
    for poly in POLYS_FINE:
        uv, w = apply_H(H, poly)
        good = (w > 0.5) & (np.abs(uv) < 1e5).all(1)
        if good.sum() < 2:
            continue
        idx = np.nonzero(good)[0]
        runs = np.split(idx, np.nonzero(np.diff(idx) > 1)[0] + 1)
        for run in runs:
            if len(run) >= 2:
                cv2.polylines(canvas, [np.round(uv[run]).astype(np.int32)], False, 1, 1)
    canvas[block > 0] = 0
    return canvas


def score_H(H, feat) -> tuple[float, int]:
    """Bidirectional truncated chamfer in [0,1] (lower is better) + visible model sample count."""
    uv, w = apply_H(H, SAMPLES)
    u = np.where(w > 0.5, uv[:, 0], np.nan)[None]
    v = np.where(w > 0.5, uv[:, 1], np.nan)[None]
    m2i, n = _m2i(u, v, feat)
    n = int(n[0])
    if n < 40 or len(feat["line_px"]) < 60:
        return 1.0, n
    rend = _render(H, feat["block"])
    if rend.sum() < 40:
        return 1.0, n
    dtm = np.minimum(cv2.distanceTransform((1 - rend) * 255, cv2.DIST_L2, 3), TRUNC)
    lp = feat["line_px"]
    d = np.sort(dtm[lp[:, 1], lp[:, 0]])
    i2m = float(d[: max(1, int(len(d) * 0.75))].mean())  # trimmed: ad boards / crowd edges are outliers
    return 0.5 * float(m2i[0]) / TRUNC + 0.5 * i2m / TRUNC, n


class CameraFitter:
    """Per-match fitter. cam = (x, y, height) of the main camera in world metres."""

    GOOD = 0.36   # accept threshold for the bidirectional score (clean fits ~0.25-0.30 on real TV footage)
    def __init__(self, cam=(52.5, PITCH_W + 38.0, 20.0)):
        self.cam = tuple(cam)

    def coarse(self, feat, pan_c=0.0, pan_span=55.0, top=6):
        pans = np.arange(pan_c - pan_span, pan_c + pan_span + 0.01, 2.5)
        tilts = np.arange(6.0, 32.01, 2.0)
        fovs = np.exp(np.linspace(np.log(8.0), np.log(62.0), 13))
        grid = np.array(np.meshgrid(pans, tilts, fovs, indexing="ij")).reshape(3, -1).T
        best = []
        for i in range(0, len(grid), 1500):
            g = grid[i:i + 1500]
            u, v = project_many(g, SAMPLES, self.cam)
            m, n = _m2i(u, v, feat)
            m = np.where(n >= 60, m, TRUNC)
            best.append(np.stack([m, np.arange(i, i + len(g))], 1))
        best = np.concatenate(best)
        order = best[np.argsort(best[:, 0])][:400]
        pool = []
        for _, idx in order:
            p = grid[int(idx)]
            if all(np.abs(p - q).max() > 2.0 for q in pool):
                pool.append(p)
            if len(pool) >= 60:
                break
        scored = sorted(((score_H(H_from_params(p, self.cam), feat)[0], i) for i, p in enumerate(pool)))
        picks = [pool[i] for _, i in scored[:top]]
        return picks

    def refine(self, p0, feat, iters=70):
        from scipy.optimize import minimize

        cam = self.cam

        def f(p):
            if not (4.0 < p[1] < 40.0 and 4.0 < p[2] < 75.0):
                return 1.0
            return score_H(H_from_params(p, cam), feat)[0]

        res = minimize(f, np.asarray(p0, float), method="Nelder-Mead",
                       options={"maxiter": iters, "xatol": 0.05, "fatol": 1e-4,
                                "initial_simplex": np.asarray(p0, float) + np.array(
                                    [[0, 0, 0], [1.5, 0, 0], [0, 0.8, 0], [0, 0, max(0.6, p0[2] * 0.05)]])})
        return res.x, float(res.fun)

    def fit(self, feat, prev=None):
        """Returns (params, score). Tries warm start from the previous frame first."""
        if prev is not None:
            p, s = self.refine(prev, feat, iters=45)
            if s < self.GOOD:
                return p, s
            cands = self.coarse(feat, pan_c=float(prev[0]), pan_span=15.0, top=3)
        else:
            cands = self.coarse(feat, top=5)
        best = (None, 1.0)
        for c in cands:
            p, s = self.refine(c, feat)
            if s < best[1]:
                best = (p, s)
            if s < 0.27:
                break
        return best


def detect_intersections(lines: np.ndarray) -> np.ndarray:
    segs = cv2.HoughLinesP(lines * 255, 1, np.pi / 180, threshold=30, minLineLength=25, maxLineGap=6)
    if segs is None:
        return np.zeros((0, 2))
    segs = np.asarray(segs).reshape(-1, 4).astype(float)[:60]
    pts = []
    for i in range(len(segs)):
        x1, y1, x2, y2 = segs[i]
        d1 = np.array([x2 - x1, y2 - y1])
        for j in range(i + 1, len(segs)):
            x3, y3, x4, y4 = segs[j]
            d2 = np.array([x4 - x3, y4 - y3])
            cross = d1[0] * d2[1] - d1[1] * d2[0]
            nn = np.linalg.norm(d1) * np.linalg.norm(d2)
            if nn == 0 or abs(cross) / nn < math.sin(math.radians(20)):
                continue
            t = ((x3 - x1) * d2[1] - (y3 - y1) * d2[0]) / cross
            s = ((x3 - x1) * d1[1] - (y3 - y1) * d1[0]) / cross
            if -0.15 <= t <= 1.15 and -0.15 <= s <= 1.15:
                pts.append((x1 + t * d1[0], y1 + t * d1[1]))
    return np.array(pts) if pts else np.zeros((0, 2))


def ransac_refine(H_cam, feat, max_px=9.0):
    """Keypoint RANSAC homography: projected model intersections <-> detected line intersections."""
    inter = detect_intersections(feat["lines"])
    if len(inter) < 4:
        return None, 0
    uv, w = apply_H(H_cam, KEYPOINTS)
    src, dst = [], []
    for k in range(len(KEYPOINTS)):
        if w[k] <= 0.5 or not (0 <= uv[k, 0] < WORK_W and 0 <= uv[k, 1] < WORK_H):
            continue
        d = np.linalg.norm(inter - uv[k], axis=1)
        j = int(np.argmin(d))
        if d[j] < max_px:
            src.append(KEYPOINTS[k])
            dst.append(inter[j])
    if len(src) < 4:
        return None, len(src)
    H, inl = cv2.findHomography(np.array(src), np.array(dst), cv2.RANSAC, 3.0)
    if H is None or inl is None or inl.sum() < 4:
        return None, len(src)
    return H / H[2, 2], int(inl.sum())


def icp_refine(H, feat, iters: int = 4, max_px: float = 8.0):
    """RANSAC homography on line-point correspondences (projected model sample -> nearest white-line pixel),
    iterated like ICP. Uses all visible lines, so it also corrects the camera-position assumption."""
    if "nn" not in feat:
        src = (1 - feat["lines"]).astype(np.uint8)
        _, lab = cv2.distanceTransformWithLabels(src, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
        zeros = np.argwhere(src == 0)  # row-major order == label order
        feat["nn"] = (lab, zeros)
    lab, zeros = feat["nn"]
    if len(zeros) < 50:
        return None
    dt = feat["dt"]
    cur = H
    for _ in range(iters):
        uv, w = apply_H(cur, SAMPLES)
        ok = (w > 0.5) & (uv[:, 0] >= 0) & (uv[:, 0] < WORK_W - 1) & (uv[:, 1] >= 0) & (uv[:, 1] < WORK_H - 1)
        if ok.sum() < 30:
            return None
        ui, vi = uv[ok, 0].astype(int), uv[ok, 1].astype(int)
        near = (dt[vi, ui] < max_px) & (feat["block"][vi, ui] == 0)
        if near.sum() < 25:
            return None
        li = lab[vi[near], ui[near]] - 1
        tgt = zeros[li][:, ::-1].astype(np.float64)  # (x, y)
        src_w = SAMPLES[ok][near]
        Hn, inl = cv2.findHomography(src_w, tgt, cv2.RANSAC, 2.5, maxIters=500)
        if Hn is None or inl is None or inl.sum() < 20:
            return None
        cur = Hn / Hn[2, 2]
        max_px = max(4.0, max_px * 0.7)
    return cur


def ema_H(H_prev, H_new, alpha=0.6):
    """EMA in image space on a grid of world points around the current view (stable for any H)."""
    if H_prev is None:
        return H_new
    grid = np.array([[WORK_W * a, WORK_H * b] for a in (0.2, 0.5, 0.8) for b in (0.45, 0.7, 0.92)])
    Hinv = np.linalg.inv(H_new)
    world, w = apply_H(Hinv, grid)
    if (w <= 0).any():
        return H_new
    p_new, _ = apply_H(H_new, world)
    p_old, w_old = apply_H(H_prev, world)
    if (w_old <= 0).any() or np.abs(p_old - p_new).max() > 80:  # big jump = new view, do not smear
        return H_new
    blend = alpha * p_new + (1 - alpha) * p_old
    H, _ = cv2.findHomography(world, blend, 0)
    return H / H[2, 2] if H is not None else H_new


def fov_polygon(H_w2i) -> list[list[float]]:
    """Visible pitch area (normalised 0..100) for a work-resolution world->image homography."""
    Hinv = np.linalg.inv(H_w2i)
    edge = []
    for t in np.linspace(0, 1, 9):
        edge.append((t * (WORK_W - 1), WORK_H - 1))
    for t in np.linspace(1, 0, 9):
        edge.append((t * (WORK_W - 1), 0))
    pts = []
    # bottom edge left->right, then right edge upward, top edge right->left, left edge downward (in image)
    ring = [(x, WORK_H - 1) for x in np.linspace(0, WORK_W - 1, 9)] + \
           [(WORK_W - 1, y) for y in np.linspace(WORK_H - 1, 0, 9)[1:]] + \
           [(x, 0) for x in np.linspace(WORK_W - 1, 0, 9)[1:]] + \
           [(0, y) for y in np.linspace(0, WORK_H - 1, 9)[1:-1]]
    for (x, y) in ring:
        # walk down from above-horizon points until they hit the ground plane
        yy = y
        while yy < WORK_H:
            p, w = apply_H(Hinv, [(x, yy)])
            if w[0] > 0 and abs(p[0, 0]) < 1000 and abs(p[0, 1]) < 1000:
                pts.append(p[0])
                break
            yy += 10
    if len(pts) < 3:
        return []
    poly = _clip_rect(np.array(pts), 0, 0, PITCH_L, PITCH_W)
    return [[round(px / PITCH_L * 100, 1), round(py / PITCH_W * 100, 1)] for px, py in poly]


def _clip_rect(poly, x0, y0, x1, y1):
    def clip(pts, inside, inter):
        out = []
        for i in range(len(pts)):
            a, b = pts[i - 1], pts[i]
            ia, ib = inside(a), inside(b)
            if ib:
                if not ia:
                    out.append(inter(a, b))
                out.append(b)
            elif ia:
                out.append(inter(a, b))
        return out

    def ix(xv):
        return lambda a, b: (xv, a[1] + (b[1] - a[1]) * (xv - a[0]) / ((b[0] - a[0]) or 1e-9))

    def iy(yv):
        return lambda a, b: (a[0] + (b[0] - a[0]) * (yv - a[1]) / ((b[1] - a[1]) or 1e-9), yv)

    pts = [tuple(p) for p in poly]
    for inside, inter in ((lambda p: p[0] >= x0, ix(x0)), (lambda p: p[0] <= x1, ix(x1)),
                          (lambda p: p[1] >= y0, iy(y0)), (lambda p: p[1] <= y1, iy(y1))):
        if not pts:
            break
        pts = clip(pts, inside, inter)
    return pts


def plausible(H_w2i) -> bool:
    """Reject degenerate homographies: the visible near part of the pitch must map to a sane world area."""
    try:
        Hinv = np.linalg.inv(H_w2i)
    except np.linalg.LinAlgError:
        return False
    pts = [(WORK_W * a, WORK_H * b) for a in (0.1, 0.5, 0.9) for b in (0.6, 0.95)]
    p, w = apply_H(Hinv, pts)
    if (w <= 0).any():
        return False
    if not ((p[:, 0] > -30) & (p[:, 0] < PITCH_L + 30) & (p[:, 1] > -20) & (p[:, 1] < PITCH_W + 60)).all():
        return False
    # left-to-right in the image must stay left-to-right on the pitch (no mirror)
    return bool(p[4, 0] > p[0, 0] and p[5, 0] > p[1, 0])
