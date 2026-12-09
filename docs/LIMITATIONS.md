# Technical Limitations & Engineering Mitigations

Every deterministic replay system makes explicit engineering trade-offs. Here are AgentVCR's four core technical challenges and how the codebase mitigates each one:

## 1. Prompt / Code Drift Causing Hash Mismatches
- **Limitation:** Under strict SHA-256 hashing, changing even a single comma in a system prompt or adding a dynamic timestamp field breaks the exact hash match.
- **Mitigations Implemented:**
  - `ignore_fields=[...]` in `AgentVCR(...)` + default volatile header/field stripping in `agentvcr/hashing.py`.
  - `PromptDriftError` carries a structured `PromptDriftDiff` (JSON path diffs + unified text diff) so engineers see the exact drifted field.
  - `MatchMode.FUZZY`, `MatchMode.STEP_INDEX`, and `MatchMode.HYBRID` with blended `compute_semantic_similarity()` (SequenceMatcher + token Jaccard overlap).

## 2. Complex Python Objects Returned by Tools
- **Limitation:** Real tool functions occasionally return database connections, open file streams (`io.IOBase`), locks, sockets, or custom classes that cannot be JSON-serialized into SQLite.
- **Mitigations Implemented:**
  - `safe_serialize()` in `agentvcr/serializer.py` natively handles Pydantic `BaseModel`, `dataclass`, `Enum`, `datetime`, `UUID`, `Path`, `Decimal`, `bytes`, and `set`.
  - Non-serializable handles and circular references emit `NonSerializableWarning` and degrade cleanly to structured placeholders (`{"__non_serializable__": ..., "__repr__": ...}`) unless `strict=True` raises `SerializationError`.

## 3. Sensitive Data (PII & API Keys) Leak Risk
- **Limitation:** Recorded LLM requests and tool payloads often contain `Authorization: Bearer sk-...` headers, cloud credentials, emails, SSNs, or card numbers that must never be committed to Git.
- **Mitigations Implemented:**
  - `SecretRedactor` (`agentvcr/redactor.py`) recursively masks sensitive headers, secret JSON keys, API token patterns (OpenAI, Anthropic, Stripe, AWS, GitHub, JWT), and PII *before* hashing or writing to SQLite.
  - `agentvcr/scanner.py` + `agentvcr scan` + `.pre-commit-config.yaml` audit exported `.json` and `.vcr.gz` cassettes before commit.

## 4. Transport & SDK Monkey-Patching Maintenance
- **Limitation:** Wrapping `httpx.Client`, `httpx.AsyncClient`, and `requests.Session` requires tracking upstream HTTP library changes.
- **Mitigations Implemented:**
  - Interception sits strictly at documented transport boundaries (`httpx.BaseTransport`, `httpx.AsyncBaseTransport`, `requests.adapters.HTTPAdapter`) rather than fragile private SDK internals.
  - Explicit dependency injection (`patch_sdk_client(client)` or `patch_http=False` + `AgentVCRTransport`) is supported alongside context-scoped monkey-patching (`ContextVar` + reference-counted patch lock).
