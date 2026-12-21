"""Where web/index.html puts things: every scenario, at several window sizes, in every theme.

The other page tests read the DOM, and text that is in the DOM can still be cut
off by its panel or pushed out of the window. These tests measure the boxes
instead. They compare no pictures: fonts differ between machines, so a stored
image would fail for reasons that are not bugs. What they hold the page to:

- the header and every panel are inside the window, none covers another, and
  no panel stops short of the bottom of the board;
- nothing inside a panel is cut off by it. A panel may shorten what it shows
  only where the page says so itself, with an ellipsis or a line clamp, or by
  leaving whole rows out and counting them ("2 more"). An icon or a decoration
  hidden from screen readers may clip itself, but not be cut off by the panel.

With DESKBOARD_PAGE_SHOTS set to a folder, pictures of the boards measured are
saved there for a person to look at: every theme at the size the page is drawn
for, the default theme at the other sizes, and any board that failed, with a
red outline around what is wrong. CI uploads them.
"""

import itertools
import os
import pathlib

import pytest

from deskboard import config
from tests.page import states
from tests.page.conftest import BROWSER, PANEL_IDS

# Width and height of the window. The Mac shell fills the screen, so these are screens:
# two laptops, an external display, and the largest size the page scales up to.
WIDE = ((1280, 720), (1440, 900), (1920, 1080), (2560, 1440))
# The two external displays turned on their side: the page stacks its panels there.
TALL = ((1080, 1920), (1440, 2560))
SIZES = WIDE + TALL
DESIGNED_FOR = (1440, 900)
SCENARIOS = sorted(states.SCENARIOS)
SHOTS = os.environ.get("DESKBOARD_PAGE_SHOTS")
# The page fits its lists with whole CSS pixels and a pixel to spare, so a row may sit a pixel or so
# over; less than two CSS pixels is rounding, not a cut. In window pixels that grows with the page scale.
SLACK = 2

# The boxes of the header and the panels, in window pixels, and everything in them that is cut off.
MEASURE = """
(ids) => {
  const box = (el) => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; };
  const shown = (el) => el.getClientRects().length > 0;
  const say = (el) => {
    const name = el.classList.length ? '.' + [...el.classList].join('.') : el.tagName.toLowerCase();
    const text = el.textContent.replace(/\\s+/g, ' ').trim();
    return name + (text ? ' "' + (text.length > 48 ? text.slice(0, 48) + '...' : text) + '"' : '');
  };
  // The page marks what it means to shorten: one line with an ellipsis, or a clamp to a few lines.
  const shortens = (style) => style.textOverflow === 'ellipsis' || !['', 'none'].includes(style.webkitLineClamp || '');
  const clips = (style) => style.overflowX !== 'visible' || style.overflowY !== 'visible';
  // Window pixels per CSS pixel: the page scales itself with zoom.
  const board = document.getElementById('board');
  const scale = board.getBoundingClientRect().width / board.offsetWidth;
  const SLACK = 2 * scale;
  const inside = (el, style) => {
    const r = box(el), px = (side) => (parseFloat(style['border' + side + 'Width']) + parseFloat(style['padding' + side])) * scale;
    return [r[0] + px('Left'), r[1] + px('Top'), r[2] - px('Right'), r[3] - px('Bottom')];
  };
  const cut = [];
  const found = (panel, el, text) => { cut.push({ panel: panel, text: text }); el.style.outline = '3px solid red'; el.style.outlineOffset = '-3px'; };
  // Content that is larger than a box that clips it, whatever element holds it.
  const spills = (panel, el, name) => {
    const tall = el.scrollHeight - el.clientHeight, wide = el.scrollWidth - el.clientWidth;
    if (tall > 1) found(panel, el, name + ' holds ' + tall + 'px more than its height shows');
    if (wide > 1) found(panel, el, name + ' holds ' + wide + 'px more than its width shows');
  };
  const walk = (panel, parent, room, roomName) => {
    for (const el of parent.children) {
      if (!shown(el)) continue;
      const r = box(el);
      const over = { left: room[0] - r[0], top: room[1] - r[1], right: r[2] - room[2], bottom: r[3] - room[3] };
      const side = Object.keys(over).sort((a, b) => over[b] - over[a])[0];
      if (over[side] > SLACK) {
        found(panel, el, say(el) + ' is cut off: ' + Math.round(over[side]) + 'px past the ' + side + ' of ' + roomName);
        continue;
      }
      // An icon, or a decoration the page hides from screen readers (the running agents' towers), holds no text:
      // it may clip what is inside it, as a tower hides the row that sinks out of sight.
      if (el.tagName.toLowerCase() === 'svg' || el.getAttribute('aria-hidden') === 'true') continue;
      const style = getComputedStyle(el);
      if (!clips(style)) { walk(panel, el, room, roomName); continue; }
      if (shortens(style)) continue;
      spills(panel, el, say(el));
      walk(panel, el, [Math.max(room[0], r[0]), Math.max(room[1], r[1]), Math.min(room[2], r[2]), Math.min(room[3], r[3])], say(el));
    }
  };
  const boxes = {};
  const header = document.querySelector('header');
  boxes.header = box(header);
  walk('header', header, [0, 0, innerWidth, innerHeight], 'the window');
  const parts = [...header.children].filter(shown);
  for (const el of parts.slice(1)) {
    if (box(parts[0])[2] > box(el)[0] + SLACK) found('header', el, say(parts[0]) + ' runs into ' + say(el));
  }
  for (const name in ids) {
    const el = document.getElementById(ids[name]);
    if (el.hidden || !shown(el)) continue;
    boxes[name] = box(el);
    spills(name, el, 'the panel');
    walk(name, el, inside(el, getComputedStyle(el)), 'the panel');
  }
  return {
    boxes: boxes, cut: cut, scale: scale, width: innerWidth, height: innerHeight,
    theme: document.documentElement.getAttribute('data-theme') || 'slate',
  };
}
"""
CLEAR = "() => document.querySelectorAll('[style*=outline]').forEach((el) => { el.style.outline = ''; el.style.outlineOffset = ''; })"


def problems(measured):
    """Every layout fault in what MEASURE saw, one line each, naming the panel."""
    boxes, slack = measured["boxes"], SLACK * measured["scale"]
    found = []
    for name, (left, top, right, bottom) in boxes.items():
        over = max(-left, -top, right - measured["width"], bottom - measured["height"])
        if over > slack:
            found.append("%s: leaves the window by %dpx" % (name, round(over)))
        if name != "header" and (right - left < 200 or bottom - top < 150):
            found.append("%s: is only %d by %d" % (name, right - left, bottom - top))
    for a, b in itertools.combinations(boxes, 2):
        (al, at, ar, ab), (bl, bt, br, bb) = boxes[a], boxes[b]
        wide, tall = min(ar, br) - max(al, bl), min(ab, bb) - max(at, bt)
        if wide > slack and tall > slack:
            found.append("%s: overlaps %s by %d by %d px" % (a, b, round(wide), round(tall)))
    # The panels fill the board: one with nothing under it goes as far down as the lowest does.
    floor = max(bottom for _, _, _, bottom in boxes.values())
    for name, (left, _, right, bottom) in boxes.items():
        under = [b for b in boxes.values() if b[1] >= bottom and b[0] < right and b[2] > left]
        if not under and floor - bottom > slack:
            found.append("%s: stops %dpx short of the bottom of the board" % (name, floor - bottom))
    return found + ["%s: %s" % (item["panel"], item["text"]) for item in measured["cut"]]


def measure(page_board, state, size, theme, scenario=None):
    """Draw ``state`` in a board opened at ``size``; return what MEASURE saw and the faults in it."""
    page = page_board.page
    page_board.render(dict(state, board=dict(state["board"], theme=theme)))
    measured = page.evaluate(MEASURE, PANEL_IDS)
    found = problems(measured)
    pictured = found or size == DESIGNED_FOR or theme == config.THEMES[0]
    if SHOTS and scenario and pictured:
        name = "%s-%dx%d-%s%s.png" % (scenario, size[0], size[1], theme, "-FAILED" if found else "")
        folder = pathlib.Path(SHOTS) / BROWSER
        folder.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(folder / name))
    page.evaluate(CLEAR)
    return measured, found


@pytest.mark.parametrize("size", SIZES, ids=lambda size: "%dx%d" % size)
@pytest.mark.parametrize("name", SCENARIOS)
def test_nothing_overflows_overlaps_or_is_cut_off(name, size, built, open_board):
    page_board, state, failed = open_board(size), built[name], []
    for theme in config.THEMES:
        measured, found = measure(page_board, state, size, theme, scenario=name)
        assert measured["theme"] == theme
        assert (measured["width"], measured["height"]) == size
        assert set(measured["boxes"]) == set(state["board"]["panels"]) | {"header"}
        failed += ["%s (%s)" % (line, theme) for line in found]
    where = "%s at %d by %d in %s" % (name, size[0], size[1], BROWSER)
    assert not failed, "layout of %s:\n  %s" % (where, "\n  ".join(failed))


# What is shown and what the closing line of Needs you and of each lane says is left out.
COUNTED = """
() => [...document.querySelectorAll('#needs, .lane')].map((box) => {
  const shown = (el) => !!el && el.getClientRects().length > 0;
  const tail = box.querySelector('.more, .lane > .sub');
  return {
    name: box.id || box.classList[1],
    rows: [...box.querySelectorAll('.featured .label, .need, .card, .row')].filter(shown).length,
    rest: shown(tail) ? parseInt(tail.textContent, 10) : 0,
  };
})
"""


@pytest.mark.parametrize("size", SIZES, ids=lambda size: "%dx%d" % size)
@pytest.mark.parametrize("name", SCENARIOS)
def test_rows_left_out_for_want_of_room_are_counted(name, size, built, open_board):
    """Shown and counted add up to what the state holds, so a row is hidden only with a count."""
    state, page_board = built[name], open_board(size)
    page_board.render(state)
    wanted = {lane: len(state["agents"][lane]) for lane in ("waiting", "running", "done")}
    wanted["needs"] = len(state["needsYou"])
    for box in page_board.page.evaluate(COUNTED):
        assert box["rows"] + box["rest"] == wanted[box["name"]], (box, size)
        assert box["rows"] or not wanted[box["name"]], (box, size)


def test_a_larger_window_shows_more_rows(built, open_board):
    shown = []
    for size in (WIDE[0], WIDE[-1]):
        page_board = open_board(size)
        page_board.render(built["busy"])
        shown.append(sum(box["rows"] for box in page_board.page.evaluate(COUNTED)))
    assert shown[0] < shown[1]


def test_a_window_that_changes_size_is_fitted_again(built, open_board):
    """The screen changed under a board already drawn: it looks as if it had been opened there.

    That holds for a screen turned on its side and back, which is a change of size like any other.
    """
    fitted = (
        "(h) => Math.abs(document.getElementById('board').getBoundingClientRect().bottom - h) < 1"
    )
    for name in ("busy", "crowded"):
        page_board = open_board(WIDE[-1])
        page_board.render(built[name])
        for size in (WIDE[0], TALL[-1], WIDE[-1], TALL[0], WIDE[1]):
            fresh = open_board(size)
            fresh.render(built[name])
            page_board.page.set_viewport_size({"width": size[0], "height": size[1]})
            page_board.page.wait_for_function(fitted, arg=size[1])
            again = page_board.page.evaluate(MEASURE, PANEL_IDS)
            assert problems(again) == [], (name, size)
            assert again["boxes"] == fresh.page.evaluate(MEASURE, PANEL_IDS)["boxes"], (name, size)
            assert page_board.page.evaluate(COUNTED) == fresh.page.evaluate(COUNTED), (name, size)


# Whether the page stacked its panels, and how far it scaled itself.
STACKED = "() => ({ tall: document.body.classList.contains('tall'), zoom: parseFloat(document.body.style.zoom) })"


@pytest.mark.parametrize("size", SIZES, ids=lambda size: "%dx%d" % size)
def test_a_screen_taller_than_wide_stacks_the_panels(size, built, open_board):
    """Wide: Needs you is a column beside the rest. Tall: it runs the full width above them."""
    page_board = open_board(size)
    page_board.render(built["busy"])
    boxes = page_board.page.evaluate(MEASURE, PANEL_IDS)["boxes"]
    stacked = page_board.page.evaluate(STACKED)
    needs, agents, today, github = (boxes[n] for n in ("needs_you", "agents", "today", "github"))

    def level(a, b):
        """Two edges line up, to within the rounding of a scaled page."""
        return abs(a - b) < 1

    assert stacked["tall"] == (size in TALL)
    assert 0.8 <= stacked["zoom"] <= 1.35
    assert agents[3] <= today[1]
    if size in TALL:
        assert needs[3] <= agents[1]
        assert level(needs[0], agents[0]) and level(needs[0], today[0])
        assert level(needs[2], agents[2]) and level(needs[2], github[2])
    else:
        assert needs[2] <= agents[0]
        assert level(needs[1], agents[1]) and level(needs[3], today[3])


def test_refit_lays_the_board_out_again_and_reports_it(built, open_board):
    """What "Refit to Screen" in the shell's menu calls: a fit gone wrong is put right, and the shell is told."""

    def boxes(made):
        return made.page.evaluate(MEASURE, PANEL_IDS)["boxes"]

    for size in (WIDE[1], TALL[0]):
        fresh, page_board = open_board(size), open_board(size)
        for made in (fresh, page_board):
            made.render(built["busy"])
        page = page_board.page
        page.evaluate(
            "() => { document.body.style.zoom = 0.5; document.body.classList.toggle('tall'); }"
        )
        assert boxes(page_board) != boxes(fresh)
        told = len(page_board.messages("rendered"))
        page.evaluate("() => window.refit()")
        assert boxes(page_board) == boxes(fresh)
        assert page.evaluate(COUNTED) == fresh.page.evaluate(COUNTED)
        reports = page_board.messages("rendered")
        assert len(reports) == told + 1
        assert (reports[-1]["width"], reports[-1]["height"]) == size


# The tests below break the page on purpose, to prove a real break would be caught and named.

BREAKS = {
    "a card too many": (
        "() => { const lane = document.querySelector('.lane.running');"
        " for (let i = 0; i < 9; i++) lane.insertAdjacentHTML('beforeend', '<div class=\"card\"><span class=\"serif\">One more</span></div>'); }",
        "agents: .card",
        "is cut off",
    ),
    "a word too long to wrap": (
        "() => { document.querySelector('#needs .featured .title').textContent = 'W'.repeat(120); }",
        "needs_you: the panel holds",
        "more than its width shows",
    ),
    "a panel wider than its place": (
        "() => { document.getElementById('github').style.minWidth = '700px'; }",
        "github: leaves the window",
        "",
    ),
    "a panel over another": (
        "() => { document.getElementById('today').style.transform = 'translateY(-200px)'; }",
        "agents: overlaps today",
        "",
    ),
    "a headline pushed off the screen": (
        "() => { document.getElementById('headline').style.marginLeft = '-300px'; }",
        "header: h1",
        "past the left of the window",
    ),
}


@pytest.mark.parametrize("how", sorted(BREAKS))
def test_a_broken_layout_fails_the_check_and_names_the_panel(how, built, open_board):
    damage, panel, fault = BREAKS[how]
    size = WIDE[1]
    page_board = open_board(size)
    measured, found = measure(page_board, built["roomy"], size, config.THEMES[0])
    assert found == []
    page_board.page.evaluate(damage)
    found = problems(page_board.page.evaluate(MEASURE, PANEL_IDS))
    assert any(line.startswith(panel) and fault in line for line in found), found
