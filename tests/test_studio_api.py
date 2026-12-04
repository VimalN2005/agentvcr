"""Tests for FastAPI Time-Travel Studio backend routes, OpenAPI schema, and handlers."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.routing import APIRoute

from agentvcr import AgentVCR, tool
from agentvcr.studio import create_studio_app


def _get_endpoint(app: Any, path: str) -> Callable[..., Any]:
    for route in app.routes:
        if isinstance(route, APIRoute) and route.path == path:
            return route.endpoint
    raise AssertionError(f"Route {path!r} not registered on FastAPI app")


def test_studio_api_endpoints_and_schema(tmp_path: Path) -> None:
    db_path = tmp_path / "studio.db"
    vcr = AgentVCR(db_path=db_path)

    @tool(side_effect=True)
    def send_msg(text: str) -> str:
        return f"ok:{text}"

    with vcr.record("studio-root"):
        send_msg("hello")
    with vcr.fork("studio-root", from_step=0, new_name="studio-fork"):
        send_msg("updated")
    vcr.close()

    app = create_studio_app(db_path)
    schema = app.openapi()
    assert "/api/traces" in schema["paths"]
    assert "/api/traces/{trace_id_or_name}" in schema["paths"]
    assert "/api/diff/{trace_a}/{trace_b}" in schema["paths"]

    home_html = _get_endpoint(app, "/")()
    assert "AgentVCR Time-Travel Studio" in home_html

    traces_resp = _get_endpoint(app, "/api/traces")()
    assert traces_resp["stats"]["trace_count"] == 2

    detail = _get_endpoint(app, "/api/traces/{trace_id_or_name}")("studio-root")
    assert detail["report"]["side_effect_tools"] == 1
    assert len(detail["fork_tree"]["children"]) == 1

    diff = _get_endpoint(app, "/api/diff/{trace_a}/{trace_b}")("studio-root", "studio-fork")
    assert diff["steps"][0]["status"] == "drifted"

    with pytest.raises(HTTPException) as exc_info:
        _get_endpoint(app, "/api/traces/{trace_id_or_name}")("does-not-exist")
    assert exc_info.value.status_code == 404
