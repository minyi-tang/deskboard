"""State objects for the page tests, built the way the app builds them.

Every state here comes out of ``board.build_state``: the session logs are
written to a temporary folder and read by the real sources, the GitHub answer
goes through ``github.summarize`` and its cache, the triage goes through the
agent's ``clean``, the to-dos are a ``todo.md``, and the end-of-day note is
composed and written by the agent's note module the evening before. Nothing is typed in by
hand in the shape the page reads, so a state cannot drift from what the page
is really given.
"""

import copy
import json
import os
from unittest import mock

from deskboard import board, config, handoff, journal, snooze
from deskboard.agent import note as agent_note
from deskboard.agent import triage as agent_triage
from deskboard.sources import github
from deskboard.sources import note as note_source
from deskboard.sources.todo import TODO_FILE
from deskboard.sources.triage import ERROR_FILE, TRIAGE_FILE
from tests.conftest import NOW, assistant, event, iso, tool_result, user, write_copilot, write_log

# Each payload carries class "pwned", so one selector finds any that became an element.
# The first starts with a quote, not "<": sources drop a prompt that opens with a tag.
HOSTILE = "'\"><img class=pwned src=x onerror=__pwned=1>"
PAYLOADS = (
    HOSTILE,
    "</div><script class=pwned>__pwned=1</script>",
    '" onmouseover="__pwned=1" class="pwned',
    "<svg class=pwned onload=__pwned=1></svg>",
)
# A link that passes the https check and still tries to leave its attribute.
HOSTILE_LINK = "https://example.test/?q=\"><img class=pwned src=x onerror=__pwned=1>'"
SCRIPT_LINK = "javascript:__pwned=1"
PR = "https://github.com/me/%s/pull/%d"


def session_id(n):
    return "%08x-0000-4000-8000-%012x" % (n, n)


# Copilot names its sessions the way Claude does, so the scenarios do too: the
# page has only ``app`` to tell whose a session is. The offset keeps the ids apart.
COPILOT_IDS = 0xC0000000


def claude(lane, n, title, repo="app", text="Which database should I use?", pr=None, age=300):
    """A Claude session log that the source puts in ``lane``, last touched ``age`` seconds ago."""
    at = NOW - age - n
    lines = [{"type": "custom-title", "customTitle": title}]
    if pr:
        lines.append({"type": "pr-link", "prUrl": pr})
    lines.append(user(at - 600, "start", cwd="/Users/me/code/" + repo))
    if lane == "waiting":
        ask = {"questions": [{"question": text}]}
        lines.append(assistant(at, tools=[("q1", "AskUserQuestion", ask)], stop="tool_use"))
    elif lane == "running":
        steps = [
            {"content": "Read the code", "status": "completed"},
            {"content": text, "status": "in_progress"},
            {"content": "Run the tests", "status": "pending"},
        ]
        plan = ("p1", "mcp__ccd_turn__update_plan", {"items": steps})
        lines.append(assistant(at - 300, tools=[plan], stop="tool_use"))
        lines.append(tool_result(at - 299, "p1"))
        run = ("b1", "Bash", {"command": "make test"})
        lines.append(assistant(at, tools=[run], stop="tool_use"))
    else:
        wrap = ("w1", "mcp__ccd_turn__wrap_up", {"recap": text})
        lines.append(assistant(at - 60, tools=[wrap], stop="tool_use"))
        lines.append(tool_result(at - 59, "w1"))
        lines.append(assistant(at, "Done.", stop="end_turn"))
    return session_id(n), lines


def copilot(lane, n, title, repo="site", text="Which port should it listen on?", age=300):
    """A Copilot session folder that the source puts in ``lane``. Its first prompt is its title."""
    at = NOW - age - n
    events = [
        event(at - 600, "user.message", content=title),
        event(at - 590, "assistant.turn_start", turnId="0"),
    ]
    if lane == "done":
        events.append(event(at, "session.task_complete", summary=text, success=True))
    else:
        tool, args = ("ask_user", {"question": text}) if lane == "waiting" else ("bash", {})
        call = event(at, "tool.execution_start", toolCallId="c1", toolName=tool, arguments=args)
        events.append(call)
    return session_id(COPILOT_IDS + n), events, "repository: me/%s\n" % repo


def past(n, title, said, repo="app", days=3):
    """A Claude session from days ago: too old for any lane, still within reach of recall."""
    at = NOW - days * 86400
    lines = [
        {"type": "custom-title", "customTitle": title},
        user(at, said, cwd="/Users/me/code/" + repo),
        assistant(at + 60, "Done.", stop="end_turn"),
    ]
    return session_id(n), lines


def pull(title, repo="app", n=1, draft=False, review=None, checks=None):
    """A pull request or issue node, as GitHub's GraphQL search returns it."""
    return {
        "title": title,
        "url": PR % (repo, n),
        "isDraft": draft,
        "createdAt": iso(NOW - 3 * 86400),
        "updatedAt": iso(NOW - 3600),
        "reviewDecision": review,
        "repository": {"name": repo, "nameWithOwner": "me/" + repo},
        "commits": {"nodes": [{"commit": {"statusCheckRollup": {"state": checks}}}]},
    }


def answer(mine=(), review=(), assigned=()):
    """The ``data`` object of the GitHub source's one GraphQL call."""
    return {
        name: {"issueCount": len(nodes), "nodes": list(nodes)}
        for name, nodes in (("mine", mine), ("review", review), ("assigned", assigned))
    }


def build(
    root,
    claude=(),
    copilot=(),
    gh=None,
    gh_before=None,
    triage=None,
    failed=None,
    todos=(),
    note=None,
    overrides=None,
    snoozed=(),
    opened=0,
    looked=0,
    handed=(),
):
    """Run the real pipeline over made-up inputs, in the new folder ``root``.

    ``gh`` is the GraphQL answer, or None for a ``gh`` that fails. ``gh_before``
    is an answer fetched fifteen minutes earlier, so a failure now leaves stale
    data. ``triage`` is the agent's raw answer, or None when it never ran.
    ``failed`` is why its last run failed. ``todos`` are the open lines of the
    user's todo.md. ``note`` is yesterday evening's facts and the agent's raw
    wording for them, as ``(facts, wording)``. ``opened`` is how many items,
    from the top of Needs you, the user has just used the button of, and
    ``looked`` how many finished sessions they have just opened. ``handed`` are
    the items the user has just handed to Claude Code, each as ``(title, n,
    closed)``: the end of the item's title, the number of the session it was
    started as, and whether its terminal has been closed since. A fourth part
    is the result file the agent has left since, as text.
    """
    projects, sessions, support = (
        os.path.join(str(root), name) for name in ("projects", "copilot", "support")
    )
    for folder in (projects, sessions, support):
        os.makedirs(folder)
    for name, lines in claude:
        write_log(projects, name, lines)
    for name, events, workspace in copilot:
        write_copilot(sessions, name, events, workspace)
    if triage is not None:
        cleaned = agent_triage.clean(triage, generated_at=iso(NOW - 600))
        agent_triage.write_atomically(os.path.join(support, TRIAGE_FILE), cleaned)
    if failed is not None:
        with open(os.path.join(support, ERROR_FILE), "w") as f:
            f.write("%s  PiError: %s\n" % (iso(NOW - 300), failed))
    if todos:
        with open(os.path.join(support, TODO_FILE), "w") as f:
            f.write("# Mine\n\n- [x] Already done\n")
            f.writelines("- [ ] %s\n" % line for line in todos)

    if note is not None:
        written = agent_note.compose(note[0], NOW - 86400, note[1])
        os.makedirs(os.path.join(support, note_source.NOTES_DIR))
        agent_triage.write_atomically(note_source.note_path(support, written["day"]), written)
    # What the user set aside just now, as (id, mark, choice): the ids come from an
    # earlier build over the same inputs.
    for item_id, mark, choice in snoozed:
        snooze.add(support, item_id, mark, choice, NOW)

    settings = copy.deepcopy(overrides or {})
    if handed:
        # Where the repositories are checked out, and a file that stands for Claude Code.
        # Nothing runs it: the terminal that would is never opened.
        checkouts = []
        for repo in ("app", "api", "site"):
            checkouts.append(os.path.join(str(root), "code", repo))
            os.makedirs(os.path.join(checkouts[-1], ".git"))
            with open(os.path.join(checkouts[-1], ".git", "config"), "w") as f:
                f.write('[remote "origin"]\n\turl = git@github.com:me/%s.git\n' % repo)
        stand_in = os.path.join(str(root), "claude")
        with open(stand_in, "w") as f:
            f.write("#!/bin/sh\n")
        os.chmod(stand_in, 0o755)
        settings.setdefault("handoff", {}).update(folders=checkouts, bin=stand_in)
    sources = settings.setdefault("sources", {})
    sources.setdefault("claude_sessions", {})["projects_dir"] = projects
    sources.setdefault("copilot_sessions", {})["sessions_dir"] = sessions
    cfg, warnings = config.from_dict(settings)

    def fetch(at):
        if gh is None:
            raise RuntimeError("gh: To get started with GitHub CLI, please run: gh auth login")
        return github.summarize(gh, at)

    real = github.collect
    if gh_before is not None:
        earlier = NOW - 900
        real(earlier, cfg["sources"]["github"], support, lambda at: github.summarize(gh_before, at))

    def collect(at, source_settings, folder):
        # The real fetcher runs gh; tests never do.
        return real(at, source_settings, folder, fetcher=fetch)

    with mock.patch.object(github, "collect", collect):
        with mock.patch.dict(os.environ, {"DESKBOARD_HOME": support}):
            state = board.build_state(cfg, warnings, now=NOW)
            # What the user did on that board, the way the shell reports it; then the next collect.
            for item in state["needsYou"][:opened]:
                journal.opened(support, item["id"], item["mark"], NOW, cfg["journal"]["git"])
            for session in state["agents"]["done"][:looked]:
                journal.looked(
                    support, session["key"], session["title"], NOW, cfg["journal"]["git"]
                )
            for title, n, closed, *left in handed:
                item = next(i for i in state["needsYou"] if i["title"].endswith(title))
                listed = state["needsYou"]
                plan = handoff.plan(item["id"], cfg, lambda: listed, NOW)
                done = handoff.start(
                    item["id"],
                    plan["prompt"],
                    cfg,
                    lambda: listed,
                    NOW,
                    lambda path, app: None,
                    lambda: session_id(n),
                )
                assert done["status"] == "ok", done
                if closed:
                    ended = session_id(n) + handoff.ENDED
                    with open(os.path.join(handoff.folder_of(support), ended), "w"):
                        pass
                if left:
                    # Where the prompt told the agent to write it, dated as the hand-off is.
                    result = handoff.result_path(support, item["id"])
                    with open(result, "w", encoding="utf-8") as f:
                        f.write(left[0])
                    os.utime(result, (NOW, NOW))
            if opened or looked or handed:
                state = board.build_state(cfg, warnings, now=NOW)
    # The shell hands the page JSON, so that is what the tests hand it too.
    return json.loads(json.dumps(state))


FULL_TRIAGE = {
    "headline": "Two replies are due before your afternoon review.",
    "needsYou": [
        {
            "source": "gmail",
            "title": "Reply to Dana about the budget",
            "detail": "She needs a number by noon.",
            "url": "https://mail.example.test/1",
            "action": "Reply",
        },
        {"source": "slack", "title": "Answer Lee in the design channel", "detail": "No link."},
        {
            "source": "calendar",
            "title": "Accept or decline the planning invite",
            "detail": "Starts at 15:00.",
            "url": "https://calendar.example.test/2",
        },
    ],
    "canWait": [
        {"title": "Expense report", "when": "Friday", "url": "https://mail.example.test/3"},
        {"title": "Read the planning notes", "when": "Next week"},
    ],
    "today": {
        "now": {"title": "Focus block", "note": "Until 11:30", "progress": 0.4},
        "next": [
            {"time": "11:30", "title": "Stand-up", "note": "Room 2"},
            {"time": "13:00", "title": "Lunch", "suggested": True},
            {"time": "15:00", "title": "Planning", "note": "Bring numbers", "suggested": True},
        ],
    },
    "leftOut": "Left out 12 newsletters.",
}

HOSTILE_TRIAGE = {
    "headline": HOSTILE,
    "needsYou": [
        {
            "source": "gmail",
            "title": HOSTILE,
            "detail": HOSTILE,
            "url": HOSTILE_LINK,
            "action": HOSTILE,
        },
        {"source": HOSTILE, "title": HOSTILE, "detail": HOSTILE, "url": SCRIPT_LINK},
    ],
    "canWait": [
        {"title": HOSTILE, "when": HOSTILE, "url": HOSTILE_LINK},
        {"title": HOSTILE, "when": HOSTILE, "url": SCRIPT_LINK},
    ],
    "today": {
        "now": {"title": HOSTILE, "note": HOSTILE, "progress": 0.5},
        "next": [{"time": HOSTILE, "title": HOSTILE, "note": HOSTILE, "suggested": True}],
    },
    "leftOut": HOSTILE,
}
# Yesterday's facts and the agent's wording for them, as the note module is given them.
FULL_NOTE = (
    {
        "done": [
            {"text": "Tidy the docs (Claude in app)", "url": PR % ("app", 9)},
            {"text": "Merged: Add a cache (api)", "url": PR % ("api", 3)},
            {"text": "Rename the module (Copilot in site)"},
        ],
        "open": [
            {"text": "Which database should I use?", "url": PR % ("app", 7)},
            {"text": "To-do: Call the bank"},
        ],
    },
    {
        "summary": "Two sessions finished and a pull request merged.",
        "tomorrow": ["Answer the database question", "Call the bank"],
    },
)
HOSTILE_NOTE = (
    {
        "done": [{"text": HOSTILE, "url": HOSTILE_LINK}, {"text": HOSTILE, "url": SCRIPT_LINK}],
        "open": [{"text": HOSTILE, "url": HOSTILE_LINK}],
    },
    {"summary": HOSTILE, "tomorrow": [HOSTILE, HOSTILE], HOSTILE: HOSTILE},
)
# With this, state.triage is filled in: the agent is on, so the board says how its reading went.
AGENT_ON = {"agent": {"enabled": True}}


def first_run(root):
    """Nothing is connected: no sessions, gh is not signed in, the agent never ran."""
    return build(root)


def quiet(root):
    """Everything is connected and nothing is going on."""
    triage = {"canWait": [], "today": {"next": []}}
    return build(root, gh=answer(), triage=triage, overrides=AGENT_ON)


def roomy(root):
    """A few sessions per lane, so each is drawn as a card, and a full day."""
    return build(
        root,
        claude=[
            claude("waiting", 1, "Set up storage", pr=PR % ("app", 7)),
            claude("running", 2, "Fix the login bug", text="Write the fix", age=30),
            claude("done", 3, "Tidy the docs", text="The docs are tidy. Nothing is committed."),
        ],
        copilot=[copilot("running", 4, "Rename the module", age=1200)],
        gh=answer(review=[pull("Add a cache", "api", 3)]),
        triage=FULL_TRIAGE,
        todos=["Call the bank", "Book the dentist"],
        note=FULL_NOTE,
        overrides=AGENT_ON,
    )


def busy(root, **did):
    """More of everything than fits, so lanes fall back to rows and lists are cut short."""
    return build(
        root,
        claude=[claude("waiting", n, "Blocked job %d" % n, age=200 * n) for n in range(1, 4)]
        + [claude("running", n, "Long job %d" % n, age=40 * n) for n in range(4, 8)]
        + [claude("done", n, "Finished job %d" % n, pr=PR % ("app", n)) for n in range(8, 12)],
        copilot=[copilot("waiting", n, "Stuck task %d" % n, age=90 * n) for n in range(12, 14)]
        + [copilot("running", n, "Slow task %d" % n, age=20 * n) for n in range(14, 18)]
        + [copilot("done", n, "Closed task %d" % n) for n in range(18, 21)],
        gh=answer(
            mine=[
                pull("Speed up the import", "api", 1, checks="FAILURE"),
                pull("Draft: new parser", "api", 2, draft=True, checks="ERROR"),
                pull("Rework the cache", "app", 3, review="CHANGES_REQUESTED"),
                pull("Fix a typo", "site", 4, review="APPROVED", checks="SUCCESS"),
            ],
            review=[pull("Add a retry", "api", 5), pull("Drop the old flag", "app", 6)],
            assigned=[pull("Crash on empty input", "app", 7)],
        ),
        triage=FULL_TRIAGE,
        failed="pi exited with 1: not logged in",
        todos=["Errand number %d" % n for n in range(1, 21)],
        # Yesterday's facts with no wording: the note the board writes while the agent fails.
        note=(FULL_NOTE[0], None),
        overrides=dict(AGENT_ON, themes=1, board={"accent": "orange"}),
        **did,
    )


# Long enough to fill every line the page gives it.
LONG = "Move the nightly import over to the new queue and keep the old one running until the numbers agree"


def crowded(root):
    """Three sessions in every lane, drawn as cards, and every title and note as long as they come."""
    ask, note = LONG + "?", LONG + ". " + LONG + "."
    wordy = [
        {"source": name, "title": LONG, "detail": note, "url": "https://mail.example.test/%d" % n}
        for n, name in enumerate(("gmail", "slack", "teams", "calendar", "mail", "gmail"))
    ]
    today = {
        "now": {"title": LONG, "note": LONG, "progress": 0.9},
        "next": [{"time": "23:59", "title": LONG, "note": LONG, "suggested": True}] * 3,
    }
    later = [{"title": LONG, "when": LONG, "url": "https://mail.example.test/9"}] * 4
    return build(
        root,
        claude=[claude("waiting", n, LONG, "import-service", ask) for n in (1, 2)]
        + [claude("running", n, LONG, "import-service", LONG, age=30) for n in (3, 4)]
        + [claude("done", n, LONG, "import-service", note) for n in (5, 6)],
        copilot=[
            copilot("waiting", 7, LONG, "import-service", ask),
            copilot("running", 8, LONG, "import-service", age=1500),
            copilot("done", 9, LONG, "import-service", note),
        ],
        gh=answer(
            mine=[pull(LONG, "import-service", n, checks="FAILURE") for n in (1, 2)],
            review=[pull(LONG, "import-service", n) for n in (3, 4)],
            assigned=[pull(LONG, "import-service", 5)],
        ),
        triage={"headline": LONG, "needsYou": wordy, "canWait": later, "today": today},
        failed=LONG,
        todos=[LONG] * 8,
        overrides=AGENT_ON,
    )


def copilot_only(root):
    """Claude sessions are off, GitHub shows its last good answer, and the agent has only failed."""
    red = [pull("Red build %d" % n, "repo%d" % n, n, checks="FAILURE") for n in range(1, 4)]
    return build(
        root,
        claude=[claude("waiting", 1, "Must not be shown")],
        copilot=[
            copilot("waiting", 2, "Pick a port"),
            copilot("running", 3, "Port the tests", age=20),
            copilot("done", 4, "Bump the version", text="Version bumped. Tag pushed."),
        ],
        gh_before=answer(mine=red),
        failed="the mail server did not answer",
        overrides=dict(AGENT_ON, sources={"claude_sessions": {"enabled": False}}),
    )


def sources_off(root):
    """Every source that can be switched off is, which takes two panels and the to-dos away.

    The journal is off too, so the board is told nothing about what the user opens.
    """
    names = ("github", "claude_sessions", "copilot_sessions", "todo")
    sources = {name: {"enabled": False} for name in names}
    triage = {"needsYou": FULL_TRIAGE["needsYou"][:1]}
    off = {"sources": sources, "journal": {"enabled": False}}
    return build(root, triage=triage, todos=["Must not be shown"], overrides=off)


def own_list(root):
    """No calendar, only the user's own to-dos in Today."""
    return build(root, gh=answer(), todos=["Water the plants", "Renew the passport", "Buy stamps"])


def calendar_only(root):
    """The triage has a current block and nothing else: no list of what can wait."""
    today = {"now": {"title": "Deep work", "note": "No meetings today"}}
    return build(root, gh=answer(), triage={"today": today})


def touched(root):
    """Some items came up in a past session, one of them with markup in its title, and some did not."""
    return build(
        root,
        claude=[
            claude("waiting", 1, "Migrate the billing tables", text="Which column type?"),
            past(2, "Billing schema review", "Plan how to migrate the billing tables", "ledger"),
            past(3, HOSTILE, "Draft the reply to Dana about the budget", "finance", days=10),
        ],
        gh=answer(review=[pull("Add a cache", "api", 3)]),
        triage={"needsYou": FULL_TRIAGE["needsYou"][:2]},
    )


def with_some_hidden(root, count):
    """A board after the user set its first ``count`` items aside, or all of them."""
    inputs = dict(
        claude=[claude("waiting", 1, "Set up storage", pr=PR % ("app", 7))],
        gh=answer(review=[pull("Add a cache", "api", 3)]),
        triage=FULL_TRIAGE,
        overrides=AGENT_ON,
    )
    before = build(os.path.join(str(root), "before"), **inputs)["needsYou"]
    chosen = before[: len(before) if count is None else count]
    hide = [(n["id"], n["mark"], snooze.CHOICES[i % 3]) for i, n in enumerate(chosen)]
    return build(os.path.join(str(root), "after"), snoozed=hide, **inputs)


def some_set_aside(root):
    """Two items are set aside, the blocked session among them; the rest are still shown."""
    return with_some_hidden(root, 2)


def all_set_aside(root):
    """Everything that needed the user is set aside."""
    return with_some_hidden(root, None)


def in_progress(root, opened):
    """A board after the user used the buttons of its first ``opened`` items."""
    return build(
        root,
        claude=[
            claude("waiting", 1, "Set up storage", pr=PR % ("app", 7)),
            claude("done", 2, "Tidy the docs", text="The docs are tidy. Nothing is committed."),
            claude("done", 3, "Bump the version", text="Version bumped.", pr=PR % ("app", 9)),
        ],
        gh=answer(review=[pull("Add a cache", "api", 3)]),
        triage=FULL_TRIAGE,
        overrides=AGENT_ON,
        opened=opened,
        looked=1,
    )


def some_in_progress(root):
    """Two items are in progress, the blocked session among them, and one finished session was looked at."""
    return in_progress(root, 2)


def all_in_progress(root):
    """Everything that needed the user is in progress."""
    return in_progress(root, 99)


def busy_in_progress(root):
    """More than fits and six items in progress, so the rows under the queue have to give way."""
    return busy(root, opened=6)


def handed_off(root):
    """Four pull requests were handed to Claude Code: one is being worked on, one waits on the
    user, one is finished, and the terminal of the last was closed before it was."""
    return build(
        root,
        claude=[
            claude("running", 41, "Why the price cache fails", "api", "Read the failing run"),
            claude("waiting", 42, "Changes to the login", "app", "Keep the old cookie name?"),
            claude(
                "done",
                43,
                "Review of the docs",
                "site",
                "The review is written. Two things to ask.",
            ),
            claude("done", 2, "Bump the version", text="Version bumped."),
        ],
        gh=answer(
            mine=[
                pull("Add a price cache", "api", 3, checks="FAILURE"),
                pull("Speed up login", "app", 4, review="CHANGES_REQUESTED"),
                pull("Fix the flaky test", "app", 6, checks="FAILURE"),
            ],
            review=[pull("Tidy the docs", "site", 5), pull("Bump the parser", "api", 8)],
        ),
        handed=[
            ("Add a price cache", 41, False),
            ("Speed up login", 42, False),
            ("Tidy the docs", 43, False),
            ("Fix the flaky test", 44, True),
        ],
    )


REVIEW_RESULT = (
    "## Summary\n\n"
    "The change moves the docs build to the new theme and drops two pages.\n"
    "Risky: the redirects for the dropped pages are missing.\n"
    "Left for you: decide whether the old links must keep working.\n\n"
    "## Comment\n\n"
    "Thanks for this. Two things before I approve:\n\n"
    "- The two pages that go away have no redirects. Do the old links need to keep working?\n"
    "- `theme.toml` still names the old palette.\n"
)
FIX_RESULT = (
    "## Summary\n\n"
    "The check failed on a stale fixture. I rebuilt it and the tests pass here.\n"
    "Left for you: push the branch deskboard-00000052.\n"
)


def came_back(root):
    """Two pull requests came back from Claude Code with a result: a review with a comment it
    drafted, and a fix with a summary only. A third is still with its agent."""
    return build(
        root,
        claude=[
            claude("done", 51, "Review of the docs", "site", "The review is written."),
            claude("done", 52, "Why the price cache fails", "api", "The fixture is rebuilt."),
            claude("running", 53, "Changes to the login", "app", "Read the review"),
        ],
        gh=answer(
            mine=[
                pull("Add a price cache", "api", 3, checks="FAILURE"),
                pull("Speed up login", "app", 4, review="CHANGES_REQUESTED"),
            ],
            review=[pull("Tidy the docs", "site", 5), pull("Bump the parser", "api", 8)],
        ),
        handed=[
            ("Tidy the docs", 51, False, REVIEW_RESULT),
            ("Add a price cache", 52, False, FIX_RESULT),
            ("Speed up login", 53, False),
        ],
    )


def hostile(root, per_lane, **did):
    """Markup in every string a session, GitHub, the agent or the config file can supply."""
    lanes = ("waiting", "running", "done")
    numbered = [(lane, 10 * i + n) for i, lane in enumerate(lanes) for n in range(1, per_lane + 1)]
    node = pull(HOSTILE, HOSTILE)
    return build(
        root,
        claude=[claude(lane, n, HOSTILE, HOSTILE, HOSTILE) for lane, n in numbered],
        copilot=[copilot(lane, 100 + n, HOSTILE, HOSTILE, HOSTILE) for lane, n in numbered],
        gh=answer(
            mine=[
                dict(node, reviewDecision="CHANGES_REQUESTED"),
                dict(pull(HOSTILE, HOSTILE, checks="FAILURE"), url=HOSTILE_LINK),
                dict(node, reviewDecision="APPROVED", url=SCRIPT_LINK),
            ],
            review=[dict(node, url=HOSTILE_LINK)],
            assigned=[node],
        ),
        triage=HOSTILE_TRIAGE,
        failed=HOSTILE,
        todos=[HOSTILE] * per_lane,
        note=HOSTILE_NOTE,
        overrides={
            HOSTILE: 1,
            "agent": {"enabled": True},
            "board": {"accent": HOSTILE, "panels": config.PANELS + [HOSTILE]},
        },
        **did,
    )


def hostile_cards(root):
    """Hostile strings with one session of each tool per lane, drawn as cards."""
    return hostile(root, 1)


def hostile_rows(root):
    """Hostile strings with enough sessions per lane to be drawn as rows, and some of them in progress."""
    return hostile(root, 3, opened=3)


SCENARIOS = {
    scenario.__name__: scenario
    for scenario in (
        first_run,
        quiet,
        roomy,
        busy,
        crowded,
        copilot_only,
        sources_off,
        own_list,
        calendar_only,
        touched,
        some_set_aside,
        all_set_aside,
        some_in_progress,
        all_in_progress,
        busy_in_progress,
        handed_off,
        came_back,
        hostile_cards,
        hostile_rows,
    )
}

# Fields that are often null in a real state and that the page puts on the screen or in a link.
POISON_WHEN_NULL = ("url", "session", "note", "action", "activity", "leftOut", "error")


def poison(value, link, key=None, count=None):
    """A copy of a state with every string replaced by a payload, and every ``url`` by ``link``.

    The pipeline already removes some of this, such as a link that is not
    https. The page has to hold on its own when the pipeline does not.
    """
    count = [0] if count is None else count
    if isinstance(value, dict):
        return {k: poison(v, link, k, count) for k, v in value.items()}
    if isinstance(value, list):
        return [poison(v, link, key, count) for v in value]
    if isinstance(value, str) or (value is None and key in POISON_WHEN_NULL):
        if key == "url":
            return link
        count[0] += 1
        return PAYLOADS[count[0] % len(PAYLOADS)]
    return value
