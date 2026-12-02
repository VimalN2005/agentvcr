"""Day 1 tests for HTTPX sync, async, singleton client, and concurrent record/replay."""

from __future__ import annotations

import json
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


def _mock_llm(calls: list[str]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        prompt = body["messages"][0]["content"]
        calls.append(prompt)
        return httpx.Response(
            200,
            json={
                "model": "gpt-4o",
                "choices": [{"message": {"role": "assistant", "content": f"reply:{prompt}"}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 50},
            },
        )

    return httpx.MockTransport(handler)


def test_sync_httpx_record_and_offline_replay(tmp_path: Path) -> None:
    db_path = tmp_path / "sync.db"
    vcr = AgentVCR(db_path=db_path)
    calls: list[str] = []

    with vcr.record("sync-run"):
        with httpx.Client(transport=_mock_llm(calls)) as client:
            resp = client.post(
                "https://api.openai.com/v1/chat/completions",
                json={"model": "gpt-4o", "messages": [{"role": "user", "content": "step0"}]},
            )
            assert resp.status_code == 200
            assert resp.json()["choices"][0]["message"]["content"] == "reply:step0"

    assert calls == ["step0"]

    def fail_network(req: httpx.Request) -> httpx.Response:
        raise AssertionError("Network must not be called during replay")

    with vcr.replay("sync-run") as rep:
        with httpx.Client(transport=httpx.MockTransport(fail_network)) as client:
            resp2 = client.post(
                "https://api.openai.com/v1/chat/completions",
                json={"model": "gpt-4o", "messages": [{"role": "user", "content": "step0"}]},
            )
            assert resp2.headers["X-AgentVCR-Replayed"] == "true"
            assert resp2.json()["choices"][0]["message"]["content"] == "reply:step0"

    assert rep.replayed_steps_count == 1
    assert rep.saved_cost_usd > 0
    vcr.close()


def test_preexisting_httpx_client_is_intercepted(tmp_path: Path) -> None:
    db_path = tmp_path / "singleton.db"
    vcr = AgentVCR(db_path=db_path)
    calls: list[str] = []

    # Client constructed BEFORE entering AgentVCR context (like module-level OpenAI client)
    client = httpx.Client(transport=_mock_llm(calls))
    try:
        with vcr.record("singleton-run"):
            r1 = client.post(
                "https://api.openai.com/v1/chat/completions",
                json={"model": "gpt-4o", "messages": [{"role": "user", "content": "singleton"}]},
            )
            assert r1.json()["choices"][0]["message"]["content"] == "reply:singleton"

        assert calls == ["singleton"]
        calls.clear()

        with vcr.replay("singleton-run"):
            r2 = client.post(
                "https://api.openai.com/v1/chat/completions",
                json={"model": "gpt-4o", "messages": [{"role": "user", "content": "singleton"}]},
            )
            assert r2.headers["X-AgentVCR-Replayed"] == "true"
            assert r2.json()["choices"][0]["message"]["content"] == "reply:singleton"

        assert calls == []
    finally:
        client.close()
        vcr.close()


def test_async_httpx_out_of_order_replay(tmp_path: Path) -> None:
    db_path = tmp_path / "async.db"
    vcr = AgentVCR(db_path=db_path)
    calls: list[str] = []

    async def scenario() -> None:
        with vcr.record("async-order"):
            async with httpx.AsyncClient(transport=_mock_llm(calls)) as client:
                r_a = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    json={"model": "gpt-4o", "messages": [{"role": "user", "content": "A"}]},
                )
                r_b = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    json={"model": "gpt-4o", "messages": [{"role": "user", "content": "B"}]},
                )
                assert r_a.json()["choices"][0]["message"]["content"] == "reply:A"
                assert r_b.json()["choices"][0]["message"]["content"] == "reply:B"

        def fail_network(req: httpx.Request) -> httpx.Response:
            raise AssertionError("Must replay offline")

        # Even if called in reverse order during replay (e.g. concurrent gather), hash matching resolves both
        with vcr.replay("async-order"):
            async with httpx.AsyncClient(transport=httpx.MockTransport(fail_network)) as client:
                r_b2 = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    json={"model": "gpt-4o", "messages": [{"role": "user", "content": "B"}]},
                )
                r_a2 = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    json={"model": "gpt-4o", "messages": [{"role": "user", "content": "A"}]},
                )
                assert r_b2.json()["choices"][0]["message"]["content"] == "reply:B"
                assert r_a2.json()["choices"][0]["message"]["content"] == "reply:A"
                assert r_b2.headers["X-AgentVCR-Replayed"] == "true"

    try:
        _run_coro(scenario())
    finally:
        vcr.close()
