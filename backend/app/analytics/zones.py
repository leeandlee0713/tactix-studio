"""Ball dwell time across thirds, 5 lanes, and 18 zones (SPEC 5.3 & 8.2.4)."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from app.analytics.frames import to_team_coords
from app.config import PITCH_L, PITCH_W, analytics_config

LANE_NAMES = ("left", "half_left", "center", "half_right", "right")
THIRD_NAMES = ("defensive", "middle", "attacking")


def _empty_zone_block(reason: str | None = None) -> dict[str, Any]:
    thirds = {k: {"sec": 0.0, "pct": 0.0} for k in THIRD_NAMES}
    lanes = {k: {"sec": 0.0, "pct": 0.0} for k in LANE_NAMES}
    zones18 = {str(i): {"sec": 0.0, "pct": 0.0} for i in range(1, 19)}
    out: dict[str, Any] = {"thirds": thirds, "lanes": lanes, "zones18": zones18, "total_sec": 0.0}
    if reason:
        out["reason"] = reason
    return out


def _accumulate_coords(xs: np.ndarray, ys: np.ndarray, dts: np.ndarray) -> dict[str, Any]:
    total = float(np.sum(dts))
    if total <= 0.0 or len(xs) == 0:
        return _empty_zone_block()

    xs = np.clip(xs, 0.0, PITCH_L)
    ys = np.clip(ys, 0.0, PITCH_W)

    # 3 thirds: [0, 35), [35, 70), [70, 105]
    t_idx = np.where(xs < 35.0, 0, np.where(xs < 70.0, 1, 2))
    thirds: dict[str, dict[str, float]] = {}
    for idx, name in enumerate(THIRD_NAMES):
        sec = float(np.sum(dts[t_idx == idx]))
        thirds[name] = {"sec": round(sec, 4), "pct": round((sec / total) * 100.0, 2)}

    # 5 lanes: 0-13.84, 13.84-24.84, 24.84-43.16, 43.16-54.16, 54.16-68
    l_idx = np.where(
        ys < 13.84,
        0,
        np.where(ys < 24.84, 1, np.where(ys < 43.16, 2, np.where(ys < 54.16, 3, 4))),
    )
    lanes: dict[str, dict[str, float]] = {}
    for idx, name in enumerate(LANE_NAMES):
        sec = float(np.sum(dts[l_idx == idx]))
        lanes[name] = {"sec": round(sec, 4), "pct": round((sec / total) * 100.0, 2)}

    # 18 zones: x in 6 bins (17.5m), y in 3 bins (22.6667m); zone_id = col*3 + row + 1
    cols = np.minimum(5, np.floor(xs / (PITCH_L / 6.0)).astype(int))
    rows = np.minimum(2, np.floor(ys / (PITCH_W / 3.0)).astype(int))
    z_ids = cols * 3 + rows + 1
    zones18: dict[str, dict[str, float]] = {}
    for zid in range(1, 19):
        sec = float(np.sum(dts[z_ids == zid]))
        zones18[str(zid)] = {"sec": round(sec, 4), "pct": round((sec / total) * 100.0, 2)}

    return {
        "thirds": thirds,
        "lanes": lanes,
        "zones18": zones18,
        "total_sec": round(total, 4),
    }


def compute_ball_zone_time(
    tracks_df: pd.DataFrame,
    frame_states: pd.DataFrame,
    team: str,
    home_dirs: dict[int, str],
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute in_possession and out_of_possession_opponent_ball zone dwell times in team coordinates."""
    ac = analytics_config(cfg)
    include_airborne = bool(ac["zones"]["include_airborne"])
    min_sample_sec = float(ac["min_sample_sec"])

    if tracks_df.empty or frame_states.empty:
        return {
            "in_possession": _empty_zone_block("No tracking frames"),
            "out_of_possession_opponent_ball": _empty_zone_block("No tracking frames"),
        }

    balls = tracks_df[tracks_df["cls"] == "ball"].copy()
    if not include_airborne and "airborne_suspected" in balls.columns:
        balls = balls[~balls["airborne_suspected"].astype(bool)]

    if balls.empty:
        return {
            "in_possession": _empty_zone_block("No ball detections"),
            "out_of_possession_opponent_ball": _empty_zone_block("No ball detections"),
        }

    # Always express ball in OUR team's normalized coordinates (even when opponent owns ball!)
    balls_team = to_team_coords(balls, team=team, home_dirs=home_dirs)
    merged = balls_team.merge(frame_states[["t", "dt", "state"]], on="t", how="inner")

    opp = "away" if team == "home" else "home"
    in_df = merged[merged["state"] == team]
    out_df = merged[merged["state"] == opp]

    def _build(sub: pd.DataFrame) -> dict[str, Any]:
        tot = float(sub["dt"].sum()) if not sub.empty else 0.0
        if tot < min_sample_sec:
            blk = _accumulate_coords(
                sub["x"].to_numpy(dtype=np.float64),
                sub["y"].to_numpy(dtype=np.float64),
                sub["dt"].to_numpy(dtype=np.float64),
            )
            blk["reason"] = f"Low sample ({tot:.2f}s < {min_sample_sec:.1f}s)"
            return blk
        return _accumulate_coords(
            sub["x"].to_numpy(dtype=np.float64),
            sub["y"].to_numpy(dtype=np.float64),
            sub["dt"].to_numpy(dtype=np.float64),
        )

    return {
        "in_possession": _build(in_df),
        "out_of_possession_opponent_ball": _build(out_df),
    }
