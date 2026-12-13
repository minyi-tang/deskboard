"""The page tests: web/index.html drawn in a headless browser.

They need Playwright and a browser, which the plain unit tests must not, so
they are skipped when either is missing. CI sets DESKBOARD_PAGE_TESTS=1, which
turns that skip into a failure: a missing browser there is a broken job, not a
pass.

The page is loaded from the file, as the Mac shell loads it, with a stand-in
for the shell's message handler. Nothing leaves the machine: every http(s)
request the page makes is answered with an empty response.
"""

import datetime
import os
import pathlib
import re

import pytest

from tests.conftest import NOW
from tests.page import states

PAGE = pathlib.Path(__file__).resolve().parents[2] / "web" / "index.html"
BROWSER = os.environ.get("DESKBOARD_PAGE_BROWSER", "chromium")
REQUIRED = os.environ.get("DESKBOARD_PAGE_TESTS") == "1"
# The page's clock: a little after the states were collected, so nothing counts as stale.
PAGE_TIME = datetime.datetime.fromtimestamp(NOW + 30, datetime.timezone.utc)
PANEL_IDS = {
    "needs_you": "needs",
    "agents": "agents",
    "today": "today",
    "can_wait": "canwait",
    "github": "github",
}

# What the shell would have been sent, kept for the tests to read.
BRIDGE = """
window.__messages = [];
window.webkit = { messageHandlers: { deskboard: { postMessage: (m) => window.__messages.push(m) } } };
"""

# What reached the screen. Text is read with textContent, so a line the layout
# clips still counts; "shown" is whether the element takes up any space.
LOOK = """
(ids) => {
  const text = (el) => (el ? el.textContent.replace(/\\s+/g, ' ').trim() : '');
  const shown = (el) => !!el && el.getClientRects().length > 0;
  const without = (el, drop) => { const c = el.cloneNode(true); c.querySelectorAll(drop).forEach((n) => n.remove()); return text(c); };
  const all = (selector, root) => [...(root || document).querySelectorAll(selector)];
  const panels = {};
  for (const name in ids) {
    const el = document.getElementById(ids[name]);
    panels[name] = {
      shown: shown(el),
      heading: text(el.querySelector('h2')),
      text: text(el),
      body: without(el, '.head, h2'),
      lanes: all('.lane', el).map((lane) => without(lane, '.lane-head')),
      links: all('[data-url], [data-session]', el).map((link) => link.dataset.session || link.dataset.url),
    };
  }
  const warnings = document.getElementById('warnings');
  const note = document.getElementById('note');
  return {
    headline: text(document.getElementById('headline')),
    synced: text(document.getElementById('synced')),
    panels: panels,
    hollow: all('main section').filter((el) => shown(el) && !text(el)).map((el) => el.id)
      .concat(all('.right, .bottom').filter((el) => shown(el) && !all('section', el).some(shown)).map((el) => el.className)),
    // A hidden list may keep its old lines; only what shows counts.
    warnings: { shown: shown(warnings), lines: shown(warnings) ? all('li', warnings).map(text) : [], text: shown(warnings) ? text(warnings) : '' },
    // The end-of-day note: its one line, and the whole note that opens from it.
    note: { shown: shown(note), text: shown(note) ? text(note) : '', links: shown(note) ? all('[data-url]', note).map((el) => el.dataset.url) : [] },
    planted: all('.pwned').map((el) => el.outerHTML.slice(0, 160)),
    handlers: all('*').filter((el) => [...el.attributes].some((a) => /^on/i.test(a.name))).map((el) => el.outerHTML.slice(0, 160)),
    scripts: document.scripts.length,
    pwned: typeof window.__pwned,
    urls: all('[data-url]').map((el) => el.dataset.url),
    sessions: all('[data-session]').map((el) => el.dataset.session),
    // The app each of those sessions would be opened in, in the same order.
    apps: all('[data-session]').map((el) => el.dataset.app || ''),
  };
}
"""


def unavailable(reason):
    if REQUIRED:
        pytest.fail(reason, pytrace=False)
    pytest.skip(reason)


@pytest.fixture(scope="session")
def browser():
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        unavailable("the page tests need Playwright: pip install -e '.[page]'")
    with sync_playwright() as playwright:
        try:
            launched = getattr(playwright, BROWSER).launch()
        except Error as exc:
            unavailable("could not start %s (playwright install %s): %s" % (BROWSER, BROWSER, exc))
        yield launched
        launched.close()


def answer_with_nothing(route):
    # WebKit logs an error for a stylesheet that does not say it is one.
    kind = "text/css" if route.request.resource_type == "stylesheet" else "text/plain"
    route.fulfill(status=200, content_type=kind, body="")


class Board:
    """One open copy of the page."""

    def __init__(self, page):
        self.page = page
        # Uncaught exceptions and console errors, from the first script on.
        self.errors = []
        page.on("pageerror", lambda exc: self.errors.append("uncaught: %s" % exc))
        page.on("console", lambda m: self.errors.append(m.text) if m.type == "error" else None)

    def render(self, state):
        """What the shell does with each collect. A throw in the page raises here."""
        self.page.evaluate("(state) => window.render(state)", state)

    def look(self):
        return self.page.evaluate(LOOK, PANEL_IDS)

    def messages(self, kind):
        """The values the page sent to the shell under ``kind``."""
        sent = self.page.evaluate("() => window.__messages")
        return [m[kind] for m in sent if kind in m]


@pytest.fixture
def open_board(browser):
    """Open the page: ``open_board()`` gives a fresh Board. Any page error fails the test.

    ``open_board((width, height))`` opens it in a window of that size.
    """
    context = browser.new_context(
        viewport={"width": 1440, "height": 900}, locale="en-US", timezone_id="UTC"
    )
    # The page asks for web fonts. Tests stay off the network, and the fallbacks draw fine.
    context.route(re.compile(r"^https?://"), answer_with_nothing)
    context.add_init_script(BRIDGE)
    boards = []

    def opened(size=None):
        page = context.new_page()
        if size:
            page.set_viewport_size({"width": size[0], "height": size[1]})
        page.clock.set_fixed_time(PAGE_TIME)
        made = Board(page)
        page.goto(PAGE.as_uri())
        boards.append(made)
        return made

    yield opened
    errors = [e for made in boards for e in made.errors]
    context.close()
    assert errors == []


@pytest.fixture
def page_board(open_board):
    return open_board()


@pytest.fixture(scope="session")
def built(tmp_path_factory):
    """Every scenario, run through the real pipeline once."""
    return {
        name: scenario(tmp_path_factory.mktemp("page") / name)
        for name, scenario in states.SCENARIOS.items()
    }
