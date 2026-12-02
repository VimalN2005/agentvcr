"""Active VCR session state and ContextVar management."""

from __future__ import annotations

import threading
from contextvars import ContextVar

from agentvcr.models import RecordedStep, TraceMetadata, VCRMode
from agentvcr.storage import TraceStore


class ActiveVCRSession:
    """Thread-safe, context-aware runtime state for a single record or replay session."""

    def __init__(
        self,
        *,
        mode: VCRMode,
        store: TraceStore,
        trace_meta: TraceMetadata,
        recorded_steps: list[RecordedStep] | None = None,
        block_unrecorded_side_effects: bool = True,
    ) -> None:
        self.mode = mode
        self.store = store
        self.trace_meta = trace_meta
        self.recorded_steps: list[RecordedStep] = recorded_steps or []
        self.block_unrecorded_side_effects = block_unrecorded_side_effects

        self._lock = threading.RLock()
        self._next_step_index = 0
        self.consumed_indices: set[int] = set()
        self.replayed_steps_count = 0
        self.live_steps_count = 0
        self.saved_cost_usd = 0.0

    def allocate_step_index(self) -> int:
        with self._lock:
            idx = self._next_step_index
            self._next_step_index += 1
            return idx

    def is_replay_mode(self) -> bool:
        return self.mode == VCRMode.REPLAY

    def mark_replayed(self, *, matched_step: RecordedStep) -> None:
        with self._lock:
            self.consumed_indices.add(matched_step.step_index)
            self.replayed_steps_count += 1
            self.saved_cost_usd += matched_step.cost_usd

    def record_live_step(self, step: RecordedStep) -> None:
        with self._lock:
            self.live_steps_count += 1
            self.store.append_step(self.trace_meta.trace_id, step)


_ACTIVE_SESSION: ContextVar[ActiveVCRSession | None] = ContextVar(
    "agentvcr_active_session", default=None
)


def get_active_session() -> ActiveVCRSession | None:
    """Return the currently active AgentVCR session in this context, if any."""
    return _ACTIVE_SESSION.get()
