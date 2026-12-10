"""Rules-only decision logic (pure). Models only ever select offered candidates."""
from __future__ import annotations

import re
from functools import lru_cache
from urllib.parse import urlsplit

from .contracts import Candidate, DecisionResult, DecisionResultItem, SourceItem
from .errors import ErrorCode, Result
from .profiles import PlaybookMatch, PlaybookProfile


@lru_cache(maxsize=128)
def _compiled(pattern: str):
    if len(pattern) > 200:
        raise ValueError("regex too long")
    return re.compile(pattern)


def field_values(item: SourceItem, field: str) -> list[str]:
    if field == "text":
        return [item.text]
    if field == "source_id":
        return [item.source_id]
    if field == "item_id":
        return [item.item_id]
    if field == "links":
        return list(item.links)
    if field == "links.host":
        return [urlsplit(link).hostname or "" for link in item.links]
    if field.startswith("attributes."):
        value = item.attributes.get(field[len("attributes."):])
        return [] if value is None else [str(value)]
    return []


def condition_matches(item: SourceItem, cond) -> bool:
    values = field_values(item, cond.field)
    if cond.op == "host_is":
        return any(v.lower() == str(cond.value).lower() for v in values)
    if cond.op == "equals":
        return any(v == str(cond.value) for v in values)
    if cond.op == "contains":
        return any(str(cond.value) in v for v in values)
    if cond.op == "regex":
        pattern = _compiled(str(cond.value))
        return any(pattern.search(v) for v in values)
    return False


def playbook_matches(item: SourceItem, match: PlaybookMatch) -> Result[bool]:
    try:
        if match.all:
            return Result.ok(all(condition_matches(item, c) for c in match.all))
        return Result.ok(any(condition_matches(item, c) for c in match.any or []))
    except (re.error, ValueError) as exc:
        return Result.err(ErrorCode.INVALID_REQUEST, f"invalid matcher: {exc}")


def rules_decide(items, candidates, playbooks: dict[str, PlaybookProfile],
                 request_id: str = "11111111-1111-1111-1111-111111111111") -> DecisionResult:
    results = []
    for item in items:
        results.append(_decide_item(item, candidates, playbooks))
    return DecisionResult(request_id=request_id, results=results)


def _decide_item(item, candidates, playbooks) -> DecisionResultItem:
    matched: list[tuple[int, str, str, Candidate]] = []
    for cand in candidates:
        pb = playbooks.get(cand.playbook_id)
        if pb is None or pb.revision != cand.playbook_revision \
                or cand.action_id not in pb.actions:
            continue
        m = playbook_matches(item, pb.match)
        if not m.is_ok:
            return DecisionResultItem(
                source_id=item.source_id, item_id=item.item_id, revision=item.revision,
                outcome_kind="error", reason_code="invalid_matcher")
        if m.value:
            matched.append((-pb.priority, pb.id, cand.action_id, cand))
    if matched:
        matched.sort(key=lambda t: t[:3])
        return DecisionResultItem(
            source_id=item.source_id, item_id=item.item_id, revision=item.revision,
            outcome_kind="matched", candidate=matched[0][3], reason_code="matched")
    return DecisionResultItem(
        source_id=item.source_id, item_id=item.item_id, revision=item.revision,
        outcome_kind="abstain", reason_code="no_match")
