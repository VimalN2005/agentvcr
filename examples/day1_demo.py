"""Day 1 Demo: Deterministic Record & Zero-Cost Replay with Side-Effect Protection."""

from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

import httpx

from agentvcr import AgentVCR, PromptDriftError, tool

SIDE_EFFECT_LOG: list[str] = []


@tool(side_effect=True)
def charge_stripe(customer_id: str, amount_cents: int) -> dict[str, object]:
    """Simulated destructive payment charge."""
    SIDE_EFFECT_LOG.append(f"LIVE_CHARGE:{customer_id}:{amount_cents}")
    return {"charge_id": "ch_live_999", "status": "succeeded", "amount": amount_cents}


@tool(side_effect=True)
def send_email(recipient: str, subject: str) -> dict[str, str]:
    """Simulated destructive email delivery."""
    SIDE_EFFECT_LOG.append(f"LIVE_EMAIL:{recipient}:{subject}")
    return {"message_id": "msg_live_42", "status": "sent"}


def _mock_llm_handler(request: httpx.Request) -> httpx.Response:
    """Simulate a slow upstream LLM API."""
    time.sleep(0.05)
    payload = json.loads(request.content.decode("utf-8"))
    step_prompt = payload["messages"][-1]["content"]
    return httpx.Response(
        200,
        json={
            "id": "chatcmpl-day1",
            "model": "gpt-4o",
            "choices": [{"message": {"role": "assistant", "content": f"LLM_ACK: {step_prompt}"}}],
            "usage": {"prompt_tokens": 250, "completion_tokens": 120},
        },
    )


def run_agent(client: httpx.Client, *, prompt: str = "Plan order") -> list[str]:
    r0 = client.post(
        "https://api.openai.com/v1/chat/completions",
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": prompt}]},
    )
    t1 = charge_stripe("cus_123", 4900)
    r2 = client.post(
        "https://api.openai.com/v1/chat/completions",
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": "Verify receipt"}]},
    )
    t3 = send_email("alice@example.com", "Order Confirmed")
    return [
        r0.json()["choices"][0]["message"]["content"],
        str(t1),
        r2.json()["choices"][0]["message"]["content"],
        str(t3),
    ]


def main() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "day1.db"
        vcr = AgentVCR(db_path=db_path)

        print("1) RECORDING live agent run...")
        t_rec = time.perf_counter()
        with vcr.record("order-agent-day1") as rec:
            with httpx.Client(transport=httpx.MockTransport(_mock_llm_handler)) as client:
                out_rec = run_agent(client)
        rec_ms = (time.perf_counter() - t_rec) * 1000.0
        print(f"   Recorded {rec.live_steps_count} steps in {rec_ms:.1f}ms")
        print(f"   Live side effects executed: {SIDE_EFFECT_LOG}")

        SIDE_EFFECT_LOG.clear()
        print("\n2) REPLAYING deterministically offline ($0 API cost, 0 side effects)...")
        t_rep = time.perf_counter()
        with vcr.replay("order-agent-day1") as rep:
            def _fail_if_network(req: httpx.Request) -> httpx.Response:
                raise AssertionError("Network must NEVER be called during replay!")

            with httpx.Client(transport=httpx.MockTransport(_fail_if_network)) as client:
                out_rep = run_agent(client)
        rep_ms = (time.perf_counter() - t_rep) * 1000.0
        assert out_rep == out_rec
        assert SIDE_EFFECT_LOG == []
        print(
            f"   Replayed {rep.replayed_steps_count} steps in {rep_ms:.2f}ms "
            f"| Saved ${rep.saved_cost_usd:.5f}"
        )
        print(f"   Live side effects during replay: {SIDE_EFFECT_LOG}")

        print("\n3) PROMPT DRIFT CHECK (strict SHA-256 detects changed prompt)...")
        try:
            with vcr.replay("order-agent-day1"):
                with httpx.Client(transport=httpx.MockTransport(_mock_llm_handler)) as client:
                    run_agent(client, prompt="Plan order, urgently")
        except PromptDriftError as err:
            print(f"   Caught PromptDriftError as expected: {str(err).splitlines()[0]}")
        finally:
            vcr.close()


if __name__ == "__main__":
    main()
