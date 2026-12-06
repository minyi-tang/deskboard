"""Small text and time helpers shared by every block."""

import datetime

NUMBER_WORDS = [
    "No",
    "One",
    "Two",
    "Three",
    "Four",
    "Five",
    "Six",
    "Seven",
    "Eight",
    "Nine",
    "Ten",
    "Eleven",
    "Twelve",
]


def parse_ts(value):
    """An ISO 8601 string to epoch seconds, or None."""
    if not value or not isinstance(value, str):
        return None
    try:
        return datetime.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def clip(text, limit):
    """Collapse whitespace and cut to ``limit`` characters with an ellipsis."""
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def first_sentence(text, limit=110):
    text = " ".join(str(text or "").split())
    for stop in (". ", "。", "! ", "? "):
        idx = text.find(stop)
        if 0 < idx < limit:
            return text[: idx + 1].strip()
    return clip(text, limit)


def minutes(seconds):
    """A duration the way the board says it: "4 min", "2 h", "1 h 5 min"."""
    m = max(1, int(seconds // 60))
    if m < 60:
        return "%d min" % m
    elif m % 60:
        return "%d h %d min" % (m // 60, m % 60)
    else:
        return "%d h" % (m // 60)


def count_word(n):
    return NUMBER_WORDS[n] if 0 <= n < len(NUMBER_WORDS) else str(n)


def https(value):
    """The value if it is a plain https link, else None."""
    ok = isinstance(value, str) and value.startswith("https://") and len(value) < 2000
    return value if ok else None
