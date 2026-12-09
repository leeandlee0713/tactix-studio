"""raw_analysis.json (tactix.raw/1) from broadcast/tactical-cam chunks.

Input: the frames written by app.broadcast.pipeline.run_broadcast (meta.json + chunk_XXXX.json.gz), i.e. per
sampled frame the shot type, the ball and every player with team, pitch metres, observed|inferred status and
formation position. Steps:

1. phase per frame for the analysed team (TacticalPhaseAnalyzer: in_poss / out_poss / trans_a2d / trans_d2a /
   dead) plus set_piece windows after restarts in the first or final third;
2. ball third (0-33.3 / 33.3-66.6 / 66.6-100 of the team frame);
3. average shapes for the 13 layer-2 keys from observed players only (broadcast frames need at least
   ``min_players`` observed players, default 16);
4. nearest standard formation per shape (Hungarian matching);
5. 8-12 s episodes per layer-3 category, clustered on ball and team-centroid paths; the most frequent
   clusters become patterns with a 5 fps animation of their most typical episode.

Text fields (briefings, descriptions) are left empty for the LLM step; ``analysis_facts`` carries the numbers
the LLM may quote.
"""
from __future__ import annotations

import gzip
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd

from app.analytics.phases import TacticalPhaseAnalyzer
from app.report.formations import match_formation
from app.report.geometry import (
    CHANNEL_KO,
    CHANNELS,
    PITCH_L,
    PITCH_W,
    channel_of,
    clamp_pct,
    fmt_mmss,
    pct,
    third_of,
    to_team_m,
)

POSITIONS_PATH = Path(__file__).resolve().parents[3] / "shared" / "positions.json"
_POS = json.loads(POSITIONS_PATH.read_text(encoding="utf-8"))["positions"]

PHASE_TAG = {
    "in_possession": "in_poss",
    "out_of_possession": "out_poss",
    "defensive_transition": "trans_a2d",
    "attacking_transition": "trans_d2a",
    "dead_ball": "dead",
}

SHAPE_KEYS = (
    "in_possession_all", "out_of_possession_all", "rest_defense", "rest_attack",
    "first_third_all", "middle_third_all", "final_third_all",
    "in_poss_first_third", "in_poss_middle_third", "in_poss_final_third",
    "out_poss_final_third_high", "out_poss_middle_third_mid", "out_poss_first_third_low",
)
PATTERN_KEYS = (
    "build_up_first_third", "progression_middle_third", "final_third_attack",
    "high_press_triggers", "mid_block_control", "low_block_defense",
    "transition_a2d", "transition_d2a", "set_pieces",
)
PATTERN_KO = {
    "build_up_first_third": "빌드업", "progression_middle_third": "중원 전진", "final_third_attack": "공격 1/3 마무리",
    "high_press_triggers": "전방 압박", "mid_block_control": "중블록", "low_block_defense": "낮은 블록",
    "transition_a2d": "공→수 전환", "transition_d2a": "수→공 전환", "set_pieces": "세트피스",
}


@dataclass
class ReportOptions:
    team: str = "home"  # analysed side in the chunks
    team_name: str = "우리팀"
    opponent: str = "상대팀"
    video_source: str = ""
    camera_type: str = "broadcast"  # broadcast | tactical_cam
    min_players: int | None = None  # observed players per frame for average shapes (default 16 broadcast, 0 tactical)
    n_patterns: int = 3
    episode_min_sec: float = 8.0
    episode_max_sec: float = 12.0
    anim_fps: float = 5.0
    team_color: str | None = None
    opponent_color: str | None = None
    keyframe_grabber: Callable[[float, str], str | None] | None = None  # (t, name) -> relative image path


@dataclass
class F:
    """One sampled frame in the analysed team's frame (pct coordinates)."""

    t: float
    period: int
    tactical: bool
    ball: tuple[float, float] | None
    us: list[dict[str, Any]] = field(default_factory=list)  # {id, slot, x, y, status}
    them: list[dict[str, Any]] = field(default_factory=list)
    n_observed: int = 0
    tag: str = "dead"
    set_piece: bool = False
    third: str | None = None
    carrier: str | None = None  # our player id holding the ball


# ------------------------------------------------------------------------------------------------
def load_broadcast_dir(job_dir: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    bdir = job_dir / "broadcast" if (job_dir / "broadcast").exists() else job_dir
    meta = json.loads((bdir / "meta.json").read_text(encoding="utf-8"))
    frames: list[dict[str, Any]] = []
    for p in sorted(bdir.glob("chunk_*.json.gz")):
        with gzip.open(p, "rt", encoding="utf-8") as f:
            frames.extend(json.load(f)["frames"])
    frames.sort(key=lambda fr: fr["t"])
    return meta, frames


def _attack_dirs(meta: dict[str, Any], team: str) -> dict[int, str]:
    out: dict[int, str] = {}
    for p in meta.get("periods") or [{"period": 1, "home_attack_direction": "ltr"}]:
        d = p.get("home_attack_direction", "ltr")
        if team == "away":
            d = "rtl" if d == "ltr" else "ltr"
        out[int(p.get("period", 1))] = d
    return out


def _period_of(meta: dict[str, Any], t: float) -> int:
    for p in meta.get("periods") or []:
        if p.get("start", 0) <= t <= p.get("end", 1e9):
            return int(p.get("period", 1))
    return 1


def _phase_analysis(meta: dict[str, Any], raw: list[dict[str, Any]], tactical_mode: bool):
    rows = []
    fm = []
    for fr in raw:
        t = float(fr["t"])
        per = int(fr.get("period") or _period_of(meta, t))
        tactical = tactical_mode or fr.get("shot_type") == "MAIN_WIDE"
        fm.append({"t": t, "is_tactical_shot": tactical})
        for p in fr.get("players") or []:
            if p.get("status") != "observed" or p.get("team") not in ("home", "away"):
                continue
            rows.append({"t": t, "period": per, "track_id": int(p["id"]), "cls": "goalkeeper" if p.get("role") == "GK" else "player",
                         "team": p["team"], "x": float(p["x"]), "y": float(p["y"])})
        b = fr.get("ball")
        if b:
            rows.append({"t": t, "period": per, "track_id": -1, "cls": "ball", "team": "none", "x": float(b["x"]), "y": float(b["y"])})
    tracks = pd.DataFrame(rows, columns=["t", "period", "track_id", "cls", "team", "x", "y"])
    frames = pd.DataFrame(fm)
    home_dirs = _attack_dirs(meta, "home")
    return TacticalPhaseAnalyzer().analyze(tracks, frames, home_dirs)


def build_frames(meta: dict[str, Any], raw: list[dict[str, Any]], opts: ReportOptions) -> tuple[list[F], Any]:
    tactical_mode = opts.camera_type == "tactical_cam" or meta.get("mode") == "tactical_cam"
    res = _phase_analysis(meta, raw, tactical_mode)
    us, them = opts.team, ("away" if opts.team == "home" else "home")
    dirs = _attack_dirs(meta, us)
    t_index = {round(float(t), 4): i for i, t in enumerate(res.t)}
    out: list[F] = []
    for fr in raw:
        t = float(fr["t"])
        per = int(fr.get("period") or _period_of(meta, t))
        d = dirs.get(per, "ltr")
        tactical = tactical_mode or fr.get("shot_type") == "MAIN_WIDE"
        f = F(t=t, period=per, tactical=tactical, ball=None)
        i = t_index.get(round(t, 4))
        bxy = res.ball_xy[i] if i is not None else None
        if bxy is not None and not np.isnan(bxy[0]):
            bx, by = to_team_m(float(bxy[0]), float(bxy[1]), d)
            f.ball = (clamp_pct(pct(bx, by)[0]), clamp_pct(pct(bx, by)[1]))
        elif fr.get("ball"):
            bx, by = to_team_m(fr["ball"]["x"], fr["ball"]["y"], d)
            f.ball = (clamp_pct(pct(bx, by)[0]), clamp_pct(pct(bx, by)[1]))
        for p in fr.get("players") or []:
            if p.get("team") not in ("home", "away"):
                continue
            xm, ym = to_team_m(float(p["x"]), float(p["y"]), d)
            x, y = pct(xm, ym)
            slot = p.get("position") or ("GK" if p.get("role") == "GK" else "")
            item = {"id": str(p["id"]), "slot": slot, "x": clamp_pct(x), "y": clamp_pct(y), "status": p.get("status", "observed")}
            (f.us if p["team"] == us else f.them).append(item)
            if item["status"] == "observed":
                f.n_observed += 1
        if i is not None:
            f.tag = PHASE_TAG.get(res.phases[us][i], "dead")
            cid = res.ball_carrier_id[i]
            if cid and cid.startswith(us + "#"):
                f.carrier = cid.split("#", 1)[1]
        if not tactical:
            f.tag = "dead"
        f.third = third_of(f.ball[0]) if f.ball else None
        out.append(f)
    _tag_set_pieces(out)
    _fill_slots(out)
    return out, res


def _tag_set_pieces(frames: list[F], min_dead_sec: float = 2.0, window_sec: float = 10.0) -> None:
    """Restarts after a dead ball near a goal taken by the attacking side: our restart in the final third or the
    opponent's restart in our first third (corners, free kicks, long throws). Goal kicks are restarts by the
    defending side in its own third, so they stay build-up / pressing episodes."""
    i, n = 0, len(frames)
    while i < n:
        if frames[i].tag != "dead":
            i += 1
            continue
        j = i
        while j < n and frames[j].tag == "dead":
            j += 1
        # who has the ball in the first 3 s after the restart (majority, so a stale owner frame does not decide)
        after = [frames[k].tag for k in range(j, n) if frames[k].t - frames[j].t <= 3.0 and frames[k].tag != "dead"] if j < n else []
        n_ours = sum(1 for g in after if g in ("in_poss", "trans_d2a"))
        owner = None if not after else ("in_poss" if n_ours * 2 > len(after) else "out_poss")
        ours = owner == "in_poss"
        attacking_restart = (frames[j].third == "final" and ours) or (frames[j].third == "first" and owner is not None and not ours) if j < n else False
        if j < n and frames[j - 1].t - frames[i].t >= min_dead_sec and attacking_restart:
            t0 = frames[j].t
            k = j
            while k < n and frames[k].t - t0 <= window_sec:
                frames[k].set_piece = True
                k += 1
        i = j


def _fill_slots(frames: list[F]) -> None:
    """Players without a formation position get one from their average place (nearest formation slots)."""
    acc: dict[str, list[tuple[float, float]]] = {}
    for f in frames:
        for p in f.us:
            if not p["slot"] and p["status"] == "observed":
                acc.setdefault(p["id"], []).append((p["x"], p["y"]))
    if not acc:
        return
    ids = [k for k, v in acc.items() if len(v) >= 3]
    if len(ids) >= 6:
        pts = np.array([np.mean(acc[k], axis=0) for k in ids])
        m = match_formation(np.c_[pts[:, 0] * PITCH_L / 100, pts[:, 1] * PITCH_W / 100])
        names = dict(zip(ids, m.slots)) if m else {}
    else:
        names = {}
    for f in frames:
        for p in f.us:
            if not p["slot"]:
                p["slot"] = names.get(p["id"]) or f"#{p['id']}"


# ------------------------------------------------------------------------------------------------
def _group(slot: str) -> str:
    return (_POS.get(slot) or {}).get("group", "MID")


def _shape_predicates(frames: list[F]) -> dict[str, Callable[[F], bool]]:
    return {
        "in_possession_all": lambda f: f.tag == "in_poss",
        "out_of_possession_all": lambda f: f.tag == "out_poss",
        "rest_defense": lambda f: f.tag == "in_poss" and f.ball is not None and f.ball[0] >= 50,
        "rest_attack": lambda f: f.tag == "out_poss" and f.ball is not None and f.ball[0] < 50,
        "first_third_all": lambda f: f.tag != "dead" and f.third == "first",
        "middle_third_all": lambda f: f.tag != "dead" and f.third == "middle",
        "final_third_all": lambda f: f.tag != "dead" and f.third == "final",
        "in_poss_first_third": lambda f: f.tag == "in_poss" and f.third == "first",
        "in_poss_middle_third": lambda f: f.tag == "in_poss" and f.third == "middle",
        "in_poss_final_third": lambda f: f.tag == "in_poss" and f.third == "final",
        "out_poss_final_third_high": lambda f: f.tag == "out_poss" and f.third == "final",
        "out_poss_middle_third_mid": lambda f: f.tag == "out_poss" and f.third == "middle",
        "out_poss_first_third_low": lambda f: f.tag == "out_poss" and f.third == "first",
    }


def _shape(frames: list[F], pred: Callable[[F], bool], key: str, min_players: int) -> tuple[dict[str, Any], dict[str, Any]]:
    sel = [f for f in frames if f.tactical and not f.set_piece and pred(f) and f.n_observed >= min_players]
    sums: dict[str, list[float]] = {}
    ball_x = [f.ball[0] for f in sel if f.ball]
    for f in sel:
        for p in f.us:
            # GK and players the tracker could not place in a formation slot ("#id") stay out of the averages
            if p["status"] != "observed" or p["slot"] == "GK" or p["slot"].startswith("#"):
                continue
            s = sums.setdefault(p["slot"], [0.0, 0.0, 0.0])
            s[0] += p["x"]
            s[1] += p["y"]
            s[2] += 1
    n = len(sel)
    min_count = max(3, int(0.05 * n))
    players = []
    for slot, (sx, sy, c) in sums.items():
        if c < min_count:
            continue
        x, y = sx / c, sy / c
        players.append({"slot": slot, "x": round(x, 1), "y": round(y, 1), "channel": channel_of(y), "observed_ratio": round(min(1.0, c / max(1, n)), 2)})
    bx = float(np.mean(ball_x)) if ball_x else None
    if key == "rest_defense" and bx is not None:
        players = [p for p in players if p["x"] <= bx - 5]
    if key == "rest_attack" and bx is not None:
        players = [p for p in players if p["x"] >= bx + 5]
    players.sort(key=lambda p: (p["x"], p["y"]))
    m = match_formation([(p["x"] * PITCH_L / 100, p["y"] * PITCH_W / 100) for p in players]) if key not in ("rest_defense", "rest_attack") else None
    if m:
        name = m.name
    elif key == "rest_defense":
        name = f"레스트 디펜스 {len(players)}명"
    elif key == "rest_attack":
        name = f"역습 대기 {len(players)}명"
    else:
        name = ""
    entry: dict[str, Any] = {"closest_formation": name, "detail_positioning_text": "", "sample_frames": n, "players": players}
    if m:
        entry["formation_distance_m"] = m.distance_m
    facts = _shape_facts(players, m, bx)
    return entry, facts


def _shape_facts(players: list[dict[str, Any]], m, ball_x: float | None) -> dict[str, Any]:
    if not players:
        return {"note": "표본 부족"}
    lines: dict[str, list[dict[str, Any]]] = {"DEF": [], "MID": [], "FWD": []}
    for p in players:
        lines.setdefault(_group(p["slot"]), []).append(p)
    m_of = lambda v: round(v * PITCH_L / 100, 1)  # noqa: E731
    left = [p for p in players if p["y"] < 50]
    right = [p for p in players if p["y"] >= 50]
    facts: dict[str, Any] = {
        "channel_counts": {c: sum(1 for p in players if p["channel"] == c) for c in CHANNELS},
        "line_height_m": {g: m_of(np.mean([p["x"] for p in v])) for g, v in lines.items() if v},
        "width_m": round((max(p["y"] for p in players) - min(p["y"] for p in players)) * PITCH_W / 100, 1),
        "depth_m": m_of(max(p["x"] for p in players) - min(p["x"] for p in players)),
        "left_vs_right_height_m": round(m_of(np.mean([p["x"] for p in left])) - m_of(np.mean([p["x"] for p in right])), 1) if left and right else None,
        "highest_slot": max(players, key=lambda p: p["x"])["slot"],
        "deepest_slot": min(players, key=lambda p: p["x"])["slot"],
    }
    if ball_x is not None:
        facts["mean_ball_x_pct"] = round(ball_x, 1)
    if m:
        facts["formation_ranking"] = m.ranking[:3]
    return facts


# ------------------------------------------------------------------------------------------------
def _layer1(frames: list[F], res, opts: ReportOptions, shapes_facts: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    tac = [f for f in frames if f.tactical]
    out_poss = [f for f in tac if f.tag == "out_poss"]
    in_poss = [f for f in tac if f.tag == "in_poss"]

    def obs(f: F) -> list[dict[str, Any]]:
        return [p for p in f.us if p["status"] == "observed" and p["slot"] != "GK"]

    def_line = [np.mean([p["x"] for p in obs(f) if _group(p["slot"]) == "DEF"]) for f in out_poss if any(_group(p["slot"]) == "DEF" for p in obs(f))]
    comp = [max(p["x"] for p in obs(f)) - min(p["x"] for p in obs(f)) for f in out_poss if len(obs(f)) >= 7]
    width = [max(p["y"] for p in obs(f)) - min(p["y"] for p in obs(f)) for f in in_poss if len(obs(f)) >= 7]
    ch = {c: 0 for c in CHANNELS}
    for f in in_poss:
        if f.ball:
            ch[channel_of(f.ball[1])] += 1
    tot = max(1, sum(ch.values()))
    line_m = float(np.mean(def_line)) * PITCH_L / 100 if def_line else 0.0

    ours = sum(1 for f in tac if f.tag in ("in_poss", "trans_d2a"))
    theirs = sum(1 for f in tac if f.tag in ("out_poss", "trans_a2d"))
    poss = ours / max(1, ours + theirs)
    seqs = [s for s in res.sequences.get(opts.team, []) if s["phase"] == "in_possession"]
    seq_len = float(np.mean([s["t_end"] - s["t_start"] for s in seqs])) if seqs else 0.0
    cc = float(np.clip((poss - 0.5) * 200 * 0.6 + (seq_len - 8.0) / 8.0 * 100 * 0.4, -100, 100))
    hd = float(np.clip((line_m - 35.0) / 15.0 * 100, -100, 100)) if def_line else 0.0
    quad = ("통제형" if cc >= 0 else "혼돈형") + " · " + ("높은 블록" if hd >= 33 else "중간 블록" if hd >= -33 else "낮은 블록")

    hubs: dict[str, int] = {}
    for f in in_poss:
        if f.carrier:
            slot = next((p["slot"] for p in f.us if p["id"] == f.carrier), None)
            if slot and slot != "GK":
                hubs[slot] = hubs.get(slot, 0) + 1
    htot = max(1, sum(hubs.values()))
    hub_list = [
        {"slot": s, "role_label": (_POS.get(s) or {}).get("ko", s), "centrality_note": "", "involvement_pct": round(c / htot * 100, 1)}
        for s, c in sorted(hubs.items(), key=lambda kv: -kv[1])[:3]
    ]
    l1 = {
        "tactical_axes": {"control_chaos": round(cc), "high_deep": round(hd), "quadrant_label": quad},
        "block_metrics": {
            "avg_defensive_line_m": round(line_m, 1),
            "vertical_compactness_m": round(float(np.mean(comp)) * PITCH_L / 100, 1) if comp else 0.0,
            "horizontal_width_m": round(float(np.mean(width)) * PITCH_W / 100, 1) if width else 0.0,
            "channel_usage_pct": [round(ch[c] / tot * 100, 1) for c in CHANNELS],
        },
        "slot_hubs": hub_list,
        "executive_summary": ["", "", ""],
    }
    summ = res.summary.get(opts.team, {})
    facts = {
        "possession_share_pct": round(poss * 100, 1),
        "mean_attack_sequence_sec": round(seq_len, 1),
        "attack_sequences": len(seqs),
        "turnovers_won": summ.get("turnovers_won"),
        "turnovers_lost": summ.get("turnovers_lost"),
        "turnovers_won_by_zone": summ.get("won_by_zone"),
        "axes_rule": "control_chaos = 점유율·공격 시퀀스 길이 기반, high_deep = 수비 라인 높이(35m=0, ±15m=±100)",
    }
    return l1, facts


# ------------------------------------------------------------------------------------------------
_CAT_PRED: dict[str, Callable[[F], bool]] = {
    "build_up_first_third": lambda f: f.tag == "in_poss" and f.third == "first" and not f.set_piece,
    "progression_middle_third": lambda f: f.tag == "in_poss" and f.third == "middle" and not f.set_piece,
    "final_third_attack": lambda f: f.tag == "in_poss" and f.third == "final" and not f.set_piece,
    "high_press_triggers": lambda f: f.tag == "out_poss" and f.third == "final" and not f.set_piece,
    "mid_block_control": lambda f: f.tag == "out_poss" and f.third == "middle" and not f.set_piece,
    "low_block_defense": lambda f: f.tag == "out_poss" and f.third == "first" and not f.set_piece,
    "transition_a2d": lambda f: f.tag == "trans_a2d",
    "transition_d2a": lambda f: f.tag == "trans_d2a",
    "set_pieces": lambda f: f.set_piece,
}


def find_episodes(frames: list[F], cat: str, opts: ReportOptions, min_run_sec: float = 1.0, min_gap_sec: float = 6.0) -> list[tuple[int, int]]:
    """(start index, end index) of each 8-12 s episode that starts where the category's condition starts."""
    pred = _CAT_PRED[cat]
    eps: list[tuple[int, int]] = []
    n = len(frames)
    i = 0
    last_start = -1e9
    while i < n:
        if not (frames[i].tactical and pred(frames[i])):
            i += 1
            continue
        j = i
        while j < n and frames[j].tactical and pred(frames[j]):
            j += 1
        run = frames[j - 1].t - frames[i].t
        if run >= min_run_sec and frames[i].t - last_start >= min_gap_sec:
            t0 = frames[i].t - 1.0
            dur = float(np.clip(run + 3.0, opts.episode_min_sec, opts.episode_max_sec))
            a = next((k for k in range(max(0, i - 20), i + 1) if frames[k].t >= t0), i)
            b = a
            while b + 1 < n and frames[b + 1].t <= frames[a].t + dur:
                b += 1
            if frames[b].t - frames[a].t >= opts.episode_min_sec * 0.6:
                eps.append((a, b))
                last_start = frames[i].t
        i = j
    return eps


def _resample(ts: np.ndarray, vals: np.ndarray, k: int) -> np.ndarray:
    ok = ~np.isnan(vals[:, 0])
    if ok.sum() == 0:
        return np.full((k, 2), 50.0)
    grid = np.linspace(ts[0], ts[-1], k)
    return np.c_[np.interp(grid, ts[ok], vals[ok, 0]), np.interp(grid, ts[ok], vals[ok, 1])]


def episode_features(frames: list[F], ep: tuple[int, int]) -> np.ndarray:
    seg = frames[ep[0] : ep[1] + 1]
    ts = np.array([f.t for f in seg])
    ball = np.array([f.ball if f.ball else (np.nan, np.nan) for f in seg], dtype=float)
    cen = np.array([np.mean([[p["x"], p["y"]] for p in f.us if p["status"] == "observed"], axis=0) if any(p["status"] == "observed" for p in f.us) else (np.nan, np.nan) for f in seg], dtype=float)
    if np.isnan(ball[:, 0]).all():
        ball = cen
    return np.r_[_resample(ts, ball, 8).ravel(), _resample(ts, cen, 4).ravel() * 0.5]


def cluster_episodes(feats: np.ndarray, max_k: int = 4) -> np.ndarray:
    n = len(feats)
    if n < 3:
        return np.zeros(n, dtype=int)
    from sklearn.cluster import KMeans

    k = int(min(max_k, max(1, n // 3)))
    if k == 1:
        return np.zeros(n, dtype=int)
    x = (feats - feats.mean(axis=0)) / (feats.std(axis=0) + 1e-6)
    return KMeans(n_clusters=k, n_init=10, random_state=0).fit_predict(x)


def _unique_ids(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: dict[str, int] = {}
    out = []
    for p in items:
        base = p["slot"] or f"#{p['id']}"
        seen[base] = seen.get(base, 0) + 1
        pid = base if seen[base] == 1 else f"{base}{seen[base]}"
        out.append({"id": pid, "x": round(p["x"], 1), "y": round(p["y"], 1), "status": p["status"]})
    return out


def episode_animation(frames: list[F], ep: tuple[int, int], fps: float, cat: str) -> tuple[dict[str, Any], dict[str, Any]]:
    seg = frames[ep[0] : ep[1] + 1]
    t0 = seg[0].t
    dur = round(seg[-1].t - t0, 2)
    ticks = np.arange(0.0, dur + 1e-6, 1.0 / fps)
    out_frames = []
    j = 0
    for tk in ticks:
        while j + 1 < len(seg) and abs(seg[j + 1].t - t0 - tk) <= abs(seg[j].t - t0 - tk):
            j += 1
        f = seg[j]
        out_frames.append({
            "t": round(float(tk), 2),
            "ball": [round(f.ball[0], 1), round(f.ball[1], 1)] if f.ball else None,
            "home": _unique_ids(f.us),
            "away": _unique_ids(f.them),
        })
    anns: list[dict[str, Any]] = []
    # passes: our ball carrier changes
    prev = None
    for f in seg:
        if f.carrier and prev and f.carrier != prev[0] and prev[1] and f.ball:
            anns.append({"from_t": round(prev[2] - t0, 2), "to_t": round(f.t - t0 + 1.0, 2), "type": "pass",
                         "coords": [[round(prev[1][0], 1), round(prev[1][1], 1)], [round(f.ball[0], 1), round(f.ball[1], 1)]]})
        if f.carrier:
            prev = (f.carrier, f.ball, f.t)
    # the longest forward run of an observed player who is not on the ball
    first = {p["id"]: p for p in seg[0].us if p["status"] == "observed"}
    last = {p["id"]: p for p in seg[-1].us if p["status"] == "observed"}
    mid = {p["id"]: p for p in seg[len(seg) // 2].us}
    best = None
    for pid, a in first.items():
        b = last.get(pid)
        if b is None or pid in {f.carrier for f in seg}:
            continue
        dx = b["x"] - a["x"]
        if dx >= 8 and (best is None or dx > best[0]):
            best = (dx, a, mid.get(pid, b), b)
    if best:
        _, a, m_, b = best
        anns.append({"from_t": 0.0, "to_t": dur, "type": "run", "coords": [[round(a["x"], 1), round(a["y"], 1)], [round(m_["x"], 1), round(m_["y"], 1)], [round(b["x"], 1), round(b["y"], 1)]], "label": f"{a['slot']} 침투"})
    # pressure: the moment our 3 nearest players are closest to the ball
    if cat in ("high_press_triggers", "mid_block_control", "low_block_defense", "transition_a2d"):
        best_p = None
        for f in seg:
            if not f.ball:
                continue
            near = sorted((p for p in f.us if p["status"] == "observed"), key=lambda p: math.hypot(p["x"] - f.ball[0], p["y"] - f.ball[1]))[:3]
            if len(near) < 3:
                continue
            d = float(np.mean([math.hypot(p["x"] - f.ball[0], p["y"] - f.ball[1]) for p in near]))
            if best_p is None or d < best_p[0]:
                best_p = (d, f, near)
        if best_p:
            _, f, near = best_p
            pts = [[round(p["x"], 1), round(p["y"], 1)] for p in near] + [[round(f.ball[0], 1), round(f.ball[1], 1)]]
            cx, cy = np.mean([p[0] for p in pts]), np.mean([p[1] for p in pts])
            pts.sort(key=lambda p: math.atan2(p[1] - cy, p[0] - cx))
            anns.append({"from_t": round(max(0.0, f.t - t0 - 1.0), 2), "to_t": round(min(dur, f.t - t0 + 2.0), 2), "type": "press_zone", "coords": pts, "label": "압박 구역"})
    balls = [f.ball for f in seg if f.ball]
    facts = {
        "start": fmt_mmss(t0),
        "duration_sec": dur,
        "ball_start_pct": [round(balls[0][0], 1), round(balls[0][1], 1)] if balls else None,
        "ball_end_pct": [round(balls[-1][0], 1), round(balls[-1][1], 1)] if balls else None,
        "ball_channels": [channel_of(b[1]) for b in balls[:: max(1, len(balls) // 6)]],
        "passes": sum(1 for a in anns if a["type"] == "pass"),
        "observed_share": round(float(np.mean([np.mean([p["status"] == "observed" for p in f.us]) if f.us else 0 for f in seg])), 2),
    }
    return {"fps": fps, "duration_sec": dur, "frames": out_frames, "annotations": anns}, facts


def _layer3(frames: list[F], opts: ReportOptions) -> tuple[dict[str, Any], dict[str, Any]]:
    out: dict[str, Any] = {}
    facts: dict[str, Any] = {}
    for cat in PATTERN_KEYS:
        eps = find_episodes(frames, cat, opts)
        out[cat] = []
        facts[cat] = {"episodes": len(eps), "patterns": []}
        if not eps:
            continue
        feats = np.array([episode_features(frames, e) for e in eps])
        labels = cluster_episodes(feats)
        sizes = sorted(((int((labels == c).sum()), c) for c in set(labels.tolist())), reverse=True)
        for rank, (size, c) in enumerate(sizes[: opts.n_patterns]):
            if size < 2 and len(eps) >= 3:
                continue
            idx = np.nonzero(labels == c)[0]
            centre = feats[idx].mean(axis=0)
            rep = int(idx[np.argmin(((feats[idx] - centre) ** 2).sum(axis=1))])
            anim, ef = episode_animation(frames, eps[rep], opts.anim_fps, cat)
            dom = max(set(ef["ball_channels"]), key=ef["ball_channels"].count) if ef["ball_channels"] else "C"
            pid = f"{cat}_{rank + 1}"
            pat: dict[str, Any] = {
                "id": pid,
                "title": f"{CHANNEL_KO[dom]} 중심 {PATTERN_KO[cat]}",
                "frequency_count": size,
                "frequency_pct": round(size / len(eps) * 100, 1),
                "tactical_description": "",
                "timestamps": [fmt_mmss(frames[eps[k][0]].t + 1.0) for k in sorted(idx.tolist())],
                "animation": anim,
            }
            if opts.keyframe_grabber:
                mid_t = (frames[eps[rep][0]].t + frames[eps[rep][1]].t) / 2
                img = opts.keyframe_grabber(mid_t, pid)
                if img:
                    pat["keyframe_image"] = img
            out[cat].append(pat)
            facts[cat]["patterns"].append({"id": pid, "dominant_channel": dom, **ef})
    return out, facts


# ------------------------------------------------------------------------------------------------
def _polygon_area(poly: list[list[float]] | None) -> float | None:
    if not poly or len(poly) < 3:
        return None
    x = np.array([p[0] for p in poly])
    y = np.array([p[1] for p in poly])
    return float(0.5 * abs(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1))))


def quality_facts(raw_frames: list[dict[str, Any]], tactical_mode: bool) -> dict[str, Any]:
    """How far the pitch coordinates can be trusted. A wide TV shot covers roughly 1,500-4,000 m2 of the pitch;
    a much smaller field of view or a low camera-model confidence means the positions (and so the report) are off."""
    wide = [f for f in raw_frames if tactical_mode or f.get("shot_type") == "MAIN_WIDE"]
    hc = [float(f.get("homography_confidence") or 0) for f in wide]
    areas = [a for a in (_polygon_area(f.get("fov_polygon")) for f in wide) if a]
    q: dict[str, Any] = {
        "wide_frames": len(wide),
        "homography_confidence_median": round(float(np.median(hc)), 2) if hc else None,
        "fov_area_m2_median": round(float(np.median(areas))) if areas else None,
        "warnings": [],
    }
    if hc and np.median(hc) < 0.5:
        q["warnings"].append("경기장 좌표 정합 신뢰도가 낮아요 (중앙값 < 0.5). 위치·포메이션 해석은 참고용입니다.")
    if areas and np.median(areas) < 1000 and not tactical_mode:
        q["warnings"].append(f"카메라 시야가 경기장의 일부(약 {round(float(np.median(areas)))} m2)로만 계산됐어요. 카메라 정합이 실패했을 수 있으니 평균 배치·라인 높이를 그대로 믿지 마세요.")
    return q


def build_raw_analysis(meta: dict[str, Any], raw_frames: list[dict[str, Any]], opts: ReportOptions) -> dict[str, Any]:
    frames, res = build_frames(meta, raw_frames, opts)
    tactical_mode = opts.camera_type == "tactical_cam"
    min_players = opts.min_players if opts.min_players is not None else (0 if tactical_mode else 16)
    preds = _shape_predicates(frames)
    shapes: dict[str, Any] = {}
    shape_facts: dict[str, Any] = {}
    for k in SHAPE_KEYS:
        shapes[k], shape_facts[k] = _shape(frames, preds[k], k, min_players)
    l1, l1_facts = _layer1(frames, res, opts, shape_facts)
    l3, l3_facts = _layer3(frames, opts)
    tac = [f for f in frames if f.tactical]
    dt = float(np.median(np.diff([f.t for f in frames]))) if len(frames) > 1 else 1.0 / opts.anim_fps
    teams = meta.get("teams") or {}
    them = "away" if opts.team == "home" else "home"
    meta_out: dict[str, Any] = {
        "team_name": opts.team_name,
        "opponent": opts.opponent,
        "video_source": opts.video_source,
        "camera_type": opts.camera_type,
        "analyzed_minutes": round(len(tac) * dt / 60.0, 1),
        "avg_observed_players": round(float(np.mean([f.n_observed for f in tac])) if tac else 0.0, 1),
    }
    tc = opts.team_color or (teams.get(opts.team) or {}).get("color")
    oc = opts.opponent_color or (teams.get(them) or {}).get("color")
    if tc and len(tc) == 7:
        meta_out["team_color"] = tc
    if oc and len(oc) == 7:
        meta_out["opponent_color"] = oc
    quality = quality_facts(raw_frames, tactical_mode)
    notes = []
    if not tactical_mode:
        notes.append(f"중계화면 기준. 평균 배치는 화면에 선수 {min_players}명 이상 보인 프레임만 집계했고, 화면 밖 선수는 애니메이션에서 추정 위치(반투명 점선)로 표시합니다.")
    notes.extend(quality["warnings"])
    if notes:
        meta_out["notes"] = " ".join(notes)
    return {
        "schema": "tactix.raw/1",
        "generated_by": "scripts/analyze_local.py",
        "meta": meta_out,
        "layer1_identity": l1,
        "layer2_avg_shapes": shapes,
        "layer3_patterns": l3,
        "analysis_facts": {
            "coordinate_frame": "0..100, x = 우리 골라인(0) → 상대 골라인(100), y = 공격 방향 기준 왼쪽(0) → 오른쪽(100) 터치라인",
            "frames_total": len(frames),
            "frames_tactical": len(tac),
            "min_players_for_shapes": min_players,
            "quality": quality,
            "phase_frames": {tag: sum(1 for f in tac if f.tag == tag) for tag in ("in_poss", "out_poss", "trans_a2d", "trans_d2a", "dead")},
            "set_piece_frames": sum(1 for f in frames if f.set_piece),
            "identity": l1_facts,
            "shapes": shape_facts,
            "patterns": l3_facts,
        },
    }
