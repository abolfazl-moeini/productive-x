"""Config directory bootstrap and loading (private files, atomic writes)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml

from ..core.errors import Result
from ..core.profiles import (
    BaseConfig,
    RunnerFile,
    SubscriberFile,
    ToolsFile,
)
from .yamlstrict import YamlStrictError, load_yaml_strict

DEFAULT_CONFIG = {
    "schema_version": 1,
    "browser": {"family": "chrome", "extension_id": None},
    "sources": {"x": {"enabled": False}},
    "decision": {"engine": "rules-only", "idle_unload_ttl": 120},
    "concurrency": {"gpu": 1},
    "service": {"mode": "foreground"},
    "dashboard": {"enabled": False, "port": 8787},
    "principal_id": "local-user",
}
DEFAULT_RUNNERS = {"schema_version": 1, "runners": {"local.python": {
    "enabled": False, "adapter": "process", "revision": 1,
    "executable_ref": "user-tools.python", "argv": ["-I", "{tool:user-tools.save-note}"],
    "workspace_ref": "user-tools.save-note", "stdin": "json", "timeout_s": 20,
    "concurrency_group": "local", "isolation": "sandbox", "network": "none"},
    "local.asf": {
    "enabled": False, "adapter": "asf", "revision": 1,
    "executable_ref": "user-tools.asf", "argv": ["build", "--detach"],
    "stdin": "json", "timeout_s": 3600,
    "concurrency_group": "local", "isolation": "sandbox", "network": "unrestricted"}}}
DEFAULT_SUBSCRIBERS = {"schema_version": 1, "subscribers": {
    "local-md": {"enabled": False, "adapter": "markdown_export", "revision": "1",
                 "events": ["job.completed", "job.failed"], "timeout_s": 5,
                 "max_attempts": 3, "output_dir_ref": "user-data.exports"},
    "local-notify": {"enabled": False, "adapter": "desktop_notify", "revision": "1",
                     "events": ["job.completed", "job.failed"], "timeout_s": 5,
                     "max_attempts": 3}}}
DEFAULT_TOOLS = {"schema_version": 1, "tools": {
    "user-tools.python": {"executable": "python3"},
    "user-tools.asf": {"executable": "asf"},
    "user-tools.save-note": {"executable": "python3", "script": "tools/save_note.py"}}}


@dataclass
class AppConfig:
    config_dir: Path
    base: BaseConfig
    runners: RunnerFile
    subscribers: SubscriberFile
    tools: ToolsFile


def _ensure_private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


def _write_atomic(path: Path, payload: dict, created: list[str]) -> None:
    if path.exists():
        return
    _ensure_private_dir(path.parent)
    text = yaml.safe_dump(payload, sort_keys=False)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    created.append(str(path))


def init_config(config_dir, non_interactive: bool = False) -> Result[dict]:
    del non_interactive  # v0.1 init is always non-interactive-safe
    cfg = Path(config_dir).expanduser()
    _ensure_private_dir(cfg)
    created: list[str] = []
    _write_atomic(cfg / "config.yaml", DEFAULT_CONFIG, created)
    _write_atomic(cfg / "runners.yaml", DEFAULT_RUNNERS, created)
    _write_atomic(cfg / "subscribers.yaml", DEFAULT_SUBSCRIBERS, created)
    _write_atomic(cfg / "tools.yaml", DEFAULT_TOOLS, created)
    for sub in ("playbooks", "sources", "tools"):
        _ensure_private_dir(cfg / sub)
    _install_fixture(cfg, created)
    return Result.ok({"config_dir": str(cfg), "created": created,
                      "preserved": len(created) == 0})


def _install_fixture(cfg: Path, created: list[str]) -> None:
    target = cfg / "tools" / "save_note.py"
    if target.exists():
        return
    from .fixtures import SAVE_NOTE_PY
    target.write_text(SAVE_NOTE_PY, encoding="utf-8")
    os.chmod(target, 0o600)
    created.append(str(target))


def _load(path: Path, model):
    if not path.exists():
        raise FileNotFoundError(str(path))
    data = load_yaml_strict(path.read_text(encoding="utf-8"))
    return model.model_validate(data)


def load_config(config_dir) -> Result[AppConfig]:
    cfg = Path(config_dir).expanduser()
    try:
        return Result.ok(AppConfig(
            config_dir=cfg,
            base=_load(cfg / "config.yaml", BaseConfig),
            runners=_load(cfg / "runners.yaml", RunnerFile),
            subscribers=_load(cfg / "subscribers.yaml", SubscriberFile),
            tools=_load(cfg / "tools.yaml", ToolsFile)))
    except (FileNotFoundError, YamlStrictError, Exception) as exc:
        return Result.err("config_error", f"config load failed: {exc}")
