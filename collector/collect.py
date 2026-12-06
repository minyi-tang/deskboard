#!/usr/bin/env python3
"""Deskboard collector.

Reads local Claude session logs and GitHub (through the gh CLI), merges an
optional triage file written by the triage agent, and prints one JSON state
object on stdout. The page renders that object and nothing else.

No network calls except `gh`. No LLM calls.
"""
import datetime
import glob
import json
import os
import subprocess
import sys
import time

HOME = os.path.expanduser("~")
SUPPORT = os.path.join(HOME, "Library", "Application Support", "Deskboard")
PROJECTS = os.path.join(HOME, ".claude", "projects")
NOW = time.time()

SCAN_WINDOW = 24 * 3600       # only look at logs touched in the last day
WAITING_WINDOW = 24 * 3600    # a blocked session stays visible this long
DONE_WINDOW = 6 * 3600        # a finished turn stays in "Ready to review" this long
STALE_RUNNING = 2 * 3600      # a tool call pending longer than this is treated as abandoned
QUIET_AFTER = 180             # flag a running session with no output for this long
GITHUB_TTL = 300              # refresh GitHub at most every 5 minutes
TRIAGE_TTL = 2 * 3600         # ignore a triage file older than this

MARKERS = (b'"type":"user"', b'"type":"assistant"', b'"type":"custom-title"', b'"type":"pr-link"')
ASKING_TOOLS = {"AskUserQuestion": "Has a question for you", "ExitPlanMode": "Wants you to approve its plan"}
NUMBER_WORDS = ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve"]


def parse_ts(value):
    if not value:
        return None
    try:
        return datetime.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def clip(text, limit):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def first_sentence(text, limit=110):
    text = " ".join(str(text or "").split())
    for stop in (". ", "。", "! ", "? "):
        idx = text.find(stop)
        if 0 < idx < limit:
            return text[: idx + 1].strip()
    return clip(text, limit)


def repo_of(cwd):
    if not cwd:
        return None
    if "scratch-workspaces" in cwd:
        return None
    if "/.claude/worktrees/" in cwd:
        cwd = cwd.split("/.claude/worktrees/")[0]
    return os.path.basename(cwd.rstrip("/")) or None


def apply_plan_update(plan, args):
    """Replay an update_plan / TodoWrite call so we know the current step."""
    items = args.get("items") or args.get("todos")
    if isinstance(items, list):
        plan = [{"content": str(i.get("content", "")), "status": i.get("status", "pending")} for i in items if isinstance(i, dict)]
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


def parse_session(path):
    title = pr = cwd = first_prompt = None
    plan, pending = [], {}
    turn_start = last_ts = None
    last_kind = last_stop = None
    wrap = None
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
            kind = d.get("type")
            if kind == "custom-title":
                title = d.get("customTitle") or title
                continue
            if kind == "pr-link":
                pr = d.get("prUrl") or pr
                continue
            if kind not in ("user", "assistant") or d.get("isSidechain"):
                continue
            ts = parse_ts(d.get("timestamp"))
            if ts is None:
                continue
            cwd = d.get("cwd") or cwd
            msg = d.get("message") if isinstance(d.get("message"), dict) else {}
            content = msg.get("content")
            blocks = content if isinstance(content, list) else []
            if kind == "user":
                text = content if isinstance(content, str) else ""
                has_result = False
                for b in blocks:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "tool_result":
                        has_result = True
                        pending.pop(b.get("tool_use_id"), None)
                    elif b.get("type") == "text" and not text:
                        text = b.get("text", "")
                if text and not has_result and not d.get("isMeta"):
                    turn_start, wrap = ts, None
                    pending.clear()
                    if first_prompt is None and not text.lstrip().startswith("<"):
                        first_prompt = text
                last_kind, last_stop, last_ts = "user", None, ts
            else:
                for b in blocks:
                    if not isinstance(b, dict) or b.get("type") != "tool_use":
                        continue
                    name = str(b.get("name", ""))
                    args = b.get("input") if isinstance(b.get("input"), dict) else {}
                    pending[b.get("id")] = (name, ts, args)
                    if name.endswith("update_plan") or name == "TodoWrite":
                        plan = apply_plan_update(plan, args)
                    elif name.endswith("wrap_up"):
                        wrap = args
                last_kind, last_stop, last_ts = "assistant", msg.get("stop_reason"), ts
    if last_ts is None:
        return None

    age = NOW - last_ts
    session = {
        "id": os.path.splitext(os.path.basename(path))[0],
        "title": clip(title or first_prompt or "Untitled session", 64),
        "tool": "Claude",
        "repo": repo_of(cwd),
        "url": pr,
        "lastAt": last_ts,
        "startedAt": turn_start or last_ts,
    }

    asking = [(n, t, a) for (n, t, a) in pending.values() if n in ASKING_TOOLS]
    if asking:
        if age > WAITING_WINDOW:
            return None
        name, since, args = asking[-1]
        ask = ASKING_TOOLS[name]
        questions = args.get("questions")
        if isinstance(questions, list) and questions and isinstance(questions[0], dict):
            ask = questions[0].get("question") or ask
        session.update(status="waiting", ask=clip(ask, 120), since=since)
        return session

    if pending:
        if age > STALE_RUNNING:
            return None
        session["status"] = "running"
    elif last_kind == "assistant" and last_stop == "end_turn":
        if wrap and wrap.get("blocked") and wrap.get("ask"):
            if age > WAITING_WINDOW:
                return None
            session.update(status="waiting", ask=clip(wrap["ask"], 120), since=last_ts)
            return session
        if age > DONE_WINDOW:
            return None
        session["status"] = "done"
        session["finishedAt"] = last_ts
        if wrap and wrap.get("ask"):
            session["note"] = "Asks: " + clip(wrap["ask"], 100)
        elif wrap and wrap.get("recap"):
            session["note"] = first_sentence(wrap["recap"])
        return session
    else:
        if age > 600:
            return None
        session["status"] = "running"

    current = next((i for i, item in enumerate(plan) if item["status"] == "in_progress"), None)
    if current is not None:
        session["activity"] = clip(plan[current]["content"], 80)
        session["step"], session["total"] = current + 1, len(plan)
    if age > QUIET_AFTER:
        session["quietFor"] = age
    return session


def collect_agents():
    lanes = {"waiting": [], "running": [], "done": []}
    for path in glob.glob(os.path.join(PROJECTS, "*", "*.jsonl")):
        try:
            if NOW - os.path.getmtime(path) > SCAN_WINDOW:
                continue
        except OSError:
            continue
        session = parse_session(path)
        if session:
            lanes[session.pop("status")].append(session)
    lanes["waiting"].sort(key=lambda s: s.get("since", 0))
    # Quiet sessions first: those are the ones that may have died.
    lanes["running"].sort(key=lambda s: (-(s.get("quietFor") or 0), -s["lastAt"]))
    lanes["done"].sort(key=lambda s: -s.get("finishedAt", 0))
    return lanes


GITHUB_QUERY = """
query {
  mine: search(query: "is:pr is:open author:@me archived:false", type: ISSUE, first: 50) {
    issueCount
    nodes { ... on PullRequest { title url isDraft createdAt updatedAt reviewDecision
      repository { name nameWithOwner }
      commits(last: 1) { nodes { commit { statusCheckRollup { state } } } } } }
  }
  review: search(query: "is:pr is:open review-requested:@me archived:false", type: ISSUE, first: 20) {
    issueCount
    nodes { ... on PullRequest { title url createdAt repository { name nameWithOwner } } }
  }
  assigned: search(query: "is:issue is:open assignee:@me archived:false", type: ISSUE, first: 20) {
    issueCount
    nodes { ... on Issue { title url createdAt repository { name nameWithOwner } } }
  }
}
"""


def fetch_github():
    env = dict(os.environ)
    env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:" + env.get("PATH", "/usr/bin:/bin")
    out = subprocess.run(["gh", "api", "graphql", "-f", "query=" + GITHUB_QUERY],
                         capture_output=True, text=True, timeout=25, env=env)
    if out.returncode != 0:
        raise RuntimeError(clip(out.stderr or "gh failed", 160))
    data = json.loads(out.stdout)["data"]

    def item(node):
        created = parse_ts(node.get("createdAt"))
        return {"title": clip(node.get("title"), 80), "url": node.get("url"),
                "repo": (node.get("repository") or {}).get("name"), "createdAt": created}

    failing, changes, approved, drafts = [], [], [], 0
    for node in data["mine"]["nodes"]:
        if not node:
            continue
        if node.get("isDraft"):
            drafts += 1
        commits = ((node.get("commits") or {}).get("nodes") or [{}])
        rollup = ((commits[-1].get("commit") or {}).get("statusCheckRollup") or {}).get("state")
        if rollup in ("FAILURE", "ERROR"):
            failing.append(dict(item(node), draft=bool(node.get("isDraft"))))
        if node.get("reviewDecision") == "CHANGES_REQUESTED":
            changes.append(item(node))
        elif node.get("reviewDecision") == "APPROVED" and rollup not in ("FAILURE", "ERROR"):
            approved.append(item(node))
    return {
        "fetchedAt": NOW,
        "openPRs": data["mine"]["issueCount"],
        "drafts": drafts,
        "failing": failing,
        "changesRequested": changes,
        "approved": approved,
        "reviewRequested": [item(n) for n in data["review"]["nodes"] if n],
        "reviewRequestedCount": data["review"]["issueCount"],
        "assigned": [item(n) for n in data["assigned"]["nodes"] if n],
        "assignedCount": data["assigned"]["issueCount"],
    }


def collect_github():
    cache_path = os.path.join(SUPPORT, "github.json")
    cached = None
    try:
        with open(cache_path) as f:
            cached = json.load(f)
    except (OSError, ValueError):
        pass
    if cached and NOW - cached.get("fetchedAt", 0) < GITHUB_TTL:
        return cached
    try:
        fresh = fetch_github()
    except Exception as exc:  # keep showing the last good data, but say it is stale
        if cached:
            cached["error"] = clip(exc, 160)
            return cached
        return {"error": clip(exc, 160)}
    os.makedirs(SUPPORT, exist_ok=True)
    with open(cache_path, "w") as f:
        json.dump(fresh, f)
    return fresh


def load_triage():
    try:
        with open(os.path.join(SUPPORT, "triage.json")) as f:
            triage = json.load(f)
    except (OSError, ValueError):
        return None
    generated = parse_ts(triage.get("generatedAt")) if isinstance(triage.get("generatedAt"), str) else triage.get("generatedAt")
    if not generated or NOW - generated > TRIAGE_TTL:
        return None
    triage["generatedAt"] = generated
    return triage


def minutes(seconds):
    m = max(1, int(seconds // 60))
    if m < 60:
        return "%d min" % m
    return "%d h %d min" % (m // 60, m % 60) if m % 60 else "%d h" % (m // 60)


def build_needs_you(agents, github, triage):
    items = []
    for s in agents["waiting"]:
        where = "Claude in %s" % s["repo"] if s.get("repo") else "A Claude session"
        items.append({
            "source": "agent", "blocking": True, "title": s["ask"],
            "detail": "%s (%s) has been paused for %s." % (where, s["title"], minutes(NOW - s.get("since", NOW))),
            "action": "Open" if s.get("url") else None, "url": s.get("url"),
        })
    for entry in (triage or {}).get("needsYou") or []:
        if isinstance(entry, dict) and entry.get("title"):
            items.append({
                "source": str(entry.get("source", "mail")).lower(), "blocking": False,
                "title": clip(entry["title"], 90), "detail": clip(entry.get("detail"), 160),
                "action": entry.get("action"), "url": entry.get("url"),
            })
    if "error" not in github or github.get("fetchedAt"):
        for pr in github.get("reviewRequested") or []:
            items.append({"source": "github", "blocking": False, "title": "Review: " + pr["title"],
                          "detail": "Your review was requested in %s." % pr["repo"], "action": "Review", "url": pr["url"]})
        for pr in github.get("changesRequested") or []:
            items.append({"source": "github", "blocking": False, "title": "Changes requested: " + pr["title"],
                          "detail": "A reviewer asked for changes in %s." % pr["repo"], "action": "Open", "url": pr["url"]})
        failing = [p for p in github.get("failing") or [] if not p.get("draft")]
        if len(failing) > 2:
            # Many red PRs are one problem to look at, not many; the GitHub tile lists them.
            repos = sorted({p["repo"] for p in failing if p.get("repo")})
            items.append({"source": "github", "blocking": False,
                          "title": "Checks are failing on %d of your pull requests" % len(failing),
                          "detail": "In %s. The GitHub panel lists them." % ", ".join(repos[:3]),
                          "action": "Open", "url": "https://github.com/pulls?q=is%3Apr+is%3Aopen+author%3A%40me+status%3Afailure"})
        else:
            for pr in failing:
                items.append({"source": "github", "blocking": False, "title": "Checks are failing: " + pr["title"],
                              "detail": "Your pull request in %s has failing checks." % pr["repo"], "action": "Open", "url": pr["url"]})
    return items


def headline(needs, agents):
    blocking = sum(1 for n in needs if n.get("blocking"))
    count = len(needs)
    word = NUMBER_WORDS[count] if count < len(NUMBER_WORDS) else str(count)
    if count == 0:
        running = len(agents["running"])
        if running:
            w = NUMBER_WORDS[running] if running < len(NUMBER_WORDS) else str(running)
            return "Nothing needs you. %s agent%s working." % (w, " is" if running == 1 else "s are")
        return "Nothing needs you right now."
    text = "%s thing%s you." % (word, " needs" if count == 1 else "s need")
    if blocking == 1:
        text += " One is holding up an agent."
    elif blocking > 1:
        w = NUMBER_WORDS[blocking] if blocking < len(NUMBER_WORDS) else str(blocking)
        text += " %s are holding up agents." % w
    return text


def main():
    agents = collect_agents()
    github = collect_github()
    triage = load_triage()
    needs = build_needs_you(agents, github, triage)
    repos = {s.get("repo") for lane in agents.values() for s in lane if s.get("repo")}
    state = {
        "generatedAt": NOW,
        "headline": (triage or {}).get("headline") if triage and not agents["waiting"] and (triage or {}).get("headline") else headline(needs, agents),
        "needsYou": needs,
        "agents": dict(agents, total=sum(len(v) for v in agents.values()), repos=len(repos)),
        "github": github,
        "today": (triage or {}).get("today"),
        "canWait": (triage or {}).get("canWait"),
        "leftOut": (triage or {}).get("leftOut"),
        "sources": {"agents": True, "github": "error" not in github, "triage": bool(triage)},
    }
    json.dump(state, sys.stdout)


if __name__ == "__main__":
    main()
