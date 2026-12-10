"""Daemon-side dom.selectors normalization.

The browser collector extracts bounded fields; the daemon re-validates every
bound and the active source revision here before anything becomes a SourceItem.
"""
from __future__ import annotations

from datetime import datetime, timezone

from ..core.contracts import CapabilityReport, SourceItem
from ..core.errors import ErrorCode, Result
from ..core.profiles import SourceProfile

_UNSAFE_ATTRS = {"value", "password", "checked", "selected"}
_MAX_TEXT = 20000
_MAX_LINKS = 20


class DomSelectorsSource:
    def __init__(self, profile: SourceProfile | None = None):
        self._profile = profile

    def describe(self) -> Result[CapabilityReport]:
        return Result.ok(CapabilityReport(
            component_id="dom.selectors", adapter="dom.selectors", revision="1",
            capabilities={"capture": "manual"}))

    def health(self) -> Result[CapabilityReport]:
        return self.describe()

    def normalize(self, raw: dict) -> Result[SourceItem]:
        try:
            item = self._normalize(raw)
        except Exception as exc:  # boundary: validation failures become values
            return Result.err(ErrorCode.INVALID_REQUEST, f"invalid source item: {exc}")
        return Result.ok(item)

    def _normalize(self, raw: dict) -> SourceItem:
        if self._profile is not None:
            if raw.get("source_revision") != self._profile.revision:
                raise ValueError("stale source revision")
            allowed_attrs = {"href", "src", "alt", "title", "data-id", "id"}
            fields = self._profile.selectors
            for spec in (fields.text, fields.link):
                if spec and spec.value not in ("text",) and \
                        spec.value not in allowed_attrs:
                    raise ValueError(f"unsafe selector value: {spec.value}")
            if fields.item_key.attribute in _UNSAFE_ATTRS:
                raise ValueError("unsafe item_key attribute")
        text = str(raw.get("text", ""))[:_MAX_TEXT]
        links = [str(x) for x in (raw.get("links") or [])][: _MAX_LINKS]
        observed = raw.get("observed_at")
        if isinstance(observed, str):
            observed = datetime.fromisoformat(observed.replace("Z", "+00:00"))
        if not isinstance(observed, datetime):
            observed = datetime.now(timezone.utc)
        return SourceItem(
            schema_version=1, source_id=str(raw["source_id"]),
            source_revision=int(raw.get("source_revision", 1)),
            item_id=str(raw["item_id"]), revision=int(raw.get("revision", 1)),
            observed_at=observed, text=text, links=links,
            relations=raw.get("relations") or [],
            attributes=dict(raw.get("attributes") or {}))
