"""Active VCR session state and ContextVar management."""

from __future__ import annotations

import threading
from contextvars import ContextVar

from agentvcr.models import MatchMode, PromptDriftDiff, RecordedStep, TraceMetadata, VCRMode
from agentvcr.redactor import SecretRedactor
from agentvcr.storage import TraceStore


class ActiveVCRSession:
    """Thread-safe, context-aware runtime state for a single record or replay session."""

    def __init__(
        self,
        *,
        mode: VCRMode,
        store: TraceStore,
        trace_meta: TraceMetadata,
        redactor: SecretRedactor | None = None,
        match_mode: MatchMode = MatchMode.STRICT,
        min_similarity: float = 0.72,
        recorded_steps: list[RecordedStep] | None = None,
        fork_step: int | None = None,
        block_unrecorded_side_effects: bool = True,
    ) -> None:
        self.mode = mode
        self.store = store
        self.trace_meta = trace_meta
        self.redactor = redactor or SecretRedactor()
        self.match_mode = match_mode
        self.min_similarity = min_similarity
        self.recorded_steps: list[RecordedStep] = recorded_steps or []
        self.fork_step = fork_step
        self.block_unrecorded_side_effects = block_unrecorded_side_effects

        self._lock = threading.RLock()
        self._next_step_index = 0
        self.consumed_indices: set[int] = set()
        self.replayed_steps_count = 0
        self.live_steps_count = 0
        self.saved_cost_usd = 0.0
        self.redaction_count = 0
        self.serialization_warnings: list[str] = []
        self.drift_events: list[PromptDriftDiff] = []

    def allocate_step_index(self) -> int:
        with self._lock:
            idx = self._next_step_index
            self._next_step_index += 1
            return idx

    def is_replay_step(self, step_index: int) -> bool:
        if self.mode == VCRMode.REPLAY:
            return True
        if self.mode == VCRMode.FORK and self.fork_step is not None:
            return step_index < self.fork_step
        return False

    def is_replay_mode(self) -> bool:
        return self.mode == VCRMode.REPLAY

    def mark_replayed(
        self,
        *,
        matched_step: RecordedStep,
        step_index: int | None = None,
        drift_diff: PromptDriftDiff | None = None,
    ) -> None:
        with self._lock:
            self.consumed_indices.add(matched_step.step_index)
            self.replayed_steps_count += 1
            self.saved_cost_usd += matched_step.cost_usd
            if drift_diff is not None:
                self.drift_events.append(drift_diff)
            if self.mode == VCRMode.FORK:
                idx = matched_step.step_index if step_index is None else step_index
                cloned = matched_step.model_copy(update={"step_index": idx})
                self.store.append_step(self.trace_meta.trace_id, cloned)

    def record_live_step(self, step: RecordedStep) -> None:
        with self._lock:
            self.live_steps_count += 1
            self.redaction_count += step.redaction_count
            self.serialization_warnings.extend(step.serialization_warnings)
            self.store.append_step(self.trace_meta.trace_id, step)


_ACTIVE_SESSION: ContextVar[ActiveVCRSession | None] = ContextVar(
    "agentvcr_active_session", default=None
)


def get_active_session() -> ActiveVCRSession | None:
    """Return the currently active AgentVCR session in this context, if any."""
    return _ACTIVE_SESSION.get()
