"""Manifest and contract tests for the TypeScript polyglot proxy SDK."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_ts_sdk_manifest_and_exports() -> None:
    ts_dir = ROOT / "sdk" / "ts"
    pkg = json.loads((ts_dir / "package.json").read_text(encoding="utf-8"))
    assert pkg["name"] == "agentvcr"
    assert pkg["license"] == "MIT"

    src = (ts_dir / "src" / "index.ts").read_text(encoding="utf-8")
    assert "class AgentVCRProxyClient" in src
    assert "/_agentvcr/health" in src
    assert "/_agentvcr/reset" in src
    assert "openaiBaseUrl()" in src
