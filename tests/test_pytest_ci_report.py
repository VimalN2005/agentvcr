"""Tests for Day 25 Pytest --vcr-report JSON artifact and JUnit XML CI reporter."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from agentvcr import AgentVCR, RedactionConfig, audit_all_traces, render_junit_xml, tool

pytest_plugins = ["pytester"]


def test_pytest_vcr_report_json_output(pytester: pytest.Pytester, tmp_path: Path) -> None:
    db_path = tmp_path / "ci_rep.db"
    report_json = tmp_path / "vcr_report.json"

    pytester.makepyfile(
        """
        import pytest
        from agentvcr import tool

        @tool
        def ping(x: str) -> str:
            return x

        @pytest.mark.vcr(trace="rep-case")
        def test_ping() -> None:
            assert ping("ok") == "ok"
        """
    )

    r1 = pytester.runpytest_inprocess(f"--vcr-db={db_path}", f"--vcr-report={report_json}")
    assert r1.ret == 0
    data1 = json.loads(report_json.read_text(encoding="utf-8"))
    assert data1["tests_recorded_or_replayed"] == 1
    assert data1["total_live_steps"] == 1

    r2 = pytester.runpytest_inprocess(
        "--vcr-mode=replay", f"--vcr-db={db_path}", f"--vcr-report={report_json}"
    )
    assert r2.ret == 0
    data2 = json.loads(report_json.read_text(encoding="utf-8"))
    assert data2["total_replayed_steps"] == 1
    assert data2["total_live_steps"] == 0


def test_render_junit_xml_from_audit_report(tmp_path: Path) -> None:
    vcr = AgentVCR(db_path=tmp_path / "junit.db", redaction=RedactionConfig(enabled=False))

    @tool
    def emit(val: str) -> str:
        return val

    with vcr.record("leaky"):
        emit("sk-proj-secretkey1234567890")
    suite = audit_all_traces(vcr.store)
    vcr.close()

    xml_text = render_junit_xml(suite, suite_name="agentvcr-ci")
    root = ET.fromstring(xml_text)
    assert root.attrib["tests"] == "1"
    assert root.attrib["failures"] == "1"
    assert root.find(".//failure") is not None
