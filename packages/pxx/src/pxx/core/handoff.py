"""Dashboard open handoffs: single-use, 30s TTL, origin/principal scoped."""
from __future__ import annotations

import re
import secrets
import threading
from collections import deque
from datetime import datetime, timedelta
from typing import Callable

from .errors import ErrorCode, Result

_JOB_ID = re.compile(r"^[A-Za-z0-9\-]{1,64}$")
_ALLOWED_ROLES = {"extension", "cli", "notification"}
TTL_S = 30
RATE_LIMIT = 10
RATE_WINDOW_S = 60


class DashboardLaunchService:
    def __init__(self, *, origin: str, enabled: bool,
                 job_owner: Callable[[str], str | None]):
        self.origin = origin
        self.enabled = enabled
        self._job_owner = job_owner
        self._tokens: dict[str, dict] = {}
        self._mints: dict[str, deque] = {}
        self._lock = threading.Lock()

    def _rate_ok(self, principal: str, now: datetime) -> bool:
        dq = self._mints.setdefault(principal, deque())
        cutoff = now - timedelta(seconds=RATE_WINDOW_S)
        while dq and dq[0] <= cutoff:
            dq.popleft()
        if len(dq) >= RATE_LIMIT:
            return False
        dq.append(now)
        return True

    def request_open(self, *, principal_id: str, caller_role: str,
                     job_id: str | None, now: datetime) -> Result[dict]:
        if not self.enabled:
            return Result.err(ErrorCode.UNAVAILABLE, "dashboard is not enabled")
        if caller_role not in _ALLOWED_ROLES:
            return Result.err(ErrorCode.PERMISSION_DENIED,
                              "caller role may not mint handoffs")
        route = "/"
        if job_id is not None:
            if not _JOB_ID.match(job_id):
                return Result.err(ErrorCode.INVALID_REQUEST, "invalid job_id")
            if self._job_owner(job_id) != principal_id:
                return Result.err(ErrorCode.PERMISSION_DENIED, "job access denied")
            route = f"/jobs/{job_id}"
        with self._lock:
            if not self._rate_ok(principal_id, now):
                return Result.err(ErrorCode.UNAVAILABLE, "handoff rate limit")
            token = secrets.token_urlsafe(32)
            self._tokens[token] = {
                "principal_id": principal_id, "origin": self.origin,
                "route": route, "job_id": job_id,
                "expires_at": now + timedelta(seconds=TTL_S)}
        return Result.ok({"origin": self.origin, "route": route, "handoff": token})

    def consume(self, token: str, *, principal_id: str, origin: str,
                now: datetime) -> Result[dict]:
        with self._lock:
            record = self._tokens.pop(token, None)
        if record is None:
            return Result.err(ErrorCode.EXPIRED, "handoff invalid, used or expired")
        if record["expires_at"] <= now:
            return Result.err(ErrorCode.EXPIRED, "handoff expired")
        if record["principal_id"] != principal_id or record["origin"] != origin:
            return Result.err(ErrorCode.PERMISSION_DENIED, "handoff scope mismatch")
        return Result.ok(record)
