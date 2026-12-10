"""Release gate: layer suites + clean-room install of the exact wheel."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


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
    if "0.1.0" not in version.stdout:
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
    return True


def main() -> int:
    for layer in ("fast", "contract", "security", "dom"):
        run([sys.executable, "scripts/gate.py", layer])
    run(["uv", "build"])
    wheels = sorted((ROOT / "dist").glob("*.whl"))
    if not wheels:
        print("release gate: no wheel built")
        return 1
    wheel = wheels[-1]
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    if not clean_install_smoke(wheel):
        return 1
    report = {"artifact": wheel.name, "sha256": digest,
              "version": "0.1.0", "layers": ["fast", "contract", "security", "dom"],
              "clean_install_doctor": "ok"}
    (ROOT / "dist" / "release-report.json").write_text(
        json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
