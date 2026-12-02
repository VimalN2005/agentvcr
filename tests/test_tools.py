"""Day 1 tests for @tool sync/async execution, exceptions, and side-effect guard."""

from __future__ import annotations

from collections.abc import Coroutine
from pathlib import Path
from typing import Any

import pytest

from agentvcr import AgentVCR, SideEffectBlockedError, tool


def _run_coro(coro: Coroutine[Any, Any, Any]) -> Any:
    try:
        while True:
            coro.send(None)
    except StopIteration as exc:
        return exc.value


def test_tool_sync_async_exceptions_and_side_effect_guard(tmp_path: Path) -> None:
    db_path = tmp_path / "tools.db"
    vcr = AgentVCR(db_path=db_path)
    calls: list[str] = []

    @tool(side_effect=True)
    def delete_row(row_id: int) -> dict[str, int]:
        calls.append(f"delete:{row_id}")
        return {"deleted": row_id}

    @tool
    async def fetch_async(key: str) -> str:
        calls.append(f"async:{key}")
        if key == "bad":
            raise ValueError("missing key")
        return f"val:{key}"

    async def scenario() -> None:
        with vcr.record("tool-trace"):
            assert delete_row(42) == {"deleted": 42}
            assert await fetch_async("good") == "val:good"
            with pytest.raises(ValueError, match="missing key"):
                await fetch_async("bad")

        assert calls == ["delete:42", "async:good", "async:bad"]
        calls.clear()

        with vcr.replay("tool-trace"):
            assert delete_row(42) == {"deleted": 42}
            assert await fetch_async("good") == "val:good"
            with pytest.raises(ValueError, match="missing key"):
                await fetch_async("bad")
            with pytest.raises(SideEffectBlockedError):
                delete_row(99)

        assert calls == []

    try:
        _run_coro(scenario())
    finally:
        vcr.close()
