# Changelog

## 0.2.0 (2026-12-03)

- **Day 1 — Core Record & Replay:** HTTPX sync/async interception (`AgentVCRTransport`, `AsyncAgentVCRTransport`), SQLite WAL `TraceStore`, SHA-256 canonicalization, `@tool(side_effect=True)` guard.
- **Day 2 — Safety & Drift Mitigations:** `SecretRedactor` (headers, API keys, JWTs, PII), `safe_serialize()` with `NonSerializableWarning` placeholders, `PromptDriftDiff` & `MatchMode` (`STRICT`, `FUZZY`, `STEP_INDEX`, `HYBRID`).
- **Day 3 — Time-Travel & Streaming:** `AgentVCR.fork(from_step=N)` with parent lineage, sync/async SSE streaming replay, `AgentVCRRequestsAdapter`.
- **Day 4 — Observability & CI:** OpenTelemetry spans (`agentvcr.session`, `agentvcr.llm_call`, `agentvcr.tool_call`), Pytest plugin (`@pytest.mark.vcr`), Typer + Rich CLI (`list`, `inspect`, `diff`, `export`, `import`, `delete`, `stats`, `doctor`).
- **Day 5 — Checkpoints, Analytics & Retention:** `session.checkpoint()`, multi-provider token/cost `analyze_trace()`, `agentvcr report`/`verify`, `TraceStore` tag/agent filtering & `prune()`, GitHub Actions CI.
- **Day 6 — Visualization, Benchmarks & Polish:** Standalone HTML timeline viewer (`agentvcr html`), replay benchmark suite, `ARCHITECTURE.md`, full E2E suite.
