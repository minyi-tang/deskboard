import json
import os
import stat

import pytest

from deskboard import config
from deskboard.agent import copilot_cli, harness, pi, triage
from deskboard.sources import copilot_sessions

SERVERS = ["WorkIQ", "github-mcp-server", "notes"]


def settings(**overrides):
    agent = dict({"enabled": True, "runner": "copilot"}, **overrides)
    cfg, _ = config.from_dict({"agent": agent})
    return cfg["agent"]


def events(*answers, exit_code=0):
    lines = [{"type": "session.start", "data": {"sessionId": "s1"}}]
    lines += [{"type": "assistant.message", "data": {"content": a}} for a in answers]
    lines.append({"type": "result", "exitCode": exit_code})
    return "\n".join(json.dumps(line) for line in lines)


def fake_copilot(tmp_path, run_body, listing=None):
    """A stand-in for the copilot binary: lists its servers, or runs ``run_body``."""
    listed = tmp_path / "servers.json"
    servers = SERVERS if listing is None else listing
    listed.write_text(json.dumps({"mcpServers": {name: {"type": "http"} for name in servers}}))
    path = tmp_path / "copilot"
    path.write_text(
        '#!/bin/sh\nif [ "$1" = "mcp" ]; then cat "%s"; exit 0; fi\n%s\n' % (listed, run_body)
    )
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


@pytest.fixture
def prompt(tmp_path):
    path = tmp_path / "prompt.md"
    path.write_text("You only read.\n")
    return str(path)


def values_after(args, flag):
    return [args[i + 1] for i, a in enumerate(args) if a == flag]


def test_command_fences_the_run(prompt):
    args = copilot_cli.command("/bin/copilot", settings(), prompt, "go", SERVERS)
    assert args[:2] == ["/bin/copilot", "--prompt"]
    # Copilot has no system prompt option, so the prompt leads the message.
    assert args[2] == "You only read.\n\ngo"
    # The shell runs read-only commands without asking unless it is denied.
    assert values_after(args, "--deny-tool") == ["shell", "write", "url", "memory"]
    # Every server but the one named is off, web search included.
    assert values_after(args, "--disable-mcp-server") == ["github-mcp-server", "notes"]
    assert values_after(args, "--output-format") == ["json"]
    assert "--no-custom-instructions" in args and "--no-ask-user" in args
    for flag in ("--allow-tool", "--allow-all-tools", "--allow-all", "--available-tools"):
        assert flag not in args


def test_no_run_ever_carries_an_allow_rule(prompt):
    for agent in (settings(), settings(copilot_tools="search", model="auto")):
        args = copilot_cli.command("/bin/copilot", agent, prompt, "go", SERVERS)
        assert not [a for a in args if a.startswith("--allow") or a in ("--yolo", "--autopilot")]


def test_copilot_tools_and_model_are_passed_when_set(prompt):
    agent = settings(copilot_tools="search_messages, list_events", model="auto")
    args = copilot_cli.command("/bin/copilot", agent, prompt, "go", SERVERS)
    start = args.index("--available-tools")
    assert args[start + 1 : start + 3] == ["search_messages", "list_events"]
    # An option follows the names, so the list cannot swallow anything else.
    assert args[start + 3].startswith("--")
    assert values_after(args, "--model") == ["auto"]


def test_a_run_needs_a_server_that_copilot_has(prompt):
    with pytest.raises(copilot_cli.CopilotError, match="no MCP server named WorkIQ"):
        copilot_cli.command("/bin/copilot", settings(), prompt, "go", ["github-mcp-server"])
    with pytest.raises(copilot_cli.CopilotError, match="copilot_servers is empty"):
        copilot_cli.command("/bin/copilot", settings(copilot_servers=" "), prompt, "go", SERVERS)


@pytest.mark.parametrize(
    "bad",
    [{"copilot_servers": "Work IQ"}, {"copilot_servers": "*"}, {"copilot_tools": "shell(rm)"}],
)
def test_a_name_that_is_not_plain_is_refused(prompt, bad):
    with pytest.raises(copilot_cli.CopilotError, match="not a plain name"):
        copilot_cli.command("/bin/copilot", settings(**bad), prompt, "go", SERVERS)


def test_a_configured_server_with_an_odd_name_stops_the_run(prompt):
    # It could not be switched off by name, and a run never leaves a server on by accident.
    with pytest.raises(copilot_cli.CopilotError, match="cannot be passed on"):
        copilot_cli.command("/bin/copilot", settings(), prompt, "go", ["WorkIQ", "--yolo x"])


def test_answer_of_takes_the_last_answer_with_text():
    assert copilot_cli.answer_of(events("", "first", "the answer", "")) == "the answer"
    with pytest.raises(copilot_cli.CopilotError, match="printed no answer"):
        copilot_cli.answer_of(events(""))
    with pytest.raises(copilot_cli.CopilotError, match="could not finish: quota"):
        copilot_cli.answer_of(events("quota", exit_code=1))
    with pytest.raises(copilot_cli.CopilotError, match="printed no answer"):
        copilot_cli.answer_of("not json\n[1, 2]\n")


def test_run_lists_the_servers_then_runs_in_the_given_folder(tmp_path, prompt):
    out = tmp_path / "events.jsonl"
    out.write_text(events("the answer"))
    binary = fake_copilot(tmp_path, 'pwd > where.txt; echo "$@" > args.txt; cat "%s"' % out)
    answer = copilot_cli.run(settings(bin=binary), prompt, "hello", str(tmp_path))
    assert answer == "the answer"
    assert (tmp_path / "where.txt").exists()
    assert "--disable-mcp-server github-mcp-server" in (tmp_path / "args.txt").read_text()


def test_run_reports_each_failure(tmp_path, prompt):
    with pytest.raises(copilot_cli.CopilotError, match="copilot was not found"):
        copilot_cli.run(settings(bin=str(tmp_path / "nope")), prompt, "go", str(tmp_path))
    binary = fake_copilot(tmp_path, 'echo "not signed in" >&2; exit 4')
    with pytest.raises(copilot_cli.CopilotError, match="copilot exited with 4: not signed in"):
        copilot_cli.run(settings(bin=binary), prompt, "go", str(tmp_path))
    binary = fake_copilot(tmp_path, "sleep 5")
    with pytest.raises(copilot_cli.CopilotError, match="did not finish"):
        copilot_cli.run(settings(bin=binary, timeout_seconds=0.2), prompt, "go", str(tmp_path))
    binary = fake_copilot(tmp_path, "exit 0", listing=[])
    with pytest.raises(copilot_cli.CopilotError, match="no MCP server named WorkIQ"):
        copilot_cli.run(settings(bin=binary), prompt, "go", str(tmp_path))


def test_a_copilot_failure_is_caught_wherever_a_pi_failure_is(tmp_path, prompt):
    assert issubclass(copilot_cli.CopilotError, pi.PiError)
    out = tmp_path / "events.jsonl"
    out.write_text(events("from copilot"))
    binary = fake_copilot(tmp_path, 'cat "%s"' % out)
    assert harness.run(settings(bin=binary), prompt, "go", str(tmp_path)) == "from copilot"


def test_triage_runs_through_copilot(tmp_path, support):
    answer = json.dumps(
        {
            "needsYou": [
                {
                    "source": "teams",
                    "title": "Confirm the review slot",
                    "detail": "Robin asked in a chat this morning.",
                    "url": "https://teams.example.com/l/message/1",
                }
            ]
        }
    )
    out = tmp_path / "events.jsonl"
    out.write_text(events("Reading the chats.", answer))
    binary = fake_copilot(tmp_path, 'cat "%s"' % out)
    cfg, _ = config.from_dict({"agent": {"enabled": True, "runner": "copilot", "bin": binary}})
    assert triage.run(cfg) == triage.EXIT_WRITTEN
    with open(os.path.join(support, "triage.json")) as f:
        written = json.load(f)
    assert [n["source"] for n in written["needsYou"]] == ["teams"]


def test_the_agents_own_copilot_sessions_are_not_shown(tmp_path, support):
    assert copilot_sessions.own_run({"cwd": support})
    assert copilot_sessions.own_run({"cwd": os.path.join(support, ".")})
    assert not copilot_sessions.own_run({"cwd": str(tmp_path)})
    assert not copilot_sessions.own_run({})
