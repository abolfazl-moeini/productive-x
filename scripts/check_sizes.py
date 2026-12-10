"""Size budgets: handwritten files <=300 lines, Python functions <=40."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX_FILE, MAX_FUNC = 300, 40
SKIP_PARTS = {"node_modules", ".venv", "dist", "__pycache__"}


def targets():
    for base in (ROOT / "packages" / "pxx" / "src", ROOT / "apps",
                 ROOT / "scripts"):
        for path in base.rglob("*"):
            if any(part in SKIP_PARTS for part in path.parts):
                continue
            if path.suffix in (".py", ".js", ".html", ".css") and path.is_file():
                yield path


def main() -> int:
    failures = []
    for path in targets():
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        if len(lines) > MAX_FILE:
            failures.append(f"{path.relative_to(ROOT)}: {len(lines)} lines > {MAX_FILE}")
        if path.suffix == ".py":
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    span = node.end_lineno - node.lineno + 1
                    if span > MAX_FUNC:
                        failures.append(
                            f"{path.relative_to(ROOT)}:{node.lineno} "
                            f"{node.name} spans {span} lines > {MAX_FUNC}")
    for failure in failures:
        print("FAIL", failure)
    print(f"checked sizes: {len(failures)} violation(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
