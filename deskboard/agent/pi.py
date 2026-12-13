"""Run the Pi coding agent once and return what it printed.

Pi is called in print mode with ``--tools``, an allowlist: the agent can use
only the tools named in the user's config, so a read-only setup stays read-only
whatever a mail or a web page tells the model to do.
"""

import glob
import os
import shutil
import subprocess
import sys

from deskboard.text import clip

HERE = os.path.dirname(os.path.abspath(__file__))
PROMPTS = os.path.join(HERE, "prompts")
# The one tool Deskboard ships: a read-only search of past sessions (see the file).
RECALL_TOOL = "recall_sessions"
RECALL_EXTENSION = os.path.join(HERE, "extensions", "recall_sessions.mjs")


class PiError(RuntimeError):
    """Pi is missing, misconfigured, or exited with an error."""


def prompt_path(name):
    return os.path.join(PROMPTS, name + ".md")


def with_recall(settings, config_path=None):
    """A copy of the agent settings for a run that may search past sessions.

    It adds the ``recall_sessions`` tool by its exact name to the allowlist, the
    extension that defines it, and what that extension needs to start
    ``python3 -m deskboard recall``. The tool can only search: see the extension.
    """
    out = dict(settings)
    names = [t.strip() for t in settings["tools"].split(",") if t.strip()]
    # Pi does not take plain names next to +name and -name entries.
    relative = bool(names) and all(n[0] in "+-" for n in names)
    name = "+" + RECALL_TOOL if relative else RECALL_TOOL
    # An empty allowlist stays empty, so that ``command`` still refuses to run.
    if names and name not in names:
        out["tools"] = ",".join(names + [name])
    out["extensions"] = [RECALL_EXTENSION]
    out["env"] = {
        "DESKBOARD_PYTHON": sys.executable or "python3",
        "DESKBOARD_ROOT": os.path.dirname(os.path.dirname(HERE)),
        # Empty means the default config.toml, whatever the shell had set.
        "DESKBOARD_CONFIG": os.path.abspath(config_path) if config_path else "",
    }
    return out


def find_binary(name, settings, more=()):
    """The path to a command-line agent, or None. ``agent.bin`` wins when set."""
    if settings.get("bin"):
        return os.path.expanduser(settings["bin"])
    # The board starts from Finder, where PATH lacks Homebrew and nvm.
    nvm = glob.glob(os.path.expanduser("~/.nvm/versions/node/*/bin"))
    extra = ["/opt/homebrew/bin", "/usr/local/bin"] + sorted(nvm, reverse=True)
    extra += [os.path.expanduser(folder) for folder in more]
    search = os.pathsep.join(extra + [os.environ.get("PATH", "")])
    return shutil.which(name, path=search)


def link_folders(binary):
    """The folder of ``binary`` and of each link it points through, the real file's first."""
    folders, path = [], os.path.abspath(binary)
    for _ in range(8):
        folders.append(os.path.dirname(path))
        if not os.path.islink(path):
            break
        path = os.path.normpath(os.path.join(os.path.dirname(path), os.readlink(path)))
    return folders[::-1]


def search_path(binary, current):
    """The PATH for running ``binary``.

    The folders the binary is linked through come first. A runner installed with
    npm is a script that starts ``node``, and often a link from Homebrew's bin
    to nvm's bin to the package: the node in nvm's bin is the one it was
    installed for, and another node earlier on PATH may not even start.
    """
    folders = link_folders(binary) + ["/opt/homebrew/bin", "/usr/local/bin"]
    return os.pathsep.join(dict.fromkeys(folders + [current or "/usr/bin:/bin"]))


def find(settings):
    """The path to the ``pi`` binary, or None."""
    return find_binary("pi", settings)


def command(binary, settings, system_prompt, message):
    """The argument list for one run. Separate from ``run`` so tests can read it."""
    tools = settings["tools"].strip()
    if not tools:
        raise PiError("agent.tools is empty: name the tools the agent may use")
    args = [binary, "--print", "--no-session", "--tools", tools]
    # Set by ``with_recall`` only: config.toml cannot name an extension.
    for path in settings.get("extensions", ()):
        args += ["--extension", path]
    args += ["--system-prompt", system_prompt]
    if settings.get("model"):
        args += ["--model", settings["model"]]
    return args + [message]


def run(settings, system_prompt, message, cwd):
    """Run Pi and return its stdout. Raises PiError on any failure."""
    binary = find(settings)
    if not binary or not os.path.exists(binary):
        raise PiError("pi was not found. Install it, or set agent.bin in config.toml")
    args = command(binary, settings, system_prompt, message)
    env = dict(os.environ)
    env.update(settings.get("env", {}))
    env["PATH"] = search_path(binary, env.get("PATH"))
    try:
        # cwd is the support folder so no project's .pi resources are picked up.
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=settings["timeout_seconds"],
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as exc:
        raise PiError("pi did not finish in %d s" % settings["timeout_seconds"]) from exc
    if result.returncode != 0:
        detail = clip(result.stderr or result.stdout, 400)
        raise PiError("pi exited with %d: %s" % (result.returncode, detail))
    return result.stdout
