"""Programmatic and CLI step-by-step Time-Travel Debugger for AgentVCR traces."""

from __future__ import annotations

from typing import Any

from agentvcr.models import EventType, RecordedStep
from agentvcr.mutators import StepMutator, mutate_http_response, mutate_tool_result
from agentvcr.storage import TraceStore


class TimeTravelDebugger:
    """Interactive cursor over a recorded trace supporting step, jump, inspect, and override."""

    def __init__(self, store: TraceStore, trace_id_or_name: str) -> None:
        self.meta, self.steps = store.get_trace(trace_id_or_name)
        self.cursor: int = 0
        self.overrides: dict[int, StepMutator] = {}

    @property
    def total_steps(self) -> int:
        return len(self.steps)

    def current_step(self) -> RecordedStep:
        if not self.steps:
            raise IndexError(f"Trace '{self.meta.name}' has 0 recorded steps.")
        return self.steps[self.cursor]

    def step_next(self) -> RecordedStep:
        if self.cursor < len(self.steps) - 1:
            self.cursor += 1
        return self.current_step()

    def step_back(self) -> RecordedStep:
        if self.cursor > 0:
            self.cursor -= 1
        return self.current_step()

    def jump_to(self, step_index: int) -> RecordedStep:
        if step_index < 0 or step_index >= len(self.steps):
            raise IndexError(f"step_index {step_index} out of range [0, {len(self.steps) - 1}]")
        self.cursor = step_index
        return self.current_step()

    def override_current(
        self,
        *,
        tool_result: Any = None,
        response_body: Any = None,
        status_code: int | None = None,
    ) -> StepMutator:
        step = self.current_step()
        if step.event_type == EventType.TOOL_CALL:
            mut = mutate_tool_result(step_index=step.step_index, new_result=tool_result)
        elif step.event_type == EventType.LLM_HTTP:
            mut = mutate_http_response(
                step_index=step.step_index,
                status_code=status_code,
                body=response_body,
            )
        else:
            raise ValueError(f"Cannot override step of type {step.event_type.value}")
        self.overrides[step.step_index] = mut
        return mut

    def build_mutators(self) -> list[StepMutator]:
        return [self.overrides[k] for k in sorted(self.overrides.keys())]

    def summary(self) -> dict[str, Any]:
        cur = self.current_step() if self.steps else None
        return {
            "trace_id": self.meta.trace_id,
            "name": self.meta.name,
            "cursor": self.cursor,
            "total_steps": len(self.steps),
            "current_target": (cur.url or cur.tool_name or cur.checkpoint_name) if cur else None,
            "overrides_count": len(self.overrides),
        }
