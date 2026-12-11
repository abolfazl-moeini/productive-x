"""Versioned profile registries with transactional reload.

Discovery reads entry-point metadata only; nothing is imported unless a
profile explicitly selects it (built-in adapters are wired by composition).
"""
from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from pathlib import Path

from ..core.errors import ErrorCode, Result
from ..core.profiles import PlaybookProfile, SourceProfile
from .yamlstrict import load_yaml_strict

KNOWN_ADAPTERS = {
    "pxx.sources": {"dom.selectors"},
    "pxx.decision_engines": {"rules-only", "jev-mlx", "jev-remote"},
    "pxx.runners": {"process", "asf"},
    "pxx.subscribers": {"markdown_export", "desktop_notify"},
}


def discover_entry_point_names() -> dict[str, list[str]]:
    """Metadata only — never loads plugin code."""
    out: dict[str, list[str]] = {}
    for group in KNOWN_ADAPTERS:
        eps = entry_points(group=group)
        out[group] = sorted(ep.name for ep in eps)
    return out


@dataclass
class RegistrySnapshot:
    playbooks: dict[str, PlaybookProfile] = field(default_factory=dict)
    sources: dict[str, SourceProfile] = field(default_factory=dict)


class Registry:
    """Holds the last valid snapshot; a bad reload leaves it active."""

    def __init__(self):
        self.snapshot = RegistrySnapshot()
        self.last_error: str | None = None

    def reload(self, config_dir) -> Result[RegistrySnapshot]:
        result = self._build(Path(config_dir))
        if result.is_ok:
            self.snapshot = result.value
            self.last_error = None
        else:
            self.last_error = result.error.safe_message
        return result

    def _build(self, cfg: Path) -> Result[RegistrySnapshot]:
        try:
            playbooks = self._load_dir(cfg / "playbooks", PlaybookProfile, "playbook")
            sources = self._load_dir(cfg / "sources", SourceProfile, "source")
        except Exception as exc:
            return Result.err(ErrorCode.CONFIG_ERROR, f"registry reload failed: {exc}")
        # Runner existence is checked against runners.yaml at use time.
        return Result.ok(RegistrySnapshot(playbooks=playbooks, sources=sources))

    @staticmethod
    def _load_dir(directory: Path, model, label: str) -> dict:
        out = {}
        if not directory.exists():
            return out
        for path in sorted(directory.glob("*.yaml")):
            data = load_yaml_strict(path.read_text(encoding="utf-8"))
            obj = model.model_validate(data)
            if obj.id in out:
                raise ValueError(f"duplicate {label} id: {obj.id}")
            out[obj.id] = obj
        return out


def resolve_executable(name_or_path: str) -> Result[str]:
    p = Path(name_or_path).expanduser()
    if p.is_absolute():
        return Result.ok(str(p)) if p.exists() else Result.err(
            ErrorCode.CONFIG_ERROR, f"executable not found: {name_or_path}")
    found = shutil.which(name_or_path)
    if not found:
        return Result.err(ErrorCode.CONFIG_ERROR,
                          f"executable not resolvable: {name_or_path}")
    return Result.ok(found)
