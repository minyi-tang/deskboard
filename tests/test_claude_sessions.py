import os

from deskboard.sources import claude_sessions as cs
from tests.conftest import NOW, assistant, tool_result, user, write_log


def one(projects, settings, lines, **kw):
    path = write_log(projects, "s1", lines, **kw)
    return cs.parse_session(path, NOW, settings["sources"]["claude_sessions"])


def test_repo_of_handles_worktrees_and_scratch():
    assert cs.repo_of("/Users/me/code/app") == "app"
    assert cs.repo_of("/Users/me/code/app/.claude/worktrees/fix-1") == "app"
    assert cs.repo_of("/Users/me/Library/scratch-workspaces/x/y") is None
    assert cs.repo_of(None) is None


def test_plan_replay_tracks_the_current_step():
    plan = cs.apply_plan_update(
        [],
        {
            "items": [
                {"content": "a", "status": "in_progress"},
                {"content": "b", "status": "pending"},
                {"content": "c", "status": "pending"},
            ]
        },
    )
    plan = cs.apply_plan_update(plan, {"advance": True})
    assert [p["status"] for p in plan] == ["completed", "in_progress", "pending"]
    plan = cs.apply_plan_update(plan, {"done": [2], "start": 3})
    assert [p["status"] for p in plan] == ["completed", "completed", "in_progress"]
    # Out-of-range numbers are ignored rather than raising.
    assert cs.apply_plan_update(plan, {"done": [9], "start": 0}) == plan


def test_pending_question_means_waiting_and_shows_the_question(projects, settings):
    ask = {"questions": [{"question": "Which database should I use?"}]}
    s = one(
        projects,
        settings,
        [
            user(NOW - 900, "set up storage", cwd="/Users/me/code/app"),
            assistant(NOW - 600, tools=[("t1", "AskUserQuestion", ask)], stop="tool_use"),
        ],
    )
    assert s["status"] == "waiting"
    assert s["ask"] == "Which database should I use?"
    assert s["since"] == NOW - 600
    assert s["repo"] == "app"
    assert s["title"] == "set up storage"


def test_pending_plan_approval_means_waiting(projects, settings):
    s = one(
        projects,
        settings,
        [
            user(NOW - 900, "plan it"),
            assistant(NOW - 600, tools=[("t1", "ExitPlanMode", {})], stop="tool_use"),
        ],
    )
    assert (s["status"], s["ask"]) == ("waiting", "Wants you to approve its plan")


def test_answered_question_is_no_longer_waiting(projects, settings):
    s = one(
        projects,
        settings,
        [
            user(NOW - 900, "go"),
            assistant(NOW - 600, tools=[("t1", "AskUserQuestion", {})], stop="tool_use"),
            tool_result(NOW - 500, "t1"),
            assistant(NOW - 60, "working on it"),
        ],
    )
    assert s["status"] == "running"


def test_pending_tool_is_running_with_step_and_quiet_time(projects, settings):
    plan = {
        "items": [
            {"content": "Read the code", "status": "completed"},
            {"content": "Write the fix", "status": "in_progress"},
            {"content": "Run tests", "status": "pending"},
        ]
    }
    s = one(
        projects,
        settings,
        [
            user(NOW - 1200, "fix the bug"),
            assistant(
                NOW - 1000, tools=[("p1", "mcp__ccd_turn__update_plan", plan)], stop="tool_use"
            ),
            tool_result(NOW - 999, "p1"),
            assistant(NOW - 400, tools=[("b1", "Bash", {"command": "make"})], stop="tool_use"),
        ],
    )
    assert s["status"] == "running"
    assert (s["activity"], s["step"], s["total"]) == ("Write the fix", 2, 3)
    assert s["quietFor"] == 400


def test_running_session_with_recent_output_is_not_flagged_quiet(projects, settings):
    s = one(
        projects,
        settings,
        [
            user(NOW - 100, "go"),
            assistant(NOW - 30, tools=[("b1", "Bash", {})], stop="tool_use"),
        ],
    )
    assert s["status"] == "running" and "quietFor" not in s


def test_tool_call_pending_for_hours_is_dropped_as_abandoned(projects, settings):
    s = one(
        projects,
        settings,
        [
            user(NOW - 4 * 3600, "go"),
            assistant(NOW - 3 * 3600, tools=[("b1", "Bash", {})], stop="tool_use"),
        ],
    )
    assert s is None


def test_finished_turn_is_done_with_the_recap_as_note(projects, settings):
    wrap = {"recap": "The fix is in and tests pass. Nothing is committed."}
    s = one(
        projects,
        settings,
        [
            user(NOW - 900, "fix it"),
            assistant(NOW - 700, tools=[("w1", "mcp__ccd_turn__wrap_up", wrap)], stop="tool_use"),
            tool_result(NOW - 699, "w1"),
            assistant(NOW - 600, "Done.", stop="end_turn"),
        ],
    )
    assert s["status"] == "done"
    assert s["finishedAt"] == NOW - 600
    assert s["note"] == "The fix is in and tests pass."


def test_finished_turn_with_a_question_shows_it_in_the_note(projects, settings):
    wrap = {"recap": "Ready.", "ask": "Commit this?"}
    s = one(
        projects,
        settings,
        [
            user(NOW - 900, "fix it"),
            assistant(NOW - 700, tools=[("w1", "wrap_up", wrap)], stop="tool_use"),
            tool_result(NOW - 699, "w1"),
            assistant(NOW - 600, "Done.", stop="end_turn"),
        ],
    )
    assert (s["status"], s["note"]) == ("done", "Asks: Commit this?")


def test_blocked_wrap_up_means_waiting(projects, settings):
    wrap = {"recap": "Stuck.", "ask": "Which account should I use?", "blocked": True}
    s = one(
        projects,
        settings,
        [
            user(NOW - 900, "deploy"),
            assistant(NOW - 700, tools=[("w1", "wrap_up", wrap)], stop="tool_use"),
            tool_result(NOW - 699, "w1"),
            assistant(NOW - 600, "I need an answer.", stop="end_turn"),
        ],
    )
    assert (s["status"], s["ask"]) == ("waiting", "Which account should I use?")


def test_a_new_prompt_clears_the_previous_turns_wrap_up(projects, settings):
    wrap = {"recap": "Stuck.", "ask": "Which account?", "blocked": True}
    s = one(
        projects,
        settings,
        [
            user(NOW - 900, "deploy"),
            assistant(NOW - 700, tools=[("w1", "wrap_up", wrap)], stop="tool_use"),
            tool_result(NOW - 699, "w1"),
            assistant(NOW - 600, "I need an answer.", stop="end_turn"),
            user(NOW - 300, "use staging"),
            assistant(NOW - 100, "Deployed.", stop="end_turn"),
        ],
    )
    assert s["status"] == "done" and "note" not in s


def test_old_finished_turn_is_dropped(projects, settings):
    s = one(
        projects,
        settings,
        [
            user(NOW - 8 * 3600, "fix it"),
            assistant(NOW - 7 * 3600, "Done.", stop="end_turn"),
        ],
    )
    assert s is None


def test_custom_title_and_pr_link_are_used(projects, settings):
    s = one(
        projects,
        settings,
        [
            {"type": "custom-title", "customTitle": "Fix login"},
            {"type": "pr-link", "prUrl": "https://github.com/o/r/pull/7"},
            user(NOW - 900, "<system-reminder>ignore</system-reminder>"),
            user(NOW - 800, "the login is broken"),
            assistant(NOW - 600, "Fixed.", stop="end_turn"),
        ],
    )
    assert (s["title"], s["url"]) == ("Fix login", "https://github.com/o/r/pull/7")


def test_subagent_lines_and_broken_lines_are_ignored(projects, settings):
    path = write_log(
        projects,
        "s1",
        [
            user(NOW - 900, "go"),
            assistant(NOW - 600, "Done.", stop="end_turn"),
            assistant(NOW - 500, tools=[("x", "Bash", {})], stop="tool_use", isSidechain=True),
        ],
    )
    with open(path, "a") as f:
        f.write('{"type":"assistant", broken\n')
    s = cs.parse_session(path, NOW, settings["sources"]["claude_sessions"])
    assert s["status"] == "done"


def test_empty_or_missing_log_gives_none(projects, settings):
    assert one(projects, settings, []) is None
    missing = os.path.join(str(projects), "nope.jsonl")
    assert cs.parse_session(missing, NOW, settings["sources"]["claude_sessions"]) is None


def test_collect_groups_sorts_and_skips_old_files(projects, settings):
    def running(name, quiet):
        write_log(
            projects,
            name,
            [
                user(NOW - 1000, name),
                assistant(NOW - quiet, tools=[("b", "Bash", {})], stop="tool_use"),
            ],
            mtime=NOW - quiet,
        )

    running("fresh", 20)
    running("stalled", 900)
    write_log(projects, "old", [user(NOW - 30, "x")], mtime=NOW - 3 * 86400)
    write_log(
        projects,
        "ask",
        [
            user(NOW - 900, "q"),
            assistant(NOW - 600, tools=[("t1", "AskUserQuestion", {})], stop="tool_use"),
        ],
        mtime=NOW - 600,
    )
    lanes = cs.collect(NOW, settings["sources"]["claude_sessions"])
    # The stalled session comes first: it is the one that may have died.
    assert [s["id"] for s in lanes["running"]] == ["stalled", "fresh"]
    assert [s["id"] for s in lanes["waiting"]] == ["ask"]
    assert lanes["done"] == []
    assert all("status" not in s for lane in lanes.values() for s in lane)


def test_collect_honours_enabled_and_ignore_repos(projects, settings):
    write_log(
        projects,
        "a",
        [
            user(NOW - 100, "go", cwd="/Users/me/code/secret"),
            assistant(NOW - 30, tools=[("b", "Bash", {})], stop="tool_use"),
        ],
        mtime=NOW - 30,
    )
    s = dict(settings["sources"]["claude_sessions"])
    assert len(cs.collect(NOW, s)["running"]) == 1
    assert cs.collect(NOW, dict(s, ignore_repos=["secret"]))["running"] == []
    assert cs.collect(NOW, dict(s, enabled=False)) == {"waiting": [], "running": [], "done": []}


def test_only_a_well_formed_session_id_can_be_opened(projects, settings):
    good = "0f8fad5b-d9cb-469f-a165-70867728950e"
    assert cs.openable(good) == good
    assert cs.openable(good.upper()) == good
    for bad in ["notes", good + "x", good + "\n", good.replace("-", ""), "", None, 7]:
        assert cs.openable(bad) is None
    lines = [user(NOW - 60, "go"), assistant(NOW - 30, "Done.", stop="end_turn")]
    sessions = settings["sources"]["claude_sessions"]
    named = cs.parse_session(write_log(projects, good, lines), NOW, sessions)
    other = cs.parse_session(write_log(projects, "notes; open -a x", lines), NOW, sessions)
    assert (named["id"], named["session"]) == (good, good)
    assert (other["id"], other["session"]) == ("notes; open -a x", None)
