"""Recall: search past Claude sessions.

The board's job is to keep things from being forgotten, and most of what the
user has worked on is already written down in session logs. This module finds
the sessions that mention a set of words, with no model involved, so that an
item on the board can come with "you last touched this on Tuesday, in this
session". The agent uses the same search for its briefs (deskboard.agent.brief).

Mail is not searched here: that goes through the agent's mail tools.

The logs are the only source of truth. deskboard.recall_index keeps a copy of
their text in SQLite so that a search over a long window stays fast; when it
cannot be used, the same search reads the log files directly.
"""

import json
import os
import re

from deskboard import recall_index
from deskboard.sources.claude_sessions import log_paths, repo_of
from deskboard.text import clip, parse_ts

SNIPPET_RADIUS = 90
WORD = re.compile(r"[\w][\w\-./]*", re.UNICODE)


def terms_of(query):
    """Lowercased search words; one-letter words are noise."""
    return [w.lower() for w in WORD.findall(query or "") if len(w) > 1]


def texts_of(d):
    """The human-readable text in one log line (prompts and answers, not tool output)."""
    msg = d.get("message") if isinstance(d.get("message"), dict) else {}
    content = msg.get("content")
    if isinstance(content, str):
        return [content]
    out = []
    for block in content if isinstance(content, list) else []:
        if isinstance(block, dict) and block.get("type") == "text":
            out.append(str(block.get("text", "")))
    return out


def snippet(text, term):
    flat = " ".join(text.split())
    at = flat.lower().find(term)
    start = max(0, at - SNIPPET_RADIUS)
    end = min(len(flat), at + len(term) + SNIPPET_RADIUS)
    return ("…" if start else "") + flat[start:end].strip() + ("…" if end < len(flat) else "")


def clean(text):
    """Text that can be stored and printed: no NUL and no half of a surrogate pair."""
    return text.replace("\x00", " ").encode("utf-8", "replace").decode("utf-8")


def read_log(path, start=0, needles=()):
    """What one log says from byte ``start`` on: (title, passages, end), or None.

    A passage is (timestamp, "user" or "assistant", cwd, text). ``end`` is where
    the last complete line stops; a line still being written is left for the
    next read, which is how the index (deskboard.recall_index) reads only what a
    log has gained. None means the log cannot be read, or ``start`` is not the
    start of a line, so the log was rewritten since ``start`` was noted.

    ``needles`` are lowercased byte strings: a line holding none of them is
    skipped before it is parsed.
    """
    title, passages, end = None, [], start
    try:
        with open(path, "rb") as handle:
            if start:
                handle.seek(start - 1)
                if handle.read(1) != b"\n":
                    return None
            for raw in handle:
                if not raw.endswith(b"\n"):
                    break
                end += len(raw)
                if b'"type":"custom-title"' in raw:
                    try:
                        title = json.loads(raw).get("customTitle") or title
                    except (ValueError, AttributeError):
                        pass
                    continue
                if needles:
                    lowered = raw.lower()
                    if not any(n in lowered for n in needles):
                        continue
                try:
                    d = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(d, dict) or d.get("type") not in ("user", "assistant"):
                    continue
                if d.get("isSidechain") or d.get("isMeta"):
                    continue
                ts = parse_ts(d.get("timestamp"))
                if ts is None:
                    continue
                cwd = d.get("cwd") if isinstance(d.get("cwd"), str) else None
                for text in texts_of(d):
                    # Text that opens with a tag was injected by the harness, not said.
                    if text and not text.lstrip().startswith("<"):
                        passages.append((ts, d["type"], cwd, clean(text)))
    except OSError:
        return None
    return (clean(title) if isinstance(title, str) else None), passages, end


def match_of(path, title, passages, terms, since):
    """One session's match, or None. Every term must appear somewhere in it."""
    cwd = best = None
    last_ts = 0.0
    found, hits = set(), 0
    for ts, speaker, where, text in passages:
        if ts < since:
            continue
        low = text.lower()
        matched = [t for t in terms if t in low]
        if not matched:
            continue
        cwd = where or cwd
        found.update(matched)
        hits += len(matched)
        last_ts = max(last_ts, ts)
        # Keep the passage that covers the most terms; later wins a tie.
        if best is None or len(matched) >= best[0]:
            best = (len(matched), snippet(text, matched[0]), speaker)
    if best is None or len(found) < len(terms):
        return None
    return {
        "id": os.path.splitext(os.path.basename(path))[0],
        "title": clip(title or "Untitled session", 64),
        "repo": repo_of(cwd),
        "lastAt": last_ts,
        "hits": hits,
        "snippet": best[1],
        "speaker": "you" if best[2] == "user" else "Claude",
    }


def scan(files, terms):
    """(path, title, passages) of every log, read from the files: the search with no index."""
    # A cheap byte check before JSON parsing. Logs may escape non-ASCII text,
    # so the shortcut is only safe when every term is ASCII.
    needles = [t.encode("utf-8") for t in terms] if all(t.isascii() for t in terms) else []
    for path, _, _ in files:
        got = read_log(path, needles=needles)
        if got:
            yield path, got[0], got[1]


def logs_since(config, since):
    """(path, mtime, size) of every session log written to at or after ``since``."""
    files = []
    for path in log_paths(config["sources"]["claude_sessions"]):
        try:
            stat = os.stat(path)
        except OSError:
            continue
        if stat.st_mtime >= since:
            files.append((path, stat.st_mtime, stat.st_size))
    return files


def search(query, now, config):
    """Sessions that mention every word of ``query``, most relevant first."""
    terms = terms_of(query)
    if not terms:
        return []
    settings = config["recall"]
    since = now - settings["window_days"] * 86400
    files = logs_since(config, since)
    sessions = None
    if settings["index"]:
        sessions = recall_index.sessions(files, terms, read_log)
    else:
        # Turning the index off also removes the copy of the session text it kept.
        recall_index.forget()
    if sessions is None:
        sessions = scan(files, terms)
    results = []
    for path, title, passages in sessions:
        match = match_of(path, title, passages, terms, since)
        if match:
            results.append(match)
    # More mentions first; among equals, the most recent.
    results.sort(key=lambda r: (-r["hits"], -r["lastAt"]))
    return results[: settings["limit"]]
