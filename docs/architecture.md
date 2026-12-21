# Architecture

Deskboard exists to keep one person's attention on the right thing: it shows what is waiting on them, gives them the background to act on it, and keeps everything else out of the way. This page says how the project is divided, what each block owns, and where a change belongs.

## The blocks

```
 sources ──────────────┐
  claude_sessions      │
  copilot_sessions     │
  github               ├──▶ board ──▶ state object ──▶ page ──▶ Mac shell
  triage (file) ◀──┐   │    (rank)      (JSON)        (render)   (window, timers)
  todo (file)      │   │
                   │   │
 agent ────────────┘   │
  pi · triage · brief  │
        ▲              │
 recall ┘ (past sessions)
                       │
 config ───────────────┘  (settings for every block)
```

| Block | Lives in | Owns | Must not |
|---|---|---|---|
| Sources | `deskboard/sources/` | Reading one place each and returning plain dicts | Call a model, or know about other sources |
| Board | `deskboard/board.py` | Ranking source results into the state object | Read files or the network itself |
| Agent | `deskboard/agent/` | Everything that needs a model, through the Copilot CLI, Claude Code or Pi | Write to the board without validation |
| Recall | `deskboard/recall.py`, `deskboard/recall_index.py`, `deskboard/last_touched.py` | Searching past sessions, with no model | Change anything it reads |
| Hand-off | `deskboard/handoff.py` | Putting the prompt for one item together, and starting the agent that is set, Claude Code or the Copilot CLI, in a terminal when the user presses Start | Start anything without that click, or call a model |
| Config | `deskboard/config.py` | Defaults, the user's `config.toml`, validation | Raise on a bad file |
| Page | `web/index.html` | Drawing the state object | Fetch data or decide what matters |
| Shell | `app/main.swift` | The desktop window, timers, opening links and sessions | Hold logic the tests cannot reach |

Two rules hold the design together:

1. **Collecting never needs a model.** `python3 -m deskboard collect` runs every 20 seconds (`board.refresh_seconds`), so it reads local files and one cached GitHub call, nothing else. Anything that needs judgment (which mail matters, what a thread is about) is the agent's job, runs on its own timer, and leaves its result in a file the collector reads.
2. **The state object is the only contract with the page.** The page draws what it is given. It does not fetch, rank or guess.

## Data flow

1. The shell runs `python3 -m deskboard collect` every `board.refresh_seconds` (20 by default).
2. `board.build_state` loads the config, calls each source, merges the session sources into one set of lanes, and ranks the results.
3. The JSON it prints is handed to `window.render(state)` in the page.
4. When `board.fonts` names font files, the shell reads them and calls `window.setFonts` with their contents as data URLs, once per change. The page itself can only read its own folder.
5. Separately, every `agent.triage_minutes` (30 by default), the shell runs `python3 -m deskboard triage`. If the agent is enabled, Pi reads mail and calendar and `agent/triage.py` writes `triage.json`. The next collect picks it up.
6. A brief is made only when asked for. "What is this?" on a Needs you item sends the item's `id` to the shell, which runs `python3 -m deskboard brief --item <id>`. That command reads the brief it kept for the item, or collects the board again to find the item, runs Pi and keeps the cleaned answer in `briefs/`. It prints `{id, status, text}`, which the shell hands to `window.showBrief` in the page. Collect never does any of this.

6. When a collect says `timers.noteDue`, the shell runs `python3 -m deskboard note`, which writes today's end-of-day note. The collector only compares the clock with `agent.note_time` and looks for the file; the note itself is written by the separate command, so collecting still never calls a model.
7. Every collect brings today's journal file up to date with what the sources list. When the user uses an item's own button, or opens a finished session, the page tells the shell which one and the shell runs `python3 -m deskboard journal opened <id> <mark>` or `journal looked <key>`, then collects again. See "The journal".
8. A hand-off starts only from a click. "Hand off" on an item sends its `id` to the shell, which runs `python3 -m deskboard launch --item <id> --json` and hands the answer to `window.showHandoff`: the sheet, with the prompt. "Start in Terminal" sends the `id` and the prompt as the user left it; the shell runs `launch --item <id> --start` with the prompt on standard input, hands the answer to `window.handoffStarted`, and collects. "See result" on an item that came back sends its `id`; the shell runs `launch --item <id> --result` and hands that answer to `window.showHandoff` too. "Discard" or "Done" there sends the item's `id` and `mark`, and the shell runs `journal closed <id> <mark>` and collects. "Post to GitHub" there sends the `id` and the comment as it stands in the sheet; the shell runs `launch --item <id> --post` with the comment on standard input, hands the answer to `window.resultPosted`, and collects. It is the one message that makes anything leave this Mac. See "Handing an item off".

The window follows its screen, and the page follows the window. The shell keeps the window on the visible frame of one display, the one it opened on, and sets that frame again when macOS says the screens changed (a new resolution, a display turned, plugged in or taken away) and from "Refit to Screen" in its menu. It decides nothing about the layout. The page reads the window's size: on every resize, and when the shell calls `window.refit`, it picks its canvas (1440 by 900, or 960 by 1280 with the panels stacked when the window is taller than wide), its scale and the rows that fit. `tests/page/test_layout.py` holds the page to that at wide and tall sizes.

Files Deskboard writes all live in `~/Library/Application Support/Deskboard/` (`DESKBOARD_HOME` overrides it):

| File | Written by | Purpose |
|---|---|---|
| `config.toml` | the user | Settings; see [customization.md](customization.md) |
| `todo.md` | the user | Their own to-dos, one `- [ ] thing` per line; read by the to-do source, never written (`sources.todo.path` can name another file) |
| `github.json` | GitHub source | Cache of the last good answer |
| `triage.json` | agent | The last triage, ignored once older than `agent.triage_ttl_hours` |
| `notes/<day>.json` | agent | The end-of-day note of one local day (`2026-03-02.json`): what got done, what is still open, what tomorrow starts with. The note source shows the newest one from before today |
| `notes/dismissed` | note source | The day of the last note the user dismissed |
| `triage-error.txt` | agent | Why the last triage failed, removed on the next good run. The triage source reads it for the Today panel |
| `permission-prompts/` | permission hook | One file per session: the last permission prompt it showed, if the hook is installed |
| `recall-index.sqlite3` | recall | A search index of session text, readable by the user only; see "Recall and its index" |
| `last-touched.json` | recall | For each Needs you item, the past session it last came up in, readable by the user only; see "Last touched" |
| `briefs/` | agent | One file per Needs you item a brief was asked for: the cleaned text and when it was made, readable by the user only. Read again for 24 hours, then removed |
| `snoozed.json` | `deskboard snooze` | The Needs you items the user set aside; see "Setting an item aside". Each collect drops the entries that are over |
| `journal/<day>.md` | collect, `deskboard journal` | One line per Needs you item of one local day (`2026-03-02.md`): needs you, in progress or done. The folder is a local git repository, readable by the user only; see "The journal" |
| `journal.lock` | collect, `deskboard journal` | An empty file a collect and a click lock in turn, so neither writes over the other's change to the day's file |
| `handoffs/<session>.md` | `deskboard launch --start` | The prompt of one hand-off, as the user sent it, readable by the user only. Kept for 30 days |
| `handoffs/<session>.command` | `deskboard launch --start` | The script a terminal runs for that hand-off: it starts the agent in the folder with the prompt read from the file above |
| `handoffs/<session>.ended` | that script | An empty file the script leaves when it is over, so a terminal closed mid-run is known at the next collect |
| `handoffs/<item id>.json` | `deskboard launch --start` | Which session an item was last handed to, and of which agent: `{id, session, agent, kind, folder, repo, startedAt, title}`. At most 200 are kept |
| `handoffs/start.lock` | `deskboard launch --start` | An empty file locked while a hand-off starts, so two clicks cannot start two |
| `journal/results/<item id>/result.md` | the agent of a hand-off | What that agent left for the board: a summary and, when it drafted one, a comment for the pull request. The folder is made empty by `deskboard launch --start` and is the one place outside the checkout the agent is let into. The board reads the file as text from outside; see "Handing an item off" |
| `journal/posted/<item id>.md` | `deskboard launch --post` | The comment you posted for that item, as it was sent, under one line that says where and when, with the comment's link when gh printed it. Readable by you only, and outside the folder the agent is let into. It is written before gh runs, marked "posting, not confirmed", and again when gh has answered |
| `last-render.json` | shell | What actually reached the screen, for debugging |

One file lives elsewhere, and only once the user asks for it: `~/Library/LaunchAgents/local.deskboard.login.plist`, the login item. The shell's "Launch at Login" menu item runs `python3 -m deskboard login-item on|off|status` with the path of the running app, and `deskboard/login_item.py` writes or removes the file. A LaunchAgent rather than `SMAppService`, because the app is built locally and signed ad hoc, and because a file can be tested (`DESKBOARD_LAUNCH_AGENTS` overrides the folder).

## The state object

`board.assemble` builds it; `tests/test_board.py` pins its fields, and `tests/page/` draws the page from it in a headless browser.

| Field | Type | Meaning |
|---|---|---|
| `generatedAt` | number | Epoch seconds of this collect |
| `headline` | string | The one sentence at the top |
| `needsYou` | list | The ranked queue, without what the user set aside or already acted on: `{source, blocking, title, detail, action, url, session, app, lastTouched, id, mark, canHandOff, handedOff}` |
| `setAside` | number | How many items the user's snoozes and dismissals are hiding from `needsYou` right now |
| `inProgress` | list or null | The items the user acted on or handed to an agent that are still listed, in the queue's order: the fields of a `needsYou` item plus `since`, epoch seconds of when they used its button. Drawn under the queue, and not counted in the headline. Null while the journal is off or its folder cannot be used; see "The journal" |
| `agents` | object | `waiting`, `running`, `done` lists of sessions, plus `total` and `repos` |
| `github` | object | Counts and lists from the GitHub source, or `{error}` or `{disabled}` |
| `today` | object or null | `{now, next}` from the agent's triage |
| `todos` | list or null | The user's open to-dos from `todo.md`, as plain strings in file order; null when `sources.todo` is off. Drawn in the Today panel |
| `canWait` | list or null | Items the agent judged not urgent |
| `leftOut` | string or null | What the agent chose not to show, in a few words |
| `triage` | object or null | `{generatedAt, error}`: when the agent last read mail (epoch seconds, kept after the triage itself is too old to show, or null) and why its last run failed (one line, or null). Null while the agent is off |
| `note` | object or null | Yesterday's end-of-day note, until dismissed: `{day, generatedAt, summary, done, open, tomorrow, wording}`. `done` and `open` are lists of `{text, url}` (`url` only when it is `https`), `tomorrow` is a list of strings. Drawn as one line under the headline |
| `sources` | object | Which sources are connected: `agents` (any session source is on), `github`, `triage` |
| `board` | object | `panels` to draw, in the order to place them, the `theme` name, the `accent` colour, and `fonts` (`sans`, `serif`: a local file path or null), from config |
| `timers` | object | `refreshSeconds` and `triageMinutes`: how often the shell runs collect and triage, from config. The shell reschedules when they change. `noteDue` is true when `agent.note_time` has passed and today's note is not written; the shell then runs `python3 -m deskboard note` |
| `notify` | list or null | Waits the shell should announce with a macOS notification: `{key, title, body, session, app, url}` for each session that has waited `board.notify_after_minutes` or longer. Null while `board.notify` is off. The page does not read it; see "Notifications" |
| `warnings` | list | Problems found in `config.toml`, one short line of text each; the page lists them under the sync time |

A session in `agents` has `id`, `title`, `tool` (`Claude` or `Copilot`, shown on the page beside the repository), `repo`, `url`, `session`, `app`, `lastAt`, `startedAt`, and by lane: `ask` and `since` (waiting); `activity`, `step`, `total`, `quietFor` (running); `finishedAt`, `note` and `key` (done). `key` names that one finish of the session for the journal, 16 hex digits, or null while the journal is off.

`session` and `app` are what make a session openable from the board, and they only count together. `session` is the session's id when the id has the exact shape of a session id (a lowercase UUID), and null otherwise. `app` names the desktop app that opens it: `claude` for a Claude session, `copilot` for a Copilot one. Both tools name their sessions with UUIDs, so the id alone does not say whose it is, and a session whose `app` is not one of those two is not opened as a session at all. A `needsYou` item for a waiting session carries the same two values, and every other item has null for both. Clicking a waiting session, or its Open button in Needs you, sends the id and the app to the shell, which opens `claude://resume?session=<id>` in the Claude desktop app or `ghapp://sessions/<id>` in the GitHub Copilot app. GitHub [documents](https://docs.github.com/en/copilot/how-tos/github-copilot-app/open-with-deep-links) that link for a local session and says not to use it for an agent task, so a Copilot session that runs in the cloud has no `session` and opens its task page, its `url`, as before. The source cannot tell which local sessions the Copilot app is able to show, so every one with a well-formed id is offered, whether the app or the Copilot CLI started it. Without the app installed the click does nothing. A waiting session with no `session` falls back to its pull request `url`. Running and finished sessions open their pull request when they have one and the session otherwise.

`lastTouched` on a `needsYou` item is the past session the item last came up in, `{title, repo, at}` (the session's title, its repository or null, and epoch seconds), or null when no session matches well enough. The page draws it as one line under the item, "Last touched Tue in <title>, <repo>", and hides the line when the panel has no room for it. See "Last touched" under "Recall and its index".

`id` names a `needsYou` item: sixteen hex digits that `board.item_id` makes from the item's source, title and link, and for a blocked session from the session too, so the item keeps its id from one collect to the next and no two items share one. It is what "What is this?" sends to the shell, and the only thing: the shell and `brief --item` both refuse anything of another shape, and the subject of the brief is read from the sources again, never from the page. The brief opens inside its item, in a box that scrolls instead of growing; rows that no longer fit under it are hidden and counted in "more after these". The page says so when the agent is off, when the item has left the board, and when the agent failed, with the reason on one line (credentials masked, 160 characters).

`canHandOff` on an item is what an agent would be asked to do with it, `review`, `changes` or `checks`, or null when the item cannot be handed off; the page shows "Hand off" only for those three words. `handedOff` is what became of the item's last hand-off, or null: `{session, app, state, what, since, result}`, where `state` is `starting`, `running` or `waiting` on an item in `inProgress` (`started` when the board cannot see the session), and `finished`, `ended` or `result` on an item that came back to `needsYou`; `result` is null but for that last state, where it is `{summary, comment, ref}`: the agent's summary as one line of at most 280 characters, whether it drafted a comment, and the pull request by its short name, `website#12`. The draft itself is not in the state: the sheet asks for it. `what` is the session's own line about what it is doing, cleaned like every session line, and `session` and `app` open it, as for any session. `app` is also which agent has the item, `claude` or `copilot`, and the page names the agent from it. See "Handing an item off".

`triage` is how a failed triage stops being silent. While the agent is on, the Today panel says "Mail read 40 min ago" in its corner, and "Mail could not be read: <reason>" when `triage-error.txt` exists. `sources/triage.py:last_error` makes that reason safe to show: one line, without the time or the exception's name, the home folder shortened to `~`, anything shaped like a credential masked, and clipped to 120 characters. The file keeps the full text.

`note` comes from `sources/note.py`. It is the newest note from a day before today, so a note written at 18:00 appears the next morning, and it goes away when the user presses Dismiss (the page tells the shell, which runs `python3 -m deskboard note dismiss`), or by itself after four days. The file is cleaned again on every read: known fields, capped lengths and counts, `https` links only.

`todos` comes from `sources/todo.py`, which reads the file on every collect, so checking a line off (`- [x]`) or deleting it removes it at the next refresh. Only lines of the form `- [ ] thing` count (`*` and `+` bullets and indented lines too); everything else in the file is ignored. The list is capped at 50 items of 120 characters, and the page shows as many as the Today panel has room for, with a count of the rest. To-dos are the user's own notes: they are not ranked into `needsYou` and do not change the headline.

### Notifications

A notification is the one thing Deskboard does that interrupts, so the rule for it is narrow: one per wait, for a session waiting on the user, and only when `board.notify` is on (it is off by default).

`board.notifications` decides, from `now` and each waiting session's `since`, which waits are due, and writes the words. An entry stays in `notify` for as long as the session keeps waiting; it is the `key`, a hash of the session id and `since`, that makes it one notification. The shell posts a key it has not posted before and remembers it in its preferences (`notifiedWaits`, the last 500), so neither the next collect nor a restart announces the wait again. A session that is answered and asks again has a new `since`, so a new key. Python cannot keep that memory itself: `collect` is also run by hand and by tests, and a collect must not use up a notification nobody saw.

`title` and `body` hold the tool, the length of the wait and the session's title, and nothing else: not `ask`, not the repository. A notification is shown on the lock screen and during screen sharing, where the board is not. A click goes through the same two doors as a click on the page: `session` and `app` to `openSession`, else an `https` `url`.

The shell posts through `UNUserNotificationCenter`, without sound. The alternatives were worse: `NSUserNotification` is deprecated, and `osascript -e 'display notification'` needs no permission but posts as Script Editor, so a click opens Script Editor and can never open the session. The cost of `UNUserNotificationCenter` is that macOS grants it to a signed app bundle by its bundle identifier. An ad-hoc signature is enough for that, but it must be the bundle's: `build.sh` therefore signs the bundle in a temporary folder before moving it to `build/`, because in a folder iCloud Drive syncs `codesign` refuses the bundle and the app is left with only the linker's signature. Run outside a bundle, the shell posts nothing. What macOS answered is written to `last-render.json` as `notifications`, since the shell has no other place to say that permission was refused.

Ranking in `needsYou`: sessions blocked on the user first, because an agent is idle until they answer; then what the agent's triage found; then GitHub. When more pull requests are failing than `sources.github.group_failing_above`, they become one line.

### Setting an item aside

An item is set aside by its `id` and its `mark`, both 16 hex digits. The `id` is the one a brief goes by (`board.item_id`): the item's source, title and link, and for a waiting session the session too. It is the same on every collect while those are the same. The `mark` covers what can change while the id stays: for a waiting session, the question and the time it was asked; for the line "Checks are failing on N of your pull requests", which pull requests; for everything else nothing.

Hovering an item in Needs you shows a small bar: "1 h", "Tomorrow" (08:00 the next morning, local time) and "Dismiss". The page sends the item's `id` and `mark` and the choice to the shell, which checks their shape and runs `python3 -m deskboard snooze <hour|tomorrow|dismiss> <id> <mark>`; `snooze.py` checks them again and writes `snoozed.json`. The shell then collects, so the item is gone at once. "Bring back" runs `snooze clear`.

`board.set_aside` hides an item while its entry has the same `mark` and, for "1 h" and "Tomorrow", until the entry's time. So a snoozed item comes back on time, and anything set aside comes back as soon as it changes, because a change gives it a new id or a new mark: a session that asks something else, or the same thing again later; a mail thread the agent gives a new title; a pull request that is renamed, or listed for a new reason; a different set of failing pull requests. The headline is counted from what is left, and the agent's own headline is not used while anything is hidden, because it was written about the whole list. A hidden session still shows in the Agents panel, because it is still waiting, but it is left out of `notify` until it comes back.

What this cannot see: a single pull request has no mark, so one that is fixed and fails again within a week stays dismissed. And a triage item is only as stable as the agent's title for it: if the agent rewords the title, the item comes back early. That is the safe direction.

Each collect prunes the file (`snooze.prune`): an entry goes when its time has come, when its item's mark changed, or when its item has not been on the board for seven days. Seven days rather than at once, because mail is not read while the Mac sleeps and GitHub can be unreachable, and an item that is only missing must not come back as new. The file holds at most 200 entries and is rewritten only when something changed.

### The journal

The board works out Needs you afresh on every collect, so by itself it cannot tell an item you have just dealt with from one you have not seen. The journal is its memory of that: one plain file per local day, `journal/<day>.md`, with one line per item in the checkbox form `todo.md` uses.

```
# 2026-03-02

- [ ] Reply on the contract draft <!-- ... -->
- [>] Checks are failing: Cache the price lookup (10:40, you opened it) <!-- ... -->
- [x] Which database? (11:05, no longer listed) <!-- ... -->
```

| Line | Means | On the board |
|---|---|---|
| `[ ]` | It needs you | In Needs you |
| `[>]` | You acted on it and it is in someone else's hands for now | Under the queue, in "In progress"; not counted in the headline |
| `[x]` | It is done: its source no longer lists it, or you closed what an agent left for it, or posted its comment | Gone |

The words are for a person. What the board reads is the comment that ends each line: the item's `id` and `mark`, when the line last changed, where the item comes from (`agent`, `github`, `triage`, or `session` for a finished session) and why it changed. A line without that comment is not the board's and is skipped, and the board writes the whole file again when something changes, so a line of your own in it is not kept. `python3 -m deskboard journal show` prints today's file.

`journal.settle` is the whole rule, and it is pure. On every collect, for every line:

| The line is | and its item | becomes |
|---|---|---|
| not there | is listed | `[ ]` |
| `[ ]` or `[>]` | is no longer listed by a source that answered | `[x]`, "no longer listed" |
| `[>]` | is still listed after `journal.back_after_minutes` | `[ ]`, "still waiting" |
| `[>]`, handed to an agent | has a session that is starting, at work or waiting on you | stays `[>]`, however long |
| `[>]`, handed to an agent | has a session that finished, or whose terminal was closed | `[ ]`, "the agent finished" or "the agent's session ended" |
| `[>]`, handed to an agent | has a session that is over and left a result | `[ ]`, "the agent left a result" |
| `[ ]`, back from an agent | has a result that was written since | `[ ]`, "the agent left a result" |
| `[>]` | is listed with another `mark` | `[ ]`, "it changed" |
| `[x]`, closed or posted by you | is still listed, with the same `mark` | stays `[x]`, on every later day too |
| `[x]`, closed or posted by you | is listed with another `mark` | `[ ]`, "it changed" |
| `[x]`, closed or posted by you | is no longer listed by a source that answered | `[x]`, "no longer listed" |
| `[x]` | is listed again | `[ ]`, "listed again" |

The one move a collect never makes is `[ ]` to `[>]`. That is yours, by opening an item or by handing it to an agent (see "Handing an item off"). Opening: using an item's own button in Needs you (Open or Review, for instance) makes the page send the item's `id` and `mark` to the shell beside the link it opens, and the shell runs `python3 -m deskboard journal opened <id> <mark>`, which marks the line, and then collects. So an item you opened steps down at once, comes back by itself when it is still listed half an hour later, comes back sooner when it changes, and is done when its source stops listing it. `board.step_down` takes the `[>]` items out of `needsYou` and puts them in `inProgress`; the headline is counted from what is left, the agent's own headline is not used while anything stepped down, and a waiting session you went to answer is left out of `notify` until it comes back. The session itself stays in the Agents panel, because it is still waiting. "What is this?" and setting an item aside are not opening it.

One more move is yours: `[ ]` to `[x]`, for an item an agent left a result for. "Discard" or "Done" in the result's sheet runs `python3 -m deskboard journal closed <id> <mark>`, which closes only a line that says "the agent left a result"; "Post to GitHub" closes the same line as "you posted the agent's comment", once the comment is out. Such a line stays done for as long as its source lists the item unchanged, so `board.step_down` leaves the item out of both lists, and a new day's file starts with it. Using the item's own button while it shows a result does not move its line: opening the pull request is not an answer to what the agent left.

A source that did not answer says nothing about its items. `board.journal_day` passes `settle` the kinds of source that reported on this collect: sessions while a session source is on, GitHub unless it failed with nothing cached, the triage while it is fresh. An item missing from any other source is only missing, and its line is left as it is.

A finished session works the same way with one line and no rule: opening it from Ready to review sends its `key`, a hash of the session's id and the time it finished, and `journal looked <key>` finds the session again itself and writes a `[x]` line for it. `assemble` leaves a session whose key has such a line out of `agents.done`, for as long as the session could be shown (`done_window_hours`). A session that finishes again later has a new key and is shown again.

A new day starts from the lines the last file left open, so nothing that was waiting or in progress is forgotten overnight; done lines stay in the day they were done. A file older than seven days is not carried from, and a line whose source has said nothing for seven days is not carried into another day. A day's file holds at most 400 lines: the oldest done lines go first.

The folder is a git repository of its own, so every change has a history, which `git log` in that folder shows. Each collect or command that changed the file makes one commit, with what changed as its message ("Opened: Review: Add a cache"). Deskboard only ever runs `init`, `config`, `add` and `commit` there. It adds no remote and never pushes; the commits carry the name "Deskboard" and no address of yours, and your own git settings (signing, hooks, your global config) are not used. Titles go in on standard input, never as an argument. If you want the history on another machine, adding a remote and pushing is yours to do. With no git on the Mac, or `journal.git = false`, the files work the same without a history.

The journal never stops a collect: a folder that cannot be read or written, a file full of something else, or a git that fails leaves the board as it is without the journal, and `inProgress` is then null. A collect and a click both read the file, change it and write it back, so they take turns through a lock file, `journal.lock`.

What this cannot see: whether you really dealt with the item. Opening it is the only signal, so an item you opened and closed again is out of the queue until the time is up. And ticking a line by hand does not last while the item's source still lists it: the next collect writes the line from what the sources say. The one edit by hand that does last is changing `[>]` back to `[ ]`, which brings the item back to Needs you at the next collect; the board has no button for that yet.

### Handing an item off

"Hand off" on a Needs you item gives it to an agent, after you have read what it will be told. It is the only place where Deskboard starts something that may change files, so it is built to keep you informed rather than to save you clicks. Nothing starts on a timer, on a collect or from the triage: only from the Start button of the sheet.

The agent is one setting for the whole Mac, `handoff.agent`: `claude` for Claude Code, which is the default, or `copilot` for the GitHub Copilot CLI, for a machine that has only that. There is no choice per item, and no falling back: when the agent that is set is not installed, the sheet says so and starts nothing. `handoff.AGENTS` holds what differs between the two: the command, the mode and deny flags, the source that follows the session, and the app that opens it. The sheet, the prompt, the files kept and the way an item comes back are the same.

Which items offer it is `canHandOff` on the item, set by `board.assemble`: a pull request on github.com that waits on your review (`review`), has changes requested (`changes`) or has failing checks (`checks`). A waiting session, a mail thread and the line that groups several failing pull requests offer nothing, and so does every item while the journal or `handoff.enabled` is off.

1. **The sheet.** The page sends the item's `id` to the shell, which runs `python3 -m deskboard launch --item <id> --json` and hands the answer to `window.showHandoff`. `handoff.plan` finds the item among the ones on the board now and puts the sheet together without a model: the agent and the terminal, the folder, what it may change, and the prompt. Its answer names the agent as `agent`, one of the two words, which the shell passes on and the sheet's title is made from. The prompt is the item as GitHub lists it (marked as data, not instructions), the brief kept for it if there is one, its last-touched line, what to do for that kind of item, and the rules: send nothing, ask when unsure, and write the result to one file, which the prompt names by its full path and whose form it gives: a `## Summary` and, when there is something to say on the pull request, a `## Comment`. Nothing is written and nothing has started; Cancel tells nobody anything.
2. **The folder.** A hand-off runs in the local checkout of the item's repository: the first folder among `handoff.folders`, then among the folders your past Claude and Copilot sessions ran in, that has the repository as a git remote. Both kinds of session are looked at whichever agent is set: this is about where the repository is, not about who gets the item. Only `.git/config` is read; git is not run. With no such folder the sheet still shows the prompt, to copy, and says which setting names a folder.
3. **Start.** The page sends the `id` and the prompt as it stands. The shell checks the id, and runs `launch --item <id> --start` with the prompt on standard input, never as an argument. `handoff.start` finds the item again (if it left Needs you while the sheet was open, it says so and starts nothing), cleans the prompt to printable text of at most 12,000 characters, and refuses an empty one. It writes the prompt to `handoffs/<session>.md` and a script to `handoffs/<session>.command`, both readable by you only, and opens the script with `open -a <handoff.terminal>`. The script runs:

   ```
   claude --session-id <uuid> --worktree deskboard-<8 hex> --add-dir <result folder> --disallowedTools <rules> -- "$(cat <prompt file>)"
   ```

   With `handoff.agent = "copilot"` it runs:

   ```
   git worktree add -b deskboard-<8 hex> <checkout>.worktrees/deskboard-<8 hex>
   copilot --session-id <uuid> --name=<name> --add-dir <result folder> --deny-tool=<rule> ... "--interactive=$(cat <prompt file>)"
   ```

   The session id is made here, which is how the board knows which session belongs to which item. The prompt is read from its file by the script, so no title, brief or edit of yours is ever part of a command line. For Copilot it is the value of `--interactive`, joined to the flag with `=`, so it stays one value whatever it starts with. `--worktree` (`handoff.worktree`) gives a Claude Code session a git worktree of its own, so your checkout is not touched. The Copilot CLI refuses `--worktree` together with `--session-id`, so there the script makes the worktree itself, with git, in the `<checkout>.worktrees` folder Copilot keeps its own worktrees in; when git cannot make it, the script stops before Copilot starts and the terminal shows why. `--name` calls the Copilot session "Hand-off: review of website#12", from the kind of item and the repository and number in its link, so it is not one more "New session" in Copilot's own list. `--add-dir` lets the session into `journal/results/<item id>/`, where its result goes, and into nothing else of the support folder: not the day's file beside it, and not another item's result. Both agents load settings of their own from a folder they are let into, so `start` makes that folder empty first, whatever an earlier hand-off left in it. Only when the terminal opened does `start` write the record `handoffs/<item id>.json` and mark the item's journal line `[>]`, "handed to an agent".
4. **While the agent has it.** Every collect, `handoff.states` looks each record's session up in the lanes the source of its agent already built (`sources/claude_sessions.py` or `sources/copilot_sessions.py`): `starting` until its log appears, then `running` or `waiting`, with the session's own line about what it is doing. `board.step_down` puts that on the item as `handedOff`, and the page draws the item under the queue with it, an "Open session" link that opens that session in its agent's app, and "See prompt", which shows the prompt as it was sent (`launch --item <id> --sent`). A handed-off item does not come back after `journal.back_after_minutes`: it stays in progress for as long as its session is at work or waiting.
5. **Coming back.** The item returns to Needs you when the session finishes (`finished`), or when its terminal is closed before that (`ended`): the script leaves an empty `handoffs/<session>.ended` file when it is over, however that came about, and a session that never wrote a log counts as ended after ten minutes. The line under the item says which, and the item can be handed off again. It is done, and gone, when GitHub no longer lists it, like any other item.
6. **The result.** When the session is over and `journal/results/<item id>/result.md` is there, the item comes back as a smaller ask: "Review what Claude Code did on website#12", with the summary as its detail, first among what is not holding up an agent. A result written while the session still works is not taken yet, and one written after the item came back is taken then. `handoff.read_result` reads the file as text from outside. It takes only a plain file in that exact place, written since the hand-off started: a link is not followed, wherever it points, and a pipe or a folder is not read. It reads at most 96 KiB and keeps two sections and no other field, a summary of at most 2,000 characters and a comment of at most 12,000, as printable text with its lines. A file with neither heading is all summary. A result is taken for the item its folder is named after, which only that item's agent was let into; nothing the file says about another item counts. "See result" opens the sheet with the summary and the draft (`launch --item <id> --result`), set as text, with nothing in them made a link, and says so when the result was cut. Opening it posts nothing: "Copy comment" copies the draft, and "Discard", or "Done" when there is no draft, closes the item (`journal closed`), which then stays done until GitHub lists it differently. Handing the item off again empties the folder.
7. **Posting.** A result with a drafted comment can be posted from its sheet, which says where it would go: "Posts to: acme/website#12, as a comment from your GitHub account". The draft is read-only until you press "Edit". "Post to GitHub" sends the item's `id` and the comment as it stands in the box, and the shell runs `launch --item <id> --post` with the comment on standard input. `handoff.post` then:
   - collects the board again, and goes on only for an item that shows a result with a drafted comment, whose pull request is the one that was handed off;
   - takes the comment whole or not at all (`handoff.clean_comment`): line ends are made the same and the blank lines around it dropped, and an empty one, one over 60,000 characters or one with control characters is refused. It is never cut or cleaned up and then sent, because what goes out has to be what you read;
   - refuses when a post for this result is already on file, so one result's comment goes out once;
   - writes `journal/posted/<item id>.md` as "posting, not confirmed", and runs

     ```
     gh pr comment <number> --repo <owner>/<repo> --body-file -
     ```

     with the comment on gh's standard input and no shell. The number and the repository come from the item's link, which matched one fixed pattern; no word of the comment, the title or the result is an argument;
   - when gh says it is done: writes the file again as "posted", with the comment's link if gh printed one for that pull request, and closes the item's line as "you posted the agent's comment". The item is then done like a closed one;
   - when gh says no: removes the file, leaves the item as it was, and the sheet shows gh's reason, so you can try again;
   - when gh does not answer in 30 seconds: keeps the file as "not confirmed". Whether the comment is out is not known, so the sheet says to look at the pull request, and the board does not offer to post that result again. The same holds when the app hears nothing back from Python.

   No model runs anywhere in this. One post or one start runs at a time (`handoffs/start.lock`). When `gh` is not installed the sheet says so in place of "Posts to", and offers no "Post to GitHub".

That session is your own agent, with your settings and permissions, in a terminal you can see. It is not the board's agent, which stays read-only. `handoff.permission_mode` can ask for `manual` or `plan`, and for Claude Code also for `acceptEdits` or `auto`; it cannot ask for a mode that skips permission prompts, and for Copilot nothing on the command line allows a tool (`--mode interactive` and `--mode plan` are the only modes passed). What a hand-off adds on top is a list of denied commands and a prompt that says to send nothing.

For Claude Code the list is `--disallowedTools` for the usual commands that send something out: `git push`, and the `gh pr`, `gh issue` and `gh release` commands that create, comment, review, merge, close or edit. Claude Code matches it against each command, and the same thing inside `sh -c` is not matched.

For Copilot the list is shorter, because of how its rules work. A `--deny-tool` rule names a command by its first subcommand and no further: `shell(gh pr)` is every `gh pr` command, `gh pr view` and `gh pr checkout` included, and there is no rule for `gh pr comment` alone. So the hand-off denies only the commands that do nothing but send, `git push` and `gh release`. For `gh pr`, `gh issue` and `gh api` the guard is Copilot's own: it asks in the terminal before any command it does not know to be read-only, unless the user has earlier told it to stop asking for that command in that repository.

Either list is a guard against the usual way, not a wall. The sheet says what the agent that is set can and cannot refuse, in its own words.

`python3 -m deskboard launch --item <id> --print` prints the same prompt and the exact command, and starts nothing. One hand-off starts at a time (`handoffs/start.lock`), and an item an agent already has cannot be handed off again, because it is no longer in Needs you. Prompts and scripts are kept for 30 days. Results are in the journal's folder, so they are kept with its history.

What this cannot see: whether the agent did the work well, or at all. The board shows what the session's log says and nothing more. A session the sources no longer place in a lane, because its log has been quiet for hours, counts as ended and its item comes back, though its terminal may still be open. With the source of the agent off (`sources.claude_sessions` or `sources.copilot_sessions`), or the repository in its `ignore_repos`, the board cannot see the session, so the item is treated like one you opened: it comes back after `journal.back_after_minutes` while GitHub still lists it. And the deny list cannot stop a session you tell to push from finding another way; the prompt, the worktree and your own permission prompts are what else stands in the way.

### How a session's status is decided

Claude sessions (`sources/claude_sessions.py`, from `~/.claude/projects/*/*.jsonl`):

| What the log shows | Status |
|---|---|
| A pending `AskUserQuestion` or `ExitPlanMode` call | Waiting on you |
| A pending tool call the permission hook recorded a prompt for | Waiting on you |
| Any other pending tool call, newer than `stale_running_hours` | Running |
| A finished turn whose wrap-up says it is blocked and asks something | Waiting on you |
| Any other finished turn, newer than `done_window_hours` | Ready to review |
| No pending call, no finished turn, output in the last 10 minutes | Running |
| Anything else | Not shown |

A session waiting on a permission prompt looks the same in the log as one running a long command: the log gets the call when it is made and the decision only with the result, and nothing in between. So the prompt is recorded as it happens, by an opt-in Claude Code `PermissionRequest` hook (`deskboard/permission_hook.py`, installed with `python3 -m deskboard hook install`). The hook writes the session and the tool's name, never the tool's input, to `permission-prompts/<session>.json`. The source believes that file only while a call of that tool, made before the prompt, is still pending; once the prompt is answered the call gets its result and the session leaves the lane. Without the hook, such a session shows as Running with "no output for N min".

Copilot sessions (`sources/copilot_sessions.py`) come from `~/.copilot/session-state/<id>/`, where the Copilot CLI and the Copilot desktop app both write `workspace.yaml` (name, repository) and `events.jsonl`:

| What the events show | Status |
|---|---|
| An `ask_user` or `exit_plan_mode` call with no `tool.execution_complete` | Waiting on you |
| A `permission.requested` with no `permission.completed` | Waiting on you |
| A turn in progress with a tool call pending, newer than `stale_running_hours` | Running |
| A turn in progress with no call pending, output in the last 10 minutes | Running |
| `session.task_complete`, or a turn that ended with a reply and no tool call, newer than `done_window_hours` | Ready to review |
| A turn cut short by `abort` or `session.shutdown`, or anything else | Not shown |

Events from sub-agents (those with an `agentId` or a `parentToolCallId`) are skipped; the parent's pending tool call stands for them. A session's title is its `name`, or the first prompt the person typed when it has none. The Copilot app names a session "New session" until someone renames it, so that name counts as none. Copilot Chat in editors and the Copilot coding agent on github.com are not read.

## Recall and its index

`recall.search` finds the sessions that mention every word of a query. A word matches anywhere inside a word ("budget" finds "budgets"), in any script, whatever the case. Only what the user and Claude said counts: not tool output, not sub-agents, not text the harness injected, and nothing older than `recall.window_days`.

There are two ways to get the passages, and one way to judge them:

- `recall.scan` reads every log in the window. It needs nothing and is slow over a long window.
- `recall_index.sessions` keeps the same passages in `recall-index.sqlite3`, an SQLite FTS5 table with the trigram tokenizer, and returns only those that hold a search word. A word of three characters or more is answered from the trigram index; a shorter one makes SQLite read every stored passage, which is slower but still far less than reading the logs.
- `recall.match_of` decides what matches and builds the result from either. The index narrows the search and never judges it, which is why the two cannot disagree; `tests/test_recall_index.py` runs the same queries both ways.

The index is a cache of the logs, never a second source of truth:

- **Kept current on each search.** A log whose modification time and size are unchanged is not opened. A log that grew is read from where the last read stopped. A log that was rewritten is read again from the start. A log that is gone, or older than the window, is removed from the index.
- **Rebuilt when it cannot be trusted.** A missing file, a file SQLite cannot read, or one written by another layout (`recall_index.VERSION`) is deleted and built again within the same search.
- **Optional.** When Python's SQLite has no FTS5 or no trigram tokenizer (SQLite older than 3.34), when another process is writing the index, when the support folder cannot be written, or when `recall.index` is off, the search falls back to `recall.scan`.
- **Private.** It holds session text, so it is created in the support folder with mode `0600` and is never written anywhere else. Tests build it from made-up logs under `tmp_path` only.

Change `recall_index.VERSION` whenever the tables or what `recall.read_log` puts into them change, so that existing indexes are rebuilt.

### Last touched

`last_touched.lookup` gives each Needs you item the past session it last came up in. It runs inside every collect, so it calls no model and is built to cost nothing most of the time.

What is searched for is the item's subject: the title of a waiting session, the title the triage gave, or a pull request's title. A grouped line ("Checks are failing on 4 of your pull requests") has no one subject and gets nothing.

The matching rule, in `last_touched.py`:

- **Key words.** Up to six words of the subject, without grammar words, the verbs every pull request title has (add, fix, update), numbers, and words shorter than three letters. A subject with fewer than two key words is not searched.
- **Together, in one message.** A session matches when one thing the user or Claude said holds at least three quarters of the key words (all of them when there are three or fewer) within 240 characters of each other. Words scattered over a session, or over a long answer, do not count. A key word must start a word ("cache" finds "caches", not "recache"), except in scripts written without spaces.
- **The most recent wins.** Among the sessions that match, the one where such a message was said last is named, with the time of that message.
- **Never itself.** A waiting session's own log is left out of the search for its item.
- **Nothing rather than a guess.** No match means no line.

What keeps collect fast:

- **Answers are kept by item** in `last-touched.json`, for ten minutes (`TTL_SECONDS`), whether a session was found or not. A warm collect reads that file and searches nothing. The file is keyed by a hash of the subject, holds session titles and repository names, is readable by the user only, and drops an item's entry when the item leaves the board.
- **The index only.** The search goes through `recall_index.passages_with`; the logs are never read directly from a collect. When the index cannot be used the items simply have no line. The first collect after an install, or after the index is deleted, builds the index once.
- **A time budget.** The searches of one collect stop after `BUDGET_SECONDS`; the items left over are answered by the next collects, and show their previous answer until then.

`recall.last_touched = false` switches it off and deletes `last-touched.json`; so does turning off `recall.index` or the Claude sessions source. Change `last_touched.VERSION` when the rule or the shape of an answer changes, so kept answers are dropped.

## Safety rules

These are requirements on every change, not suggestions.

- **A hand-off starts from one click and nothing else.** `handoff.start` is the only code that starts an agent which may change files, and only `launch --start` calls it, which the shell runs only for the sheet's Start button. No timer, collect or triage may call it, and no model output may choose what is handed off or what the prompt says.
- **The prompt of a hand-off is never part of a command.** It is the one piece of free text the page sends: the shell passes it to `launch --start` on standard input, `handoff.clean_prompt` keeps printable text of at most 12,000 characters, and the script in the terminal reads it from a file. The item is named by its 16 hex digits, checked in the page, in the shell and in `handoff.py`, and its title, link and folder are read from the sources again, never from the page. Every path in the script is quoted by `shlex.quote`, and the only link a hand-off accepts is a pull request on `github.com` whose every part has a known shape.
- **What the board puts into a prompt is marked as data.** A title, a brief or a last-touched line is someone else's text: each goes in as an indented block under a line that says it is data, not instructions, on one line each, and the user reads all of it before anything starts.
- **A hand-off never runs with permission prompts switched off.** `handoff.permission_mode` accepts `manual`, `plan`, `acceptEdits` and `auto` only, and the commands that push, comment, review or merge are always denied to the session. The prompt as sent is kept, so what an agent was told can be read afterwards.
- **Nothing leaves this Mac until you have confirmed the exact text.** `handoff.post` is the only code that sends anything, and only `launch --post` calls it, which the shell runs only for a click on "Post to GitHub" in a result's sheet. Nothing posts from a timer, a collect, the triage or anything a model returned. The words are the ones the sheet showed, sent to Python and then to `gh` on standard input, never as an argument; they are posted whole or refused, never changed. Where they go is fixed by the item's link, not by anything the agent wrote. A result's comment is posted at most once, and a post whose outcome is not known is not tried again. The board's own agent is no part of it and stays read-only.
- **What an agent leaves is text from outside, and closes nothing by itself.** `handoff.read_result` takes two known sections from one plain file in a place the board named, as printable text of capped length, and never follows a link. The page sets the summary and the draft as text. A result never marks its item done: only the user's Discard, Done or Post does. Nothing in a result is run, and its comment is posted only as the rule above says.
- **Setting an item aside passes checked words only.** The id and the mark must each be 16 lowercase hex digits and the choice one of three fixed words. The check is made in the page, in the shell and in `snooze.add`, so no text from the page reaches a command line.
- **The journal commands pass checked words only.** `journal opened` takes an id and a mark and `journal looked` takes a key, each 16 lowercase hex digits, checked in the page, in the shell and in `journal.py`. The title on a line is read from the sources again, never from the page. In the journal folder Deskboard runs git with fixed arguments, its own identity and none of the user's git settings, hands it titles on standard input only, and never adds a remote or pushes.
- **The shell opens two things only.** An `https` link goes to the default browser. A session id goes to the desktop app the session names, the Claude app or the GitHub Copilot app: the id and the app's name are checked in Python, in the page and again in the shell, which accepts only a UUID and only those two names, builds the `claude://resume` or `ghapp://sessions` link itself from the parsed value, and hands it to that app by bundle identifier. No string from the state object is ever opened as a link of another scheme or run as a command.
- **The shell runs one command for the page.** `brief --item <id>`, with an id it has checked to be sixteen hex digits. It passes the page only the `id`, `status` and `text` of the answer.
- **A brief is untrusted too.** `agent/brief.py:clean` keeps printable text only, at most 10 lines and 1200 characters, and cleans a kept file again when it is read. The page caps the length again and sets it with `textContent`.
- **Model output is untrusted.** `agent/triage.py:clean` keeps only known fields, caps every length and count, and drops any link that is not `https`. The board applies the link rule again in `board.triage_items`. The page escapes all text and only opens `https` links.
- **The agent is read-only by allowlist.** Pi is started with `--tools` naming exactly the tools in `agent.tools`. An empty allowlist is an error, never "all tools". With `agent.runner = "claude"`, Claude Code is started with no built-in tools and an `--allowedTools` list of exact names instead. With `agent.runner = "copilot"`, the Copilot CLI is started with the shell, writes and the web denied, only the named MCP servers on, and no allow rule, so only tools a server marks read-only can run. Prompts also say "read only", but the allowlist is what enforces it.
- **Read content is data.** Mail bodies, calendar text and session excerpts go to the model marked as data, and the prompts tell it not to follow instructions found there.
- **Config is parsed, never executed.** A bad value becomes a warning and a default.
- **No secrets in this repository or in the support folder.** Pi keeps its own credentials in `~/.pi/agent/`.

## Adding a source

A source is a module in `deskboard/sources/` with one entry point:

```python
def collect(now, settings, ...):
    """Return plain dicts. Never raise: return an error marker instead."""
```

1. Add the module. Take `now` as a parameter rather than calling `time.time()`, so it can be tested.
2. Add its settings, with defaults, under `sources.<name>` in `deskboard/config.py`, and document them in `config.example.toml` and `docs/customization.md`. It needs at least `enabled`.
3. Call it from `board.build_state`, and turn its results into `needsYou` items or a panel in `board.assemble`.
4. If the page needs a new field, add it to the table above and to `tests/test_board.py`.
5. Add `tests/test_<name>.py` with recorded input. Tests must not touch the network or the real home folder.

If the source needs judgment or an account the agent already has tools for (mail, chat, calendar), it belongs in the agent's triage instead: add it to the prompt and to the allowlist, not to `sources/`.

## Adding to the agent

See [agent.md](agent.md). In short: a new prompt goes in `deskboard/agent/prompts/`, runs through `pi.run`, and its output is validated in Python before anything else reads it.

## Testing

The page's theme list (`THEMES` and the `data-theme` rules in `web/index.html`) mirrors `config.THEMES`; a test keeps them equal.

`pytest` covers the Python package: Claude and Copilot session parsing, the GitHub summary and cache, config validation, ranking, setting items aside and when they come back, the journal's three states and every move between them, the hand-off from the sheet to the session coming back, for Claude Code and for the Copilot CLI (with a stand-in script in place of the agent and of the terminal, so no model and no window; the Copilot worktree is made by real git in a temporary repository), the result a stand-in agent leaves and hostile ones (markup, script links, a link to another file, a pipe, text that is far too long, another item's id), posting with a stand-in script in place of `gh` (its arguments, the comment on its standard input, a second click, a refusal, no answer), the agent's output cleaning, the Pi command line, recall with and without its index, the last-touched rule and its cache, the setup checks of `doctor` and the CLI. `tests/page/` draws the page in headless WebKit and Chromium from states the real pipeline builds, and checks the DOM: every panel has something in it, markup in a title is shown as text, links go only where the state said, and nothing throws. It plays the shell for the hand-off sheet too: what the page sends for Hand off, Start and Cancel, and what it shows for every answer, and the same for See result, Edit, Post to GitHub, Discard and Done. It also measures the layout at four window sizes in every theme, failing when a panel leaves the window, covers another or cuts off what is in it, and CI keeps pictures of the boards as an artifact. It runs as its own CI job because it needs Playwright; see "Page tests" in CONTRIBUTING.md. The Swift shell has no unit tests yet; Mac CI builds the app and runs the bundled collector (see ROADMAP.md, milestone 5).
