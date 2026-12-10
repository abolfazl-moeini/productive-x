"""Rules-only decision engine adapter (default, no model/network)."""
from __future__ import annotations

from ..core.contracts import CapabilityReport, DecisionRequest, DecisionResult
from ..core.decision import rules_decide
from ..core.errors import Result


class RulesOnlyEngine:
    def __init__(self, playbooks=None):
        self._playbooks = playbooks or {}

    def set_playbooks(self, playbooks) -> None:
        self._playbooks = playbooks

    def capabilities(self) -> Result[CapabilityReport]:
        return Result.ok(CapabilityReport(
            component_id="rules-only", adapter="rules-only", revision="1",
            healthy=True, capabilities={"engine": "rules-only", "models": False}))

    def decide_batch(self, request: DecisionRequest) -> Result[DecisionResult]:
        return Result.ok(rules_decide(request.items, request.candidates,
                                      self._playbooks, request.request_id))

    def health(self) -> Result[CapabilityReport]:
        return self.capabilities()

    def unload(self) -> Result[bool]:
        return Result.ok(True)
