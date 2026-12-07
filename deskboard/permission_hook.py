"""The opt-in Claude Code hook that records permission prompts.

A session stopped at a permission prompt looks, in its log, like one running a
long command. Claude Code runs ``PermissionRequest`` hooks when it is about to
show the prompt, so a hook can note it: ``record`` writes one small file per
session into the support folder, and the Claude sessions source reads it.

Installing the hook edits the user's Claude Code settings, so it only ever
happens when they run ``python3 -m deskboard hook install`` themselves, and
``hook remove`` takes it out again. Only our own entry is touched.
"""

import json
import os
import shlex
import sys
import tempfile
import time

from deskboard.sources.claude_sessions import PROMPT_FILE_ID, PROMPTS_DIR, prompt_path

EVENT = "PermissionRequest"
# How ``install`` and ``remove`` recognise our entry among the user's hooks.
SIGNATURE = "-m deskboard hook record"
# A hook that hangs would hold up the prompt it is recording.
TIMEOUT_SECONDS = 5
# Prompt files of sessions that ended are swept once they are this old.
KEEP_SECONDS = 7 * 24 * 3600
MAX_INPUT_BYTES = 1_000_000


class HookError(Exception):
    """The settings file cannot be changed safely. The message is for the user."""


def settings_path():
    """Claude Code's user settings file. CLAUDE_CONFIG_DIR moves it, as it does for Claude Code."""
    root = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return os.path.join(root, "settings.json")


def command():
    """The shell command Claude Code runs. It names this copy of the package."""
    package_parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return "PYTHONPATH=%s %s %s" % (
        shlex.quote(package_parent),
        shlex.quote(sys.executable or "python3"),
        SIGNATURE,
    )


def write_atomic(path, text):
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".deskboard-")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load_settings(path):
    """The settings as a dict. A file we cannot understand is never rewritten."""
    try:
        with open(path) as f:
            text = f.read()
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise HookError("Cannot read %s: %s" % (path, exc))
    try:
        settings = json.loads(text) if text.strip() else {}
    except ValueError:
        raise HookError("%s is not valid JSON; fix it first, nothing was changed." % path)
    if not isinstance(settings, dict) or not isinstance(settings.get("hooks", {}), dict):
        raise HookError("%s does not look like Claude Code settings; nothing was changed." % path)
    if not isinstance(settings.get("hooks", {}).get(EVENT, []), list):
        raise HookError("hooks.%s in %s is not a list; nothing was changed." % (EVENT, path))
    return settings


def is_ours(handler):
    return isinstance(handler, dict) and SIGNATURE in str(handler.get("command", ""))


def without_ours(settings):
    """Drop our handler, and whatever that leaves empty. Returns True if it was there."""
    hooks = settings.get("hooks", {})
    found, groups = False, []
    for group in hooks.get(EVENT, []):
        handlers = group.get("hooks") if isinstance(group, dict) else None
        if not isinstance(handlers, list) or not any(is_ours(h) for h in handlers):
            groups.append(group)
            continue
        found = True
        rest = [h for h in handlers if not is_ours(h)]
        if rest:
            groups.append(dict(group, hooks=rest))
    if found:
        if groups:
            hooks[EVENT] = groups
        else:
            del hooks[EVENT]
        if not hooks:
            del settings["hooks"]
    return found


def save_settings(path, settings):
    # A settings file kept in a dotfiles folder is a link; write through it.
    write_atomic(os.path.realpath(path), json.dumps(settings, indent=2) + "\n")


def install(path):
    """Add the hook to the settings file at ``path``. Running it twice changes nothing more."""
    settings = load_settings(path)
    without_ours(settings)
    handler = {"type": "command", "command": command(), "timeout": TIMEOUT_SECONDS}
    settings.setdefault("hooks", {}).setdefault(EVENT, []).append({"hooks": [handler]})
    save_settings(path, settings)


def remove(path, support):
    """Take the hook out again and delete what it recorded. Returns True if it was installed."""
    settings = load_settings(path)
    found = without_ours(settings)
    if found:
        save_settings(path, settings)
    folder = os.path.join(support, PROMPTS_DIR)
    for name in listdir(folder):
        if name.endswith(".json"):
            unlink(os.path.join(folder, name))
    try:
        os.rmdir(folder)
    except OSError:
        pass
    return found


def installed(path):
    try:
        settings = load_settings(path)
    except HookError:
        return False
    groups = settings.get("hooks", {}).get(EVENT, [])
    return any(
        is_ours(h)
        for g in groups
        if isinstance(g, dict) and isinstance(g.get("hooks"), list)
        for h in g["hooks"]
    )


def listdir(folder):
    try:
        return os.listdir(folder)
    except OSError:
        return []


def unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def sweep(folder, now, keep):
    for name in listdir(folder):
        path = os.path.join(folder, name)
        if path == keep:
            continue
        try:
            old = now - os.path.getmtime(path) > KEEP_SECONDS
        except OSError:
            continue
        if old and name.endswith(".json"):
            unlink(path)


def record(payload, now, support):
    """Note one permission prompt. ``payload`` is the hook's input, already parsed.

    Only the session and the tool's name are kept: the tool's input can hold
    anything, and the support folder is no place for it.
    """
    if not isinstance(payload, dict) or payload.get("hook_event_name") != EVENT:
        return False
    session_id, tool = payload.get("session_id"), payload.get("tool_name")
    if not isinstance(session_id, str) or not PROMPT_FILE_ID.fullmatch(session_id):
        return False
    if not isinstance(tool, str) or not tool:
        return False
    path = prompt_path(support, session_id)
    write_atomic(path, json.dumps({"at": now, "tool": tool[:200]}))
    sweep(os.path.dirname(path), now, keep=path)
    return True


def run_record(stdin, support):
    """The hook itself. Claude Code reads a hook's output as a decision about
    the prompt and shows its errors to the user, so this prints nothing and
    always succeeds: a prompt we failed to record just shows as running."""
    try:
        record(json.loads(stdin.read(MAX_INPUT_BYTES)), time.time(), support)
    except Exception:
        pass
    return 0
