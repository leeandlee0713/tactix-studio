"""Phase 0 analytics gate tests (SPEC 9)."""
from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import numpy as np
import pandas as pd

from app.analytics.engine import (
    compute_metrics_from_chunks,
    compute_tactical_metrics,
    detect_window_role_shifts,
)
from tests.fixtures.synthetic.generator import FORMATIONS, generate_synthetic_match

SCHEMA_DIR = Path(__file__).resolve().parents[3] / "shared" / "schemas"


def test_synthetic_spacing_and_zones_accuracy() -> None:
    match = generate_synthetic_match(
        formation="4-4-2",
        away_formation="4-3-3",
        duration_sec=30.0,
        fps=10.0,
        occlusion_ratio=0.0,
        noise_m=0.0,
    )
    metrics = compute_tactical_metrics(match.tracks_df, match.frames_df)

    # Validate against JSON schema
    with open(SCHEMA_DIR / "tactical_metrics.schema.json", encoding="utf-8") as f:
        schema = json.load(f)
    jsonschema.validate(instance=metrics, schema=schema)

    home = metrics["teams"]["home"]
    sp_in = home["spacing"]["in_possession"]
    assert sp_in["team_width_m"] is not None
    assert abs(sp_in["team_width_m"] - match.ground_truth["team_width_m"]) <= 0.1
    assert abs(sp_in["team_length_m"] - match.ground_truth["team_length_m"]) <= 0.1
    assert abs(sp_in["defensive_line_height_m"] - match.ground_truth["defensive_line_height_m"]) <= 0.1

    # Possession state transition accuracy:
    # [0, 12): home (~12s with 0.5s confirm -> ~11.6s, first 0.4s loose),
    # [12, 22): away (~9.6s-10s), [22, 25): contested (3.0s),
    # [25, 28): loose (~3.0s), [28, 30): dead (2.0s; first 1.0s loose then dead)
    poss = metrics["possession"]
    assert poss["home_sec"] >= 11.0
    assert poss["away_sec"] >= 9.0
    assert abs(poss["contested_sec"] - 3.0) <= 0.2
    assert poss["loose_sec"] >= 2.3
    assert poss["dead_sec"] >= 0.8

    # Zone dwell time accuracy (error <= 0.1s):
    # During home in_possession: 0..6s at (45, 26) -> middle third, center lane
    # 6..12s at (70, 34) -> attacking third, center lane
    bzt = home["ball_zone_time"]["in_possession"]
    assert set(bzt["zones18"].keys()) == {str(i) for i in range(1, 19)}
    assert abs(bzt["thirds"]["middle"]["sec"] - 5.6) <= 0.6
    assert abs(bzt["thirds"]["attacking"]["sec"] - 6.0) <= 0.2
    assert bzt["thirds"]["defensive"]["sec"] == 0.0
    assert abs(bzt["lanes"]["center"]["sec"] - 11.6) <= 0.2
    assert abs(bzt["total_sec"] - poss["home_sec"]) <= 0.1


def test_rtl_period_normalization() -> None:
    m_ltr = generate_synthetic_match(formation="4-3-3", duration_sec=20.0, fps=10.0, home_direction="ltr")
    m_rtl = generate_synthetic_match(formation="4-3-3", duration_sec=20.0, fps=10.0, home_direction="rtl")

    res_ltr = compute_tactical_metrics(
        m_ltr.tracks_df, m_ltr.frames_df, project_state={"periods": m_ltr.ground_truth["periods"]}
    )
    res_rtl = compute_tactical_metrics(
        m_rtl.tracks_df, m_rtl.frames_df, project_state={"periods": m_rtl.ground_truth["periods"]}
    )

    assert res_ltr["teams"]["home"]["formation"]["overall"]["string"] == "4-3-3"
    assert res_rtl["teams"]["home"]["formation"]["overall"]["string"] == "4-3-3"
    assert abs(
        res_ltr["teams"]["home"]["spacing"]["in_possession"]["defensive_line_height_m"]
        - res_rtl["teams"]["home"]["spacing"]["in_possession"]["defensive_line_height_m"]
    ) <= 0.1


def test_role_position_accuracy_with_occlusion_and_noise() -> None:
    for form in ("4-4-2", "4-3-3", "4-2-3-1", "3-5-2"):
        match = generate_synthetic_match(
            formation=form,
            duration_sec=30.0,
            fps=10.0,
            occlusion_ratio=0.35,  # 35% random occlusion (within 30-50% spec range)
            noise_m=1.5,           # +-1.5m noise
            seed=101,
        )
        metrics = compute_tactical_metrics(match.tracks_df, match.frames_df)
        home = metrics["teams"]["home"]
        assert home["formation"]["overall"]["string"] == form

        gt_map = match.ground_truth["home_positions"]
        correct = 0
        total = 0
        for p in home["player_avg_positions"]:
            tid = p["track_ids"][0]
            if tid in gt_map:
                total += 1
                if p["primary_position"] == gt_map[tid]:
                    correct += 1
        acc = correct / max(1, total)
        assert acc >= 0.9, f"{form} position accuracy {acc:.2f} < 0.9"


def test_partial_visibility_returns_null_and_coverage() -> None:
    match = generate_synthetic_match(formation="4-4-2", duration_sec=20.0, fps=10.0)
    # Keep only 4 home players per frame -> below min_visible_players (6)
    df = match.tracks_df
    keep_home_tids = {100, 101, 102, 103, 104}
    df_sparse = df[(df["team"] != "home") | (df["track_id"].isin(keep_home_tids))].copy()

    metrics = compute_tactical_metrics(df_sparse, match.frames_df)
    home = metrics["teams"]["home"]
    assert home["coverage"]["mean_visible_field_players"] <= 4.5
    assert home["spacing"]["in_possession"]["team_width_m"] is None
    assert "reason" in home["spacing"]["in_possession"]


def test_chunked_streaming_parity() -> None:
    match = generate_synthetic_match(formation="4-2-3-1", duration_sec=30.0, fps=10.0)
    single = compute_tactical_metrics(match.tracks_df, match.frames_df)

    # Split into 3 chunks of 10 seconds
    chunks = []
    for start, end in [(0.0, 10.0), (10.0, 20.0), (20.0, 31.0)]:
        tc = match.tracks_df[(match.tracks_df["t"] >= start) & (match.tracks_df["t"] < end)].copy()
        fc = match.frames_df[(match.frames_df["t"] >= start) & (match.frames_df["t"] < end)].copy()
        chunks.append((tc, fc))

    chunked = compute_metrics_from_chunks(chunks)
    for k in ("home_sec", "away_sec", "contested_sec", "loose_sec", "dead_sec"):
        assert abs(single["possession"][k] - chunked["possession"][k]) <= 0.15
    assert (
        abs(
            single["teams"]["home"]["ball_zone_time"]["in_possession"]["thirds"]["attacking"]["sec"]
            - chunked["teams"]["home"]["ball_zone_time"]["in_possession"]["thirds"]["attacking"]["sec"]
        )
        <= 0.15
    )


def test_window_role_shift_detection() -> None:
    # Build two 900s windows where track 101 shifts from slot 1 to slot 5
    rows = []
    for w, slot in [(0, 1), (1, 5)]:
        for s in range(0, 60, 10):
            rows.append({"t": w * 900.0 + s, "track_id": 101, "cls": "player", "role_slot": slot})
    df = pd.DataFrame(rows)
    shifts = detect_window_role_shifts(df, window_sec=900.0)
    assert len(shifts) == 1
    assert shifts[0]["from_slot"] == 1 and shifts[0]["to_slot"] == 5
