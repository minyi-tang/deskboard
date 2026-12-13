import os

from deskboard.sources import copilot_sessions as cp
from tests.conftest import NOW, event, write_copilot

WORKSPACE = "id: s1\ncwd: /Users/me/code/app\nrepository: me/app\nname: Set up storage\n"


def start(ts, call, tool, **args):
    return event(ts, "tool.execution_start", toolCallId=call, toolName=tool, arguments=args)


def done(ts, call):
    return event(ts, "tool.execution_complete", toolCallId=call, success=True)


def message(ts, tools=0):
    return event(ts, "assistant.message", content="", toolRequests=[{"name": "x"}] * tools)


def turn(ts, kind="start"):
    return event(ts, "assistant.turn_" + kind, turnId="0")


def prompt(ts, text="set up storage", **extra):
    return event(ts, "user.message", content=text, **extra)


def one(copilot, settings, events, workspace=WORKSPACE, **kw):
    folder = write_copilot(copilot, "s1", events, workspace, **kw)
    return cp.parse_session(folder, NOW, settings["sources"]["copilot_sessions"])


def test_workspace_file_is_read_without_a_yaml_library(tmp_path):
    path = tmp_path / "workspace.yaml"
    path.write_text(
        "id: abc\n"
        "cwd: /Users/me/code/app\n"
        "name: 'It''s a plan: step one'\n"
        'branch: "feat/\\"x\\""\n'
        "summary: |-\n  first line\n  second line\n"
        "user_named: false\n"
        "- not a pair\n"
    )
    assert cp.read_workspace(str(path)) == {
        "id": "abc",
        "cwd": "/Users/me/code/app",
        "name": "It's a plan: step one",
        "branch": 'feat/"x"',
        "summary": "first line second line",
        "user_named": "false",
    }
    assert cp.read_workspace(str(tmp_path / "missing.yaml")) == {}


def test_repo_comes_from_the_repository_then_the_git_root():
    assert cp.repo_of({"repository": "me/app", "git_root": "/x/other"}, {}) == "app"
    assert cp.repo_of({"git_root": "/Users/me/code/site/"}, {}) == "site"
    assert cp.repo_of({}, {"repository": "me/tool"}) == "tool"
    assert cp.repo_of({"cwd": "/Users/me"}, {}) is None


def test_pending_question_means_waiting_and_shows_the_question(copilot, settings):
    s = one(
        copilot,
        settings,
        [
            prompt(NOW - 900),
            turn(NOW - 890),
            message(NOW - 601, tools=1),
            start(NOW - 600, "c1", "ask_user", question="Which database should I use?"),
        ],
    )
    assert s["status"] == "waiting"
    assert s["ask"] == "Which database should I use?"
    assert s["since"] == NOW - 600
    assert (s["tool"], s["repo"], s["title"], s["id"]) == ("Copilot", "app", "Set up storage", "s1")


def test_a_copilot_session_is_opened_in_the_copilot_app_never_in_claude(copilot, settings):
    # Copilot names its session folders with UUIDs, the shape the shell opens in Claude,
    # so the app the session names is all that tells the two apart.
    good = "0f8fad5b-d9cb-469f-a165-70867728950e"
    events = [prompt(NOW - 900), start(NOW - 600, "c1", "ask_user", question="Which?")]
    sessions = settings["sources"]["copilot_sessions"]
    named = cp.parse_session(write_copilot(copilot, good, events, WORKSPACE), NOW, sessions)
    assert (named["status"], named["session"], named["app"]) == ("waiting", good, "copilot")
    # A session in the cloud is an agent task, which that link does not resume: its task page opens.
    task = "https://github.com/me/app/tasks/1"
    cloud = [event(NOW - 950, "session.info", infoType="remote", url=task)] + events
    remote = cp.parse_session(write_copilot(copilot, good, cloud, WORKSPACE), NOW, sessions)
    assert (remote["session"], remote["app"], remote["url"]) == (None, "copilot", task)
    # A folder name is not something to trust: any other shape gets no session to open.
    other = cp.parse_session(
        write_copilot(copilot, "notes; open -a x", events, WORKSPACE), NOW, sessions
    )
    assert (other["id"], other["session"]) == ("notes; open -a x", None)


def test_pending_plan_approval_means_waiting(copilot, settings):
    s = one(
        copilot,
        settings,
        [prompt(NOW - 900), turn(NOW - 890), start(NOW - 600, "c1", "exit_plan_mode", summary="x")],
    )
    assert (s["status"], s["ask"]) == ("waiting", "Wants you to approve its plan")


def test_unanswered_permission_request_means_waiting(copilot, settings):
    events = [
        prompt(NOW - 900),
        turn(NOW - 890),
        start(NOW - 601, "c1", "bash", command="make deploy"),
        event(
            NOW - 600,
            "permission.requested",
            requestId="r1",
            permissionRequest={"kind": "shell", "fullCommandText": "make deploy"},
        ),
    ]
    s = one(copilot, settings, events)
    assert (s["status"], s["since"]) == ("waiting", NOW - 600)
    # The command itself is not put on the board.
    assert s["ask"] == "Wants your permission to run a command"
    events[-1]["data"]["permissionRequest"]["kind"] = "something-new"
    assert one(copilot, settings, events)["ask"] == "Wants your permission to continue"
    events.append(event(NOW - 590, "permission.completed", requestId="r1", result={}))
    assert one(copilot, settings, events)["status"] == "running"


def test_answered_question_is_no_longer_waiting(copilot, settings):
    s = one(
        copilot,
        settings,
        [
            prompt(NOW - 900),
            turn(NOW - 890),
            start(NOW - 600, "c1", "ask_user", question="Which?"),
            done(NOW - 500, "c1"),
            turn(NOW - 499, "end"),
            turn(NOW - 60),
        ],
    )
    assert s["status"] == "running"
    assert s["startedAt"] == NOW - 900


def test_old_question_drops_out_after_the_waiting_window(copilot, settings):
    events = [prompt(NOW - 90000), start(NOW - 30 * 3600, "c1", "ask_user", question="Which?")]
    assert one(copilot, settings, events) is None


def test_pending_tool_call_means_running_and_goes_quiet(copilot, settings):
    events = [
        prompt(NOW - 900),
        turn(NOW - 890),
        message(NOW - 31, tools=1),
        start(NOW - 30, "c1", "bash", command="make test"),
    ]
    s = one(copilot, settings, events)
    assert s["status"] == "running" and "quietFor" not in s
    events = [prompt(NOW - 1300), start(NOW - 1200, "c1", "bash", command="make test")]
    s = one(copilot, settings, events)
    assert (s["status"], s["quietFor"]) == ("running", 1200)
    # Past stale_running_hours the call was abandoned.
    events = [prompt(NOW - 9000), start(NOW - 8000, "c1", "bash", command="make test")]
    assert one(copilot, settings, events) is None


def test_between_model_steps_a_recent_turn_is_running(copilot, settings):
    events = [
        prompt(NOW - 900),
        turn(NOW - 890),
        message(NOW - 100, tools=1),
        start(NOW - 99, "c1", "view", path="a"),
        done(NOW - 98, "c1"),
        turn(NOW - 97, "end"),
    ]
    assert one(copilot, settings, events)["status"] == "running"
    # With nothing pending, ten silent minutes mean the process is gone.
    events = [prompt(NOW - 900), turn(NOW - 890), message(NOW - 700, tools=1)]
    assert one(copilot, settings, events) is None


def test_task_complete_means_done_with_the_summary_as_note(copilot, settings):
    s = one(
        copilot,
        settings,
        [
            prompt(NOW - 900),
            turn(NOW - 890),
            message(NOW - 302, tools=1),
            start(NOW - 301, "c1", "task_complete", summary="x"),
            done(NOW - 301, "c1"),
            event(NOW - 300, "session.task_complete", summary="Storage is set up. Tests pass."),
            turn(NOW - 299, "end"),
            event(NOW - 100, "session.shutdown", shutdownType="routine"),
        ],
    )
    assert (s["status"], s["finishedAt"]) == ("done", NOW - 300)
    assert s["note"] == "Storage is set up."


def test_a_reply_with_no_tool_call_ends_the_turn(copilot, settings):
    events = [
        prompt(NOW - 900),
        turn(NOW - 890),
        message(NOW - 301),
        turn(NOW - 300, "end"),
    ]
    s = one(copilot, settings, events)
    assert (s["status"], s["finishedAt"]) == ("done", NOW - 300)
    assert "note" not in s
    # Reopening the session later is not new work and does not move the finish time.
    events.append(event(NOW - 200, "session.shutdown"))
    events.append(event(NOW - 10, "session.resume"))
    assert one(copilot, settings, events)["finishedAt"] == NOW - 300
    # A new prompt puts it back to work.
    events.append(prompt(NOW - 5, "one more thing"))
    assert one(copilot, settings, events)["status"] == "running"


def test_finished_turn_drops_out_after_the_done_window(copilot, settings):
    events = [prompt(NOW - 30000), event(NOW - 7 * 3600, "session.task_complete", summary="ok")]
    assert one(copilot, settings, events) is None


def test_a_turn_cut_short_is_not_shown(copilot, settings):
    running = [prompt(NOW - 900), turn(NOW - 890), start(NOW - 60, "c1", "ask_user", question="?")]
    assert one(copilot, settings, running + [event(NOW - 30, "abort", reason="x")]) is None
    assert one(copilot, settings, running + [event(NOW - 30, "session.shutdown")]) is None


def test_a_steering_message_does_not_clear_a_pending_call(copilot, settings):
    s = one(
        copilot,
        settings,
        [
            prompt(NOW - 3000),
            turn(NOW - 2990),
            start(NOW - 2000, "c1", "bash", command="make test"),
            prompt(NOW - 1000, "also run lint", delivery="steering"),
        ],
    )
    assert (s["status"], s["startedAt"]) == ("running", NOW - 3000)


def test_sub_agent_events_do_not_change_the_status(copilot, settings):
    s = one(
        copilot,
        settings,
        [
            prompt(NOW - 900),
            turn(NOW - 890),
            start(NOW - 600, "c1", "task", prompt="look around"),
            event(NOW - 500, "assistant.message", agent="sub", toolRequests=[]),
            event(NOW - 499, "assistant.turn_end", agent="sub", turnId="0"),
            event(NOW - 400, "tool.execution_start", toolCallId="c2", parentToolCallId="c1"),
        ],
    )
    assert s["status"] == "running"
    assert s["lastAt"] == NOW - 600


def test_title_falls_back_to_the_first_prompt_the_person_typed(copilot, settings):
    events = [
        prompt(NOW - 900, "<context>injected</context>"),
        prompt(NOW - 890, "keep going", source="autopilot"),
        prompt(NOW - 880, "rename the module"),
        turn(NOW - 60),
    ]
    s = one(copilot, settings, events, workspace="cwd: /Users/me\n")
    assert (s["title"], s["repo"]) == ("rename the module", None)
    s = one(copilot, settings, [turn(NOW - 60)], workspace="cwd: /Users/me\n")
    assert s["title"] == "Untitled session"


def test_a_session_nobody_named_is_called_by_what_it_was_asked(copilot, settings):
    # The Copilot app names every new session "New session" until someone renames it,
    # and marks some of them as named by the user all the same.
    events = [prompt(NOW - 880, "rename the module"), turn(NOW - 60)]
    for name in ("New session", "new session", "'New session'", "  New Session  "):
        for flag in ("false", "true"):
            workspace = "cwd: /Users/me\nname: %s\nuser_named: %s\n" % (name, flag)
            s = one(copilot, settings, events, workspace=workspace)
            assert s["title"] == "rename the module", (name, flag)
    # With nothing the person typed, it is untitled, not "New session".
    workspace = "cwd: /Users/me\nname: New session\n"
    s = one(copilot, settings, [turn(NOW - 60)], workspace=workspace)
    assert s["title"] == "Untitled session"
    # A name that only starts like the placeholder is a name.
    workspace = "cwd: /Users/me\nname: New session store\n"
    s = one(copilot, settings, events, workspace=workspace)
    assert s["title"] == "New session store"


def test_only_a_github_task_link_becomes_the_url(copilot, settings):
    link = "https://github.com/me/tool/tasks/1"
    events = [
        event(NOW - 900, "session.start", context={"repository": "me/tool"}),
        event(NOW - 899, "session.info", infoType="remote", url=link),
        prompt(NOW - 890),
        turn(NOW - 60),
    ]
    s = one(copilot, settings, events, workspace="")
    assert (s["url"], s["repo"]) == (link, "tool")
    events[1] = event(NOW - 899, "session.info", url="http://github.com.evil.test/x")
    assert one(copilot, settings, events, workspace="")["url"] is None


def test_unreadable_lines_and_unknown_events_are_skipped(copilot, settings):
    folder = write_copilot(
        copilot,
        "s1",
        [prompt(NOW - 900), event(NOW - 800, "hook.start", hookType="x"), turn(NOW - 60)],
        WORKSPACE,
    )
    with open(os.path.join(folder, "events.jsonl"), "a") as f:
        f.write('{"type":"assistant.turn_end" broken\n')
        f.write('{"type":"session.task_complete","data":"not a dict","timestamp":5}\n')
        f.write("[1,2]\n")
    s = cp.parse_session(folder, NOW, settings["sources"]["copilot_sessions"])
    assert (s["status"], s["lastAt"]) == ("running", NOW - 60)
    empty = write_copilot(copilot, "s2", [event(NOW, "hook.start")])
    assert cp.parse_session(empty, NOW, settings["sources"]["copilot_sessions"]) is None


def test_collect_groups_lanes_and_respects_settings(copilot, settings):
    cfg = settings["sources"]["copilot_sessions"]
    ask = [prompt(NOW - 900), start(NOW - 600, "c1", "ask_user", question="Which?")]
    write_copilot(copilot, "a", ask, WORKSPACE)
    write_copilot(copilot, "b", [prompt(NOW - 900), turn(NOW - 30)], WORKSPACE)
    finished = [prompt(NOW - 900), event(NOW - 300, "session.task_complete", summary="ok")]
    write_copilot(copilot, "c", finished, "repository: me/journal\n")
    write_copilot(copilot, "old", ask, WORKSPACE, mtime=NOW - 30 * 3600)
    os.makedirs(os.path.join(str(copilot), "no-events"))

    lanes = cp.collect(NOW, cfg)
    assert [[s["id"] for s in lanes[k]] for k in ("waiting", "running", "done")] == [
        ["a"],
        ["b"],
        ["c"],
    ]
    assert all("status" not in s for lane in lanes.values() for s in lane)

    lanes = cp.collect(NOW, dict(cfg, ignore_repos=["journal"]))
    assert lanes["done"] == []
    assert cp.collect(NOW, dict(cfg, enabled=False)) == {"waiting": [], "running": [], "done": []}
    missing = dict(cfg, sessions_dir=str(copilot / "nowhere"))
    assert cp.collect(NOW, missing) == {"waiting": [], "running": [], "done": []}
