"""Pytest plugin for deterministic AgentVCR regression testing in CI."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from agentvcr.context import AgentVCR
from agentvcr.exceptions import TraceNotFoundError
from agentvcr.models import MatchMode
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


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "vcr(trace=None, match_mode=None, fork_from=None, mode=None, db_path=None): "
        "Record or deterministically replay AI agent traces for this test.",
    )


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
    try:
        if fork_from is not None:
            with engine.fork(trace_name, from_step=int(fork_from), match_mode=match_mode) as sess:
                yield sess
            return

        if mode == "record":
            with engine.record(trace_name) as sess:
                yield sess
            return

        if mode == "replay":
            with engine.replay(trace_name, match_mode=match_mode) as sess:
                yield sess
            return

        try:
            engine.store.get_trace(trace_name)
            exists = True
        except TraceNotFoundError:
            exists = False

        if exists:
            with engine.replay(trace_name, match_mode=match_mode) as sess:
                yield sess
        else:
            with engine.record(trace_name) as sess:
                yield sess
    finally:
        engine.close()
