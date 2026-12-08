"""Post-cut ID reconnection candidate ranking & auto-merge (SPEC 8.1.7)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np


@dataclass
class TrackSummary:
    track_id: int
    team: str
    t_start: float
    t_end: float
    start_pos: tuple[float, float]
    end_pos: tuple[float, float]
    jersey_num: int | None
    jersey_conf: float
    role_slot: int
    lab_color: np.ndarray | None = None


def propose_id_merges(
    tracks: list[TrackSummary],
    auto_merge_jersey_conf: float = 0.75,
) -> dict[str, Any]:
    """
    Rank post-cut reconnection candidates in order:
      1) Matching jersey_num (OCR) -> auto-merge if conf >= threshold
      2) Matching role_slot (with same team and disjoint non-overlapping time)
      3) Spatial + Lab appearance proximity
    Returns `{"auto_merges": [...], "candidates": [...]}`.
    """
    ordered = sorted(tracks, key=lambda tr: tr.t_start)
    auto_merges: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []
    merged_away: set[int] = set()

    for i, prev in enumerate(ordered):
        if prev.track_id in merged_away:
            continue
        best_cand: tuple[float, TrackSummary, str] | None = None
        for nxt in ordered[i + 1 :]:
            if nxt.track_id in merged_away or nxt.track_id == prev.track_id:
                continue
            if nxt.team != prev.team or prev.team == "none":
                continue
            # Disjoint in time (nxt starts after prev ends, allowing tiny 0.2s tolerance)
            if nxt.t_start < prev.t_end - 0.2:
                continue

            score = 0.0
            reason = "appearance_proximity"
            if prev.jersey_num is not None and nxt.jersey_num is not None:
                if prev.jersey_num == nxt.jersey_num:
                    score += 100.0 + min(prev.jersey_conf, nxt.jersey_conf) * 20.0
                    reason = "ocr_jersey_match"
                else:
                    continue  # Conflicting high-confidence jerseys cannot merge

            if prev.role_slot >= 0 and prev.role_slot == nxt.role_slot:
                score += 40.0
                if reason == "appearance_proximity":
                    reason = "role_slot_match"

            dist = float(np.hypot(nxt.start_pos[0] - prev.end_pos[0], nxt.start_pos[1] - prev.end_pos[1]))
            score += max(0.0, 20.0 - dist * 0.5)

            if prev.lab_color is not None and nxt.lab_color is not None:
                cd = float(np.linalg.norm(prev.lab_color - nxt.lab_color))
                score += max(0.0, 10.0 - cd * 0.2)

            if best_cand is None or score > best_cand[0]:
                best_cand = (score, nxt, reason)

        if best_cand is not None:
            sc, nxt, reason = best_cand
            if reason == "ocr_jersey_match" and min(prev.jersey_conf, nxt.jersey_conf) >= auto_merge_jersey_conf:
                auto_merges.append({"into": prev.track_id, "from": [nxt.track_id], "t": round(nxt.t_start, 3)})
                merged_away.add(nxt.track_id)
            else:
                candidates.append(
                    {
                        "into": prev.track_id,
                        "from_id": nxt.track_id,
                        "t": round(nxt.t_start, 3),
                        "team": prev.team,
                        "score": round(sc, 2),
                        "reason": reason,
                    }
                )

    return {"auto_merges": auto_merges, "candidates": candidates}
