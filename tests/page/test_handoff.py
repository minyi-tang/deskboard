"""The hand-off in web/index.html: the button, the sheet with the prompt, and a handed-off item.

The page starts nothing itself. "Hand off" asks the shell for what Python put
together; the sheet shows it; only "Start in Terminal" sends the item's id and
the prompt as it stands. These tests play the shell: they read what the page
posted and call ``showHandoff`` and ``handoffStarted`` the way it would.
"""

import copy
import os
import pathlib
import re

import pytest

from deskboard import config, handoff
from tests.page import states
from tests.page.conftest import BROWSER, PAGE

SCENARIOS = sorted(states.SCENARIOS)
SIZES = ((1280, 720), (1440, 900), (1920, 1080), (2560, 1440))
SHOTS = os.environ.get("DESKBOARD_PAGE_SHOTS")
GONE = "This item is not in Needs you any more."

ROWS = """() => ({
  rows: [...document.querySelectorAll('#needs .featured, #needs .need')].map((row) => ({
    id: (row.querySelector('[data-brief]') || { dataset: {} }).dataset.brief || null,
    hand: [...row.querySelectorAll('[data-hand]')].map((b) => [b.dataset.hand, b.textContent.trim()]),
  })),
  all: document.querySelectorAll('[data-hand]').length,
})"""
SHEET = """() => {
  const part = (name) => document.getElementById('sheet-' + name);
  const shown = (el) => !!el && el.getClientRects().length > 0;
  const text = (el) => el.textContent.replace(/\\s+/g, ' ').trim();
  const state = (el) => (shown(el) ? (el.disabled ? 'off' : 'on') : null);
  const at = document.activeElement;
  return {
    open: shown(document.getElementById('sheet')),
    title: text(part('title')), item: text(part('item')), note: text(part('note')),
    facts: shown(part('facts')) ? [...part('facts').children].map(text) : [],
    label: shown(part('label')) ? text(part('label')) : null,
    prompt: shown(part('prompt')) ? part('prompt').value : null,
    readOnly: part('prompt').readOnly,
    start: state(part('start')), copy: state(part('copy')), cancel: state(part('cancel')),
    done: state(part('done')), doneSays: text(part('done')), copySays: text(part('copy')),
    edit: state(part('edit')), startSays: text(part('start')),
    cancelSays: text(part('cancel')),
    focus: at ? at.id || at.dataset.hand || at.dataset.sent || at.dataset.result || at.tagName : null,
    planted: [...document.querySelectorAll('.pwned')].length, pwned: typeof window.__pwned,
  };
}"""
HANDED = """() => {
  const text = (el) => (el ? el.textContent.replace(/\\s+/g, ' ').trim() : '');
  const shown = (el) => !!el && el.getClientRects().length > 0;
  const buttons = (el) => [...el.querySelectorAll('button')].map((b) => [text(b), b.dataset.session || b.dataset.sent || '']);
  return {
    rows: [...document.querySelectorAll('#needs .mv')].map((row) => ({
      held: row.classList.contains('ho'), shown: shown(row), name: text(row.querySelector('.name')),
      opens: row.querySelector('.name').dataset.url || row.dataset.url || '',
      doing: text(row.querySelector('.doing')), buttons: buttons(row),
      named: [row, ...row.querySelectorAll('*')].filter((el) => el.dataset.item).length,
    })),
    lines: [...document.querySelectorAll('#needs .handed')].map((line) => ({
      shown: shown(line), item: line.closest('.featured, .need').querySelector('[data-brief]').dataset.brief,
      said: text(line.querySelector('.said')), buttons: buttons(line),
    })),
  };
}"""
# Where the sheet's box and everything in it sit, in window pixels.
PLACED = """() => {
  const box = (el) => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; };
  const shown = (el) => el.getClientRects().length > 0;
  const sheet = document.querySelector('.sheet-box'), prompt = document.getElementById('sheet-prompt');
  return {
    window: [innerWidth, innerHeight], box: box(sheet),
    spills: [sheet.scrollWidth - sheet.clientWidth, sheet.scrollHeight - sheet.clientHeight],
    parts: [...sheet.querySelectorAll('h2, #sheet-item, #sheet-facts, label, textarea, #sheet-note, button')].filter(shown)
      .map((el) => [el.id || el.tagName.toLowerCase(), box(el)]),
    prompt: shown(prompt) ? prompt.getBoundingClientRect().height / (sheet.getBoundingClientRect().width / sheet.offsetWidth) : null,
    scale: sheet.getBoundingClientRect().width / sheet.offsetWidth,
  };
}"""
LONG = "A line of the prompt that is long enough to wrap in the box it is shown in. " * 3


def offered(state, title="Review: Bump the parser"):
    """An item of the handed_off scenario that no agent has had yet."""
    return next(n for n in state["needsYou"] if n["title"] == title)


def plan(item, **changed):
    """What ``launch --item <id> --json`` answers for ``item``, as the shell passes it on."""
    found = {
        "id": item["id"],
        "status": "ok",
        "text": "",
        "title": item["title"],
        "agent": "claude",
        "facts": [
            ["Agent", "Claude Code, in Terminal"],
            ["Folder", "~/code/api, in a new git worktree, so your own checkout is not touched"],
            ["May change", "Files in that folder. " + handoff.AGENTS["claude"]["modes"][""]],
            ["Reports back", "In its session. The item moves to In progress."],
        ],
        "prompt": "Prepare the review of this pull request for me.\n\n    Review: Bump the parser\n",
    }
    return dict(found, **changed)


def sheet_of(page_board):
    return page_board.page.evaluate(SHEET)


def hand(page_board, item):
    page_board.page.locator('#needs [data-hand="%s"]' % item["id"]).click()


def show(page_board, found):
    page_board.page.evaluate("(found) => window.showHandoff(found)", found)


def started(page_board, found):
    page_board.page.evaluate("(found) => window.handoffStarted(found)", found)


def opened(page_board, state, **changed):
    """The sheet for an item, with its prompt in it."""
    item = offered(state)
    page_board.render(state)
    hand(page_board, item)
    show(page_board, plan(item, **changed))
    return item


def sent_to_shell(page_board):
    """Everything the page told the shell, but that it drew the board."""
    sent = page_board.page.evaluate("() => window.__messages")
    return [m for m in sent if "rendered" not in m]


# The button.


@pytest.mark.parametrize("name", SCENARIOS)
def test_only_an_item_an_agent_could_take_offers_a_hand_off_and_by_its_own_id(
    name, built, page_board
):
    state = built[name]
    page_board.render(state)
    seen = page_board.page.evaluate(ROWS)
    can = {n["id"]: n["canHandOff"] for n in state["needsYou"]}
    for row in seen["rows"]:
        # A row with no id is the panel saying that nothing needs you.
        wanted = [[row["id"], "Hand off"]] if can.get(row["id"]) else []
        assert row["hand"] == wanted, row
    # None anywhere else on the board: not in the Agents panel, not in what is already in progress.
    assert seen["all"] == sum(len(row["hand"]) for row in seen["rows"])


def test_the_scenarios_offer_a_hand_off_and_do_not_for_a_session_or_with_the_journal_off(built):
    kinds = {n["canHandOff"] for state in built.values() for n in state["needsYou"]}
    assert kinds == set(handoff.KINDS) | {None}
    for state in built.values():
        for n in state["needsYou"]:
            if n["source"] != "github" or state["inProgress"] is None:
                assert n["canHandOff"] is None


@pytest.mark.parametrize(
    "can", ["anything", "", 5, True, {}, ["review"], states.HOSTILE], ids=lambda c: repr(c)[:12]
)
def test_a_hand_off_the_page_does_not_know_is_not_offered(can, built, page_board):
    state = copy.deepcopy(built["handed_off"])
    for n in state["needsYou"]:
        n["canHandOff"] = can
    page_board.render(state)
    assert page_board.page.evaluate(ROWS)["all"] == 0


def test_with_the_journal_off_nothing_is_offered_whatever_the_state_says(built, page_board):
    # A handed-off item has to step down, and that is the journal's.
    state = dict(copy.deepcopy(built["handed_off"]), inProgress=None)
    page_board.render(state)
    assert page_board.page.evaluate(ROWS)["all"] == 0


def test_an_id_of_the_wrong_shape_offers_no_hand_off_and_no_prompt(built, page_board):
    state = copy.deepcopy(built["handed_off"])
    for n in state["needsYou"] + state["inProgress"]:
        n["id"] = '"><img class=pwned src=x onerror=__pwned=1>'
    page_board.render(state)
    assert page_board.page.locator("[data-hand], [data-sent]").count() == 0
    assert sheet_of(page_board)["planted"] == 0


def test_without_the_shell_nothing_is_offered(built, browser):
    # A plain browser showing state.json: nobody would act on the click.
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    context.route(re.compile(r"^https?://"), lambda route: route.abort())
    page = context.new_page()
    page.goto(PAGE.as_uri())
    page.evaluate("(state) => window.render(state)", built["handed_off"])
    assert page.locator("#needs .need").count() > 0
    assert page.locator("[data-hand], [data-sent], .mv [data-session]").count() == 0
    # What became of each hand-off is still told.
    assert page.locator("#needs .handed").count() == 2
    context.close()


# The sheet.


def test_hand_off_asks_for_the_prompt_by_the_items_id_and_starts_nothing(built, page_board):
    state = built["handed_off"]
    item = offered(state)
    page_board.render(state)
    hand(page_board, item)
    assert sent_to_shell(page_board) == [{"handOff": item["id"]}]
    seen = sheet_of(page_board)
    # Which agent it would be comes with the answer: until then the sheet names none.
    assert seen["open"] and seen["title"] == "Hand off"
    assert (seen["item"], seen["note"]) == (item["title"], "Putting the prompt together.")
    # Nothing to read yet, so nothing to start or copy.
    assert (seen["prompt"], seen["facts"], seen["copy"]) == (None, [], None)
    assert (seen["start"], seen["cancel"], seen["cancelSays"]) == ("off", "on", "Cancel")
    page_board.page.locator("#sheet-start").click(force=True)
    assert sent_to_shell(page_board) == [{"handOff": item["id"]}]


def test_the_sheet_says_what_would_run_and_the_prompt_can_be_changed(built, page_board):
    item = opened(page_board, built["handed_off"])
    seen = sheet_of(page_board)
    assert seen["title"] == "Hand off to Claude Code"
    assert seen["item"] == item["title"] and seen["note"] == ""
    assert seen["facts"][:4] == [
        "Agent",
        "Claude Code, in Terminal",
        "Folder",
        plan(item)["facts"][1][1],
    ]
    assert len(seen["facts"]) == 8
    assert seen["label"] == "The prompt. Change anything you like: nothing has started."
    assert seen["prompt"] == plan(item)["prompt"] and not seen["readOnly"]
    assert (seen["start"], seen["copy"], seen["cancel"]) == ("on", "on", "on")
    # The prompt is where the typing goes.
    assert seen["focus"] == "sheet-prompt"
    page_board.page.keyboard.type("First, ")
    assert sheet_of(page_board)["prompt"] == "First, " + plan(item)["prompt"]
    assert sent_to_shell(page_board) == [{"handOff": item["id"]}]


@pytest.mark.parametrize("how", ["button", "escape"])
def test_cancel_closes_the_sheet_and_leaves_no_trace(how, built, page_board):
    item = opened(page_board, built["handed_off"])
    page_board.page.locator("#sheet-prompt").fill("Something else entirely.")
    if how == "button":
        page_board.page.locator("#sheet-cancel").click()
    else:
        page_board.page.keyboard.press("Escape")
    seen = sheet_of(page_board)
    assert not seen["open"]
    # The shell heard that the sheet was opened, and nothing since: not the prompt, not a start.
    assert sent_to_shell(page_board) == [{"handOff": item["id"]}]
    assert page_board.page.locator(".going").count() == 0
    # The keyboard is back on the button that opened it, and what was typed is not kept.
    assert seen["focus"] == item["id"]
    hand(page_board, item)
    assert sheet_of(page_board)["prompt"] is None
    # An answer that comes for a sheet that was closed and opened again fills the new one.
    show(page_board, plan(item))
    assert sheet_of(page_board)["prompt"] == plan(item)["prompt"]


def test_start_sends_the_items_id_and_the_prompt_as_it_was_edited(built, page_board):
    item = opened(page_board, built["handed_off"])
    edited = 'Only look at the parser\'s tests.\n\n"$(touch pwned)" `id` ; rm -rf ~ <b>&amp;</b>\n'
    page_board.page.locator("#sheet-prompt").fill(edited)
    page_board.page.locator("#sheet-start").click()
    assert page_board.messages("startHandOff") == [{"id": item["id"], "prompt": edited}]
    seen = sheet_of(page_board)
    assert seen["open"] and seen["note"] == "Opening the terminal."
    # While the terminal is being opened nothing can be changed, sent again or closed.
    assert (seen["start"], seen["copy"], seen["cancel"], seen["readOnly"]) == (
        "off",
        "off",
        "off",
        True,
    )
    page_board.page.keyboard.press("Escape")
    page_board.page.locator("#sheet-start").click(force=True)
    page_board.page.locator("#sheet-cancel").click(force=True)
    assert sheet_of(page_board)["open"]
    assert len(page_board.messages("startHandOff")) == 1


@pytest.mark.parametrize(
    "prompt", ["", "   ", "\n\n \t\n"], ids=["nothing", "spaces", "blank lines"]
)
def test_an_empty_prompt_is_not_sent(prompt, built, page_board):
    opened(page_board, built["handed_off"])
    page_board.page.locator("#sheet-prompt").fill(prompt)
    page_board.page.locator("#sheet-start").click()
    seen = sheet_of(page_board)
    assert page_board.messages("startHandOff") == []
    assert seen["open"] and seen["note"] == "The prompt is empty."
    # It can be written again and sent.
    assert (seen["start"], seen["readOnly"]) == ("on", False)
    page_board.page.locator("#sheet-prompt").fill("Review it.")
    page_board.page.locator("#sheet-start").click()
    assert [m["prompt"] for m in page_board.messages("startHandOff")] == ["Review it."]


def test_a_prompt_longer_than_python_takes_is_not_sent(built, page_board):
    opened(page_board, built["handed_off"])
    page_board.page.locator("#sheet-prompt").fill("x" * (handoff.PROMPT_CHARS + 1))
    page_board.page.locator("#sheet-start").click()
    seen = sheet_of(page_board)
    assert page_board.messages("startHandOff") == []
    assert seen["note"] == "The prompt is longer than %d characters." % handoff.PROMPT_CHARS
    assert (seen["start"], seen["readOnly"]) == ("on", False)
    # One character fewer is sent whole.
    page_board.page.locator("#sheet-prompt").fill("x" * handoff.PROMPT_CHARS)
    page_board.page.locator("#sheet-start").click()
    assert [len(m["prompt"]) for m in page_board.messages("startHandOff")] == [handoff.PROMPT_CHARS]


def test_once_it_started_the_sheet_closes_and_the_item_fades_until_the_board_answers(
    built, page_board
):
    state = built["handed_off"]
    item = opened(page_board, state)
    page_board.page.locator("#sheet-start").click()
    started(page_board, {"id": item["id"], "status": "ok", "text": ""})
    assert not sheet_of(page_board)["open"]
    faded = page_board.page.locator("#needs .going")
    assert faded.count() == 1 and item["title"] in faded.inner_text()
    # The next collect has the item in progress, and nothing stays faded.
    after = copy.deepcopy(state)
    moved = offered(after)
    after["needsYou"].remove(moved)
    moved["handedOff"] = {
        "session": states.session_id(45),
        "app": "claude",
        "state": "starting",
        "what": None,
        "since": state["generatedAt"],
    }
    after["inProgress"].insert(0, moved)
    page_board.render(after)
    seen = page_board.page.evaluate(HANDED)
    assert page_board.page.locator("#needs .going").count() == 0
    assert (seen["rows"][0]["name"], seen["rows"][0]["doing"]) == (
        item["title"],
        "Claude Code, starting",
    )


def test_an_item_that_left_the_board_while_the_sheet_was_open_says_so_and_cannot_start(
    built, page_board
):
    item = opened(page_board, built["handed_off"])
    page_board.page.locator("#sheet-start").click()
    started(page_board, {"id": item["id"], "status": "gone", "text": GONE})
    seen = sheet_of(page_board)
    assert seen["open"] and seen["note"] == GONE
    # The prompt that was written is still there to copy; there is nothing left to start.
    assert seen["prompt"] == plan(item)["prompt"] and seen["readOnly"]
    assert (seen["start"], seen["copy"], seen["cancel"], seen["cancelSays"]) == (
        None,
        "on",
        "on",
        "Close",
    )
    assert page_board.page.locator(".going").count() == 0
    page_board.page.locator("#sheet-cancel").click()
    assert not sheet_of(page_board)["open"]
    assert len(page_board.messages("startHandOff")) == 1


def test_a_start_that_failed_says_why_and_can_be_tried_again(built, page_board):
    item = opened(page_board, built["handed_off"])
    why = "Terminal could not be opened, so nothing was started."
    page_board.page.locator("#sheet-prompt").fill("Review it.")
    page_board.page.locator("#sheet-start").click()
    started(page_board, {"id": item["id"], "status": "error", "text": why})
    seen = sheet_of(page_board)
    assert seen["open"] and seen["note"] == why and seen["prompt"] == "Review it."
    assert (seen["start"], seen["cancel"], seen["readOnly"]) == ("on", "on", False)
    page_board.page.locator("#sheet-start").click()
    assert len(page_board.messages("startHandOff")) == 2


def test_a_start_that_ran_but_could_not_be_written_down_says_so_and_is_not_sent_twice(
    built, page_board
):
    item = opened(page_board, built["handed_off"])
    page_board.page.locator("#sheet-start").click()
    started(
        page_board,
        {"id": item["id"], "status": "ok", "text": "It started, but the day file was not written."},
    )
    seen = sheet_of(page_board)
    assert seen["open"] and seen["note"] == "It started, but the day file was not written."
    assert (seen["start"], seen["cancelSays"]) == (None, "Close")


def test_with_no_folder_the_prompt_can_be_read_and_copied_but_not_started(built, page_board):
    how = "No folder on this Mac holds me/api. Name one under [handoff] folders."
    item = opened(page_board, built["handed_off"], status="nofolder", text=how, facts=[])
    seen = sheet_of(page_board)
    assert seen["open"] and seen["note"] == how
    assert seen["prompt"] == plan(item)["prompt"] and seen["facts"] == []
    assert (seen["start"], seen["copy"], seen["cancel"]) == ("off", "on", "on")
    page_board.page.locator("#sheet-start").click(force=True)
    page_board.page.locator("#sheet-prompt").press("Enter")
    assert page_board.messages("startHandOff") == []
    page_board.page.locator("#sheet-copy").click()
    assert sheet_of(page_board)["note"] in (
        "Copied.",
        "The prompt could not be copied. It is selected: press Command-C.",
    )
    assert page_board.messages("startHandOff") == []


@pytest.mark.parametrize("status", ["off", "gone", "error", "sent", "anything else", 5, None])
def test_a_refusal_shows_its_words_and_nothing_to_start(status, built, page_board):
    item = offered(built["handed_off"])
    page_board.render(built["handed_off"])
    hand(page_board, item)
    show(page_board, plan(item, status=status, text=GONE))
    seen = sheet_of(page_board)
    assert seen["open"] and seen["note"] == GONE
    assert (seen["prompt"], seen["start"], seen["copy"], seen["cancelSays"]) == (
        None,
        None,
        None,
        "Close",
    )
    show(page_board, plan(item, status=status, text=""))
    page_board.page.locator("#sheet-cancel").click()
    assert sent_to_shell(page_board) == [{"handOff": item["id"]}]


def test_a_refusal_with_no_words_still_says_something(built, page_board):
    item = offered(built["handed_off"])
    page_board.render(built["handed_off"])
    hand(page_board, item)
    show(page_board, {"id": item["id"], "status": "error"})
    assert sheet_of(page_board)["note"] == "The hand-off could not be read."


def test_an_answer_nobody_is_waiting_for_is_ignored(built, page_board):
    state = built["handed_off"]
    item, other = offered(state), offered(state, "Review: Tidy the docs")
    page_board.render(state)
    # No sheet is open.
    show(page_board, plan(item))
    started(page_board, {"id": item["id"], "status": "ok", "text": ""})
    assert not sheet_of(page_board)["open"] and page_board.page.locator(".going").count() == 0
    # The sheet of one item never shows the prompt of another.
    hand(page_board, item)
    show(page_board, plan(other, prompt="The prompt of another item."))
    assert sheet_of(page_board)["prompt"] is None
    show(page_board, plan(item))
    # It is filled once; a second answer does not write over what is being edited.
    page_board.page.locator("#sheet-prompt").fill("Mine.")
    show(page_board, plan(item))
    assert sheet_of(page_board)["prompt"] == "Mine."
    # Nothing was started, so "it started" changes nothing.
    started(page_board, {"id": item["id"], "status": "ok", "text": ""})
    started(page_board, {"id": other["id"], "status": "gone", "text": GONE})
    seen = sheet_of(page_board)
    assert seen["open"] and (seen["prompt"], seen["note"], seen["start"]) == ("Mine.", "", "on")


@pytest.mark.parametrize(
    "found",
    [None, 5, "x", [], {}, {"id": None}, {"id": {"a": 1}, "status": "ok"}],
    ids=lambda found: repr(found)[:16],
)
def test_an_answer_of_the_wrong_shape_never_breaks_the_page(found, built, page_board):
    item = offered(built["handed_off"])
    page_board.render(built["handed_off"])
    hand(page_board, item)
    show(page_board, found)
    started(page_board, found)
    assert sheet_of(page_board)["note"] == "Putting the prompt together."
    # Right id, wrong everything else.
    show(
        page_board,
        {
            "id": item["id"],
            "status": "ok",
            "title": {"a": 1},
            "facts": "x",
            "prompt": 5,
            "text": [],
        },
    )
    seen = sheet_of(page_board)
    assert seen["open"] and (seen["item"], seen["facts"], seen["prompt"]) == (
        item["title"],
        [],
        None,
    )
    page_board.page.locator("#sheet-start").click(force=True)
    assert page_board.messages("startHandOff") == []


def test_facts_of_the_wrong_shape_are_left_out(built, page_board):
    facts = [
        ["Agent", "Claude Code"],
        "x",
        ["one"],
        ["a", "b", "c"],
        ["Folder", 5],
        None,
        ["Folder", "~/code/api"],
    ]
    opened(page_board, built["handed_off"], facts=facts)
    assert sheet_of(page_board)["facts"] == ["Agent", "Claude Code", "Folder", "~/code/api"]


def test_markup_in_the_sheet_is_shown_as_text(built, page_board):
    hostile = states.HOSTILE
    state = copy.deepcopy(built["handed_off"])
    item = offered(state)
    item["title"] = hostile
    page_board.render(state)
    hand(page_board, item)
    assert sheet_of(page_board)["item"] == " ".join(hostile.split())
    show(
        page_board,
        plan(
            item,
            title=hostile,
            text=hostile,
            prompt=hostile + "\n</textarea><img class=pwned>",
            facts=[[hostile, hostile]],
        ),
    )
    seen = sheet_of(page_board)
    assert seen["item"] == seen["note"] == " ".join(hostile.split())
    assert seen["facts"] == [" ".join(hostile.split())] * 2
    assert seen["prompt"] == hostile + "\n</textarea><img class=pwned>"
    page_board.page.locator("#sheet-start").click()
    started(page_board, {"id": item["id"], "status": "error", "text": hostile})
    seen = sheet_of(page_board)
    assert seen["note"] == " ".join(hostile.split())
    assert (seen["planted"], seen["pwned"]) == (0, "undefined")
    # The prompt goes to the shell as one string, exactly as it stood.
    assert (
        page_board.messages("startHandOff")[0]["prompt"]
        == hostile + "\n</textarea><img class=pwned>"
    )


def test_the_board_drawn_again_leaves_the_open_sheet_as_it_is(built, page_board):
    state = built["handed_off"]
    item = opened(page_board, state)
    page_board.page.locator("#sheet-prompt").fill("Half written")
    page_board.render(state)
    page_board.render(built["busy"])
    seen = sheet_of(page_board)
    assert seen["open"] and (seen["prompt"], seen["item"], seen["start"]) == (
        "Half written",
        item["title"],
        "on",
    )
    # The item is not on this board any more. Start still asks, and Python is the one that says no.
    page_board.page.locator("#sheet-start").click()
    assert page_board.messages("startHandOff") == [{"id": item["id"], "prompt": "Half written"}]
    started(page_board, {"id": item["id"], "status": "gone", "text": GONE})
    page_board.page.locator("#sheet-cancel").click()
    assert not sheet_of(page_board)["open"]


def test_the_keyboard_stays_in_the_sheet_while_it_is_open(built, page_board):
    opened(page_board, built["handed_off"])
    page = page_board.page
    stops = []
    for _ in range(5):
        stops.append(sheet_of(page_board)["focus"])
        page.keyboard.press("Tab")
    assert stops == ["sheet-prompt", "sheet-start", "sheet-copy", "sheet-cancel", "sheet-prompt"]
    # And backwards, from the first stop round to the last.
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Shift+Tab")
    assert sheet_of(page_board)["focus"] == "sheet-cancel"
    # Return on a button is that button; Return in the prompt is a new line, not a start.
    page.locator("#sheet-prompt").press("Enter")
    assert page_board.messages("startHandOff") == []
    page.locator("#sheet-start").press("Enter")
    assert len(page_board.messages("startHandOff")) == 1


# What became of a hand-off.


def test_an_item_an_agent_has_says_what_its_session_is_doing(built, page_board):
    state = built["handed_off"]
    held = state["inProgress"]
    assert [n["handedOff"]["state"] for n in held] == ["waiting", "running"]
    page_board.render(state)
    seen = page_board.page.evaluate(HANDED)
    assert [row["name"] for row in seen["rows"]] == [n["title"] for n in held]
    assert all(row["held"] and row["shown"] for row in seen["rows"])
    assert [row["doing"] for row in seen["rows"]] == [
        "Claude Code, waiting on you 6 min: Keep the old cookie name?",
        "Claude Code, working 16 min: Read the failing run",
    ]
    for row, n in zip(seen["rows"], held):
        # The title still opens the pull request; the session and the prompt each have their own link.
        assert row["opens"] == n["url"]
        assert row["buttons"] == [
            ["Open session", n["handedOff"]["session"]],
            ["See prompt", n["id"]],
        ]
        # Opening it again is not acting on it: the row names no item to the journal.
        assert row["named"] == 0


def test_an_item_that_came_back_says_how_the_agent_left_it(built, page_board):
    state = built["handed_off"]
    back = [n for n in state["needsYou"] if n["handedOff"]]
    assert [n["handedOff"]["state"] for n in back] == ["finished", "ended"]
    page_board.render(state)
    seen = page_board.page.evaluate(HANDED)
    assert [line["item"] for line in seen["lines"]] == [n["id"] for n in back]
    assert all(line["shown"] for line in seen["lines"])
    assert [line["said"] for line in seen["lines"]] == [
        "Claude Code finished 1 min ago: The review is written.",
        "Claude Code stopped 1 min ago, before it finished",
    ]
    for line, n in zip(seen["lines"], back):
        assert line["buttons"] == [
            ["Open session", n["handedOff"]["session"]],
            ["See prompt", n["id"]],
        ]
    # It can be handed off again, and it is in the queue like any other item.
    hands = {tuple(h) for row in page_board.page.evaluate(ROWS)["rows"] for h in row["hand"]}
    assert {(n["id"], "Hand off") for n in back} <= hands


def test_open_session_opens_the_session_and_tells_the_journal_nothing(built, page_board):
    state = built["handed_off"]
    page_board.render(state)
    page = page_board.page
    for button in page.locator("#needs .mv button, #needs .handed button").all():
        if button.inner_text() == "Open session":
            button.click()
    wanted = [
        n["handedOff"]["session"] for n in state["needsYou"] + state["inProgress"] if n["handedOff"]
    ]
    assert sorted(page_board.messages("openSession")) == sorted(wanted)
    # Each is opened in the Claude app, which is where a hand-off's session lives.
    opened = [m for m in sent_to_shell(page_board) if "openSession" in m]
    assert {m["app"] for m in opened} == {"claude"}
    assert page_board.messages("acted") == page_board.messages("open") == []


def test_see_prompt_asks_for_what_was_sent_and_shows_it_read_only(built, page_board):
    state = built["handed_off"]
    item = state["inProgress"][0]
    page_board.render(state)
    page = page_board.page
    page.locator('#needs .mv [data-sent="%s"]' % item["id"]).click()
    assert sent_to_shell(page_board) == [{"sentPrompt": item["id"]}]
    seen = sheet_of(page_board)
    assert seen["open"] and (seen["title"], seen["note"]) == (
        "The prompt, as it was sent",
        "Reading the prompt.",
    )
    assert (seen["item"], seen["start"], seen["cancelSays"]) == (item["title"], None, "Close")
    # A plan is not what was asked for, so it is not shown as what was sent.
    show(
        page_board,
        plan(
            item,
            status="sent",
            prompt="As it was sent.\n",
            facts=[["Started", "08:00 in ~/code/app"]],
        ),
    )
    seen = sheet_of(page_board)
    assert seen["prompt"] == "As it was sent.\n" and seen["readOnly"]
    assert seen["label"] == "What Claude Code was given"
    assert seen["facts"] == ["Started", "08:00 in ~/code/app"]
    assert (seen["start"], seen["copy"], seen["cancel"], seen["cancelSays"]) == (
        None,
        "on",
        "on",
        "Close",
    )
    page.locator("#sheet-prompt").press("x")
    assert sheet_of(page_board)["prompt"] == "As it was sent.\n"
    page.keyboard.press("Escape")
    seen = sheet_of(page_board)
    assert not seen["open"] and seen["focus"] == item["id"]
    assert sent_to_shell(page_board) == [{"sentPrompt": item["id"]}]


@pytest.mark.parametrize("status", ["ok", "nofolder", "gone", "error"])
def test_only_a_prompt_that_was_sent_is_shown_as_sent(status, built, page_board):
    state = built["handed_off"]
    item = state["inProgress"][0]
    page_board.render(state)
    page_board.page.locator('#needs .mv [data-sent="%s"]' % item["id"]).click()
    show(page_board, plan(item, status=status, text=""))
    seen = sheet_of(page_board)
    assert (seen["prompt"], seen["start"], seen["note"]) == (
        None,
        None,
        "The hand-off could not be read.",
    )


@pytest.mark.parametrize(
    "handed",
    [
        "running",
        5,
        [],
        {},
        {"state": "anything", "session": states.session_id(41)},
        {"state": None},
    ],
    ids=lambda h: repr(h)[:18],
)
def test_a_hand_off_of_the_wrong_shape_is_drawn_as_an_item_nobody_has(handed, built, page_board):
    state = copy.deepcopy(built["handed_off"])
    for n in state["needsYou"] + state["inProgress"]:
        n["handedOff"] = handed
    page_board.render(state)
    seen = page_board.page.evaluate(HANDED)
    assert seen["lines"] == [] and [row["held"] for row in seen["rows"]] == [False, False]
    assert page_board.page.locator("[data-sent]").count() == 0


def test_what_a_session_says_and_its_id_are_never_trusted(built, page_board):
    state = copy.deepcopy(built["handed_off"])
    for n in state["needsYou"] + state["inProgress"]:
        if n["handedOff"]:
            n["handedOff"].update(what=states.HOSTILE, session=states.HOSTILE, since="soon")
    page_board.render(state)
    seen = page_board.page.evaluate(HANDED)
    said = " ".join(states.HOSTILE.split())
    assert [row["doing"] for row in seen["rows"]] == [
        "Claude Code, waiting on you: " + said,
        "Claude Code, working: " + said,
    ]
    assert seen["lines"][0]["said"] == "Claude Code finished: " + said
    # A session that is not an id is not a link; the prompt is still asked for by the item's own id.
    for drawn in seen["rows"] + seen["lines"]:
        assert [name for name, _ in drawn["buttons"]] == ["See prompt"]
    assert page_board.look()["planted"] == [] and page_board.look()["pwned"] == "undefined"


@pytest.mark.parametrize(
    "app", [None, "", "terminal", 5, states.HOSTILE], ids=lambda a: repr(a)[:10]
)
def test_a_session_of_no_known_app_is_not_a_link(app, built, page_board):
    # The shell builds a different link for each app, so an id without one opens nothing.
    state = copy.deepcopy(built["handed_off"])
    held = [n for n in state["needsYou"] + state["inProgress"] if n["handedOff"]]
    assert {n["handedOff"]["app"] for n in held} == {"claude"}
    for n in held:
        n["handedOff"]["app"] = app
    page_board.render(state)
    seen = page_board.page.evaluate(HANDED)
    for drawn in seen["rows"] + seen["lines"]:
        assert [name for name, _ in drawn["buttons"]] == ["See prompt"]
    # Nor is it a name: the line says what happened and names no one.
    said = [row["doing"] for row in seen["rows"]] + [line["said"] for line in seen["lines"]]
    assert all(text.startswith("The agent") for text in said)
    assert page_board.look()["planted"] == []


def test_times_are_counted_from_the_state_and_a_hand_off_with_no_record_is_still_told(
    built, page_board
):
    state = copy.deepcopy(built["handed_off"])
    first, second = state["inProgress"]
    first["handedOff"] = {
        "session": None,
        "state": "started",
        "what": None,
        "since": state["generatedAt"] - 3600,
    }
    second["handedOff"] = {
        "session": states.session_id(41),
        "app": "claude",
        "state": "starting",
        "what": "ignored?",
        "since": None,
    }
    page_board.render(state)
    seen = page_board.page.evaluate(HANDED)
    # With no record the board does not know whose session it was, so the line names no one.
    assert [row["doing"] for row in seen["rows"]] == [
        "Handed off 1 h ago",
        "Claude Code, starting",
    ]
    assert seen["rows"][0]["buttons"] == [["See prompt", first["id"]]]


# The other agent. Which one a hand-off starts is one setting for the whole Mac, so a board
# shows one or the other; what the page does is name it, from two fixed words.


def as_copilot(state):
    """The handed_off board of a Mac whose agent is the Copilot CLI."""
    state = copy.deepcopy(state)
    for n in state["needsYou"] + state["inProgress"]:
        if n["handedOff"]:
            n["handedOff"]["app"] = "copilot"
    return state


@pytest.mark.parametrize(
    "agent, title",
    [
        ("claude", "Hand off to Claude Code"),
        ("copilot", "Hand off to Copilot"),
        (None, "Hand off"),
        ("pi", "Hand off"),
        (5, "Hand off"),
        (states.HOSTILE, "Hand off"),
    ],
    ids=lambda a: repr(a)[:12],
)
def test_the_sheet_names_the_agent_the_answer_names_and_no_other(agent, title, built, page_board):
    opened(page_board, built["handed_off"], agent=agent)
    seen = sheet_of(page_board)
    assert seen["title"] == title and seen["start"] == "on"
    assert page_board.look()["planted"] == []


def test_the_name_does_not_outlive_the_sheet_it_came_with(built, page_board):
    state = built["handed_off"]
    item = opened(page_board, state, agent="copilot")
    assert sheet_of(page_board)["title"] == "Hand off to Copilot"
    page_board.page.locator("#sheet-cancel").click()
    hand(page_board, item)
    assert sheet_of(page_board)["title"] == "Hand off"
    show(page_board, plan(item))
    assert sheet_of(page_board)["title"] == "Hand off to Claude Code"


def test_a_copilot_hand_off_is_told_and_opened_as_copilots(built, page_board):
    state = as_copilot(built["handed_off"])
    page_board.render(state)
    page = page_board.page
    seen = page.evaluate(HANDED)
    assert [row["doing"] for row in seen["rows"]] == [
        "Copilot, waiting on you 6 min: Keep the old cookie name?",
        "Copilot, working 16 min: Read the failing run",
    ]
    assert [line["said"] for line in seen["lines"]] == [
        "Copilot finished 1 min ago: The review is written.",
        "Copilot stopped 1 min ago, before it finished",
    ]
    for button in page.locator("#needs .mv button, #needs .handed button").all():
        if button.inner_text() == "Open session":
            button.click()
    asked = [m for m in sent_to_shell(page_board) if "openSession" in m]
    assert len(asked) == 4 and {m["app"] for m in asked} == {"copilot"}


@pytest.mark.parametrize(
    "agent, label",
    [
        ("copilot", "What Copilot was given"),
        ("claude", "What Claude Code was given"),
        (None, "What the agent was given"),
    ],
)
def test_the_prompt_that_was_sent_says_who_was_given_it(agent, label, built, page_board):
    state = built["handed_off"]
    item = state["inProgress"][0]
    page_board.render(state)
    page_board.page.locator('#needs [data-sent="%s"]' % item["id"]).first.click()
    show(page_board, plan(item, status="sent", agent=agent, prompt="As it was sent.\n"))
    seen = sheet_of(page_board)
    assert (seen["title"], seen["label"]) == ("The prompt, as it was sent", label)


@pytest.mark.parametrize("size", [(1280, 720), (1440, 900)], ids=lambda size: "%dx%d" % size)
def test_the_copilot_sheet_fits_the_window_with_all_it_says(size, built, open_board):
    # What Copilot can and cannot refuse takes more words than Claude Code's line does.
    page_board, state, failed = open_board(size), as_copilot(built["handed_off"]), []
    item = offered(state)
    # The facts as Python words them today, so the picture is of the sheet a user gets.
    settings, _ = config.from_dict({"handoff": {"agent": "copilot"}})
    facts = handoff.facts_of(settings, "/Users/me/code/api")
    assert [label for label, _ in facts] == ["Agent", "Folder", "May change", "Reports back"]
    for theme in config.THEMES:
        page_board.render(dict(state, board=dict(state["board"], theme=theme)))
        hand(page_board, item)
        show(page_board, plan(item, agent="copilot", facts=facts))
        assert sheet_of(page_board)["title"] == "Hand off to Copilot"
        placed = page_board.page.evaluate(PLACED)
        failed += ["%s (%s)" % (line, theme) for line in faults(placed)]
        picture(page_board, "sheet-copilot", size, theme)
        page_board.page.locator("#sheet-cancel").click()
    assert not failed, "layout of the Copilot sheet:\n  %s" % "\n  ".join(failed)


# Where the sheet sits.


def faults(placed):
    """Every way the sheet is out of place in what PLACED saw, one line each."""
    (width, height), (left, top, right, bottom) = placed["window"], placed["box"]
    slack = 2 * placed["scale"]
    found = []
    if left < -slack or top < -slack or right > width + slack or bottom > height + slack:
        found.append("the sheet leaves the window: %r in %r" % (placed["box"], placed["window"]))
    if max(placed["spills"]) > 1:
        found.append("the sheet holds more than it shows: %r" % (placed["spills"],))
    for name, (l, t, r, b) in placed["parts"]:
        if l < left - slack or t < top - slack or r > right + slack or b > bottom + slack:
            found.append("%s is outside the sheet" % name)
    if placed["prompt"] is not None and placed["prompt"] < 96:
        found.append("the prompt is only %dpx tall" % placed["prompt"])
    return found


def picture(page_board, name, size, theme):
    if SHOTS and (size == (1440, 900) or theme == config.THEMES[0]):
        folder = pathlib.Path(SHOTS) / BROWSER
        folder.mkdir(parents=True, exist_ok=True)
        page_board.page.screenshot(
            path=str(folder / ("%s-%dx%d-%s.png" % (name, size[0], size[1], theme)))
        )


@pytest.mark.parametrize("size", SIZES, ids=lambda size: "%dx%d" % size)
@pytest.mark.parametrize("what", ["plan", "long", "nofolder", "refused", "sent", "waiting"])
def test_the_sheet_fits_the_window_with_everything_in_it_in_reach(what, size, built, open_board):
    page_board, state, failed = open_board(size), built["handed_off"], []
    item = offered(state) if what != "sent" else state["inProgress"][0]
    long = {
        "prompt": (LONG + "\n\n") * 40,
        "facts": [["May change", LONG * 3]] * 4,
        "text": LONG * 2,
    }
    answers = {
        "plan": plan(item),
        "long": plan(item, title=LONG * 2, **long),
        "nofolder": plan(item, status="nofolder", text=LONG, facts=[]),
        "refused": plan(item, status="gone", text=GONE),
        "sent": plan(item, status="sent", **long),
        "waiting": None,
    }
    for theme in config.THEMES:
        page_board.render(dict(state, board=dict(state["board"], theme=theme)))
        page = page_board.page
        if what == "sent":
            page.locator('#needs .mv [data-sent="%s"]' % item["id"]).click()
        else:
            hand(page_board, item)
        if answers[what]:
            show(page_board, answers[what])
        seen = sheet_of(page_board)
        assert seen["open"] and (seen["prompt"] is None) == (what in ("refused", "waiting"))
        placed = page.evaluate(PLACED)
        assert tuple(placed["window"]) == size
        failed += ["%s (%s)" % (line, theme) for line in faults(placed)]
        picture(page_board, "sheet-" + what, size, theme)
        page.locator("#sheet-cancel").click()
        assert not sheet_of(page_board)["open"]
    where = "the %s sheet at %d by %d in %s" % (what, size[0], size[1], BROWSER)
    assert not failed, "layout of %s:\n  %s" % (where, "\n  ".join(failed))


def test_a_sheet_that_is_out_of_place_fails_the_check(built, page_board):
    opened(page_board, built["handed_off"])
    page = page_board.page
    assert faults(page.evaluate(PLACED)) == []
    page.add_style_tag(
        content=".sheet-box { max-height: none; } .sheet textarea { flex: none; height: 1400px; }"
    )
    assert any("leaves the window" in line for line in faults(page.evaluate(PLACED)))
    page.add_style_tag(content=".sheet-box { max-height: 100%; overflow: hidden; }")
    assert any("holds more than it shows" in line for line in faults(page.evaluate(PLACED)))


# What the agent left: the item that came back with a result, and the result's sheet.

QUEUE = """() => {
  const text = (el) => (el ? el.textContent.replace(/\\s+/g, ' ').trim() : '');
  const shown = (el) => !!el && el.getClientRects().length > 0;
  const box = (el) => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; };
  const panel = document.getElementById('needs');
  return {
    panel: box(panel),
    rows: [...panel.querySelectorAll('.featured, .need')].map((row) => ({
      shown: shown(row), box: box(row), faded: row.classList.contains('going'),
      title: text(row.querySelector('.title, .serif')), detail: text(row.querySelector('.detail')),
      buttons: [...row.querySelectorAll('.acts button')].map((b) => [
        text(b), b.dataset.result || b.dataset.url || b.dataset.brief || b.dataset.hand || '', b.dataset.item || '',
      ]),
      see: [...row.querySelectorAll('[data-result]')].map((b) => (shown(b) ? box(b) : null)),
      said: text(row.querySelector('.handed .said')),
      links: [...row.querySelectorAll('.handed button')].map(text),
    })),
    all: document.querySelectorAll('[data-result]').length,
    anchors: document.querySelectorAll('#sheet a, #sheet [data-url], #sheet [href]').length,
    planted: [...document.querySelectorAll('.pwned')].length, pwned: typeof window.__pwned,
  };
}"""
CUT = "The result was longer than the board reads. What is here is cut short."
NOT_POSTED = "A comment it drafted for the pull request. Nothing has been posted."
SUMMARY = "The docs build moves to the new theme.\nLeft for you: the redirects."
DRAFT = "Thanks for this.\n\n- The two pages that go away have no redirects.\n"


def came(state, comment=True):
    """An item of the came_back scenario that an agent left a result for."""
    return next(
        n
        for n in state["needsYou"]
        if n["handedOff"] and n["handedOff"]["result"]["comment"] is comment
    )


def left(item, **changed):
    """What ``launch --item <id> --result`` answers for ``item``, as the shell passes it on."""
    found = {
        "id": item["id"],
        "status": "result",
        "text": "",
        "title": item["title"],
        "agent": "claude",
        "facts": [["Agent", "Claude Code"], ["Written", "Jan 15, 08:01"], ["Summary", SUMMARY]],
        "comment": DRAFT,
        "cut": False,
        "to": "",
        "posted": "",
    }
    return dict(found, **changed)


def see(page_board, item):
    page_board.page.locator('#needs [data-result="%s"]' % item["id"]).click()


TO = "acme/site#5"
EDITING = "The comment, as it will be posted. Change anything you like: nothing has been posted."
UNHEARD = (
    "The board did not hear back, so it is not known whether the comment was posted. "
    "Look at the pull request before you post it again."
)


def can_post(found):
    """The same answer for a Mac that can post: Python names the pull request the comment goes to."""
    facts = found["facts"] + [["Posts to", TO + ", as a comment from your GitHub account"]]
    return dict(found, to=TO, facts=facts)


def forced(page_board, part):
    """Run a button's own handler though the button is hidden or off: what the handler itself refuses."""
    page_board.page.evaluate(
        "(id) => { const b = document.getElementById(id), was = [b.hidden, b.disabled];"
        " b.hidden = b.disabled = false; b.click(); [b.hidden, b.disabled] = was; }",
        part,
    )


def answered(page_board, found):
    page_board.page.evaluate("(found) => window.resultPosted(found)", found)


def draft(page_board, state, **changed):
    """The result sheet for an item whose drafted comment can be posted."""
    item = came(state)
    page_board.render(state)
    see(page_board, item)
    show(page_board, dict(can_post(left(item)), **changed))
    return item


def read(page_board, state, comment=True, **changed):
    """The result sheet for an item, with what the agent left in it."""
    item = came(state, comment)
    page_board.render(state)
    see(page_board, item)
    show(page_board, left(item, **dict({} if comment else {"comment": ""}, **changed)))
    return item


def queue(page_board):
    return page_board.page.evaluate(QUEUE)


def test_an_item_with_a_result_asks_to_review_what_the_agent_did(built, page_board):
    state = built["came_back"]
    review, fix, plain = state["needsYou"]
    assert [n["handedOff"] and n["handedOff"]["state"] for n in state["needsYou"]] == [
        "result",
        "result",
        None,
    ]
    page_board.render(state)
    first, second, third = queue(page_board)["rows"]
    # The title is the smaller ask, and the detail is what the agent said it did.
    assert first["title"] == "Review what Claude Code did on site#5"
    assert first["detail"] == review["handedOff"]["result"]["summary"]
    assert second["title"] == "Review what Claude Code did on api#3"
    assert second["detail"].startswith("The check failed on a stale fixture.")
    # The item's own title is on the line under it, with when the result came.
    assert first["said"] == "Claude Code left a result 1 min ago, for: Review: Tidy the docs"
    assert second["said"].endswith(", for: Checks are failing: Add a price cache")
    assert first["links"] == second["links"] == ["Open session", "See prompt"]
    # "See result" leads. The item's own button stays in the first card, and names no item:
    # opening the pull request does not answer what the agent left.
    assert first["buttons"] == [
        ["See result", review["id"], ""],
        ["Review", review["url"], ""],
        ["What is this?", review["id"], ""],
        ["Hand off", review["id"], ""],
    ]
    assert second["buttons"] == [
        ["See result", fix["id"], ""],
        ["What is this?", fix["id"], ""],
        ["Hand off", fix["id"], ""],
    ]
    # An item nobody handed off is drawn as it always was.
    assert (third["title"], third["said"]) == (plain["title"], "")
    assert third["buttons"][0] == ["Review", plain["url"], plain["id"]]
    assert queue(page_board)["all"] == 2

    page_board.page.locator('#needs .featured .acts [data-url="%s"]' % review["url"]).click()
    assert page_board.messages("open") == [review["url"]]
    assert page_board.messages("acted") == [] and not queue(page_board)["rows"][0]["faded"]


def test_see_result_asks_for_it_by_the_items_id_and_shows_what_the_agent_left(built, page_board):
    state = built["came_back"]
    item = came(state)
    page_board.render(state)
    see(page_board, item)
    assert sent_to_shell(page_board) == [{"seeResult": item["id"]}]
    seen = sheet_of(page_board)
    assert seen["open"] and (seen["title"], seen["note"]) == (
        "What the agent did",
        "Reading the result.",
    )
    assert (seen["item"], seen["prompt"], seen["start"], seen["done"]) == (
        item["title"],
        None,
        None,
        None,
    )
    show(page_board, left(item))
    seen = sheet_of(page_board)
    assert (seen["title"], seen["item"], seen["note"]) == (
        "What Claude Code did",
        item["title"],
        "",
    )
    assert seen["facts"] == [
        "Agent",
        "Claude Code",
        "Written",
        "Jan 15, 08:01",
        "Summary",
        "The docs build moves to the new theme. Left for you: the redirects.",
    ]
    assert (seen["label"], seen["prompt"], seen["readOnly"]) == (NOT_POSTED, DRAFT, True)
    # Nothing here starts or posts anything: there is the draft to copy, and the item to close.
    assert (seen["start"], seen["copy"], seen["copySays"]) == (None, "on", "Copy comment")
    assert (seen["done"], seen["doneSays"], seen["cancelSays"]) == ("on", "Discard", "Close")
    page = page_board.page
    page.locator("#sheet-prompt").press("x")
    page.locator("#sheet-prompt").press("Enter")
    assert sheet_of(page_board)["prompt"] == DRAFT
    page.keyboard.press("Escape")
    seen = sheet_of(page_board)
    assert not seen["open"] and seen["focus"] == item["id"]
    assert sent_to_shell(page_board) == [{"seeResult": item["id"]}]


def test_the_summary_keeps_its_lines(built, page_board):
    read(page_board, built["came_back"])
    kept = page_board.page.evaluate(
        "() => { const dd = [...document.querySelectorAll('#sheet-facts dd')].pop();"
        " return [dd.textContent, getComputedStyle(dd).whiteSpace]; }"
    )
    assert kept == [SUMMARY, "pre-wrap"]


def test_a_result_with_no_draft_has_no_box_and_is_closed_with_done(built, page_board):
    item = read(page_board, built["came_back"], comment=False)
    seen = sheet_of(page_board)
    assert (seen["prompt"], seen["label"], seen["copy"]) == (None, None, None)
    assert (seen["done"], seen["doneSays"], seen["start"]) == ("on", "Done", None)
    page_board.page.locator("#sheet-done").click()
    assert page_board.messages("closeResult") == [{"id": item["id"], "mark": item["mark"]}]
    assert not sheet_of(page_board)["open"]


def test_discard_closes_the_item_by_its_id_and_mark_and_posts_nothing(built, page_board):
    state = built["came_back"]
    item = read(page_board, state)
    page_board.page.locator("#sheet-done").click()
    assert sent_to_shell(page_board) == [
        {"seeResult": item["id"]},
        {"closeResult": {"id": item["id"], "mark": item["mark"]}},
    ]
    assert not sheet_of(page_board)["open"]
    # The item fades until the board answers, so it is not used twice meanwhile.
    rows = queue(page_board)["rows"]
    assert [row["faded"] for row in rows] == [True, False, False]
    page_board.render(dict(state, needsYou=state["needsYou"][1:]))
    assert queue(page_board)["rows"][0]["title"] == "Review what Claude Code did on api#3"
    assert len(page_board.messages("closeResult")) == 1


def test_an_item_that_lost_its_result_while_the_sheet_was_open_is_not_closed(built, page_board):
    state = built["came_back"]
    item = read(page_board, state)
    # The board was collected again meanwhile, and the item is no longer one with a result.
    plain = [dict(n, handedOff=None) if n["id"] == item["id"] else n for n in state["needsYou"]]
    page_board.render(dict(state, needsYou=plain))
    page_board.page.locator("#sheet-done").click()
    assert page_board.messages("closeResult") == [] and not sheet_of(page_board)["open"]
    # A mark of the wrong shape names no item either.
    odd = [dict(n, mark="x; rm -rf") if n["id"] == item["id"] else n for n in state["needsYou"]]
    page_board.render(dict(state, needsYou=odd))
    see(page_board, item)
    show(page_board, left(item))
    assert sheet_of(page_board)["done"] is None


def test_a_result_that_was_cut_says_so(built, page_board):
    read(page_board, built["came_back"], cut=True)
    assert sheet_of(page_board)["note"] == CUT
    page_board.page.locator("#sheet-cancel").click()
    # Only the word of the shell counts: anything but true is not a cut.
    read(page_board, built["came_back"], cut="yes")
    assert sheet_of(page_board)["note"] == ""


@pytest.mark.parametrize("status", ["ok", "sent", "nofolder", "gone", "error"])
def test_only_a_result_is_shown_as_a_result(status, built, page_board):
    state = built["came_back"]
    item = came(state)
    page_board.render(state)
    see(page_board, item)
    show(page_board, left(item, status=status, prompt="A prompt.", text=""))
    seen = sheet_of(page_board)
    assert seen["open"] and seen["note"] == "The hand-off could not be read."
    assert (seen["prompt"], seen["facts"], seen["done"], seen["start"]) == (None, [], None, None)
    assert seen["cancelSays"] == "Close"


def test_markup_in_a_result_is_shown_as_text_and_nothing_in_it_is_a_link(built, page_board):
    hostile = states.HOSTILE
    words = (
        hostile + " [x](javascript:alert(1)) https://evil.example/x </textarea><img class=pwned>"
    )
    state = copy.deepcopy(built["came_back"])
    item = came(state)
    item["title"] = hostile
    item["handedOff"]["result"].update(summary=words, ref='x"><img class=pwned>#1')
    page_board.render(state)
    first = queue(page_board)["rows"][0]
    # The summary is text on the item too, and a name of the wrong shape is no name.
    assert first["title"] == "Review what Claude Code did"
    assert first["detail"] == " ".join(words.split())
    see(page_board, item)
    show(
        page_board,
        left(item, title=hostile, text=hostile, comment=words, facts=[["Summary", words]]),
    )
    seen = sheet_of(page_board)
    assert seen["item"] == seen["note"] == " ".join(hostile.split())
    assert seen["facts"] == ["Summary", " ".join(words.split())]
    assert seen["prompt"] == words
    found = queue(page_board)
    assert (found["planted"], found["pwned"], found["anchors"]) == (0, "undefined", 0)
    assert (seen["planted"], seen["pwned"]) == (0, "undefined")


@pytest.mark.parametrize(
    "result",
    [
        None,
        "a result",
        7,
        [],
        {},
        {"summary": 5, "comment": "yes", "ref": 12},
        {"summary": None, "comment": None, "ref": None},
    ],
    ids=repr,
)
def test_a_result_of_the_wrong_shape_never_breaks_the_page(result, built, page_board):
    state = copy.deepcopy(built["came_back"])
    item = came(state)
    item["handedOff"]["result"] = result
    page_board.render(state)
    first = queue(page_board)["rows"][0]
    if isinstance(result, dict):
        # A result with nothing usable in it is still one to open: the sheet has the words.
        assert first["title"] == "Review what Claude Code did"
        assert first["detail"] == "It left no summary."
        assert first["buttons"][0] == ["See result", item["id"], ""]
    else:
        # With no result at all the item is drawn as itself, and says the agent left one.
        assert first["title"] == item["title"] and first["detail"] == item["detail"]
        assert first["said"] == "Claude Code left a result 1 min ago"
        assert [b[0] for b in first["buttons"]] == ["Review", "What is this?", "Hand off"]
    assert queue(page_board)["pwned"] == "undefined"


def test_a_result_from_an_agent_the_page_does_not_know_names_none(built, page_board):
    state = copy.deepcopy(built["came_back"])
    item = came(state)
    item["handedOff"]["app"] = "pi"
    page_board.render(state)
    first = queue(page_board)["rows"][0]
    assert first["title"] == "Review what the agent did on site#5"
    assert first["said"].startswith("The agent left a result 1 min ago, for: ")
    see(page_board, item)
    show(page_board, left(item, agent="pi"))
    assert sheet_of(page_board)["title"] == "What the agent did"


def test_without_the_shell_a_result_is_told_and_cannot_be_opened(built, browser):
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    context.route(re.compile(r"^https?://"), lambda route: route.abort())
    page = context.new_page()
    page.goto(PAGE.as_uri())
    page.evaluate("(state) => window.render(state)", built["came_back"])
    found = page.evaluate(QUEUE)
    assert found["all"] == 0
    assert found["rows"][0]["title"] == "Review what Claude Code did on site#5"
    # With nothing to open the result in, each item keeps its own button.
    assert [row["buttons"][0][0] for row in found["rows"]] == ["Review", "Open", "Review"]
    context.close()


def test_the_keyboard_reaches_everything_in_the_result_sheet_and_nothing_behind_it(
    built, page_board
):
    item = read(page_board, built["came_back"])
    page = page_board.page
    stops = []
    for _ in range(5):
        stops.append(sheet_of(page_board)["focus"])
        page.keyboard.press("Tab")
    assert stops == ["sheet-cancel", "sheet-prompt", "sheet-copy", "sheet-done", "sheet-cancel"]
    page.locator("#sheet-done").press("Enter")
    assert page_board.messages("closeResult") == [{"id": item["id"], "mark": item["mark"]}]


@pytest.mark.parametrize("size", SIZES, ids=lambda size: "%dx%d" % size)
def test_an_item_with_a_result_is_drawn_whole_at_every_window_size(size, built, open_board):
    page_board, state, failed = open_board(size), built["came_back"], []
    for theme in config.THEMES:
        page_board.render(dict(state, board=dict(state["board"], theme=theme)))
        found = queue(page_board)
        left_edge, top, right, bottom = found["panel"]
        for row in found["rows"][:2]:
            if not row["shown"] or not row["title"].startswith("Review what Claude Code did on "):
                failed.append("%s: a result is not drawn: %r" % (theme, row["title"]))
            for part in row["see"] + [row["box"]]:
                if part is None:
                    failed.append("%s: See result is hidden for %r" % (theme, row["title"]))
                elif part[0] < left_edge - 1 or part[2] > right + 1 or part[3] > bottom + 1:
                    failed.append("%s: %r leaves the panel: %r" % (theme, row["title"], part))
        picture(page_board, "board-result", size, theme)
    assert not failed, "the board at %d by %d in %s:\n  %s" % (
        size[0],
        size[1],
        BROWSER,
        "\n  ".join(failed),
    )


@pytest.mark.parametrize("size", SIZES, ids=lambda size: "%dx%d" % size)
@pytest.mark.parametrize(
    "what", ["result", "result-long", "result-plain", "result-cut", "result-post", "result-edit"]
)
def test_the_result_sheet_fits_the_window_with_everything_in_it_in_reach(
    what, size, built, open_board
):
    page_board, state, failed = open_board(size), built["came_back"], []
    item = came(state, comment=what != "result-plain")
    answers = {
        "result": left(item),
        "result-long": left(
            item,
            title=LONG * 2,
            facts=[["Agent", "Claude Code"], ["Summary", (LONG + "\n") * 30]],
            comment=(LONG + "\n\n") * 60,
        ),
        "result-plain": left(item, comment="", facts=[["Summary", (LONG + "\n") * 30]]),
        "result-cut": left(item, cut=True, comment=(LONG + "\n\n") * 60),
        "result-post": can_post(left(item)),
        "result-edit": can_post(left(item, comment=(LONG + "\n\n") * 60)),
    }
    for theme in config.THEMES:
        page_board.render(dict(state, board=dict(state["board"], theme=theme)))
        see(page_board, item)
        show(page_board, answers[what])
        seen = sheet_of(page_board)
        assert seen["open"] and (seen["prompt"] is None) == (what == "result-plain")
        assert seen["done"] == "on" and (seen["note"] == CUT) == (what == "result-cut")
        assert (seen["start"] == "on") == (what in ("result-post", "result-edit"))
        if what == "result-edit":
            page_board.page.locator("#sheet-edit").click()
            assert sheet_of(page_board)["label"] == EDITING
        placed = page_board.page.evaluate(PLACED)
        assert tuple(placed["window"]) == size
        failed += ["%s (%s)" % (line, theme) for line in faults(placed)]
        picture(page_board, "sheet-" + what, size, theme)
        page_board.page.locator("#sheet-cancel").click()
        assert not sheet_of(page_board)["open"]
    where = "the %s sheet at %d by %d in %s" % (what, size[0], size[1], BROWSER)
    assert not failed, "layout of %s:\n  %s" % (where, "\n  ".join(failed))


# Posting the comment: the one thing the board sends, and only the words that are in the box.


def test_a_draft_that_can_be_posted_offers_post_and_edit_and_is_read_only_until_then(
    built, page_board
):
    draft(page_board, built["came_back"])
    seen = sheet_of(page_board)
    assert seen["facts"][-2:] == ["Posts to", "acme/site#5, as a comment from your GitHub account"]
    assert (seen["start"], seen["startSays"], seen["edit"]) == ("on", "Post to GitHub", "on")
    assert (seen["copy"], seen["done"], seen["doneSays"]) == ("on", "on", "Discard")
    assert (seen["label"], seen["prompt"], seen["readOnly"]) == (NOT_POSTED, DRAFT, True)
    page = page_board.page
    page.locator("#sheet-prompt").press("x")
    assert sheet_of(page_board)["prompt"] == DRAFT
    page.locator("#sheet-edit").click()
    seen = sheet_of(page_board)
    assert (seen["label"], seen["readOnly"], seen["edit"]) == (EDITING, False, None)
    assert (seen["focus"], seen["start"], seen["done"]) == ("sheet-prompt", "on", "on")
    # Opening the sheet, and editing in it, sent nothing but the question for the result.
    assert [list(m) for m in sent_to_shell(page_board)] == [["seeResult"]]


def test_post_sends_the_items_id_and_the_comment_as_it_stands_and_waits(built, page_board):
    state = built["came_back"]
    item = draft(page_board, state)
    page = page_board.page
    page.locator("#sheet-start").click()
    assert sent_to_shell(page_board) == [
        {"seeResult": item["id"]},
        {"postResult": {"id": item["id"], "text": DRAFT}},
    ]
    seen = sheet_of(page_board)
    assert (seen["note"], seen["start"], seen["cancel"]) == ("Posting.", "off", "off")
    assert (seen["edit"], seen["done"], seen["copy"], seen["readOnly"]) == (None, None, "off", True)
    # There is nothing to take back, and a second press sends nothing.
    page.keyboard.press("Escape")
    forced(page_board, "sheet-start")
    assert sheet_of(page_board)["open"] and len(page_board.messages("postResult")) == 1
    answered(page_board, {"id": item["id"], "status": "posted", "text": "Posted on acme/site#5."})
    seen = sheet_of(page_board)
    assert seen["open"] and seen["note"] == "Posted on acme/site#5."
    assert seen["label"] == "The comment, as it was posted on acme/site#5."
    assert (seen["prompt"], seen["readOnly"]) == (DRAFT, True)
    assert (seen["start"], seen["edit"], seen["done"]) == (None, None, None)
    assert (seen["copy"], seen["cancel"], seen["cancelSays"]) == ("on", "on", "Close")
    # The item fades until the board is drawn without it. Nothing else was sent.
    assert [row["faded"] for row in queue(page_board)["rows"]] == [True, False, False]
    page_board.render(dict(state, needsYou=state["needsYou"][1:]))
    assert sheet_of(page_board)["note"] == "Posted on acme/site#5."
    page.locator("#sheet-cancel").click()
    assert not sheet_of(page_board)["open"]
    assert len(sent_to_shell(page_board)) == 2


def test_what_is_posted_is_the_box_as_it_stands_after_an_edit(built, page_board):
    item = draft(page_board, built["came_back"])
    page = page_board.page
    words = "Mine now.\n\n<img class=pwned src=x onerror=alert(1)> $(touch x) -F body\n"
    page.locator("#sheet-edit").click()
    page.locator("#sheet-prompt").fill(words)
    page.locator("#sheet-start").click()
    assert page_board.messages("postResult") == [{"id": item["id"], "text": words}]
    assert queue(page_board)["planted"] == 0


@pytest.mark.parametrize(
    "words, note",
    [
        ("", "The comment is empty."),
        (" \n\t ", "The comment is empty."),
        ("x" * 60001, "The comment is longer than 60000 characters."),
    ],
    ids=["empty", "blank", "long"],
)
def test_a_comment_that_cannot_be_posted_is_not_sent(words, note, built, page_board):
    draft(page_board, built["came_back"])
    page = page_board.page
    page.locator("#sheet-edit").click()
    page.locator("#sheet-prompt").fill(words)
    page.locator("#sheet-start").click()
    seen = sheet_of(page_board)
    assert (seen["note"], seen["start"], seen["readOnly"]) == (note, "on", False)
    assert page_board.messages("postResult") == []


def test_a_refused_post_can_be_tried_again(built, page_board):
    item = draft(page_board, built["came_back"])
    page = page_board.page
    page.locator("#sheet-start").click()
    why = "GitHub did not take the comment: HTTP 403"
    answered(page_board, {"id": item["id"], "status": "error", "text": why})
    seen = sheet_of(page_board)
    assert (seen["note"], seen["start"], seen["edit"], seen["done"]) == (why, "on", "on", "on")
    assert (seen["cancel"], seen["readOnly"], seen["label"]) == ("on", True, NOT_POSTED)
    assert not queue(page_board)["rows"][0]["faded"]
    page.locator("#sheet-start").click()
    assert len(page_board.messages("postResult")) == 2
    # Words that were being edited stay as they are, and can still be edited, after a refusal.
    answered(page_board, {"id": item["id"], "status": "error", "text": why})
    page.locator("#sheet-edit").click()
    page.locator("#sheet-prompt").fill("Mine now.")
    page.locator("#sheet-start").click()
    answered(page_board, {"id": item["id"], "status": "error", "text": why})
    seen = sheet_of(page_board)
    assert (seen["prompt"], seen["readOnly"], seen["label"]) == ("Mine now.", False, EDITING)
    assert (seen["start"], seen["edit"]) == ("on", None)


@pytest.mark.parametrize(
    "status, text, note",
    [
        ("unknown", "gh did not answer in 30 seconds.", "gh did not answer in 30 seconds."),
        ("unknown", "", UNHEARD),
        ("already", "This comment was posted on Jan 15, 08:02.", None),
        ("gone", "This item has no result waiting any more, so nothing was posted.", None),
        ("off", "Hand off is off, so nothing was posted.", None),
        ("ok", "", UNHEARD),
        (None, None, UNHEARD),
        ("<img class=pwned>", "<img class=pwned src=x onerror=alert(1)>", None),
    ],
    ids=["unknown", "unheard", "already", "gone", "off", "odd", "none", "markup"],
)
def test_after_any_other_answer_the_comment_cannot_be_posted_again(
    status, text, note, built, page_board
):
    item = draft(page_board, built["came_back"])
    page_board.page.locator("#sheet-edit").click()
    page_board.page.locator("#sheet-start").click()
    answered(page_board, {"id": item["id"], "status": status, "text": text})
    seen = sheet_of(page_board)
    # It may be out already, or the item is not what it was: Post is gone, and so is Edit.
    assert (seen["start"], seen["edit"], seen["readOnly"]) == (None, None, True)
    assert seen["note"] == (text if note is None else note)
    # The draft can still be copied, and the item closed by hand.
    assert (seen["copy"], seen["done"], seen["cancel"]) == ("on", "on", "on")
    assert (seen["planted"], seen["pwned"]) == (0, "undefined")
    assert not queue(page_board)["rows"][0]["faded"]


def test_an_answer_nobody_waits_for_changes_nothing(built, page_board):
    state = built["came_back"]
    item = draft(page_board, state)
    posted = {"id": item["id"], "status": "posted", "text": "Posted on acme/site#5."}
    # Not asked for.
    answered(page_board, posted)
    assert sheet_of(page_board)["start"] == "on" and sheet_of(page_board)["note"] == ""
    page_board.page.locator("#sheet-start").click()
    # For another item, or of no shape at all.
    for odd in (dict(posted, id="f" * 16), None, "posted", 7, []):
        answered(page_board, odd)
    assert sheet_of(page_board)["note"] == "Posting."
    answered(page_board, posted)
    assert sheet_of(page_board)["note"] == "Posted on acme/site#5."
    # With the sheet closed, an answer draws nothing.
    page_board.page.locator("#sheet-cancel").click()
    answered(page_board, posted)
    assert not sheet_of(page_board)["open"]


@pytest.mark.parametrize(
    "to",
    [
        "",
        None,
        7,
        [],
        "site#5",
        "acme/site",
        "acme/site#",
        "acme/site#5 ",
        "acme/site#5\n",
        "a/b#5x",
    ]
    + ["<img class=pwned>", "-/site#5", "acme/si te#5", "acme/site#1234567890"],
    ids=repr,
)
def test_a_comment_is_only_posted_to_a_pull_request_python_named_in_full(to, built, page_board):
    draft(page_board, built["came_back"], to=to)
    seen = sheet_of(page_board)
    assert (seen["start"], seen["edit"], seen["readOnly"]) == (None, None, True)
    assert (seen["copy"], seen["done"], seen["label"]) == ("on", "on", NOT_POSTED)
    forced(page_board, "sheet-start")
    assert page_board.messages("postResult") == [] and seen["planted"] == 0


def test_a_result_with_no_draft_has_nothing_to_post(built, page_board):
    state = built["came_back"]
    item = came(state, comment=False)
    page_board.render(state)
    see(page_board, item)
    show(page_board, dict(left(item, comment=""), to=TO))
    seen = sheet_of(page_board)
    assert (seen["start"], seen["edit"], seen["prompt"], seen["doneSays"]) == (
        None,
        None,
        None,
        "Done",
    )


def test_a_comment_that_was_sent_before_says_so_and_is_not_offered_again(built, page_board):
    before = "This comment was posted on Jan 15, 08:02."
    draft(page_board, built["came_back"], to="", posted=before, cut=True)
    seen = sheet_of(page_board)
    assert (seen["note"], seen["start"], seen["edit"]) == (before, None, None)
    assert (seen["copy"], seen["done"]) == ("on", "on")
    # Only a sentence counts.
    page_board.page.locator("#sheet-cancel").click()
    draft(page_board, built["came_back"], posted=["x"])
    assert sheet_of(page_board)["note"] == "" and sheet_of(page_board)["start"] == "on"


def test_an_item_that_lost_its_result_while_the_sheet_was_open_is_not_posted_for(built, page_board):
    state = built["came_back"]
    item = draft(page_board, state)
    plain = [dict(n, handedOff=None) if n["id"] == item["id"] else n for n in state["needsYou"]]
    page_board.render(dict(state, needsYou=plain))
    forced(page_board, "sheet-start")
    forced(page_board, "sheet-edit")
    assert page_board.messages("postResult") == []
    assert sheet_of(page_board)["readOnly"] is True


def test_the_keyboard_reaches_post_and_edit_in_their_order(built, page_board):
    item = draft(page_board, built["came_back"])
    page = page_board.page
    stops = []
    for _ in range(7):
        stops.append(sheet_of(page_board)["focus"])
        page.keyboard.press("Tab")
    assert stops == [
        "sheet-cancel",
        "sheet-prompt",
        "sheet-start",
        "sheet-edit",
        "sheet-copy",
        "sheet-done",
        "sheet-cancel",
    ]
    # Enter in the box is a new line once it can be edited, and never a post.
    page.locator("#sheet-edit").click()
    page.locator("#sheet-prompt").press("Enter")
    assert page_board.messages("postResult") == []
    page.locator("#sheet-start").press("Enter")
    assert [m["id"] for m in page_board.messages("postResult")] == [item["id"]]


def test_the_hand_off_sheet_still_starts_and_never_posts(built, page_board):
    item = opened(page_board, built["handed_off"])
    seen = sheet_of(page_board)
    assert (seen["startSays"], seen["edit"]) == ("Start in Terminal", None)
    page_board.page.locator("#sheet-start").click()
    assert page_board.messages("postResult") == []
    assert [m["id"] for m in page_board.messages("startHandOff")] == [item["id"]]
