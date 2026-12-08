"""TacticalPhaseAnalyzer: ball ownership, turnovers, the four phases of play and sequences (TactiX v3).

All thresholds come from PHASE_CONFIG (metres, seconds), so results do not depend on the sample rate.

Ownership, per frame
    raw state     nearest players to the (smoothed) ball:
                  * both teams within 2.5 m and less than 0.8 m apart -> "contested"
                  * nearest player within 2.2 m                      -> that team ("home" / "away")
                  * both teams beyond 2.5 m and ball slower than 3 m/s -> "loose"
                  * otherwise the ball is travelling (pass, shot, clearance) -> "flight"
                  * ball hidden < 3 s during play                     -> "unknown" (owner carries on)
                  * ball outside the lines, off a wide shot, missing or still >= 3 s -> "dead"
    touch         ball speed changes by >= 4 m/s or direction by >= 35 deg with a player within 2.5 m
    confirmed     a team takes ownership after 0.35 s of control or a touch. It keeps it through
                  passes (flight / contested / loose) while its own touches are <= 2.5 s apart. The
                  other team takes over (turnover) after 0.5 s of control or touches by 2 different
                  players. Ownership ends at a dead ball; a restart is not counted as a turnover.

Phases, per team (FSM)
    in_possession          own ball
    attacking_transition   from a regain until the first of: 5 s, ball in the opponent box
                           (x >= 88.5 in team coordinates) or the attack slows down (over 2 s the ball
                           advanced < 3 m and moves < 2.5 m/s). advance >= 15 m marks a forward counter.
    out_of_possession      opponent ball
    defensive_transition   from a loss until 5 s or until >= 7 players are back behind the ball
                           (x <= ball x + 3 m in team coordinates)
    dead_ball              ball not in play

Sequences: runs of one phase, same-phase runs <= 1.5 s apart merged, runs < 3 s dropped,
labelled "MM:SS-MM:SS_공격장면N".
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from app.analytics.phase_config import phase_config

PHASES = ("in_possession", "defensive_transition", "out_of_possession", "attacking_transition", "dead_ball")
PHASE_LABEL_KO = {
    "in_possession": "공격장면",
    "out_of_possession": "수비장면",
    "attacking_transition": "공격전환",
    "defensive_transition": "수비전환",
}
OTHER = {"home": "away", "away": "home"}


def zone_of(x_team: float) -> str:
    """Low 0-35 m / Mid 35-70 m / High 70-105 m from the team's own goal."""
    if x_team < 35.0:
        return "low"
    if x_team < 70.0:
        return "mid"
    return "high"


def fmt_mmss(t: float) -> str:
    t = max(0.0, t)
    return f"{int(t // 60):02d}:{int(t % 60):02d}"


@dataclass
class PhaseResult:
    t: np.ndarray
    raw_state: list[str]
    confirmed_owner: list[str | None]
    ball_carrier_id: list[str | None]
    phases: dict[str, list[str]]
    turnovers: dict[str, list[dict[str, Any]]]
    sequences: dict[str, list[dict[str, Any]]]
    ball_xy: np.ndarray  # (n, 2) smoothed, NaN when unknown
    ball_speed: np.ndarray
    in_play: np.ndarray
    summary: dict[str, Any] = field(default_factory=dict)


def _savgol_segments(arr: np.ndarray, valid: np.ndarray, win: int) -> np.ndarray:
    """Savitzky-Golay (order 2) on each contiguous valid run; short runs are left as they are."""
    out = arr.copy()
    if win < 5:
        return out
    from scipy.signal import savgol_filter

    i, n = 0, len(arr)
    while i < n:
        if not valid[i]:
            i += 1
            continue
        j = i
        while j < n and valid[j]:
            j += 1
        if j - i >= win:
            out[i:j] = savgol_filter(arr[i:j], win, 2, axis=0)
        i = j
    return out


def _interp_short_gaps(t: np.ndarray, xy: np.ndarray, max_gap: float) -> np.ndarray:
    out = xy.copy()
    ok = ~np.isnan(xy[:, 0])
    idx = np.nonzero(ok)[0]
    for a, b in zip(idx[:-1], idx[1:]):
        if b - a > 1 and t[b] - t[a] <= max_gap + 1e-6:
            w = (t[a + 1 : b] - t[a]) / (t[b] - t[a])
            out[a + 1 : b] = xy[a] + (xy[b] - xy[a]) * w[:, None]
    return out


class TacticalPhaseAnalyzer:
    def __init__(self, cfg: dict[str, Any] | None = None) -> None:
        self.c = phase_config(cfg)

    # ------------------------------------------------------------------------------------------
    def analyze(
        self,
        tracks_df: pd.DataFrame,
        frames_df: pd.DataFrame,
        home_dirs: dict[int, str] | None = None,
    ) -> PhaseResult:
        c = self.c
        home_dirs = home_dirs or {1: "ltr"}
        fm = frames_df.sort_values("t").reset_index(drop=True) if not frames_df.empty else pd.DataFrame({"t": sorted(tracks_df["t"].unique())})
        t = fm["t"].to_numpy(dtype=np.float64)
        n = len(t)
        tactical = fm["is_tactical_shot"].fillna(True).astype(bool).to_numpy() if "is_tactical_shot" in fm.columns else np.ones(n, bool)
        period_of_t = np.ones(n, dtype=int)
        if "period" in tracks_df.columns and not tracks_df.empty:
            pm = tracks_df.groupby("t")["period"].first()
            period_of_t = np.array([int(pm.get(tt, 1)) for tt in t])
        dt_med = float(np.median(np.diff(t))) if n > 1 else 0.1
        t_index = {round(float(tt), 4): i for i, tt in enumerate(t)}

        # ---- ball: gate, interpolate, smooth, velocity -------------------------------------
        ball = np.full((n, 2), np.nan)
        b = tracks_df[tracks_df["cls"] == "ball"] if not tracks_df.empty else tracks_df
        for row in b[["t", "x", "y"]].itertuples(index=False):
            i = t_index.get(round(float(row.t), 4))
            if i is not None:
                ball[i] = (row.x, row.y)
        ball[~tactical] = np.nan
        ball = self._speed_gate(t, ball)
        ball = _interp_short_gaps(t, ball, c["ball_interp_max_gap_sec"])
        valid = ~np.isnan(ball[:, 0])
        win = int(round(c["smooth_window_sec"] / max(dt_med, 1e-3))) | 1
        ball = _savgol_segments(ball, valid, max(win, 5) if win >= 5 else 0)
        vel = self._velocity(t, ball, valid)
        speed = np.hypot(vel[:, 0], vel[:, 1])

        # ---- players per frame ---------------------------------------------------------------
        players = tracks_df[tracks_df["cls"].isin(["player", "goalkeeper"]) & tracks_df["team"].isin(["home", "away"])] if not tracks_df.empty else tracks_df
        per_frame: list[dict[str, list[tuple[str, float, float, bool]]]] = [{"home": [], "away": []} for _ in range(n)]
        for row in players[["t", "team", "track_id", "x", "y", "cls"]].itertuples(index=False):
            i = t_index.get(round(float(row.t), 4))
            if i is not None:
                per_frame[i][row.team].append((f"{row.team}#{int(row.track_id)}", float(row.x), float(row.y), row.cls == "goalkeeper"))

        # ---- dead ball -----------------------------------------------------------------------
        m = c["inplay_margin_m"]
        L, W = c["pitch_length_m"], c["pitch_width_m"]
        inside = valid & (ball[:, 0] >= -m) & (ball[:, 0] <= L + m) & (ball[:, 1] >= -m) & (ball[:, 1] <= W + m)
        in_play = inside & tactical
        # A ball hidden behind players for a moment is still in play: missing runs on a wide shot that
        # follow play and last < deadball_duration_sec keep the previous state ("unknown").
        i = 0
        while i < n:
            if valid[i] or not tactical[i]:
                i += 1
                continue
            j = i
            while j < n and not valid[j] and tactical[j]:
                j += 1
            if i > 0 and in_play[i - 1] and (t[j - 1] - t[i]) < c["deadball_duration_sec"]:
                in_play[i:j] = True
            i = j
        # last known ball position, for zones and phase rules while the ball is hidden
        ball_ff = ball.copy()
        for k in range(1, n):
            if np.isnan(ball_ff[k, 0]):
                ball_ff[k] = ball_ff[k - 1]
        slow = valid & (speed <= c["deadball_speed_mps"])
        i = 0
        while i < n:
            if not slow[i]:
                i += 1
                continue
            j = i
            while j < n and slow[j]:
                j += 1
            if t[j - 1] - t[i] >= c["deadball_duration_sec"]:
                in_play[i:j] = False
            i = j

        # ---- raw state + touches ------------------------------------------------------------
        raw: list[str] = []
        nearest: list[tuple[str | None, str | None]] = []  # (team, player key) of the nearest player overall
        touch: list[tuple[str, str] | None] = []
        prev_v = None
        for k in range(n):
            if not in_play[k]:
                raw.append("dead")
                nearest.append((None, None))
                touch.append(None)
                prev_v = None
                continue
            if not valid[k]:
                raw.append("unknown")
                nearest.append((None, None))
                touch.append(None)
                prev_v = None
                continue
            bx, by = ball[k]
            best: dict[str, tuple[float, str | None]] = {}
            for tm in ("home", "away"):
                ps = per_frame[k][tm]
                if ps:
                    d = [math.hypot(px - bx, py - by) for _, px, py, _ in ps]
                    j = int(np.argmin(d))
                    best[tm] = (d[j], ps[j][0])
                else:
                    best[tm] = (math.inf, None)
            dh, da = best["home"][0], best["away"][0]
            near_team = "home" if dh <= da else "away"
            near_d, near_key = best[near_team]
            if dh <= c["contested_radius_m"] and da <= c["contested_radius_m"] and abs(dh - da) < c["contested_diff_m"]:
                state = "contested"
            elif near_d <= c["control_radius_m"]:
                state = near_team
            elif dh > c["contested_radius_m"] and da > c["contested_radius_m"] and speed[k] < c["loose_ball_max_speed_mps"]:
                state = "loose"
            else:
                state = "flight"
            raw.append(state)
            nearest.append((near_team if near_d <= c["contested_radius_m"] else None, near_key if near_d <= c["contested_radius_m"] else None))
            tv = None
            v = vel[k]
            if prev_v is not None and near_d <= c["contested_radius_m"]:
                dv = float(np.hypot(*(v - prev_v)))
                n1, n2 = float(np.hypot(*prev_v)), float(np.hypot(*v))
                ang = 0.0
                if n1 > 1.0 and n2 > 1.0:
                    ang = math.degrees(math.acos(float(np.clip(np.dot(v, prev_v) / (n1 * n2), -1, 1))))
                if dv >= c["touch_dv_mps"] or ang >= c["touch_angle_deg"]:
                    tv = (near_team, near_key)
            touch.append(tv)
            prev_v = v

        owner, carrier, turnovers_raw = self._confirm_ownership(t, raw, nearest, touch, ball)

        # ---- phases per team ---------------------------------------------------------------
        phases: dict[str, list[str]] = {}
        turnovers: dict[str, list[dict[str, Any]]] = {"home": [], "away": []}
        for tm in ("home", "away"):
            flip = np.array([(home_dirs.get(int(p), "ltr") == "rtl") == (tm == "home") for p in period_of_t])
            bxt = np.where(flip, L - ball_ff[:, 0], ball_ff[:, 0])
            byt = np.where(flip, W - ball_ff[:, 1], ball_ff[:, 1])

            def team_x(k: int, x: float) -> float:
                return L - x if flip[k] else x

            phases[tm] = self._phase_fsm(tm, t, in_play, owner, bxt, speed, per_frame, team_x)
            for ev in turnovers_raw:
                k = ev["i"]
                kind = "won" if ev["to"] == tm else "lost"
                turnovers[tm].append({
                    "t": round(float(t[k]), 2),
                    "kind": kind,
                    "x": round(float(ball_ff[k, 0]), 2),
                    "y": round(float(ball_ff[k, 1]), 2),
                    "x_team": round(float(bxt[k]), 2),
                    "y_team": round(float(byt[k]), 2),
                    "zone": zone_of(float(bxt[k])),
                    "by": ev.get("by") if kind == "won" else ev.get("from_key"),
                })

        sequences = {tm: self._sequences(t, phases[tm], tm) for tm in ("home", "away")}
        res = PhaseResult(
            t=t,
            raw_state=raw,
            confirmed_owner=owner,
            ball_carrier_id=carrier,
            phases=phases,
            turnovers=turnovers,
            sequences=sequences,
            ball_xy=ball,
            ball_speed=speed,
            in_play=in_play,
        )
        res.summary = self._summary(res, dt_med)
        return res

    # ------------------------------------------------------------------------------------------
    def _speed_gate(self, t: np.ndarray, ball: np.ndarray) -> np.ndarray:
        """Drop detections that would need the ball to move faster than 38 m/s."""
        out = ball.copy()
        last = None
        for i in range(len(t)):
            if np.isnan(out[i, 0]):
                continue
            if last is not None:
                dt = max(1e-3, t[i] - t[last])
                if float(np.hypot(*(out[i] - out[last]))) / dt > self.c["ball_max_valid_speed_mps"]:
                    out[i] = np.nan
                    continue
            last = i
        return out

    def _velocity(self, t: np.ndarray, xy: np.ndarray, valid: np.ndarray) -> np.ndarray:
        """Central difference over ~velocity_dt_sec, within valid runs."""
        n = len(t)
        v = np.zeros((n, 2))
        # at low sample rates take at least the neighbouring samples
        dt = float(np.median(np.diff(t))) if n > 1 else 0.1
        half = max(self.c["velocity_dt_sec"] / 2, dt * 1.01)
        for i in range(n):
            if not valid[i]:
                continue
            a = i
            while a > 0 and valid[a - 1] and t[i] - t[a - 1] <= half + 1e-6:
                a -= 1
            b = i
            while b < n - 1 and valid[b + 1] and t[b + 1] - t[i] <= half + 1e-6:
                b += 1
            if b > a:
                v[i] = (xy[b] - xy[a]) / (t[b] - t[a])
        return v

    def _confirm_ownership(self, t, raw, nearest, touch, ball):
        c = self.c
        n = len(t)
        owner: list[str | None] = [None] * n
        carrier: list[str | None] = [None] * n
        turnovers: list[dict[str, Any]] = []
        cur: str | None = None
        last_own_touch_t = -math.inf
        cand: str | None = None
        cand_start = 0
        cand_ctrl_since: float | None = None
        cand_touchers: set[str] = set()
        last_owner_key: str | None = None
        dead_since_owner = False

        for k in range(n):
            st = raw[k]
            if st == "dead":
                cur, cand, cand_ctrl_since = None, None, None
                cand_touchers = set()
                dead_since_owner = True
                continue
            team_ctrl = st if st in ("home", "away") else None
            tch = touch[k]
            # own control or touch keeps ownership alive
            if cur is not None and (team_ctrl == cur or (tch and tch[0] == cur)):
                last_own_touch_t = t[k]
                cand, cand_ctrl_since, cand_touchers = None, None, set()
                last_owner_key = nearest[k][1] or last_owner_key
            challenger = None
            if team_ctrl and team_ctrl != cur:
                challenger = team_ctrl
            elif tch and tch[0] and tch[0] != cur:
                challenger = tch[0]
            if challenger:
                if cand != challenger:
                    cand, cand_start, cand_ctrl_since, cand_touchers = challenger, k, None, set()
                if team_ctrl == challenger:
                    cand_ctrl_since = t[k] if cand_ctrl_since is None else cand_ctrl_since
                elif team_ctrl != challenger:
                    cand_ctrl_since = None
                if tch and tch[0] == challenger and tch[1]:
                    cand_touchers.add(tch[1])
                ctrl_time = (t[k] - cand_ctrl_since) if cand_ctrl_since is not None else 0.0
                if cur is None:
                    ok = ctrl_time >= c["ownership_confirm_sec"] or bool(cand_touchers)
                else:
                    ok = ctrl_time >= c["turnover_confirm_sec"] or len(cand_touchers) >= 2
                if ok:
                    prev = cur
                    cur = challenger
                    for j in range(cand_start, k + 1):
                        owner[j] = cur
                    if prev is not None and not dead_since_owner:
                        ki = cand_start
                        turnovers.append({"i": ki, "from": prev, "to": cur, "from_key": last_owner_key, "by": nearest[ki][1]})
                    elif prev is None and not dead_since_owner and last_owner_team_open(owner, cand_start) not in (None, cur):
                        # regained after a loose spell in open play: still a change of possession
                        turnovers.append({"i": cand_start, "from": OTHER[cur], "to": cur, "from_key": last_owner_key, "by": nearest[cand_start][1]})
                    dead_since_owner = False
                    last_own_touch_t = t[k]
                    last_owner_key = nearest[k][1]
                    cand, cand_ctrl_since, cand_touchers = None, None, set()
            elif team_ctrl is None and st != "flight":
                cand_ctrl_since = None
            # pass bridging: ownership lapses after 2.5 s without an own touch
            if cur is not None and t[k] - last_own_touch_t > c["pass_bridge_max_sec"]:
                cur = None
            owner[k] = owner[k] or cur
            if owner[k] is not None and nearest[k][0] == owner[k] and raw[k] == owner[k]:
                carrier[k] = nearest[k][1]
        return owner, carrier, turnovers

    def _phase_fsm(self, tm, t, in_play, owner, bxt, speed, per_frame, team_x) -> list[str]:
        c = self.c
        n = len(t)
        out: list[str] = []
        phase = "out_of_possession"
        since = 0.0
        start_x = 0.0
        last_owner: str | None = None
        after_dead = False
        for k in range(n):
            if not in_play[k]:
                out.append("dead_ball")
                last_owner = None
                after_dead = True
                continue
            ow = owner[k]
            if ow is not None and ow != last_owner and after_dead:
                # a restart (throw-in, goal kick, free kick) is not a transition
                phase = "in_possession" if ow == tm else "out_of_possession"
                since, start_x = t[k], float(bxt[k])
                last_owner = ow
                after_dead = False
            elif ow is not None and ow != last_owner:
                if ow == tm:
                    phase = "attacking_transition" if last_owner == OTHER[tm] or (last_owner is None and out and out[-1] in ("out_of_possession", "defensive_transition")) else "in_possession"
                else:
                    phase = "defensive_transition" if last_owner == tm or (last_owner is None and out and out[-1] in ("in_possession", "attacking_transition")) else "out_of_possession"
                since, start_x = t[k], float(bxt[k])
                last_owner = ow
            elif ow is None and last_owner is None and (not out or out[-1] == "dead_ball"):
                # restart with no owner yet: neutral until someone has the ball
                phase = "out_of_possession" if phase not in ("in_possession", "out_of_possession") else phase
            if phase == "attacking_transition":
                elapsed = t[k] - since
                ended = elapsed >= c["transition_max_sec"] or bxt[k] >= c["attack_box_x_m"]
                if not ended and elapsed >= c["attack_slowdown_window_sec"]:
                    j = k
                    while j > 0 and t[k] - t[j - 1] <= c["attack_slowdown_window_sec"]:
                        j -= 1
                    if (bxt[k] - bxt[j]) < c["attack_slowdown_dx_m"] and speed[k] < c["attack_slowdown_ball_mps"]:
                        ended = True
                if ended:
                    phase = "in_possession"
            elif phase == "defensive_transition":
                elapsed = t[k] - since
                behind = sum(1 for _, px, _, gk in per_frame[k][tm] if not gk and team_x(k, px) <= bxt[k] + c["def_recovery_behind_ball_margin_m"])
                if elapsed >= c["transition_max_sec"] or behind >= c["def_recovery_min_players"]:
                    phase = "out_of_possession"
            out.append(phase)
        return out

    def _sequences(self, t: np.ndarray, ph: list[str], tm: str) -> list[dict[str, Any]]:
        c = self.c
        runs: list[list[Any]] = []
        for k, p in enumerate(ph):
            if runs and runs[-1][0] == p:
                runs[-1][2] = k
            else:
                runs.append([p, k, k])
        # merge same-phase runs separated by a short other-phase gap
        merged: list[list[Any]] = []
        for r in runs:
            if r[0] == "dead_ball":
                merged.append(r)
                continue
            # look back past one short run of another phase
            if len(merged) >= 2 and merged[-2][0] == r[0] and merged[-1][0] != "dead_ball" and t[r[1]] - t[merged[-2][2]] <= c["sequence_merge_gap_sec"]:
                merged.pop()
                merged[-1][2] = r[2]
            else:
                merged.append(r)
        out: list[dict[str, Any]] = []
        counts: dict[str, int] = {}
        for p, a, b in merged:
            if p == "dead_ball":
                continue
            t0, t1 = float(t[a]), float(t[min(b + 1, len(t) - 1)]) if b + 1 < len(t) else float(t[b])
            if t1 - t0 < c["min_sequence_sec"]:
                continue
            counts[p] = counts.get(p, 0) + 1
            out.append({
                "id": f"{tm}-{p}-{counts[p]}",
                "phase": p,
                "t_start": round(t0, 2),
                "t_end": round(t1, 2),
                "label": f"{fmt_mmss(t0)}-{fmt_mmss(t1)}_{PHASE_LABEL_KO[p]}{counts[p]}",
            })
        return out

    def _summary(self, r: PhaseResult, dt: float) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for tm in ("home", "away"):
            secs = {p: 0.0 for p in PHASES}
            for p in r.phases[tm]:
                secs[p] += dt
            tos = r.turnovers[tm]
            won = [e for e in tos if e["kind"] == "won"]
            out[tm] = {
                "phase_sec": {k: round(v, 1) for k, v in secs.items()},
                "turnovers_won": len(won),
                "turnovers_lost": len(tos) - len(won),
                "won_by_zone": {z: sum(1 for e in won if e["zone"] == z) for z in ("low", "mid", "high")},
                "sequences": len(r.sequences[tm]),
            }
        return out


def last_owner_team_open(owner: list[str | None], before: int) -> str | None:
    for j in range(before - 1, -1, -1):
        if owner[j] is not None:
            return owner[j]
    return None


def compress_runs(t: np.ndarray, values: list[Any]) -> list[list[Any]]:
    """[[t_start, t_end, value], ...] for long timelines."""
    out: list[list[Any]] = []
    for tt, v in zip(t, values):
        if out and out[-1][2] == v:
            out[-1][1] = round(float(tt), 2)
        else:
            out.append([round(float(tt), 2), round(float(tt), 2), v])
    return out
