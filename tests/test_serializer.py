"""Tests for safe_serialize handling rich, circular, and non-serializable Python objects."""

from __future__ import annotations

import io
import sqlite3
import warnings
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from pathlib import Path
from uuid import UUID

import pytest
from pydantic import BaseModel

from agentvcr.exceptions import NonSerializableWarning, SerializationError
from agentvcr.serializer import safe_serialize


class Color(Enum):
    RED = "red"


class UserModel(BaseModel):
    name: str
    score: Decimal


@dataclass
class TaskInfo:
    id: UUID
    created: datetime
    path: Path
    color: Color


def test_serialize_rich_python_types() -> None:
    obj = {
        "user": UserModel(name="Vimal", score=Decimal("99.5")),
        "task": TaskInfo(
            id=UUID("12345678-1234-5678-1234-567812345678"),
            created=datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc),
            path=Path("/tmp/trace.db"),
            color=Color.RED,
        ),
        "raw_bytes": b"\x00\xff",
        "tags": {"a"},
    }
    res, warn_list = safe_serialize(obj)
    assert warn_list == []
    assert res["user"] == {"name": "Vimal", "score": "99.5"}
    assert res["task"]["color"] == "red"
    assert "__bytes_b64__" in res["raw_bytes"]
    assert res["tags"] == ["a"]


def test_non_serializable_and_circular_objects_emit_warning() -> None:
    conn = sqlite3.connect(":memory:")
    stream = io.StringIO("hello")
    circular: dict[str, object] = {}
    circular["self"] = circular
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            res, warn_list = safe_serialize(
                {"db": conn, "stream": stream, "fn": lambda x: x, "circ": circular}
            )
        assert len(warn_list) == 4
        assert any(issubclass(w.category, NonSerializableWarning) for w in caught)
        assert "__non_serializable__" in res["db"]
        assert "__non_serializable__" in res["stream"]
        assert "__non_serializable__" in res["fn"]
        assert res["circ"]["self"] == {"__circular_ref__": "dict"}
    finally:
        conn.close()
        stream.close()


def test_strict_serialization_raises() -> None:
    stream = io.StringIO("x")
    try:
        with pytest.raises(SerializationError):
            safe_serialize({"stream": stream}, strict=True)
    finally:
        stream.close()
