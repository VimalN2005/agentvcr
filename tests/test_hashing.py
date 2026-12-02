"""Day 1 tests for deterministic canonical hashing and strict matching."""

from __future__ import annotations

import pytest

from agentvcr.exceptions import PromptDriftError, StepReplayMissError
from agentvcr.hashing import canonicalize_http_request, match_recorded_step
from agentvcr.models import EventType, RecordedStep


def _make_step(step_index: int, prompt: str) -> RecordedStep:
    body = {"model": "gpt-4o", "messages": [{"role": "user", "content": prompt}]}
    canonical, req_hash = canonicalize_http_request(
        "POST", "https://api.openai.com/v1/chat/completions", body=body
    )
    return RecordedStep(
        step_index=step_index,
        event_type=EventType.LLM_HTTP,
        request_hash=req_hash,
        canonical_text=canonical,
        method="POST",
        url="https://api.openai.com/v1/chat/completions",
        request_body=body,
        response_status=200,
        response_body={"ok": True},
    )


def test_volatile_fields_do_not_change_hash() -> None:
    _, h1 = canonicalize_http_request(
        "POST",
        "https://api.openai.com/v1/chat/completions",
        headers={"x-request-id": "req-1", "date": "Mon"},
        body={"model": "gpt-4o", "request_id": "a", "messages": [{"role": "user", "content": "hi"}]},
    )
    _, h2 = canonicalize_http_request(
        "POST",
        "https://api.openai.com/v1/chat/completions",
        headers={"x-request-id": "req-2", "date": "Tue"},
        body={"model": "gpt-4o", "request_id": "b", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert h1 == h2


def test_strict_mismatch_raises_prompt_drift_error() -> None:
    recorded = _make_step(0, "Summarize the invoice.")
    actual_canonical, actual_hash = canonicalize_http_request(
        "POST",
        "https://api.openai.com/v1/chat/completions",
        body={"model": "gpt-4o", "messages": [{"role": "user", "content": "Summarize the invoice!"}]},
    )
    with pytest.raises(PromptDriftError, match="Replay hash mismatch"):
        match_recorded_step(
            all_steps=[recorded],
            consumed_indices=set(),
            step_index=0,
            event_type=EventType.LLM_HTTP.value,
            actual_hash=actual_hash,
            actual_canonical=actual_canonical,
        )


def test_exhausted_steps_raises_replay_miss() -> None:
    recorded = _make_step(0, "hi")
    with pytest.raises(StepReplayMissError):
        match_recorded_step(
            all_steps=[recorded],
            consumed_indices={0},
            step_index=1,
            event_type=EventType.LLM_HTTP.value,
            actual_hash=recorded.request_hash,
            actual_canonical=recorded.canonical_text,
        )
