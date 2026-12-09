"""Portable cassette serialization (.json & gzip-compressed .vcr.gz) with SHA-256 checksums."""

from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from agentvcr.models import EventType, RecordedStep, TraceMetadata

if TYPE_CHECKING:
    from agentvcr.storage import TraceStore

CURRENT_SCHEMA_VERSION = "1.1"


def _compute_bundle_checksum(trace_dict: dict[str, Any], steps_list: list[dict[str, Any]]) -> str:
    canonical = json.dumps(
        {"trace": trace_dict, "steps": steps_list},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def serialize_cassette_bundle(meta: TraceMetadata, steps: list[RecordedStep]) -> dict[str, Any]:
    """Build a versioned cassette bundle with an embedded SHA-256 integrity checksum."""
    trace_dict = meta.model_dump(mode="json")
    steps_list = [s.model_dump(mode="json") for s in steps]
    return {
        "schema_version": CURRENT_SCHEMA_VERSION,
        "checksum": _compute_bundle_checksum(trace_dict, steps_list),
        "trace": trace_dict,
        "steps": steps_list,
    }


def migrate_cassette_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    """Upgrade v1.0 cassette bundles cleanly to schema v1.1."""
    version = str(bundle.get("schema_version", "1.0"))
    if version == "1.0":
        for step in bundle.get("steps", []):
            step.setdefault("agent_role", bundle.get("trace", {}).get("agent_name", "primary"))
            step.setdefault("parent_step_id", None)
        bundle = {
            **bundle,
            "schema_version": CURRENT_SCHEMA_VERSION,
        }
    return bundle


def verify_cassette_checksum(bundle: dict[str, Any]) -> bool:
    """Verify the SHA-256 checksum if present in a cassette bundle."""
    expected = bundle.get("checksum")
    if not expected:
        return True
    actual = _compute_bundle_checksum(bundle["trace"], bundle["steps"])
    return expected == actual


def write_cassette(meta: TraceMetadata, steps: list[RecordedStep], out_path: str | Path) -> Path:
    """Write a trace bundle to `.json` or gzip-compressed `.vcr.gz` / `.gz`."""
    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    bundle = serialize_cassette_bundle(meta, steps)
    raw = json.dumps(bundle, indent=2, ensure_ascii=False).encode("utf-8")

    if dest.suffix == ".gz" or dest.name.endswith(".vcr.gz"):
        with gzip.open(dest, "wb") as gz:
            gz.write(raw)
    else:
        dest.write_bytes(raw)
    return dest


def read_cassette(
    in_path: str | Path, *, verify_checksum: bool = True
) -> tuple[TraceMetadata, list[RecordedStep], dict[str, Any]]:
    """Read and migrate a `.json` or `.vcr.gz` cassette file."""
    src = Path(in_path)
    if src.suffix == ".gz" or src.name.endswith(".vcr.gz"):
        with gzip.open(src, "rb") as gz:
            raw = gz.read().decode("utf-8")
    else:
        raw = src.read_text(encoding="utf-8")

    bundle = json.loads(raw)
    if verify_checksum and not verify_cassette_checksum(bundle):
        raise ValueError(f"Cassette checksum verification failed for {src}")

    migrated = migrate_cassette_bundle(bundle)
    meta = TraceMetadata.model_validate(migrated["trace"])
    steps = [RecordedStep.model_validate(item) for item in migrated["steps"]]
    return meta, steps, migrated


def merge_cassettes(
    paths: list[str | Path],
    *,
    name: str = "merged-trace",
    agent_name: str = "merged",
) -> tuple[TraceMetadata, list[RecordedStep]]:
    """Combine steps from multiple cassette files into one re-indexed trace bundle."""
    merged_steps: list[RecordedStep] = []
    total_cost = 0.0
    total_latency = 0.0

    for path in paths:
        _, steps, _ = read_cassette(path, verify_checksum=True)
        for step in steps:
            idx = len(merged_steps)
            merged_steps.append(step.model_copy(update={"step_index": idx}))
            total_cost += step.cost_usd
            total_latency += step.latency_ms

    meta = TraceMetadata(
        name=name,
        agent_name=agent_name,
        total_steps=len(merged_steps),
        total_cost_usd=round(total_cost, 6),
        total_latency_ms=round(total_latency, 3),
        tags={"merged_from": str(len(paths))},
    )
    return meta, merged_steps


def export_golden_jsonl(
    store: TraceStore,
    out_path: str | Path,
    *,
    agent_name: str | None = None,
    tag: tuple[str, str] | None = None,
    limit: int = 200,
) -> tuple[Path, int]:
    """
    Export clean, redacted LLM HTTP steps across matching traces into a JSONL golden eval
    / fine-tuning dataset (`trace_id`, `step_index`, `agent_role`, `request`, `response`).
    """
    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    traces = store.list_traces(limit=limit, agent_name=agent_name, tag=tag)
    lines: list[str] = []

    for meta in traces:
        _, steps = store.get_trace(meta.trace_id)
        for step in steps:
            if step.event_type != EventType.LLM_HTTP:
                continue
            record = {
                "trace_id": meta.trace_id,
                "trace_name": meta.name,
                "step_index": step.step_index,
                "agent_role": step.agent_role,
                "url": step.url,
                "request_body": step.request_body,
                "response_body": step.response_body,
                "tokens_in": step.tokens_in,
                "tokens_out": step.tokens_out,
            }
            lines.append(json.dumps(record, ensure_ascii=False))

    dest.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return dest, len(lines)
