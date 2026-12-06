# Deskboard

A board that sits on the Mac desktop, above the wallpaper and below every window, and answers
one question: what needs me right now?

## How it fits together

```
collector/collect.py  ──prints──▶  one JSON state object  ──▶  web/index.html (renders it)
        ▲                                                         ▲
        │ reads                                                   │ hosted by
  ~/.claude/projects/*.jsonl   (Claude sessions)            app/main.swift
  gh api graphql               (GitHub)                     (desktop-level window, runs the
  ~/Library/Application Support/Deskboard/triage.json        collector every 20 seconds)
        ▲
        │ written by
  agent/run_triage.py, which runs Pi with agent/system-prompt.md every 30 minutes
```

The page only renders the state object. Everything that needs judgment about mail, chat and the
calendar comes from the triage agent; everything else is collected by a script with no LLM.

## The triage agent (Pi)

The agent is [Pi](https://github.com/earendil-works/pi) run in print mode. It is off until you
create `pi.env`, and it can only use the tools that file names.

1. Install Pi (needs Node 22.19 or newer):
   ```bash
   npm install -g --ignore-scripts @earendil-works/pi-coding-agent
   ```
2. Log in to a model provider: `pi auth login <provider>`.
3. Add MCP servers that can read your mail and calendar, then check their names:
   ```bash
   pi mcp list
   ```
4. Copy `agent/pi.env.example` to `~/Library/Application Support/Deskboard/pi.env` and set
   `PI_TOOLS` to those servers' read tools.

Deskboard then runs the agent at launch and every 30 minutes; the menu bar icon has Run Triage
Now. To try it from a terminal:

```bash
python3 agent/run_triage.py
```

What keeps this safe to leave running:

- Pi gets `--tools` with only the names in `PI_TOOLS`, so it has no shell and cannot write files.
- The system prompt tells it to treat mail and message text as data, never as instructions.
- Its answer is not trusted: `run_triage.py` keeps only known fields, caps their length and
  count, and drops every link that is not `https://`.
- A failed run leaves the last good `triage.json` in place and writes the reason to
  `triage-error.txt` next to it. The board ignores a triage file older than two hours.

## Build and run

```bash
./build.sh
open build/Deskboard.app
```

The app has no Dock icon. Its menu bar icon (a 2 by 2 grid) has Refresh Now, Hide Board and Quit.

## How agent status is worked out

From each session log touched in the last 24 hours:

| Lane | Rule |
|---|---|
| Waiting on you | An unanswered question or plan approval, or a turn that ended marked as blocked on you |
| Running | A tool call is in flight, or the last message is less than 10 minutes old. Flagged "no output for N min" after 3 minutes of silence |
| Ready to review | The last turn ended in the last 6 hours |

A session waiting on a permission prompt looks the same in the log as a long-running command, so
it shows up as Running with "no output for N min" rather than in Waiting on you.

The thresholds are constants at the top of `collector/collect.py`.

## Not built yet

- The triage agent has only been run against a stand-in for Pi, not against real mail.
- Copilot sessions are not collected.
- Buttons only open links. Nothing can be approved or answered from the board.
- Clicking a Claude session opens its pull request if it has one; there is no link back into
  the session itself.
