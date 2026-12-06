"""Run the triage agent once and write triage.json for the board.

The agent's answer is never trusted as-is. ``extract_json`` pulls the JSON out,
``clean`` keeps only the fields the board knows, caps their sizes and drops any
link that is not https, and the file is replaced atomically. If anything fails,
the previous file is left alone and the reason goes to triage-error.txt.

Exit codes: 0 written, 3 the agent is switched off, 1 anything else.
"""

import datetime
import json
import os
import sys
import tempfile

from deskboard import paths
from deskboard.agent import pi
from deskboard.sources.triage import TRIAGE_FILE
from deskboard.text import clip, https

ERROR_FILE = "triage-error.txt"
SOURCES = {"gmail", "mail", "slack", "teams", "calendar"}
MAX_NEEDS, MAX_LATER, MAX_NEXT = 6, 4, 3
EXIT_WRITTEN, EXIT_FAILED, EXIT_OFF = 0, 1, 3


def extract_json(text):
    """The first JSON object in ``text``.

    The model is told to answer with bare JSON; this tolerates a code fence or
    stray prose around it.
    """
    start = text.find("{")
    while start != -1:
        end = closing_brace(text, start)
        if end is not None:
            try:
                value = json.loads(text[start : end + 1])
            except ValueError:
                value = None
            if isinstance(value, dict):
                return value
        start = text.find("{", start + 1)
    raise ValueError("no JSON object in the agent's answer")


def closing_brace(text, start):
    """Index of the brace that closes the one at ``start``, skipping strings."""
    depth, in_string, escaped = 0, False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
    return None


def clean_needs(raw):
    needs = []
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, dict) or not entry.get("title"):
            continue
        source = str(entry.get("source", "")).lower()
        out = {
            "source": source if source in SOURCES else "mail",
            "title": clip(entry["title"], 90),
            "detail": clip(entry.get("detail"), 180),
        }
        if https(entry.get("url")):
            out["url"] = entry["url"]
            out["action"] = clip(entry.get("action") or "Open", 16)
        needs.append(out)
    return needs[:MAX_NEEDS]


def clean_later(raw):
    later = []
    for entry in raw:
        if isinstance(entry, dict) and entry.get("title"):
            out = {"title": clip(entry["title"], 80), "when": clip(entry.get("when"), 50)}
            if https(entry.get("url")):
                out["url"] = entry["url"]
            later.append(out)
    return later[:MAX_LATER]


def clean_today(raw):
    today = {"next": []}
    now = raw.get("now")
    if isinstance(now, dict) and now.get("title"):
        today["now"] = {"title": clip(now["title"], 60), "note": clip(now.get("note"), 60)}
        progress = now.get("progress")
        if isinstance(progress, (int, float)) and not isinstance(progress, bool):
            today["now"]["progress"] = max(0.0, min(1.0, float(progress)))
    for entry in raw.get("next") or []:
        if isinstance(entry, dict) and entry.get("title"):
            today["next"].append(
                {
                    "time": clip(entry.get("time"), 5),
                    "title": clip(entry["title"], 60),
                    "note": clip(entry.get("note"), 50),
                    "suggested": entry.get("suggested") is True,
                }
            )
    today["next"] = today["next"][:MAX_NEXT]
    return today


def clean(raw, generated_at=None):
    """Keep only what the board renders, in the shapes it expects."""
    if generated_at is None:
        stamp = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    else:
        stamp = generated_at
    out = {"generatedAt": stamp, "needsYou": clean_needs(raw.get("needsYou"))}
    if isinstance(raw.get("canWait"), list):
        out["canWait"] = clean_later(raw["canWait"])
    if isinstance(raw.get("today"), dict):
        out["today"] = clean_today(raw["today"])
    if raw.get("leftOut"):
        out["leftOut"] = clip(raw["leftOut"], 80)
    if isinstance(raw.get("missing"), list):
        out["missing"] = [clip(m, 20) for m in raw["missing"][:6]]
    return out


def write_atomically(path, data):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def run(config, runner=pi.run):
    """One triage run. Returns an exit code; never raises."""
    settings = config["agent"]
    if not settings["enabled"]:
        print("The agent is off. Set enabled = true under [agent] in config.toml.")
        return EXIT_OFF
    support = paths.support_dir()
    os.makedirs(support, exist_ok=True)
    error_log = os.path.join(support, ERROR_FILE)
    now = datetime.datetime.now().astimezone()
    message = "Run the triage now. The local time is %s (%s)." % (
        now.strftime("%A %Y-%m-%d %H:%M"),
        now.tzname(),
    )
    try:
        answer = runner(settings, pi.prompt_path("triage"), message, support)
        triage = clean(extract_json(answer))
        write_atomically(os.path.join(support, TRIAGE_FILE), triage)
    except Exception as exc:  # noqa: BLE001 - the board keeps its last good triage
        stamp = datetime.datetime.now().isoformat(timespec="seconds")
        line = "%s  %s: %s" % (stamp, type(exc).__name__, clip(exc, 600))
        with open(error_log, "w") as f:
            f.write(line + "\n")
        print(line, file=sys.stderr)
        return EXIT_FAILED
    if os.path.exists(error_log):
        os.remove(error_log)
    counts = (len(triage["needsYou"]), len(triage.get("canWait") or []))
    print("Wrote triage.json: %d need you, %d can wait." % counts)
    return EXIT_WRITTEN
