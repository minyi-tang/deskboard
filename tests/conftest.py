"""Shared helpers: fake session logs and settings, all under pytest's tmp_path."""

import datetime
import json
import os

import pytest

from deskboard import config

NOW = 1_800_000_000.0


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
def settings(projects):
    """Default config, reading sessions from the temporary projects folder."""
    cfg, warnings = config.from_dict(
        {"sources": {"claude_sessions": {"projects_dir": str(projects)}}}
    )
    assert warnings == []
    return cfg
