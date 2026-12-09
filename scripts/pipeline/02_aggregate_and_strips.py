#!/usr/bin/env python3
"""Stage 2 — multi-match aggregation, league benchmark and strip images for Claude's review.

    python scripts/pipeline/02_aggregate_and_strips.py                 # every work/match_raw_*.json
    python scripts/pipeline/02_aggregate_and_strips.py --focus-team "Tottenham"
    python scripts/pipeline/02_aggregate_and_strips.py --matches abc123 def456 --top-n 3

Reads 1..5 work/match_raw_*.json (Stage 1) and writes
  work/aggregated_raw.json   items 1-7 + coverage + strength signals (numbers only, no prose)
  work/strips/*.jpg          pattern_*, goal_*, dribble_*, duel_*, player_slot_*, team_id_check_*
  work/team_map.json         which colour cluster is the analysed team in each match (edit + rerun to fix)
and appends the matches' tempo numbers to scripts/pipeline/data/league_baseline.json.
Fast (minutes): re-run it as often as you like, Stage 1 is never repeated.
"""
from __future__ import annotations

import argparse
import math
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402

from tx_common import (CHANNELS, PHASE_KO, PHASES, PIPE_DIR, PITCH_L, PITCH_W, ROOT, THIRDS, channel_of,  # noqa: E402
                       dist_m, dump_json, load_json, log, match_formation, phi, r, require, third_of, FORMATIONS)

cv2 = require("cv2", "opencv-python-headless")
import tx_strips as S  # noqa: E402

CONTROL_M = 2.2          # ball owner radius (shared/phase_config.json control_radius_m)
TRANSITION_S = 5.0       # rest-defence / rest-attack window after a turnover
BRIDGE_S = 2.5           # keep possession through loose-ball gaps (passes)
EPISODE_S = 10.0
BASELINE = PIPE_DIR / "data" / "league_baseline.json"


# ============================================================================ team selection
def norm_name(s: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]+", "", (s or "").lower())


def choose_focus(matches, args, work: Path) -> dict:
    """Which side (HOME/AWAY) is the analysed team in each match. Priority: --focus-team, work/team_map.json,
    the team name common to all titles, else HOME of every match."""
    tmap_path = work / "team_map.json"
    saved = load_json(tmap_path) if tmap_path.exists() else {}
    names = Counter()
    for m in matches:
        p = m["meta"].get("parsed", {})
        for k in ("home", "away"):
            if p.get(k):
                names[norm_name(p[k])] += 1
    focus_name = args.focus_team or saved.get("focus_team") or ""
    if not focus_name and names:
        top, cnt = names.most_common(1)[0]
        if cnt >= max(2, len(matches)) or len(matches) == 1:
            for m in matches:
                p = m["meta"].get("parsed", {})
                for k in ("home", "away"):
                    if norm_name(p.get(k, "")) == top:
                        focus_name = p[k]
    out = {"focus_team": focus_name, "matches": {}}
    for m in matches:
        mid = m["match_id"]
        p = m["meta"].get("parsed", {})
        side, how = "HOME", "default_home"
        if mid in saved.get("matches", {}) and not args.focus_team:
            side, how = saved["matches"][mid]["side"], "team_map.json"
        elif focus_name:
            fn = norm_name(focus_name)
            if fn and fn in norm_name(p.get("away", "")) and fn not in norm_name(p.get("home", "")):
                side, how = "AWAY", "title"
            elif fn and fn in norm_name(p.get("home", "")):
                side, how = "HOME", "title"
        other = "AWAY" if side == "HOME" else "HOME"
        out["matches"][mid] = {
            "side": side, "how": how, "team_name": p.get(side.lower(), "") or focus_name or side,
            "opponent": p.get(other.lower(), "") or other,
            "focus_color": m["teams"].get(side, {}).get("color_hex"), "opponent_color": m["teams"].get(other, {}).get("color_hex"),
            "kit_cluster_mapping_confidence": m.get("team_mapping_confidence"),
            "_hint": "side = which colour cluster label (HOME/AWAY in match_raw) is the analysed team. "
                     "Check strips/team_id_check_<match>.jpg; if wrong, swap and rerun Stage 2.",
        }
    dump_json(tmap_path, out, indent=2)
    return out


# ============================================================================ per-match timeline
class Timeline:
    """MAIN_WIDE frames of one match in the analysed team's frame (attacks +x), with possession and phase."""

    def __init__(self, m: dict, side: str, min_obs: int):
        self.m = m
        self.mid = m["match_id"]
        self.side = side
        self.opp = "AWAY" if side == "HOME" else "HOME"
        self.video = m.get("video_path", "")
        self.dt = 1.0 / float(m.get("sample_fps", 3.0))
        tracks = m["tracks"]
        c2t = m.get("cluster_to_team", {})
        w0 = float(m.get("window_start_s", 0.0))
        chunk_s = float(m.get("chunk_seconds", 300))
        ids = m.get("chunk_ids", [0])
        dirs = m["attack_dir"].get(side, [1] * len(ids))
        self.rows = []
        for f in m["frames"]:
            if f.get("ty") != "MAIN_WIDE":
                continue
            ci = min(len(dirs) - 1, max(0, int((f["t"] - w0) // chunk_s)))
            flip = dirs[ci] == -1 if ci < len(dirs) else False

            def tf(x, y, flip=flip):
                return (100.0 - x, 100.0 - y) if flip else (x, y)

            F, O, FG, OG, boxes = [], [], [], [], {}
            for p in f.get("p", []):
                tr = tracks.get(str(p[0]), {})
                gk = tr.get("role") == "GK"
                if gk:
                    team = tr.get("team")
                elif len(p) > 8 and p[8] in (0, 1):
                    team = c2t.get(str(p[8]))  # per-detection kit label (immune to tracker ID switches)
                else:
                    team = tr.get("team") if len(p) <= 8 else None
                x, y = tf(p[1], p[2])
                boxes[p[0]] = p[3:7]
                if team == side:
                    (FG if gk else F).append((p[0], x, y))
                elif team == self.opp:
                    (OG if gk else O).append((p[0], x, y))
            ball = tf(*f["b"][:2]) if f.get("b") else None
            fov = [list(tf(x, y)) for x, y in f.get("fov", [])]
            self.rows.append({"t": f["t"], "s": f["s"], "F": F, "O": O, "FG": FG, "OG": OG, "ball": ball, "ball_obs": ball is not None,
                              "fov": fov, "boxes": boxes, "flip": flip, "nobs": len(F) + len(O) + len(FG) + len(OG), "cs": f.get("cs", 0.3)})
        self.min_obs = min_obs
        self._interp_ball()
        self._possession()

    # ---- ball gaps <= 1 s inside the same shot are interpolated
    def _interp_ball(self):
        rows = self.rows
        prev = None
        for rw in rows:  # drop impossible ball jumps (> 38 m/s) - mostly false 'sports ball' detections
            if rw["ball"] is None:
                continue
            if prev is not None and prev["s"] == rw["s"] and rw["t"] - prev["t"] <= 2.0:
                if dist_m(prev["ball"], rw["ball"]) / max(1e-3, rw["t"] - prev["t"]) > 38.0:
                    rw["ball"] = None
                    rw["ball_obs"] = False
                    continue
            prev = rw
        last = None
        for i, rw in enumerate(rows):
            if rw["ball"] is not None:
                if last is not None and i - last > 1:
                    a, b = rows[last], rw
                    if a["s"] == b["s"] and b["t"] - a["t"] <= 1.0 + 1e-6:
                        for j in range(last + 1, i):
                            w = (rows[j]["t"] - a["t"]) / (b["t"] - a["t"])
                            rows[j]["ball"] = (a["ball"][0] + w * (b["ball"][0] - a["ball"][0]),
                                               a["ball"][1] + w * (b["ball"][1] - a["ball"][1]))
                last = i

    def _possession(self):
        poss, cand, cand_n, last_own_t = None, None, 0, -1e9
        t_regain, t_loss, prev_s, prev_t = -1e9, -1e9, None, None
        for rw in self.rows:
            if prev_s is not None and (rw["s"] != prev_s or rw["t"] - prev_t > 3.0):
                poss, cand, cand_n = None, None, 0
                t_regain = t_loss = -1e9
            prev_s, prev_t = rw["s"], rw["t"]
            owner = None
            if rw["ball"] is not None:
                best = CONTROL_M
                for team, pts in (("F", rw["F"] + rw["FG"]), ("O", rw["O"] + rw["OG"])):
                    for tid, x, y in pts:
                        d = dist_m((x, y), rw["ball"])
                        if d <= best:
                            best, owner = d, (team, tid)
            rw["owner"] = owner
            if owner:
                last_own_t = rw["t"]
                if owner[0] == poss:
                    cand, cand_n = None, 0
                else:
                    cand_n = cand_n + 1 if cand == owner[0] else 1
                    cand = owner[0]
                    if poss is None or cand_n >= 2:
                        if poss == "O" and cand == "F":
                            t_regain = rw["t"]
                        elif poss == "F" and cand == "O":
                            t_loss = rw["t"]
                        poss, cand, cand_n = cand, None, 0
            elif rw["t"] - last_own_t > BRIDGE_S:
                poss = None
            rw["poss"] = poss
            if poss == "F":
                rw["phase"] = "rest_attack" if rw["t"] - t_regain <= TRANSITION_S else "attack"
            elif poss == "O":
                rw["phase"] = "rest_defence" if rw["t"] - t_loss <= TRANSITION_S else "defence"
            else:
                rw["phase"] = None
            rw["t_regain"], rw["t_loss"] = t_regain, t_loss

    def at(self, t: float, tol: float | None = None):
        tol = tol if tol is not None else self.dt * 0.6
        lo, hi = 0, len(self.rows)
        while lo < hi:
            mid = (lo + hi) // 2
            if self.rows[mid]["t"] < t:
                lo = mid + 1
            else:
                hi = mid
        best = None
        for j in (lo - 1, lo):
            if 0 <= j < len(self.rows) and abs(self.rows[j]["t"] - t) <= tol:
                if best is None or abs(self.rows[j]["t"] - t) < abs(best["t"] - t):
                    best = self.rows[j]
        return best

    def window(self, t0, t1):
        return [rw for rw in self.rows if t0 - 1e-6 <= rw["t"] <= t1 + 1e-6]


# ============================================================================ item 1
def zone_share(tls):
    grid = {"attack": np.zeros((3, 5)), "defence": np.zeros((3, 5))}
    for tl in tls:
        for rw in tl.rows:
            if rw["ball"] is None or rw["poss"] is None:
                continue
            key = "attack" if rw["poss"] == "F" else "defence"
            x, y = rw["ball"]
            grid[key][THIRDS.index(third_of(x)), CHANNELS.index(channel_of(y))] += 1
    out = {}
    for k, g in grid.items():
        tot = g.sum()
        pct = (g / tot * 100) if tot else g
        out[k] = {
            "samples": int(tot),
            "grid_pct": {THIRDS[i]: {CHANNELS[j]: r(pct[i, j], 1) for j in range(5)} for i in range(3)},
            "by_third_pct": {THIRDS[i]: r(pct[i].sum(), 1) for i in range(3)},
            "by_channel_pct": {CHANNELS[j]: r(pct[:, j].sum(), 1) for j in range(5)},
        }
    out["_note"] = ("공 위치는 분석팀 기준(분석팀이 +x로 공격). attack=분석팀 소유 시 공이 머문 구역, "
                    "defence=상대 소유 시 공이 머문 구역(first=우리 진영). 수공/공수 전환 구간은 각 소유 쪽에 포함.")
    return out


# ============================================================================ item 2
def _f442_norm():
    return np.array([[x / PITCH_L * 100, y / PITCH_W * 100] for _, x, y in FORMATIONS["4-4-2"]])


def align_slots(frames_pts, iters=5):
    """Role alignment: Hungarian assignment of each frame's outfield players to 10 slots, slot means re-estimated."""
    from scipy.optimize import linear_sum_assignment

    if not frames_pts:
        return None, None, []
    cent = np.mean([p.mean(0) for p in frames_pts], 0)
    tmpl = _f442_norm()
    tmpl = tmpl - tmpl.mean(0) + cent
    assigns = []
    for _ in range(iters):
        sums, sq, cnt = np.zeros((10, 2)), np.zeros((10, 2)), np.zeros(10)
        assigns = []
        for pts in frames_pts:
            k = pts.shape[0]
            # compare shapes relative to centroids so a shifted block still maps to the right roles
            off = pts.mean(0) - tmpl.mean(0) if k >= 8 else np.zeros(2)
            cost = np.linalg.norm(pts[:, None, :] - (tmpl[None, :, :] + off), axis=2)
            ri, ci = linear_sum_assignment(cost)
            assigns.append(ci)
            for a, b in zip(ri, ci):
                sums[b] += pts[a]
                sq[b] += pts[a] ** 2
                cnt[b] += 1
        new = tmpl.copy()
        ok = cnt > 0
        new[ok] = sums[ok] / cnt[ok, None]
        tmpl = new
    std = np.sqrt(np.maximum(0, sq / np.maximum(cnt, 1)[:, None] - tmpl ** 2))
    return tmpl, {"cnt": cnt, "std": std}, assigns


def shape_summary(tmpl, info, n_frames):
    fm = match_formation(tmpl)
    best = fm[0]
    xs_m = tmpl[:, 0] * PITCH_L / 100
    ys_m = tmpl[:, 1] * PITCH_W / 100
    order = np.argsort(xs_m)
    def_line = float(np.mean(np.sort(xs_m)[:4]))
    front = float(np.mean(np.sort(xs_m)[-2:]))
    left = tmpl[:, 1] < 50
    right = tmpl[:, 1] > 50
    slots = []
    for i in range(10):
        slots.append({"slot": best["slot_labels"][i], "x": r(tmpl[i, 0], 1), "y": r(tmpl[i, 1], 1),
                      "channel": channel_of(tmpl[i, 1]), "third": third_of(tmpl[i, 0]),
                      "std_x": r(info["std"][i, 0], 1), "std_y": r(info["std"][i, 1], 1), "samples": int(info["cnt"][i])})
    ch = Counter(channel_of(y) for y in tmpl[:, 1])
    return {
        "frames": n_frames,
        "formation": best["formation"], "formation_cost_m": best["cost_m"],
        "alternatives": [{"formation": f["formation"], "cost_m": f["cost_m"]} for f in fm[1:3]],
        "slots": slots,
        "def_line_height_m": r(def_line, 1), "front_line_height_m": r(front, 1),
        "depth_m": r(front - def_line, 1), "width_m": r(float(ys_m.max() - ys_m.min()), 1),
        "centroid": [r(tmpl[:, 0].mean(), 1), r(tmpl[:, 1].mean(), 1)],
        "left_minus_right_height_m": r(float(xs_m[left].mean() - xs_m[right].mean()) if left.any() and right.any() else 0.0, 1),
        "players_per_channel": {c: int(ch.get(c, 0)) for c in CHANNELS},
        "back_to_front_slots": [best["slot_labels"][i] for i in order],
    }


def structures(tls, min_obs):
    cells = {p: [] for p in PHASES}
    cells.update({f"in_poss_{t}": [] for t in THIRDS})
    cells.update({f"out_poss_{t}": [] for t in THIRDS})
    used_min = min_obs
    def collect(th):
        c = {k: [] for k in cells}
        for tl in tls:
            for rw in tl.rows:
                if rw["nobs"] < th or len(rw["F"]) < 7 or rw["phase"] is None:
                    continue
                pts = np.array([[x, y] for _, x, y in rw["F"]])[:10]
                ref = (tl, rw)
                c[rw["phase"]].append((pts, ref))
                bx = rw["ball"][0] if rw["ball"] is not None else pts[:, 0].mean()
                key = ("in_poss_" if rw["poss"] == "F" else "out_poss_") + third_of(bx)
                c[key].append((pts, ref))
        return c
    c = collect(min_obs)
    if sum(len(v) for v in c.values()) < 30 and min_obs > 12:
        used_min = 12
        c = collect(12)  # TV pictures rarely show 16+ players: relax and say so
    out = {"_min_observed_players_used": used_min, "_requested_min_observed": min_obs}
    slot_votes = defaultdict(Counter)
    for name, items in c.items():
        if len(items) < 5:
            out[name] = {"frames": len(items), "insufficient": True}
            continue
        tmpl, info, assigns = align_slots([p for p, _ in items])
        sh = shape_summary(tmpl, info, len(items))
        sh["label_ko"] = PHASE_KO.get(name) or name.replace("in_poss_", "공격 시 ").replace("out_poss_", "수비 시 ")
        out[name] = sh
        if name in ("attack", "defence", "rest_attack", "rest_defence"):
            labels = [s["slot"] for s in sh["slots"]]
            for (pts, (tl, rw)), ci in zip(items, assigns):
                for (tid, _, _), slot_i in zip(rw["F"][:10], ci):
                    slot_votes[(tl.mid, tid)][labels[slot_i]] += 1
    return out, slot_votes


# ============================================================================ item 3
def episodes(tls):
    eps = []
    for tl in tls:
        rows = tl.rows
        seen = set()
        for i, rw in enumerate(rows):
            ph = rw["phase"]
            if ph is None:
                continue
            if ph in ("rest_attack", "rest_defence"):
                t0 = rw["t_regain"] if ph == "rest_attack" else rw["t_loss"]
            else:
                base = (rw["t_regain"] if ph == "attack" else rw["t_loss"]) + TRANSITION_S
                if base < -1e8:  # possession seen without its start: anchor on the first settled frame
                    base = rw["t"]
                t0 = base + math.floor((rw["t"] - base) / EPISODE_S) * EPISODE_S
            key = (ph, round(t0, 1))
            if key in seen:
                continue
            seen.add(key)
            win = tl.window(t0, t0 + EPISODE_S)
            if len(win) < 0.6 * EPISODE_S / tl.dt or sum(1 for w in win if w["ball"] is not None) < 0.4 * len(win):
                continue
            if len({w["s"] for w in win}) > 1:
                continue
            feats = []
            for k in range(10):
                w = tl.at(t0 + k, tol=0.7) or win[min(len(win) - 1, k * len(win) // 10)]
                F = np.array([[x, y] for _, x, y in w["F"]]) if w["F"] else np.array([[50.0, 50.0]])
                O = np.array([[x, y] for _, x, y in w["O"]]) if w["O"] else np.array([[50.0, 50.0]])
                b = w["ball"] if w["ball"] is not None else tuple(F.mean(0))
                feats += [b[0], b[1], F[:, 0].mean(), F[:, 1].mean(), np.ptp(F[:, 1]) if len(F) > 1 else 0,
                          np.ptp(F[:, 0]) if len(F) > 1 else 0, O[:, 0].mean()]
            start_ball = win[0]["ball"] or (50, 50)
            eps.append({"match_id": tl.mid, "tl": tl, "phase": ph, "t0": r(t0, 2), "t1": r(t0 + EPISODE_S, 2),
                        "third": third_of(start_ball[0]), "feat": np.array(feats, float)})
    return eps


def patterns(eps, top_n, strips_dir, grab):
    from sklearn.cluster import KMeans
    from sklearn.metrics import silhouette_score

    out = {}
    for ph in PHASES:
        E = [e for e in eps if e["phase"] == ph]
        res = {"label_ko": PHASE_KO[ph], "n_episodes": len(E), "matches": sorted({e["match_id"] for e in E}), "patterns": []}
        if len(E) < 3:
            res["insufficient"] = True
            out[ph] = res
            continue
        X = np.stack([e["feat"] for e in E])
        third_1h = np.array([[1.0 if e["third"] == t else 0.0 for t in THIRDS] for e in E]) * 2.0
        mu, sd = X.mean(0), X.std(0) + 1e-6
        Z = np.concatenate([(X - mu) / sd, third_1h], 1)
        best = (None, -2)
        for k in range(2, min(7, len(E) - 1) + 1):
            km = KMeans(k, n_init=10, random_state=0).fit(Z)
            sc = silhouette_score(Z, km.labels_) if len(set(km.labels_)) > 1 else -1
            if sc > best[1]:
                best = (km, sc)
        km = best[0] if best[0] is not None else KMeans(1, n_init=1, random_state=0).fit(Z)
        sizes = Counter(km.labels_)
        for rank, (c, n) in enumerate(sizes.most_common(top_n), 1):
            idx = [i for i, l in enumerate(km.labels_) if l == c]
            d = np.linalg.norm(Z[idx] - km.cluster_centers_[c], axis=1)
            rep = E[idx[int(np.argmin(d))]]
            mean_feat = X[idx].mean(0).reshape(10, 7)
            thirds = Counter(E[i]["third"] for i in idx)
            mcount = Counter(E[i]["match_id"] for i in idx)
            anim = [{"t": r(w["t"] - rep["t0"], 2), "F": [[r(x, 1), r(y, 1)] for _, x, y in w["F"] + w["FG"]],
                     "O": [[r(x, 1), r(y, 1)] for _, x, y in w["O"] + w["OG"]],
                     "ball": [r(w["ball"][0], 1), r(w["ball"][1], 1)] if w["ball"] is not None else None}
                    for w in rep["tl"].window(rep["t0"], rep["t1"])]
            name = f"pattern_{ph}_{rank}.jpg"
            strip_episode(rep["tl"], rep["t0"], rep["t1"], strips_dir / name, grab,
                          f"{ph.upper()} pattern #{rank}  share {100 * n / len(E):.0f}%  start third {thirds.most_common(1)[0][0]}  "
                          f"[{rep['match_id']} {fmt_t(rep['t0'])}]")
            res["patterns"].append({
                "rank": rank, "share_pct": r(100 * n / len(E), 1), "episodes": n,
                "dominant_start_third": thirds.most_common(1)[0][0], "start_third_counts": dict(thirds),
                "matches_seen": dict(mcount), "recurs_across_matches": len(mcount) > 1,
                "mean_path": {"ball": [[r(a, 1), r(b, 1)] for a, b in mean_feat[:, :2]],
                              "team_centroid": [[r(a, 1), r(b, 1)] for a, b in mean_feat[:, 2:4]],
                              "team_width_norm": [r(v, 1) for v in mean_feat[:, 4]],
                              "team_depth_norm": [r(v, 1) for v in mean_feat[:, 5]],
                              "opp_centroid_x": [r(v, 1) for v in mean_feat[:, 6]]},
                "ball_advance_m": r((mean_feat[-1, 0] - mean_feat[0, 0]) * PITCH_L / 100, 1),
                "representative": {"match_id": rep["match_id"], "t0": rep["t0"], "t1": rep["t1"],
                                   "clock": fmt_t(rep["t0"]), "frames": anim},
                "strip": f"strips/{name}",
            })
        res["silhouette"] = r(best[1], 3) if best[0] is not None else None
        out[ph] = res
    return out


def fmt_t(t):
    return f"{int(t // 60):02d}:{int(t % 60):02d}"


def strip_episode(tl, t0, t1, path, grab, header, cuts=3, highlight=None):
    times = list(np.linspace(t0, t1, cuts))
    cols = []
    trail = [w["ball"] for w in tl.window(t0, t1) if w["ball"] is not None]
    for i, t in enumerate(times):
        rw = tl.at(t, tol=1.0)
        fr = grab.get(tl.video, t)
        boxes = []
        if rw and highlight is not None and highlight in rw["boxes"]:
            boxes = [(rw["boxes"][highlight], (0, 215, 255))]
        top = S.video_tile(fr, f"{fmt_t(t)}", boxes)
        if rw:
            mm = S.minimap(rw["F"] + rw["FG"], rw["O"] + rw["OG"], rw["ball"], rw["fov"],
                           f"t={fmt_t(t)}" + ("  (rotated 180 vs TV)" if rw["flip"] else ""),
                           highlight=highlight, trail=trail if i == cuts - 1 else None)
        else:
            mm = S.minimap([], [], None, None, "no wide-shot data")
        cols.append([top, mm])
    S.save(path, S.compose(cols, header))


# ============================================================================ item 4
def detect_goals(tl, m):
    reads = m.get("scoreboard_reads", [])
    goals = []
    state, pending, pcount = None, None, 0
    for t, a, b in reads:
        cur = (a, b)
        if state is None:
            if pending == cur:
                pcount += 1
            else:
                pending, pcount = cur, 1
            if pcount >= 2:
                state = cur
            continue
        if cur == state:
            pending, pcount = None, 0
            continue
        if pending == cur:
            pcount += 1
        else:
            pending, pcount = cur, 1
        if pcount >= 2 and cur[0] >= state[0] and cur[1] >= state[1] and sum(cur) - sum(state) == 1:
            goals.append({"t_scoreboard": t, "scorer_side": "HOME" if cur[0] > state[0] else "AWAY",
                          "score_after": list(cur), "source": "scoreboard_ocr"})
            state, pending, pcount = cur, None, 0
    audio = np.array(m.get("audio_rms_1s", []), float)
    peaks = []
    if len(audio) > 30:
        from scipy.ndimage import median_filter

        base = median_filter(audio, size=121, mode="nearest")
        z = (audio - base) / (np.std(audio - base) + 1e-6)
        sm = np.convolve(z, np.ones(3) / 3, mode="same")
        for i in range(2, len(sm) - 2):
            if sm[i] >= 2.5 and sm[i] == sm[max(0, i - 15):i + 16].max():
                peaks.append((float(i) + float(m.get("window_start_s", 0.0)), float(sm[i])))
    for g in goals:
        cands = [p for p in peaks if g["t_scoreboard"] - 90 <= p[0] <= g["t_scoreboard"] - 3]
        if cands:
            g["t_goal"] = max(cands, key=lambda p: p[1])[0]
            g["time_source"] = "audio_peak_before_scoreboard_change"
        else:
            g["t_goal"] = g["t_scoreboard"] - 30
            g["time_source"] = "scoreboard_minus_30s"
    if not goals and peaks:
        title_score = m["meta"].get("parsed", {}).get("title_score")
        k = sum(title_score) if title_score else 3
        for t, z in sorted(peaks, key=lambda p: -p[1])[:k]:
            if z < 3.5:
                continue
            goals.append({"t_goal": t, "scorer_side": None, "source": "audio_peak_only", "time_source": "audio_peak",
                          "audio_z": r(z, 2)})
    for g in goals:
        g["t_goal"] = float(g["t_goal"])
    return goals, [[r(t, 0), r(z, 2)] for t, z in peaks[:40]]


def goal_detail(tl, g, focus_side, strips_dir, grab, idx):
    tg = g["t_goal"]
    win = tl.window(tg - 25, tg + 1)
    side = g.get("scorer_side")
    if side is None:  # audio-only: whoever had the ball in the final third last
        last = [w for w in win if w["poss"] and w["ball"] is not None]
        if last:
            w = last[-1]
            if w["poss"] == "F" and w["ball"][0] > 66:
                side = focus_side
            elif w["poss"] == "O" and w["ball"][0] < 34:
                side = "AWAY" if focus_side == "HOME" else "HOME"
    for_us = None if side is None else (side == focus_side)
    scorer = "F" if for_us else "O"
    regains = [w for w in win if w["poss"] == scorer and w["t"] - (w["t_regain"] if scorer == "F" else w["t_loss"]) < 0.5]
    ball_pts = [w["ball"] for w in win if w["ball"] is not None]
    kind = "unknown"
    if len(win) < 10:
        kind = "set_piece_or_not_covered"
    elif regains and tg - regains[-1]["t"] <= 12:
        kind = "transition"
    elif ball_pts:
        kind = "build_up"
    if ball_pts and len(ball_pts) >= 3:
        xs = [p[0] for p in ball_pts[:5]]
        if np.ptp(xs) < 1.0 and kind == "build_up":
            kind = "set_piece"
    entry = None
    for w in reversed(win):
        if w["ball"] is not None:
            entry = channel_of(w["ball"][1] if for_us else 100 - w["ball"][1])
            break
    name = f"goal_{tl.mid}_{idx}.jpg"
    cols = []
    for k, dt in enumerate((-25, -20, -15, -10, -5, 0)):
        t = tg + dt
        fr = grab.get(tl.video, t)
        rw = tl.at(t, tol=1.5)
        top = S.video_tile(fr, f"{dt:+d}s  {fmt_t(t)}")
        mm = S.minimap(rw["F"] + rw["FG"], rw["O"] + rw["OG"], rw["ball"], rw["fov"], f"{dt:+d}s") if rw else \
            S.minimap([], [], None, None, f"{dt:+d}s (not wide)")
        cols.append([top, mm])
    hdr = f"GOAL {idx}  {'FOR' if for_us else 'AGAINST' if for_us is False else '?'}  t={fmt_t(tg)}  ({g['source']})"
    S.save(strips_dir / name, S.compose(cols, hdr))
    return {
        "match_id": tl.mid, "t_goal": r(tg, 1), "clock": fmt_t(tg), "for_focus_team": for_us,
        "scorer_side": side, "score_after": g.get("score_after"), "detected_by": g["source"], "time_source": g["time_source"],
        "auto_type": kind, "final_entry_channel": entry, "wide_frames_in_25s": len(win),
        "trajectory": {"ball": [[r(w["t"] - tg, 1), r(w["ball"][0], 1), r(w["ball"][1], 1)] for w in win if w["ball"] is not None],
                       "possession": [[r(w["t"] - tg, 1), w["poss"]] for w in win]},
        "strip": f"strips/{name}",
    }


# ============================================================================ item 5
def tempo(tls, who="F"):
    speeds, poss_secs, passes, regains, entries = [], 0.0, 0, 0, 0
    for tl in tls:
        rows = tl.rows
        i = 0
        while i < len(rows):
            if rows[i]["poss"] != who:
                i += 1
                continue
            j = i
            while j + 1 < len(rows) and rows[j + 1]["poss"] == who and rows[j + 1]["s"] == rows[i]["s"]:
                j += 1
            seg = rows[i:j + 1]
            dur = seg[-1]["t"] - seg[0]["t"] + tl.dt
            poss_secs += dur
            balls = [w["ball"] for w in seg if w["ball"] is not None]
            sgn = 1 if who == "F" else -1
            if dur >= 2.0 and len(balls) >= 2:
                speeds.append(sgn * (balls[-1][0] - balls[0][0]) * PITCH_L / 100 / dur)
            prev = None
            for w in seg:
                o = w.get("owner")
                if o and o[0] == who:
                    if prev is not None and prev[0] != o[1]:
                        passes += 1
                    prev = (o[1],)
            i = j + 1
        # transitions: regain -> final third within 6 s
        for k, rw in enumerate(rows):
            if who == "F":
                is_regain = rw["poss"] == "F" and abs(rw["t"] - rw["t_regain"]) < 1e-6
            else:
                is_regain = rw["poss"] == "O" and abs(rw["t"] - rw["t_loss"]) < 1e-6
            if not is_regain:
                continue
            regains += 1
            for w in tl.window(rw["t"], rw["t"] + 6.0):
                if w["ball"] is not None and w["poss"] == who and ((w["ball"][0] >= 200 / 3) if who == "F" else (w["ball"][0] <= 100 / 3)):
                    entries += 1
                    break
    return {
        "progression_speed_mps": r(float(np.mean(speeds)), 2) if speeds else None,
        "passes_per_min_possession": r(passes / (poss_secs / 60), 2) if poss_secs > 30 else None,
        "transition_final_third_6s_rate": r(entries / regains, 3) if regains >= 3 else None,
        "_samples": {"possessions": len(speeds), "possession_seconds_observed": r(poss_secs, 1), "pass_events": passes,
                     "regains": regains, "entries_6s": entries},
    }


def benchmark(values: dict, match_keys: list[str], update: bool):
    base = load_json(BASELINE)
    out = {}
    for k, meta in base["metrics"].items():
        obs = [o["value"] for o in base.get("observations", {}).get(k, []) if o["key"] not in match_keys]
        n0 = float(meta.get("prior_weight", 20))
        mean = (n0 * meta["mean"] + sum(obs)) / (n0 + len(obs))
        var = (n0 * meta["sd"] ** 2 + sum((v - mean) ** 2 for v in obs)) / (n0 + len(obs))
        sd = math.sqrt(max(var, 1e-9))
        v = values.get(k)
        pct = None if v is None else 100 * phi((v - mean) / sd)
        out[k] = {"value": v, "unit": meta.get("unit"), "label_ko": meta.get("label_ko"),
                  "baseline_mean": r(mean, 3), "baseline_sd": r(sd, 3), "baseline_observations": len(obs),
                  "percentile": None if pct is None else r(pct, 1), "top_pct": None if pct is None else r(100 - pct, 1)}
    return out, base


def tempo_reliable(sm: dict) -> dict:
    """Minimum samples before a match value may enter the league baseline."""
    return {"progression_speed_mps": sm["possessions"] >= 15,
            "passes_per_min_possession": sm["possession_seconds_observed"] >= 300,
            "transition_final_third_6s_rate": sm["regains"] >= 10}


def update_baseline(base, per_match_values: dict):
    obs = base.setdefault("observations", {})
    for key, vals in per_match_values.items():
        if vals.get("_test_clip"):
            continue  # dry runs (--max-seconds) never touch the benchmark
        for k, v in vals.items():
            if v is None or k not in base["metrics"] or not vals.get("_reliable", {}).get(k):
                continue
            lst = [o for o in obs.get(k, []) if o["key"] != key]
            lst.append({"key": key, "value": v, "added": time.strftime("%Y-%m-%d")})
            obs[k] = lst
    base["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    dump_json(BASELINE, base, indent=2)


# ============================================================================ items 6 & 7
def load_lineup(path, team_name):
    """Optional starting XI {"teams": {name: {"formation": "4-3-3", "players": [{"no", "name", "slot"}], "bench": [...]}}}."""
    if not path:
        return None, None
    data = load_json(Path(path))
    teams = data.get("teams", {})
    key = next((k for k in teams if norm_name(k) and (norm_name(k) in norm_name(team_name) or norm_name(team_name) in norm_name(k))), None)
    return data, (teams.get(key) if key else None)


def lineup_slot_map(team_shape, lineup) -> dict:
    """Detected slot label -> starting-XI player, matching the observed average shape to the lineup formation."""
    from scipy.optimize import linear_sum_assignment

    if not lineup or not team_shape or team_shape.get("insufficient"):
        return {}
    form = FORMATIONS.get(lineup.get("formation", ""), FORMATIONS["4-3-3"])
    by_slot = {p.get("slot"): p for p in lineup.get("players", [])}
    obs = np.array([[s["x"] * PITCH_L / 100, s["y"] * PITCH_W / 100] for s in team_shape["slots"]])
    tpl = np.array([[x, y] for _, x, y in form])
    obs = (obs - obs.mean(0)) / (obs.std(0) + 1e-6)
    tpl = (tpl - tpl.mean(0)) / (tpl.std(0) + 1e-6)
    ri, ci = linear_sum_assignment(np.linalg.norm(obs[:, None] - tpl[None], axis=2))
    out = {}
    for a, b in zip(ri, ci):
        pl = by_slot.get(form[b][0])
        if pl:
            out[team_shape["slots"][a]["slot"]] = pl
    gk = by_slot.get("GK")
    if gk:
        out["GK"] = gk
    return out


def identities(tls, slot_votes, team_shape):
    """track -> identity key: '#N' when the jersey OCR is confident (>=0.7), else 'SLOT:<label>'."""
    ident = {}
    tmpl = None
    if team_shape and not team_shape.get("insufficient"):
        tmpl = [(s["slot"], s["x"], s["y"]) for s in team_shape["slots"]]
    for tl in tls:
        sums = defaultdict(lambda: [0.0, 0.0, 0])
        for rw in tl.rows:
            for tid, x, y in rw["F"]:
                s = sums[tid]
                s[0] += x
                s[1] += y
                s[2] += 1
            for tid, x, y in rw["FG"]:
                ident[(tl.mid, tid)] = {"key": "SLOT:GK", "slot": "GK", "jersey": None, "jersey_conf": 0}
        for tid, (sx, sy, n) in sums.items():
            tr = tl.m["tracks"].get(str(tid), {})
            votes = slot_votes.get((tl.mid, tid))
            if votes:
                slot = votes.most_common(1)[0][0]
            elif tmpl:
                mx, my = sx / n, sy / n
                slot = min(tmpl, key=lambda s: (s[1] - mx) ** 2 + (s[2] - my) ** 2)[0]
            else:
                slot = "?"
            jc = tr.get("jersey_conf", 0) or 0
            key = f"#{tr['jersey']}" if tr.get("jersey") and jc >= 0.7 else f"SLOT:{slot}"
            ident[(tl.mid, tid)] = {"key": key, "slot": slot, "jersey": tr.get("jersey"), "jersey_conf": jc}
    return ident


def key_players(tls, ident, work, strips_dir):
    stats = defaultdict(lambda: {"touches": 0, "owner_samples": 0, "progression_m": 0.0, "final_third_touches": 0,
                                 "matches": set(), "tracks": []})
    for tl in tls:
        prev_owner, spell_start = None, None
        for rw in tl.rows:
            o = rw.get("owner")
            o = o if (o and o[0] == "F") else None
            if o and (prev_owner is None or o[1] != prev_owner[1]):
                idd = ident.get((tl.mid, o[1]), {"key": "SLOT:?"})["key"]
                st = stats[idd]
                st["touches"] += 1
                st["matches"].add(tl.mid)
                if rw["ball"] is not None and rw["ball"][0] >= 200 / 3:
                    st["final_third_touches"] += 1
                if prev_owner is not None and spell_start is not None and rw["ball"] is not None:
                    pk = ident.get((tl.mid, prev_owner[1]), {"key": "SLOT:?"})["key"]
                    adv = (rw["ball"][0] - spell_start[0]) * PITCH_L / 100
                    if adv > 0:
                        stats[pk]["progression_m"] += adv  # carry + pass progression credited to the releaser
                spell_start = rw["ball"]
            if o:
                stats[ident.get((tl.mid, o[1]), {"key": "SLOT:?"})["key"]]["owner_samples"] += 1
            if rw["poss"] != "F":
                prev_owner, spell_start = None, None
            elif o:
                prev_owner = o
    for (mid, tid), idd in ident.items():
        stats[idd["key"]]["tracks"].append((mid, tid))
    total = sum(s["touches"] for s in stats.values()) or 1
    rank = sorted(((k, v) for k, v in stats.items() if v["touches"] > 0),
                  key=lambda kv: -(kv[1]["touches"] + 0.15 * kv[1]["progression_m"]))
    out = []
    for i, (k, v) in enumerate(rank[:12], 1):
        jcs = [ident[t]["jersey_conf"] for t in v["tracks"] if t in ident]
        jn = Counter(ident[t]["jersey"] for t in v["tracks"] if t in ident and ident[t]["jersey"])
        entry = {"rank": i, "identity": k, "touches": v["touches"], "touch_share_pct": r(100 * v["touches"] / total, 1),
                 "progression_m": r(v["progression_m"], 1), "final_third_touches": v["final_third_touches"],
                 "owner_seconds": r(v["owner_samples"] / 3.0, 1), "matches": sorted(v["matches"]),
                 "jersey_conf_max": r(max(jcs), 2) if jcs else 0, "jersey_votes": dict(jn.most_common(3)),
                 "needs_visual_check": (max(jcs) if jcs else 0) < 0.7}
        if entry["needs_visual_check"] and i <= 6:
            crops = []
            for mid, tid in v["tracks"]:
                tl = next((t for t in tls if t.mid == mid), None)
                cp = tl.m["tracks"].get(str(tid), {}).get("crop") if tl else None
                if cp and (work / cp).exists():
                    crops.append((tl.m["tracks"][str(tid)].get("hmax", 0), work / cp))
            crops.sort(key=lambda c: -c[0])
            img = S.tile_crops([p for _, p in crops[:4]], f"{k}  rank {i}  touches {v['touches']}  (sharpest crops)")
            if img is not None:
                name = f"player_slot_{re.sub(r'[^A-Za-z0-9#]+', '_', k).replace('#', 'no')}.jpg"
                S.save(strips_dir / name, img)
                entry["crop_strip"] = f"strips/{name}"
        out.append(entry)
    return out


def dribbles_and_duels(tls, ident, strips_dir, grab, top=20):
    dribs, duels = [], []
    for tl in tls:
        rows = tl.rows
        # ---- dribble candidates: owner spells of the analysed team
        i = 0
        while i < len(rows):
            o = rows[i].get("owner")
            if not o or o[0] != "F":
                i += 1
                continue
            j = i
            while j + 1 < len(rows) and rows[j + 1]["s"] == rows[i]["s"] and (
                    (rows[j + 1].get("owner") or ("", None))[1] == o[1] or
                    (rows[j + 1].get("owner") is None and rows[j + 1]["t"] - rows[j]["t"] < 1.0)):
                j += 1
            spell = rows[i:j + 1]
            carrier = o[1]
            passed = set()
            close_ahead = {}
            for w in spell:
                me = next(((x, y) for tid, x, y in w["F"] + w["FG"] if tid == carrier), None)
                if me is None:
                    continue
                for tid, x, y in w["O"] + w["OG"]:
                    d = dist_m(me, (x, y))
                    if d <= 2.0 and x > me[0]:
                        close_ahead[tid] = w["t"]
                    elif tid in close_ahead and x < me[0] - 0.5 and w["t"] - close_ahead[tid] <= 3.0:
                        passed.add(tid)
            after = tl.window(spell[-1]["t"], spell[-1]["t"] + 1.0)
            kept = all(w["poss"] in ("F", None) for w in after) and len(spell) >= 2
            if passed and kept:
                b0 = next((w["ball"] for w in spell if w["ball"] is not None), None)
                b1 = next((w["ball"] for w in reversed(spell) if w["ball"] is not None), None)
                prog = ((b1[0] - b0[0]) * PITCH_L / 100) if b0 and b1 else 0.0
                dribs.append({"match_id": tl.mid, "tl": tl, "t0": spell[0]["t"], "t1": spell[-1]["t"], "carrier_track": carrier,
                              "identity": ident.get((tl.mid, carrier), {}).get("key", "SLOT:?"),
                              "opponents_passed": len(passed), "progression_m": r(prog, 1),
                              "score": len(passed) * 10 + max(0.0, prog)})
            i = j + 1
        # ---- duel candidates: both teams within 1.5 m of the ball, then possession changes
        last_t = -1e9
        for k, rw in enumerate(rows):
            if rw["ball"] is None or rw["t"] - last_t < 4.0:
                continue
            fn = [(tid, dist_m((x, y), rw["ball"])) for tid, x, y in rw["F"] + rw["FG"]]
            on = [(tid, dist_m((x, y), rw["ball"])) for tid, x, y in rw["O"] + rw["OG"]]
            fn = [a for a in fn if a[1] <= 1.5]
            on = [a for a in on if a[1] <= 1.5]
            if not fn or not on:
                continue
            before = rows[k - 1]["poss"] if k > 0 else None
            after = [w for w in tl.window(rw["t"], rw["t"] + 2.0) if w["poss"] and w["s"] == rw["s"]]
            if not after or before is None:
                continue
            new = after[-1]["poss"]
            if new == before:
                continue
            win_owner = next((w["owner"] for w in after if w.get("owner") and w["owner"][0] == new), None)
            f_tid = min(fn, key=lambda a: a[1])[0]
            o_tid = min(on, key=lambda a: a[1])[0]
            winner_tid = win_owner[1] if win_owner else (f_tid if new == "F" else o_tid)
            duels.append({"match_id": tl.mid, "tl": tl, "t0": rw["t"], "t1": after[-1]["t"],
                          "focus_team_won": new == "F", "winner_track": winner_tid,
                          "winner_identity": ident.get((tl.mid, winner_tid), {}).get("key") if new == "F" else "OPPONENT",
                          "focus_player": ident.get((tl.mid, f_tid), {}).get("key", "SLOT:?"),
                          "focus_track": f_tid, "min_dist_sum_m": r(min(fn, key=lambda a: a[1])[1] + min(on, key=lambda a: a[1])[1], 2),
                          "score": (10 if new == "F" else 0) + 3 - min(3.0, min(a[1] for a in fn) + min(a[1] for a in on))})
            last_t = rw["t"]
    dribs.sort(key=lambda d: -d["score"])
    duels.sort(key=lambda d: -d["score"])
    out_d, out_u = [], []
    for i, d in enumerate(dribs[:top], 1):
        name = f"dribble_{i:02d}.jpg"
        strip_episode(d["tl"], d["t0"] - 1.0, d["t1"] + 1.0, strips_dir / name, grab,
                      f"DRIBBLE cand {i}: {d['identity']} passed {d['opponents_passed']}  {d['match_id']} {fmt_t(d['t0'])}",
                      highlight=d["carrier_track"])
        out_d.append({k: v for k, v in d.items() if k not in ("tl", "score")} | {"rank": i, "clock": fmt_t(d["t0"]),
                                                                                "strip": f"strips/{name}"})
    for i, d in enumerate(duels[:top], 1):
        name = f"duel_{i:02d}.jpg"
        strip_episode(d["tl"], d["t0"] - 1.0, d["t1"] + 0.5, strips_dir / name, grab,
                      f"DUEL cand {i}: {'WON' if d['focus_team_won'] else 'LOST'} {d['focus_player']}  {d['match_id']} {fmt_t(d['t0'])}",
                      highlight=d["focus_track"])
        out_u.append({k: v for k, v in d.items() if k not in ("tl", "score")} | {"rank": i, "clock": fmt_t(d["t0"]),
                                                                                "strip": f"strips/{name}"})
    return out_d, out_u


def team_id_check(m, focus_side, work, strips_dir):
    rows = []
    for label in ("HOME", "AWAY", "GK", "REF"):
        cands = []
        for tid, tr in m["tracks"].items():
            ok = (tr.get("team") == label and tr.get("role") != "GK") if label in ("HOME", "AWAY") else \
                (tr.get("role") == "GK") if label == "GK" else (tr.get("team") == "REF")
            if ok and tr.get("crop") and (work / tr["crop"]).exists():
                cands.append((tr.get("hmax", 0), work / tr["crop"]))
        cands.sort(key=lambda c: -c[0])
        tag = " <= ANALYSED TEAM" if label == focus_side else ""
        col = m["teams"].get(label, {}).get("color_hex", "")
        img = S.tile_crops([p for _, p in cands[:6]], f"{label} {col}{tag}", h=150)
        if img is not None:
            rows.append(img)
    if not rows:
        return None
    w = max(r_.shape[1] for r_ in rows)
    rows = [cv2.copyMakeBorder(r_, 0, 4, 0, w - r_.shape[1], cv2.BORDER_CONSTANT, value=(20, 20, 20)) for r_ in rows]
    name = f"team_id_check_{m['match_id']}.jpg"
    S.save(strips_dir / name, np.vstack(rows))
    return f"strips/{name}"


# ============================================================================ strengths
def strength_signals(zones, shapes, tempo_bm, kp, dribs, duels, goals):
    sig = []
    for k, v in tempo_bm.items():
        if v.get("percentile") is not None and (v["percentile"] >= 70 or v["percentile"] <= 30):
            sig.append({"type": "tempo", "metric": k, "percentile": v["percentile"],
                        "reading": "above_baseline" if v["percentile"] >= 70 else "below_baseline"})
    a = zones.get("attack", {})
    if a.get("samples"):
        ch = a["by_channel_pct"]
        wide = ch["L"] + ch["R"]
        sig.append({"type": "attack_channels", "wide_share_pct": r(wide, 1), "half_space_share_pct": r(ch["LHS"] + ch["RHS"], 1),
                    "central_share_pct": ch["C"], "favoured_side": "left" if ch["L"] + ch["LHS"] > ch["R"] + ch["RHS"] + 5 else
                    "right" if ch["R"] + ch["RHS"] > ch["L"] + ch["LHS"] + 5 else "balanced",
                    "final_third_share_pct": a["by_third_pct"]["final"]})
    d = zones.get("defence", {})
    if d.get("samples"):
        sig.append({"type": "defence_ball_location", "opp_ball_in_our_first_third_pct": d["by_third_pct"]["first"],
                    "opp_ball_in_their_first_third_pct": d["by_third_pct"]["final"]})
    df = shapes.get("defence", {})
    if df and not df.get("insufficient"):
        sig.append({"type": "defensive_block", "def_line_height_m": df["def_line_height_m"], "depth_m": df["depth_m"],
                    "width_m": df["width_m"], "formation": df["formation"]})
    if dribs:
        sig.append({"type": "dribble_candidates", "count": len(dribs)})
    if duels:
        won = sum(1 for d in duels if d["focus_team_won"])
        sig.append({"type": "duel_candidates", "won": won, "lost": len(duels) - won})
    if goals.get("scored") or goals.get("conceded"):
        sig.append({"type": "goals", "scored_types": Counter(g["auto_type"] for g in goals["scored"]),
                    "conceded_types": Counter(g["auto_type"] for g in goals["conceded"])})
    return sig


# ============================================================================ main
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workdir", default=str(ROOT / "work"))
    ap.add_argument("--matches", nargs="*", help="match ids (default: every work/match_raw_*.json, newest 5)")
    ap.add_argument("--focus-team", help="analysed team name (default: the team common to all video titles)")
    ap.add_argument("--top-n", type=int, default=3)
    ap.add_argument("--min-observed", type=int, default=16)
    ap.add_argument("--no-baseline-update", action="store_true")
    ap.add_argument("--lineup", help="optional starting-XI JSON (names for slots when shirt numbers are unreadable)")
    args = ap.parse_args(argv)

    work = Path(args.workdir).resolve()
    strips_dir = work / "strips"
    strips_dir.mkdir(parents=True, exist_ok=True)
    for old in strips_dir.glob("*.jpg"):
        old.unlink()
    files = sorted(work.glob("match_raw_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    if args.matches:
        files = [work / f"match_raw_{m}.json" for m in args.matches]
    files = files[:5]
    if not files:
        sys.exit(f"{work} 에 match_raw_*.json 이 없어요. Stage 1을 먼저 실행해 주세요.")
    matches = [load_json(p) for p in files]
    log(f"경기 {len(matches)}개 집계: " + ", ".join(m["match_id"] for m in matches))
    tmap = choose_focus(matches, args, work)
    tls = []
    for m in matches:
        side = tmap["matches"][m["match_id"]]["side"]
        tl = Timeline(m, side, args.min_observed)
        tls.append(tl)
        log(f"  {m['match_id']}: 분석팀={side} ({tmap['matches'][m['match_id']]['team_name']}), 와이드 프레임 {len(tl.rows)}")
    grab = S.FrameGrabber()

    log("1) 공격·수비 시 구역별 공 점유 비율")
    zones = zone_share(tls)
    log("2) 4국면·위치별 평균 배치 + 근사 포메이션")
    shapes, slot_votes = structures(tls, args.min_observed)
    log("3) 국면별 10초 에피소드 군집 → 보편 패턴 Top n")
    eps = episodes(tls)
    pats = patterns(eps, args.top_n, strips_dir, grab)
    log("4) 득점/실점 자동 추출")
    goals = {"scored": [], "conceded": [], "unknown_side": [], "audio_peaks": {}}
    gi = 0
    for tl in tls:
        found, peaks = detect_goals(tl, tl.m)
        goals["audio_peaks"][tl.mid] = peaks
        for g in found:
            gi += 1
            d = goal_detail(tl, g, tl.side, strips_dir, grab, gi)
            goals["scored" if d["for_focus_team"] else "conceded" if d["for_focus_team"] is False else "unknown_side"].append(d)
    log("5) 템포 + 리그 기준 백분위")
    team_tempo = tempo(tls, "F")
    opp_tempo = tempo(tls, "O")
    per_match = {}
    for tl in tls:
        for who, side in (("F", tl.side), ("O", tl.opp)):
            tv = tempo([tl], who)
            per_match[f"{tl.mid}:{side}"] = {k: v for k, v in tv.items() if not k.startswith("_")}
            per_match[f"{tl.mid}:{side}"]["_reliable"] = tempo_reliable(tv["_samples"])
            per_match[f"{tl.mid}:{side}"]["_test_clip"] = bool(re.search(r"_t\d+$", tl.mid))
    bm, base = benchmark({k: v for k, v in team_tempo.items() if not k.startswith("_")}, list(per_match.keys()), True)
    rel = tempo_reliable(team_tempo["_samples"])
    for k, v in bm.items():
        v["confidence"] = "medium" if rel.get(k) else "low"
        v["samples_ok"] = bool(rel.get(k))
    log("6) 공격 핵심 선수")
    ident = identities(tls, slot_votes, shapes.get("attack"))
    team_label = next(iter(tmap["matches"].values()))["team_name"] if tmap["matches"] else ""
    lineup_all, lineup = load_lineup(args.lineup, args.focus_team or tmap.get("focus_team") or team_label)
    smap = lineup_slot_map(shapes.get("attack"), lineup)
    by_no = {p["no"]: p for p in (lineup or {}).get("players", []) + (lineup or {}).get("bench", [])}
    for v in ident.values():
        guess = None
        if v["key"].startswith("#"):
            pl = by_no.get(int(v["key"][1:]))
            guess = {"no": pl["no"], "name": pl["name"], "basis": "jersey_ocr"} if pl else None
        elif v["slot"] in smap:
            pl = smap[v["slot"]]
            guess = {"no": pl["no"], "name": pl["name"], "basis": "lineup_slot (starting XI position, subs not tracked)"}
        v["lineup_guess"] = guess
    kp = key_players(tls, ident, work, strips_dir)
    for e in kp:
        g = next((v["lineup_guess"] for v in ident.values() if v["key"] == e["identity"] and v.get("lineup_guess")), None)
        e["lineup_guess"] = g
    log("7) 드리블 돌파·경합 회복 후보")
    dribs, duels = dribbles_and_duels(tls, ident, strips_dir, grab)
    for d in dribs + duels:
        tid = d.get("carrier_track", d.get("focus_track"))
        d["lineup_guess"] = ident.get((d["match_id"], tid), {}).get("lineup_guess")
    checks = [team_id_check(tl.m, tl.side, work, strips_dir) for tl in tls]
    grab.close()

    cov = {tl.mid: tl.m.get("coverage", {}) for tl in tls}
    wide_min = sum(len(tl.rows) for tl in tls) * (tls[0].dt if tls else 1 / 3) / 60
    agg = {
        "schema": "tactix.aggregated_raw/1", "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "coordinate_system": "분석팀 기준 0..100. x=0 우리 골라인→100 상대 골라인(분석팀은 항상 +x로 공격), "
                             "y=0 분석팀 왼쪽 터치라인→100 오른쪽. 채널 L(0-20)/LHS(20-37)/C(37-63)/RHS(63-80)/R(80-100), "
                             "서드 first(<33.3)/middle/final(>66.7).",
        "focus_team": tmap,
        "matches": [{"match_id": tl.mid, "title": tl.m["meta"].get("title"), "source": tl.m["meta"].get("source"),
                     "parsed": tl.m["meta"].get("parsed"), "analysed_side": tl.side,
                     "team_colors": {k: v.get("color_hex") for k, v in tl.m["teams"].items()},
                     "team_mapping_confidence": tl.m.get("team_mapping_confidence"),
                     "duration_min": r(tl.m.get("duration_s", 0) / 60, 1), "wide_minutes": r(len(tl.rows) * tl.dt / 60, 1),
                     "coverage": cov[tl.mid], "team_id_check_strip": chk}
                    for tl, chk in zip(tls, checks)],
        "coverage_summary": {"matches": len(tls), "wide_minutes_total": r(wide_min, 1),
                             "episodes": len(eps), "phases_seen": dict(Counter(e["phase"] for e in eps))},
        "item1_ball_zone_share": zones,
        "item2_structures": shapes,
        "item3_patterns": pats,
        "item4_goals": goals,
        "item5_tempo": {"team": bm, "team_samples": team_tempo["_samples"],
                        "opponents_avg": {k: v for k, v in opp_tempo.items()}, "per_match": per_match,
                        "_note": "baseline = scripts/pipeline/data/league_baseline.json (초기 상수 + 분석할 때마다 누적). "
                                 "percentile 은 정규분포 가정, top_pct = 상위 N%."},
        "item6_key_players": kp,
        "lineups": lineup_all, "lineup_slot_map": {k: f"#{v['no']} {v['name']}" for k, v in smap.items()},
        "item7_dribble_candidates": dribs,
        "item7_duel_candidates": duels,
        "strength_signals": strength_signals(zones, shapes, bm, kp, dribs, duels, goals),
        "strips": sorted(f"strips/{p.name}" for p in strips_dir.glob("*.jpg")),
        "limits": [
            "TV 중계는 한 화면에 보통 10~18명만 잡힘: 평균 배치는 보이는 선수 기준 역할 정렬(Hungarian) 결과.",
            "공 검출은 YOLOv8n COCO 'sports ball' 기반이라 공중볼·원거리 공은 놓침 → 소유/패스 수는 추정치.",
            "등번호는 선명하고 큰 선수만 OCR → 신뢰도 0.7 미만은 포지션 슬롯으로 대체(crop 스트립으로 육안 확인).",
            "득점 시점은 스코어보드 OCR 변화 + 관중 함성 피크 추정, 리플레이 구간은 제외됨.",
        ],
    }
    if not args.no_baseline_update:
        update_baseline(base, per_match)
    out = work / "aggregated_raw.json"
    dump_json(out, agg, indent=1)
    log(f"완료 → {out}  (스트립 {len(agg['strips'])}장: {strips_dir})")
    return out


if __name__ == "__main__":
    main()
