"""Settled-structure formation (TactiX v3): each player's base position in attack and in defence.

Not a plain average over the whole clip. Frames are chosen where the ball is in play, the team is in the
phase asked for, and the shape is organised and slow:

    >= 7 players seen, mean team speed <= 2.2 m/s, std of forward speed <= 1.2 m/s,
    ball speed <= 8 m/s, width 25-60 m, length 15-48 m, runs lasting >= 1.5 s.

If too few frames pass, the top 30 % of the phase's frames by weight are used instead. Each frame gets
w(t) = exp(-v_team(t)^2 / (2 sigma^2)). Positions are averaged relative to the team centroid, then the
weighted mean centroid is added back, so a team moving up and down the pitch keeps its shape:

    p_i = c_bar + sum_t w(t) (p_i(t) - c(t)) / sum_t w(t)

Coordinates are team coordinates (the team attacks +x, 0 -> 105) plus the vertical board coordinates.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

import numpy as np
import pandas as pd

from app.analytics.formation import classify_formation
from app.analytics.phase_config import phase_config
from app.analytics.vertical import to_vertical


def _track_velocities(df: pd.DataFrame, dt_sec: float) -> pd.DataFrame:
    """vx, vy per row from positions about dt_sec apart within each track."""
    out = []
    ts = np.sort(df["t"].unique())
    if len(ts) > 1:
        dt_sec = max(dt_sec, 2.02 * float(np.median(np.diff(ts))))
    for _, g in df.sort_values("t").groupby("key", sort=False):
        t = g["t"].to_numpy()
        x = g["x"].to_numpy()
        y = g["y"].to_numpy()
        vx = np.zeros(len(g))
        vy = np.zeros(len(g))
        for i in range(len(g)):
            a = np.searchsorted(t, t[i] - dt_sec / 2, side="left")
            b = np.searchsorted(t, t[i] + dt_sec / 2, side="right") - 1
            if b > a and t[b] - t[a] > 1e-6:
                vx[i] = (x[b] - x[a]) / (t[b] - t[a])
                vy[i] = (y[b] - y[a]) / (t[b] - t[a])
        gg = g.copy()
        gg["vx"] = vx
        gg["vy"] = vy
        out.append(gg)
    return pd.concat(out, ignore_index=True) if out else df.assign(vx=[], vy=[])


def settled_formation(
    team_rows: pd.DataFrame,
    phase_by_t: dict[float, str],
    phase: str,
    ball_speed_by_t: dict[float, float],
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """team_rows: one team's players in team coordinates with columns t, key, x, y, cls."""
    c = phase_config(cfg)
    empty = {"shape": None, "frames_used": 0, "fallback": False, "players": [], "centroid": None}
    if team_rows.empty:
        return empty
    rows = _track_velocities(team_rows, c["velocity_dt_sec"])
    rows = rows[rows["t"].map(lambda tt: phase_by_t.get(round(float(tt), 4)) == phase)]
    if rows.empty:
        return empty

    frames = []
    for tt, g in rows.groupby("t"):
        field = g[g["cls"] != "goalkeeper"]
        if len(g) < 1:
            continue
        sp = np.hypot(g["vx"], g["vy"])
        v_team = float(sp.mean())
        frames.append({
            "t": float(tt),
            "n": len(g),
            "v_team": v_team,
            "vx_std": float(g["vx"].std(ddof=0)) if len(g) > 1 else 0.0,
            "ball": ball_speed_by_t.get(round(float(tt), 4), 0.0),
            "width": float(g["y"].max() - g["y"].min()),
            "length": float(field["x"].max() - field["x"].min()) if len(field) > 1 else 0.0,
            "w": float(np.exp(-(v_team**2) / (2 * c["settled_weight_sigma_mps"] ** 2))),
        })
    fdf = pd.DataFrame(frames).sort_values("t").reset_index(drop=True)
    lo_w, hi_w = c["settled_width_range_m"]
    lo_l, hi_l = c["settled_length_range_m"]
    ok = (
        (fdf["n"] >= c["settled_min_players"])
        & (fdf["v_team"] <= c["settled_max_team_speed_mps"])
        & (fdf["vx_std"] <= c["settled_max_vx_std_mps"])
        & (fdf["ball"] <= c["settled_max_ball_speed_mps"])
        & fdf["width"].between(lo_w, hi_w)
        & fdf["length"].between(lo_l, hi_l)
    ).to_numpy()
    # keep only runs lasting at least settled_min_duration_sec
    t = fdf["t"].to_numpy()
    dt = float(np.median(np.diff(t))) if len(t) > 1 else 0.1
    keep = np.zeros(len(ok), bool)
    i = 0
    while i < len(ok):
        if not ok[i]:
            i += 1
            continue
        j = i
        while j + 1 < len(ok) and ok[j + 1] and t[j + 1] - t[j] <= 2.5 * dt:
            j += 1
        if t[j] - t[i] + dt >= c["settled_min_duration_sec"]:
            keep[i : j + 1] = True
        i = j + 1

    fallback = False
    if keep.sum() * dt < c["settled_min_duration_sec"]:
        fallback = True
        cand = fdf[fdf["n"] >= min(c["settled_min_players"], int(fdf["n"].max()))]
        k = max(1, int(np.ceil(len(cand) * c["settled_fallback_top_ratio"])))
        sel_t = set(cand.nlargest(k, "w")["t"].round(4))
        keep = fdf["t"].round(4).isin(sel_t).to_numpy()
    chosen = fdf[keep]
    if chosen.empty:
        return empty
    w_by_t = dict(zip(chosen["t"].round(4), chosen["w"]))

    sel = rows[rows["t"].round(4).isin(w_by_t.keys())].copy()
    sel["w"] = sel["t"].round(4).map(w_by_t)
    cent = sel.groupby("t")[["x", "y"]].mean()
    sel = sel.merge(cent.rename(columns={"x": "x_c", "y": "y_c"}), left_on="t", right_index=True, how="left")
    sel["rx"] = sel["x"] - sel["x_c"]
    sel["ry"] = sel["y"] - sel["y_c"]
    cw = cent.index.map(lambda tt: w_by_t[round(float(tt), 4)]).to_numpy()
    c_bar = (float(np.average(cent["x"], weights=cw)), float(np.average(cent["y"], weights=cw)))

    agg: dict[str, dict[str, float]] = defaultdict(lambda: {"w": 0.0, "rx": 0.0, "ry": 0.0, "gk": 0.0})
    for r in sel.itertuples(index=False):
        a = agg[r.key]
        a["w"] += r.w
        a["rx"] += r.w * r.rx
        a["ry"] += r.w * r.ry
        a["gk"] += r.w * (1.0 if r.cls == "goalkeeper" else 0.0)
    total_w = float(sum(w_by_t.values()))
    players = []
    for key, a in sorted(agg.items(), key=lambda kv: -kv[1]["w"])[:11]:
        x = c_bar[0] + a["rx"] / a["w"]
        y = c_bar[1] + a["ry"] / a["w"]
        vx, vy = to_vertical(x, y)
        players.append({
            "key": key,
            "is_gk": a["gk"] / a["w"] > 0.5,
            "x": round(x, 2),
            "y": round(y, 2),
            "vx": round(vx, 2),
            "vy": round(vy, 2),
            "presence": round(a["w"] / total_w, 3),
        })
    outfield = [(p["x"], p["y"]) for p in players if not p["is_gk"]]
    form = classify_formation(outfield) if len(outfield) >= 8 else {"string": None}
    cvx, cvy = to_vertical(*c_bar)
    return {
        "shape": form.get("string"),
        "frames_used": int(len(chosen)),
        "seconds_used": round(len(chosen) * dt, 1),
        "fallback": fallback,
        "centroid": {"x": round(c_bar[0], 2), "y": round(c_bar[1], 2), "vx": round(cvx, 2), "vy": round(cvy, 2)},
        "players": players,
    }
