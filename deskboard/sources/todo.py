"""Source: the user's own to-do file.

A plain Markdown file, ``todo.md`` in the support folder unless ``path`` names
another. A line such as ``- [ ] Call the bank`` is an open to-do; ``- [x]`` is
done and is left out. Every other line is ignored, so the file can hold
headings and notes too. The file is read on every collect and never written.
"""

import os
import re

from deskboard.text import clip

TODO_FILE = "todo.md"
# The board shows a handful; the caps keep a huge or wrong file from slowing a collect.
MAX_BYTES = 256 * 1024
MAX_ITEMS = 50
ITEM_CHARS = 120

OPEN_ITEM = re.compile(r"^\s*[-*+]\s+\[ \]\s+(\S.*)$")


def file_path(settings, support):
    """The file to read: ``path`` with ``~`` expanded, or todo.md in the support folder."""
    path = os.path.expanduser(settings.get("path") or TODO_FILE)
    # A bare name or relative path is looked for in the support folder.
    return os.path.join(support, path)


def parse(text):
    """The open to-dos in ``text``, in file order."""
    items = []
    for line in text.splitlines():
        match = OPEN_ITEM.match(line)
        if match:
            items.append(clip(match.group(1), ITEM_CHARS))
            if len(items) == MAX_ITEMS:
                break
    return items


def collect(now, settings, support):
    """Open to-dos as a list of strings, or None when the source is off. Never raises.

    ``now`` is unused: the file has no dates. It is here because every source takes it.
    """
    if not settings["enabled"]:
        return None
    try:
        with open(file_path(settings, support), "rb") as f:
            raw = f.read(MAX_BYTES)
    except (OSError, ValueError):
        # No file is the normal case for someone who keeps no list.
        return []
    return parse(raw.decode("utf-8", errors="replace"))
