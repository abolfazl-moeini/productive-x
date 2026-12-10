"""SQLite store base: connection, proposals, queries, outbox delivery rows."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid

from ..core.contracts import DomainEvent, ExecutionPlan, JobView, Proposal
from ..core.errors import ErrorCode, Result
from ..core.redaction import redact
from ..ports.store import DeliveryClaim
from .store_schema import SCHEMA


def now_ms() -> int:
    return int(time.time() * 1000)


def dt_ms(dt) -> int:
    return int(dt.timestamp() * 1000)


class SqliteStoreBase:
    def __init__(self, path: str):
        self._path = path
        self._local = threading.local()
        self._connections: list[sqlite3.Connection] = []
        self._connections_lock = threading.Lock()
        self._schema_ready = False
        self._conn.execute("PRAGMA user_version = 1")

    @property
    def _conn(self) -> sqlite3.Connection:
        # One connection per thread: the daemon loop, IPC handlers and the
        # dashboard share this store, and explicit BEGIN/COMMIT sequences must
        # never interleave (or roll back each other) on a single connection.
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._connect()
            self._local.conn = conn
            with self._connections_lock:
                self._connections.append(conn)
        return conn

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path, timeout=5.0, isolation_level=None,
                              check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA busy_timeout = 5000")
        with self._connections_lock:
            if not self._schema_ready:
                conn.executescript(SCHEMA)
                self._schema_ready = True
        return conn

    def close(self) -> None:
        with self._connections_lock:
            connections, self._connections = self._connections, []
        for conn in connections:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        self._local = threading.local()

    def close_thread(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            return
        del self._local.conn
        with self._connections_lock:
            if conn in self._connections:
                self._connections.remove(conn)
                conn.close()

    # -- proposals ------------------------------------------------------
    def put_proposal(self, proposal: Proposal) -> Result[bool]:
        self._conn.execute(
            "INSERT OR REPLACE INTO proposals VALUES (?,?,?,?,?)",
            (proposal.proposal_id, proposal.principal_id,
             json.dumps(proposal.model_dump(mode="json")),
             dt_ms(proposal.created_at), dt_ms(proposal.expires_at)))
        return Result.ok(True)

    def get_proposal(self, proposal_id: str) -> Proposal | None:
        row = self._conn.execute(
            "SELECT proposal_json FROM proposals WHERE proposal_id=?",
            (proposal_id,)).fetchone()
        return Proposal(**json.loads(row["proposal_json"])) if row else None

    # -- helpers --------------------------------------------------------
    def _view(self, row) -> JobView:
        plan = json.loads(row["plan_json"])
        return JobView(job_id=row["job_id"], status=row["status"],
                       version=row["version"], plan_hash=row["plan_hash"],
                       summary={"playbook_id": plan.get("playbook_id"),
                                "action_id": plan.get("action_id"),
                                "runner_id": plan.get("runner_id"),
                                "title": str(plan.get("input", {}).get("title", ""))[:120]},
                       created_at_ms=row["created_at"],
                       updated_at_ms=row["updated_at"])

    def _event(self, job_id: str, version: int, kind: str, payload: dict,
               occurred_ms: int) -> str:
        event_id = str(uuid.uuid4())
        self._conn.execute(
            "INSERT INTO events(event_id,job_id,job_version,kind,schema_version,"
            "payload_json,occurred_at) VALUES (?,?,?,?,1,?,?)",
            (event_id, job_id, version, kind,
             json.dumps(redact(payload)), occurred_ms))
        return event_id

    def _outbox(self, event_id: str, subs, occurred_ms: int, kind: str = "") -> None:
        for sub_id, revision in subs:
            if kind and not self._sub_wants(sub_id, revision, kind):
                continue
            self._conn.execute(
                "INSERT INTO outbox(event_id,subscriber_id,subscriber_revision,"
                "state,attempts,next_at) VALUES (?,?,?,'pending',0,?)",
                (event_id, sub_id, revision, occurred_ms))

    def _sub_wants(self, sub_id: str, revision: str, kind: str) -> bool:
        row = self._conn.execute(
            "SELECT config_json FROM subscriber_versions WHERE subscriber_id=? "
            "AND subscriber_revision=?", (sub_id, revision)).fetchone()
        if row is None:
            return True  # FK failure surfaces on insert for ghost snapshots
        events = json.loads(row["config_json"]).get("events")
        return not events or kind in events

    def _active(self) -> list[tuple[str, str]]:
        rows = self._conn.execute(
            "SELECT subscriber_id, subscriber_revision FROM active_subscribers "
            "ORDER BY subscriber_id").fetchall()
        return [(r["subscriber_id"], r["subscriber_revision"]) for r in rows]

    # -- queries ---------------------------------------------------------
    def get_job(self, job_id, principal_id):
        row = self._conn.execute(
            "SELECT * FROM jobs WHERE job_id=? AND principal_id=?",
            (job_id, principal_id)).fetchone()
        return self._view(row) if row else None

    def get_plan(self, job_id, principal_id):
        row = self._conn.execute(
            "SELECT plan_json FROM jobs WHERE job_id=? AND principal_id=?",
            (job_id, principal_id)).fetchone()
        return ExecutionPlan(**json.loads(row["plan_json"])) if row else None

    def list_jobs(self, principal_id, limit=50):
        rows = self._conn.execute(
            "SELECT * FROM jobs WHERE principal_id=? ORDER BY created_at DESC "
            "LIMIT ?", (principal_id, limit)).fetchall()
        return [self._view(r) for r in rows]

    def list_events(self, after_sequence=0, limit=100):
        rows = self._conn.execute(
            "SELECT * FROM events WHERE sequence>? ORDER BY sequence LIMIT ?",
            (after_sequence, limit)).fetchall()
        return [DomainEvent(
            event_id=r["event_id"], sequence=r["sequence"], kind=r["kind"],
            schema_version=r["schema_version"], job_id=r["job_id"],
            job_version=r["job_version"], occurred_at_ms=r["occurred_at"],
            payload=json.loads(r["payload_json"])) for r in rows]

    # -- outbox ----------------------------------------------------------
    def snapshot_subscribers(self, rows):
        conn = self._conn
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM active_subscribers")
            for sub_id, revision, config in rows:
                if not self._activate_subscriber(sub_id, revision, config):
                    conn.execute("ROLLBACK")
                    return Result.err(ErrorCode.CONFLICT, "subscriber revision changed")
            conn.execute(
                "UPDATE outbox SET state='dead', lease_token=NULL, lease_until=NULL, "
                "last_error_code='config_error' WHERE state IN ('pending','leased') "
                "AND NOT EXISTS (SELECT 1 FROM active_subscribers a "
                "WHERE a.subscriber_id=outbox.subscriber_id "
                "AND a.subscriber_revision=outbox.subscriber_revision)")
            conn.execute("COMMIT")
        except sqlite3.Error:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            return Result.err(ErrorCode.UNAVAILABLE, "subscriber snapshot failed",
                              retryable=True)
        return Result.ok(True)

    def _activate_subscriber(self, sub_id, revision, config):
        self._conn.execute(
            "INSERT OR IGNORE INTO subscriber_versions VALUES (?,?,?)",
            (sub_id, revision, json.dumps(config)))
        row = self._conn.execute(
            "SELECT config_json FROM subscriber_versions "
            "WHERE subscriber_id=? AND subscriber_revision=?", (sub_id, revision)
        ).fetchone()
        if json.loads(row["config_json"]) != config:
            return False
        self._conn.execute("INSERT INTO active_subscribers VALUES (?,?)", (sub_id, revision))
        return True

    def register_subscribers(self, rows):
        return self.snapshot_subscribers(rows)

    def active_subscribers(self):
        return self._active()

    def claim_deliveries(self, subscriber_id, limit, lease_token,
                         lease_until_ms, occurred_ms=0):
        occurred_ms = occurred_ms or now_ms()
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            rows = self._conn.execute(
                "SELECT e.*, o.attempts AS attempts, o.subscriber_revision AS sub_rev, "
                "v.config_json AS cfg FROM outbox o "
                "JOIN events e ON e.event_id=o.event_id "
                "JOIN subscriber_versions v ON v.subscriber_id=o.subscriber_id "
                "AND v.subscriber_revision=o.subscriber_revision "
                "WHERE o.subscriber_id=? AND ((o.state='pending' AND o.next_at<=?) "
                "OR (o.state='leased' AND o.lease_until<?)) "
                "ORDER BY e.sequence LIMIT ?",
                (subscriber_id, occurred_ms, occurred_ms, limit)).fetchall()
            claims = [self._claim_row(r, subscriber_id, lease_token, lease_until_ms)
                      for r in rows]
            self._conn.execute("COMMIT")
        except Exception:
            self._conn.execute("ROLLBACK")
            raise
        return claims

    def _claim_row(self, r, subscriber_id, lease_token, lease_until_ms):
        self._conn.execute(
            "UPDATE outbox SET state='leased', lease_token=?, lease_until=? "
            "WHERE event_id=? AND subscriber_id=?",
            (lease_token, lease_until_ms, r["event_id"], subscriber_id))
        return DeliveryClaim(
            event=DomainEvent(
                event_id=r["event_id"], sequence=r["sequence"], kind=r["kind"],
                schema_version=r["schema_version"], job_id=r["job_id"],
                job_version=r["job_version"], occurred_at_ms=r["occurred_at"],
                payload=json.loads(r["payload_json"])),
            subscriber_id=subscriber_id, subscriber_revision=r["sub_rev"],
            delivery_key=f"{r['event_id']}:{subscriber_id}",
            attempts=r["attempts"], lease_token=lease_token,
            config=json.loads(r["cfg"]))

    def finish_delivery(self, event_id, subscriber_id, lease_token, state,
                        error_code, next_at_ms, occurred_ms):
        del occurred_ms  # transitions are token-checked; caller supplies times
        if state == "delivered":
            sql = ("UPDATE outbox SET state='delivered', lease_token=NULL, "
                   "lease_until=NULL WHERE event_id=? AND subscriber_id=? "
                   "AND lease_token=? AND state='leased'")
            params = (event_id, subscriber_id, lease_token)
        elif state == "dead":
            sql = ("UPDATE outbox SET state='dead', attempts=attempts+1, "
                   "lease_token=NULL, lease_until=NULL, last_error_code=? "
                   "WHERE event_id=? AND subscriber_id=? AND lease_token=? "
                   "AND state='leased'")
            params = (error_code, event_id, subscriber_id, lease_token)
        else:  # retry -> pending with backoff time supplied by caller
            sql = ("UPDATE outbox SET state='pending', attempts=attempts+1, "
                   "next_at=?, lease_token=NULL, lease_until=NULL, "
                   "last_error_code=? WHERE event_id=? AND subscriber_id=? "
                   "AND lease_token=? AND state='leased'")
            params = (next_at_ms or 0, error_code, event_id, subscriber_id,
                      lease_token)
        return self._conn.execute(sql, params).rowcount == 1
