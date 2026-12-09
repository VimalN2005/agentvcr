<div align="center">

# 📼 AgentVCR

### **Record once. Fork anywhere. Replay deterministically at \$0 API cost.**

*A local-first, transport-level AI Agent Replay, Time-Travel Debugging, Chaos Simulation, and Regression Testing Engine for Python, TypeScript, and Go.*

[![CI](https://github.com/VimalN2005/agentvcr/actions/workflows/ci.yml/badge.svg)](https://github.com/VimalN2005/agentvcr/actions)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![TypeScript SDK](https://img.shields.io/badge/sdk-TypeScript-3178C6.svg)](sdk/ts)
[![Go SDK](https://img.shields.io/badge/sdk-Go%201.22+-00ADD8.svg)](sdk/go)
[![Release: v1.0.0](https://img.shields.io/badge/release-v1.0.0-purple.svg)](https://github.com/VimalN2005/agentvcr/releases)
[![Tests](https://img.shields.io/badge/tests-64%20passed-brightgreen.svg)](tests)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Code style: ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)

Reproduce non-deterministic LLM Heisenbugs 100%, eliminate debugging API bills, time-travel fork from any step in milliseconds, and block destructive side-effects during replay.

[Quickstart](#-quickstart) • [The Problem](#-the-problem-agentvcr-solves) • [Time-Travel Forking](#-time-travel-forking) • [Architecture](#-architecture--retrylab-synergy) • [Limitations](#-technical-limitations--mitigations) • [CLI](#-cli-reference) • [Roadmap](#-30-day-build-roadmap-complete)

<br/>

<p align="center">
  <img src="assets/terminal_demo.svg" alt="AgentVCR Terminal Replay Demo" width="850px" />
</p>

</div>

---

> [!IMPORTANT]
> **General Availability (`v1.0.0`) — 30-Day Engineering Sprint Complete (30/30 Days):**
> Built on the same zero-daemon transport-interception architecture pioneered in **[RetryLab](https://github.com/VimalN2005/retrylab)**, AgentVCR now ships full HTTPX (sync/async + SSE streaming) & `requests` interception, SQLite WAL + `.vcr.gz` checksummed cassettes, Time-Travel Forking, What-If Counterfactual Mutators, RetryLab Chaos-Replay Injection, Built-in Secret/PII Redaction + Pre-Commit Scanner, FastAPI Studio, Polyglot Proxy + TypeScript/Go SDKs, OpenTelemetry Export, and 64 automated tests.

---

## ⚡ The Problem AgentVCR Solves

| Production Pain Point | What Happens Without AgentVCR | How AgentVCR Fixes It |
| :--- | :--- | :--- |
| **1. Non-Deterministic Heisenbugs** | An 8-step agent fails at Step 6 in production; re-running locally yields slightly different LLM outputs and never reproduces the crash. | Replays the exact recorded LLM responses, SSE chunks, tool outputs, and exceptions 100% deterministically. |
| **2. High Debugging & CI API Bills** | Multi-step agents make 10–15 calls per run (`$0.10–$0.50`). Iterating 50 times in debugging or CI burns real money. | Once recorded, replay runs offline at **`$0.00` API cost** with automated token & cost-saved telemetry. |
| **3. Slow Iteration Loops** | Fixing Step 5's prompt forces waiting 15–30s on Steps 1–4 every single run. | **Time-Travel Forking (`vcr.fork(from_step=N)`)** replays Steps `0..N-1` in milliseconds and executes live only from Step `N` onward. |
| **4. Destructive Side-Effects** | Reproducing bugs risks firing `charge_stripe()`, `send_email()`, or `delete_db_row()` against real systems. | `@tool(side_effect=True)` **never executes** during replay or forked prefixes, and raises `SideEffectBlockedError` on unrecorded calls. |

---

## 💡 Architecture & RetryLab Synergy

<p align="center">
  <img src="assets/architecture.svg" alt="AgentVCR Architecture Diagram" width="880px" />
</p>

> **The Systems Story (`RetryLab` → `AgentVCR`):**
> First I built **[RetryLab](https://github.com/VimalN2005/retrylab)** to inject deterministic network/API faults (`429`, `500`, timeouts, idempotency audits) at the `httpx` / `requests` transport layer. Then I extended that exact transport-interception pattern into **AgentVCR**—recording/replaying AI agent runs and even bridging them via `ChaosReplayTransport` so you can test retry resilience *offline* inside replayed agent traces.

See [ARCHITECTURE.md](ARCHITECTURE.md) for deep module internals.

---

## 🚀 Quickstart

### Install

```bash
pip install -e ".[dev,studio]"
```

### 1. Record, Replay Offline, and Time-Travel Fork

```python
import httpx
from agentvcr import AgentVCR, MatchMode, tool

@tool(side_effect=True)
def charge_stripe(customer_id: str, amount_cents: int) -> dict[str, object]:
    # NEVER runs during replay or forked prefixes!
    return {"charge_id": "ch_live_123", "amount": amount_cents}

vcr = AgentVCR(".agentvcr/traces.db", ignore_fields=["request_nonce"])

# 1) Record live run (Authorization headers, API keys & PII are redacted automatically)
with vcr.record("checkout-agent", agent_name="billing-bot"):
    run_my_agent()

# 2) Replay 100% offline in milliseconds at $0 API cost
with vcr.replay("checkout-agent", match_mode=MatchMode.STRICT) as rep:
    run_my_agent()
print(f"Replayed {rep.replayed_steps_count} steps | Saved ${rep.saved_cost_usd:.5f}")

# 3) Time-Travel Fork from Step 3 (Steps 0..2 replay in <1ms; Step 3+ runs live!)
with vcr.fork("checkout-agent", from_step=3, new_name="checkout-agent-fix", match_mode=MatchMode.HYBRID):
    run_my_agent()
```

### 2. What-If Counterfactual Debugging & RetryLab Chaos Bridge

```python
from agentvcr import ChaosReplayTransport, ReplayFaultRule, mutate_tool_result, inject_tool_error

# Test counterfactual tool outputs/errors without touching live APIs or mutating SQLite
with vcr.replay("checkout-agent", mutators=[
    mutate_tool_result(tool_name="fetch_inventory", new_result={"in_stock": 0}),
    inject_tool_error(tool_name="send_email", error_type="TimeoutError", message="SMTP down"),
]):
    run_my_agent()

# Inject deterministic HTTP 429 during offline replay to verify agent backoff/retry logic
chaos = ChaosReplayTransport(faults=[ReplayFaultRule(step_index=0, status_code=429, times=1)])
with vcr.replay("checkout-agent", patch_http=False):
    with httpx.Client(transport=chaos) as client:
        call_agent_with_retries(client)
```

### 3. Pytest CI Regression Tests (`@pytest.mark.vcr`)

```python
import pytest

@pytest.mark.vcr(trace="invoice-agent-regression", match_mode="strict")
def test_invoice_agent():
    assert run_invoice_agent() == "paid"
```

```bash
pytest --vcr-mode=replay --vcr-match=strict --vcr-report=artifacts/vcr_report.json
```

### 4. Polyglot TypeScript & Go Replay via `agentvcr proxy`

Start the local HTTP replay proxy and route Node.js, Go, or `curl` LLM clients to it:

```bash
agentvcr proxy checkout-agent --port 8787
```

- **TypeScript (`sdk/ts`):** `new AgentVCRProxyClient("http://127.0.0.1:8787").openaiBaseUrl()`
- **Go (`sdk/go`):** `client := agentvcr.NewHTTPClient("http://127.0.0.1:8787")`

---

## 🛡️ Technical Limitations & Mitigations

Every systems engineer should understand their tool's trade-offs upfront (see [docs/LIMITATIONS.md](docs/LIMITATIONS.md) for deep details):

| Limitation | Implemented Mitigation in AgentVCR |
| :--- | :--- |
| **Prompt / Code Drift Breaks Exact SHA-256 Hashes** | Structured `PromptDriftDiff` (JSON path diffs + unified diff), configurable `ignore_fields`, plus `MatchMode.FUZZY`, `STEP_INDEX`, and `HYBRID` with blended semantic similarity (`SequenceMatcher` + token Jaccard). |
| **Complex Python Objects from Tools** | `safe_serialize()` supports Pydantic `BaseModel`, `dataclass`, `Enum`, `datetime`, `UUID`, `Path`, `Decimal`, `bytes`, and emits `NonSerializableWarning` + safe placeholders for DB connections, file streams, and circular references. |
| **Sensitive Data (PII & API Keys) Leak Risk** | `SecretRedactor` masks `Authorization` headers, API tokens (OpenAI, Anthropic, Stripe, AWS, GitHub, JWT), emails, SSNs, and cards *before* SQLite persistence, backed by `agentvcr scan` and `.pre-commit-config.yaml`. |
| **Transport Interception Maintenance** | Hooks sit cleanly at documented `httpx.BaseTransport`, `httpx.AsyncBaseTransport`, and `requests.adapters.HTTPAdapter` boundaries with `ContextVar` isolation and explicit `patch_sdk_client()` opt-in. |

---

## 🛠️ CLI Reference

```bash
agentvcr list                              # List recorded & forked traces
agentvcr inspect <trace> --payloads        # Step-by-step timeline & payloads
agentvcr diff <trace_a> <trace_b>          # PromptDriftDiff across two traces
agentvcr debug <trace> --step 2            # Time-Travel Debugger cursor inspection
agentvcr scorecard <base> <cand> -o pr.md  # GitHub PR Markdown regression scorecard
agentvcr report <trace> --json             # Multi-provider token/cost analytics
agentvcr verify <trace>                    # Step-index & hash integrity check
agentvcr audit-all --max-cost 0.10         # Batch audit all traces in SQLite
agentvcr scan cassettes/run.vcr.gz         # Pre-commit secret & PII leak scanner
agentvcr pack run.json -o run.vcr.gz       # Gzip compress + SHA-256 checksum
agentvcr verify-checksum run.vcr.gz        # Tamper detection check
agentvcr dataset -o golden.jsonl           # Export redacted LLM steps to JSONL
agentvcr html <trace> -o timeline.html     # Standalone dark-mode HTML timeline
agentvcr studio --port 8765                # Launch FastAPI Time-Travel Studio
agentvcr proxy <trace> --port 8787         # Launch polyglot HTTP replay proxy
agentvcr compact --older-than-days 30      # Prune old traces & VACUUM SQLite
agentvcr doctor                            # Verify runtime & SQLite health
```

---

## 📦 Project Structure & Cookbook

- **[docs/COOKBOOK.md](docs/COOKBOOK.md)** — Production recipes for Pytest CI, Time-Travel Forking, What-If Mutators, RetryLab Chaos, and Polyglot TS/Go.
- **[docs/LIMITATIONS.md](docs/LIMITATIONS.md)** — Detailed breakdown of trade-offs & mitigations.
- **[ARCHITECTURE.md](ARCHITECTURE.md)** — Subsystem internals and RetryLab synergy.
- **[examples/](examples)** — Runnable demos (`day1_demo.py`, `day3_fork_demo.py`, `full_agent_showcase.py`, `day7_10_chaos_and_evals_demo.py`, `day11_15_counterfactual_demo.py`, `day16_18_polyglot_and_determinism_demo.py`).
- **[benchmarks/bench_replay.py](benchmarks/bench_replay.py)** — Live vs offline replay speedup & cost-savings benchmark.

---

## 🗺️ 30-Day Build Roadmap (Complete)

- [x] **Days 1–5:** Core HTTPX Sync/Async Record & Replay, SQLite WAL Store, SHA-256 Hashing, `@tool(side_effect=True)`, `SecretRedactor`, `safe_serialize()`, `PromptDriftDiff`, `MatchMode`, Checkpoints, Multi-Provider Analytics & GitHub Actions CI.
- [x] **Days 6–10:** Standalone HTML Timeline Viewer, Benchmarks, RetryLab Chaos-Replay Bridge (`ChaosReplayTransport`), SDK Wrappers, Fork Lineage Trees, FastAPI Time-Travel Studio, Pre-Commit Cassette Security Scanner, Eval Assertions & Docker.
- [x] **Days 11–15:** Multi-Agent Subtrace Correlation (`vcr.subagent`), `BudgetConfig` Guardrails, `.vcr.gz` Compressed Checksummed Cassettes, What-If Counterfactual Mutators, PR Markdown Scorecard & OTel Span JSON Exporter.
- [x] **Days 16–20:** `freeze_determinism()`, `wrap_tool_registry()`, `AgentVCRCallbackHandler`, Polyglot Replay Proxy (`agentvcr proxy`), Batch Suite Auditor (`agentvcr audit-all`), `ignore_fields`, Semantic Drift Matching & `ReplayTimingMode`.
- [x] **Days 21–30:** `TimeTravelDebugger` (`agentvcr debug`), TypeScript (`sdk/ts`) & Go (`sdk/go`) SDKs, SQLite `VACUUM` Compaction, Pytest `--vcr-report` & JUnit XML Reporter, Golden JSONL Dataset Builder, SVG Visuals, Stress Tests, Cookbook/Limitations Docs & **`v1.0.0` GA Release**.
