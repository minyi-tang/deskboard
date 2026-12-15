"""What became of each Needs you item: one plain file per day, ``journal/<day>.md``.

The board works out Needs you afresh on every collect. This file is its memory
of what the user did about an item. Every item has one line, in the checkbox
form ``todo.md`` uses::

    - [ ] Reply on the contract draft
    - [>] Checks are failing: Cache the price lookup (10:40, you opened it)
    - [x] Which database? (11:05, no longer listed)

``[ ]`` needs the user, ``[>]`` is in someone else's hands for now, ``[x]`` is
done: its source no longer lists it, or the user closed it. A line ends in a
comment the board reads: the item's id and mark, when the
line last changed, where the item comes from and why it changed. The words in
front of it are for people; the board takes from them only the title of an item
its source no longer lists.

``settle`` is the whole rule, and it is pure. ``current`` applies it on a
collect and never raises: a folder that cannot be read or written leaves the
board as it is without the file. The folder is a git repository of its own, so
every change has a history. Deskboard commits there and does nothing else with
git: it adds no remote and never pushes.
"""

import contextlib
import datetime
import fcntl
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

from deskboard.snooze import is_token, token
from deskboard.text import clip

FOLDER = "journal"
LOCK_FILE = "journal.lock"
OPEN, AWAY, DONE = " ", ">", "x"
# Where a line comes from. A finished session the user looked at is a line too.
AGENT, GITHUB, TRIAGE, SESSION = "agent", "github", "triage", "session"
KINDS = (AGENT, GITHUB, TRIAGE, SESSION)
# Why a line last changed, and the words a person reads for it.
WHY = {
    "new": "",
    "opened": "you opened it",
    "waiting": "still waiting",
    "changed": "it changed",
    "again": "listed again",
    "gone": "no longer listed",
    "looked": "you looked at it",
    "handed": "handed to an agent",
    "finished": "the agent finished",
    "ended": "the agent's session ended",
    "result": "the agent left a result",
    "closed": "you closed the agent's result",
    "posted": "you posted the agent's comment",
}
# The first word of a commit for each of them.
VERBS = {
    "new": "New",
    "opened": "Opened",
    "waiting": "Back",
    "changed": "Back",
    "again": "Back",
    "gone": "Done",
    "looked": "Looked at",
    "handed": "Handed off",
    "finished": "Back",
    "ended": "Back",
    "result": "Back",
    "closed": "Closed",
    "posted": "Posted",
}
# What became of a hand-off, as deskboard.handoff tells it: the agent still has the item, or
# it finished, or its session ended before that, or it is over and left a result to read.
WORKING, FINISHED, ENDED, RESULT = "working", "finished", "ended", "result"
# Why a line is done by the user's own hand. Such a line stays done while its source lists
# the item unchanged; a line that is done for any other reason is back when it is listed.
KEPT = ("closed", "posted")
# The mark of a line with nothing about it that could change.
UNMARKED = token()
TITLE_CHARS = 160
# A day's file holds at most this many lines of the board's, and is read up to this size,
# which is more than that many of the longest lines take.
MAX_ENTRIES = 400
MAX_BYTES = 512 * 1024
# A day's open lines start from the last file, unless that one is older than this. A line
# whose source has said nothing for as long is not carried into another day either.
CARRY_DAYS = 7
GIT_SECONDS = 5
GIT_NAME, GIT_EMAIL = "Deskboard", "deskboard@localhost"

DAY = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
HEAD = re.compile(r"\s*[-*+] \[([ >xX])\] ")
TAIL = re.compile(r"\s*<!-- ([0-9a-f]{16}) ([0-9a-f]{16}) (\d{1,11}) ([a-z]+) ([a-z]+) -->\s*\Z")
# The words after a title, by why: "(10:40, you opened it)", or "(Jan 14 10:40, ...)" from another day.
# Read by their shape and not by the time in them: the clock's time zone may have changed since.
SUFFIX = {
    why: re.compile(r" \((?:\S+ \d{1,2} )?\d{2}:\d{2}, %s\)\Z" % re.escape(words))
    for why, words in WHY.items()
    if words
}


def day_of(now):
    """The local day ``now`` falls on, as the file is named."""
    return datetime.datetime.fromtimestamp(now).strftime("%Y-%m-%d")


def folder_of(support):
    return os.path.join(support, FOLDER)


def path_of(support, day):
    return os.path.join(folder_of(support), day + ".md")


def tidy(title):
    """A title as one line of printable text."""
    text = "".join(ch if ch.isprintable() else " " for ch in str(title or ""))
    return clip(" ".join(text.split()), TITLE_CHARS)


def kind_of(item):
    """Which source an item of the board comes from."""
    source = item.get("source")
    return source if source in (AGENT, GITHUB) else TRIAGE


def stamp(at, day):
    """When a line changed, as a person reads it: the time, and the date when it was another day."""
    local = datetime.datetime.fromtimestamp(at)
    clock = local.strftime("%H:%M")
    if local.strftime("%Y-%m-%d") == day:
        return clock
    return "%s %d %s" % (local.strftime("%b"), local.day, clock)


def suffix(entry, day):
    """The words after a title: when the line changed and why. Empty for a line that never did."""
    words = WHY.get(entry["why"])
    return " (%s, %s)" % (stamp(entry["at"], day), words) if words else ""


def line_of(entry, day):
    fields = (entry["id"], entry["mark"], entry["at"], entry["kind"], entry["why"])
    return "- [%s] %s%s <!-- %s %s %d %s %s -->" % (
        (entry["state"], entry["title"], suffix(entry, day)) + fields
    )


def parse_line(text):
    """One line as an entry, or None for a line that is not the board's."""
    head = HEAD.match(text)
    # The comment is looked for after the checkbox, so a line with no title still has both.
    tail = TAIL.search(text, head.end()) if head else None
    if not tail:
        return None
    item_id, mark, at, kind, why = tail.groups()
    if kind not in KINDS or why not in WHY:
        return None
    entry = {
        "id": item_id,
        "state": head.group(1).lower(),
        "mark": mark,
        "at": int(at),
        "kind": kind,
        "why": why,
    }
    body = text[head.end() : tail.start()]
    # The words about when and why are written again from the fields above: they are not the title.
    if why in SUFFIX:
        body = SUFFIX[why].sub("", body, count=1)
    entry["title"] = tidy(body)
    return entry


def parse(text):
    """The entries of one file, by id, in the file's order. A line that cannot be read is skipped."""
    entries = {}
    for raw in text.splitlines():
        entry = parse_line(raw)
        if entry:
            entries[entry["id"]] = entry
            if len(entries) == MAX_ENTRIES:
                break
    return entries


def fit(entries):
    """At most MAX_ENTRIES of ``entries``, so a file always reads back as it was written.

    Done lines go first, oldest first: they are history, and the folder's git
    log has them. Past that the newest lines go, which leaves a full file as it
    was read, so a day that long is not written again on every collect.
    """
    extra = len(entries) - MAX_ENTRIES
    if extra <= 0:
        return entries
    drop = set([key for key, entry in entries.items() if entry["state"] == DONE][:extra])
    kept = [(key, entry) for key, entry in entries.items() if key not in drop]
    return dict(kept[:MAX_ENTRIES])


def lasting(entries, items, now):
    """The carried lines a new day starts with: those still listed, or changed in the last week.

    A line whose source stopped answering is kept as it is, because it is only
    missing. But a source that is switched off for good would leave its lines in
    every day's file for ever.
    """
    listed = {item.get("id") for item in items}
    oldest = now - CARRY_DAYS * 86400
    return {key: e for key, e in entries.items() if key in listed or e["at"] >= oldest}


def render(day, entries):
    return "# %s\n\n%s" % (day, "".join(line_of(e, day) + "\n" for e in entries.values()))


def read(support, day):
    """One day's entries. A file that is missing or cannot be read has none."""
    try:
        with open(path_of(support, day), "rb") as f:
            text = f.read(MAX_BYTES).decode("utf-8", "replace")
    except OSError:
        return {}
    return parse(text)


def write(support, day, entries):
    folder = folder_of(support)
    # The lines hold titles, which can be mail subjects: the user's only.
    os.makedirs(folder, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".day-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(render(day, entries))
        os.replace(tmp, path_of(support, day))
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def days(support):
    """The days that have a file, oldest first."""
    try:
        names = os.listdir(folder_of(support))
    except OSError:
        return []
    return sorted(n[:-3] for n in names if n.endswith(".md") and DAY.match(n[:-3]))


def start(support, now):
    """Today's entries, and whether today has no file yet.

    A new day starts from the lines the last file left open, so nothing that
    was waiting or handed off yesterday is forgotten overnight.
    """
    day = day_of(now)
    if os.path.exists(path_of(support, day)):
        return day, read(support, day), False
    oldest = day_of(now - CARRY_DAYS * 86400)
    earlier = [d for d in days(support) if oldest <= d < day]
    carried = {}
    for key, entry in (read(support, earlier[-1]) if earlier else {}).items():
        # What the user closed is carried too: without its line the item would be new tomorrow.
        if (entry["state"] != DONE or entry["why"] in KEPT) and entry["kind"] != SESSION:
            carried[key] = entry
    return day, carried, True


def looked_at(support, now, since):
    """The finished sessions the user looked at, from ``since`` on, by their key."""
    first, last = day_of(min(since, now)), day_of(now)
    keys = set()
    for day in days(support):
        if first <= day <= last:
            for key, entry in read(support, day).items():
                if entry["kind"] == SESSION and entry["state"] == DONE:
                    keys.add(key)
    return keys


def away(entry, mark):
    """Whether ``entry`` keeps an item whose mark is now ``mark`` out of Needs you."""
    return bool(entry) and entry["state"] == AWAY and entry["mark"] == mark


def kept(entry, mark):
    """Whether the user closed the item of ``entry``, and nothing about it changed since."""
    return bool(entry) and entry["state"] == DONE and entry["why"] in KEPT and entry["mark"] == mark


def settle(entries, items, reporting, now, back_after, held=None):
    """Pure: the day's entries after one look at what the sources list, and what changed.

    ``items`` is every Needs you item, set aside or not. ``reporting`` names the
    kinds of source that answered this time: an item that is missing from a
    source that did not answer is only missing, not done. ``back_after`` is how
    long, in seconds, an item the user opened stays out of Needs you while its
    source still lists it. ``held`` says what became of each item handed to an
    agent: while the agent works the item stays out, however long that takes,
    and it comes back when the session finished or ended, with the result it
    left when there is one. A handed-off item that ``held`` does not name is
    waited for like one the user opened. A line the user closed stays done
    until its item changes, or leaves its source's list. The changes are
    ``(why, title)`` pairs, for the history.
    """
    now = int(now)
    held = held or {}
    listed = {item["id"]: item for item in items}
    out, changes = {}, []

    def moved(entry, state, why, mark=None):
        changes.append((why, entry["title"]))
        return dict(entry, state=state, at=now, why=why, mark=mark or entry["mark"])

    for key, entry in entries.items():
        item = listed.get(key)
        if entry["kind"] == SESSION:
            pass
        elif item is None:
            # A line the user closed says "gone" too: listed again later, the item is back.
            if (entry["state"] != DONE or entry["why"] in KEPT) and entry["kind"] in reporting:
                entry = moved(entry, DONE, "gone")
        elif kept(entry, item["mark"]):
            pass
        elif entry["state"] == DONE:
            why = "changed" if entry["why"] in KEPT else "again"
            entry = moved(entry, OPEN, why, item["mark"])
        elif entry["state"] == AWAY and entry["why"] == "handed" and held.get(key) == WORKING:
            # The agent has it. What changes meanwhile is the agent's to see, not a reason to return.
            if entry["mark"] != item["mark"]:
                entry = dict(entry, mark=item["mark"])
        elif (
            entry["state"] == AWAY
            and entry["why"] == "handed"
            and held.get(key) in (FINISHED, ENDED, RESULT)
        ):
            entry = moved(entry, OPEN, held[key], item["mark"])
        elif (
            entry["state"] == OPEN and entry["why"] in (FINISHED, ENDED) and held.get(key) == RESULT
        ):
            # The result was written after the item came back: its line says so from now on.
            entry = moved(entry, OPEN, RESULT, item["mark"])
        elif entry["state"] == AWAY and entry["mark"] != item["mark"]:
            entry = moved(entry, OPEN, "changed", item["mark"])
        elif entry["state"] == AWAY and now - entry["at"] >= back_after:
            entry = moved(entry, OPEN, "waiting")
        elif entry["mark"] != item["mark"]:
            entry = dict(entry, mark=item["mark"])
        out[key] = entry
    for key, item in listed.items():
        if key not in out and is_token(key) and is_token(item.get("mark")):
            out[key] = {
                "id": key,
                "state": OPEN,
                "title": tidy(item.get("title")),
                "mark": item["mark"],
                "at": now,
                "kind": kind_of(item),
                "why": "new",
            }
            changes.append(("new", out[key]["title"]))
    return out, changes


def message(day, changes, carried=0):
    """The commit for a set of changes: the first as the subject, all of them below it."""
    lines = ["%s: %s" % (VERBS[why], title) for why, title in changes]
    if carried:
        lines.insert(0, "Start %s with %d left open" % (day, carried))
    if not lines:
        return "Update %s" % day
    subject = clip(lines[0], 72)
    if len(lines) > 1:
        subject = "%s, and %d more" % (clip(lines[0], 60), len(lines) - 1)
    return subject + "\n" + "".join("\n" + line for line in lines)


@contextlib.contextmanager
def locked(support, wait):
    """Hold the journal's lock for up to ``wait`` seconds of trying; yields whether it is held.

    A collect and a click each read the day's file, change it and write it back.
    The lock keeps one from writing over what the other just wrote.
    """
    try:
        os.makedirs(support, exist_ok=True)
        fd = os.open(os.path.join(support, LOCK_FILE), os.O_CREAT | os.O_RDWR, 0o600)
    except OSError:
        yield False
        return
    try:
        held, deadline = False, time.monotonic() + wait
        while not held:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                held = True
            except OSError:
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.05)
        yield held
    finally:
        # Closing the file gives the lock back.
        os.close(fd)


def git_binary():
    """The git to commit with, or None.

    On a Mac with no developer tools, /usr/bin/git is a stub that opens a dialog
    offering to install them. A collect must never do that, so the stub is only
    used once the tools are there.
    """
    places = ["/opt/homebrew/bin", "/usr/local/bin", os.environ.get("PATH", ""), "/usr/bin"]
    found = shutil.which("git", path=os.pathsep.join(p for p in places if p))
    if not found:
        return None
    if sys.platform == "darwin" and os.path.realpath(found) == "/usr/bin/git":
        tools = "/Library/Developer/CommandLineTools/usr/bin/git"
        xcode = "/Applications/Xcode.app/Contents/Developer/usr/bin/git"
        if not (os.path.exists(tools) or os.path.exists(xcode)):
            return None
    return found


def run_git(binary, folder, args, text=None, runner=subprocess.run):
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": os.environ.get("HOME", ""),
        # The user's own git settings stay out of this folder: no signing, no
        # hooks, and no name or address from their global config.
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }
    command = [binary, "-C", folder, "-c", "core.hooksPath=" + os.devnull]
    command += ["-c", "commit.gpgsign=false"] + list(args)
    return runner(
        command,
        input=text,
        capture_output=True,
        text=True,
        timeout=GIT_SECONDS,
        env=env,
        check=True,
    )


def commit(support, text, runner=subprocess.run, binary=None):
    """Record the folder as it is now, as one commit. Never raises; True when one was made.

    The message goes in on standard input: it holds titles, and nothing a
    source wrote is ever an argument.
    """
    folder = folder_of(support)
    try:
        binary = binary or git_binary()
        if not binary or not os.path.isdir(folder):
            return False
        if not os.path.isdir(os.path.join(folder, ".git")):
            run_git(binary, folder, ["init", "-q"], runner=runner)
            # Its own identity, kept in the folder, so no address of the user's ends up in it.
            run_git(binary, folder, ["config", "user.name", GIT_NAME], runner=runner)
            run_git(binary, folder, ["config", "user.email", GIT_EMAIL], runner=runner)
        run_git(binary, folder, ["add", "-A", "--", "."], runner=runner)
        run_git(binary, folder, ["commit", "-q", "-F", "-"], text=text, runner=runner)
        return True
    except (OSError, subprocess.SubprocessError):
        # Nothing to commit, a git that is too old, a folder git cannot use: the file is still there.
        return False


def current(support, items, reporting, now, settings, since=None, held=None):
    """What a collect needs from the journal, with today's file brought up to date.

    Returns ``{"entries": {id: entry}, "looked": {key, ...}}``, or None when the
    folder cannot be used: the board then draws as it does without a journal.
    Never raises.
    """
    try:
        with locked(support, wait=1.0) as mine:
            day, before, fresh = start(support, now)
            if fresh:
                before = lasting(before, items, now)
            back_after = settings["back_after_minutes"] * 60
            after, changes = settle(before, items, reporting, now, back_after, held)
            after = fit(after)
            # Without the lock a click is writing: this collect only reads, and the next one writes.
            if mine and (after != before or (fresh and after)):
                write(support, day, after)
                if settings["git"]:
                    commit(support, message(day, changes, len(before) if fresh else 0))
            since = now if since is None else since
            return {"entries": after, "looked": looked_at(support, now, since)}
    except Exception:  # noqa: BLE001 - a collect draws the board whatever happens to this folder
        return None


def opened(support, item_id, mark, now, git=True):
    """The user used an item's own button: its line becomes ``[>]``.

    Raises ValueError for anything the board never hands out. Returns False when
    today's file has no such line to change: the item left, or changed since the
    page drew it.
    """
    if not (is_token(item_id) and is_token(mark)):
        raise ValueError("not an item of the board")
    with locked(support, wait=3.0):
        day, entries, _ = start(support, now)
        entry = entries.get(item_id)
        if not entry or entry["kind"] == SESSION or entry["state"] == DONE:
            return False
        if entry["mark"] != mark:
            return False
        if entry["state"] == AWAY and entry["why"] == "handed":
            # Looking at what an agent is doing does not take the item back from it.
            return False
        if entry["why"] == RESULT:
            # Nor does opening the pull request answer what the agent left: that is closed.
            return False
        entries[item_id] = dict(entry, state=AWAY, at=int(now), why="opened")
        write(support, day, fit(entries))
        if git:
            commit(support, message(day, [("opened", entry["title"])]))
    return True


def handed(support, item_id, mark, title, kind, now, git=True):
    """The user handed an item to an agent: its line becomes ``[>]`` and says so.

    The agent has already been started when this is called, so the line is
    written whatever the file held: one that is missing is made. Raises
    ValueError for anything the board never hands out.
    """
    if not (is_token(item_id) and is_token(mark)) or kind not in (AGENT, GITHUB, TRIAGE):
        raise ValueError("not an item of the board")
    with locked(support, wait=3.0):
        day, entries, _ = start(support, now)
        entries[item_id] = {
            "id": item_id,
            "state": AWAY,
            "title": tidy(title),
            "mark": mark,
            "at": int(now),
            "kind": kind,
            "why": "handed",
        }
        write(support, day, fit(entries))
        if git:
            commit(support, message(day, [("handed", entries[item_id]["title"])]))
    return True


def closed(support, item_id, mark, now, git=True, why="closed"):
    """The user read what an agent left for an item and closed it: its line becomes ``[x]``.

    ``why`` is ``closed``, or ``posted`` when they posted the comment it
    drafted. Only a line that says the agent left a result can be closed.
    Raises ValueError for anything the board never hands out. Returns False
    when today's file has no such line: the item left, or changed since the
    page drew it.
    """
    if not (is_token(item_id) and is_token(mark)) or why not in KEPT:
        raise ValueError("not an item of the board")
    with locked(support, wait=3.0):
        day, entries, _ = start(support, now)
        entry = entries.get(item_id)
        if not entry or entry["state"] != OPEN or entry["why"] != RESULT or entry["mark"] != mark:
            return False
        entries[item_id] = dict(entry, state=DONE, at=int(now), why=why)
        write(support, day, fit(entries))
        if git:
            commit(support, message(day, [(why, entry["title"])]))
    return True


def looked(support, key, title, now, git=True):
    """The user opened a finished session: it gets a line, and leaves Ready to review.

    ``key`` names that one finish of the session. Raises ValueError when it is
    not of the shape the board hands out.
    """
    if not is_token(key):
        raise ValueError("not a session of the board")
    with locked(support, wait=3.0):
        day, entries, _ = start(support, now)
        entries[key] = {
            "id": key,
            "state": DONE,
            "title": tidy(title),
            "mark": UNMARKED,
            "at": int(now),
            "kind": SESSION,
            "why": "looked",
        }
        write(support, day, fit(entries))
        if git:
            commit(support, message(day, [("looked", entries[key]["title"])]))
    return True


def text_of(support, now):
    """Today's file as it is on disk, or "" when nothing is written yet."""
    try:
        with open(path_of(support, day_of(now)), "rb") as f:
            return f.read(MAX_BYTES).decode("utf-8", "replace")
    except OSError:
        return ""
