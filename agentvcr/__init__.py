"""AgentVCR: Deterministic AI Agent Replay & Time-Travel Debugging Engine."""

from __future__ import annotations

from agentvcr.context import AgentVCR
from agentvcr.exceptions import (
    AgentVCRError,
    PromptDriftError,
    SideEffectBlockedError,
    StepReplayMissError,
    TraceNotFoundError,
)
from agentvcr.models import (
    EventType,
    RecordedStep,
    ReplayMatch,
    TraceMetadata,
    VCRMode,
)
from agentvcr.session import ActiveVCRSession, get_active_session
from agentvcr.storage import TraceStore
from agentvcr.tools import tool
from agentvcr.transport import AgentVCRTransport, AsyncAgentVCRTransport

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "ActiveVCRSession",
    "AgentVCR",
    "AgentVCRError",
    "AgentVCRTransport",
    "AsyncAgentVCRTransport",
    "EventType",
    "PromptDriftError",
    "RecordedStep",
    "ReplayMatch",
    "SideEffectBlockedError",
    "StepReplayMissError",
    "TraceMetadata",
    "TraceNotFoundError",
    "TraceStore",
    "VCRMode",
    "get_active_session",
    "tool",
]
