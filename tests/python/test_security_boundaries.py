"""F4-security approval integrity, F4/F5 process & dashboard boundaries."""
import pytest

from conftest import make_playbook


@pytest.mark.security
def test_f4_security_plan_hash_tamper_detected():
    from datetime import datetime, timedelta, timezone
    import uuid
    from pxx.core.contracts import Proposal
    from pxx.core.planning import build_plan, verify_plan_hash
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    p = Proposal(proposal_id=str(uuid.uuid4()), principal_id="local-user",
                 source_id="reader.custom", source_revision=1, item_id="i1",
                 item_revision=1, playbook_id="knowledge.save", action_id="save",
                 playbook_revision=1, input={"title": "T"},
                 created_at=now, expires_at=now + timedelta(hours=1))
    plan = build_plan(job_id=str(uuid.uuid4()), proposal=p, principal_id="local-user",
                      runner_id="local.python", runner_revision=1,
                      executable="/usr/bin/python3", argv=["-I", "save.py"],
                      workspace="/tmp/ws", timeout_s=20, max_output_bytes=1024,
                      capabilities={"workspace": "isolated", "network": "none"},
                      secret_refs=[], policy_version=1, created_at=now)
    assert verify_plan_hash(plan)
    tampered = plan.model_copy(update={"argv": ["/bin/sh", "-c", "echo pwned"]})
    assert not verify_plan_hash(tampered)


@pytest.mark.security
def test_f4_security_process_runner_no_shell_interpolation(tmp_path):
    import sys
    from pxx.adapters.process_runner import ProcessRunner
    from pxx.core.contracts import ExecutionPlan
    from datetime import datetime, timezone
    import uuid
    script = tmp_path / "echo_stdin.py"
    script.write_text(
        "import sys,json; d=json.load(sys.stdin); print('got:'+d['title'])\n")
    plan = ExecutionPlan(
        schema_version=1, job_id=str(uuid.uuid4()), proposal_id=str(uuid.uuid4()),
        principal_id="local-user", source_id="reader.custom", item_id="i1",
        item_revision=1, source_revision=1, playbook_id="knowledge.save",
        action_id="save", playbook_revision=1, runner_id="local.python",
        runner_revision=1, executable=sys.executable, argv=["-I", str(script)],
        stdin_mode="json", workspace=str(tmp_path / "ws"),
        input={"title": "$(touch PWNED) `id` ; rm -rf /"},
        input_digest="0" * 64, observation_digest="0" * 64,
        limits={"timeout_s": 10, "max_output_bytes": 4096},
        capabilities={"workspace": "isolated", "network": "none"},
        secret_refs=[], policy_version=1, plan_hash="0" * 64,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    (tmp_path / "ws").mkdir()
    runner = ProcessRunner()
    handle = runner.start(plan, attempt_id=str(uuid.uuid4()))
    assert handle.is_ok, handle.error
    result = runner.poll(handle.value, timeout_s=10)
    assert result.is_ok and result.value.status == "succeeded", result
    assert "$(touch PWNED)" in result.value.stdout_redacted
    assert not (tmp_path / "ws" / "PWNED").exists()


@pytest.mark.security
def test_f4_security_model_cannot_emit_commands():
    # Rules engine only returns offered candidates; unknown candidate -> abstain/error.
    from pxx.adapters.rules_engine import RulesOnlyEngine
    eng = RulesOnlyEngine()
    caps = eng.capabilities()
    assert caps.is_ok and caps.value.capabilities.get("engine") == "rules-only"
    with pytest.raises(Exception):
        make_playbook(match={"all": [{"field": "text", "op": "shell", "value": "id"}]})
