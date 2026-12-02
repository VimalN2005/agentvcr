"""Full AgentVCR Showcase: Record, Redact, Replay, Drift Diff, Fork, Analytics & HTML Report."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import httpx

from agentvcr import (
    AgentVCR,
    MatchMode,
    PromptDriftError,
    analyze_trace,
    get_active_session,
    tool,
    write_trace_html,
)

SIDE_EFFECTS: list[str] = []


@tool(side_effect=True)
def charge_stripe(customer_id: str, amount_cents: int) -> dict[str, object]:
    SIDE_EFFECTS.append(f"charge:{customer_id}:{amount_cents}")
    return {"charge_id": "ch_123", "amount_cents": amount_cents}


@tool(side_effect=True)
def send_email(recipient: str, body: str) -> dict[str, str]:
    SIDE_EFFECTS.append(f"email:{recipient}")
    return {"status": "sent", "to": recipient}


def _mock_llm(req: httpx.Request) -> httpx.Response:
    body = json.loads(req.content.decode("utf-8"))
    prompt = body["messages"][-1]["content"]
    return httpx.Response(
        200,
        json={
            "model": "gpt-4o",
            "choices": [{"message": {"content": f"LLM:{prompt}"}}],
            "usage": {"prompt_tokens": 300, "completion_tokens": 90},
        },
    )


def run_order_agent(client: httpx.Client, *, receipt_prompt: str) -> str:
    client.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": "Bearer sk-proj-livekey1234567890abcd"},
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": "Validate cart"}]},
    )
    charge = charge_stripe("cus_42", 2900)
    sess = get_active_session()
    assert sess is not None
    sess.checkpoint("after_charge", charge)
    r2 = client.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": "Bearer sk-proj-livekey1234567890abcd"},
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": receipt_prompt}]},
    )
    msg = r2.json()["choices"][0]["message"]["content"]
    send_email("user@example.com", msg)
    return msg


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        vcr = AgentVCR(db_path=tmp_path / "showcase.db")

        with vcr.record("prod-order", agent_name="order-bot", tags={"env": "prod"}) as rec:
            with httpx.Client(transport=httpx.MockTransport(_mock_llm)) as client:
                run_order_agent(client, receipt_prompt="Generate plain receipt")
        print(f"[Record] steps={rec.live_steps_count}, redactions={rec.redaction_count}")

        SIDE_EFFECTS.clear()
        with vcr.replay("prod-order") as rep:
            with httpx.Client(transport=httpx.MockTransport(_mock_llm)) as client:
                run_order_agent(client, receipt_prompt="Generate plain receipt")
        assert SIDE_EFFECTS == []
        print(f"[Replay] steps={rep.replayed_steps_count}, saved=${rep.saved_cost_usd:.5f}, side_effects={SIDE_EFFECTS}")

        try:
            with vcr.replay("prod-order", match_mode=MatchMode.STRICT):
                with httpx.Client(transport=httpx.MockTransport(_mock_llm)) as client:
                    run_order_agent(client, receipt_prompt="Generate itemized receipt")
        except PromptDriftError as err:
            print(f"[Drift] Caught PromptDriftError at step {err.diff.step_index if err.diff else '?'}")

        with vcr.fork("prod-order", from_step=3, new_name="prod-order-fixed") as fork_sess:
            with httpx.Client(transport=httpx.MockTransport(_mock_llm)) as client:
                run_order_agent(client, receipt_prompt="Generate itemized receipt")
        print(f"[Fork] replayed={fork_sess.replayed_steps_count}, live={fork_sess.live_steps_count}")

        meta, steps = vcr.store.get_trace("prod-order-fixed")
        report = analyze_trace(meta, steps)
        html_file = write_trace_html(meta, steps, tmp_path / "timeline.html")
        print(f"[Report] total_steps={report.total_steps}, html={html_file.name}")
        vcr.close()


if __name__ == "__main__":
    main()
