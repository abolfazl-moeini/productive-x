"""Chrome Native Messaging host: stdin/stdout frames <-> daemon Unix IPC.

stdout carries frames only; diagnostics go to stderr, redacted.
"""
from __future__ import annotations

import socket
import sys

from ..core.redaction import redact_text
from .framing import FrameError, read_frame_eof_ok, write_frame
from .osplatform import LocalOSPlatform

_ALLOWED_OPS = {"hello", "decision.batch", "job.submit", "job.status",
                "dashboard.open"}


def _error_frame(request_id, code: str, message: str, retryable: bool = False):
    return {"v": 1, "request_id": request_id,
            "error": {"code": code, "retryable": retryable,
                      "safe_message": message,
                      "correlation_id": request_id or "native-host"}}


def _proxy(payload: dict, socket_path: str) -> dict:
    request_id = payload.get("request_id")
    if payload.get("v") != 1 or payload.get("op") not in _ALLOWED_OPS:
        return _error_frame(request_id, "invalid_request",
                            "unsupported native messaging request")
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(30)
            sock.connect(socket_path)
            stream = sock.makefile("rwb")
            write_frame(stream, payload)
            response = read_frame_eof_ok(stream)
            stream.close()
    except (OSError, FrameError) as exc:
        print(f"pxx-host: daemon unavailable: {redact_text(str(exc))}",
              file=sys.stderr)
        return _error_frame(request_id, "unavailable", "daemon unavailable",
                            retryable=True)
    if not isinstance(response, dict):
        return _error_frame(request_id, "unavailable", "daemon unavailable",
                            retryable=True)
    return response


def serve(stdin=None, stdout=None, socket_path: str | None = None) -> int:
    stdin = stdin or sys.stdin.buffer
    stdout = stdout or sys.stdout.buffer
    if socket_path is None:
        resolved = LocalOSPlatform().open_local_transport()
        if not resolved.is_ok:
            print("pxx-host: unsupported platform", file=sys.stderr)
            return 2
        socket_path = resolved.value
    while True:
        try:
            payload = read_frame_eof_ok(stdin)
        except FrameError as exc:
            print(f"pxx-host: {redact_text(str(exc))}", file=sys.stderr)
            return 2
        if payload is None:
            return 0
        if not isinstance(payload, dict):
            write_frame(stdout, _error_frame(None, "invalid_request",
                                             "frame must be an object"))
            continue
        write_frame(stdout, _proxy(payload, socket_path))


def main() -> None:
    raise SystemExit(serve())
