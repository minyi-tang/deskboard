"""The board: rank what the sources returned into one state object.

``build_state`` is the only place the sources meet. Its output is the contract
with the page (web/index.html), documented in docs/architecture.md under
"The state object". Change a field here and the page, the docs and the tests
change with it.
"""

import hashlib
import json
import time

from deskboard import handoff, journal, last_touched, paths, snooze
from deskboard.sources import claude_sessions, copilot_sessions, github
from deskboard.sources import note as note_source
from deskboard.sources import todo
from deskboard.sources import triage as triage_source
from deskboard.text import clip, count_word, https, minutes, opener

WARNING_CHARS = 200
FAILING_SEARCH = "https://github.com/pulls?q=is%3Apr+is%3Aopen+author%3A%40me+status%3Afailure"
# Every source that fills the Agents panel. Each returns the same three lanes.
SESSION_SOURCES = ("claude_sessions", "copilot_sessions")
# The mark of an item that has nothing about it that could change while it stays the same item.
UNMARKED = snooze.token()


def merge_lanes(results):
    """One set of lanes from several session sources, ordered as the panel shows them."""
    lanes = {"waiting": [], "running": [], "done": []}
    for result in results:
        for name in lanes:
            lanes[name].extend(result.get(name) or [])
    # Longest wait first.
    lanes["waiting"].sort(key=lambda s: s.get("since", 0))
    # Quiet sessions first: those are the ones that may have died.
    lanes["running"].sort(key=lambda s: (-(s.get("quietFor") or 0), -s.get("lastAt", 0)))
    lanes["done"].sort(key=lambda s: -s.get("finishedAt", 0))
    return lanes


def agents_enabled(config):
    return any(config["sources"][name]["enabled"] for name in SESSION_SOURCES)


def agent_items(agents, now):
    items = []
    for s in agents["waiting"]:
        tool = s.get("tool") or "Claude"
        where = "%s in %s" % (tool, s["repo"]) if s.get("repo") else "A %s session" % tool
        paused = minutes(now - s.get("since", now))
        # Answering happens in the session, so that is where Open goes; the pull
        # request link is only the fallback for a session the shell cannot open.
        session, app = opener(s)
        items.append(
            {
                "source": "agent",
                "blocking": True,
                "title": s["ask"],
                "detail": "%s (%s) has been paused for %s." % (where, s["title"], paused),
                "action": "Open" if session or s.get("url") else None,
                "url": s.get("url"),
                "session": session,
                "app": app,
                "canHandOff": None,
                # The question the user set aside. The same words asked again later are
                # a new question, so the time it was asked is part of the mark.
                "mark": snooze.token(s.get("ask"), s.get("since")),
                # What to look for in past sessions: the session's subject, and
                # its id, so that it is not found as its own background.
                "about": (str(s["title"]), s["id"] if isinstance(s.get("id"), str) else None),
            }
        )
    return items


def notifications(agents, now, after_minutes):
    """One entry per session that has waited on the user for ``after_minutes`` or longer.

    The shell posts each ``key`` once and remembers it, so the key names the wait, not
    the session: the same session asking again later is a new wait. The text is the
    tool, the wait and the session's title only. What the agent asked, and where, stay
    on the board: a notification shows on the lock screen and in screen sharing.
    """
    due = []
    for s in agents["waiting"]:
        since = s.get("since")
        if not isinstance(since, (int, float)) or now - since < after_minutes * 60:
            continue
        wait = "%s\n%d" % (s.get("id"), int(since))
        session, app = opener(s)
        due.append(
            {
                "key": hashlib.sha256(wait.encode("utf-8", "replace")).hexdigest()[:32],
                "title": "%s has waited %s for you"
                % (s.get("tool") or "Claude", minutes(now - since)),
                "body": clip(s.get("title"), 80),
                # A click opens what the board's Open button opens, by the same two rules.
                "session": session,
                "app": app,
                "url": https(s.get("url")),
            }
        )
    return due


def triage_items(triage):
    items = []
    for entry in (triage or {}).get("needsYou") or []:
        if isinstance(entry, dict) and entry.get("title"):
            url = https(entry.get("url"))
            items.append(
                {
                    "source": str(entry.get("source", "mail")).lower(),
                    "blocking": False,
                    "title": clip(entry["title"], 90),
                    "detail": clip(entry.get("detail"), 160),
                    "action": entry.get("action") if url else None,
                    "url": url,
                    "session": None,
                    "app": None,
                    "canHandOff": None,
                    "mark": UNMARKED,
                    "about": (clip(entry["title"], 90), None),
                }
            )
    return items


def github_item(title, detail, action, url, subject=None, mark=(), hand=None):
    return {
        "source": "github",
        "blocking": False,
        "title": title,
        "detail": detail,
        "action": action,
        "url": url,
        "session": None,
        "app": None,
        # What an agent would be asked to do about it; null when the item is not one pull request.
        "canHandOff": handoff.offer(hand, url),
        "mark": snooze.token(*mark) if mark else UNMARKED,
        "about": (subject, None) if subject else None,
    }


def github_items(gh, group_failing_above):
    if gh.get("disabled") or ("error" in gh and not gh.get("fetchedAt")):
        return []
    items = []
    for pr in gh.get("reviewRequested") or []:
        detail = "Your review was requested in %s." % pr["repo"]
        items.append(
            github_item(
                "Review: " + pr["title"], detail, "Review", pr["url"], pr["title"], hand="review"
            )
        )
    for pr in gh.get("changesRequested") or []:
        detail = "A reviewer asked for changes in %s." % pr["repo"]
        title = "Changes requested: " + pr["title"]
        items.append(github_item(title, detail, "Open", pr["url"], pr["title"], hand="changes"))
    failing = [p for p in gh.get("failing") or [] if not p.get("draft")]
    if len(failing) > group_failing_above:
        # Many red PRs are one problem to look at, not many; the GitHub panel lists them.
        repos = sorted({p["repo"] for p in failing if p.get("repo")})
        title = "Checks are failing on %d of your pull requests" % len(failing)
        detail = "In %s. The GitHub panel lists them." % ", ".join(repos[:3])
        # The one line stands for a set of pull requests, so a different set is a change.
        which = sorted(str(p.get("url")) for p in failing)
        items.append(github_item(title, detail, "Open", FAILING_SEARCH, mark=which))
    else:
        for pr in failing:
            detail = "Your pull request in %s has failing checks." % pr["repo"]
            title = "Checks are failing: " + pr["title"]
            items.append(github_item(title, detail, "Open", pr["url"], pr["title"], hand="checks"))
    return items


def ranked(agents, gh, triage, now, group_failing_above):
    return agent_items(agents, now) + triage_items(triage) + github_items(gh, group_failing_above)


def item_id(*parts):
    """A short name for one item, the same on every collect while the item is the same.

    It is all the page sends when the user asks for a brief, so no text from
    the page ever reaches a command. The detail is never a part: it counts minutes.
    """
    return hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()[:16]


def subjects(agents, gh, triage, now, group_failing_above=2):
    """What each item in the queue is about, for deskboard.last_touched: (text, own session id)."""
    items = ranked(agents, gh, triage, now, group_failing_above)
    return [n["about"] for n in items if n["about"]]


def build_needs_you(agents, gh, triage, now, group_failing_above=2, touched=None):
    """One queue across every source: blocked agents, then triage, then GitHub.

    ``touched`` maps a subject to the past session it last came up in.
    """
    items = ranked(agents, gh, triage, now, group_failing_above)
    # A blocked session is named by the session as well as by what it asks.
    blocked = [s.get("id") for s in agents["waiting"]]
    keys = blocked + [None] * (len(items) - len(blocked))
    seen = set()
    for n, key in zip(items, keys):
        n["lastTouched"] = (touched or {}).get(n.pop("about"))
        # Two sessions can ask the same thing, and a triage can repeat itself.
        name = item_id(n["source"], n["title"], n["url"], key)
        while name in seen:
            name = item_id(name)
        seen.add(name)
        n["id"] = name
    return items


def set_aside(needs, snoozes, now):
    """Split the queue into what is shown and how many items the user has set aside.

    ``snoozes`` is ``{id: {mark, until}}`` from snooze.py. An item is hidden
    while its entry has the same mark and its time, if it has one, is still ahead.
    """
    snoozes = snoozes or {}
    shown = [n for n in needs if not snooze.hides(snoozes.get(n["id"]), n["mark"], now)]
    return shown, len(needs) - len(shown)


def done_key(session):
    """The name of one finish of a session, for the journal: finishing again later is another."""
    finished = session.get("finishedAt")
    stamp = int(finished) if isinstance(finished, (int, float)) and finished == finished else 0
    return snooze.token("done", session.get("id"), stamp)


def handed_off(entry, found, url=None):
    """What the page says about an item's hand-off, or None when its line is not about one.

    ``found`` is what deskboard.handoff knows of the session. While the line says
    the agent has the item, that is shown as it is. Once the line says the
    session finished or ended, or left a result, the line is what counts.

    ``result`` is there for a line that says so: the summary as one line,
    whether a comment was drafted, and the pull request by its short name
    (from ``url``, the item's own link). The words of the result stay in its
    file; the sheet asks for them.
    """
    back = (journal.FINISHED, journal.ENDED, journal.RESULT)
    if not entry or entry["why"] not in ("handed",) + back:
        return None
    known = found or {
        "session": None,
        "app": None,
        "state": "started",
        "what": None,
        "since": entry["at"],
    }
    left = known.get("result") if entry["why"] == journal.RESULT else None
    out = dict(known, result=None)
    if entry["why"] == "handed":
        return out
    if entry["why"] == journal.RESULT and not left:
        # Its line says there was a result, and the file is gone: the session finished, no more is known.
        return dict(out, state=journal.FINISHED, since=entry["at"])
    if left:
        target = handoff.target_of(url)
        out["result"] = {
            "summary": handoff.summary_line(left),
            "comment": bool(left["comment"]),
            "ref": "%s#%d" % (target["repo"], target["number"]) if target else None,
        }
    return dict(out, state=entry["why"], since=entry["at"])


def step_down(needs, day):
    """Split the queue into what still needs the user and what they already acted on.

    ``day`` is what journal_day returned. An item whose line says ``[>]`` is
    in someone else's hands for now: it is drawn under the queue with ``since``,
    the time it went there, and the headline does not count it. Every item says
    in ``handedOff`` what became of its hand-off, when it had one.

    An item whose line the user closed is in neither list: it is done until it
    changes. An item an agent left a result for comes first among what is not
    holding up an agent: reading it is a smaller ask than the item was.
    """
    entries = (day or {}).get("entries") or {}
    handoffs = (day or {}).get("handoffs") or {}
    stay, moving = [], []
    for n in needs:
        entry = entries.get(n["id"])
        if journal.kept(entry, n["mark"]):
            continue
        n = dict(n, handedOff=handed_off(entry, handoffs.get(n["id"]), n.get("url")))
        if journal.away(entry, n["mark"]):
            moving.append(dict(n, since=entry["at"]))
        else:
            stay.append(n)

    def rank(n):
        left = (n["handedOff"] or {}).get("result")
        return 0 if n.get("blocking") else 1 if left else 2

    return sorted(stay, key=rank), moving


def headline(needs, agents):
    """The one sentence at the top of the board."""
    blocking = sum(1 for n in needs if n.get("blocking"))
    count = len(needs)
    if count == 0:
        running = len(agents["running"])
        if running:
            verb = " is" if running == 1 else "s are"
            return "Nothing needs you. %s agent%s working." % (count_word(running), verb)
        return "Nothing needs you right now."
    verb = " needs" if count == 1 else "s need"
    text = "%s thing%s you." % (count_word(count), verb)
    if blocking == 1:
        text += " One is holding up an agent."
    elif blocking > 1:
        text += " %s are holding up agents." % count_word(blocking)
    return text


def visible_panels(config):
    """The panels to draw, in the user's order, minus those whose source is off."""
    panels = list(config["board"]["panels"])
    if not agents_enabled(config) and "agents" in panels:
        panels.remove("agents")
    if not config["sources"]["github"]["enabled"] and "github" in panels:
        panels.remove("github")
    return panels


def assemble(
    agents,
    gh,
    triage,
    now,
    config,
    warnings=(),
    triage_status=None,
    todos=None,
    touched=None,
    note=None,
    note_due=False,
    snoozes=None,
    day=None,
):
    """Pure: source results in, state object out."""
    needs = build_needs_you(
        agents, gh, triage, now, config["sources"]["github"]["group_failing_above"], touched
    )
    if not (day and config["handoff"]["enabled"]):
        # A hand-off is recorded in the journal, so without one there is nothing to offer.
        needs = [dict(n, canHandOff=None) for n in needs]
    everything = needs
    needs, hidden = set_aside(everything, snoozes, now)
    shown = len(needs)
    needs, moving = step_down(needs, day)
    # What the user closed is in neither list, and no longer part of what a headline is about.
    closed = shown - len(needs) - len(moving)
    # A finished session the user looked at has had its turn: it leaves Ready to review.
    looked = (day or {}).get("looked") or ()
    finished = [dict(s, key=done_key(s) if day else None) for s in agents["done"]]
    agents = dict(agents, done=[s for s in finished if s["key"] not in looked])
    # A wait the user set aside or went to answer is not announced either; it is once it comes back.
    # The queue starts with one item per waiting session, in the lane's order.
    shown = {n["id"] for n in needs}
    heard = [s for s, n in zip(agents["waiting"], everything) if n["id"] in shown]
    triage = triage or {}
    repos = {s["repo"] for lane in agents.values() for s in lane if s.get("repo")}
    # The agent may write a headline, but a blocked session always outranks it. So does
    # anything set aside or stepped down: its sentence was written about a list that is no
    # longer the one shown.
    if triage.get("headline") and not agents["waiting"] and not (hidden or moving or closed):
        top = clip(triage["headline"], 120)
    else:
        top = headline(needs, agents)
    return {
        "generatedAt": now,
        "headline": top,
        "needsYou": needs,
        # How many items the user hid from the queue. The headline does not count them.
        "setAside": hidden,
        # What the user acted on and is not theirs to move right now; null while the journal is off.
        "inProgress": moving if day else None,
        "agents": dict(agents, total=sum(len(v) for v in agents.values()), repos=len(repos)),
        "github": gh,
        "today": triage.get("today"),
        # The user's own list. It sits in Today and never counts as needing them.
        "todos": todos,
        "canWait": triage.get("canWait"),
        "leftOut": triage.get("leftOut"),
        # When mail was last read and why the last try failed; null while the agent is off.
        "triage": triage_status,
        # Yesterday's end-of-day note, until the user dismisses it; null otherwise.
        "note": note,
        "sources": {
            "agents": agents_enabled(config),
            "github": not gh.get("disabled") and "error" not in gh,
            "triage": bool(triage),
        },
        "board": {
            "panels": visible_panels(config),
            "theme": config["board"]["theme"],
            "accent": config["board"]["accent"],
            # Paths to the user's own font files; the shell loads them into the page.
            "fonts": {
                "sans": config["board"]["sans_font"] or None,
                "serif": config["board"]["serif_font"] or None,
            },
        },
        # How often the shell runs collect and triage; it reschedules when these change.
        # noteDue asks it to run `deskboard note` once: the time has come and none is written.
        "timers": {
            "refreshSeconds": config["board"]["refresh_seconds"],
            "triageMinutes": config["agent"]["triage_minutes"],
            "noteDue": bool(note_due),
        },
        # Waits the shell should announce, each once; null while board.notify is off.
        "notify": (
            notifications(dict(agents, waiting=heard), now, config["board"]["notify_after_minutes"])
            if config["board"]["notify"]
            else None
        ),
        # One line each on the page: a long parser message or path must not flood it.
        "warnings": [clip(w, WARNING_CHARS) for w in warnings if w],
    }


def journal_day(config, agents, gh, triage, everything, now, support):
    """Bring today's journal up to date with what the sources list; None while it is off."""
    if not config["journal"]["enabled"]:
        return None
    # A source that did not answer says nothing about its items: they are missing, not done.
    reporting = set()
    if agents_enabled(config):
        reporting.add(journal.AGENT)
    if not gh.get("disabled") and not ("error" in gh and not gh.get("fetchedAt")):
        reporting.add(journal.GITHUB)
    if triage:
        reporting.add(journal.TRIAGE)
    # A session can stay in Ready to review this long, so that is how far back a look counts.
    window = max(config["sources"][name]["done_window_hours"] for name in SESSION_SOURCES)
    since = now - window * 3600
    # What became of each hand-off: the journal lets an item back once its session is over.
    found = handoff.states(support, agents, now, config["sources"])
    day = journal.current(
        support, everything, reporting, now, config["journal"], since, handoff.held(found)
    )
    return dict(day, handoffs=found) if day else None


def build_state(config, warnings=(), now=None):
    """Run every source and assemble the state the page renders."""
    now = time.time() if now is None else now
    support = paths.support_dir()
    sources = config["sources"]
    agents = merge_lanes(
        [
            claude_sessions.collect(now, sources["claude_sessions"], support),
            copilot_sessions.collect(now, sources["copilot_sessions"]),
        ]
    )
    gh = github.collect(now, sources["github"], support)
    last = triage_source.read(support)
    triage = triage_source.fresh(last, now, config["agent"]["triage_ttl_hours"])
    # With the agent off nothing reads mail, so there is no age or failure to report.
    status = triage_source.status(last, support) if config["agent"]["enabled"] else None
    todos = todo.collect(now, sources["todo"], support)
    # Where each item last came up in a past session: a cached search, no model.
    about = subjects(agents, gh, triage, now, sources["github"]["group_failing_above"])
    touched = last_touched.lookup(about, now, config, support)
    note = note_source.latest(now, support)
    note_due = note_source.due(now, config["agent"]["note_time"], support)
    # Every item, hidden or not, so the file can drop entries for what changed or went away.
    everything = build_needs_you(agents, gh, triage, now, sources["github"]["group_failing_above"])
    snoozes = snooze.current(support, everything, now)
    day = journal_day(config, agents, gh, triage, everything, now, support)
    return assemble(
        agents,
        gh,
        triage,
        now,
        config,
        warnings,
        status,
        todos,
        touched,
        note,
        note_due,
        snoozes,
        day,
    )
