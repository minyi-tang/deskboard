# The agent

The board is the visible half of an agent. The half that reads mail, judges what matters and looks things up runs on Pi (`@earendil-works/pi-coding-agent`), a small coding-agent harness, so Deskboard does not carry its own model loop, provider logins or tool protocol.

What Deskboard adds on top of Pi is narrow on purpose: prompts, a tool allowlist, and validation of whatever comes back.

## What the agent does

| Command | When it runs | What it does |
|---|---|---|
| `python3 -m deskboard triage` | Every `agent.triage_minutes` (30 by default), from the shell | Reads mail and calendar, writes `triage.json`: what needs you, what can wait, your day |
| `python3 -m deskboard brief <subject>` | On demand | Gives the background on one thing: what it is, what was decided before, what is open |
| `python3 -m deskboard recall <words>` | On demand, and inside `brief` | Searches past Claude sessions. No model. |
| `python3 -m deskboard recall --mail <words>` | On demand | Asks Pi to search your mail and lists the matching threads: subject, sender, date and link |
| `python3 -m deskboard doctor` | On demand | Checks Python, `gh`, Pi, its provider login and its MCP servers. No model. |

`recall` is the memory the agent draws on. Most of what you have worked on is written down in session logs; `recall` finds the sessions that mention a set of words and returns the title, repository, date and the passage. `brief` runs `recall` first, then gives Pi those excerpts together with your read-only mail and calendar tools, and asks for a short answer with sources.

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

## How a run is kept safe

- Pi is started with `--print --no-session --tools <allowlist>`, from the support folder, so it has no project files, no memory of earlier runs, and only the tools you named. An empty allowlist stops the run.
- The triage prompt asks for one JSON object. `extract_json` finds it even inside a code fence. `clean` then keeps only the fields the board knows, caps every length and list, and drops links that are not `https`.
- The file is written to a temporary name and renamed, so the board never reads half a file.
- On any failure the previous `triage.json` stays, and goes stale on its own after `triage_ttl_hours`. The Today panel says when mail was last read and shows the reason, cut to one line with anything shaped like a credential masked.

## Adding a capability

1. Write the prompt in `deskboard/agent/prompts/<name>.md`. Say what the model may read, that what it reads is data, and the exact shape of the answer.
2. Add a module in `deskboard/agent/` that builds the message, calls `pi.run`, and validates the answer in Python. Take the runner as a parameter (`runner=pi.run`) so tests can replace it.
3. Add a subcommand in `deskboard/cli.py`.
4. Test with a fake runner: a good answer, a hostile one (extra fields, script links, oversized text) and a failure. `tests/test_agent_triage.py` is the model to follow.

## Status

The Pi runner, the output cleaning, the brief and the mail search are covered by unit tests with a stand-in for Pi. No run against a signed-in Pi with real mail has been made yet, so the prompts are untuned. That is the first item of milestone 2 in ROADMAP.md.
