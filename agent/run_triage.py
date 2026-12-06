#!/usr/bin/env python3
"""Run the triage agent once with Pi and write triage.json for the board.

Pi is called in print mode with an allowlist of tools, so it can only use what
pi.env names. Its answer is never trusted as-is: this script pulls the JSON out,
keeps only the fields the board knows, caps their sizes, drops any link that is
not https, and replaces the file atomically. If anything fails, the previous
file is left alone and the reason goes to triage-error.txt.

Exit codes: 0 written, 3 triage is switched off (no pi.env), 1 anything else.
"""
import datetime
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SUPPORT = os.path.join(os.path.expanduser("~"), "Library", "Application Support", "Deskboard")
CONFIG = os.path.join(SUPPORT, "pi.env")
OUTPUT = os.path.join(SUPPORT, "triage.json")
ERROR_LOG = os.path.join(SUPPORT, "triage-error.txt")

SOURCES = {"gmail", "mail", "slack", "teams", "calendar"}
DEFAULT_TIMEOUT = 300


def read_config(path):
    """KEY=value lines. Parsed, never executed, so the file cannot run commands."""
    config = {}
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            config[key.strip()] = value
    return config


def find_pi(config):
    if config.get("PI_BIN"):
        return config["PI_BIN"]
    # The board starts from Finder, where PATH lacks Homebrew and nvm.
    extra = ["/opt/homebrew/bin", "/usr/local/bin"] + sorted(
        glob.glob(os.path.expanduser("~/.nvm/versions/node/*/bin")), reverse=True)
    return shutil.which("pi", path=os.pathsep.join(extra + [os.environ.get("PATH", "")]))


def clip(value, limit):
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def https(value):
    return value if isinstance(value, str) and value.startswith("https://") and len(value) < 2000 else None


def extract_json(text):
    """The model is told to answer with bare JSON; tolerate a code fence or stray prose around it."""
    start = text.find("{")
    while start != -1:
        depth, in_string, escaped = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_string:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_string = False
            elif ch == '"':
                in_string = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        value = json.loads(text[start: i + 1])
                    except ValueError:
                        break
                    if isinstance(value, dict):
                        return value
                    break
        start = text.find("{", start + 1)
    raise ValueError("no JSON object in the agent's answer")


def clean(raw):
    """Keep only what the board renders, in the shapes it expects."""
    out = {"generatedAt": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}

    needs = []
    for item in raw.get("needsYou") or []:
        if not isinstance(item, dict) or not item.get("title"):
            continue
        source = str(item.get("source", "")).lower()
        entry = {"source": source if source in SOURCES else "mail",
                 "title": clip(item["title"], 90), "detail": clip(item.get("detail"), 180)}
        if https(item.get("url")):
            entry["url"] = item["url"]
            entry["action"] = clip(item.get("action") or "Open", 16)
        needs.append(entry)
    out["needsYou"] = needs[:6]

    if isinstance(raw.get("canWait"), list):
        later = []
        for item in raw["canWait"]:
            if isinstance(item, dict) and item.get("title"):
                entry = {"title": clip(item["title"], 80), "when": clip(item.get("when"), 50)}
                if https(item.get("url")):
                    entry["url"] = item["url"]
                later.append(entry)
        out["canWait"] = later[:4]

    today = raw.get("today")
    if isinstance(today, dict):
        cleaned = {"next": []}
        now = today.get("now")
        if isinstance(now, dict) and now.get("title"):
            cleaned["now"] = {"title": clip(now["title"], 60), "note": clip(now.get("note"), 60)}
            if isinstance(now.get("progress"), (int, float)) and not isinstance(now.get("progress"), bool):
                cleaned["now"]["progress"] = max(0.0, min(1.0, float(now["progress"])))
        for item in today.get("next") or []:
            if isinstance(item, dict) and item.get("title"):
                cleaned["next"].append({"time": clip(item.get("time"), 5), "title": clip(item["title"], 60),
                                        "note": clip(item.get("note"), 50), "suggested": item.get("suggested") is True})
        cleaned["next"] = cleaned["next"][:3]
        out["today"] = cleaned

    if raw.get("leftOut"):
        out["leftOut"] = clip(raw["leftOut"], 80)
    if isinstance(raw.get("missing"), list):
        out["missing"] = [clip(m, 20) for m in raw["missing"][:6]]
    return out


def run_pi(pi, config):
    tools = config.get("PI_TOOLS", "").strip()
    if not tools:
        raise RuntimeError("PI_TOOLS is empty in pi.env: name the mail and calendar tools the agent may use")
    command = [pi, "--print", "--no-session", "--tools", tools,
               "--system-prompt", os.path.join(HERE, "system-prompt.md")]
    if config.get("PI_MODEL"):
        command += ["--model", config["PI_MODEL"]]
    now = datetime.datetime.now().astimezone()
    command.append("Run the triage now. The local time is %s (%s)." % (now.strftime("%A %Y-%m-%d %H:%M"), now.tzname()))
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join([os.path.dirname(pi), "/opt/homebrew/bin", "/usr/local/bin", env.get("PATH", "/usr/bin:/bin")])
    timeout = int(config.get("PI_TIMEOUT") or DEFAULT_TIMEOUT)
    # Run from the support folder so no project's .pi resources are picked up.
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, cwd=SUPPORT, env=env, stdin=subprocess.DEVNULL)
    if result.returncode != 0:
        raise RuntimeError("pi exited with %d: %s" % (result.returncode, clip(result.stderr or result.stdout, 400)))
    return result.stdout


def main():
    if not os.path.exists(CONFIG):
        print("Triage is off. To turn it on, copy agent/pi.env.example to %s and fill it in." % CONFIG)
        return 3
    os.makedirs(SUPPORT, exist_ok=True)
    try:
        config = read_config(CONFIG)
        pi = find_pi(config)
        if not pi or not os.path.exists(pi):
            raise RuntimeError("pi was not found. Install it, or set PI_BIN in pi.env")
        triage = clean(extract_json(run_pi(pi, config)))
        fd, tmp = tempfile.mkstemp(dir=SUPPORT, suffix=".tmp")
        with os.fdopen(fd, "w") as f:
            json.dump(triage, f, indent=2)
        os.replace(tmp, OUTPUT)
        if os.path.exists(ERROR_LOG):
            os.remove(ERROR_LOG)
        print("Wrote %s: %d need you, %d can wait." % (OUTPUT, len(triage["needsYou"]), len(triage.get("canWait") or [])))
        return 0
    except Exception as exc:  # the board keeps its last good triage; record why this run failed
        message = "%s  %s: %s" % (datetime.datetime.now().isoformat(timespec="seconds"), type(exc).__name__, clip(exc, 600))
        with open(ERROR_LOG, "w") as f:
            f.write(message + "\n")
        print(message, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
