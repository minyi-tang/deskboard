# Customization

Deskboard runs with no configuration. To change something, create

```
~/Library/Application Support/Deskboard/config.toml
```

and put in it only the settings you want to change. [`config.example.toml`](../config.example.toml) lists every setting with its default. The board reads the file on every refresh, so a change shows within 20 seconds, with no restart.

Check what is in effect, and whether the file has mistakes:

```bash
python3 -m deskboard config
```

A setting with the wrong type, an unknown name or a value that makes no sense is ignored, the default is used, and the problem is listed under `warnings`.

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
| `enabled` | `true` | Read Claude session logs. Off hides the Agents panel. |
| `projects_dir` | `~/.claude/projects` | Where the logs are |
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

### `[agent]`

See [agent.md](agent.md) for setup.

| Setting | Default | Meaning |
|---|---|---|
| `enabled` | `false` | Run the Pi agent for triage and briefs |
| `tools` | `mcp__gmail__*,mcp__calendar__*` | The only tools the agent may use |
| `model` | `""` | A model for Pi; empty uses Pi's default |
| `bin` | `""` | Path to `pi`; empty searches PATH, Homebrew and nvm |
| `timeout_seconds` | `300` | Give up on a run after this long |
| `triage_ttl_hours` | `2` | Ignore a triage older than this |

### `[board]`

| Setting | Default | Meaning |
|---|---|---|
| `panels` | all five | Which of `needs_you`, `agents`, `today`, `can_wait`, `github` to draw |
| `accent` | `#D97757` | The colour that means "waiting on you", as `#RRGGBB` |

### `[recall]`

| Setting | Default | Meaning |
|---|---|---|
| `window_days` | `30` | How far back session search looks |
| `limit` | `8` | Most sessions returned |

## What is not configurable yet

Refresh and triage intervals (20 seconds and 30 minutes, set in `app/main.swift`), panel order and size, and fonts. See ROADMAP.md.
