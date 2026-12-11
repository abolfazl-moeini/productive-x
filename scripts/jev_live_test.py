"""Live Jev-vs-rules test harness (not part of CI): feeds real extracted
tweets + human labels through the shipped JevEngine adapter and the
rules-only core, and prints a confusion-style report.

Usage:
  uv sync --extra dev --extra jev
  uv run python scripts/jev_live_test.py <tweets.json> <labels.json>

tweets.json: [{"id": "...", "text": "..."}]
labels.json: {"<tweet id>": "playbook.action" | "none"}
Private timeline data stays outside the repo; only aggregates are reported.
"""
import json
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages" / "pxx" / "src"))

SCENARIOS = [
    ("ocr.evaluation", "evaluate"),
    ("model.release", "save"),
    ("oss.tool", "triage"),
    ("security.alert", "alert"),
]
DESCRIPTIONS = {
    "ocr.evaluation": "Announces or releases a new OCR model or OCR tool that the user would want to download and benchmark/test for their business needs.",
    "model.release": "Announces, releases, compares or recommends a new AI/LLM model, model weights or a model benchmark result the user would want to save and try.",
    "oss.tool": "Announces or launches a new open-source developer tool, framework, coding agent or software product release the user would want to inspect.",
    "security.alert": "Reports a security vulnerability, emergency patch, exploit, or security research finding the user should know about.",
}
RULES = {
    "ocr.evaluation": ["OCR", "ocr"],
    "model.release": ["model", "Model", "LLM", "DeepSeek", "Qwen", "Gemini", "Muse"],
    "oss.tool": ["open source", "Open Source", "Introducing", "is out"],
    "security.alert": ["vulnerabilit", "patch", "exploit", "security",
                       "آسیب‌پذیری", "حمله", "امنیتی"],
}


def _playbooks():
    from pxx.core.profiles import PlaybookProfile

    playbooks = {}
    for pb_id, words in RULES.items():
        playbooks[pb_id] = PlaybookProfile(
            schema_version=1, id=pb_id, revision=1, priority=0,
            description=DESCRIPTIONS[pb_id],
            match={"any": [{"field": "text", "op": "contains", "value": w}
                           for w in words]},
            actions={a: {"runner": "r", "input_schema": {"type": "object"},
                         "limits": {"timeout_s": 1, "max_output_bytes": 1}}
                     for pb, a in SCENARIOS if pb == pb_id})
    return playbooks


def _items(tweets):
    from pxx.core.contracts import SourceItem

    now = datetime.now(timezone.utc)
    return [SourceItem(schema_version=1, source_id="x.builtin", source_revision=1,
                       item_id=t["id"], revision=1, observed_at=now,
                       text=t["text"], links=[f"https://x.com/i/status/{t['id']}"],
                       relations=[], attributes={}) for t in tweets]


def _candidates():
    from pxx.core.contracts import Candidate

    return [Candidate(playbook_id=pb, action_id=act, playbook_revision=1)
            for pb, act in SCENARIOS]


def _run_engines(items, candidates, playbooks):
    import jev_style

    from jev_style import JevStyle

    from pxx.adapters.jev_engine import JevEngine
    from pxx.core.contracts import DecisionRequest
    from pxx.core.decision import rules_decide

    t0 = time.time()
    model = JevStyle.from_pretrained(
        "chaoliangUNSW/Jev-Style-0.8B-Decision-v3-MLX", precision="8bit")
    load_s = time.time() - t0
    engine = JevEngine({}, model_loader=lambda r, p: (model, jev_style.noul),
                       playbooks=playbooks)
    request = DecisionRequest(request_id=str(uuid.uuid4()), items=items,
                              candidates=candidates)
    t0 = time.time()
    jev = engine.decide_batch(request)
    jev_s = time.time() - t0
    assert jev.is_ok, jev.error
    rules = rules_decide(items, candidates, playbooks, request.request_id)
    return load_s, jev.value.results, rules.results, jev_s


def _key(outcome):
    if outcome.outcome_kind != "matched":
        return "none"
    return f"{outcome.candidate.playbook_id}.{outcome.candidate.action_id}"


def _report(items, labels, jev_results, rules_results, load_s, jev_s):
    jev_ok = rules_ok = 0
    print(f"model loaded in {load_s:.1f}s")
    print(f"{'tweet':<22} {'expected':<18} {'jev':<18} {'rules':<18}")
    for item, j_out, r_out in zip(items, jev_results, rules_results):
        expected = labels.get(item.item_id, "none")
        jk, rk = _key(j_out), _key(r_out)
        jev_ok += jk == expected
        rules_ok += rk == expected
        print(f"{item.item_id:<22} {expected:<18} {jk:<18} {rk:<18} "
              f"{'' if jk == expected else '*'}")
    n = len(items)
    print(f"jev: {jev_ok}/{n} = {jev_ok / n:.0%}  rules: {rules_ok}/{n} = {rules_ok / n:.0%}"
          f"  jev_batch_s={jev_s:.1f}")


def main():
    tweets = json.loads(Path(sys.argv[1]).read_text())
    labels = json.loads(Path(sys.argv[2]).read_text())
    items = _items(tweets)
    load_s, jev_results, rules_results, jev_s = _run_engines(
        items, _candidates(), _playbooks())
    _report(items, labels, jev_results, rules_results, load_s, jev_s)


if __name__ == "__main__":
    main()
