"""Synthetic broadcast chunks (tactix.broadcast/1 frames) for the report builder.

Home plays a 3-2-5 with the ball (right back inverts next to the 6) and a 4-1-4-1 without it; away plays
4-4-2. Possession alternates every ``block_sec`` with a short dead ball in between; the team on the ball
advances from its own third to the final third while passing between its players, so every phase, third
and pattern category gets episodes.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

HOME_IN = {"LB": (34, 10), "LCB": (29, 28), "RCB": (32, 47), "RB": (45, 41), "CM": (45, 27),
           "LCM": (63, 23), "RCM": (64, 46), "LW": (67, 6), "ST": (73, 34), "RW": (67, 62)}
HOME_OUT = {"LB": (25, 10), "LCB": (23, 26), "RCB": (23, 42), "RB": (25, 58), "CM": (33, 34),
            "LCM": (44, 26), "RCM": (44, 42), "LW": (45, 10), "ST": (60, 34), "RW": (45, 58)}
AWAY_442 = {"LB": (24, 8), "LCB": (22, 24), "RCB": (22, 44), "RB": (24, 60), "LM": (45, 9),
            "LCM": (43, 26), "RCM": (43, 42), "RM": (45, 59), "LST": (68, 26), "RST": (68, 42)}
PASS_ORDER_HOME = ["LCB", "CM", "RB", "RCM", "RW", "ST", "LCM", "LW", "LB", "CM"]
PASS_ORDER_AWAY = ["LCB", "LCM", "RM", "RCM", "RST", "LM", "LST", "RCM"]


def _mirror(x: float, y: float) -> tuple[float, float]:
    return 105.0 - x, 68.0 - y


def make_frames(duration_sec: float = 600.0, fps: float = 5.0, block_sec: float = 14.0, dead_sec: float = 2.4, seed: int = 0) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    rng = np.random.default_rng(seed)
    frames: list[dict[str, Any]] = []
    n = int(duration_sec * fps)
    cycle = block_sec + dead_sec
    for i in range(n):
        t = i / fps
        k = int(t // cycle)
        tb = t - k * cycle
        home_ball = k % 2 == 0
        dead = tb >= block_sec
        prog = min(1.0, tb / block_sec)
        # attacking team advances 40 m over the block, starting deep in its own half
        adv = -22.0 + 46.0 * prog
        side = 1 if (k // 2) % 2 == 0 else -1  # alternate the flank the attack drifts to
        drift = side * 6.0 * math.sin(math.pi * prog)
        players = []
        home_pos: dict[str, tuple[float, float]] = {}
        away_pos: dict[str, tuple[float, float]] = {}
        for slot, (x, y) in (HOME_IN if home_ball else HOME_OUT).items():
            dx = adv if home_ball else -adv * 0.6 + 4
            home_pos[slot] = (x + dx + rng.normal(0, 0.6), y + drift + rng.normal(0, 0.6))
        for slot, (x, y) in AWAY_442.items():
            dx = adv if not home_ball else -adv * 0.6 + 6
            mx, my = _mirror(x + dx, y + (-drift))
            away_pos[slot] = (mx + rng.normal(0, 0.6), my + rng.normal(0, 0.6))
        home_pos["GK"] = (5.0, 34.0)
        away_pos["GK"] = (100.0, 34.0)
        pid = 1
        for team, pos in (("home", home_pos), ("away", away_pos)):
            for slot, (x, y) in pos.items():
                players.append({"id": pid, "team": team, "role": "GK" if slot == "GK" else "PLAYER", "position": slot, "slot": -1,
                                "x": round(float(np.clip(x, 0.5, 104.5)), 2), "y": round(float(np.clip(y, 0.5, 67.5)), 2), "status": "observed", "confidence": 0.9})
                pid += 1
        # ball: at the carrier's feet for 1.0 s, then 0.4 s of flight to the next
        order = PASS_ORDER_HOME if home_ball else PASS_ORDER_AWAY
        pos = home_pos if home_ball else away_pos
        leg = 1.4
        j = int(tb // leg)
        w = (tb - j * leg) / leg
        a = pos[order[j % len(order)]]
        b = pos[order[(j + 1) % len(order)]]
        if dead and k % 3 == 1:
            # turnover in play: the nearest opponent wins the ball and keeps it until the next block
            other = away_pos if home_ball else home_pos
            last = pos[order[int(block_sec // leg) % len(order)]]
            win = min((v for s_, v in other.items() if s_ != "GK"), key=lambda v: math.hypot(v[0] - last[0], v[1] - last[1]))
            ball = {"x": win[0] + 0.3, "y": win[1] + 0.3, "status": "observed", "confidence": 0.9}
        elif dead:
            ball = {"x": float(np.clip(a[0], 1, 104)), "y": -2.0, "status": "observed", "confidence": 0.9}
        elif w < 0.7:
            ball = {"x": a[0] + 0.4, "y": a[1] + 0.3, "status": "observed", "confidence": 0.9}
        else:
            ww = (w - 0.7) / 0.3
            ball = {"x": a[0] + (b[0] - a[0]) * ww, "y": a[1] + (b[1] - a[1]) * ww, "status": "observed", "confidence": 0.9}
        frames.append({"t": round(t, 2), "period": 1, "shot_type": "MAIN_WIDE", "homography_confidence": 0.9, "fov_polygon": None, "ball": ball, "players": players})
    meta = {
        "schema": "tactix.broadcast/1",
        "job_id": "synthetic-report",
        "mode": "tactical_cam",
        "duration_sec": duration_sec,
        "sample_fps": fps,
        "chunk_sec": 300.0,
        "n_chunks": 1,
        "periods": [{"period": 1, "start": 0.0, "end": duration_sec, "home_attack_direction": "ltr"}],
        "segments": [{"start": 0.0, "end": duration_sec, "shot_type": "MAIN_WIDE"}],
        "teams": {"home": {"name": "Home", "color": "#22e1ff", "formation": "4-3-3"}, "away": {"name": "Away", "color": "#ff5d8f", "formation": "4-4-2"}},
    }
    return meta, frames
