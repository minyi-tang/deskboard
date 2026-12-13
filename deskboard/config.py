"""User settings.

Every setting has a default here, so the board runs with no config file. A user
overrides any of them in ``config.toml`` in the support folder. The file is
data: it is parsed, never executed. A value of the wrong type or an unknown key
is reported in ``warnings`` and ignored, so a typo cannot break the board.

config.example.toml in the repository root documents each setting.
"""

import copy
import os
import re
import tomllib

from deskboard import paths

PANELS = ["needs_you", "agents", "today", "can_wait", "github"]
# Colour presets the page knows how to draw. The first is the default look.
THEMES = ["slate", "graphite", "midnight", "ivory"]
# Programs that can run the agent. The first is the default.
RUNNERS = ["copilot", "claude", "pi"]

DEFAULTS = {
    "sources": {
        "claude_sessions": {
            "enabled": True,
            "projects_dir": "~/.claude/projects",
            "scan_window_hours": 24.0,
            "waiting_window_hours": 24.0,
            "done_window_hours": 6.0,
            "stale_running_hours": 2.0,
            "quiet_after_seconds": 180.0,
            "ignore_repos": [],
        },
        "copilot_sessions": {
            "enabled": True,
            "sessions_dir": "~/.copilot/session-state",
            "scan_window_hours": 24.0,
            "waiting_window_hours": 24.0,
            "done_window_hours": 6.0,
            "stale_running_hours": 2.0,
            "quiet_after_seconds": 180.0,
            "ignore_repos": [],
        },
        "github": {
            "enabled": True,
            "refresh_seconds": 300.0,
            "group_failing_above": 2,
        },
        "todo": {
            "enabled": True,
            "path": "",
        },
    },
    "agent": {
        "enabled": False,
        "runner": RUNNERS[0],
        "tools": "mcp__gmail__*,mcp__calendar__*",
        "claude_tools": "",
        "copilot_servers": "WorkIQ",
        "copilot_tools": "",
        "model": "",
        "bin": "",
        "timeout_seconds": 300.0,
        "triage_ttl_hours": 2.0,
        "triage_minutes": 30.0,
        "note_time": "18:00",
    },
    "board": {
        "panels": list(PANELS),
        "theme": THEMES[0],
        "accent": "#D97757",
        "sans_font": "",
        "serif_font": "",
        "refresh_seconds": 20.0,
        "notify": False,
        "notify_after_minutes": 30.0,
    },
    "recall": {
        "window_days": 30.0,
        "limit": 8,
        "index": True,
        "last_touched": True,
    },
    "journal": {
        "enabled": True,
        "git": True,
        "back_after_minutes": 30.0,
    },
    "handoff": {
        "enabled": True,
        "agent": "claude",
        "folders": [],
        "worktree": True,
        "permission_mode": "",
        "terminal": "Terminal",
        "bin": "",
    },
}
# The agent a hand-off starts: one for the whole Mac, never one per item.
HANDOFF_AGENTS = ["claude", "copilot"]
# How a handed-off Claude Code session may be started. The modes that never ask are left out
# on purpose: a hand-off does not get more freedom than the user gives their own sessions.
PERMISSION_MODES = ["", "manual", "plan", "acceptEdits", "auto"]
# The ones the Copilot CLI has a mode for. acceptEdits and auto are Claude Code's own.
COPILOT_PERMISSION_MODES = ["", "manual", "plan"]
# The name of an app, as `open -a` takes it.
APP_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,39}$")

HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
# Local time of day for the end-of-day note, 24-hour.
CLOCK_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
FONT_TYPES = (".ttf", ".otf", ".woff", ".woff2")
FONT_MAX_BYTES = 8 * 1024 * 1024

# How often the shell runs each command: (section, key, lowest, highest). The floors keep a
# typo from making the app spawn collectors back to back or call the model in a loop. The
# ceilings keep the board from freezing: the shell only learns a new interval from a collect.
INTERVALS = (
    ("board", "refresh_seconds", 5.0, 3600.0),
    ("agent", "triage_minutes", 5.0, 1440.0),
)
# Other numbers with a range. A notification is an interruption: the floor keeps one from
# firing the moment an agent asks, and past a day a session has left the Waiting lane anyway.
# An item the user opened stays out of Needs you for a while: long enough to deal with it,
# never so long that it is forgotten.
RANGES = INTERVALS + (
    ("board", "notify_after_minutes", 1.0, 1440.0),
    ("journal", "back_after_minutes", 1.0, 1440.0),
)


def font_file(value, name, warnings):
    """A usable font path with ``~`` expanded, or "" with a warning saying why not."""
    if not value:
        return ""
    path = os.path.expanduser(value)
    if not path.lower().endswith(FONT_TYPES):
        warnings.append("%s must be a .ttf, .otf, .woff or .woff2 file" % name)
    elif not os.path.isfile(path):
        warnings.append("%s: no file at %s" % (name, value))
    elif os.path.getsize(path) > FONT_MAX_BYTES:
        warnings.append("%s is larger than 8 MB" % name)
    else:
        return path
    return ""


def same_kind(value, default):
    """Whether a user value can stand in for a default of this type."""
    if isinstance(default, bool):
        return isinstance(value, bool)
    elif isinstance(default, (int, float)):
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    elif isinstance(default, list):
        return isinstance(value, list) and all(isinstance(v, str) for v in value)
    else:
        return isinstance(value, type(default))


def merge(defaults, overrides, where, warnings):
    out = copy.deepcopy(defaults)
    for key, value in overrides.items():
        name = "%s.%s" % (where, key) if where else key
        if key not in defaults:
            warnings.append("unknown setting %s" % name)
        elif isinstance(defaults[key], dict):
            if isinstance(value, dict):
                out[key] = merge(defaults[key], value, name, warnings)
            else:
                warnings.append("%s must be a table" % name)
        elif not same_kind(value, defaults[key]):
            warnings.append("%s has the wrong type; using the default" % name)
        elif isinstance(defaults[key], float):
            out[key] = float(value)
        else:
            out[key] = value
    return out


def validate(config, warnings):
    """Rules a type check cannot express. Bad values fall back to defaults."""
    board = config["board"]
    panels = [p for p in board["panels"] if p in PANELS]
    for unknown in [p for p in board["panels"] if p not in PANELS]:
        warnings.append("board.panels: no panel named %s" % unknown)
    board["panels"] = list(dict.fromkeys(panels))
    if board["theme"] not in THEMES:
        warnings.append("board.theme: no theme named %s; using %s" % (board["theme"], THEMES[0]))
        board["theme"] = THEMES[0]
    if not HEX_COLOR.match(board["accent"]):
        warnings.append("board.accent must look like #D97757; using the default")
        board["accent"] = DEFAULTS["board"]["accent"]
    for key in ("sans_font", "serif_font"):
        board[key] = font_file(board[key], "board." + key, warnings)
    for section, key in (
        ("claude_sessions", "scan_window_hours"),
        ("claude_sessions", "waiting_window_hours"),
        ("claude_sessions", "done_window_hours"),
        ("claude_sessions", "stale_running_hours"),
        ("claude_sessions", "quiet_after_seconds"),
        ("copilot_sessions", "scan_window_hours"),
        ("copilot_sessions", "waiting_window_hours"),
        ("copilot_sessions", "done_window_hours"),
        ("copilot_sessions", "stale_running_hours"),
        ("copilot_sessions", "quiet_after_seconds"),
        ("github", "refresh_seconds"),
    ):
        if config["sources"][section][key] <= 0:
            warnings.append("sources.%s.%s must be positive" % (section, key))
            config["sources"][section][key] = DEFAULTS["sources"][section][key]
    if config["agent"]["runner"] not in RUNNERS:
        warnings.append(
            "agent.runner must be copilot, claude or pi; using %s" % DEFAULTS["agent"]["runner"]
        )
        config["agent"]["runner"] = DEFAULTS["agent"]["runner"]
    note_time = config["agent"]["note_time"].strip()
    if note_time and not CLOCK_TIME.match(note_time):
        warnings.append(
            "agent.note_time must look like 18:00, or be empty for no note; using %s"
            % DEFAULTS["agent"]["note_time"]
        )
        note_time = DEFAULTS["agent"]["note_time"]
    config["agent"]["note_time"] = note_time
    handoff = config["handoff"]
    if handoff["agent"] not in HANDOFF_AGENTS:
        warnings.append(
            "handoff.agent must be claude or copilot; using %s" % DEFAULTS["handoff"]["agent"]
        )
        handoff["agent"] = DEFAULTS["handoff"]["agent"]
    if handoff["permission_mode"] not in PERMISSION_MODES:
        warnings.append(
            "handoff.permission_mode must be manual, plan, acceptEdits or auto, or empty for "
            "your own Claude Code setting; using that"
        )
        handoff["permission_mode"] = ""
    elif handoff["agent"] == "copilot" and (
        handoff["permission_mode"] not in COPILOT_PERMISSION_MODES
    ):
        warnings.append(
            "handoff.permission_mode = %s is a Claude Code mode; with agent = copilot it must "
            "be manual or plan, or empty for your own Copilot setting; using that"
            % handoff["permission_mode"]
        )
        handoff["permission_mode"] = ""
    if not APP_NAME.match(handoff["terminal"]):
        warnings.append(
            "handoff.terminal must be the name of an app; using %s"
            % DEFAULTS["handoff"]["terminal"]
        )
        handoff["terminal"] = DEFAULTS["handoff"]["terminal"]
    for section, key, lowest, highest in RANGES:
        value = config[section][key]
        clamped = min(max(value, lowest), highest)
        if clamped != value:
            warnings.append(
                "%s.%s must be between %g and %g; using %g"
                % (section, key, lowest, highest, clamped)
            )
            config[section][key] = clamped
    return config


def from_dict(overrides):
    """Defaults with ``overrides`` applied. Returns (config, warnings)."""
    warnings = []
    config = merge(DEFAULTS, overrides, "", warnings)
    return validate(config, warnings), warnings


def load(path=None):
    """Read config.toml. Returns (config, warnings); never raises."""
    path = path or paths.config_path()
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
    except OSError:
        return from_dict({})
    try:
        overrides = tomllib.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        config, warnings = from_dict({})
        warnings.append("config.toml could not be read: %s" % exc)
        return config, warnings
    return from_dict(overrides)
