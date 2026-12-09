"""Pytest plugin for deterministic AgentVCR regression testing in CI."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from agentvcr.context import AgentVCR
from agentvcr.exceptions import TraceNotFoundError
from agentvcr.models import MatchMode
from agentvcr.reporting import summarize_vcr_test_runs
from agentvcr.session import ActiveVCRSession


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("agentvcr")
    group.addoption(
        "--vcr-mode",
        action="store",
        default="auto",
        choices=["auto", "replay", "record"],
        help="AgentVCR pytest mode: auto (replay if recorded else record), replay, or record.",
    )
    group.addoption(
        "--vcr-db",
        action="store",
        default=".agentvcr/pytest_traces.db",
        help="Path to SQLite trace DB used by AgentVCR pytest plugin.",
    )
    group.addoption(
        "--vcr-match",
        action="store",
        default="strict",
        choices=["strict", "fuzzy", "step_index", "hybrid"],
        help="Default replay matching strategy for @pytest.mark.vcr tests.",
    )
    group.addoption(
        "--vcr-report",
        action="store",
        default="",
        help="Optional JSON file path to write aggregated VCR session telemetry.",
    )


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "vcr(trace=None, match_mode=None, fork_from=None, mode=None, db_path=None): "
        "Record or deterministically replay AI agent traces for this test.",
    )
    config._agentvcr_run_entries = []  # type: ignore[attr-defined]


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    report_path = str(session.config.getoption("--vcr-report") or "").strip()
    if not report_path:
        return
    entries: list[dict[str, Any]] = getattr(session.config, "_agentvcr_run_entries", [])
    dest = Path(report_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(summarize_vcr_test_runs(entries), indent=2), encoding="utf-8")


@pytest.fixture
def vcr(request: pytest.FixtureRequest) -> Iterator[AgentVCR]:
    """Provide an AgentVCR instance configured from pytest CLI flags."""
    db_path = Path(str(request.config.getoption("--vcr-db")))
    engine = AgentVCR(db_path=db_path)
    try:
        yield engine
    finally:
        engine.close()


@pytest.fixture(autouse=True)
def _agentvcr_marker_session(request: pytest.FixtureRequest) -> Iterator[ActiveVCRSession | None]:
    """Automatically activate record/replay/fork when a test is decorated with @pytest.mark.vcr."""
    marker = request.node.get_closest_marker("vcr")
    if marker is None:
        yield None
        return

    db_path = Path(str(marker.kwargs.get("db_path") or request.config.getoption("--vcr-db")))
    cli_mode = str(request.config.getoption("--vcr-mode"))
    cli_match = str(request.config.getoption("--vcr-match"))

    trace_name = marker.kwargs.get("trace") or request.node.nodeid
    match_mode = MatchMode(marker.kwargs.get("match_mode") or cli_match)
    fork_from = marker.kwargs.get("fork_from")
    mode = marker.kwargs.get("mode") or cli_mode

    engine = AgentVCR(db_path=db_path)
    entries: list[dict[str, Any]] = getattr(request.config, "_agentvcr_run_entries", [])
    active_sess: ActiveVCRSession | None = None
    try:
        if fork_from is not None:
            with engine.fork(trace_name, from_step=int(fork_from), match_mode=match_mode) as sess:
                active_sess = sess
                yield sess
            return

        if mode == "record":
            with engine.record(trace_name) as sess:
                active_sess = sess
                yield sess
            return

        if mode == "replay":
            with engine.replay(trace_name, match_mode=match_mode) as sess:
                active_sess = sess
                yield sess
            return

        try:
            engine.store.get_trace(trace_name)
            exists = True
        except TraceNotFoundError:
            exists = False

        if exists:
            with engine.replay(trace_name, match_mode=match_mode) as sess:
                active_sess = sess
                yield sess
        else:
            with engine.record(trace_name) as sess:
                active_sess = sess
                yield sess
    finally:
        if active_sess is not None:
            entries.append(
                {
                    "nodeid": request.node.nodeid,
                    "trace": trace_name,
                    "mode": active_sess.mode.value,
                    "replayed_steps": active_sess.replayed_steps_count,
                    "live_steps": active_sess.live_steps_count,
                    "saved_cost_usd": round(active_sess.saved_cost_usd, 6),
                }
            )
        engine.close()
