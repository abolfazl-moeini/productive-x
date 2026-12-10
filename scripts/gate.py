"""Verification-layer gates: fail closed on zero/skipped/missing scenarios."""
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = {
    "fast": ["F0-fast", "F1-fast", "F4-fast"],
    "contract": ["F1-contract", "F3-contract", "F4-contract", "F5-contract"],
    "security": ["F1-security", "F4-security", "F5-security"],
    "dom": ["F2-dom"],
    "e2e": ["F4-e2e"],
}


def run(cmd, cwd=ROOT, env=None):
    print("+", " ".join(cmd), flush=True)
    full_env = {**os.environ, **(env or {})}
    proc = subprocess.run(cmd, cwd=cwd, env=full_env)
    return proc.returncode


def pytest_gate(layer: str) -> int:
    marker = {"fast": "fast", "contract": "contract",
              "security": "security", "e2e": "e2e"}[layer]
    report = ROOT / "build" / f"junit-{layer}.xml"
    report.parent.mkdir(exist_ok=True)
    rc = run([sys.executable, "-m", "pytest", "tests/python", "-m", marker,
              f"--junitxml={report}", "-q"])
    if rc != 0:
        return rc
    return check_junit(report, REQUIRED[layer])


def check_junit(report: Path, required: list[str]) -> int:
    if not report.exists():
        print("gate: junit report missing")
        return 1
    tree = ET.parse(report)
    tests = errors = failures = skipped = 0
    names = []
    for case in tree.iter("testcase"):
        tests += 1
        names.append(case.get("name") or "")
        if case.find("error") is not None:
            errors += 1
        if case.find("failure") is not None:
            failures += 1
        if case.find("skipped") is not None:
            skipped += 1
    blob = " ".join(names).lower().replace("_", "-")
    missing = [r for r in required if r.lower() not in blob]
    print(f"gate: tests={tests} failures={failures} errors={errors} "
          f"skipped={skipped} missing={missing}")
    if tests == 0 or failures or errors or skipped or missing:
        return 1
    return 0


def dom_gate() -> int:
    report = ROOT / "build" / "vitest-dom.json"
    report.parent.mkdir(exist_ok=True)
    rc = run(["npx", "vitest", "run", "tests/extension", "tests/dashboard",
              "--reporter=json", f"--outputFile={report}"])
    if rc != 0:
        return rc
    if not report.exists():
        print("gate: vitest report missing")
        return 1
    data = json.loads(report.read_text())
    passed = data.get("numPassedTests", 0)
    failed = data.get("numFailedTests", 0)
    pending = data.get("numPendingTests", 0) + data.get("numTodoTests", 0)
    names = " ".join(t.get("fullName", "") + " ".join(
        a.get("fullName", "") for a in t.get("assertionResults", []))
        for t in data.get("testResults", []))
    missing = [r for r in REQUIRED["dom"] if r.lower() not in names.lower()]
    print(f"gate(dom): passed={passed} failed={failed} pending={pending} "
          f"missing={missing}")
    if passed == 0 or failed or pending or missing:
        return 1
    return 0


def e2e_gate() -> int:
    rc = pytest_gate("e2e")
    if rc != 0:
        return rc
    if os.environ.get("PXX_E2E_BROWSER") == "1":
        rc = run(["node", "tests/e2e/browser_smoke.mjs"])
        if rc != 0:
            print("gate(e2e): browser smoke FAILED")
            return rc
        print("gate(e2e): browser smoke passed")
    else:
        print("gate(e2e): browser smoke skipped (set PXX_E2E_BROWSER=1); "
              "CLI vertical slice passed")
    return 0


def main() -> int:
    layer = sys.argv[1] if len(sys.argv) > 1 else "fast"
    if layer == "dom":
        return dom_gate()
    if layer == "e2e":
        return e2e_gate()
    if layer in REQUIRED:
        return pytest_gate(layer)
    print(f"unknown layer: {layer}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
