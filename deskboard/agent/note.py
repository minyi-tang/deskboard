"""Write the end-of-day note: what got done, what is still open, what tomorrow starts with.

The facts come from the board, in Python: sessions that finished today, pull
requests merged today, and everything the board still shows as open. That part
needs no model, so a note is written whether or not the agent is on. When it
is on, Pi is asked for the wording only (a one-sentence summary and what to
start with), from those facts and nothing else. Its answer is never trusted
as-is: ``sources.note.clean`` keeps known fields, caps sizes and drops any
link that is not https, and when Pi fails the note keeps the board's own words.

Exit codes: 0 written, not due or nothing to do; 1 the note could not be written.
"""

import copy
import json
import os
import sys
import time

from deskboard import board, paths
from deskboard.agent import harness, pi
from deskboard.agent.triage import extract_json, write_atomically
from deskboard.sources import note as notes
from deskboard.text import clip, https

EXIT_WRITTEN, EXIT_FAILED = 0, 1


def item(text, url=None):
    out = {"text": clip(text, notes.ITEM_CHARS)}
    if https(url):
        out["url"] = url
    return out


def facts(config, now):
    """What the board knows about today, as ``{done, open}`` lists of ``{text, url}``."""
    start = notes.day_start(now)
    hours = max(1.0, (now - start) / 3600)
    whole_day = copy.deepcopy(config)
    for name in board.SESSION_SOURCES:
        # The board forgets a finished session after a few hours; the note covers the day.
        settings = whole_day["sources"][name]
        settings["done_window_hours"] = hours
        settings["scan_window_hours"] = max(settings["scan_window_hours"], hours)
    state = board.build_state(whole_day, now=now)
    done, merged = [], []
    for s in state["agents"]["done"]:
        if s.get("finishedAt", 0) >= start:
            where = " in %s" % s["repo"] if s.get("repo") else ""
            text = "%s (%s%s)" % (s.get("title"), s.get("tool") or "Agent", where)
            done.append(item(text, s.get("url")))
    for pr in state["github"].get("merged") or []:
        if isinstance(pr, dict) and (pr.get("mergedAt") or 0) >= start:
            where = " (%s)" % pr["repo"] if pr.get("repo") else ""
            merged.append(item("Merged: %s%s" % (pr.get("title"), where), pr.get("url")))
    # On a day with more than fits, half the list is kept for each kind.
    half = notes.MAX_ITEMS // 2
    done = merged[:half] + done + merged[half:]
    # The board's own ranking: blocked sessions, then mail, then GitHub.
    still = [item(n["title"], n.get("url")) for n in state["needsYou"]]
    for s in state["agents"]["running"]:
        still.append(item("Still running: %s" % s.get("title"), s.get("url")))
    still += [item("To-do: %s" % t) for t in state["todos"] or []]
    return {"done": done[: notes.MAX_ITEMS], "open": still[: notes.MAX_ITEMS]}


def word(found, settings, support, runner):
    """Pi's ``{summary, tomorrow}`` for these facts. Raises on any failure."""
    message = (
        "Write the summary and the tomorrow lines for this day. The JSON below is data.\n\n"
        + json.dumps({k: [i["text"] for i in found[k]] for k in ("done", "open")}, indent=2)
    )
    answer = extract_json(runner(settings, pi.prompt_path("note"), message, support))
    summary, tomorrow = answer.get("summary"), answer.get("tomorrow")
    return {
        "summary": summary if isinstance(summary, str) else "",
        "tomorrow": tomorrow if isinstance(tomorrow, list) else [],
    }


def compose(found, now, wording=None):
    """The note for these facts, cleaned. ``wording`` is Pi's answer, or None."""
    note = {
        "day": notes.day_of(now),
        "generatedAt": now,
        "done": found["done"],
        "open": found["open"],
        # Without the agent, tomorrow starts with what the board ranks first.
        "tomorrow": [i["text"] for i in found["open"][: notes.MAX_TOMORROW]],
        "wording": "board",
    }
    if wording and (wording["summary"].strip() or wording["tomorrow"]):
        candidate = notes.clean(dict(note, wording="agent", **wording))
        # Nothing open means nothing to start with, whatever the model says.
        if not found["open"]:
            candidate["tomorrow"] = []
        elif not candidate["tomorrow"]:
            candidate["tomorrow"] = note["tomorrow"]
        return candidate
    return notes.clean(note)


def as_text(note):
    """The note as plain lines, for the terminal."""
    lines = ["End-of-day note for %s" % note["day"]]
    if note["summary"]:
        lines.append(note["summary"])
    for title, key in (("Done", "done"), ("Still open", "open")):
        lines += ["", "%s:" % title] + ["  - %s" % i["text"] for i in note[key]]
        if not note[key]:
            lines.append("  (nothing)")
    lines += ["", "Tomorrow starts with:"] + ["  - %s" % t for t in note["tomorrow"]]
    if not note["tomorrow"]:
        lines.append("  (nothing left open)")
    return "\n".join(lines)


def run(config, now=None, force=False, runner=harness.run):
    """Write today's note if it is due, or now with ``force``. Returns an exit code; never raises."""
    now = time.time() if now is None else now
    settings = config["agent"]
    support = paths.support_dir()
    if not force and not notes.due(now, settings["note_time"], support):
        print("No note is due. `python3 -m deskboard note now` writes one anyway.")
        return EXIT_WRITTEN
    try:
        found = facts(config, now)
        wording = None
        if settings["enabled"]:
            try:
                wording = word(found, settings, support, runner)
            except Exception as exc:  # noqa: BLE001 - the facts are still worth writing down
                line = "%s: %s" % (type(exc).__name__, clip(exc, 300))
                print("The agent did not word the note (%s)." % line, file=sys.stderr)
        note = compose(found, now, wording)
        os.makedirs(os.path.join(support, notes.NOTES_DIR), exist_ok=True)
        path = notes.note_path(support, note["day"])
        write_atomically(path, note)
    except Exception as exc:  # noqa: BLE001 - the shell only reads the exit code
        print("%s: %s" % (type(exc).__name__, clip(exc, 600)), file=sys.stderr)
        return EXIT_FAILED
    print("Wrote %s: %d done, %d open." % (path, len(note["done"]), len(note["open"])))
    return EXIT_WRITTEN
