"""pxx serve / dashboard commands."""
from __future__ import annotations

import errno
import socket
import stat
import sys
import threading
import time
import uuid
import webbrowser
from pathlib import Path

from . import __version__
from .adapters.dashboard_server import build_dashboard_server
from .adapters.framing import read_frame_eof_ok, write_frame
from .adapters.ipc_server import build_ipc_server
from .adapters.osplatform import LocalOSPlatform
from .cli_common import _default_config_dir, _emit, _fail
from .core.redaction import redact_text
from .composition import build_system, ensure_private_runtime



def _start_dashboard(system):
    if not system.config.base.dashboard.enabled:
        return None
    dashboard, port = build_dashboard_server(
        system.store, system.launches, "127.0.0.1",
        system.config.base.dashboard.port, clock=lambda: system.clock.now(),
        principal=system.config.base.principal_id, service=system.service)
    system.launches.origin = f"http://127.0.0.1:{port}"
    threading.Thread(target=dashboard.serve_forever, daemon=True).start()
    print(f"pxx: dashboard on http://127.0.0.1:{port}", file=sys.stderr)
    return dashboard


def _serve_loop(system) -> None:
    principal = system.config.base.principal_id
    while True:
        try:
            system.service.run_once(principal)
            system.service.dispatch_once()
        except Exception as exc:  # keep the foreground daemon alive
            print(f"pxx: serve loop retry after: {redact_text(str(exc))}",
                  file=sys.stderr)
        time.sleep(0.2)


def cmd_serve(args) -> int:
    from .core.errors import ErrorCode, Result

    config_dir = args.config_dir or _default_config_dir()
    platform = LocalOSPlatform()
    ensure_private_runtime(platform)
    sock = platform.open_local_transport()
    if not sock.is_ok:
        return _fail(sock)
    sock_path = Path(sock.value)
    try:
        return _serve_at(sock_path, config_dir)
    except OSError:
        return _fail(Result.err(ErrorCode.UNAVAILABLE,
                                "could not start daemon on the local socket"))


def _serve_at(sock_path, config_dir) -> int:
    import fcntl

    from .core.errors import ErrorCode, Result

    with sock_path.with_suffix(".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return _fail(Result.err(ErrorCode.CONFLICT, "daemon is already running"))
        if not _remove_stale_socket(sock_path):
            return _fail(Result.err(ErrorCode.CONFLICT, "local socket is in use"))
        return _run_daemon(sock_path, config_dir)


def _remove_stale_socket(path) -> bool:
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return True
    if not stat.S_ISSOCK(mode):
        return False
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
        probe.settimeout(1)
        try:
            probe.connect(str(path))
        except OSError as exc:
            if exc.errno != errno.ECONNREFUSED:
                return False
        else:
            return False
    path.unlink()
    return True


def _run_daemon(sock_path, config_dir) -> int:
    built = build_system(config_dir)
    if not built.is_ok:
        return _fail(built)
    system = built.value
    try:
        dashboard = _start_dashboard(system)
    except OSError:
        from .core.errors import ErrorCode, Result

        system.store.close()
        return _fail(Result.err(
            ErrorCode.CONFLICT,
            "dashboard port is already in use; change dashboard.port in config.yaml"))
    ipc = None
    try:
        ipc = build_ipc_server(str(sock_path), system.service, system.launches,
                               system.config.base.principal_id, __version__,
                               close_connection=system.store.close_thread)
        threading.Thread(target=ipc.serve_forever, daemon=True).start()
        print(f"pxx: serving (config={config_dir})", file=sys.stderr)
        _serve_loop(system)
    except KeyboardInterrupt:
        pass
    finally:
        if ipc is not None:
            ipc.shutdown()
            ipc.server_close()
            sock_path.unlink(missing_ok=True)
        if dashboard is not None:
            dashboard.shutdown()
            dashboard.server_close()
        system.store.close()
    return 0


def _ipc_request(platform, op: str, body: dict) -> dict:
    sock_path = platform.open_local_transport()
    if not sock_path.is_ok:
        return {"error": {"code": "unsupported_platform",
                          "safe_message": sock_path.error.safe_message}}
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(10)
            sock.connect(sock_path.value)
            stream = sock.makefile("rwb")
            write_frame(stream, {"v": 1, "request_id": str(uuid.uuid4()),
                                 "op": op, "body": body})
            response = read_frame_eof_ok(stream)
            stream.close()
    except OSError:
        return {"error": {"code": "unavailable",
                          "safe_message": "daemon unavailable"}}
    return response if isinstance(response, dict) else {
        "error": {"code": "unavailable", "safe_message": "daemon unavailable"}}


def cmd_dashboard(args) -> int:
    config_dir = args.config_dir or _default_config_dir()
    if args.dashboard_cmd == "enable":
        return _dashboard_enable(Path(config_dir))
    platform = LocalOSPlatform()
    body = {"job_id": args.job_id} if args.job_id else {}
    response = _ipc_request(platform, "dashboard.open", body)
    if "error" in response:
        err = response["error"]
        hint = ("enable with `pxx dashboard enable` then start `pxx serve`"
                if err["code"] == "unavailable" else "")
        _emit({"ok": False, "error": err, "hint": hint})
        return 1
    result = response.get("result") or {}
    origin, route = result.get("origin", ""), result.get("route", "/")
    if not (origin.startswith("http://127.0.0.1:") and route.startswith("/")
            and "//" not in route and "\\" not in route):
        _emit({"ok": False, "error": {"code": "invalid_request",
               "safe_message": "daemon returned untrusted dashboard target"}})
        return 1
    url = f"{origin}{route}#handoff={result.get('handoff', '')}"
    if args.print_url:
        print(url)
    else:
        webbrowser.open(url)
        _emit({"ok": True, "opened": True})
    return 0


def _dashboard_enable(config_dir: Path) -> int:
    import yaml
    from .adapters.yamlstrict import load_yaml_strict
    path = config_dir / "config.yaml"
    if not path.exists():
        _emit({"ok": False, "error": {"code": "not_found",
               "safe_message": "run pxx init first"}})
        return 1
    data = load_yaml_strict(path.read_text(encoding="utf-8"))
    data.setdefault("dashboard", {})["enabled"] = True
    tmp = path.with_suffix(".yaml.tmp")
    tmp.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    import os
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    _emit({"ok": True, "enabled": True,
           "note": "restart pxx serve to start the listener"})
    return 0

