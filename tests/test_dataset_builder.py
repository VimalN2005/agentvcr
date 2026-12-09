"""Tests for Day 26 cassette merging and JSONL golden eval dataset builder."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
from typer.testing import CliRunner

from agentvcr import AgentVCR, export_golden_jsonl, merge_cassettes, write_cassette
from agentvcr.cli.main import app


def test_merge_cassettes_and_export_golden_jsonl(tmp_path: Path) -> None:
    db_path = tmp_path / "ds.db"
    vcr = AgentVCR(db_path=db_path)

    def mock_llm(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    with vcr.record("run-a", agent_name="support"):
        with httpx.Client(transport=httpx.MockTransport(mock_llm)) as c:
            c.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": "Bearer sk-proj-secret1234567890abcdef"},
                json={"messages": [{"role": "user", "content": "Q1"}]},
            )
    with vcr.record("run-b", agent_name="support"):
        with httpx.Client(transport=httpx.MockTransport(mock_llm)) as c:
            c.post(
                "https://api.openai.com/v1/chat/completions",
                json={"messages": [{"role": "user", "content": "Q2"}]},
            )

    m_a, s_a = vcr.store.get_trace("run-a")
    m_b, s_b = vcr.store.get_trace("run-b")
    c_a = write_cassette(m_a, s_a, tmp_path / "a.vcr.gz")
    c_b = write_cassette(m_b, s_b, tmp_path / "b.json")

    merged_meta, merged_steps = merge_cassettes([c_a, c_b], name="combined")
    assert merged_meta.total_steps == 2
    assert [s.step_index for s in merged_steps] == [0, 1]

    jsonl_path, count = export_golden_jsonl(vcr.store, tmp_path / "eval.jsonl", agent_name="support")
    assert count == 2
    lines = jsonl_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    assert "sk-proj-secret1234567890abcdef" not in lines[0]
    assert json.loads(lines[1])["agent_role"] == "support"
    vcr.close()

    cli_out = tmp_path / "cli_eval.jsonl"
    res = CliRunner().invoke(
        app, ["dataset", "-o", str(cli_out), "--agent", "support", "--db", str(db_path)]
    )
    assert res.exit_code == 0
    assert cli_out.exists()
