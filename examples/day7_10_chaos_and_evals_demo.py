"""Days 7-10 Demo: Chaos Fault Injection During Replay + Deterministic Eval Gates + Security Scan."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import httpx

from agentvcr import (
    AgentVCR,
    ChaosReplayTransport,
    ReplayFaultRule,
    analyze_trace,
    assert_cost_under,
    assert_no_live_calls,
    assert_no_prompt_drift,
    assert_tool_sequence,
    scan_trace,
    tool,
)


@tool(side_effect=True)
def emit_invoice(order_id: str) -> dict[str, str]:
    return {"invoice": f"inv_{order_id}", "status": "issued"}


def _mock_llm(req: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": "gpt-4o",
            "choices": [{"message": {"content": "ok"}}],
            "usage": {"prompt_tokens": 150, "completion_tokens": 40},
        },
    )


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        vcr = AgentVCR(db_path=Path(tmp) / "days7_10.db")

        with vcr.record("invoice-flow"):
            with httpx.Client(transport=httpx.MockTransport(_mock_llm)) as client:
                client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": "Bearer sk-proj-secret1234567890abcdef"},
                    json={"model": "gpt-4o", "messages": [{"role": "user", "content": "Issue invoice"}]},
                )
            emit_invoice("ord_77")

        # 1) RetryLab chaos bridge during replay
        chaos = ChaosReplayTransport(faults=[ReplayFaultRule(step_index=0, status_code=429, times=1)])
        with vcr.replay("invoice-flow", patch_http=False) as rep:
            with httpx.Client(transport=chaos) as client:
                first = client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": "Bearer sk-proj-secret1234567890abcdef"},
                    json={"model": "gpt-4o", "messages": [{"role": "user", "content": "Issue invoice"}]},
                )
                assert first.status_code == 429
                retry = client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": "Bearer sk-proj-secret1234567890abcdef"},
                    json={"model": "gpt-4o", "messages": [{"role": "user", "content": "Issue invoice"}]},
                )
                assert retry.status_code == 200
            emit_invoice("ord_77")

        # 2) Deterministic Eval Assertions
        assert_no_live_calls(rep)
        assert_no_prompt_drift(rep)
        meta, steps = vcr.store.get_trace("invoice-flow")
        report = analyze_trace(meta, steps)
        assert_cost_under(report, max_cost_usd=0.05)
        assert_tool_sequence(steps, ["emit_invoice"])

        # 3) Cassette Security Scan
        sec = scan_trace(meta, steps)
        assert sec.passed, f"Unexpected findings: {sec.findings}"
        print(
            json.dumps(
                {
                    "replayed_steps": rep.replayed_steps_count,
                    "saved_cost_usd": rep.saved_cost_usd,
                    "security_passed": sec.passed,
                },
                indent=2,
            )
        )
        vcr.close()


if __name__ == "__main__":
    main()
