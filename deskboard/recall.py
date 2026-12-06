"""Recall: search past Claude sessions.

The board's job is to keep things from being forgotten, and most of what the
user has worked on is already written down in session logs. This module finds
the sessions that mention a set of words, with no model involved, so that an
item on the board can come with "you last touched this on Tuesday, in this
session". The agent uses the same search for its briefs (deskboard.agent.brief).

Mail is not searched here: that goes through the agent's mail tools.
"""

import json
import os
import re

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


def search_log(path, terms, since):
    """One session's match, or None. Every term must appear somewhere in it."""
    # A cheap byte check before JSON parsing. Logs may escape non-ASCII text,
    # so the shortcut is only safe when every term is ASCII.
    needles = [t.encode("utf-8") for t in terms] if all(t.isascii() for t in terms) else []
    title = cwd = best = None
    last_ts = 0.0
    found, hits = set(), 0
    try:
        handle = open(path, "rb")
    except OSError:
        return None
    with handle:
        for raw in handle:
            if b'"type":"custom-title"' in raw:
                try:
                    title = json.loads(raw).get("customTitle") or title
                except ValueError:
                    pass
                continue
            lowered = raw.lower()
            if needles and not any(n in lowered for n in needles):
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
            if ts is None or ts < since:
                continue
            cwd = d.get("cwd") or cwd
            for text in texts_of(d):
                low = text.lower()
                matched = [t for t in terms if t in low]
                if not matched or low.lstrip().startswith("<"):
                    continue
                found.update(matched)
                hits += len(matched)
                last_ts = max(last_ts, ts)
                # Keep the passage that covers the most terms; later wins a tie.
                if best is None or len(matched) >= best[0]:
                    best = (len(matched), snippet(text, matched[0]), d["type"])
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


def search(query, now, config):
    """Sessions that mention every word of ``query``, most relevant first."""
    terms = terms_of(query)
    if not terms:
        return []
    settings = config["recall"]
    since = now - settings["window_days"] * 86400
    results = []
    for path in log_paths(config["sources"]["claude_sessions"]):
        try:
            if os.path.getmtime(path) < since:
                continue
        except OSError:
            continue
        match = search_log(path, terms, since)
        if match:
            results.append(match)
    # More mentions first; among equals, the most recent.
    results.sort(key=lambda r: (-r["hits"], -r["lastAt"]))
    return results[: settings["limit"]]
