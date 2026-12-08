"""Deterministic synthetic tracking + frame_meta generator for Phase 0 gates (SPEC 9)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd


# Standard 105x68 team-relative coordinates (x: own goal 0 -> opp goal 105, y: left 0 -> right 68)
FORMATIONS: dict[str, list[tuple[str, float, float]]] = {
    "4-4-2": [
        ("GK", 5.0, 34.0),
        ("LB", 24.0, 8.0),
        ("LCB", 22.0, 24.0),
        ("RCB", 22.0, 44.0),
        ("RB", 24.0, 60.0),
        ("LM", 45.0, 9.0),
        ("LCM", 43.0, 26.0),
        ("RCM", 43.0, 42.0),
        ("RM", 45.0, 59.0),
        ("LST", 68.0, 26.0),
        ("RST", 68.0, 42.0),
    ],
    "4-3-3": [
        ("GK", 5.0, 34.0),
        ("LB", 24.0, 8.0),
        ("LCB", 22.0, 24.0),
        ("RCB", 22.0, 44.0),
        ("RB", 24.0, 60.0),
        ("LCM", 44.0, 20.0),
        ("CM", 42.0, 34.0),
        ("RCM", 44.0, 48.0),
        ("LW", 66.0, 10.0),
        ("ST", 70.0, 34.0),
        ("RW", 66.0, 58.0),
    ],
    "4-2-3-1": [
        ("GK", 5.0, 34.0),
        ("LB", 22.0, 8.0),
        ("LCB", 20.0, 24.0),
        ("RCB", 20.0, 44.0),
        ("RB", 22.0, 60.0),
        ("LDM", 37.0, 25.0),
        ("RDM", 37.0, 43.0),
        ("LAM", 55.0, 11.0),
        ("CAM", 55.0, 34.0),
        ("RAM", 55.0, 57.0),
        ("ST", 73.0, 34.0),
    ],
    "3-5-2": [
        ("GK", 5.0, 34.0),
        ("LCB", 22.0, 19.0),
        ("CB", 21.0, 34.0),
        ("RCB", 22.0, 49.0),
        ("LM", 44.0, 7.0),
        ("LCM", 42.0, 22.0),
        ("CM", 41.0, 34.0),
        ("RCM", 42.0, 46.0),
        ("RM", 44.0, 61.0),
        ("LST", 68.0, 26.0),
        ("RST", 68.0, 42.0),
    ],
}


@dataclass
class SyntheticMatch:
    tracks_df: pd.DataFrame
    frames_df: pd.DataFrame
    ground_truth: dict[str, Any]


def _flip_rtl(x: float, y: float) -> tuple[float, float]:
    return 105.0 - x, 68.0 - y


def generate_synthetic_match(
    formation: str = "4-4-2",
    away_formation: str = "4-3-3",
    duration_sec: float = 30.0,
    fps: float = 10.0,
    occlusion_ratio: float = 0.0,
    noise_m: float = 0.0,
    home_direction: str = "ltr",
    two_periods: bool = False,
    seed: int = 42,
) -> SyntheticMatch:
    """Generate deterministic synthetic tracking data with exact ground truth."""
    rng = np.random.default_rng(seed)
    home_tpl = FORMATIONS[formation]
    away_tpl = FORMATIONS[away_formation]

    dt = 1.0 / fps
    n_frames = int(round(duration_sec * fps))
    times = np.arange(n_frames, dtype=np.float64) * dt

    rows: list[dict[str, Any]] = []
    frame_rows: list[dict[str, Any]] = []

    # Possession schedule across time:
    # [0, 12s): home possession (ball near home LCM/ST in middle & attacking thirds)
    # [12, 22s): away possession (ball near away player)
    # [22, 25s): contested (both teams within 2.5m)
    # [25, 28s): loose (ball > 5m away from everyone)
    # [28, 30s): dead (ball missing > 1s)
    # Scales proportionally if duration_sec != 30
    scale = duration_sec / 30.0

    gt_positions: dict[int, str] = {}
    for idx, (pos, _, _) in enumerate(home_tpl):
        gt_positions[100 + idx] = pos
    for idx, (pos, _, _) in enumerate(away_tpl):
        gt_positions[200 + idx] = pos

    for fi, t in enumerate(times):
        period = 2 if (two_periods and t >= duration_sec / 2.0) else 1
        cur_home_dir = home_direction
        if two_periods and period == 2:
            cur_home_dir = "rtl" if home_direction == "ltr" else "ltr"
        cur_away_dir = "rtl" if cur_home_dir == "ltr" else "ltr"

        # Subtle team-wide block oscillation when noise_m == 0 vs realistic motion
        shift_x = 0.0 if noise_m == 0.0 else float(2.0 * np.sin(0.3 * t))
        shift_y = 0.0 if noise_m == 0.0 else float(1.5 * np.cos(0.25 * t))

        # Determine ball location in home-team-relative coordinates first
        ts = t / scale
        ball_present = True
        if ts < 6.0:
            # Home middle third within <=1.5m of midfield anchor in any formation
            _, mx_r, my_r = home_tpl[6]
            bx_h, by_h = mx_r + 1.0, my_r
            ball_owner_idx = 6
        elif ts < 12.0:
            # Home attacking third within <=2.2m of front striker
            st_idx = 10 if formation == "4-2-3-1" else 9
            _, sx_r, sy_r = home_tpl[st_idx]
            bx_h, by_h = max(70.2, sx_r), sy_r
            ball_owner_idx = st_idx
        elif ts < 22.0:
            # Away possession: place ball near away player 5 in home coords
            _, ax_r, ay_r = away_tpl[5]
            bx_h, by_h = 105.0 - ax_r, 68.0 - ay_r
            ball_owner_idx = -1
        elif ts < 25.0:
            # Contested: home ST and away CB both within 1m of ball
            bx_h, by_h = 68.0, 26.0
            ball_owner_idx = -2
        elif ts < 28.0:
            # Loose: ball far from all players
            bx_h, by_h = 52.5, 2.0
            ball_owner_idx = -3
        else:
            ball_present = False
            bx_h, by_h = 52.5, 34.0
            ball_owner_idx = -4

        # Decide which home outfield players are visible this frame
        home_outfield_indices = list(range(1, len(home_tpl)))
        away_outfield_indices = list(range(1, len(away_tpl)))
        if occlusion_ratio > 0.0:
            # Simulate broadcast camera: ~25% wide frames show all 10, remaining frames occlude more heavily
            # so overall missing rate equals occlusion_ratio while 80th percentile reflects full squad K=10.
            wide_prob = 0.25
            if rng.random() < wide_prob:
                keep_h = set(range(len(home_tpl)))
                keep_a = set(range(len(away_tpl)))
            else:
                eff_occ = min(0.65, occlusion_ratio / (1.0 - wide_prob))
                n_keep_h = max(6, int(round(len(home_outfield_indices) * (1.0 - eff_occ))))
                n_keep_a = max(6, int(round(len(away_outfield_indices) * (1.0 - eff_occ))))
                keep_h = set(rng.choice(home_outfield_indices, size=n_keep_h, replace=False).tolist()) | {0}
                keep_a = set(rng.choice(away_outfield_indices, size=n_keep_a, replace=False).tolist()) | {0}
        else:
            keep_h = set(range(len(home_tpl)))
            keep_a = set(range(len(away_tpl)))

        vis_h = 0
        for i, (pos, rx, ry) in enumerate(home_tpl):
            if i not in keep_h:
                continue
            px, py = rx + shift_x, ry + shift_y
            if noise_m > 0.0:
                px += float(rng.uniform(-noise_m, noise_m))
                py += float(rng.uniform(-noise_m, noise_m))
            px = float(np.clip(px, 0.5, 104.5))
            py = float(np.clip(py, 0.5, 67.5))
            raw_x, raw_y = _flip_rtl(px, py) if cur_home_dir == "rtl" else (px, py)
            cls = "goalkeeper" if pos == "GK" else "player"
            if cls == "player":
                vis_h += 1
            rows.append(
                {
                    "t": float(t),
                    "period": period,
                    "track_id": 100 + i,
                    "role_slot": -1,
                    "jersey_num": i + 1,
                    "cls": cls,
                    "team": "home",
                    "x": float(raw_x),
                    "y": float(raw_y),
                    "px_x": float(raw_x * 10.0),
                    "px_y": float(raw_y * 10.0),
                    "conf": 0.95,
                    "interpolated": False,
                    "airborne_suspected": False,
                }
            )

        vis_a = 0
        for i, (pos, rx, ry) in enumerate(away_tpl):
            if i not in keep_a:
                continue
            px, py = rx - shift_x, ry - shift_y
            if ball_owner_idx == -2 and i == 2:
                # Place away defender right at contested ball (in away coords)
                px, py = _flip_rtl(bx_h, by_h)
            if noise_m > 0.0:
                px += float(rng.uniform(-noise_m, noise_m))
                py += float(rng.uniform(-noise_m, noise_m))
            px = float(np.clip(px, 0.5, 104.5))
            py = float(np.clip(py, 0.5, 67.5))
            raw_x, raw_y = _flip_rtl(px, py) if cur_away_dir == "rtl" else (px, py)
            cls = "goalkeeper" if pos == "GK" else "player"
            if cls == "player":
                vis_a += 1
            rows.append(
                {
                    "t": float(t),
                    "period": period,
                    "track_id": 200 + i,
                    "role_slot": -1,
                    "jersey_num": i + 1,
                    "cls": cls,
                    "team": "away",
                    "x": float(raw_x),
                    "y": float(raw_y),
                    "px_x": float(raw_x * 10.0),
                    "px_y": float(raw_y * 10.0),
                    "conf": 0.95,
                    "interpolated": False,
                    "airborne_suspected": False,
                }
            )

        if ball_present:
            raw_bx, raw_by = _flip_rtl(bx_h, by_h) if cur_home_dir == "rtl" else (bx_h, by_h)
            rows.append(
                {
                    "t": float(t),
                    "period": period,
                    "track_id": -1,
                    "role_slot": -1,
                    "jersey_num": -1,
                    "cls": "ball",
                    "team": "none",
                    "x": float(raw_bx),
                    "y": float(raw_by),
                    "px_x": float(raw_bx * 10.0),
                    "px_y": float(raw_by * 10.0),
                    "conf": 0.9,
                    "interpolated": False,
                    "airborne_suspected": False,
                }
            )

        frame_rows.append(
            {
                "t": float(t),
                "scene_cut": False,
                "homography_quality": 0.95,
                "H": [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0],
                "visible_home": vis_h,
                "visible_away": vis_a,
            }
        )

    # Exact analytical ground truth for noise_m == 0 and occlusion_ratio == 0
    outfield = home_tpl[1:]
    xs = [p[1] for p in outfield]
    ys = [p[2] for p in outfield]
    gt = {
        "formation": formation,
        "home_positions": gt_positions,
        "team_width_m": float(max(ys) - min(ys)),
        "team_length_m": float(max(xs) - min(xs)),
        "defensive_line_height_m": float(np.mean([p[1] for p in outfield[:4]])) if formation != "3-5-2" else float(np.mean([p[1] for p in outfield[:3]])),
        "periods": (
            [
                {"period": 1, "start_sec": 0.0, "end_sec": duration_sec / 2.0, "home_attack_direction": home_direction},
                {
                    "period": 2,
                    "start_sec": duration_sec / 2.0,
                    "end_sec": duration_sec,
                    "home_attack_direction": "rtl" if home_direction == "ltr" else "ltr",
                },
            ]
            if two_periods
            else [{"period": 1, "start_sec": 0.0, "end_sec": duration_sec, "home_attack_direction": home_direction}]
        ),
    }

    return SyntheticMatch(
        tracks_df=pd.DataFrame(rows),
        frames_df=pd.DataFrame(frame_rows),
        ground_truth=gt,
    )
