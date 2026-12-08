"""Tests for kloppy public dataset converter (Metrica / SkillCorner partial visibility)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from types import SimpleNamespace

from app.analytics.engine import compute_tactical_metrics
from app.ingest.kloppy_converter import kloppy_dataset_to_dataframes


@dataclass(eq=False)
class _MockPlayer:
    player_id: str
    team: object
    jersey_no: int
    starting_position: object
    position: object = None


def _make_mock_kloppy_dataset(partial_visibility: bool = True):
    home_team = SimpleNamespace(name="Home")
    away_team = SimpleNamespace(name="Away")

    def make_player(pid: str, team, num: int, is_gk: bool = False):
        return _MockPlayer(
            player_id=pid,
            team=team,
            jersey_no=num,
            starting_position=SimpleNamespace(name="GK" if is_gk else "MF"),
        )

    h_players = [make_player(f"h{i}", home_team, i + 1, is_gk=(i == 0)) for i in range(11)]
    a_players = [make_player(f"a{i}", away_team, i + 1, is_gk=(i == 0)) for i in range(11)]

    # Normalized [0..1] coords like Metrica
    h_coords = [
        (0.05, 0.5),
        (0.22, 0.12), (0.20, 0.35), (0.20, 0.65), (0.22, 0.88),
        (0.45, 0.15), (0.43, 0.38), (0.43, 0.62), (0.45, 0.85),
        (0.68, 0.38), (0.68, 0.62),
    ]
    a_coords = [(1.0 - x, 1.0 - y) for (x, y) in h_coords]

    frames = []
    for k in range(120):
        t = timedelta(seconds=k * 0.1)
        pdata = {}
        # When partial_visibility=True, keep only 4 outfield players on home team
        limit_h = 5 if partial_visibility else 11
        for i, p in enumerate(h_players[:limit_h]):
            x, y = h_coords[i]
            pdata[p] = SimpleNamespace(coordinates=SimpleNamespace(x=x, y=y))
        for i, p in enumerate(a_players):
            x, y = a_coords[i]
            pdata[p] = SimpleNamespace(coordinates=SimpleNamespace(x=x, y=y))
        frames.append(
            SimpleNamespace(
                timestamp=t,
                period=SimpleNamespace(id=1),
                players_data=pdata,
                ball_coordinates=SimpleNamespace(x=0.45, y=0.40),
            )
        )

    metadata = SimpleNamespace(
        teams=[home_team, away_team],
        pitch_dimensions=SimpleNamespace(
            pitch_length=105.0,
            pitch_width=68.0,
            x_dim=SimpleNamespace(min=0.0, max=1.0),
            y_dim=SimpleNamespace(min=0.0, max=1.0),
        ),
    )
    return SimpleNamespace(metadata=metadata, frames=frames)


def test_kloppy_converter_full_and_partial_visibility() -> None:
    ds_full = _make_mock_kloppy_dataset(partial_visibility=False)
    t_df, f_df = kloppy_dataset_to_dataframes(ds_full)
    metrics = compute_tactical_metrics(t_df, f_df)
    assert metrics["teams"]["home"]["formation"]["overall"]["string"] == "4-4-2"

    # SkillCorner-style partial visibility (< 6 outfield players) -> spacing null + coverage reported
    ds_part = _make_mock_kloppy_dataset(partial_visibility=True)
    t_part, f_part = kloppy_dataset_to_dataframes(ds_part)
    m_part = compute_tactical_metrics(t_part, f_part)
    assert m_part["teams"]["home"]["coverage"]["mean_visible_field_players"] < 6
    assert m_part["teams"]["home"]["spacing"]["in_possession"]["team_width_m"] is None
    assert "reason" in m_part["teams"]["home"]["spacing"]["in_possession"]
