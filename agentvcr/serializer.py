"""Safe serialization for complex Python objects returned by tools and agents."""

from __future__ import annotations

import base64
import dataclasses
import io
import json
import threading
import warnings
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from agentvcr.exceptions import NonSerializableWarning, SerializationError

_NON_SERIALIZABLE_BASE_TYPES = (io.IOBase, threading.Thread)


def _is_known_non_serializable(obj: Any) -> bool:
    if isinstance(obj, _NON_SERIALIZABLE_BASE_TYPES):
        return True
    type_name = type(obj).__name__.lower()
    module_name = type(obj).__module__.lower()
    if any(token in type_name for token in ("connection", "cursor", "socket", "lock", "rlock")):
        return True
    if module_name.startswith("sqlite3") and type_name in {"connection", "cursor"}:
        return True
    return callable(obj)


def safe_serialize(
    value: Any,
    *,
    strict: bool = False,
    _path: str = "$",
    _seen: set[int] | None = None,
) -> tuple[Any, list[str]]:
    """
    Convert arbitrary Python values into JSON-safe structures.

    Non-serializable objects (DB connections, file streams, sockets, locks, functions)
    emit NonSerializableWarning and become structured placeholders instead of crashing.
    """
    seen = _seen if _seen is not None else set()
    warnings_out: list[str] = []

    if value is None or isinstance(value, (bool, int, float, str)):
        return value, warnings_out

    if isinstance(value, Enum):
        return safe_serialize(value.value, strict=strict, _path=_path, _seen=seen)

    if isinstance(value, (datetime, date, time)):
        return value.isoformat(), warnings_out

    if isinstance(value, (UUID, Path, Decimal)):
        return str(value), warnings_out

    if isinstance(value, (bytes, bytearray)):
        try:
            return value.decode("utf-8"), warnings_out
        except UnicodeDecodeError:
            return {
                "__bytes_b64__": base64.b64encode(bytes(value)).decode("ascii")
            }, warnings_out

    obj_id = id(value)
    if obj_id in seen:
        msg = f"Circular reference detected at {_path} ({type(value).__name__})"
        if strict:
            raise SerializationError(msg)
        warnings.warn(msg, NonSerializableWarning, stacklevel=3)
        warnings_out.append(msg)
        return {"__circular_ref__": type(value).__name__}, warnings_out

    if isinstance(value, dict):
        seen.add(obj_id)
        out_dict: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            ser_v, sub_w = safe_serialize(
                v, strict=strict, _path=f"{_path}.{key_str}", _seen=seen
            )
            out_dict[key_str] = ser_v
            warnings_out.extend(sub_w)
        seen.remove(obj_id)
        return out_dict, warnings_out

    if isinstance(value, (list, tuple, set, frozenset)):
        seen.add(obj_id)
        out_list: list[Any] = []
        for idx, item in enumerate(value):
            ser_item, sub_w = safe_serialize(
                item, strict=strict, _path=f"{_path}[{idx}]", _seen=seen
            )
            out_list.append(ser_item)
            warnings_out.extend(sub_w)
        seen.remove(obj_id)
        return out_list, warnings_out

    if isinstance(value, BaseModel):
        seen.add(obj_id)
        res, sub_w = safe_serialize(
            value.model_dump(mode="python"), strict=strict, _path=_path, _seen=seen
        )
        seen.remove(obj_id)
        return res, sub_w

    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        seen.add(obj_id)
        res, sub_w = safe_serialize(
            dataclasses.asdict(value), strict=strict, _path=_path, _seen=seen
        )
        seen.remove(obj_id)
        return res, sub_w

    if not _is_known_non_serializable(value):
        for method_name in ("model_dump", "to_dict", "dict"):
            method = getattr(value, method_name, None)
            if callable(method):
                try:
                    seen.add(obj_id)
                    raw = method()
                    res, sub_w = safe_serialize(
                        raw, strict=strict, _path=_path, _seen=seen
                    )
                    seen.remove(obj_id)
                    return res, sub_w
                except Exception:
                    seen.discard(obj_id)
                    break

    qualified_type = f"{type(value).__module__}.{type(value).__name__}"
    msg = f"Non-serializable object at {_path}: {qualified_type}"
    if strict:
        raise SerializationError(msg)

    warnings.warn(msg, NonSerializableWarning, stacklevel=3)
    warnings_out.append(msg)
    try:
        safe_repr = repr(value)[:200]
    except Exception:
        safe_repr = f"<{qualified_type}>"

    return {
        "__non_serializable__": qualified_type,
        "__repr__": safe_repr,
    }, warnings_out


def safe_json_dumps(value: Any, *, sort_keys: bool = True) -> tuple[str, list[str]]:
    """Serialize any Python value to a deterministic JSON string and return warnings."""
    serialized, warn_list = safe_serialize(value)
    return json.dumps(serialized, sort_keys=sort_keys, ensure_ascii=False), warn_list
