import json
import time

import pytest

from deskboard import cli
from deskboard.agent import brief
from tests.conftest import assistant, user, write_log


@pytest.fixture
def config_file(tmp_path, projects, support):
    path = tmp_path / "config.toml"
    path.write_text(
        '[sources.claude_sessions]\nprojects_dir = "%s"\n[sources.github]\nenabled = false\n'
        % projects
    )
    return str(path)


def test_collect_prints_one_json_state_object(config_file, capsys):
    assert cli.main(["--config", config_file, "collect"]) == 0
    state = json.loads(capsys.readouterr().out)
    assert state["headline"] == "Nothing needs you right now."
    assert state["warnings"] == []


def test_collect_carries_config_warnings_to_the_page(tmp_path, support, capsys):
    path = tmp_path / "config.toml"
    path.write_text(
        '[board]\naccent = "tomato"\n[sources.github]\nenabled = false\n[sources.claude_sessions]\nenabled = false\n[sources.copilot_sessions]\nenabled = false\n'
    )
    assert cli.main(["--config", str(path), "collect"]) == 0
    state = json.loads(capsys.readouterr().out)
    assert state["warnings"] == ["board.accent must look like #D97757; using the default"]
    assert state["board"]["panels"] == ["needs_you", "today", "can_wait"]


def test_recall_prints_matches_as_text_or_json(config_file, projects, capsys):
    import time

    now = time.time()
    write_log(
        projects,
        "s",
        [user(now - 120, "rotate the staging certificate"), assistant(now - 60, "Rotated.")],
    )
    assert cli.main(["--config", config_file, "recall", "staging", "certificate"]) == 0
    out = capsys.readouterr().out
    assert "you: rotate the staging certificate" in out
    assert cli.main(["--config", config_file, "recall", "--json", "certificate"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["id"] == "s"
    assert cli.main(["--config", config_file, "recall", "nonexistentword"]) == 0
    assert capsys.readouterr().out.strip() == "No session mentions that."


def test_triage_and_brief_report_that_the_agent_is_off(config_file, capsys):
    assert cli.main(["--config", config_file, "triage"]) == 3
    assert cli.main(["--config", config_file, "brief", "the", "budget"]) == 1
    assert "The agent is off" in capsys.readouterr().err
    assert cli.main(["--config", config_file, "brief"]) == 2


def test_brief_for_an_item_always_prints_one_json_answer(config_file, support, capsys):
    item = "0123456789abcdef"
    assert cli.main(["--config", config_file, "brief", "--item", item]) == 1
    assert json.loads(capsys.readouterr().out) == {"id": item, "status": "off", "text": ""}
    assert cli.main(["--config", config_file, "brief", "--item", "../x"]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "error"
    # A brief that was kept is read without the agent.
    brief.keep(item, "Dana is waiting.", time.time())
    assert cli.main(["--config", config_file, "brief", "--item", item]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "id": item,
        "status": "ok",
        "text": "Dana is waiting.",
    }


def test_config_prints_the_settings_in_effect(config_file, capsys):
    assert cli.main(["--config", config_file, "config"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["config"]["sources"]["github"]["enabled"] is False
    assert shown["warnings"] == []
