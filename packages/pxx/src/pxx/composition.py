"""Composition root — the ONLY place implementations are selected."""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .adapters.asf_runner import AsfRunner
from .adapters.jev_engine import JevEngine, RemoteJevEngine
from .adapters.config import AppConfig, load_config
from .adapters.desktop_notify import DesktopNotifySubscriber
from .adapters.markdown_export import MarkdownExportSubscriber
from .adapters.osplatform import LocalOSPlatform
from .adapters.process_runner import ProcessRunner
from .adapters.registries import Registry, resolve_executable
from .adapters.rules_engine import RulesOnlyEngine
from .adapters.store_sqlite import SqliteStore
from .core.errors import Result
from .core.handoff import DashboardLaunchService
from .core.service import ApplicationService


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(timezone.utc)


@dataclass
class System:
    config: AppConfig
    store: SqliteStore
    service: ApplicationService
    launches: DashboardLaunchService
    os_platform: LocalOSPlatform
    registry: Registry
    clock: SystemClock
    db_path: str


def _db_path(os_platform: LocalOSPlatform) -> str:
    data = Path(os_platform.directories().data_dir)
    data.mkdir(parents=True, exist_ok=True, mode=0o700)
    return str(data / "productive-x.db")


def _resolve_runner(config: AppConfig, os_platform, runner_id: str):
    profile = config.runners.runners.get(runner_id)
    if profile is None or not profile.enabled:
        return None
    if profile.adapter == "process":
        if profile.isolation != "none" or profile.network != "unrestricted":
            return None
        supported = {"workspace": "shared", "network": "unrestricted"}
    elif profile.adapter == "asf":
        # ASF scratch isolation is only claimed when the profile demands a
        # sandbox-capable setup; network egress stays unrestricted-explicit
        # because the worker's egress cannot be verified from here.
        if profile.isolation != "sandbox" or profile.network != "unrestricted":
            return None
        supported = {"workspace": "isolated", "network": "unrestricted"}
    else:
        return None
    return _resolve_runner_profile(config, os_platform, runner_id, profile, supported)


def _resolve_runner_profile(config, os_platform, runner_id, profile, supported):
    tool = config.tools.tools.get(profile.executable_ref or "")
    if tool is None:
        return None
    exe = resolve_executable(tool.executable)
    if not exe.is_ok:
        return None
    argv = [_resolve_slot(config, token) for token in profile.argv]
    if any(a is None for a in argv):
        return None
    try:
        artifact_digest = _artifact_digest(exe.value, profile.argv, argv)
    except OSError:
        return None
    data_dir = Path(os_platform.directories().data_dir)
    workspace_base = data_dir / "workspaces"
    workspace_base.mkdir(parents=True, exist_ok=True, mode=0o700)
    resolved = {
        "enabled": True, "adapter": profile.adapter, "revision": profile.revision,
        "executable": exe.value, "argv": argv,
        "workspace": str(workspace_base / runner_id),
        "stdin": profile.stdin, "timeout_s": profile.timeout_s,
        "supported_capabilities": supported,
        "artifact_digest": artifact_digest,
        "secret_refs": [f"env:{name}" for name in profile.env_refs],
    }
    if profile.adapter == "asf":
        state_dir = data_dir / "asf" / runner_id
        state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        resolved["asf_state_dir"] = str(state_dir)
    return resolved


def _artifact_digest(executable, slots, argv):
    paths = [executable, *(value for token, value in zip(slots, argv)
                           if token.startswith("{tool:"))]
    hashes = []
    for path in paths:
        with Path(path).open("rb") as artifact:
            hashes.append(hashlib.file_digest(artifact, "sha256").digest())
    return hashlib.sha256(b"".join(hashes)).hexdigest()


def _resolve_slot(config: AppConfig, token: str):
    if not (token.startswith("{tool:") and token.endswith("}")):
        return token
    name = token[len("{tool:"):-1]
    tool = config.tools.tools.get(name)
    if tool is None:
        return None
    if tool.script:
        script = (config.config_dir / tool.script).resolve()
        return str(script) if script.exists() else None
    resolved = resolve_executable(tool.executable)
    return resolved.value if resolved.is_ok else None


def _subscriber_config(config: AppConfig, os_platform, sub_id: str, profile):
    stored = {"adapter": profile.adapter, "revision": profile.revision,
              "events": list(profile.events), "max_attempts": profile.max_attempts,
              "timeout_s": profile.timeout_s}
    if profile.adapter == "markdown_export":
        exports = Path(os_platform.directories().data_dir) / "exports"
        stored["output_dir"] = str(exports)
    return stored


def _subscriber_resolver(config: AppConfig, os_platform):
    def resolve(sub_id: str, revision: str):
        profile = config.subscribers.subscribers.get(sub_id)
        if profile is None or not profile.enabled \
                or profile.revision != revision:
            return None
        stored = _subscriber_config(config, os_platform, sub_id, profile)
        if profile.adapter == "markdown_export":
            return MarkdownExportSubscriber({"output_dir": stored["output_dir"]})
        if profile.adapter == "desktop_notify":
            return DesktopNotifySubscriber(stored)
        return None
    return resolve


def _snapshot_subs(config, os_platform, store) -> Result[bool]:
    enabled = [
        (sub_id, profile.revision,
         _subscriber_config(config, os_platform, sub_id, profile))
        for sub_id, profile in config.subscribers.subscribers.items()
        if profile.enabled
    ]
    return store.snapshot_subscribers(enabled)


def _make_runner(plan, profile):
    if profile.get("adapter") == "asf":
        return AsfRunner({"executable": plan.executable,
                          "state_dir": profile.get("asf_state_dir", "")})
    return ProcessRunner()


def _make_decision_engine(config, playbooks):
    if config.base.decision.engine == "jev-remote":
        return RemoteJevEngine(playbooks=playbooks)
    if config.base.decision.engine == "jev-mlx":
        return JevEngine(playbooks=playbooks)
    return RulesOnlyEngine(playbooks)


def _make_service(config, os_platform, store, registry, clock):
    playbooks = dict(registry.snapshot.playbooks)

    def source_revision_of(source_id: str):
        src = registry.snapshot.sources.get(source_id)
        if src is not None and src.enabled:
            return src.revision
        if source_id == "x.builtin" and config.base.sources.x.enabled:
            return 1
        return None

    return ApplicationService(
        store=store, read_store=store, outbox_store=store,
        decision_engine=_make_decision_engine(config, playbooks), playbooks=playbooks,
        runner_resolver=lambda rid: _resolve_runner(config, os_platform, rid),
        runner_factory=_make_runner,
        subscriber_resolver=_subscriber_resolver(config, os_platform),
        clock=clock, source_revision_of=source_revision_of)


def build_system(config_dir) -> Result[System]:
    loaded = load_config(config_dir)
    if not loaded.is_ok:
        return loaded
    config = loaded.value
    os_platform = LocalOSPlatform()
    db_path = _db_path(os_platform)
    store = SqliteStore(db_path)
    clock = SystemClock()
    registry = Registry()
    reloaded = registry.reload(config.config_dir)
    if not reloaded.is_ok:
        store.close()
        return reloaded
    snapshot = _snapshot_subs(config, os_platform, store)
    if not snapshot.is_ok:
        store.close()
        return snapshot
    principal = config.base.principal_id
    launches = DashboardLaunchService(
        origin=f"http://127.0.0.1:{config.base.dashboard.port}",
        enabled=config.base.dashboard.enabled,
        job_owner=lambda jid: principal
        if store.get_job(jid, principal) is not None else None)
    service = _make_service(config, os_platform, store, registry, clock)
    return Result.ok(System(config=config, store=store, service=service,
                            launches=launches, os_platform=os_platform,
                            registry=registry, clock=clock, db_path=db_path))


def ensure_private_runtime(os_platform: LocalOSPlatform) -> None:
    runtime = Path(os_platform.directories().runtime_dir)
    runtime.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(runtime, 0o700)
    except OSError:
        pass
