"""Daemon Unix-socket IPC server (authenticated local peer, framed JSON)."""
from __future__ import annotations

import os
import socketserver
import sys

from ..core.contracts import (
    DecisionRequest,
    HelloResult,
    JobSubmit,
    RequestEnvelope,
)
from ..core.errors import ErrorCode
from ..core.redaction import redact_text
from .framing import FrameError, read_frame_eof_ok, write_frame
from .peercred import peer_is_owner

MAX_REQUESTS_PER_CONN = 1000


def _err(request_id, code, message, retryable=False):
    return {"v": 1, "request_id": request_id,
            "error": {"code": code, "retryable": retryable,
                      "safe_message": redact_text(message)[:300],
                      "correlation_id": str(request_id or "ipc")}}


def _ok(request_id, result: dict):
    return {"v": 1, "request_id": request_id, "result": result}


class _Handler(socketserver.StreamRequestHandler):
    def finish(self) -> None:
        try:
            super().finish()
        finally:
            self.server.close_connection()

    def handle(self):
        if not peer_is_owner(self.request):
            print("pxx-ipc: rejected unverified peer", file=sys.stderr)
            return
        for _ in range(MAX_REQUESTS_PER_CONN):
            try:
                payload = read_frame_eof_ok(self.rfile)
            except FrameError as exc:
                print(f"pxx-ipc: {redact_text(str(exc))}", file=sys.stderr)
                return
            if payload is None:
                return
            try:
                write_frame(self.wfile, self.server.dispatch(payload))
            except (FrameError, OSError):
                return


class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, path, service, launches, principal_id, version, close_connection):
        self.service = service
        self.launches = launches
        self.principal_id = principal_id
        self.version = version
        self.close_connection = close_connection
        super().__init__(path, _Handler)
        os.chmod(path, 0o600)  # owner-only endpoint inside the 0700 dir

    def dispatch(self, payload) -> dict:
        if not isinstance(payload, dict):
            return _err(None, ErrorCode.INVALID_REQUEST, "frame must be an object")
        request_id = payload.get("request_id")
        try:
            envelope = RequestEnvelope.model_validate(payload)
        except Exception as exc:
            return _err(request_id, ErrorCode.INVALID_REQUEST,
                        f"invalid envelope: {exc}")
        op, body = envelope.op, envelope.body
        try:
            handler = getattr(self, f"_op_{op.replace('.', '_')}", None)
            if handler is None:
                return _err(request_id, ErrorCode.INVALID_REQUEST,
                            f"unknown op: {op}")
            result = handler(body)
        except Exception as exc:  # boundary guard; typed errors preferred
            print(f"pxx-ipc: op {op} failed: {redact_text(str(exc))}",
                  file=sys.stderr)
            return _err(request_id, ErrorCode.UNAVAILABLE, "internal error",
                        retryable=True)
        if not result.is_ok:
            err = result.error
            return _err(request_id, err.code, err.safe_message, err.retryable)
        return _ok(request_id, result.value)

    # -- ops -------------------------------------------------------------
    def _op_hello(self, body):
        from ..core.errors import Result
        origin = self.launches.origin if self.launches.enabled else None
        return Result.ok(HelloResult(
            server_version=self.version, principal_id=self.principal_id,
            dashboard_origin=origin).model_dump(mode="json"))

    def _op_decision_batch(self, body):
        from ..core.errors import Result
        try:
            request = DecisionRequest.model_validate(body.get("request", {}))
        except Exception as exc:
            return Result.err(ErrorCode.INVALID_REQUEST,
                              f"invalid decision request: {exc}")
        candidates = request.candidates
        decided = self.service.ingest_and_decide(request.items, candidates,
                                                 self.principal_id)
        if not decided.is_ok:
            return decided
        return Result.ok({"request_id": request.request_id,
                          "proposals": [p.model_dump(mode="json")
                                        for p in decided.value]})

    def _op_job_submit(self, body):
        from ..core.errors import Result
        try:
            submit = JobSubmit.model_validate(body.get("submit", {}))
        except Exception as exc:
            return Result.err(ErrorCode.INVALID_REQUEST,
                              f"invalid job submit: {exc}")
        job = self.service.submit_job(self.principal_id, submit)
        if not job.is_ok:
            return job
        return Result.ok(job.value.model_dump(mode="json"))

    def _op_job_status(self, body):
        from ..core.errors import Result
        job = self.service.get_job(str(body.get("job_id", "")), self.principal_id)
        if job is None:
            return Result.err(ErrorCode.NOT_FOUND, "job not found")
        return Result.ok(job.model_dump(mode="json"))

    def _op_dashboard_open(self, body):
        job_id = body.get("job_id")
        return self.launches.request_open(
            principal_id=self.principal_id, caller_role="extension",
            job_id=job_id if isinstance(job_id, str) else None,
            now=self.service.clock.now())


def build_ipc_server(socket_path: str, service, launches, principal_id: str,
                     version: str, close_connection=lambda: None) -> _Server:
    return _Server(socket_path, service, launches, principal_id, version, close_connection)
