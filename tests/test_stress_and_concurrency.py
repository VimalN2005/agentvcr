"""Stress and concurrency tests for multi-threaded TraceStore writes and large traces."""

from __future__ import annotations

import threading
from pathlib import Path

from agentvcr.models import EventType, RecordedStep, TraceMetadata
from agentvcr.storage import TraceStore


def test_concurrent_multithreaded_trace_writes(tmp_path: Path) -> None:
    store = TraceStore(tmp_path / "concurrent.db")
    errors: list[Exception] = []

    def worker(worker_id: int) -> None:
        try:
            meta = store.create_trace(TraceMetadata(name=f"worker-{worker_id}", agent_name="pool"))
            for step_idx in range(15):
                store.append_step(
                    meta.trace_id,
                    RecordedStep(
                        step_index=step_idx,
                        event_type=EventType.TOOL_CALL,
                        request_hash=f"w{worker_id}-s{step_idx}",
                        tool_name="work",
                        tool_result={"w": worker_id, "s": step_idx},
                        cost_usd=0.001,
                    ),
                )
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    stats = store.get_stats()
    assert stats["trace_count"] == 6
    assert stats["total_steps"] == 90
    store.close()
