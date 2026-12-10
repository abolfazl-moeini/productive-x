"""Process runner: typed argv, shell=False, env allowlist, stdin JSON.

v0.1 executes synchronously inside start() (foreground mode) and returns the
final TurnResult from poll(). Output is bounded and redacted before storage.
"""
from __future__ import annotations

import os
import selectors
import signal
import subprocess
import time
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
                if env_key in os.environ:
                    env[env_key] = os.environ[env_key]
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
            proc = subprocess.Popen(
                [plan.executable, *plan.argv], cwd=str(workspace),
                env=self._env(plan), shell=False, start_new_session=True,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE)
        except OSError as exc:
            return Result.err(ErrorCode.UNAVAILABLE, f"process start failed: {exc}")
        try:
            stdout, stderr = self._communicate(proc, stdin_data, timeout_s, plan)
            result = self._result_from(proc, plan, stdout, stderr)
        except subprocess.TimeoutExpired:
            self._kill_tree(proc)
            result = self._timeout_result()
        except OSError:
            self._kill_tree(proc)
            result = TurnResult(status="unknown", error_code="process_io_failed")
        finally:
            self._close_pipes(proc)
        return self._store(attempt_id, result)

    @staticmethod
    def _communicate(proc, stdin_data, timeout_s, plan):
        deadline = time.monotonic() + timeout_s
        limits = {proc.stdout: min(plan.limits.get("max_output_bytes", 16384), 16384),
                  proc.stderr: 4096}
        if plan.secret_refs:
            limits = dict.fromkeys(limits, 0)
        output = {file: bytearray() for file in limits}
        with selectors.DefaultSelector() as events:
            for file in limits:
                events.register(file, selectors.EVENT_READ)
            if stdin_data:
                events.register(proc.stdin, selectors.EVENT_WRITE)
            else:
                proc.stdin.close()
            remaining = memoryview(stdin_data)
            while events.get_map():
                ready = events.select(max(0.0, deadline - time.monotonic()))
                if not ready or time.monotonic() >= deadline:
                    raise subprocess.TimeoutExpired(proc.args, timeout_s)
                for key, mask in ready:
                    file = key.fileobj
                    if mask & selectors.EVENT_WRITE:
                        remaining = ProcessRunner._write_input(events, file, remaining)
                        continue
                    chunk = os.read(file.fileno(), 8192)
                    if chunk:
                        output[file].extend(chunk[:max(0, limits[file] - len(output[file]))])
                    else:
                        events.unregister(file)
            proc.wait(timeout=max(0.0, deadline - time.monotonic()))
        return bytes(output[proc.stdout]), bytes(output[proc.stderr])

    @staticmethod
    def _write_input(events, file, remaining):
        try:
            remaining = remaining[os.write(file.fileno(), remaining[:4096]):]
        except BrokenPipeError:
            remaining = remaining[:0]
        if not remaining:
            events.unregister(file)
            file.close()
        return remaining

    @staticmethod
    def _close_pipes(proc):
        for file in (proc.stdin, proc.stdout, proc.stderr):
            file.close()
        try:
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            proc.kill()

    @staticmethod
    def _kill_tree(proc) -> None:
        # start_new_session puts the child in its own process group, so the
        # whole tree (including grandchildren) dies together on timeout.
        try:
            if hasattr(os, "killpg"):
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
        except OSError:
            try:
                proc.kill()
            except OSError:
                pass

    def _store(self, attempt_id: str, result: TurnResult) -> Result[RunHandle]:
        handle = RunHandle(attempt_id=attempt_id, external_id=None)
        self._results[attempt_id] = result
        self._handles[attempt_id] = handle
        return Result.ok(handle)

    def _result_from(self, proc, plan, stdout: bytes, stderr: bytes) -> TurnResult:
        # TurnResult bounds output at 16384/4096; align the plan cap to it so a
        # large max_output_bytes can never raise a validation error mid-run.
        cap = min(int(plan.limits.get("max_output_bytes", 16384)), 16384)
        stdout_text = redact_text(stdout.decode("utf-8", "replace"))[:cap]
        stderr_text = redact_text(stderr.decode("utf-8", "replace"))[:4096]
        return TurnResult(
            status="succeeded" if proc.returncode == 0 else "failed",
            exit_code=proc.returncode, stdout_redacted=stdout_text,
            stderr_redacted=stderr_text,
            error_code=None if proc.returncode == 0 else "process_failed")

    def _timeout_result(self) -> TurnResult:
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
        # Runs are synchronous: by cancel time the attempt is already final.
        # Report the real outcome instead of fabricating "cancelled", which
        # would corrupt durable Job state if ever wired to finish_run.
        result = self._results.get(handle.attempt_id)
        if result is None:
            return Result.ok(TurnResult(status="unknown",
                                        error_code="unknown_attempt"))
        return Result.ok(result)

    def recover(self, handle: RunHandle) -> Result[TurnResult]:
        return self.poll(handle)
