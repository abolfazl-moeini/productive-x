import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "packages" / "pxx" / "src"))

from pxx.core.contracts import Candidate, SourceItem  # noqa: E402
from pxx.core.profiles import PlaybookProfile  # noqa: E402

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture
def now():
    return NOW


def make_item(**over):
    base = dict(
        schema_version=1, source_id="reader.custom", source_revision=1,
        item_id="item-1", revision=1, observed_at=NOW,
        text="Quarterly report is out", links=["https://example.org/news/1"],
        relations=[], attributes={"kind": "news"},
    )
    base.update(over)
    return SourceItem(**base)


def make_playbook(**over):
    base = dict(
        schema_version=1, id="knowledge.save", revision=1, priority=10,
        match={"all": [{"field": "links.host", "op": "host_is", "value": "example.org"}]},
        actions={"save": dict(
            runner="local.python", approval="required",
            input_schema={"type": "object",
                          "properties": {"title": {"type": "string", "maxLength": 120},
                                         "text": {"type": "string"},
                                         "links": {"type": "array"}},
                          "required": ["title"], "additionalProperties": False},
            limits={"timeout_s": 20, "max_output_bytes": 16384},
            capabilities={"workspace": "isolated", "network": "none"})},
    )
    base.update(over)
    return PlaybookProfile(**base)


CANDIDATE = Candidate(playbook_id="knowledge.save", action_id="save", playbook_revision=1)
