"""Tests for Day 20 ReplayTimingMode profiles (instant, recorded, scaled)."""

from __future__ import annotations

import time
from pathlib import Path

from agentvcr import AgentVCR, ReplayTimingMode, tool


def test_replay_timing_modes_instant_vs_scaled(tmp_path: Path) -> None:
    vcr = AgentVCR(db_path=tmp_path / "timing.db")

    @tool
    def slow_lookup(x: str) -> str:
        time.sleep(0.06)
        return f"res:{x}"

    with vcr.record("slow-trace"):
        assert slow_lookup("a") == "res:a"

    t0 = time.perf_counter()
    with vcr.replay("slow-trace", timing_mode=ReplayTimingMode.INSTANT):
        assert slow_lookup("a") == "res:a"
    instant_s = time.perf_counter() - t0
    assert instant_s < 0.03

    t1 = time.perf_counter()
    with vcr.replay("slow-trace", timing_mode=ReplayTimingMode.SCALED, time_scale=0.5):
        assert slow_lookup("a") == "res:a"
    scaled_s = time.perf_counter() - t1
    assert scaled_s >= 0.02
    vcr.close()
