"""Tests for CLI report and verify auditing commands."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from agentvcr import AgentVCR, tool
from agentvcr.cli.main import app


def test_cli_report_json_and_verify(tmp_path: Path) -> None:
    db_path = tmp_path / "audit.db"
    vcr = AgentVCR(db_path=db_path)

    @tool(side_effect=True)
    def write_log(msg: str) -> str:
        return msg

    with vcr.record("audit-trace"):
        write_log("ok")
    vcr.close()

    runner = CliRunner()
    rep = runner.invoke(app, ["report", "audit-trace", "--db", str(db_path), "--json"])
    assert rep.exit_code == 0
    payload = json.loads(rep.output)
    assert payload["tool_steps"] == 1
    assert payload["side_effect_tools"] == 1

    ver = runner.invoke(app, ["verify", "audit-trace", "--db", str(db_path)])
    assert ver.exit_code == 0
    assert "passed integrity audit" in ver.output
