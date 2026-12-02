"""Day 1 tests for SQLite TraceStore and JSON cassette export/import."""

from __future__ import annotations

from pathlib import Path

import pytest

from agentvcr.exceptions import TraceNotFoundError
from agentvcr.models import EventType, RecordedStep, TraceMetadata
from agentvcr.storage import TraceStore


def test_sqlite_store_crud_and_json_roundtrip(tmp_path: Path) -> None:
    db_path = tmp_path / "traces.db"
    store = TraceStore(db_path)
    try:
        meta = store.create_trace(TraceMetadata(name="bug-repro", agent_name="support-bot"))
        step = RecordedStep(
            step_index=0,
            event_type=EventType.LLM_HTTP,
            request_hash="abc123",
            canonical_text='{"prompt":"hi"}',
            method="POST",
            url="https://api.openai.com/v1/chat/completions",
            response_status=200,
            response_body={"ok": True},
            latency_ms=42.5,
            cost_usd=0.0025,
        )
        store.append_step(meta.trace_id, step)

        loaded_meta, loaded_steps = store.get_trace("bug-repro")
        assert loaded_meta.trace_id == meta.trace_id
        assert loaded_meta.total_steps == 1
        assert loaded_meta.total_cost_usd == pytest.approx(0.0025)
        assert len(loaded_steps) == 1

        cassette_path = tmp_path / "cassette.json"
        store.export_json(meta.trace_id, cassette_path)
        assert cassette_path.exists()

        assert store.delete_trace(meta.trace_id) is True
        with pytest.raises(TraceNotFoundError):
            store.get_trace(meta.trace_id)

        imported = store.import_json(cassette_path)
        assert imported.trace_id == meta.trace_id
        assert imported.total_steps == 1
        assert store.get_stats()["trace_count"] == 1
    finally:
        store.close()
