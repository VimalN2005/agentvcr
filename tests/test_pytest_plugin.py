"""Tests for AgentVCR pytest plugin (--vcr-mode, --vcr-db, @pytest.mark.vcr)."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest_plugins = ["pytester"]


def test_pytest_marker_auto_records_then_replays(pytester: pytest.Pytester, tmp_path: Path) -> None:
    db_path = tmp_path / "ci_traces.db"
    counter_file = tmp_path / "calls.txt"

    pytester.makepyfile(
        f"""
        import pytest
        from pathlib import Path
        from agentvcr import tool

        COUNTER = Path({str(counter_file)!r})

        @tool(side_effect=True)
        def send_alert(msg: str) -> str:
            prev = COUNTER.read_text() if COUNTER.exists() else ""
            COUNTER.write_text(prev + msg + "\\n")
            return "sent:" + msg

        @pytest.mark.vcr(trace="ci-regression")
        def test_alert_flow() -> None:
            assert send_alert("hello") == "sent:hello"
        """
    )

    # 1st run: auto mode records (agentvcr pytest11 plugin is already loaded)
    r1 = pytester.runpytest_inprocess(f"--vcr-db={db_path}")
    assert r1.ret == 0
    assert counter_file.read_text().strip() == "hello"

    # 2nd run: replay mode replays offline without executing side-effect tool
    r2 = pytester.runpytest_inprocess("--vcr-mode=replay", f"--vcr-db={db_path}")
    assert r2.ret == 0
    assert counter_file.read_text().strip() == "hello"
