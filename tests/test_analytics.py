"""Tests for multi-provider LLM token/cost estimation and TraceReport analytics."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from agentvcr import AgentVCR, analyze_trace, get_active_session, tool
from agentvcr.analytics import detect_provider, extract_llm_usage


def test_multi_provider_token_and_cost_extraction() -> None:
    assert detect_provider("https://api.openai.com/v1/chat/completions") == "openai"
    assert detect_provider("https://api.anthropic.com/v1/messages") == "anthropic"
    assert (
        detect_provider("https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent")
        == "gemini"
    )

    tin, tout, cost = extract_llm_usage(
        {"model": "claude-3-5-sonnet"},
        {"usage": {"input_tokens": 1000, "output_tokens": 500}},
    )
    assert (tin, tout) == (1000, 500)
    assert cost == pytest.approx(0.0105)

    g_in, g_out, g_cost = extract_llm_usage(
        {},
        {"usageMetadata": {"promptTokenCount": 2000, "candidatesTokenCount": 1000}},
        url="https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent",
    )
    assert (g_in, g_out) == (2000, 1000)
    assert g_cost > 0


def test_analyze_trace_summary(tmp_path: Path) -> None:
    vcr = AgentVCR(db_path=tmp_path / "analytics.db")

    @tool(side_effect=True)
    def send_msg(x: str) -> str:
        return x

    def mock_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "gpt-4o-mini",
                "choices": [{"message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 200},
            },
        )

    with vcr.record("analytics-run"):
        with httpx.Client(transport=httpx.MockTransport(mock_handler)) as c:
            c.post("https://api.openai.com/v1/chat/completions", json={"messages": [{"content": "hi"}]})
        send_msg("hi")
        sess = get_active_session()
        assert sess is not None
        sess.checkpoint("done", {"ok": True})

    meta, steps = vcr.store.get_trace("analytics-run")
    report = analyze_trace(meta, steps)
    assert report.total_steps == 3
    assert report.llm_steps == 1
    assert report.tool_steps == 1
    assert report.checkpoint_steps == 1
    assert report.side_effect_tools == 1
    assert report.providers == {"openai": 1}
    assert report.total_tokens_in == 1000
    assert report.total_tokens_out == 200
    assert report.total_cost_usd > 0
    vcr.close()
