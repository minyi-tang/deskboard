"""Things in Needs you that the user set aside: ``snoozed.json`` in the support folder.

An entry hides one item, named by its ``id``, for as long as the item's
``mark`` stays what it was when the user set it aside, and until ``until``
when that is a time. ``board.set_aside`` applies the entries; this module only
keeps the file. Nothing here raises on a bad file: a file that cannot be read
hides nothing.
"""

import datetime
import hashlib
import json
import os
import re
import tempfile

SNOOZE_FILE = "snoozed.json"
VERSION = 1
# "dismiss" hides an item until it changes; the others also end at a time.
CHOICES = ("hour", "tomorrow", "dismiss")
TOKEN = re.compile(r"[0-9a-f]{16}\Z")
HOUR = 3600
# "Tomorrow" means the next working morning, which before 04:00 is still today's.
MORNING_HOUR = 8
NIGHT_ENDS_HOUR = 4
# An item can be missing for a while without being over: mail is not read while
# the Mac sleeps, and GitHub can be unreachable. Only after this long is it forgotten.
GONE_AFTER = 7 * 86400
# How often an entry's "seen" time is refreshed, so that a collect rarely writes.
SEEN_EVERY = 86400
MAX_ENTRIES = 200
MAX_BYTES = 256 * 1024


def token(*parts):
    """A short stable name for ``parts``: what ids and marks are made of."""
    joined = "\x00".join(str(p) for p in parts)
    return hashlib.sha256(joined.encode("utf-8", "replace")).hexdigest()[:16]


def is_token(value):
    return isinstance(value, str) and bool(TOKEN.match(value))


def until_for(choice, now):
    """When a snooze made at ``now`` ends, in epoch seconds; None for "until it changes"."""
    if choice == "hour":
        return now + HOUR
    if choice == "tomorrow":
        local = datetime.datetime.fromtimestamp(now)
        day = local.date()
        if local.hour >= NIGHT_ENDS_HOUR:
            day += datetime.timedelta(days=1)
        return datetime.datetime.combine(day, datetime.time(MORNING_HOUR)).timestamp()
    return None


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value


def read(support):
    """The entries on file as ``{id: {mark, until, seen}}``. Anything malformed is left out."""
    try:
        with open(os.path.join(support, SNOOZE_FILE), "rb") as f:
            data = json.loads(f.read(MAX_BYTES).decode("utf-8"))
    except (OSError, ValueError):
        return {}
    items = data.get("items") if isinstance(data, dict) else None
    entries = {}
    for key, entry in (items if isinstance(items, dict) else {}).items():
        if not (is_token(key) and isinstance(entry, dict) and is_token(entry.get("mark"))):
            continue
        until, seen = entry.get("until"), entry.get("seen")
        if not ((until is None or number(until)) and number(seen)):
            continue
        entries[key] = {"mark": entry["mark"], "until": until, "seen": seen}
    return entries


def write(support, entries):
    os.makedirs(support, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=support, suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump({"version": VERSION, "items": entries}, f, indent=2, sort_keys=True)
        os.replace(tmp, os.path.join(support, SNOOZE_FILE))
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def hides(entry, mark, now):
    """Whether ``entry`` still hides an item whose mark is now ``mark``."""
    if not entry or entry["mark"] != mark:
        return False
    return entry["until"] is None or now < entry["until"]


def prune(entries, items, now):
    """Pure: the entries still worth keeping, given the items the sources returned.

    An entry goes when its time has come, when its item changed (so that
    changing back later does not hide it again), or when its item has been
    gone for GONE_AFTER. Without this the file would only ever grow.
    """
    marks = {}
    for item in items:
        marks.setdefault(item.get("id"), set()).add(item.get("mark"))
    kept = {}
    for key, entry in entries.items():
        if entry["until"] is not None and entry["until"] <= now:
            continue
        if key in marks:
            if entry["mark"] not in marks[key]:
                continue
            if now - entry["seen"] >= SEEN_EVERY:
                entry = dict(entry, seen=now)
        elif now - entry["seen"] > GONE_AFTER:
            continue
        kept[key] = entry
    if len(kept) > MAX_ENTRIES:
        newest = sorted(kept, key=lambda k: -kept[k]["seen"])[:MAX_ENTRIES]
        kept = {key: kept[key] for key in newest}
    return kept


def current(support, items, now):
    """The entries to apply to ``items``, with the file tidied on the way. Never raises."""
    entries = read(support)
    kept = prune(entries, items, now)
    if kept != entries:
        try:
            write(support, kept)
        except OSError:
            pass
    return kept


def add(support, item_id, mark, choice, now):
    """Set one item aside. Raises ValueError for anything that is not what the board hands out."""
    if not (is_token(item_id) and is_token(mark)) or choice not in CHOICES:
        raise ValueError("not an item of the board")
    entries = read(support)
    entries[item_id] = {"mark": mark, "until": until_for(choice, now), "seen": now}
    write(support, prune(entries, [], now))


def clear(support):
    """Bring everything back."""
    try:
        os.remove(os.path.join(support, SNOOZE_FILE))
    except FileNotFoundError:
        pass
