"""Tests for OTel trace span JSON export and parent_step_id span correlation."""

from __future__ import annotations

import json
from pathlib import Path

from agentvcr import AgentVCR, export_trace_otel_spans, tool


def test_export_trace_otel_spans_with_subagent_parent(tmp_path: Path) -> None:
    vcr = AgentVCR(db_path=tmp_path / "otel_exp.db")

    @tool
    def root_step() -> str:
        return "root"

    @tool
    def child_step() -> str:
        return "child"

    with vcr.record("otel-export", agent_name="coordinator"):
        root_step()
        with vcr.subagent("worker"):
            child_step()

    meta, steps = vcr.store.get_trace("otel-export")
    out_file = tmp_path / "spans.json"
    spans = export_trace_otel_spans(meta, steps, out_path=out_file)
    vcr.close()

    assert len(spans) == 3
    root_span, step0_span, step1_span = spans
    assert root_span["name"] == "agentvcr.session"
    assert step0_span["parent_span_id"] == root_span["span_id"]
    assert step1_span["parent_span_id"] == step0_span["span_id"]
    assert step1_span["attributes"]["agentvcr.agent_role"] == "worker"

    loaded = json.loads(out_file.read_text(encoding="utf-8"))
    assert len(loaded["spans"]) == 3
