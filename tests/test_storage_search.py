"""Tests for TraceStore filtering by agent_name/tag and retention pruning."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from agentvcr.models import TraceMetadata
from agentvcr.storage import TraceStore


def test_storage_filtering_and_prune(tmp_path: Path) -> None:
    store = TraceStore(tmp_path / "search.db")
    try:
        base = datetime(2026, 1, 1, tzinfo=timezone.utc)
        store.create_trace(
            TraceMetadata(
                name="t1",
                agent_name="billing",
                tags={"env": "prod"},
                created_at=base,
            )
        )
        store.create_trace(
            TraceMetadata(
                name="t2",
                agent_name="support",
                tags={"env": "staging"},
                created_at=base + timedelta(minutes=1),
            )
        )
        store.create_trace(
            TraceMetadata(
                name="t3",
                agent_name="billing",
                tags={"env": "staging"},
                created_at=base + timedelta(minutes=2),
            )
        )

        billing = store.list_traces(agent_name="billing")
        assert [t.name for t in billing] == ["t3", "t1"]

        staging_billing = store.list_traces(agent_name="billing", tag=("env", "staging"))
        assert [t.name for t in staging_billing] == ["t3"]

        removed = store.prune(keep_latest=2)
        assert removed == 1
        remaining = store.list_traces()
        assert [t.name for t in remaining] == ["t3", "t2"]
    finally:
        store.close()
