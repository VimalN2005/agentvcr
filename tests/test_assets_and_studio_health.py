"""Tests for Day 27 SVG assets and Studio /api/health endpoint."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from fastapi.routing import APIRoute

from agentvcr.studio import create_studio_app

ROOT = Path(__file__).resolve().parent.parent


def test_svg_assets_are_valid_xml() -> None:
    for rel in ("assets/architecture.svg", "assets/terminal_demo.svg"):
        svg_path = ROOT / rel
        assert svg_path.exists(), f"Missing {rel}"
        tree = ET.fromstring(svg_path.read_text(encoding="utf-8"))
        assert tree.tag.endswith("svg")


def test_studio_api_health_endpoint(tmp_path: Path) -> None:
    app = create_studio_app(tmp_path / "health.db")
    health_ep = next(
        r.endpoint for r in app.routes if isinstance(r, APIRoute) and r.path == "/api/health"
    )
    payload = health_ep()
    assert payload["status"] == "ok"
