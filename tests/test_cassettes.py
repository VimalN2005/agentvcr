"""Tests for gzip .vcr.gz cassettes, schema migration, checksum verification, and CLI pack/unpack."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agentvcr import AgentVCR, read_cassette, tool, write_cassette
from agentvcr.cassettes import migrate_cassette_bundle
from agentvcr.cli.main import app


def test_vcr_gz_roundtrip_tamper_detection_and_cli(tmp_path: Path) -> None:
    db_path = tmp_path / "cass.db"
    vcr = AgentVCR(db_path=db_path)

    @tool
    def compute(x: int) -> int:
        return x * 10

    with vcr.record("pack-run"):
        assert compute(7) == 70
    meta, steps = vcr.store.get_trace("pack-run")
    vcr.close()

    json_path = tmp_path / "run.json"
    gz_path = tmp_path / "run.vcr.gz"
    write_cassette(meta, steps, json_path)

    runner = CliRunner()
    assert runner.invoke(app, ["pack", str(json_path), "-o", str(gz_path)]).exit_code == 0
    assert gz_path.exists()
    assert runner.invoke(app, ["verify-checksum", str(gz_path)]).exit_code == 0

    unpacked = tmp_path / "unpacked.json"
    assert runner.invoke(app, ["unpack", str(gz_path), "-o", str(unpacked)]).exit_code == 0
    loaded_meta, loaded_steps, bundle = read_cassette(unpacked, verify_checksum=True)
    assert loaded_meta.name == "pack-run"
    assert loaded_steps[0].tool_result == 70
    assert bundle["schema_version"] == "1.1"

    # Tamper with JSON -> checksum verification must fail!
    tampered = json.loads(unpacked.read_text(encoding="utf-8"))
    tampered["steps"][0]["tool_result"] = 999
    unpacked.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ValueError, match="checksum verification failed"):
        read_cassette(unpacked, verify_checksum=True)
    assert runner.invoke(app, ["verify-checksum", str(unpacked)]).exit_code == 1


def test_migrate_v1_0_cassette_bundle() -> None:
    v1_0 = {
        "schema_version": "1.0",
        "trace": {"trace_id": "abc123", "name": "legacy", "agent_name": "bot"},
        "steps": [{"step_index": 0, "event_type": "tool_call", "request_hash": "h1"}],
    }
    migrated = migrate_cassette_bundle(v1_0)
    assert migrated["schema_version"] == "1.1"
    assert migrated["steps"][0]["agent_role"] == "bot"
    assert migrated["steps"][0]["parent_step_id"] is None
