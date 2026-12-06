"""Source: the triage file the agent writes.

The agent (deskboard.agent.triage) reads mail and calendar and leaves its
result in ``triage.json``. This module only reads that file, and ignores it
once it is too old to trust.
"""

import json
import os

from deskboard.text import parse_ts

TRIAGE_FILE = "triage.json"


def load(now, ttl_hours, support):
    """The triage dict with ``generatedAt`` in epoch seconds, or None."""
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
    if now - generated > ttl_hours * 3600:
        return None
    triage["generatedAt"] = generated
    return triage
