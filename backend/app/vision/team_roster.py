"""Team colours, goalkeepers, referees and the 22-player roster for broadcast footage.

Steps (applied to all rows of a clip after positions are known):

1. Shirt colour per detection: the shirt centre of the box (height 20-55 %, width 25-75 %), turf pixels
   removed, median in CIE Lab with a*/b* weighted over lightness so shade and sunlight matter less.
2. Palette: weighted k-means over those colours. The two largest clusters are the two teams.
3. Per track: the team whose colour is closest. A track far from both team colours is
   * a goalkeeper when it stays near a goal (x < 16.5 or x > 88.5 most of the time), given to the team
     that defends that goal,
   * a referee when it stays away from the goals (excluded from every tactical metric),
   * otherwise left out (unclear colour, usually a merged or partial box).
4. At most 11 per team per frame (longest tracks win; the rest are duplicates or people at the edge).
5. Re-identification: a track that ends and a same-team track that starts soon after, within running
   distance and with a similar shirt, are joined so ids do not multiply after crossings or occlusion.
"""
from __future__ import annotations

import base64
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from app.config import PITCH_L

# Lab weights: lightness counts less than colour so shadows and sunlight split teams less often
FEAT_W = np.array([0.35, 1.0, 1.0])
GOAL_ZONE_X = 16.5
MAX_PER_TEAM = 11
REID_MAX_GAP_SEC = 2.5
REID_MAX_SPEED_MPS = 9.0
REID_MAX_COLOUR = 18.0


def torso_feature(bgr: np.ndarray, box: tuple[float, float, float, float]) -> tuple[np.ndarray | None, np.ndarray | None]:
    """(weighted Lab feature, BGR shirt crop) of one detection, or (None, None) when too small."""
    h_img, w_img = bgr.shape[:2]
    x1, y1, x2, y2 = (int(round(v)) for v in box)
    x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w_img, x2), min(h_img, y2)
    bw, bh = x2 - x1, y2 - y1
    if bw < 4 or bh < 8:
        return None, None
    crop = bgr[y1 + int(bh * 0.20) : y1 + max(int(bh * 0.55), int(bh * 0.20) + 1), x1 + int(bw * 0.25) : x1 + max(int(bw * 0.75), int(bw * 0.25) + 1)]
    if crop.size == 0:
        return None, None
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    turf = cv2.inRange(hsv, np.array([28, 40, 30]), np.array([92, 255, 255])) > 0
    lab = cv2.cvtColor(crop, cv2.COLOR_BGR2Lab).reshape(-1, 3).astype(np.float64)
    px = lab[~turf.reshape(-1)]
    if len(px) < 4:
        return None, None
    med = np.median(px, axis=0)
    # OpenCV 8-bit Lab -> CIE scale (L 0..100, a/b centred on 0)
    cie = np.array([med[0] * 100.0 / 255.0, med[1] - 128.0, med[2] - 128.0])
    return cie * FEAT_W, crop


def feature_to_hex(feat: np.ndarray) -> str:
    cie = np.asarray(feat, dtype=np.float64) / FEAT_W
    lab8 = np.array([[[cie[0] * 255.0 / 100.0, cie[1] + 128.0, cie[2] + 128.0]]], dtype=np.float32)
    lab8 = np.clip(lab8, 0, 255).astype(np.uint8)
    b, g, r = cv2.cvtColor(lab8, cv2.COLOR_Lab2BGR)[0, 0]
    return f"#{int(r):02x}{int(g):02x}{int(b):02x}"


def _kmeans(X: np.ndarray, w: np.ndarray, k: int, seed: int = 7) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    # k-means++ seeding, weighted
    centers = [X[rng.choice(len(X), p=w / w.sum())]]
    for _ in range(1, k):
        d = np.min([np.sum((X - c) ** 2, axis=1) for c in centers], axis=0) * w
        if d.sum() <= 0:
            break
        centers.append(X[rng.choice(len(X), p=d / d.sum())])
    C = np.array(centers)
    for _ in range(40):
        lab = np.argmin(((X[:, None, :] - C[None]) ** 2).sum(-1), axis=1)
        newC = np.array([np.average(X[lab == j], axis=0, weights=w[lab == j]) if np.any(lab == j) else C[j] for j in range(len(C))])
        if np.allclose(newC, C):
            break
        C = newC
    lab = np.argmin(((X[:, None, :] - C[None]) ** 2).sum(-1), axis=1)
    return C, lab


@dataclass
class Palette:
    team_centers: np.ndarray  # (2, 3): index 0 = "team_a", 1 = "team_b"
    team_spread: np.ndarray  # (2,)
    others: list[np.ndarray] = field(default_factory=list)
    shares: list[float] = field(default_factory=list)  # team_a, team_b, others...


def _same_kit(a: np.ndarray, b: np.ndarray) -> bool:
    """Two colour clusters that are one kit split by light and shade (same hue family, both coloured)."""
    ca, cb = a / FEAT_W, b / FEAT_W
    chroma_a, chroma_b = float(np.hypot(ca[1], ca[2])), float(np.hypot(cb[1], cb[2]))
    if float(np.linalg.norm(a - b)) < 8.0:
        return True
    if chroma_a < 8.0 or chroma_b < 8.0:
        return False  # white, grey, black kits are told apart by lightness
    ha, hb = np.degrees(np.arctan2(ca[2], ca[1])), np.degrees(np.arctan2(cb[2], cb[1]))
    dh = abs((ha - hb + 180.0) % 360.0 - 180.0)
    return dh < 25.0 and abs(ca[0] - cb[0]) < 25.0


def fit_palette(feats: list[np.ndarray], weights: list[float] | None = None) -> Palette | None:
    if len(feats) < 6:
        return None
    X = np.vstack(feats)
    w = np.asarray(weights if weights is not None else np.ones(len(X)), dtype=np.float64)
    k = 5 if len(X) >= 15 else 2
    C, lab = _kmeans(X, w, k)
    # One kit often splits into a sunlit and a shaded cluster: merge those before picking the two teams,
    # otherwise both "teams" can be the same shirt and the real second team ends up excluded.
    mass = np.array([w[lab == j].sum() for j in range(len(C))])
    group = list(range(len(C)))
    for j in np.argsort(-mass):
        for i in np.argsort(-mass):
            if i == j:
                break
            if group[i] == i and mass[i] > 0 and mass[j] > 0 and _same_kit(C[i], C[j]):
                group[j] = i
                break
    roots = sorted({group[j] for j in range(len(C))})
    new_lab = np.array([roots.index(group[l]) for l in lab])
    C = np.array([np.average(X[new_lab == r], axis=0, weights=w[new_lab == r]) if np.any(new_lab == r) else C[roots[r]] for r in range(len(roots))])
    lab = new_lab
    if len(C) < 2:
        return None
    mass = np.array([w[lab == j].sum() for j in range(len(C))])
    order = np.argsort(-mass)
    t0, t1 = order[0], order[1]
    spreads = []
    for j in (t0, t1):
        d = np.linalg.norm(X[lab == j] - C[j], axis=1)
        spreads.append(max(6.0, float(np.percentile(d, 80))) if len(d) else 10.0)
    others = [C[j] for j in order[2:] if mass[j] > 0]
    tot = mass.sum()
    return Palette(
        team_centers=np.array([C[t0], C[t1]]),
        team_spread=np.array(spreads),
        others=others,
        shares=[float(mass[j] / tot) for j in order if mass[j] > 0],
    )


def palette_preview(palette: Palette, samples: list[tuple[np.ndarray, np.ndarray]], home: str) -> dict[str, Any]:
    """Colours and shirt thumbnails for the "which one is your team?" step."""

    def thumbs(center: np.ndarray, n: int = 3) -> list[str]:
        ranked = sorted(samples, key=lambda s: float(np.linalg.norm(s[0] - center)))[:n]
        out = []
        for _, crop in ranked:
            c = cv2.resize(crop, (40, int(40 * crop.shape[0] / max(1, crop.shape[1])) or 40), interpolation=cv2.INTER_NEAREST)
            ok, buf = cv2.imencode(".jpg", c, [cv2.IMWRITE_JPEG_QUALITY, 80])
            if ok:
                out.append("data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii"))
        return out

    teams = []
    for i, key in enumerate(("team_a", "team_b")):
        teams.append({"key": key, "hex": feature_to_hex(palette.team_centers[i]), "share": round(palette.shares[i], 3), "thumbs": thumbs(palette.team_centers[i])})
    others = [{"hex": feature_to_hex(c), "thumbs": thumbs(c, 2)} for c in palette.others]
    return {"teams": teams, "excluded": others, "home": home}


def _nearest_team(palette: Palette, f: np.ndarray) -> tuple[int, float, float]:
    d = np.linalg.norm(palette.team_centers - f, axis=1)
    j = int(np.argmin(d))
    return j, float(d[j]), float(d[j] / palette.team_spread[j])


def assign_roster(rows: list[dict[str, Any]], palette: Palette, home: str | None = None) -> dict[str, Any]:
    """Set ``team`` / ``cls`` on player rows (in place) and drop rows beyond the 22-player roster.

    Rows need ``t``, ``track_id``, ``x``, ``y`` and ``_feat`` (may be None). ``home`` is "team_a" or
    "team_b"; when None the team defending the left goal (smaller mean x) becomes home.
    Returns a summary with the chosen home key and counts.
    """
    people = [r for r in rows if r.get("cls") != "ball"]
    by_track: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for r in people:
        by_track[int(r["track_id"])].append(r)

    info: dict[int, dict[str, Any]] = {}
    for tid, rs in by_track.items():
        fs = [r["_feat"] for r in rs if r.get("_feat") is not None]
        xs = np.array([r["x"] for r in rs])
        info[tid] = {
            "feat": np.median(np.vstack(fs), axis=0) if fs else None,
            "n": len(rs),
            "mean_x": float(xs.mean()),
            "goal_frac": float(np.mean((xs < GOAL_ZONE_X) | (xs > PITCH_L - GOAL_ZONE_X))),
            "t0": min(r["t"] for r in rs),
            "t1": max(r["t"] for r in rs),
        }

    # 1. team per track by shirt colour
    label: dict[int, str] = {}
    for tid, inf in info.items():
        if inf["feat"] is None:
            label[tid] = "unknown"
            continue
        j, d, rel = _nearest_team(palette, inf["feat"])
        label[tid] = ("team_a", "team_b")[j] if rel <= 2.2 else "odd"

    # which team defends the left goal: smaller weighted mean x of its outfield tracks
    def team_mean_x(key: str) -> float:
        xs = [(info[t]["mean_x"], info[t]["n"]) for t, k in label.items() if k == key]
        return float(np.average([a for a, _ in xs], weights=[b for _, b in xs])) if xs else PITCH_L / 2

    left_team = "team_a" if team_mean_x("team_a") <= team_mean_x("team_b") else "team_b"
    right_team = "team_b" if left_team == "team_a" else "team_a"
    if home not in ("team_a", "team_b"):
        home = left_team
    to_side = {home: "home", ("team_b" if home == "team_a" else "team_a"): "away"}

    # 2. odd colours: goalkeepers near a goal, referees elsewhere
    gk_tracks: dict[str, list[int]] = {"left": [], "right": []}
    n_ref = 0
    for tid, k in list(label.items()):
        if k != "odd":
            continue
        inf = info[tid]
        if inf["goal_frac"] >= 0.6:
            gk_tracks["left" if inf["mean_x"] < PITCH_L / 2 else "right"].append(tid)
            label[tid] = "gk"
        else:
            label[tid] = "referee"
            n_ref += 1
    gk_team = {}
    for side, tids in gk_tracks.items():
        owner = left_team if side == "left" else right_team
        for tid in tids:
            gk_team[tid] = owner

    # 3. write labels
    for tid, rs in by_track.items():
        k = label[tid]
        for r in rs:
            if k in ("team_a", "team_b"):
                r["team"] = to_side[k]
                r["cls"] = "player" if r.get("cls") != "goalkeeper" else "goalkeeper"
            elif k == "gk":
                r["team"] = to_side[gk_team[tid]]
                r["cls"] = "goalkeeper"
            elif k == "referee":
                r["team"] = "none"
                r["cls"] = "referee"
            else:
                r["team"] = "none"
                r["_drop"] = True

    # 4. re-identification within each team
    merges = _reid(by_track, info, label, gk_team, to_side)

    # 5. at most 11 per team per frame: the goalkeeper first, then longest tracks
    length = defaultdict(int)
    for r in people:
        length[int(r["track_id"])] += 1
    per_frame: dict[tuple[float, str], list[dict[str, Any]]] = defaultdict(list)
    for r in people:
        if r.get("_drop") or r["team"] not in ("home", "away"):
            continue
        per_frame[(round(float(r["t"]), 4), r["team"])].append(r)
    capped = 0
    for rs in per_frame.values():
        if len(rs) > MAX_PER_TEAM:
            rs.sort(key=lambda r: (r.get("cls") != "goalkeeper", -length[int(r["track_id"])],
                                   int(r["track_id"])))
            gk_seen = False
            for r in rs:
                if r.get("cls") == "goalkeeper":
                    if gk_seen:
                        r["cls"] = "player"
                    gk_seen = True
            for r in rs[MAX_PER_TEAM:]:
                r["_drop"] = True
                capped += 1

    before = len(rows)
    rows[:] = [r for r in rows if not r.get("_drop")]
    for r in rows:
        r.pop("_feat", None)
    return {
        "home": home,
        "referee_tracks": n_ref,
        "goalkeeper_tracks": len(gk_team),
        "reid_merges": merges,
        "capped_rows": capped,
        "dropped_rows": before - len(rows),
    }


def _reid(by_track, info, label, gk_team, to_side) -> int:
    """Join a track that ended with a same-team track that started shortly after nearby."""

    def side_of(tid: int) -> str | None:
        k = label[tid]
        if k in ("team_a", "team_b"):
            return to_side[k] + ("_gk" if False else "")
        if k == "gk":
            return to_side[gk_team[tid]] + "_gk"
        return None

    ends = {tid: max(by_track[tid], key=lambda r: r["t"]) for tid in by_track}
    starts = {tid: min(by_track[tid], key=lambda r: r["t"]) for tid in by_track}
    cand = []
    tids = [t for t in by_track if side_of(t)]
    for a in tids:
        for b in tids:
            if a == b or side_of(a) != side_of(b):
                continue
            gap = starts[b]["t"] - ends[a]["t"]
            if not (0 < gap <= REID_MAX_GAP_SEC):
                continue
            dist = float(np.hypot(starts[b]["x"] - ends[a]["x"], starts[b]["y"] - ends[a]["y"]))
            if dist > REID_MAX_SPEED_MPS * gap + 2.0:
                continue
            fa, fb = info[a]["feat"], info[b]["feat"]
            col = float(np.linalg.norm(fa - fb)) if fa is not None and fb is not None else REID_MAX_COLOUR
            if col > REID_MAX_COLOUR:
                continue
            cand.append((dist / (REID_MAX_SPEED_MPS * gap + 2.0) + col / REID_MAX_COLOUR + gap / REID_MAX_GAP_SEC, a, b))
    cand.sort()
    root: dict[int, int] = {}
    used_end, used_start = set(), set()

    def find(t: int) -> int:
        while t in root:
            t = root[t]
        return t

    merges = 0
    for _, a, b in cand:
        if a in used_end or b in used_start:
            continue
        ra = find(a)
        # the joined track must not overlap in time with b
        if info[b]["t0"] <= max(info[x]["t1"] for x in by_track if find(x) == ra):
            continue
        root[b] = ra
        used_end.add(a)
        used_start.add(b)
        merges += 1
    for tid in list(by_track):
        r = find(tid)
        if r != tid:
            for row in by_track[tid]:
                row["track_id"] = r
    return merges
