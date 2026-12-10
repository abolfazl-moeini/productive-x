"""desktop_notify subscriber (capability-gated, plain status in v0.1).

Notification actions are only advertised when the OS backend supports
trusted callbacks; v0.1 backends report action_callback=False and send a
plain status notification via fixed argv (no interpolated scripts).
"""
from __future__ import annotations

import shutil
import subprocess
import sys

from ..core.contracts import CapabilityReport, DomainEvent
from ..core.errors import ErrorCode, Result
from ..core.redaction import redact_text

_OSASCRIPT = ("on run argv\n"
              "  display notification (item 2 of argv) with title (item 1 of argv)\n"
              "end run")


class DesktopNotifySubscriber:
    def __init__(self, config: dict | None = None):
        self._config = config or {}

    def _backend(self) -> str | None:
        if sys.platform == "darwin" and shutil.which("osascript"):
            return "osascript"
        if sys.platform.startswith("linux") and shutil.which("notify-send"):
            return "notify-send"
        return None

    def capabilities(self) -> Result[CapabilityReport]:
        return Result.ok(CapabilityReport(
            component_id="desktop_notify", adapter="desktop_notify", revision="1",
            healthy=self._backend() is not None,
            capabilities={"action_callback": False,
                          "backend": self._backend() or "none"}))

    def health(self) -> Result[CapabilityReport]:
        return self.capabilities()

    def deliver(self, event: DomainEvent, delivery_key: str) -> Result[dict]:
        del delivery_key
        backend = self._backend()
        if backend is None:
            return Result.err(ErrorCode.UNAVAILABLE, "no notification backend",
                              retryable=False)
        title = "Productive-X"
        body = redact_text(f"{event.kind} for job {event.job_id}")[:200]
        try:
            if backend == "osascript":
                argv = ["osascript", "-e", _OSASCRIPT, title, body]
            else:
                argv = ["notify-send", title, body]
            proc = subprocess.run(argv, shell=False, capture_output=True,
                                  timeout=5, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return Result.err(ErrorCode.UNAVAILABLE, f"notify failed: {exc}",
                              retryable=True)
        if proc.returncode != 0:
            return Result.err(ErrorCode.UNAVAILABLE, "notify backend failed",
                              retryable=True)
        return Result.ok({"delivered": True, "backend": backend})
