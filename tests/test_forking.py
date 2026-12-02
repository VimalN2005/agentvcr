"""Tests for Time-Travel Forking (prefix replay + live tail + standalone lineage)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from agentvcr import AgentVCR, tool


def test_time_travel_fork_replays_prefix_and_records_standalone_fork(tmp_path: Path) -> None:
    db_path = tmp_path / "fork.db"
    vcr = AgentVCR(db_path=db_path)
    executed_tools: list[str] = []
    live_llm_calls: list[str] = []

    @tool(side_effect=True)
    def charge_card(amount: int) -> str:
        executed_tools.append(f"charge:{amount}")
        return f"charged:{amount}"

    @tool(side_effect=True)
    def notify_user(msg: str) -> str:
        executed_tools.append(f"notify:{msg}")
        return f"notified:{msg}"

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        prompt = body["messages"][0]["content"]
        live_llm_calls.append(prompt)
        return httpx.Response(200, json={"reply": f"ok:{prompt}"})

    def run_pipeline(client: httpx.Client, step2_prompt: str) -> list[str]:
        r0 = client.post("https://api.openai.com/v1/chat/completions", json={"messages": [{"content": "s0"}]})
        t1 = charge_card(100)
        r2 = client.post("https://api.openai.com/v1/chat/completions", json={"messages": [{"content": step2_prompt}]})
        t3 = notify_user(r2.json()["reply"])
        return [r0.json()["reply"], t1, r2.json()["reply"], t3]

    with vcr.record("orig-pipeline") as orig_sess:
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            run_pipeline(client, "buggy-step2")

    assert executed_tools == ["charge:100", "notify:ok:buggy-step2"]
    assert live_llm_calls == ["s0", "buggy-step2"]

    executed_tools.clear()
    live_llm_calls.clear()

    # Fork from step 2: steps 0..1 replay (no charge_card, no s0 LLM call), steps 2..3 run live!
    with vcr.fork("orig-pipeline", from_step=2, new_name="fixed-pipeline") as fork_sess:
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            out = run_pipeline(client, "fixed-step2")

    assert out == ["ok:s0", "charged:100", "ok:fixed-step2", "notified:ok:fixed-step2"]
    assert fork_sess.replayed_steps_count == 2
    assert fork_sess.live_steps_count == 2
    assert live_llm_calls == ["fixed-step2"]
    assert executed_tools == ["notify:ok:fixed-step2"]

    fork_meta, fork_steps = vcr.store.get_trace("fixed-pipeline")
    assert fork_meta.parent_trace_id == orig_sess.trace_meta.trace_id
    assert fork_meta.fork_step == 2
    assert len(fork_steps) == 4

    # Forked trace is completely standalone and replayable from step 0..3
    executed_tools.clear()
    with vcr.replay("fixed-pipeline"):
        def fail_net(req: httpx.Request) -> httpx.Response:
            raise AssertionError("Forked trace must replay offline")

        with httpx.Client(transport=httpx.MockTransport(fail_net)) as client:
            replayed_out = run_pipeline(client, "fixed-step2")
    assert replayed_out == out
    assert executed_tools == []
    vcr.close()
