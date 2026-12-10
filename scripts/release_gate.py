"""Release gate: layer suites + clean-room install of the exact wheel."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]


def run(cmd, cwd=ROOT, env=None, check=True):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    proc = subprocess.run(cmd, cwd=cwd, env={**os.environ, **(env or {})},
                          capture_output=True, text=True)
    if proc.stdout:
        print(proc.stdout[-3000:])
    if proc.stderr:
        print(proc.stderr[-3000:], file=sys.stderr)
    if check and proc.returncode != 0:
        raise SystemExit(f"release gate failed: {cmd[0]} rc={proc.returncode}")
    return proc


def clean_install_smoke(wheel: Path) -> bool:
    with tempfile.TemporaryDirectory(prefix="pxx-release-") as tmp:
        return _smoke_in(Path(tmp), wheel)


def _smoke_in(tmp_path: Path, wheel: Path) -> bool:
    run(["uv", "venv", str(tmp_path / "venv")])
    run(["uv", "pip", "install", "--python",
         str(tmp_path / "venv" / "bin" / "python"), str(wheel)])
    env = {"HOME": str(tmp_path / "home"),
           "XDG_CONFIG_HOME": str(tmp_path / "xdg-config"),
           "XDG_DATA_HOME": str(tmp_path / "xdg-data"),
           "XDG_CACHE_HOME": str(tmp_path / "xdg-cache")}
    (tmp_path / "home").mkdir()
    pxx = tmp_path / "venv" / "bin" / "pxx"
    version = run([str(pxx), "--version"], env=env)
    if version.stdout.strip() != f"pxx {VERSION}":
        print("release gate: version mismatch in clean install")
        return False
    cfg = tmp_path / "cfg"
    run([str(pxx), "init", "--config-dir", str(cfg), "--non-interactive"], env=env)
    doctor = run([str(pxx), "doctor", "--config-dir", str(cfg), "--json"],
                 env=env, check=False)
    payload = json.loads(doctor.stdout)
    if doctor.returncode != 0 or not payload.get("ok"):
        print("release gate: doctor failed in clean install")
        print(doctor.stdout)
        return False
    python = pxx.with_name("python")
    extension = run([str(python), "-c",
                     "import pxx; from pathlib import Path; "
                     "print(Path(pxx.__file__).with_name('extension_static'))"],
                    cwd=tmp_path, env=env).stdout.strip()
    if not (Path(extension) / "manifest.json").is_file():
        print("release gate: installed extension is missing")
        return False
    run(["node", "tests/e2e/browser_smoke.mjs"],
        env={"PXX_TEST_PXX": str(pxx), "PXX_TEST_EXTENSION": extension})
    return True


def main() -> int:
    layers = ("fast", "contract", "security", "dom", "e2e")
    for layer in layers:
        run([sys.executable, "scripts/gate.py", layer],
            env={"PXX_E2E_BROWSER": "0"})
    with tempfile.TemporaryDirectory(prefix="pxx-candidate-") as candidate:
        run(["uv", "build", "--wheel", "--out-dir", candidate])
        wheels = list(Path(candidate).glob("*.whl"))
        if len(wheels) != 1:
            print("release gate: expected exactly one newly built wheel")
            return 1
        wheel = wheels[0]
        digest = wheel_digest(wheel)
        if not clean_install_smoke(wheel) or wheel_digest(wheel) != digest:
            return 1
        dist = ROOT / "dist"
        dist.mkdir(exist_ok=True)
        shutil.copyfile(wheel, dist / wheel.name)
        if wheel_digest(dist / wheel.name) != digest:
            return 1
        report = {"artifact": wheel.name, "sha256": digest, "version": VERSION,
                  "layers": layers, "clean_install_doctor": "ok",
                  "installed_browser_approval": "ok"}
        (dist / "release-report.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))
    return 0


def wheel_digest(path: Path) -> str:
    with path.open("rb") as payload:
        return hashlib.file_digest(payload, "sha256").hexdigest()


if __name__ == "__main__":
    raise SystemExit(main())
