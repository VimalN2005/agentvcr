"""Day 3 Demo: Time-Travel Forking + SSE Streaming + Zero-Cost Prefix Replay."""

from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

import httpx

from agentvcr import AgentVCR, MatchMode, tool

EXECUTED: list[str] = []


@tool(side_effect=True)
def reserve_inventory(sku: str, qty: int) -> dict[str, object]:
    EXECUTED.append(f"reserve_inventory:{sku}:{qty}")
    return {"reservation_id": "res_001", "sku": sku, "qty": qty}


@tool(side_effect=True)
def send_confirmation(email: str, summary: str) -> dict[str, str]:
    EXECUTED.append(f"send_confirmation:{email}")
    return {"status": "sent", "summary": summary}


def _mock_llm(request: httpx.Request) -> httpx.Response:
    time.sleep(0.03)
    body = json.loads(request.content.decode("utf-8"))
    prompt = body["messages"][-1]["content"]
    return httpx.Response(
        200,
        json={
            "model": "gpt-4o",
            "choices": [{"message": {"role": "assistant", "content": f"ACK:{prompt}"}}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 45},
        },
    )


def run_workflow(client: httpx.Client, *, step2_prompt: str) -> list[str]:
    r0 = client.post(
        "https://api.openai.com/v1/chat/completions",
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": "Check SKU-42"}]},
    )
    t1 = reserve_inventory("SKU-42", 2)
    r2 = client.post(
        "https://api.openai.com/v1/chat/completions",
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": step2_prompt}]},
    )
    t3 = send_confirmation("buyer@example.com", r2.json()["choices"][0]["message"]["content"])
    return [r0.json()["choices"][0]["message"]["content"], str(t1), r2.json()["choices"][0]["message"]["content"], str(t3)]


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        vcr = AgentVCR(db_path=Path(tmp) / "fork_demo.db")
        with vcr.record("checkout-bug"):
            with httpx.Client(transport=httpx.MockTransport(_mock_llm)) as client:
                run_workflow(client, step2_prompt="Draft broken receipt")
        print(f"Recorded initial run. Live tools executed: {EXECUTED}")

        EXECUTED.clear()
        t0 = time.perf_counter()
        with vcr.fork("checkout-bug", from_step=2, new_name="checkout-fixed", match_mode=MatchMode.HYBRID) as f:
            with httpx.Client(transport=httpx.MockTransport(_mock_llm)) as client:
                fixed = run_workflow(client, step2_prompt="Draft clean formatted receipt")
        dt = (time.perf_counter() - t0) * 1000.0
        print(
            f"Forked from step 2 in {dt:.1f}ms | replayed={f.replayed_steps_count}, "
            f"live={f.live_steps_count}, tools_executed={EXECUTED}"
        )
        print(f"Final output: {fixed}")
        vcr.close()


if __name__ == "__main__":
    main()
