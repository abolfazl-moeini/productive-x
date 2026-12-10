"""F6: isolated ASF external-CLI runner profile behind RunnerPort.

The fake `asf` executable records argv+env and drives run status through a
state file the test controls, mirroring the real CLI surface observed in
asf-v6: `build --detach <prompt>` prints "run started: <id>",
`status <id>` prints a markdown report with "- status: <s>", and
`stop <id>` prints "stop requested: <id>".
"""
import hashlib
import json
import os
import stat
import uuid
from datetime import timedelta

import pytest

from conftest import NOW

FAKE_ASF = '''#!/usr/bin/env python3
import json, os, pathlib, sys
here = pathlib.Path(__file__).resolve().parent
with open(here / "calls.jsonl", "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"argv": sys.argv[1:], "env": dict(os.environ)}) + "\\n")
state_path = here / "fake-state.json"
def load():
    return json.loads(state_path.read_text()) if state_path.exists() else {"status": "queued", "artifact": ""}
def save(state):
    state_path.write_text(json.dumps(state))
args = sys.argv[1:]
if args[:2] == ["build", "--detach"]:
    save({"status": "queued", "artifact": ""})
    print("run started: run-fake-123")
    print("queued (detached); start the daemon to pick it up")
elif args[:1] == ["status"]:
    state = load()
    print(f"# Run {args[1]}")
    print(f"- status: {state['status']}  phase: build  derivative: pylib")
    if state.get("artifact"):
        print(f"- artifact: {state['artifact']}")
elif args[:1] == ["stop"]:
    state = load()
    state["status"] = "stopped"
    save(state)
    print(f"stop requested: {args[1]}")
else:
    print("unknown command", file=sys.stderr)
    raise SystemExit(2)
'''

JUNK_ASF = '''#!/usr/bin/env python3
print("hello from a broken cli")
'''


def _executable(tmp_path, name, body):
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)
    return path


def _plan(tmp_path, executable, secret_refs=None):
    from pxx.core.contracts import Proposal
    from pxx.core.planning import build_plan

    proposal = Proposal(
        proposal_id=str(uuid.uuid4()), principal_id="local-user",
        source_id="reader.custom", source_revision=1, item_id="item-1",
        item_revision=1, playbook_id="asf.build", action_id="build",
        playbook_revision=1,
        input={"title": "Benchmark SECRET_SENTINEL model", "text": "details"},
        created_at=NOW, expires_at=NOW + timedelta(hours=1))
    return build_plan(
        job_id=str(uuid.uuid4()), proposal=proposal, principal_id="local-user",
        runner_id="local.asf", runner_revision=1,
        executable=str(executable), argv=["build", "--detach"],
        workspace=str(tmp_path / "ws"), timeout_s=60, max_output_bytes=16384,
        capabilities={"workspace": "isolated", "network": "unrestricted"},
        secret_refs=secret_refs or [], policy_version=1, created_at=NOW)


def _calls(tmp_path):
    log = tmp_path / "calls.jsonl"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def _set_fake_status(tmp_path, status, artifact=""):
    (tmp_path / "fake-state.json").write_text(
        json.dumps({"status": status, "artifact": artifact}))


@pytest.mark.fast
def test_f6_fast_asf_start_poll_succeeds_with_isolated_scratch(tmp_path, monkeypatch):
    from pxx.adapters.asf_runner import AsfRunner

    fake = _executable(tmp_path, "asf", FAKE_ASF)
    monkeypatch.setenv("MY_SECRET", "s3cr3t-value")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent.sock")
    monkeypatch.setenv("UNRELATED_PARENT_SECRET", "parent-value")
    runner = AsfRunner({"state_dir": str(tmp_path / "asf-state"), "executable": str(fake)})
    plan = _plan(tmp_path, fake, secret_refs=["env:MY_SECRET"])

    started = runner.start(plan, "attempt-1")
    assert started.is_ok, started.error
    handle = started.value
    assert handle.external_id == "run-fake-123"

    calls = _calls(tmp_path)
    build_call = calls[0]
    assert build_call["argv"][:2] == ["build", "--detach"]
    joined = " ".join(build_call["argv"])
    assert "SECRET_SENTINEL" not in joined and "s3cr3t-value" not in joined
    env = build_call["env"]
    assert env.get("MY_SECRET") == "s3cr3t-value"  # named ref resolved at execution
    assert "SSH_AUTH_SOCK" not in env and "UNRELATED_PARENT_SECRET" not in env
    assert env.get("HOME") == str(tmp_path / "asf-state" / "home")
    assert env.get("ASF_WORKSPACES_DIR") == str(tmp_path / "asf-state" / "workspaces")

    scratch = tmp_path / "ws" / plan.job_id
    input_json = scratch / "input.json"
    assert input_json.is_file()
    assert stat.S_IMODE(input_json.stat().st_mode) == 0o600
    assert json.loads(input_json.read_text())["title"].startswith("Benchmark")
    assert (scratch / ".git").is_dir()
    assert "url =" not in (scratch / ".git" / "config").read_text()  # no remotes

    polled = runner.poll(handle)
    assert polled.is_ok and polled.value.status == "unknown"  # queued -> still running

    artifact = tmp_path / "asf-state" / "workspaces" / "out.whl"
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_bytes(b"wheel-bytes")
    _set_fake_status(tmp_path, "done", artifact=str(artifact))
    finished = runner.poll(handle)
    assert finished.is_ok and finished.value.status == "succeeded"
    assert finished.value.artifacts[0].digest == hashlib.sha256(b"wheel-bytes").hexdigest()


@pytest.mark.fast
def test_f6_fast_asf_recover_and_cancel(tmp_path):
    from pxx.adapters.asf_runner import AsfRunner
    from pxx.core.contracts import RunHandle

    fake = _executable(tmp_path, "asf", FAKE_ASF)
    config = {"state_dir": str(tmp_path / "asf-state"), "executable": str(fake)}
    runner = AsfRunner(config)
    plan = _plan(tmp_path, fake)
    started = runner.start(plan, "attempt-2")
    assert started.is_ok, started.error

    # A fresh instance (daemon restart) recovers purely from persisted state.
    recovered = AsfRunner(config).recover(started.value)
    assert recovered.is_ok and recovered.value.status == "unknown"

    cancelled = runner.cancel(started.value)
    assert cancelled.is_ok and cancelled.value.status == "cancelled"
    assert any(c["argv"][:1] == ["stop"] for c in _calls(tmp_path))
    assert RunHandle(attempt_id="attempt-2", external_id="run-fake-123")


@pytest.mark.security
def test_f6_security_asf_uncertain_enqueue_never_auto_retries(tmp_path):
    from pxx.adapters.asf_runner import AsfRunner

    junk = _executable(tmp_path, "asf-junk", JUNK_ASF)
    runner = AsfRunner({"state_dir": str(tmp_path / "asf-state")})
    started = runner.start(_plan(tmp_path, junk), "attempt-3")
    assert started.is_ok, started.error
    assert started.value.external_id is None
    polled = runner.poll(started.value)
    assert polled.is_ok
    assert polled.value.status == "unknown"
    assert polled.value.error_code == "enqueue_uncertain"


@pytest.mark.security
def test_f6_security_asf_missing_executable_refused(tmp_path):
    from pxx.adapters.asf_runner import AsfRunner

    config = {"state_dir": str(tmp_path / "asf-state"),
              "executable": str(tmp_path / "no-such-asf")}
    runner = AsfRunner(config)
    health = runner.health()
    assert health.is_ok and not health.value.healthy
    started = runner.start(_plan(tmp_path, tmp_path / "no-such-asf"), "attempt-4")
    assert not started.is_ok


@pytest.mark.contract
def test_f6_contract_asf_profile_resolution_refusals(tmp_path, monkeypatch):
    import yaml

    from pxx.adapters.config import init_config, load_config
    from pxx.adapters.osplatform import LocalOSPlatform
    from pxx.composition import _resolve_runner

    monkeypatch.setenv("HOME", str(tmp_path))
    cfg = tmp_path / "cfg"
    assert init_config(cfg).is_ok
    runners = yaml.safe_load((cfg / "runners.yaml").read_text())
    runners["runners"]["local.asf"] = {
        "enabled": True, "adapter": "asf", "revision": 1,
        "executable_ref": "user-tools.asf", "argv": ["build", "--detach"],
        "stdin": "json", "timeout_s": 3600, "isolation": "sandbox",
        "network": "unrestricted"}
    (cfg / "runners.yaml").write_text(yaml.safe_dump(runners))
    tools = yaml.safe_load((cfg / "tools.yaml").read_text())
    tools["tools"]["user-tools.asf"] = {"executable": "python3"}
    (cfg / "tools.yaml").write_text(yaml.safe_dump(tools))

    loaded = load_config(cfg)
    assert loaded.is_ok, loaded.error
    resolved = _resolve_runner(loaded.value, LocalOSPlatform(), "local.asf")
    assert resolved is not None
    assert resolved["supported_capabilities"] == {
        "workspace": "isolated", "network": "unrestricted"}
    assert resolved["asf_state_dir"]

    # An ASF profile that does not demand sandbox isolation is refused:
    # its scratch isolation claim cannot be honored for a shared workspace.
    runners["runners"]["local.asf"]["isolation"] = "none"
    (cfg / "runners.yaml").write_text(yaml.safe_dump(runners))
    loaded = load_config(cfg)
    assert loaded.is_ok
    assert _resolve_runner(loaded.value, LocalOSPlatform(), "local.asf") is None


@pytest.mark.contract
def test_f6_contract_asf_entry_point_discovered():
    from pxx.adapters.registries import discover_entry_point_names

    names = discover_entry_point_names()
    assert "asf" in names["pxx.runners"]
