"""Convert kloppy Metrica/SkillCorner datasets to TactiX tracking_frame + frame_meta (SPEC 4 & 9)."""
from __future__ import annotations

from typing import Any

import pandas as pd

from app.config import PITCH_L, PITCH_W


def kloppy_dataset_to_dataframes(
    dataset: Any,
    max_frames: int | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Convert any kloppy TrackingDataset (Metrica, SkillCorner, etc.)
    into (tracks_df, frames_df) conforming to SPEC 6.1.
    """
    home_team, away_team = dataset.metadata.teams[0], dataset.metadata.teams[1]
    pitch_dims = getattr(dataset.metadata, "pitch_dimensions", None)
    x_len = float(getattr(pitch_dims, "pitch_length", PITCH_L) or PITCH_L)
    y_wid = float(getattr(pitch_dims, "pitch_width", PITCH_W) or PITCH_W)

    # kloppy coordinate system may be [0..1] or centered [-L/2..L/2] or metric [0..L]
    x_dim = getattr(pitch_dims, "x_dim", None)
    y_dim = getattr(pitch_dims, "y_dim", None)
    x_min = float(getattr(x_dim, "min", 0.0) if x_dim is not None else 0.0)
    x_max = float(getattr(x_dim, "max", 1.0) if x_dim is not None else 1.0)
    y_min = float(getattr(y_dim, "min", 0.0) if y_dim is not None else 0.0)
    y_max = float(getattr(y_dim, "max", 1.0) if y_dim is not None else 1.0)

    def map_xy(raw_x: float, raw_y: float) -> tuple[float, float]:
        nx = (float(raw_x) - x_min) / max(1e-6, (x_max - x_min))
        ny = (float(raw_y) - y_min) / max(1e-6, (y_max - y_min))
        return float(nx * PITCH_L), float(ny * PITCH_W)

    player_id_map: dict[str, int] = {}
    next_tid = 1

    def get_tid(player_obj: Any) -> int:
        nonlocal next_tid
        key = str(getattr(player_obj, "player_id", id(player_obj)))
        if key not in player_id_map:
            player_id_map[key] = next_tid
            next_tid += 1
        return player_id_map[key]

    track_rows: list[dict[str, Any]] = []
    frame_rows: list[dict[str, Any]] = []

    frames_iter = dataset.frames[:max_frames] if max_frames else dataset.frames
    for frame in frames_iter:
        t_val = float(frame.timestamp.total_seconds() if hasattr(frame.timestamp, "total_seconds") else frame.timestamp)
        per_id = int(getattr(frame.period, "id", 1) or 1)
        if per_id > 2:
            per_id = 2

        vis_h = 0
        vis_a = 0

        for player, pdata in frame.players_data.items():
            coords = getattr(pdata, "coordinates", None)
            if coords is None:
                continue
            px, py = map_xy(coords.x, coords.y)
            team_str = "home" if player.team == home_team else ("away" if player.team == away_team else "none")
            pos_obj = getattr(player, "starting_position", None) or getattr(player, "position", None)
            pos_name = str(getattr(pos_obj, "name", "") or "").upper()
            is_gk = "GK" in pos_name or "GOALKEEPER" in pos_name
            cls_str = "goalkeeper" if is_gk else "player"
            if cls_str == "player":
                if team_str == "home":
                    vis_h += 1
                elif team_str == "away":
                    vis_a += 1

            j_raw = getattr(player, "jersey_no", None)
            try:
                j_num = int(j_raw) if j_raw is not None else -1
            except (TypeError, ValueError):
                j_num = -1

            track_rows.append(
                {
                    "t": t_val,
                    "period": per_id,
                    "track_id": get_tid(player),
                    "role_slot": -1,
                    "jersey_num": j_num,
                    "cls": cls_str,
                    "team": team_str,
                    "x": px,
                    "y": py,
                    "px_x": px * 10.0,
                    "px_y": py * 10.0,
                    "conf": 1.0,
                    "interpolated": False,
                    "airborne_suspected": False,
                }
            )

        if frame.ball_coordinates is not None:
            bx, by = map_xy(frame.ball_coordinates.x, frame.ball_coordinates.y)
            track_rows.append(
                {
                    "t": t_val,
                    "period": per_id,
                    "track_id": -1,
                    "role_slot": -1,
                    "jersey_num": -1,
                    "cls": "ball",
                    "team": "none",
                    "x": bx,
                    "y": by,
                    "px_x": bx * 10.0,
                    "px_y": by * 10.0,
                    "conf": 1.0,
                    "interpolated": False,
                    "airborne_suspected": False,
                }
            )

        frame_rows.append(
            {
                "t": t_val,
                "scene_cut": False,
                "homography_quality": 1.0,
                "H": [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0],
                "visible_home": vis_h,
                "visible_away": vis_a,
            }
        )

    return pd.DataFrame(track_rows), pd.DataFrame(frame_rows)


def load_kloppy_open_data(
    provider: str = "metrica",
    match_id: str | int | None = None,
    limit: int = 1500,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load public Metrica or SkillCorner tracking sample via kloppy."""
    if provider == "skillcorner":
        from kloppy import skillcorner

        ds = skillcorner.load_open_data(match_id=match_id or "4039", limit=limit)
    else:
        from kloppy import metrica

        ds = metrica.load_open_data(match_id=match_id or "1", limit=limit)
    return kloppy_dataset_to_dataframes(ds, max_frames=limit)
