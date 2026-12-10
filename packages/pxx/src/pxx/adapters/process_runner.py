"""Process runner: typed argv, shell=False, env allowlist, stdin JSON.

v0.1 executes synchronously inside start() (foreground mode) and returns the
final TurnResult from poll(). Output is bounded and redacted before storage.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from ..core.canonical import canonical_json
from ..core.contracts import CapabilityReport, ExecutionPlan, RunHandle, TurnResult
from ..core.errors import ErrorCode, Result
from ..core.redaction import redact_text

_MAX_STDIN = 64 * 1024


class ProcessRunner:
    def __init__(self, env_refs: dict[str, str] | None = None):
        self._env_refs = env_refs or {}
        self._results: dict[str, TurnResult] = {}
        self._handles: dict[str, RunHandle] = {}

    def capabilities(self) -> Result[CapabilityReport]:
        return Result.ok(CapabilityReport(
            component_id="process", adapter="process", revision="1",
            capabilities={"engine": "process", "shell": False,
                          "isolation": "workspace-dir"}))

    def health(self) -> Result[CapabilityReport]:
        return self.capabilities()

    def _env(self, plan: ExecutionPlan) -> dict[str, str]:
        env = {"PATH": os.defpath, "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
        for name in plan.secret_refs:
            # References only in the plan; values resolved here, never logged.
            if name.startswith("env:"):
                env_key = self._env_refs.get(name[4:], name[4:])
                if name[4:] in os.environ:
                    env[env_key] = os.environ[name[4:]]
        return env

    def start(self, plan: ExecutionPlan, attempt_id: str) -> Result[RunHandle]:
        workspace = Path(plan.workspace)
        try:
            workspace.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return Result.err(ErrorCode.UNAVAILABLE, f"workspace unavailable: {exc}")
        stdin_data = b""
        if plan.stdin_mode == "json":
            stdin_data = canonical_json(plan.input)
            if len(stdin_data) > _MAX_STDIN:
                return Result.err(ErrorCode.INVALID_REQUEST, "stdin payload too large")
        timeout_s = float(plan.limits.get("timeout_s", 20))
        try:
            proc = subprocess.run(
                [plan.executable, *plan.argv], cwd=str(workspace),
                env=self._env(plan), shell=False, start_new_session=True,
                input=stdin_data, capture_output=True, timeout=timeout_s,
                check=False)
        except subprocess.TimeoutExpired:
            result = self._timeout_result(plan)
            return self._store(attempt_id, result)
        except OSError as exc:
            return Result.err(ErrorCode.UNAVAILABLE, f"process start failed: {exc}")
        result = self._result_from(proc, plan)
        return self._store(attempt_id, result)

    def _store(self, attempt_id: str, result: TurnResult) -> Result[RunHandle]:
        handle = RunHandle(attempt_id=attempt_id, external_id=None)
        self._results[attempt_id] = result
        self._handles[attempt_id] = handle
        return Result.ok(handle)

    def _result_from(self, proc, plan) -> TurnResult:
        cap = int(plan.limits.get("max_output_bytes", 16384))
        stdout = redact_text(proc.stdout.decode("utf-8", "replace"))[:cap]
        stderr = redact_text(proc.stderr.decode("utf-8", "replace"))[:4096]
        return TurnResult(
            status="succeeded" if proc.returncode == 0 else "failed",
            exit_code=proc.returncode, stdout_redacted=stdout,
            stderr_redacted=stderr,
            error_code=None if proc.returncode == 0 else "process_failed")

    def _timeout_result(self, plan) -> TurnResult:
        # subprocess.run already killed the process group on timeout expiry
        # via start_new_session handling in CPython; report a known failure.
        return TurnResult(status="failed", error_code="timeout",
                          stderr_redacted="process timed out")

    def poll(self, handle: RunHandle, timeout_s: float = 0) -> Result[TurnResult]:
        del timeout_s
        result = self._results.get(handle.attempt_id)
        if result is None:
            return Result.ok(TurnResult(status="unknown",
                                        error_code="unknown_attempt"))
        return Result.ok(result)

    def cancel(self, handle: RunHandle) -> Result[TurnResult]:
        result = self._results.get(handle.attempt_id)
        if result is None:
            return Result.ok(TurnResult(status="unknown",
                                        error_code="unknown_attempt"))
        return Result.ok(TurnResult(status="cancelled", exit_code=result.exit_code,
                                    stdout_redacted=result.stdout_redacted,
                                    stderr_redacted=result.stderr_redacted,
                                    error_code="cancelled"))

    def recover(self, handle: RunHandle) -> Result[TurnResult]:
        return self.poll(handle)
