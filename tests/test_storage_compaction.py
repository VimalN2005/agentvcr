"""Tests for Day 24 SQLite VACUUM compaction, age retention, and CLI compact command."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from typer.testing import CliRunner

from agentvcr.cli.main import app
from agentvcr.models import EventType, RecordedStep, TraceMetadata
from agentvcr.storage import TraceStore


def test_prune_older_than_and_compact_cli(tmp_path: Path) -> None:
    db_path = tmp_path / "compact.db"
    store = TraceStore(db_path)
    old_ts = datetime.now(timezone.utc) - timedelta(days=15)
    new_ts = datetime.now(timezone.utc)

    m_old = store.create_trace(TraceMetadata(name="old-trace", created_at=old_ts))
    m_new = store.create_trace(TraceMetadata(name="new-trace", created_at=new_ts))

    big_payload = {"blob": "x" * 4000}
    for i in range(10):
        store.append_step(
            m_old.trace_id,
            RecordedStep(
                step_index=i,
                event_type=EventType.TOOL_CALL,
                request_hash=f"h-{i}",
                tool_name="big",
                tool_result=big_payload,
            ),
        )
    store.append_step(
        m_new.trace_id,
        RecordedStep(step_index=0, event_type=EventType.TOOL_CALL, request_hash="hn", tool_name="ok"),
    )
    assert store.prune_older_than(days=7) == 1
    compact_stats = store.compact()
    assert compact_stats["bytes_after"] <= compact_stats["bytes_before"]
    remaining = store.list_traces()
    assert [t.name for t in remaining] == ["new-trace"]
    store.close()

    res = CliRunner().invoke(
        app, ["compact", "--keep-latest", "1", "--db", str(db_path)]
    )
    assert res.exit_code == 0
    assert "Compacted" in res.output
