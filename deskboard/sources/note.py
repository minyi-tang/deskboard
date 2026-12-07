"""Source: the end-of-day notes the agent writes.

``deskboard.agent.note`` leaves one file a day in ``notes/<day>.json``: what
got done, what is still open and what tomorrow starts with. This module says
when the next one is due, reads the last one back for the morning after, and
remembers that it was dismissed. A note is cleaned on the way in and again on
the way out, so a file edited by hand or written by an older version cannot
put anything on the board that ``clean`` would not.
"""

import datetime
import json
import os
import re

from deskboard.text import clip, https

NOTES_DIR = "notes"
DISMISSED_FILE = "dismissed"
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
MAX_ITEMS, MAX_TOMORROW = 12, 3
ITEM_CHARS, SUMMARY_CHARS = 120, 200
MAX_BYTES = 64 * 1024
# A note is for the next morning. Four days lets Friday's survive a long weekend.
SHOW_DAYS = 4


def local(now):
    return datetime.datetime.fromtimestamp(now)


def day_of(now):
    """The local calendar day of ``now``, as ``YYYY-MM-DD``."""
    return local(now).strftime("%Y-%m-%d")


def day_start(now):
    """Epoch seconds of the local midnight before ``now``."""
    return local(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def note_path(support, day):
    return os.path.join(support, NOTES_DIR, day + ".json")


def clean_items(raw):
    items = []
    for entry in raw if isinstance(raw, list) else []:
        if isinstance(entry, str):
            entry = {"text": entry}
        if not isinstance(entry, dict) or not isinstance(entry.get("text"), str):
            continue
        text = clip(entry["text"], ITEM_CHARS)
        if text:
            item = {"text": text}
            if https(entry.get("url")):
                item["url"] = entry["url"]
            items.append(item)
    return items[:MAX_ITEMS]


def clean_lines(raw):
    lines = [clip(line, ITEM_CHARS) for line in raw if isinstance(line, str)]
    return [line for line in lines if line][:MAX_TOMORROW]


def clean(raw):
    """Keep only what the board shows, in the shapes it expects, or None if it is no note."""
    if not isinstance(raw, dict):
        return None
    day, generated = raw.get("day"), raw.get("generatedAt")
    if not isinstance(day, str) or not DAY.match(day):
        return None
    if not isinstance(generated, (int, float)) or isinstance(generated, bool):
        return None
    tomorrow = raw.get("tomorrow")
    summary = raw.get("summary")
    return {
        "day": day,
        "generatedAt": float(generated),
        "summary": clip(summary, SUMMARY_CHARS) if isinstance(summary, str) else "",
        "done": clean_items(raw.get("done")),
        "open": clean_items(raw.get("open")),
        "tomorrow": clean_lines(tomorrow if isinstance(tomorrow, list) else []),
        # Who chose the words: "agent" when Pi did, "board" when Python did.
        "wording": "agent" if raw.get("wording") == "agent" else "board",
    }


def read(support, day):
    """The cleaned note of one day, or None."""
    try:
        with open(note_path(support, day), "rb") as f:
            raw = json.loads(f.read(MAX_BYTES).decode("utf-8"))
    except (OSError, ValueError):
        return None
    note = clean(raw)
    # The file's name is what was asked for; a note that claims another day is not it.
    return note if note and note["day"] == day else None


def days(support):
    """Every day that has a note file, oldest first."""
    try:
        names = os.listdir(os.path.join(support, NOTES_DIR))
    except OSError:
        return []
    return sorted(n[:-5] for n in names if n.endswith(".json") and DAY.match(n[:-5]))


def dismissed(support):
    """The last day whose note the user dismissed, or ""."""
    try:
        with open(os.path.join(support, NOTES_DIR, DISMISSED_FILE)) as f:
            day = f.read(32).strip()
    except (OSError, ValueError):
        return ""
    return day if DAY.match(day) else ""


def latest(now, support):
    """The note the board shows: the newest from before today, unless dismissed or too old."""
    today = day_of(now)
    oldest = day_of(day_start(now) - (SHOW_DAYS - 1) * 86400 - 43200)
    hidden = dismissed(support)
    for day in reversed(days(support)):
        if day >= today:
            continue
        if day < oldest or day <= hidden:
            return None
        note = read(support, day)
        if note:
            return note
    return None


def dismiss(now, support):
    """Hide the note the board is showing. Returns its day, or None when there is none."""
    note = latest(now, support)
    if not note:
        return None
    with open(os.path.join(support, NOTES_DIR, DISMISSED_FILE), "w") as f:
        f.write(note["day"] + "\n")
    return note["day"]


def due(now, note_time, support):
    """Whether today's note should be written now: the time has come and there is none yet.

    ``note_time`` is local ``HH:MM``; anything else, such as "", means never.
    """
    match = TIME.match(note_time or "")
    if not match:
        return False
    at = local(now)
    if (at.hour, at.minute) < (int(match.group(1)), int(match.group(2))):
        return False
    return not os.path.exists(note_path(support, day_of(now)))
