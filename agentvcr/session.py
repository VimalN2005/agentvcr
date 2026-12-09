"""Active VCR session state and ContextVar management."""

from __future__ import annotations

import threading
import time
from contextvars import ContextVar

from agentvcr.exceptions import BudgetExceededError
from agentvcr.hashing import canonicalize_checkpoint, match_recorded_step
from agentvcr.models import (
    BudgetConfig,
    EventType,
    MatchMode,
    PromptDriftDiff,
    RecordedStep,
    ReplayTimingMode,
    TraceMetadata,
    VCRMode,
)
from agentvcr.mutators import StepMutator, apply_mutators
from agentvcr.redactor import SecretRedactor
from agentvcr.serializer import safe_serialize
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
        budget: BudgetConfig | None = None,
        mutators: list[StepMutator] | None = None,
        ignore_fields: list[str] | None = None,
        timing_mode: ReplayTimingMode = ReplayTimingMode.INSTANT,
        time_scale: float = 1.0,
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
        self.budget = budget
        self.mutators: list[StepMutator] = mutators or []
        self.ignore_fields: list[str] = ignore_fields or []
        self.timing_mode = timing_mode
        self.time_scale = time_scale

        self._lock = threading.RLock()
        self._next_step_index = 0
        self._role_stack: list[tuple[str, int | None]] = [(trace_meta.agent_name, None)]
        self.consumed_indices: set[int] = set()
        self.replayed_steps_count = 0
        self.live_steps_count = 0
        self.saved_cost_usd = 0.0
        self.total_live_cost_usd = 0.0
        self.total_observed_latency_ms = 0.0
        self.redaction_count = 0
        self.serialization_warnings: list[str] = []
        self.drift_events: list[PromptDriftDiff] = []

    def _check_budgets(self) -> None:
        if self.budget is None:
            return
        total_steps = self.live_steps_count + self.replayed_steps_count
        if self.budget.max_steps is not None and total_steps > self.budget.max_steps:
            raise BudgetExceededError(
                f"Step budget exceeded: {total_steps} > max_steps={self.budget.max_steps}"
            )
        total_cost = self.total_live_cost_usd + self.saved_cost_usd
        if self.budget.max_cost_usd is not None and total_cost > self.budget.max_cost_usd:
            raise BudgetExceededError(
                f"Cost budget exceeded: ${total_cost:.6f} > max_cost_usd=${self.budget.max_cost_usd:.6f}"
            )
        if (
            self.budget.max_latency_ms is not None
            and self.total_observed_latency_ms > self.budget.max_latency_ms
        ):
            raise BudgetExceededError(
                f"Latency budget exceeded: {self.total_observed_latency_ms:.1f}ms > "
                f"max_latency_ms={self.budget.max_latency_ms:.1f}ms"
            )

    def allocate_step_index(self) -> int:
        with self._lock:
            idx = self._next_step_index
            self._next_step_index += 1
            return idx

    @property
    def current_agent_role(self) -> str:
        with self._lock:
            return self._role_stack[-1][0]

    @property
    def current_parent_step_id(self) -> int | None:
        with self._lock:
            return self._role_stack[-1][1]

    def push_agent_role(self, role: str, parent_step_id: int | None = None) -> None:
        with self._lock:
            self._role_stack.append((role, parent_step_id))

    def pop_agent_role(self) -> None:
        with self._lock:
            if len(self._role_stack) > 1:
                self._role_stack.pop()

    def is_replay_step(self, step_index: int) -> bool:
        if self.mode == VCRMode.REPLAY:
            return True
        if self.mode == VCRMode.FORK and self.fork_step is not None:
            return step_index < self.fork_step
        return False

    def is_replay_mode(self) -> bool:
        return self.mode == VCRMode.REPLAY

    def apply_replay_mutators(self, step: RecordedStep, runtime_step_index: int) -> RecordedStep:
        if not self.mutators:
            return step
        return apply_mutators(step, runtime_step_index, self.mutators)

    def apply_replay_timing(self, step: RecordedStep) -> float:
        """Optionally simulate recorded latency during replay; returns seconds slept."""
        if self.timing_mode == ReplayTimingMode.INSTANT or step.latency_ms <= 0:
            return 0.0
        delay_s = (step.latency_ms / 1000.0) * (
            self.time_scale if self.timing_mode == ReplayTimingMode.SCALED else 1.0
        )
        if delay_s > 0:
            time.sleep(delay_s)
        return delay_s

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
            self.total_observed_latency_ms += matched_step.latency_ms
            if drift_diff is not None:
                self.drift_events.append(drift_diff)
            if self.mode == VCRMode.FORK:
                idx = matched_step.step_index if step_index is None else step_index
                cloned = matched_step.model_copy(update={"step_index": idx})
                self.store.append_step(self.trace_meta.trace_id, cloned)
            self._check_budgets()
        self.apply_replay_timing(matched_step)

    def record_live_step(self, step: RecordedStep) -> None:
        with self._lock:
            self.live_steps_count += 1
            self.total_live_cost_usd += step.cost_usd
            self.total_observed_latency_ms += step.latency_ms
            self.redaction_count += step.redaction_count
            self.serialization_warnings.extend(step.serialization_warnings)
            self.store.append_step(self.trace_meta.trace_id, step)
            self._check_budgets()

    def checkpoint(self, name: str, state: object) -> object:
        """
        Save or verify an intermediate agent state snapshot (e.g. memory, plan, variables).

        In record/live-fork tail: serializes, redacts, and persists the state snapshot.
        In replay/fork-prefix: verifies/replays the recorded checkpoint state deterministically.
        """
        step_index = self.allocate_step_index()
        safe_state, w = safe_serialize(state)
        clean_state, r = self.redactor.redact_value(safe_state)
        canonical_text, req_hash = canonicalize_checkpoint(name, clean_state)

        if self.is_replay_step(step_index):
            match = match_recorded_step(
                all_steps=self.recorded_steps,
                consumed_indices=self.consumed_indices,
                step_index=step_index,
                event_type=EventType.STATE_CHECKPOINT.value,
                actual_hash=req_hash,
                actual_canonical=canonical_text,
                match_mode=self.match_mode,
                min_similarity=self.min_similarity,
                endpoint_or_tool=name,
            )
            self.mark_replayed(
                matched_step=match.step, step_index=step_index, drift_diff=match.drift_diff
            )
            return match.step.checkpoint_state

        step = RecordedStep(
            step_index=step_index,
            event_type=EventType.STATE_CHECKPOINT,
            request_hash=req_hash,
            canonical_text=canonical_text,
            checkpoint_name=name,
            checkpoint_state=clean_state,
            redaction_count=r,
            serialization_warnings=w,
        )
        self.record_live_step(step)
        return clean_state


_ACTIVE_SESSION: ContextVar[ActiveVCRSession | None] = ContextVar(
    "agentvcr_active_session", default=None
)


def get_active_session() -> ActiveVCRSession | None:
    """Return the currently active AgentVCR session in this context, if any."""
    return _ACTIVE_SESSION.get()
