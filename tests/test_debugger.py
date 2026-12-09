"""Tests for Day 21 TimeTravelDebugger stepper and CLI debug command."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from agentvcr import AgentVCR, TimeTravelDebugger, tool
from agentvcr.cli.main import app


def test_time_travel_debugger_navigation_and_overrides(tmp_path: Path) -> None:
    db_path = tmp_path / "dbg.db"
    vcr = AgentVCR(db_path=db_path)

    @tool
    def fetch_price(sku: str) -> int:
        return 100

    @tool
    def calc_tax(price: int) -> float:
        return price * 0.1

    with vcr.record("dbg-run"):
        p = fetch_price("A")
        calc_tax(p)

    dbg = TimeTravelDebugger(vcr.store, "dbg-run")
    assert dbg.total_steps == 2
    assert dbg.current_step().tool_name == "fetch_price"
    assert dbg.step_next().tool_name == "calc_tax"
    assert dbg.step_back().tool_name == "fetch_price"
    dbg.override_current(tool_result=250)
    muts = dbg.build_mutators()
    assert len(muts) == 1
    assert dbg.summary()["overrides_count"] == 1

    with pytest.raises(IndexError):
        dbg.jump_to(99)

    with vcr.replay("dbg-run", mutators=muts):
        assert fetch_price("A") == 250
    vcr.close()

    res = CliRunner().invoke(app, ["debug", "dbg-run", "--step", "1", "--db", str(db_path)])
    assert res.exit_code == 0
    assert "calc_tax" in res.output
