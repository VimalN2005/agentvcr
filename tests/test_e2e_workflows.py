"""End-to-end regression tests covering record, redaction, replay, fork, export/import, and HTML report."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from agentvcr import (
    AgentVCR,
    MatchMode,
    analyze_trace,
    get_active_session,
    tool,
    write_trace_html,
)


def test_full_agent_lifecycle_e2e(tmp_path: Path) -> None:
    db_a = tmp_path / "prod.db"
    db_b = tmp_path / "ci_repro.db"
    cassette = tmp_path / "bug_repro.json"
    html_out = tmp_path / "timeline.html"

    live_effects: list[str] = []

    @tool(side_effect=True)
    def charge_customer(cid: str, cents: int) -> dict[str, object]:
        live_effects.append(f"charge:{cid}:{cents}")
        return {"ok": True, "cents": cents}

    def llm_handler(req: httpx.Request) -> httpx.Response:
        payload = json.loads(req.content.decode("utf-8"))
        prompt = payload["messages"][-1]["content"]
        return httpx.Response(
            200,
            json={
                "model": "gpt-4o",
                "choices": [{"message": {"content": f"ans:{prompt}"}}],
                "usage": {"prompt_tokens": 200, "completion_tokens": 50},
            },
        )

    def run_agent(client: httpx.Client, q2: str) -> str:
        client.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": "Bearer sk-proj-secretkey1234567890"},
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": "step0"}]},
        )
        charge_customer("cust_1", 1500)
        sess = get_active_session()
        assert sess is not None
        sess.checkpoint("mid", {"email": "alice@example.com"})
        r2 = client.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": "Bearer sk-proj-secretkey1234567890"},
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": q2}]},
        )
        return r2.json()["choices"][0]["message"]["content"]

    vcr_prod = AgentVCR(db_path=db_a)
    with vcr_prod.record("prod-bug", agent_name="billing-agent", tags={"env": "prod"}):
        with httpx.Client(transport=httpx.MockTransport(llm_handler)) as c:
            assert run_agent(c, "buggy-q2") == "ans:buggy-q2"

    assert live_effects == ["charge:cust_1:1500"]
    vcr_prod.store.export_json("prod-bug", cassette)
    vcr_prod.close()

    # Import into clean CI DB, fork from step 3, analyze, and render HTML
    vcr_ci = AgentVCR(db_path=db_b)
    vcr_ci.store.import_json(cassette)

    live_effects.clear()
    with vcr_ci.fork("prod-bug", from_step=3, new_name="fixed-run", match_mode=MatchMode.HYBRID) as fk:
        with httpx.Client(transport=httpx.MockTransport(llm_handler)) as c:
            assert run_agent(c, "fixed-q2") == "ans:fixed-q2"

    assert live_effects == []  # charge_customer at step 1 was replayed!
    assert fk.replayed_steps_count == 3
    assert fk.live_steps_count == 1

    meta, steps = vcr_ci.store.get_trace("fixed-run")
    report = analyze_trace(meta, steps)
    assert report.total_steps == 4
    assert report.total_redactions >= 2
    write_trace_html(meta, steps, html_out)
    assert html_out.exists()
    vcr_ci.close()
