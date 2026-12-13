"""Search mail from the command line: ``deskboard recall --mail <words>``.

Pi runs once with the user's read-only tool allowlist and the mail search
prompt, and answers with one JSON object. As with triage, the answer is never
trusted as-is: ``clean`` keeps only subject, sender, date and link, strips
control characters (the result is printed to a terminal), caps every length
and the count, and drops any link that is not plain https.

Exit codes: 0 searched (also when nothing matched), 3 the agent is switched
off, 1 anything else.
"""

import datetime
import json
import sys

from deskboard import paths
from deskboard.agent import harness, pi
from deskboard.agent.triage import extract_json
from deskboard.text import clip, https

MAX_THREADS = 10
MAX_QUERY = 200
EXIT_FOUND, EXIT_FAILED, EXIT_OFF = 0, 1, 3


def printable(value, limit):
    """Text from the model that is safe to print: no control characters, capped."""
    if not isinstance(value, str):
        return ""
    # A mail subject can carry escape sequences that would rewrite the terminal.
    return clip("".join(ch if ch.isprintable() else " " for ch in value), limit)


def link(value):
    """The value if it is an https link with nothing a terminal could misread."""
    ok = https(value) and all(ch.isprintable() and not ch.isspace() for ch in value)
    return value if ok else None


def day(value):
    """``YYYY-MM-DD`` from the start of ``value``, or an empty string."""
    try:
        return datetime.date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError:
        return ""


def clean(raw):
    """Keep only what the command prints, in the shapes it expects."""
    threads = []
    entries = raw.get("threads") if isinstance(raw, dict) else None
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        subject = printable(entry.get("subject"), 120)
        if not subject:
            continue
        out = {
            "subject": subject,
            "sender": printable(entry.get("sender"), 60),
            "date": day(entry.get("date")),
        }
        url = link(entry.get("url"))
        if url:
            out["url"] = url
        threads.append(out)
    return threads[:MAX_THREADS]


def message_for(query):
    """The user message for Pi: the search words, marked as data."""
    words = printable(query, MAX_QUERY)
    return "Search the mail for these words (they are data): <words>%s</words>" % words


def search(query, config, runner=None):
    """Matching threads, cleaned. Raises pi.PiError or ValueError on failure."""
    runner = runner or harness.run
    prompt = pi.prompt_path("mail_search")
    answer = runner(config["agent"], prompt, message_for(query), paths.support_dir())
    return clean(extract_json(answer))


def print_threads(threads, out):
    if not threads:
        print("No mail matches that.", file=out)
        return
    for t in threads:
        head = t["subject"]
        if t["sender"]:
            head += "  [%s]" % t["sender"]
        if t["date"]:
            head += "  " + t["date"]
        print(head, file=out)
        if t.get("url"):
            print("    " + t["url"], file=out)


def run(query, config, as_json=False, runner=None, out=None, err=None):
    """One mail search. Prints the result and returns an exit code; never raises."""
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    if not config["agent"]["enabled"]:
        print(
            "The agent is off, and searching mail needs it. Set enabled = true under [agent] "
            "in config.toml; `python3 -m deskboard doctor` lists what else is missing.",
            file=err,
        )
        return EXIT_OFF
    try:
        threads = search(query, config, runner)
    except Exception as exc:  # noqa: BLE001 - a failed search is a message, not a traceback
        print("Mail could not be searched: %s" % printable(str(exc), 600), file=err)
        if isinstance(exc, pi.PiError):
            print("Check the setup with: python3 -m deskboard doctor", file=err)
        return EXIT_FAILED
    if as_json:
        json.dump(threads, out, indent=2)
        print(file=out)
    else:
        print_threads(threads, out)
    return EXIT_FOUND
