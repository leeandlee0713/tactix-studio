"""Report builder (tactix.raw/1): formation matcher, phase/third tagging, average shapes, episodes, validator."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import jsonschema
import numpy as np
import pytest

from app.report.build import PATTERN_KEYS, SHAPE_KEYS, ReportOptions, build_raw_analysis
from app.report.formations import match_formation, templates
from app.report.geometry import channel_of, third_of
from app.report.validate import validate_report
from tests.fixtures.synthetic.report_match import make_frames

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = json.loads((ROOT / "shared" / "schemas" / "tactix_report.schema.json").read_text(encoding="utf-8"))
SAMPLE = ROOT / "frontend" / "public" / "samples" / "sample_report.json"


@pytest.mark.parametrize("name", sorted(templates()))
def test_matcher_finds_each_template_under_noise_shift_and_squeeze(name: str) -> None:
    rng = np.random.default_rng(1)
    _, pts = templates()[name]
    # the same shape 12 m further up, 20% narrower, 15% more compact, with 1 m noise, in shuffled order
    p = pts.copy()
    c = p.mean(axis=0)
    p = c + (p - c) * np.array([0.85, 0.8]) + np.array([12.0, 0.0]) + rng.normal(0, 1.0, p.shape)
    rng.shuffle(p)
    m = match_formation(p)
    assert m is not None and m.name == name, (name, m.ranking[:3] if m else None)


def test_matcher_needs_six_points() -> None:
    assert match_formation([(10, 10), (20, 20)]) is None


def test_channels_and_thirds() -> None:
    assert [channel_of(v) for v in (5, 25, 50, 75, 95)] == ["L", "LHS", "C", "RHS", "R"]
    assert [third_of(v) for v in (10, 50, 90)] == ["first", "middle", "final"]


@pytest.fixture(scope="module")
def raw() -> dict:
    meta, frames = make_frames()
    return build_raw_analysis(meta, frames, ReportOptions(team_name="Home", opponent="Away", video_source="synthetic", camera_type="tactical_cam"))


def test_raw_analysis_matches_schema(raw: dict) -> None:
    jsonschema.validate(raw, SCHEMA)
    assert raw["schema"] == "tactix.raw/1"
    errors, _ = validate_report(raw, final=False)
    assert errors == []


def test_phases_and_shapes(raw: dict) -> None:
    pf = raw["analysis_facts"]["phase_frames"]
    assert pf["in_poss"] > 500 and pf["out_poss"] > 500, pf
    shapes = raw["layer2_avg_shapes"]
    assert set(shapes) == set(SHAPE_KEYS)
    assert shapes["in_possession_all"]["closest_formation"] == "3-2-5"
    assert shapes["out_of_possession_all"]["closest_formation"] in ("4-1-4-1", "4-3-3")
    assert len(shapes["in_possession_all"]["players"]) == 10
    # rest defence keeps only players behind the ball
    rd = shapes["rest_defense"]["players"]
    assert 2 <= len(rd) < 10 and {"LCB", "RCB"} <= {p["slot"] for p in rd}
    # the inverted right back sits in the right half-space/centre in possession, on the right flank without
    rb_in = next(p for p in shapes["in_possession_all"]["players"] if p["slot"] == "RB")
    rb_out = next(p for p in shapes["out_of_possession_all"]["players"] if p["slot"] == "RB")
    assert rb_in["channel"] in ("C", "RHS") and rb_out["channel"] in ("RHS", "R")
    for k in SHAPE_KEYS:
        assert shapes[k]["detail_positioning_text"] == ""


def test_identity_metrics(raw: dict) -> None:
    l1 = raw["layer1_identity"]
    assert abs(sum(l1["block_metrics"]["channel_usage_pct"]) - 100) < 0.5
    assert 15 < l1["block_metrics"]["avg_defensive_line_m"] < 45
    assert l1["slot_hubs"] and all(h["slot"] != "GK" for h in l1["slot_hubs"])
    assert -100 <= l1["tactical_axes"]["control_chaos"] <= 100


def test_patterns_have_animations(raw: dict) -> None:
    pats = raw["layer3_patterns"]
    assert set(pats) == set(PATTERN_KEYS)
    for cat in ("build_up_first_third", "progression_middle_third", "final_third_attack", "high_press_triggers", "low_block_defense", "transition_a2d", "transition_d2a"):
        assert pats[cat], cat
    for cat, arr in pats.items():
        assert len(arr) <= 3
        for p in arr:
            a = p["animation"]
            assert a["fps"] == 5.0 and 4.8 <= a["duration_sec"] <= 12.0
            assert len(a["frames"]) >= int(a["duration_sec"] * 5)
            ids = [q["id"] for q in a["frames"][0]["home"]]
            assert len(ids) == len(set(ids))
            assert p["timestamps"] and 0 < p["frequency_pct"] <= 100
    assert any(an["type"] == "pass" for p in pats["progression_middle_third"] for an in p["animation"]["annotations"])
    assert any(an["type"] == "press_zone" for p in pats["high_press_triggers"] for an in p["animation"]["annotations"])


def _fill(raw: dict) -> dict:
    rep = copy.deepcopy(raw)
    rep["schema"] = "tactix.report/1"
    l1 = rep["layer1_identity"]
    l1["executive_summary"] = ["요약 1", "요약 2", "요약 3"]
    for h in l1["slot_hubs"]:
        h["centrality_note"] = "설명"
    for s in rep["layer2_avg_shapes"].values():
        s["detail_positioning_text"] = "해설"
    for cat, arr in rep["layer3_patterns"].items():
        for p in arr:
            steps = 5 if cat == "set_pieces" else 4
            p["tactical_description"] = "\n".join(f"{i}) 단계" for i in range(1, steps + 1))
            p["title"] = "새 제목"
    rep.pop("analysis_facts", None)
    return rep


def test_validator_accepts_completed_report_and_catches_changed_numbers(raw: dict) -> None:
    rep = _fill(raw)
    errors, _ = validate_report(rep, raw)
    assert errors == []
    bad = copy.deepcopy(rep)
    bad["layer2_avg_shapes"]["in_possession_all"]["players"][0]["x"] += 3
    bad["layer3_patterns"]["build_up_first_third"][0]["frequency_count"] += 1
    errors, _ = validate_report(bad, raw)
    assert any("players" in e for e in errors) and any("frequency_count" in e for e in errors)
    empty = copy.deepcopy(rep)
    empty["layer1_identity"]["executive_summary"][1] = " "
    errors, _ = validate_report(empty)
    assert any("executive_summary" in e for e in errors)


def test_sample_report_is_a_valid_final_report() -> None:
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    errors, _ = validate_report(data)
    assert errors == []
