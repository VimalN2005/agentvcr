"""Tests for AgentVCR Typer CLI commands."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from agentvcr import AgentVCR, tool
from agentvcr.cli.main import app


def test_cli_list_inspect_diff_export_import_stats_doctor(tmp_path: Path) -> None:
    db_path = tmp_path / "cli.db"
    vcr = AgentVCR(db_path=db_path)

    @tool
    def echo(msg: str) -> str:
        return msg.upper()

    with vcr.record("cli-trace-1"):
        echo("hello")
    with vcr.fork("cli-trace-1", from_step=0, new_name="cli-trace-2"):
        echo("world")
    vcr.close()

    runner = CliRunner()
    assert runner.invoke(app, ["list", "--db", str(db_path)]).exit_code == 0

    inspect_res = runner.invoke(app, ["inspect", "cli-trace-1", "--db", str(db_path), "--payloads"])
    assert inspect_res.exit_code == 0
    assert "echo" in inspect_res.output

    diff_res = runner.invoke(app, ["diff", "cli-trace-1", "cli-trace-2", "--db", str(db_path)])
    assert diff_res.exit_code == 0
    assert "Drift at Step 0" in diff_res.output

    cassette = tmp_path / "out.json"
    assert runner.invoke(app, ["export", "cli-trace-1", "-o", str(cassette), "--db", str(db_path)]).exit_code == 0
    assert cassette.exists()

    assert runner.invoke(app, ["delete", "cli-trace-1", "--db", str(db_path)]).exit_code == 0
    assert runner.invoke(app, ["import", str(cassette), "--db", str(db_path)]).exit_code == 0
    assert runner.invoke(app, ["stats", "--db", str(db_path)]).exit_code == 0
    assert runner.invoke(app, ["doctor", "--db", str(db_path)]).exit_code == 0
