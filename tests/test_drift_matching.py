"""Tests for PromptDriftDiff, Fuzzy matching, Step-Index, and Hybrid replay modes."""

from __future__ import annotations

import pytest

from agentvcr.exceptions import PromptDriftError
from agentvcr.hashing import canonicalize_http_request, match_recorded_step
from agentvcr.models import EventType, MatchMode, RecordedStep


def _make_step(step_index: int, prompt: str) -> RecordedStep:
    body = {"model": "gpt-4o", "messages": [{"role": "user", "content": prompt}]}
    canonical, h = canonicalize_http_request("POST", "https://api.openai.com/v1/chat/completions", body=body)
    return RecordedStep(
        step_index=step_index,
        event_type=EventType.LLM_HTTP,
        request_hash=h,
        canonical_text=canonical,
        method="POST",
        url="https://api.openai.com/v1/chat/completions",
        request_body=body,
        response_status=200,
        response_body={"ok": True},
    )


def test_strict_drift_diff_has_json_and_unified_diffs() -> None:
    recorded = _make_step(0, "Summarize the invoice carefully.")
    actual_canonical, actual_hash = canonicalize_http_request(
        "POST",
        "https://api.openai.com/v1/chat/completions",
        body={"model": "gpt-4o", "messages": [{"role": "user", "content": "Summarize the invoice, carefully."}]},
    )
    with pytest.raises(PromptDriftError) as exc_info:
        match_recorded_step(
            all_steps=[recorded],
            consumed_indices=set(),
            step_index=0,
            event_type=EventType.LLM_HTTP.value,
            actual_hash=actual_hash,
            actual_canonical=actual_canonical,
            match_mode=MatchMode.STRICT,
            endpoint_or_tool="https://api.openai.com/v1/chat/completions",
        )
    diff = exc_info.value.diff
    assert diff is not None
    assert diff.similarity_score > 0.9
    assert any("messages[0].content" in d for d in diff.json_diffs)
    assert "Summarize the invoice" in diff.unified_diff


def test_fuzzy_and_hybrid_step_index_fallback() -> None:
    recorded = _make_step(0, "Summarize the invoice carefully and list line items.")
    near_canonical, near_hash = canonicalize_http_request(
        "POST",
        "https://api.openai.com/v1/chat/completions",
        body={
            "model": "gpt-4o",
            "messages": [{"role": "user", "content": "Summarize the invoice, carefully, and list line items."}],
        },
    )
    fuzzy_match = match_recorded_step(
        all_steps=[recorded],
        consumed_indices=set(),
        step_index=0,
        event_type=EventType.LLM_HTTP.value,
        actual_hash=near_hash,
        actual_canonical=near_canonical,
        match_mode=MatchMode.FUZZY,
        min_similarity=0.80,
        endpoint_or_tool="https://api.openai.com/v1/chat/completions",
    )
    assert fuzzy_match.strategy == "fuzzy"
    assert fuzzy_match.drift_diff is not None

    far_canonical, far_hash = canonicalize_http_request(
        "POST",
        "https://api.openai.com/v1/chat/completions",
        body={"model": "gpt-4o", "messages": [{"role": "user", "content": "Completely different prompt"}]},
    )
    hybrid_match = match_recorded_step(
        all_steps=[recorded],
        consumed_indices=set(),
        step_index=0,
        event_type=EventType.LLM_HTTP.value,
        actual_hash=far_hash,
        actual_canonical=far_canonical,
        match_mode=MatchMode.HYBRID,
        min_similarity=0.90,
        endpoint_or_tool="https://api.openai.com/v1/chat/completions",
    )
    assert hybrid_match.strategy == "step_index"
