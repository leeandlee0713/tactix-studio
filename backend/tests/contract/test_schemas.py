"""Contract tests: validate sample payloads against JSON Schema 2020-12 and generated Pydantic models."""
from __future__ import annotations

import json
from pathlib import Path

import jsonschema

from app.models.project_state import ProjectState
from app.models.tactical_metrics import TacticalMetrics
from app.models.tracking_frame import FrameMeta, TrackingRow

SCHEMA_DIR = Path(__file__).resolve().parents[3] / "shared" / "schemas"


def _load_schema(name: str) -> dict:
    with open(SCHEMA_DIR / name, encoding="utf-8") as f:
        return json.load(f)


def test_tracking_frame_contract() -> None:
    schema = _load_schema("tracking_frame.schema.json")
    row = {
        "t": 12.4,
        "period": 1,
        "track_id": 7,
        "role_slot": 2,
        "jersey_num": 2,
        "cls": "player",
        "team": "home",
        "x": 48.2,
        "y": 58.1,
        "px_x": 960.0,
        "px_y": 540.0,
        "conf": 0.94,
        "interpolated": False,
        "airborne_suspected": False,
    }
    jsonschema.validate(instance=row, schema=schema)
    model = TrackingRow.model_validate(row)
    assert model.track_id == 7
    assert model.cls.value == "player"

    frame_meta = {
        "t": 12.4,
        "scene_cut": False,
        "homography_quality": 0.91,
        "H": [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0],
        "visible_home": 10,
        "visible_away": 10,
    }
    frame_schema = {
        "$schema": schema["$schema"],
        **schema["$defs"]["FrameMeta"],
    }
    jsonschema.validate(instance=frame_meta, schema=frame_schema)
    fm = FrameMeta.model_validate(frame_meta)
    assert len(fm.H) == 9


def test_tactical_metrics_contract() -> None:
    schema = _load_schema("tactical_metrics.schema.json")
    zones18 = {str(i): {"sec": 1.0 if i == 1 else 0.0, "pct": 100.0 if i == 1 else 0.0} for i in range(1, 19)}
    thirds = {
        "defensive": {"sec": 10.0, "pct": 20.0},
        "middle": {"sec": 25.0, "pct": 50.0},
        "attacking": {"sec": 15.0, "pct": 30.0},
    }
    lanes = {
        "left": {"sec": 10.0, "pct": 20.0},
        "half_left": {"sec": 10.0, "pct": 20.0},
        "center": {"sec": 10.0, "pct": 20.0},
        "half_right": {"sec": 10.0, "pct": 20.0},
        "right": {"sec": 10.0, "pct": 20.0},
    }
    team_block = {
        "coverage": {"mean_visible_field_players": 8.4, "frames_used": 250},
        "formation": {
            "in_possession": {"string": "4-3-3", "lines": 3, "confidence": 0.85},
            "out_of_possession": {"string": "4-4-2", "lines": 3, "confidence": 0.88},
        },
        "roles": [
            {
                "slot": 2,
                "position": "RB",
                "position_ko": "오른쪽 풀백",
                "line_group": 3,
                "avg_x": 38.1,
                "avg_y": 58.2,
                "in_poss": {"x": 52.4, "y": 61.0},
                "out_poss": {"x": 30.2, "y": 55.1},
                "occupants": [{"player_key": "home#2", "time_share": 0.92}],
                "confidence": 0.86,
            }
        ],
        "player_avg_positions": [
            {
                "player_key": "home#2",
                "track_ids": [7, 31],
                "jersey_num": 2,
                "jersey_conf": 0.93,
                "label": "#2 홍길동",
                "primary_position": "RB",
                "position_shares": {"RB": 0.78, "RM": 0.15, "RCB": 0.07},
                "line_group": 3,
                "avg_x": 48.2,
                "avg_y": 21.5,
                "in_poss_x": 54.1,
                "in_poss_y": 19.8,
                "out_poss_x": 42.8,
                "out_poss_y": 23.0,
                "visible_ratio": 0.66,
            }
        ],
        "spacing": {
            "in_possession": {
                "team_width_m": 44.1,
                "team_length_m": 38.0,
                "horizontal_spacing_m": 12.4,
                "vertical_spacing_m": 11.9,
                "line_1_to_2_gap_m": 16.2,
                "line_2_to_3_gap_m": 17.0,
                "defensive_line_height_m": 41.3,
            },
            "out_of_possession": {
                "team_width_m": 33.0,
                "team_length_m": 30.5,
                "horizontal_spacing_m": 9.8,
                "vertical_spacing_m": 9.4,
                "line_1_to_2_gap_m": 12.9,
                "line_2_to_3_gap_m": 13.3,
                "defensive_line_height_m": 32.0,
            },
        },
        "ball_zone_time": {
            "in_possession": {"thirds": thirds, "lanes": lanes, "zones18": zones18},
            "out_of_possession_opponent_ball": {"thirds": thirds, "lanes": lanes, "zones18": zones18},
        },
    }
    payload = {
        "schema_version": "2.0.0",
        "segment": {"label": "Sequence 00:00-05:00", "start_sec": 0.0, "end_sec": 300.0, "periods": [1]},
        "quality": {"valid_frame_ratio": 0.82, "mean_homography_quality": 0.91, "ball_detected_ratio": 0.74},
        "possession": {"home_sec": 134.8, "away_sec": 108.7, "contested_sec": 12.3, "loose_sec": 20.1, "dead_sec": 24.1},
        "teams": {"home": team_block, "away": team_block},
    }
    jsonschema.validate(instance=payload, schema=schema)
    model = TacticalMetrics.model_validate(payload)
    assert model.teams.home.roles[0].position == "RB"


def test_project_state_contract() -> None:
    schema = _load_schema("project_state.schema.json")
    payload = {
        "schema_version": "2.0.0",
        "project_id": "proj-123",
        "source": {
            "type": "youtube",
            "youtube": {"video_id": "71AaxvfittY", "start_sec": 0.0, "end_sec": 300.0, "format_id": "137"},
            "local": None,
            "fingerprint": {"duration_sec": 300.04, "fps": 25.0, "width": 1920, "height": 1080, "sha256": None},
        },
        "pitch": {"length_m": 105.0, "width_m": 68.0},
        "periods": [{"period": 1, "start_sec": 0.0, "end_sec": 300.0, "home_attack_direction": "ltr"}],
        "calibration": {
            "keyframes": [
                {
                    "t": 12.4,
                    "image_pts": [[0, 0], [100, 0], [100, 100], [0, 100]],
                    "pitch_pts": [[0, 0], [105, 0], [105, 68], [0, 68]],
                }
            ]
        },
        "teams": {"home": {"name": "Home", "color": "#22e1ff"}, "away": {"name": "Away", "color": "#ff5d8f"}},
        "roster": [
            {
                "player_key": "home#2",
                "track_ids": [7, 31],
                "team": "home",
                "number": 2,
                "number_source": "ocr",
                "name": "",
                "position_override": None,
            }
        ],
        "id_merges": [{"into": 7, "from": [31], "t": 88.2}],
        "telestration_layers": [
            {"id": "l1", "type": "ring", "t_start": 40.0, "t_end": 46.0, "target": {"track_id": 7}, "style": {}},
            {
                "id": "l2",
                "type": "pitch_text",
                "t_start": 50.0,
                "t_end": 55.0,
                "anchor": {"x": 70.0, "y": 34.0},
                "text": "하프스페이스 침투",
                "style": {},
            },
        ],
        "ui": {"board_overlays": ["avg_formation", "line_gaps"], "playback_rate": 1.0},
        "artifacts": {"tracks_dir": "tracks/", "metrics": "tactical_metrics.json"},
    }
    jsonschema.validate(instance=payload, schema=schema)
    model = ProjectState.model_validate(payload)
    assert model.teams.home.color == "#22e1ff"
