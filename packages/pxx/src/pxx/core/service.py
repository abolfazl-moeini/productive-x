"""Application orchestration over ports: ingest -> propose -> submit ->
approve -> claim/run -> finish. Holds no IO of its own."""
from __future__ import annotations

import time
import uuid
from datetime import timedelta
from typing import Callable

from .contracts import (
    Candidate,
    DecisionRequest,
    JobSubmit,
    JobView,
    Proposal,
    SourceItem,
    TurnResult,
)
from .errors import ErrorCode, Result
from .input_schema import validate_input
from .planning import build_plan, new_approval, verify_plan_hash

PROPOSAL_TTL_S = 3600


def _now_ms(dt) -> int:
    return int(dt.timestamp() * 1000)


def derived_input(item: SourceItem) -> dict:
    first_line = (item.text.splitlines() or [""])[0]
    return {"title": first_line[:120] or item.item_id,
            "text": item.text[:20000], "links": list(item.links)}


class ApplicationService:
    def __init__(self, *, store, read_store, outbox_store, decision_engine,
                 playbooks: dict, runner_resolver: Callable,
                 runner_factory: Callable | None = None,
                 subscriber_resolver: Callable | None = None,
                 clock, source_revision_of: Callable | None = None,
                 policy_version: int = 1, sleeper=time.sleep):
        self.store = store
        self.read_store = read_store
        self.outbox_store = outbox_store
        self.decision_engine = decision_engine
        self.playbooks = playbooks
        self.runner_resolver = runner_resolver
        self.runner_factory = runner_factory
        self.subscriber_resolver = subscriber_resolver
        self.clock = clock
        self.source_revision_of = source_revision_of
        self.policy_version = policy_version
        self.sleeper = sleeper

    # -- ingest / decide -------------------------------------------------
    def ingest_and_decide(self, items, candidates, principal_id) -> Result[list[Proposal]]:
        enabled = {pid: pb for pid, pb in self.playbooks.items() if pb.enabled}
        if not candidates:
            candidates = [
                Candidate(playbook_id=pb.id, action_id=action_id,
                          playbook_revision=pb.revision)
                for pb in sorted(enabled.values(), key=lambda pb: (-pb.priority, pb.id))
                for action_id in sorted(pb.actions)
            ][:100]
        offered = [c for c in candidates if c.playbook_id in enabled
                   and enabled[c.playbook_id].revision == c.playbook_revision
                   and c.action_id in enabled[c.playbook_id].actions]
        request = DecisionRequest(request_id=str(uuid.uuid4()), items=items,
                                  candidates=offered)
        decided = self.decision_engine.decide_batch(request)
        if not decided.is_ok:
            return decided
        proposals = []
        for item, outcome in zip(items, decided.value.results):
            if outcome.outcome_kind != "matched" or outcome.candidate not in offered:
                continue
            if (outcome.source_id, outcome.item_id, outcome.revision) != (
                item.source_id, item.item_id, item.revision
            ):
                continue
            now = self.clock.now()
            proposal = Proposal(
                proposal_id=str(uuid.uuid4()), principal_id=principal_id,
                source_id=item.source_id, source_revision=item.source_revision,
                item_id=item.item_id, item_revision=item.revision,
                playbook_id=outcome.candidate.playbook_id,
                action_id=outcome.candidate.action_id,
                playbook_revision=outcome.candidate.playbook_revision,
                input=derived_input(item), created_at=now,
                expires_at=now + timedelta(seconds=PROPOSAL_TTL_S))
            if not self.store.put_proposal(proposal).is_ok:
                return Result.err(ErrorCode.UNAVAILABLE, "proposal storage failed")
            proposals.append(proposal)
        return Result.ok(proposals)

    # -- submit ------------------------------------------------------------
    def submit_job(self, principal_id: str, submit: JobSubmit) -> Result[JobView]:
        existing = self.read_store.get_submission(principal_id, submit)
        if not existing.is_ok or existing.value is not None:
            return existing
        proposal = self.store.get_proposal(submit.proposal_id)
        if proposal is None or proposal.principal_id != principal_id:
            return Result.err(ErrorCode.NOT_FOUND, "proposal not found")
        now = self.clock.now()
        if proposal.expires_at <= now:
            return Result.err(ErrorCode.EXPIRED, "proposal expired")
        if self.source_revision_of is not None:
            current = self.source_revision_of(proposal.source_id)
            if current is not None and current != proposal.source_revision:
                return Result.err(ErrorCode.STALE_REVISION, "source revision changed")
        playbook = self._current_playbook(proposal)
        if not playbook.is_ok:
            return playbook
        action = playbook.value.actions[proposal.action_id]
        effective = {**proposal.input, **submit.input}
        valid = validate_input(action.input_schema, effective)
        if not valid.is_ok:
            return valid
        profile = self.runner_resolver(action.runner)
        if not profile or not profile.get("enabled", False):
            return Result.err(ErrorCode.CONFIG_ERROR, "runner profile not enabled")
        if not self._supports_action(action, profile):
            return Result.err(ErrorCode.CONFIG_ERROR, "runner cannot enforce action capabilities")
        return self._persist_job(principal_id, submit, proposal, action, profile, now)

    @staticmethod
    def _supports_action(action, profile):
        supported = profile.get("supported_capabilities")
        return supported is None or action.capabilities.model_dump() == supported

    def _persist_job(self, principal_id, submit, proposal, action, profile, now):
        effective_input = {**proposal.input, **submit.input}
        merged = Proposal(**{**proposal.model_dump(), "input": effective_input})
        plan = build_plan(
            job_id=str(uuid.uuid4()), proposal=merged, principal_id=principal_id,
            runner_id=action.runner, runner_revision=int(profile.get("revision", 1)),
            executable=str(profile["executable"]), argv=list(profile.get("argv", [])),
            workspace=str(profile["workspace"]),
            timeout_s=min(action.limits.timeout_s, profile.get("timeout_s", action.limits.timeout_s)),
            max_output_bytes=int(action.limits.max_output_bytes),
            capabilities={"workspace": action.capabilities.workspace,
                          "network": action.capabilities.network,
                          **({"artifact_digest": profile["artifact_digest"]}
                             if "artifact_digest" in profile else {})},
            secret_refs=list(profile.get("secret_refs", [])),
            policy_version=self.policy_version, created_at=now,
            stdin_mode=str(profile.get("stdin", "json")))
        subs = self.outbox_store.active_subscribers()
        return self.store.submit_job(principal_id, submit, plan.job_id, plan, subs)

    def _current_playbook(self, proposal) -> Result:
        pb = self.playbooks.get(proposal.playbook_id)
        if pb is None or not pb.enabled or pb.revision != proposal.playbook_revision \
                or proposal.action_id not in pb.actions:
            return Result.err(ErrorCode.CONFLICT, "playbook/action no longer authorized")
        return Result.ok(pb)

    # -- approve / cancel ---------------------------------------------------
    def approve_job(self, principal_id: str, job_id: str,
                    expected_plan_hash: str | None = None) -> Result[JobView]:
        plan = self.read_store.get_plan(job_id, principal_id)
        if plan is None:
            return Result.err(ErrorCode.NOT_FOUND, "job not found")
        if not verify_plan_hash(plan) or (
            expected_plan_hash is not None and expected_plan_hash != plan.plan_hash
        ):
            return Result.err(ErrorCode.CONFLICT, "execution plan changed")
        approval = new_approval(job_id, plan.plan_hash, principal_id, self.clock.now())
        return self.store.approve(approval, _now_ms(self.clock.now()))

    def cancel_job(self, principal_id: str, job_id: str) -> Result[JobView]:
        return self.store.cancel_job(job_id, principal_id,
                                     _now_ms(self.clock.now()))

    # -- run ------------------------------------------------------------------
    def run_once(self, principal_id: str = "local-user") -> Result[JobView | None]:
        if self.runner_factory is None:
            return Result.err(ErrorCode.UNAVAILABLE, "no runner factory configured")
        now = self.clock.now()
        claimed = self.store.claim_next(
            principal_id, _now_ms(now), uuid.uuid4().hex,
            _now_ms(now + timedelta(seconds=15)))
        if claimed is None:
            return Result.ok(None)
        profile = self.runner_resolver(claimed.plan.runner_id) or {}
        if self._is_current_plan(claimed.plan, profile):
            runner = self.runner_factory(claimed.plan, profile)
            result = self._execute(runner, claimed)
        else:
            result = Result.ok(TurnResult(status="failed", error_code="stale_plan"))
        return self.store.finish_run(claimed.attempt_id, claimed.lease_token,
                                     result.value, _now_ms(self.clock.now()))

    def _is_current_plan(self, plan, profile):
        if not verify_plan_hash(plan) or plan.policy_version != self.policy_version:
            return False
        playbook = self._current_playbook(plan)
        if not playbook.is_ok:
            return False
        action = playbook.value.actions[plan.action_id]
        capabilities = action.capabilities.model_dump()
        if "artifact_digest" in profile:
            capabilities["artifact_digest"] = profile["artifact_digest"]
        return bool(profile.get("enabled") and action.runner == plan.runner_id
                    and self._supports_action(action, profile)
                    and plan.capabilities == capabilities
                    and plan.runner_revision == profile.get("revision", 1)
                    and plan.executable == profile.get("executable")
                    and plan.argv == profile.get("argv", [])
                    and plan.workspace == profile.get("workspace")
                    and plan.stdin_mode == profile.get("stdin", "json")
                    and plan.secret_refs == profile.get("secret_refs", [])
                    and plan.limits["timeout_s"] == min(
                        action.limits.timeout_s,
                        profile.get("timeout_s", action.limits.timeout_s))
                    and plan.limits["max_output_bytes"] == action.limits.max_output_bytes
                    and validate_input(action.input_schema, plan.input).is_ok)

    def _execute(self, runner, claimed):
        started = runner.start(claimed.plan, claimed.attempt_id)
        if not started.is_ok:
            return Result.ok(TurnResult(
                status="failed", error_code="runner_start_failed",
                stderr_redacted=started.error.safe_message[:4096]))
        deadline_s = float(claimed.plan.limits.get("timeout_s", 20)) + 5.0
        elapsed = 0.0
        while elapsed <= deadline_s:
            polled = runner.poll(started.value, timeout_s=0)
            if not polled.is_ok:
                return Result.ok(TurnResult(status="unknown",
                                            error_code="runner_unavailable"))
            if polled.value.status != "unknown" or elapsed >= deadline_s:
                return polled
            if getattr(started.value, "external_id", None) is None and elapsed > 1:
                # Synchronous runners return a final result on first poll.
                return polled
            self.sleeper(0.05)
            elapsed += 0.05
        return Result.ok(TurnResult(status="unknown", error_code="poll_timeout"))

    def dispatch_once(self) -> Result[int]:
        from .dispatch import dispatch_once
        if self.subscriber_resolver is None:
            return Result.ok(0)
        count = dispatch_once(outbox_store=self.outbox_store,
                              resolver=self.subscriber_resolver,
                              clock=self.clock)
        return Result.ok(count)

    def get_job(self, job_id: str, principal_id: str):
        return self.read_store.get_job(job_id, principal_id)

    def list_jobs(self, principal_id: str, limit: int = 50):
        return self.read_store.list_jobs(principal_id, limit)
