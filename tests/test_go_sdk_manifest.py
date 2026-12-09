"""Manifest and contract tests for the Go polyglot proxy SDK."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_go_sdk_manifest_and_roundtripper() -> None:
    go_dir = ROOT / "sdk" / "go"
    gomod = (go_dir / "go.mod").read_text(encoding="utf-8")
    assert "github.com/VimalN2005/agentvcr/sdk/go" in gomod

    src = (go_dir / "agentvcr.go").read_text(encoding="utf-8")
    assert "type RoundTripper struct" in src
    assert "func NewHTTPClient(" in src
    assert "/_agentvcr/health" in src
    assert "/_agentvcr/reset" in src
    assert (go_dir / "agentvcr_test.go").exists()
