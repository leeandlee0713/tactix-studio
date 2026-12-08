"""Landscape analysis coordinates -> portrait board coordinates (TactiX v3, 1-6).

Analysis uses the broadcast view: x 0..105 m left -> right, y 0..68 m far touchline -> near side.
For drawing, the team being shown always attacks up the board:

* team attacking left -> right:  vx = y,  vy = 105 - x
* team attacking right -> left:  rotate 180 deg first (x' = 105 - x, y' = 68 - y), then the same.

Both are rotations, never mirrors, so a team's right winger stays on the right of the board.
"""
from __future__ import annotations

from app.config import PITCH_L, PITCH_W


def to_vertical(x_team: float, y_team: float) -> tuple[float, float]:
    """Team coordinates (team attacks +x) -> vertical board metres (vx 0..68, vy 0..105, attack = up)."""
    return y_team, PITCH_L - x_team


def raw_to_vertical(x: float, y: float, attacks_ltr: bool) -> tuple[float, float]:
    if not attacks_ltr:
        x, y = PITCH_L - x, PITCH_W - y
    return to_vertical(x, y)
