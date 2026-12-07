# The agent

The board is the visible half of an agent. The half that reads mail, judges what matters and looks things up runs on Pi (`@earendil-works/pi-coding-agent`), a small coding-agent harness, so Deskboard does not carry its own model loop, provider logins or tool protocol.

What Deskboard adds on top of Pi is narrow on purpose: prompts, a tool allowlist, and validation of whatever comes back.

## What the agent does

| Command | When it runs | What it does |
|---|---|---|
| `python3 -m deskboard triage` | Every `agent.triage_minutes` (30 by default), from the shell | Reads mail and calendar, writes `triage.json`: what needs you, what can wait, your day |
| `python3 -m deskboard brief <subject>` | On demand | Gives the background on one thing: what it is, what was decided before, what is open |
| `python3 -m deskboard recall <words>` | On demand, and inside `brief` | Searches past Claude sessions. No model. |

`recall` is the memory the agent draws on. Most of what you have worked on is written down in session logs; `recall` finds the sessions that mention a set of words and returns the title, repository, date and the passage. `brief` runs `recall` first, then gives Pi those excerpts together with your read-only mail and calendar tools, and asks for a short answer with sources.

```bash
python3 -m deskboard recall staging certificate
python3 -m deskboard brief "Dana's question about the Q3 budget"
```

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

5. Try one run by hand:

   ```bash
   python3 -m deskboard triage
   ```

   If it fails, the reason is printed and saved in `triage-error.txt`, the board keeps its last good triage, and the Today panel shows "Mail could not be read" with the reason.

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

The Pi runner, the output cleaning and the brief are covered by unit tests with a stand-in for Pi. No run against a signed-in Pi with real mail has been made yet, so the prompts are untuned. That is the first item of milestone 2 in ROADMAP.md.
