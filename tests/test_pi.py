import os
import stat

import pytest

from deskboard import config
from deskboard.agent import pi


def settings(**overrides):
    cfg, _ = config.from_dict({"agent": dict({"enabled": True}, **overrides)})
    return cfg["agent"]


def fake_pi(tmp_path, body):
    """A stand-in for the pi binary: a shell script."""
    path = tmp_path / "pi"
    path.write_text("#!/bin/sh\n" + body + "\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def test_command_always_carries_the_tool_allowlist():
    args = pi.command("/bin/pi", settings(), "/p/triage.md", "go")
    assert args == [
        "/bin/pi",
        "--print",
        "--no-session",
        "--tools",
        "mcp__gmail__*,mcp__calendar__*",
        "--system-prompt",
        "/p/triage.md",
        "go",
    ]


def test_command_adds_the_model_only_when_set():
    args = pi.command("/bin/pi", settings(model="sonnet"), "/p/triage.md", "go")
    assert args[-3:] == ["--model", "sonnet", "go"]


def test_command_refuses_to_run_without_an_allowlist():
    # An empty --tools would let Pi fall back to all of its tools.
    with pytest.raises(pi.PiError):
        pi.command("/bin/pi", settings(tools="  "), "/p/triage.md", "go")


def test_every_prompt_named_in_the_code_ships_with_the_package():
    for name in ("triage", "brief"):
        assert os.path.exists(pi.prompt_path(name))


def test_find_prefers_the_configured_binary():
    assert pi.find(settings(bin="/opt/custom/pi")) == "/opt/custom/pi"


def test_run_returns_stdout_and_runs_in_the_given_folder(tmp_path):
    binary = fake_pi(tmp_path, 'pwd; for a in "$@"; do echo "arg:$a"; done')
    out = pi.run(settings(bin=binary), "/p/triage.md", "hello there", str(tmp_path))
    lines = out.splitlines()
    assert os.path.realpath(lines[0]) == os.path.realpath(str(tmp_path))
    assert lines[-1] == "arg:hello there"
    assert "arg:--no-session" in lines


def test_run_reports_a_missing_binary(tmp_path):
    with pytest.raises(pi.PiError, match="pi was not found"):
        pi.run(settings(bin=str(tmp_path / "nope")), "/p/x.md", "go", str(tmp_path))


def test_run_reports_a_failing_exit_with_its_message(tmp_path):
    binary = fake_pi(tmp_path, 'echo "No API key found" >&2; exit 2')
    with pytest.raises(pi.PiError, match="pi exited with 2: No API key found"):
        pi.run(settings(bin=binary), "/p/x.md", "go", str(tmp_path))


def test_run_gives_up_after_the_timeout(tmp_path):
    binary = fake_pi(tmp_path, "sleep 5")
    with pytest.raises(pi.PiError, match="did not finish"):
        pi.run(settings(bin=binary, timeout_seconds=0.2), "/p/x.md", "go", str(tmp_path))


def test_the_folder_a_linked_binary_really_lives_in_leads_the_path(tmp_path):
    # npm installs a runner as a script that starts node; a link to it from another
    # folder must still find the node beside the real file first.
    package = tmp_path / "nvm" / "lib" / "copilot"
    nvm = tmp_path / "nvm" / "bin"
    brew = tmp_path / "brew" / "bin"
    for folder in (package, nvm, brew):
        folder.mkdir(parents=True)
    (package / "loader.js").write_text("#!/usr/bin/env node\n")
    os.symlink("../lib/copilot/loader.js", nvm / "copilot")
    os.symlink(nvm / "copilot", brew / "copilot")
    folders = pi.search_path(str(brew / "copilot"), "/usr/bin:/bin").split(os.pathsep)
    # nvm's bin, where node is, comes before Homebrew and /usr/local/bin.
    assert folders[:3] == [str(package), str(nvm), str(brew)]
    assert folders[3:5] == ["/opt/homebrew/bin", "/usr/local/bin"]
    assert folders[-2:] == ["/usr/bin", "/bin"]
    assert pi.search_path("/x/pi", None).endswith("/usr/bin:/bin")
