"""Job/Query/Outbox store ports (each <=7 methods)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from ..core.contracts import (
    Approval,
    DomainEvent,
    ExecutionPlan,
    JobSubmit,
    JobView,
    Proposal,
    TurnResult,
)
from ..core.errors import Result


@dataclass(frozen=True)
class ClaimedJob:
    job: JobView
    plan: ExecutionPlan
    attempt_id: str
    lease_token: str


@dataclass(frozen=True)
class DeliveryClaim:
    event: DomainEvent
    subscriber_id: str
    subscriber_revision: str
    delivery_key: str
    attempts: int
    config: dict[str, Any]
    lease_token: str = ""


class JobStorePort(Protocol):
    def put_proposal(self, proposal: Proposal) -> Result[bool]: ...
    def get_proposal(self, proposal_id: str) -> Proposal | None: ...
    def submit_job(self, principal_id: str, submit: JobSubmit, job_id: str,
                   plan: ExecutionPlan,
                   active_subscribers: list[tuple[str, str]]) -> Result[JobView]: ...
    def approve(self, approval: Approval, now_ms: int | None = None) -> Result[JobView]: ...
    def claim_next(self, principal_id: str, now_ms: int, lease_token: str,
                   lease_until_ms: int) -> ClaimedJob | None: ...
    def finish_run(self, attempt_id: str, lease_token: str,
                   result: TurnResult, now_ms: int) -> Result[JobView]: ...
    def cancel_job(self, job_id: str, principal_id: str, now_ms: int) -> Result[JobView]: ...


class QueryStorePort(Protocol):
    def get_submission(self, principal_id: str, submit: JobSubmit) -> Result[JobView | None]: ...
    def get_job(self, job_id: str, principal_id: str) -> JobView | None: ...
    def get_plan(self, job_id: str, principal_id: str) -> ExecutionPlan | None: ...
    def list_jobs(self, principal_id: str, limit: int = 50) -> list[JobView]: ...
    def list_events(self, after_sequence: int = 0, limit: int = 100) -> list[DomainEvent]: ...


class OutboxStorePort(Protocol):
    def snapshot_subscribers(self, rows: list[tuple[str, str, dict]]) -> Result[bool]: ...
    def active_subscribers(self) -> list[tuple[str, str]]: ...
    def claim_deliveries(self, subscriber_id: str, limit: int, lease_token: str,
                         lease_until_ms: int, now_ms: int = 0) -> list[DeliveryClaim]: ...
    def finish_delivery(self, event_id: str, subscriber_id: str, lease_token: str,
                        state: str, error_code: str | None,
                        next_at_ms: int | None, now_ms: int) -> bool: ...
