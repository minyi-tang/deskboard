"""Source: local GitHub Copilot session logs.

The Copilot CLI and the Copilot desktop app keep one folder per session in
``~/.copilot/session-state/<session id>/``: ``workspace.yaml`` (name,
repository) and ``events.jsonl`` (one event per line). This reads them and
decides, for each recent session, whether it is waiting on the user, running,
or finished and ready to review. Nothing here calls a model or the network.

Status rules (docs/architecture.md has the table):

- an unanswered ``ask_user`` or ``exit_plan_mode`` call, or an unanswered
  permission request, means waiting;
- a turn in progress means running, until it is so old it was abandoned;
- a ``session.task_complete`` event, or a turn that ended with a reply and no
  tool call, is ready to review for a few hours;
- a turn cut short by an abort or by the session closing is not shown.
"""

import glob
import json
import os

from deskboard import paths
from deskboard.text import clip, first_sentence, https, openable, parse_ts

# Copilot writes compact JSON with "type" first, so a line's kind can be read
# from its first bytes. Everything else is skipped unparsed: logs are large.
KINDS = (
    "session.start",
    "session.info",
    "session.resume",
    "session.shutdown",
    "session.task_complete",
    "user.message",
    "assistant.turn_start",
    "assistant.turn_end",
    "assistant.message",
    "tool.execution_start",
    "tool.execution_complete",
    "permission.requested",
    "permission.completed",
    "abort",
)
PREFIXES = tuple(('{"type":"%s"' % kind).encode() for kind in KINDS)
ASKING_TOOLS = {
    "ask_user": "Has a question for you",
    "exit_plan_mode": "Wants you to approve its plan",
}
PERMISSION_ASKS = {
    "shell": "Wants your permission to run a command",
    "read": "Wants your permission to read a file",
    "url": "Wants your permission to open a link",
    "custom-tool": "Wants your permission to use a tool",
}
# A turn with no tool call pending that has been silent this long is treated
# as gone: the process died without writing a shutdown event.
MID_TURN_SECONDS = 600
# Sessions that run in the cloud log a link to their task page here.
TASK_LINK = "https://github.com/"
# What the Copilot app calls a session nobody has named. It says nothing about the
# session, so it is not a title: the board shows what the session was asked instead.
PLACEHOLDER_NAMES = ("new session",)


def read_workspace(path):
    """The top-level ``key: value`` pairs of a workspace.yaml, as strings.

    The standard library has no YAML reader and this file is flat, so plain
    scalars, quoted scalars and block scalars are all that is handled.
    """
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return out
    block = None
    for line in lines:
        if block is not None and (not line.strip() or line[:1] in " \t"):
            out[block] = (out[block] + " " + line.strip()).strip()
            continue
        block = None
        key, sep, value = line.partition(":")
        if not sep or not key or key[:1] in " \t#-":
            continue
        value = value.strip()
        if value[:1] in "|>":
            block, value = key, ""
        elif len(value) >= 2 and value[0] == value[-1] == "'":
            value = value[1:-1].replace("''", "'")
        elif len(value) >= 2 and value[0] == value[-1] == '"':
            try:
                value = str(json.loads(value))
            except ValueError:
                value = value[1:-1]
        out[key] = value
    return out


def repo_of(workspace, context):
    """The repository a session ran in, or None when it ran outside one."""
    name = workspace.get("repository") or context.get("repository")
    root = workspace.get("git_root") or context.get("gitRoot")
    for value in (name, root):
        if value and isinstance(value, str):
            return os.path.basename(value.rstrip("/")) or None
    return None


def title_of(workspace, facts):
    """What the board calls a session: its name, or else what the person first asked it."""
    name = workspace.get("name") or ""
    if name.strip().lower() in PLACEHOLDER_NAMES:
        name = ""
    return name or facts["first_prompt"] or "Untitled session"


def read_log(path):
    """One pass over an events file. Returns the facts ``classify`` needs, or None."""
    facts = {
        "context": {},
        "url": None,
        "first_prompt": None,
        "pending": {},
        "permissions": {},
        # None: nothing yet. "turn": working. "done": finished. "stopped": cut short.
        "phase": None,
        "turn_start": None,
        "last_tools": None,
        "finished_at": None,
        "summary": None,
        "last_ts": None,
    }
    try:
        with open(path, "rb") as handle:
            for raw in handle:
                if not raw.startswith(PREFIXES):
                    continue
                try:
                    event = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    read_event(event, facts)
    except OSError:
        return None
    return facts if facts["last_ts"] is not None else None


def read_event(event, facts):
    kind = event.get("type")
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    ts = parse_ts(event.get("timestamp"))
    if ts is None:
        return
    # Sub-agents write to the same file; the parent's own tool call covers them.
    if event.get("agentId") or data.get("parentToolCallId"):
        return
    pending, permissions = facts["pending"], facts["permissions"]

    if kind == "session.start":
        if isinstance(data.get("context"), dict):
            facts["context"] = data["context"]
    elif kind == "session.info":
        url = data.get("url")
        if isinstance(url, str) and url.startswith(TASK_LINK):
            facts["url"] = https(url)
    elif kind == "user.message":
        # A steering message lands inside the running turn; anything else starts one.
        if data.get("delivery") != "steering":
            facts.update(phase="turn", turn_start=ts, summary=None, last_tools=None)
            pending.clear()
            permissions.clear()
        text = data.get("content")
        # Only the person's own prompts carry no "source".
        if facts["first_prompt"] is None and not data.get("source") and isinstance(text, str):
            if text.strip() and not text.lstrip().startswith("<"):
                facts["first_prompt"] = text
    elif kind == "assistant.turn_start":
        if facts["phase"] != "turn":
            # The agent woke itself, for example when a background command finished.
            facts.update(phase="turn", turn_start=ts, summary=None)
        facts["last_tools"] = None
    elif kind == "assistant.message":
        requests = data.get("toolRequests")
        facts["last_tools"] = len(requests) if isinstance(requests, list) else 0
    elif kind == "assistant.turn_end":
        # A model step that asked for no tool is the reply that ends the turn.
        if facts["phase"] == "turn" and facts["last_tools"] == 0:
            facts.update(phase="done", finished_at=ts)
    elif kind == "session.task_complete":
        facts.update(phase="done", finished_at=ts, summary=data.get("summary"))
    elif kind == "tool.execution_start":
        args = data.get("arguments") if isinstance(data.get("arguments"), dict) else {}
        pending[data.get("toolCallId")] = (str(data.get("toolName", "")), ts, args)
    elif kind == "tool.execution_complete":
        pending.pop(data.get("toolCallId"), None)
    elif kind == "permission.requested":
        request = data.get("permissionRequest")
        request = request if isinstance(request, dict) else {}
        permissions[data.get("requestId")] = (str(request.get("kind", "")), ts)
    elif kind == "permission.completed":
        permissions.pop(data.get("requestId"), None)
    elif kind in ("abort", "session.shutdown"):
        # Whatever was pending died with the turn or the process.
        pending.clear()
        permissions.clear()
        if facts["phase"] == "turn":
            facts["phase"] = "stopped"
    facts["last_ts"] = ts


def classify(session_id, facts, workspace, now, settings):
    """Turn a log's facts into a session dict with a ``status``, or None to drop it."""
    waiting_window = settings["waiting_window_hours"] * 3600
    last_ts = facts["last_ts"]
    age = now - last_ts
    session = {
        "id": session_id,
        "title": clip(title_of(workspace, facts), 64),
        "tool": "Copilot",
        "repo": repo_of(workspace, facts["context"]),
        "url": facts["url"],
        # A Copilot id has the same UUID shape as a Claude one, so ``app`` is what
        # keeps the shell from offering it to the Claude app: the GitHub Copilot
        # app opens it, through ghapp://sessions/<id>. GitHub documents that link
        # for local sessions only, not for an agent task in the cloud, so a
        # session with a task page keeps that page as the one thing it opens.
        "session": None if facts["url"] else openable(session_id),
        "app": "copilot",
        "lastAt": last_ts,
        "startedAt": facts["turn_start"] or last_ts,
    }

    asks = []
    for name, since, args in facts["pending"].values():
        if name in ASKING_TOOLS:
            question = args.get("question")
            text = question if isinstance(question, str) and question.strip() else None
            asks.append((since, text or ASKING_TOOLS[name]))
    for kind, since in facts["permissions"].values():
        asks.append((since, PERMISSION_ASKS.get(kind, "Wants your permission to continue")))
    if asks:
        since, ask = max(asks)
        if now - since > waiting_window:
            return None
        session.update(status="waiting", ask=clip(ask, 120), since=since)
        return session

    if facts["phase"] == "done":
        finished = facts["finished_at"]
        if now - finished > settings["done_window_hours"] * 3600:
            return None
        session.update(status="done", finishedAt=finished)
        if facts["summary"] and isinstance(facts["summary"], str):
            session["note"] = first_sentence(facts["summary"])
        return session

    if facts["phase"] != "turn":
        return None
    limit = settings["stale_running_hours"] * 3600 if facts["pending"] else MID_TURN_SECONDS
    if age > limit:
        return None
    session["status"] = "running"
    if age > settings["quiet_after_seconds"]:
        session["quietFor"] = age
    return session


def own_run(workspace):
    """Whether Deskboard's own agent made this session: it ran in the support folder."""
    cwd = workspace.get("cwd")
    if not cwd:
        return False
    return os.path.realpath(cwd) == os.path.realpath(paths.support_dir())


def parse_session(folder, now, settings):
    facts = read_log(os.path.join(folder, "events.jsonl"))
    if facts is None:
        return None
    workspace = read_workspace(os.path.join(folder, "workspace.yaml"))
    if own_run(workspace):
        return None
    return classify(os.path.basename(folder), facts, workspace, now, settings)


def collect(now, settings):
    """All recent sessions, grouped into the three lanes the board shows."""
    lanes = {"waiting": [], "running": [], "done": []}
    if not settings["enabled"]:
        return lanes
    ignored = set(settings["ignore_repos"])
    root = os.path.expanduser(settings["sessions_dir"])
    for path in glob.glob(os.path.join(glob.escape(root), "*", "events.jsonl")):
        try:
            if now - os.path.getmtime(path) > settings["scan_window_hours"] * 3600:
                continue
            session = parse_session(os.path.dirname(path), now, settings)
        except (OSError, ValueError, TypeError, AttributeError):
            # A log in a shape this reader does not know must not stop the board.
            continue
        if session and session.get("repo") not in ignored:
            lanes[session.pop("status")].append(session)
    return lanes
