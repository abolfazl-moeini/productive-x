"""Shared CLI helpers."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from .adapters.osplatform import LocalOSPlatform


def _emit(payload: dict) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True))


def _fail(result, code: int = 1) -> int:
    _emit({"ok": False, "error": result.error.to_wire()})
    return code


def _default_config_dir() -> str:
    return LocalOSPlatform().directories().config_dir


def _host_executable() -> str:
    import sys
    sibling = Path(sys.executable).parent / "pxx-native-host"
    if sibling.exists():
        return str(sibling)
    found = shutil.which("pxx-native-host")
    if found:
        return found
    repo = Path(__file__).resolve().parents[4] / "apps" / "native_host" / "pxx-native-host"
    return str(repo)

