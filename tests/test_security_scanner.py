"""Tests for AgentVCR cassette & trace security scanner and CLI scan command."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from agentvcr import AgentVCR, RedactionConfig, scan_cassette_file, scan_trace, tool
from agentvcr.cli.main import app


def test_security_scanner_passes_redacted_and_catches_leaks(tmp_path: Path) -> None:
    clean_db = tmp_path / "clean.db"
    vcr_clean = AgentVCR(db_path=clean_db)

    @tool
    def fetch_user(token: str) -> dict[str, str]:
        return {"email": "alice@example.com", "token": token}

    with vcr_clean.record("clean-trace"):
        fetch_user("sk-proj-secretkey1234567890")

    meta, steps = vcr_clean.store.get_trace("clean-trace")
    clean_report = scan_trace(meta, steps)
    assert clean_report.passed is True
    cassette = tmp_path / "clean.json"
    vcr_clean.store.export_json("clean-trace", cassette)
    vcr_clean.close()

    assert scan_cassette_file(cassette).passed is True
    assert CliRunner().invoke(app, ["scan", str(cassette)]).exit_code == 0

    # Now create an unredacted trace with redaction disabled -> scanner must catch it!
    leaky_db = tmp_path / "leaky.db"
    vcr_leaky = AgentVCR(db_path=leaky_db, redaction=RedactionConfig(enabled=False))
    with vcr_leaky.record("leaky-trace"):
        fetch_user("sk-proj-secretkey1234567890")

    l_meta, l_steps = vcr_leaky.store.get_trace("leaky-trace")
    leaky_report = scan_trace(l_meta, l_steps)
    assert leaky_report.passed is False
    assert any(f.category == "OPENAI_KEY" for f in leaky_report.findings)
    vcr_leaky.close()

    res = CliRunner().invoke(app, ["scan", "leaky-trace", "--db", str(leaky_db)])
    assert res.exit_code == 1
    assert "LEAK" in res.output
