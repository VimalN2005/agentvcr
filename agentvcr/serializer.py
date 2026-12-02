"""Safe serialization for complex Python objects returned by tools and agents."""

from __future__ import annotations

import base64
import dataclasses
import json
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from agentvcr.exceptions import SerializationError


def safe_serialize(
    value: Any,
    *,
    strict: bool = False,
    _path: str = "$",
) -> tuple[Any, list[str]]:
    """
    Convert rich Python values (Pydantic, dataclass, Enum, UUID, Path, Decimal, bytes,
    datetime, sets) into JSON-safe structures.
    """
    warnings_out: list[str] = []

    if value is None or isinstance(value, (bool, int, float, str)):
        return value, warnings_out

    if isinstance(value, Enum):
        return safe_serialize(value.value, strict=strict, _path=_path)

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

    if isinstance(value, dict):
        out_dict: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            ser_v, sub_w = safe_serialize(v, strict=strict, _path=f"{_path}.{key_str}")
            out_dict[key_str] = ser_v
            warnings_out.extend(sub_w)
        return out_dict, warnings_out

    if isinstance(value, (list, tuple, set, frozenset)):
        out_list: list[Any] = []
        for idx, item in enumerate(value):
            ser_item, sub_w = safe_serialize(item, strict=strict, _path=f"{_path}[{idx}]")
            out_list.append(ser_item)
            warnings_out.extend(sub_w)
        return out_list, warnings_out

    if isinstance(value, BaseModel):
        return safe_serialize(value.model_dump(mode="python"), strict=strict, _path=_path)

    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return safe_serialize(dataclasses.asdict(value), strict=strict, _path=_path)

    for method_name in ("model_dump", "to_dict", "dict"):
        method = getattr(value, method_name, None)
        if callable(method):
            return safe_serialize(method(), strict=strict, _path=_path)

    if strict:
        raise SerializationError(f"Non-serializable object at {_path}: {type(value).__name__}")
    return repr(value), warnings_out


def safe_json_dumps(value: Any, *, sort_keys: bool = True) -> tuple[str, list[str]]:
    """Serialize any Python value to a deterministic JSON string and return warnings."""
    serialized, warn_list = safe_serialize(value)
    return json.dumps(serialized, sort_keys=sort_keys, ensure_ascii=False), warn_list
