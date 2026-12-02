"""Tests for sync and async SSE streaming record and replay."""

from __future__ import annotations

from collections.abc import Coroutine
from pathlib import Path
from typing import Any

import httpx

from agentvcr import AgentVCR


def _run_coro(coro: Coroutine[Any, Any, Any]) -> Any:
    try:
        while True:
            coro.send(None)
    except StopIteration as exc:
        return exc.value


def _sse_handler(request: httpx.Request) -> httpx.Response:
    sse_payload = (
        b'data: {"delta":"Hello "}\n\n'
        b'data: {"delta":"AgentVCR"}\n\n'
        b"data: [DONE]\n\n"
    )
    return httpx.Response(
        200,
        headers={"Content-Type": "text/event-stream"},
        content=sse_payload,
    )


def test_sync_sse_streaming_record_and_replay(tmp_path: Path) -> None:
    db_path = tmp_path / "sse_sync.db"
    vcr = AgentVCR(db_path=db_path)

    with vcr.record("sse-sync"):
        with httpx.Client(transport=httpx.MockTransport(_sse_handler)) as client:
            with client.stream(
                "POST",
                "https://api.openai.com/v1/chat/completions",
                json={"model": "gpt-4o", "stream": True, "messages": [{"role": "user", "content": "hi"}]},
            ) as resp:
                lines = [line for line in resp.iter_lines() if line]

    assert len(lines) == 3

    def fail_net(req: httpx.Request) -> httpx.Response:
        raise AssertionError("Must replay SSE offline")

    with vcr.replay("sse-sync"):
        with httpx.Client(transport=httpx.MockTransport(fail_net)) as client:
            with client.stream(
                "POST",
                "https://api.openai.com/v1/chat/completions",
                json={"model": "gpt-4o", "stream": True, "messages": [{"role": "user", "content": "hi"}]},
            ) as resp:
                replayed_lines = [line for line in resp.iter_lines() if line]

    assert replayed_lines == lines
    vcr.close()


def test_async_sse_streaming_record_and_replay(tmp_path: Path) -> None:
    db_path = tmp_path / "sse_async.db"
    vcr = AgentVCR(db_path=db_path)

    async def scenario() -> None:
        with vcr.record("sse-async"):
            async with httpx.AsyncClient(transport=httpx.MockTransport(_sse_handler)) as client:
                async with client.stream(
                    "POST",
                    "https://api.openai.com/v1/chat/completions",
                    json={"model": "gpt-4o", "stream": True, "messages": [{"role": "user", "content": "hi"}]},
                ) as resp:
                    lines = [line async for line in resp.aiter_lines() if line]

        assert len(lines) == 3

        def fail_net(req: httpx.Request) -> httpx.Response:
            raise AssertionError("Must replay async SSE offline")

        with vcr.replay("sse-async"):
            async with httpx.AsyncClient(transport=httpx.MockTransport(fail_net)) as client:
                async with client.stream(
                    "POST",
                    "https://api.openai.com/v1/chat/completions",
                    json={"model": "gpt-4o", "stream": True, "messages": [{"role": "user", "content": "hi"}]},
                ) as resp:
                    replayed_lines = [line async for line in resp.aiter_lines() if line]

        assert replayed_lines == lines

    try:
        _run_coro(scenario())
    finally:
        vcr.close()
