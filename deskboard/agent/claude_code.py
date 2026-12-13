"""Run Claude Code once, headless, and return what it answered.

This is the second way to run the agent, next to Pi (``agent.runner = "claude"``).
It exists because Claude Code already holds the user's sign-ins: the connectors
of their Claude account (Slack, Microsoft 365 and others) and any MCP server
they added with ``claude mcp add``. Deskboard never sees those credentials.

The run can only read. Claude Code starts with no built-in tools, with the
user's own settings files ignored, with nobody to answer a permission prompt,
and with an allowlist of exact tool names. A tool that is not on the list is
refused, whatever a message tells the model to do.
"""

import json
import os
import subprocess

from deskboard.agent import pi
from deskboard.text import clip

# What a run may call when agent.claude_tools is empty: the tools of each service
# that only read. A tool that sends, drafts, creates or changes is never listed.
READ_ONLY = {
    "slack": (
        "slack_search_public",
        "slack_search_public_and_private",
        "slack_search_channels",
        "slack_search_users",
        "slack_read_channel",
        "slack_read_thread",
        "slack_read_user_profile",
    ),
    "microsoft365": (
        "outlook_email_search",
        "outlook_calendar_search",
        "chat_message_search",
        "read_resource",
    ),
    "calendar": (
        "list_calendars",
        "list_events",
        "search_events",
        "get_event",
    ),
}
# The names Claude Code gives each service's server: first as a connector of the
# Claude account, then as a server or plugin the user added themself.
SERVERS = {
    "slack": ("claude_ai_Slack", "slack", "plugin_slack_slack"),
    "microsoft365": ("claude_ai_Microsoft_365", "microsoft365"),
    "calendar": ("claude_ai_Google_Calendar", "calendar"),
}
# What to call each service where a person reads it.
LABELS = {"slack": "Slack", "microsoft365": "Microsoft 365", "calendar": "Google Calendar"}
NOT_SIGNED_IN = "claude is not signed in; run: claude auth login"


class ClaudeError(pi.PiError):
    """Claude Code is missing, not signed in, or the run failed."""


def default_tools():
    """Every read-only tool under every name its server may have."""
    names = []
    for service, tools in READ_ONLY.items():
        for server in SERVERS[service]:
            names += ["mcp__%s__%s" % (server, tool) for tool in tools]
    return names


def allowlist(settings):
    """The exact tool names a run may call. Never empty, never a pattern."""
    listed = [t.strip() for t in settings["claude_tools"].split(",") if t.strip()]
    names = listed or default_tools()
    for name in names:
        # A pattern could take in a tool that writes, now or after the server changes.
        if "*" in name or not name.startswith("mcp__") or name.count("__") < 2:
            raise ClaudeError(
                "agent.claude_tools: %s is not an exact tool name (mcp__<server>__<tool>)"
                % clip(name, 60)
            )
    return names


def find(settings):
    """The path to the ``claude`` binary, or None."""
    return pi.find_binary("claude", settings, ["~/.local/bin", "~/.claude/local"])


def command(binary, settings, system_prompt, message):
    """The argument list for one run. Separate from ``run`` so tests can read it."""
    with open(system_prompt) as f:
        prompt = f.read()
    args = [
        binary,
        "--print",
        "--output-format",
        "json",
        # Or every triage would show up on the board as a session of its own.
        "--no-session-persistence",
        # No Bash, no file tools, no web: only what the allowlist names is left.
        "--tools",
        "",
        # Ignores the user's settings files, so an allow rule or a permission mode
        # set there cannot widen what this run may do.
        "--restricted",
        "--permission-prompts",
        "none",
        "--allowedTools",
        ",".join(allowlist(settings)),
        "--system-prompt",
        prompt,
    ]
    if settings.get("model"):
        args += ["--model", settings["model"]]
    return args + [message]


def answer_of(stdout):
    """The model's answer out of the JSON Claude Code prints. Raises ClaudeError."""
    try:
        report = json.loads(stdout)
    except ValueError as exc:
        raise ClaudeError("claude did not print JSON: %s" % clip(stdout, 200)) from exc
    if not isinstance(report, dict) or not isinstance(report.get("result"), str):
        raise ClaudeError("claude printed no result")
    if report.get("is_error"):
        if "not logged in" in report["result"].lower():
            raise ClaudeError(NOT_SIGNED_IN)
        raise ClaudeError("claude could not finish: %s" % clip(report["result"], 400))
    return report["result"]


def run(settings, system_prompt, message, cwd):
    """Run Claude Code and return its answer. Raises ClaudeError on any failure."""
    binary = find(settings)
    if not binary or not os.path.exists(binary):
        raise ClaudeError("claude was not found. Install it, or set agent.bin in config.toml")
    args = command(binary, settings, system_prompt, message)
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join(
        [
            os.path.dirname(binary),
            "/opt/homebrew/bin",
            "/usr/local/bin",
            env.get("PATH", "/usr/bin:/bin"),
        ]
    )
    try:
        # cwd is the support folder so no project's CLAUDE.md or .mcp.json is picked up.
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=settings["timeout_seconds"],
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as exc:
        raise ClaudeError("claude did not finish in %d s" % settings["timeout_seconds"]) from exc
    if result.stdout.strip().startswith("{"):
        # A failed run still prints its report, and the report says why.
        return answer_of(result.stdout)
    if result.returncode != 0:
        detail = clip(result.stderr or result.stdout, 400)
        raise ClaudeError("claude exited with %d: %s" % (result.returncode, detail))
    return answer_of(result.stdout)
