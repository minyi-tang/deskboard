"""Command line: ``python3 -m deskboard <command>``.

    collect            print the state object the page renders (no model)
    triage             run the agent's triage once and write triage.json
    recall <words>     search past Claude sessions (no model)
    brief <subject>    ask the agent for the background on one thing
    config             print the settings in effect, and any warnings

The Mac shell runs ``collect`` every few seconds and ``triage`` on a timer.
"""

import argparse
import datetime
import json
import sys
import time

from deskboard import __version__, board, config, recall
from deskboard.agent import brief, pi, triage


def parser():
    p = argparse.ArgumentParser(
        prog="deskboard", description="A desktop board that shows what needs you."
    )
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument(
        "--config",
        metavar="PATH",
        help="read this file instead of config.toml in the support folder",
    )
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("collect", help="print the state object as JSON")
    sub.add_parser("triage", help="run the agent's triage once")
    r = sub.add_parser("recall", help="search past Claude sessions")
    r.add_argument("query", nargs="+")
    r.add_argument("--json", action="store_true", help="print JSON instead of text")
    b = sub.add_parser("brief", help="ask the agent for the background on one thing")
    b.add_argument("subject", nargs="+")
    sub.add_parser("config", help="print the settings in effect")
    return p


def print_recall(results):
    if not results:
        print("No session mentions that.")
        return
    for r in results:
        day = datetime.datetime.fromtimestamp(r["lastAt"]).strftime("%a %Y-%m-%d %H:%M")
        where = "  [%s]" % r["repo"] if r.get("repo") else ""
        print("%s%s  %s  (%d mentions)" % (r["title"], where, day, r["hits"]))
        print("    %s: %s" % (r["speaker"], r["snippet"]))


def main(argv=None):
    args = parser().parse_args(argv)
    settings, warnings = config.load(args.config)
    if args.command == "collect":
        json.dump(board.build_state(settings, warnings), sys.stdout)
        return 0
    elif args.command == "triage":
        return triage.run(settings)
    elif args.command == "recall":
        results = recall.search(" ".join(args.query), time.time(), settings)
        if args.json:
            json.dump(results, sys.stdout, indent=2)
        else:
            print_recall(results)
        return 0
    elif args.command == "brief":
        try:
            print(brief.run(" ".join(args.subject), settings))
        except pi.PiError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        return 0
    else:
        json.dump({"config": settings, "warnings": warnings}, sys.stdout, indent=2)
        return 0
