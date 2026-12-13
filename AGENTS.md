# Repository Guidelines

For coding agents working in this repository. People should read [CONTRIBUTING.md](CONTRIBUTING.md); everything there applies to you too.

## Before writing code

Read [docs/architecture.md](docs/architecture.md) to find the block your change belongs to, and [CONTRIBUTING.md](CONTRIBUTING.md) for the rules. Search open pull requests and issues for overlapping work.

## Rules that are easy to break

- `deskboard/` uses the standard library only. Do not add a dependency.
- `python3 -m deskboard collect` never calls a model and never raises. It runs every 20 seconds.
- Anything a model or remote service returns is validated in Python before the board shows it. Do not pass model output to the page, a shell command or a file path.
- Pi always runs with a `--tools` allowlist, and Claude Code with `--tools ""`, `--restricted` and an `--allowedTools` list of exact names. The Copilot CLI runs with deny rules for `shell`, `write`, `url` and `memory`, every MCP server but the named ones switched off, and no allow rule. Never add a code path that runs any of them without these, and never add write tools to a default.
- The one exception is a hand-off (`deskboard/handoff.py`): the user's own agent, opened in a terminal with the prompt they have just read. Which agent is one setting for the whole Mac, `handoff.agent`: Claude Code, or the Copilot CLI. Do not add a choice per item or a fallback from one agent to the other. It starts only from the Start button of the sheet. Never start one from a timer, a collect, the triage or anything a model returned, never put the prompt or a title on a command line, and never let `handoff.permission_mode` take a mode that skips permission prompts.
- What a hand-off's agent leaves (`journal/results/<item id>/result.md`) is text from outside, like anything a model returns: read it only through `handoff.read_result`, show it only as text, and never let it close an item, start anything or reach a command line. The session is let into that one folder and no other part of the support folder.
- Nothing leaves this Mac until the user has confirmed the exact text. `handoff.post` is the only code that sends anything: a comment on the pull request of an item that shows a result, with the words the sheet showed, on `gh`'s standard input. It runs only from "Post to GitHub" in that sheet. Never post from a timer, a collect, the triage or anything a model returned, never change or cut the words before sending them, never put them on a command line, and never retry a post whose outcome is not known. Do not add a second thing the board sends without the same confirmation.
- Tests do not touch the network, GitHub, Pi or the real home folder.
- Do not read, print or commit anything from `~/.pi/agent/`, and do not put real mail, session text or repository names into tests or docs. Make up fixtures.

## Checks

Run `pre-commit run --files <changed-files>` and `pytest` before opening a pull request. For a change to `app/` or `web/`, run `./build.sh` and look at the result. Under `How it was checked` in the pull request, write what you ran and saw, and list anything you did not run.

## Pull requests

Title: `[Tag] What it does`, with a tag from CONTRIBUTING.md. Fill in the template's Motivation and Modifications. One change per pull request.
