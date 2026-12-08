"""Team classes and cross-shot re-identification.

Team classes: HOME, AWAY, GK_HOME, GK_AWAY, REF (shirt-colour palette from app.vision.team_roster; colours that
fit neither outfield kit are a goalkeeper when the person stands in a penalty area, otherwise a referee).

Re-identification across shots: tracker ids restart at every cut, so identity is carried by the formation slot.
``SlotReID`` keeps track_id -> slot within a shot (majority vote) and hands new tracks to the imputer's slot
matching. ``appearance`` and ``jersey`` hooks let an embedding model or jersey OCR override the slot when they
are confident (interfaces only: the default implementations return None).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Protocol

import numpy as np

from app.vision.team_roster import Palette, _nearest_team

TEAM_CLASSES = ("HOME", "AWAY", "GK_HOME", "GK_AWAY", "REF")


def team_class(palette: Palette | None, feat: np.ndarray | None, x: float, y: float, home_key: str, home_ltr: bool, det_cls: str = "player") -> str:
    """One of TEAM_CLASSES for a detection at pitch (x, y)."""
    if det_cls == "referee":
        return "REF"
    in_left_box = x < 17.5 and 12.0 < y < 56.0
    in_right_box = x > 87.5 and 12.0 < y < 56.0
    # the goalkeeper of the team that defends the left goal is the home keeper when home attacks left-to-right
    gk_side = ("GK_HOME" if home_ltr else "GK_AWAY") if in_left_box else (("GK_AWAY" if home_ltr else "GK_HOME") if in_right_box else None)
    if det_cls == "goalkeeper" and gk_side:
        return gk_side
    if palette is None or feat is None:
        return "HOME" if x < 52.5 else "AWAY"
    j, _, ratio = _nearest_team(palette, feat)
    if ratio > 2.6:
        return gk_side or "REF"
    key = ("team_a", "team_b")[j]
    return "HOME" if key == home_key else "AWAY"


def side_of(cls: str) -> str | None:
    return "home" if cls in ("HOME", "GK_HOME") else "away" if cls in ("AWAY", "GK_AWAY") else None


class AppearanceEmbedder(Protocol):
    def embed(self, crop_bgr: np.ndarray) -> np.ndarray | None: ...


class JerseyReader(Protocol):
    def read(self, crop_bgr: np.ndarray) -> tuple[int, float] | None: ...


class SlotReID:
    """track_id -> formation slot within a shot; reset at every cut."""

    def __init__(self, embedder: AppearanceEmbedder | None = None, jersey: JerseyReader | None = None) -> None:
        self.votes: dict[tuple[str, int], Counter] = defaultdict(Counter)
        self.embedder = embedder
        self.jersey = jersey
        self.jersey_to_slot: dict[tuple[str, int], int] = {}

    def new_shot(self) -> None:
        self.votes.clear()

    def slot_for(self, team: str, track_id: int, jersey_num: int = -1) -> int:
        if jersey_num > 0 and (team, jersey_num) in self.jersey_to_slot:
            return self.jersey_to_slot[(team, jersey_num)]
        c = self.votes.get((team, track_id))
        if not c:
            return -1
        slot, n = c.most_common(1)[0]
        return slot if n >= 2 or len(c) == 1 else -1

    def observe(self, team: str, track_id: int, slot: int, jersey_num: int = -1) -> None:
        if slot < 0:
            return
        self.votes[(team, track_id)][slot] += 1
        if jersey_num > 0:
            self.jersey_to_slot[(team, jersey_num)] = slot

    @staticmethod
    def dedupe(players: list[dict[str, Any]]) -> None:
        """Two tracks claiming one slot: the less confident one is re-matched (slot -1)."""
        best: dict[int, dict[str, Any]] = {}
        for p in players:
            s = int(p.get("slot", -1))
            if s < 0:
                continue
            if s in best:
                loser = p if p["confidence"] < best[s]["confidence"] else best[s]
                if loser is best[s]:
                    best[s] = p
                loser["slot"] = -1
            else:
                best[s] = p
