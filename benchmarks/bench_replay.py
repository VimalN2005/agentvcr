"""Benchmark comparing live simulated LLM runs vs deterministic AgentVCR replay."""

from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

import httpx

from agentvcr import AgentVCR, tool


def run_benchmark(num_steps: int = 10, simulated_llm_delay_s: float = 0.01) -> dict[str, float]:
    """Run a multi-step record vs replay latency and cost-savings benchmark."""
    with tempfile.TemporaryDirectory() as tmp:
        vcr = AgentVCR(db_path=Path(tmp) / "bench.db")

        @tool(side_effect=True)
        def side_tool(i: int) -> int:
            return i * 2

        def handler(req: httpx.Request) -> httpx.Response:
            if simulated_llm_delay_s > 0:
                time.sleep(simulated_llm_delay_s)
            return httpx.Response(
                200,
                json={
                    "model": "gpt-4o",
                    "choices": [{"message": {"content": "ok"}}],
                    "usage": {"prompt_tokens": 500, "completion_tokens": 150},
                },
            )

        def workload(client: httpx.Client) -> None:
            for idx in range(num_steps):
                client.post(
                    "https://api.openai.com/v1/chat/completions",
                    json={"model": "gpt-4o", "messages": [{"role": "user", "content": f"step-{idx}"}]},
                )
                side_tool(idx)

        t0 = time.perf_counter()
        with vcr.record("bench"):
            with httpx.Client(transport=httpx.MockTransport(handler)) as c:
                workload(c)
        record_ms = (time.perf_counter() - t0) * 1000.0

        t1 = time.perf_counter()
        with vcr.replay("bench") as rep:
            with httpx.Client(transport=httpx.MockTransport(handler)) as c:
                workload(c)
        replay_ms = (time.perf_counter() - t1) * 1000.0
        vcr.close()

        return {
            "steps": float(rep.replayed_steps_count),
            "record_ms": round(record_ms, 2),
            "replay_ms": round(replay_ms, 2),
            "speedup": round(record_ms / max(replay_ms, 0.01), 2),
            "saved_cost_usd": round(rep.saved_cost_usd, 6),
        }


if __name__ == "__main__":
    suite = {
        "small_10_steps": run_benchmark(num_steps=10, simulated_llm_delay_s=0.01),
        "medium_25_steps": run_benchmark(num_steps=25, simulated_llm_delay_s=0.005),
    }
    print(json.dumps(suite, indent=2))
