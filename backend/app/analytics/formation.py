"""Formation line splitting (FCY splitLines port) & confidence (SPEC 8.2.2)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from app.config import analytics_config


@dataclass
class LineSplitResult:
    sizes: list[int]
    cost: float


def split_lines_dp(xs_sorted: list[float] | np.ndarray, num_lines: int) -> LineSplitResult:
    """
    Port of FCY `splitLines(ys, L)` (js_analysis.js:200-219).
    `xs_sorted` must be sorted ascending (defensive -> attacking).
    Partition into `num_lines` contiguous non-empty groups minimizing total SSE.
    """
    xs = np.asarray(xs_sorted, dtype=np.float64)
    n = len(xs)
    if num_lines <= 0 or n < num_lines:
        return LineSplitResult(sizes=[n] if n > 0 else [], cost=0.0)

    # Prefix sums for O(1) SSE(i, j)
    ps = np.zeros(n + 1, dtype=np.float64)
    ps2 = np.zeros(n + 1, dtype=np.float64)
    ps[1:] = np.cumsum(xs)
    ps2[1:] = np.cumsum(xs * xs)

    def sse(a: int, b: int) -> float:
        cnt = b - a
        s = ps[b] - ps[a]
        q = ps2[b] - ps2[a]
        return float(q - (s * s) / cnt)

    dp = np.full((num_lines + 1, n + 1), np.inf, dtype=np.float64)
    cut = np.zeros((num_lines + 1, n + 1), dtype=np.int32)
    dp[0, 0] = 0.0

    for line_idx in range(1, num_lines + 1):
        for j in range(line_idx, n + 1):
            for i in range(line_idx - 1, j):
                c = dp[line_idx - 1, i] + sse(i, j)
                if c < dp[line_idx, j]:
                    dp[line_idx, j] = c
                    cut[line_idx, j] = i

    sizes: list[int] = []
    j = n
    for line_idx in range(num_lines, 0, -1):
        prev_j = int(cut[line_idx, j])
        sizes.insert(0, j - prev_j)
        j = prev_j

    return LineSplitResult(sizes=sizes, cost=float(dp[num_lines, n]))


def classify_formation(
    slot_positions: list[tuple[float, float]],
    cfg: dict[str, Any] | None = None,
    sample_sec: float | None = None,
) -> dict[str, Any]:
    """
    Given outfield role-slot positions `(x, y)` in team-relative coordinates
    (x: defensive -> attacking), split into 3 or 4 lines and compute confidence.
    """
    fc = analytics_config(cfg)["formation"]
    min_slots = int(fc["min_slots"])
    cost_per_player = float(fc["four_line_cost_per_player"])
    cost_ratio = float(fc["four_line_cost_ratio"])
    min_sample_sec = float(analytics_config(cfg)["min_sample_sec"])

    if sample_sec is not None and sample_sec < min_sample_sec:
        return {
            "string": None,
            "lines": None,
            "confidence": None,
            "reason": f"Insufficient sample duration ({sample_sec:.1f}s < {min_sample_sec:.1f}s)",
            "groups": [],
        }

    n = len(slot_positions)
    if n < min_slots:
        return {
            "string": None,
            "lines": None,
            "confidence": None,
            "reason": f"Insufficient visible role slots ({n} < {min_slots})",
            "groups": [],
        }

    order = sorted(range(n), key=lambda idx: slot_positions[idx][0])
    xs_sorted = [float(slot_positions[idx][0]) for idx in order]

    s3 = split_lines_dp(xs_sorted, 3)
    chosen = s3
    if n >= min_slots:
        s4 = split_lines_dp(xs_sorted, 4)
        if (s3.cost / n) > cost_per_player and s4.cost < (s3.cost * cost_ratio):
            chosen = s4

    # Build groups sorted by y (left -> right) inside each line
    groups: list[list[int]] = []
    at = 0
    for sz in chosen.sizes:
        grp = sorted(order[at : at + sz], key=lambda idx: slot_positions[idx][1])
        groups.append(grp)
        at += sz

    line_means = [float(np.mean([slot_positions[i][0] for i in g])) for g in groups]
    line_stds = [float(np.std([slot_positions[i][0] for i in g])) if len(g) > 1 else 0.5 for g in groups]
    gaps = [line_means[i + 1] - line_means[i] for i in range(len(line_means) - 1)]
    min_gap = min(gaps) if gaps else 0.0
    mean_std = max(float(np.mean(line_stds)), 1.0)
    raw_conf = min_gap / (mean_std * 4.0)
    confidence = round(float(np.clip(raw_conf, 0.0, 1.0)), 4)

    return {
        "string": "-".join(str(s) for s in chosen.sizes),
        "lines": len(chosen.sizes),
        "confidence": confidence,
        "groups": groups,
    }
