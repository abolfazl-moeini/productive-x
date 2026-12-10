"""RFC 8785-style canonical JSON (supported subset) + SHA-256. Single owner."""
from __future__ import annotations

import hashlib
import json
from typing import Any


def _validate(value: Any) -> None:
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        raise ValueError("non-integer numbers are not supported in canonical form")
    if isinstance(value, (list, tuple)):
        for item in value:
            _validate(item)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError("canonical object keys must be strings")
            _validate(item)
        return
    raise ValueError(f"unsupported canonical type: {type(value).__name__}")


def canonical_json(value: Any) -> bytes:
    _validate(value)
    text = json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)
    return text.encode("utf-8")


def canonical_dumps(value: Any) -> str:
    return canonical_json(value).decode("utf-8")


def sha256_hex(value: Any) -> str:
    data = value if isinstance(value, bytes) else canonical_json(value)
    return hashlib.sha256(data).hexdigest()
