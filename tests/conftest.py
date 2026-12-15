"""Shared helpers: fake session logs and settings, all under pytest's tmp_path."""

import datetime
import json
import os

import pytest

from deskboard import config, handoff

NOW = 1_800_000_000.0
# The real ones, for the tests of these two functions themselves.
OPEN_TERMINAL, FIND_CLAUDE = handoff.open_terminal, handoff.find_binary
FIND_GH = handoff.find_gh


def iso(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).isoformat()


def user(ts, text, **extra):
    line = {"type": "user", "timestamp": iso(ts), "message": {"content": text}}
    line.update(extra)
    return line


def tool_result(ts, tool_use_id):
    block = {"type": "tool_result", "tool_use_id": tool_use_id, "content": "ok"}
    return {"type": "user", "timestamp": iso(ts), "message": {"content": [block]}}


def assistant(ts, text=None, tools=(), stop=None, **extra):
    """An assistant line. ``tools`` is a list of (id, name, input)."""
    blocks = [{"type": "text", "text": text}] if text else []
    for tool_id, name, args in tools:
        blocks.append({"type": "tool_use", "id": tool_id, "name": name, "input": args})
    message = {"content": blocks, "stop_reason": stop}
    line = {"type": "assistant", "timestamp": iso(ts), "message": message}
    line.update(extra)
    return line


def write_log(projects, name, lines, project="-Users-me-code-app", mtime=None):
    """Write a session log the way Claude Code does: compact JSON, one line each."""
    folder = os.path.join(str(projects), project)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name + ".jsonl")
    with open(path, "w") as f:
        for line in lines:
            f.write(json.dumps(line, separators=(",", ":"), ensure_ascii=False) + "\n")
    # Sources skip files by modification time, so pin it to the tests' clock.
    mtime = NOW if mtime is None else mtime
    os.utime(path, (mtime, mtime))
    return path


@pytest.fixture(autouse=True)
def no_real_home(tmp_path, monkeypatch):
    """Default paths such as ~/.claude and ~/.copilot must never reach the real home folder."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))


@pytest.fixture(autouse=True)
def no_real_agent(monkeypatch):
    """A hand-off opens a terminal that runs Claude Code. No test may do either for real.

    A test that starts a hand-off passes its own opener and names its own stand-in
    for ``claude`` in ``handoff.bin``: the one installed on this machine is never found.
    """

    def refuse(path, app):
        raise AssertionError("a test tried to open a real terminal")

    def stand_in_only(settings):
        return FIND_CLAUDE(settings) if settings["handoff"]["bin"] else None

    monkeypatch.setattr(handoff, "open_terminal", refuse)
    monkeypatch.setattr(handoff, "find_binary", stand_in_only)
    # Posting runs gh. A test that posts names its own stand-in; the real one is never found.
    monkeypatch.setattr(handoff, "find_gh", lambda: None)


def event(ts, kind, agent=None, **data):
    """One line of a Copilot events.jsonl."""
    line = {"type": kind, "data": data, "id": "e", "timestamp": iso(ts), "parentId": None}
    if agent:
        line["agentId"] = agent
    return line


def write_copilot(root, name, events, workspace="", mtime=None):
    """Write a session folder the way Copilot does: workspace.yaml and compact events.jsonl."""
    folder = os.path.join(str(root), name)
    os.makedirs(folder, exist_ok=True)
    if workspace:
        with open(os.path.join(folder, "workspace.yaml"), "w") as f:
            f.write(workspace)
    path = os.path.join(folder, "events.jsonl")
    with open(path, "w") as f:
        for line in events:
            f.write(json.dumps(line, separators=(",", ":"), ensure_ascii=False) + "\n")
    mtime = NOW if mtime is None else mtime
    os.utime(path, (mtime, mtime))
    return folder


@pytest.fixture
def copilot(tmp_path):
    folder = tmp_path / "copilot"
    folder.mkdir()
    return folder


@pytest.fixture
def projects(tmp_path):
    folder = tmp_path / "projects"
    folder.mkdir()
    return folder


@pytest.fixture
def support(tmp_path, monkeypatch):
    folder = tmp_path / "support"
    folder.mkdir()
    monkeypatch.setenv("DESKBOARD_HOME", str(folder))
    return str(folder)


@pytest.fixture
def settings(projects, copilot):
    """Default config, reading sessions from the temporary folders."""
    cfg, warnings = config.from_dict(
        {
            "sources": {
                "claude_sessions": {"projects_dir": str(projects)},
                "copilot_sessions": {"sessions_dir": str(copilot)},
            }
        }
    )
    assert warnings == []
    return cfg
