"""``python3 -m deskboard doctor``: check each part of the setup and say how to fix it.

Setup has parts that fail quietly: the Python version, the ``gh`` login, Pi, its
provider login, each MCP server's sign-in. Every check here reads status only,
and prints one line: ``ok``, or what is wrong and the command that fixes it.

Nothing a tool prints is shown. ``gh auth status`` and Pi's own commands can
print account names, server errors and tokens, so a check reads the exit code
or a known field and writes its own sentence. Names in the output come from the
user's config, never from a tool's answer.
"""

import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys

from deskboard import paths
from deskboard.agent import claude_code, copilot_cli, pi
from deskboard.text import clip

MIN_PYTHON = (3, 11)

OK = "ok"  # works
FIX = "fix"  # an enabled feature needs it: the exit code is 1
NOTE = "note"  # worth knowing, but nothing that is switched on depends on it
OFF = "off"  # the feature is switched off in config.toml

EXTRA_PATH = ["/opt/homebrew/bin", "/usr/local/bin"]
# Only a name of this shape is put into a suggested command.
SAFE_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")
PI_INSTALL = "npm install -g @earendil-works/pi-coding-agent"


def result(name, status, detail):
    return {"name": name, "status": status, "detail": detail}


def find_tool(name, settings):
    """The path to ``gh`` or to a runner the way the board would find it, or None."""
    finders = {"pi": pi.find, "claude": claude_code.find, "copilot": copilot_cli.find}
    if name in finders:
        found = finders[name](settings["agent"])
        return found if found and os.path.exists(found) else None
    # The board starts from Finder, where PATH lacks Homebrew.
    search = os.pathsep.join(EXTRA_PATH + [os.environ.get("PATH", "")])
    return shutil.which(name, path=search)


def run_command(args, timeout=20):
    """Run a status command. Returns (exit code, stdout); (None, "") if it could not run."""
    env = dict(os.environ)
    env["PATH"] = pi.search_path(args[0], env.get("PATH"))
    # The support folder, as for a real run, so no project's .pi resources are picked up.
    support = paths.support_dir()
    try:
        out = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
            cwd=support if os.path.isdir(support) else None,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return None, ""
    return out.returncode, out.stdout


def check_python(version):
    shown = "%d.%d" % (version[0], version[1])
    if tuple(version[:2]) >= MIN_PYTHON:
        return [result("Python", OK, shown)]
    return [
        result(
            "Python",
            FIX,
            "%s is too old; install Python 3.11 or newer, e.g. brew install python" % shown,
        )
    ]


def check_config(warnings):
    if not warnings:
        return [result("Config", OK, "no warnings")]
    return [result("Config", NOTE, "config.toml: %s" % clip(w, 160)) for w in warnings]


def check_sessions(settings):
    """A missing folder only means that tool was never used here, so it is a note."""
    out = []
    for key, key_dir, name in (
        ("claude_sessions", "projects_dir", "Claude sessions"),
        ("copilot_sessions", "sessions_dir", "Copilot sessions"),
    ):
        source = settings["sources"][key]
        if not source["enabled"]:
            out.append(result(name, OFF, "sources.%s.enabled is false" % key))
        elif os.path.isdir(os.path.expanduser(source[key_dir])):
            out.append(result(name, OK, source[key_dir]))
        else:
            out.append(
                result(
                    name,
                    NOTE,
                    "no folder at %s; set sources.%s.%s, or enabled = false if you do not use it"
                    % (source[key_dir], key, key_dir),
                )
            )
    return out


def check_github(settings, runner, which):
    if not settings["sources"]["github"]["enabled"]:
        return [result("GitHub", OFF, "sources.github.enabled is false")]
    gh = which("gh", settings)
    if not gh:
        return [result("GitHub", FIX, "gh was not found; run: brew install gh")]
    # Only the exit code is read: the output names the account and shows part of the token.
    code, _ = runner([gh, "auth", "status"])
    if code == 0:
        return [result("GitHub", OK, "gh is signed in")]
    if code is None:
        return [result("GitHub", FIX, "gh did not answer; run: gh auth status")]
    return [result("GitHub", FIX, "gh is not signed in; run: gh auth login")]


def check_provider(binary, model, runner):
    """Whether Pi has credentials for the model a run would use."""
    name = "Pi provider"
    if model:
        # --no-refresh keeps the check read-only: it never rewrites the stored login.
        code, out = runner([binary, "auth", "check", "--model", model, "--json", "--no-refresh"])
        if code == 0:
            return result(name, OK, "signed in for agent.model")
        provider = model.split("/", 1)[0] if "/" in model else ""
        if code == 1 and SAFE_NAME.match(provider):
            return result(name, FIX, "not signed in; run: pi auth login %s" % provider)
        if code == 1:
            return result(name, FIX, "not signed in; run: pi auth login <provider>")
        return result(
            name,
            FIX,
            "Pi could not check agent.model; write it as provider/model "
            "and run: pi auth login <provider>",
        )
    # No model named: a run uses Pi's default, which exists once any provider is signed in.
    code, out = runner([binary, "--offline", "--list-models"])
    first = out.strip().splitlines()[0] if out.strip() else ""
    if code == 0 and first and not first.startswith("No models"):
        return result(name, OK, "signed in, with models available")
    if code is None:
        return result(name, FIX, "pi did not answer; run: pi --list-models")
    return result(name, FIX, "no provider is signed in; run: pi auth login anthropic")


def needed_servers(tools):
    """``{server: [tool patterns]}`` for the MCP entries of the allowlist, in order."""
    servers = {}
    for entry in tools.split(","):
        entry = entry.strip()
        if not entry.startswith("mcp__"):
            continue
        server, _, tool = entry[len("mcp__") :].partition("__")
        if server and "*" not in server:
            servers.setdefault(server, []).append(tool or "*")
    return servers


def offered(pattern, server, tools):
    """Whether the server offers a tool the allowlist entry would match."""
    names = [t for t in tools if isinstance(t, str)]
    names += ["mcp__%s__%s" % (server, t) for t in names]
    return any(fnmatch.fnmatchcase(n, pattern) for n in names)


def check_server(server, patterns, report):
    name = "MCP %s" % clip(server, 40)
    safe = SAFE_NAME.match(server)
    if report is None:
        fix = "pi mcp add %s --url <url>" % server if safe else "pi mcp add <server> --url <url>"
        return result(name, FIX, "agent.tools names it but Pi has no such server; run: %s" % fix)
    state = report.get("state")
    if state == "needs-auth":
        # A server that signs in through a model provider says so; that name is Pi's, so it
        # is not echoed.
        if report.get("authProvider"):
            return result(name, FIX, "needs sign-in through its provider; run: pi mcp list")
        fix = "pi mcp login %s" % server if safe else "pi mcp login <server>"
        return result(name, FIX, "needs sign-in; run: %s" % fix)
    if report.get("enabled") is False or state == "disabled":
        return result(name, FIX, "is disabled in Pi's mcp.json; enable it there or with /mcp in pi")
    if state != "connected":
        # The error text comes from the server, so it is not shown here.
        return result(name, FIX, "did not connect; run: pi mcp list")
    tools = report.get("tools") if isinstance(report.get("tools"), list) else []
    missing = [p for p in patterns if not offered(p, server, tools)]
    if missing:
        return result(
            name,
            FIX,
            "connected, but offers no tool matching %s; correct agent.tools"
            % clip(", ".join(missing), 80),
        )
    return result(name, OK, "connected, %d tools" % len(tools))


def check_mcp(binary, tools, runner):
    needed = needed_servers(tools)
    if not needed:
        return [result("MCP servers", NOTE, "agent.tools names no MCP server (mcp__<server>__*)")]
    # This connects to each server, so it gets longer than the other checks. It exits 1
    # whenever any server is not connected, so the exit code alone says nothing here.
    code, out = runner([binary, "mcp", "list", "--json"], timeout=90)
    try:
        listed = json.loads(out)["servers"]
        reports = {r["name"]: r for r in listed if isinstance(r, dict) and "name" in r}
    except (ValueError, TypeError, KeyError):
        return [result("MCP servers", FIX, "Pi could not list its servers; run: pi mcp list")]
    return [check_server(s, patterns, reports.get(s)) for s, patterns in needed.items()]


def listed_servers(text):
    """``{server name as tools spell it: connected?}`` from what ``claude mcp list`` prints.

    A line reads ``claude.ai Slack: https://... - ✔ Connected``. Only the name and
    whether the state says connected are kept; the address is never shown.
    """
    servers = {}
    for line in text.splitlines():
        match = re.match(r"^([^:]+): .* - ([^-]*)$", line.strip())
        if match:
            name = re.sub(r"[^A-Za-z0-9_-]", "_", match.group(1).strip())
            servers[name] = "connected" in match.group(2).lower()
    return servers


def allowed_servers(agent):
    """``{label: [server names]}`` for what the allowlist reads, in order."""
    if not agent["claude_tools"].strip():
        return {claude_code.LABELS[s]: list(n) for s, n in claude_code.SERVERS.items()}
    wanted = {}
    for name in claude_code.allowlist(agent):
        server = name[len("mcp__") :].rsplit("__", 1)[0]
        # A name from config.toml is shown only when it is plain.
        label = server if SAFE_NAME.match(server) else "<server>"
        wanted.setdefault(label, [])
        if server not in wanted[label]:
            wanted[label].append(server)
    return wanted


def check_connectors(binary, agent, runner):
    """Which of the services the allowlist reads Claude Code can reach. No model."""
    try:
        wanted = allowed_servers(agent)
    except claude_code.ClaudeError:
        return []
    # Claude Code connects to every server before it answers.
    code, text = runner([binary, "mcp", "list"], timeout=60)
    if code != 0:
        return [result("Connectors", NOTE, "claude could not list them; run: claude mcp list")]
    servers = listed_servers(text)
    out, reachable = [], 0
    where = "in Claude under Settings, Connectors"
    for label, names in wanted.items():
        name = "Connector " + label
        states = [servers[n] for n in names if n in servers]
        if any(states):
            reachable += 1
            out.append(result(name, OK, "connected"))
        elif states:
            out.append(result(name, NOTE, "added but not signed in; finish connecting it " + where))
        else:
            out.append(result(name, NOTE, "not on your Claude account; add it " + where))
    if not reachable:
        out.append(result("Connectors", FIX, "none is connected, so the agent can read nothing"))
    return out


def check_claude(settings, runner, which):
    """What a run with Claude Code needs: the binary, a sign-in, and exact tool names."""
    agent = settings["agent"]
    out = []
    try:
        claude_code.allowlist(agent)
    except claude_code.ClaudeError as exc:
        out.append(result("Agent tools", FIX, str(exc)))
    binary = which("claude", settings)
    if not binary:
        out.append(
            result("Claude Code", FIX, "claude was not found; install it (or set agent.bin)")
        )
        return out
    code, _ = runner([binary, "--version"])
    if code != 0:
        out.append(result("Claude Code", FIX, "claude is installed but does not start"))
        return out
    out.append(result("Claude Code", OK, "installed"))
    # Only the exit code is read: the output names the account.
    code, _ = runner([binary, "auth", "status"])
    if code == 0:
        out.append(result("Claude sign-in", OK, "signed in"))
    elif code is None:
        out.append(result("Claude sign-in", FIX, "claude did not answer; run: claude auth status"))
    else:
        out.append(result("Claude sign-in", FIX, "not signed in; run: claude auth login"))
    if code == 0:
        out.extend(check_connectors(binary, agent, runner))
    return out


def check_copilot(settings, runner, which):
    """What a run with the Copilot CLI needs: the binary and a server to read from. No model."""
    agent = settings["agent"]
    out = []
    try:
        wanted = copilot_cli.names_in(agent, "copilot_servers")
        copilot_cli.names_in(agent, "copilot_tools")
    except copilot_cli.CopilotError as exc:
        return [result("Agent tools", FIX, str(exc))]
    if not wanted:
        out.append(result("Agent tools", FIX, "agent.copilot_servers is empty; name a server"))
    binary = which("copilot", settings)
    if not binary:
        out.append(result("Copilot", FIX, "copilot was not found; install it (or set agent.bin)"))
        return out
    code, _ = runner([binary, "--version"])
    if code != 0:
        out.append(result("Copilot", FIX, "copilot is installed but does not start"))
        return out
    out.append(result("Copilot", OK, "installed"))
    # Copilot has no command that reports a sign-in without calling a model.
    out.append(
        result("Copilot sign-in", NOTE, "not checked here; if a run fails, run: copilot login")
    )
    code, text = runner([binary, "mcp", "list", "--json"])
    try:
        configured = copilot_cli.servers_in(text) if code == 0 else None
    except copilot_cli.CopilotError:
        configured = None
    if configured is None:
        out.append(result("MCP servers", FIX, "copilot could not list them; run: copilot mcp list"))
        return out
    for name in wanted:
        if name in configured:
            out.append(result("MCP " + name, OK, "added to Copilot"))
        elif name == "WorkIQ":
            out.append(
                result(
                    "MCP " + name,
                    FIX,
                    "not in Copilot; install Microsoft's Work IQ plugin (docs/connect.md), "
                    "or name another server in agent.copilot_servers",
                )
            )
        else:
            out.append(result("MCP " + name, FIX, "not in Copilot; run: copilot mcp add"))
    return out


def check_agent(settings, runner, which):
    agent = settings["agent"]
    if agent["runner"] == "claude":
        return check_claude(settings, runner, which)
    if agent["runner"] == "copilot":
        return check_copilot(settings, runner, which)
    out = []
    if not agent["tools"].strip():
        out.append(result("Agent tools", FIX, "agent.tools is empty; name the tools it may use"))
    binary = which("pi", settings)
    if not binary:
        out.append(result("Pi", FIX, "pi was not found; run: %s (or set agent.bin)" % PI_INSTALL))
        return out
    code, _ = runner([binary, "--version"])
    if code != 0:
        out.append(
            result("Pi", FIX, "pi is installed but does not start; it needs Node 22.19 or newer")
        )
        return out
    out.append(result("Pi", OK, "installed"))
    out.append(check_provider(binary, agent["model"].strip(), runner))
    if agent["tools"].strip():
        out.extend(check_mcp(binary, agent["tools"], runner))
    return out


def check(settings, warnings, runner=None, which=None, version=None):
    """Every check, in the order printed. Returns a list of ``{name, status, detail}``.

    ``runner`` and ``which`` are the only way out to real tools, so tests replace them.
    """
    runner = runner or run_command
    which = which or find_tool
    out = check_python(version or sys.version_info)
    out += check_config(warnings)
    out += check_sessions(settings)
    out += check_github(settings, runner, which)
    agent = check_agent(settings, runner, which)
    if settings["agent"]["enabled"]:
        return out + agent
    # The agent is off until its parts work, so show what is still missing without
    # calling it a failure: nothing that is switched on needs it yet.
    out.append(result("Agent", OFF, "agent.enabled is false; the lines below are what it needs"))
    for r in agent:
        out.append(dict(r, status=NOTE) if r["status"] == FIX else r)
    return out


def run(settings, warnings, out=print, **checks):
    """Print one line per check. Returns 1 if an enabled feature is missing something."""
    results = check(settings, warnings, **checks)
    width = max(len(r["name"]) for r in results)
    for r in results:
        out("%-4s  %-*s  %s" % (r["status"], width, r["name"], r["detail"]))
    broken = sum(1 for r in results if r["status"] == FIX)
    if broken:
        out("%d to fix." % broken)
        return 1
    out("Everything that is switched on is ready.")
    return 0
