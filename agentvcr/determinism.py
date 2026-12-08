"""Deterministic PRNG, clock, and UUID helpers for reproducible AI agent runs."""

from __future__ import annotations

import random
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from uuid import UUID


class DeterministicClock:
    """Monotonic deterministic clock advancing by a fixed step on each tick."""

    def __init__(self, start_iso: str = "2026-01-01T00:00:00+00:00", step_ms: int = 100) -> None:
        self._current = datetime.fromisoformat(start_iso)
        if self._current.tzinfo is None:
            self._current = self._current.replace(tzinfo=timezone.utc)
        self._step = timedelta(milliseconds=step_ms)

    def now(self) -> datetime:
        val = self._current
        self._current = self._current + self._step
        return val


class DeterministicUUIDGenerator:
    """Reproducible UUIDv4-formatted sequence driven by a seeded PRNG."""

    def __init__(self, seed: int = 42) -> None:
        self._rng = random.Random(seed)

    def next_uuid(self) -> UUID:
        return UUID(int=self._rng.getrandbits(128), version=4)


@contextmanager
def freeze_determinism(
    *,
    seed: int = 42,
    start_iso: str = "2026-01-01T00:00:00+00:00",
    step_ms: int = 100,
) -> Iterator[tuple[DeterministicClock, DeterministicUUIDGenerator]]:
    """
    Seed Python's `random` module (restoring state on exit) and provide a deterministic
    clock + UUID generator for reproducible agent testing.
    """
    prev_state = random.getstate()
    random.seed(seed)
    clock = DeterministicClock(start_iso=start_iso, step_ms=step_ms)
    uuids = DeterministicUUIDGenerator(seed=seed)
    try:
        yield clock, uuids
    finally:
        random.setstate(prev_state)
