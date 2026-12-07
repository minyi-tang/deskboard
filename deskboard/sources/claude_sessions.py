"""Source: local Claude session logs.

Reads ``~/.claude/projects/*/*.jsonl`` and decides, for each recent session,
whether it is waiting on the user, running, or finished and ready to review.
Nothing here calls a model or the network.

Status rules (docs/architecture.md has the table):

- a pending AskUserQuestion or ExitPlanMode call means waiting;
- a pending call the permission hook recorded a prompt for means waiting;
- any other pending tool call means running, until it is so old it was abandoned;
- a finished turn whose wrap-up says it is blocked means waiting;
- any other finished turn is ready to review for a few hours.
"""

import glob
import json
import os
import re

from deskboard.text import clip, first_sentence, parse_ts

# Lines without one of these are skipped before JSON parsing: logs are large.
MARKERS = (
    b'"type":"user"',
    b'"type":"assistant"',
    b'"type":"custom-title"',
    b'"type":"pr-link"',
)
ASKING_TOOLS = {
    "AskUserQuestion": "Has a question for you",
    "ExitPlanMode": "Wants you to approve its plan",
}
# The log does not say that a call is stopped at a permission prompt: the
# decision is only written with the tool's result. The opt-in hook
# (deskboard.permission_hook) leaves one small file per session here instead.
PROMPTS_DIR = "permission-prompts"
# A session id becomes a file name, so it must look like one.
PROMPT_FILE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
# The hook fires after the call is logged, on the same clock. The slack only
# covers rounding; wider, and a later call of the same tool could match.
PROMPT_SLACK_SECONDS = 2
# With no tool call pending and no finished turn, a session this recent is
# still mid-turn; older than this it is treated as gone.
MID_TURN_SECONDS = 600
# The only shape of session id the shell will open. A log's file name is the id,
# and a file name is not something to trust: anything else gets no Open action.
SESSION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def repo_of(cwd):
    """The repository a session ran in, from its working directory."""
    if not cwd or "scratch-workspaces" in cwd:
        return None
    if "/.claude/worktrees/" in cwd:
        cwd = cwd.split("/.claude/worktrees/")[0]
    return os.path.basename(cwd.rstrip("/")) or None


def openable(session_id):
    """The id in the form the shell opens, or None when it is not a session id."""
    if not isinstance(session_id, str):
        return None
    session_id = session_id.lower()
    return session_id if SESSION_ID.fullmatch(session_id) else None


def apply_plan_update(plan, args):
    """Replay an update_plan / TodoWrite call so we know the current step."""
    items = args.get("items") or args.get("todos")
    if isinstance(items, list):
        plan = [
            {
                "content": str(i.get("content", "")),
                "status": i.get("status", "pending"),
            }
            for i in items
            if isinstance(i, dict)
        ]
    if args.get("advance"):
        for idx, item in enumerate(plan):
            if item["status"] == "in_progress":
                item["status"] = "completed"
                if idx + 1 < len(plan) and plan[idx + 1]["status"] == "pending":
                    plan[idx + 1]["status"] = "in_progress"
                break
    for n in args.get("done") or []:
        if isinstance(n, int) and 1 <= n <= len(plan):
            plan[n - 1]["status"] = "completed"
    start = args.get("start")
    if isinstance(start, int) and 1 <= start <= len(plan):
        plan[start - 1]["status"] = "in_progress"
    return plan


def read_log(path):
    """One pass over a log. Returns the facts ``classify`` needs, or None."""
    facts = {
        "title": None,
        "pr": None,
        "cwd": None,
        "first_prompt": None,
        "plan": [],
        "pending": {},
        "turn_start": None,
        "last_ts": None,
        "last_kind": None,
        "last_stop": None,
        "wrap": None,
    }
    try:
        handle = open(path, "rb")
    except OSError:
        return None
    with handle:
        for raw in handle:
            if not any(m in raw for m in MARKERS):
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            if isinstance(d, dict):
                read_line(d, facts)
    return facts if facts["last_ts"] is not None else None


def read_line(d, facts):
    kind = d.get("type")
    if kind == "custom-title":
        facts["title"] = d.get("customTitle") or facts["title"]
        return
    if kind == "pr-link":
        facts["pr"] = d.get("prUrl") or facts["pr"]
        return
    if kind not in ("user", "assistant") or d.get("isSidechain"):
        return
    ts = parse_ts(d.get("timestamp"))
    if ts is None:
        return
    facts["cwd"] = d.get("cwd") or facts["cwd"]
    msg = d.get("message") if isinstance(d.get("message"), dict) else {}
    content = msg.get("content")
    blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
    pending = facts["pending"]
    if kind == "user":
        text = content if isinstance(content, str) else ""
        has_result = False
        for b in blocks:
            if b.get("type") == "tool_result":
                has_result = True
                pending.pop(b.get("tool_use_id"), None)
            elif b.get("type") == "text" and not text:
                text = b.get("text", "")
        if text and not has_result and not d.get("isMeta"):
            # A real prompt starts a new turn: earlier calls and wrap-ups are history.
            facts["turn_start"], facts["wrap"] = ts, None
            pending.clear()
            if facts["first_prompt"] is None and not text.lstrip().startswith("<"):
                facts["first_prompt"] = text
        facts["last_kind"], facts["last_stop"] = "user", None
    else:
        for b in blocks:
            if b.get("type") != "tool_use":
                continue
            name = str(b.get("name", ""))
            args = b.get("input") if isinstance(b.get("input"), dict) else {}
            pending[b.get("id")] = (name, ts, args)
            if name.endswith("update_plan") or name == "TodoWrite":
                facts["plan"] = apply_plan_update(facts["plan"], args)
            elif name.endswith("wrap_up"):
                facts["wrap"] = args
        facts["last_kind"], facts["last_stop"] = "assistant", msg.get("stop_reason")
    facts["last_ts"] = ts


def prompt_path(support, session_id):
    return os.path.join(support, PROMPTS_DIR, session_id + ".json")


def read_prompt(support, session_id):
    """The permission prompt the hook last recorded for a session, or None.

    The file is written by another process, so nothing in it is trusted.
    """
    if not support or not PROMPT_FILE_ID.fullmatch(session_id):
        return None
    try:
        with open(prompt_path(support, session_id)) as f:
            prompt = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(prompt, dict):
        return None
    at, tool = prompt.get("at"), prompt.get("tool")
    if not isinstance(at, (int, float)) or isinstance(at, bool):
        return None
    if not isinstance(tool, str) or not tool:
        return None
    return {"at": at, "tool": tool}


def prompted_call(pending, prompt):
    """The pending call a recorded prompt is about, or None when it is stale.

    An answered prompt leaves its file behind, so the file alone proves
    nothing: the call it names must still be pending, and must have been made
    before the prompt. A later call of the same tool was not prompted for.
    """
    if not prompt:
        return None
    for name, ts, _ in pending.values():
        if name == prompt["tool"] and ts <= prompt["at"] + PROMPT_SLACK_SECONDS:
            return name
    return None


def classify(session_id, facts, now, settings, prompt=None):
    """Turn a log's facts into a session dict with a ``status``, or None to drop it.

    ``prompt`` is what ``read_prompt`` returned for this session.
    """
    waiting_window = settings["waiting_window_hours"] * 3600
    done_window = settings["done_window_hours"] * 3600
    stale_running = settings["stale_running_hours"] * 3600
    last_ts = facts["last_ts"]
    age = now - last_ts
    wrap = facts["wrap"]
    session = {
        "id": session_id,
        "title": clip(facts["title"] or facts["first_prompt"] or "Untitled session", 64),
        "tool": "Claude",
        "repo": repo_of(facts["cwd"]),
        "url": facts["pr"],
        "session": openable(session_id),
        "lastAt": last_ts,
        "startedAt": facts["turn_start"] or last_ts,
    }

    asking = [c for c in facts["pending"].values() if c[0] in ASKING_TOOLS]
    if asking:
        if age > waiting_window:
            return None
        name, since, args = asking[-1]
        ask = ASKING_TOOLS[name]
        questions = args.get("questions")
        if isinstance(questions, list) and questions and isinstance(questions[0], dict):
            ask = questions[0].get("question") or ask
        session.update(status="waiting", ask=clip(ask, 120), since=since)
        return session

    tool = prompted_call(facts["pending"], prompt)
    if tool:
        if now - prompt["at"] > waiting_window:
            return None
        ask = "Wants permission to use " + clip(tool, 60)
        session.update(status="waiting", ask=ask, since=prompt["at"])
        return session

    if facts["pending"]:
        if age > stale_running:
            return None
        session["status"] = "running"
    elif facts["last_kind"] == "assistant" and facts["last_stop"] == "end_turn":
        if wrap and wrap.get("blocked") and wrap.get("ask"):
            if age > waiting_window:
                return None
            session.update(status="waiting", ask=clip(wrap["ask"], 120), since=last_ts)
            return session
        if age > done_window:
            return None
        session.update(status="done", finishedAt=last_ts)
        if wrap and wrap.get("ask"):
            session["note"] = "Asks: " + clip(wrap["ask"], 100)
        elif wrap and wrap.get("recap"):
            session["note"] = first_sentence(wrap["recap"])
        return session
    else:
        if age > MID_TURN_SECONDS:
            return None
        session["status"] = "running"

    plan = facts["plan"]
    current = next((i for i, p in enumerate(plan) if p["status"] == "in_progress"), None)
    if current is not None:
        session["activity"] = clip(plan[current]["content"], 80)
        session["step"], session["total"] = current + 1, len(plan)
    if age > settings["quiet_after_seconds"]:
        session["quietFor"] = age
    return session


def parse_session(path, now, settings, support=None):
    facts = read_log(path)
    if facts is None:
        return None
    session_id = os.path.splitext(os.path.basename(path))[0]
    prompt = read_prompt(support, session_id) if facts["pending"] else None
    return classify(session_id, facts, now, settings, prompt)


def log_paths(settings):
    root = os.path.expanduser(settings["projects_dir"])
    return glob.glob(os.path.join(root, "*", "*.jsonl"))


def collect(now, settings, support=None):
    """All recent sessions, grouped into the three lanes the board shows.

    ``support`` is the support folder, where the permission hook leaves its
    files. Without it, or without the hook, a prompt shows as running.
    """
    lanes = {"waiting": [], "running": [], "done": []}
    if not settings["enabled"]:
        return lanes
    ignored = set(settings["ignore_repos"])
    for path in log_paths(settings):
        try:
            if now - os.path.getmtime(path) > settings["scan_window_hours"] * 3600:
                continue
        except OSError:
            continue
        session = parse_session(path, now, settings, support)
        if session and session.get("repo") not in ignored:
            lanes[session.pop("status")].append(session)
    lanes["waiting"].sort(key=lambda s: s.get("since", 0))
    # Quiet sessions first: those are the ones that may have died.
    lanes["running"].sort(key=lambda s: (-(s.get("quietFor") or 0), -s["lastAt"]))
    lanes["done"].sort(key=lambda s: -s.get("finishedAt", 0))
    return lanes
