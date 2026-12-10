"""markdown_export subscriber: anchored, atomic, idempotent per delivery key."""
from __future__ import annotations

import os
from pathlib import Path

from ..core.contracts import CapabilityReport, DomainEvent
from ..core.errors import ErrorCode, Result


class MarkdownExportSubscriber:
    def __init__(self, config: dict | None = None):
        self._config = config or {}
        self._root = Path(self._config.get("output_dir", "exports")).expanduser()

    def capabilities(self) -> Result[CapabilityReport]:
        return Result.ok(CapabilityReport(
            component_id="markdown_export", adapter="markdown_export", revision="1",
            capabilities={"dedupe": True}))

    def health(self) -> Result[CapabilityReport]:
        return self.capabilities()

    def _anchored(self, job_id: str) -> Path | None:
        if not job_id or "/" in job_id or ".." in job_id:
            return None
        root = self._root.resolve()
        target = (root / f"{job_id}.md").resolve()
        if root not in target.parents:
            return None
        return target

    def deliver(self, event: DomainEvent, delivery_key: str) -> Result[dict]:
        target = self._anchored(event.job_id)
        if target is None:
            return Result.err(ErrorCode.INVALID_REQUEST, "unsafe export path")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            os.chmod(target.parent, 0o700)
            title = str(event.payload.get("title", ""))[:120]
            body = (f"# Job {event.job_id}\n\n"
                    f"- status: {event.payload.get('status', '')}\n"
                    f"- event: {event.kind}\n"
                    + (f"- title: {title}\n" if title else "")
                    + f"- delivery_key: {delivery_key}\n\n"
                    f"{title}\n")
            tmp = target.with_suffix(".tmp")
            tmp.write_text(body, encoding="utf-8")
            os.replace(tmp, target)
        except OSError as exc:
            return Result.err(ErrorCode.UNAVAILABLE, f"export failed: {exc}",
                              retryable=True)
        return Result.ok({"delivered": True, "path": str(target)})
