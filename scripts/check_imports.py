"""Hexagonal boundary + zero-domain-vocabulary checks for core/ports."""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "packages" / "pxx" / "src" / "pxx"
FORBIDDEN = {
    "socket", "socketserver", "subprocess", "sqlite3", "fastapi", "uvicorn",
    "platformdirs", "http", "urllib.request", "asyncio",
}
BANNED_WORDS = re.compile(r"\b(twitter|x\.com|ocr\.evaluation|paper\.digest)\b",
                          re.IGNORECASE)


def main() -> int:
    failures = []
    for pkg in ("core", "ports"):
        for path in (CORE / pkg).glob("*.py"):
            text = path.read_text(encoding="utf-8")
            tree = ast.parse(text)
            for node in ast.walk(tree):
                module = None
                if isinstance(node, ast.Import):
                    module = node.names[0].name
                elif isinstance(node, ast.ImportFrom):
                    module = node.module or ""
                if module and (module.split(".")[0] in FORBIDDEN
                               or module.startswith("pxx.adapters")):
                    failures.append(f"{path}:{node.lineno} forbidden import {module}")
            if BANNED_WORDS.search(text):
                failures.append(f"{path}: domain vocabulary leak")
    for failure in failures:
        print("FAIL", failure)
    print(f"checked imports: {len(failures)} violation(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
