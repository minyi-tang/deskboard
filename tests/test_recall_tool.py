"""The ``recall_sessions`` tool the agent gets for a brief.

The extension is JavaScript, so the tests of the tool itself run it under Node
with a stand-in for Pi (tests/recall_tool_harness.mjs) and are skipped where
there is no Node. No model and no Pi are involved; the search is the real command.
"""

import json
import os
import shutil
import subprocess
import sys

import pytest

from deskboard import cli, config
from deskboard.agent import brief, pi
from tests.conftest import NOW, assistant, user, write_log

HARNESS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recall_tool_harness.mjs")
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")


def agent(**overrides):
    cfg, _ = config.from_dict({"agent": dict({"enabled": True}, **overrides)})
    return cfg["agent"]


def call_tool(params, env=None, canned=None):
    """Load the extension, call the tool once, and return what the harness saw."""
    args = [NODE, HARNESS, pi.RECALL_EXTENSION, json.dumps(params)]
    if canned is not None:
        args.append(canned)
    done = subprocess.run(
        args, capture_output=True, text=True, timeout=60, env=dict(os.environ, **(env or {}))
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def text_of(seen):
    return seen["result"]["content"][0]["text"]


@pytest.fixture
def tool_env(tmp_path, projects, support):
    """What ``pi.with_recall`` gives the extension, with a config that reads the fake logs."""
    path = tmp_path / "config.toml"
    path.write_text(
        '[sources.claude_sessions]\nprojects_dir = "%s"\n[recall]\nlimit = 2\n' % projects
    )
    return pi.with_recall(agent(), str(path))["env"]


def test_with_recall_names_the_tool_exactly_and_loads_the_extension(tmp_path):
    settings = agent(tools="mcp__gmail__get_thread, mcp__calendar__list_events")
    out = pi.with_recall(settings, str(tmp_path / "c.toml"))
    assert out["tools"] == "mcp__gmail__get_thread,mcp__calendar__list_events,recall_sessions"
    assert out["extensions"] == [pi.RECALL_EXTENSION]
    assert os.path.isfile(pi.RECALL_EXTENSION)
    assert out["env"]["DESKBOARD_PYTHON"] == sys.executable
    assert os.path.isdir(os.path.join(out["env"]["DESKBOARD_ROOT"], "deskboard"))
    assert out["env"]["DESKBOARD_CONFIG"] == str(tmp_path / "c.toml")
    # The settings the triage runs with are untouched.
    assert "extensions" not in settings and "recall_sessions" not in settings["tools"]
    args = pi.command("/bin/pi", out, "/p/brief.md", "go")
    assert args[args.index("--tools") + 1] == out["tools"]
    assert args[args.index("--extension") + 1] == pi.RECALL_EXTENSION


def test_with_recall_does_not_widen_or_repair_an_allowlist():
    assert pi.with_recall(agent(tools="recall_sessions,mcp__gmail__get_thread"))["tools"] == (
        "recall_sessions,mcp__gmail__get_thread"
    )
    # Pi refuses plain names next to +name entries.
    assert pi.with_recall(agent(tools="+codemode,-bash"))["tools"] == (
        "+codemode,-bash,+recall_sessions"
    )
    assert pi.with_recall(agent())["env"]["DESKBOARD_CONFIG"] == ""
    # An empty allowlist must still stop the run.
    with pytest.raises(pi.PiError):
        pi.command("/bin/pi", pi.with_recall(agent(tools=" ")), "/p/brief.md", "go")


def test_config_cannot_name_an_extension_or_an_environment():
    cfg, warnings = config.from_dict({"agent": {"extensions": ["/tmp/x.ts"], "env": {"A": "b"}}})
    assert "extensions" not in cfg["agent"] and "env" not in cfg["agent"]
    assert len(warnings) == 2
    assert "--extension" not in pi.command("/bin/pi", cfg["agent"], "/p/triage.md", "go")


def test_run_passes_the_extra_environment_to_pi(tmp_path):
    binary = tmp_path / "pi"
    binary.write_text('#!/bin/sh\necho "$DESKBOARD_ROOT|$DESKBOARD_CONFIG"\n')
    binary.chmod(0o755)
    settings = pi.with_recall(agent(bin=str(binary)), str(tmp_path / "c.toml"))
    out = pi.run(settings, "/p/brief.md", "go", str(tmp_path)).strip()
    assert out == "%s|%s" % (settings["env"]["DESKBOARD_ROOT"], tmp_path / "c.toml")


def test_brief_gives_pi_the_tool_and_leaves_the_settings_alone(projects, support, settings):
    settings["agent"]["enabled"] = True
    seen = {}

    def fake(agent_settings, system_prompt, message, cwd):
        seen.update(agent_settings)
        return "ok"

    brief.run("budget", settings, now=NOW, runner=fake, config_path="/x/config.toml")
    assert seen["tools"].split(",")[-1] == pi.RECALL_TOOL
    assert seen["extensions"] == [pi.RECALL_EXTENSION]
    assert seen["env"]["DESKBOARD_CONFIG"] == "/x/config.toml"
    # What the triage runs with has no extension and no extra tool.
    assert pi.RECALL_TOOL not in settings["agent"]["tools"]
    assert "extensions" not in settings["agent"]
    with open(pi.prompt_path("brief")) as handle:
        assert "`recall_sessions`" in handle.read()


@needs_node
def test_the_tool_returns_what_the_command_line_returns(projects, tool_env, capsys):
    for n in range(3):
        lines = [
            user(NOW - 3600 - n, "Renew the staging certificate before Friday"),
            assistant(NOW - 3500 - n, "The staging certificate is renewed. " + "x" * 600),
        ]
        write_log(projects, "cert%d" % n, lines)
    seen = call_tool({"query": "staging certificate"}, tool_env)
    assert seen["registered"] == ["recall_sessions"]
    assert seen["annotations"]["readOnlyHint"] is True
    assert seen["parameters"]["required"] == ["query"]
    assert seen["parameters"]["additionalProperties"] is False

    sessions = json.loads(text_of(seen))
    config_file = tool_env["DESKBOARD_CONFIG"]
    assert cli.main(["--config", config_file, "recall", "--json", "staging", "certificate"]) == 0
    assert sessions == json.loads(capsys.readouterr().out)
    # recall.limit from the config in use, and only the capped fields.
    assert len(sessions) == 2
    for s in sessions:
        assert set(s) == {"id", "title", "repo", "lastAt", "hits", "snippet", "speaker"}
        assert len(s["snippet"]) < 250
    assert seen["result"]["details"] == {"query": "staging certificate", "count": 2}


@needs_node
def test_the_model_chooses_the_words_and_nothing_else(tool_env):
    hostile = '--config /etc/passwd; rm -rf ~ $(id) `id` | cat\n-x "q"'
    seen = call_tool({"query": hostile, "config": "/etc/passwd", "command": "sh"}, tool_env, "[]")
    (call,) = seen["calls"]
    assert call["command"] == sys.executable
    assert call["cwd"] == tool_env["DESKBOARD_ROOT"]
    # One fixed command; the whole query is the single argument after "--".
    assert call["args"][:-1] == [
        "-m",
        "deskboard",
        "--config",
        tool_env["DESKBOARD_CONFIG"],
        "recall",
        "--json",
        "--",
    ]
    assert call["args"][-1] == hostile.replace("\n", " ")
    assert call["timeout"] > 0
    assert json.loads(text_of(seen)) == []


@needs_node
def test_a_query_that_looks_like_options_only_searches(projects, tool_env):
    # In particular not "--mail", which would start the agent instead of a search.
    write_log(projects, "a", [user(NOW - 60, "the --mail and --json flags and the rollout plan")])
    seen = call_tool({"query": "--mail --json rollout"}, tool_env)
    assert [s["id"] for s in json.loads(text_of(seen))] == ["a"]


@needs_node
def test_a_long_query_is_cut_and_an_empty_one_is_refused(tool_env):
    seen = call_tool({"query": "word " * 500}, tool_env, "[]")
    assert len(seen["calls"][0]["args"][-1]) <= 200
    for bad in ({"query": "  \n "}, {"query": 7}, {}):
        seen = call_tool(bad, tool_env, "[]")
        assert "query must be" in seen["error"]
        assert seen["calls"] == []


@needs_node
def test_output_that_is_not_a_json_list_never_reaches_the_model(tool_env):
    for canned in ("Traceback: secret path /Users/me", '{"not": "a list"}'):
        seen = call_tool({"query": "budget"}, tool_env, canned)
        assert "result" not in seen
        assert "secret" not in seen["error"]


@needs_node
def test_a_failing_search_is_an_error_without_its_output(tmp_path, tool_env):
    broken = tmp_path / "python3"
    broken.write_text('#!/bin/sh\necho "[]"\necho "secret path" >&2\nexit 3\n')
    broken.chmod(0o755)
    seen = call_tool({"query": "budget"}, dict(tool_env, DESKBOARD_PYTHON=str(broken)))
    assert seen["calls"][0]["command"] == str(broken)
    assert seen["error"] == "session search failed"
    assert "result" not in seen
