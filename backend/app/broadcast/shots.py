"""Shot boundary detection and shot classification for broadcast footage.

Per sampled frame (on a 320 px thumbnail): grass share, the row where the turf starts, the tallest non-grass
blob standing on the turf (a player's height relative to the frame), and an HSV histogram for cut detection.
Frames between two cuts form a shot, classified from its medians:

* OTHER      grass < 0.25 (crowd, bench, studio, graphics)
* CLOSEUP    a blob taller than 30 % of the frame, or grass < 0.45 with a blob over 18 %
* LOW_ANGLE  turf starts below 42 % of the frame height with mid-size players
* REPLAY     a wide-looking shot under 15 s that follows a close-up / other shot and is bracketed by a
             rapid cut (logo wipe) or followed by another close-up
* MAIN_WIDE  everything else with enough grass: the tactical camera

Only MAIN_WIDE goes to tracking and homography; the rest become ``non_tactical_segments``.
These are transparent rules; ``classify_shots`` is the seam for a learned classifier.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from app.broadcast.overlay_mask import grass_mask

SHOT_TYPES = ("MAIN_WIDE", "CLOSEUP", "LOW_ANGLE", "REPLAY", "OTHER")


@dataclass
class FrameFeat:
    t: float
    grass: float
    turf_top: float
    blob_h: float
    cut: bool


@dataclass
class Shot:
    start: float
    end: float
    shot_type: str = "MAIN_WIDE"
    feats: list[FrameFeat] = field(default_factory=list)
    wipe_in: bool = False  # a flash / logo wipe (very short shot) right before this shot
    wipe_out: bool = False  # ... right after it

    @property
    def duration(self) -> float:
        return self.end - self.start

    def to_dict(self) -> dict:
        return {"start": round(self.start, 2), "end": round(self.end, 2), "shot_type": self.shot_type}


class ShotFeatureExtractor:
    def __init__(self, cut_threshold: float = 0.45, thumb_w: int = 320) -> None:
        self.prev_hist: np.ndarray | None = None
        self.cut_threshold = cut_threshold
        self.thumb_w = thumb_w

    def __call__(self, t: float, bgr: np.ndarray) -> FrameFeat:
        h0, w0 = bgr.shape[:2]
        th = max(2, int(round(h0 * self.thumb_w / max(1, w0))))
        small = cv2.resize(bgr, (self.thumb_w, th), interpolation=cv2.INTER_AREA)
        g = grass_mask(small)
        grass = float(g.mean())
        rows = g.mean(axis=1)
        turf_rows = np.nonzero(rows > 0.5)[0]
        turf_top = float(turf_rows[0] / th) if len(turf_rows) else 1.0
        blob_h = 0.0
        if len(turf_rows):
            non = (~g).astype(np.uint8)
            non[: int(turf_rows[0])] = 0
            n, _, stats, _ = cv2.connectedComponentsWithStats(non, connectivity=8)
            for i in range(1, n):
                x, y, w, h, area = stats[i]
                if w > 0.6 * self.thumb_w or area < 12:
                    continue  # ad boards / far stands / noise
                if h / max(1, w) < 0.8 and h < 0.25 * th:
                    continue  # lines and markings are wide, people are tall
                blob_h = max(blob_h, h / th)
        hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv], [0, 1], None, [30, 16], [0, 180, 0, 256])
        cv2.normalize(hist, hist)
        cut = False
        if self.prev_hist is not None:
            cut = float(cv2.compareHist(self.prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA)) > self.cut_threshold
        self.prev_hist = hist
        return FrameFeat(round(t, 4), round(grass, 4), round(turf_top, 4), round(blob_h, 4), cut)


def split_shots(feats: list[FrameFeat], duration: float, min_shot: float = 0.6) -> list[Shot]:
    if not feats:
        return []
    shots: list[Shot] = [Shot(feats[0].t, feats[0].t, feats=[feats[0]])]
    for f in feats[1:]:
        if f.cut:
            shots[-1].end = f.t
            shots.append(Shot(f.t, f.t, feats=[f]))
        else:
            shots[-1].feats.append(f)
    shots[-1].end = max(duration, feats[-1].t)
    # flashes and wipes shorter than min_shot join the previous shot
    merged: list[Shot] = []
    wipe = False
    for s in shots:
        if merged and s.duration < min_shot:
            merged[-1].end = s.end
            merged[-1].feats.extend(s.feats)
            merged[-1].wipe_out = True
            wipe = True
        else:
            s.wipe_in = wipe
            wipe = False
            merged.append(s)
    return merged


def _base_type(s: Shot) -> str:
    grass = float(np.median([f.grass for f in s.feats]))
    blob = float(np.median([f.blob_h for f in s.feats]))
    top = float(np.median([f.turf_top for f in s.feats]))
    if grass < 0.25:
        return "OTHER"
    if blob > 0.30 or (grass < 0.45 and blob > 0.18):
        return "CLOSEUP"
    if top > 0.42 and 0.08 < blob <= 0.30:
        return "LOW_ANGLE"
    return "MAIN_WIDE"


def classify_shots(shots: list[Shot]) -> list[Shot]:
    for s in shots:
        s.shot_type = _base_type(s)
    for i, s in enumerate(shots):
        if s.shot_type != "MAIN_WIDE" or s.duration >= 15.0 or i == 0:
            continue
        prev, nxt = shots[i - 1], shots[i + 1] if i + 1 < len(shots) else None
        if prev.shot_type == "REPLAY":
            # a wipe after a replay is the way back to live play; a straight cut is another replay angle
            if not (prev.wipe_out or s.wipe_in):
                s.shot_type = "REPLAY"
            continue
        after_break = prev.shot_type in ("CLOSEUP", "OTHER")
        wipe = s.wipe_in or s.wipe_out or prev.wipe_out or prev.duration < 1.5 or (nxt is not None and nxt.duration < 1.5)
        closeup_next = nxt is not None and nxt.shot_type == "CLOSEUP" and s.duration < 12.0
        if after_break and (wipe or closeup_next):
            s.shot_type = "REPLAY"
    return shots


def merge_segments(shots: list[Shot]) -> list[dict]:
    """Neighbouring shots of one type become one timeline segment (shot boundaries stay in ``shots``)."""
    out: list[dict] = []
    for s in shots:
        if out and out[-1]["shot_type"] == s.shot_type and abs(out[-1]["end"] - round(s.start, 2)) < 0.011:
            out[-1]["end"] = round(s.end, 2)
        else:
            out.append(s.to_dict())
    return out


def shot_type_at(shots: list[Shot], t: float) -> str:
    lo, hi = 0, len(shots) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if shots[mid].end <= t:
            lo = mid + 1
        elif shots[mid].start > t:
            hi = mid - 1
        else:
            return shots[mid].shot_type
    return shots[-1].shot_type if shots and t >= shots[-1].end else "OTHER"
