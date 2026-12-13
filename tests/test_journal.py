"""The journal: one line per Needs you item, the three states, and what the board does with them."""

import json
import os
import shutil
import stat
import subprocess
import time

import pytest

from deskboard import board, cli, config, journal, snooze
from tests.conftest import NOW, assistant, user, write_log

EMPTY = {"waiting": [], "running": [], "done": []}
MINUTE = 60
DAY = 86400
BACK = 30 * MINUTE
ALL = {journal.AGENT, journal.GITHUB, journal.TRIAGE}
# NOW in UTC.
TODAY, YESTERDAY, TOMORROW = "2027-01-15", "2027-01-14", "2027-01-16"
HOSTILE = "'\"><img src=x onerror=alert(1)> --> <!-- $(rm -rf ~) `id`"

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


@pytest.fixture(autouse=True)
def utc(monkeypatch):
    """Days and clock times in the files are local; the tests read them in UTC."""
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def item(title="Reply on the contract draft", source="gmail", mark=board.UNMARKED):
    return {"id": snooze.token("item", title), "mark": mark, "title": title, "source": source}


def settled(entries, items, now=NOW, reporting=ALL, back=BACK):
    return journal.settle(entries, items, reporting, now, back)[0]


def state_of(entries, it):
    return entries[it["id"]]["state"]


def opened(entries, it, at=NOW):
    """The entries after the user used the item's button at ``at``."""
    entry = dict(entries[it["id"]], state=journal.AWAY, at=int(at), why="opened")
    return dict(entries, **{it["id"]: entry})


def no_git(settings=None):
    return dict(config.DEFAULTS["journal"], git=False, **(settings or {}))


def file_text(support, day=TODAY):
    with open(journal.path_of(support, day), encoding="utf-8") as f:
        return f.read()


def write_file(support, text, day=TODAY):
    os.makedirs(journal.folder_of(support), exist_ok=True)
    with open(journal.path_of(support, day), "w", encoding="utf-8") as f:
        f.write(text)


# The three states and every move between them.


def test_a_new_item_gets_a_line_that_needs_you():
    mail = item()
    entries, changes = journal.settle({}, [mail], ALL, NOW, BACK)
    assert entries[mail["id"]] == {
        "id": mail["id"],
        "state": journal.OPEN,
        "title": "Reply on the contract draft",
        "mark": mail["mark"],
        "at": int(NOW),
        "kind": journal.TRIAGE,
        "why": "new",
    }
    assert changes == [("new", "Reply on the contract draft")]
    assert journal.settle(entries, [mail], ALL, NOW + 20, BACK) == (entries, [])


def test_an_item_you_opened_stays_away_until_the_time_is_up():
    mail = item()
    entries = opened(settled({}, [mail]), mail)
    assert state_of(settled(entries, [mail], NOW + BACK - 1), mail) == journal.AWAY
    back, changes = journal.settle(entries, [mail], ALL, NOW + BACK, BACK)
    assert (state_of(back, mail), back[mail["id"]]["why"]) == (journal.OPEN, "waiting")
    assert back[mail["id"]]["at"] == int(NOW + BACK)
    assert changes == [("waiting", mail["title"])]


def test_an_item_you_opened_comes_back_at_once_when_it_changes():
    asked = item("Which database?", "agent", snooze.token("Which database?", NOW))
    entries = opened(settled({}, [asked]), asked)
    again = dict(asked, mark=snooze.token("Which database?", NOW + 300))
    back = settled(entries, [again], NOW + 301)
    assert (state_of(back, asked), back[asked["id"]]["why"]) == (journal.OPEN, "changed")
    assert back[asked["id"]]["mark"] == again["mark"]


@pytest.mark.parametrize("was", [journal.OPEN, journal.AWAY])
def test_an_item_its_source_no_longer_lists_is_done(was):
    mail = item()
    entries = settled({}, [mail])
    if was == journal.AWAY:
        entries = opened(entries, mail)
    after, changes = journal.settle(entries, [], ALL, NOW + 600, BACK)
    assert (state_of(after, mail), after[mail["id"]]["why"]) == (journal.DONE, "gone")
    assert changes == [("gone", mail["title"])]
    # A done line stays done and is not written again.
    assert journal.settle(after, [], ALL, NOW + 900, BACK) == (after, [])


def test_an_item_missing_from_a_source_that_did_not_answer_is_left_alone():
    mail, pull = item(), item("Review: Add a cache", "github")
    entries = opened(settled({}, [mail, pull]), mail)
    # Mail was not read this time; GitHub answered and no longer lists the pull request.
    after = settled(entries, [], NOW + 600, reporting={journal.GITHUB})
    assert (state_of(after, mail), state_of(after, pull)) == (journal.AWAY, journal.DONE)


def test_a_done_item_that_is_listed_again_needs_you_again():
    pull = item("Checks are failing: Cache the price lookup", "github")
    done = settled(settled({}, [pull]), [], NOW + 600)
    back = settled(done, [pull], NOW + 3600)
    assert (state_of(back, pull), back[pull["id"]]["why"]) == (journal.OPEN, "again")


def test_lines_keep_their_order_and_new_items_go_last():
    first, second, third = item("One"), item("Two"), item("Three")
    entries = settled({}, [first, second])
    after = settled(entries, [third, second, first], NOW + 20)
    assert [e["title"] for e in after.values()] == ["One", "Two", "Three"]


def test_a_finished_session_you_looked_at_is_never_settled_away():
    line = {
        "id": "a" * 16,
        "state": journal.DONE,
        "title": "Claude: Price cache",
        "mark": journal.UNMARKED,
        "at": int(NOW),
        "kind": journal.SESSION,
        "why": "looked",
    }
    assert settled({line["id"]: line}, [item()], NOW + DAY)[line["id"]] == line


def test_an_item_of_the_wrong_shape_gets_no_line():
    assert settled({}, [dict(item(), id="x; rm -rf ~"), dict(item("Two"), mark=None)]) == {}


# The file: what a person reads, and what the board reads back.


def test_the_file_reads_like_a_to_do_list():
    mail, pull, asked = item(), item("Review: Add a cache", "github"), item("Which port?", "agent")
    entries = settled({}, [mail, pull, asked], NOW - 2 * 3600)
    entries = opened(entries, pull, NOW - 600)
    entries = settled(entries, [mail, pull], NOW)
    text = journal.render(TODAY, entries)
    assert text.startswith("# 2027-01-15\n\n")
    visible = [line.split(" <!--")[0] for line in text.splitlines()[2:]]
    assert visible == [
        "- [ ] Reply on the contract draft",
        "- [>] Review: Add a cache (07:50, you opened it)",
        "- [x] Which port? (08:00, no longer listed)",
    ]
    assert journal.parse(text) == entries


@pytest.mark.parametrize(
    "title",
    [
        "Review: Fix the parser (part 2)",
        "回复 Dana 关于预算的邮件",
        HOSTILE,
        "A title (10:40, you opened it)",
        "x" * 400,
        "",
    ],
)
@pytest.mark.parametrize("why", ["new", "opened", "gone"])
def test_any_title_survives_being_written_and_read(title, why):
    entry = {
        "id": "a" * 16,
        "state": journal.AWAY,
        "title": journal.tidy(title),
        "mark": "b" * 16,
        "at": int(NOW),
        "kind": journal.GITHUB,
        "why": why,
    }
    line = journal.line_of(entry, TODAY)
    assert "\n" not in line and len(entry["title"]) <= journal.TITLE_CHARS
    assert journal.parse_line(line) == entry


def test_a_line_carried_from_another_day_says_which_day():
    entry = dict(settled({}, [item()], NOW - DAY)[item()["id"]], state=journal.AWAY, why="opened")
    assert journal.line_of(entry, TODAY).startswith(
        "- [>] Reply on the contract draft (Jan 14 08:00, you opened it) <!--"
    )
    assert journal.parse_line(journal.line_of(entry, TODAY)) == entry


def test_a_title_stays_as_it_was_when_the_clock_moves_to_another_time_zone(support, monkeypatch):
    mail, pull = item(), item("Review: Add a cache", "github")
    journal.current(support, [mail, pull], ALL, NOW, no_git())
    assert journal.opened(support, mail["id"], mail["mark"], NOW + 60, git=False)
    assert "(08:01, you opened it)" in file_text(support)
    # The same file read on a clock nine hours ahead: the words say the new time, the title is the same.
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    time.tzset()
    entries = journal.read(support, TODAY)
    assert [e["title"] for e in entries.values()] == [mail["title"], pull["title"]]
    assert journal.opened(support, pull["id"], pull["mark"], NOW + 120, git=False)
    lines = [line.split(" <!--")[0] for line in file_text(support).splitlines()[2:]]
    assert lines == [
        "- [>] Reply on the contract draft (17:01, you opened it)",
        "- [>] Review: Add a cache (17:02, you opened it)",
    ]


def test_lines_that_are_not_the_boards_are_skipped_and_the_rest_are_kept():
    good = journal.line_of(settled({}, [item()])[item()["id"]], TODAY)
    text = "\n".join(
        [
            "# My own heading",
            "- [ ] a line of my own, with no comment",
            "- [ ] wrong id <!-- xyz %s 1 github new -->" % ("b" * 16),
            "- [ ] unknown kind <!-- %s %s 1 carrier-pigeon new -->" % ("a" * 16, "b" * 16),
            "- [ ] unknown reason <!-- %s %s 1 github because -->" % ("a" * 16, "b" * 16),
            "- [?] unknown state <!-- %s %s 1 github new -->" % ("a" * 16, "b" * 16),
            "<!-- %s %s 1 github new -->" % ("a" * 16, "b" * 16),
            "* [X] " + good[6:],
            "\x00\x01 binary",
        ]
    )
    (entry,) = journal.parse(text).values()
    assert (entry["title"], entry["state"]) == ("Reply on the contract draft", journal.DONE)


@pytest.mark.parametrize(
    "text", ["", "not a list", "\x00\xff" * 64, "- [ ] " + "x" * 600_000, "{}", "- [>] <!-- -->"]
)
def test_a_file_that_cannot_be_read_holds_nothing_and_never_raises(support, text):
    write_file(support, text)
    assert journal.read(support, TODAY) == {}
    day = journal.current(support, [item()], ALL, NOW, no_git())
    assert [e["title"] for e in day["entries"].values()] == ["Reply on the contract draft"]
    assert file_text(support).count("\n- [ ] ") == 1


def test_a_folder_where_the_file_should_be_still_never_raises(support):
    os.makedirs(journal.path_of(support, TODAY))
    assert journal.read(support, TODAY) == {}
    # The board draws as it does without a journal.
    assert journal.current(support, [item()], ALL, NOW, no_git()) is None


def test_the_folder_and_its_files_are_the_users_only(support):
    journal.current(support, [item()], ALL, NOW, no_git())
    folder = journal.folder_of(support)
    assert stat.S_IMODE(os.stat(folder).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(journal.path_of(support, TODAY)).st_mode) == 0o600
    assert sorted(os.listdir(folder)) == [TODAY + ".md"]


def test_a_collect_writes_only_when_something_changed(support):
    assert journal.current(support, [], ALL, NOW, no_git()) == {"entries": {}, "looked": set()}
    assert not os.path.exists(journal.folder_of(support)), "an empty day has no file"
    journal.current(support, [item()], ALL, NOW, no_git())
    path = journal.path_of(support, TODAY)
    os.utime(path, (NOW - 999, NOW - 999))
    journal.current(support, [item()], ALL, NOW + 20, no_git())
    assert os.stat(path).st_mtime == NOW - 999
    journal.current(support, [item(), item("Two")], ALL, NOW + 40, no_git())
    assert os.stat(path).st_mtime != NOW - 999


def test_a_collect_that_cannot_write_still_never_raises(support, monkeypatch):
    def refuse(*args, **kwargs):
        raise PermissionError("read-only")

    monkeypatch.setattr(journal, "write", refuse)
    assert journal.current(support, [item()], ALL, NOW, no_git()) is None


def test_a_collect_that_cannot_get_the_lock_reads_and_leaves_the_file_alone(support, monkeypatch):
    journal.current(support, [item()], ALL, NOW, no_git())
    before = file_text(support)

    class Busy:
        def __enter__(self):
            return False

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(journal, "locked", lambda support, wait: Busy())
    day = journal.current(support, [item(), item("Two")], ALL, NOW + 20, no_git())
    assert len(day["entries"]) == 2
    assert file_text(support) == before


# A new day.


def test_a_new_day_starts_with_what_the_last_one_left_open(support):
    mail, pull, asked = item(), item("Review: Add a cache", "github"), item("Which port?", "agent")
    journal.current(support, [mail, pull, asked], ALL, NOW, no_git())
    assert journal.opened(support, pull["id"], pull["mark"], NOW + 60, git=False)
    journal.current(support, [mail, pull], ALL, NOW + 120, no_git())
    yesterday = file_text(support)

    # The next morning mail has not been read yet; GitHub still lists the pull request.
    morning = NOW + DAY
    day = journal.current(support, [pull], {journal.GITHUB}, morning, no_git())
    assert file_text(support) == yesterday, "the old file is history and is not touched"
    lines = [line.split(" <!--")[0] for line in file_text(support, TOMORROW).splitlines()[2:]]
    assert lines == [
        "- [ ] Reply on the contract draft",
        # It was opened a day ago, so its time is up.
        "- [ ] Review: Add a cache (08:00, still waiting)",
    ]
    assert set(day["entries"]) == {mail["id"], pull["id"]}


def test_a_file_from_long_ago_is_not_carried_over(support):
    journal.current(support, [item()], ALL, NOW, no_git())
    later = NOW + (journal.CARRY_DAYS + 2) * DAY
    assert journal.current(support, [], set(), later, no_git())["entries"] == {}


def test_a_line_whose_source_stays_silent_is_dropped_after_a_week(support):
    mail, pull = item(), item("Review: Add a cache", "github")
    journal.current(support, [mail, pull], ALL, NOW, no_git())
    # Mail is never read again. GitHub goes on listing the pull request, unchanged.
    for day in range(1, journal.CARRY_DAYS + 3):
        today = journal.current(support, [pull], {journal.GITHUB}, NOW + day * DAY, no_git())
        assert pull["id"] in today["entries"], day
        assert (mail["id"] in today["entries"]) == (day <= journal.CARRY_DAYS), day
    # The line that stayed is the one it always was, not a new one each morning.
    assert today["entries"][pull["id"]]["at"] == int(NOW)


def test_a_day_with_more_lines_than_a_file_holds_is_not_written_again_and_again(
    support, monkeypatch
):
    monkeypatch.setattr(journal, "MAX_ENTRIES", 5)
    first = [item("Item %d" % n) for n in range(4)]
    journal.current(support, first, ALL, NOW, no_git())
    # Three of them are done, and four new ones come: seven lines of history and three that are open.
    rest = [item("Item %d" % n) for n in range(3, 8)]
    day = journal.current(support, rest, ALL, NOW + 60, no_git())
    assert [e["title"] for e in day["entries"].values()] == ["Item %d" % n for n in range(3, 8)]
    assert journal.read(support, TODAY) == day["entries"], "the oldest done lines made room"
    # More open items than the file holds: the newest are left out, and nothing is rewritten.
    crowd = rest + [item("Item %d" % n) for n in range(8, 12)]
    written = []
    monkeypatch.setattr(journal, "write", lambda *args: written.append(args))
    again = journal.current(support, crowd, ALL, NOW + 120, no_git())
    assert again["entries"] == day["entries"] and written == []


def test_only_day_files_count_as_days(support):
    journal.current(support, [item()], ALL, NOW, no_git())
    for name in ("notes.md", "2027-13-99.txt", ".day-tmp", "2027-01-15.md.bak"):
        write_file(support, "- [ ] x", name[:-3] if name.endswith(".md") else name)
    os.makedirs(os.path.join(journal.folder_of(support), ".git"))
    assert journal.days(support) == [TODAY]


# What the user does.


def test_opening_an_item_marks_its_line(support):
    mail = item()
    journal.current(support, [mail], ALL, NOW, no_git())
    assert journal.opened(support, mail["id"], mail["mark"], NOW + 2400, git=False) is True
    assert "- [>] Reply on the contract draft (08:40, you opened it) <!--" in file_text(support)
    day = journal.current(support, [mail], ALL, NOW + 2420, no_git())
    assert journal.away(day["entries"][mail["id"]], mail["mark"])


def test_changing_a_line_back_by_hand_brings_the_item_back(support):
    mail = item()
    journal.current(support, [mail], ALL, NOW, no_git())
    assert journal.opened(support, mail["id"], mail["mark"], NOW + 60, git=False)
    write_file(support, file_text(support).replace("- [>] ", "- [ ] "))
    day = journal.current(support, [mail], ALL, NOW + 120, no_git())
    assert not journal.away(day["entries"][mail["id"]], mail["mark"])
    # And it stays back: the next collects leave the line alone.
    assert journal.current(support, [mail], ALL, NOW + 140, no_git()) == day


def test_opening_refuses_what_is_not_on_the_board(support):
    mail = item()
    journal.current(support, [mail], ALL, NOW, no_git())
    before = file_text(support)
    # Another item, a mark from before the item changed, and an item that is already done.
    assert journal.opened(support, "c" * 16, mail["mark"], NOW, git=False) is False
    assert journal.opened(support, mail["id"], "c" * 16, NOW, git=False) is False
    assert file_text(support) == before
    journal.current(support, [], ALL, NOW + 60, no_git())
    assert journal.opened(support, mail["id"], mail["mark"], NOW + 90, git=False) is False
    for bad in ("", "x; rm -rf ~", "A" * 16, None):
        with pytest.raises(ValueError):
            journal.opened(support, bad, mail["mark"], NOW, git=False)
        with pytest.raises(ValueError):
            journal.opened(support, mail["id"], bad, NOW, git=False)
        with pytest.raises(ValueError):
            journal.looked(support, bad, "A title", NOW, git=False)


def test_a_session_you_looked_at_is_remembered_for_as_long_as_it_could_be_shown(support):
    key = snooze.token("done", "s1", int(NOW - 600))
    assert journal.looked(support, key, "Claude: " + HOSTILE, NOW, git=False) is True
    assert "- [x] Claude: '\"><img" in file_text(support)
    assert journal.looked_at(support, NOW + 60, NOW - 6 * 3600) == {key}
    # The next day it is in yesterday's file, and a look back of six hours still reaches it.
    assert journal.looked_at(support, NOW + 17 * 3600, NOW + 11 * 3600) == {key}
    assert journal.looked_at(support, NOW + DAY + 3600, NOW + DAY - 5 * 3600) == set()


# The history: a git repository of its own.


def git(support, *args):
    done = subprocess.run(
        ["git", "-C", journal.folder_of(support), *args], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


@needs_git
def test_every_change_is_one_commit_and_nothing_else_is_done_with_git(
    support, monkeypatch, tmp_path
):
    # The user's own git settings: a work address, signing and a hook. None of them may be used.
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    (hooks / "pre-commit").write_text("#!/bin/sh\nexit 1\n")
    (hooks / "pre-commit").chmod(0o755)
    home_config = tmp_path / "gitconfig"
    home_config.write_text(
        "[user]\n\tname = Someone\n\temail = someone@work.example\n\tsigningkey = ABCDEF\n"
        "[commit]\n\tgpgsign = true\n[core]\n\thooksPath = %s\n" % hooks
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home_config))
    settings = config.DEFAULTS["journal"]
    mail, pull = item(), item("Review: Add a cache", "github")

    journal.current(support, [mail, pull], ALL, NOW, settings)
    journal.current(support, [mail, pull], ALL, NOW + 20, settings)
    assert journal.opened(support, pull["id"], pull["mark"], NOW + 60)
    journal.current(support, [mail], ALL, NOW + 120, settings)
    key = snooze.token("done", "s1", int(NOW))
    assert journal.looked(support, key, "Claude: Price cache", NOW + 180)

    subjects = git(support, "log", "--reverse", "--format=%s").splitlines()
    assert subjects == [
        "New: Reply on the contract draft, and 1 more",
        "Opened: Review: Add a cache",
        "Done: Review: Add a cache",
        "Looked at: Claude: Price cache",
    ]
    assert "New: Review: Add a cache" in git(support, "log", "--reverse", "--format=%b")
    assert set(git(support, "log", "--format=%an <%ae> %cn <%ce>").splitlines()) == {
        "Deskboard <deskboard@localhost> Deskboard <deskboard@localhost>"
    }
    assert git(support, "remote") == ""
    assert git(support, "status", "--porcelain") == ""
    assert git(support, "ls-files") == TODAY + ".md"


@needs_git
def test_a_new_day_is_committed_with_what_it_started_from(support):
    settings = config.DEFAULTS["journal"]
    journal.current(support, [item()], ALL, NOW, settings)
    journal.current(support, [item(), item("Two")], ALL, NOW + DAY, settings)
    assert git(support, "log", "-1", "--format=%B").splitlines() == [
        "Start 2027-01-16 with 1 left open, and 1 more",
        "",
        "Start 2027-01-16 with 1 left open",
        "New: Two",
    ]


def test_nothing_a_source_wrote_is_ever_an_argument_to_git(support):
    calls = []

    def runner(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, "", "")

    journal.current(support, [item(HOSTILE)], ALL, NOW, no_git())
    assert journal.commit(support, "New: " + HOSTILE, runner=runner, binary="/usr/bin/git") is True
    folder = journal.folder_of(support)
    assert [command[7:] for command, _ in calls] == [
        ["init", "-q"],
        ["config", "user.name", "Deskboard"],
        ["config", "user.email", "deskboard@localhost"],
        ["add", "-A", "--", "."],
        ["commit", "-q", "-F", "-"],
    ]
    for command, kwargs in calls:
        assert command[:7] == [
            "/usr/bin/git",
            "-C",
            folder,
            "-c",
            "core.hooksPath=" + os.devnull,
            "-c",
            "commit.gpgsign=false",
        ]
        assert not any("img" in part or "rm -rf" in part for part in command)
        assert kwargs["env"]["GIT_CONFIG_GLOBAL"] == os.devnull
        assert kwargs["env"]["GIT_TERMINAL_PROMPT"] == "0"
        assert kwargs["timeout"] == journal.GIT_SECONDS and "shell" not in kwargs
    assert calls[-1][1]["input"] == "New: " + HOSTILE
    assert "remote" not in json.dumps([c for c, _ in calls]) and "push" not in json.dumps(
        [c for c, _ in calls]
    )


@pytest.mark.parametrize(
    "failure",
    [
        subprocess.CalledProcessError(1, "git"),
        subprocess.TimeoutExpired("git", 5),
        FileNotFoundError("git"),
        PermissionError("git"),
    ],
)
def test_a_git_that_fails_never_breaks_a_collect(support, monkeypatch, failure):
    def runner(command, **kwargs):
        raise failure

    monkeypatch.setattr(journal, "git_binary", lambda: "/usr/bin/git")
    monkeypatch.setattr(journal.subprocess, "run", runner)
    day = journal.current(support, [item()], ALL, NOW, config.DEFAULTS["journal"])
    assert len(day["entries"]) == 1
    assert "- [ ] Reply on the contract draft" in file_text(support)
    assert journal.opened(support, item()["id"], item()["mark"], NOW + 60) is True


def test_without_git_the_file_still_works(support, monkeypatch):
    monkeypatch.setattr(journal, "git_binary", lambda: None)
    day = journal.current(support, [item()], ALL, NOW, config.DEFAULTS["journal"])
    assert len(day["entries"]) == 1
    assert os.listdir(journal.folder_of(support)) == [TODAY + ".md"]


def test_the_macos_stub_is_not_taken_for_git(monkeypatch):
    monkeypatch.setattr(journal.shutil, "which", lambda name, path=None: "/usr/bin/git")
    monkeypatch.setattr(journal.sys, "platform", "darwin")
    monkeypatch.setattr(journal.os.path, "realpath", lambda path: path)
    monkeypatch.setattr(journal.os.path, "exists", lambda path: False)
    assert journal.git_binary() is None
    monkeypatch.setattr(journal.os.path, "exists", lambda path: "CommandLineTools" in path)
    assert journal.git_binary() == "/usr/bin/git"
    monkeypatch.setattr(journal.shutil, "which", lambda name, path=None: None)
    assert journal.git_binary() is None


# The board: what steps down, and what the headline counts.


def waiting(ask="Which database?", since=NOW - 240, session="s1"):
    return {
        "id": session,
        "tool": "Claude",
        "title": "Set up storage",
        "repo": "app",
        "url": None,
        "ask": ask,
        "since": since,
        "lastAt": since,
    }


def finished(session="d1", at=NOW - 600, title="Price cache"):
    return {
        "id": session,
        "tool": "Claude",
        "title": title,
        "repo": "app",
        "url": None,
        "session": None,
        "finishedAt": at,
        "note": "Done.",
    }


MAIL = {"title": "Reply to Dana", "detail": "Budget", "url": "https://mail.example.test/1"}


def drawn(day, agents=EMPTY, triage=None, now=NOW, **board_settings):
    cfg, _ = config.from_dict({"board": board_settings})
    return board.assemble(agents, {}, triage, now, cfg, day=day)


def day_with(needs, *away, looked=()):
    entries = settled({}, needs)
    for it in away:
        entries = opened(entries, it)
    return {"entries": entries, "looked": set(looked)}


def test_an_item_you_opened_steps_down_and_the_headline_stops_counting_it():
    agents = dict(EMPTY, waiting=[waiting()])
    triage = {"needsYou": [MAIL], "headline": "Dana is waiting."}
    asked, mail = board.build_needs_you(agents, {}, triage, NOW)

    state = drawn(day_with([asked, mail]), agents, triage)
    assert [n["title"] for n in state["needsYou"]] == ["Which database?", "Reply to Dana"]
    assert state["inProgress"] == []

    state = drawn(day_with([asked, mail], asked), agents, triage)
    assert [n["title"] for n in state["needsYou"]] == ["Reply to Dana"]
    (moving,) = state["inProgress"]
    assert (moving["title"], moving["since"]) == ("Which database?", int(NOW))
    assert moving["id"] == asked["id"] and moving["session"] is None
    assert state["headline"] == "One thing needs you."
    # The session is still waiting, so it stays in its lane.
    assert len(state["agents"]["waiting"]) == 1

    state = drawn(day_with([asked, mail], asked, mail), agents, triage)
    assert (state["needsYou"], len(state["inProgress"])) == ([], 2)
    assert state["headline"] == "Nothing needs you right now."


def test_the_agents_headline_is_dropped_once_something_stepped_down():
    triage = {"needsYou": [MAIL, dict(MAIL, title="Sign the lease")], "headline": "Two replies."}
    first, second = board.build_needs_you(EMPTY, {}, triage, NOW)
    assert drawn(day_with([first, second]), triage=triage)["headline"] == "Two replies."
    assert drawn(day_with([first, second], first), triage=triage)["headline"] == (
        "One thing needs you."
    )


def test_an_entry_for_an_older_mark_keeps_nothing_away():
    agents = dict(EMPTY, waiting=[waiting()])
    (asked,) = board.build_needs_you(agents, {}, None, NOW)
    day = day_with([asked], asked)
    day["entries"][asked["id"]]["mark"] = "c" * 16
    assert [n["id"] for n in drawn(day, agents)["needsYou"]] == [asked["id"]]


def test_a_wait_you_went_to_answer_is_not_announced_until_it_comes_back():
    agents = dict(EMPTY, waiting=[waiting(since=NOW - 3600)])
    (asked,) = board.build_needs_you(agents, {}, None, NOW)
    assert len(drawn(day_with([asked]), agents, notify=True)["notify"]) == 1
    assert drawn(day_with([asked], asked), agents, notify=True)["notify"] == []


def test_a_finished_session_you_looked_at_leaves_ready_to_review():
    agents = dict(EMPTY, done=[finished("d1"), finished("d2", NOW - 900, "Docs")])
    state = drawn(day_with([]), agents)
    keys = [s["key"] for s in state["agents"]["done"]]
    assert all(snooze.is_token(k) for k in keys) and len(set(keys)) == 2
    assert state["agents"]["total"] == 2

    state = drawn(day_with([], looked=[keys[0]]), agents)
    assert [s["title"] for s in state["agents"]["done"]] == ["Docs"]
    assert state["agents"]["total"] == 1
    # The same session finishing again later is a new finish, and is shown again.
    again = dict(EMPTY, done=[finished("d1", NOW - 60)])
    assert len(drawn(day_with([], looked=[keys[0]]), again)["agents"]["done"]) == 1


def test_a_finish_time_of_the_wrong_shape_still_gets_a_key():
    for at in (None, "soon", float("nan"), True):
        assert snooze.is_token(board.done_key({"id": "d1", "finishedAt": at}))


# End to end: the commands the shell runs, with collects in between.


@pytest.fixture
def config_file(tmp_path, projects, support):
    path = tmp_path / "config.toml"
    path.write_text(
        '[sources.claude_sessions]\nprojects_dir = "%s"\n'
        "[sources.copilot_sessions]\nenabled = false\n"
        "[sources.github]\nenabled = false\n"
        "[agent]\nenabled = true\ntriage_ttl_hours = 48\n"
        "[journal]\ngit = false\n" % projects
    )
    return str(path)


def collected(config_file, capsys):
    assert cli.main(["--config", config_file, "collect"]) == 0
    return json.loads(capsys.readouterr().out)


def read_mail(support, *mails):
    import datetime

    stamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with open(os.path.join(support, "triage.json"), "w") as f:
        json.dump({"generatedAt": stamp, "needsYou": list(mails)}, f)


def test_the_opened_command_steps_an_item_down_until_it_is_done(config_file, support, capsys):
    read_mail(support, MAIL, dict(MAIL, title="Sign the lease"))
    before = collected(config_file, capsys)
    assert before["headline"] == "Two things need you."
    dana, lease = before["needsYou"]

    assert cli.main(["--config", config_file, "journal", "opened", dana["id"], dana["mark"]]) == 0
    assert capsys.readouterr().out == "Noted.\n"
    after = collected(config_file, capsys)
    assert [n["title"] for n in after["needsYou"]] == ["Sign the lease"]
    assert [n["title"] for n in after["inProgress"]] == ["Reply to Dana"]
    assert after["headline"] == "One thing needs you."

    # The next reading of mail no longer lists it: it is done, and gone from the board.
    read_mail(support, dict(MAIL, title="Sign the lease"))
    done = collected(config_file, capsys)
    assert (len(done["needsYou"]), done["inProgress"]) == (1, [])
    assert cli.main(["--config", config_file, "journal", "show"]) == 0
    shown = capsys.readouterr().out
    assert "- [x] Reply to Dana (" in shown and "- [ ] Sign the lease <!--" in shown


def test_an_opened_item_that_is_still_waiting_comes_back(support, settings):
    settings["sources"]["github"]["enabled"] = False
    settings["agent"]["enabled"] = True
    settings["journal"]["git"] = False
    stamp = "2027-01-15T07:59:00+00:00"
    with open(os.path.join(support, "triage.json"), "w") as f:
        json.dump({"generatedAt": stamp, "needsYou": [MAIL]}, f)
    (dana,) = board.build_state(settings, now=NOW)["needsYou"]
    assert journal.opened(support, dana["id"], dana["mark"], NOW + 10, git=False)
    still = board.build_state(settings, now=NOW + 29 * MINUTE)
    assert (still["needsYou"], len(still["inProgress"])) == ([], 1)
    back = board.build_state(settings, now=NOW + 31 * MINUTE)
    assert ([n["title"] for n in back["needsYou"]], back["inProgress"]) == (["Reply to Dana"], [])
    assert "- [ ] Reply to Dana (08:31, still waiting)" in file_text(support)


def test_mail_that_stops_being_read_does_not_close_its_items(support, settings):
    settings["sources"]["github"]["enabled"] = False
    settings["journal"]["git"] = False
    with open(os.path.join(support, "triage.json"), "w") as f:
        json.dump({"generatedAt": "2027-01-15T07:59:00+00:00", "needsYou": [MAIL]}, f)
    assert len(board.build_state(settings, now=NOW)["needsYou"]) == 1
    # Three hours on the triage is too old to show. Its item is missing, not done.
    assert board.build_state(settings, now=NOW + 3 * 3600)["needsYou"] == []
    assert "- [ ] Reply to Dana <!--" in file_text(support)


def test_the_looked_command_takes_a_finished_session_out_of_the_lane(
    config_file, projects, support, capsys
):
    now = time.time()
    lines = [
        {"type": "custom-title", "customTitle": "Price cache"},
        user(now - 900, "cache the price lookup", cwd="/Users/me/code/app"),
        assistant(now - 300, "The lookup is cached and the tests pass.", stop="end_turn"),
    ]
    write_log(projects, "11111111-1111-4111-8111-111111111111", lines, mtime=now - 300)
    (session,) = collected(config_file, capsys)["agents"]["done"]
    assert snooze.is_token(session["key"])

    assert cli.main(["--config", config_file, "journal", "looked", session["key"]]) == 0
    capsys.readouterr()
    assert collected(config_file, capsys)["agents"]["done"] == []
    assert "- [x] Claude: Price cache (" in file_text(support, journal.day_of(now))
    # A key the board never handed out, and one that names nothing on it.
    assert cli.main(["--config", config_file, "journal", "looked", "x; rm -rf ~"]) == 2
    assert cli.main(["--config", config_file, "journal", "looked", "c" * 16]) == 1


def test_the_journal_commands_refuse_anything_but_what_the_board_hands_out(
    config_file, support, capsys
):
    for arguments in (["opened"], ["opened", "a" * 16], ["opened", "x; rm -rf ~", "b" * 16]):
        assert cli.main(["--config", config_file, "journal"] + arguments) == 2
    assert "id and mark" in capsys.readouterr().err
    assert cli.main(["--config", config_file, "journal", "opened", "a" * 16, "b" * 16]) == 1
    assert not os.path.exists(journal.folder_of(support))
    assert cli.main(["--config", config_file, "journal", "show"]) == 0
    assert capsys.readouterr().out.endswith("Nothing is written for today yet.\n")
    with pytest.raises(SystemExit):
        cli.main(["--config", config_file, "journal", "forget", "a" * 16])


def test_with_the_journal_off_the_board_is_as_it_was(tmp_path, projects, support, capsys):
    path = tmp_path / "config.toml"
    path.write_text(
        '[sources.claude_sessions]\nprojects_dir = "%s"\n'
        "[sources.github]\nenabled = false\n[journal]\nenabled = false\n" % projects
    )
    read_mail(support, MAIL)
    state = collected(str(path), capsys)
    assert state["inProgress"] is None and len(state["needsYou"]) == 1
    assert not os.path.exists(journal.folder_of(support))
    (dana,) = state["needsYou"]
    assert cli.main(["--config", str(path), "journal", "opened", dana["id"], dana["mark"]]) == 3
    assert "journal is off" in capsys.readouterr().err
    assert not os.path.exists(journal.folder_of(support))


def test_back_after_minutes_is_kept_within_a_range():
    cfg, warnings = config.from_dict({"journal": {"back_after_minutes": 0}})
    assert cfg["journal"]["back_after_minutes"] == 1.0
    assert "journal.back_after_minutes" in warnings[0]
