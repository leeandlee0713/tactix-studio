"""Team spacing & compactness metrics (SPEC 8.2.3)."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from app.config import analytics_config


def _empty_spacing(reason: str) -> dict[str, Any]:
    return {
        "team_width_m": None,
        "team_length_m": None,
        "horizontal_spacing_m": None,
        "vertical_spacing_m": None,
        "line_1_to_2_gap_m": None,
        "line_2_to_3_gap_m": None,
        "defensive_line_height_m": None,
        "frames_used": 0,
        "reason": reason,
    }


def compute_spacing_for_phase(
    outfield_df: pd.DataFrame,
    frame_states: pd.DataFrame,
    valid_timestamps: set[float],
    target_state: str,
    slot_groups_b2f: list[list[int]],
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Compute time-averaged team spacing in team-relative coordinates for `target_state`.
    SPEC 8.2.3:
    - team_width_m = max(y) - min(y)
    - team_length_m = max(x) - min(x)
    - horizontal_spacing_m = mean |dy| between adjacent players sorted by y within each line
    - vertical_spacing_m = mean |dx| to closest-y player in immediate back line
    - line_1_to_2_gap_m = mean(x, line 1 [front]) - mean(x, line 2 [mid])
    - line_2_to_3_gap_m = mean(x, line 2) - mean(x, line 3)
    - defensive_line_height_m = mean(x, defensive line)
    """
    ac = analytics_config(cfg)
    min_vis = int(ac["valid_frame"]["min_visible_players"])
    min_sample_sec = float(ac["min_sample_sec"])

    if outfield_df.empty or frame_states.empty:
        return _empty_spacing("No frames available")

    phase_frames = frame_states[
        (frame_states["state"] == target_state) & (frame_states["t"].isin(valid_timestamps))
    ]
    tot_sec = float(phase_frames["dt"].sum()) if not phase_frames.empty else 0.0
    if tot_sec < min_sample_sec:
        return _empty_spacing(f"Insufficient sample ({tot_sec:.2f}s < {min_sample_sec:.1f}s)")

    sub = outfield_df[outfield_df["t"].isin(set(phase_frames["t"].astype(float)))].copy()
    if sub.empty:
        return _empty_spacing("No outfield detections in phase")

    # Vectorized team width & length per frame via groupby
    grp_stats = sub.groupby("t").agg(
        cnt=("x", "count"),
        min_x=("x", "min"),
        max_x=("x", "max"),
        min_y=("y", "min"),
        max_y=("y", "max"),
    )
    grp_stats = grp_stats[grp_stats["cnt"] >= min_vis]
    if grp_stats.empty:
        return _empty_spacing(f"Fewer than {min_vis} visible players per frame")

    widths = grp_stats["max_y"] - grp_stats["min_y"]
    lengths = grp_stats["max_x"] - grp_stats["min_x"]

    # Map role_slot -> line index (0 = frontmost line_1, 1 = line_2, 2 = line_3, ...)
    # slot_groups_b2f is ordered back -> front; reverse it for front -> back (1선, 2선, 3선...)
    groups_f2b = list(reversed(slot_groups_b2f))
    slot_to_line: dict[int, int] = {}
    for l_idx, grp in enumerate(groups_f2b):
        for s in grp:
            slot_to_line[int(s)] = l_idx
    n_lines = len(groups_f2b)
    def_line_idx = n_lines - 1 if n_lines >= 1 else 0

    valid_t_set = set(grp_stats.index.astype(float))
    sub = sub[sub["t"].isin(valid_t_set)]

    h_spacings: list[float] = []
    v_spacings: list[float] = []
    gap_12: list[float] = []
    gap_23: list[float] = []
    def_heights: list[float] = []

    for _, fgrp in sub.groupby("t"):
        xs = fgrp["x"].to_numpy(dtype=np.float64)
        ys = fgrp["y"].to_numpy(dtype=np.float64)
        slots = fgrp["role_slot"].to_numpy(dtype=np.int32)

        by_line: dict[int, list[tuple[float, float]]] = {}
        for x, y, s in zip(xs, ys, slots):
            li = slot_to_line.get(int(s), -1)
            if li >= 0:
                by_line.setdefault(li, []).append((float(x), float(y)))

        # Horizontal spacing within each line
        for li, pts in by_line.items():
            if len(pts) >= 2:
                ys_line = sorted(p[1] for p in pts)
                h_spacings.extend(abs(ys_line[i + 1] - ys_line[i]) for i in range(len(ys_line) - 1))

        # Vertical spacing to immediate back line (li -> li + 1)
        for li in range(n_lines - 1):
            front_pts = by_line.get(li)
            back_pts = by_line.get(li + 1)
            if front_pts and back_pts:
                bx = np.array([p[0] for p in back_pts])
                by = np.array([p[1] for p in back_pts])
                for fx, fy in front_pts:
                    nearest = int(np.argmin(np.abs(by - fy)))
                    v_spacings.append(abs(fx - float(bx[nearest])))

        # Line gaps (require both lines present with >= 1 visible player per SPEC 8.2.3)
        if 0 in by_line and 1 in by_line:
            m1 = float(np.mean([p[0] for p in by_line[0]]))
            m2 = float(np.mean([p[0] for p in by_line[1]]))
            gap_12.append(m1 - m2)
        if 1 in by_line and 2 in by_line:
            m2 = float(np.mean([p[0] for p in by_line[1]]))
            m3 = float(np.mean([p[0] for p in by_line[2]]))
            gap_23.append(m2 - m3)
        if def_line_idx in by_line:
            def_heights.append(float(np.mean([p[0] for p in by_line[def_line_idx]])))

    return {
        "team_width_m": round(float(widths.mean()), 4),
        "team_length_m": round(float(lengths.mean()), 4),
        "horizontal_spacing_m": round(float(np.mean(h_spacings)), 4) if h_spacings else None,
        "vertical_spacing_m": round(float(np.mean(v_spacings)), 4) if v_spacings else None,
        "line_1_to_2_gap_m": round(float(np.mean(gap_12)), 4) if gap_12 else None,
        "line_2_to_3_gap_m": round(float(np.mean(gap_23)), 4) if gap_23 else None,
        "defensive_line_height_m": round(float(np.mean(def_heights)), 4) if def_heights else None,
        "frames_used": int(len(grp_stats)),
    }
