"""Job state machine (pure)."""
from __future__ import annotations

TRANSITIONS: dict[str, frozenset[str]] = {
    "needs_input": frozenset({"queued", "cancelled"}),
    "queued": frozenset({"running", "needs_input", "cancelled"}),
    "running": frozenset({"cancel_requested", "needs_review",
                          "completed", "failed", "cancelled"}),
    "cancel_requested": frozenset({"cancelled", "completed", "failed", "needs_review"}),
    "needs_review": frozenset({"cancelled"}),
    "completed": frozenset(),
    "failed": frozenset(),
    "cancelled": frozenset(),
}

RESULT_STATUS = {
    "succeeded": "completed",
    "failed": "failed",
    "cancelled": "cancelled",
    "unknown": "needs_review",
}


def can_transition(source: str, target: str) -> bool:
    return target in TRANSITIONS.get(source, frozenset())
