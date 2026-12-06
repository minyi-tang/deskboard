import json
import os

import pytest

from deskboard import config
from deskboard.agent import pi, triage
from deskboard.sources import triage as triage_source


def read(path):
    with open(path) as f:
        return f.read()


def enabled():
    cfg, _ = config.from_dict({"agent": {"enabled": True}})
    return cfg


def test_extract_json_reads_a_bare_object():
    assert triage.extract_json('{"needsYou": []}') == {"needsYou": []}


def test_extract_json_tolerates_a_fence_and_prose():
    text = 'Here you go:\n```json\n{"needsYou": [{"title": "a } in a string"}]}\n```\nDone.'
    assert triage.extract_json(text) == {"needsYou": [{"title": "a } in a string"}]}


def test_extract_json_skips_braces_that_are_not_json():
    assert triage.extract_json('I used {curly} words. {"leftOut": "x"}') == {"leftOut": "x"}


def test_extract_json_handles_escaped_quotes():
    assert triage.extract_json('{"a": "he said \\"hi\\" {"}') == {"a": 'he said "hi" {'}


def test_extract_json_raises_when_there_is_no_object():
    for text in ("", "no json here", "[1, 2, 3]", '{"unterminated": '):
        with pytest.raises(ValueError):
            triage.extract_json(text)


def test_clean_keeps_known_fields_and_drops_unsafe_links():
    raw = {
        "needsYou": [
            {
                "source": "Gmail",
                "title": "Reply to Dana",
                "detail": "Budget",
                "url": "https://mail.google.com/x",
                "action": "Reply",
                "extra": "dropped",
            },
            {
                "source": "carrier-pigeon",
                "title": "Odd source",
                "url": "javascript:alert(1)",
                "action": "Run",
            },
            {"title": "File link", "url": "file:///etc/passwd"},
            {"detail": "no title"},
            "junk",
        ],
        "somethingElse": {"run": "rm -rf"},
    }
    out = triage.clean(raw, generated_at="2026-01-01T09:00:00+00:00")
    assert out == {
        "generatedAt": "2026-01-01T09:00:00+00:00",
        "needsYou": [
            {
                "source": "gmail",
                "title": "Reply to Dana",
                "detail": "Budget",
                "url": "https://mail.google.com/x",
                "action": "Reply",
            },
            {"source": "mail", "title": "Odd source", "detail": ""},
            {"source": "mail", "title": "File link", "detail": ""},
        ],
    }


def test_clean_caps_counts_and_lengths():
    raw = {
        "needsYou": [
            {
                "title": "t" * 300,
                "detail": "d" * 500,
                "url": "https://x.example",
                "action": "a" * 50,
            }
        ]
        * 9,
        "canWait": [{"title": "later", "when": "Friday"}] * 9,
        "today": {"next": [{"title": "n", "time": "14:00"}] * 9},
        "leftOut": "x" * 200,
        "missing": ["calendar"] * 9,
    }
    out = triage.clean(raw)
    assert len(out["needsYou"]) == 6 and len(out["canWait"]) == 4 and len(out["today"]["next"]) == 3
    first = out["needsYou"][0]
    assert (len(first["title"]), len(first["detail"]), len(first["action"])) == (90, 180, 16)
    assert len(out["leftOut"]) == 80 and len(out["missing"]) == 6


def test_clean_today_clamps_progress_and_only_trusts_a_true_suggested():
    raw = {
        "today": {
            "now": {"title": "Design review", "progress": 7},
            "next": [
                {"title": "a", "suggested": "yes"},
                {"title": "b", "suggested": True},
                {"note": "no title"},
            ],
        }
    }
    today = triage.clean(raw)["today"]
    assert today["now"]["progress"] == 1.0
    assert [n["suggested"] for n in today["next"]] == [False, True]
    assert (
        "progress"
        not in triage.clean({"today": {"now": {"title": "x", "progress": True}}})["today"]["now"]
    )


def test_clean_survives_wrong_shapes():
    out = triage.clean(
        {"needsYou": "everything", "canWait": "later", "today": [], "missing": "all"}
    )
    assert out["needsYou"] == []
    assert set(out) == {"generatedAt", "needsYou"}


def test_run_is_a_no_op_while_the_agent_is_off(support, capsys):
    cfg, _ = config.from_dict({})

    def boom(*args):
        raise AssertionError("must not run pi while off")

    assert triage.run(cfg, runner=boom) == triage.EXIT_OFF
    assert os.listdir(support) == []


def test_run_writes_a_cleaned_file_and_passes_pi_the_prompt(support, capsys):
    seen = {}

    def fake(settings, system_prompt, message, cwd):
        seen.update(prompt=system_prompt, message=message, cwd=cwd, tools=settings["tools"])
        return '```json\n{"needsYou": [{"title": "Reply to Dana", "url": "http://insecure"}], "x": 1}\n```'

    assert triage.run(enabled(), runner=fake) == triage.EXIT_WRITTEN
    written = json.loads(read(os.path.join(support, triage_source.TRIAGE_FILE)))
    assert written["needsYou"] == [{"source": "mail", "title": "Reply to Dana", "detail": ""}]
    assert "x" not in written
    assert os.path.exists(seen["prompt"]) and seen["prompt"].endswith("triage.md")
    assert seen["message"].startswith("Run the triage now. The local time is ")
    assert seen["cwd"] == support
    assert seen["tools"] == "mcp__gmail__*,mcp__calendar__*"


def test_a_failed_run_keeps_the_last_good_file_and_records_why(support, capsys):
    good = os.path.join(support, triage_source.TRIAGE_FILE)
    with open(good, "w") as f:
        f.write('{"generatedAt": "2026-01-01T09:00:00+00:00", "needsYou": []}')

    def broken(*args):
        raise pi.PiError("pi exited with 1: not logged in")

    assert triage.run(enabled(), runner=broken) == triage.EXIT_FAILED
    assert json.loads(read(good))["generatedAt"] == "2026-01-01T09:00:00+00:00"
    error = read(os.path.join(support, triage.ERROR_FILE))
    assert "PiError: pi exited with 1: not logged in" in error
    assert not [n for n in os.listdir(support) if n.endswith(".tmp")]

    # An answer with no JSON is a failure too, and the next good run clears the error file.
    assert (
        triage.run(enabled(), runner=lambda *a: "I could not reach the mailbox.")
        == triage.EXIT_FAILED
    )
    assert triage.run(enabled(), runner=lambda *a: '{"needsYou": []}') == triage.EXIT_WRITTEN
    assert not os.path.exists(os.path.join(support, triage.ERROR_FILE))
