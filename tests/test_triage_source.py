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


def write_error(support, text):
    with open(support + "/" + triage.ERROR_FILE, "w") as f:
        f.write(text)


def test_an_old_file_still_says_when_mail_was_last_read(support):
    write(support, {"generatedAt": iso(NOW - 3 * 3600), "needsYou": []})
    last = triage.read(support)
    assert triage.fresh(last, NOW, 2.0) is None
    assert triage.status(last, support) == {"generatedAt": NOW - 3 * 3600, "error": None}
    assert triage.status(None, support) == {"generatedAt": None, "error": None}


def test_the_last_error_is_the_reason_without_the_time_or_the_class_name(support):
    assert triage.last_error(support) is None
    write_error(support, "2026-01-01T09:00:00  PiError: pi exited with 1: not logged in\n")
    assert triage.last_error(support) == "pi exited with 1: not logged in"
    write_error(support, "2026-01-01T09:00:00  ValueError: no JSON object in the agent's answer\n")
    assert triage.last_error(support) == "no JSON object in the agent's answer"
    # A file in another shape is still one line of plain text, and an empty one still says so.
    write_error(support, "something\x1b[31m odd\nsecond line")
    assert triage.last_error(support) == "something [31m odd second line"
    write_error(support, "")
    assert triage.last_error(support) == "the reason was not recorded"


def test_the_last_error_is_clipped_to_one_short_line(support):
    write_error(support, "2026-01-01T09:00:00  PiError: pi exited with 1: " + "word\n" * 200)
    reason = triage.last_error(support)
    assert len(reason) <= triage.ERROR_CHARS
    assert "\n" not in reason and reason.endswith("…")


def test_the_last_error_never_shows_a_credential(support, monkeypatch):
    monkeypatch.setenv("HOME", "/Users/someone")
    secrets = [
        "Authorization: Bearer abc123def456ghi789",
        "request failed with api_key=sk-test-0123456789",
        'refused {"access_token": "ya29.madeup-value"}',
        "GET https://user:hunter2@example.com/feed failed",
        "bad key AKIAABCDEFGHIJKLMNOP1234 rejected",
        "password=correct-horse",
    ]
    leaks = [
        "abc123def456ghi789",
        "sk-test-0123456789",
        "ya29.madeup-value",
        "hunter2",
        "AKIAABCDEFGHIJKLMNOP1234",
        "correct-horse",
    ]
    for secret in secrets:
        write_error(support, "2026-01-01T09:00:00  PiError: pi exited with 1: " + secret)
        reason = triage.last_error(support)
        assert "***" in reason
        assert not [leak for leak in leaks if leak in reason]
    write_error(support, "2026-01-01T09:00:00  PiError: no config in /Users/someone/.pi/agent")
    assert triage.last_error(support) == "no config in ~/.pi/agent"
