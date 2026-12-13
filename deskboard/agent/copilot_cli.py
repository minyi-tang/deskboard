"""Run the GitHub Copilot CLI once, headless, and return what it answered.

The third way to run the agent (``agent.runner = "copilot"``). Like Claude Code
it already holds the user's sign-ins: MCP servers and plugins added to Copilot,
of which Microsoft's Work IQ reads Teams, Outlook and the calendar of a work
account. Deskboard never sees those credentials.

Copilot has no single "only these tools" switch, so a run is fenced four ways:

- Every MCP server other than the ones named in ``agent.copilot_servers`` is
  switched off for the run. That takes away web search too, which a message
  could otherwise use to carry what the agent read out to a search engine.
- The shell, file writes, URL fetches and memory are denied by rule. Without
  that, Copilot runs a shell command it judges read-only without asking.
- No tool is ever allowed by rule, and a headless run cannot ask, so the only
  tools that run are the ones their server marks read-only.
- ``agent.copilot_tools``, when set, hides every tool that is not named in it.
"""

import json
import os
import re
import subprocess

from deskboard.agent import pi
from deskboard.text import clip

# Kinds of permission a run never has. A deny rule wins over everything else.
DENIED = ("shell", "write", "url", "memory")
# Runs are kept by Copilot like any session; the name says whose they are.
SESSION_NAME = "Deskboard"
PLAIN = re.compile(r"^[A-Za-z0-9_.-]+$")
LIST_TIMEOUT = 30


class CopilotError(pi.PiError):
    """Copilot is missing, has no server to read from, or the run failed."""


def names_in(settings, key):
    """The plain names listed under a setting. Raises on anything else."""
    names = [n.strip() for n in settings[key].split(",") if n.strip()]
    for name in names:
        # No pattern and no rule syntax: a name is passed to Copilot as it is.
        if not PLAIN.match(name):
            raise CopilotError("agent.%s: %s is not a plain name" % (key, clip(name, 60)))
    return names


def find(settings):
    """The path to the ``copilot`` binary, or None."""
    return pi.find_binary("copilot", settings)


def servers_in(text):
    """The names of the MCP servers ``copilot mcp list --json`` reports."""
    try:
        listed = json.loads(text)["mcpServers"]
    except (ValueError, KeyError, TypeError) as exc:
        raise CopilotError("copilot did not list its MCP servers") from exc
    if not isinstance(listed, dict):
        raise CopilotError("copilot did not list its MCP servers")
    return list(listed)


def command(binary, settings, system_prompt, message, configured):
    """The argument list for one run. ``configured`` is every MCP server Copilot has."""
    wanted = names_in(settings, "copilot_servers")
    if not wanted:
        raise CopilotError("agent.copilot_servers is empty: name the servers the agent may read")
    if not any(name in configured for name in wanted):
        raise CopilotError(
            "Copilot has no MCP server named %s. Add it to Copilot, or set agent.copilot_servers"
            % " or ".join(wanted)
        )
    with open(system_prompt) as f:
        prompt = f.read().rstrip() + "\n\n" + message
    args = [
        binary,
        "--prompt",
        prompt,
        "--output-format",
        "json",
        # No AGENTS.md, no question form, no download in the middle of a run.
        "--no-custom-instructions",
        "--no-ask-user",
        "--no-auto-update",
        "--name",
        SESSION_NAME,
    ]
    for kind in DENIED:
        args += ["--deny-tool", kind]
    for name in configured:
        if name not in wanted:
            if not PLAIN.match(name):
                raise CopilotError("Copilot has an MCP server whose name cannot be passed on")
            args += ["--disable-mcp-server", name]
    tools = names_in(settings, "copilot_tools")
    if tools:
        args += ["--available-tools"] + tools
    if settings.get("model"):
        args += ["--model", settings["model"]]
    return args + ["--silent"]


def answer_of(stdout):
    """The model's last answer out of the events Copilot prints. Raises CopilotError."""
    answer, exit_code = "", None
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        data = event.get("data")
        if event.get("type") == "assistant.message" and isinstance(data, dict):
            if isinstance(data.get("content"), str) and data["content"].strip():
                answer = data["content"]
        elif event.get("type") == "result":
            exit_code = event.get("exitCode")
    if exit_code not in (0, None):
        raise CopilotError("copilot could not finish: %s" % clip(answer or "no reason given", 400))
    if not answer:
        raise CopilotError("copilot printed no answer")
    return answer


def environment(binary):
    env = dict(os.environ)
    env["PATH"] = pi.search_path(binary, env.get("PATH"))
    return env


def run(settings, system_prompt, message, cwd):
    """Run Copilot and return its answer. Raises CopilotError on any failure."""
    binary = find(settings)
    if not binary or not os.path.exists(binary):
        raise CopilotError("copilot was not found. Install it, or set agent.bin in config.toml")
    env = environment(binary)
    # cwd is the support folder: no repository's instructions or .mcp.json, and
    # the board knows a session that ran there is not one of yours.
    common = {"capture_output": True, "text": True, "cwd": cwd, "env": env}
    try:
        listed = subprocess.run(
            [binary, "mcp", "list", "--json"],
            timeout=LIST_TIMEOUT,
            stdin=subprocess.DEVNULL,
            **common,
        )
        if listed.returncode != 0:
            raise CopilotError("copilot did not list its MCP servers")
        args = command(binary, settings, system_prompt, message, servers_in(listed.stdout))
        result = subprocess.run(
            args, timeout=settings["timeout_seconds"], stdin=subprocess.DEVNULL, **common
        )
    except subprocess.TimeoutExpired as exc:
        raise CopilotError("copilot did not finish in %d s" % settings["timeout_seconds"]) from exc
    if result.returncode != 0 and not result.stdout.strip():
        raise CopilotError(
            "copilot exited with %d: %s" % (result.returncode, clip(result.stderr, 400))
        )
    return answer_of(result.stdout)
