"""GitHub PR Markdown Scorecard and CI regression summary generator."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any

from agentvcr.analytics import analyze_trace
from agentvcr.diffing import compare_traces
from agentvcr.scanner import scan_trace
from agentvcr.storage import TraceStore
from agentvcr.suite import SuiteAuditReport


def render_pr_scorecard(
    store: TraceStore,
    baseline_trace: str,
    candidate_trace: str,
) -> str:
    """Render a GitHub PR-ready Markdown regression scorecard comparing two traces."""
    meta_a, steps_a = store.get_trace(baseline_trace)
    meta_b, steps_b = store.get_trace(candidate_trace)

    rep_a = analyze_trace(meta_a, steps_a)
    rep_b = analyze_trace(meta_b, steps_b)
    diff = compare_traces(store, baseline_trace, candidate_trace)
    sec_b = scan_trace(meta_b, steps_b)

    cost_delta = rep_b.total_cost_usd - rep_a.total_cost_usd
    latency_delta = rep_b.total_latency_ms - rep_a.total_latency_ms
    drifted = [s for s in diff["steps"] if s["status"] != "identical"]
    sec_badge = "PASS (0 leaks)" if sec_b.passed else f"FAIL ({len(sec_b.findings)} findings)"

    lines = [
        f"## AgentVCR Regression Scorecard: `{meta_a.name}` vs `{meta_b.name}`",
        "",
        "| Metric | Baseline | Candidate | Delta |",
        "|---|---:|---:|---:|",
        f"| Steps | {rep_a.total_steps} | {rep_b.total_steps} | {rep_b.total_steps - rep_a.total_steps:+d} |",
        f"| Tokens (in/out) | {rep_a.total_tokens_in}/{rep_a.total_tokens_out} | {rep_b.total_tokens_in}/{rep_b.total_tokens_out} | - |",
        f"| API Cost (USD) | ${rep_a.total_cost_usd:.5f} | ${rep_b.total_cost_usd:.5f} | {cost_delta:+.5f} |",
        f"| Latency (ms) | {rep_a.total_latency_ms:.1f} | {rep_b.total_latency_ms:.1f} | {latency_delta:+.1f} |",
        f"| Side-Effect Tools | {rep_a.side_effect_tools} | {rep_b.side_effect_tools} | {rep_b.side_effect_tools - rep_a.side_effect_tools:+d} |",
        "",
        f"- **Identical Steps:** {diff['identical_steps']}/{diff['total_compared']}",
        f"- **Drifted / Changed Steps:** {len(drifted)}",
        f"- **Cassette Security Scan:** {sec_badge}",
    ]
    if drifted:
        lines.append("")
        lines.append("### Step Changes")
        for item in drifted[:10]:
            lines.append(f"- Step `{item['step_index']}`: **{item['status']}**")
    return "\n".join(lines)


def render_junit_xml(report: SuiteAuditReport, *, suite_name: str = "agentvcr") -> str:
    """Render a JUnit XML document from a SuiteAuditReport for CI pipelines."""
    root = ET.Element(
        "testsuite",
        attrib={
            "name": suite_name,
            "tests": str(report.total_traces),
            "failures": str(report.failed_traces),
        },
    )
    for item in report.items:
        tc = ET.SubElement(
            root,
            "testcase",
            attrib={
                "classname": suite_name,
                "name": f"{item.name} ({item.trace_id})",
                "time": "0.001",
            },
        )
        if not item.passed:
            fail = ET.SubElement(tc, "failure", attrib={"message": "; ".join(item.issues)})
            fail.text = "\n".join(item.issues)
    return ET.tostring(root, encoding="unicode")


def summarize_vcr_test_runs(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize Pytest VCR session metrics across a test run."""
    return {
        "tests_recorded_or_replayed": len(entries),
        "total_replayed_steps": sum(int(e.get("replayed_steps", 0)) for e in entries),
        "total_live_steps": sum(int(e.get("live_steps", 0)) for e in entries),
        "total_saved_cost_usd": round(sum(float(e.get("saved_cost_usd", 0.0)) for e in entries), 6),
        "entries": entries,
    }
