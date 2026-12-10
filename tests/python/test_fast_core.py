"""F0-fast paths, F1-fast matcher/tie-break/abstain/bounds, state machine."""
import pytest

from conftest import CANDIDATE, make_item, make_playbook

from pxx.core.canonical import canonical_json, sha256_hex
from pxx.core.decision import rules_decide
from pxx.core.errors import Result
from pxx.core.state import can_transition
from pxx.ports.osplatform import DirectorySet


@pytest.mark.fast
def test_f0_fast_fake_directories_no_personal_paths():
    ds = DirectorySet(config_dir="/tmp/pxx-test/config", data_dir="/tmp/pxx-test/data",
                      cache_dir="/tmp/pxx-test/cache", log_dir="/tmp/pxx-test/log",
                      runtime_dir="/tmp/pxx-test/runtime")
    assert "/tmp/pxx-test" in ds.config_dir and "~" not in ds.config_dir


@pytest.mark.fast
def test_f1_fast_canonical_json_is_key_order_independent():
    assert canonical_json({"b": 1, "a": [True, None]}) == canonical_json({"a": [True, None], "b": 1})
    assert sha256_hex({"a": 1}) == sha256_hex({"a": 1})
    assert sha256_hex({"a": 1}) != sha256_hex({"a": 2})


@pytest.mark.fast
def test_f1_fast_matcher_tie_break_priority_then_id():
    from pxx.core.contracts import Candidate as C
    item = make_item()
    low = make_playbook(id="aaa.low", priority=1)
    high = make_playbook(id="zzz.high", priority=99)
    cands = [C(playbook_id="aaa.low", action_id="save", playbook_revision=1),
             C(playbook_id="zzz.high", action_id="save", playbook_revision=1)]
    res = rules_decide([item], cands, {"aaa.low": low, "zzz.high": high})
    assert res.results[0].outcome_kind == "matched"
    assert res.results[0].candidate.playbook_id == "zzz.high"


@pytest.mark.fast
def test_f1_fast_abstain_when_no_match():
    item = make_item(links=["https://other.example.net/x"])
    res = rules_decide([item], [CANDIDATE], {"knowledge.save": make_playbook()})
    assert res.results[0].outcome_kind == "abstain"
    assert res.results[0].reason_code == "no_match"


@pytest.mark.fast
def test_f1_fast_result_values():
    ok = Result.ok(3)
    err = Result.err("invalid_request", "bad", retryable=False)
    assert ok.is_ok and ok.value == 3
    assert not err.is_ok and err.error.code == "invalid_request" and not err.error.retryable


@pytest.mark.fast
def test_f4_fast_state_transitions():
    assert can_transition("needs_input", "queued")
    assert can_transition("queued", "running")
    assert can_transition("running", "cancel_requested")
    assert can_transition("cancel_requested", "cancelled")
    assert can_transition("running", "needs_review")
    assert not can_transition("completed", "running")
    assert not can_transition("needs_input", "running")
