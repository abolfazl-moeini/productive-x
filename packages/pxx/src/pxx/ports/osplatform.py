"""OSPlatformAdapter port (7 methods). Platforms report unavailability explicitly."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ..core.errors import Result


@dataclass(frozen=True)
class DirectorySet:
    config_dir: str
    data_dir: str
    cache_dir: str
    log_dir: str
    runtime_dir: str


@dataclass(frozen=True)
class HostRegistration:
    path: str
    content: dict
    owned: bool


class OSPlatformPort(Protocol):
    def directories(self) -> DirectorySet: ...
    def register_native_host(self, browser: str, extension_id: str,
                             host_path: str, dry_run: bool = False) -> Result[HostRegistration]: ...
    def unregister_native_host(self, browser: str) -> Result[bool]: ...
    def open_local_transport(self) -> Result[str]: ...
    def service(self) -> dict: ...
    def prepare_isolation(self, job_id: str) -> Result[str]: ...
    def notify(self, title: str, body: str) -> Result[bool]: ...
