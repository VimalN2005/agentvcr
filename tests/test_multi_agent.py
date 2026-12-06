"""Tests for multi-agent role correlation and parent_step_id lineage."""

from __future__ import annotations

from pathlib import Path

import httpx

from agentvcr import AgentVCR, tool


def test_subagent_role_and_parent_step_tracking(tmp_path: Path) -> None:
    vcr = AgentVCR(db_path=tmp_path / "multi.db")

    @tool
    def research_doc(topic: str) -> str:
        return f"notes:{topic}"

    def mock_llm(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "plan"}}]})

    with vcr.record("orchestrator-run", agent_name="coordinator"):
        with httpx.Client(transport=httpx.MockTransport(mock_llm)) as c:
            c.post("https://api.openai.com/v1/chat/completions", json={"messages": [{"content": "plan"}]})
        with vcr.subagent("researcher"):
            assert research_doc("vcr") == "notes:vcr"
        with httpx.Client(transport=httpx.MockTransport(mock_llm)) as c:
            c.post("https://api.openai.com/v1/chat/completions", json={"messages": [{"content": "final"}]})

    _, steps = vcr.store.get_trace("orchestrator-run")
    assert [s.agent_role for s in steps] == ["coordinator", "researcher", "coordinator"]
    assert steps[0].parent_step_id is None
    assert steps[1].parent_step_id == 0
    assert steps[2].parent_step_id is None
    vcr.close()
