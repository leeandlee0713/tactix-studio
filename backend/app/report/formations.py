"""Nearest standard formation for an average shape (Hungarian matching, scipy.optimize.linear_sum_assignment).

Both shapes are centred on their centroid and scaled per axis to the same spread, so a team that defends
deep and narrow still matches its formation. The reported distance is in metres of the observed shape."""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

TEMPLATES_PATH = Path(__file__).resolve().parents[3] / "shared" / "report_formations.json"


@lru_cache(maxsize=1)
def templates() -> dict[str, tuple[list[str], np.ndarray]]:
    raw = json.loads(TEMPLATES_PATH.read_text(encoding="utf-8"))
    out: dict[str, tuple[list[str], np.ndarray]] = {}
    for name, rows in raw.items():
        if name.startswith("_"):
            continue
        out[name] = ([r[0] for r in rows], np.array([[r[1], r[2]] for r in rows], dtype=float))
    return out


@dataclass
class FormationMatch:
    name: str
    distance_m: float
    slots: list[str]  # template slot per input point (same order as the input)
    ranking: list[tuple[str, float]]


def _normalise(p: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    c = p - p.mean(axis=0)
    s = c.std(axis=0)
    s[s < 1e-6] = 1.0
    return c / s, s


def match_formation(points_m: np.ndarray | list[tuple[float, float]], candidates: list[str] | None = None) -> FormationMatch | None:
    """points_m: outfield average positions in team-frame metres (GK excluded). Needs at least 6 points."""
    p = np.asarray(points_m, dtype=float)
    if p.ndim != 2 or len(p) < 6:
        return None
    pn, spread = _normalise(p)
    ranking: list[tuple[str, float, list[str]]] = []
    for name, (slots, tmpl) in templates().items():
        if candidates and name not in candidates:
            continue
        tn, _ = _normalise(tmpl)
        cost = ((pn[:, None, :] - tn[None, :, :]) ** 2 * (spread[None, None, :] ** 2)).sum(axis=2)
        rows, cols = linear_sum_assignment(cost)
        d = float(np.sqrt(cost[rows, cols]).mean())
        assigned = [""] * len(p)
        for r, c in zip(rows, cols):
            assigned[r] = slots[c]
        ranking.append((name, d, assigned))
    ranking.sort(key=lambda r: r[1])
    best = ranking[0]
    return FormationMatch(best[0], round(best[1], 2), best[2], [(n, round(d, 2)) for n, d, _ in ranking])
