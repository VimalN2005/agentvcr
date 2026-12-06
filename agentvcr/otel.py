"""OpenTelemetry instrumentation hooks for AgentVCR."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

if TYPE_CHECKING:
    from agentvcr.models import RecordedStep, TraceMetadata

_TRACER_NAME = "agentvcr"


def get_tracer() -> trace.Tracer:
    """Return the global OpenTelemetry tracer for AgentVCR."""
    return trace.get_tracer(_TRACER_NAME)


@contextmanager
def start_vcr_span(
    name: str,
    attributes: dict[str, Any] | None = None,
) -> Iterator[trace.Span]:
    """Start an OpenTelemetry span with safe attribute coercion and error recording."""
    tracer = get_tracer()
    with tracer.start_as_current_span(name) as span:
        if attributes:
            for key, value in attributes.items():
                if value is not None:
                    if isinstance(value, (bool, str, int, float)):
                        span.set_attribute(key, value)
                    else:
                        span.set_attribute(key, str(value))
        try:
            yield span
        except Exception as exc:
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR, str(exc)))
            raise


def _deterministic_id(seed: str, length: int) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:length]


def export_trace_otel_spans(
    meta: TraceMetadata,
    steps: list[RecordedStep],
    out_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """
    Convert a recorded AgentVCR trace into OTel-compatible span JSON records with
    deterministic trace_id, span_id, and parent_span_id correlation.
    """
    otel_trace_id = _deterministic_id(meta.trace_id, 32)
    root_span_id = _deterministic_id(f"{meta.trace_id}:root", 16)

    spans: list[dict[str, Any]] = [
        {
            "name": "agentvcr.session",
            "trace_id": otel_trace_id,
            "span_id": root_span_id,
            "parent_span_id": None,
            "start_time": meta.created_at.isoformat(),
            "attributes": {
                "agentvcr.trace_id": meta.trace_id,
                "agentvcr.trace_name": meta.name,
                "agentvcr.agent_name": meta.agent_name,
                "agentvcr.total_steps": meta.total_steps,
                "agentvcr.total_cost_usd": meta.total_cost_usd,
                "agentvcr.parent_trace_id": meta.parent_trace_id,
                "agentvcr.fork_step": meta.fork_step,
            },
        }
    ]

    for step in steps:
        span_id = _deterministic_id(f"{meta.trace_id}:step:{step.step_index}", 16)
        parent_id = (
            _deterministic_id(f"{meta.trace_id}:step:{step.parent_step_id}", 16)
            if step.parent_step_id is not None
            else root_span_id
        )
        spans.append(
            {
                "name": f"agentvcr.{step.event_type.value}",
                "trace_id": otel_trace_id,
                "span_id": span_id,
                "parent_span_id": parent_id,
                "start_time": step.timestamp.isoformat(),
                "duration_ms": step.latency_ms,
                "attributes": {
                    "agentvcr.step_index": step.step_index,
                    "agentvcr.agent_role": step.agent_role,
                    "agentvcr.parent_step_id": step.parent_step_id,
                    "agentvcr.target": step.url or step.tool_name or step.checkpoint_name,
                    "agentvcr.side_effect": step.side_effect,
                    "agentvcr.tokens_in": step.tokens_in,
                    "agentvcr.tokens_out": step.tokens_out,
                    "agentvcr.cost_usd": step.cost_usd,
                    "agentvcr.redactions": step.redaction_count,
                },
            }
        )

    if out_path is not None:
        dest = Path(out_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps({"spans": spans}, indent=2), encoding="utf-8")

    return spans
