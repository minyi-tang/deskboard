"""Command line: ``python3 -m deskboard <command>``.

    collect            print the state object the page renders (no model)
    triage             run the agent's triage once and write triage.json
    recall <words>     search past Claude sessions (no model)
    recall --mail <words>   ask the agent to search mail instead
    brief <subject>    ask the agent for the background on one thing
    brief --item <id>  the same for one Needs you item, as JSON, kept for next time
    note               write today's end-of-day note if it is due
    note now           write it now, whatever the time
    note show          print the last note
    note dismiss       take the note off the board
    config             print the settings in effect, and any warnings
    doctor             check each part of the setup and say how to fix it
    login-item <on|off|status>   open the app when you log in (off by default)
    hook install       add the Claude Code hook that records permission prompts
    hook remove        take that hook out again
    hook status        say whether it is installed
    snooze <hour|tomorrow|dismiss> <id> <mark>   set one Needs you item aside
    snooze clear       bring everything set aside back
    journal opened <id> <mark>   say you used a Needs you item's button; it steps down
    journal closed <id> <mark>   say you read what an agent left for an item; it is done
    journal looked <key>         say you opened a finished session; it leaves Ready to review
    journal show       print today's journal file
    launch --item <id> --print   print the prompt and the command a hand-off would run; starts nothing
    launch --item <id> --start   start that hand-off, with the prompt read from standard input
    launch --item <id> --sent    print what a hand-off was started with
    launch --item <id> --result  print what the agent of a hand-off left: its summary and its draft
    launch --item <id> --post    post the comment read from standard input on the item's pull request

The Mac shell runs ``collect`` every few seconds, ``triage`` on a timer and
``note`` when a collect says one is due. ``launch --start`` is the only command
that starts an agent which may change files, and the shell runs it only for a
click on "Start in Terminal". ``launch --post`` is the only command that sends
anything off this Mac, and the shell runs it only for a click on "Post to
GitHub", with the comment the sheet showed.
"""

import argparse
import datetime
import json
import sys
import time

from deskboard import (
    __version__,
    board,
    config,
    doctor,
    handoff,
    journal,
    login_item,
    paths,
    permission_hook,
    recall,
    snooze,
)
from deskboard.agent import brief, mail_search, note, pi, triage
from deskboard.sources import note as notes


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
    r.add_argument(
        "--mail",
        action="store_true",
        help="search mail instead of sessions; needs the agent (see docs/agent.md)",
    )
    b = sub.add_parser("brief", help="ask the agent for the background on one thing")
    b.add_argument("subject", nargs="*")
    b.add_argument(
        "--item",
        metavar="ID",
        help="brief the Needs you item with this id and print JSON; the Mac shell uses this",
    )
    n = sub.add_parser("note", help="write, print or dismiss the end-of-day note")
    n.add_argument(
        "action", nargs="?", default="write", choices=("write", "now", "show", "dismiss")
    )
    sub.add_parser("config", help="print the settings in effect")
    sub.add_parser("doctor", help="check the setup and say how to fix what is missing")
    li = sub.add_parser("login-item", help="open the app when you log in (off by default)")
    li.add_argument("action", choices=["on", "off", "status"])
    li.add_argument(
        "--app",
        metavar="PATH",
        default="",
        help="the Deskboard.app to open; default: the app this command runs from",
    )
    h = sub.add_parser("hook", help="install or remove the permission prompt hook")
    # "record" is what the installed hook runs; Claude Code calls it, not people.
    h.add_argument("action", choices=("install", "remove", "status", "record"))
    # What the board's "1 h", "Tomorrow" and "Dismiss" run, with the item's id and mark.
    z = sub.add_parser("snooze", help="set a Needs you item aside, or bring them all back")
    z.add_argument("action", choices=snooze.CHOICES + ("clear",))
    z.add_argument("id", nargs="?", default="")
    z.add_argument("mark", nargs="?", default="")
    # What the board runs when an item's own button, or a finished session, is clicked.
    j = sub.add_parser("journal", help="say what you did with an item, or print today's file")
    j.add_argument("action", choices=("opened", "closed", "looked", "show"))
    j.add_argument("id", nargs="?", default="")
    j.add_argument("mark", nargs="?", default="")
    # What the board's "Hand off" runs. Only --start starts anything.
    la = sub.add_parser("launch", help="show what handing an item to an agent runs, or start it")
    la.add_argument("--item", metavar="ID", required=True, help="the Needs you item, by its id")
    how = la.add_mutually_exclusive_group()
    how.add_argument(
        "--print",
        dest="how",
        action="store_const",
        const="print",
        help="print the prompt and the exact command, and start nothing; this is the default",
    )
    how.add_argument(
        "--json",
        dest="how",
        action="store_const",
        const="json",
        help="the same as JSON, starting nothing; the Mac shell uses this for the sheet",
    )
    how.add_argument(
        "--start",
        dest="how",
        action="store_const",
        const="start",
        help="start it in a terminal, with the prompt read from standard input; prints JSON",
    )
    how.add_argument(
        "--sent",
        dest="how",
        action="store_const",
        const="sent",
        help="print the prompt the item's hand-off was started with, as JSON",
    )
    how.add_argument(
        "--result",
        dest="how",
        action="store_const",
        const="result",
        help="print what the agent of the item's hand-off left for the board, as JSON",
    )
    how.add_argument(
        "--post",
        dest="how",
        action="store_const",
        const="post",
        help="post the comment read from standard input on the item's pull request, with gh; "
        "only for an item that shows a result with a drafted comment; prints JSON",
    )
    la.set_defaults(how="print")
    return p


def run_launch(item_id, how, settings, warnings):
    """``launch``: what a hand-off would run, the hand-off itself, or what one was started with."""

    # The board is collected again to find the item, so nothing about it comes from the page.
    def items():
        return board.build_state(settings, warnings)["needsYou"]

    if how == "sent":
        found = handoff.sent(item_id)
        json.dump(found, sys.stdout)
        return 0 if found["status"] == "sent" else 1
    if how == "result":
        found = handoff.left(item_id)
        json.dump(found, sys.stdout)
        return 0 if found["status"] == "result" else 1
    if how == "post":
        # The comment as the user confirmed it. Bytes that are not text are not posted.
        raw = sys.stdin.buffer.read(handoff.POST_CHARS * 4 + 1)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = ""
        found = handoff.post(item_id, text, settings, items)
        json.dump(found, sys.stdout)
        return 0 if found["status"] == "posted" else 1
    if how == "start":
        # The prompt as the user left it. It arrives here and never on a command line.
        raw = sys.stdin.buffer.read(handoff.PROMPT_CHARS * 4 + 1)
        found = handoff.start(item_id, raw.decode("utf-8", "replace"), settings, items)
        json.dump(found, sys.stdout)
        return 0 if found["status"] == "ok" else 1
    found = handoff.plan(item_id, settings, items)
    if how == "json":
        json.dump(found, sys.stdout)
        return 0 if found["status"] == "ok" else 1
    if found["status"] != "ok":
        print(found["text"], file=sys.stderr)
    else:
        print("Hand off: %s\n" % found["title"])
        for label, text in found["facts"]:
            print("%s: %s" % (label, text))
        print("\nCommand (nothing was started; zeros stand for the session's id):\n")
        print("  %s\n" % found["command"])
    if found.get("prompt"):
        print("Prompt:\n")
        print(found["prompt"], end="")
    return 0 if found["status"] == "ok" else 1


def run_journal(action, item_id, mark, settings, warnings, now):
    support = paths.support_dir()
    if not settings["journal"]["enabled"]:
        print(
            "The journal is off. Set enabled = true under [journal] in config.toml.",
            file=sys.stderr,
        )
        return 3
    git = settings["journal"]["git"]
    try:
        if action == "show":
            text = journal.text_of(support, now)
            if text:
                print(text, end="")
            else:
                print("Nothing is written for today yet.")
            return 0
        if action == "opened":
            found = journal.opened(support, item_id, mark, now, git)
        elif action == "closed":
            found = journal.closed(support, item_id, mark, now, git)
        else:
            if not snooze.is_token(item_id):
                raise ValueError("not a session of the board")
            # The session's title comes from the sources again, never from the page.
            done = board.build_state(settings, warnings, now)["agents"]["done"]
            session = next((s for s in done if s.get("key") == item_id), None)
            title = (
                "%s: %s" % (session.get("tool") or "Agent", session.get("title")) if session else ""
            )
            found = bool(session) and journal.looked(support, item_id, title, now, git)
    except ValueError:
        print("journal needs an id and mark, or a key, as `collect` prints them.", file=sys.stderr)
        return 2
    except OSError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print("Noted." if found else "That is not on the board any more.")
    return 0 if found else 1


def run_snooze(action, item_id, mark, now):
    support = paths.support_dir()
    try:
        if action == "clear":
            snooze.clear(support)
            print("Everything set aside is back.")
        else:
            snooze.add(support, item_id, mark, action, now)
            print("Set aside.")
    except ValueError:
        print("snooze needs the id and mark of an item, as `collect` prints them.", file=sys.stderr)
        return 2
    except OSError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


def run_hook(action):
    support = paths.support_dir()
    if action == "record":
        return permission_hook.run_record(sys.stdin, support)
    path = permission_hook.settings_path()
    try:
        if action == "install":
            permission_hook.install(path)
            print("Added a PermissionRequest hook to %s." % path)
            print("Sessions started from now on record their permission prompts.")
            print("Undo with: python3 -m deskboard hook remove")
        elif action == "remove":
            found = permission_hook.remove(path, support)
            print("Removed the hook from %s." % path if found else "The hook is not installed.")
        else:
            state = "installed" if permission_hook.installed(path) else "not installed"
            print("The permission prompt hook is %s (%s)." % (state, path))
    except (permission_hook.HookError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


def print_recall(results):
    if not results:
        print("No session mentions that.")
        return
    for r in results:
        day = datetime.datetime.fromtimestamp(r["lastAt"]).strftime("%a %Y-%m-%d %H:%M")
        where = "  [%s]" % r["repo"] if r.get("repo") else ""
        print("%s%s  %s  (%d mentions)" % (r["title"], where, day, r["hits"]))
        print("    %s: %s" % (r["speaker"], r["snippet"]))


def run_login_item(action, app):
    agents_dir = paths.launch_agents_dir()
    try:
        if action == "on":
            path = login_item.enable(agents_dir, app)
            target = login_item.installed_app(agents_dir)
            print("Launch at login is on: %s opens %s" % (path, target))
        elif action == "off":
            removed = login_item.disable(agents_dir)
            print("Launch at login is off." if removed else "Launch at login was already off.")
        else:
            # One word first, so the Mac shell can read the state without parsing a sentence.
            state = login_item.status(agents_dir, app or login_item.bundled_app())
            target = login_item.installed_app(agents_dir)
            print(state + (" " + target if target else ""))
    except login_item.LoginItemError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


def run_note(action, settings):
    support = paths.support_dir()
    now = time.time()
    if action == "show":
        days = notes.days(support)
        last = notes.read(support, days[-1]) if days else None
        print(note.as_text(last) if last else "No note has been written yet.")
        return 0
    if action == "dismiss":
        try:
            day = notes.dismiss(now, support)
        except OSError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print("Dismissed the note for %s." % day if day else "The board is not showing a note.")
        return 0
    return note.run(settings, now, force=action == "now")


def main(argv=None):
    args = parser().parse_args(argv)
    if args.command == "login-item":
        # Before the config is read: the login item does not depend on any setting.
        return run_login_item(args.action, args.app)
    if args.command == "hook":
        return run_hook(args.action)
    if args.command == "snooze":
        return run_snooze(args.action, args.id, args.mark, time.time())
    settings, warnings = config.load(args.config)
    if args.command == "collect":
        json.dump(board.build_state(settings, warnings), sys.stdout)
        return 0
    elif args.command == "triage":
        return triage.run(settings)
    elif args.command == "recall" and args.mail:
        return mail_search.run(" ".join(args.query), settings, as_json=args.json)
    elif args.command == "recall":
        results = recall.search(" ".join(args.query), time.time(), settings)
        if args.json:
            json.dump(results, sys.stdout, indent=2)
        else:
            print_recall(results)
        return 0
    elif args.command == "brief" and args.item:
        # What the Mac shell runs for "What is this?". The board is collected again to
        # find the item, so the subject comes from the sources and never from the page.
        found = brief.for_item(
            args.item,
            settings,
            lambda: board.build_state(settings, warnings)["needsYou"],
            config_path=args.config,
        )
        json.dump(found, sys.stdout)
        return 0 if found["status"] == "ok" else 1
    elif args.command == "brief":
        if not args.subject:
            print("brief needs a subject, or --item <id>", file=sys.stderr)
            return 2
        try:
            print(brief.run(" ".join(args.subject), settings, config_path=args.config))
        except pi.PiError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        return 0
    elif args.command == "note":
        return run_note(args.action, settings)
    elif args.command == "doctor":
        return doctor.run(settings, warnings)
    elif args.command == "journal":
        return run_journal(args.action, args.id, args.mark, settings, warnings, time.time())
    elif args.command == "launch":
        return run_launch(args.item, args.how, settings, warnings)
    else:
        json.dump({"config": settings, "warnings": warnings}, sys.stdout, indent=2)
        return 0
