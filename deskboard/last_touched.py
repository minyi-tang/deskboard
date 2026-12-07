"""Last touched: where a Needs you item last came up in a past session.

For most items the most useful background is the session they were last worked
on in. This module answers that for the board with no model: it takes the key
words of an item's subject, asks the recall index (deskboard.recall_index) for
the messages that hold most of them close together, and names the most recent
session with such a message.

Three rules keep the line honest:

- A weak match shows nothing. One key word, or key words scattered over a long
  session or a long answer, are not a reason to name it.
- A session is never the match for itself: a waiting session's own log is left
  out of the search for its item.
- Collecting stays fast. Answers are kept in ``last-touched.json`` by item, the
  searches of one collect share a time budget, and without the index nothing
  is searched at all: reading every log is too slow for a collect.
"""

import hashlib
import json
import math
import os
import re
import tempfile
import time

from deskboard import recall, recall_index
from deskboard.sources.claude_sessions import repo_of
from deskboard.text import clip

CACHE_FILE = "last-touched.json"
# Raise this when what an entry holds, or the matching rule, changes: older answers are dropped.
VERSION = 2
# How long an answer stands before the item is searched again. A session that
# touches the item later shows up within this time.
TTL_SECONDS = 600.0
# Most time one collect may spend searching. What is left over is answered by
# the next collects, 20 seconds apart, and until then shows its last answer.
BUDGET_SECONDS = 0.4
# One word says too little about a subject to name a session for it.
MIN_WORDS = 2
MAX_WORDS = 6
# The share of the key words one message must hold; with three or fewer, all of them.
TOGETHER = 0.75
# The words must also stand close together, within this many characters: a long
# answer mentions many things, and words from its two ends are not one subject.
SPAN_CHARS = 240
TITLE_CHARS = 64
# A run of non-ASCII characters longer than this is a phrase, not a word.
CJK_RUN = 3
# A term split into its ASCII and non-ASCII runs.
MIXED = re.compile(r"[\x00-\x7f]+|[^\x00-\x7f]+")

# Words that say nothing about a subject: grammar, and the verbs every pull request title has.
STOPWORDS = frozenset(
    """
    about add added adds after all also and any are back been before but can change changed
    changes could did does doing done each fix fixed fixes for from get had has have her him
    his how into its
    just let make makes more need needs new not now off one our out over please remove removed
    removes should some than that the their them then there these they this those too update
    updated updates use used uses using via was were what when where which while who why will
    with without would you your
    """.split()
)


def spread(items, limit):
    """At most ``limit`` of ``items``, evenly spaced, always with the first and the last."""
    if len(items) <= limit:
        return items
    return [items[round(i * (len(items) - 1) / (limit - 1))] for i in range(limit)]


def key_words(subject):
    """The words of a subject worth searching for, in order, at most MAX_WORDS."""
    words = []
    for term in recall.terms_of(subject if isinstance(subject, str) else ""):
        # "看到github" is two words: scripts without spaces run straight into Latin ones.
        for word in MIXED.findall(term):
            word = word.strip("-./_")
            if not word.isascii() and len(word) > CJK_RUN:
                # A sentence written without spaces is one "word". Its two-character pieces
                # stand in for words: a message holding most of them close together says
                # the same thing.
                pieces = [word[i : i + 2] for i in range(len(word) - 1)]
                words.extend(p for p in spread(pieces, MAX_WORDS) if p not in words)
                continue
            # Two letters are noise in English; two characters can be a whole word elsewhere.
            if len(word) < (3 if word.isascii() else 2):
                continue
            if word in STOPWORDS or word.isdigit() or word in words:
                continue
            words.append(word)
    return words[:MAX_WORDS]


def needed(words):
    """How many of the key words one message must hold."""
    return max(MIN_WORDS, math.ceil(len(words) * TOGETHER))


def pattern_of(word):
    """A word matches at the start of a word: "cache" finds "caches" and not "recache".

    Scripts written without spaces have no such starts, so there it matches anywhere.
    """
    return re.compile((r"(?<![a-z0-9])" if word.isascii() else "") + re.escape(word))


def together(patterns, low, need):
    """Whether ``need`` of the words stand within SPAN_CHARS of each other in ``low``."""
    places = sorted((m.start(), i) for i, p in enumerate(patterns) for m in p.finditer(low))
    for n, (start, _) in enumerate(places):
        seen = set()
        for at, word in places[n:]:
            if at - start > SPAN_CHARS:
                break
            seen.add(word)
            if len(seen) >= need:
                return True
    return False


def best_match(sessions, words, since, own=None):
    """The most recent session with one message that holds enough of ``words`` together, or None.

    ``sessions`` are (path, title, passages) as the recall index returns them.
    ``own`` is the id of the session the item itself came from.
    """
    patterns = [pattern_of(word) for word in words]
    need = needed(words)
    best = None
    for path, title, passages in sessions:
        if own and os.path.splitext(os.path.basename(path))[0] == own:
            continue
        at, cwd = 0.0, None
        for ts, _, where, text in passages:
            if ts < since or ts <= at:
                continue
            if together(patterns, text.lower(), need):
                at, cwd = ts, where
        if at and (best is None or at > best["at"]):
            best = {
                "title": clip(title or "Untitled session", TITLE_CHARS),
                "repo": repo_of(cwd) or None,
                "at": at,
            }
    return best


def cache_key(subject):
    return hashlib.sha256(json.dumps(list(subject)).encode("utf-8")).hexdigest()[:32]


def clean_match(raw):
    """A cached match with the shape the page expects, or None."""
    if not isinstance(raw, dict):
        return None
    title, repo, at = raw.get("title"), raw.get("repo"), raw.get("at")
    if not isinstance(title, str) or not title.strip():
        return None
    if isinstance(at, bool) or not isinstance(at, (int, float)):
        return None
    repo = clip(repo, TITLE_CHARS) if isinstance(repo, str) and repo.strip() else None
    return {"title": clip(title, TITLE_CHARS), "repo": repo, "at": float(at)}


def read_cache(support):
    """{key: (checked at, match or None)} from the cache file; empty when it cannot be used."""
    try:
        with open(os.path.join(support, CACHE_FILE), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get("version") != VERSION:
        return {}
    out = {}
    items = data.get("items")
    for key, entry in items.items() if isinstance(items, dict) else ():
        if not isinstance(entry, dict):
            continue
        checked = entry.get("checkedAt")
        if isinstance(checked, bool) or not isinstance(checked, (int, float)):
            continue
        out[key] = (float(checked), clean_match(entry.get("match")))
    return out


def write_cache(support, entries):
    items = {key: {"checkedAt": at, "match": match} for key, (at, match) in entries.items()}
    try:
        os.makedirs(support, exist_ok=True)
        # mkstemp makes the file readable by its owner only: it holds session titles.
        fd, tmp = tempfile.mkstemp(dir=support, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"version": VERSION, "items": items}, f)
        os.replace(tmp, os.path.join(support, CACHE_FILE))
    except OSError:
        pass


def forget(support):
    try:
        os.remove(os.path.join(support, CACHE_FILE))
    except OSError:
        pass


def search(subjects, now, config, clock=time.monotonic):
    """{subject: match or None} for as many of ``subjects`` as the budget allows.

    A subject that is missing from the answer was not searched: the index could
    not be used, or the time ran out.
    """
    since = now - config["recall"]["window_days"] * 86400
    files = recall.logs_since(config, since)
    started = clock()

    def question(conn):
        found = {}
        for subject in subjects:
            if found and clock() - started > BUDGET_SECONDS:
                break
            words = key_words(subject[0])
            sessions = recall_index.passages_with(conn, words, needed(words))
            if sessions is None:
                continue
            found[subject] = best_match(sessions, words, since, subject[1])
        return found

    return recall_index.ask(files, recall.read_log, question) or {}


def lookup(subjects, now, config, support, clock=time.monotonic):
    """{subject: match} for the Needs you items. Never raises.

    A subject is (text, id of the session it came from or None). A match is
    ``{title, repo, at}``: the session, its repository and when the subject
    last came up there. A subject with no good match is left out.
    """
    settings = config["recall"]
    sessions_on = config["sources"]["claude_sessions"]["enabled"]
    if not (settings["last_touched"] and settings["index"] and sessions_on):
        # Switched off: the answers kept so far hold session titles, so they go too.
        forget(support)
        return {}
    cache = read_cache(support)
    entries, due = {}, []
    for subject in dict.fromkeys(subjects):
        if len(key_words(subject[0])) < MIN_WORDS:
            continue
        key = cache_key(subject)
        if key in cache:
            entries[key] = cache[key]
        if key not in cache or not 0 <= now - cache[key][0] < TTL_SECONDS:
            due.append(subject)
    if due:
        try:
            found = search(due, now, config, clock)
        except Exception:  # noqa: BLE001 - the board draws without this line rather than not at all
            found = {}
        for subject, match in found.items():
            entries[cache_key(subject)] = (now, match)
    # Entries of items that left the board are dropped here, so the file stays small.
    if entries != cache:
        write_cache(support, entries)
    out = {}
    for subject in subjects:
        entry = entries.get(cache_key(subject))
        if entry and entry[1]:
            out[subject] = entry[1]
    return out
