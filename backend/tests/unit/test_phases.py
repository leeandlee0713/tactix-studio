"""TactiX v3 PART 2: ownership hysteresis, pass bridging, turnovers, the 4-phase FSM and sequences."""
from __future__ import annotations

import numpy as np
import pandas as pd

from app.analytics.phases import TacticalPhaseAnalyzer, zone_of

FPS = 10


def _scene(script):
    """script(t) -> (ball_xy | None, {key: (team, x, y)}). Returns tracks_df, frames_df."""
    rows, frames = [], []
    for i in range(int(30 * FPS)):
        t = round(i / FPS, 2)
        ball, people = script(t)
        frames.append({"t": t, "scene_cut": False, "is_tactical_shot": True})
        if ball is not None:
            rows.append({"t": t, "period": 1, "track_id": -1, "cls": "ball", "team": "none", "x": ball[0], "y": ball[1]})
        for key, (team, x, y) in people.items():
            rows.append({"t": t, "period": 1, "track_id": key, "cls": "player", "team": team, "x": x, "y": y})
    return pd.DataFrame(rows), pd.DataFrame(frames)


def _at_feet(pos, t):
    """Ball at a player's feet, moving a little as it is played (~1.5 m/s), so it is never 'still'."""
    return (pos[0] + 0.5 + 0.4 * np.cos(np.pi * t), pos[1] + 0.4 * np.sin(np.pi * t))


def _lerp(a, b, f):
    return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)


def _base(t):
    """Home attacks left->right. 8 away defenders sit deep (x 72..78), 8 home players push up (x 62..72)."""
    people = {}
    for k in range(8):
        people[100 + k] = ("away", 72.0 + (k % 2) * 6, 8.0 + k * 7)
        people[200 + k] = ("home", 62.0 + (k % 3) * 5, 6.0 + k * 8)
    return people


def script_turnover(t):
    """0-5 s home #1 dribbles, 5-6 s pass to home #2, 6-10 s #2 holds,
    10 s away #9 steals and runs away towards x=10 (home goal) until 16 s, then the ball goes out."""
    p = _base(t)
    a_pos = _lerp((40, 30), (50, 30), min(t, 5) / 5)
    p[1] = ("home", *a_pos)
    p[2] = ("home", 60.0, 40.0)
    steal = (60.0, 40.0)
    if t < 10:
        p[9] = ("away", 66.0, 44.0)
    else:
        p[9] = ("away", *_lerp(steal, (20.0, 40.0), min(t - 10, 6) / 6))
    if t < 5:
        ball = _at_feet(a_pos, t)
    elif t < 6:
        ball = _lerp((50.5, 30), (59.5, 40), t - 5)
    elif t < 10:
        ball = _at_feet((59.0, 40.0), t)
    elif t < 16:
        ball = _at_feet((p[9][1] - 0.9, p[9][2]), t)
    else:
        ball = None  # out of play
    # after the steal the home team runs back behind the ball
    if t >= 10:
        for k in range(8):
            team, x, y = p[200 + k]
            back = min(1.0, (t - 10) / 4)
            p[200 + k] = ("home", x - back * 50, y)
    return ball, p


def test_pass_is_bridged_and_steal_is_one_turnover():
    tr, fr = _scene(script_turnover)
    res = TacticalPhaseAnalyzer().analyze(tr, fr, {1: "ltr"})
    t = res.t
    own = np.array([o or "-" for o in res.confirmed_owner])
    # the pass 5..6 s stays home possession (bridged)
    assert set(own[(t >= 1) & (t < 9.9)]) == {"home"}
    # the steal hands possession to away within the 0.5 s confirmation
    assert set(own[(t >= 10.6) & (t < 15.5)]) == {"away"}
    home_to = res.turnovers["home"]
    assert [e["kind"] for e in home_to] == ["lost"]
    assert abs(home_to[0]["t"] - 10.0) <= 0.3
    away_won = [e for e in res.turnovers["away"] if e["kind"] == "won"]
    assert len(away_won) == 1
    # stolen at x=60 (home coords) = x=45 from away's own goal: middle third for away
    assert away_won[0]["zone"] == "mid"


def test_four_phase_fsm_transitions():
    tr, fr = _scene(script_turnover)
    res = TacticalPhaseAnalyzer().analyze(tr, fr, {1: "ltr"})
    t = res.t
    home = np.array(res.phases["home"])
    away = np.array(res.phases["away"])
    assert set(home[(t > 1) & (t < 9.5)]) == {"in_possession"}
    assert set(away[(t > 1) & (t < 9.5)]) == {"out_of_possession"}
    # right after the steal: home defends in transition, away attacks in transition
    assert home[np.searchsorted(t, 10.5)] == "defensive_transition"
    assert away[np.searchsorted(t, 10.5)] == "attacking_transition"
    # home players are all back behind the ball after ~3 s -> settled defence before 5 s
    assert home[np.searchsorted(t, 14.5)] == "out_of_possession"
    # ball out from 16 s
    assert set(home[t >= 16.5]) == {"dead_ball"}


def test_sequences_are_labelled_and_long_enough():
    tr, fr = _scene(script_turnover)
    res = TacticalPhaseAnalyzer().analyze(tr, fr, {1: "ltr"})
    seqs = res.sequences["home"]
    assert seqs, "expected at least one sequence"
    for s in seqs:
        assert s["t_end"] - s["t_start"] >= 3.0
    first = seqs[0]
    assert first["phase"] == "in_possession"
    assert first["label"].startswith("00:00-00:1") and first["label"].endswith("_공격장면1")


def test_contested_ball_does_not_flip_owner():
    def script(t):
        p = _base(t)
        p[1] = ("home", 50.0, 34.0)
        # an away player arrives and stands as close as the home player for 0.3 s only
        p[9] = ("away", 50.6 if 4.0 <= t < 4.3 else 58.0, 34.0)
        return _at_feet((49.8, 34.0), t), p

    tr, fr = _scene(script)
    res = TacticalPhaseAnalyzer().analyze(tr, fr, {1: "ltr"})
    own = [o for o, tt in zip(res.confirmed_owner, res.t) if 1 <= tt <= 29]
    assert set(own) == {"home"}
    assert res.turnovers["home"] == []


def test_ball_speed_gate_rejects_impossible_jumps():
    def script(t):
        p = _base(t)
        p[1] = ("home", 50.0, 34.0)
        ball = _at_feet((49.9, 34.0), t)
        if abs(t - 7.0) < 1e-6:
            ball = (95.0, 2.0)  # a white object in the stands, 45 m away in 0.1 s
        return ball, p

    tr, fr = _scene(script)
    res = TacticalPhaseAnalyzer().analyze(tr, fr, {1: "ltr"})
    k = int(np.searchsorted(res.t, 7.0))
    assert abs(res.ball_xy[k, 0] - 50.4) < 1.5


def test_zones():
    assert zone_of(10) == "low" and zone_of(50) == "mid" and zone_of(80) == "high"
