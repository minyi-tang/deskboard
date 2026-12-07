"""Launch at login, as a per-user LaunchAgent.

The app is built locally and signed ad hoc, so the login item is a plain file:
``~/Library/LaunchAgents/local.deskboard.login.plist``. macOS reads that folder
when the user logs in and runs ``open`` on the app the file names. Turning it on
writes the file and turning it off removes it. Nothing is loaded into launchd
by hand, so neither starts or stops the app that is running now.

The file is only ever written on request: launch at login is off until the user
turns it on from the menu or with ``python3 -m deskboard login-item on``.
"""

import os
import plistlib

LABEL = "local.deskboard.login"


class LoginItemError(Exception):
    """The login item could not be changed; the message says why."""


def plist_path(agents_dir):
    return os.path.join(agents_dir, LABEL + ".plist")


def bundled_app():
    """The .app this package runs from, or "" when it runs from a checkout."""
    resources = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    contents = os.path.dirname(resources)
    app = os.path.dirname(contents)
    inside = os.path.basename(resources) == "Resources" and os.path.basename(contents) == "Contents"
    return app if inside and app.endswith(".app") else ""


def resolve_app(app):
    """The absolute path of a real app bundle, or LoginItemError."""
    app = app or bundled_app()
    if not app:
        raise LoginItemError(
            "Not running from Deskboard.app; name it with --app /path/to/Deskboard.app"
        )
    app = os.path.abspath(os.path.expanduser(app))
    if not app.endswith(".app") or not os.path.isfile(os.path.join(app, "Contents", "Info.plist")):
        raise LoginItemError("No app at %s" % app)
    return app


def agent(app):
    """The LaunchAgent that opens ``app`` once when the user logs in."""
    return {
        "Label": LABEL,
        # `open` starts the app the way Finder does and does nothing if it is already running.
        "ProgramArguments": ["/usr/bin/open", "-g", app],
        "RunAtLoad": True,
        # Only in a graphical login, not over ssh.
        "LimitLoadToSessionType": "Aqua",
    }


def installed_app(agents_dir):
    """The app the login item opens, or "" when there is no usable login item."""
    try:
        with open(plist_path(agents_dir), "rb") as handle:
            data = plistlib.load(handle)
    except Exception:  # plistlib raises several unrelated types on a damaged file
        return ""
    args = data.get("ProgramArguments") if isinstance(data, dict) else None
    if isinstance(args, list) and args and isinstance(args[-1], str):
        return args[-1]
    return ""


def status(agents_dir, app=""):
    """ "off", "on", or "elsewhere" when the login item opens a different copy than ``app``."""
    target = installed_app(agents_dir)
    if not target:
        return "off"
    if app and os.path.realpath(target) != os.path.realpath(app):
        return "elsewhere"
    return "on"


def enable(agents_dir, app):
    """Write the login item for ``app``, replacing one that points anywhere else."""
    app = resolve_app(app)
    path = plist_path(agents_dir)
    partial = path + ".partial"
    try:
        os.makedirs(agents_dir, exist_ok=True)
        with open(partial, "wb") as handle:
            plistlib.dump(agent(app), handle)
        os.replace(partial, path)
    except OSError as exc:
        raise LoginItemError("Could not write %s: %s" % (path, exc)) from exc
    return path


def disable(agents_dir):
    """Remove the login item. True if there was one."""
    path = plist_path(agents_dir)
    try:
        os.remove(path)
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise LoginItemError("Could not remove %s: %s" % (path, exc)) from exc
    return True
