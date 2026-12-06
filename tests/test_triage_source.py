import json

from deskboard.sources import triage
from tests.conftest import NOW, iso


def write(support, value):
    with open(support + "/" + triage.TRIAGE_FILE, "w") as f:
        f.write(value if isinstance(value, str) else json.dumps(value))


def test_fresh_file_is_loaded_with_a_numeric_timestamp(support):
    write(support, {"generatedAt": iso(NOW - 600), "needsYou": [{"title": "x"}]})
    out = triage.load(NOW, 2.0, support)
    assert out["generatedAt"] == NOW - 600
    assert out["needsYou"] == [{"title": "x"}]


def test_old_file_is_ignored(support):
    write(support, {"generatedAt": iso(NOW - 3 * 3600), "needsYou": []})
    assert triage.load(NOW, 2.0, support) is None
    assert triage.load(NOW, 4.0, support) is not None


def test_missing_broken_or_unstamped_file_is_ignored(support):
    assert triage.load(NOW, 2.0, support) is None
    for bad in (
        "{not json",
        "[1, 2]",
        {"needsYou": []},
        {"generatedAt": "yesterday"},
        {"generatedAt": True},
    ):
        write(support, bad)
        assert triage.load(NOW, 2.0, support) is None
