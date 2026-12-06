"""Tests for AsyncChaosReplayTransport offline fault injection during async replay."""

from __future__ import annotations

from collections.abc import Coroutine
from pathlib import Path
from typing import Any

import httpx

from agentvcr import AgentVCR, AsyncChaosReplayTransport, ReplayFaultRule


def _run_coro(coro: Coroutine[Any, Any, Any]) -> Any:
    try:
        while True:
            coro.send(None)
    except StopIteration as exc:
        return exc.value


def test_async_chaos_replay_transport(tmp_path: Path) -> None:
    vcr = AgentVCR(db_path=tmp_path / "async_chaos.db")

    def mock_llm(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    async def scenario() -> None:
        with vcr.record("async-chaos-run"):
            async with httpx.AsyncClient(transport=httpx.MockTransport(mock_llm)) as client:
                r = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    json={"messages": [{"role": "user", "content": "ping"}]},
                )
                assert r.status_code == 200

        chaos = AsyncChaosReplayTransport(faults=[ReplayFaultRule(step_index=0, status_code=503, times=1)])
        with vcr.replay("async-chaos-run", patch_http=False):
            async with httpx.AsyncClient(transport=chaos) as client:
                r_err = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    json={"messages": [{"role": "user", "content": "ping"}]},
                )
                assert r_err.status_code == 503
                assert r_err.headers["X-AgentVCR-Chaos"] == "true"

                r_ok = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    json={"messages": [{"role": "user", "content": "ping"}]},
                )
                assert r_ok.status_code == 200
                assert r_ok.headers["X-AgentVCR-Replayed"] == "true"

    try:
        _run_coro(scenario())
    finally:
        vcr.close()
