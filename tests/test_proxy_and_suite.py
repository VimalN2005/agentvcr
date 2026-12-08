"""Tests for polyglot ReplayProxyEngine, proxy FastAPI routes, and batch SuiteAuditReport."""

from __future__ import annotations

from pathlib import Path

import httpx
from fastapi.routing import APIRoute
from typer.testing import CliRunner

from agentvcr import (
    AgentVCR,
    MatchMode,
    RedactionConfig,
    ReplayProxyEngine,
    audit_all_traces,
    create_proxy_app,
    tool,
)
from agentvcr.cli.main import app


def test_replay_proxy_engine_and_fastapi_routes(tmp_path: Path) -> None:
    db_path = tmp_path / "proxy.db"
    vcr = AgentVCR(db_path=db_path)

    def mock_llm(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"model": "gpt-4o", "choices": [{"message": {"content": "from-proxy"}}]},
        )

    with vcr.record("polyglot-run"):
        with httpx.Client(transport=httpx.MockTransport(mock_llm)) as c:
            c.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": "Bearer sk-proj-secretkey1234567890"},
                json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
            )
    vcr.close()

    engine = ReplayProxyEngine(db_path, "polyglot-run", match_mode=MatchMode.STRICT)
    try:
        status, headers, body = engine.handle(
            method="POST",
            path="/v1/chat/completions",
            headers={"Authorization": "Bearer sk-proj-otherkey0000000000"},
            body={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert status == 200
        assert headers["X-AgentVCR-Replayed"] == "true"
        assert body["choices"][0]["message"]["content"] == "from-proxy"
        engine.reset()
        assert engine.cursor == 0
    finally:
        engine.close()

    proxy_app = create_proxy_app(db_path, "polyglot-run")
    health_ep = next(r.endpoint for r in proxy_app.routes if isinstance(r, APIRoute) and r.path == "/_agentvcr/health")
    assert health_ep()["remaining_steps"] == 1
    proxy_app.state.proxy_engine.close()


def test_batch_audit_all_traces_and_cli(tmp_path: Path) -> None:
    db_path = tmp_path / "suite.db"

    @tool
    def ping(x: str) -> str:
        return x

    vcr_ok = AgentVCR(db_path=db_path)
    with vcr_ok.record("clean-trace"):
        ping("ok")
    assert audit_all_traces(vcr_ok.store).all_passed is True
    vcr_ok.close()

    runner = CliRunner()
    assert runner.invoke(app, ["audit-all", "--db", str(db_path)]).exit_code == 0

    # Add leaky trace -> audit-all exits 1
    vcr_bad = AgentVCR(db_path=db_path, redaction=RedactionConfig(enabled=False))
    with vcr_bad.record("leaky-trace"):
        ping("sk-proj-secretkey1234567890")
    report = audit_all_traces(vcr_bad.store)
    assert report.all_passed is False
    assert report.failed_traces == 1
    vcr_bad.close()

    assert runner.invoke(app, ["audit-all", "--db", str(db_path)]).exit_code == 1
