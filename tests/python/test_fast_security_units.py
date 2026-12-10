"""F1-security URL policy (unit slice), redaction, handoff logic."""
import pytest

from pxx.core.handoff import DashboardLaunchService
from pxx.core.redaction import redact, redact_text
from pxx.core.urlguard import (
    canonical_https_url,
    validate_public_addresses,
    validate_redirect_chain,
)


@pytest.mark.security
def test_f1_security_rejects_http_userinfo_and_private_hosts():
    for raw in ["http://example.org/x", "https://user:pass@example.org/x",
                "https://127.0.0.1/x", "https://192.168.1.5/x",
                "https://10.0.0.9/x", "https://169.254.1.1/x",
                "https://[::1]/x", "https://0.0.0.0/x"]:
        r = canonical_https_url(raw)
        assert not r.is_ok, raw


@pytest.mark.security
def test_f1_security_idna_and_public_addresses():
    ok = canonical_https_url("https://EXAMPLE.org/News")
    assert ok.is_ok and ok.value.host == "example.org"
    bad = canonical_https_url("https://exa_mple.org/x")
    assert not bad.is_ok
    assert not validate_public_addresses(["93.184.216.34", "10.0.0.1"]).is_ok
    assert validate_public_addresses(["93.184.216.34"]).is_ok
    assert not validate_redirect_chain(
        ["https://example.org/a", "http://example.org/b"]).is_ok
    assert validate_redirect_chain(
        ["https://example.org/a", "https://example.org/b"]).is_ok


@pytest.mark.security
def test_f1_security_redaction_single_owner():
    out = redact({"token": "abc", "nested": [{"authorization": "Bearer x"}],
                  "title": "hello"})
    assert out["token"] == "***" and out["nested"][0]["authorization"] == "***"
    assert out["title"] == "hello"
    assert "handoff=secret" not in redact_text("GET /#handoff=secret123 x")


@pytest.mark.security
def test_f5_security_handoff_single_use_expiry_and_scope():
    import datetime as dt
    t0 = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
    svc = DashboardLaunchService(origin="http://127.0.0.1:8765", enabled=True,
                                 job_owner=lambda jid: "local-user")
    r = svc.request_open(principal_id="local-user", caller_role="extension",
                         job_id="job-1", now=t0)
    assert r.is_ok
    token, route = r.value["handoff"], r.value["route"]
    assert route == "/jobs/job-1"
    c = svc.consume(token, principal_id="local-user", origin="http://127.0.0.1:8765",
                    now=t0 + dt.timedelta(seconds=5))
    assert c.is_ok
    replay = svc.consume(token, principal_id="local-user",
                         origin="http://127.0.0.1:8765",
                         now=t0 + dt.timedelta(seconds=6))
    assert not replay.is_ok
    r2 = svc.request_open(principal_id="local-user", caller_role="extension",
                          job_id="job-1", now=t0)
    wrong = svc.consume(r2.value["handoff"], principal_id="local-user",
                        origin="http://127.0.0.1:9999",
                        now=t0 + dt.timedelta(seconds=1))
    assert not wrong.is_ok
    expired_setup = svc.request_open(principal_id="local-user", caller_role="cli",
                                     job_id="job-1", now=t0)
    late = svc.consume(expired_setup.value["handoff"], principal_id="local-user",
                       origin="http://127.0.0.1:8765",
                       now=t0 + dt.timedelta(seconds=31))
    assert not late.is_ok


@pytest.mark.security
def test_f5_security_handoff_rejects_content_script_and_bad_job():
    import datetime as dt
    t0 = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
    svc = DashboardLaunchService(origin="http://127.0.0.1:8765", enabled=True,
                                 job_owner=lambda jid: "other-user")
    assert not svc.request_open(principal_id="local-user", caller_role="content_script",
                                job_id=None, now=t0).is_ok
    assert not svc.request_open(principal_id="local-user", caller_role="extension",
                                job_id="job-9", now=t0).is_ok
    assert not svc.request_open(principal_id="local-user", caller_role="extension",
                                job_id="../../etc", now=t0).is_ok
    off = DashboardLaunchService(origin="http://127.0.0.1:8765", enabled=False,
                                 job_owner=lambda jid: None)
    assert off.request_open(principal_id="local-user", caller_role="cli",
                            job_id=None, now=t0).error.code == "unavailable"
