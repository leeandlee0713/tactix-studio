"""Scoreboard / watermark / caption-banner mask learned from the footage.

Broadcast graphics stay still while the picture moves: pixels in the top 20 % or bottom 25 % of the frame with
low temporal variance that are not grass are overlay. Detections whose foot point falls on the mask are dropped,
and the bands it covers are cut from the field-of-view polygon. Without enough frames a default top-left
scoreboard box is used.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

THUMB_W, THUMB_H = 192, 108
TOP_BAND, BOTTOM_BAND = 0.20, 0.25


def grass_mask(bgr: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    return cv2.inRange(hsv, (32, 40, 35), (88, 255, 255)) > 0


@dataclass
class OverlayMask:
    mask: np.ndarray  # THUMB_H x THUMB_W bool
    top_cut: float  # fraction of the frame height covered by a full-width top banner (0 if none)
    bottom_cut: float
    learned: bool

    def contains(self, u: float, v: float, width: int, height: int) -> bool:
        x = int(min(THUMB_W - 1, max(0, u / max(1, width) * THUMB_W)))
        y = int(min(THUMB_H - 1, max(0, v / max(1, height) * THUMB_H)))
        return bool(self.mask[y, x])

    def coverage(self) -> float:
        return float(self.mask.mean())


def default_mask() -> OverlayMask:
    m = np.zeros((THUMB_H, THUMB_W), bool)
    m[: int(0.12 * THUMB_H), : int(0.30 * THUMB_W)] = True  # usual scoreboard spot
    return OverlayMask(m, 0.0, 0.0, False)


class OverlayMaskBuilder:
    """Keeps small thumbnails (reservoir of ``cap``) so the mask can be built from tactical shots only:
    replays and close-ups move or hide the scoreboard and would blur the statistics."""

    def __init__(self, min_frames: int = 30, cap: int = 1500) -> None:
        self.items: list[tuple[float, np.ndarray, np.ndarray]] = []
        self.min_frames = min_frames
        self.cap = cap
        self.seen = 0
        self._rng = np.random.default_rng(5)

    def add(self, t: float, bgr: np.ndarray) -> None:
        small = cv2.resize(bgr, (THUMB_W, THUMB_H), interpolation=cv2.INTER_AREA)
        item = (t, cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), grass_mask(small))
        self.seen += 1
        if len(self.items) < self.cap:
            self.items.append(item)
        else:
            j = int(self._rng.integers(0, self.seen))
            if j < self.cap:
                self.items[j] = item

    def build(self, keep=lambda t: True) -> OverlayMask:
        use = [(g, m) for t, g, m in self.items if keep(t)]
        if len(use) < self.min_frames:
            return default_mask()
        G = np.stack([g for g, _ in use]).astype(np.float32)
        std = G.std(axis=0)
        grass_share = np.stack([m for _, m in use]).mean(axis=0)
        still = (std < 9.0) & (grass_share < 0.3)
        band = np.zeros_like(still)
        band[: int(TOP_BAND * THUMB_H)] = True
        band[int((1 - BOTTOM_BAND) * THUMB_H) :] = True
        m = (still & band).astype(np.uint8)
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
        m = cv2.dilate(m, np.ones((3, 5), np.uint8)) > 0
        rows = m.mean(axis=1)
        top_cut = 0.0
        for y in range(int(TOP_BAND * THUMB_H)):
            if rows[y] > 0.6:
                top_cut = (y + 1) / THUMB_H
        bottom_cut = 0.0
        for y in range(THUMB_H - 1, int((1 - BOTTOM_BAND) * THUMB_H), -1):
            if rows[y] > 0.6:
                bottom_cut = (THUMB_H - y) / THUMB_H
        return OverlayMask(m, round(top_cut, 3), round(bottom_cut, 3), True)
