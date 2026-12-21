# Customization

Deskboard runs with no configuration. To change something, create

```
~/Library/Application Support/Deskboard/config.toml
```

and put in it only the settings you want to change. [`config.example.toml`](../config.example.toml) lists every setting with its default. The board reads the file on every refresh, so a change shows at the next refresh (20 seconds unless you changed `board.refresh_seconds`), with no restart.

Check what is in effect, and whether the file has mistakes:

```bash
python3 -m deskboard config
```

A setting with the wrong type, an unknown name or a value that makes no sense is ignored, the default is used, and the problem is listed under `warnings`.

The board says so too. When the file has a mistake, a small line appears under the sync time at the top right, for example `Config: unknown setting board.acent +1 more`. Click it to see every problem; click anywhere else or press Escape to close the list. Fix the file and the line goes away on the next refresh. With no mistakes, nothing is shown.

## Examples

Hide the GitHub panel and stop calling GitHub:

```toml
[sources.github]
enabled = false
```

Show only three panels, with a blue accent:

```toml
[board]
panels = ["needs_you", "agents", "today"]
accent = "#4C8DFF"
```

Put the queue on the right and the small panels above Agents, on a near-black background:

```toml
[board]
panels = ["today", "can_wait", "github", "agents", "needs_you"]
theme = "midnight"
```

Keep sessions from a private repository off the board, and keep finished work visible for a full day:

```toml
[sources.claude_sessions]
ignore_repos = ["journal"]
done_window_hours = 24
```

## Settings

### `[sources.claude_sessions]`

| Setting | Default | Meaning |
|---|---|---|
| `enabled` | `true` | Read Claude session logs. The Agents panel hides when this and `sources.copilot_sessions` are both off. |
| `projects_dir` | `~/.claude/projects` | Where the logs are |
| `scan_window_hours` | `24` | Only read logs touched this recently |
| `waiting_window_hours` | `24` | A session waiting on you stays visible this long |
| `done_window_hours` | `6` | A finished turn stays in Ready to review this long |
| `stale_running_hours` | `2` | A tool call pending longer than this was abandoned |
| `quiet_after_seconds` | `180` | Flag a running session with no output for this long |
| `ignore_repos` | `[]` | Repository names whose sessions never show |

#### Permission prompts

A session stopped at a permission prompt ("Allow this command?") cannot be told from a running one by its log, so by default it shows as Running. To have it show under Waiting on you, with the tool it wants to use, add Deskboard's hook to Claude Code:

```bash
python3 -m deskboard hook install
```

This adds one `PermissionRequest` entry to `~/.claude/settings.json` (or to `settings.json` in `CLAUDE_CONFIG_DIR`) and changes nothing else in it. Deskboard never does this on its own. The hook records the session and the tool's name in the support folder, not the command or its arguments, and never answers the prompt. Sessions started after installing pick it up. The entry names where Deskboard is, so run the command again if you move it.

```bash
python3 -m deskboard hook status
```

```bash
python3 -m deskboard hook remove
```

`hook remove` takes the entry out and deletes what the hook recorded.

### `[sources.copilot_sessions]`

Sessions of the GitHub Copilot CLI and the Copilot desktop app, which both keep their logs in `~/.copilot/session-state`. They share the Agents panel with Claude sessions, marked `Copilot`.

| Setting | Default | Meaning |
|---|---|---|
| `enabled` | `true` | Read Copilot session logs |
| `sessions_dir` | `~/.copilot/session-state` | Where the session folders are |
| `scan_window_hours` | `24` | Only read logs touched this recently |
| `waiting_window_hours` | `24` | A session waiting on you stays visible this long |
| `done_window_hours` | `6` | A finished turn stays in Ready to review this long |
| `stale_running_hours` | `2` | A tool call pending longer than this was abandoned |
| `quiet_after_seconds` | `180` | Flag a running session with no output for this long |
| `ignore_repos` | `[]` | Repository names whose sessions never show |

### `[sources.github]`

| Setting | Default | Meaning |
|---|---|---|
| `enabled` | `true` | Read GitHub through `gh`. Off hides the GitHub panel. |
| `refresh_seconds` | `300` | Call GitHub at most this often |
| `group_failing_above` | `2` | More failing pull requests than this become one line |

### `[sources.todo]`

Your own to-dos, shown in the Today panel. Create a plain text file named `todo.md` in the support folder, beside `config.toml`:

```
~/Library/Application Support/Deskboard/todo.md
```

and write one to-do per line, as a Markdown checkbox:

```markdown
- [ ] Call the bank
- [ ] Send the signed form
- [x] Book the dentist
```

Every `- [ ]` line shows in Today, in the order of the file. To finish one, change it to `- [x]` or delete the line; it leaves the board at the next refresh. Other lines (headings, notes, blank lines) are ignored, so the file can hold more than the list. `*` and `+` work as the bullet too, and a line may be indented. Deskboard only reads the file and never changes it.

Today shows as many to-dos as it has room for, under the calendar when the agent is connected, and says how many more there are. To-dos do not count in the headline or in Needs you.

| Setting | Default | Meaning |
|---|---|---|
| `enabled` | `true` | Read the to-do file. With no file, nothing is shown. |
| `path` | `""` | The file to read. Empty means `todo.md` in the support folder. `~` works; a name without a folder is looked for in the support folder. |

For example, to use a list you already keep elsewhere:

```toml
[sources.todo]
path = "~/Documents/notes/todo.md"
```

### `[agent]`

See [agent.md](agent.md) for setup.

| Setting | Default | Meaning |
|---|---|---|
| `enabled` | `false` | Run the agent for triage and briefs |
| `runner` | `"copilot"` | What runs it: `copilot` (GitHub Copilot CLI), `claude` (Claude Code) or `pi`. See [connect.md](connect.md) |
| `copilot_servers` | `"WorkIQ"` | With `copilot`: the only MCP servers a run may read from, comma-separated. Every other server is switched off for the run |
| `copilot_tools` | `""` | With `copilot`: exact tool names to show the model. Empty shows every tool of those servers; only read-only ones can run |
| `claude_tools` | `""` | With `claude`: exact tool names, comma-separated. Empty uses the built-in read-only Slack, Microsoft 365 and Calendar tools |
| `tools` | `mcp__gmail__*,mcp__calendar__*` | With `pi`: the only tools the agent may use |
| `model` | `""` | A model for the runner; empty uses its default |
| `bin` | `""` | Path to the runner's binary; empty searches PATH, Homebrew and nvm |
| `timeout_seconds` | `300` | Give up on a run after this long |
| `triage_ttl_hours` | `2` | Ignore a triage older than this |
| `triage_minutes` | `30` | Run triage this often, from 5 minutes to 1440 (a day) |
| `note_time` | `"18:00"` | Write the end-of-day note at this local time, 24-hour `HH:MM`; `""` writes none. The note is written with `enabled = false` too, without a model |

Each triage is a model run, so `triage_minutes` cannot go below 5. If you raise it past `triage_ttl_hours`, raise that too, or the Today and Can wait panels empty out between runs.

### `[board]`

| Setting | Default | Meaning |
|---|---|---|
| `panels` | all five | Which of `needs_you`, `agents`, `today`, `can_wait`, `github` to draw, and in what order; see [Panel order](#panel-order) |
| `theme` | `slate` | The background and panel colours: `slate`, `graphite`, `midnight` or `ivory`; see [Themes](#themes) |
| `accent` | `#D97757` | The colour that means "waiting on you", as `#RRGGBB` |
| `sans_font` | `""` | Path to a font file for labels, lists and numbers |
| `serif_font` | `""` | Path to a font file for the headline and item titles |
| `refresh_seconds` | `20` | Collect and redraw this often, from 5 seconds to 3600 (an hour) |
| `notify` | `false` | Post one macOS notification for each session that has waited on you too long; see [Notifications](#notifications) |
| `notify_after_minutes` | `30` | How long a session waits on you before that, from 1 minute to 1440 (a day) |

A value outside the range of `refresh_seconds`, `triage_minutes` or `notify_after_minutes` is moved to the nearest end of it, with a warning. The app picks up a new interval at its next refresh and restarts that timer from then; no restart is needed.

#### Panel order

The board has three places, and each panel is drawn for one of them: Needs you is a tall column, Agents is a wide panel with three lanes, and Today, Can wait and GitHub share a row of small panels. The order of `panels` moves panels between and within those places without changing their shape, so no order makes a panel too small for what it holds:

- **Needs you** is the left column when it is first in the list, and the right column otherwise.
- **Agents** is above the row of small panels when it is listed before all of them, and below the row otherwise.
- **Today, Can wait and GitHub** appear in the row from left to right in the order you list them.

On a screen turned on its side the three places are stacked (see [Screens](#screens)): Needs you runs the full width, at the top when it is first in the list and at the bottom otherwise. The other two rules are the same.

```toml
[board]
panels = ["github", "today", "can_wait", "agents", "needs_you"]
```

draws GitHub, Today and Can wait across the top, Agents under them, and Needs you down the right side. A name that is not a panel is ignored with a warning, a name listed twice counts once, and a panel left out is hidden as before.

#### Themes

`theme` picks the colours behind and around the panels. The panels and where they go are the same in all of them, and `accent` works with each.

On `slate` and `ivory`, each running agent has a small tower of blocks that keeps building: steel blue on slate, red on ivory. An agent that has gone quiet stops building. With Reduce motion turned on in macOS, the towers stand still.

`ivory` is a calmer board as well as a light one:

- **The headline:** a small calm line takes its place, the same all day. The panels already say what needs you.
- **Agents:** each agent shows its title and what it asks or says, without the line of tool, repo and step under it.
- **Type:** headings and titles are in Newsreader instead of Source Serif 4.
- **Colour:** the main button is ink rather than the accent colour. Text in the accent colour is drawn darker than the accent itself, so it stays readable on the light background. If you leave `accent` at its default, ivory uses a deeper orange, `#C2603C`.

To switch, change `theme` and save. The board redraws in the new theme on its next refresh, every 20 seconds by default; there is no need to restart it.

| Theme | Look |
|---|---|
| `slate` | The default: dark grey-blue glass, every panel alike with no glow behind it, and blocks for running agents |
| `graphite` | Neutral dark grey, with no blue in it |
| `midnight` | Near-black blue, for more contrast in a bright room |
| `ivory` | Light and calm: warm paper, off-white sheets, ink text and Claude's orange, a calm line for a headline, and blocks for running agents |

```toml
[board]
theme = "graphite"
```

A name that is not in the table is ignored with a warning, and `slate` is used.

#### Fonts

By default the board uses Source Serif 4 (Newsreader on the `ivory` theme) and DM Sans. To use fonts of your own, point `sans_font` and `serif_font` at font files on your Mac (`.ttf`, `.otf`, `.woff` or `.woff2`, up to 8 MB; a variable font gives every weight from one file):

```toml
[board]
sans_font = "~/Fonts/MySans-Variable.ttf"
serif_font = "~/Fonts/MySerif-Variable.ttf"
```

The Mac app reads the files where they are and hands them to the page; nothing is copied or uploaded. A path that does not work is ignored with a warning, and the built-in fonts are used.

Only point these at fonts you have the right to use, and do not add font files to this repository unless their license allows redistribution. A font that ships inside another application is normally licensed for that application.

#### Notifications

The board sits under your windows, so an agent can wait a long time before you see it. To be told once, turn notifications on:

```toml
[board]
notify = true
notify_after_minutes = 30
```

macOS asks once whether Deskboard may send notifications, at the first refresh after you turn this on. From then on, a session that has been in Waiting on you for `notify_after_minutes` gets one notification. Clicking it opens the session in its own app, the Claude app or the GitHub Copilot app, or its pull request when the session cannot be opened.

It is built to stay quiet:

- **Off by default,** and only sessions waiting on you count. Mail, GitHub and finished work never notify.
- **Once per wait.** A session is announced one time however long it then waits, also across restarts of the app. If you answer and it later asks something else, that is a new wait.
- **No sound,** and nothing private: the notification says which tool, how long, and the session's title, for example "Claude has waited 30 min for you". The question the agent asked and the repository stay on the board.
- **Not at once.** The shortest wait is one minute; a session you answer before the time is up is never announced.

When you first turn it on, each session already past the time gets its notification, one each. How the banner looks and whether it stays on screen are macOS settings: System Settings, Notifications, Deskboard.

If nothing arrives, look at `"notifications"` in `~/Library/Application Support/Deskboard/last-render.json`: `allowed`, `not allowed` (allow Deskboard in System Settings), `off`, or the error macOS gave. Deskboard is built on your Mac and signed ad hoc, and macOS grants notifications to a signed app bundle, so build with `./build.sh` and run the app from `build/`; a build made before this setting existed must be rebuilt. Rebuilding can make macOS ask for permission again.

### `[recall]`

| Setting | Default | Meaning |
|---|---|---|
| `window_days` | `30` | How far back session search looks |
| `limit` | `8` | Most sessions returned |
| `index` | `true` | Keep a search index of session text, so a long `window_days` stays fast |
| `last_touched` | `true` | Under a Needs you item, name the past session it last came up in |

With `index = true`, the first search reads every log inside the window and later searches read only the logs that changed. The index is one file, `recall-index.sqlite3`, in the support folder (`~/Library/Application Support/Deskboard/`). It holds the text of your prompts and Claude's answers from the logs inside the window, nothing older and no tool output, and only your user account can read it. It is a cache: delete it whenever you like and the next search builds it again. With `index = false`, every search reads the log files directly, gives the same results, and removes the index file if there is one.

With `last_touched = true`, an item in Needs you gets one more line when a past Claude session inside `window_days` was clearly about the same thing: "Last touched Tue in <session title>, <repository>". An item with no clear match gets no line. This uses the index and no model, so it needs `index = true` and the Claude sessions source; the first refresh after it is switched on builds the index. The answers are kept for ten minutes in `last-touched.json` in the support folder, which only your user account can read; `last_touched = false` deletes that file.

Raising `window_days` to a year works; expect the first search after that to take a while, because it reads a year of logs once.

## Screens

The board fills the screen it opened on, between the menu bar and the Dock, and fits itself again when that screen changes: a new resolution or scaling in System Settings > Displays, a display plugged in or taken away, or a display turned on its side.

- **Size and resolution.** The board is drawn for a 1440 by 900 screen. A larger screen scales it up, to at most 1.35 times, and beyond that shows more rows; a smaller one scales it down, to no less than 0.8 times. Sizes are counted in the points macOS lays windows out in ("Looks like 2560 x 1440"), so a Retina display draws the same board, only sharper.
- **A screen turned on its side.** On a screen taller than it is wide the panels are stacked: Needs you across the top, Agents under it, and Today, Can wait and GitHub in a row at the bottom. Turn the display back and the board goes back.
- **More than one display.** The board stays on the display it opened on. While that display is unplugged, the board is on the one with the menu bar.

If the board ever does not follow a change, click the Deskboard item in the menu bar and choose **Refit to Screen**: it fits the window to its screen again and lays the board out again.

None of this is a `config.toml` setting.

## Launch at login

Off by default. To have the board open when you log in to your Mac, click the Deskboard item in the menu bar and choose **Launch at Login**. A tick beside it means it is on; choose it again to turn it off.

The same switch from a terminal:

```bash
python3 -m deskboard login-item on --app /path/to/Deskboard.app
```

```bash
python3 -m deskboard login-item status
```

```bash
python3 -m deskboard login-item off
```

How it works: turning it on writes one file, `~/Library/LaunchAgents/local.deskboard.login.plist`, which tells macOS to open the app at login. Turning it off deletes that file, and deleting it by hand does the same. Neither starts or quits the board that is running now; the change applies from the next login. macOS may show a "Background Items Added" notice the first time, and lists the item under System Settings > General > Login Items, where it can also be switched off.

The file names the app by its full path. If you move `Deskboard.app`, the tick in the menu goes away because the file still names the old place: choose **Launch at Login** again and it is rewritten for where the app is now. Rebuilding with `./build.sh` keeps the path, so nothing needs redoing.

This is not a `config.toml` setting, because the file above is the whole state.

### `[journal]`

| Setting | Default | Meaning |
|---|---|---|
| `enabled` | `true` | Keep a line for every Needs you item in a file for the day, and let an item you opened step down to "In progress" |
| `git` | `true` | Keep the folder's history in a local git repository. Nothing is ever pushed |
| `back_after_minutes` | `30` | How long an item you opened stays out of Needs you while its source still lists it, from 1 minute to 1440 (a day) |

When you use an item's button in Needs you (Open or Review, for instance), the board takes that as "I am on it": the item moves under the queue, to "In progress", and the headline stops counting it. It is done, and gone, when its source no longer lists it: the pull request was reviewed, the mail was answered, the agent got its answer. If it is still listed after `back_after_minutes`, it comes back to Needs you, and it comes back at once when it changes. A finished session you open leaves Ready to review the same way.

The file is `journal/<day>.md` in the support folder (`~/Library/Application Support/Deskboard/`), one line per item: `- [ ]` needs you, `- [>]` in progress, `- [x]` done. `python3 -m deskboard journal show` prints today's. The lines hold item titles, which can be mail subjects, so only your user account can read the folder. The board writes the file; a line you add yourself is not kept, and a box you tick by hand is unticked again while the item is still listed.

The folder is its own git repository, so `git log` there shows what changed and when. Deskboard commits to it and does nothing else: it adds no remote and never pushes, and the commits carry the name "Deskboard", not yours. `git = false` keeps the files without the history. `enabled = false` switches all of it off and leaves the files where they are; the board is then as it was before, and nothing steps down.

### `[handoff]`

| Setting | Default | Meaning |
|---|---|---|
| `enabled` | `true` | Offer "Hand off" on the Needs you items an agent could take. Nothing starts without the Start button of the sheet |
| `agent` | `"claude"` | The agent a hand-off starts on this Mac: `claude` for Claude Code, `copilot` for the GitHub Copilot CLI. One for every item; there is no choice per item |
| `folders` | `[]` | Checkouts to look in first for an item's repository, for example `["~/code/website"]`. Without it, the folders your past Claude and Copilot sessions ran in are searched |
| `worktree` | `true` | Start the session in a new git worktree of the repository, so your own checkout is not touched. Claude Code makes its own (`claude --worktree`). For Copilot the hand-off makes one with `git worktree add`, in `<checkout>.worktrees/` beside the checkout, where Copilot keeps its own |
| `permission_mode` | `""` | The mode the agent starts in: `manual` or `plan`, and for Claude Code also `acceptEdits` or `auto`. Empty leaves it to the agent's own settings. A mode that skips permission prompts is refused |
| `terminal` | `"Terminal"` | The app the session opens in, by name. It must be one that runs a `.command` file opened with it, as Terminal and iTerm do; only Terminal has been tried |
| `bin` | `""` | The path to `claude`, or to `copilot` when that is the agent, when it is not on the usual paths |

"Hand off" shows on a pull request that waits on your review, has changes requested or has failing checks. It opens a sheet that says which agent would run, in which folder and what it may change, with the prompt it would be given. Change the prompt as you like; nothing has started. "Start in Terminal" opens the agent in your terminal with that prompt, in the repository's checkout. The item moves to "In progress" and says what its session is doing; "Open session" opens it, and "See prompt" shows what it was told. The prompt also asks the agent to write its result to one file: a summary and, when it has something to say on the pull request, a comment it drafted. With that file the item comes back as "Review what Claude Code did on website#12", and "See result" shows the summary and the draft, and where the draft would be posted. Nothing is posted by opening it. "Post to GitHub" posts the comment as it stands in the box, as a comment on that pull request from the account `gh` is signed in to, and the item is done; "Edit" lets you change it first. It is posted once, and what you posted is kept in `journal/posted/`. Or copy the draft and post it yourself, and "Discard" (or "Done", when there is no draft) closes the item until GitHub lists it differently. When the session finishes, or you close its terminal, the item comes back to Needs you.

The agent is one setting for the whole Mac. On a machine with Claude Code, leave it; on one that has only GitHub Copilot, set `agent = "copilot"`. The sheet, the prompt and the way an item comes back are the same. When the agent that is set is not installed, the sheet says so: a hand-off never falls back to the other one.

The session is your own agent, with your settings. The board adds two things: commands that send something out are denied to it, and the prompt says to send nothing. How much can be denied differs:

- Claude Code is told to refuse `git push` and the `gh pr`, `gh issue` and `gh release` commands that create, comment, review, merge, close or edit.
- Copilot matches a command by its first subcommand only, so it cannot be told to refuse `gh pr comment` without also losing `gh pr view`. It is told to refuse `git push` and `gh release`. Before any other command that is not read-only, `gh pr comment` and `gh pr merge` among them, Copilot asks you in the terminal, unless you have told it to stop asking for that command in that repository.

Either way it is a guard against the usual way, not a wall, so keep an eye on a session that asks to run something unusual.

A hand-off needs the journal (`[journal] enabled`), because a handed-off item has to step down, and it needs to find the repository on this Mac. When it cannot, the sheet says so and shows the prompt to copy; name the checkout under `folders`. To see the prompt and the exact command without starting anything:

```bash
python3 -m deskboard launch --item <id> --print
```

The `id` of each item is in `python3 -m deskboard collect`, under `needsYou`. Prompts are kept in `handoffs/` in the support folder for 30 days, readable by you only. Results are in `journal/results/<id>/result.md`, the one folder outside the checkout the session is let into. `enabled = false` removes the button and leaves everything else as it is.

## What is not configurable yet

Panel size, and colours beyond the themes and the accent. See ROADMAP.md.
