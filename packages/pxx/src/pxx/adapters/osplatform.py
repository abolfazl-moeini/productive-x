"""macOS/Linux OS adapter: platformdirs paths, Native Host registration,
private Unix socket directory, isolation workspaces, notifications."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from platformdirs import user_cache_dir, user_config_dir, user_data_dir, user_log_dir, user_runtime_dir

from ..core.errors import ErrorCode, Result
from ..core.redaction import redact_text
from ..ports.osplatform import DirectorySet, HostRegistration

HOST_NAME = "com.productive_x.host"
_EXT_ID = re.compile(r"^[a-p]{32}$")
_BROWSERS = {
    ("darwin", "chrome"): "Library/Application Support/Google/Chrome/NativeMessagingHosts",
    ("darwin", "chromium"): "Library/Application Support/Chromium/NativeMessagingHosts",
    ("linux", "chrome"): ".config/google-chrome/NativeMessagingHosts",
    ("linux", "chromium"): ".config/chromium/NativeMessagingHosts",
}


def _private(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


class LocalOSPlatform:
    def __init__(self, app_name: str = "productive-x", home: Path | None = None):
        self._app = app_name
        self._home = home or Path.home()

    def directories(self) -> DirectorySet:
        runtime_base = user_runtime_dir(self._app) if hasattr(os, "environ") else ""
        runtime = Path(runtime_base) if runtime_base else Path(user_cache_dir(self._app)) / "runtime"
        return DirectorySet(
            config_dir=user_config_dir(self._app),
            data_dir=user_data_dir(self._app),
            cache_dir=user_cache_dir(self._app),
            log_dir=user_log_dir(self._app),
            runtime_dir=str(runtime))

    def _host_file(self, browser: str) -> Path | None:
        rel = _BROWSERS.get((sys.platform, browser))
        return (self._home / rel / f"{HOST_NAME}.json") if rel else None

    def register_native_host(self, browser, extension_id, host_path, dry_run=False):
        if sys.platform not in ("darwin",) and not sys.platform.startswith("linux"):
            return Result.err(ErrorCode.UNSUPPORTED_PLATFORM,
                              "native host registration unsupported on this platform")
        if not _EXT_ID.match(extension_id or ""):
            return Result.err(ErrorCode.INVALID_REQUEST, "invalid extension id")
        target = self._host_file(browser)
        if target is None:
            return Result.err(ErrorCode.UNSUPPORTED_PLATFORM,
                              f"unknown browser family: {browser}")
        content = {
            "name": HOST_NAME,
            "description": "Productive-X native messaging host",
            "path": host_path,
            "type": "stdio",
            "allowed_origins": [f"chrome-extension://{extension_id}/"],
        }
        if dry_run:
            return Result.ok(HostRegistration(path=str(target), content=content,
                                               owned=True))
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, target)
        return Result.ok(HostRegistration(path=str(target), content=content,
                                           owned=True))

    def unregister_native_host(self, browser):
        target = self._host_file(browser)
        if target is None:
            return Result.err(ErrorCode.UNSUPPORTED_PLATFORM, "unknown browser")
        if not target.exists():
            return Result.ok(False)
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return Result.err(ErrorCode.PERMISSION_DENIED,
                              "refusing to remove unowned registration")
        if data.get("name") != HOST_NAME:
            return Result.err(ErrorCode.PERMISSION_DENIED,
                              "refusing to remove another application's registration")
        target.unlink()
        return Result.ok(True)

    def open_local_transport(self) -> Result[str]:
        if sys.platform == "win32" or sys.platform.startswith("win"):
            return Result.err(ErrorCode.UNSUPPORTED_PLATFORM,
                              "Windows transport is a later milestone")
        runtime = _private(Path(self.directories().runtime_dir))
        sock_dir = _private(runtime / "pxx")
        return Result.ok(str(sock_dir / "daemon.sock"))

    def service(self) -> dict:
        return {"mode": "foreground", "supported": True,
                "background": False, "platform": sys.platform}

    def prepare_isolation(self, job_id: str) -> Result[str]:
        if not re.match(r"^[A-Za-z0-9\-]{1,64}$", job_id or ""):
            return Result.err(ErrorCode.INVALID_REQUEST, "invalid job id")
        base = _private(Path(self.directories().data_dir) / "workspaces")
        ws = _private(base / job_id)
        return Result.ok(str(ws))

    def notify(self, title: str, body: str) -> Result[bool]:
        title, body = redact_text(title)[:120], redact_text(body)[:300]
        try:
            if sys.platform == "darwin" and shutil.which("osascript"):
                script = ("on run argv\n display notification (item 2 of argv) "
                          "with title (item 1 of argv)\nend run")
                proc = subprocess.run(["osascript", "-e", script, title, body],
                                      shell=False, capture_output=True, timeout=5)
            elif sys.platform.startswith("linux") and shutil.which("notify-send"):
                proc = subprocess.run(["notify-send", title, body], shell=False,
                                      capture_output=True, timeout=5)
            else:
                return Result.err(ErrorCode.UNAVAILABLE, "no notification backend")
        except (OSError, subprocess.TimeoutExpired) as exc:
            return Result.err(ErrorCode.UNAVAILABLE, f"notify failed: {exc}")
        if proc.returncode != 0:
            return Result.err(ErrorCode.UNAVAILABLE, "notify backend failed")
        return Result.ok(True)
