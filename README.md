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

## CLI & Pytest CI Plugin

```bash
# Analyze, verify, security-scan, pack & score
agentvcr report checkout-agent --json
agentvcr verify checkout-agent
agentvcr scan cassettes/checkout.json
agentvcr pack cassettes/checkout.json -o cassettes/checkout.vcr.gz
agentvcr verify-checksum cassettes/checkout.vcr.gz
agentvcr scorecard baseline-v1 candidate-v2 -o scorecard.md
agentvcr audit-all
agentvcr proxy checkout-agent --port 8787
agentvcr html checkout-agent -o timeline.html
agentvcr studio --port 8765
agentvcr diff checkout-agent checkout-agent-fixed
agentvcr export checkout-agent -o cassettes/checkout.json

# Run deterministic AI agent regression tests in CI
pytest --vcr-mode=replay --vcr-match=strict
```

See [ARCHITECTURE.md](ARCHITECTURE.md) for RetryLab synergy, subsystem internals, and limitations/mitigations.

## Roadmap

- [x] **Day 1:** Core HTTPX Sync/Async Record & Replay + SQLite Store + SHA-256 Hashing + `@tool` Side-Effect Guard
- [x] **Day 2:** Secret & PII Redaction (`SecretRedactor`) + Safe Object Serialization (`NonSerializableWarning`) + `PromptDriftDiff` / Fuzzy & Step-Index Matching
- [x] **Day 3:** Time-Travel Forking (`vcr.fork(from_step=N)`) + SSE Streaming Replay + `requests` Adapter
- [x] **Day 4:** Pytest CI Plugin (`@pytest.mark.vcr`), Rich CLI (`agentvcr list/inspect/diff/export/import`), and OpenTelemetry Spans
- [x] **Day 5:** State Checkpoints (`session.checkpoint`), Multi-Provider Analytics (`analyze_trace`), Trace Search/Retention & GitHub Actions CI
- [x] **Day 6:** Standalone HTML Time-Travel Viewer (`agentvcr html`), Replay Benchmarks, Architecture Docs & `v0.2.0` Release
- [x] **Day 7:** RetryLab Chaos-Replay Bridge (`ChaosReplayTransport`), SDK Client Wrappers & Fork Lineage Trees
- [x] **Day 8:** FastAPI Time-Travel Studio Backend & Interactive Web Explorer (`agentvcr studio`)
- [x] **Day 9:** Cassette Security Scanner (`agentvcr scan`) & Deterministic Agent Eval Assertions (`agentvcr.evals`)
- [x] **Day 10:** `Dockerfile`, `.pre-commit-config.yaml`, Chaos+Evals Demo & `v0.3.0` Release
- [x] **Day 11:** Multi-Agent Subtrace Correlation (`vcr.subagent`) & `BudgetConfig` Guardrails
- [x] **Day 12:** Gzip `.vcr.gz` Compressed Cassettes, Schema Migration & SHA-256 Checksums (`pack` / `unpack` / `verify-checksum`)
- [x] **Day 13:** What-If Counterfactual Replay Mutators (`StepMutator`, `mutate_tool_result`, `inject_tool_error`, `mutate_http_response`)
- [x] **Day 14:** GitHub PR Markdown Regression Scorecard (`agentvcr scorecard`) & OTel Span JSON Exporter
- [x] **Day 15:** `AsyncChaosReplayTransport`, Counterfactual Showcase & `v0.4.0` Release
- [x] **Day 16:** Determinism Freezing (`freeze_determinism`), `wrap_tool_registry()` & `AgentVCRCallbackHandler`
- [x] **Day 17:** Polyglot HTTP Replay Proxy (`agentvcr proxy`) & Batch Suite Auditor (`agentvcr audit-all`)
- [x] **Day 18:** Polyglot Showcase, Public API Contract Tests & `v0.5.0` Release
