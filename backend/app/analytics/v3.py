"""TactiX v3 additions to tactical_metrics (schema 2.1.0): phases, turnovers, sequences, settled
formations, possession timeline and shot quality. Referees and anyone without a team are excluded
because only rows with team home/away are read.
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from app.analytics.frames import to_team_coords
from app.analytics.phases import TacticalPhaseAnalyzer, compress_runs
from app.analytics.settled import settled_formation

# per-frame arrays above this many frames are stored as [t_start, t_end, value] runs
MAX_FRAME_ARRAY = 20000


def compute_v3_blocks(
    df: pd.DataFrame,
    fm: pd.DataFrame,
    home_dirs: dict[int, str],
    project_state: dict[str, Any] | None = None,
    cfg: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Returns (top-level fields, per-team fields)."""
    if df.empty or fm.empty:
        return {}, {"home": {}, "away": {}}
    res = TacticalPhaseAnalyzer(cfg).analyze(df, fm, home_dirs)
    n = len(res.t)
    compressed = n > MAX_FRAME_ARRAY

    def series(vals: list[Any]) -> list[Any]:
        return compress_runs(res.t, vals) if compressed else list(vals)

    top: dict[str, Any] = {
        "possession_timeline": {
            "compressed": compressed,
            "t": [] if compressed else [round(float(x), 2) for x in res.t],
            "raw_state": series(res.raw_state),
            "confirmed_owner": series(res.confirmed_owner),
            "ball_carrier_id": series(res.ball_carrier_id),
        }
    }
    tactical = fm["is_tactical_shot"].fillna(True).astype(bool) if "is_tactical_shot" in fm.columns else pd.Series(True, index=fm.index)
    ball_ts = set(df[df["cls"] == "ball"]["t"].round(4))
    top["shot_quality"] = {
        "tactical_shot_ratio_pct": round(100.0 * float(tactical.mean()), 1),
        "homography_confidence": round(float(fm.loc[tactical, "homography_quality"].astype(float).mean()) if tactical.any() else 0.0, 3),
        "ball_detection_rate_pct": round(100.0 * sum(1 for t in fm.loc[tactical, "t"].round(4) if t in ball_ts) / max(1, int(tactical.sum())), 1),
    }
    ts = (project_state or {}).get("team_setup") or {}
    if ts.get("colors"):
        top["detected_team_colors"] = ts["colors"]

    ball_speed_by_t = {round(float(tt), 4): float(s) for tt, s in zip(res.t, res.ball_speed)}
    teams: dict[str, dict[str, Any]] = {}
    for team in ("home", "away"):
        ph = res.phases[team]
        phase_by_t = {round(float(tt), 4): p for tt, p in zip(res.t, ph)}
        raw = df[(df["team"] == team) & df["cls"].isin(["player", "goalkeeper"])]
        rel = to_team_coords(raw, team=team, home_dirs=home_dirs) if not raw.empty else raw
        if not rel.empty:
            rel = rel.assign(key=rel["team"] + "#" + rel["track_id"].astype(int).astype(str))
        teams[team] = {
            "phases_per_frame": series(ph),
            "turnovers": res.turnovers[team],
            "sequences": res.sequences[team],
            "settled_formations": {
                "attack": settled_formation(rel, phase_by_t, "in_possession", ball_speed_by_t, cfg),
                "defense": settled_formation(rel, phase_by_t, "out_of_possession", ball_speed_by_t, cfg),
            },
            "phase_summary": res.summary[team],
        }
    return top, teams
