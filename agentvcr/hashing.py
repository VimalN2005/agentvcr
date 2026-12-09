"""Deterministic request canonicalization and SHA-256 matching for AgentVCR."""

from __future__ import annotations

import difflib
import hashlib
import json
from typing import Any

from agentvcr.exceptions import PromptDriftError, StepReplayMissError
from agentvcr.models import MatchMode, PromptDriftDiff, RecordedStep, ReplayMatch
from agentvcr.serializer import safe_serialize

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


def _tokenize_canonical(text: str) -> set[str]:
    return {tok for tok in text.replace('"', " ").replace(",", " ").split() if len(tok) > 1}


def compute_semantic_similarity(canonical_a: str, canonical_b: str) -> float:
    """Blend SequenceMatcher ratio with token-level Jaccard overlap for prompt drift resilience."""
    if canonical_a == canonical_b:
        return 1.0
    if not canonical_a or not canonical_b:
        return 0.0
    seq_score = difflib.SequenceMatcher(None, canonical_a, canonical_b).ratio()
    toks_a = _tokenize_canonical(canonical_a)
    toks_b = _tokenize_canonical(canonical_b)
    if not toks_a or not toks_b:
        return seq_score
    jaccard = len(toks_a & toks_b) / len(toks_a | toks_b)
    return 0.65 * seq_score + 0.35 * jaccard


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
    extra_ignore_fields: list[str] | tuple[str, ...] | None = None,
    include_headers_in_hash: bool = False,
) -> tuple[str, str]:
    """Produce canonical JSON representation and SHA-256 hash for an outbound HTTP/LLM call."""
    safe_body, _ = safe_serialize(body)
    merged_volatile = (
        volatile_fields | frozenset(extra_ignore_fields) if extra_ignore_fields else volatile_fields
    )
    clean_body = _strip_volatile_fields(safe_body, merged_volatile)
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

    canonical_text = json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False)
    return canonical_text, _sha256_text(canonical_text)


def canonicalize_tool_call(
    tool_name: str,
    args: list[Any] | tuple[Any, ...],
    kwargs: dict[str, Any],
) -> tuple[str, str]:
    """Produce canonical JSON representation and SHA-256 hash for a @tool invocation."""
    safe_args, _ = safe_serialize(list(args))
    safe_kwargs, _ = safe_serialize(kwargs)
    payload = {
        "kind": "tool_call",
        "tool_name": tool_name,
        "args": safe_args,
        "kwargs": safe_kwargs,
    }
    canonical_text = json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False)
    return canonical_text, _sha256_text(canonical_text)


def canonicalize_checkpoint(name: str, state: Any) -> tuple[str, str]:
    """Produce canonical JSON representation and SHA-256 hash for a state checkpoint."""
    safe_state, _ = safe_serialize(state)
    payload = {
        "kind": "state_checkpoint",
        "name": name,
        "state": safe_state,
    }
    canonical_text = json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False)
    return canonical_text, _sha256_text(canonical_text)


def compute_similarity(canonical_a: str, canonical_b: str) -> float:
    """Compute normalized similarity score [0.0, 1.0] between two canonical request texts."""
    return compute_semantic_similarity(canonical_a, canonical_b)


def _diff_json_objects(expected: Any, actual: Any, prefix: str = "$") -> list[str]:
    diffs: list[str] = []
    if type(expected) is not type(actual):
        diffs.append(f"{prefix}: {expected!r} -> {actual!r}")
        return diffs

    if isinstance(expected, dict):
        all_keys = sorted(set(expected.keys()) | set(actual.keys()), key=str)
        for key in all_keys:
            path = f"{prefix}.{key}"
            if key not in expected:
                diffs.append(f"{path}: <missing> -> {actual[key]!r}")
            elif key not in actual:
                diffs.append(f"{path}: {expected[key]!r} -> <removed>")
            elif expected[key] != actual[key]:
                diffs.extend(_diff_json_objects(expected[key], actual[key], path))
        return diffs

    if isinstance(expected, list):
        max_len = max(len(expected), len(actual))
        for idx in range(max_len):
            path = f"{prefix}[{idx}]"
            if idx >= len(expected):
                diffs.append(f"{path}: <missing> -> {actual[idx]!r}")
            elif idx >= len(actual):
                diffs.append(f"{path}: {expected[idx]!r} -> <removed>")
            elif expected[idx] != actual[idx]:
                diffs.extend(_diff_json_objects(expected[idx], actual[idx], path))
        return diffs

    if expected != actual:
        diffs.append(f"{prefix}: {expected!r} -> {actual!r}")
    return diffs


def build_prompt_drift_diff(
    step_index: int,
    expected_step: RecordedStep,
    actual_hash: str,
    actual_canonical: str,
    matched_by: str = "miss",
) -> PromptDriftDiff:
    """Generate a structured PromptDriftDiff comparing expected vs actual canonical payloads."""
    similarity = compute_similarity(expected_step.canonical_text, actual_canonical)
    unified = "\n".join(
        difflib.unified_diff(
            expected_step.canonical_text.splitlines(),
            actual_canonical.splitlines(),
            fromfile=f"recorded/step_{expected_step.step_index}",
            tofile=f"actual/step_{step_index}",
            lineterm="",
        )
    )

    json_diffs: list[str] = []
    try:
        expected_obj = json.loads(expected_step.canonical_text)
        actual_obj = json.loads(actual_canonical)
        json_diffs = _diff_json_objects(expected_obj, actual_obj)
    except Exception:
        pass

    return PromptDriftDiff(
        step_index=step_index,
        expected_hash=expected_step.request_hash,
        actual_hash=actual_hash,
        similarity_score=similarity,
        matched_by=matched_by,
        unified_diff=unified,
        json_diffs=json_diffs,
    )


def match_recorded_step(
    *,
    all_steps: list[RecordedStep],
    consumed_indices: set[int],
    step_index: int,
    event_type: str,
    actual_hash: str,
    actual_canonical: str,
    match_mode: MatchMode = MatchMode.STRICT,
    min_similarity: float = 0.72,
    endpoint_or_tool: str | None = None,
) -> ReplayMatch:
    """
    Match a live call against unconsumed recorded steps using MatchMode:
    - STRICT: exact SHA-256 hash only; raises PromptDriftError with PromptDriftDiff on miss.
    - FUZZY: exact hash -> highest similarity unconsumed step above `min_similarity`.
    - STEP_INDEX: exact hash -> step at matching step_index (and target).
    - HYBRID: exact hash -> fuzzy above threshold -> step_index fallback.
    """
    unconsumed = [
        s
        for s in all_steps
        if s.step_index not in consumed_indices and s.event_type.value == event_type
    ]
    exact_matches = [s for s in unconsumed if s.request_hash == actual_hash]
    if exact_matches:
        exact_matches.sort(key=lambda s: abs(s.step_index - step_index))
        return ReplayMatch(step=exact_matches[0], strategy="exact_hash", similarity_score=1.0)

    expected_at_index = next(
        (s for s in unconsumed if s.step_index == step_index),
        unconsumed[0] if unconsumed else None,
    )
    if match_mode == MatchMode.STRICT:
        if expected_at_index is not None:
            diff = build_prompt_drift_diff(
                step_index=step_index,
                expected_step=expected_at_index,
                actual_hash=actual_hash,
                actual_canonical=actual_canonical,
                matched_by="miss",
            )
            raise PromptDriftError(
                f"Replay hash mismatch at step {step_index} ({event_type}).\n{diff.format_report()}",
                diff=diff,
            )
        raise StepReplayMissError(
            f"No recorded {event_type} step left to match at step_index={step_index}."
        )

    if match_mode in (MatchMode.FUZZY, MatchMode.HYBRID) and unconsumed:
        scored: list[tuple[float, RecordedStep]] = []
        for candidate in unconsumed:
            if endpoint_or_tool:
                cand_target = candidate.url or candidate.tool_name
                if cand_target and cand_target != endpoint_or_tool:
                    continue
            score = compute_similarity(candidate.canonical_text, actual_canonical)
            scored.append((score, candidate))

        if scored:
            scored.sort(key=lambda pair: (-pair[0], abs(pair[1].step_index - step_index)))
            best_score, best_step = scored[0]
            if best_score >= min_similarity:
                diff = build_prompt_drift_diff(
                    step_index=step_index,
                    expected_step=best_step,
                    actual_hash=actual_hash,
                    actual_canonical=actual_canonical,
                    matched_by="fuzzy",
                )
                return ReplayMatch(
                    step=best_step,
                    strategy="fuzzy",
                    similarity_score=best_score,
                    drift_diff=diff,
                )

    if match_mode in (MatchMode.STEP_INDEX, MatchMode.HYBRID):
        candidate = next((s for s in unconsumed if s.step_index == step_index), None)
        if candidate is not None:
            target_ok = True
            if endpoint_or_tool:
                cand_target = candidate.url or candidate.tool_name
                target_ok = cand_target == endpoint_or_tool
            if target_ok:
                diff = build_prompt_drift_diff(
                    step_index=step_index,
                    expected_step=candidate,
                    actual_hash=actual_hash,
                    actual_canonical=actual_canonical,
                    matched_by="step_index",
                )
                return ReplayMatch(
                    step=candidate,
                    strategy="step_index",
                    similarity_score=diff.similarity_score,
                    drift_diff=diff,
                )

    if expected_at_index is not None:
        diff = build_prompt_drift_diff(
            step_index=step_index,
            expected_step=expected_at_index,
            actual_hash=actual_hash,
            actual_canonical=actual_canonical,
            matched_by="miss",
        )
        raise PromptDriftError(
            f"Replay failed ({match_mode.value}) at step {step_index}.\n{diff.format_report()}",
            diff=diff,
        )

    raise StepReplayMissError(
        f"No recorded {event_type} step available for step_index={step_index} (mode={match_mode.value})."
    )
