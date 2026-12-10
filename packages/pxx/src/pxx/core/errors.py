"""Typed errors-as-values at boundaries (single owner)."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Generic, TypeVar

T = TypeVar("T")


class ErrorCode:
    INVALID_REQUEST = "invalid_request"
    CONFLICT = "conflict"
    NOT_FOUND = "not_found"
    PERMISSION_DENIED = "permission_denied"
    EXPIRED = "expired"
    UNAVAILABLE = "unavailable"
    UNSUPPORTED_PLATFORM = "unsupported_platform"
    CONFIG_ERROR = "config_error"
    STALE_REVISION = "stale_revision"
    UNKNOWN_OUTCOME = "unknown_outcome"


@dataclass(frozen=True)
class AppError:
    code: str
    safe_message: str
    retryable: bool = False
    correlation_id: str = ""

    def __post_init__(self):
        if not self.correlation_id:
            object.__setattr__(self, "correlation_id", str(uuid.uuid4()))

    def to_wire(self) -> dict:
        return {"code": self.code, "retryable": self.retryable,
                "safe_message": self.safe_message,
                "correlation_id": self.correlation_id}


@dataclass
class Result(Generic[T]):
    value: T | None = None
    error: AppError | None = None

    @property
    def is_ok(self) -> bool:
        return self.error is None

    @classmethod
    def ok(cls, value: T) -> "Result[T]":
        return cls(value=value)

    @classmethod
    def err(cls, code: str, safe_message: str, retryable: bool = False) -> "Result[T]":
        return cls(error=AppError(code=code, safe_message=safe_message,
                                  retryable=retryable))
