"""F1-contract namespaces/strict models, F4-contract store/outbox/idempotency."""
import pytest

from conftest import CANDIDATE, make_item

from pxx.adapters.store_sqlite import SqliteStore
from pxx.core.contracts import DecisionRequest, SourceItem
from pxx.core.planning import build_plan


def _proposal(store, item_id="item-1", revision=1):
    from datetime import datetime, timedelta, timezone
    from pxx.core.contracts import Proposal
    import uuid
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    p = Proposal(proposal_id=str(uuid.uuid4()), principal_id="local-user",
                 source_id="reader.custom", source_revision=1, item_id=item_id,
                 item_revision=revision, playbook_id="knowledge.save",
                 action_id="save", playbook_revision=1,
                 input={"title": "Quarterly report is out"},
                 created_at=now, expires_at=now + timedelta(hours=1))
    assert store.put_proposal(p).is_ok
    return p


def _plan(job_id, p, plan_hash_extra=""):
    return build_plan(
        job_id=job_id, proposal=p, principal_id="local-user",
        runner_id="local.python", runner_revision=1,
        executable="/usr/bin/python3", argv=["-I", "save_note.py"],
        workspace="/tmp/ws", timeout_s=20, max_output_bytes=16384,
        capabilities={"workspace": "isolated", "network": "none"},
        secret_refs=[], policy_version=1,
        created_at=p.created_at)


@pytest.mark.contract
def test_f1_contract_two_sources_same_item_id_distinct_namespace():
    store = SqliteStore(":memory:")
    a = make_item(source_id="reader.custom", item_id="same")
    b = make_item(source_id="feed.other", item_id="same")
    assert (a.source_id, a.item_id) != (b.source_id, b.item_id)
    DecisionRequest(request_id="11111111-1111-1111-1111-111111111111",
                    items=[a, b], candidates=[CANDIDATE])
    store.close()


@pytest.mark.contract
def test_f1_contract_strict_models_reject_extra_and_bad_bounds():
    with pytest.raises(Exception):
        SourceItem(schema_version=1, source_id="s", source_revision=1, item_id="i",
                   revision=1, observed_at="2026-01-01T00:00:00Z", text="x",
                   links=[], relations=[], attributes={}, unknown_field=1)
    with pytest.raises(Exception):
        make_item(text="x" * 20001)
    with pytest.raises(Exception):
        make_item(links=["http://example.org/not-https"])


@pytest.mark.contract
def test_f4_contract_submit_idempotency_and_conflict(tmp_path):
    store = SqliteStore(str(tmp_path / "db.sqlite3"))
    p = _proposal(store)
    import uuid as _u
    job_id = str(_u.uuid4())
    plan = _plan(job_id, p)
    from pxx.core.contracts import JobSubmit
    sub = JobSubmit(proposal_id=p.proposal_id, idempotency_key="key-12345678",
                    input={"title": "Quarterly report is out"})
    r1 = store.submit_job("local-user", sub, job_id, plan, active_subscribers=[])
    assert r1.is_ok, r1.error
    r2 = store.submit_job("local-user", sub, job_id, plan, active_subscribers=[])
    assert r2.is_ok and r2.value.job_id == job_id
    sub2 = JobSubmit(proposal_id=p.proposal_id, idempotency_key="key-12345678",
                     input={"title": "Different title"})
    r3 = store.submit_job("local-user", sub2, job_id, plan, active_subscribers=[])
    assert not r3.is_ok and r3.error.code == "conflict"
    store.close()


@pytest.mark.contract
def test_f4_contract_rollback_on_bad_outbox_snapshot(tmp_path):
    store = SqliteStore(str(tmp_path / "db.sqlite3"))
    p = _proposal(store)
    import uuid as _u
    plan = _plan(str(_u.uuid4()), p)
    from pxx.core.contracts import JobSubmit
    sub = JobSubmit(proposal_id=p.proposal_id, idempotency_key="rollback-key-1",
                    input={"title": "T"})
    r = store.submit_job("local-user", sub, plan.job_id, plan,
                         active_subscribers=[("ghost.sub", "9")])
    assert not r.is_ok
    assert store.get_job(plan.job_id, "local-user") is None
    store.close()


@pytest.mark.contract
def test_f4_contract_outbox_rows_and_subscriber_failure_isolation(tmp_path):
    store = SqliteStore(str(tmp_path / "db.sqlite3"))
    store.register_subscribers([("md.sub", "1", {})])
    p = _proposal(store)
    plan = _plan("11111111-1111-1111-1111-111111111111", p)
    from pxx.core.contracts import JobSubmit
    sub = JobSubmit(proposal_id=p.proposal_id, idempotency_key="outbox-key-01",
                    input={"title": "T"})
    r = store.submit_job("local-user", sub, plan.job_id, plan,
                         active_subscribers=[("md.sub", "1")])
    assert r.is_ok, r.error
    rows = store.claim_deliveries("md.sub", 5, lease_token="tok1", lease_until_ms=10**15)
    assert len(rows) == 1 and rows[0].delivery_key.endswith(":md.sub")
    store.finish_delivery(rows[0].event.event_id, "md.sub", "tok1", "dead", "boom", None, 10**15)
    job = store.get_job(plan.job_id, "local-user")
    assert job is not None and job.status == "needs_input"  # subscriber failure != job change
    store.close()
