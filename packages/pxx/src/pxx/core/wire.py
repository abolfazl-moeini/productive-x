"""Native-messaging/IPC wire envelopes and capability reports."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from .contracts import ErrorBody, Strict, _ID


class CapabilityReport(Strict):
    schema_version: Literal[1] = 1
    component_id: str = Field(pattern=_ID)
    adapter: str = Field(pattern=_ID)
    revision: str = Field(max_length=32)
    healthy: bool = True
    capabilities: dict[str, Any] = Field(default_factory=dict)


class RequestEnvelope(Strict):
    v: Literal[1] = 1
    request_id: str = Field(max_length=64)
    op: str = Field(pattern=r"^[a-z_]+(\.[a-z_]+)*$")
    body: dict[str, Any] = Field(default_factory=dict)


class ResponseEnvelope(Strict):
    v: Literal[1] = 1
    request_id: str | None = None
    result: dict[str, Any] | None = None
    error: ErrorBody | None = None


class PushEnvelope(Strict):
    v: Literal[1] = 1
    op: str = Field(pattern=r"^[a-z_]+(\.[a-z_]+)*$")
    cursor: int = Field(ge=0)
    body: dict[str, Any] = Field(default_factory=dict)


class DashboardOpenResult(Strict):
    schema_version: Literal[1] = 1
    origin: str
    route: str = Field(max_length=256)
    handoff: str = Field(max_length=128)


class HelloResult(Strict):
    schema_version: Literal[1] = 1
    server_version: str
    principal_id: str
    dashboard_origin: str | None = None
