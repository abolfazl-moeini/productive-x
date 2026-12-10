"""F0/F1 config init idempotence, F5 dashboard HTTP boundaries."""
import threading

import pytest


@pytest.mark.fast
def test_f1_fast_init_idempotent_and_private(tmp_path):
    from pxx.adapters.config import init_config
    cfg = tmp_path / "cfg"
    r1 = init_config(cfg, non_interactive=True)
    assert r1.is_ok, r1.error
    edited = cfg / "config.yaml"
    edited.write_text(edited.read_text() + "\n# user edit marker\n")
    r2 = init_config(cfg, non_interactive=True)
    assert r2.is_ok
    assert "user edit marker" in edited.read_text()
    import os, stat
    mode = stat.S_IMODE(os.stat(edited).st_mode)
    assert mode & 0o077 == 0, oct(mode)


@pytest.mark.contract
def test_f5_contract_dashboard_host_csrf_and_handoff(tmp_path):
    from pxx.adapters.dashboard_server import build_dashboard_server
    from pxx.adapters.store_sqlite import SqliteStore
    from pxx.core.handoff import DashboardLaunchService
    import urllib.request, urllib.error, http.cookiejar, json, datetime as dt

    store = SqliteStore(str(tmp_path / "db.sqlite3"))
    launches = DashboardLaunchService(origin="http://127.0.0.1:0", enabled=True,
                                      job_owner=lambda jid: None)
    server, port = build_dashboard_server(store, launches, host="127.0.0.1", port=0,
                                          clock=lambda: dt.datetime.now(dt.timezone.utc))
    launches.origin = f"http://127.0.0.1:{port}"
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"
    try:
        # Wrong Host rejected.
        req = urllib.request.Request(base + "/api/jobs", headers={"Host": "evil.example:1"})
        with pytest.raises(urllib.error.HTTPError) as ei:
            urllib.request.urlopen(req, timeout=5)
        assert ei.value.code == 403
        # Unauthenticated API rejected.
        with pytest.raises(urllib.error.HTTPError) as ei2:
            urllib.request.urlopen(base + "/api/jobs", timeout=5)
        assert ei2.value.code == 401
        # Bootstrap with handoff.
        opened = launches.request_open(principal_id="local-user", caller_role="cli",
                                       job_id=None, now=dt.datetime.now(dt.timezone.utc))
        assert opened.is_ok
        cj = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        body = json.dumps({"handoff": opened.value["handoff"]}).encode()
        req = urllib.request.Request(base + "/api/bootstrap", data=body, method="POST",
                                     headers={"Content-Type": "application/json",
                                              "Origin": base})
        with opener.open(req, timeout=5) as resp:
            assert resp.status == 200
            payload = json.loads(resp.read())
            assert payload["csrf_token"]
        cookie = next(iter(cj))
        assert cookie.has_nonstandard_attr("HttpOnly") or "HttpOnly" in str(cookie._rest)
        with opener.open(base + "/api/jobs", timeout=5) as resp:
            assert json.loads(resp.read())["jobs"] == []
        # Mutation without CSRF fails.
        req = urllib.request.Request(base + "/api/jobs/nonexistent/approve",
                                     data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json", "Origin": base})
        with pytest.raises(urllib.error.HTTPError) as ei3:
            opener.open(req, timeout=5)
        assert ei3.value.code == 403
        # Reused handoff rejected.
        req = urllib.request.Request(base + "/api/bootstrap", data=body, method="POST",
                                     headers={"Content-Type": "application/json", "Origin": base})
        with pytest.raises(urllib.error.HTTPError) as ei4:
            opener.open(req, timeout=5)
        assert ei4.value.code in (401, 403)
    finally:
        server.shutdown()
        server.server_close()
        store.close()
