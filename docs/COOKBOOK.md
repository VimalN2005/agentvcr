# AgentVCR Cookbook

Practical recipes for production AI agent engineering, debugging, and CI.

## 1. Record Once, Replay Forever in Pytest CI

```python
import pytest

@pytest.mark.vcr(trace="checkout-happy-path", match_mode="strict")
def test_checkout_agent():
    ...
```

Run CI offline with zero API cost and emit a JSON telemetry artifact:

```bash
pytest --vcr-mode=replay --vcr-match=strict --vcr-report=artifacts/vcr_report.json
```

## 2. Time-Travel Forking from Step N

When an 8-step agent fails at Step 5, avoid paying or waiting for Steps 0–4 on every iteration:

```python
from agentvcr import AgentVCR, MatchMode

vcr = AgentVCR(".agentvcr/traces.db")
with vcr.fork("prod-bug-842", from_step=5, new_name="fix-attempt-1", match_mode=MatchMode.HYBRID):
    run_agent()
```

Steps `0..4` replay in milliseconds (with destructive `@tool(side_effect=True)` calls skipped), and Step `5+` runs live into a standalone forked trace.

## 3. What-If Counterfactual Replay (Zero Live Calls)

Test how your agent handles edge-case tool failures or malformed LLM JSON without hitting any external API:

```python
from agentvcr import inject_tool_error, mutate_tool_result

with vcr.replay("prod-bug-842", mutators=[
    mutate_tool_result(tool_name="fetch_inventory", new_result={"qty": 0}),
    inject_tool_error(tool_name="send_receipt", error_type="TimeoutError", message="SMTP down"),
]):
    run_agent()
```

## 4. RetryLab Chaos + AgentVCR Offline Resilience

Inject deterministic HTTP `429` or `503` faults during replay to test exponential backoff & retry loops offline:

```python
import httpx
from agentvcr import ChaosReplayTransport, ReplayFaultRule

chaos = ChaosReplayTransport(faults=[ReplayFaultRule(step_index=0, status_code=429, times=1)])
with vcr.replay("prod-bug-842", patch_http=False):
    with httpx.Client(transport=chaos) as client:
        call_agent_with_retries(client)
```

## 5. Polyglot TypeScript & Go Agents via `agentvcr proxy`

```bash
agentvcr proxy prod-bug-842 --port 8787
```

Point any OpenAI-compatible TS/Go/curl client to `http://127.0.0.1:8787/v1` (see `sdk/ts` and `sdk/go`).

## 6. Pre-Commit Security Audit & `.vcr.gz` Compression

```bash
agentvcr export prod-bug-842 -o cassettes/prod_bug.vcr.gz
agentvcr scan cassettes/prod_bug.vcr.gz
agentvcr verify-checksum cassettes/prod_bug.vcr.gz
```
