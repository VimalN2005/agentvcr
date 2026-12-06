"""Custom exceptions for AgentVCR."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agentvcr.models import PromptDriftDiff


class AgentVCRError(Exception):
    """Base exception for all AgentVCR errors."""


class TraceNotFoundError(AgentVCRError):
    """Raised when a requested trace ID or name does not exist in storage."""


class StepReplayMissError(AgentVCRError):
    """Raised when replay cannot find a matching recorded step."""


class PromptDriftError(StepReplayMissError):
    """Raised when a strict replay misses due to prompt or payload drift."""

    def __init__(self, message: str, diff: PromptDriftDiff | None = None) -> None:
        super().__init__(message)
        self.diff = diff


class SideEffectBlockedError(AgentVCRError):
    """Raised when a destructive tool is invoked without a recorded step during replay."""


class SerializationError(AgentVCRError):
    """Raised in strict serialization mode when an object cannot be serialized."""


class NonSerializableWarning(UserWarning):
    """Warning emitted when a non-serializable Python object is replaced with a placeholder."""


class BudgetExceededError(AgentVCRError):
    """Raised when an agent run exceeds configured step, cost, or latency budgets."""
