# Deskboard

A board that covers your Mac desktop and answers one question: **what needs me right now?**

It watches the things that quietly wait on you (coding agents that stopped to ask something, pull requests with red checks, review requests, mail that needs a reply) and puts them in one ranked list, with everything else kept out of the way. When something does need you, the agent behind the board can tell you what it is about and where you left it.

- **Needs you**: one queue across every source. Agents blocked on your answer come first. Hover an item to set it aside for an hour, until tomorrow, or until it changes. An item you opened steps down to "In progress" until it is done, and comes back if it is still waiting. A pull request can be handed to an agent, Claude Code or the Copilot CLI, whichever this Mac uses: you read and edit the prompt first, and the item shows what its session is doing.
- **Agents**: every Claude and Copilot session as a kanban of Waiting on you, Running and Ready to review, with the current step and a flag on sessions that went quiet.
- **Today**, **Can wait**: your next blocks and what is not urgent, from the agent's read of mail and calendar.
- **GitHub**: your open pull requests, failing checks, reviews and assigned issues.

## How it is built

```
sources ──▶ board ──▶ state object ──▶ page ──▶ Mac shell
   ▲                   (one JSON)
agent (Pi) ── triage.json
   ▲
recall (past sessions)
```

| Block | Where | What it does |
|---|---|---|
| Sources | `deskboard/sources/` | Read Claude and Copilot session logs, GitHub and the triage file. No model. |
| Board | `deskboard/board.py` | Rank everything into one state object |
| Agent | `deskboard/agent/` | Run Pi for triage and briefs; validate what it returns |
| Recall | `deskboard/recall.py` | Search past sessions for context |
| Hand-off | `deskboard/handoff.py` | Put the prompt for one item together, start the agent that is set, Claude Code or the Copilot CLI, in a terminal when you press Start, read back the result it leaves, and post the comment it drafted when you press Post |
| Config | `deskboard/config.py` | Your settings, with safe defaults |
| Page | `web/index.html` | Draw the state object |
| Shell | `app/main.swift` | The desktop-level window and the timers |

[docs/architecture.md](docs/architecture.md) is the guide to each block and where a change belongs.

## Run it

Needs macOS 13 or newer, the Xcode command line tools, Python 3.11 or newer on your PATH (`brew install python`), and the [`gh`](https://cli.github.com) CLI signed in.

```bash
./build.sh
```

```bash
open build/Deskboard.app
```

The board sits just above the desktop icons, on every Space. Its menu bar item refreshes, runs the triage, hides the board, refits it to the screen or quits. The board fits the screen it is on, and stacks its panels on a display turned on its side; see [docs/customization.md](docs/customization.md#screens).

To have the board open when you log in, tick **Launch at Login** in that menu. It is off until you do, and unticking it turns it off again; [docs/customization.md](docs/customization.md#launch-at-login) has the details.

Without the app, the same data is one command away:

```bash
python3 -m deskboard collect
```

## Make it yours

Create `~/Library/Application Support/Deskboard/config.toml` and change only what you want:

```toml
[board]
panels = ["needs_you", "agents", "github"]
accent = "#4C8DFF"

[sources.claude_sessions]
ignore_repos = ["journal"]
```

Every setting is in [docs/customization.md](docs/customization.md).

## The agent

The board works without a model. Turn the agent on and it also reads your mail and calendar, and can brief you on any item:

```bash
python3 -m deskboard recall staging certificate
```

```bash
python3 -m deskboard brief "Dana's question about the Q3 budget"
```

```bash
python3 -m deskboard recall --mail office lease
```

It runs on the GitHub Copilot CLI (Teams and Outlook through Microsoft's Work IQ), on Claude Code (Slack and Microsoft 365 through your Claude account's connectors) or on Pi, always read-only, and nothing it returns reaches the board unvalidated. To connect Teams, Slack or mail, follow [docs/connect.md](docs/connect.md); the rest is in [docs/agent.md](docs/agent.md).

Setup has several parts: Python, the `gh` login, the runner, its sign-in and the servers it reads from. To check them all, and get the command that fixes each one that is missing:

```bash
python3 -m deskboard doctor
```

## Status

Working today: Claude sessions, Copilot CLI and app sessions, GitHub, the board, customization, session recall, launch at login.

Built and unit-tested, but not yet run against real mail or chat: the triage, briefs and mail search, on any of the three runners.

Built and tested with a stand-in script in place of the agent, but not yet with a real session of either: handing a pull request to Claude Code or to the Copilot CLI.

Not built yet: Slack and Teams, opening a session from the board. [ROADMAP.md](ROADMAP.md) has the plan, and each item is a GitHub issue.

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md). In short: `pre-commit run --all-files` and `pytest` must pass, the pull request title starts with a tag such as `[Sources]`, and the template's Motivation and Modifications sections are filled in.
