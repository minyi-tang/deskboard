from deskboard import board, config, snooze
from deskboard.agent import brief
from tests.conftest import NOW, assistant, event, user, write_copilot, write_log

EMPTY = {"waiting": [], "running": [], "done": []}
SESSION = "0f8fad5b-d9cb-469f-a165-70867728950e"


def waiting(ask="Which database?", repo="app", url=None, since=NOW - 240):
    return {
        "id": "s",
        "title": "Set up storage",
        "repo": repo,
        "url": url,
        "ask": ask,
        "since": since,
        "lastAt": since,
    }


def gh_pr(title, repo="app", **extra):
    return dict(
        {"title": title, "url": "https://github.com/me/%s/pull/1" % repo, "repo": repo}, **extra
    )


def test_blocked_agents_come_first_then_triage_then_github():
    agents = dict(EMPTY, waiting=[waiting()])
    triage = {
        "needsYou": [
            {
                "source": "Gmail",
                "title": "Reply to Dana",
                "detail": "Budget",
                "url": "https://mail.google.com/x",
                "action": "Reply",
            }
        ]
    }
    gh = {"fetchedAt": NOW, "reviewRequested": [gh_pr("Add cache")]}
    needs = board.build_needs_you(agents, gh, triage, NOW)
    assert [n["source"] for n in needs] == ["agent", "gmail", "github"]
    assert [n["blocking"] for n in needs] == [True, False, False]
    assert needs[0]["title"] == "Which database?"
    assert needs[0]["detail"] == "Claude in app (Set up storage) has been paused for 4 min."
    assert needs[0]["action"] is None
    assert [(n["session"], n["app"]) for n in needs] == [(None, None)] * 3
    assert needs[2]["title"] == "Review: Add cache"


def test_a_waiting_session_opens_the_session_before_its_pull_request():
    pr = "https://github.com/me/app/pull/1"
    both = dict(waiting(url=pr), session=SESSION, app="claude")
    copilot = dict(waiting(), session=SESSION, app="copilot", tool="Copilot")
    link_only = waiting(url=pr)
    neither = waiting()
    lanes = dict(EMPTY, waiting=[both, copilot, link_only, neither])
    needs = board.build_needs_you(lanes, {}, None, NOW)
    assert [(n["action"], n["url"], n["session"], n["app"]) for n in needs] == [
        ("Open", pr, SESSION, "claude"),
        ("Open", None, SESSION, "copilot"),
        ("Open", pr, None, None),
        (None, None, None, None),
    ]


def test_a_session_id_of_the_wrong_shape_is_never_passed_on():
    for bad in ["../../etc", "x" * 36, SESSION + "&x=1", 'a"b', 7, ["x"]]:
        blocked = dict(EMPTY, waiting=[dict(waiting(), session=bad, app="claude")])
        needs = board.build_needs_you(blocked, {}, None, NOW)
        assert needs[0]["session"] is None and needs[0]["action"] is None
        assert needs[0]["app"] is None


def test_a_session_is_only_opened_in_an_app_the_shell_knows():
    # The id alone does not say whose it is: both tools name sessions with UUIDs.
    pr = "https://github.com/me/app/pull/1"
    for bad in [None, "", "Claude", "claude ", "vscode", "claude://resume", 7, ["claude"]]:
        blocked = dict(EMPTY, waiting=[dict(waiting(url=pr), session=SESSION, app=bad)])
        (item,) = board.build_needs_you(blocked, {}, None, NOW)
        assert (item["session"], item["app"]) == (None, None)
        # It still has its pull request to fall back on.
        assert (item["action"], item["url"]) == ("Open", pr)
        (note,) = board.notifications(
            dict(blocked, waiting=[dict(blocked["waiting"][0], since=NOW - 3600)]), NOW, 30
        )
        assert (note["session"], note["app"]) == (None, None)


def test_every_needs_you_item_has_the_same_fields():
    agents = dict(EMPTY, waiting=[dict(waiting(), session=SESSION, app="claude")])
    triage = {"needsYou": [{"title": "Reply to Dana"}]}
    gh = {"fetchedAt": NOW, "reviewRequested": [gh_pr("Add cache")]}
    needs = board.build_needs_you(agents, gh, triage, NOW)
    assert len(needs) == 3
    for n in needs:
        assert set(n) == {
            "source",
            "blocking",
            "title",
            "detail",
            "action",
            "canHandOff",
            "url",
            "session",
            "app",
            "lastTouched",
            "id",
            "mark",
        }
        assert snooze.is_token(n["id"]) and snooze.is_token(n["mark"])


def test_an_item_keeps_its_id_while_it_waits_and_no_two_items_share_one():
    # Two sessions asking the same thing, and a triage that says one thing twice.
    agents = dict(EMPTY, waiting=[dict(waiting(), session=SESSION), dict(waiting(), id="t")])
    triage = {"needsYou": [{"title": "Reply to Dana"}, {"title": "Reply to Dana"}]}
    gh = {"fetchedAt": NOW, "reviewRequested": [gh_pr("Add cache")]}
    ids = [n["id"] for n in board.build_needs_you(agents, gh, triage, NOW)]
    assert all(brief.ITEM_ID.fullmatch(i) for i in ids)
    assert len(set(ids)) == 5
    # Ten minutes on the detail counts more minutes, and the item is still the same item.
    later = board.build_needs_you(agents, gh, triage, NOW + 600)
    assert [n["id"] for n in later] == ids


def test_a_blocked_session_is_named_by_its_tool():
    with_repo = dict(waiting(), tool="Copilot")
    without = dict(waiting(repo=None), tool="Copilot")
    needs = board.build_needs_you(dict(EMPTY, waiting=[with_repo, without]), {}, None, NOW)
    assert needs[0]["detail"] == "Copilot in app (Set up storage) has been paused for 4 min."
    assert needs[1]["detail"] == "A Copilot session (Set up storage) has been paused for 4 min."


def test_lanes_from_every_session_source_are_merged_in_panel_order():
    claude = {
        "waiting": [{"tool": "Claude", "since": NOW - 60}],
        "running": [{"tool": "Claude", "lastAt": NOW - 5}],
        "done": [{"tool": "Claude", "finishedAt": NOW - 500}],
    }
    copilot = {
        "waiting": [{"tool": "Copilot", "since": NOW - 600}],
        "running": [{"tool": "Copilot", "lastAt": NOW - 400, "quietFor": 400}],
        "done": [{"tool": "Copilot", "finishedAt": NOW - 100}],
    }
    lanes = board.merge_lanes([claude, copilot])
    # Longest wait, quietest run and latest finish come first, whichever tool they are from.
    assert [s["tool"] for s in lanes["waiting"]] == ["Copilot", "Claude"]
    assert [s["tool"] for s in lanes["running"]] == ["Copilot", "Claude"]
    assert [s["tool"] for s in lanes["done"]] == ["Copilot", "Claude"]


def test_triage_items_without_a_title_or_with_a_bad_link_are_made_safe():
    triage = {
        "needsYou": [
            {"detail": "no title"},
            "junk",
            {"title": "Look", "url": "javascript:alert(1)", "action": "Open"},
        ]
    }
    needs = board.build_needs_you(EMPTY, {}, triage, NOW)
    assert len(needs) == 1
    assert needs[0]["url"] is None and needs[0]["action"] is None
    assert needs[0]["source"] == "mail"


def test_a_few_failing_pull_requests_are_listed_one_by_one():
    gh = {"fetchedAt": NOW, "failing": [gh_pr("A"), gh_pr("B"), gh_pr("C", draft=True)]}
    needs = board.build_needs_you(EMPTY, gh, None, NOW)
    assert [n["title"] for n in needs] == ["Checks are failing: A", "Checks are failing: B"]


def test_many_failing_pull_requests_collapse_into_one_line():
    gh = {"fetchedAt": NOW, "failing": [gh_pr("A", "x"), gh_pr("B", "y"), gh_pr("C", "x")]}
    needs = board.build_needs_you(EMPTY, gh, None, NOW)
    assert len(needs) == 1
    assert needs[0]["title"] == "Checks are failing on 3 of your pull requests"
    assert needs[0]["detail"] == "In x, y. The GitHub panel lists them."
    # The threshold is the user's setting.
    assert len(board.build_needs_you(EMPTY, gh, None, NOW, group_failing_above=5)) == 3


def test_github_items_are_shown_from_stale_data_but_not_from_an_error_alone():
    stale = {"fetchedAt": NOW - 900, "error": "offline", "reviewRequested": [gh_pr("A")]}
    assert len(board.build_needs_you(EMPTY, stale, None, NOW)) == 1
    assert board.build_needs_you(EMPTY, {"error": "offline"}, None, NOW) == []
    assert board.build_needs_you(EMPTY, {"disabled": True}, None, NOW) == []


def test_headline_counts_and_names_what_blocks_agents():
    assert board.headline([], EMPTY) == "Nothing needs you right now."
    assert (
        board.headline([], dict(EMPTY, running=[1])) == "Nothing needs you. One agent is working."
    )
    assert (
        board.headline([], dict(EMPTY, running=[1, 2]))
        == "Nothing needs you. Two agents are working."
    )
    one = [{"blocking": False}]
    assert board.headline(one, EMPTY) == "One thing needs you."
    mixed = [{"blocking": True}, {"blocking": False}, {"blocking": False}]
    assert board.headline(mixed, EMPTY) == "Three things need you. One is holding up an agent."
    two = [{"blocking": True}, {"blocking": True}]
    assert board.headline(two, EMPTY) == "Two things need you. Two are holding up agents."


def test_assemble_fills_every_field_the_page_reads():
    cfg, _ = config.from_dict({})
    agents = {
        "waiting": [],
        "running": [{"repo": "a"}, {"repo": "a"}],
        "done": [{"repo": "b"}, {"repo": None}],
    }
    state = board.assemble(agents, {"fetchedAt": NOW}, None, NOW, cfg, ["a warning"])
    assert set(state) == {
        "generatedAt",
        "headline",
        "needsYou",
        "setAside",
        "inProgress",
        "agents",
        "github",
        "today",
        "todos",
        "canWait",
        "leftOut",
        "triage",
        "note",
        "sources",
        "board",
        "timers",
        "notify",
        "warnings",
    }
    assert (state["agents"]["total"], state["agents"]["repos"]) == (4, 2)
    assert state["sources"] == {"agents": True, "github": True, "triage": False}
    assert state["board"] == {
        "panels": config.PANELS,
        "theme": "slate",
        "accent": "#D97757",
        "fonts": {"sans": None, "serif": None},
    }
    assert state["timers"] == {"refreshSeconds": 20.0, "triageMinutes": 30.0, "noteDue": False}
    assert state["note"] is None
    assert state["notify"] is None
    assert state["warnings"] == ["a warning"]
    assert state["today"] is None
    assert state["triage"] is None
    assert state["todos"] is None
    # Without a journal nothing steps down, and a finished session has no key to be looked at by.
    assert state["inProgress"] is None
    assert [s["key"] for s in state["agents"]["done"]] == [None, None]


def test_the_triage_age_and_last_error_reach_the_page_only_while_the_agent_is_on(support, settings):
    with open(support + "/triage.json", "w") as f:
        f.write('{"generatedAt": %d, "today": {"next": []}}' % (NOW - 2400))
    with open(support + "/triage-error.txt", "w") as f:
        f.write("2026-01-01T09:00:00  PiError: pi exited with 1: not logged in\n")
    settings["sources"]["github"]["enabled"] = False
    # Off: the last triage is still drawn, with nothing said about mail.
    state = board.build_state(settings, now=NOW)
    assert state["triage"] is None and state["today"] == {"next": []}
    settings["agent"]["enabled"] = True
    state = board.build_state(settings, now=NOW)
    assert state["triage"] == {
        "generatedAt": NOW - 2400,
        "error": "pi exited with 1: not logged in",
    }
    # Past the TTL the triage is dropped, and its age and the reason stay.
    state = board.build_state(settings, now=NOW + 3 * 3600)
    assert state["today"] is None and state["sources"]["triage"] is False
    assert state["triage"]["generatedAt"] == NOW - 2400
    assert state["triage"]["error"] == "pi exited with 1: not logged in"


def test_the_agents_headline_is_used_unless_a_session_is_blocked():
    cfg, _ = config.from_dict({})
    triage = {"headline": "A quiet morning: one reply is due by noon.", "today": {"next": []}}
    state = board.assemble(EMPTY, {}, triage, NOW, cfg)
    assert state["headline"] == "A quiet morning: one reply is due by noon."
    assert state["sources"]["triage"] is True
    blocked = board.assemble(dict(EMPTY, waiting=[waiting()]), {}, triage, NOW, cfg)
    assert blocked["headline"] == "One thing needs you. One is holding up an agent."


def test_a_disabled_source_hides_its_panel():
    cfg, _ = config.from_dict(
        {
            "sources": {"github": {"enabled": False}},
            "board": {"panels": ["github", "agents", "today"]},
        }
    )
    state = board.assemble(EMPTY, {"disabled": True}, None, NOW, cfg)
    assert state["board"]["panels"] == ["agents", "today"]
    assert state["sources"]["github"] is False


def test_the_page_gets_the_panels_in_the_users_order_and_the_theme():
    order = ["github", "today", "agents", "needs_you", "can_wait"]
    cfg, _ = config.from_dict({"board": {"panels": order, "theme": "midnight"}})
    state = board.assemble(EMPTY, {}, None, NOW, cfg)
    assert state["board"]["panels"] == order
    assert state["board"]["theme"] == "midnight"


def test_the_agents_panel_stays_while_any_session_source_is_on():
    off = {"enabled": False}
    cfg, _ = config.from_dict({"sources": {"claude_sessions": off}})
    state = board.assemble(EMPTY, {}, None, NOW, cfg)
    assert "agents" in state["board"]["panels"] and state["sources"]["agents"] is True
    cfg, _ = config.from_dict({"sources": {"claude_sessions": off, "copilot_sessions": off}})
    state = board.assemble(EMPTY, {}, None, NOW, cfg)
    assert "agents" not in state["board"]["panels"] and state["sources"]["agents"] is False


def test_build_state_runs_the_sources_end_to_end(projects, copilot, support, settings):
    write_copilot(
        copilot,
        "c1",
        [
            event(NOW - 900, "user.message", content="tidy the docs"),
            event(NOW - 890, "assistant.turn_start", turnId="0"),
            event(NOW - 600, "session.task_complete", summary="Docs tidied.", success=True),
        ],
        workspace="repository: me/site\n",
    )
    write_log(
        projects,
        SESSION,
        [
            user(NOW - 900, "set up storage", cwd="/Users/me/code/app"),
            assistant(
                NOW - 300,
                tools=[
                    ("t1", "AskUserQuestion", {"questions": [{"question": "Postgres or SQLite?"}]})
                ],
                stop="tool_use",
            ),
        ],
        mtime=NOW - 300,
    )
    settings["sources"]["github"]["enabled"] = False
    state = board.build_state(settings, now=NOW)
    assert state["headline"] == "One thing needs you. One is holding up an agent."
    assert state["needsYou"][0]["title"] == "Postgres or SQLite?"
    assert state["needsYou"][0]["action"] == "Open"
    assert (state["needsYou"][0]["session"], state["needsYou"][0]["app"]) == (SESSION, "claude")
    assert state["agents"]["waiting"][0]["session"] == SESSION
    assert [s["app"] for s in state["agents"]["waiting"]] == ["claude"]
    assert [s["app"] for s in state["agents"]["done"]] == ["copilot"]
    assert state["agents"]["total"] == 2
    assert [s["tool"] for s in state["agents"]["waiting"]] == ["Claude"]
    assert [(s["tool"], s["repo"]) for s in state["agents"]["done"]] == [("Copilot", "site")]
    assert "github" not in state["board"]["panels"]


def test_the_users_font_files_are_passed_to_the_shell(tmp_path):
    (tmp_path / "sans.ttf").write_bytes(b"font")
    cfg, warnings = config.from_dict({"board": {"sans_font": str(tmp_path / "sans.ttf")}})
    state = board.assemble(EMPTY, {}, None, NOW, cfg, warnings)
    assert state["board"]["fonts"] == {"sans": str(tmp_path / "sans.ttf"), "serif": None}
    assert state["warnings"] == []


def test_timers_carry_the_configured_intervals_to_the_shell():
    cfg, warnings = config.from_dict(
        {"board": {"refresh_seconds": 60}, "agent": {"triage_minutes": 0.01}}
    )
    state = board.assemble(EMPTY, {}, None, NOW, cfg, warnings)
    # The shell only ever sees validated values: the too-short triage interval is raised.
    assert state["timers"] == {"refreshSeconds": 60.0, "triageMinutes": 5.0, "noteDue": False}
    assert state["warnings"] == ["agent.triage_minutes must be between 5 and 1440; using 5"]


def notifying(**board_settings):
    cfg, _ = config.from_dict({"board": dict({"notify": True}, **board_settings)})
    return cfg


def test_nothing_is_announced_unless_notifications_are_switched_on():
    long_wait = dict(EMPTY, waiting=[waiting(since=NOW - 6 * 3600)])
    cfg, _ = config.from_dict({})
    assert board.assemble(long_wait, {}, None, NOW, cfg)["notify"] is None
    # On, with nobody waiting long enough: an empty list, which is not the same as off.
    short_wait = dict(EMPTY, waiting=[waiting(since=NOW - 29 * 60)])
    assert board.assemble(short_wait, {}, None, NOW, notifying())["notify"] == []
    assert board.assemble(EMPTY, {}, None, NOW, notifying())["notify"] == []


def test_a_session_is_announced_once_it_has_waited_the_configured_time():
    agents = dict(EMPTY, waiting=[dict(waiting(since=NOW - 1800), tool="Copilot")])
    state = board.assemble(agents, {}, None, NOW, notifying())
    assert [(n["title"], n["body"]) for n in state["notify"]] == [
        ("Copilot has waited 30 min for you", "Set up storage")
    ]
    assert board.assemble(agents, {}, None, NOW - 1, notifying())["notify"] == []
    # The threshold is the user's setting.
    assert board.assemble(agents, {}, None, NOW, notifying(notify_after_minutes=31))["notify"] == []
    sooner = board.assemble(agents, {}, None, NOW - 1500, notifying(notify_after_minutes=5))
    assert sooner["notify"][0]["title"] == "Copilot has waited 5 min for you"


def test_the_key_names_one_wait_so_the_shell_can_post_it_once():
    first = dict(waiting(since=NOW - 3600), id="a")
    other = dict(waiting(since=NOW - 3600), id="b")

    def keys(sessions, now=NOW):
        state = board.assemble(dict(EMPTY, waiting=sessions), {}, None, now, notifying())
        return [n["key"] for n in state["notify"]]

    (key,) = keys([first])
    assert len(key) == 32 and set(key) <= set("0123456789abcdef")
    # The same wait keeps its key on every later collect, however long it lasts.
    assert keys([first], NOW + 20) == keys([first], NOW + 7200) == [key]
    # Another session, or the same session asking again later, is another wait.
    assert len({key, *keys([other]), *keys([dict(first, since=NOW - 1900)])}) == 3


def test_a_notification_says_who_and_how_long_and_nothing_the_agent_wrote():
    secret = "Should I rotate the key sk-live-123 for dana@example.com?"
    session = dict(waiting(ask=secret, repo="payroll", since=NOW - 3600), title="T" * 200)
    state = board.assemble(dict(EMPTY, waiting=[session]), {}, None, NOW, notifying())
    (note,) = state["notify"]
    assert set(note) == {"key", "title", "body", "session", "app", "url"}
    assert note["title"] == "Claude has waited 1 h for you"
    assert note["body"] == "T" * 79 + "…"
    assert "sk-live" not in str(note) and "payroll" not in str(note)


def test_clicking_a_notification_opens_only_what_the_board_would_open():
    pr = "https://github.com/me/app/pull/1"
    old = NOW - 3600
    sessions = [
        dict(waiting(url=pr, since=old), session=SESSION, app="claude"),
        dict(waiting(since=old), id="c", session=SESSION, app="copilot", tool="Copilot"),
        dict(
            waiting(url="claude://resume?session=x", since=old), session="../../etc", app="claude"
        ),
    ]
    state = board.assemble(dict(EMPTY, waiting=sessions), {}, None, NOW, notifying())
    assert [(n["session"], n["app"], n["url"]) for n in state["notify"]] == [
        (SESSION, "claude", pr),
        (SESSION, "copilot", None),
        (None, None, None),
    ]
    # A wait with no usable start is never announced: there is nothing to measure it from.
    undated = dict(EMPTY, waiting=[dict(waiting(), since="yesterday"), {"id": "x"}])
    assert board.notifications(undated, NOW, 30) == []


def test_build_state_names_a_long_wait_from_a_real_log(projects, support, settings):
    ask = ("t1", "AskUserQuestion", {"questions": [{"question": "Postgres or SQLite?"}]})
    write_log(
        projects,
        SESSION,
        [
            user(NOW - 4000, "set up storage", cwd="/Users/me/code/app"),
            assistant(NOW - 3600, tools=[ask], stop="tool_use"),
        ],
        mtime=NOW - 3600,
    )
    settings["sources"]["github"]["enabled"] = False
    assert board.build_state(settings, now=NOW)["notify"] is None
    settings["board"]["notify"] = True
    (note,) = board.build_state(settings, now=NOW)["notify"]
    assert note["title"] == "Claude has waited 1 h for you"
    assert (note["session"], note["app"]) == (SESSION, "claude")
    assert "Postgres" not in str(note)


def test_config_mistakes_reach_the_page_as_short_plain_lines():
    overrides = {"board": {"accent": "orange", "panels": ["today", "<b>nope</b>"]}, "themes": 1}
    cfg, warnings = config.from_dict(overrides)
    state = board.assemble(EMPTY, {}, None, NOW, cfg, warnings)
    assert state["warnings"] == [
        "unknown setting themes",
        "board.panels: no panel named <b>nope</b>",
        "board.accent must look like #D97757; using the default",
    ]
    assert state["board"]["accent"] == "#D97757"


def test_a_long_or_empty_warning_is_clipped_or_dropped():
    cfg, _ = config.from_dict({})
    long = "config.toml could not be read: " + "x\n" * 400
    state = board.assemble(EMPTY, {}, None, NOW, cfg, [long, "", "ok"])
    assert len(state["warnings"]) == 2
    assert len(state["warnings"][0]) <= board.WARNING_CHARS
    assert "\n" not in state["warnings"][0] and state["warnings"][0].endswith("…")
    assert state["warnings"][1] == "ok"
