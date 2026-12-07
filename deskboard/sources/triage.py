"""Source: the triage file the agent writes.

The agent (deskboard.agent.triage) reads mail and calendar and leaves its
result in ``triage.json``. This module only reads that file, and ignores it
once it is too old to trust.
"""

import json
import os
import re

from deskboard.text import clip, parse_ts

TRIAGE_FILE = "triage.json"
ERROR_FILE = "triage-error.txt"
# The reason is one line under a small panel; the full text stays in the file.
ERROR_CHARS = 120
# The reason can quote what Pi or a remote service printed, so anything shaped
# like a credential is masked before it reaches the screen.
SECRET_PATTERNS = (
    (re.compile(r"(?i)\b(bearer|basic)\s+[\w.~+/=-]{8,}"), r"\1 ***"),
    (
        re.compile(
            r"(?i)\b([\w-]*(?:token|secret|password|passwd|api[_-]?key|authorization|cookie)[\w-]*)"
            r"(\"?\s*[=:]\s*\"?)[^\s\"',;&]+"
        ),
        r"\1\2***",
    ),
    (re.compile(r"://[^/\s:@]+:[^/\s@]+@"), "://***@"),
    # A long unbroken run with a digit in it is a key or an id, not a word.
    (re.compile(r"\b(?=[\w-]*\d)[\w-]{24,}"), "***"),
)


def read(support):
    """The triage dict with ``generatedAt`` in epoch seconds, however old, or None."""
    try:
        with open(os.path.join(support, TRIAGE_FILE)) as f:
            triage = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(triage, dict):
        return None
    generated = triage.get("generatedAt")
    if isinstance(generated, str):
        generated = parse_ts(generated)
    if not isinstance(generated, (int, float)) or isinstance(generated, bool):
        return None
    triage["generatedAt"] = generated
    return triage


def fresh(triage, now, ttl_hours):
    """The triage if it is still young enough to show, else None."""
    if triage is None or now - triage["generatedAt"] > ttl_hours * 3600:
        return None
    return triage


def load(now, ttl_hours, support):
    """The triage dict with ``generatedAt`` in epoch seconds, or None."""
    return fresh(read(support), now, ttl_hours)


def redact(text):
    home = os.path.expanduser("~")
    if len(home) > 1:
        text = text.replace(home, "~")
    for pattern, replacement in SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def last_error(support):
    """Why the last triage run failed, as one short line safe to show, or None.

    The agent writes ``<time>  <ExceptionName>: <reason>`` and removes the file
    on the next good run, so a file that exists means the last run failed.
    """
    try:
        with open(os.path.join(support, ERROR_FILE), errors="replace") as f:
            line = f.read(4000)
    except OSError:
        return None
    line = "".join(ch if ch.isprintable() else " " for ch in line).strip()
    stamp, gap, rest = line.partition("  ")
    if gap and parse_ts(stamp) is not None:
        line = rest
    # The exception's class name says nothing to the person reading the board.
    line = re.sub(r"^[A-Z]\w*: ", "", line.strip())
    return clip(redact(line), ERROR_CHARS) or "the reason was not recorded"


def status(triage, support):
    """How the agent's reading stands: when it last worked, and why it last failed."""
    return {
        "generatedAt": triage["generatedAt"] if triage else None,
        "error": last_error(support),
    }
