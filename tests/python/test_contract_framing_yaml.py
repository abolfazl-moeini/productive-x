"""F3-contract framing, F1-contract strict YAML, F2 stale revision (store level)."""
import io
import struct

import pytest

from pxx.adapters.framing import FrameError, read_frame, write_frame
from pxx.adapters.yamlstrict import load_yaml_strict


class ChunkyReader:
    """Yields at most 3 bytes per read to simulate segmented reads."""
    def __init__(self, data: bytes):
        self._buf = io.BytesIO(data)

    def read(self, n=-1):
        return self._buf.read(3 if n < 0 or n > 3 else n)


@pytest.mark.contract
def test_f3_contract_split_frame_and_size_cap():
    buf = io.BytesIO()
    write_frame(buf, {"v": 1, "request_id": "r1", "op": "hello", "body": {}})
    payload = buf.getvalue()
    out = read_frame(ChunkyReader(payload))
    assert out["op"] == "hello"
    big = io.BytesIO(struct.pack("=I", 300_000) + b"{}")
    with pytest.raises(FrameError):
        read_frame(big)
    eof = io.BytesIO(payload[:5])
    with pytest.raises(FrameError):
        read_frame(eof)
    bad = io.BytesIO(struct.pack("=I", 2) + b"\xff\xff")
    with pytest.raises(FrameError):
        read_frame(bad)


@pytest.mark.contract
def test_f1_contract_yaml_rejects_duplicate_keys_and_unknown_tags():
    with pytest.raises(Exception):
        load_yaml_strict("a: 1\na: 2\n")
    with pytest.raises(Exception):
        load_yaml_strict("a: !evil 1\n")
    assert load_yaml_strict("a: 1\nb: [x, y]\n") == {"a": 1, "b": ["x", "y"]}


@pytest.mark.contract
def test_f1_contract_schemas_committed_and_current():
    # Regenerate in-memory and compare with contracts/v1 on disk.
    from pxx.core.contracts import SCHEMA_MODELS
    from pxx.core.profiles import PROFILE_SCHEMAS
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parents[2] / "contracts" / "v1"
    for name, model in {**SCHEMA_MODELS, **PROFILE_SCHEMAS}.items():
        on_disk = json.loads((root / f"{name}.schema.json").read_text())
        assert on_disk == model.model_json_schema(), name


@pytest.mark.contract
def test_f1_contract_shared_fixtures_python_side():
    import json
    from pathlib import Path
    from pxx.core.contracts import DecisionResult, SourceItem
    root = Path(__file__).resolve().parents[2] / "contracts" / "v1" / "fixtures"
    valid = json.loads((root / "source-item.valid.json").read_text())
    assert SourceItem.model_validate(valid).item_id == "story-7"
    invalid = json.loads((root / "source-item.invalid.json").read_text())
    with pytest.raises(Exception):
        SourceItem.model_validate(invalid)
    decision = json.loads((root / "decision-result.valid.json").read_text())
    assert DecisionResult.model_validate(decision).results[0].outcome_kind == "abstain"
