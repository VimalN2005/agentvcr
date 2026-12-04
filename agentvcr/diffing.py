"""Time-Travel Fork Tree lineage and multi-trace regression matrix utilities."""

from __future__ import annotations

from pydantic import BaseModel, Field

from agentvcr.hashing import build_prompt_drift_diff
from agentvcr.models import TraceMetadata
from agentvcr.storage import TraceStore


class ForkNode(BaseModel):
    """Node in an AgentVCR Time-Travel Fork lineage tree."""

    trace: TraceMetadata
    children: list[ForkNode] = Field(default_factory=list)


def build_fork_tree(store: TraceStore, root_trace_id_or_name: str) -> ForkNode:
    """Construct the full fork lineage tree rooted at `root_trace_id_or_name`."""
    root_meta, _ = store.get_trace(root_trace_id_or_name)
    all_traces = store.list_traces(limit=1000)

    by_parent: dict[str, list[TraceMetadata]] = {}
    for meta in all_traces:
        if meta.parent_trace_id:
            by_parent.setdefault(meta.parent_trace_id, []).append(meta)

    def _build(node_meta: TraceMetadata) -> ForkNode:
        kids = sorted(
            by_parent.get(node_meta.trace_id, []),
            key=lambda m: (m.fork_step or 0, m.created_at),
        )
        return ForkNode(trace=node_meta, children=[_build(k) for k in kids])

    return _build(root_meta)


def compare_traces(store: TraceStore, trace_a: str, trace_b: str) -> dict[str, object]:
    """Produce a structured step-by-step comparison summary between two traces."""
    meta_a, steps_a = store.get_trace(trace_a)
    meta_b, steps_b = store.get_trace(trace_b)

    max_len = max(len(steps_a), len(steps_b))
    step_diffs: list[dict[str, object]] = []
    identical_count = 0

    for idx in range(max_len):
        if idx >= len(steps_a):
            step_diffs.append(
                {
                    "step_index": idx,
                    "status": "added",
                    "target": steps_b[idx].url or steps_b[idx].tool_name or steps_b[idx].checkpoint_name,
                }
            )
            continue
        if idx >= len(steps_b):
            step_diffs.append(
                {
                    "step_index": idx,
                    "status": "removed",
                    "target": steps_a[idx].url or steps_a[idx].tool_name or steps_a[idx].checkpoint_name,
                }
            )
            continue

        sa, sb = steps_a[idx], steps_b[idx]
        if sa.request_hash == sb.request_hash:
            identical_count += 1
            step_diffs.append({"step_index": idx, "status": "identical"})
        else:
            drift = build_prompt_drift_diff(
                step_index=idx,
                expected_step=sa,
                actual_hash=sb.request_hash,
                actual_canonical=sb.canonical_text,
                matched_by="diff",
            )
            step_diffs.append(
                {
                    "step_index": idx,
                    "status": "drifted",
                    "similarity": round(drift.similarity_score, 4),
                    "json_diffs": drift.json_diffs,
                    "unified_diff": drift.unified_diff,
                }
            )

    return {
        "trace_a": meta_a.model_dump(mode="json"),
        "trace_b": meta_b.model_dump(mode="json"),
        "identical_steps": identical_count,
        "total_compared": max_len,
        "steps": step_diffs,
    }
