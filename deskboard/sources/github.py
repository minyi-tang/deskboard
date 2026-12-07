"""Source: GitHub, through the ``gh`` CLI the user is already signed in to.

One GraphQL call covers the user's open pull requests, review requests and
assigned issues. The answer is cached in the support folder so the board can
refresh every few seconds without calling GitHub each time. When a fetch
fails, the last good answer is kept and marked with ``error``.
"""

import datetime
import json
import os
import subprocess

from deskboard.text import clip, parse_ts

CACHE_FILE = "github.json"

QUERY = """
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
  merged: search(query: "is:pr is:merged author:@me merged:>=SINCE", type: ISSUE, first: 30) {
    nodes { ... on PullRequest { title url createdAt mergedAt repository { name nameWithOwner } } }
  }
}
"""
# GitHub reads the date in UTC. Two days back covers "today" in every time zone; the
# end-of-day note keeps only what was merged since local midnight.
MERGED_SINCE_SECONDS = 2 * 86400

RED = ("FAILURE", "ERROR")


def item(node):
    return {
        "title": clip(node.get("title"), 80),
        "url": node.get("url"),
        "repo": (node.get("repository") or {}).get("name"),
        "createdAt": parse_ts(node.get("createdAt")),
    }


def rollup_of(node):
    commits = (node.get("commits") or {}).get("nodes") or [{}]
    commit = (commits[-1] or {}).get("commit") or {}
    return (commit.get("statusCheckRollup") or {}).get("state")


def merged_item(node):
    return dict(item(node), mergedAt=parse_ts(node.get("mergedAt")))


def query(now):
    """The GraphQL query, asking for pull requests merged in the last two days."""
    since = datetime.datetime.fromtimestamp(now - MERGED_SINCE_SECONDS, datetime.timezone.utc)
    return QUERY.replace("SINCE", since.strftime("%Y-%m-%d"))


def count_of(search):
    """GitHub's count for a search as a whole number; anything else is 0."""
    count = search.get("issueCount")
    return count if isinstance(count, int) and not isinstance(count, bool) and count >= 0 else 0


def summarize(data, now):
    """The GraphQL ``data`` object reduced to what the board shows."""
    failing, changes, approved, drafts = [], [], [], 0
    for node in data["mine"]["nodes"]:
        if not node:
            continue
        if node.get("isDraft"):
            drafts += 1
        red = rollup_of(node) in RED
        if red:
            failing.append(dict(item(node), draft=bool(node.get("isDraft"))))
        if node.get("reviewDecision") == "CHANGES_REQUESTED":
            changes.append(item(node))
        elif node.get("reviewDecision") == "APPROVED" and not red:
            approved.append(item(node))
    return {
        "fetchedAt": now,
        "openPRs": count_of(data["mine"]),
        "drafts": drafts,
        "failing": failing,
        "changesRequested": changes,
        "approved": approved,
        "reviewRequested": [item(n) for n in data["review"]["nodes"] if n],
        "reviewRequestedCount": count_of(data["review"]),
        "assigned": [item(n) for n in data["assigned"]["nodes"] if n],
        "assignedCount": count_of(data["assigned"]),
        # Not drawn in the GitHub panel: the end-of-day note lists what was merged today.
        "merged": [merged_item(n) for n in (data.get("merged") or {}).get("nodes") or [] if n],
    }


def fetch(now):
    env = dict(os.environ)
    # The board starts from Finder, where PATH lacks Homebrew.
    env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:" + env.get("PATH", "/usr/bin:/bin")
    out = subprocess.run(
        ["gh", "api", "graphql", "-f", "query=" + query(now)],
        capture_output=True,
        text=True,
        timeout=25,
        env=env,
    )
    if out.returncode != 0:
        raise RuntimeError(clip(out.stderr or "gh failed", 160))
    return summarize(json.loads(out.stdout)["data"], now)


def collect(now, settings, support, fetcher=fetch):
    """The cached summary if it is fresh, else a new one. Never raises."""
    if not settings["enabled"]:
        return {"disabled": True}
    cache_path = os.path.join(support, CACHE_FILE)
    cached = None
    try:
        with open(cache_path) as f:
            cached = json.load(f)
    except (OSError, ValueError):
        cached = None
    if not isinstance(cached, dict):
        cached = None
    if cached and now - cached.get("fetchedAt", 0) < settings["refresh_seconds"]:
        return cached
    try:
        fresh = fetcher(now)
    except Exception as exc:  # noqa: BLE001 - any failure means "show the last good data"
        if cached:
            cached["error"] = clip(exc, 160)
            return cached
        return {"error": clip(exc, 160)}
    os.makedirs(support, exist_ok=True)
    with open(cache_path, "w") as f:
        json.dump(fresh, f)
    return fresh
