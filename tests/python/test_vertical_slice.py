"""F4 vertical slice (CLI path, no browser): capture->propose->submit->approve->run->markdown."""
import sys

import pytest

from conftest import CANDIDATE, NOW, make_item, make_playbook

from pxx.adapters.markdown_export import MarkdownExportSubscriber
from pxx.adapters.process_runner import ProcessRunner
from pxx.adapters.rules_engine import RulesOnlyEngine
from pxx.adapters.store_sqlite import SqliteStore
from pxx.core.contracts import JobSubmit
from pxx.core.service import ApplicationService


class FakeClock:
    def now(self):
        return NOW


def _service(tmp_path, store):
    script = tmp_path / "save.py"
    script.write_text(
        "import sys,json; d=json.load(sys.stdin); "
        "open('note.md','w').write('# '+d['title']+'\\n\\n'+d.get('text',''))\n")
    playbook = make_playbook(enabled=True)
    runner_profile = {
        "enabled": True, "adapter": "process", "executable": sys.executable,
        "argv": ["-I", str(script)], "workspace": str(tmp_path / "ws"),
        "timeout_s": 10, "isolation": "sandbox", "network": "none", "revision": 1,
        "stdin": "json",
    }
    store.register_subscribers([("local-md", "1", {"output_dir": str(tmp_path / "out")})])
    return ApplicationService(
        store=store, read_store=store, outbox_store=store,
        decision_engine=RulesOnlyEngine(playbooks={"knowledge.save": playbook}),
        playbooks={"knowledge.save": playbook},
        runner_resolver=lambda rid: runner_profile,
        runner_factory=lambda plan, profile: ProcessRunner(),
        subscriber_resolver=lambda sid, rev: MarkdownExportSubscriber({"output_dir": str(tmp_path / "out")}),
        clock=FakeClock())


@pytest.mark.contract
@pytest.mark.e2e
def test_f4_e2e_cli_vertical_slice(tmp_path):
    store = SqliteStore(str(tmp_path / "db.sqlite3"))
    svc = _service(tmp_path, store)
    item = make_item()
    props = svc.ingest_and_decide([item], [CANDIDATE], principal_id="local-user")
    assert props.is_ok and len(props.value) == 1, props.error
    proposal = props.value[0]
    sub = JobSubmit(proposal_id=proposal.proposal_id,
                    idempotency_key="slice-key-0001", input={"title": "Quarterly report is out"})
    job = svc.submit_job("local-user", sub)
    assert job.is_ok, job.error
    assert job.value.status == "needs_input"
    appr = svc.approve_job("local-user", job.value.job_id)
    assert appr.is_ok, appr.error
    ran = svc.run_once()
    assert ran.is_ok and ran.value is not None, ran.error
    assert ran.value.status == "completed", ran.value
    done = svc.dispatch_once()
    assert done.is_ok
    md = tmp_path / "out" / f"{job.value.job_id}.md"
    assert md.exists() and "Quarterly report" in md.read_text()
    store.close()
    # Restart: persisted job readable, no double run of completed job.
    store2 = SqliteStore(str(tmp_path / "db.sqlite3"))
    again = store2.get_job(job.value.job_id, "local-user")
    assert again.status == "completed"
    store2.close()


@pytest.mark.contract
def test_f4_contract_browser_capture_can_propose_without_candidate_list(tmp_path):
    store = SqliteStore(str(tmp_path / "db.sqlite3"))
    service = _service(tmp_path, store)
    result = service.ingest_and_decide([make_item()], [], "local-user")
    assert result.is_ok and len(result.value) == 1
    assert result.value[0].action_id == "save"
    store.close()


@pytest.mark.security
def test_f4_security_runner_revision_change_blocks_approved_job(tmp_path):
    store = SqliteStore(str(tmp_path / "db.sqlite3"))
    service = _service(tmp_path, store)
    proposal = service.ingest_and_decide([make_item()], [], "local-user").value[0]
    request = JobSubmit(proposal_id=proposal.proposal_id,
                        idempotency_key="changed-runner-0001", input={})
    job = service.submit_job("local-user", request).value
    assert service.approve_job("local-user", job.job_id).is_ok
    resolve = service.runner_resolver
    service.runner_resolver = lambda runner_id: {**resolve(runner_id), "revision": 2}
    result = service.run_once()
    assert result.is_ok and result.value.status == "failed"
    assert not (tmp_path / "ws" / "note.md").exists()
    store.close()


@pytest.mark.contract
def test_f4_contract_submit_replay_survives_proposal_expiry(tmp_path):
    from datetime import timedelta

    store = SqliteStore(str(tmp_path / "db.sqlite3"))
    service = _service(tmp_path, store)
    proposal = service.ingest_and_decide([make_item()], [], "local-user").value[0]
    submit = JobSubmit(proposal_id=proposal.proposal_id,
                       idempotency_key="expired-replay-0001", input={})
    first = service.submit_job("local-user", submit)
    assert first.is_ok
    service.clock = type("LaterClock", (), {"now": lambda self: NOW + timedelta(hours=2)})()
    retry = service.submit_job("local-user", submit)
    assert retry.is_ok and retry.value.job_id == first.value.job_id
    store.close()
