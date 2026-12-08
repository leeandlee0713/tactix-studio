"""Off-screen player imputation (Python twin of frontend/src/engine/broadcastImpute.ts).

For each team and tactical frame, players the camera does not show are placed by:
formation slot anchors -> block transform (centre + stretch) fitted by ridge least squares to the observed
players and to priors from the ball -> blended with where that player was last seen (moved with the team) ->
pushed outside the camera's field of view -> clamped to the pitch.

`Imputer` is the plugin seam: a learned model (GNN / Transformer over the observed set) can replace
`FormationImputer` by implementing the same ``impute`` signature and registering in ``IMPUTERS``.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.broadcast.geometry import PITCH_L, PITCH_W, Pt, clamp_pitch, push_outside

_SLOTS_PATH = Path(__file__).resolve().parents[3] / "shared" / "formation_slots.json"


def _load_slots() -> dict[str, list[tuple[str, float, float]]]:
    for p in (_SLOTS_PATH, Path(__file__).resolve().parents[2] / "shared" / "formation_slots.json"):
        if p.exists():
            raw = json.loads(p.read_text(encoding="utf-8"))
            return {k: [(s[0], float(s[1]), float(s[2])) for s in v] for k, v in raw.items() if not k.startswith("_")}
    raise FileNotFoundError("shared/formation_slots.json")


FORMATION_SLOTS = _load_slots()

CONFIG = {
    "k_prior": 0.9,
    "lambda_centre": 0.6,
    "lambda_stretch": 220.0,
    "memory_tau": 6.0,
    "conf_tau": 20.0,
    "fov_margin": 1.0,
}
MEAN_U, MEAN_V = 44.0, 34.0


def to_team(p: Pt, attacks_ltr: bool) -> Pt:
    return (p[0], p[1]) if attacks_ltr else (PITCH_L - p[0], PITCH_W - p[1])


from_team = to_team


@dataclass
class Block:
    cu: float
    cv: float
    ku: float
    kv: float

    def point(self, a: Pt) -> Pt:
        return (self.cu + self.ku * (a[0] - MEAN_U), self.cv + self.kv * (a[1] - MEAN_V))


def block_prior(ball_team: Pt | None) -> Block:
    bu, bv = ball_team if ball_team else (52.5, 34.0)
    return Block(0.55 * bu + 14.0, 34.0 + 0.35 * (bv - 34.0), CONFIG["k_prior"], CONFIG["k_prior"])


def _fit_axis(devs: list[float], obs: list[float], c0: float, k0: float) -> tuple[float, float]:
    lc, lk = CONFIG["lambda_centre"], CONFIG["lambda_stretch"]
    a11, a12, a22 = lc, 0.0, lk
    b1, b2 = lc * c0, lk * k0
    for d, o in zip(devs, obs):
        a11 += 1
        a12 += d
        a22 += d * d
        b1 += o
        b2 += d * o
    det = a11 * a22 - a12 * a12
    if abs(det) < 1e-9:
        return c0, k0
    c = (b1 * a22 - b2 * a12) / det
    k = (a11 * b2 - a12 * b1) / det
    return c, max(0.55, min(1.35, k))


def fit_block(anchors: list[Pt], observed: list[Pt], prior: Block) -> Block:
    cu, ku = _fit_axis([a[0] - MEAN_U for a in anchors], [o[0] for o in observed], prior.cu, prior.ku)
    cv, kv = _fit_axis([a[1] - MEAN_V for a in anchors], [o[1] for o in observed], prior.cv, prior.kv)
    return Block(cu, cv, ku, kv)


def gk_point(ball_team: Pt | None) -> Pt:
    bu, bv = ball_team if ball_team else (52.5, 34.0)
    return (4.0 + 0.1 * bu, 34.0 + 0.18 * (bv - 34.0))


def assign_slots(points: list[Pt], slot_pts: list[Pt], free: list[int]) -> list[int]:
    """Minimum-cost slot assignment (Hungarian via scipy when available, greedy otherwise)."""
    if not points or not free:
        return [-1] * len(points)
    try:
        import numpy as np
        from scipy.optimize import linear_sum_assignment

        C = np.array([[math.hypot(p[0] - slot_pts[s][0], p[1] - slot_pts[s][1]) for s in free] for p in points])
        r, c = linear_sum_assignment(C)
        out = [-1] * len(points)
        for i, j in zip(r, c):
            out[int(i)] = free[int(j)]
        return out
    except Exception:
        pairs = sorted((math.hypot(p[0] - slot_pts[s][0], p[1] - slot_pts[s][1]), i, s) for i, p in enumerate(points) for s in free)
        out, used = [-1] * len(points), set()
        for _, i, s in pairs:
            if out[i] < 0 and s not in used:
                out[i] = s
                used.add(s)
        return out


class Imputer(Protocol):
    name: str

    def impute(
        self,
        t: float,
        team: str,
        formation: str,
        attacks_ltr: bool,
        observed: list[dict[str, Any]],
        ball: Pt | None,
        fov: list[Pt] | None,
    ) -> list[dict[str, Any]]: ...

    def reset(self) -> None: ...


@dataclass
class _Memory:
    pos: Pt
    centre: Pt
    t: float
    id: int


class FormationImputer:
    """Formation block + last-seen memory. Observed players get ``slot``/``position`` filled in place."""

    name = "formation-block-v1"

    def __init__(self) -> None:
        self.memory: dict[tuple[str, int], _Memory] = {}

    def reset(self) -> None:
        self.memory.clear()

    def impute(self, t, team, formation, attacks_ltr, observed, ball, fov):
        tmpl = FORMATION_SLOTS.get(formation) or FORMATION_SLOTS["4-3-3"]
        anchors: list[Pt] = [(u, v) for _, u, v in tmpl]
        ball_t = to_team(ball, attacks_ltr) if ball else None
        prior = block_prior(ball_t)
        obs_t = [to_team((float(p["x"]), float(p["y"])), attacks_ltr) for p in observed]

        taken = {int(p.get("slot", -1)) for p in observed if int(p.get("slot", -1)) >= 0}
        unknown = [i for i, p in enumerate(observed) if int(p.get("slot", -1)) < 0]
        if unknown:
            prior_pts = [gk_point(ball_t) if s == 0 else prior.point(a) for s, a in enumerate(anchors)]
            # a goalkeeper can only take slot 0, an outfield player never does
            gk_i = [i for i in unknown if observed[i].get("role") == "GK"]
            out_i = [i for i in unknown if observed[i].get("role") != "GK"]
            got_pairs: list[tuple[int, int]] = []
            for i in gk_i[:1]:
                got_pairs.append((i, 0 if 0 not in taken else -1))
            free = [s for s in range(1, len(anchors)) if s not in taken]
            got_pairs += list(zip(out_i, assign_slots([obs_t[i] for i in out_i], prior_pts, free)))
            for i in gk_i[1:]:
                got_pairs.append((i, -1))
            for i, s in got_pairs:
                observed[i]["slot"] = s
                if s >= 0:
                    observed[i]["position"] = tmpl[s][0]

        fit_a, fit_o = [], []
        for p, o in zip(observed, obs_t):
            s = int(p.get("slot", -1))
            if s > 0:
                fit_a.append(anchors[s])
                fit_o.append(o)
        block = fit_block(fit_a, fit_o, prior)
        centre = (block.cu, block.cv)
        for p, o in zip(observed, obs_t):
            s = int(p.get("slot", -1))
            if s >= 0:
                self.memory[(team, s)] = _Memory(o, centre, t, int(p.get("id", -1)))

        seen = {int(p.get("slot", -1)) for p in observed}
        n_obs = len(observed)
        out: list[dict[str, Any]] = []
        for s, a in enumerate(anchors):
            if s in seen:
                continue
            pt = gk_point(ball_t) if s == 0 else block.point(a)
            mem = self.memory.get((team, s))
            dt = math.inf
            if mem is not None:
                dt = max(0.0, t - mem.t)
                w = math.exp(-dt / CONFIG["memory_tau"])
                carried = (mem.pos[0] + centre[0] - mem.centre[0], mem.pos[1] + centre[1] - mem.centre[1])
                pt = (w * carried[0] + (1 - w) * pt[0], w * carried[1] + (1 - w) * pt[1])
            pp = push_outside(clamp_pitch(from_team(pt, attacks_ltr)), fov, CONFIG["fov_margin"])
            mem_term = 0.6 * math.exp(-dt / CONFIG["conf_tau"]) if math.isfinite(dt) else 0.0
            conf = max(0.15, min(0.85, mem_term + 0.3 * min(1.0, n_obs / 10)))
            out.append(
                {
                    "id": mem.id if mem is not None and mem.id >= 0 else (100 if team == "home" else 200) + s,
                    "team": team,
                    "role": "GK" if s == 0 else "PLAYER",
                    "slot": s,
                    "position": tmpl[s][0],
                    "jersey": -1,
                    "x": round(pp[0], 2),
                    "y": round(pp[1], 2),
                    "status": "inferred",
                    "confidence": round(conf, 2),
                }
            )
        return out


IMPUTERS: dict[str, type] = {FormationImputer.name: FormationImputer}


def make_imputer(name: str | None = None) -> Imputer:
    return IMPUTERS.get(name or FormationImputer.name, FormationImputer)()
