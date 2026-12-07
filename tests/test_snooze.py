"""Setting Needs you items aside: the file, when an entry ends, and what the board hides."""

import datetime
import json
import os
import time

import pytest

from deskboard import board, cli, config, snooze
from tests.conftest import NOW

EMPTY = {"waiting": [], "running": [], "done": []}
HOUR = 3600
DAY = 86400


def waiting(ask="Which database?", since=NOW - 240, session="s1", tool="Claude"):
    return {
        "id": session,
        "tool": tool,
        "title": "Set up storage",
        "repo": "app",
        "url": None,
        "ask": ask,
        "since": since,
        "lastAt": since,
    }


def pr(title, n=1):
    return {"title": title, "url": "https://github.com/me/app/pull/%d" % n, "repo": "app"}


def needs(agents=EMPTY, gh=None, triage=None, now=NOW, group=2):
    return board.build_needs_you(agents, gh or {}, triage, now, group)


def one(**kwargs):
    (item,) = needs(**kwargs)
    return item


def shown(snoozes, now=NOW, **kwargs):
    return [n["title"] for n in board.set_aside(needs(now=now, **kwargs), snoozes, now)[0]]


def entry(item, until=None, seen=NOW):
    return {item["id"]: {"mark": item["mark"], "until": until, "seen": seen}}


@pytest.fixture
def utc(monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def at(hour, minute=0):
    """A time on the tests' day, in UTC."""
    day = datetime.datetime.fromtimestamp(NOW, datetime.timezone.utc).date()
    clock = datetime.time(hour, minute, tzinfo=datetime.timezone.utc)
    return datetime.datetime.combine(day, clock).timestamp()


# Ids and marks: the same thing keeps both from one collect to the next.


def test_an_item_keeps_its_id_and_mark_while_the_minutes_pass():
    first = one(agents=dict(EMPTY, waiting=[waiting()]))
    later = one(agents=dict(EMPTY, waiting=[waiting()]), now=NOW + 600)
    assert later["detail"] != first["detail"], "the detail counts the minutes"
    assert (later["id"], later["mark"]) == (first["id"], first["mark"])


def test_a_new_question_is_a_new_id_and_the_same_one_asked_again_a_new_mark():
    first = one(agents=dict(EMPTY, waiting=[waiting()]))
    other = one(agents=dict(EMPTY, waiting=[waiting(ask="Which port?", since=NOW)]))
    assert other["id"] != first["id"]
    again = one(agents=dict(EMPTY, waiting=[waiting(since=NOW)]))
    assert again["id"] == first["id"] and again["mark"] != first["mark"]


def test_two_sessions_that_ask_the_same_thing_are_two_items():
    both = needs(agents=dict(EMPTY, waiting=[waiting(), waiting(session="s2")]))
    assert both[0]["id"] != both[1]["id"]
    assert all(snooze.is_token(n["id"]) and snooze.is_token(n["mark"]) for n in both)


def test_a_mail_item_is_the_same_item_until_its_title_or_link_changes():
    def mail(title, detail="Budget", url="https://mail.example.test/1"):
        entry = {"source": "gmail", "title": title, "detail": detail, "url": url}
        return one(triage={"needsYou": [entry]})

    first = mail("Reply to Dana about the budget")
    # The model rewords the detail on every run; that alone must not bring the item back.
    reworded = mail("Reply to Dana about the budget", detail="She needs a number.")
    assert (reworded["id"], reworded["mark"]) == (first["id"], first["mark"])
    assert mail("Dana is still waiting for the budget")["id"] != first["id"]
    assert mail("Reply to Dana about the budget", url="https://mail.example.test/2")["id"] != (
        first["id"]
    )


def test_a_pull_request_is_a_new_item_when_it_is_here_for_a_new_reason():
    review = one(gh={"fetchedAt": NOW, "reviewRequested": [pr("Add cache")]})
    changes = one(gh={"fetchedAt": NOW, "changesRequested": [pr("Add cache")]})
    failing = one(gh={"fetchedAt": NOW, "failing": [pr("Add cache")]})
    assert len({review["id"], changes["id"], failing["id"]}) == 3


def test_the_line_for_many_failing_pull_requests_changes_with_the_set():
    def grouped(numbers):
        failing = [pr("Red %d" % n, n) for n in numbers]
        return one(gh={"fetchedAt": NOW, "failing": failing}, group=2)

    first, reordered = grouped([1, 2, 3]), grouped([3, 2, 1])
    assert (reordered["id"], reordered["mark"]) == (first["id"], first["mark"])
    # Still three, but not the same three.
    another = grouped([1, 2, 4])
    assert another["id"] == first["id"] and another["mark"] != first["mark"]


# What the board hides.


def test_a_snoozed_item_is_hidden_until_its_time_and_not_a_second_longer():
    agents = dict(EMPTY, waiting=[waiting()])
    item = one(agents=agents)
    snoozes = entry(item, until=NOW + HOUR)
    assert shown(snoozes, agents=agents) == []
    assert shown(snoozes, now=NOW + HOUR - 1, agents=agents) == []
    assert shown(snoozes, now=NOW + HOUR, agents=agents) == ["Which database?"]


def test_a_dismissed_item_stays_away_until_it_changes():
    agents = dict(EMPTY, waiting=[waiting()])
    snoozes = entry(one(agents=agents))
    assert shown(snoozes, now=NOW + 30 * DAY, agents=agents) == []
    # The session was answered and now asks something else.
    asks_again = dict(EMPTY, waiting=[waiting(ask="Which port?", since=NOW + 60)])
    assert shown(snoozes, now=NOW + 90, agents=asks_again) == ["Which port?"]
    # The same words asked again later are a new question too.
    repeats = dict(EMPTY, waiting=[waiting(since=NOW + 60)])
    assert shown(snoozes, now=NOW + 90, agents=repeats) == ["Which database?"]


def test_a_snoozed_item_comes_back_early_when_it_changes():
    agents = dict(EMPTY, waiting=[waiting()])
    snoozes = entry(one(agents=agents), until=NOW + HOUR)
    asks_again = dict(EMPTY, waiting=[waiting(ask="Which port?", since=NOW + 60)])
    assert shown(snoozes, now=NOW + 90, agents=asks_again) == ["Which port?"]


def test_only_the_item_set_aside_is_hidden_and_the_order_is_kept():
    agents = dict(EMPTY, waiting=[waiting()])
    gh = {"fetchedAt": NOW, "reviewRequested": [pr("Add cache", 1), pr("Drop flag", 2)]}
    everything = needs(agents=agents, gh=gh)
    snoozes = entry(everything[1])
    visible, hidden = board.set_aside(everything, snoozes, NOW)
    assert [n["title"] for n in visible] == ["Which database?", "Review: Drop flag"]
    assert hidden == 1
    assert board.set_aside(everything, None, NOW) == (everything, 0)


def test_the_headline_counts_only_what_is_shown():
    cfg, _ = config.from_dict({})
    agents = dict(EMPTY, waiting=[waiting()])
    gh = {"fetchedAt": NOW, "reviewRequested": [pr("Add cache", 1), pr("Drop flag", 2)]}
    everything = needs(agents=agents, gh=gh)

    def state(*hidden):
        snoozes = {}
        for n in hidden:
            snoozes.update(entry(everything[n]))
        return board.assemble(agents, gh, None, NOW, cfg, snoozes=snoozes)

    assert state()["headline"] == "Three things need you. One is holding up an agent."
    assert state()["setAside"] == 0
    one_gone = state(1)
    assert one_gone["headline"] == "Two things need you. One is holding up an agent."
    assert (len(one_gone["needsYou"]), one_gone["setAside"]) == (2, 1)
    # With the blocked session hidden, the sentence must not say an agent is held up.
    assert state(0)["headline"] == "Two things need you."
    nothing = state(0, 1, 2)
    assert nothing["headline"] == "Nothing needs you right now."
    assert (nothing["needsYou"], nothing["setAside"]) == ([], 3)
    # The session is still waiting; only its place in the queue is given up.
    assert len(nothing["agents"]["waiting"]) == 1


def test_the_agents_headline_is_dropped_once_something_is_set_aside():
    cfg, _ = config.from_dict({})
    mail = {"title": "Reply to Dana", "url": "https://mail.example.test/1"}
    triage = {"headline": "One reply is due today.", "needsYou": [mail]}
    assert board.assemble(EMPTY, {}, triage, NOW, cfg)["headline"] == "One reply is due today."
    snoozes = entry(one(triage=triage))
    state = board.assemble(EMPTY, {}, triage, NOW, cfg, snoozes=snoozes)
    assert state["headline"] == "Nothing needs you right now."


def test_a_wait_that_is_set_aside_is_not_announced_until_it_comes_back():
    cfg, _ = config.from_dict({"board": {"notify": True, "notify_after_minutes": 1}})
    agents = dict(EMPTY, waiting=[waiting(), waiting(session="s2", since=NOW - 300)])
    first, second = needs(agents=agents)

    def announced(snoozes, now=NOW, lanes=agents):
        state = board.assemble(lanes, {}, None, now, cfg, snoozes=snoozes)
        return [n["body"] for n in state["notify"]], len(state["needsYou"])

    assert announced(None) == (["Set up storage", "Set up storage"], 2)
    assert announced(entry(first, until=NOW + HOUR)) == (["Set up storage"], 1)
    both = dict(entry(first, until=NOW + HOUR), **entry(second))
    assert announced(both) == ([], 0)
    # The hour is up and the first session still waits: now it is announced.
    assert announced(both, now=NOW + HOUR) == (["Set up storage"], 1)
    # The dismissed session asks something new: that is a new wait.
    asks_again = dict(EMPTY, waiting=[waiting(session="s2", ask="Which port?", since=NOW + 60)])
    assert announced(both, now=NOW + 600, lanes=asks_again) == (["Set up storage"], 1)


# When a snooze ends.


def test_an_hour_is_an_hour_and_dismiss_has_no_end():
    assert snooze.until_for("hour", NOW) == NOW + HOUR
    assert snooze.until_for("dismiss", NOW) is None


def test_tomorrow_is_the_next_morning_in_local_time(utc):
    tomorrow_morning = at(8) + DAY
    assert snooze.until_for("tomorrow", at(9)) == tomorrow_morning
    assert snooze.until_for("tomorrow", at(23, 59)) == tomorrow_morning
    assert snooze.until_for("tomorrow", at(4)) == tomorrow_morning
    # In the small hours "tomorrow" is the morning that is about to come.
    assert snooze.until_for("tomorrow", at(3, 59)) == at(8)
    assert snooze.until_for("tomorrow", at(0)) == at(8)


def test_tomorrow_follows_the_clock_on_the_wall(monkeypatch):
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    time.tzset()
    try:
        # 20:00 UTC is 05:00 the next day in Tokyo, so the morning meant is a day and 3 h on.
        until = snooze.until_for("tomorrow", 20 * HOUR)
        assert until == 20 * HOUR + 27 * HOUR
    finally:
        monkeypatch.undo()
        time.tzset()


# The file.


def test_add_writes_an_entry_that_read_returns(support):
    snooze.add(support, "a" * 16, "b" * 16, "hour", NOW)
    snooze.add(support, "c" * 16, "d" * 16, "dismiss", NOW)
    assert snooze.read(support) == {
        "a" * 16: {"mark": "b" * 16, "until": NOW + HOUR, "seen": NOW},
        "c" * 16: {"mark": "d" * 16, "until": None, "seen": NOW},
    }
    with open(os.path.join(support, snooze.SNOOZE_FILE)) as f:
        assert json.load(f)["version"] == snooze.VERSION
    assert os.listdir(support) == [snooze.SNOOZE_FILE], "no temporary file is left behind"


def test_setting_the_same_item_aside_again_replaces_its_entry(support):
    snooze.add(support, "a" * 16, "b" * 16, "dismiss", NOW)
    snooze.add(support, "a" * 16, "e" * 16, "hour", NOW + 5)
    assert snooze.read(support) == {
        "a" * 16: {"mark": "e" * 16, "until": NOW + 5 + HOUR, "seen": NOW + 5}
    }


@pytest.mark.parametrize(
    "item_id, mark, choice",
    [
        ("", "b" * 16, "hour"),
        ("a" * 16, "", "hour"),
        ("A" * 16, "b" * 16, "hour"),
        ("a" * 15, "b" * 16, "hour"),
        ("a" * 16 + "\n", "b" * 16, "hour"),
        ("../../../etc/x", "b" * 16, "hour"),
        ("a" * 16, "b" * 16, "forever"),
        (7, "b" * 16, "hour"),
    ],
)
def test_add_refuses_what_the_board_never_hands_out(support, item_id, mark, choice):
    with pytest.raises(ValueError):
        snooze.add(support, item_id, mark, choice, NOW)
    assert os.listdir(support) == []


def test_clear_removes_the_file_and_is_fine_without_one(support):
    snooze.clear(support)
    snooze.add(support, "a" * 16, "b" * 16, "dismiss", NOW)
    snooze.clear(support)
    assert snooze.read(support) == {}
    assert os.listdir(support) == []


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not json",
        "[]",
        '{"items": []}',
        '{"items": {"zz": {"mark": "x", "until": null, "seen": 1}}}',
        '{"items": {"aaaaaaaaaaaaaaaa": "bbbbbbbbbbbbbbbb"}}',
        '{"items": {"aaaaaaaaaaaaaaaa": {"mark": "bbbbbbbbbbbbbbbb", "until": "soon", "seen": 1}}}',
        '{"items": {"aaaaaaaaaaaaaaaa": {"mark": "bbbbbbbbbbbbbbbb", "until": null}}}',
        '{"items": {"aaaaaaaaaaaaaaaa": {"mark": "bbbbbbbbbbbbbbbb", "until": true, "seen": 1}}}',
        '{"items": {"aaaaaaaaaaaaaaaa": {"mark": "bbbbbbbbbbbbbbbb", "until": NaN, "seen": 1}}}',
        "\xff\xfe",
    ],
)
def test_a_bad_file_hides_nothing_and_never_raises(support, text):
    with open(os.path.join(support, snooze.SNOOZE_FILE), "w", encoding="latin-1") as f:
        f.write(text)
    assert snooze.read(support) == {}
    assert snooze.current(support, [], NOW) == {}


def test_a_good_entry_is_kept_beside_a_bad_one(support):
    good = {"mark": "b" * 16, "until": None, "seen": NOW}
    with open(os.path.join(support, snooze.SNOOZE_FILE), "w") as f:
        json.dump({"items": {"a" * 16: good, "nope": good, "c" * 16: {"mark": 1}}}, f)
    assert snooze.read(support) == {"a" * 16: good}


def test_no_file_and_no_folder_hide_nothing(tmp_path):
    assert snooze.read(str(tmp_path / "missing")) == {}
    assert snooze.current(str(tmp_path / "missing"), [], NOW) == {}
    assert not (tmp_path / "missing").exists(), "a collect with nothing set aside writes nothing"


# Pruning: the file cannot grow forever.


def item(item_id, mark):
    return {"id": item_id, "mark": mark}


def test_prune_drops_what_is_over_changed_or_long_gone():
    entries = {
        "kept": {"mark": "m", "until": None, "seen": NOW},
        "ahead": {"mark": "m", "until": NOW + 1, "seen": NOW},
        "over": {"mark": "m", "until": NOW, "seen": NOW},
        "changed": {"mark": "old", "until": None, "seen": NOW},
        "away": {"mark": "m", "until": None, "seen": NOW - snooze.GONE_AFTER},
        "gone": {"mark": "m", "until": None, "seen": NOW - snooze.GONE_AFTER - 1},
    }
    items = [item("kept", "m"), item("ahead", "m"), item("changed", "new"), item("over", "m")]
    kept = snooze.prune(entries, items, NOW)
    assert sorted(kept) == ["ahead", "away", "kept"]
    assert kept["kept"] == entries["kept"], "an entry seen lately is not rewritten"


def test_an_item_that_changed_and_changed_back_is_not_hidden_again():
    entries = {"x": {"mark": "a", "until": None, "seen": NOW}}
    after_change = snooze.prune(entries, [item("x", "b")], NOW + 60)
    assert after_change == {}
    assert not snooze.hides(after_change.get("x"), "a", NOW + 120)


def test_an_item_that_is_missing_for_a_while_is_still_hidden_when_it_returns():
    # Mail is not read overnight and GitHub can be unreachable: gone is not the same as over.
    entries = {"x": {"mark": "a", "until": None, "seen": NOW}}
    kept = snooze.prune(entries, [], NOW + 2 * DAY)
    assert kept == entries
    assert snooze.hides(kept["x"], "a", NOW + 2 * DAY)


def test_an_item_still_on_the_board_keeps_its_entry_alive():
    entries = {"x": {"mark": "a", "until": None, "seen": NOW}}
    now = NOW
    for _ in range(40):
        now += DAY / 2
        entries = snooze.prune(entries, [item("x", "a")], now)
    assert entries["x"]["seen"] >= now - snooze.SEEN_EVERY
    # Once it has left the board for good, the entry follows after GONE_AFTER.
    assert snooze.prune(entries, [], now + snooze.GONE_AFTER + snooze.SEEN_EVERY + 1) == {}


def test_the_file_is_capped_and_keeps_what_was_seen_last():
    entries = {
        "%016x" % n: {"mark": "m", "until": None, "seen": NOW - n}
        for n in range(snooze.MAX_ENTRIES + 50)
    }
    kept = snooze.prune(entries, [], NOW)
    assert len(kept) == snooze.MAX_ENTRIES
    assert "%016x" % 0 in kept and "%016x" % (snooze.MAX_ENTRIES + 49) not in kept


def test_current_rewrites_the_file_only_when_something_was_pruned(support):
    path = os.path.join(support, snooze.SNOOZE_FILE)
    snooze.add(support, "a" * 16, "b" * 16, "hour", NOW)
    snooze.add(support, "c" * 16, "d" * 16, "dismiss", NOW)
    os.utime(path, (NOW, NOW))
    items = [item("a" * 16, "b" * 16), item("c" * 16, "d" * 16)]
    assert len(snooze.current(support, items, NOW + 60)) == 2
    assert os.path.getmtime(path) == NOW, "nothing changed, so nothing was written"
    assert sorted(snooze.current(support, items, NOW + HOUR)) == ["c" * 16]
    assert sorted(snooze.read(support)) == ["c" * 16]


def test_current_still_answers_when_the_folder_cannot_be_written(support, monkeypatch):
    snooze.add(support, "a" * 16, "b" * 16, "hour", NOW)

    def refuse(*args, **kwargs):
        raise PermissionError("read-only")

    monkeypatch.setattr(snooze, "write", refuse)
    assert snooze.current(support, [], NOW + HOUR) == {}


# End to end: the command the shell runs, then a collect.


@pytest.fixture
def config_file(tmp_path, projects, support):
    path = tmp_path / "config.toml"
    path.write_text(
        '[sources.claude_sessions]\nprojects_dir = "%s"\n'
        "[sources.copilot_sessions]\nenabled = false\n"
        "[sources.github]\nenabled = false\n" % projects
    )
    return str(path)


def collected(config_file, capsys):
    assert cli.main(["--config", config_file, "collect"]) == 0
    return json.loads(capsys.readouterr().out)


def test_the_snooze_command_hides_an_item_from_the_next_collect(config_file, support, capsys):
    mail = {"title": "Reply to Dana", "detail": "Budget", "url": "https://mail.example.test/1"}
    stamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with open(os.path.join(support, "triage.json"), "w") as f:
        json.dump({"generatedAt": stamp, "needsYou": [mail]}, f)
    before = collected(config_file, capsys)
    assert before["headline"] == "One thing needs you."
    (shown_item,) = before["needsYou"]

    assert cli.main(["snooze", "dismiss", shown_item["id"], shown_item["mark"]]) == 0
    capsys.readouterr()
    after = collected(config_file, capsys)
    assert (after["needsYou"], after["setAside"]) == ([], 1)
    assert after["headline"] == "Nothing needs you right now."

    # The agent's next reading gives the thread a new title: it is back.
    with open(os.path.join(support, "triage.json"), "w") as f:
        json.dump({"generatedAt": stamp, "needsYou": [dict(mail, title="Dana asked again")]}, f)
    changed = collected(config_file, capsys)
    assert [n["title"] for n in changed["needsYou"]] == ["Dana asked again"]
    assert changed["setAside"] == 0

    assert cli.main(["snooze", "hour", changed["needsYou"][0]["id"], shown_item["mark"]]) == 0
    assert cli.main(["snooze", "clear"]) == 0
    capsys.readouterr()
    assert collected(config_file, capsys)["setAside"] == 0


def test_the_snooze_command_refuses_anything_but_an_id_and_a_mark(support, capsys):
    for arguments in (["hour"], ["hour", "a" * 16], ["dismiss", "x; rm -rf ~", "b" * 16]):
        assert cli.main(["snooze"] + arguments) == 2
    assert "id and mark" in capsys.readouterr().err
    assert os.listdir(support) == []
    with pytest.raises(SystemExit):
        cli.main(["snooze", "forever", "a" * 16, "b" * 16])
