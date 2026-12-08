"""Tests for deterministic clock/PRNG/UUID freezing and framework tool registry/callback adapters."""

from __future__ import annotations

import random
from pathlib import Path

from agentvcr import (
    AgentVCR,
    AgentVCRCallbackHandler,
    freeze_determinism,
    wrap_tool_registry,
)


def test_freeze_determinism_reproducibility_and_restore() -> None:
    with freeze_determinism(seed=123, start_iso="2026-05-01T10:00:00+00:00", step_ms=500) as (c1, u1):
        seq1 = [random.randint(1, 1000), c1.now().isoformat(), str(u1.next_uuid())]
        seq1_next = [c1.now().isoformat(), str(u1.next_uuid())]

    with freeze_determinism(seed=123, start_iso="2026-05-01T10:00:00+00:00", step_ms=500) as (c2, u2):
        seq2 = [random.randint(1, 1000), c2.now().isoformat(), str(u2.next_uuid())]
        seq2_next = [c2.now().isoformat(), str(u2.next_uuid())]

    assert seq1 == seq2
    assert seq1_next == seq2_next


def test_wrap_tool_registry_and_callback_handler(tmp_path: Path) -> None:
    vcr = AgentVCR(db_path=tmp_path / "integ.db")
    side_calls: list[str] = []

    def search(q: str) -> str:
        return f"hits:{q}"

    def charge(cid: str) -> str:
        side_calls.append(cid)
        return f"charged:{cid}"

    tools = wrap_tool_registry({"search": search, "charge": charge}, side_effect_tools=["charge"])
    cb = AgentVCRCallbackHandler(prefix="graph")

    with vcr.record("integ-run"):
        cb.on_chain_start("planner", {"query": "refund"})
        assert tools["search"]("refund") == "hits:refund"
        assert tools["charge"]("c1") == "charged:c1"
        cb.on_chain_end("planner", {"ok": True})

    assert side_calls == ["c1"]
    side_calls.clear()

    with vcr.replay("integ-run"):
        cb.on_chain_start("planner", {"query": "refund"})
        assert tools["search"]("refund") == "hits:refund"
        assert tools["charge"]("c1") == "charged:c1"
        cb.on_chain_end("planner", {"ok": True})

    assert side_calls == []
    vcr.close()
