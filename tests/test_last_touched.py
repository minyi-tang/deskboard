"""Last touched: the past session an item last came up in, or nothing when the match is weak."""

import json
import os
import stat

from deskboard import board, last_touched, recall_index
from tests.conftest import NOW, assistant, user, write_log

DAY = 86400
OWN = "0f8fad5b-d9cb-469f-a165-70867728950e"
BUDGET = ("Reply to Dana about the budget", None)


def past(projects, name, said, title=None, days=3.0, cwd="/Users/me/code/finance", **kwargs):
    """A made-up session from ``days`` ago in which the user said ``said``."""
    lines = [{"type": "custom-title", "customTitle": title}] if title else []
    lines.append(user(NOW - days * DAY, said, cwd=cwd))
    lines.append(assistant(NOW - days * DAY + 60, "Done."))
    return write_log(projects, name, lines, **kwargs)


def find(subject, settings, support, now=NOW, **kwargs):
    return last_touched.lookup([subject], now, settings, support, **kwargs).get(subject)


def test_key_words_leave_out_grammar_numbers_and_short_words():
    assert last_touched.key_words("Reply to Dana about the budget.") == ["reply", "dana", "budget"]
    assert last_touched.key_words("Fix #412: add a UI for 2027 budgets") == ["budgets"]
    assert last_touched.key_words("Cache the cache of docs/guide.md") == ["cache", "docs/guide.md"]
    assert last_touched.key_words("看一下 预算 的邮件") == ["看一下", "预算", "的邮件"]
    assert last_touched.key_words("one two three four five six seven eight nine") == [
        "two",
        "three",
        "four",
        "five",
        "six",
        "seven",
    ]
    assert [last_touched.key_words(nothing) for nothing in ("", None, 7)] == [[], [], []]


def test_three_quarters_of_the_key_words_are_needed_and_never_fewer_than_two():
    assert [last_touched.needed(["w"] * n) for n in range(2, 7)] == [2, 3, 3, 4, 5]


def test_an_item_gets_the_session_title_repository_and_time(projects, support, settings):
    past(projects, "budget", "Draft the reply to Dana on the Q3 budget", title="Q3 budget numbers")
    past(projects, "other", "Fix the login page banner")
    assert find(BUDGET, settings, support) == {
        "title": "Q3 budget numbers",
        "repo": "finance",
        "at": NOW - 3 * DAY,
    }


def test_the_most_recent_session_wins_over_the_one_with_more_mentions(projects, support, settings):
    said = "The reply to Dana about the budget is due"
    past(projects, "old", " ".join([said] * 5), title="Long ago", days=9)
    past(projects, "new", said, title="Just now", days=1)
    assert find(BUDGET, settings, support)["title"] == "Just now"


def test_a_session_is_never_the_match_for_itself(projects, support, settings):
    subject = ("Migrate the billing tables", OWN)
    past(projects, OWN, "Migrate the billing tables to the new schema", title="Own", days=0.01)
    assert find(subject, settings, support) is None
    past(projects, "earlier", "How should we migrate the billing tables?", title="Earlier", days=4)
    # An hour later, so the answer above is too old to be read back.
    assert find(subject, settings, support, now=NOW + 3600)["title"] == "Earlier"
    # Without an own session the newest one is the answer.
    assert find((subject[0], None), settings, support)["title"] == "Own"


def test_one_key_word_is_too_weak_to_name_a_session(projects, support, settings):
    past(projects, "cache", "Add a cache in front of the cache", title="Caching")
    assert find(("Add a cache", None), settings, support) is None
    # Nothing was searched for it, so nothing was indexed or kept either.
    assert os.listdir(support) == []


def test_words_scattered_over_a_session_or_a_long_message_are_not_a_match(
    projects, support, settings
):
    lines = [user(NOW - DAY + i, "about %s" % word) for i, word in enumerate(BUDGET[0].split())]
    write_log(projects, "scattered", lines)
    filler = " and then some other things happened" * 20
    past(projects, "far-apart", "Reply to this." + filler + " Dana left." + filler + " The budget.")
    assert find(BUDGET, settings, support) is None


def test_a_word_inside_another_word_does_not_count(projects, support, settings):
    past(projects, "inside", "Rename the forestry dashboard", title="Inside")
    assert find(("Rest dash", None), settings, support) is None
    past(projects, "start", "Take a rest, then dashboards", title="Starts")
    assert find(("Rest dash", None), settings, support, now=NOW + 3600)["title"] == "Starts"


def test_a_subject_in_a_script_without_spaces_is_matched_anywhere(projects, support, settings):
    past(projects, "zh", "帮我看一下预算的邮件，然后回复", title="预算")
    assert find(("预算 邮件", None), settings, support)["title"] == "预算"


def test_a_long_subject_matches_when_most_of_its_words_are_together(projects, support, settings):
    subject = ("Speed up the nightly import of customer invoices", None)
    past(projects, "most", "The nightly import of invoices needs a speed boost", title="Most")
    past(projects, "few", "The nightly import is slow", title="Few", days=1)
    assert find(subject, settings, support)["title"] == "Most"


def test_tool_output_subagents_and_lines_older_than_the_window_do_not_count(
    projects, support, settings
):
    said = "Reply to Dana about the budget"
    result = {"type": "tool_result", "tool_use_id": "t", "content": said}
    write_log(
        projects,
        "noise",
        [
            {
                "type": "user",
                "timestamp": "2027-01-14T08:00:00+00:00",
                "message": {"content": [result]},
            },
            assistant(NOW - 100, said, isSidechain=True),
            user(NOW - 100, "<system-reminder>%s</system-reminder>" % said),
            user(NOW - 90 * DAY, said),
        ],
    )
    assert find(BUDGET, settings, support) is None


def test_answers_are_kept_by_item_and_searched_again_only_when_old(
    projects, support, settings, monkeypatch
):
    past(projects, "budget", "The reply to Dana about the budget", title="First")
    searched = []
    real = last_touched.search

    def counting(subjects, *args, **kwargs):
        searched.append(list(subjects))
        return real(subjects, *args, **kwargs)

    monkeypatch.setattr(last_touched, "search", counting)
    nothing = ("Rotate the signing keys", None)
    both = [BUDGET, nothing]
    assert set(last_touched.lookup(both, NOW, settings, support)) == {BUDGET}
    assert searched == [both]
    # Warm: neither the item with a match nor the one without is searched again.
    past(projects, "newer", "Dana wants the budget reply today", title="Second", days=0.1)
    for later in (20, 40, last_touched.TTL_SECONDS - 1):
        found = last_touched.lookup(both, NOW + later, settings, support)
        assert found[BUDGET]["title"] == "First"
    assert searched == [both]
    # Old: searched again, and the session that touched it since is found.
    found = last_touched.lookup(both, NOW + last_touched.TTL_SECONDS, settings, support)
    assert found[BUDGET]["title"] == "Second"
    assert searched == [both, both]


def test_the_cache_is_private_and_forgets_items_that_left_the_board(projects, support, settings):
    past(projects, "budget", "The reply to Dana about the budget", title="Budget")
    past(projects, "keys", "Rotate the signing keys this week", title="Keys")
    keys = ("Rotate the signing keys", None)
    last_touched.lookup([BUDGET, keys], NOW, settings, support)
    path = os.path.join(support, last_touched.CACHE_FILE)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    with open(path) as f:
        text = f.read()
    assert len(json.loads(text)["items"]) == 2
    # Session titles are kept, the subjects themselves are not.
    assert "Keys" in text and "Rotate" not in text and "Dana" not in text
    last_touched.lookup([keys], NOW + 20, settings, support)
    with open(path) as f:
        assert len(json.load(f)["items"]) == 1
    assert sorted(os.listdir(support)) == [last_touched.CACHE_FILE, recall_index.FILE_NAME]


def test_a_search_that_runs_out_of_time_is_finished_by_the_next_collects(
    projects, support, settings
):
    subjects = [("Tune the %s importer" % name, None) for name in ("alpha", "beta", "gamma")]
    for name in ("alpha", "beta", "gamma"):
        past(projects, name, "Please tune the %s importer" % name, title=name)
    ticks = iter(range(0, 1000, 10))

    def slow():
        # Every look at the clock is ten seconds after the last one.
        return float(next(ticks))

    found = last_touched.lookup(subjects, NOW, settings, support, clock=slow)
    assert len(found) == 1
    found = last_touched.lookup(subjects, NOW + 20, settings, support, clock=slow)
    assert len(found) == 2
    found = last_touched.lookup(subjects, NOW + 40, settings, support)
    assert [found[s]["title"] for s in subjects] == ["alpha", "beta", "gamma"]


def test_an_old_answer_stays_while_a_new_search_cannot_be_made(
    projects, support, settings, monkeypatch
):
    past(projects, "budget", "The reply to Dana about the budget", title="Budget")
    assert find(BUDGET, settings, support)["title"] == "Budget"
    monkeypatch.setattr(recall_index, "available", lambda: False)
    assert find(BUDGET, settings, support, now=NOW + 2 * last_touched.TTL_SECONDS)["title"] == (
        "Budget"
    )


def test_without_the_index_nothing_is_searched_and_no_log_is_read(
    projects, support, settings, monkeypatch
):
    past(projects, "budget", "The reply to Dana about the budget", title="Budget")
    monkeypatch.setattr(recall_index, "available", lambda: False)

    def no_reading(*args, **kwargs):
        raise AssertionError("a log was read")

    monkeypatch.setattr(last_touched.recall, "read_log", no_reading)
    assert find(BUDGET, settings, support) is None
    assert os.listdir(support) == []


def test_switching_it_off_removes_the_kept_answers(projects, support, settings):
    past(projects, "budget", "The reply to Dana about the budget", title="Budget")
    path = os.path.join(support, last_touched.CACHE_FILE)
    for section, key in (
        ("recall", "last_touched"),
        ("recall", "index"),
        ("claude_sessions", "enabled"),
    ):
        assert find(BUDGET, settings, support) is not None and os.path.exists(path)
        group = settings["recall"] if section == "recall" else settings["sources"][section]
        group[key] = False
        assert find(BUDGET, settings, support) is None
        assert not os.path.exists(path)
        group[key] = True


def test_a_broken_cache_or_a_failing_search_never_stops_the_board(
    projects, support, settings, monkeypatch
):
    past(projects, "budget", "The reply to Dana about the budget", title="Budget")
    path = os.path.join(support, last_touched.CACHE_FILE)
    key = last_touched.cache_key(BUDGET)
    fresh = {"checkedAt": NOW}
    for text in (
        "{not json",
        "[]",
        json.dumps({"version": last_touched.VERSION, "items": []}),
        json.dumps({"version": last_touched.VERSION, "items": {key: "x", "k": {"checkedAt": "y"}}}),
        json.dumps({"version": last_touched.VERSION + 1, "items": {key: dict(fresh, match=None)}}),
    ):
        with open(path, "w") as f:
            f.write(text)
        assert find(BUDGET, settings, support)["title"] == "Budget", text
    # A match of the wrong shape in the file is not passed on to the page.
    for match in ({"title": 7, "at": NOW}, {"title": "x", "at": "now"}, {"title": " ", "at": 1}):
        with open(path, "w") as f:
            json.dump(
                {"version": last_touched.VERSION, "items": {key: dict(fresh, match=match)}}, f
            )
        assert find(BUDGET, settings, support) is None, match

    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    os.remove(path)
    monkeypatch.setattr(last_touched, "search", broken)
    assert find(BUDGET, settings, support) is None


def test_a_long_title_is_clipped(projects, support, settings):
    past(projects, "budget", "The reply to Dana about the budget", title="T" * 300)
    assert len(find(BUDGET, settings, support)["title"]) == last_touched.TITLE_CHARS


def waiting(session_id, title):
    ask = {"questions": [{"question": "Which column type?"}]}
    return [
        {"type": "custom-title", "customTitle": title},
        user(NOW - 900, "Migrate the billing tables now", cwd="/Users/me/code/app"),
        assistant(NOW - 300, tools=[("q1", "AskUserQuestion", ask)], stop="tool_use"),
    ]


def test_the_board_attaches_it_to_each_needs_you_item(projects, support, settings):
    settings["sources"]["github"]["enabled"] = False
    write_log(projects, OWN, waiting(OWN, "Migrate the billing tables"))
    state = board.build_state(settings, now=NOW)
    assert [n["title"] for n in state["needsYou"]] == ["Which column type?"]
    # Its own log says the words, and is not its own background.
    assert state["needsYou"][0]["lastTouched"] is None
    past(
        projects,
        "earlier",
        "How do we migrate the billing tables?",
        title="Billing plan",
        cwd="/Users/me/code/ledger",
    )
    state = board.build_state(settings, now=NOW + last_touched.TTL_SECONDS)
    assert state["needsYou"][0]["lastTouched"] == {
        "title": "Billing plan",
        "repo": "ledger",
        "at": NOW - 3 * DAY,
    }


def test_subjects_are_the_session_the_mail_and_the_pull_request_titles():
    session = {"id": "s1", "title": "Set up storage", "ask": "Which database?", "since": NOW}
    agents = {"waiting": [session], "running": [], "done": []}
    triage = {"needsYou": [{"title": "Reply to Dana"}]}
    red = [
        {"title": "Red %d" % n, "url": "https://github.com/me/app/pull/%d" % n, "repo": "app"}
        for n in range(3)
    ]
    gh = {
        "fetchedAt": NOW,
        "reviewRequested": [{"title": "Add cache", "url": red[0]["url"], "repo": "app"}],
        "failing": red,
    }
    # Three red pull requests are one grouped line, which is about no one thing.
    assert board.subjects(agents, gh, triage, NOW) == [
        ("Set up storage", "s1"),
        ("Reply to Dana", None),
        ("Add cache", None),
    ]
    touched = {("Add cache", None): {"title": "Caching", "repo": "app", "at": NOW - DAY}}
    needs = board.build_needs_you(agents, gh, triage, NOW, touched=touched)
    assert [n["lastTouched"] for n in needs] == [None, None, touched[("Add cache", None)], None]
    assert all("about" not in n for n in needs)


def test_a_sentence_without_spaces_is_searched_by_its_two_character_pieces():
    assert last_touched.key_words("修复登录页面的缓存问题") == [
        "修复",
        "登录",
        "页面",
        "面的",
        "缓存",
        "问题",
    ]
    # Latin words inside such a sentence stay whole.
    assert last_touched.key_words("看到github的问题") == ["看到", "github", "的问题"]
    # Short runs are words already.
    assert last_touched.key_words("看一下 预算 的邮件") == ["看一下", "预算", "的邮件"]


def test_a_chinese_subject_finds_the_session_that_said_it(projects, support, settings):
    subject = ("修复登录页面的缓存问题", None)
    past(projects, "cache", "帮我修复登录页面的缓存问题,用户反馈很多", title="登录缓存")
    past(projects, "other", "修复首页的样式,和登录没有关系")
    assert find(subject, settings, support)["title"] == "登录缓存"


def test_a_chinese_subject_with_scattered_words_names_nothing(projects, support, settings):
    subject = ("修复登录页面的缓存问题", None)
    past(projects, "other", "修复首页的样式,顺便看看问题", title="首页")
    assert find(subject, settings, support) is None
