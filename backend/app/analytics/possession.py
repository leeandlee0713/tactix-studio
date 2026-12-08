"""Ball possession state machine with hysteresis (SPEC 8.2.1)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from app.config import analytics_config


@dataclass
class PossessionResult:
    frame_states: pd.DataFrame  # columns: t, dt, state, raw_candidate
    summary: dict[str, float]


def compute_possession(
    tracks_df: pd.DataFrame,
    frames_df: pd.DataFrame,
    cfg: dict[str, Any] | None = None,
) -> PossessionResult:
    """
    Classify every frame into one of:
    'home', 'away', 'contested', 'loose', 'dead'.
    """
    pc = analytics_config(cfg)["possession"]
    control_r = float(pc["control_radius_m"])
    confirm_sec = float(pc["confirm_sec"])
    hold_sec = float(pc["hold_sec"])
    missing_dead_sec = float(pc["ball_missing_dead_sec"])

    if frames_df.empty:
        return PossessionResult(
            frame_states=pd.DataFrame(columns=["t", "dt", "state", "raw_candidate"]),
            summary={"home_sec": 0.0, "away_sec": 0.0, "contested_sec": 0.0, "loose_sec": 0.0, "dead_sec": 0.0},
        )

    fm = frames_df.sort_values("t").reset_index(drop=True)
    t_arr = fm["t"].to_numpy(dtype=np.float64)
    dt_arr = fm["dt"].to_numpy(dtype=np.float64)
    cut_arr = fm["scene_cut"].astype(bool).to_numpy()
    n_frames = len(fm)

    # Index players and balls by timestamp
    balls = tracks_df[tracks_df["cls"] == "ball"] if not tracks_df.empty else pd.DataFrame()
    ball_map: dict[float, tuple[float, float]] = {}
    if not balls.empty:
        for row in balls[["t", "x", "y"]].itertuples(index=False):
            ball_map[float(row.t)] = (float(row.x), float(row.y))

    players = (
        tracks_df[tracks_df["cls"].isin(["player", "goalkeeper"]) & tracks_df["team"].isin(["home", "away"])]
        if not tracks_df.empty
        else pd.DataFrame()
    )
    home_by_t: dict[float, np.ndarray] = {}
    away_by_t: dict[float, np.ndarray] = {}
    if not players.empty:
        for (t_val, team_val), grp in players.groupby(["t", "team"], observed=True):
            coords = grp[["x", "y"]].to_numpy(dtype=np.float64)
            if team_val == "home":
                home_by_t[float(t_val)] = coords
            else:
                away_by_t[float(t_val)] = coords

    # State machine
    confirmed_owner: str | None = None
    cand_team: str | None = None
    cand_elapsed = 0.0
    since_touch = 0.0
    ball_missing_elapsed = 0.0

    states: list[str] = []
    raw_cands: list[str] = []

    for i in range(n_frames):
        t = float(t_arr[i])
        dt = float(dt_arr[i])
        if cut_arr[i]:
            confirmed_owner = None
            cand_team = None
            cand_elapsed = 0.0
            since_touch = 0.0
            ball_missing_elapsed = 0.0
            states.append("dead")
            raw_cands.append("dead")
            continue

        bxy = ball_map.get(t)
        if bxy is None:
            ball_missing_elapsed += dt
            since_touch += dt
            cand_team = None
            cand_elapsed = 0.0
            if ball_missing_elapsed > missing_dead_sec:
                confirmed_owner = None
                states.append("dead")
            elif confirmed_owner is not None and since_touch <= hold_sec:
                states.append(confirmed_owner)
            else:
                confirmed_owner = None
                states.append("loose")
            raw_cands.append("missing")
            continue

        ball_missing_elapsed = 0.0
        bx, by = bxy
        h_pts = home_by_t.get(t)
        a_pts = away_by_t.get(t)

        dh = float(np.min(np.hypot(h_pts[:, 0] - bx, h_pts[:, 1] - by))) if h_pts is not None and len(h_pts) else np.inf
        da = float(np.min(np.hypot(a_pts[:, 0] - bx, a_pts[:, 1] - by))) if a_pts is not None and len(a_pts) else np.inf

        h_in = dh <= control_r
        a_in = da <= control_r

        if h_in and a_in:
            raw_cands.append("contested")
            cand_team = None
            cand_elapsed = 0.0
            since_touch = 0.0
            states.append("contested")
        elif h_in or a_in:
            team = "home" if h_in else "away"
            raw_cands.append(team)
            since_touch = 0.0
            if cand_team == team:
                cand_elapsed += dt
            else:
                cand_team = team
                cand_elapsed = dt

            if confirmed_owner == team:
                states.append(team)
            elif cand_elapsed >= confirm_sec - 1e-9:
                confirmed_owner = team
                states.append(team)
            elif confirmed_owner is not None:
                # Transitional frame before switching owner
                states.append(confirmed_owner)
            else:
                states.append("loose")
        else:
            raw_cands.append("far")
            cand_team = None
            cand_elapsed = 0.0
            since_touch += dt
            if confirmed_owner is not None and since_touch <= hold_sec:
                states.append(confirmed_owner)
            else:
                confirmed_owner = None
                states.append("loose")

    fs = pd.DataFrame(
        {
            "t": t_arr,
            "dt": dt_arr,
            "state": states,
            "raw_candidate": raw_cands,
        }
    )

    totals = fs.groupby("state")["dt"].sum().to_dict()
    summary = {
        "home_sec": round(float(totals.get("home", 0.0)), 4),
        "away_sec": round(float(totals.get("away", 0.0)), 4),
        "contested_sec": round(float(totals.get("contested", 0.0)), 4),
        "loose_sec": round(float(totals.get("loose", 0.0)), 4),
        "dead_sec": round(float(totals.get("dead", 0.0)), 4),
    }
    return PossessionResult(frame_states=fs, summary=summary)
