"""pxx CLI: init / doctor / install-host / serve / jobs / dashboard / capture."""
from __future__ import annotations

import json
from pathlib import Path

from .adapters.config import init_config, load_config
from .adapters.osplatform import LocalOSPlatform
from .adapters.store_sqlite import SqliteStore
from .cli_common import _default_config_dir, _emit, _fail, _host_executable
from .cli_doctor import cmd_doctor
from .cli_parser import build_parser
from .cli_runtime import cmd_dashboard, cmd_serve
from .composition import build_system


def cmd_init(args) -> int:
    config_dir = args.config_dir or _default_config_dir()
    result = init_config(config_dir, non_interactive=args.non_interactive)
    if not result.is_ok:
        return _fail(result)
    platform = LocalOSPlatform()
    db_path = Path(platform.directories().data_dir)
    db_path.mkdir(parents=True, exist_ok=True, mode=0o700)
    store = SqliteStore(str(db_path / "productive-x.db"))
    store.close()
    _emit({"ok": True, **result.value})
    return 0


def cmd_install_host(args, uninstall: bool = False) -> int:
    config_dir = args.config_dir or _default_config_dir()
    loaded = load_config(config_dir)
    browser = args.browser or (loaded.value.base.browser.family if loaded.is_ok
                               else "chrome")
    platform = LocalOSPlatform()
    if uninstall:
        result = platform.unregister_native_host(browser)
        if not result.is_ok:
            return _fail(result)
        _emit({"ok": True, "removed": result.value, "browser": browser})
        return 0
    ext_id = args.extension_id or (loaded.value.base.browser.extension_id
                                   if loaded.is_ok else None)
    if not ext_id:
        _emit({"ok": False, "error": {"code": "invalid_request",
               "safe_message": "extension id required (--extension-id or config)"}})
        return 1
    result = platform.register_native_host(browser, ext_id, _host_executable(),
                                           dry_run=args.dry_run)
    if not result.is_ok:
        return _fail(result)
    _emit({"ok": True, "dry_run": args.dry_run, "path": result.value.path,
           "content": result.value.content})
    return 0


def cmd_jobs(args) -> int:
    config_dir = args.config_dir or _default_config_dir()
    built = build_system(config_dir)
    if not built.is_ok:
        return _fail(built)
    system = built.value
    principal = system.config.base.principal_id
    try:
        return _jobs_dispatch(args, system, principal)
    finally:
        system.store.close()


def _jobs_dispatch(args, system, principal) -> int:
    service = system.service
    if args.jobs_cmd == "list":
        _emit({"ok": True, "jobs": [j.model_dump(mode="json")
                                    for j in service.list_jobs(principal)]})
        return 0
    if args.jobs_cmd == "show":
        job = service.get_job(args.job_id, principal)
        if job is None:
            _emit({"ok": False, "error": {"code": "not_found"}})
            return 1
        _emit({"ok": True, "job": job.model_dump(mode="json")})
        return 0
    if args.jobs_cmd == "approve":
        result = service.approve_job(principal, args.job_id)
    elif args.jobs_cmd == "cancel":
        result = service.cancel_job(principal, args.job_id)
    elif args.jobs_cmd == "run-once":
        result = service.run_once(principal)
        if result.is_ok:
            service.dispatch_once()
            _emit({"ok": True, "job": result.value.model_dump(mode="json")
                   if result.value else None})
            return 0
    else:
        return 1
    if not result.is_ok:
        return _fail(result)
    _emit({"ok": True, "job": result.value.model_dump(mode="json")})
    return 0


def cmd_capture(args) -> int:
    config_dir = args.config_dir or _default_config_dir()
    built = build_system(config_dir)
    if not built.is_ok:
        return _fail(built)
    system = built.value
    try:
        from .core.contracts import Candidate, SourceItem
        raw = json.loads(Path(args.file).read_text(encoding="utf-8"))
        items = [SourceItem.model_validate(x) for x in
                 (raw if isinstance(raw, list) else [raw])]
        candidates = [Candidate(playbook_id=pid, action_id=aid,
                                playbook_revision=pb.revision)
                      for pid, pb in system.registry.snapshot.playbooks.items()
                      if pb.enabled for aid in pb.actions]
        result = system.service.ingest_and_decide(
            items, candidates, system.config.base.principal_id)
        if not result.is_ok:
            return _fail(result)
        _emit({"ok": True, "proposals": [p.model_dump(mode="json")
                                         for p in result.value]})
        return 0
    finally:
        system.store.close()


def cmd_submit(args) -> int:
    config_dir = args.config_dir or _default_config_dir()
    built = build_system(config_dir)
    if not built.is_ok:
        return _fail(built)
    system = built.value
    try:
        from .core.contracts import JobSubmit
        extra = {}
        if args.input_file:
            extra = json.loads(Path(args.input_file).read_text(encoding="utf-8"))
        submit = JobSubmit(proposal_id=args.proposal,
                           idempotency_key=args.idempotency_key, input=extra)
        result = system.service.submit_job(system.config.base.principal_id, submit)
        if not result.is_ok:
            return _fail(result)
        _emit({"ok": True, "job": result.value.model_dump(mode="json")})
        return 0
    finally:
        system.store.close()


def cmd_examples(args) -> int:
    kind = args.kind  # playbooks | sources
    name = args.name
    if "/" in name or ".." in name:
        _emit({"ok": False, "error": {"code": "invalid_request"}})
        return 1
    repo_examples = Path(__file__).resolve().parents[4] / "examples" / kind
    source = repo_examples / f"{name}.yaml"
    if not source.exists():
        bundled = _bundled_examples(kind, name)
        if bundled is None:
            _emit({"ok": False, "error": {"code": "not_found",
                   "safe_message": f"example not found: {kind}/{name}"}})
            return 1
        text = bundled
    else:
        text = source.read_text(encoding="utf-8")
    config_dir = Path(args.config_dir or _default_config_dir())
    dest_dir = config_dir / kind
    dest_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    dest = dest_dir / f"{name}.yaml"
    if dest.exists():
        _emit({"ok": True, "copied": False, "path": str(dest),
               "note": "already present, preserved"})
        return 0
    dest.write_text(text, encoding="utf-8")
    _emit({"ok": True, "copied": True, "path": str(dest),
           "note": "review and set enabled: true to activate"})
    return 0


def _bundled_examples(kind: str, name: str):
    try:
        from importlib.resources import files
        candidate = files("pxx.examples_static") / kind / f"{name}.yaml"
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8")
    except Exception:
        pass
    return None


def main(argv=None) -> None:
    args = build_parser().parse_args(argv)
    handlers = {
        "init": cmd_init, "doctor": cmd_doctor, "serve": cmd_serve,
        "jobs": cmd_jobs, "capture": cmd_capture, "submit": cmd_submit,
        "dashboard": cmd_dashboard, "examples": cmd_examples,
    }
    if args.cmd in ("install-host", "uninstall-host"):
        raise SystemExit(cmd_install_host(args, args.cmd == "uninstall-host"))
    raise SystemExit(handlers[args.cmd](args))

