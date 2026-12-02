"""Tests for standalone HTML Time-Travel timeline generator and CLI html command."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from agentvcr import AgentVCR, render_trace_html, tool
from agentvcr.cli.main import app


def test_html_viewer_escapes_and_renders_steps(tmp_path: Path) -> None:
    db_path = tmp_path / "viewer.db"
    vcr = AgentVCR(db_path=db_path)

    @tool(side_effect=True)
    def send_note(txt: str) -> str:
        return txt

    with vcr.record("html-trace"):
        send_note("<script>alert(1)</script>")

    meta, steps = vcr.store.get_trace("html-trace")
    html_text = render_trace_html(meta, steps)
    assert "AgentVCR Timeline: html-trace" in html_text
    assert "<script>alert(1)</script>" not in html_text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_text
    vcr.close()

    out_html = tmp_path / "timeline.html"
    res = CliRunner().invoke(
        app, ["html", "html-trace", "-o", str(out_html), "--db", str(db_path)]
    )
    assert res.exit_code == 0
    assert out_html.exists()
