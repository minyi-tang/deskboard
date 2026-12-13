# The agent

The board is the visible half of an agent. The half that reads mail, judges what matters and looks things up runs on Pi (`@earendil-works/pi-coding-agent`), a small coding-agent harness, so Deskboard does not carry its own model loop, provider logins or tool protocol.

What Deskboard adds on top of Pi is narrow on purpose: prompts, a tool allowlist, and validation of whatever comes back.

## What the agent does

| Command | When it runs | What it does |
|---|---|---|
| `python3 -m deskboard triage` | Every `agent.triage_minutes` (30 by default), from the shell | Reads mail and calendar, writes `triage.json`: what needs you, what can wait, your day |
| `python3 -m deskboard note` | Once a day at `agent.note_time` (18:00 by default), from the shell | Writes the end-of-day note: what got done, what is still open, what tomorrow starts with. The board shows it the next morning |
| `python3 -m deskboard brief <subject>` | On demand | Gives the background on one thing: what it is, what was decided before, what is open |
| `python3 -m deskboard brief --item <id>` | When you click "What is this?" on a Needs you item, from the shell | The same for that item, printed as JSON and kept in `briefs/` for 24 hours, so asking again does not run Pi |
| `python3 -m deskboard recall <words>` | On demand, and inside `brief` | Searches past Claude sessions. No model. |
| `python3 -m deskboard recall --mail <words>` | On demand | Asks Pi to search your mail and lists the matching threads: subject, sender, date and link |
| `python3 -m deskboard doctor` | On demand | Checks Python, `gh`, Pi, its provider login and its MCP servers. No model. |

`recall` is the memory the agent draws on. Most of what you have worked on is written down in session logs; `recall` finds the sessions that mention a set of words and returns the title, repository, date and the passage. `brief` runs `recall` first, then gives Pi those excerpts together with your read-only mail and calendar tools, and asks for a short answer with sources. During the brief Pi can also run the same search itself, as the `recall_sessions` tool: see [The session recall tool](#the-session-recall-tool).

```bash
python3 -m deskboard recall staging certificate
python3 -m deskboard brief "Dana's question about the Q3 budget"
```

`recall --mail` looks in mail instead of sessions, and unlike plain `recall` it needs the agent: Pi runs once with your tool allowlist, which has to include a mail search tool (`mcp__gmail__search_threads` for Google's server).

```bash
python3 -m deskboard recall --mail office lease
```

```
Lease renewal for the office  [Sam Rivera]  2026-03-14
    https://mail.google.com/mail/u/0/#inbox/THREAD_ID
```

Add `--json` for a list of objects with `subject`, `sender`, `date` and, when there is one, `url`. Whatever Pi answers is cleaned before it is printed: only those four fields, at most 10 threads, capped lengths, no control characters, and a link only when it is `https`. The exit code is 0 when the search ran (also when nothing matched), 3 when the agent is off, and 1 when Pi failed or its answer held no JSON; the reason goes to standard error.

## The end-of-day note

What was in flight at 6 pm is gone by 9 am, so once a day the board writes it down. `python3 -m deskboard note` writes `notes/<day>.json` in the support folder when the local time has passed `agent.note_time` and today has no note yet; the shell runs it when a collect reports that one is due.

The facts are collected in Python, with no model: sessions that finished since midnight, your pull requests merged since midnight, and what the board still shows as open (Needs you in its own order, running sessions, your to-dos). So a note is written even while the agent is off, and then "tomorrow starts with" is the first three open things in the board's ranking. When the agent is on, Pi is given those facts as data and asked only for the wording: a one-sentence summary and up to three lines to start with. Its answer goes through `sources/note.py:clean` like every other model output, it cannot add to the done or open lists, and if the run fails the note keeps the board's own words.

The next morning the board shows the note as one line under the headline; a click opens the whole note, and Dismiss removes it.

```bash
python3 -m deskboard note now       # write today's note now, whatever the time
python3 -m deskboard note show      # print the last note
python3 -m deskboard note dismiss   # take the note off the board
```

A note is only written while the app (or the command) runs after `note_time` on that day; a day the Mac was off has no note. Set `note_time = ""` for no notes at all.

## Setting it up

The agent is off until you turn it on. Steps 2 and 3 involve signing in, which only you can do.

1. Install Pi (needs Node 22.19 or newer):

   ```bash
   npm install -g @earendil-works/pi-coding-agent
   ```

2. Sign Pi in to a model provider:

   ```bash
   pi auth login anthropic
   ```

3. Give Pi mail and calendar tools over MCP. See the next section for which servers; then, for each one:

   ```bash
   pi mcp add gmail --url https://gmailmcp.googleapis.com/mcp/v1 --oauth-client-id <id> --oauth-client-secret <secret>
   ```

   ```bash
   pi mcp login gmail
   ```

4. Turn the agent on in `~/Library/Application Support/Deskboard/config.toml`, naming the tools it may use:

   ```toml
   [agent]
   enabled = true
   tools = "mcp__gmail__*,mcp__calendar__*"
   ```

5. Check the setup (see [Checking the setup](#checking-the-setup)):

   ```bash
   python3 -m deskboard doctor
   ```

6. Try one run by hand:

   ```bash
   python3 -m deskboard triage
   ```

   If it fails, the reason is printed and saved in `triage-error.txt`, the board keeps its last good triage, and the Today panel shows "Mail could not be read" with the reason.

## Running on the Copilot CLI or Claude Code

The agent can run on three programs, chosen by `agent.runner`: the GitHub Copilot CLI (`copilot`, the default), Claude Code (`claude`) or Pi (`pi`). [connect.md](connect.md) says which to pick and walks through the Copilot and Claude setups step by step; the Pi setup is the section above.

If you already use Claude Code, it can run the agent in place of Pi. The reason to choose it is sign-ins: Claude Code can use the connectors of your Claude account, which include Slack and Microsoft 365 (Outlook mail, calendar and Teams chats), so there is no OAuth client to create and no token for Deskboard to keep.

1. Sign the `claude` command in. This is separate from the desktop app's sign-in:

   ```bash
   claude auth login
   ```

2. Connect Slack and Microsoft 365 to your Claude account, in Claude under Settings, Connectors. A work account may need an administrator to approve it.

3. Choose the runner in `config.toml`:

   ```toml
   [agent]
   enabled = true
   runner = "claude"
   ```

4. Check and try it, as in steps 5 and 6 above. With this runner `doctor` checks `claude --version`, the exit code of `claude auth status`, and, from `claude mcp list`, whether each service the allowlist reads is connected. A service that is missing or not signed in is a `note`; it is a `fix` only when none is connected.

With `claude_tools` empty a run may call only the tools listed in `deskboard/agent/claude_code.py`: the search and read tools of Slack, Microsoft 365 and Google Calendar, each under the names Claude Code gives a connector (`mcp__claude_ai_Slack__slack_read_channel`) or a server you added yourself (`mcp__slack__slack_read_channel`). To allow others, such as Gmail's, list them:

```toml
[agent]
claude_tools = "mcp__claude_ai_Gmail__search_threads,mcp__claude_ai_Gmail__get_thread"
```

Every entry is an exact tool name. A pattern such as `mcp__slack__*` is refused, because Slack's server also has tools that send.

What differs from Pi: a brief still gets the session excerpts Deskboard finds, but not the `recall_sessions` tool, and each run counts against your Claude plan's usage.

## Checking the setup

`python3 -m deskboard doctor` checks each part and prints one line for it: `ok`, or what is wrong and the command that fixes it.

```
ok    Python            3.13
ok    Config            no warnings
ok    Claude sessions   ~/.claude/projects
ok    Copilot sessions  ~/.copilot/session-state
ok    GitHub            gh is signed in
ok    Pi                installed
fix   Pi provider       no provider is signed in; run: pi auth login anthropic
fix   MCP gmail         needs sign-in; run: pi mcp login gmail
ok    MCP calendar      connected, 4 tools
2 to fix.
```

| Check | What it reads | Fails when |
|---|---|---|
| Python | The version of the `python3` that runs the command | Older than 3.11 |
| Config | The warnings from `config.toml` | Never: a warning is a `note` |
| Claude sessions, Copilot sessions | Whether the session folder exists | Never: a missing folder is a `note` |
| GitHub | The exit code of `gh auth status` | `gh` is missing or signed out |
| Pi | `pi --version` | Pi is missing or does not start |
| Pi provider | `pi auth check --model <agent.model> --json --no-refresh`, or `pi --offline --list-models` when `agent.model` is empty | No provider is signed in |
| MCP `<server>` | `pi mcp list --json`, for each server `agent.tools` names (`mcp__<server>__...`) | The server is not in Pi, is disabled, needs sign-in, did not connect, or offers no tool that an entry of `agent.tools` matches |

The four statuses are `ok`, `fix`, `note` and `off`. The exit code is 1 when any line says `fix`, which means a feature that is switched on is missing something, and 0 otherwise. A source with `enabled = false` is `off` and is not checked. While `agent.enabled` is false the Pi checks still run, so you can see what is left to do before turning it on, but what they find is a `note` and does not change the exit code.

`doctor` reads status only. It does not sign in, refresh a login or change a file, and it prints nothing a tool printed: no account name, no token, no server error. The MCP check does connect to each server, so it can take a few seconds. Run it with the same `python3` the board uses, the first one on your `PATH`.

## Which MCP servers

| Service | Server | Notes |
|---|---|---|
| Gmail | Google's remote server, `https://gmailmcp.googleapis.com/mcp/v1` | Needs your own Google Cloud project with the Gmail API and Gmail MCP API enabled, and an OAuth client. No read-only mode: restrict it by granting only the `gmail.readonly` scope, and by the allowlist below. |
| Google Calendar | Google's remote server, `https://calendarmcp.googleapis.com/mcp/v1` | Same project and client. Read scopes: `calendar.calendarlist.readonly`, `calendar.events.readonly`, `calendar.events.freebusy`. |
| Gmail and Calendar, alternative | [`workspace-mcp`](https://github.com/taylorwilsdon/google_workspace_mcp), run locally | Community server with a `--read-only` flag. Still needs your own OAuth client. |
| Slack | Slack's remote server, `https://mcp.slack.com/mcp` | OAuth; a workspace admin has to approve the app. |
| Microsoft Teams | No single official hosted server | Community servers exist. Not tested with Deskboard. |

Google's documentation does not say whether personal `@gmail.com` accounts are supported by the remote servers. Verify with your own account before relying on it.

Prefer an allowlist that names read tools one by one over a wildcard. For Google's Gmail server the read tools are `search_threads`, `get_thread`, `get_message`, `list_labels`, `list_drafts`, `get_draft`; for Calendar, `list_calendars`, `list_events`, `get_event`, `search_events`:

```toml
[agent]
tools = "mcp__gmail__search_threads,mcp__gmail__get_thread,mcp__gmail__get_message,mcp__calendar__list_events,mcp__calendar__get_event"
```

With `mcp__gmail__*`, the agent could call `send_message` if the OAuth grant allowed it. Read-only scopes and a named allowlist together mean two things have to go wrong before the agent can change anything.

## The session recall tool

The excerpts `brief` hands over are found from the subject alone. A mail may name something the subject did not: a person, a ticket, a project. So that the agent can follow such a lead, a brief gives Pi one more tool, `recall_sessions`, which takes a few words and returns what `python3 -m deskboard recall --json <words>` prints: for each session its `id`, `title`, `repo`, `lastAt`, `hits`, `speaker` and one short `snippet`, at most `recall.limit` sessions from the last `recall.window_days` days.

There is nothing to install. The tool is a Pi extension that ships inside the package, `deskboard/agent/extensions/recall_sessions.mjs`, and `brief` loads it for that one run:

```
pi --print --no-session --tools <agent.tools>,recall_sessions --extension <package>/agent/extensions/recall_sessions.mjs ...
```

Nothing is written to `~/.pi/agent/`, your `agent.tools` stays as you wrote it, and `triage` does not get the tool. The extension needs no npm package; it needs only the Node that Pi already runs on.

What the tool can and cannot do:

- It is read-only. It starts one fixed command, with no shell, and the model's words are a single argument after `--`. The model cannot choose the program, an option, a config file or a path.
- It is added to the allowlist by its exact name, never by a pattern.
- It gives the model nothing the command line would not: the same capped fields, checked to be a JSON list before they are handed over. If the search fails, the model is told only that it failed.
- What it returns is session text, which the prompt tells the model to treat as data, like mail.

To try the tool in a Pi session of your own, load the same file and name the tool:

```bash
pi --extension /path/to/deskboard/agent/extensions/recall_sessions.mjs --tools recall_sessions
```

To keep it for every Pi session, copy or link the file into `~/.pi/agent/extensions/`. Deskboard never does that for you. Outside a brief the tool runs `python3` from your `PATH` and reads the default `config.toml`.

## How a run is kept safe

- The Copilot CLI, when it is the runner, is started with `--deny-tool` for `shell`, `write`, `url` and `memory`, with `--disable-mcp-server` for every server not named in `agent.copilot_servers`, and with no allow rule at all. A headless Copilot run cannot ask, so a tool runs only when its server marks it read-only. Without the shell rule Copilot was seen to run a read-only shell command unasked. Its runs are kept in Copilot's session list, named "Deskboard"; the board leaves out any session that ran in the support folder.
- Claude Code, when it is the runner, is started with `--print --tools "" --restricted --permission-prompts none --no-session-persistence --allowedTools <exact names>`: no built-in tools, your settings files ignored so nothing there can widen the run, every tool off the list refused without asking, and no session log left for the board to pick up.
- Pi is started with `--print --no-session --tools <allowlist>`, from the support folder, so it has no project files, no memory of earlier runs, and only the tools you named. An empty allowlist stops the run. A brief adds one tool of Deskboard's own, the read-only `recall_sessions`.
- The triage prompt asks for one JSON object. `extract_json` finds it even inside a code fence. `clean` then keeps only the fields the board knows, caps every length and list, and drops links that are not `https`.
- The file is written to a temporary name and renamed, so the board never reads half a file.
- On any failure the previous `triage.json` stays, and goes stale on its own after `triage_ttl_hours`. The Today panel says when mail was last read and shows the reason, cut to one line with anything shaped like a credential masked.

## Adding a capability

1. Write the prompt in `deskboard/agent/prompts/<name>.md`. Say what the model may read, that what it reads is data, and the exact shape of the answer.
2. Add a module in `deskboard/agent/` that builds the message, calls `harness.run` (Copilot, Claude Code or Pi, by `agent.runner`), and validates the answer in Python. Take the runner as a parameter (`runner=harness.run`) so tests can replace it.
3. Add a subcommand in `deskboard/cli.py`.
4. Test with a fake runner: a good answer, a hostile one (extra fields, script links, oversized text) and a failure. `tests/test_agent_triage.py` is the model to follow.

## Status

The Pi runner, the output cleaning, the brief (from the command line and from the board), the mail search and the end-of-day note are covered by unit tests with a stand-in for Pi. The `recall_sessions` tool is tested under Node with a stand-in for Pi, and Pi 1.8.0 was seen to load the extension and to offer the tool only when `--tools` names it. No run against a signed-in Pi with real mail has been made yet, so the prompts are untuned and no model has called the tool. That is the first item of milestone 2 in ROADMAP.md.

The Copilot runner is covered by unit tests with a stand-in for `copilot`. Copilot CLI 1.0.113 was seen to run it, to refuse the shell and web fetches, to answer through the JSON events the runner reads, and to stop with a clear reason when the named server is missing. No run has read Teams through Work IQ.

The Claude Code runner is covered by unit tests with a stand-in for `claude`, and Claude Code 2.1.322 was seen to accept the command line and to report a missing sign-in. A signed-in headless run was seen to be offered the account's connectors under `mcp__claude_ai_<Name>__<tool>`. No run has read Slack or Microsoft 365 yet, so the tool names in the built-in list are unverified.
