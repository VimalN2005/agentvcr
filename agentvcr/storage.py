"""SQLite & JSON cassette storage backend for AgentVCR traces."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from agentvcr.cassettes import read_cassette, write_cassette
from agentvcr.exceptions import TraceNotFoundError
from agentvcr.models import RecordedStep, TraceMetadata


class TraceStore:
    """Thread-safe SQLite trace store with portable JSON cassette import/export."""

    def __init__(self, db_path: str | Path = ".agentvcr/traces.db") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS traces (
                    trace_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    agent_name TEXT NOT NULL,
                    parent_trace_id TEXT,
                    fork_step INTEGER,
                    total_steps INTEGER NOT NULL DEFAULT 0,
                    total_cost_usd REAL NOT NULL DEFAULT 0.0,
                    total_latency_ms REAL NOT NULL DEFAULT 0.0,
                    tags_json TEXT NOT NULL DEFAULT '{}',
                    metadata_json TEXT NOT NULL DEFAULT '{}'
                );

                CREATE INDEX IF NOT EXISTS idx_traces_name ON traces(name, created_at DESC);

                CREATE TABLE IF NOT EXISTS steps (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trace_id TEXT NOT NULL,
                    step_index INTEGER NOT NULL,
                    event_type TEXT NOT NULL,
                    request_hash TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    UNIQUE(trace_id, step_index),
                    FOREIGN KEY(trace_id) REFERENCES traces(trace_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_steps_trace_hash
                    ON steps(trace_id, request_hash);
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def create_trace(self, meta: TraceMetadata) -> TraceMetadata:
        """Persist a new trace metadata record."""
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO traces (
                    trace_id, name, created_at, agent_name, parent_trace_id,
                    fork_step, total_steps, total_cost_usd, total_latency_ms,
                    tags_json, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    meta.trace_id,
                    meta.name,
                    meta.created_at.isoformat(),
                    meta.agent_name,
                    meta.parent_trace_id,
                    meta.fork_step,
                    meta.total_steps,
                    meta.total_cost_usd,
                    meta.total_latency_ms,
                    json.dumps(meta.tags),
                    json.dumps(meta.metadata),
                ),
            )
            self._conn.commit()
        return meta

    def append_step(self, trace_id: str, step: RecordedStep) -> None:
        """Append a recorded step to a trace and update aggregate totals."""
        payload_json = step.model_dump_json()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO steps (
                    trace_id, step_index, event_type, request_hash, payload_json, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    trace_id,
                    step.step_index,
                    step.event_type.value,
                    step.request_hash,
                    payload_json,
                    step.timestamp.isoformat(),
                ),
            )
            self._conn.execute(
                """
                UPDATE traces
                SET total_steps = total_steps + 1,
                    total_cost_usd = total_cost_usd + ?,
                    total_latency_ms = total_latency_ms + ?
                WHERE trace_id = ?
                """,
                (step.cost_usd, step.latency_ms, trace_id),
            )
            self._conn.commit()

    def _row_to_meta(self, row: sqlite3.Row) -> TraceMetadata:
        return TraceMetadata(
            trace_id=row["trace_id"],
            name=row["name"],
            created_at=row["created_at"],
            agent_name=row["agent_name"],
            parent_trace_id=row["parent_trace_id"],
            fork_step=row["fork_step"],
            total_steps=row["total_steps"],
            total_cost_usd=row["total_cost_usd"],
            total_latency_ms=row["total_latency_ms"],
            tags=json.loads(row["tags_json"]),
            metadata=json.loads(row["metadata_json"]),
        )

    def get_trace(self, trace_id_or_name: str) -> tuple[TraceMetadata, list[RecordedStep]]:
        """Fetch trace metadata and ordered steps by exact trace_id or latest matching name."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM traces WHERE trace_id = ?",
                (trace_id_or_name,),
            ).fetchone()
            if row is None:
                row = self._conn.execute(
                    "SELECT * FROM traces WHERE name = ? ORDER BY created_at DESC LIMIT 1",
                    (trace_id_or_name,),
                ).fetchone()
            if row is None:
                raise TraceNotFoundError(
                    f"Trace '{trace_id_or_name}' not found in {self.db_path}"
                )

            meta = self._row_to_meta(row)
            step_rows = self._conn.execute(
                "SELECT payload_json FROM steps WHERE trace_id = ? ORDER BY step_index ASC",
                (meta.trace_id,),
            ).fetchall()
            steps = [RecordedStep.model_validate_json(r["payload_json"]) for r in step_rows]
            return meta, steps

    def list_traces(
        self,
        limit: int = 50,
        *,
        agent_name: str | None = None,
        tag: tuple[str, str] | None = None,
    ) -> list[TraceMetadata]:
        """List recent traces ordered newest first, optionally filtered by agent_name or tag."""
        with self._lock:
            if agent_name:
                rows = self._conn.execute(
                    "SELECT * FROM traces WHERE agent_name = ? ORDER BY created_at DESC",
                    (agent_name,),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM traces ORDER BY created_at DESC",
                ).fetchall()

            results: list[TraceMetadata] = []
            for row in rows:
                meta = self._row_to_meta(row)
                if tag is not None and meta.tags.get(tag[0]) != tag[1]:
                    continue
                results.append(meta)
                if len(results) >= limit:
                    break
            return results

    def prune(self, *, keep_latest: int = 100) -> int:
        """Delete oldest traces beyond `keep_latest` and return the count removed."""
        if keep_latest < 0:
            raise ValueError("keep_latest must be >= 0")
        with self._lock:
            rows = self._conn.execute(
                "SELECT trace_id FROM traces ORDER BY created_at DESC LIMIT -1 OFFSET ?",
                (keep_latest,),
            ).fetchall()
            if not rows:
                return 0
            ids = [(r["trace_id"],) for r in rows]
            self._conn.executemany("DELETE FROM traces WHERE trace_id = ?", ids)
            self._conn.commit()
            return len(ids)

    def prune_older_than(self, *, days: float) -> int:
        """Delete traces older than `days` days relative to UTC now."""
        if days < 0:
            raise ValueError("days must be >= 0")
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        with self._lock:
            rows = self._conn.execute("SELECT trace_id, created_at FROM traces").fetchall()
            to_delete: list[tuple[str]] = []
            for row in rows:
                ts = datetime.fromisoformat(row["created_at"])
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                if ts < cutoff:
                    to_delete.append((row["trace_id"],))
            if not to_delete:
                return 0
            self._conn.executemany("DELETE FROM traces WHERE trace_id = ?", to_delete)
            self._conn.commit()
            return len(to_delete)

    def compact(self) -> dict[str, int]:
        """Checkpoint WAL and run SQLite VACUUM to reclaim freed disk space."""
        with self._lock:
            self._conn.commit()
            self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            before = self.db_path.stat().st_size if self.db_path.exists() else 0
            self._conn.execute("VACUUM;")
            self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            after = self.db_path.stat().st_size if self.db_path.exists() else 0
            return {
                "bytes_before": before,
                "bytes_after": after,
                "bytes_reclaimed": max(0, before - after),
            }

    def delete_trace(self, trace_id_or_name: str) -> bool:
        """Delete a trace by ID or latest matching name."""
        try:
            meta, _ = self.get_trace(trace_id_or_name)
        except TraceNotFoundError:
            return False
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM traces WHERE trace_id = ?",
                (meta.trace_id,),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def export_json(self, trace_id_or_name: str, out_path: str | Path) -> Path:
        """Export a trace and all its steps to a portable JSON or `.vcr.gz` cassette file."""
        meta, steps = self.get_trace(trace_id_or_name)
        return write_cassette(meta, steps, out_path)

    def import_json(
        self,
        in_path: str | Path,
        *,
        overwrite: bool = False,
        verify_checksum: bool = True,
    ) -> TraceMetadata:
        """Import a portable `.json` or `.vcr.gz` cassette file into SQLite."""
        meta, steps, _ = read_cassette(in_path, verify_checksum=verify_checksum)

        with self._lock:
            existing = self._conn.execute(
                "SELECT 1 FROM traces WHERE trace_id = ?",
                (meta.trace_id,),
            ).fetchone()
            if existing is not None:
                if overwrite:
                    self._conn.execute("DELETE FROM traces WHERE trace_id = ?", (meta.trace_id,))
                else:
                    raise ValueError(
                        f"Trace '{meta.trace_id}' already exists. Pass overwrite=True to replace it."
                    )

            clean_meta = meta.model_copy(
                update={"total_steps": 0, "total_cost_usd": 0.0, "total_latency_ms": 0.0}
            )
            self.create_trace(clean_meta)
            for step in steps:
                self.append_step(clean_meta.trace_id, step)

        final_meta, _ = self.get_trace(meta.trace_id)
        return final_meta

    def get_stats(self) -> dict[str, Any]:
        """Compute aggregate statistics across all stored traces."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT
                    COUNT(*) AS trace_count,
                    COALESCE(SUM(total_steps), 0) AS total_steps,
                    COALESCE(SUM(total_cost_usd), 0.0) AS total_cost_usd,
                    COALESCE(SUM(total_latency_ms), 0.0) AS total_latency_ms
                FROM traces
                """
            ).fetchone()
            return {
                "trace_count": int(row["trace_count"]),
                "total_steps": int(row["total_steps"]),
                "total_cost_usd": float(row["total_cost_usd"]),
                "total_latency_ms": float(row["total_latency_ms"]),
                "db_path": str(self.db_path),
            }
