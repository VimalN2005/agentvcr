"""What-If counterfactual ResponseMutator hooks for offline agent debugging."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from agentvcr.models import EventType, RecordedStep


@dataclass
class StepMutator:
    """Transform a matched RecordedStep in-memory during replay (never mutates SQLite)."""

    transform: Callable[[RecordedStep], RecordedStep]
    step_index: int | None = None
    event_type: EventType | None = None
    tool_name: str | None = None
    url_contains: str | None = None

    def matches(self, step: RecordedStep, runtime_step_index: int) -> bool:
        if self.step_index is not None and runtime_step_index != self.step_index:
            return False
        if self.event_type is not None and step.event_type != self.event_type:
            return False
        if self.tool_name is not None and step.tool_name != self.tool_name:
            return False
        if self.url_contains is not None and self.url_contains not in (step.url or ""):
            return False
        return True


def apply_mutators(
    step: RecordedStep,
    runtime_step_index: int,
    mutators: list[StepMutator],
) -> RecordedStep:
    """Apply all matching counterfactual mutators sequentially to a copy of `step`."""
    current = step
    for mutator in mutators:
        if mutator.matches(current, runtime_step_index):
            current = mutator.transform(current.model_copy(deep=True))
    return current


def mutate_tool_result(
    *,
    tool_name: str | None = None,
    step_index: int | None = None,
    new_result: Any,
) -> StepMutator:
    """Convenience mutator replacing a recorded @tool return value during replay."""

    def _xf(step: RecordedStep) -> RecordedStep:
        return step.model_copy(update={"tool_result": new_result, "tool_error": None})

    return StepMutator(
        transform=_xf,
        step_index=step_index,
        event_type=EventType.TOOL_CALL,
        tool_name=tool_name,
    )


def inject_tool_error(
    *,
    tool_name: str | None = None,
    step_index: int | None = None,
    error_type: str = "RuntimeError",
    message: str = "Injected counterfactual tool error",
) -> StepMutator:
    """Convenience mutator forcing a recorded @tool to raise an exception during replay."""

    def _xf(step: RecordedStep) -> RecordedStep:
        return step.model_copy(
            update={"tool_error": {"type": error_type, "message": message}, "tool_result": None}
        )

    return StepMutator(
        transform=_xf,
        step_index=step_index,
        event_type=EventType.TOOL_CALL,
        tool_name=tool_name,
    )


def mutate_http_response(
    *,
    step_index: int | None = None,
    url_contains: str | None = None,
    status_code: int | None = None,
    body: Any = None,
) -> StepMutator:
    """Convenience mutator overriding HTTP/LLM status code or response body during replay."""

    def _xf(step: RecordedStep) -> RecordedStep:
        updates: dict[str, Any] = {}
        if status_code is not None:
            updates["response_status"] = status_code
        if body is not None:
            updates["response_body"] = body
        return step.model_copy(update=updates)

    return StepMutator(
        transform=_xf,
        step_index=step_index,
        event_type=EventType.LLM_HTTP,
        url_contains=url_contains,
    )
