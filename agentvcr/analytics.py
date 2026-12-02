"""Multi-provider LLM token/cost estimation and trace analytics reporting."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from agentvcr.models import EventType, RecordedStep, TraceMetadata

MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1": (2.00, 8.00),
    "o3-mini": (1.10, 4.40),
    "claude-3-5-haiku": (0.80, 4.00),
    "claude-3-5-sonnet": (3.00, 15.00),
    "claude-3-7-sonnet": (3.00, 15.00),
    "claude-sonnet-4": (3.00, 15.00),
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-pro": (1.25, 10.00),
}


def detect_provider(url: str | None) -> str:
    """Infer LLM/API provider name from request URL."""
    if not url:
        return "unknown"
    lowered = url.lower()
    if "openai.com" in lowered:
        return "openai"
    if "anthropic.com" in lowered:
        return "anthropic"
    if "generativelanguage.googleapis.com" in lowered or "aiplatform.googleapis.com" in lowered:
        return "gemini"
    return "http"


def extract_llm_usage(req_body: Any, resp_body: Any, url: str | None = None) -> tuple[int, int, float]:
    """
    Extract input/output tokens and estimate USD cost across OpenAI, Anthropic, and Gemini payloads.
    """
    if not isinstance(resp_body, dict):
        return 0, 0, 0.0

    tokens_in = 0
    tokens_out = 0

    usage = resp_body.get("usage")
    if isinstance(usage, dict):
        tokens_in = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
        tokens_out = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
    elif isinstance(resp_body.get("usageMetadata"), dict):
        meta = resp_body["usageMetadata"]
        tokens_in = int(meta.get("promptTokenCount") or 0)
        tokens_out = int(meta.get("candidatesTokenCount") or 0)

    model = ""
    if isinstance(resp_body.get("model"), str):
        model = resp_body["model"].lower()
    elif isinstance(resp_body.get("modelVersion"), str):
        model = resp_body["modelVersion"].lower()
    elif isinstance(req_body, dict) and isinstance(req_body.get("model"), str):
        model = req_body["model"].lower()
    elif url and "models/" in url:
        model = url.split("models/")[-1].split(":")[0].lower()

    cost_usd = 0.0
    for prefix, (in_price, out_price) in MODEL_PRICING_PER_1M.items():
        if prefix in model:
            cost_usd = (tokens_in * in_price + tokens_out * out_price) / 1_000_000.0
            break
    if cost_usd == 0.0 and (tokens_in or tokens_out):
        cost_usd = (tokens_in * 1.0 + tokens_out * 3.0) / 1_000_000.0

    return tokens_in, tokens_out, round(cost_usd, 6)


class TraceReport(BaseModel):
    """Structured analytics summary for a recorded or forked agent trace."""

    trace_id: str
    name: str
    total_steps: int
    llm_steps: int
    tool_steps: int
    checkpoint_steps: int
    side_effect_tools: int
    total_tokens_in: int
    total_tokens_out: int
    total_cost_usd: float
    total_latency_ms: float
    total_redactions: int
    total_warnings: int
    providers: dict[str, int] = Field(default_factory=dict)


def analyze_trace(meta: TraceMetadata, steps: list[RecordedStep]) -> TraceReport:
    """Compute a complete cost, token, provider, and safety summary for a trace."""
    providers: dict[str, int] = {}
    llm_steps = 0
    tool_steps = 0
    checkpoint_steps = 0
    side_effect_tools = 0
    tokens_in = 0
    tokens_out = 0
    cost = 0.0
    latency = 0.0
    redactions = 0
    warnings_count = 0

    for step in steps:
        if step.event_type == EventType.LLM_HTTP:
            llm_steps += 1
            prov = detect_provider(step.url)
            providers[prov] = providers.get(prov, 0) + 1
        elif step.event_type == EventType.TOOL_CALL:
            tool_steps += 1
            if step.side_effect:
                side_effect_tools += 1
        elif step.event_type == EventType.STATE_CHECKPOINT:
            checkpoint_steps += 1

        tokens_in += step.tokens_in
        tokens_out += step.tokens_out
        cost += step.cost_usd
        latency += step.latency_ms
        redactions += step.redaction_count
        warnings_count += len(step.serialization_warnings)

    return TraceReport(
        trace_id=meta.trace_id,
        name=meta.name,
        total_steps=len(steps),
        llm_steps=llm_steps,
        tool_steps=tool_steps,
        checkpoint_steps=checkpoint_steps,
        side_effect_tools=side_effect_tools,
        total_tokens_in=tokens_in,
        total_tokens_out=tokens_out,
        total_cost_usd=round(cost, 6),
        total_latency_ms=round(latency, 3),
        total_redactions=redactions,
        total_warnings=warnings_count,
        providers=providers,
    )
