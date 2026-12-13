import json

import pytest

from deskboard import cli, config, doctor

MODELS = "provider   model   context\nanthropic  sonnet  200K\n"
CONNECTORS = (
    "Checking MCP server health…\n\n"
    "claude.ai Notes: https://notes.example.com/mcp?key=SECRET - ✔ Connected\n"
    "claude.ai Slack: https://mcp.slack.com/mcp - ✔ Connected\n"
    "claude.ai Microsoft 365: https://m365.example.com/mcp - ! Needs authentication\n"
)


class FakeTools:
    """Stands in for gh and pi: answers by the words after the binary, and records each call."""

    def __init__(self, answers=None, missing=()):
        self.answers = {
            "gh auth status": (0, "Logged in as someone, token gho_SECRET"),
            "pi --version": (0, "1.0.0"),
            "pi --offline --list-models": (0, MODELS),
            "pi mcp list --json": (0, servers(server("gmail"), server("calendar"))),
            "claude --version": (0, "2.0.0 (Claude Code)"),
            "claude auth status": (0, '{"loggedIn": true, "email": "someone@example.com"}'),
            "claude mcp list": (0, CONNECTORS),
            "copilot --version": (0, "GitHub Copilot CLI 1.0.0"),
            "copilot mcp list --json": (0, copilot_servers("WorkIQ", "github-mcp-server")),
        }
        self.answers.update(answers or {})
        self.missing = set(missing)
        self.calls = []

    def which(self, name, settings):
        return None if name in self.missing else "/fake/bin/" + name

    def runner(self, args, timeout=20):
        assert args[0].startswith("/fake/bin/")
        key = " ".join([args[0].rsplit("/", 1)[1]] + args[1:])
        self.calls.append(key)
        return self.answers[key]


def server(name, state="connected", tools=("search_threads", "list_events"), **extra):
    report = {"name": name, "enabled": True, "state": state, "tools": list(tools)}
    report.update(extra)
    return report


def copilot_servers(*names):
    listed = {n: {"type": "http", "url": "https://x.example.com/?key=SECRET"} for n in names}
    return json.dumps({"mcpServers": listed})


def servers(*reports):
    return json.dumps({"servers": list(reports), "errors": []})


@pytest.fixture
def folders(tmp_path):
    (tmp_path / "claude").mkdir()
    (tmp_path / "copilot").mkdir()
    return tmp_path


def settings_for(folders, **agent):
    cfg, warnings = config.from_dict(
        {
            "sources": {
                "claude_sessions": {"projects_dir": str(folders / "claude")},
                "copilot_sessions": {"sessions_dir": str(folders / "copilot")},
            },
            "agent": dict({"enabled": True, "runner": "pi"}, **agent),
        }
    )
    assert warnings == []
    return cfg


def check(settings, tools=None, warnings=(), version=(3, 12, 0)):
    tools = tools or FakeTools()
    results = doctor.check(
        settings, list(warnings), runner=tools.runner, which=tools.which, version=version
    )
    return {r["name"]: (r["status"], r["detail"]) for r in results}


def test_a_complete_setup_is_all_ok_and_exits_zero(folders):
    tools = FakeTools()
    lines = []
    code = doctor.run(
        settings_for(folders),
        [],
        out=lines.append,
        runner=tools.runner,
        which=tools.which,
        version=(3, 13, 1),
    )
    assert code == 0
    assert [line.split()[0] for line in lines[:-1]] == ["ok"] * 9
    assert lines[0].split() == ["ok", "Python", "3.13"]
    assert lines[-1] == "Everything that is switched on is ready."


def test_an_old_python_is_a_fix(folders):
    status, detail = check(settings_for(folders), version=(3, 10, 4))["Python"]
    assert status == "fix"
    assert "3.10 is too old" in detail and "3.11" in detail


def test_config_warnings_are_notes_not_failures(folders):
    results = check(settings_for(folders), warnings=["unknown setting board.colour"])
    assert results["Config"] == ("note", "config.toml: unknown setting board.colour")
    assert "fix" not in [status for status, _ in results.values()]


def test_a_missing_session_folder_is_a_note_and_a_disabled_source_is_off(folders):
    settings = settings_for(folders)
    settings["sources"]["claude_sessions"]["projects_dir"] = str(folders / "nowhere")
    settings["sources"]["copilot_sessions"]["enabled"] = False
    results = check(settings)
    assert results["Claude sessions"][0] == "note"
    assert "sources.claude_sessions.projects_dir" in results["Claude sessions"][1]
    assert results["Copilot sessions"] == ("off", "sources.copilot_sessions.enabled is false")


def test_github_missing_signed_out_and_unreachable(folders):
    settings = settings_for(folders)
    assert check(settings, FakeTools(missing=["gh"]))["GitHub"] == (
        "fix",
        "gh was not found; run: brew install gh",
    )
    signed_out = FakeTools({"gh auth status": (1, "")})
    assert check(settings, signed_out)["GitHub"] == (
        "fix",
        "gh is not signed in; run: gh auth login",
    )
    assert check(settings, FakeTools({"gh auth status": (None, "")}))["GitHub"][0] == "fix"


def test_github_is_not_called_when_the_source_is_off(folders):
    settings = settings_for(folders)
    settings["sources"]["github"]["enabled"] = False
    tools = FakeTools()
    assert check(settings, tools)["GitHub"][0] == "off"
    assert "gh auth status" not in tools.calls


def test_pi_missing_stops_the_agent_checks(folders):
    tools = FakeTools(missing=["pi"])
    results = check(settings_for(folders), tools)
    assert results["Pi"][0] == "fix"
    assert "npm install -g @earendil-works/pi-coding-agent" in results["Pi"][1]
    assert "Pi provider" not in results
    assert [c for c in tools.calls if c.startswith("pi")] == []


def test_pi_that_does_not_start_is_a_fix(folders):
    results = check(settings_for(folders), FakeTools({"pi --version": (127, "")}))
    assert results["Pi"] == (
        "fix",
        "pi is installed but does not start; it needs Node 22.19 or newer",
    )
    assert "Pi provider" not in results


def test_provider_with_no_model_set_reads_the_model_list(folders):
    none = "No models available. Use /login to log into a provider.\n"
    results = check(settings_for(folders), FakeTools({"pi --offline --list-models": (0, none)}))
    assert results["Pi provider"] == (
        "fix",
        "no provider is signed in; run: pi auth login anthropic",
    )
    assert check(settings_for(folders))["Pi provider"][0] == "ok"


def test_provider_with_a_model_set_asks_pi_without_refreshing(folders):
    key = "pi auth check --model openai/gpt-x --json --no-refresh"
    settings = settings_for(folders, model="openai/gpt-x")
    ready = FakeTools({key: (0, '{"status":"ready"}')})
    assert check(settings, ready)["Pi provider"][0] == "ok"
    assert key in ready.calls
    assert all("--credentials" not in call and "print-" not in call for call in ready.calls)
    not_ready = FakeTools({key: (1, '{"status":"not_ready"}')})
    assert check(settings, not_ready)["Pi provider"] == (
        "fix",
        "not signed in; run: pi auth login openai",
    )
    invalid = FakeTools({key: (2, '{"status":"invalid"}')})
    assert "provider/model" in check(settings, invalid)["Pi provider"][1]


def test_needed_servers_come_from_the_allowlist():
    tools = "read, mcp__gmail__search_threads,mcp__gmail__get_thread,mcp__calendar__*,mcp__*"
    assert doctor.needed_servers(tools) == {
        "gmail": ["search_threads", "get_thread"],
        "calendar": ["*"],
    }


def test_each_mcp_server_state_has_its_own_fix(folders):
    listing = servers(
        server("gmail", state="needs-auth", tools=()),
        server("slack", state="disconnected", tools=(), error="token xoxb-SECRET rejected"),
        server("teams", state="disabled", enabled=False, tools=()),
        server("drive", state="needs-auth", tools=(), authProvider="google"),
    )
    tools = FakeTools({"pi mcp list --json": (1, listing)})
    allow = "mcp__gmail__*,mcp__calendar__*,mcp__slack__*,mcp__teams__*,mcp__drive__*"
    results = check(settings_for(folders, tools=allow), tools)
    assert results["MCP gmail"] == ("fix", "needs sign-in; run: pi mcp login gmail")
    assert results["MCP calendar"][0] == "fix"
    assert "pi mcp add calendar --url <url>" in results["MCP calendar"][1]
    assert results["MCP slack"] == ("fix", "did not connect; run: pi mcp list")
    assert "disabled" in results["MCP teams"][1]
    assert results["MCP drive"][0] == "fix" and "google" not in results["MCP drive"][1]


def test_a_named_tool_the_server_does_not_offer_is_a_fix(folders):
    allow = "mcp__gmail__search_threads,mcp__gmail__send_everything,mcp__calendar__list_*"
    results = check(settings_for(folders, tools=allow))
    assert results["MCP gmail"][0] == "fix"
    assert "mcp__gmail__send_everything" not in results["MCP gmail"][1]
    assert "send_everything" in results["MCP gmail"][1]
    assert results["MCP calendar"] == ("ok", "connected, 2 tools")


def test_an_unreadable_server_list_and_an_empty_allowlist(folders):
    broken = FakeTools({"pi mcp list --json": (1, "not json")})
    assert check(settings_for(folders), broken)["MCP servers"][0] == "fix"
    results = check(settings_for(folders, tools="  "))
    assert results["Agent tools"][0] == "fix"
    assert not [name for name in results if name.startswith("MCP")]
    assert check(settings_for(folders, tools="read"))["MCP servers"][0] == "note"


def test_a_server_name_that_is_not_plain_is_never_put_in_a_command(folders):
    results = check(settings_for(folders, tools="mcp__x;rm -rf ~__*"))
    detail = results["MCP x;rm -rf ~"][1]
    assert "pi mcp add <server>" in detail and "rm" not in detail


def test_the_copilot_runner_checks_the_binary_and_the_server_it_reads(folders):
    tools = FakeTools()
    results = check(settings_for(folders, runner="copilot"), tools)
    assert results["Copilot"] == ("ok", "installed")
    assert results["Copilot sign-in"][0] == "note"
    assert results["MCP WorkIQ"] == ("ok", "added to Copilot")
    assert "Pi" not in results and "Claude Code" not in results
    assert "SECRET" not in json.dumps(results)
    assert [c for c in tools.calls if not c.startswith(("copilot", "gh"))] == []


def test_copilot_missing_not_starting_and_without_the_server(folders):
    cfg = settings_for(folders, runner="copilot")
    results = check(cfg, FakeTools(missing=["copilot"]))
    assert results["Copilot"][0] == "fix" and "MCP WorkIQ" not in results
    results = check(cfg, FakeTools({"copilot --version": (1, "")}))
    assert results["Copilot"] == ("fix", "copilot is installed but does not start")
    listing = copilot_servers("github-mcp-server")
    results = check(cfg, FakeTools({"copilot mcp list --json": (0, listing)}))
    assert results["MCP WorkIQ"][0] == "fix" and "Work IQ plugin" in results["MCP WorkIQ"][1]
    for answer in ((0, "not json"), (1, ""), (None, "")):
        results = check(cfg, FakeTools({"copilot mcp list --json": answer}))
        assert results["MCP servers"][0] == "fix"


def test_copilot_settings_that_are_not_plain_names_are_a_fix(folders):
    cfg = settings_for(folders, runner="copilot", copilot_servers="Notes")
    results = check(cfg, FakeTools())
    assert results["MCP Notes"] == ("fix", "not in Copilot; run: copilot mcp add")
    for bad in ({"copilot_servers": "a(b)"}, {"copilot_tools": "shell(rm)"}):
        tools = FakeTools()
        results = check(settings_for(folders, runner="copilot", **bad), tools)
        assert results["Agent tools"][0] == "fix" and tools.calls == ["gh auth status"]
    results = check(settings_for(folders, runner="copilot", copilot_servers=" "), FakeTools())
    assert results["Agent tools"] == ("fix", "agent.copilot_servers is empty; name a server")


def test_with_the_claude_runner_pi_is_not_checked(folders):
    tools = FakeTools()
    results = check(settings_for(folders, runner="claude"), tools)
    assert results["Claude Code"] == ("ok", "installed")
    assert results["Claude sign-in"] == ("ok", "signed in")
    assert results["Connector Slack"] == ("ok", "connected")
    assert results["Connector Microsoft 365"][0] == "note"
    assert "added but not signed in" in results["Connector Microsoft 365"][1]
    assert results["Connector Google Calendar"][0] == "note"
    assert "not on your Claude account" in results["Connector Google Calendar"][1]
    assert "Connectors" not in results
    assert "SECRET" not in json.dumps(results) and "example.com" not in json.dumps(results)
    assert "Pi" not in results and "Pi provider" not in results
    assert [c for c in tools.calls if c.startswith("pi")] == []


def test_claude_missing_not_starting_and_signed_out(folders):
    cfg = settings_for(folders, runner="claude")
    results = check(cfg, FakeTools(missing=["claude"]))
    assert results["Claude Code"][0] == "fix" and "Claude sign-in" not in results
    results = check(cfg, FakeTools({"claude --version": (127, "")}))
    assert results["Claude Code"] == ("fix", "claude is installed but does not start")
    results = check(cfg, FakeTools({"claude auth status": (1, '{"loggedIn": false}')}))
    assert results["Claude sign-in"] == ("fix", "not signed in; run: claude auth login")
    results = check(cfg, FakeTools({"claude auth status": (None, "")}))
    assert results["Claude sign-in"][0] == "fix"


def test_no_connected_connector_is_a_fix_and_an_unreadable_list_is_a_note(folders):
    cfg = settings_for(folders, runner="claude")
    listing = "claude.ai Slack: https://mcp.slack.com/mcp - ! Needs authentication\n"
    results = check(cfg, FakeTools({"claude mcp list": (0, listing)}))
    assert results["Connectors"] == ("fix", "none is connected, so the agent can read nothing")
    results = check(cfg, FakeTools({"claude mcp list": (None, "")}))
    assert results["Connectors"] == ("note", "claude could not list them; run: claude mcp list")
    # Signed out: the list would say nothing useful, so it is not asked for.
    tools = FakeTools({"claude auth status": (1, "")})
    assert "Connectors" not in check(cfg, tools) and "claude mcp list" not in tools.calls


def test_connectors_follow_claude_tools_when_it_is_set(folders):
    mine = "mcp__claude_ai_Notes__search,mcp__claude_ai_Notes__read,mcp__bad name__x"
    results = check(settings_for(folders, runner="claude", claude_tools=mine))
    assert results["Connector claude_ai_Notes"] == ("ok", "connected")
    assert results["Connector <server>"][0] == "note"
    assert "Connector Slack" not in results


def test_a_claude_tool_pattern_is_a_fix_and_the_account_is_never_printed(folders):
    cfg = settings_for(folders, runner="claude", claude_tools="mcp__slack__*")
    results = check(cfg)
    assert results["Agent tools"][0] == "fix"
    assert "not an exact tool name" in results["Agent tools"][1]
    assert "someone@example.com" not in json.dumps(results)


def test_with_the_agent_off_missing_parts_are_notes_and_the_exit_code_is_zero(folders):
    tools = FakeTools({"pi mcp list --json": (0, servers())}, missing=[])
    lines = []
    code = doctor.run(
        settings_for(folders, enabled=False),
        [],
        out=lines.append,
        runner=tools.runner,
        which=tools.which,
        version=(3, 12, 0),
    )
    assert code == 0
    statuses = [line.split()[0] for line in lines[:-1]]
    assert "fix" not in statuses and "off" in statuses
    assert any(line.startswith("note") and "pi mcp add gmail" in line for line in lines)


def test_anything_missing_for_an_enabled_feature_exits_one(folders):
    tools = FakeTools({"gh auth status": (1, "")}, missing=["pi"])
    lines = []
    code = doctor.run(
        settings_for(folders),
        [],
        out=lines.append,
        runner=tools.runner,
        which=tools.which,
        version=(3, 12, 0),
    )
    assert code == 1
    assert lines[-1] == "2 to fix."


def test_nothing_a_tool_prints_reaches_the_output(folders):
    listing = servers(
        server("gmail", state="disconnected", tools=(), error="Bearer SECRET"),
        server("calendar", tools=("SECRET_tool",)),
    )
    tools = FakeTools(
        {
            "gh auth status": (0, "SECRET"),
            "pi --version": (0, "SECRET"),
            "pi --offline --list-models": (0, "provider SECRET\n"),
            "pi mcp list --json": (1, listing),
        }
    )
    lines = []
    doctor.run(
        settings_for(folders),
        [],
        out=lines.append,
        runner=tools.runner,
        which=tools.which,
        version=(3, 12, 0),
    )
    assert "SECRET" not in "\n".join(lines)


def test_run_command_reports_a_tool_that_cannot_run(tmp_path, support):
    assert doctor.run_command([str(tmp_path / "no-such-tool"), "status"]) == (None, "")


def test_the_cli_runs_doctor(folders, support, monkeypatch, capsys):
    path = folders / "config.toml"
    path.write_text(
        '[sources.claude_sessions]\nprojects_dir = "%s"\n'
        "[sources.copilot_sessions]\nenabled = false\n"
        "[sources.github]\nenabled = false\n"
        '[agent]\nrunner = "pi"\n' % (folders / "claude")
    )
    tools = FakeTools(missing=["pi"])
    monkeypatch.setattr(doctor, "find_tool", tools.which)
    monkeypatch.setattr(doctor, "run_command", tools.runner)
    assert cli.main(["--config", str(path), "doctor"]) == 0
    out = capsys.readouterr().out
    assert "off   GitHub" in out and "note  Pi" in out
    assert tools.calls == []
