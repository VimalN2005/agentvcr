"""Smoke test for AgentVCR record vs replay benchmark harness."""

from __future__ import annotations

from benchmarks.bench_replay import run_benchmark


def test_benchmark_replay_is_faster_than_live() -> None:
    metrics = run_benchmark(num_steps=4, simulated_llm_delay_s=0.015)
    assert metrics["steps"] == 8.0
    assert metrics["saved_cost_usd"] > 0
    assert metrics["replay_ms"] < metrics["record_ms"]
