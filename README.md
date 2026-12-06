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
  the triage agent (agent/triage-prompt.md), not scheduled yet
```

The page only renders the state object. Everything that needs judgment about mail, chat and the
calendar comes from the triage agent; everything else is collected by a script with no LLM.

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

- The triage agent is written as a prompt but not scheduled, so Today and Can wait say so.
- Copilot sessions are not collected.
- Buttons only open links. Nothing can be approved or answered from the board.
- Clicking a Claude session opens its pull request if it has one; there is no link back into
  the session itself.
