"""SQLite job lifecycle: submit / approve / claim / finish / cancel.

Every mutating sequence runs in ONE BEGIN IMMEDIATE transaction together
with its event and outbox rows. External IO never happens inside a txn.
"""
from __future__ import annotations

import json
import sqlite3
import uuid

from ..core.canonical import sha256_hex
from ..core.contracts import Approval, ExecutionPlan, JobSubmit, TurnResult
from ..core.errors import ErrorCode, Result
from ..core.planning import verify_plan_hash
from ..core.state import RESULT_STATUS
from ..ports.store import ClaimedJob
from .store_base import SqliteStoreBase, dt_ms, now_ms

_TERMINAL_KIND = {"completed": "job.completed", "failed": "job.failed",
                  "cancelled": "job.cancelled",
                  "needs_review": "job.needs_review"}


def _request_hash(submit: JobSubmit) -> str:
    return sha256_hex({"proposal_id": submit.proposal_id, "input": submit.input})


class SqliteStore(SqliteStoreBase):
    # -- submit ----------------------------------------------------------
    def submit_job(self, principal_id, submit: JobSubmit, job_id, plan,
                   active_subscribers=None):
        if not verify_plan_hash(plan):
            return Result.err(ErrorCode.INVALID_REQUEST, "plan hash mismatch")
        subs = active_subscribers if active_subscribers is not None \
            else self._active()
        now = now_ms()
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            existing = self.get_submission(principal_id, submit)
            if not existing.is_ok or existing.value is not None:
                self._conn.execute("COMMIT")
                return existing
            self._conn.execute(
                "INSERT INTO jobs VALUES (?,?,?,?,'needs_input',1,?,?,NULL,?,?)",
                (job_id, principal_id, submit.idempotency_key, _request_hash(submit),
                 plan.plan_hash, json.dumps(plan.model_dump(mode="json")), now, now))
            event_id = self._event(job_id, 1, "job.submitted",
                                   {"status": "needs_input"}, now)
            self._outbox(event_id, subs, now, "job.submitted")
            self._conn.execute("COMMIT")
        except sqlite3.Error as exc:
            self._conn.execute("ROLLBACK")
            return Result.err(ErrorCode.UNAVAILABLE, f"submit failed: {exc}",
                              retryable=True)
        return Result.ok(self.get_job(job_id, principal_id))

    def get_submission(self, principal_id, submit: JobSubmit) -> Result:
        existing = self._conn.execute(
            "SELECT * FROM jobs WHERE principal_id=? AND idempotency_key=?",
            (principal_id, submit.idempotency_key)).fetchone()
        if existing is None:
            return Result.ok(None)
        if existing["request_hash"] != _request_hash(submit):
            return Result.err(ErrorCode.CONFLICT,
                              "idempotency key reused with different request")
        return Result.ok(self._view(existing))

    # -- approve ----------------------------------------------------------
    def approve(self, approval: Approval, occurred_ms: int | None = None):
        now = occurred_ms if occurred_ms is not None else now_ms()
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            check = self._approvable(approval, now)
            if not check.is_ok:
                self._conn.execute("ROLLBACK")
                return check
            row = check.value
            version = row["version"] + 1
            self._conn.execute(
                "UPDATE jobs SET status='queued', version=?, updated_at=? "
                "WHERE job_id=? AND version=?",
                (version, now, approval.job_id, row["version"]))
            self._conn.execute(
                "INSERT INTO approvals VALUES (?,?,?,?,?,?,NULL,NULL)",
                (approval.approval_id, approval.job_id, approval.plan_hash,
                 approval.principal_id,
                 dt_ms(approval.approved_at), dt_ms(approval.expires_at)))
            event_id = self._event(approval.job_id, version, "job.approved",
                                   {"status": "queued"}, now)
            self._outbox(event_id, self._active(), now, "job.approved")
            self._conn.execute("COMMIT")
        except sqlite3.Error as exc:
            self._conn.execute("ROLLBACK")
            return Result.err(ErrorCode.UNAVAILABLE, f"approve failed: {exc}",
                              retryable=True)
        return Result.ok(self.get_job(approval.job_id, approval.principal_id))

    def _approvable(self, approval, now):
        row = self._conn.execute(
            "SELECT * FROM jobs WHERE job_id=?", (approval.job_id,)).fetchone()
        if row is None or row["principal_id"] != approval.principal_id:
            return Result.err(ErrorCode.NOT_FOUND, "job not found")
        if row["status"] != "needs_input" or row["plan_hash"] != approval.plan_hash:
            return Result.err(ErrorCode.CONFLICT, "job is not approvable as-is")
        if dt_ms(approval.expires_at) <= now:
            return Result.err(ErrorCode.EXPIRED, "approval expired")
        return Result.ok(row)

    # -- claim --------------------------------------------------------------
    def claim_next(self, principal_id, occurred_ms, lease_token, lease_until_ms):
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            self._recover_expired(principal_id, occurred_ms)
            queued = self._next_approved_job(principal_id, occurred_ms)
            if queued is None:
                self._conn.execute("COMMIT")
                return None
            row, approval = queued
            plan = ExecutionPlan.model_validate_json(row["plan_json"])
            lease_until_ms += plan.limits.get("timeout_s", 20) * 1000
            attempt_id = self._start_attempt(row, approval, occurred_ms,
                                             lease_token, lease_until_ms)
            self._conn.execute("COMMIT")
            return ClaimedJob(
                job=self.get_job(row["job_id"], principal_id), plan=plan,
                attempt_id=attempt_id, lease_token=lease_token)
        except Exception:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise

    def _next_approved_job(self, principal_id, occurred_ms):
        while True:
            row = self._conn.execute(
                "SELECT * FROM jobs WHERE principal_id=? AND status='queued' "
                "ORDER BY created_at, job_id LIMIT 1", (principal_id,)).fetchone()
            if row is None:
                return None
            approval = self._conn.execute(
                "SELECT * FROM approvals WHERE job_id=? AND plan_hash=? AND principal_id=? "
                "AND used_at IS NULL AND revoked_at IS NULL AND expires_at>? "
                "ORDER BY approved_at DESC LIMIT 1",
                (row["job_id"], row["plan_hash"], principal_id, occurred_ms)).fetchone()
            if approval is not None:
                return row, approval
            self._expire_queued(row, occurred_ms)

    def _recover_expired(self, principal_id, occurred_ms):
        expired = self._conn.execute(
            "SELECT j.job_id, j.version, a.attempt_id FROM run_attempts a "
            "JOIN jobs j ON j.job_id=a.job_id WHERE j.principal_id=? "
            "AND j.status IN ('running','cancel_requested') "
            "AND a.state IN ('claimed','started') AND a.lease_until<=?",
            (principal_id, occurred_ms)).fetchall()
        for row in expired:
            self._conn.execute(
                "UPDATE run_attempts SET state='unknown' WHERE attempt_id=?",
                (row["attempt_id"],))
            version = row["version"] + 1
            self._conn.execute(
                "UPDATE jobs SET status='needs_review', version=?, updated_at=? "
                "WHERE job_id=? AND version=?",
                (version, occurred_ms, row["job_id"], row["version"]))
            kind = "job.needs_review"
            event_id = self._event(row["job_id"], version, kind,
                                   {"status": "needs_review", "reason": "lease_expired"},
                                   occurred_ms)
            self._outbox(event_id, self._active(), occurred_ms, kind)

    def _expire_queued(self, row, occurred_ms) -> None:
        version = row["version"] + 1
        self._conn.execute(
            "UPDATE jobs SET status='needs_input', version=?, updated_at=? "
            "WHERE job_id=? AND version=?",
            (version, occurred_ms, row["job_id"], row["version"]))
        event_id = self._event(row["job_id"], version, "job.needs_input",
                               {"status": "needs_input"}, occurred_ms)
        self._outbox(event_id, self._active(), occurred_ms, "job.needs_input")

    def _start_attempt(self, row, appr, occurred_ms, lease_token, lease_until_ms):
        attempt_id = str(uuid.uuid4())
        attempt_no = self._conn.execute(
            "SELECT COALESCE(MAX(attempt_no),0)+1 FROM run_attempts "
            "WHERE job_id=?", (row["job_id"],)).fetchone()[0]
        self._conn.execute(
            "INSERT INTO run_attempts VALUES (?,? ,?,'claimed',NULL,?,?)",
            (attempt_id, row["job_id"], attempt_no, lease_token, lease_until_ms))
        self._conn.execute("UPDATE approvals SET used_at=? WHERE approval_id=?",
                           (occurred_ms, appr["approval_id"]))
        version = row["version"] + 1
        self._conn.execute(
            "UPDATE jobs SET status='running', version=?, updated_at=? "
            "WHERE job_id=? AND version=?",
            (version, occurred_ms, row["job_id"], row["version"]))
        event_id = self._event(row["job_id"], version, "job.running",
                               {"status": "running"}, occurred_ms)
        self._outbox(event_id, self._active(), occurred_ms, "job.running")
        return attempt_id

    # -- finish / cancel -----------------------------------------------------
    def finish_run(self, attempt_id, lease_token, result: TurnResult, occurred_ms):
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            att = self._conn.execute(
                "SELECT * FROM run_attempts WHERE attempt_id=? AND lease_token=?",
                (attempt_id, lease_token)).fetchone()
            if att is None or att["state"] not in ("claimed", "started"):
                self._conn.execute("ROLLBACK")
                return Result.err(ErrorCode.CONFLICT, "stale or unknown attempt")
            job = self._conn.execute("SELECT * FROM jobs WHERE job_id=?",
                                     (att["job_id"],)).fetchone()
            status = RESULT_STATUS[result.status]
            version = job["version"] + 1
            self._conn.execute(
                "UPDATE jobs SET status=?, version=?, result_json=?, updated_at=? "
                "WHERE job_id=? AND version=?",
                (status, version, json.dumps(result.model_dump(mode="json")),
                 occurred_ms, job["job_id"], job["version"]))
            self._conn.execute(
                "UPDATE run_attempts SET state=? WHERE attempt_id=?",
                ("unknown" if status == "needs_review" else "done", attempt_id))
            kind = _TERMINAL_KIND[status]
            plan_input = json.loads(job["plan_json"]).get("input", {})
            event_id = self._event(
                job["job_id"], version, kind,
                {"status": status,
                 "title": str(plan_input.get("title", ""))[:120],
                 "result_status": result.status,
                 "exit_code": result.exit_code}, occurred_ms)
            self._outbox(event_id, self._active(), occurred_ms, kind)
            self._conn.execute("COMMIT")
        except sqlite3.Error as exc:
            self._conn.execute("ROLLBACK")
            return Result.err(ErrorCode.UNAVAILABLE, f"finish failed: {exc}",
                              retryable=True)
        return Result.ok(self.get_job(job["job_id"], job["principal_id"]))

    def cancel_job(self, job_id, principal_id, occurred_ms):
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            row = self._conn.execute(
                "SELECT * FROM jobs WHERE job_id=? AND principal_id=?",
                (job_id, principal_id)).fetchone()
            if row is None:
                self._conn.execute("ROLLBACK")
                return Result.err(ErrorCode.NOT_FOUND, "job not found")
            target_kind = self._cancel_target(row)
            if target_kind is None:
                self._conn.execute("ROLLBACK")
                return Result.err(ErrorCode.CONFLICT, "job cannot be cancelled now")
            target, kind = target_kind
            version = row["version"] + 1
            self._conn.execute(
                "UPDATE jobs SET status=?, version=?, updated_at=? "
                "WHERE job_id=? AND version=?",
                (target, version, occurred_ms, job_id, row["version"]))
            event_id = self._event(job_id, version, kind,
                                   {"status": target}, occurred_ms)
            self._outbox(event_id, self._active(), occurred_ms, kind)
            self._conn.execute("COMMIT")
        except sqlite3.Error as exc:
            self._conn.execute("ROLLBACK")
            return Result.err(ErrorCode.UNAVAILABLE, f"cancel failed: {exc}",
                              retryable=True)
        return Result.ok(self.get_job(job_id, principal_id))

    @staticmethod
    def _cancel_target(row):
        if row["status"] in ("needs_input", "queued"):
            return "cancelled", "job.cancelled"
        if row["status"] == "running":
            return "cancel_requested", "job.cancel_requested"
        return None
