"""Tests for What-If counterfactual ResponseMutator hooks during replay."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from agentvcr import (
    AgentVCR,
    inject_tool_error,
    mutate_http_response,
    mutate_tool_result,
    tool,
)


def test_counterfactual_mutators_do_not_alter_stored_trace(tmp_path: Path) -> None:
    vcr = AgentVCR(db_path=tmp_path / "mutators.db")

    @tool
    def lookup_balance(user: str) -> int:
        return 500

    def mock_llm(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"decision": "approve"})

    with vcr.record("wallet-flow"):
        with httpx.Client(transport=httpx.MockTransport(mock_llm)) as c:
            r = c.post("https://api.openai.com/v1/chat/completions", json={"messages": [{"content": "check"}]})
            assert r.json()["decision"] == "approve"
        assert lookup_balance("u1") == 500

    # Counterfactual 1: override LLM JSON + tool output
    muts = [
        mutate_http_response(step_index=0, status_code=200, body={"decision": "manual_review"}),
        mutate_tool_result(tool_name="lookup_balance", new_result=0),
    ]
    with vcr.replay("wallet-flow", mutators=muts):
        with httpx.Client(transport=httpx.MockTransport(mock_llm)) as c:
            r = c.post("https://api.openai.com/v1/chat/completions", json={"messages": [{"content": "check"}]})
            assert r.json()["decision"] == "manual_review"
        assert lookup_balance("u1") == 0

    # Counterfactual 2: force tool exception during replay
    with vcr.replay("wallet-flow", mutators=[inject_tool_error(tool_name="lookup_balance", error_type="ValueError", message="db down")]):
        with httpx.Client(transport=httpx.MockTransport(mock_llm)) as c:
            c.post("https://api.openai.com/v1/chat/completions", json={"messages": [{"content": "check"}]})
        with pytest.raises(ValueError, match="db down"):
            lookup_balance("u1")

    # Stored trace in SQLite remains pristine!
    _, steps = vcr.store.get_trace("wallet-flow")
    assert steps[0].response_body == {"decision": "approve"}
    assert steps[1].tool_result == 500
    vcr.close()
