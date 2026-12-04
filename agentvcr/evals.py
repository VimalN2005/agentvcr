"""Deterministic evaluation & regression assertion helpers for AI agent tests."""

from __future__ import annotations

from agentvcr.analytics import TraceReport
from agentvcr.models import EventType, RecordedStep
from agentvcr.session import ActiveVCRSession


def assert_no_live_calls(session: ActiveVCRSession) -> None:
    """Assert that replay completed with zero live upstream HTTP/tool calls."""
    if session.live_steps_count != 0:
        raise AssertionError(
            f"Expected 0 live calls during replay, got {session.live_steps_count}."
        )


def assert_no_prompt_drift(session: ActiveVCRSession) -> None:
    """Assert that all replayed steps matched via exact SHA-256 hash without drift."""
    if session.drift_events:
        first = session.drift_events[0]
        raise AssertionError(
            f"Detected {len(session.drift_events)} prompt drift event(s); "
            f"first at step {first.step_index} (similarity={first.similarity_score:.2%})."
        )


def assert_cost_under(report: TraceReport, max_cost_usd: float) -> None:
    """Assert that recorded/estimated trace API cost stays within budget."""
    if report.total_cost_usd > max_cost_usd:
        raise AssertionError(
            f"Trace '{report.name}' cost ${report.total_cost_usd:.5f} exceeds budget ${max_cost_usd:.5f}."
        )


def assert_tool_sequence(steps: list[RecordedStep], expected_tools: list[str]) -> None:
    """Assert that recorded @tool calls occurred in the expected order."""
    actual = [
        s.tool_name
        for s in steps
        if s.event_type == EventType.TOOL_CALL and s.tool_name is not None
    ]
    if actual != expected_tools:
        raise AssertionError(f"Expected tool sequence {expected_tools}, got {actual}.")
