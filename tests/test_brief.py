import json
import os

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


ITEM = "0123456789abcdef"
NEEDS = [{"id": ITEM, "title": "Reply to Dana", "detail": "She asked about the travel line."}]


def needs():
    return NEEDS


def never(*args):
    raise AssertionError("should not run")


@pytest.fixture
def agent_on(settings):
    settings["agent"]["enabled"] = True
    return settings


def kept_file(support, item=ITEM):
    return os.path.join(support, "briefs", item + ".json")


def test_the_board_detail_goes_to_pi_with_the_subject():
    text = brief.message_for("Reply to Dana", [], "She asked about the travel line.")
    assert text.startswith(
        "Subject: Reply to Dana\nWhat the board says about it: She asked about the travel line.\n"
    )


def test_a_brief_for_an_item_is_kept_and_a_second_ask_reads_it(support, agent_on):
    seen = {}

    def fake(agent_settings, system_prompt, message, cwd):
        seen["message"] = message
        return "Dana is waiting on the travel line.\n\nDecided on 3 May: flat.\n"

    first = brief.for_item(ITEM, agent_on, needs, now=NOW, runner=fake)
    assert first == {
        "id": ITEM,
        "status": "ok",
        "text": "Dana is waiting on the travel line.\nDecided on 3 May: flat.",
    }
    assert "Subject: Reply to Dana" in seen["message"]
    assert "She asked about the travel line." in seen["message"]
    # Neither the agent nor the board is asked the second time.
    assert brief.for_item(ITEM, agent_on, never, now=NOW + 60, runner=never) == first
    assert os.stat(kept_file(support)).st_mode & 0o077 == 0


def test_a_kept_brief_is_read_even_while_the_agent_is_off(support, agent_on):
    brief.for_item(ITEM, agent_on, needs, now=NOW, runner=lambda *a: "Background.")
    agent_on["agent"]["enabled"] = False
    found = brief.for_item(ITEM, agent_on, never, now=NOW + 60, runner=never)
    assert found["text"] == "Background."


def test_a_kept_brief_goes_stale_and_old_files_are_removed(support, agent_on):
    brief.for_item(ITEM, agent_on, needs, now=NOW, runner=lambda *a: "Old.")
    old = kept_file(support, "f" * 16)
    with open(old, "w") as f:
        f.write("{}")
    os.utime(old, (NOW, NOW))
    later = NOW + brief.CACHE_HOURS * 3600 + 1
    found = brief.for_item(ITEM, agent_on, needs, now=later, runner=lambda *a: "New.")
    assert found["text"] == "New."
    assert not os.path.exists(old)


def test_a_hostile_answer_is_cleaned_and_capped(support, agent_on):
    answer = "<img src=x onerror=alert(1)>\x00\x1b[31m red\n" + "word " * 2000 + "\n\n" + "x\n" * 50
    text = brief.for_item(ITEM, agent_on, needs, now=NOW, runner=lambda *a: answer)["text"]
    assert len(text) <= brief.TEXT_CHARS and text.endswith("…")
    assert len(text.splitlines()) <= brief.TEXT_LINES
    assert all(ch.isprintable() or ch == "\n" for ch in text)
    # Markup stays the text it is; the page shows it with textContent.
    assert text.startswith("<img src=x onerror=alert(1)>")
    assert len(brief.clean("x\n" * 50).splitlines()) == brief.TEXT_LINES


def test_a_kept_file_is_not_trusted_either(support, agent_on):
    os.makedirs(os.path.join(support, "briefs"))
    with open(kept_file(support), "w") as f:
        json.dump({"generatedAt": NOW, "text": "a\x00b\n" + "y" * 5000}, f)
    text = brief.for_item(ITEM, agent_on, never, now=NOW, runner=never)["text"]
    assert text.startswith("a b\n") and len(text) <= brief.TEXT_CHARS
    with open(kept_file(support), "w") as f:
        f.write("[1, 2")
    found = brief.for_item(ITEM, agent_on, needs, now=NOW, runner=lambda *a: "Fresh.")
    assert found["text"] == "Fresh."


def test_the_answers_that_are_not_a_brief(support, agent_on):
    assert brief.for_item("f" * 16, agent_on, needs, now=NOW, runner=never)["status"] == "gone"
    empty = brief.for_item(ITEM, agent_on, needs, now=NOW, runner=lambda *a: " \n")
    assert empty["status"] == "error" and empty["text"]
    agent_on["agent"]["enabled"] = False
    off = brief.for_item(ITEM, agent_on, never, now=NOW, runner=never)
    assert off == {"id": ITEM, "status": "off", "text": ""}
    assert not os.path.exists(os.path.join(support, "briefs"))


def test_an_id_of_the_wrong_shape_is_never_looked_up(support, agent_on):
    for bad in ["../../etc/passwd", "0123456789ABCDEF", ITEM + "0", ITEM + "\n", "", None, 7]:
        found = brief.for_item(bad, agent_on, never, now=NOW, runner=never)
        assert found["status"] == "error" and found["id"] == ""


def test_a_failure_is_one_safe_line_and_nothing_is_kept(support, agent_on):
    def broken(*args):
        raise pi.PiError("pi exited with 1: token=abc123secret\nat " + "x " * 500)

    found = brief.for_item(ITEM, agent_on, needs, now=NOW, runner=broken)
    assert found["status"] == "error"
    assert "abc123secret" not in found["text"] and "\n" not in found["text"]
    assert len(found["text"]) <= brief.ERROR_CHARS
    assert not os.path.exists(os.path.join(support, "briefs"))

    def no_board():
        raise OSError("disk")

    assert brief.for_item(ITEM, agent_on, no_board, now=NOW, runner=never)["text"] == "disk"
