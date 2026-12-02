"""Core Pydantic data models for AgentVCR traces and recorded steps."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class VCRMode(str, Enum):
    """Execution mode for an AgentVCR session."""

    RECORD = "record"
    REPLAY = "replay"


class EventType(str, Enum):
    """Kind of intercepted execution step."""

    LLM_HTTP = "llm_http"
    TOOL_CALL = "tool_call"


class RedactionConfig(BaseModel):
    """Configuration for automatic Secret & PII redaction."""

    enabled: bool = True
    redact_headers: bool = True
    redact_secrets: bool = True
    redact_pii: bool = True
    custom_header_names: list[str] = Field(default_factory=list)
    custom_key_names: list[str] = Field(default_factory=list)
    custom_patterns: dict[str, str] = Field(default_factory=dict)


class TraceMetadata(BaseModel):
    """Metadata describing a recorded agent execution trace."""

    trace_id: str = Field(default_factory=lambda: uuid4().hex[:12])
    name: str
    created_at: datetime = Field(default_factory=_utc_now)
    agent_name: str = "default"
    parent_trace_id: str | None = None
    fork_step: int | None = None
    total_steps: int = 0
    total_cost_usd: float = 0.0
    total_latency_ms: float = 0.0
    tags: dict[str, str] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class RecordedStep(BaseModel):
    """A single recorded HTTP/LLM interaction or @tool execution step."""

    step_index: int
    event_type: EventType
    request_hash: str
    canonical_text: str = ""

    # HTTP / LLM fields
    method: str | None = None
    url: str | None = None
    request_headers: dict[str, str] = Field(default_factory=dict)
    request_body: Any = None
    response_status: int | None = None
    response_headers: dict[str, str] = Field(default_factory=dict)
    response_body: Any = None

    # Tool fields
    tool_name: str | None = None
    tool_args: list[Any] = Field(default_factory=list)
    tool_kwargs: dict[str, Any] = Field(default_factory=dict)
    tool_result: Any = None
    tool_error: dict[str, str] | None = None
    side_effect: bool = False

    # Observability metadata
    latency_ms: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    timestamp: datetime = Field(default_factory=_utc_now)


class ReplayMatch(BaseModel):
    """Result of matching a live call against a recorded step."""

    step: RecordedStep
    strategy: str = "exact_hash"
