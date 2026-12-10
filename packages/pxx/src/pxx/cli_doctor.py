"""pxx doctor command."""
from __future__ import annotations

import json
import socket
import sys
import uuid
from pathlib import Path

from . import __version__
from .adapters.config import load_config
from .adapters.framing import read_frame_eof_ok, write_frame
from .adapters.osplatform import LocalOSPlatform
from .adapters.registries import Registry, discover_entry_point_names
from .adapters.store_sqlite import SqliteStore
from .cli_common import _default_config_dir, _emit, _host_executable



def _check(cid, status, code, message, required=False):
    return {"id": cid, "status": status, "code": code,
            "message": message, "required": required}


def cmd_doctor(args) -> int:
    config_dir = args.config_dir or _default_config_dir()
    platform = LocalOSPlatform()
    checks = []
    loaded = load_config(config_dir)
    if not loaded.is_ok:
        checks.append(_check("config", "fail", loaded.error.code,
                             loaded.error.safe_message, required=True))
        return _finish_doctor(checks, args)
    cfg = loaded.value
    checks.append(_check("config", "ok", "ok", f"config loaded from {config_dir}",
                         required=True))
    checks.append(_check("platform", "ok", "ok",
                         f"{sys.platform} foreground supported", required=True))
    checks.append(_doctor_db(platform, checks))
    checks.append(_doctor_profiles(config_dir))
    checks.append(_doctor_registration(platform, cfg))
    checks.append(_doctor_handshake(platform))
    checks.append(_check("entry_points", "ok", "ok",
                         json.dumps(discover_entry_point_names())))
    return _finish_doctor(checks, args)


def _doctor_db(platform, checks):
    db = Path(platform.directories().data_dir) / "productive-x.db"
    if not db.exists():
        return _check("sqlite", "fail", "not_initialized",
                      "database missing; run pxx init", required=True)
    store = SqliteStore(str(db))
    ok = store._conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    store.close()
    return _check("sqlite", "ok" if ok else "fail",
                  "ok" if ok else "integrity_failed",
                  "sqlite integrity ok" if ok else "sqlite integrity failed",
                  required=True)


def _doctor_profiles(config_dir):
    registry = Registry()
    result = registry.reload(config_dir)
    if not result.is_ok:
        return _check("profiles", "fail", "config_error",
                      result.error.safe_message, required=True)
    return _check("profiles", "ok", "ok",
                  f"{len(result.value.playbooks)} playbook(s), "
                  f"{len(result.value.sources)} source(s)", required=True)


def _doctor_registration(platform, cfg):
    ext_id = cfg.base.browser.extension_id
    if not ext_id:
        return _check("registration", "unavailable", "not_configured",
                      "no browser extension id configured")
    preview = platform.register_native_host(cfg.base.browser.family, ext_id,
                                            _host_executable(), dry_run=True)
    if not preview.is_ok:
        return _check("registration", "fail", preview.error.code,
                      preview.error.safe_message, required=True)
    exists = Path(preview.value.path).exists()
    return _check("registration", "ok" if exists else "fail",
                  "ok" if exists else "missing",
                  preview.value.path, required=exists is False)


def _doctor_handshake(platform):
    sock_path = platform.open_local_transport()
    if not sock_path.is_ok or not Path(sock_path.value).exists():
        return _check("handshake", "unavailable", "daemon_not_running",
                      "daemon socket not present (start with pxx serve)")
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(3)
            sock.connect(sock_path.value)
            stream = sock.makefile("rwb")
            write_frame(stream, {"v": 1, "request_id": str(uuid.uuid4()),
                                 "op": "hello", "body": {}})
            response = read_frame_eof_ok(stream)
            stream.close()
        if isinstance(response, dict) and "result" in response:
            return _check("handshake", "ok", "ok", "daemon hello ok")
    except (OSError, Exception):
        pass
    return _check("handshake", "fail", "handshake_failed",
                  "daemon handshake failed", required=True)


def _finish_doctor(checks, args) -> int:
    required_failed = [c for c in checks if c["required"] and c["status"] != "ok"]
    payload = {"ok": not required_failed, "checks": checks,
               "version": __version__}
    if args.json:
        _emit(payload)
    else:
        _emit(payload)
    return 0 if not required_failed else 1

