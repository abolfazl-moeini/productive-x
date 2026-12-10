"""Wire/config contracts — Pydantic v2 strict, single source of truth."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from .urlguard import canonical_https_url

_ID = r"^[A-Za-z0-9][A-Za-z0-9._\-]{0,127}$"
JOB_STATUSES = ("needs_input", "queued", "running", "cancel_requested",
                "needs_review", "completed", "failed", "cancelled")


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


def _utc(v: datetime) -> datetime:
    if v.tzinfo is None:
        raise ValueError("timestamp must carry a timezone")
    return v.astimezone(timezone.utc)


def _parse_dt(v):
    if isinstance(v, str):
        return datetime.fromisoformat(v.replace("Z", "+00:00"))
    return v


# Strict-mode friendly: parse ISO strings, then require tz-aware UTC.
UtcDateTime = Annotated[datetime, BeforeValidator(_parse_dt), AfterValidator(_utc)]


class ErrorBody(Strict):
    code: str = Field(pattern=r"^[a-z_]+$")
    retryable: bool = False
    safe_message: str = Field(max_length=300)
    correlation_id: str = Field(max_length=64)


class Relation(Strict):
    kind: str = Field(pattern=_ID, max_length=64)
    item_id: str = Field(pattern=_ID)


class SourceItem(Strict):
    schema_version: Literal[1] = 1
    source_id: str = Field(pattern=_ID)
    source_revision: int = Field(ge=1)
    item_id: str = Field(pattern=_ID)
    revision: int = Field(ge=1)
    observed_at: UtcDateTime
    text: str = Field(max_length=20000)
    links: list[str] = Field(default_factory=list, max_length=20)
    relations: list[Relation] = Field(default_factory=list, max_length=20)
    attributes: dict[str, str | int | bool] = Field(default_factory=dict, max_length=20)

    _utc_at = field_validator("observed_at", mode="after")(_utc)

    @field_validator("links")
    @classmethod
    def _check_links(cls, v):
        out = []
        for link in v:
            r = canonical_https_url(link)
            if not r.is_ok:
                raise ValueError(f"link rejected: {r.error.safe_message}")
            out.append(r.value.url)
        return out

    @field_validator("attributes")
    @classmethod
    def _check_attrs(cls, v):
        for k, val in v.items():
            if len(k) > 64:
                raise ValueError("attribute key too long")
            if isinstance(val, str) and len(val) > 512:
                raise ValueError("attribute value too long")
        return v


class Candidate(Strict):
    playbook_id: str = Field(pattern=_ID)
    action_id: str = Field(pattern=_ID)
    playbook_revision: int = Field(ge=1)


class DecisionRequest(Strict):
    schema_version: Literal[1] = 1
    request_id: str = Field(pattern=r"^[0-9a-fA-F\-]{36}$")
    items: list[SourceItem] = Field(min_length=1, max_length=50)
    candidates: list[Candidate] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def _unique_candidates(self):
        keys = [(c.playbook_id, c.action_id, c.playbook_revision)
                for c in self.candidates]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate candidates")
        return self


class DecisionResultItem(Strict):
    schema_version: Literal[1] = 1
    source_id: str = Field(pattern=_ID)
    item_id: str = Field(pattern=_ID)
    revision: int = Field(ge=1)
    outcome_kind: Literal["matched", "abstain", "error"]
    candidate: Candidate | None = None
    reason_code: str = Field(pattern=r"^[a-z_]+$")

    @model_validator(mode="after")
    def _shape(self):
        if self.outcome_kind == "matched" and self.candidate is None:
            raise ValueError("matched outcome requires a candidate")
        if self.outcome_kind != "matched" and self.candidate is not None:
            raise ValueError("non-matched outcome must not carry a candidate")
        return self


class DecisionResult(Strict):
    schema_version: Literal[1] = 1
    request_id: str = Field(pattern=r"^[0-9a-fA-F\-]{36}$")
    results: list[DecisionResultItem] = Field(max_length=50)


class Proposal(Strict):
    schema_version: Literal[1] = 1
    proposal_id: str
    principal_id: str = Field(pattern=_ID)
    source_id: str = Field(pattern=_ID)
    source_revision: int = Field(ge=1)
    item_id: str = Field(pattern=_ID)
    item_revision: int = Field(ge=1)
    playbook_id: str = Field(pattern=_ID)
    action_id: str = Field(pattern=_ID)
    playbook_revision: int = Field(ge=1)
    input: dict[str, Any] = Field(max_length=32)
    created_at: UtcDateTime
    expires_at: UtcDateTime

    _utc_at = field_validator("created_at", "expires_at", mode="after")(_utc)


class JobSubmit(Strict):
    schema_version: Literal[1] = 1
    proposal_id: str
    idempotency_key: str = Field(pattern=r"^[A-Za-z0-9_\-\.]{8,128}$")
    input: dict[str, Any] = Field(max_length=32)


class JobView(Strict):
    schema_version: Literal[1] = 1
    job_id: str
    status: Literal["needs_input", "queued", "running", "cancel_requested",
                    "needs_review", "completed", "failed", "cancelled"]
    version: int = Field(ge=1)
    plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    summary: dict[str, Any] = Field(default_factory=dict)
    created_at_ms: int = Field(ge=0)
    updated_at_ms: int = Field(ge=0)


class ExecutionPlan(Strict):
    schema_version: Literal[1] = 1
    job_id: str
    proposal_id: str
    principal_id: str = Field(pattern=_ID)
    source_id: str = Field(pattern=_ID)
    source_revision: int = Field(ge=1)
    item_id: str = Field(pattern=_ID)
    item_revision: int = Field(ge=1)
    playbook_id: str = Field(pattern=_ID)
    action_id: str = Field(pattern=_ID)
    playbook_revision: int = Field(ge=1)
    runner_id: str = Field(pattern=_ID)
    runner_revision: int = Field(ge=1)
    executable: str = Field(min_length=1, max_length=1024)
    argv: list[str] = Field(max_length=32)
    stdin_mode: Literal["json", "none"] = "json"
    workspace: str = Field(min_length=1, max_length=1024)
    input: dict[str, Any] = Field(max_length=32)
    input_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    observation_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    limits: dict[str, int] = Field(default_factory=dict)
    capabilities: dict[str, str] = Field(default_factory=dict)
    secret_refs: list[str] = Field(default_factory=list, max_length=8)
    policy_version: int = Field(ge=1)
    plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    created_at: UtcDateTime

    _utc_at = field_validator("created_at", mode="after")(_utc)

    @field_validator("secret_refs")
    @classmethod
    def _refs_only(cls, v):
        for ref in v:
            if not (ref.startswith("keyring:") or ref.startswith("env:")):
                raise ValueError("secret_refs must be references, not values")
        return v

    @field_validator("argv")
    @classmethod
    def _argv_bounded(cls, v):
        for a in v:
            if len(a) > 1024 or "\x00" in a:
                raise ValueError("argv entry too long")
        return v


class Approval(Strict):
    schema_version: Literal[1] = 1
    approval_id: str
    job_id: str
    plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    principal_id: str = Field(pattern=_ID)
    approved_at: UtcDateTime
    expires_at: UtcDateTime

    _utc_at = field_validator("approved_at", "expires_at", mode="after")(_utc)


class RunHandle(Strict):
    schema_version: Literal[1] = 1
    attempt_id: str
    external_id: str | None = None


class Artifact(Strict):
    kind: str = Field(pattern=r"^[a-z_]+$")
    name: str = Field(max_length=128)
    digest: str | None = None


class TurnResult(Strict):
    schema_version: Literal[1] = 1
    status: Literal["succeeded", "failed", "cancelled", "unknown"]
    exit_code: int | None = None
    stdout_redacted: str = Field(default="", max_length=16384)
    stderr_redacted: str = Field(default="", max_length=4096)
    artifacts: list[Artifact] = Field(default_factory=list, max_length=20)
    error_code: str | None = Field(default=None, pattern=r"^[a-z_]+$")


class DomainEvent(Strict):
    schema_version: Literal[1] = 1
    event_id: str
    sequence: int = Field(ge=1)
    kind: str = Field(pattern=r"^[a-z_]+(\.[a-z_]+)*$")
    job_id: str
    job_version: int = Field(ge=1)
    occurred_at_ms: int = Field(ge=0)
    payload: dict[str, Any] = Field(default_factory=dict, max_length=32)


class DeliveryResult(Strict):
    schema_version: Literal[1] = 1
    status: Literal["delivered", "retry", "dead"]
    reason_code: str = Field(pattern=r"^[a-z_]+$")
    next_retry_at_ms: int | None = None


# Wire-envelope models live in core/wire.py (re-exported for compatibility).
from .wire import (  # noqa: E402
    CapabilityReport,
    DashboardOpenResult,
    HelloResult,
    PushEnvelope,
    RequestEnvelope,
    ResponseEnvelope,
)

SCHEMA_MODELS: dict[str, type[Strict]] = {
    "error-body": ErrorBody, "source-item": SourceItem,
    "decision-request": DecisionRequest, "decision-result": DecisionResult,
    "proposal": Proposal, "job-submit": JobSubmit, "job-view": JobView,
    "execution-plan": ExecutionPlan, "approval": Approval,
    "run-handle": RunHandle, "turn-result": TurnResult,
    "domain-event": DomainEvent, "delivery-result": DeliveryResult,
    "capability-report": CapabilityReport, "request-envelope": RequestEnvelope,
    "response-envelope": ResponseEnvelope, "push-envelope": PushEnvelope,
    "dashboard-open-result": DashboardOpenResult, "hello-result": HelloResult,
}
