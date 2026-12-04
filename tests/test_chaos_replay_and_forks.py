"""Tests for RetryLab chaos-replay injection, SDK client wrapping, and fork lineage trees."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from agentvcr import (
    AgentVCR,
    ChaosReplayTransport,
    MatchMode,
    ReplayFaultRule,
    build_fork_tree,
    compare_traces,
    patch_sdk_client,
)


class _DummyOpenAISDK:
    def __init__(self, http_client: httpx.Client) -> None:
        self._client = http_client


def test_sdk_wrapper_and_chaos_fault_during_replay(tmp_path: Path) -> None:
    vcr = AgentVCR(db_path=tmp_path / "chaos.db")

    def mock_llm(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    # Patch SDK client directly without relying on global init patch
    sdk = _DummyOpenAISDK(httpx.Client(transport=httpx.MockTransport(mock_llm)))
    patch_sdk_client(sdk)

    with vcr.record("sdk-run", patch_http=False):
        r = sdk._client.post(
            "https://api.openai.com/v1/chat/completions",
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert r.status_code == 200
    sdk._client.close()

    # Replay with RetryLab-style fault rule: first attempt at step 0 gets 429, retry succeeds offline!
    chaos_transport = ChaosReplayTransport(
        faults=[ReplayFaultRule(step_index=0, status_code=429, times=1)]
    )
    with vcr.replay("sdk-run", patch_http=False):
        with httpx.Client(transport=chaos_transport) as client:
            r_fail = client.post(
                "https://api.openai.com/v1/chat/completions",
                json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
            )
            assert r_fail.status_code == 429
            assert r_fail.headers["X-AgentVCR-Chaos"] == "true"

            r_ok = client.post(
                "https://api.openai.com/v1/chat/completions",
                json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
            )
            assert r_ok.status_code == 200
            assert r_ok.headers["X-AgentVCR-Replayed"] == "true"
    vcr.close()


def test_fork_tree_and_compare_traces(tmp_path: Path) -> None:
    vcr = AgentVCR(db_path=tmp_path / "tree.db")

    def mock_llm(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        return httpx.Response(200, json={"echo": body["messages"][0]["content"]})

    with vcr.record("root-run"):
        with httpx.Client(transport=httpx.MockTransport(mock_llm)) as c:
            c.post("https://api.openai.com/v1/chat/completions", json={"messages": [{"content": "p0"}]})
            c.post("https://api.openai.com/v1/chat/completions", json={"messages": [{"content": "p1"}]})

    with vcr.fork("root-run", from_step=1, new_name="branch-a", match_mode=MatchMode.STRICT):
        with httpx.Client(transport=httpx.MockTransport(mock_llm)) as c:
            c.post("https://api.openai.com/v1/chat/completions", json={"messages": [{"content": "p0"}]})
            c.post("https://api.openai.com/v1/chat/completions", json={"messages": [{"content": "p1-a"}]})

    with vcr.fork("branch-a", from_step=1, new_name="branch-a-sub", match_mode=MatchMode.STRICT):
        with httpx.Client(transport=httpx.MockTransport(mock_llm)) as c:
            c.post("https://api.openai.com/v1/chat/completions", json={"messages": [{"content": "p0"}]})
            c.post("https://api.openai.com/v1/chat/completions", json={"messages": [{"content": "p1-b"}]})

    tree = build_fork_tree(vcr.store, "root-run")
    assert tree.trace.name == "root-run"
    assert len(tree.children) == 1
    assert tree.children[0].trace.name == "branch-a"
    assert tree.children[0].children[0].trace.name == "branch-a-sub"

    diff = compare_traces(vcr.store, "root-run", "branch-a")
    assert diff["identical_steps"] == 1
    assert diff["steps"][1]["status"] == "drifted"
    vcr.close()
