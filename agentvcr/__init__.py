"""AgentVCR: Deterministic AI Agent Replay & Time-Travel Debugging Engine."""

from __future__ import annotations

from agentvcr.analytics import TraceReport, analyze_trace
from agentvcr.context import AgentVCR
from agentvcr.exceptions import (
    AgentVCRError,
    NonSerializableWarning,
    PromptDriftError,
    SerializationError,
    SideEffectBlockedError,
    StepReplayMissError,
    TraceNotFoundError,
)
from agentvcr.models import (
    EventType,
    MatchMode,
    PromptDriftDiff,
    RecordedStep,
    RedactionConfig,
    ReplayMatch,
    TraceMetadata,
    VCRMode,
)
from agentvcr.redactor import SecretRedactor
from agentvcr.serializer import safe_serialize
from agentvcr.session import ActiveVCRSession, get_active_session
from agentvcr.storage import TraceStore
from agentvcr.tools import tool
from agentvcr.transport import (
    AgentVCRRequestsAdapter,
    AgentVCRTransport,
    AsyncAgentVCRTransport,
)
from agentvcr.viewer import render_trace_html, write_trace_html

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "ActiveVCRSession",
    "AgentVCR",
    "AgentVCRError",
    "AgentVCRRequestsAdapter",
    "AgentVCRTransport",
    "AsyncAgentVCRTransport",
    "EventType",
    "MatchMode",
    "NonSerializableWarning",
    "PromptDriftDiff",
    "PromptDriftError",
    "RecordedStep",
    "RedactionConfig",
    "ReplayMatch",
    "SecretRedactor",
    "SerializationError",
    "SideEffectBlockedError",
    "StepReplayMissError",
    "TraceMetadata",
    "TraceNotFoundError",
    "TraceReport",
    "TraceStore",
    "VCRMode",
    "analyze_trace",
    "get_active_session",
    "render_trace_html",
    "safe_serialize",
    "tool",
    "write_trace_html",
]
