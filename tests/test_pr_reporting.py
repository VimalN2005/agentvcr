"""Tests for GitHub PR Markdown regression scorecard and CLI scorecard command."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from agentvcr import AgentVCR, render_pr_scorecard, tool
from agentvcr.cli.main import app


def test_pr_markdown_scorecard_and_cli(tmp_path: Path) -> None:
    db_path = tmp_path / "score.db"
    vcr = AgentVCR(db_path=db_path)

    @tool(side_effect=True)
    def send_note(txt: str) -> str:
        return txt

    with vcr.record("baseline-v1"):
        send_note("hello")
    with vcr.fork("baseline-v1", from_step=0, new_name="candidate-v2"):
        send_note("hello-v2")

    md = render_pr_scorecard(vcr.store, "baseline-v1", "candidate-v2")
    assert "AgentVCR Regression Scorecard" in md
    assert "PASS (0 leaks)" in md
    assert "Drifted / Changed Steps:** 1" in md
    vcr.close()

    out_md = tmp_path / "scorecard.md"
    res = CliRunner().invoke(
        app, ["scorecard", "baseline-v1", "candidate-v2", "-o", str(out_md), "--db", str(db_path)]
    )
    assert res.exit_code == 0
    assert out_md.exists()
    assert "baseline-v1" in out_md.read_text(encoding="utf-8")
