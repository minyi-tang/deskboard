import datetime
import json
import os

import pytest

from deskboard import board, cli, config
from deskboard.agent import note, pi
from deskboard.sources import note as notes
from tests.conftest import assistant, user, write_log

# Local times, because the note is about the user's day: a Monday, just after 18:00.
EVENING = datetime.datetime(2026, 3, 2, 18, 5).timestamp()
MORNING = datetime.datetime(2026, 3, 3, 9, 0).timestamp()
HOSTILE = "<img src=x onerror=alert(1)>"


def at(hour, minute=0, day=2):
    return datetime.datetime(2026, 3, day, hour, minute).timestamp()


def finished(projects, name, title, when, repo="app"):
    """A Claude session whose last turn ended at ``when``."""
    lines = [
        {"type": "custom-title", "customTitle": title},
        user(when - 600, "start", cwd="/Users/me/code/" + repo),
        assistant(when, "Done.", stop="end_turn"),
    ]
    write_log(projects, name, lines, mtime=when)


def waiting(projects, name, question, when):
    ask = {"questions": [{"question": question}]}
    lines = [
        user(when - 600, "start", cwd="/Users/me/code/app"),
        assistant(when, tools=[("q1", "AskUserQuestion", ask)], stop="tool_use"),
    ]
    write_log(projects, name, lines, mtime=when)


def github_cache(support, now, merged=()):
    """A fresh GitHub answer in the cache, so the source does not run gh."""
    summary = {
        "fetchedAt": now - 10,
        "openPRs": 1,
        "drafts": 0,
        "failing": [
            {
                "title": "Speed up the import",
                "url": "https://github.com/me/api/pull/1",
                "repo": "api",
            }
        ],
        "changesRequested": [],
        "approved": [],
        "reviewRequested": [],
        "reviewRequestedCount": 0,
        "assigned": [],
        "assignedCount": 0,
        "merged": list(merged),
    }
    with open(os.path.join(support, "github.json"), "w") as f:
        json.dump(summary, f)


@pytest.fixture
def day(projects, support, settings):
    """A made-up Monday: two sessions finished, one merged pull request, three things open."""
    finished(projects, "s-morning", "Tidy the docs", at(9, 30))
    finished(projects, "s-afternoon", "Fix the login bug", at(16, 0), repo="site")
    finished(projects, "s-yesterday", "Old work", at(22, 0, day=1))
    waiting(projects, "s-waiting", "Postgres or SQLite?", at(17, 30))
    merged = [
        {"title": "Add a cache", "url": "https://github.com/me/api/pull/3", "repo": "api"},
        {"title": "Merged on Sunday", "url": "https://github.com/me/api/pull/2", "repo": "api"},
    ]
    merged[0]["mergedAt"] = at(11)
    merged[1]["mergedAt"] = at(15, day=1)
    github_cache(support, EVENING, merged)
    with open(os.path.join(support, "todo.md"), "w") as f:
        f.write("- [ ] Call the bank\n")
    return settings


def never(*args):
    raise AssertionError("the agent is off: Pi must not run")


def saved(support, name="2026-03-02"):
    with open(os.path.join(support, "notes", name + ".json")) as f:
        return json.load(f)


def test_the_facts_are_the_day_as_the_board_knows_it(day):
    found = note.facts(day, EVENING)
    # A session that finished nine hours ago is past the board's window and still counts.
    assert [i["text"] for i in found["done"]] == [
        "Merged: Add a cache (api)",
        "Fix the login bug (Claude in site)",
        "Tidy the docs (Claude in app)",
    ]
    assert found["done"][0]["url"] == "https://github.com/me/api/pull/3"
    assert [i["text"] for i in found["open"]] == [
        "Postgres or SQLite?",
        "Checks are failing: Speed up the import",
        "To-do: Call the bank",
    ]
    # The longer look back is for the note only; the caller's settings are untouched.
    assert day["sources"]["claude_sessions"]["done_window_hours"] == 6.0


def test_with_the_agent_off_the_note_is_written_without_a_model(day, support, capsys):
    assert note.run(day, EVENING, runner=never) == 0
    written = saved(support)
    assert written["day"] == "2026-03-02" and written["generatedAt"] == EVENING
    assert written["wording"] == "board" and written["summary"] == ""
    assert len(written["done"]) == 3 and len(written["open"]) == 3
    # Tomorrow starts with what the board ranks first.
    assert written["tomorrow"][0] == "Postgres or SQLite?"
    assert "3 done, 3 open" in capsys.readouterr().out


def test_a_note_is_written_once_a_day_at_the_configured_time(day, support, capsys):
    assert notes.due(at(17, 59), "18:00", support) is False
    assert note.run(day, at(17, 59), runner=never) == 0
    assert notes.days(support) == [] and "No note is due" in capsys.readouterr().out
    assert notes.due(EVENING, "18:00", support) is True
    assert note.run(day, EVENING, runner=never) == 0
    first = saved(support)
    # Later the same evening nothing is due, so the note is not written twice.
    assert notes.due(at(23, 0), "18:00", support) is False
    assert note.run(day, at(23, 0), runner=never) == 0
    assert saved(support) == first
    # The next evening it is due again.
    assert notes.due(at(18, 0, day=3), "18:00", support) is True


def test_an_empty_or_odd_time_means_no_note(support):
    for value in ("", "25:00", "6pm", "18:60"):
        assert notes.due(EVENING, value, support) is False


def test_the_agent_only_chooses_the_words(day, support):
    day["agent"]["enabled"] = True
    seen = {}

    def runner(settings, prompt, message, cwd):
        seen.update(prompt=prompt, message=message, cwd=cwd)
        answer = {
            "summary": "Two sessions finished and one pull request merged.",
            "tomorrow": ["Answer the storage question"],
            "done": [{"text": "Invented work"}],
        }
        return "```json\n%s\n```" % json.dumps(answer)

    assert note.run(day, EVENING, runner=runner) == 0
    written = saved(support)
    assert written["wording"] == "agent"
    assert written["summary"] == "Two sessions finished and one pull request merged."
    assert written["tomorrow"] == ["Answer the storage question"]
    # The lists stay the board's facts whatever the model returns.
    assert "Invented work" not in json.dumps(written)
    assert len(written["done"]) == 3
    assert seen["prompt"] == pi.prompt_path("note") and os.path.exists(seen["prompt"])
    assert seen["cwd"] == support
    assert "Tidy the docs" in seen["message"] and "https://" not in seen["message"]


def test_a_hostile_answer_is_cut_down_to_plain_capped_text(day, support):
    day["agent"]["enabled"] = True
    answer = {
        "summary": HOSTILE + " x" * 400,
        "tomorrow": [HOSTILE * 20, 7, {"text": "an object"}, "two", "three", "four"],
        "day": "1999-01-01",
        "generatedAt": 1,
        "open": [{"text": "run this", "url": "javascript:alert(1)"}],
        "extra": {"anything": True},
    }
    assert note.run(day, EVENING, runner=lambda *a: json.dumps(answer)) == 0
    written = saved(support)
    assert set(written) == {
        "day",
        "generatedAt",
        "summary",
        "done",
        "open",
        "tomorrow",
        "wording",
    }
    assert written["day"] == "2026-03-02" and written["generatedAt"] == EVENING
    assert len(written["summary"]) <= notes.SUMMARY_CHARS
    assert len(written["tomorrow"]) == 3
    assert all(len(line) <= notes.ITEM_CHARS for line in written["tomorrow"])
    assert all(isinstance(line, str) for line in written["tomorrow"])
    assert "javascript:" not in json.dumps(written)


def test_when_pi_fails_the_note_keeps_the_boards_words(day, support, capsys):
    day["agent"]["enabled"] = True

    def runner(*args):
        raise pi.PiError("pi exited with 1: not logged in")

    assert note.run(day, EVENING, runner=runner) == 0
    assert "not logged in" in capsys.readouterr().err
    written = saved(support)
    assert written["wording"] == "board" and written["tomorrow"][0] == "Postgres or SQLite?"
    for answer in ("no json here", '{"summary": 3, "tomorrow": "all of it"}'):
        os.remove(notes.note_path(support, "2026-03-02"))
        assert note.run(day, EVENING, runner=lambda *a, answer=answer: answer) == 0
        assert saved(support)["wording"] == "board"


def test_nothing_open_means_nothing_to_start_with(support, settings):
    settings["sources"]["github"]["enabled"] = False
    settings["agent"]["enabled"] = True
    answer = json.dumps({"summary": "A quiet day.", "tomorrow": ["Invent a task"]})
    assert note.run(settings, EVENING, runner=lambda *a: answer) == 0
    written = saved(support)
    assert (written["done"], written["open"], written["tomorrow"]) == ([], [], [])
    assert written["summary"] == "A quiet day."


def test_a_note_that_cannot_be_written_is_an_error_not_a_crash(day, support, capsys):
    with open(os.path.join(support, "notes"), "w") as f:
        f.write("a file where the folder should be")
    assert note.run(day, EVENING, runner=never) == 1
    assert capsys.readouterr().err.strip()


def test_clean_keeps_known_fields_and_https_links_only():
    raw = {
        "day": "2026-03-02",
        "generatedAt": 5,
        "summary": ["not", "text"],
        "done": [
            {"text": "ok", "url": "https://example.test/a", "html": "<b>"},
            {"text": "bad link", "url": "file:///etc/passwd"},
            {"text": ""},
            {"url": "https://example.test/no-text"},
            "a bare line",
            None,
        ]
        + [{"text": "item %d" % n} for n in range(30)],
        "open": "everything",
        "tomorrow": "everything",
        "wording": HOSTILE,
    }
    out = notes.clean(raw)
    assert out["done"][:3] == [
        {"text": "ok", "url": "https://example.test/a"},
        {"text": "bad link"},
        {"text": "a bare line"},
    ]
    assert len(out["done"]) == notes.MAX_ITEMS
    assert (out["open"], out["tomorrow"], out["summary"], out["wording"]) == ([], [], "", "board")
    for broken in (None, [], {"day": "today", "generatedAt": 5}, {"day": "2026-03-02"}):
        assert notes.clean(broken) is None
    assert notes.clean({"day": "2026-03-02", "generatedAt": True}) is None


def test_the_board_shows_the_note_the_next_morning_until_dismissed(day, support):
    assert note.run(day, EVENING, runner=never) == 0
    day["sources"]["github"]["enabled"] = False
    # Not on the evening it was written: it is for the morning after.
    tonight = board.build_state(day, now=at(21))
    assert tonight["note"] is None and tonight["timers"]["noteDue"] is False
    state = board.build_state(day, now=MORNING)
    assert state["note"]["day"] == "2026-03-02"
    assert state["note"]["tomorrow"][0] == "Postgres or SQLite?"
    assert state["timers"]["noteDue"] is False
    assert notes.dismiss(MORNING, support) == "2026-03-02"
    assert board.build_state(day, now=MORNING)["note"] is None
    assert notes.dismiss(MORNING, support) is None
    # Dismissing Monday's note does not hide Tuesday's.
    assert note.run(day, at(18, 30, day=3), runner=never) == 0
    assert board.build_state(day, now=at(9, day=4))["note"]["day"] == "2026-03-03"


def test_a_collect_says_when_the_note_is_due(support, settings):
    settings["sources"]["github"]["enabled"] = False
    assert board.build_state(settings, now=at(17))["timers"]["noteDue"] is False
    assert board.build_state(settings, now=EVENING)["timers"]["noteDue"] is True
    settings["agent"]["note_time"] = ""
    assert board.build_state(settings, now=EVENING)["timers"]["noteDue"] is False


def test_an_old_note_goes_away_by_itself(day, support):
    assert note.run(day, EVENING, runner=never) == 0
    assert notes.latest(at(9, day=5), support)["day"] == "2026-03-02"
    assert notes.latest(at(9, day=7), support) is None


def test_a_note_file_is_cleaned_again_when_it_is_read(support):
    os.makedirs(os.path.join(support, "notes"))
    raw = {
        "day": "2026-03-02",
        "generatedAt": EVENING,
        "open": [{"text": "x" * 500, "url": "javascript:alert(1)"}],
        "script": HOSTILE,
    }
    with open(notes.note_path(support, "2026-03-02"), "w") as f:
        json.dump(raw, f)
    with open(notes.note_path(support, "2026-03-01"), "w") as f:
        f.write("{not json")
    # A file that claims another day than its name, and names that are not days.
    with open(notes.note_path(support, "2026-02-28"), "w") as f:
        json.dump(dict(raw, day="2026-03-02"), f)
    with open(os.path.join(support, "notes", "..%2Fevil.json"), "w") as f:
        json.dump(raw, f)
    shown = notes.latest(MORNING, support)
    assert "script" not in shown and "url" not in shown["open"][0]
    assert len(shown["open"][0]["text"]) == notes.ITEM_CHARS
    assert notes.days(support) == ["2026-02-28", "2026-03-01", "2026-03-02"]
    assert notes.read(support, "2026-03-01") is None and notes.read(support, "2026-02-28") is None
    with open(os.path.join(support, "notes", "dismissed"), "w") as f:
        f.write("not a day")
    assert notes.latest(MORNING, support) is not None


def test_note_time_is_checked_in_the_config():
    cfg, warnings = config.from_dict({"agent": {"note_time": " 07:30 "}})
    assert cfg["agent"]["note_time"] == "07:30" and warnings == []
    cfg, warnings = config.from_dict({"agent": {"note_time": ""}})
    assert cfg["agent"]["note_time"] == "" and warnings == []
    cfg, warnings = config.from_dict({"agent": {"note_time": "6pm"}})
    assert cfg["agent"]["note_time"] == "18:00"
    assert warnings == [
        "agent.note_time must look like 18:00, or be empty for no note; using 18:00"
    ]
    cfg, warnings = config.from_dict({"agent": {"note_time": 18}})
    assert cfg["agent"]["note_time"] == "18:00" and len(warnings) == 1


def test_the_note_command_writes_shows_and_dismisses(tmp_path, projects, support, capsys):
    path = tmp_path / "config.toml"
    path.write_text(
        '[sources.claude_sessions]\nprojects_dir = "%s"\n[sources.github]\nenabled = false\n'
        '[agent]\nnote_time = ""\n' % projects
    )
    base = ["--config", str(path), "note"]
    assert cli.main(base + ["show"]) == 0
    assert "No note has been written yet." in capsys.readouterr().out
    # With no note time nothing is ever due, and "now" writes one anyway.
    assert cli.main(base) == 0
    assert "No note is due" in capsys.readouterr().out
    assert cli.main(base + ["now"]) == 0
    assert "0 done, 0 open" in capsys.readouterr().out
    assert cli.main(base + ["show"]) == 0
    out = capsys.readouterr().out
    assert "End-of-day note for" in out and "(nothing left open)" in out
    # Today's note is not on the board yet, so there is nothing to dismiss.
    assert cli.main(base + ["dismiss"]) == 0
    assert "not showing a note" in capsys.readouterr().out
