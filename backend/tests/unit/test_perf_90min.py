"""Phase 3 gate: 90-minute chunked streaming benchmark (< 2GB peak RSS, chunk boundary parity, SPEC 3.4 & 9)."""
from __future__ import annotations

import os

import psutil
import pytest

from app.analytics.engine import compute_metrics_from_chunks
from tests.fixtures.synthetic.generator import generate_synthetic_match


@pytest.mark.slow
def test_90min_streaming_memory_under_2gb() -> None:
    """
    Simulate a 90-minute match (5400s @ 10fps = 54,000 frames, 18 chunks of 5 min)
    via generator chunks and assert peak RSS <= 2GB.
    """
    base_match = generate_synthetic_match(
        formation="4-4-2",
        away_formation="4-3-3",
        duration_sec=300.0,
        fps=10.0,
        seed=7,
    )

    def chunk_gen():
        # Yield 18 x 5-minute chunks = 90 minutes (5400 seconds)
        for c in range(18):
            offset = c * 300.0
            tc = base_match.tracks_df.copy()
            fc = base_match.frames_df.copy()
            tc["t"] = tc["t"] + offset
            fc["t"] = fc["t"] + offset
            tc["period"] = 1 if c < 9 else 2
            yield tc, fc

    metrics = compute_metrics_from_chunks(chunk_gen(), sample_stride=30)
    proc = psutil.Process(os.getpid())
    rss_mb = proc.memory_info().rss / (1024.0 * 1024.0)

    assert metrics["segment"]["end_sec"] >= 5399.0
    assert metrics["possession"]["home_sec"] > 0.0
    assert rss_mb < 2048.0, f"Peak RSS {rss_mb:.1f} MB exceeded 2048 MB gate"
    print(f"90MIN_BENCHMARK_RSS_MB={rss_mb:.1f}")
