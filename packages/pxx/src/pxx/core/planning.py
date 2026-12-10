"""ExecutionPlan construction/hash and Approval binding (TOCTOU defense)."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from .canonical import sha256_hex
from .contracts import Approval, ExecutionPlan, Proposal
from .errors import ErrorCode, Result


def build_plan(*, job_id, proposal: Proposal, principal_id, runner_id,
               runner_revision, executable, argv, workspace, timeout_s,
               max_output_bytes, capabilities, secret_refs, policy_version,
               created_at: datetime, stdin_mode: str = "json") -> ExecutionPlan:
    draft = ExecutionPlan(
        schema_version=1, job_id=job_id, proposal_id=proposal.proposal_id,
        principal_id=principal_id, source_id=proposal.source_id,
        source_revision=proposal.source_revision, item_id=proposal.item_id,
        item_revision=proposal.item_revision, playbook_id=proposal.playbook_id,
        action_id=proposal.action_id, playbook_revision=proposal.playbook_revision,
        runner_id=runner_id, runner_revision=runner_revision,
        executable=executable, argv=list(argv), stdin_mode=stdin_mode,
        workspace=workspace, input=dict(proposal.input),
        input_digest=sha256_hex(proposal.input),
        observation_digest=sha256_hex({
            "source_id": proposal.source_id, "item_id": proposal.item_id,
            "item_revision": proposal.item_revision,
            "source_revision": proposal.source_revision}),
        limits={"timeout_s": timeout_s, "max_output_bytes": max_output_bytes},
        capabilities=dict(capabilities), secret_refs=list(secret_refs),
        policy_version=policy_version, plan_hash="0" * 64, created_at=created_at)
    return draft.model_copy(update={"plan_hash": compute_plan_hash(draft)})


def compute_plan_hash(plan: ExecutionPlan) -> str:
    payload = plan.model_dump(mode="json", exclude={"plan_hash"})
    return sha256_hex(payload)


def verify_plan_hash(plan: ExecutionPlan) -> bool:
    return compute_plan_hash(plan) == plan.plan_hash


def new_approval(job_id: str, plan_hash: str, principal_id: str,
                 now: datetime, ttl_s: int = 300) -> Approval:
    return Approval(schema_version=1, approval_id=str(uuid.uuid4()), job_id=job_id,
                    plan_hash=plan_hash, principal_id=principal_id,
                    approved_at=now, expires_at=now + timedelta(seconds=ttl_s))


def validate_approval(approval: Approval, *, principal_id: str, job_id: str,
                      plan_hash: str, now: datetime) -> Result[Approval]:
    if approval.job_id != job_id or approval.plan_hash != plan_hash:
        return Result.err(ErrorCode.CONFLICT, "approval does not bind this plan")
    if approval.principal_id != principal_id:
        return Result.err(ErrorCode.PERMISSION_DENIED, "approval principal mismatch")
    if approval.expires_at <= now:
        return Result.err(ErrorCode.EXPIRED, "approval expired")
    return Result.ok(approval)
