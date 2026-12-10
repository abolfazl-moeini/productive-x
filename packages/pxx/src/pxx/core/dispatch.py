"""Outbox dispatch: leased delivery, bounded backoff, dead-letter.

A subscriber failure only changes its own outbox row — never the parent Job.
"""
from __future__ import annotations

import uuid

from .errors import ErrorCode


def _now_ms(dt) -> int:
    return int(dt.timestamp() * 1000)


def dispatch_once(*, outbox_store, resolver, clock) -> int:
    finished = 0
    now = clock.now()
    now_ms = _now_ms(now)
    for sub_id, _rev in outbox_store.active_subscribers():
        finished += _dispatch_subscriber(
            outbox_store, resolver, sub_id, now, now_ms)
    return finished


def _dispatch_subscriber(store, resolver, sub_id, now, now_ms) -> int:
    claims = store.claim_deliveries(
        sub_id, 20, uuid.uuid4().hex, now_ms + 60_000, now_ms)
    done = 0
    for claim in claims:
        subscriber = resolver(claim.subscriber_id, claim.subscriber_revision)
        if subscriber is None:
            store.finish_delivery(claim.event.event_id, sub_id,
                                  claim.lease_token, "dead",
                                  "config_error", None, now_ms)
            done += 1
            continue
        done += _deliver_one(store, subscriber, claim, now, now_ms)
    return done


def _deliver_one(store, subscriber, claim, now, now_ms) -> int:
    lease_token = claim.lease_token
    result = subscriber.deliver(claim.event, claim.delivery_key)
    config = claim.config or {}
    max_attempts = int(config.get("max_attempts", 3))
    if result.is_ok:
        ok = store.finish_delivery(claim.event.event_id, claim.subscriber_id,
                                   lease_token, "delivered", None, None, now_ms)
        return 1 if ok else 0
    code = result.error.code if result.error else ErrorCode.UNAVAILABLE
    if claim.attempts + 1 >= max_attempts or not (result.error and result.error.retryable):
        store.finish_delivery(claim.event.event_id, claim.subscriber_id,
                              lease_token, "dead", code, None, now_ms)
    else:
        backoff_ms = min(3_600_000, (2 ** claim.attempts) * 30_000)
        store.finish_delivery(claim.event.event_id, claim.subscriber_id,
                              lease_token, "retry", code,
                              now_ms + backoff_ms, now_ms)
    return 1
