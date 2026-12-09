"""Per-frame homography smoothing: confidence-weighted zero-phase EMA within each shot, with outlier rejection.

H maps image pixels to pitch metres. Matrices are compared through where they put a fixed grid of image points,
so smoothing never mixes projective scale: each H is normalised (H[2,2] = 1) and blended element-wise only with
neighbours of the same shot whose grid lands within ``outlier_m`` metres.
"""
from __future__ import annotations

import numpy as np


def _grid(width: int, height: int) -> np.ndarray:
    us = np.linspace(0.15, 0.85, 4) * width
    vs = np.linspace(0.45, 0.9, 3) * height
    return np.array([(u, v, 1.0) for u in us for v in vs])


def _project(H: np.ndarray, G: np.ndarray) -> np.ndarray | None:
    P = G @ H.T
    if np.any(P[:, 2] <= 1e-9):
        return None
    return P[:, :2] / P[:, 2:3]


def smooth_homographies(
    hs: list[np.ndarray | None],
    conf: list[float],
    shot_id: list[int],
    width: int,
    height: int,
    alpha: float = 0.75,
    outlier_m: float = 6.0,
) -> tuple[list[np.ndarray | None], list[float]]:
    """Return smoothed H and an updated confidence (0..1) per frame. Frames without H stay None."""
    n = len(hs)
    G = _grid(width, height)
    norm: list[np.ndarray | None] = []
    for H in hs:
        if H is None or abs(H[2, 2]) < 1e-12:
            norm.append(None)
        else:
            norm.append(H / H[2, 2])
    out_conf = [float(c) if norm[i] is not None else 0.0 for i, c in enumerate(conf)]

    # outliers: a frame whose grid jumps away from both neighbours in the same shot
    proj = [(_project(H, G) if H is not None else None) for H in norm]
    for i in range(n):
        if proj[i] is None:
            continue
        nb = [j for j in (i - 1, i + 1) if 0 <= j < n and proj[j] is not None and shot_id[j] == shot_id[i]]
        if len(nb) == 2:
            # a spike: far from the midpoint of its neighbours while the neighbours agree with each other
            mid = (proj[nb[0]] + proj[nb[1]]) / 2.0
            d_mid = float(np.median(np.linalg.norm(proj[i] - mid, axis=1)))
            d_nb = float(np.median(np.linalg.norm(proj[nb[0]] - proj[nb[1]], axis=1)))
            if d_mid > outlier_m and d_mid > 2.0 * d_nb:
                norm[i] = None
                out_conf[i] = 0.0

    def run(order: range) -> list[np.ndarray | None]:
        acc: np.ndarray | None = None
        w_acc = 0.0
        last_shot = None
        res: list[np.ndarray | None] = [None] * n
        for i in order:
            if shot_id[i] != last_shot:
                acc, w_acc, last_shot = None, 0.0, shot_id[i]
            H = norm[i]
            if H is None:
                res[i] = acc.copy() if acc is not None else None
                continue
            w = alpha * max(0.05, out_conf[i])
            if acc is None:
                acc, w_acc = H.copy(), out_conf[i]
            else:
                k = w / (w + (1 - alpha) * max(0.05, w_acc))
                acc = (1 - k) * acc + k * H
                w_acc = 0.7 * w_acc + 0.3 * out_conf[i]
            res[i] = acc.copy()
        return res

    fwd = run(range(n))
    bwd = run(range(n - 1, -1, -1))
    smoothed: list[np.ndarray | None] = []
    for a, b in zip(fwd, bwd):
        if a is None or b is None:
            smoothed.append(a if a is not None else b)
        else:
            smoothed.append((a + b) / 2.0)
    # frames that had no H but sit between posed frames of the same shot get the blend at a lower confidence
    for i in range(n):
        if norm[i] is None and smoothed[i] is not None:
            out_conf[i] = 0.3
    return smoothed, [round(min(1.0, max(0.0, c)), 3) for c in out_conf]
