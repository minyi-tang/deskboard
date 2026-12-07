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
from tests.page.conftest import PANEL_IDS

SCENARIOS = sorted(states.SCENARIOS)
LANES = ("waiting", "running", "done")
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


def on_screen(seen):
    """What a person could see or click. A hidden panel may keep what it last drew."""
    panels = {name: panel for name, panel in seen["panels"].items() if panel["shown"]}
    return dict(seen, panels=panels, urls=None, sessions=None)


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
    assert seen["headline"] == flat(state["headline"])
    if "needs_you" in wanted and state["needsYou"]:
        assert flat(state["needsYou"][0]["title"]) in panels["needs_you"]["text"]
    if "agents" in wanted:
        for lane in LANES:
            for session in state["agents"][lane][:1]:
                assert flat(session["title"]) in panels["agents"]["text"], lane
                assert session["tool"] in panels["agents"]["text"], lane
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
        if keep_board:
            assert_panels_are_drawn(seen, state)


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
    assert all(url.startswith("https://") for url in opened)


def test_a_waiting_session_opens_the_session_and_the_keyboard_works_too(built, page_board):
    state = built["roomy"]
    waiting = state["agents"]["waiting"][0]
    assert waiting["session"] and waiting["url"]
    page_board.render(state)
    page_board.page.click("#needs button")
    assert page_board.messages("openSession") == [waiting["session"]]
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
    offered = page_board.page.evaluate(BRIEF)["asks"]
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
    assert page_board.page.evaluate(BRIEF)["asks"] == offered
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


def test_the_order_of_panels_places_them_and_none_leaves_the_window(built, page_board):
    """board.panels in any order: the documented placement, inside the window, no overlap."""
    before = page_board.look()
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
        assert (boxes["needs_you"][0] < boxes["agents"][0]) == needs_first, order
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
