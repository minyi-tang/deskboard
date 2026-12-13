# Connecting Teams, Slack and mail

How to get chat and mail into the board's Needs you list. Written so that a coding agent can follow it for you: every step is a command with the output to expect, and `python3 -m deskboard doctor` says what is still missing after each one.

Deskboard does not sign in to anything itself and keeps no token. It borrows the sign-ins of a command-line agent you already use, the same way the GitHub panel borrows `gh`. Which agent to borrow from depends on what you want to read.

## Pick a runner

| You want | Runner | Where the sign-in lives | You need |
|---|---|---|---|
| Teams, Outlook and calendar of a work Microsoft account | `copilot` | Microsoft's Work IQ plugin for the Copilot CLI | A Copilot subscription, a Microsoft 365 Copilot licence, and your tenant administrator's consent |
| Slack; or Teams and Outlook through Claude | `claude` | The connectors of your Claude account | A Claude subscription. A work Microsoft account may need an administrator's approval |
| Gmail and Google Calendar with your own OAuth client | `pi` | Pi's own MCP servers | A Google Cloud project; see [agent.md](agent.md) |

One runner is used at a time, set by `agent.runner` in `~/Library/Application Support/Deskboard/config.toml`. The default is `copilot`. The agent is off until you set `enabled = true`, and nothing below changes the board before that.

Every runner is started read-only; [How a run is kept safe](agent.md#how-a-run-is-kept-safe) says how. Each triage is one model run against your subscription, every `agent.triage_minutes` (30 by default).

## Copilot CLI with Work IQ (Teams and Outlook)

Do this on the computer whose Microsoft account can read your Teams, usually the one your employer manages.

1. Check that the Copilot CLI is installed and signed in. The second command should print `ok`.

   ```bash
   copilot --version
   ```

   ```bash
   copilot -p "Reply with the single word ok." -s
   ```

   If it asks you to sign in, run `copilot login`.

2. Install Microsoft's Work IQ plugin. Installing it accepts the licence in [microsoft/work-iq](https://github.com/microsoft/work-iq).

   ```bash
   copilot plugin marketplace add microsoft/work-iq
   ```

   ```bash
   copilot plugin install workiq@work-iq
   ```

3. Sign Work IQ in. Start `copilot`, ask it "What meetings do I have today?", and finish the Microsoft sign-in it opens. If the sign-in says an administrator has to approve, send your administrator the link in the Work IQ README; nothing on your side can get past that step.

4. Find the name Copilot gives the server. It is expected to be `WorkIQ`; if the list shows another name, use that one in step 5.

   ```bash
   copilot mcp list
   ```

5. Turn the agent on in `config.toml`:

   ```toml
   [agent]
   enabled = true
   runner = "copilot"
   copilot_servers = "WorkIQ"
   ```

6. Check, then run once by hand:

   ```bash
   python3 -m deskboard doctor
   ```

   ```bash
   python3 -m deskboard triage
   ```

   `doctor` should print `ok  MCP WorkIQ  added to Copilot`. `triage` prints `Wrote triage.json: N need you, M can wait.`, and the board shows the items within 20 seconds. If it fails, the reason is printed and shown in the Today panel.

What to expect:

- Runs appear in Copilot's own session list, named "Deskboard". The board leaves them out.
- A run can use only the servers in `copilot_servers`. Every other MCP server you have in Copilot is switched off for that run, and so are the shell, file writes and web access.
- Of those servers' tools, only the ones the server marks read-only can run. To narrow further, list exact tool names in `copilot_tools`.

## Claude Code with connectors (Slack, Microsoft 365)

1. Sign the `claude` command in. This is separate from the desktop app's sign-in.

   ```bash
   claude auth login
   ```

2. In Claude, under Settings, Connectors, connect Slack and, if you want Teams and Outlook, Microsoft 365. Finish each sign-in: a connector that is added but not signed in reads nothing.

3. Check which connectors the command line can reach. Each one you want should end in `Connected`.

   ```bash
   claude mcp list
   ```

4. Turn the agent on in `config.toml`:

   ```toml
   [agent]
   enabled = true
   runner = "claude"
   ```

5. Check, then run once by hand, as in step 6 above. `doctor` prints one `Connector` line per service.

## If something is missing

| `doctor` says | Do this |
|---|---|
| `copilot was not found` | Install the Copilot CLI, or set `agent.bin` to its path |
| `MCP WorkIQ  not in Copilot` | Step 2 of the Copilot section, or set `copilot_servers` to the name `copilot mcp list` shows |
| `Claude sign-in  not signed in` | `claude auth login` |
| `Connector Slack  added but not signed in` | Finish connecting it in Claude under Settings, Connectors |
| `Connectors  none is connected` | Connect at least one service, or choose another runner |

A triage that could not read a source names it under `missing` in `triage.json`, and the board keeps working with what it has.

## Status

Seen working on a real machine: the Copilot runner's command line, its refusal of the shell and the web, and its session staying off the board; the Claude runner's command line and the account's connectors reaching a headless run. Not yet seen: a run that reads Teams through Work IQ, or Slack or Microsoft 365 through a Claude connector. The server name `WorkIQ` and the tool names in the Claude allowlist are therefore unverified.
