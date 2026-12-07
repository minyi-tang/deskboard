import io
import json
import os

import pytest

from deskboard import cli
from deskboard import permission_hook as ph
from deskboard.sources import claude_sessions as cs
from tests.conftest import NOW

PAYLOAD = {
    "session_id": "s1",
    "hook_event_name": "PermissionRequest",
    "tool_name": "Bash",
    "tool_input": {"command": "deploy --token hunter2"},
}


@pytest.fixture
def claude_home(tmp_path, monkeypatch):
    folder = tmp_path / "claude"
    folder.mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(folder))
    return folder


def test_record_keeps_the_tool_name_and_never_its_input(support):
    assert ph.record(PAYLOAD, NOW, support)
    path = cs.prompt_path(support, "s1")
    with open(path) as f:
        text = f.read()
    assert json.loads(text) == {"at": NOW, "tool": "Bash"}
    assert "hunter2" not in text
    assert cs.read_prompt(support, "s1") == {"at": NOW, "tool": "Bash"}


@pytest.mark.parametrize(
    "change",
    [
        {"hook_event_name": "Notification"},
        {"session_id": "../../etc/passwd"},
        {"session_id": 7},
        {"tool_name": ""},
        {"tool_name": None},
    ],
)
def test_record_refuses_what_it_does_not_recognise(support, change):
    assert not ph.record(dict(PAYLOAD, **change), NOW, support)
    assert not os.path.exists(os.path.join(support, cs.PROMPTS_DIR))
    assert not ph.record(["not", "a", "dict"], NOW, support)


def test_record_sweeps_files_of_sessions_long_gone(support):
    old, recent = cs.prompt_path(support, "old"), cs.prompt_path(support, "recent")
    os.makedirs(os.path.dirname(old))
    for path, age in ((old, ph.KEEP_SECONDS + 60), (recent, 60)):
        with open(path, "w") as f:
            f.write("{}")
        os.utime(path, (NOW - age, NOW - age))
    ph.record(PAYLOAD, NOW, support)
    assert not os.path.exists(old)
    assert os.path.exists(recent)
    assert os.path.exists(cs.prompt_path(support, "s1"))


def test_the_hook_prints_nothing_and_never_fails(support, capsys):
    # Claude Code reads a PermissionRequest hook's output as a decision.
    assert ph.run_record(io.StringIO(json.dumps(PAYLOAD)), support) == 0
    assert ph.run_record(io.StringIO("not json"), support) == 0
    assert ph.run_record(io.StringIO(json.dumps(PAYLOAD)), "/dev/null/nowhere") == 0
    out = capsys.readouterr()
    assert (out.out, out.err) == ("", "")
    assert cs.read_prompt(support, "s1")["tool"] == "Bash"


def test_install_adds_one_entry_and_keeps_the_rest(claude_home):
    path = claude_home / "settings.json"
    theirs = {"hooks": [{"type": "command", "command": "say prompt"}]}
    path.write_text(json.dumps({"model": "x", "hooks": {"PermissionRequest": [theirs]}}))
    ph.install(str(path))
    ph.install(str(path))  # twice changes nothing more
    settings = json.loads(path.read_text())
    assert settings["model"] == "x"
    groups = settings["hooks"]["PermissionRequest"]
    assert groups[0] == theirs
    assert len(groups) == 2
    (handler,) = groups[1]["hooks"]
    assert handler["type"] == "command"
    assert handler["command"].endswith("-m deskboard hook record")
    assert handler["timeout"] == ph.TIMEOUT_SECONDS
    assert ph.installed(str(path))


def test_install_creates_the_settings_file_when_there_is_none(claude_home):
    path = claude_home / "settings.json"
    ph.install(str(path))
    assert list(json.loads(path.read_text())["hooks"]) == ["PermissionRequest"]


def test_remove_restores_the_settings_and_deletes_the_markers(claude_home, support):
    path = claude_home / "settings.json"
    before = {"model": "x", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "a"}]}]}}
    path.write_text(json.dumps(before))
    ph.install(str(path))
    ph.record(PAYLOAD, NOW, support)
    assert ph.remove(str(path), support) is True
    assert json.loads(path.read_text()) == before
    assert not os.path.exists(os.path.join(support, cs.PROMPTS_DIR))
    assert not ph.installed(str(path))
    assert ph.remove(str(path), support) is False


def test_remove_leaves_no_empty_hooks_table_behind(claude_home, support):
    path = claude_home / "settings.json"
    ph.install(str(path))
    ph.remove(str(path), support)
    assert json.loads(path.read_text()) == {}


@pytest.mark.parametrize(
    "text", ["{not json", "[]", '{"hooks": []}', '{"hooks": {"PermissionRequest": {}}}']
)
def test_a_settings_file_we_cannot_read_is_left_alone(claude_home, text):
    path = claude_home / "settings.json"
    path.write_text(text)
    with pytest.raises(ph.HookError):
        ph.install(str(path))
    assert path.read_text() == text


def test_install_writes_through_a_linked_settings_file(claude_home, tmp_path):
    real = tmp_path / "dotfiles-settings.json"
    real.write_text("{}")
    link = claude_home / "settings.json"
    link.symlink_to(real)
    ph.install(str(link))
    assert link.is_symlink()
    assert ph.installed(str(real))


def test_cli_installs_reports_and_removes(claude_home, support, capsys):
    path = claude_home / "settings.json"
    assert cli.main(["hook", "status"]) == 0
    assert "not installed" in capsys.readouterr().out
    assert not path.exists()  # looking never writes
    assert cli.main(["hook", "install"]) == 0
    assert str(path) in capsys.readouterr().out
    assert cli.main(["hook", "status"]) == 0
    assert "is installed" in capsys.readouterr().out
    assert cli.main(["hook", "remove"]) == 0
    assert "Removed" in capsys.readouterr().out
    assert cli.main(["hook", "remove"]) == 0
    assert "not installed" in capsys.readouterr().out


def test_cli_refuses_a_broken_settings_file(claude_home, support, capsys):
    (claude_home / "settings.json").write_text("{oops")
    assert cli.main(["hook", "install"]) == 1
    assert "not valid JSON" in capsys.readouterr().err


def test_cli_record_reads_the_hook_input_from_stdin(support, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(PAYLOAD)))
    assert cli.main(["hook", "record"]) == 0
    assert capsys.readouterr().out == ""
    assert cs.read_prompt(support, "s1")["tool"] == "Bash"
