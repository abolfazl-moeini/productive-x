"""pxx argument parser."""
from __future__ import annotations

import argparse

from . import __version__



def _common(sp):
    sp.add_argument("--config-dir", default=None)


def _add_dashboard(sub, common) -> None:
    sp = sub.add_parser("dashboard"); common(sp)
    dsub = sp.add_subparsers(dest="dashboard_cmd", required=True)
    for name in ("open", "enable"):
        dsp = dsub.add_parser(name)
        dsp.add_argument("--config-dir", default=argparse.SUPPRESS)
        if name == "open":
            dsp.add_argument("--job-id")
            dsp.add_argument("--print-url", action="store_true")


def _add_jobs(sub, common) -> None:
    sp = sub.add_parser("jobs"); common(sp)
    jsub = sp.add_subparsers(dest="jobs_cmd", required=True)
    for name in ("list", "run-once"):
        leaf = jsub.add_parser(name)
        leaf.add_argument("--config-dir", default=argparse.SUPPRESS)
    for name in ("show", "approve", "cancel"):
        jsp = jsub.add_parser(name)
        jsp.add_argument("job_id")
        jsp.add_argument("--config-dir", default=argparse.SUPPRESS)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pxx", description="Productive-X daemon/CLI")
    p.add_argument("--version", action="version", version=f"pxx {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    common = _common
    sp = sub.add_parser("init"); common(sp)
    sp.add_argument("--non-interactive", action="store_true")
    sp = sub.add_parser("doctor"); common(sp)
    sp.add_argument("--json", action="store_true")
    for name in ("install-host", "uninstall-host"):
        sp = sub.add_parser(name); common(sp)
        sp.add_argument("--browser", choices=["chrome", "chromium"])
        if name == "install-host":
            sp.add_argument("--extension-id")
            sp.add_argument("--dry-run", action="store_true")
    sp = sub.add_parser("serve"); common(sp)
    _add_dashboard(sub, common)
    _add_jobs(sub, common)
    sp = sub.add_parser("capture"); common(sp)
    sp.add_argument("--file", required=True)
    sp = sub.add_parser("submit"); common(sp)
    sp.add_argument("--proposal", required=True)
    sp.add_argument("--idempotency-key", required=True)
    sp.add_argument("--input-file")
    sp = sub.add_parser("examples"); common(sp)
    sp.add_argument("kind", choices=["playbooks", "sources"])
    sp.add_argument("name")
    return p

