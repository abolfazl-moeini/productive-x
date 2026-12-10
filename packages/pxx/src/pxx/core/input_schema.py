"""Minimal JSON-Schema subset validator for action inputs (local refs only)."""
from __future__ import annotations

from typing import Any

from .errors import ErrorCode, Result


def validate_input(schema: dict[str, Any], value: Any, path: str = "$") -> Result:
    checks = {
        "object": lambda v: isinstance(v, dict),
        "string": lambda v: isinstance(v, str),
        "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
        "boolean": lambda v: isinstance(v, bool),
        "array": lambda v: isinstance(v, list),
    }
    expected = schema.get("type")
    if expected and expected in checks and not checks[expected](value):
        return Result.err(ErrorCode.INVALID_REQUEST, f"input type mismatch at {path}")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for required in schema.get("required", []):
            if required not in value:
                return Result.err(ErrorCode.INVALID_REQUEST,
                                  f"missing required input field: {required}")
        if schema.get("additionalProperties") is False:
            for key in value:
                if key not in props:
                    return Result.err(ErrorCode.INVALID_REQUEST,
                                      f"additional input field rejected: {key}")
        for key, sub in props.items():
            if key in value:
                r = validate_input(sub, value[key], f"{path}.{key}")
                if not r.is_ok:
                    return r
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0) or \
                len(value) > schema.get("maxLength", 10 ** 9):
            return Result.err(ErrorCode.INVALID_REQUEST, f"string length at {path}")
    if isinstance(value, list) and len(value) > schema.get("maxItems", 10 ** 9):
        return Result.err(ErrorCode.INVALID_REQUEST, f"array length at {path}")
    return Result.ok(True)
