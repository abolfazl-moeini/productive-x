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
def test_f3_contract_ipc_socket_is_owner_only():
    import os
    import stat
    import tempfile
    from pxx.adapters.ipc_server import build_ipc_server
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "s.sock")
        server = build_ipc_server(path, None, None, "local-user", "0.1.0")
        try:
            mode = stat.S_IMODE(os.stat(path).st_mode)
        finally:
            server.server_close()
        assert mode == 0o600, oct(mode)


@pytest.mark.contract
def test_f5_contract_dashboard_port_conflict_is_named(tmp_path, monkeypatch, capsys):
    """A dashboard bind failure must say so, not 'local socket' (found live:
    port 8787 was already owned by another local process)."""
    import socket
    from types import SimpleNamespace

    import yaml

    import pxx.cli_runtime as rt
    from pxx.adapters.config import init_config
    from pxx.core.errors import Result

    monkeypatch.setenv("HOME", str(tmp_path))
    cfg = tmp_path / "cfg"
    assert init_config(cfg).is_ok
    blocker = socket.socket()
    blocker.bind(("127.0.0.1", 0))
    blocker.listen(1)
    occupied = blocker.getsockname()[1]
    config = yaml.safe_load((cfg / "config.yaml").read_text())
    config["dashboard"].update(enabled=True, port=occupied)
    (cfg / "config.yaml").write_text(yaml.safe_dump(config))

    class FakePlatform:
        def open_local_transport(self):
            return Result.ok(str(tmp_path / "daemon.sock"))

        def directories(self):
            return SimpleNamespace(runtime_dir=str(tmp_path / "runtime"))

    monkeypatch.setattr(rt, "LocalOSPlatform", FakePlatform)
    try:
        rc = rt.cmd_serve(SimpleNamespace(config_dir=str(cfg)))
    finally:
        blocker.close()
    out = capsys.readouterr().out
    assert rc == 1
    assert "dashboard port" in out
    assert "local socket" not in out


@pytest.mark.contract
def test_f5_contract_dashboard_host_csrf_and_handoff(tmp_path):
    from pxx.adapters.dashboard_server import build_dashboard_server
    from pxx.adapters.store_sqlite import SqliteStore
    from pxx.core.handoff import DashboardLaunchService
    import urllib.request, urllib.error, http.cookiejar, json, datetime as dt

    store = SqliteStore(str(tmp_path / "db.sqlite3"))
    launches = DashboardLaunchService(origin="http://127.0.0.1:0", enabled=True,
                                      job_owner=lambda jid: None)
    from pxx.core.errors import ErrorCode, Result

    class Service:
        def approve_job(self, principal, job_id, expected_plan_hash=None):
            assert (principal, job_id, expected_plan_hash) == ("local-user", "nonexistent", "a" * 64)
            return Result.err(ErrorCode.NOT_FOUND, "job not found")

    server, port = build_dashboard_server(store, launches, host="127.0.0.1", port=0,
                                          clock=lambda: dt.datetime.now(dt.timezone.utc), service=Service())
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
        # Static routes also validate Host (no DNS-rebinding reads).
        req = urllib.request.Request(base + "/", headers={"Host": "evil.example:1"})
        with pytest.raises(urllib.error.HTTPError) as ei_static:
            urllib.request.urlopen(req, timeout=5)
        assert ei_static.value.code == 403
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
        # The token returned by bootstrap authorizes the reviewed plan hash.
        req = urllib.request.Request(base + "/api/jobs/nonexistent/approve",
                                     data=json.dumps({"plan_hash": "a" * 64}).encode(),
                                     headers={"Content-Type": "application/json", "Origin": base,
                                              "X-CSRF-Token": payload["csrf_token"]})
        with pytest.raises(urllib.error.HTTPError) as mutation:
            opener.open(req, timeout=5)
        assert mutation.value.code == 404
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


@pytest.mark.contract
def test_f5_contract_http_request_releases_thread_database_connection(tmp_path):
    import urllib.request

    from pxx.adapters.dashboard_server import build_dashboard_server
    from pxx.adapters.store_sqlite import SqliteStore
    from pxx.core.handoff import DashboardLaunchService

    store = SqliteStore(str(tmp_path / "db.sqlite3"))
    launches = DashboardLaunchService(origin="http://127.0.0.1:0", enabled=True,
                                      job_owner=lambda job_id: None)
    server, port = build_dashboard_server(store, launches, "127.0.0.1", 0, lambda: None)
    server.daemon_threads = False
    server.app["sessions"]["fixture"] = {"principal": "local-user"}
    worker = threading.Thread(target=server.handle_request)
    worker.start()
    try:
        request = urllib.request.Request(f"http://127.0.0.1:{port}/api/jobs",
                                         headers={"Cookie": "pxx_session=fixture"})
        with urllib.request.urlopen(request, timeout=5) as response:
            assert response.status == 200
        worker.join(timeout=5)
        server.server_close()
        assert len(store._connections) == 1
    finally:
        server.server_close()
        store.close()
