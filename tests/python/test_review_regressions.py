"""Review regression scenarios R1-R5 (dom source, URL guard, redaction,
runner env refs, serve-loop resilience). Each test names its defect."""
import pytest

from pxx.adapters.dom_source import DomSelectorsSource
from pxx.core.profiles import SourceProfile

PROFILE = SourceProfile(
    schema_version=1, id="reader.custom", revision=3, adapter="dom.selectors",
    enabled=True, origins=["https://reader.example.org"],
    path_prefixes=["/news/"], capture="manual",
    selectors={"item": "article[data-id]",
               "item_key": {"attribute": "data-id"},
               "text": {"selector": "h2", "value": "text"},
               "link": {"selector": "h2 a", "value": "href"}})


@pytest.mark.fast
def test_r1_dom_source_normalizes_with_bound_profile():
    """R1: daemon-side dom.selectors failed for every profile-bound item."""
    out = DomSelectorsSource(PROFILE).normalize({
        "source_id": "reader.custom", "source_revision": 3, "item_id": "story-7",
        "revision": 1, "observed_at": "2026-01-01T00:00:00Z",
        "text": "Headline", "links": ["https://reader.example.org/news/7"],
        "attributes": {},
    })
    assert out.is_ok, out.error
    assert out.value.item_id == "story-7"


@pytest.mark.fast
def test_r1_dom_source_rejects_stale_revision_and_unsafe_key():
    src = DomSelectorsSource(PROFILE)
    stale = src.normalize({"source_id": "reader.custom", "source_revision": 2,
                           "item_id": "x", "revision": 1, "text": "t",
                           "links": [], "attributes": {}})
    assert not stale.is_ok
    unsafe = SourceProfile(**{**PROFILE.model_dump(),
                              "selectors": {"item": "a", "item_key":
                                            {"attribute": "value"}}})
    bad = DomSelectorsSource(unsafe).normalize({
        "source_id": "reader.custom", "source_revision": 3, "item_id": "x",
        "revision": 1, "text": "t", "links": [], "attributes": {}})
    assert not bad.is_ok


@pytest.mark.security
def test_r2_urlguard_ipv6_roundtrip_and_nonpublic_rejected():
    """R2: global IPv6 URLs were rebuilt without brackets (invalid URL)."""
    from pxx.core.urlguard import canonical_https_url
    out = canonical_https_url("https://[2606:4700:4700::1111]/a?b=c")
    assert out.is_ok, out.error
    assert out.value.url == "https://[2606:4700:4700::1111]/a?b=c"
    assert out.value.host == "2606:4700:4700::1111"
    for raw in ["https://[::1]/x", "https://[fe80::1]/x"]:
        assert not canonical_https_url(raw).is_ok, raw


@pytest.mark.security
def test_r3_redaction_covers_handoff_and_compound_keys_without_false_positives():
    """R3: 'handoff' key missed; compound keys missed; sk- matched 'task-'."""
    from pxx.core.redaction import redact, redact_text
    out = redact({"handoff": "t1", "session_token": "t2",
                  "api-key": "t3", "title": "hello"})
    assert out["handoff"] == "***" and out["session_token"] == "***"
    assert out["api-key"] == "***" and out["title"] == "hello"
    assert redact_text("task-abcdefgh id") == "task-abcdefgh id"
    assert "***" in redact_text("key sk-Abc123456789")


@pytest.mark.security
def test_r4_runner_env_ref_resolves_mapped_env_key(tmp_path, monkeypatch):
    """R4: env refs checked the alias instead of the resolved env key."""
    from pxx.adapters.process_runner import ProcessRunner
    script = tmp_path / "echo_env.py"
    script.write_text(
        "import os, sys\n"
        "value = os.environ.get('PXX_RV_X')\n"
        "print(value)\n"
        "sys.exit(0 if value == 'resolved-value' else 3)\n"
    )
    monkeypatch.setenv("PXX_RV_X", "resolved-value")
    plan = _runner_plan(tmp_path, script, secret_ref=True)
    runner = ProcessRunner(env_refs={"pxx-alias": "PXX_RV_X"})
    plan = plan.model_copy(update={"secret_refs": ["env:pxx-alias"]})
    handle = runner.start(plan, attempt_id="attempt-env")
    assert handle.is_ok, handle.error
    result = runner.poll(handle.value)
    assert result.is_ok and result.value.status == "succeeded"
    assert "resolved-value" not in (result.value.stdout_redacted or "")


def _runner_plan(tmp_path, script, **over):
    import sys
    import uuid
    from datetime import datetime, timezone
    from pxx.core.contracts import ExecutionPlan
    return ExecutionPlan(
        schema_version=1, job_id=str(uuid.uuid4()), proposal_id=str(uuid.uuid4()),
        principal_id="local-user", source_id="reader.custom", item_id="i1",
        item_revision=1, source_revision=1, playbook_id="knowledge.save",
        action_id="save", playbook_revision=1, runner_id="local.python",
        runner_revision=1, executable=sys.executable, argv=["-I", str(script)],
        stdin_mode="json", workspace=str(tmp_path / "ws"), input={"title": "T"},
        input_digest="0" * 64, observation_digest="0" * 64,
        limits={"timeout_s": 10, "max_output_bytes": 16384},
        capabilities={"workspace": "isolated", "network": "none"},
        secret_refs=[], policy_version=1, plan_hash="0" * 64,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))


@pytest.mark.fast
def test_r5_serve_loop_survives_transient_service_error(monkeypatch):
    """R5: one failed run_once/dispatch crashed the whole foreground daemon."""
    import pxx.cli_runtime as rt

    class _Stop(BaseException):
        pass

    class FakeService:
        def __init__(self):
            self.runs = 0

        def run_once(self, principal_id="local-user"):
            self.runs += 1
            if self.runs == 1:
                raise RuntimeError("transient store error")
            if self.runs >= 3:
                raise _Stop  # escape the infinite loop; not caught by the guard
            return None

        def dispatch_once(self):
            return None

    class FakeSystem:
        service = FakeService()

        class config:
            class base:
                principal_id = "local-user"

    slept = []
    monkeypatch.setattr(rt.time, "sleep", lambda s: slept.append(s))
    system = FakeSystem()
    with pytest.raises(_Stop):
        rt._serve_loop(system)
    assert system.service.runs == 3 and len(slept) >= 2
