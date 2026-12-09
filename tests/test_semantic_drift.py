"""Tests for Day 19 ignore_fields canonicalization and semantic token-weighted similarity."""

from __future__ import annotations

from pathlib import Path

import httpx

from agentvcr import AgentVCR, MatchMode
from agentvcr.hashing import compute_semantic_similarity


def test_ignore_fields_keeps_hash_deterministic_across_dynamic_metadata(tmp_path: Path) -> None:
    vcr = AgentVCR(
        db_path=tmp_path / "ignore.db",
        ignore_fields=["trace_nonce", "client_ts"],
    )

    def mock_llm(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    with vcr.record("dyn-fields"):
        with httpx.Client(transport=httpx.MockTransport(mock_llm)) as c:
            c.post(
                "https://api.openai.com/v1/chat/completions",
                json={
                    "model": "gpt-4o",
                    "trace_nonce": "nonce-111",
                    "client_ts": 1000,
                    "messages": [{"role": "user", "content": "Hello"}],
                },
            )

    with vcr.replay("dyn-fields", match_mode=MatchMode.STRICT) as rep:
        with httpx.Client(transport=httpx.MockTransport(mock_llm)) as c:
            r = c.post(
                "https://api.openai.com/v1/chat/completions",
                json={
                    "model": "gpt-4o",
                    "trace_nonce": "nonce-999",
                    "client_ts": 9999,
                    "messages": [{"role": "user", "content": "Hello"}],
                },
            )
            assert r.headers["X-AgentVCR-Replayed"] == "true"
    assert rep.replayed_steps_count == 1
    assert rep.drift_events == []
    vcr.close()


def test_semantic_similarity_handles_word_reordering() -> None:
    s1 = '{"messages": [{"content": "extract invoice total and vendor name"}]}'
    s2 = '{"messages": [{"content": "extract vendor name and invoice total"}]}'
    score = compute_semantic_similarity(s1, s2)
    assert score > 0.80
