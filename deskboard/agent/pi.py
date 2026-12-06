"""Run the Pi coding agent once and return what it printed.

Pi is called in print mode with ``--tools``, an allowlist: the agent can use
only the tools named in the user's config, so a read-only setup stays read-only
whatever a mail or a web page tells the model to do.
"""

import glob
import os
import shutil
import subprocess

from deskboard.text import clip

PROMPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts")


class PiError(RuntimeError):
    """Pi is missing, misconfigured, or exited with an error."""


def prompt_path(name):
    return os.path.join(PROMPTS, name + ".md")


def find(settings):
    """The path to the ``pi`` binary, or None."""
    if settings.get("bin"):
        return os.path.expanduser(settings["bin"])
    # The board starts from Finder, where PATH lacks Homebrew and nvm.
    nvm = glob.glob(os.path.expanduser("~/.nvm/versions/node/*/bin"))
    extra = ["/opt/homebrew/bin", "/usr/local/bin"] + sorted(nvm, reverse=True)
    search = os.pathsep.join(extra + [os.environ.get("PATH", "")])
    return shutil.which("pi", path=search)


def command(binary, settings, system_prompt, message):
    """The argument list for one run. Separate from ``run`` so tests can read it."""
    tools = settings["tools"].strip()
    if not tools:
        raise PiError("agent.tools is empty: name the tools the agent may use")
    args = [binary, "--print", "--no-session", "--tools", tools]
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
    env["PATH"] = os.pathsep.join(
        [
            os.path.dirname(binary),
            "/opt/homebrew/bin",
            "/usr/local/bin",
            env.get("PATH", "/usr/bin:/bin"),
        ]
    )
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
