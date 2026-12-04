"""AgentVCR: Deterministic AI Agent Replay & Time-Travel Debugging Engine."""

from __future__ import annotations

from agentvcr.analytics import TraceReport, analyze_trace
from agentvcr.context import AgentVCR
from agentvcr.diffing import ForkNode, build_fork_tree, compare_traces
from agentvcr.exceptions import (
    AgentVCRError,
    NonSerializableWarning,
    PromptDriftError,
    SerializationError,
    SideEffectBlockedError,
    StepReplayMissError,
    TraceNotFoundError,
)
from agentvcr.middleware import (
    ChaosReplayTransport,
    ReplayFaultRule,
    patch_sdk_client,
    wrap_async_httpx_client,
    wrap_httpx_client,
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

__version__ = "0.2.0"

__all__ = [
    "__version__",
    "ActiveVCRSession",
    "AgentVCR",
    "AgentVCRError",
    "AgentVCRRequestsAdapter",
    "AgentVCRTransport",
    "AsyncAgentVCRTransport",
    "ChaosReplayTransport",
    "EventType",
    "ForkNode",
    "MatchMode",
    "NonSerializableWarning",
    "PromptDriftDiff",
    "PromptDriftError",
    "RecordedStep",
    "RedactionConfig",
    "ReplayFaultRule",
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
    "build_fork_tree",
    "compare_traces",
    "get_active_session",
    "patch_sdk_client",
    "render_trace_html",
    "safe_serialize",
    "tool",
    "wrap_async_httpx_client",
    "wrap_httpx_client",
    "write_trace_html",
]
