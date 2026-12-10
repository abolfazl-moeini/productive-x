"""Local dashboard HTTP/SSE server (loopback only, exact Host/Origin)."""
from __future__ import annotations

import json
import re
import secrets
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ..core.redaction import redact

CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; "
       "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")
_MAX_BODY = 64 * 1024
_STATIC = {"app.js": "text/javascript; charset=utf-8",
           "style.css": "text/css; charset=utf-8",
           "index.html": "text/html; charset=utf-8"}


def _static_dir() -> Path:
    try:
        from importlib.resources import files
        candidate = Path(str(files("pxx").joinpath("dashboard_static")))
        if (candidate / "index.html").exists():
            return candidate
    except Exception:
        pass
    return Path(__file__).resolve().parents[5] / "apps" / "dashboard"


class _Handler(BaseHTTPRequestHandler):
    server_version = "ProductiveX/0.1"

    def finish(self) -> None:
        try:
            super().finish()
        finally:
            self.server.app["store"].close_thread()

    # -- helpers ---------------------------------------------------------
    def _send(self, code, body: bytes, content_type="application/json",
              extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code, payload, extra=None):
        self._send(code, json.dumps(redact(payload)).encode(), extra=extra)

    def _host_ok(self) -> bool:
        app = self.server.app
        return self.headers.get("Host") == f"127.0.0.1:{app['port']}"

    def _session(self):
        cookie = self.headers.get("Cookie", "")
        for part in cookie.split(";"):
            part = part.strip()
            if part.startswith("pxx_session="):
                return self.server.app["sessions"].get(part.split("=", 1)[1])
        return None

    def _require_auth(self) -> bool:
        if not self._host_ok():
            self._json(403, {"error": "host_rejected"})
            return False
        if self._session() is None:
            self._json(401, {"error": "unauthenticated"})
            return False
        return True

    def _require_csrf(self) -> bool:
        session = self._session()
        app = self.server.app
        if self.headers.get("Origin") != app["launches"].origin:
            self._json(403, {"error": "origin_rejected"})
            return False
        if self.headers.get("X-CSRF-Token") != session["csrf"]:
            self._json(403, {"error": "csrf_rejected"})
            return False
        return True

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 <= length <= _MAX_BODY:
            raise ValueError("body too large")
        raw = self.rfile.read(length) if length else b"{}"
        payload = json.loads(raw.decode("utf-8")) if raw else {}
        if not isinstance(payload, dict):
            raise ValueError("body must be an object")
        return payload

    def log_message(self, format, *args):  # redacted, minimal
        super().log_message("%s %s", self.command,
                            redact(urlparse(self.path).path)[:120])

    # -- routes ------------------------------------------------------------
    def do_GET(self):
        if not self._host_ok():
            return self._json(403, {"error": "host_rejected"})
        parsed = urlparse(self.path)
        path = parsed.path
        if path.startswith("/api/"):
            self._api_get(path, parsed)
            return
        self._serve_static(path)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if not self._host_ok():
            return self._json(403, {"error": "host_rejected"})
        if path == "/api/bootstrap":
            return self._bootstrap()
        if not self._require_auth():
            return
        if not self._require_csrf():
            return
        self._api_post_mutation(path)

    def _serve_static(self, path):
        name = "index.html"
        if path == "/app.js" or path == "/style.css":
            name = path[1:]
        elif path != "/" and not path.startswith("/jobs/"):
            return self._json(404, {"error": "not_found"})
        target = _static_dir() / name
        if not target.exists():
            return self._json(404, {"error": "static_missing"})
        body = target.read_bytes()
        self._send(200, body, _STATIC.get(name, "application/octet-stream"))

    def _bootstrap(self):
        app = self.server.app
        if self.headers.get("Origin") != app["launches"].origin:
            return self._json(403, {"error": "origin_rejected"})
        try:
            body = self._body()
        except (ValueError, json.JSONDecodeError):
            return self._json(400, {"error": "invalid_request"})
        now = app["clock"]()
        consumed = app["launches"].consume(
            str(body.get("handoff", "")), principal_id=app["principal"],
            origin=app["launches"].origin, now=now)
        if not consumed.is_ok:
            return self._json(401, {"error": consumed.error.code})
        sid = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(24)
        app["sessions"][sid] = {"principal": app["principal"], "csrf": csrf,
                                "created": now}
        cookie = (f"pxx_session={sid}; Path=/; HttpOnly; SameSite=Strict")
        # This response explicitly delivers a freshly issued CSRF token to the
        # authenticated browser session. Generic API payloads remain redacted.
        self._send(200, json.dumps({"ok": True, "csrf_token": csrf}).encode(),
                   extra={"Set-Cookie": cookie})

    def _api_get(self, path, parsed):
        if path == "/api/events":
            return self._events(parsed)
        if not self._require_auth():
            return
        app = self.server.app
        if path == "/api/jobs":
            jobs = app["store"].list_jobs(app["principal"], 100)
            return self._json(200, {"jobs": [j.model_dump(mode="json") for j in jobs]})
        if path.startswith("/api/jobs/"):
            job_id = path[len("/api/jobs/"):]
            job = app["store"].get_job(job_id, app["principal"])
            if job is None:
                return self._json(404, {"error": "not_found"})
            return self._json(200, job.model_dump(mode="json"))
        return self._json(404, {"error": "not_found"})

    def _api_post_mutation(self, path):
        app = self.server.app
        parts = path.strip("/").split("/")
        if len(parts) == 4 and parts[0] == "api" and parts[1] == "jobs":
            job_id, action = parts[2], parts[3]
            service = app.get("service")
            if service is None:
                return self._json(503, {"error": "unavailable"})
            if action == "approve":
                return self._approve(service, app["principal"], job_id)
            elif action == "cancel":
                result = service.cancel_job(app["principal"], job_id)
            else:
                return self._json(404, {"error": "not_found"})
            return self._send_mutation(result)
        return self._json(404, {"error": "not_found"})

    def _approve(self, service, principal, job_id):
        try:
            payload = self._body()
        except ValueError:
            return self._json(400, {"error": "invalid_request"})
        digest = payload.get("plan_hash")
        if set(payload) != {"plan_hash"} or not isinstance(digest, str) \
                or re.fullmatch(r"[a-f0-9]{64}", digest) is None:
            return self._json(400, {"error": "invalid_request"})
        self._send_mutation(service.approve_job(principal, job_id, expected_plan_hash=digest))

    def _send_mutation(self, result):
        if not result.is_ok:
            code = {"not_found": 404, "conflict": 409,
                    "expired": 409}.get(result.error.code, 400)
            return self._json(code, {"error": result.error.code})
        return self._json(200, result.value.model_dump(mode="json"))

    def _events(self, parsed):
        if not self._require_auth():
            return
        app = self.server.app
        try:
            after = int((parse_qs(parsed.query).get("after") or ["0"])[0])
        except ValueError:
            after = 0
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        cursor = after
        try:
            while True:
                events = app["store"].list_events(cursor, 100)
                if not events:
                    if cursor and self._cursor_expired(app, cursor):
                        payload = {"error": "resync_required", "cursor": cursor}
                        self.wfile.write(b"data: " + json.dumps(payload).encode() + b"\n\n")
                        self.wfile.flush()
                        return
                    time.sleep(0.5)
                    continue
                for event in events:
                    payload = event.model_dump(mode="json")
                    self.wfile.write(b"data: " + json.dumps(payload).encode() + b"\n\n")
                    cursor = event.sequence
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            return

    @staticmethod
    def _cursor_expired(app, cursor: int) -> bool:
        # Expired if the next unseen sequence no longer exists but later
        # events do (gap), i.e. smallest available sequence > cursor + 1.
        head = app["store"].list_events(0, 1)
        return bool(head) and head[0].sequence > cursor + 1


def build_dashboard_server(store, launches, host: str, port: int, clock,
                           principal: str = "local-user", service=None):
    if host != "127.0.0.1":
        raise ValueError("dashboard binds to 127.0.0.1 only")
    server = ThreadingHTTPServer((host, port), _Handler)
    server.daemon_threads = True
    actual_port = server.server_address[1]
    server.app = {
        "store": store, "launches": launches, "clock": clock,
        "principal": principal, "service": service, "port": actual_port,
        "sessions": {},
    }
    return server, actual_port
