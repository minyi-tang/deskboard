import pytest

from deskboard import config
from deskboard.agent import brief, pi
from tests.conftest import NOW, user, write_log


def test_message_lists_what_recall_found_as_marked_excerpts():
    sessions = [
        {
            "title": "Q3 budget numbers",
            "repo": "finance",
            "lastAt": NOW,
            "speaker": "Claude",
            "snippet": "headcount stays flat",
        }
    ]
    text = brief.message_for("Reply to Dana about the budget", sessions)
    assert text.startswith("Subject: Reply to Dana about the budget\n")
    assert "- Q3 budget numbers in finance, last on " in text
    assert "<excerpt>headcount stays flat</excerpt>" in text


def test_message_says_so_when_nothing_was_found():
    assert brief.message_for("Something new", []).endswith("No past Claude session mentions it.")


def test_run_hands_pi_the_brief_prompt_and_the_recalled_sessions(projects, support, settings):
    write_log(projects, "budget", [user(NOW - 3600, "Draft the budget reply to Dana")])
    settings["agent"]["enabled"] = True
    seen = {}

    def fake(agent_settings, system_prompt, message, cwd):
        seen.update(prompt=system_prompt, message=message, cwd=cwd)
        return "  Dana is waiting on the travel line.\n"

    assert (
        brief.run("budget Dana", settings, now=NOW, runner=fake)
        == "Dana is waiting on the travel line."
    )
    assert seen["prompt"].endswith("brief.md")
    assert "Draft the budget reply to Dana" in seen["message"]
    assert seen["cwd"] == support


def test_run_refuses_while_the_agent_is_off():
    cfg, _ = config.from_dict({})
    with pytest.raises(pi.PiError, match="The agent is off"):
        brief.run("anything", cfg, runner=lambda *a: "should not run")
