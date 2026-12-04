"""Tests for deterministic agent evaluation & regression assertion helpers."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from agentvcr import (
    AgentVCR,
    MatchMode,
    analyze_trace,
    assert_cost_under,
    assert_no_live_calls,
    assert_no_prompt_drift,
    assert_tool_sequence,
    tool,
)


def test_eval_assertions_pass_and_fail_cleanly(tmp_path: Path) -> None:
    vcr = AgentVCR(db_path=tmp_path / "evals.db")

    @tool
    def step_a() -> str:
        return "a"

    @tool
    def step_b() -> str:
        return "b"

    def mock_llm(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "gpt-4o",
                "choices": [{"message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 500},
            },
        )

    with vcr.record("eval-run"):
        with httpx.Client(transport=httpx.MockTransport(mock_llm)) as c:
            c.post("https://api.openai.com/v1/chat/completions", json={"messages": [{"content": "hello world"}]})
        step_a()
        step_b()

    with vcr.replay("eval-run", match_mode=MatchMode.STRICT) as rep:
        with httpx.Client(transport=httpx.MockTransport(mock_llm)) as c:
            c.post("https://api.openai.com/v1/chat/completions", json={"messages": [{"content": "hello world"}]})
        step_a()
        step_b()

    assert_no_live_calls(rep)
    assert_no_prompt_drift(rep)
    meta, steps = vcr.store.get_trace("eval-run")
    report = analyze_trace(meta, steps)
    assert_cost_under(report, 0.10)
    assert_tool_sequence(steps, ["step_a", "step_b"])

    with pytest.raises(AssertionError, match="exceeds budget"):
        assert_cost_under(report, 0.0001)
    with pytest.raises(AssertionError, match="Expected tool sequence"):
        assert_tool_sequence(steps, ["step_b", "step_a"])

    # Fuzzy replay triggers drift_events -> assert_no_prompt_drift fails
    with vcr.replay("eval-run", match_mode=MatchMode.FUZZY, min_similarity=0.7) as fuzzy_rep:
        with httpx.Client(transport=httpx.MockTransport(mock_llm)) as c:
            c.post("https://api.openai.com/v1/chat/completions", json={"messages": [{"content": "hello world!"}]})
        step_a()
        step_b()

    with pytest.raises(AssertionError, match="prompt drift"):
        assert_no_prompt_drift(fuzzy_rep)
    vcr.close()
