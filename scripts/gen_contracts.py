"""Generate contracts/v1/*.schema.json + types.ts from Pydantic models."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages" / "pxx" / "src"))

from pxx.core.contracts import SCHEMA_MODELS  # noqa: E402
from pxx.core.profiles import PROFILE_SCHEMAS  # noqa: E402

OUT = ROOT / "contracts" / "v1"


def ts_type(annotation) -> str:
    text = str(annotation)
    mapping = [
        ("str", "string"), ("int", "number"), ("bool", "boolean"),
        ("float", "number"), ("datetime", "string"), ("list", "unknown[]"),
        ("dict", "Record<string, unknown>"), ("Any", "unknown"),
    ]
    for py, ts in mapping:
        if py in text:
            return ts
    return "unknown"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    models = {**SCHEMA_MODELS, **PROFILE_SCHEMAS}
    lines = ["// Generated from Pydantic contracts by scripts/gen_contracts.py — do not edit."]
    for name in sorted(models):
        model = models[name]
        schema = model.model_json_schema()
        (OUT / f"{name}.schema.json").write_text(
            json.dumps(schema, indent=2, sort_keys=True) + "\n")
        iface = "".join(
            ch.title() if ch == "-" else ch for ch in name.split("-"))
        lines.append(f"\nexport interface {iface} {{")
        for field_name, field in model.model_fields.items():
            optional = "?" if field.is_required() is False else ""
            lines.append(f"  {field_name}{optional}: {ts_type(field.annotation)};")
        lines.append("}")
    (OUT / "types.ts").write_text("\n".join(lines) + "\n")
    print(f"wrote {len(models)} schemas to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
