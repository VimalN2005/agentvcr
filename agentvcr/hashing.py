"""Deterministic request canonicalization and SHA-256 matching for AgentVCR."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from agentvcr.exceptions import PromptDriftError, StepReplayMissError
from agentvcr.models import RecordedStep, ReplayMatch

DEFAULT_VOLATILE_HEADERS: frozenset[str] = frozenset(
    {
        "x-request-id",
        "x-stainless-retry-count",
        "x-stainless-read-timeout",
        "user-agent",
        "date",
        "content-length",
        "accept-encoding",
        "connection",
        "host",
        "traceparent",
        "tracestate",
    }
)

DEFAULT_VOLATILE_BODY_FIELDS: frozenset[str] = frozenset(
    {
        "request_id",
        "timestamp",
    }
)


def _strip_volatile_fields(data: Any, volatile_fields: frozenset[str]) -> Any:
    if isinstance(data, dict):
        return {
            k: _strip_volatile_fields(v, volatile_fields)
            for k, v in sorted(data.items(), key=lambda kv: str(kv[0]))
            if str(k) not in volatile_fields
        }
    if isinstance(data, list):
        return [_strip_volatile_fields(item, volatile_fields) for item in data]
    return data


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonicalize_http_request(
    method: str,
    url: str,
    headers: dict[str, str] | None = None,
    body: Any = None,
    *,
    volatile_headers: frozenset[str] = DEFAULT_VOLATILE_HEADERS,
    volatile_fields: frozenset[str] = DEFAULT_VOLATILE_BODY_FIELDS,
    include_headers_in_hash: bool = False,
) -> tuple[str, str]:
    """Produce canonical JSON representation and SHA-256 hash for an outbound HTTP/LLM call."""
    clean_body = _strip_volatile_fields(body, volatile_fields)
    payload: dict[str, Any] = {
        "kind": "llm_http",
        "method": method.upper(),
        "url": url,
        "body": clean_body,
    }
    if include_headers_in_hash and headers:
        payload["headers"] = {
            k.lower(): v
            for k, v in sorted(headers.items())
            if k.lower() not in volatile_headers
        }

    canonical_text = json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False, default=str)
    return canonical_text, _sha256_text(canonical_text)


def canonicalize_tool_call(
    tool_name: str,
    args: list[Any] | tuple[Any, ...],
    kwargs: dict[str, Any],
) -> tuple[str, str]:
    """Produce canonical JSON representation and SHA-256 hash for a @tool invocation."""
    payload = {
        "kind": "tool_call",
        "tool_name": tool_name,
        "args": list(args),
        "kwargs": kwargs,
    }
    canonical_text = json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False, default=str)
    return canonical_text, _sha256_text(canonical_text)


def match_recorded_step(
    *,
    all_steps: list[RecordedStep],
    consumed_indices: set[int],
    step_index: int,
    event_type: str,
    actual_hash: str,
    actual_canonical: str,
) -> ReplayMatch:
    """
    Match a live call against unconsumed recorded steps by exact SHA-256 hash.

    Using exact hash + consumed-step tracking supports both sequential and concurrent
    (e.g. asyncio.gather) tool/LLM calls without brittle index-only coupling.
    """
    unconsumed = [
        s
        for s in all_steps
        if s.step_index not in consumed_indices and s.event_type.value == event_type
    ]
    exact_matches = [s for s in unconsumed if s.request_hash == actual_hash]
    if exact_matches:
        exact_matches.sort(key=lambda s: abs(s.step_index - step_index))
        return ReplayMatch(step=exact_matches[0], strategy="exact_hash")

    expected_at_index = next(
        (s for s in unconsumed if s.step_index == step_index),
        unconsumed[0] if unconsumed else None,
    )
    if expected_at_index is not None:
        raise PromptDriftError(
            f"Replay hash mismatch at step {step_index} ({event_type}): "
            f"expected={expected_at_index.request_hash[:12]} "
            f"actual={actual_hash[:12]}\n"
            f"Recorded payload:\n{expected_at_index.canonical_text}\n"
            f"Actual payload:\n{actual_canonical}"
        )

    raise StepReplayMissError(
        f"No recorded {event_type} step left to match at step_index={step_index}."
    )
