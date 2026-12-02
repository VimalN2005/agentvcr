# AgentVCR

**Deterministic AI Agent Replay, Time-Travel Debugging & Regression Testing Engine**

AgentVCR solves non-deterministic LLM Heisenbugs, high debugging API costs, slow multi-step iteration loops, and dangerous side-effects during testing — extending the `httpx` transport-interception architecture from [RetryLab](https://github.com/VimalN2005/retrylab) into AI agent execution traces.

## Day 1 Milestone (Core Record & Deterministic Replay)

- **HTTPX Sync & Async Interception (`AgentVCRTransport` / `AsyncAgentVCRTransport`)**: Transparently records and replays outbound LLM API calls without modifying SDK client code.
- **SQLite Trace Store (`TraceStore`)**: Thread-safe WAL-mode SQLite persistence (`traces` & `steps` tables) with portable JSON cassette export/import.
- **Deterministic SHA-256 Request Hashing**: Canonicalizes request method, URL, and payload while stripping volatile headers (`x-request-id`, `date`, `user-agent`, etc.) and fields.
- **Destructive Side-Effect Guard (`@tool(side_effect=True)`)**: Sync & async decorator that records tool outputs/exceptions on live runs and **never executes** side-effectful functions (`charge_stripe`, `send_email`, `delete_db_row`) during replay.

## Quickstart

```python
import httpx
from agentvcr import AgentVCR, tool

@tool(side_effect=True)
def send_email(to: str, subject: str) -> dict[str, str]:
    # Never executed during replay!
    return {"status": "sent", "to": to}

vcr = AgentVCR(".agentvcr/traces.db")

with vcr.record("checkout-agent"):
    # Live LLM HTTP calls + @tool calls are recorded into SQLite
    ...

with vcr.replay("checkout-agent"):
    # Runs 100% offline in milliseconds at $0 API cost & 0 side effects
    ...

with vcr.fork("checkout-agent", from_step=2, new_name="checkout-agent-fixed"):
    # Steps 0..1 replay in <1ms; Steps 2+ run live and save into a new standalone trace!
    ...
```

## Run Locally

```bash
pip install -e ".[dev]"
python examples/day1_demo.py
python examples/day3_fork_demo.py
pytest
```

## Roadmap

- [x] **Day 1:** Core HTTPX Sync/Async Record & Replay + SQLite Store + SHA-256 Hashing + `@tool` Side-Effect Guard
- [x] **Day 2:** Secret & PII Redaction (`SecretRedactor`) + Safe Object Serialization (`NonSerializableWarning`) + `PromptDriftDiff` / Fuzzy & Step-Index Matching
- [x] **Day 3:** Time-Travel Forking (`vcr.fork(from_step=N)`) + SSE Streaming Replay + `requests` Adapter
- [ ] **Day 4:** Pytest CI Plugin (`@pytest.mark.vcr`), Rich CLI (`agentvcr inspect/diff`), and OpenTelemetry Spans
