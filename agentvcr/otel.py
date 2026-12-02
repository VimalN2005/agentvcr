"""OpenTelemetry instrumentation hooks for AgentVCR."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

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
