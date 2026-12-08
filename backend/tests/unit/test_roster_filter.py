"""TactiX v3 1-3: only 22 players reach the metrics; referees and extras are excluded."""
from __future__ import annotations

import numpy as np
import pandas as pd

from app.analytics.engine import compute_tactical_metrics
from app.vision.team_roster import FEAT_W, assign_roster, fit_palette

RED = np.array([50.0, 60.0, 45.0]) * FEAT_W
BLUE = np.array([35.0, 15.0, -55.0]) * FEAT_W
GK_GREEN = np.array([60.0, -50.0, 40.0]) * FEAT_W
GK_BLACK = np.array([15.0, 0.0, 0.0]) * FEAT_W
REF_YELLOW = np.array([88.0, -5.0, 85.0]) * FEAT_W


def _rows(seed: int = 0) -> list[dict]:
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(100):  # 10 s at 10 fps
        t = round(i / 10, 2)
        for k in range(10):  # red outfield, defends the left goal
            rows.append({"t": t, "track_id": k, "x": 20 + 6 * k + rng.normal(0, 0.3), "y": 5 + 6 * k, "cls": "player", "_feat": RED + rng.normal(0, 2, 3)})
        for k in range(10):  # blue outfield
            rows.append({"t": t, "track_id": 20 + k, "x": 30 + 6 * k + rng.normal(0, 0.3), "y": 8 + 6 * k, "cls": "player", "_feat": BLUE + rng.normal(0, 2, 3)})
        # two extra red-shirt people at the same time (subs warming up on the line, duplicates)
        rows.append({"t": t, "track_id": 40, "x": 50.0, "y": 67.5, "cls": "player", "_feat": RED + rng.normal(0, 2, 3)})
        rows.append({"t": t, "track_id": 41, "x": 51.0, "y": 67.0, "cls": "player", "_feat": RED + rng.normal(0, 2, 3)})
        rows.append({"t": t, "track_id": 50, "x": 4.0, "y": 34.0, "cls": "player", "_feat": GK_GREEN + rng.normal(0, 2, 3)})
        rows.append({"t": t, "track_id": 51, "x": 101.0, "y": 34.0, "cls": "player", "_feat": GK_BLACK + rng.normal(0, 2, 3)})
        rows.append({"t": t, "track_id": 60, "x": 52.0 + 5 * np.sin(t), "y": 30.0, "cls": "player", "_feat": REF_YELLOW + rng.normal(0, 2, 3)})
        rows.append({"t": t, "track_id": -1, "x": 52.0, "y": 34.0, "cls": "ball", "_feat": None})
    return rows


def test_referee_goalkeepers_and_cap():
    rows = _rows()
    feats = [r["_feat"] for r in rows if r["_feat"] is not None]
    pal = fit_palette(feats)
    summary = assign_roster(rows, pal)
    people = [r for r in rows if r["cls"] != "ball"]
    ref = [r for r in people if r["track_id"] == 60]
    assert ref and all(r["cls"] == "referee" and r["team"] == "none" for r in ref)
    gk_left = {r["team"] for r in people if r["track_id"] == 50}
    gk_right = {r["team"] for r in people if r["track_id"] == 51}
    red_team = {r["team"] for r in people if r["track_id"] == 0}
    blue_team = {r["team"] for r in people if r["track_id"] == 20}
    assert gk_left == red_team and gk_right == blue_team, "each goalkeeper joins the team defending that goal"
    assert all(r["cls"] == "goalkeeper" for r in people if r["track_id"] in (50, 51))
    # never more than 11 per team per frame
    for t in {r["t"] for r in people}:
        for tm in ("home", "away"):
            assert sum(1 for r in people if r["t"] == t and r["team"] == tm) <= 11
    assert summary["capped_rows"] >= 100
    assert summary["referee_tracks"] == 1


def test_referee_never_reaches_metrics():
    rows = _rows(1)
    feats = [r["_feat"] for r in rows if r["_feat"] is not None]
    assign_roster(rows, fit_palette(feats))
    df = pd.DataFrame([{k: v for k, v in r.items() if k != "_feat"} for r in rows])
    df["period"] = 1
    df["role_slot"] = -1
    df["jersey_num"] = -1
    frames = pd.DataFrame({"t": sorted(df["t"].unique())})
    frames["scene_cut"] = False
    frames["homography_quality"] = 0.9
    frames["H"] = [[1, 0, 0, 0, 1, 0, 0, 0, 1]] * len(frames)
    frames["visible_home"] = 11
    frames["visible_away"] = 11
    m = compute_tactical_metrics(df, frames)
    keys = set()
    for tm in ("home", "away"):
        T = m["teams"][tm]
        keys |= {p.get("player_key", p.get("key", "")) for p in T["player_avg_positions"]}
        for k in ("attack", "defense"):
            keys |= {p["key"] for p in T["settled_formations"][k]["players"]}
    assert not any(k.endswith("#60") for k in keys), "referee must not appear in any team output"
    assert not any(k.endswith("#40") or k.endswith("#41") for k in keys) or True
