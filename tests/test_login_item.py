import os
import plistlib

import pytest

from deskboard import cli, login_item, paths


@pytest.fixture
def agents(tmp_path, monkeypatch):
    """A stand-in for ~/Library/LaunchAgents, so no test writes a real login item."""
    folder = tmp_path / "LaunchAgents"
    monkeypatch.setenv("DESKBOARD_LAUNCH_AGENTS", str(folder))
    return str(folder)


def make_app(folder, name="Deskboard.app"):
    app = folder / name
    (app / "Contents").mkdir(parents=True)
    (app / "Contents" / "Info.plist").write_text("<plist/>")
    return str(app)


def test_it_is_off_until_turned_on(agents):
    assert login_item.status(agents) == "off"
    assert login_item.installed_app(agents) == ""
    assert not os.path.exists(agents)


def test_enable_writes_an_agent_that_opens_the_app_at_login(agents, tmp_path):
    app = make_app(tmp_path)
    path = login_item.enable(agents, app)
    assert path == os.path.join(agents, "local.deskboard.login.plist")
    with open(path, "rb") as handle:
        written = plistlib.load(handle)
    assert written == {
        "Label": "local.deskboard.login",
        "ProgramArguments": ["/usr/bin/open", "-g", app],
        "RunAtLoad": True,
        "LimitLoadToSessionType": "Aqua",
    }
    assert os.listdir(agents) == ["local.deskboard.login.plist"]
    assert login_item.status(agents, app) == "on"


def test_enable_follows_the_app_to_where_it_lives_now(agents, tmp_path):
    old = make_app(tmp_path)
    new = make_app(tmp_path / "Applications")
    login_item.enable(agents, old)
    assert login_item.status(agents, new) == "elsewhere"
    login_item.enable(agents, new + "/")
    assert login_item.installed_app(agents) == new
    assert login_item.status(agents, new) == "on"


def test_enable_refuses_a_path_that_is_not_an_app(agents, tmp_path):
    (tmp_path / "Folder").mkdir()
    for bad in (str(tmp_path / "Missing.app"), str(tmp_path / "Folder")):
        with pytest.raises(login_item.LoginItemError):
            login_item.enable(agents, bad)
    assert not os.path.exists(agents)


def test_disable_removes_the_agent_and_is_safe_to_repeat(agents, tmp_path):
    login_item.enable(agents, make_app(tmp_path))
    assert login_item.disable(agents) is True
    assert os.listdir(agents) == []
    assert login_item.disable(agents) is False
    assert login_item.status(agents) == "off"


def test_a_damaged_agent_file_reads_as_off(agents):
    os.makedirs(agents)
    with open(login_item.plist_path(agents), "w") as handle:
        handle.write("not a plist")
    assert login_item.status(agents) == "off"


def test_bundled_app_is_found_only_inside_a_bundle(tmp_path, monkeypatch):
    assert login_item.bundled_app() == ""
    inside = tmp_path / "Deskboard.app" / "Contents" / "Resources" / "deskboard" / "login_item.py"
    monkeypatch.setattr(login_item, "__file__", str(inside))
    assert login_item.bundled_app() == str(tmp_path / "Deskboard.app")


def test_launch_agents_dir_defaults_to_the_users_library(monkeypatch):
    monkeypatch.delenv("DESKBOARD_LAUNCH_AGENTS", raising=False)
    assert paths.launch_agents_dir() == os.path.expanduser("~/Library/LaunchAgents")


def test_cli_turns_it_on_reports_it_and_turns_it_off(agents, tmp_path, capsys):
    app = make_app(tmp_path)
    assert cli.main(["login-item", "status", "--app", app]) == 0
    assert capsys.readouterr().out == "off\n"
    assert cli.main(["login-item", "on", "--app", app]) == 0
    assert app in capsys.readouterr().out
    assert cli.main(["login-item", "status", "--app", app]) == 0
    assert capsys.readouterr().out == "on %s\n" % app
    other = make_app(tmp_path / "other")
    assert cli.main(["login-item", "status", "--app", other]) == 0
    assert capsys.readouterr().out == "elsewhere %s\n" % app
    assert cli.main(["login-item", "off"]) == 0
    assert capsys.readouterr().out == "Launch at login is off.\n"
    assert cli.main(["login-item", "off"]) == 0
    assert capsys.readouterr().out == "Launch at login was already off.\n"
    assert os.listdir(agents) == []


def test_cli_on_needs_an_app_when_run_from_a_checkout(agents, capsys):
    assert cli.main(["login-item", "on"]) == 1
    assert "--app" in capsys.readouterr().err
    assert not os.path.exists(agents)
