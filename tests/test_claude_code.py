import json
import os
import stat

import pytest

from deskboard import config
from deskboard.agent import claude_code, harness, pi, triage


def settings(**overrides):
    agent = dict({"enabled": True, "runner": "claude"}, **overrides)
    cfg, _ = config.from_dict({"agent": agent})
    return cfg["agent"]


def fake_claude(tmp_path, body):
    """A stand-in for the claude binary: a shell script."""
    path = tmp_path / "claude"
    path.write_text("#!/bin/sh\n" + body + "\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def report(result, is_error=False):
    return json.dumps({"type": "result", "is_error": is_error, "result": result})


@pytest.fixture
def prompt(tmp_path):
    path = tmp_path / "prompt.md"
    path.write_text("You only read.")
    return str(path)


def value_after(args, flag):
    return args[args.index(flag) + 1]


def test_the_default_allowlist_names_no_tool_that_writes():
    names = claude_code.default_tools()
    assert "mcp__claude_ai_Slack__slack_read_channel" in names
    assert "mcp__claude_ai_Microsoft_365__chat_message_search" in names
    for name in names:
        tool = name.rsplit("__", 1)[1]
        assert "*" not in name
        for verb in ("send", "create", "draft", "delete", "update", "schedule", "respond"):
            assert verb not in tool, name


def test_command_starts_claude_with_nothing_but_the_allowlist(prompt):
    args = claude_code.command("/bin/claude", settings(), prompt, "go")
    assert args[:2] == ["/bin/claude", "--print"]
    # No built-in tools, the user's settings ignored, and nobody to say yes to a prompt.
    assert value_after(args, "--tools") == ""
    assert "--restricted" in args
    assert value_after(args, "--permission-prompts") == "none"
    assert value_after(args, "--allowedTools") == ",".join(claude_code.default_tools())
    assert "--no-session-persistence" in args
    assert value_after(args, "--system-prompt") == "You only read."
    assert args[-1] == "go"
    for flag in ("--dangerously-skip-permissions", "--permission-mode", "--model"):
        assert flag not in args


def test_command_adds_the_model_only_when_set(prompt):
    args = claude_code.command("/bin/claude", settings(model="sonnet"), prompt, "go")
    assert args[-3:] == ["--model", "sonnet", "go"]


def test_claude_tools_replaces_the_default_list(prompt):
    mine = "mcp__gmail__search_threads, mcp__gmail__get_thread"
    args = claude_code.command("/bin/claude", settings(claude_tools=mine), prompt, "go")
    assert (
        value_after(args, "--allowedTools") == "mcp__gmail__search_threads,mcp__gmail__get_thread"
    )


@pytest.mark.parametrize(
    "entry",
    ["mcp__slack__*", "mcp__claude_ai_Slack", "Bash", "Bash(git *)", "mcp__slack"],
)
def test_a_pattern_or_a_built_in_tool_is_refused(prompt, entry):
    # A whole server, or a built-in tool, would let a run do more than read.
    with pytest.raises(claude_code.ClaudeError, match="not an exact tool name"):
        claude_code.command("/bin/claude", settings(claude_tools=entry), prompt, "go")


def test_run_returns_the_result_and_runs_in_the_given_folder(tmp_path, prompt):
    binary = fake_claude(tmp_path, "pwd > where.txt; echo '%s'" % report("the answer"))
    out = claude_code.run(settings(bin=binary), prompt, "hello", str(tmp_path))
    assert out == "the answer"
    assert (tmp_path / "where.txt").exists()


def test_run_says_how_to_sign_in(tmp_path, prompt):
    body = "echo '%s'; exit 1" % report("Not logged in · Please run /login", is_error=True)
    binary = fake_claude(tmp_path, body)
    with pytest.raises(claude_code.ClaudeError, match="claude auth login"):
        claude_code.run(settings(bin=binary), prompt, "go", str(tmp_path))


def test_run_reports_a_failed_run_with_its_reason(tmp_path, prompt):
    binary = fake_claude(tmp_path, "echo '%s'" % report("Usage limit reached", is_error=True))
    with pytest.raises(claude_code.ClaudeError, match="could not finish: Usage limit reached"):
        claude_code.run(settings(bin=binary), prompt, "go", str(tmp_path))


def test_run_reports_a_failing_exit_and_output_that_is_not_json(tmp_path, prompt):
    binary = fake_claude(tmp_path, 'echo "unknown option" >&2; exit 2')
    with pytest.raises(claude_code.ClaudeError, match="claude exited with 2: unknown option"):
        claude_code.run(settings(bin=binary), prompt, "go", str(tmp_path))
    binary = fake_claude(tmp_path, "echo hello")
    with pytest.raises(claude_code.ClaudeError, match="did not print JSON"):
        claude_code.run(settings(bin=binary), prompt, "go", str(tmp_path))
    binary = fake_claude(tmp_path, 'echo \'{"type": "result"}\'')
    with pytest.raises(claude_code.ClaudeError, match="no result"):
        claude_code.run(settings(bin=binary), prompt, "go", str(tmp_path))


def test_run_reports_a_missing_binary_and_a_timeout(tmp_path, prompt):
    with pytest.raises(claude_code.ClaudeError, match="claude was not found"):
        claude_code.run(settings(bin=str(tmp_path / "nope")), prompt, "go", str(tmp_path))
    binary = fake_claude(tmp_path, "sleep 5")
    with pytest.raises(claude_code.ClaudeError, match="did not finish"):
        claude_code.run(settings(bin=binary, timeout_seconds=0.2), prompt, "go", str(tmp_path))


def test_a_claude_failure_is_caught_wherever_a_pi_failure_is():
    assert issubclass(claude_code.ClaudeError, pi.PiError)


def test_the_runner_setting_picks_the_program(tmp_path, prompt):
    binary = fake_claude(tmp_path, "echo '%s'" % report("from claude"))
    assert harness.run(settings(bin=binary), prompt, "go", str(tmp_path)) == "from claude"
    # The same script run as Pi: its stdout comes back as it is.
    out = harness.run(settings(bin=binary, runner="pi"), prompt, "go", str(tmp_path))
    assert json.loads(out)["result"] == "from claude"


def test_triage_runs_through_claude_code(tmp_path, support):
    answer = json.dumps(
        {
            "missing": ["gmail"],
            "needsYou": [
                {
                    "source": "slack",
                    "title": "Answer the rollout question",
                    "detail": "Robin asked in a direct message an hour ago.",
                    "action": "Reply",
                    "url": "https://example.slack.com/archives/D000/p111",
                },
                {"source": "teams", "title": "Confirm the review slot", "url": "javascript:x"},
            ],
        }
    )
    script = tmp_path / "answer.json"
    script.write_text(report(answer))
    binary = fake_claude(tmp_path, 'cat "%s"' % script)
    cfg, _ = config.from_dict({"agent": {"enabled": True, "runner": "claude", "bin": binary}})
    assert triage.run(cfg) == triage.EXIT_WRITTEN
    with open(os.path.join(support, "triage.json")) as f:
        written = json.load(f)
    assert [n["source"] for n in written["needsYou"]] == ["slack", "teams"]
    assert written["needsYou"][0]["url"].startswith("https://example.slack.com/")
    assert "url" not in written["needsYou"][1]
    assert written["missing"] == ["gmail"]
