"""Integration tests for Day 2: end-to-end redaction, non-serializable tool outputs, and fuzzy replay."""

from __future__ import annotations

import io
import json
import warnings
from pathlib import Path

import httpx

from agentvcr import AgentVCR, MatchMode, NonSerializableWarning, tool


def test_end_to_end_redaction_and_fuzzy_replay(tmp_path: Path) -> None:
    db_path = tmp_path / "day2.db"
    vcr = AgentVCR(db_path=db_path)

    @tool
    def open_report_stream() -> dict[str, object]:
        return {"handle": io.StringIO("secret_token=sk-proj-1234567890abcdef"), "status": "ready"}

    def mock_llm(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "gpt-4o",
                "choices": [{"message": {"role": "assistant", "content": "Contact alice@example.com"}}],
                "usage": {"prompt_tokens": 50, "completion_tokens": 20},
            },
        )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with vcr.record("day2-run") as rec:
            with httpx.Client(transport=httpx.MockTransport(mock_llm)) as client:
                r = client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": "Bearer sk-proj-supersecret1234567890"},
                    json={"model": "gpt-4o", "messages": [{"role": "user", "content": "Analyze user invoice."}]},
                )
                assert r.status_code == 200
            tool_out = open_report_stream()
            assert "handle" in tool_out

    assert any(issubclass(w.category, NonSerializableWarning) for w in caught)
    assert rec.redaction_count >= 2
    assert len(rec.serialization_warnings) == 1

    # Inspect SQLite stored data: no raw secret or raw email persisted
    _, steps = vcr.store.get_trace("day2-run")
    raw_blob = json.dumps([s.model_dump(mode="json") for s in steps])
    assert "sk-proj-supersecret1234567890" not in raw_blob
    assert "alice@example.com" not in raw_blob
    assert "__non_serializable__" in raw_blob

    # Fuzzy replay tolerates a punctuation/word tweak and logs PromptDriftDiff
    def fail_net(req: httpx.Request) -> httpx.Response:
        raise AssertionError("Offline fuzzy replay must not hit network")

    with vcr.replay("day2-run", match_mode=MatchMode.FUZZY, min_similarity=0.80) as rep:
        with httpx.Client(transport=httpx.MockTransport(fail_net)) as client:
            r2 = client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": "Bearer sk-proj-otherkey000000000000"},
                json={"model": "gpt-4o", "messages": [{"role": "user", "content": "Analyze user invoice!"}]},
            )
            assert r2.headers["X-AgentVCR-Replayed"] == "true"
        replayed_tool = open_report_stream()
        assert "__non_serializable__" in replayed_tool["handle"]

    assert rep.replayed_steps_count == 2
    assert len(rep.drift_events) == 1
    vcr.close()
