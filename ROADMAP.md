# Roadmap

Deskboard has one job: keep your attention on what needs you, and make sure nothing that is waiting on you gets forgotten. Each milestone below serves that, in the order that pays off soonest. Every item is a GitHub issue; the milestone pages on GitHub show progress.

## Where things stand

Done (milestone 0, Foundation):

- Claude sessions and GitHub as sources, ranked into one "Needs you" queue
- The board, as a desktop-level Mac window
- The project split into blocks, with `config.toml` customization
- A Pi runner for triage and briefs, with validated output
- Session recall
- Unit tests, lint, CI and contribution rules

Milestones 1 to 5 are mostly done as well; the struck-through items below are merged. What is left needs a signed-in account or a decision:

- The first real triage run, and with it the named allowlist and the real run of `recall --mail`. Everything that uses Pi has so far only been tested against a stand-in.
- Slack and Microsoft Teams.
- A signed, downloadable build, and a license.

Milestone 6, Hand off, is done.

## Milestone 1: Never miss a waiting agent

The board's most reliable signal today is a session that asked a question. This milestone closes the gaps around it.

- ~~**Detect sessions waiting on a permission prompt.** They look like long-running commands in the log. A Claude Code hook can record the prompt as it happens.~~ Done. Opt in with `python3 -m deskboard hook install`.
- ~~**Open a session from the board.** A waiting item should take you to the session, not just tell you about it.~~ Done.
- ~~**Collect Copilot sessions.** A second source beside Claude sessions, in the same three lanes.~~ Done. Covers the Copilot CLI and desktop app; Copilot Chat in editors and the coding agent on github.com are not read yet.
- ~~**Launch at login**, with a menu item to turn it off.~~ Done.
- ~~**Show config warnings on the board.** `warnings` is in the state object but the page does not draw it.~~ Done.
- ~~**Make the refresh and triage intervals configurable.** They are fixed in the shell.~~ Done.

## Milestone 2: Mail and calendar, for real

The agent is built but has never read a real inbox.

- **First real triage run.** Sign Pi in, connect Gmail and Calendar, run it, and tune the prompt against what it gets wrong.
- ~~**`deskboard doctor`.** One command that checks Python, `gh`, Pi, the provider login and each MCP server, and says what to fix.~~ Done.
- ~~**Show the triage's age and failures on the board.** A stale or failing triage should be visible, not silent.~~ Done.
- **A named read-only allowlist as the default.** Replace the `mcp__gmail__*` wildcard with the read tools.
- **Slack.** Mentions and direct messages that need a reply, through Slack's MCP server.
- **Microsoft Teams.** Find a server that works and document it.

## Milestone 3: Context when you need it

Knowing that something needs you is half of it. The other half is remembering what it was about.

- ~~**A brief from the board.** Click an item and see the agent's brief beside it.~~ Done.
- ~~**"Last touched" on every item.** Recall, with no model: the session and date where this last came up.~~ Done.
- ~~**Give Pi recall as a tool.** A Pi extension that exposes session search, so the agent can look things up mid-run instead of only getting excerpts up front.~~ Done.
- **Search mail from the command line.** `deskboard recall --mail`, through the agent's read tools. The command is merged; the issue stays open until it has run against real mail.
- ~~**An index for recall.** Scanning every log is fine for 30 days; a year needs an index.~~ Done.

## Milestone 4: Attention

- ~~**Snooze and dismiss.** "Not now" for an item, until a time or until it changes.~~ Done.
- ~~**Your own to-dos.** A plain file of things to do today, shown in Today.~~ Done.
- ~~**Notify when an agent has waited too long.** One macOS notification after a set time, not a stream.~~ Done. Off by default.
- ~~**An end-of-day note.** What got done, what is still open, written by the agent.~~ Done.

## Milestone 5: Polish and distribution

- ~~**Tests for the page.** Render fixtures of the state object and check the DOM.~~ Done.
- ~~**A screenshot check in CI**, so a layout break is caught.~~ Done.
- ~~**Theme presets and panel order.**~~ Done.
- **A signed, downloadable build.**
- **Choose a license.**

## Milestone 6: Hand off

The board works out what needs you afresh on every refresh and forgets what you did about it. This milestone lets an item you have dealt with step down, lets you give an item to an agent after reading what it will be told, and brings the result back for you to confirm.

- ~~**Keep each item's state in a day file.** One line per item in a plain file for the day, kept in a local git folder: needs you, handed off, or done. An item you have acted on moves below Needs you, and comes back if it is still waiting.~~ Done. See "The journal" in [docs/architecture.md](docs/architecture.md); `[journal]` in `config.toml` switches it off.
- ~~**Hand off an item to an agent.** A sheet on the board shows the agent, the folder and the prompt, which you can edit, before anything starts. The item then shows what its session is doing.~~ Done, for pull requests. The agent is Claude Code, or the Copilot CLI on a Mac that has only that: one setting for the Mac, not a choice per item. See "Handing an item off" in [docs/architecture.md](docs/architecture.md); `[handoff]` in `config.toml` sets the agent, the folder, the terminal and the permission mode.
- ~~**Bring the result back, and post it after you confirm.** The agent writes its result to a file, the item returns to Needs you with a draft, and nothing is posted until you have confirmed the exact text. GitHub first.~~ Done, for a comment on a pull request. The result comes back with its summary and its draft; "Post to GitHub" posts the draft as it stands, once, and you can edit it first, copy it, or close the item without posting. See steps 6 and 7 of "Handing an item off" in [docs/architecture.md](docs/architecture.md). Mail and chat are not part of it.

## Not planned

- Acting on your behalf without your say. Nothing leaves your Mac until you have confirmed the exact text, and today that is one thing: a comment on a pull request, which an agent drafted and you posted from the board. Sending mail, replying in chat and merging are not planned. The board's own agent is read-only, and a session you hand an item to is told to send nothing and is denied the usual commands that would.
- A hosted service. Everything runs on your Mac.
