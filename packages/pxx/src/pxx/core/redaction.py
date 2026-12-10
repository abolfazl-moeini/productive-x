"""Secret redaction — the ONE authoritative module."""
from __future__ import annotations

import re
from typing import Any

SENSITIVE_KEYS = {
    "token", "handoff", "secret", "password", "authorization", "cookie",
    "api_key", "apikey", "credential", "credentials", "session",
}
_PATTERNS = [
    re.compile(r"(?i)(handoff|token|secret|authorization|cookie)=[^&\s\"']+"),
    re.compile(r"(?i)Bearer\s+\S+"),
    re.compile(r"keyring:[^\s\"']+"),
    re.compile(r"(?i)(sk-[A-Za-z0-9_\-]{8,})"),
]


def redact_text(text: str) -> str:
    out = text
    for pat in _PATTERNS:
        out = pat.sub(lambda m: m.group(0).split("=")[0] + "=***"
                      if "=" in m.group(0) else "***", out)
    return out


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: ("***" if k.lower() in SENSITIVE_KEYS else redact(v))
                for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, str):
        return redact_text(value)
    return value
