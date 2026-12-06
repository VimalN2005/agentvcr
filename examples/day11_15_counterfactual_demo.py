"""Days 11-15 Demo: Subagent Roles, Budgets, .vcr.gz Cassettes, Counterfactual Mutators & PR Scorecard."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import httpx

from agentvcr import (
    AgentVCR,
    BudgetConfig,
    export_trace_otel_spans,
    mutate_tool_result,
    read_cassette,
    render_pr_scorecard,
    tool,
    write_cassette,
)


@tool
def fetch_credit_score(user_id: str) -> int:
    return 760


def _mock_llm(req: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": "gpt-4o",
            "choices": [{"message": {"content": "approved"}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 25},
        },
    )


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        vcr = AgentVCR(db_path=tmp_path / "d11_15.db")

        with vcr.record("loan-v1", agent_name="coordinator", budget=BudgetConfig(max_steps=10)):
            with httpx.Client(transport=httpx.MockTransport(_mock_llm)) as client:
                client.post("https://api.openai.com/v1/chat/completions", json={"messages": [{"content": "intake"}]})
            with vcr.subagent("risk-worker"):
                score = fetch_credit_score("u_42")
                assert score == 760

        # Counterfactual replay: what if credit score was 480?
        with vcr.replay("loan-v1", mutators=[mutate_tool_result(tool_name="fetch_credit_score", new_result=480)]):
            with httpx.Client(transport=httpx.MockTransport(_mock_llm)) as client:
                client.post("https://api.openai.com/v1/chat/completions", json={"messages": [{"content": "intake"}]})
            with vcr.subagent("risk-worker"):
                cf_score = fetch_credit_score("u_42")
                assert cf_score == 480

        # Compressed .vcr.gz export + OTel spans + PR scorecard
        meta, steps = vcr.store.get_trace("loan-v1")
        gz = write_cassette(meta, steps, tmp_path / "loan-v1.vcr.gz")
        _, loaded_steps, bundle = read_cassette(gz, verify_checksum=True)
        spans = export_trace_otel_spans(meta, loaded_steps)
        md = render_pr_scorecard(vcr.store, "loan-v1", "loan-v1")

        print(
            json.dumps(
                {
                    "counterfactual_score": cf_score,
                    "cassette_schema": bundle["schema_version"],
                    "otel_spans": len(spans),
                    "scorecard_lines": len(md.splitlines()),
                },
                indent=2,
            )
        )
        vcr.close()


if __name__ == "__main__":
    main()
