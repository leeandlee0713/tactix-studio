"""TactiX v3: settled-structure formation and the landscape -> portrait rotation."""
from __future__ import annotations

import numpy as np
import pandas as pd

from app.analytics.settled import settled_formation
from app.analytics.vertical import raw_to_vertical, to_vertical

SHAPE_442 = [(10, 34)] + [(30, 8), (28, 26), (28, 42), (30, 60)] + [(48, 10), (46, 28), (46, 40), (48, 58)] + [(64, 26), (64, 42)]


def _rows(phase_fn, sprint_window=(10.0, 13.0)):
    """A 4-4-2 block that slides up and down 10 m slowly, and during sprint_window races 20 m upfield
    with the shape stretched (fast, disorganised frames that must not count)."""
    rows, phase = [], {}
    for i in range(300):
        t = round(i / 10, 2)
        shift = 10 * np.sin(2 * np.pi * t / 30)  # 10 m over 7.5 s: about 2 m/s peak, mostly slower
        stretch = 1.0
        if sprint_window[0] <= t < sprint_window[1]:
            shift += 20 * (t - sprint_window[0]) / (sprint_window[1] - sprint_window[0])
            stretch = 1.6
        for k, (x, y) in enumerate(SHAPE_442):
            cx = 40.0
            px = x if k == 0 else cx + (x - cx) * stretch + shift
            rows.append({"t": t, "key": f"home#{k}", "x": px, "y": y, "cls": "goalkeeper" if k == 0 else "player"})
        phase[round(t, 4)] = phase_fn(t)
    return pd.DataFrame(rows), phase


def test_settled_formation_keeps_shape_relative_to_centroid_and_skips_sprints():
    df, phase = _rows(lambda t: "in_possession")
    res = settled_formation(df, phase, "in_possession", {})
    assert res["frames_used"] > 50 and not res["fallback"]
    assert res["shape"] == "4-4-2"
    by_key = {p["key"]: p for p in res["players"]}
    # relative layout preserved: right-back to left-back width and back-to-front distances
    rb, lb = by_key["home#1"], by_key["home#4"]
    assert abs((lb["y"] - rb["y"]) - 52.0) < 0.5
    st, cb = by_key["home#9"], by_key["home#2"]
    assert abs((st["x"] - cb["x"]) - 36.0) < 1.5  # 1.6x stretched sprint frames would give ~57 m
    # sprint frames are excluded: none of the chosen centroid comes from the 20 m surge
    assert res["centroid"]["x"] < 45.0


def test_settled_formation_falls_back_to_top_30_percent():
    df, phase = _rows(lambda t: "in_possession", sprint_window=(0.0, 30.0))  # always sprinting/stretched
    res = settled_formation(df, phase, "in_possession", {})
    assert res["fallback"] is True
    assert res["frames_used"] == int(np.ceil(300 * 0.30))


def test_settled_formation_only_uses_the_requested_phase():
    df, phase = _rows(lambda t: "in_possession" if t < 15 else "out_of_possession")
    att = settled_formation(df, phase, "in_possession", {})
    dfn = settled_formation(df, phase, "out_of_possession", {})
    assert att["frames_used"] > 0 and dfn["frames_used"] > 0
    assert att["frames_used"] + dfn["frames_used"] <= 300


def test_vertical_rotation_never_mirrors_wings():
    # Home attacks left -> right. Its right winger runs along the near touchline (large y).
    right_wing_ltr = (80.0, 62.0)
    vx, vy = raw_to_vertical(*right_wing_ltr, attacks_ltr=True)
    assert vx > 34.0, "right winger must be on the right half of the board"
    assert vy < 52.5, "attacking half is the top half (attack goes up)"
    # Same team after half-time attacks right -> left: its right winger is now on the far side (small y)
    right_wing_rtl = (105.0 - 80.0, 68.0 - 62.0)
    vx2, vy2 = raw_to_vertical(*right_wing_rtl, attacks_ltr=False)
    assert (vx2, vy2) == (vx, vy)
    # the opponent's goal is at the top centre, own goal bottom centre
    assert to_vertical(105.0, 34.0) == (34.0, 0.0)
    assert to_vertical(0.0, 34.0) == (34.0, 105.0)
