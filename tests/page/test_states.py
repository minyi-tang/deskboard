"""The scenarios themselves: no browser needed, so these run with the plain unit tests."""

from deskboard import board, config
from tests.conftest import NOW
from tests.page import states

LANES = ("waiting", "running", "done")
GITHUB_LISTS = ("reviewRequested", "changesRequested", "failing", "approved", "assigned")


def size(items):
    return "none" if not items else "few" if len(items) <= 3 else "many"


def github_case(gh):
    if gh.get("disabled"):
        return "off"
    if "error" in gh:
        return "stale" if gh.get("fetchedAt") else "unreachable"
    return "something" if any(gh[name] for name in GITHUB_LISTS) else "nothing"


def today_cases(state):
    """What the Today panel has to draw: the calendar, the to-dos and how the agent's reading went."""
    today, todos, mail = state["today"], state["todos"], state["triage"]
    cases = ["mail " + ("unknown" if not mail else "failed" if mail["error"] else "read")]
    cases.append("to-dos " + ("off" if todos is None else size(todos)))
    if today is None:
        alone = (
            "only to-dos" if todos else "only a failure" if mail and mail["error"] else "nothing"
        )
        return cases + ["not connected, " + alone]
    return cases + ([name for name in ("now", "next") if today.get(name)] or ["free"])


def cases(state):
    """Every situation a panel can be in that this state puts on the screen."""
    seen = set()
    shown = state["board"]["panels"]
    seen.update(("panel", name, "shown" if name in shown else "hidden") for name in config.PANELS)
    seen.add(("needs_you", size(state["needsYou"])))
    seen.add(("needs_you", "more than fits") if len(state["needsYou"]) > 6 else ("needs_you", ""))
    seen.update(
        ("last_touched", "known" if item["lastTouched"] else "unknown")
        for item in state["needsYou"]
    )
    for lane in LANES:
        seen.add((lane, size(state["agents"][lane])))
        seen.update(("tool", s["tool"]) for s in state["agents"][lane])
    seen.add(("github", github_case(state["github"])))
    seen.update(("today", case) for case in today_cases(state))
    can_wait = state["canWait"]
    seen.add(("can_wait", "not connected" if can_wait is None else size(can_wait)))
    seen.add(("warnings", size(state["warnings"])))
    note = state["note"]
    seen.add(("note", "none" if note is None else "worded by the " + note["wording"]))
    hidden = state["setAside"]
    seen.add(("set_aside", "none" if not hidden else "some" if state["needsYou"] else "all"))
    moving = state["inProgress"]
    how = "off" if moving is None else "none" if not moving else "some"
    seen.add(("in_progress", "all" if moving and not state["needsYou"] else how))
    return seen


def test_the_scenarios_cover_every_panel_and_every_empty_state(built):
    wanted = {("panel", name, how) for name in config.PANELS for how in ("shown", "hidden")}
    wanted |= {(lane, how) for lane in LANES for how in ("none", "few", "many")}
    wanted |= {("needs_you", how) for how in ("none", "few", "many", "more than fits")}
    wanted |= {("last_touched", "known"), ("last_touched", "unknown")}
    wanted |= {("tool", "Claude"), ("tool", "Copilot")}
    wanted |= {("github", how) for how in ("off", "unreachable", "stale", "nothing", "something")}
    wanted |= {("today", how) for how in ("free", "now", "next")}
    wanted |= {
        ("today", "not connected, " + how) for how in ("nothing", "only to-dos", "only a failure")
    }
    wanted |= {("today", "mail " + how) for how in ("unknown", "read", "failed")}
    wanted |= {("today", "to-dos " + how) for how in ("off", "none", "few", "many")}
    wanted |= {("can_wait", how) for how in ("not connected", "none", "few")}
    wanted |= {("warnings", "none"), ("warnings", "few")}
    wanted |= {("note", how) for how in ("none", "worded by the agent", "worded by the board")}
    wanted |= {("set_aside", how) for how in ("none", "some", "all")}
    wanted |= {("in_progress", how) for how in ("off", "none", "some", "all")}
    seen = set().union(*(cases(state) for state in built.values()))
    # needs_you, today and can_wait have no source to switch off, so only the config hides them.
    cfg, _ = config.from_dict({"board": {"panels": ["agents", "github"]}})
    hidden = set(config.PANELS) - set(board.visible_panels(cfg))
    seen |= {("panel", name, "hidden") for name in hidden}
    assert wanted - seen == set()


def test_every_scenario_is_a_whole_state_object(built):
    cfg, _ = config.from_dict({})
    lanes = {lane: [] for lane in LANES}
    fields = set(board.assemble(lanes, {}, None, NOW, cfg))
    for name, state in built.items():
        assert set(state) == fields, name
        assert state["generatedAt"] == NOW, name


def test_what_is_set_aside_is_gone_from_the_list_and_from_the_headline(built):
    some, everything = built["some_set_aside"], built["all_set_aside"]
    assert (len(some["needsYou"]), some["setAside"]) == (3, 2)
    # The blocked session is hidden, so nothing shown is blocking, and the agent's own
    # sentence, which was written about five things, is not used.
    assert not any(n["blocking"] for n in some["needsYou"])
    assert some["headline"] == "Three things need you."
    assert some["agents"]["waiting"], "the session itself is still in the Agents panel"
    assert (everything["needsYou"], everything["setAside"]) == ([], 5)
    assert everything["headline"] == "Nothing needs you right now."


def test_hostile_strings_survive_the_pipeline_to_reach_the_page(built):
    # If a source started dropping them, the page tests would pass without testing anything.
    state = built["hostile_rows"]
    for lane in LANES:
        for session in state["agents"][lane]:
            assert session["title"] == states.HOSTILE and session["repo"] == states.HOSTILE
    assert states.HOSTILE in state["needsYou"][0]["title"]
    assert state["today"]["now"]["title"] == states.HOSTILE
    assert state["canWait"][0]["title"] == states.HOSTILE
    assert state["github"]["reviewRequested"][0]["title"] == states.HOSTILE
    assert any(states.HOSTILE in line for line in state["warnings"])
    assert state["leftOut"] == states.HOSTILE
    assert state["todos"][0] == states.HOSTILE
    assert state["triage"]["error"] == states.HOSTILE
    note = state["note"]
    assert note["summary"] == note["tomorrow"][0] == note["open"][0]["text"] == states.HOSTILE
    assert [item.get("url") for item in note["done"]] == [states.HOSTILE_LINK, None]


def test_what_is_in_progress_is_out_of_the_queue_and_out_of_the_headline(built):
    some, everything = built["some_in_progress"], built["all_in_progress"]
    assert (len(some["needsYou"]), len(some["inProgress"])) == (3, 2)
    # The blocked session is one of the two, so nothing left in the queue is blocking.
    assert some["inProgress"][0]["blocking"] and not any(n["blocking"] for n in some["needsYou"])
    assert all(n["since"] == NOW for n in some["inProgress"])
    assert some["headline"] == "Three things need you."
    assert some["agents"]["waiting"], "the session itself is still in the Agents panel"
    # Two sessions finished; the one the user opened has left Ready to review.
    assert [s["title"] for s in some["agents"]["done"]] == ["Bump the version"]
    assert (everything["needsYou"], len(everything["inProgress"])) == ([], 5)
    assert everything["headline"] == "Nothing needs you right now."
    assert built["sources_off"]["inProgress"] is None
    assert built["roomy"]["inProgress"] == []


def test_the_touched_scenario_names_past_sessions_and_only_where_one_matches(built):
    lines = [item["lastTouched"] for item in built["touched"]["needsYou"]]
    assert [line and (line["title"], line["repo"]) for line in lines] == [
        ("Billing schema review", "ledger"),
        (states.HOSTILE, "finance"),
        None,
        None,
    ]
    assert lines[0]["at"] == NOW - 3 * 86400


def test_poison_reaches_every_string_and_link():
    state = {"a": [{"url": None, "title": "x", "n": 1, "note": None}], "b": {"url": "u", "c": None}}
    out = states.poison(state, states.SCRIPT_LINK)
    assert out["a"][0]["url"] == out["b"]["url"] == states.SCRIPT_LINK
    assert out["a"][0]["title"] in states.PAYLOADS and out["a"][0]["note"] in states.PAYLOADS
    assert out["a"][0]["n"] == 1 and out["b"]["c"] is None
