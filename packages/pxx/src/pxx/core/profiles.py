"""User profile contracts (playbooks, runners, subscribers, sources, tools)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from .contracts import Strict, _ID
from .urlguard import canonical_origin


def _no_external_refs(value: Any, path: str = "$") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "$ref" and isinstance(item, str):
                if not (item.startswith("#/$defs/") or item.startswith("#/definitions/")):
                    raise ValueError(f"external $ref rejected at {path}")
            _no_external_refs(item, f"{path}.{key}")
    elif isinstance(value, list):
        for i, item in enumerate(value):
            _no_external_refs(item, f"{path}[{i}]")


class MatchCondition(Strict):
    field: str = Field(pattern=r"^([a-z_]+(\.[a-z_]+)?|attributes\.[A-Za-z0-9_.\-]+)$")
    op: Literal["equals", "contains", "regex", "host_is"]
    value: str | int | bool


class PlaybookMatch(Strict):
    all: list[MatchCondition] | None = Field(default=None, max_length=20)
    any: list[MatchCondition] | None = Field(default=None, max_length=20)

    @model_validator(mode="after")
    def _exactly_one(self):
        if bool(self.all) == bool(self.any):
            raise ValueError("match must set exactly one of all/any, non-empty")
        return self


class ActionLimits(Strict):
    timeout_s: int = Field(ge=1, le=3600)
    max_output_bytes: int = Field(ge=1, le=1_000_000)


class ActionCapabilities(Strict):
    workspace: Literal["isolated", "shared"] = "isolated"
    network: Literal["none", "local-only", "unrestricted"] = "none"


class ActionProfile(Strict):
    runner: str = Field(pattern=_ID)
    approval: Literal["required"] = "required"
    input_schema: dict[str, Any]
    limits: ActionLimits
    capabilities: ActionCapabilities = Field(default_factory=ActionCapabilities)

    @field_validator("input_schema")
    @classmethod
    def _local_refs(cls, v):
        _no_external_refs(v)
        return v


class PlaybookProfile(Strict):
    schema_version: Literal[1] = 1
    id: str = Field(pattern=_ID)
    revision: int = Field(ge=1)
    priority: int = Field(ge=-1000, le=1000)
    enabled: bool = False
    # Semantic description for model decision engines (phase 7); rules-only
    # ignores it. Empty falls back to an id-based generic description.
    description: str = Field(default="", max_length=512)
    match: PlaybookMatch
    actions: dict[str, ActionProfile] = Field(min_length=1, max_length=20)


class RunnerProfile(Strict):
    enabled: bool = False
    adapter: str = Field(pattern=_ID)
    revision: int = Field(default=1, ge=1)
    executable_ref: str | None = Field(default=None, pattern=_ID)
    argv: list[str] = Field(default_factory=list, max_length=32)
    workspace_ref: str | None = Field(default=None, pattern=_ID)
    stdin: Literal["json", "none"] = "json"
    timeout_s: int = Field(default=20, ge=1, le=3600)
    concurrency_group: str = Field(default="local", pattern=_ID)
    isolation: Literal["sandbox", "none"] = "sandbox"
    network: Literal["none", "local-only", "unrestricted"] = "none"
    env_refs: list[str] = Field(default_factory=list, max_length=16)

    @field_validator("argv")
    @classmethod
    def _argv_slots(cls, v):
        for token in v:
            if "{" in token and not (token.startswith("{tool:") and token.endswith("}")):
                raise ValueError(f"unsupported argv slot: {token!r}")
        return v


class RunnerFile(Strict):
    schema_version: Literal[1] = 1
    runners: dict[str, RunnerProfile] = Field(default_factory=dict)


class SubscriberProfile(Strict):
    enabled: bool = False
    adapter: str = Field(pattern=_ID)
    revision: str = Field(default="1", max_length=32)
    events: list[str] = Field(default_factory=list, max_length=20)
    timeout_s: int = Field(default=10, ge=1, le=300)
    max_attempts: int = Field(default=3, ge=1, le=10)
    output_dir_ref: str | None = Field(default=None, pattern=_ID)
    destination_ref: str | None = Field(default=None, pattern=_ID)
    secret_ref: str | None = None

    @field_validator("secret_ref")
    @classmethod
    def _secret_ref_only(cls, v):
        if v is not None and not (v.startswith("keyring:") or v.startswith("env:")):
            raise ValueError("secret_ref must be a reference")
        return v


class SubscriberFile(Strict):
    schema_version: Literal[1] = 1
    subscribers: dict[str, SubscriberProfile] = Field(default_factory=dict)


class ToolRef(Strict):
    executable: str = Field(min_length=1, max_length=1024)
    script: str | None = Field(default=None, max_length=1024)


class ToolsFile(Strict):
    schema_version: Literal[1] = 1
    tools: dict[str, ToolRef] = Field(default_factory=dict)


class SelectorField(Strict):
    selector: str = Field(min_length=1, max_length=256)
    value: str = Field(pattern=r"^(text|[a-zA-Z][\w\-]*)$", max_length=64)


class ItemKeySelector(Strict):
    attribute: str = Field(pattern=r"^[a-zA-Z][\w\-]*$", max_length=64)
    selector: str | None = Field(default=None, max_length=256)


class SourceSelectors(Strict):
    item: str = Field(min_length=1, max_length=256)
    item_key: ItemKeySelector
    text: SelectorField | None = None
    link: SelectorField | None = None


class SourceProfile(Strict):
    schema_version: Literal[1] = 1
    id: str = Field(pattern=_ID)
    revision: int = Field(ge=1)
    adapter: Literal["dom.selectors"] = "dom.selectors"
    enabled: bool = False
    origins: list[str] = Field(min_length=1, max_length=10)
    path_prefixes: list[str] = Field(default_factory=list, max_length=20)
    capture: Literal["manual"] = "manual"
    selectors: SourceSelectors

    @field_validator("origins")
    @classmethod
    def _https_origins(cls, v):
        out = []
        for origin in v:
            r = canonical_origin(origin)
            if not r.is_ok:
                raise ValueError(f"origin rejected: {origin!r}")
            out.append(r.value)
        return out

    @field_validator("path_prefixes")
    @classmethod
    def _prefixes(cls, v):
        for p in v:
            if not p.startswith("/"):
                raise ValueError("path_prefix must start with /")
        return v


class BrowserConfig(Strict):
    family: Literal["chrome", "chromium"] = "chrome"
    extension_id: str | None = Field(default=None, pattern=r"^[a-p]{32}$")


class DecisionConfig(Strict):
    engine: Literal["rules-only", "jev-mlx", "jev-remote"] = "rules-only"
    idle_unload_ttl: int = Field(default=120, ge=0, le=86400)


class ConcurrencyConfig(Strict):
    gpu: int = Field(default=1, ge=1, le=1)


class ServiceConfig(Strict):
    mode: Literal["foreground"] = "foreground"


class DashboardConfig(Strict):
    enabled: bool = False
    port: int = Field(default=8787, ge=0, le=65535)


class XSourceConfig(Strict):
    enabled: bool = False


class SourcesConfig(Strict):
    x: XSourceConfig = Field(default_factory=XSourceConfig)


class BaseConfig(Strict):
    schema_version: Literal[1] = 1
    browser: BrowserConfig = Field(default_factory=BrowserConfig)
    sources: SourcesConfig = Field(default_factory=SourcesConfig)
    decision: DecisionConfig = Field(default_factory=DecisionConfig)
    concurrency: ConcurrencyConfig = Field(default_factory=ConcurrencyConfig)
    service: ServiceConfig = Field(default_factory=ServiceConfig)
    dashboard: DashboardConfig = Field(default_factory=DashboardConfig)
    principal_id: str = Field(default="local-user", pattern=_ID)


PROFILE_SCHEMAS: dict[str, type[Strict]] = {
    "playbook": PlaybookProfile, "runner-file": RunnerFile,
    "subscriber-file": SubscriberFile, "tools-file": ToolsFile,
    "source-profile": SourceProfile, "base-config": BaseConfig,
}
