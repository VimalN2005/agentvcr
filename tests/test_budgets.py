"""Tests for BudgetConfig step, cost, and latency guardrails."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from agentvcr import AgentVCR, BudgetConfig, BudgetExceededError, tool


def test_budget_max_steps_and_cost_guardrails(tmp_path: Path) -> None:
    vcr = AgentVCR(db_path=tmp_path / "budget.db")

    @tool
    def tick(n: int) -> int:
        return n

    def mock_llm(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "gpt-4o",
                "choices": [{"message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 5000, "completion_tokens": 2000},
            },
        )

    with pytest.raises(BudgetExceededError, match="Step budget exceeded"):
        with vcr.record("too-many-steps", budget=BudgetConfig(max_steps=2)):
            tick(1)
            tick(2)
            tick(3)

    with pytest.raises(BudgetExceededError, match="Cost budget exceeded"):
        with vcr.record("too-costly", budget=BudgetConfig(max_cost_usd=0.001)):
            with httpx.Client(transport=httpx.MockTransport(mock_llm)) as c:
                c.post("https://api.openai.com/v1/chat/completions", json={"messages": [{"content": "go"}]})

    # Normal record then replay with tight step budget
    with vcr.record("ok-run"):
        tick(1)
        tick(2)
    with pytest.raises(BudgetExceededError, match="Step budget exceeded"):
        with vcr.replay("ok-run", budget=BudgetConfig(max_steps=1)):
            tick(1)
            tick(2)
    vcr.close()
