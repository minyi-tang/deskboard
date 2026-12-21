"""web/index.html, drawn in a headless browser from states the real pipeline built.

These tests say what the page must do, not what it looks like: every panel it
is given is drawn with something in it, text from outside is shown as text,
links go only where the state said, and nothing throws. Wording and layout are
free to change; where board.panels places a panel is not.
"""

import copy
import datetime
import itertools
import re

import pytest

from deskboard import board, config
from tests.conftest import NOW
from tests.page import states
from tests.page.conftest import PAGE, PAGE_TIME, PANEL_IDS

SCENARIOS = sorted(states.SCENARIOS)
LANES = ("waiting", "running", "done")
CLICK_ASIDE = "() => document.querySelectorAll('.aside button').forEach((b) => b.click())"
SESSION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
CLICK_EVERYTHING = (
    "() => document.querySelectorAll('[data-url], [data-session]').forEach((el) => el.click())"
)


def flat(text):
    return " ".join(str(text).split())


def named(state, key):
    """Every value the state holds under ``key``, at any depth."""
    if isinstance(state, dict):
        found = [v for k, v in state.items() if k == key and isinstance(v, str)]
        return found + [x for v in state.values() for x in named(v, key)]
    if isinstance(state, list):
        return [x for v in state for x in named(v, key)]
    return []


def openers(state):
    """Every session the state says can be opened, with its app, at any depth."""
    if isinstance(state, dict):
        pair = (state.get("session"), state.get("app"))
        here = [pair] if all(isinstance(part, str) for part in pair) else []
        return here + [x for v in state.values() for x in openers(v)]
    if isinstance(state, list):
        return [x for v in state for x in openers(v)]
    return []


def sessions_sent(page_board):
    """The sessions the page asked the shell to open, each with the app it named."""
    return list(zip(page_board.messages("openSession"), page_board.messages("app")))


def on_screen(seen):
    """What a person could see or click. A hidden panel may keep what it last drew."""
    panels = {name: panel for name, panel in seen["panels"].items() if panel["shown"]}
    return dict(seen, panels=panels, urls=None, sessions=None, apps=None)


def assert_no_markup_got_through(seen, before):
    assert seen["planted"] == []
    assert seen["handlers"] == []
    assert seen["scripts"] == before["scripts"]
    assert seen["pwned"] == "undefined"


def assert_links_are_safe(seen, state):
    assert all(url.startswith("https://") for url in seen["urls"])
    assert all(SESSION_ID.fullmatch(session) for session in seen["sessions"])
    assert set(seen["urls"]) <= set(named(state, "url"))
    assert set(seen["sessions"]) <= set(named(state, "session"))
    # A session is never drawn as a link without the app the state gave it.
    assert set(seen["apps"]) <= {"claude", "copilot"}
    assert set(zip(seen["sessions"], seen["apps"])) <= set(openers(state))


def assert_panels_are_drawn(seen, state):
    wanted = state["board"]["panels"]
    for name, panel in seen["panels"].items():
        assert panel["shown"] == (name in wanted), name
        if panel["shown"]:
            assert panel["heading"], "%s has no heading" % name
            assert panel["body"], "%s is empty under its heading" % name
    assert seen["hollow"] == []
    if "agents" in wanted:
        lanes = seen["panels"]["agents"]["lanes"]
        assert len(lanes) == len(LANES)
        assert all(lanes), "a lane is empty under its heading"


def assert_content_is_shown(seen, state):
    """The first thing in every list the state holds is on the screen, in its own panel."""
    wanted = state["board"]["panels"]
    panels = seen["panels"]
    # Ivory puts a calm line where the headline is, and leaves out the line of tool and repo under each agent.
    ivory = state["board"].get("theme") == "ivory"
    if ivory:
        assert seen["headline"] and seen["headline"] != flat(state["headline"])
    else:
        assert seen["headline"] == flat(state["headline"])
    if "needs_you" in wanted and state["needsYou"]:
        assert flat(state["needsYou"][0]["title"]) in panels["needs_you"]["text"]
    if "agents" in wanted:
        for lane in LANES:
            for session in state["agents"][lane][:1]:
                assert flat(session["title"]) in panels["agents"]["text"], lane
                assert ivory or session["tool"] in panels["agents"]["text"], lane
    today = state["today"] or {}
    if "today" in wanted:
        for entry in [today.get("now")] + (today.get("next") or [])[:1]:
            assert not entry or flat(entry["title"]) in panels["today"]["text"]
        for todo in (state["todos"] or [])[:1]:
            assert flat(todo) in panels["today"]["text"]
        if (state["triage"] or {}).get("error"):
            assert flat(state["triage"]["error"]) in panels["today"]["text"]
    if "can_wait" in wanted and state["canWait"]:
        assert flat(state["canWait"][0]["title"]) in panels["can_wait"]["text"]
    gh = state["github"]
    if "github" in wanted and gh.get("fetchedAt"):
        titles = [flat(pr["title"]) for key in gh if isinstance(gh[key], list) for pr in gh[key]]
        assert not titles or any(title in panels["github"]["text"] for title in titles)
    note = state["note"]
    assert seen["note"]["shown"] == bool(note)
    if note:
        for line in [note["summary"]] + note["tomorrow"] + [i["text"] for i in note["done"]]:
            assert flat(line) in seen["note"]["text"]
        assert seen["note"]["links"] == named(note, "url")
    assert seen["warnings"]["shown"] == bool(state["warnings"])
    if state["warnings"]:
        assert seen["warnings"]["lines"] == [flat(line) for line in state["warnings"]]


def assert_drawn(page_board, state, before):
    seen = page_board.look()
    assert_panels_are_drawn(seen, state)
    assert_content_is_shown(seen, state)
    assert_no_markup_got_through(seen, before)
    assert_links_are_safe(seen, state)
    return seen


@pytest.mark.parametrize("name", SCENARIOS)
def test_every_panel_the_state_asks_for_is_drawn_with_something_in_it(name, built, page_board):
    before = page_board.look()
    page_board.render(built[name])
    assert_drawn(page_board, built[name], before)


@pytest.mark.parametrize("name", SCENARIOS)
def test_the_page_tells_the_shell_what_it_drew(name, built, page_board):
    state = built[name]
    page_board.render(state)
    told = page_board.messages("rendered")[-1]
    assert told["headline"] == state["headline"]
    assert told["needs"] == len(state["needsYou"])
    assert told["agents"] == state["agents"]["total"]


@pytest.mark.parametrize("name", ["hostile_cards", "hostile_rows"])
def test_markup_in_a_title_is_shown_as_text(name, built, page_board):
    before = page_board.look()
    state = built[name]
    page_board.render(state)
    # An element that got through would need a moment to load and run.
    page_board.page.wait_for_timeout(200)
    seen = assert_drawn(page_board, state, before)
    for panel, drawn in seen["panels"].items():
        assert states.HOSTILE in drawn["text"], panel
    assert states.HOSTILE in seen["synced"]
    assert states.HOSTILE in seen["warnings"]["text"]
    assert states.HOSTILE in seen["note"]["text"]
    # The hostile https link is still a link, kept whole inside its attribute.
    assert states.HOSTILE_LINK in seen["urls"]


def test_a_count_that_is_not_a_number_is_drawn_as_zero(built, page_board):
    before = page_board.look()
    state = copy.deepcopy(built["busy"])
    for key in ("openPRs", "reviewRequestedCount", "assignedCount"):
        state["github"][key] = states.HOSTILE
    state["agents"]["total"] = states.HOSTILE
    state["agents"]["repos"] = states.HOSTILE
    for lane in ("waiting", "running", "done"):
        for session in state["agents"].get(lane) or []:
            session["step"], session["total"] = states.HOSTILE, states.HOSTILE
    page_board.render(state)
    page_board.page.wait_for_timeout(200)
    seen = page_board.look()
    assert_no_markup_got_through(seen, before)
    assert states.HOSTILE not in seen["panels"]["github"]["text"]
    assert states.HOSTILE not in seen["panels"]["agents"]["text"]


@pytest.mark.parametrize("link", [states.HOSTILE_LINK, states.SCRIPT_LINK], ids=["https", "script"])
@pytest.mark.parametrize("name", SCENARIOS)
def test_the_page_holds_when_the_pipeline_lets_anything_through(name, link, built, page_board):
    before = page_board.look()
    poisoned = states.poison(built[name], link)
    for keep_board in (True, False):
        # With its own board settings every panel is on the screen; without, those are payloads too.
        state = dict(poisoned, board=built[name]["board"]) if keep_board else poisoned
        page_board.render(state)
        page_board.page.evaluate(CLICK_EVERYTHING)
        page_board.page.wait_for_timeout(100)
        seen = page_board.look()
        assert_no_markup_got_through(seen, before)
        assert seen["sessions"] == []
        assert set(seen["urls"]) <= {states.HOSTILE_LINK}
        assert page_board.messages("openSession") == []
        assert set(page_board.messages("open")) <= {states.HOSTILE_LINK}
        # Every id and mark is a payload now, so nothing can be set aside.
        page_board.page.evaluate(CLICK_ASIDE)
        assert page_board.messages("snooze") == []
        if keep_board:
            assert_panels_are_drawn(seen, state)


def test_a_copilot_session_is_sent_to_the_copilot_app(built, page_board):
    state = built["copilot_only"]
    (waiting,), (running,), (done,) = (state["agents"][lane] for lane in LANES)
    assert all(s["session"] and s["app"] == "copilot" for s in (waiting, running, done))
    page_board.render(state)
    # From the queue, and from each lane of the Agents panel.
    page_board.page.click("#needs button")
    for lane in LANES:
        page_board.page.click("#agents .%s .card" % lane)
    wanted = [waiting["session"], waiting["session"], running["session"], done["session"]]
    assert sessions_sent(page_board) == [(session, "copilot") for session in wanted]
    assert page_board.messages("open") == []


@pytest.mark.parametrize("app", [None, "", "Claude", "vscode", "claude://resume", 7, ["copilot"]])
def test_a_session_with_no_app_the_shell_knows_is_not_opened_as_a_session(app, built, page_board):
    # The id does not say whose it is, so without a known app the page falls back to the link.
    state = copy.deepcopy(built["roomy"])
    waiting = state["agents"]["waiting"][0]
    assert waiting["session"] and waiting["url"]
    for item in state["needsYou"] + [s for lane in LANES for s in state["agents"][lane]]:
        item["app"] = app
    # A session with nothing else to open is then not a link at all.
    for session in state["agents"]["running"] + state["agents"]["done"]:
        session["url"] = None
    page_board.render(state)
    page_board.page.evaluate(CLICK_EVERYTHING)
    seen = page_board.look()
    assert seen["sessions"] == [] and page_board.messages("openSession") == []
    assert waiting["url"] in page_board.messages("open")
    assert_links_are_safe(seen, state)


@pytest.mark.parametrize("name", SCENARIOS)
def test_a_click_only_opens_what_the_state_named(name, built, page_board):
    state = built[name]
    page_board.render(state)
    page_board.page.evaluate(CLICK_EVERYTHING)
    seen = page_board.look()
    opened, sessions = page_board.messages("open"), page_board.messages("openSession")
    assert len(opened) + len(sessions) == len(seen["urls"]) + len(seen["sessions"])
    assert set(opened) <= set(named(state, "url"))
    assert set(sessions) <= set(named(state, "session"))
    # Every session goes to the shell with its own app, and only one of the two it knows.
    assert len(page_board.messages("app")) == len(sessions)
    assert set(sessions_sent(page_board)) <= set(openers(state))
    assert all(url.startswith("https://") for url in opened)


def test_a_waiting_session_opens_the_session_and_the_keyboard_works_too(built, page_board):
    state = built["roomy"]
    waiting = state["agents"]["waiting"][0]
    assert waiting["session"] and waiting["url"]
    page_board.render(state)
    page_board.page.click("#needs button")
    assert sessions_sent(page_board) == [(waiting["session"], "claude")]
    assert page_board.messages("open") == []
    page_board.page.focus("#canwait [data-url]")
    page_board.page.keyboard.press("Enter")
    assert page_board.messages("open") == [state["canWait"][0]["url"]]


def test_the_note_opens_and_dismiss_tells_the_shell_and_keeps_it_away(built, page_board):
    state = built["roomy"]
    page_board.render(state)
    assert page_board.look()["note"]["shown"]
    page_board.page.click("#note summary")
    assert page_board.page.evaluate("() => document.querySelector('#note details').open")
    page_board.page.click("#note li[data-url]")
    assert page_board.messages("open") == [state["note"]["done"][0]["url"]]
    page_board.page.click("#note-dismiss")
    assert page_board.messages("dismissNote") == [True]
    assert not page_board.look()["note"]["shown"]
    # A collect that was already running still carries the note; it must not come back.
    page_board.render(state)
    assert not page_board.look()["note"]["shown"]
    # The next day's note is another note.
    later = dict(state, note=dict(state["note"], day="2027-06-01"))
    page_board.render(later)
    assert page_board.look()["note"]["shown"]


@pytest.mark.parametrize(
    "note",
    [
        7,
        "note",
        [],
        {},
        {"day": 7},
        {"day": "2027-01-14"},
        {"day": "2027-01-14", "done": 7, "open": [7, None], "tomorrow": {}},
    ],
)
def test_a_note_of_the_wrong_shape_never_breaks_the_page(note, built, page_board):
    before = page_board.look()
    state = dict(built["quiet"], note=note)
    page_board.render(state)
    seen = page_board.look()
    assert_panels_are_drawn(seen, state)
    assert_no_markup_got_through(seen, before)
    assert seen["note"]["shown"] == (isinstance(note, dict) and note.get("day") == "2027-01-14")


# The brief of a Needs you item: what the panel offers, what is open, and whether it stayed inside.
BRIEF = """() => {
  const el = document.getElementById('needs'), box = el.querySelector('.brief');
  const within = (a, b) => a.top >= b.top - 1 && a.bottom <= b.bottom + 1 && a.left >= b.left - 1 && a.right <= b.right + 1;
  const item = box && box.closest('.need, .featured');
  return {
    asks: [...el.querySelectorAll('[data-brief]')].map((b) => b.dataset.brief),
    open: [...el.querySelectorAll('[data-brief][aria-expanded="true"]')].map((b) => b.dataset.brief),
    boxes: el.querySelectorAll('.brief').length,
    text: box ? box.textContent : '',
    children: box ? box.children.length : 0,
    in_its_item: !!item && item.querySelector('[data-brief]').getAttribute('aria-expanded') === 'true',
    in_the_panel: !!box && box.getClientRects().length > 0 && within(box.getBoundingClientRect(), el.getBoundingClientRect()),
    overflow: el.scrollHeight > el.clientHeight + 1,
  };
}"""
ON_SCREEN = "() => [...document.querySelectorAll('#needs [data-brief]')].filter((b) => b.getClientRects().length).map((b) => b.dataset.brief)"
ITEM_ID = re.compile(r"[0-9a-f]{16}")


def ask(page_board, item):
    page_board.page.click('#needs [data-brief="%s"]' % item)
    return page_board.page.evaluate(BRIEF)


def answer(page_board, found):
    """What the shell does when `brief --item` has printed its answer."""
    page_board.page.evaluate("(found) => window.showBrief(found)", found)
    return page_board.page.evaluate(BRIEF)


@pytest.mark.parametrize("name", SCENARIOS)
def test_every_item_drawn_in_needs_you_offers_a_brief_by_its_id(name, built, page_board):
    state = built[name]
    page_board.render(state)
    seen = page_board.page.evaluate(BRIEF)
    shown = state["needsYou"]
    assert seen["asks"] == [n["id"] for n in shown[: len(seen["asks"])]]
    assert bool(seen["asks"]) == bool(shown)
    assert all(ITEM_ID.fullmatch(item) for item in seen["asks"])
    assert seen["boxes"] == 0 and seen["open"] == []
    assert page_board.messages("brief") == []


@pytest.mark.parametrize("which", [0, -1], ids=["first", "last"])
def test_what_is_this_shows_the_brief_inside_its_item(which, built, page_board):
    state = built["busy"]
    before = page_board.look()
    page_board.render(state)
    # Only the rows the panel has room for can be asked about; the rest are hidden and counted.
    offered = page_board.page.evaluate(ON_SCREEN)
    assert len(offered) > 2
    # The other item is one the open brief can never push out of the panel.
    item, other = offered[which], offered[1 + which]

    # Asked: the shell is sent the id and nothing else, and the item says it is waiting.
    seen = ask(page_board, item)
    assert page_board.messages("brief") == [item]
    assert seen["open"] == [item] and seen["boxes"] == 1
    assert seen["text"] and seen["in_its_item"] and seen["in_the_panel"] and not seen["overflow"]
    waiting = seen["text"]

    # Answered: the text is shown as text, capped, and the panel still holds it all.
    seen = answer(
        page_board, {"id": item, "status": "ok", "text": states.HOSTILE + "\n" + "word " * 2000}
    )
    page_board.page.wait_for_timeout(200)
    assert seen["text"].startswith(states.HOSTILE) and seen["text"] != waiting
    assert len(seen["text"]) <= 1200 and seen["children"] == 0
    assert seen["in_its_item"] and seen["in_the_panel"] and not seen["overflow"]
    assert_no_markup_got_through(page_board.look(), before)
    brief = seen["text"]

    # The next collect redraws the panel; the brief stays open.
    page_board.render(state)
    assert page_board.page.evaluate(BRIEF)["text"] == brief

    # A second click puts it away, a third brings it back without asking the shell again.
    seen = ask(page_board, item)
    assert seen["boxes"] == 0 and seen["open"] == []
    assert page_board.page.evaluate(ON_SCREEN) == offered
    seen = ask(page_board, item)
    assert seen["text"] == brief and page_board.messages("brief") == [item]

    # One brief at a time.
    seen = ask(page_board, other)
    assert seen["open"] == [other] and seen["boxes"] == 1 and seen["text"] == waiting
    assert page_board.messages("brief") == [item, other]
    assert page_board.messages("open") == [] and page_board.messages("openSession") == []


@pytest.mark.parametrize("status", ["off", "gone", "error", "ok", "anything else"])
def test_a_brief_that_could_not_be_made_says_so_and_can_be_asked_again(status, built, page_board):
    state = built["roomy"]
    before = page_board.look()
    page_board.render(state)
    item = state["needsYou"][0]["id"]
    waiting = ask(page_board, item)["text"]
    # "ok" with no text is not a brief either.
    seen = answer(
        page_board, {"id": item, "status": status, "text": states.HOSTILE if status != "ok" else 7}
    )
    page_board.page.wait_for_timeout(200)
    assert seen["boxes"] == 1 and seen["text"] and seen["text"] != waiting
    assert seen["children"] == 0 and seen["in_the_panel"] and not seen["overflow"]
    assert_no_markup_got_through(page_board.look(), before)
    ask(page_board, item)
    assert ask(page_board, item)["text"] == waiting
    assert page_board.messages("brief") == [item, item]


def test_an_answer_nobody_asked_for_is_ignored(built, page_board):
    state = built["roomy"]
    page_board.render(state)
    item = state["needsYou"][0]["id"]
    brief = {"status": "ok", "text": "Not asked for."}
    for found in (
        None,
        7,
        "x",
        [],
        {},
        brief,
        dict(brief, id=item),
        dict(brief, id=states.HOSTILE),
    ):
        assert answer(page_board, found)["boxes"] == 0
    waiting = ask(page_board, item)["text"]
    assert answer(page_board, dict(brief, id="f" * 16))["text"] == waiting
    assert answer(page_board, dict(brief, id=item))["text"] == "Not asked for."


def test_an_id_of_the_wrong_shape_offers_no_brief(built, page_board):
    poisoned = states.poison(built["busy"], states.SCRIPT_LINK)
    page_board.render(dict(poisoned, board=built["busy"]["board"]))
    assert page_board.page.evaluate(BRIEF)["asks"] == []
    page_board.page.evaluate("() => window.showBrief({ id: 'x', status: 'ok', text: 'x' })")
    assert page_board.messages("brief") == []


def test_a_new_state_leaves_nothing_of_the_old_one(built, open_board):
    for first, second in (
        ("busy", "first_run"),
        ("hostile_rows", "sources_off"),
        ("quiet", "busy"),
    ):
        fresh, reused = open_board(), open_board()
        fresh.render(built[second])
        reused.render(built[first])
        reused.render(built[second])
        assert on_screen(reused.look()) == on_screen(fresh.look()), (first, second)


TOUCHED = """() => {
  const el = document.getElementById('needs');
  const lines = [...el.querySelectorAll('.touched')];
  return {
    lines: lines.map((n) => ({ text: n.textContent, shown: n.getClientRects().length > 0 })),
    cut: el.scrollHeight - el.clientHeight,
  };
}"""


def test_an_item_names_the_past_session_it_last_came_up_in(built, page_board):
    state = built["touched"]
    before = page_board.look()
    page_board.render(state)
    known = [n["lastTouched"] for n in state["needsYou"] if n["lastTouched"]]
    lines = page_board.page.evaluate(TOUCHED)["lines"]
    # One line for each item with a match, and none for the others.
    assert len(lines) == len(known) == 2
    for line, match in zip(lines, known):
        assert line["shown"]
        assert flat(match["title"]) in flat(line["text"]) and match["repo"] in line["text"]
    # Three days before the tests' clock is a Tuesday, and the day is what the line says.
    assert "Tue" in lines[0]["text"]
    assert_no_markup_got_through(page_board.look(), before)


def test_a_last_touched_line_of_the_wrong_shape_is_not_drawn(built, page_board):
    state = copy.deepcopy(built["touched"])
    wrong = ["text", 7, [], {"title": None, "at": NOW}, {"title": "x", "at": "then"}, {"at": NOW}]
    for bad in wrong:
        for item in state["needsYou"]:
            item["lastTouched"] = bad
        page_board.render(state)
        assert page_board.page.evaluate(TOUCHED)["lines"] == [], bad


@pytest.mark.parametrize("detail", [None, "Short.", "A detail that takes more than one line. " * 4])
def test_last_touched_lines_never_push_anything_out_of_the_panel(detail, built, page_board):
    bare = copy.deepcopy(built["busy"])
    assert len(bare["needsYou"]) > 5
    for item in bare["needsYou"]:
        item["detail"] = detail or item["detail"]
    full = copy.deepcopy(bare)
    for n, item in enumerate(full["needsYou"]):
        title = "A session with a long title that cannot fit on the line it is given " * 2
        item["lastTouched"] = {"title": title, "repo": "ledger", "at": NOW - n * 86400}
    page_board.render(bare)
    without = page_board.page.evaluate(TOUCHED)
    page_board.render(full)
    drawn = page_board.page.evaluate(TOUCHED)
    assert without["lines"] == [] and len(drawn["lines"]) == 5
    # Whatever the panel cut off before, the lines add nothing to it: those without room are hidden.
    assert drawn["cut"] <= max(without["cut"], 1)


def test_any_choice_of_panels_leaves_no_empty_box(built, page_board):
    before = page_board.look()
    for count in range(len(config.PANELS) + 1):
        for chosen in itertools.combinations(config.PANELS, count):
            cfg, warnings = config.from_dict({"board": {"panels": list(chosen)}})
            assert warnings == []
            panels = board.visible_panels(cfg)
            state = dict(built["roomy"], board=dict(built["roomy"]["board"], panels=panels))
            page_board.render(state)
            seen = assert_drawn(page_board, state, before)
            assert [n for n in config.PANELS if seen["panels"][n]["shown"]] == list(chosen)


PLACED = """(ids) => {
  const boxes = {};
  for (const name in ids) {
    const el = document.getElementById(ids[name]);
    if (el.hidden || !el.getClientRects().length) continue;
    const r = el.getBoundingClientRect();
    boxes[name] = [r.left, r.top, r.right, r.bottom];
  }
  const theme = document.documentElement.getAttribute('data-theme') || 'slate';
  return { boxes: boxes, theme: theme, width: innerWidth, height: innerHeight };
}"""
SMALL = ("today", "can_wait", "github")


@pytest.mark.parametrize("size", ((1440, 900), (1080, 1920)), ids=("wide", "tall"))
def test_the_order_of_panels_places_them_and_none_leaves_the_window(size, built, open_board):
    """board.panels in any order: the documented placement, inside the window, no overlap."""
    page_board = open_board(size)
    before = page_board.look()
    # Needs you is beside the rest on a wide screen, and above or below them on one turned on its side.
    side = 0 if size[0] > size[1] else 1
    for n, order in enumerate(itertools.permutations(config.PANELS)):
        theme = config.THEMES[n % len(config.THEMES)]
        cfg, warnings = config.from_dict({"board": {"panels": list(order), "theme": theme}})
        assert warnings == []
        chosen = dict(built["busy"]["board"], panels=cfg["board"]["panels"], theme=theme)
        state = dict(built["busy"], board=chosen)
        page_board.render(state)
        assert_drawn(page_board, state, before)
        placed = page_board.page.evaluate(PLACED, PANEL_IDS)
        boxes = placed["boxes"]
        assert placed["theme"] == theme
        assert set(boxes) == set(order)
        for name, (left, top, right, bottom) in boxes.items():
            assert left >= 0 and top >= 0, (order, name)
            assert right <= placed["width"] + 1 and bottom <= placed["height"] + 1, (order, name)
            assert right - left > 200 and bottom - top > 150, (order, name)
        for a, b in itertools.combinations(order, 2):
            (al, at, ar, ab), (bl, bt, br, bb) = boxes[a], boxes[b]
            apart = ar <= bl + 1 or br <= al + 1 or ab <= bt + 1 or bb <= at + 1
            assert apart, (order, a, b)
        needs_first = order[0] == "needs_you"
        assert (boxes["needs_you"][side] < boxes["agents"][side]) == needs_first, order
        agents_first = all(order.index("agents") < order.index(name) for name in SMALL)
        assert (boxes["agents"][1] < boxes["today"][1]) == agents_first, order
        row = sorted(SMALL, key=lambda name: boxes[name][0])
        assert row == [name for name in order if name in SMALL], order


def test_a_theme_the_page_does_not_know_draws_the_default(built, page_board):
    page_board.render(dict(built["roomy"], board=dict(built["roomy"]["board"], theme="graphite")))
    assert page_board.page.evaluate(PLACED, PANEL_IDS)["theme"] == "graphite"
    for theme in ("neon", None, 7):
        page_board.render(dict(built["roomy"], board=dict(built["roomy"]["board"], theme=theme)))
        assert page_board.page.evaluate(PLACED, PANEL_IDS)["theme"] == "slate"


def test_accent_text_is_mixed_toward_black_on_ivory_and_toward_white_on_the_dark_themes(
    built, page_board
):
    accent = "#4C8DFF"
    for theme, toward in (("slate", "white"), ("graphite", "white"), ("ivory", "black")):
        board = dict(built["roomy"]["board"], theme=theme, accent=accent)
        page_board.render(dict(built["roomy"], board=board))
        mixed = page_board.page.evaluate(
            "document.documentElement.style.getPropertyValue('--accent-text')"
        )
        assert accent.lower() in mixed.lower() and toward in mixed, (theme, mixed)


AGENTS_LOOK = """
() => {
  const shown = (el) => el.getClientRects().length > 0;
  const line = (el) => { const r = document.createRange(); r.selectNodeContents(el); return r.getClientRects()[0]; };
  const zoom = parseFloat(document.body.style.zoom) || 1;
  const agents = document.getElementById('agents');
  const lane = agents.querySelector('.lane.running');
  const label = [...lane.querySelectorAll('.lane-head > span')].find((s) => s.textContent.trim() && !s.classList.contains('n'));
  const towers = [...lane.querySelectorAll('.px')].filter(shown);
  const titles = [...lane.querySelectorAll('.card .serif, .row .name')].filter(shown);
  const most = (list) => Math.round(Math.max(0, ...list) / zoom * 10) / 10;
  return {
    headline: document.getElementById('headline').textContent,
    where: [...agents.querySelectorAll('.where')].filter(shown).length,
    running: [...lane.querySelectorAll('.card, .row')].filter(shown).length,
    towers: towers.length,
    // How far a tower's middle is from the middle of its title's first line.
    offCentre: most(towers.map((t) => {
      const box = t.getBoundingClientRect(), first = line(t.parentElement.querySelector('.serif, .name'));
      return Math.abs((box.top + box.bottom) / 2 - (first.top + first.bottom) / 2);
    })),
    // How far a running title starts from where the Running heading's text starts.
    offEdge: most(titles.map((t) => Math.abs(line(t).left - line(label).left))),
    glows: [...document.querySelectorAll('.glow')].filter(shown).length,
    tool: agents.textContent.includes('Claude'),
  };
}"""


@pytest.mark.parametrize("name", ["roomy", "busy"])
def test_switching_the_theme_either_way_redraws_the_board_as_that_theme_draws_it(
    name, built, page_board
):
    """Cards (roomy) and rows (busy). Slate and ivory draw no glows and build a tower beside each running agent,
    centred on its title, with the title where the heading's text starts. Ivory also swaps the headline for a
    calm line and drops the line of tool and repo. Graphite keeps its glows and draws no towers."""
    state = built[name]
    drawn = {}
    for theme in ("slate", "ivory", "graphite", "slate", "ivory", "graphite"):
        page_board.render(dict(state, board=dict(state["board"], theme=theme)))
        look = page_board.page.evaluate(AGENTS_LOOK)
        assert look["running"] > 0
        if theme == "ivory":
            assert look["headline"] and look["headline"] != state["headline"]
            assert look["where"] == 0 and not look["tool"]
        else:
            assert look["headline"] == state["headline"]
            assert look["where"] > 0 and look["tool"]
        if theme == "graphite":
            assert look["towers"] == 0 and look["glows"] == 3
        else:
            assert look["towers"] == look["running"] and look["glows"] == 0
            assert look["offCentre"] <= 1.5 and look["offEdge"] <= 1, (theme, look)
        # The same theme draws the same board each time, the calm line included.
        assert drawn.setdefault(theme, look) == look


def test_an_old_state_is_still_drawn_days_later(built, page_board):
    before = page_board.look()
    later = datetime.datetime.fromtimestamp(NOW + 3 * 86400, datetime.timezone.utc)
    page_board.page.clock.set_fixed_time(later)
    for name in ("busy", "first_run"):
        page_board.render(built[name])
        assert_drawn(page_board, built[name], before)


def test_fonts_from_the_shell_never_break_the_page(built, page_board):
    before = page_board.look()
    page_board.render(built["roomy"])
    for fonts in (
        None,
        {},
        {"sans": states.HOSTILE, "serif": 7},
        {"sans": "data:font/woff2;base64,AAAA", "serif": "data:text/html;base64,AAAA"},
        {"sans": None, "serif": None},
    ):
        page_board.page.evaluate("(fonts) => window.setFonts(fonts)", fonts)
    page_board.page.wait_for_timeout(200)
    assert_drawn(page_board, built["roomy"], before)
    # A font that fails to load makes the page report again, never throw.
    assert page_board.messages("rendered")


# Where the bar that sets an item aside is, against the text of its own item and the panel around it.
BARS = """() => {
  const box = (r) => [r.left, r.top, r.right, r.bottom];
  const panel = document.getElementById('needs');
  const words = (el) => { const r = document.createRange(); r.selectNodeContents(el); return [...r.getClientRects()].map(box); };
  return {
    panel: box(panel.getBoundingClientRect()),
    window: [innerWidth, innerHeight],
    cut: [...document.querySelectorAll('section:not([hidden])')].filter((el) => el.scrollHeight > el.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1).map((el) => el.id),
    bars: [...panel.querySelectorAll('.aside')].map((bar) => ({
      id: bar.dataset.id,
      mark: bar.dataset.mark,
      opacity: getComputedStyle(bar).opacity,
      clickable: getComputedStyle(bar).pointerEvents !== 'none',
      box: box(bar.getBoundingClientRect()),
      buttons: [...bar.querySelectorAll('button')].map((b) => ({ how: b.dataset.how, text: b.textContent, box: box(b.getBoundingClientRect()) })),
      text: [...bar.parentNode.querySelectorAll('.label, .title, .detail, .serif, .src')].flatMap(words)
        .concat([...bar.parentNode.querySelectorAll('button')].filter((b) => !bar.contains(b)).map((b) => box(b.getBoundingClientRect()))),
    })),
  };
}"""


def apart(a, b):
    return a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]


def inside(inner, outer):
    return (
        inner[0] >= outer[0]
        and inner[1] >= outer[1]
        and inner[2] <= outer[2]
        and inner[3] <= outer[3]
    )


def drawn_needs(state):
    """The items the Needs you panel has room for: the first and the four after it."""
    return state["needsYou"][:5]


@pytest.mark.parametrize("name", SCENARIOS)
def test_every_item_shown_can_be_set_aside_and_only_by_its_own_id(name, built, page_board):
    state = built[name]
    page_board.render(state)
    page = page_board.page
    bars = page.evaluate(BARS)["bars"]
    if "needs_you" not in state["board"]["panels"]:
        return
    assert [(b["id"], b["mark"]) for b in bars] == [
        (n["id"], n["mark"]) for n in drawn_needs(state)
    ]
    for bar in bars:
        assert [b["how"] for b in bar["buttons"]] == ["hour", "tomorrow", "dismiss"]
        assert all(b["text"].strip() for b in bar["buttons"])
    page.evaluate(CLICK_ASIDE)
    sent = page_board.messages("snooze")
    assert sent == [
        {"id": n["id"], "mark": n["mark"], "how": how}
        for n in drawn_needs(state)
        for how in ("hour", "tomorrow", "dismiss")
    ]
    # Setting an item aside never opens it.
    assert page_board.messages("open") == [] and page_board.messages("openSession") == []
    assert page_board.messages("bringBack") == []


@pytest.mark.parametrize("name", ["busy", "roomy", "touched", "some_set_aside"])
def test_the_bar_shows_only_under_the_pointer_and_covers_nothing(name, built, page_board):
    state = built[name]
    page_board.render(state)
    page = page_board.page
    before = page.evaluate(BARS)
    assert before["bars"], "nothing to hover"
    assert all(bar["opacity"] == "0" and not bar["clickable"] for bar in before["bars"])
    for n, resting in enumerate(before["bars"]):
        row = page.locator("#needs .featured, #needs .need").nth(n)
        if not row.is_visible():
            # The panel had no room for this row: it is hidden and counted, and cannot be pointed at.
            continue
        row.hover()
        page.wait_for_function(
            "(n) => getComputedStyle(document.querySelectorAll('#needs .aside')[n]).opacity === '1'",
            arg=n,
        )
        seen = page.evaluate(BARS)
        for m, bar in enumerate(seen["bars"]):
            assert bar["clickable"] == (m == n), (n, m)
        bar = seen["bars"][n]
        # Showing it moves nothing: it is where it was while hidden, and no panel grew.
        assert bar["box"] == resting["box"]
        assert seen["cut"] == before["cut"]
        assert inside(bar["box"], seen["panel"]), (n, bar["box"], seen["panel"])
        assert bar["box"][2] <= seen["window"][0] and bar["box"][3] <= seen["window"][1]
        for button in bar["buttons"]:
            assert inside(button["box"], bar["box"])
            assert button["box"][2] - button["box"][0] > 20
        for text in bar["text"]:
            assert apart(bar["box"], text), (n, bar["box"], text)
    # The keyboard reaches it too.
    page.mouse.move(0, 0)
    page.focus("#needs .aside button")
    page.wait_for_function(
        "() => getComputedStyle(document.querySelector('#needs .aside')).opacity === '1'"
    )


def test_a_click_on_the_bar_names_the_item_and_fades_it_until_the_board_answers(built, page_board):
    state = built["roomy"]
    page_board.render(state)
    page = page_board.page
    second = state["needsYou"][1]
    page.locator("#needs .need").first.hover()
    page.locator("#needs .need").first.locator(".aside button", has_text="Tomorrow").click()
    assert page_board.messages("snooze") == [
        {"id": second["id"], "mark": second["mark"], "how": "tomorrow"}
    ]
    faded = "() => [...document.querySelectorAll('#needs .going')].map((el) => el.querySelector('.aside').dataset.id)"
    assert page.evaluate(faded) == [second["id"]]
    # A collect that was already running still has the item: it stays faded, not back to normal.
    page_board.render(state)
    assert page.evaluate(faded) == [second["id"]]
    # The next collect has dropped it, as the board does once the file is written.
    after = dict(state, needsYou=[n for n in state["needsYou"] if n is not second], setAside=1)
    page_board.render(after)
    assert page.evaluate(faded) == []
    assert second["title"] not in page_board.look()["panels"]["needs_you"]["text"]


@pytest.mark.parametrize("name", ["some_set_aside", "all_set_aside"])
def test_what_was_set_aside_is_counted_and_can_be_brought_back(name, built, page_board):
    state = built[name]
    assert state["setAside"] > 0
    page_board.render(state)
    seen = page_board.look()
    assert seen["headline"] == state["headline"]
    line = page_board.page.locator("#needs .back")
    assert str(state["setAside"]) in line.inner_text()
    box, panel = line.bounding_box(), page_board.page.locator("#needs").bounding_box()
    assert box["x"] >= panel["x"] and box["x"] + box["width"] <= panel["x"] + panel["width"]
    assert box["y"] + box["height"] <= panel["y"] + panel["height"]
    assert page_board.page.evaluate(BARS)["cut"] == []
    line.locator("button").click()
    assert page_board.messages("bringBack") == [True]
    assert page_board.messages("snooze") == []


def test_nothing_set_aside_leaves_no_line_about_it(built, page_board):
    page_board.render(built["roomy"])
    assert page_board.page.locator("#needs [data-restore]").count() == 0
    for junk in (None, -1, 2.5, "3", states.HOSTILE, [1], {}):
        page_board.render(dict(built["roomy"], setAside=junk))
        assert page_board.page.locator("#needs [data-restore]").count() == 0
    assert_no_markup_got_through(page_board.look(), page_board.look())


def test_an_item_whose_id_is_not_one_of_the_boards_cannot_be_set_aside(built, page_board):
    state = built["roomy"]
    bad = [states.HOSTILE, "A" * 16, "a" * 15, "a" * 17, "", None, 7, "a" * 16 + '" x="']
    for junk in bad:
        for field in ("id", "mark"):
            items = [dict(n, **{field: junk}) for n in state["needsYou"]]
            page_board.render(dict(state, needsYou=items))
            assert page_board.page.locator(".aside").count() == 0, (field, junk)
    # A bar that was tampered with after it was drawn sends nothing either.
    page_board.render(state)
    page_board.page.evaluate(
        "() => { const bar = document.querySelector('.aside'); bar.dataset.id = 'nope';"
        " bar.querySelector('button').click(); const b = document.querySelectorAll('.aside')[1];"
        " b.querySelector('button').dataset.how = 'forever'; b.querySelector('button').click(); }"
    )
    assert page_board.messages("snooze") == []


def test_without_the_shell_there_is_no_bar_and_no_way_back(built, browser):
    # A plain browser showing state.json: nobody would act on the click, so nothing is offered.
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    context.route(re.compile(r"^https?://"), lambda route: route.abort())
    page = context.new_page()
    page.goto(PAGE.as_uri())
    page.evaluate("(state) => window.render(state)", built["some_set_aside"])
    assert page.locator("#needs .need").count() > 0
    assert page.locator(".aside").count() == 0
    assert page.locator("[data-restore]").count() == 0
    assert "set aside" in page.locator("#needs .back").inner_text()
    context.close()


# The journal: what the user opened steps down, and the page says which item that was.

MOVING = """() => {
  const shown = (el) => !!el && el.getClientRects().length > 0;
  const text = (el) => (el ? el.textContent.replace(/\\s+/g, ' ').trim() : '');
  const link = (el) => (el ? el.dataset.session || el.dataset.url || '' : '');
  const named = (el) => (el && el.dataset.item ? [el.dataset.item, el.dataset.mark] : null);
  const block = document.querySelector('#needs .moving');
  return {
    head: text(block && block.querySelector('.moving-head')),
    headShown: shown(block && block.querySelector('.moving-head')),
    rows: [...document.querySelectorAll('#needs .mv')].map((row) => ({
      shown: shown(row), name: text(row.querySelector('.name')), time: text(row.querySelector('.time')),
      link: link(row), named: named(row),
    })),
    // Every item of the queue: the button that opens it, and which item that button names.
    queue: [...document.querySelectorAll('#needs .featured, #needs .need')].map((row) => {
      const button = row.querySelector('.acts [data-url], .acts [data-session]');
      return { title: text(row.querySelector('.title, .serif')), link: link(button), named: named(button) };
    }),
    done: [...document.querySelectorAll('#agents .done .card, #agents .done .row')].map((el) => ({ link: link(el), looked: el.dataset.looked || null })),
    others: [...document.querySelectorAll('[data-item], [data-looked]')]
      .filter((el) => !el.closest('#needs .acts, #needs .mv, #agents .done')).length,
    faded: [...document.querySelectorAll('.going')].length,
  };
}"""
CLICK_NAMED = (
    "() => document.querySelectorAll('[data-item], [data-looked]').forEach((el) => el.click())"
)


def test_what_you_opened_is_listed_under_the_queue_with_how_long_ago(built, page_board):
    state = built["some_in_progress"]
    moving = state["inProgress"]
    page_board.render(state)
    seen = page_board.page.evaluate(MOVING)
    assert seen["head"] == "In progress 2"
    assert [row["name"] for row in seen["rows"]] == [flat(n["title"]) for n in moving]
    assert all(row["shown"] and row["time"] == "opened 1 min ago" for row in seen["rows"])
    # A row still opens what its item opened, and none of them is left in the queue above.
    assert [row["link"] for row in seen["rows"]] == [n["session"] or n["url"] for n in moving]
    assert [row["title"] for row in seen["queue"]] == [flat(n["title"]) for n in state["needsYou"]]
    assert page_board.look()["headline"] == "Three things need you."
    # Twenty-five minutes on the same state says so: the time is counted, not written down.
    page_board.page.clock.set_fixed_time(PAGE_TIME + datetime.timedelta(minutes=25))
    page_board.render(state)
    times = {row["time"] for row in page_board.page.evaluate(MOVING)["rows"]}
    assert times == {"opened 25 min ago"}


def test_with_everything_in_progress_the_panel_says_where_it_went(built, page_board):
    state = built["all_in_progress"]
    page_board.render(state)
    seen = page_board.page.evaluate(MOVING)
    assert seen["queue"] == [{"title": "Nothing needs you right now.", "link": "", "named": None}]
    assert "in progress below" in page_board.look()["panels"]["needs_you"]["text"]
    # The head counts all of them; only a few are listed.
    assert seen["head"] == "In progress %d" % len(state["inProgress"])
    assert 0 < len(seen["rows"]) < len(state["inProgress"])


@pytest.mark.parametrize("name", SCENARIOS)
def test_only_an_items_own_button_names_it_and_only_by_what_the_state_gave(name, built, page_board):
    state = built[name]
    page_board.render(state)
    seen = page_board.page.evaluate(MOVING)
    on = state["inProgress"] is not None
    if "needs_you" in state["board"]["panels"]:
        for row, item in zip(seen["queue"], drawn_needs(state)):
            # An item an agent left a result for is answered in the result's sheet: its own
            # button opens the pull request and tells the journal nothing.
            came = (item.get("handedOff") or {}).get("result")
            named = [item["id"], item["mark"]] if on and row["link"] and not came else None
            assert row["named"] == named, item["title"]
        for row, item in zip(seen["rows"], state["inProgress"] or []):
            assert row["named"] == ([item["id"], item["mark"]] if row["link"] else None)
    if "agents" in state["board"]["panels"]:
        keys = [s["key"] for s in state["agents"]["done"]]
        assert [card["looked"] for card in seen["done"]] == [
            key if on and card["link"] else None for card, key in zip(seen["done"], keys)
        ]
    assert seen["others"] == 0
    # What a click sends is what was drawn, and using a button never sets anything aside.
    page_board.page.evaluate(CLICK_NAMED)
    drawn = [row["named"] for row in seen["queue"] + seen["rows"] if row["named"]]
    assert page_board.messages("acted") == [{"id": i, "mark": m} for i, m in drawn]
    assert page_board.messages("looked") == [c["looked"] for c in seen["done"] if c["looked"]]
    assert page_board.messages("snooze") == [] and page_board.messages("bringBack") == []
    if not on:
        assert drawn == [] and page_board.messages("looked") == []


def test_using_an_items_button_opens_it_names_it_and_fades_it(built, page_board):
    state = built["roomy"]
    page_board.render(state)
    page = page_board.page
    second = state["needsYou"][1]
    row = page.locator("#needs .need").first
    row.locator(".acts [data-item]").click()
    assert page_board.messages("open") == [second["url"]]
    assert page_board.messages("acted") == [{"id": second["id"], "mark": second["mark"]}]
    faded = "() => [...document.querySelectorAll('#needs .going')].map((el) => el.querySelector('.aside').dataset.id)"
    assert page.evaluate(faded) == [second["id"]]
    # The next collect has moved it under the queue, as the board does once the line is marked.
    rest = [n for n in state["needsYou"] if n is not second]
    page_board.render(dict(state, needsYou=rest, inProgress=[dict(second, since=NOW)]))
    seen = page.evaluate(MOVING)
    assert (seen["head"], seen["faded"]) == ("In progress 1", 0)
    assert [r["name"] for r in seen["rows"]] == [flat(second["title"])]
    assert flat(second["title"]) not in [r["title"] for r in seen["queue"]]


def test_asking_what_an_item_is_or_setting_it_aside_is_not_opening_it(built, page_board):
    state = built["roomy"]
    page_board.render(state)
    page = page_board.page
    row = page.locator("#needs .need").first
    row.locator("[data-brief]").click()
    row.hover()
    row.locator(".aside button", has_text="Tomorrow").click()
    assert len(page_board.messages("brief")) == 1 and len(page_board.messages("snooze")) == 1
    assert page_board.messages("acted") == [] and page_board.messages("looked") == []


def test_a_finished_session_you_open_is_named_once_by_its_key(built, page_board):
    state = built["roomy"]
    (done,) = state["agents"]["done"]
    page_board.render(state)
    page = page_board.page
    page.locator("#agents .done .card").click()
    assert page_board.messages("looked") == [done["key"]]
    opened = page_board.messages("openSession") + page_board.messages("open")
    assert opened == [done["session"] or done["url"]]
    assert page.evaluate(MOVING)["faded"] == 1
    # The keyboard says the same, and sessions that are not finished are never named.
    page_board.render(state)
    page.focus("#agents .done .card")
    page.keyboard.press("Enter")
    assert page_board.messages("looked") == [done["key"]] * 2
    page.evaluate(
        "() => document.querySelectorAll('#agents .waiting .card, #agents .running .card').forEach((el) => el.click())"
    )
    assert page_board.messages("looked") == [done["key"]] * 2
    assert page_board.messages("acted") == []


def test_a_row_in_progress_opens_its_item_again_from_the_keyboard(built, page_board):
    state = built["some_in_progress"]
    first = state["inProgress"][0]
    page_board.render(state)
    page_board.page.focus("#needs .mv")
    page_board.page.keyboard.press("Enter")
    opened = page_board.messages("openSession") + page_board.messages("open")
    assert opened == [first["session"] or first["url"]]
    assert page_board.messages("acted") == [{"id": first["id"], "mark": first["mark"]}]


QUEUE_SHOWN = "() => [...document.querySelectorAll('#needs .need')].filter((el) => el.getClientRects().length).length"


@pytest.mark.parametrize(
    "size", [(1280, 720), (1440, 900), (2560, 1440)], ids=lambda s: "%dx%d" % s
)
def test_rows_in_progress_cost_the_queue_nothing_and_their_count_stays(size, built, open_board):
    state = built["busy_in_progress"]
    page_board = open_board(size)
    page_board.render(state)
    page = page_board.page
    seen = page.evaluate(MOVING)
    assert seen["headShown"] and seen["head"] == "In progress %d" % len(state["inProgress"])
    shown = [row for row in seen["rows"] if row["shown"]]
    # Rows are hidden from the bottom, so the ones left are the first ones.
    assert shown == seen["rows"][: len(shown)]
    assert page.evaluate(BARS)["cut"] == []
    if size == (2560, 1440):
        assert len(shown) == len(seen["rows"]) > 0, "the large window has room for every row"
    # With the rows taken away and the panel fitted again, the queue shows no more than it did:
    # a row in progress only ever takes room that nothing in the queue could use.
    with_rows = page.evaluate(QUEUE_SHOWN)
    page.evaluate(
        "() => { document.querySelectorAll('#needs .mv').forEach((el) => el.remove()); fitNeeds(); }"
    )
    assert page.evaluate(QUEUE_SHOWN) == with_rows


def test_in_progress_of_the_wrong_shape_never_breaks_the_page(built, page_board):
    state = built["roomy"]
    before = page_board.look()
    junk = (3, "soon", {}, states.HOSTILE, [None, 7, "x", [], {}], [{"title": states.HOSTILE}])
    for moving in junk:
        page_board.render(dict(state, inProgress=moving))
        assert_no_markup_got_through(page_board.look(), before)
        seen = page_board.page.evaluate(MOVING)
        # Only a list is the journal's; anything else is the journal being off.
        assert any(row["named"] for row in seen["queue"]) == isinstance(moving, list)
        assert all(row["named"] is None and row["link"] == "" for row in seen["rows"])
    odd = dict(state["needsYou"][1], since=states.HOSTILE, url=states.SCRIPT_LINK, session="x")
    page_board.render(dict(state, inProgress=[odd]))
    (row,) = page_board.page.evaluate(MOVING)["rows"]
    assert (row["time"], row["link"], row["named"]) == ("", "", None)


def test_an_item_or_a_finish_named_in_the_wrong_shape_is_never_reported(built, page_board):
    state = built["roomy"]
    bad = [states.HOSTILE, "A" * 16, "a" * 15, "a" * 17, "", None, 7, "a" * 16 + '" x="']
    for junk in bad:
        for field in ("id", "mark"):
            items = [dict(n, **{field: junk}) for n in state["needsYou"]]
            page_board.render(dict(state, needsYou=items, inProgress=items[:2]))
            assert page_board.page.locator("[data-item]").count() == 0, (field, junk)
        done = [dict(s, key=junk) for s in state["agents"]["done"]]
        page_board.render(dict(state, agents=dict(state["agents"], done=done)))
        assert page_board.page.locator("[data-looked]").count() == 0, junk
    # What was tampered with after it was drawn sends nothing either.
    page_board.render(state)
    page_board.page.evaluate(
        "() => { const b = document.querySelector('[data-item]'); b.dataset.mark = 'nope'; b.click();"
        " const c = document.querySelector('[data-looked]'); c.dataset.looked = 'x; rm -rf ~'; c.click(); }"
    )
    assert page_board.messages("acted") == [] and page_board.messages("looked") == []


def test_without_the_shell_what_is_in_progress_is_drawn_and_nothing_is_named(built, browser):
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    context.route(re.compile(r"^https?://"), lambda route: route.abort())
    page = context.new_page()
    page.goto(PAGE.as_uri())
    page.evaluate("(state) => window.render(state)", built["some_in_progress"])
    assert page.locator("#needs .mv").count() == 2
    assert page.locator("[data-item], [data-looked]").count() == 0
    context.close()


# The three tests below break the page on purpose, to prove a real break would be caught.


def test_a_render_that_throws_fails_the_test(built, page_board):
    from playwright.sync_api import Error

    throws = "() => window.render(new Proxy({}, { get() { throw new Error('boom'); } }))"
    with pytest.raises(Error, match="boom"):
        page_board.page.evaluate(throws)
    # Put a good state back: the page repaints on a timer and would throw again.
    page_board.render(built["quiet"])


def test_an_empty_panel_fails_the_test(built, page_board):
    before = page_board.look()
    state = built["roomy"]
    page_board.render(state)
    assert_drawn(page_board, state, before)
    emptied = "(id) => { const el = document.getElementById(id); el.innerHTML = el.querySelector('.head, h2').outerHTML; }"
    page_board.page.evaluate(emptied, "today")
    with pytest.raises(AssertionError, match="today is empty"):
        assert_drawn(page_board, state, before)
    page_board.render(state)
    page_board.page.evaluate("() => { document.querySelector('.lane').innerHTML = ''; }")
    with pytest.raises(AssertionError, match="lane is empty"):
        assert_drawn(page_board, state, before)


def test_markup_that_gets_through_fails_the_test(built, page_board):
    before = page_board.look()
    page_board.render(built["quiet"])
    unescaped = "(html) => { document.querySelector('#needs .title').innerHTML = 'x' + html; }"
    for payload in states.PAYLOADS[:2] + states.PAYLOADS[3:]:
        page_board.page.evaluate(unescaped, payload)
        with pytest.raises(AssertionError):
            assert_no_markup_got_through(page_board.look(), before)
    # The payload that breaks out of an attribute, in an attribute.
    in_attribute = "(html) => { document.querySelector('#needs .title').innerHTML = '<i title=\"' + html + '\"></i>'; }"
    page_board.page.evaluate(in_attribute, states.PAYLOADS[2])
    seen = page_board.look()
    assert seen["planted"] and seen["handlers"]
    # And the first one really runs.
    page_board.page.evaluate(unescaped, states.HOSTILE)
    page_board.page.wait_for_function("() => window.__pwned === 1")
    assert page_board.look()["pwned"] == "number"
    # The broken image logged an error, which is what this test wanted.
    page_board.errors.clear()
