# AgentVCR Architecture & Design Decisions

## 1. Transport Interception & RetryLab Synergy

AgentVCR extends the `httpx` / `requests` transport-interception architecture pioneered in [RetryLab](https://github.com/VimalN2005/retrylab):

```
Agent / LLM SDK (OpenAI, Anthropic, Gemini, LangChain, Custom)
        │
        ├── HTTP Calls ──▶ AgentVCRTransport / AsyncAgentVCRTransport / RequestsAdapter
        │                        │
        │                        ├── RECORD / FORK (step >= fork_step): upstream + SQLite WAL
        │                        └── REPLAY / FORK (step < fork_step):  instant synthetic response
        │
        ├── Tool Calls ──▶ @tool(side_effect=True/False)
        │                        │
        │                        └── REPLAY: never executes destructive function; replays output/exception
        │
        └── State ───────▶ session.checkpoint(name, state)
                                 │
                                 └── Canonical SHA-256 verification & replay
```

## 2. Core Subsystems

1. **Canonical Hashing & Drift Recovery (`agentvcr/hashing.py`)**
   - Strips volatile headers (`x-request-id`, `date`, `content-length`, `traceparent`) and fields (`request_id`, `timestamp`) before computing SHA-256.
   - Uses unconsumed-step hash matching first (supporting concurrent `asyncio.gather` calls), then falls back to `MatchMode.FUZZY` (SequenceMatcher similarity), `MatchMode.STEP_INDEX`, or `MatchMode.HYBRID`, emitting a structured `PromptDriftDiff` (JSON path diffs + unified diff).

2. **Time-Travel Forking (`agentvcr/context.py`, `agentvcr/session.py`)**
   - `vcr.fork(trace, from_step=N)` replays steps `[0, N)` from SQLite in milliseconds and clones them into a new standalone forked trace (`parent_trace_id`, `fork_step`), then switches to live upstream execution + recording from step `N` onward.

3. **Secret & PII Redaction (`agentvcr/redactor.py`)**
   - Recursively redacts sensitive headers (`Authorization`, `x-api-key`), secret JSON keys (`password`, `api_key`, `token`), and inline patterns (OpenAI, Anthropic, Stripe, AWS, GitHub tokens, JWTs, emails, SSNs, credit cards, phone numbers) *before* SQLite persistence.

4. **Safe Python Object Serialization (`agentvcr/serializer.py`)**
   - Encodes Pydantic `BaseModel`, dataclasses, `Enum`, `datetime`, `UUID`, `Path`, `Decimal`, `bytes`, and `set` cleanly.
   - Emits `NonSerializableWarning` and records structured placeholders for non-JSON runtime handles (DB connections, file streams, sockets, locks, circular references) instead of crashing trace capture.

5. **Observability, CI & Visualization (`agentvcr/otel.py`, `agentvcr/pytest_plugin.py`, `agentvcr/viewer.py`, `agentvcr/studio.py`)**
   - OpenTelemetry spans: `agentvcr.session`, `agentvcr.llm_call`, `agentvcr.tool_call`.
   - Pytest CI integration via `@pytest.mark.vcr` and `--vcr-mode=auto|replay|record`.
   - Standalone HTML timeline export (`agentvcr html <trace>`) and FastAPI Time-Travel Studio (`agentvcr studio`).
   - RetryLab Chaos Bridge (`ChaosReplayTransport`, `AsyncChaosReplayTransport`, `ReplayFaultRule`) for deterministic offline fault-injection during replay.
   - Pre-commit Cassette Security Scanner (`agentvcr/scanner.py`) and Evaluation Assertions (`agentvcr/evals.py`).
   - Multi-Agent Correlation (`agentvcr.subagent()`, `agent_role`, `parent_step_id`), Budget Guardrails (`BudgetConfig`), `.vcr.gz` Compressed Checksummed Cassettes (`agentvcr/cassettes.py`), What-If Counterfactual Mutators (`agentvcr/mutators.py`), and PR Markdown Scorecards (`agentvcr/reporting.py`).
   - Determinism Freezing & Framework Adapters (`agentvcr/determinism.py`, `agentvcr/integrations.py`), Polyglot HTTP Replay Proxy (`agentvcr/proxy.py`), and Batch Suite Auditor (`agentvcr/suite.py`).
   - Semantic Drift & Timing Playback (`compute_semantic_similarity`, `ReplayTimingMode`), Interactive `TimeTravelDebugger` (`agentvcr/debugger.py`), Polyglot `sdk/ts` & `sdk/go`, SQLite `VACUUM` Compaction, and Golden JSONL Dataset Builder.

## 3. Known Limitations & Mitigations

| Limitation | Mitigation in AgentVCR |
|---|---|
| Prompt / code drift breaks strict SHA-256 hashes | `PromptDriftDiff` diagnostics + `MatchMode.FUZZY` / `STEP_INDEX` / `HYBRID` |
| Non-JSON tool return objects (streams, DB handles) | `safe_serialize()` + `NonSerializableWarning` + `strict=True` option |
| PII & API key exposure in shared cassettes | `SecretRedactor` runs prior to hashing & SQLite writes |
| HTTP client library maintenance (`httpx`, `requests`) | Clean `BaseTransport` / `HTTPAdapter` boundaries + `ContextVar` session scoping |
