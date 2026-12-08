"""Frame validation, pitch normalization, and team-relative coordinate transforms (SPEC 5)."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from app.config import PITCH_L, PITCH_W, analytics_config


def normalize_pitch_coords(
    df: pd.DataFrame,
    length_m: float = PITCH_L,
    width_m: float = PITCH_W,
) -> pd.DataFrame:
    """Linearly normalize raw coordinates into standard 105x68m pitch."""
    out = df.copy()
    if abs(length_m - PITCH_L) > 1e-6:
        out["x"] = out["x"] * (PITCH_L / float(length_m))
    if abs(width_m - PITCH_W) > 1e-6:
        out["y"] = out["y"] * (PITCH_W / float(width_m))
    return out


def infer_attack_directions(
    tracks_df: pd.DataFrame,
    periods: list[dict[str, Any]] | None = None,
) -> dict[int, str]:
    """Return {period: 'ltr'|'rtl'} for home team attack direction."""
    dirs: dict[int, str] = {}
    if periods:
        for p in periods:
            per = int(p["period"])
            d = p.get("home_attack_direction")
            if d in ("ltr", "rtl"):
                dirs[per] = d

    if tracks_df.empty:
        return dirs or {1: "ltr"}

    all_periods = sorted(int(p) for p in tracks_df["period"].dropna().unique())
    for per in all_periods:
        if per in dirs:
            continue
        sub = tracks_df[tracks_df["period"] == per]
        home_gk = sub[(sub["team"] == "home") & (sub["cls"] == "goalkeeper")]
        if not home_gk.empty:
            dirs[per] = "ltr" if float(home_gk["x"].mean()) < (PITCH_L / 2.0) else "rtl"
            continue
        away_gk = sub[(sub["team"] == "away") & (sub["cls"] == "goalkeeper")]
        if not away_gk.empty:
            dirs[per] = "ltr" if float(away_gk["x"].mean()) > (PITCH_L / 2.0) else "rtl"
            continue
        home_p = sub[sub["team"] == "home"]
        if not home_p.empty:
            dirs[per] = "ltr" if float(home_p["x"].mean()) < (PITCH_L / 2.0) else "rtl"
        else:
            dirs[per] = "ltr"
    return dirs


def to_team_coords(
    df: pd.DataFrame,
    team: str,
    home_dirs: dict[int, str],
) -> pd.DataFrame:
    """Transform coordinates so `team` always attacks +x (0 -> 105)."""
    out = df.copy()
    if out.empty:
        return out
    is_home = team == "home"
    flip_periods = {
        per
        for per, d in home_dirs.items()
        if (is_home and d == "rtl") or (not is_home and d == "ltr")
    }
    if not flip_periods:
        return out
    mask = out["period"].isin(flip_periods)
    out.loc[mask, "x"] = PITCH_L - out.loc[mask, "x"]
    out.loc[mask, "y"] = PITCH_W - out.loc[mask, "y"]
    return out


def compute_frame_validity(
    frames_df: pd.DataFrame,
    tracks_df: pd.DataFrame,
    cfg: dict[str, Any] | None = None,
) -> pd.DataFrame:
    """Attach `dt`, `valid_home`, `valid_away`, and per-frame counts to frame metadata."""
    c = analytics_config(cfg)["valid_frame"]
    min_hq = float(c["min_homography_quality"])
    min_vis = int(c["min_visible_players"])

    if frames_df.empty:
        # Build frame_meta from tracks timestamps if not supplied
        ts = np.sort(tracks_df["t"].unique()) if not tracks_df.empty else np.array([], dtype=np.float64)
        fm = pd.DataFrame(
            {
                "t": ts,
                "scene_cut": False,
                "homography_quality": 1.0,
                "visible_home": 0,
                "visible_away": 0,
            }
        )
    else:
        fm = frames_df.sort_values("t").reset_index(drop=True).copy()

    if fm.empty:
        fm["dt"] = pd.Series(dtype=np.float64)
        fm["valid_home"] = pd.Series(dtype=bool)
        fm["valid_away"] = pd.Series(dtype=bool)
        return fm

    # Recompute visible field player counts if zeroed/missing
    if not tracks_df.empty:
        field_players = tracks_df[tracks_df["cls"] == "player"]
        counts = (
            field_players.groupby(["t", "team"], observed=True)
            .size()
            .unstack(fill_value=0)
        )
        if "home" in counts.columns:
            fm["visible_home"] = fm["t"].map(counts["home"]).fillna(0).astype(int)
        else:
            fm["visible_home"] = 0
        if "away" in counts.columns:
            fm["visible_away"] = fm["t"].map(counts["away"]).fillna(0).astype(int)
        else:
            fm["visible_away"] = 0

    t_vals = fm["t"].to_numpy(dtype=np.float64)
    if len(t_vals) >= 2:
        diffs = np.diff(t_vals)
        pos_diffs = diffs[diffs > 0]
        med_dt = float(np.median(pos_diffs)) if len(pos_diffs) else 0.1
        dt_arr = np.empty_like(t_vals)
        dt_arr[:-1] = np.where(diffs > 0, diffs, med_dt)
        dt_arr[-1] = med_dt
    else:
        dt_arr = np.array([0.1], dtype=np.float64)

    fm["dt"] = dt_arr
    base_ok = (~fm["scene_cut"].astype(bool)) & (fm["homography_quality"].astype(float) >= min_hq)
    fm["valid_home"] = base_ok & (fm["visible_home"].astype(int) >= min_vis)
    fm["valid_away"] = base_ok & (fm["visible_away"].astype(int) >= min_vis)
    return fm
