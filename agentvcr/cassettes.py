"""Portable cassette serialization (.json & gzip-compressed .vcr.gz) with SHA-256 checksums."""

from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path
from typing import Any

from agentvcr.models import RecordedStep, TraceMetadata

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
