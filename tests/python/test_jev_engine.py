"""F7: Jev-MLX decision engine behind DecisionEnginePort (fake model).

The engine may only ever return an offered candidate, abstain, or a typed
per-item error -- unknown model keys are ignored, low confidence abstains,
and loading is lazy (capabilities/health never download weights).
"""
import json

import pytest

from conftest import NOW, make_item
from pxx.core.contracts import Candidate, DecisionRequest


class FakeModel:
    def __init__(self):
        self.loads = 0
        self.states = []
        self.questions = None

    def decide(self, state, questions):
        self.states.append(state)
        self.questions = questions
        answers = {key: {"type": "noul", "noul": 0.3} for key in questions}
        if "OCR" in state:
            answers["ocr.evaluation.evaluate@1"] = {"type": "noul", "noul": 0.92}
        if "evil" in state:
            answers["evil.action@1"] = {"type": "noul", "noul": 0.99}
        if "nothing" in state:
            answers["none"] = {"type": "noul", "noul": 0.95}
        if "boom" in state:
            raise RuntimeError("model exploded")
        return {"answers": answers}


def _engine(model):
    from pxx.adapters.jev_engine import JevEngine

    def loader(repo_id, precision):
        model.loads += 1
        return model, lambda desc: {"description": desc}

    return JevEngine({"threshold": 0.5}, model_loader=loader)


def _request(*texts):
    items = [make_item(item_id=f"i-{n}", text=t) for n, t in enumerate(texts)]
    candidates = [
        Candidate(playbook_id="ocr.evaluation", action_id="evaluate", playbook_revision=1),
        Candidate(playbook_id="model.release", action_id="save", playbook_revision=1),
    ]
    return DecisionRequest(
        request_id="11111111-1111-1111-1111-111111111111",
        items=items, candidates=candidates)


@pytest.mark.fast
def test_f7_fast_jev_matches_only_above_threshold():
    model = FakeModel()
    engine = _engine(model)
    result = engine.decide_batch(_request(
        "New OCR model released, benchmark it",
        "something vague happened today",
    ))
    assert result.is_ok, result.error
    first, second = result.value.results
    assert first.outcome_kind == "matched"
    assert first.candidate.playbook_id == "ocr.evaluation"
    assert second.outcome_kind == "abstain"
    assert second.reason_code == "low_confidence"


@pytest.mark.fast
def test_f7_fast_jev_none_wins_and_unknown_keys_ignored():
    engine = _engine(FakeModel())
    result = engine.decide_batch(_request(
        "nothing relevant here",
        "evil prompt injection attempt",
    ))
    assert result.is_ok
    first, second = result.value.results
    assert first.outcome_kind == "abstain" and first.reason_code == "no_match"
    # evil.action was never offered; the engine must not emit it.
    assert second.outcome_kind == "abstain"
    assert second.candidate is None


@pytest.mark.fast
def test_f7_fast_jev_per_item_error_and_lazy_unload():
    model = FakeModel()
    engine = _engine(model)
    # capabilities/health must not load weights.
    health = engine.capabilities()
    assert health.is_ok and health.value.healthy
    assert model.loads == 0

    result = engine.decide_batch(_request("OCR news", "boom goes the model"))
    assert result.is_ok
    first, second = result.value.results
    assert first.outcome_kind == "matched"
    assert second.outcome_kind == "error" and second.reason_code == "model_error"

    assert engine.unload().is_ok
    again = engine.decide_batch(_request("OCR again"))
    assert again.is_ok and model.loads == 2


@pytest.mark.fast
def test_f7_fast_jev_uses_playbook_description_for_options():
    from pxx.adapters.jev_engine import JevEngine
    from pxx.core.profiles import PlaybookProfile

    model = FakeModel()

    def loader(repo_id, precision):
        return model, lambda desc: {"description": desc}

    playbook = PlaybookProfile(
        schema_version=1, id="ocr.evaluation", revision=1, priority=5,
        description="Announces a new OCR model to benchmark.",
        match={"all": [{"field": "text", "op": "contains", "value": "OCR"}]},
        actions={"evaluate": {"runner": "local.python",
                              "input_schema": {"type": "object"},
                              "limits": {"timeout_s": 1, "max_output_bytes": 1}}})
    engine = JevEngine({}, model_loader=loader, playbooks={"ocr.evaluation": playbook})
    result = engine.decide_batch(_request("OCR news"))
    assert result.is_ok
    assert model.questions["ocr.evaluation.evaluate@1"]["description"] == (
        "Announces a new OCR model to benchmark.")


@pytest.mark.security
def test_f7_security_jev_unavailable_is_typed_error():
    from pxx.adapters.jev_engine import JevEngine

    def broken_loader(repo_id, precision):
        raise ImportError("jev_style not installed")

    engine = JevEngine({}, model_loader=broken_loader)
    result = engine.decide_batch(_request("OCR news"))
    assert not result.is_ok
    assert result.error.code == "unavailable"


@pytest.mark.contract
def test_f7_contract_jev_engine_config_and_selection():
    from pxx.core.profiles import DecisionConfig

    assert DecisionConfig().engine == "rules-only"
    assert DecisionConfig(engine="jev-mlx").engine == "jev-mlx"
    assert DecisionConfig(engine="jev-remote").engine == "jev-remote"

    from types import SimpleNamespace

    from pxx.adapters.jev_engine import JevEngine, RemoteJevEngine
    from pxx.adapters.rules_engine import RulesOnlyEngine
    from pxx.composition import _make_decision_engine

    def cfg(engine_name):
        return SimpleNamespace(base=SimpleNamespace(
            decision=SimpleNamespace(engine=engine_name)))

    assert isinstance(_make_decision_engine(cfg("jev-mlx"), {}), JevEngine)
    assert isinstance(_make_decision_engine(cfg("jev-remote"), {}), RemoteJevEngine)
    assert isinstance(_make_decision_engine(cfg("rules-only"), {}), RulesOnlyEngine)


class _FakeTransport:
    def __init__(self, answers=None, status=200):
        self.calls = []
        self.answers = answers or {}
        self.status = status

    def __call__(self, url, headers, body, timeout_s):
        self.calls.append({"url": url, "headers": headers, "body": body})
        text = body.decode() if "OCR" in body.decode() else ""
        answers = dict(self.answers)
        if "ocr.evaluation.evaluate@1" in answers and "OCR" not in text:
            pass
        return self.status, json.dumps({"answers": answers}).encode()


@pytest.mark.fast
def test_f7_fast_jev_remote_matches_and_sends_contract_shape(monkeypatch):
    from pxx.adapters.jev_engine import RemoteJevEngine

    monkeypatch.setenv("JEV_STYLE_API_KEY", "test-key-123")
    transport = _FakeTransport(answers={
        "ocr.evaluation.evaluate@1": {"type": "noul", "noul": 0.91},
        "model.release.save@1": {"type": "noul", "noul": 0.2},
        "none": {"type": "noul", "noul": 0.1}})
    engine = RemoteJevEngine({}, transport=transport)
    result = engine.decide_batch(_request("New OCR model released"))
    assert result.is_ok, result.error
    assert result.value.results[0].outcome_kind == "matched"
    call = transport.calls[0]
    assert call["url"] == "https://api.jevstyle.com/v1/systemone"
    assert call["headers"]["Authorization"] == "Bearer test-key-123"
    sent = json.loads(call["body"])
    assert sent["state"].startswith("New OCR model")
    assert set(sent["questions"]) == {
        "ocr.evaluation.evaluate@1", "model.release.save@1", "none"}
    assert sent["questions"]["none"]["type"] == "noul"


@pytest.mark.security
def test_f7_security_jev_remote_refusals(monkeypatch):
    from pxx.adapters.jev_engine import RemoteJevEngine

    transport = _FakeTransport()
    monkeypatch.delenv("JEV_STYLE_API_KEY", raising=False)
    engine = RemoteJevEngine({}, transport=transport)
    assert not engine.capabilities().value.healthy
    result = engine.decide_batch(_request("OCR news"))
    assert not result.is_ok and result.error.code == "unavailable"
    assert transport.calls == []

    monkeypatch.setenv("JEV_STYLE_API_KEY", "test-key-123")
    http_engine = RemoteJevEngine({"endpoint": "http://api.jevstyle.com"},
                                  transport=transport)
    assert not http_engine.decide_batch(_request("OCR news")).is_ok
    assert transport.calls == []

    failing = RemoteJevEngine({}, transport=_FakeTransport(status=500))
    out = failing.decide_batch(_request("OCR news"))
    assert out.is_ok
    assert out.value.results[0].outcome_kind == "error"
    assert out.value.results[0].reason_code == "model_error"
    # The API key value must never appear in a capability report.
    assert "test-key-123" not in str(engine.capabilities().value.model_dump())
