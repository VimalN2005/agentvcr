# Changelog

## 0.5.0 (2026-12-08)

- **Day 16 — Determinism & Framework Adapters:** `freeze_determinism()` (`DeterministicClock`, `DeterministicUUIDGenerator`, seeded PRNG), `wrap_tool_registry()`, and `AgentVCRCallbackHandler`.
- **Day 17 — Polyglot Replay Proxy & Batch Suite Auditor:** `ReplayProxyEngine` + `create_proxy_app()` (`agentvcr proxy`) for non-Python agents, plus `audit_all_traces()` (`agentvcr audit-all`) for batch integrity/security/budget auditing.
- **Day 18 — API Contract & Release Polish:** `examples/day16_18_polyglot_and_determinism_demo.py`, `tests/test_packaging_and_api.py`, and `v0.5.0` release.

## 0.4.0 (2026-12-07)

- **Day 11 — Multi-Agent Correlation & Guardrails:** `AgentVCR.subagent(role)` context manager tracking `agent_role` & `parent_step_id`, plus `BudgetConfig` enforcement (`max_steps`, `max_cost_usd`, `max_latency_ms`) raising `BudgetExceededError`.
- **Day 12 — Compressed Cassettes & Checksums:** `.vcr.gz` gzip compression, schema v1.0 → v1.1 migration, SHA-256 bundle checksums (`verify_cassette_checksum`), and CLI `pack` / `unpack` / `verify-checksum`.
- **Day 13 — What-If Counterfactual Mutators:** `StepMutator`, `mutate_tool_result()`, `inject_tool_error()`, `mutate_http_response()` for in-memory counterfactual replay without altering SQLite traces.
- **Day 14 — PR Regression Scorecard & OTel Span Exporter:** `render_pr_scorecard()` + `agentvcr scorecard` CLI command, and `export_trace_otel_spans()` OTLP-compatible JSON exporter with subagent parent correlation.
- **Day 15 — Async Chaos & Polish:** `AsyncChaosReplayTransport`, `examples/day11_15_counterfactual_demo.py`, and `v0.4.0` release.

## 0.3.0 (2026-12-04)

- **Day 7 — RetryLab Chaos-Replay & SDK Wrappers:** `ChaosReplayTransport`, `ReplayFaultRule`, `patch_sdk_client()`, `wrap_httpx_client()`, and `build_fork_tree()` / `compare_traces()`.
- **Day 8 — FastAPI Time-Travel Studio:** `create_studio_app()` with `/api/traces`, `/api/traces/{id}`, `/api/diff/{a}/{b}`, interactive HTML UI, and `agentvcr studio` CLI command.
- **Day 9 — Security Scanner & Eval Gates:** `scan_trace()` / `scan_cassette_file()` + `agentvcr scan` pre-commit leak auditor; `assert_no_live_calls`, `assert_no_prompt_drift`, `assert_cost_under`, `assert_tool_sequence`.
- **Day 10 — Packaging & Production Polish:** `Dockerfile`, `.pre-commit-config.yaml`, `[studio]` optional extra, and chaos+evals showcase.

## 0.2.0 (2026-12-03)

- **Day 1 — Core Record & Replay:** HTTPX sync/async interception (`AgentVCRTransport`, `AsyncAgentVCRTransport`), SQLite WAL `TraceStore`, SHA-256 canonicalization, `@tool(side_effect=True)` guard.
- **Day 2 — Safety & Drift Mitigations:** `SecretRedactor` (headers, API keys, JWTs, PII), `safe_serialize()` with `NonSerializableWarning` placeholders, `PromptDriftDiff` & `MatchMode` (`STRICT`, `FUZZY`, `STEP_INDEX`, `HYBRID`).
- **Day 3 — Time-Travel & Streaming:** `AgentVCR.fork(from_step=N)` with parent lineage, sync/async SSE streaming replay, `AgentVCRRequestsAdapter`.
- **Day 4 — Observability & CI:** OpenTelemetry spans (`agentvcr.session`, `agentvcr.llm_call`, `agentvcr.tool_call`), Pytest plugin (`@pytest.mark.vcr`), Typer + Rich CLI (`list`, `inspect`, `diff`, `export`, `import`, `delete`, `stats`, `doctor`).
- **Day 5 — Checkpoints, Analytics & Retention:** `session.checkpoint()`, multi-provider token/cost `analyze_trace()`, `agentvcr report`/`verify`, `TraceStore` tag/agent filtering & `prune()`, GitHub Actions CI.
- **Day 6 — Visualization, Benchmarks & Polish:** Standalone HTML timeline viewer (`agentvcr html`), replay benchmark suite, `ARCHITECTURE.md`, full E2E suite.
