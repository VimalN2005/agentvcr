"""Tests for OpenTelemetry span instrumentation across session, LLM HTTP, and @tool calls."""

from __future__ import annotations

from pathlib import Path

import httpx
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from agentvcr import AgentVCR, tool


def test_opentelemetry_spans_for_session_llm_and_tool(tmp_path: Path) -> None:
    exporter = InMemorySpanExporter()
    current = trace.get_tracer_provider()
    if hasattr(current, "add_span_processor"):
        current.add_span_processor(SimpleSpanProcessor(exporter))
    else:
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        trace.set_tracer_provider(provider)

    vcr = AgentVCR(db_path=tmp_path / "otel.db")

    @tool
    def add_one(x: int) -> int:
        return x + 1

    def mock_llm(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True})

    with vcr.record("otel-run"):
        with httpx.Client(transport=httpx.MockTransport(mock_llm)) as client:
            client.post("https://api.openai.com/v1/chat/completions", json={"messages": [{"content": "hi"}]})
        assert add_one(1) == 2

    with vcr.replay("otel-run"):
        with httpx.Client(transport=httpx.MockTransport(mock_llm)) as client:
            client.post("https://api.openai.com/v1/chat/completions", json={"messages": [{"content": "hi"}]})
        assert add_one(1) == 2

    spans = exporter.get_finished_spans()
    names = [s.name for s in spans]
    assert "agentvcr.session" in names
    assert "agentvcr.llm_call" in names
    assert "agentvcr.tool_call" in names

    tool_spans = [s for s in spans if s.name == "agentvcr.tool_call"]
    assert any(s.attributes.get("agentvcr.cache_hit") is False for s in tool_spans)
    assert any(s.attributes.get("agentvcr.cache_hit") is True for s in tool_spans)
    vcr.close()
