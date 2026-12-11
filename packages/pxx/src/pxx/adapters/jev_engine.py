"""Jev-Style MLX decision engine (phase 7, plan section 6 optional engines).

Wraps the local `jev-style[mlx]` 8-bit decision model behind
DecisionEnginePort. The model only scores the offered candidates (plus an
explicit "none"); this adapter returns `matched` only for the top offered
candidate at/above threshold, otherwise abstains, and maps per-item model
failures to typed errors. Loading is lazy: health/capabilities never
download weights, and unload() drops the model (gpu concurrency stays 1
because a single shared instance is loaded on demand).
"""
from __future__ import annotations

import gc
import importlib.util

from ..core.contracts import (
    CapabilityReport,
    DecisionRequest,
    DecisionResult,
    DecisionResultItem,
    SourceItem,
)
from ..core.errors import ErrorCode, Result

DEFAULT_REPO = "chaoliangUNSW/Jev-Style-0.8B-Decision-v3-MLX"
_NONE_DESC = "Promotional, personal, entertainment, or unrelated to any registered action."


def _default_loader(repo_id, precision):
    from jev_style import JevStyle, noul

    return JevStyle.from_pretrained(repo_id, precision=precision), noul


class JevEngine:
    def __init__(self, config: dict | None = None, model_loader=None, playbooks=None):
        self._config = config or {}
        self._loader = model_loader or _default_loader
        self._injected = model_loader is not None
        self._playbooks = playbooks or {}
        self._model = None
        self._noul = None

    def capabilities(self) -> Result[CapabilityReport]:
        healthy = (self._model is not None or self._injected
                   or importlib.util.find_spec("jev_style") is not None)
        return Result.ok(CapabilityReport(
            component_id="jev-mlx", adapter="jev-mlx", revision="1",
            healthy=healthy,
            capabilities={"engine": "jev-mlx", "models": True,
                          "precision": self._config.get("precision", "8bit"),
                          "repo": self._config.get("repo_id", DEFAULT_REPO)}))

    def health(self) -> Result[CapabilityReport]:
        return self.capabilities()

    def unload(self) -> Result[bool]:
        self._model = None
        self._noul = None
        gc.collect()
        try:
            import mlx.core as mx

            mx.clear_cache()
        except Exception:  # mlx is optional; unload already dropped our ref
            pass
        return Result.ok(True)

    def decide_batch(self, request: DecisionRequest) -> Result[DecisionResult]:
        try:
            self._ensure_model()
        except Exception:
            return Result.err(ErrorCode.UNAVAILABLE, "jev model unavailable")
        results = [self._decide_item(item, request) for item in request.items]
        return Result.ok(DecisionResult(request_id=request.request_id, results=results))

    # -- internals ---------------------------------------------------------
    def _ensure_model(self):
        if self._model is None:
            repo = self._config.get("repo_id", DEFAULT_REPO)
            precision = self._config.get("precision", "8bit")
            self._model, self._noul = self._loader(repo, precision)

    def _decide_item(self, item: SourceItem, request: DecisionRequest) -> DecisionResultItem:
        base = dict(source_id=item.source_id, item_id=item.item_id,
                    revision=item.revision)
        try:
            probs = self._probabilities(item, request)
        except Exception:
            return DecisionResultItem(outcome_kind="error",
                                      reason_code="model_error", **base)
        best_key, best_prob, candidates = probs
        threshold = float(self._config.get("threshold", 0.5))
        if best_key == "none":
            return DecisionResultItem(outcome_kind="abstain",
                                      reason_code="no_match", **base)
        if best_prob < threshold or best_key not in candidates:
            return DecisionResultItem(outcome_kind="abstain",
                                      reason_code="low_confidence", **base)
        return DecisionResultItem(outcome_kind="matched", candidate=candidates[best_key],
                                  reason_code="matched", **base)

    def _describe(self, cand) -> str:
        playbook = self._playbooks.get(cand.playbook_id)
        if playbook is not None and playbook.description:
            return playbook.description
        return (f"Posts for registered action {cand.playbook_id}.{cand.action_id} "
                "that should be proposed to the user.")

    def _probabilities(self, item, request):
        candidates = {}
        options = {}
        for cand in request.candidates:
            key = f"{cand.playbook_id}.{cand.action_id}@{cand.playbook_revision}"
            candidates[key] = cand
            options[key] = self._noul(self._describe(cand))
        options["none"] = self._noul(_NONE_DESC)
        state = (item.text + " " + " ".join(item.links))[:4000]
        result = self._model.decide(state, options)
        answers = result.get("answers") if isinstance(result, dict) else None
        if not isinstance(answers, dict):
            raise ValueError("malformed jev result")
        best_key, best_prob = "none", -1.0
        for key, value in answers.items():
            if key not in candidates and key != "none":
                continue  # never emit unoffered candidates
            prob = _prob(value)
            if prob is not None and prob > best_prob:
                best_key, best_prob = key, prob
        return best_key, max(best_prob, 0.0), candidates


def _prob(value):
    raw = value.get("noul") if isinstance(value, dict) else value
    try:
        prob = float(raw)
    except (TypeError, ValueError):
        return None
    return prob if 0.0 <= prob <= 1.0 else None
