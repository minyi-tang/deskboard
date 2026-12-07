# Contributing

Thank you for helping. This page is the whole process: set up, make a change, open a pull request.

Before you start on anything larger than a small fix, look at [ROADMAP.md](ROADMAP.md) and the open issues, and comment on the issue you want to take so two people do not build the same thing. [docs/architecture.md](docs/architecture.md) says which block a change belongs to.

## Set up

```bash
python3 -m venv .venv
```

```bash
.venv/bin/pip install -e ".[dev]"
```

```bash
.venv/bin/pre-commit install
```

Python 3.11 or newer. The package itself has no dependencies; `dev` adds pytest and pre-commit.

## Checks

Run both before you open a pull request. CI runs the same two and both must pass. A change to the page or the state object also needs the [page tests](#page-tests).

```bash
.venv/bin/pre-commit run --all-files
```

```bash
.venv/bin/pytest
```

`pre-commit` runs isort, ruff, black and a few file checks. If the first pass rewrites files, run it once more. To check only what you changed, use `pre-commit run --files <changed-files>`.

For a change to `app/` or `web/`, also build and look at the result: `./build.sh`, open the app, and say in the pull request what you looked at.

### Page tests

`tests/page/` draws `web/index.html` in a headless browser and checks what reached the DOM: every panel the state asks for has something in it, markup in a title is shown as text, links go only where the state said, and nothing throws. It also measures the layout, see [below](#layout-check). Run them for any change to `web/` or to the state object. They need Playwright and a browser, which plain `pytest` does not, so set them up once:

```bash
.venv/bin/pip install -e ".[page]"
```

```bash
.venv/bin/playwright install webkit chromium
```

```bash
.venv/bin/pytest tests/page
```

That runs in Chromium. WebKit is the engine the app draws with; CI runs both, and so can you:

```bash
DESKBOARD_PAGE_BROWSER=webkit .venv/bin/pytest tests/page
```

Without Playwright or the browser, the browser tests are skipped (plain `pytest` says so) and only the checks on the scenarios run. Set `DESKBOARD_PAGE_TESTS=1`, as CI does, to make a missing browser a failure instead.

The states come from `tests/page/states.py`, which runs the real pipeline over made-up session logs, a made-up GitHub answer and a made-up triage, so they cannot drift from what the page is really given. A new panel, a new empty state or a new field the page shows gets a scenario there; `tests/page/test_states.py` lists the situations the scenarios must cover. Assert what the page must do, not its wording or layout.

#### Layout check

`tests/page/test_layout.py` draws every scenario in every theme at four window sizes, from 1280 by 720 to 2560 by 1440, and measures where things landed. It fails, naming the panel and the size, when:

- the header or a panel leaves the window, covers another panel, or stops short of the bottom of the board;
- anything inside a panel is cut off by it.

A panel may shorten what it shows in two ways only, and the page has to say so itself: an ellipsis or a line clamp on a line of text, or whole rows left out and counted (`2 more`). So a list that can outgrow its panel hides the rows that do not fit, as `fitRows` and `fitTodos` in the page do, and never lets the panel clip them.

The check compares boxes, not pictures. Fonts differ between a Mac and the Linux machines CI runs on, so a stored picture would fail without anything being wrong; a box that leaves its panel is wrong with any font. To look at the boards yourself, name a folder for the pictures:

```bash
DESKBOARD_PAGE_SHOTS=shots .venv/bin/pytest tests/page/test_layout.py
```

That saves every theme at 1440 by 900, the default theme at the other sizes, and any board that failed with a red outline around what is wrong (`...-FAILED.png`). CI saves the same pictures as the `page-screenshots-webkit` and `page-screenshots-chromium` artifacts of the Page Test run, on success and on failure, so a reviewer of a change to the page can open them.

## Code

- **Tests come with the change.** New behaviour has a unit test; a bug fix has a test that failed before it. A change to the page has a page test. Tests never touch the network, GitHub, Pi or the real home folder: use `tmp_path`, the `support` and `projects` fixtures in `tests/conftest.py`, and a fake runner or fetcher.
- **Pass `now` in.** Functions that depend on the time take it as a parameter, so tests are exact.
- **Standard library only** in `deskboard/`. The Mac app ships the package as plain files and runs it with whatever `python3` is installed. If you need a dependency, open an issue first.
- **Sources do not raise.** A source that cannot read its data returns an error marker and the board keeps drawing.
- **Validate what you did not write.** Anything from a model or a remote service is cleaned in Python before the board shows it: known fields only, capped lengths, `https` links only. See "Safety rules" in the architecture guide.
- **Settings have three homes.** A new setting gets a default in `deskboard/config.py`, a line in `config.example.toml` and a row in `docs/customization.md`. A test keeps the first two equal.
- **The state object is a contract.** If you change it, change the page, the table in `docs/architecture.md`, `tests/test_board.py` and the scenarios in `tests/page/` in the same pull request.
- **Comments say why.** Keep them for what the code cannot say: the reason for a threshold, a rule that must hold.
- **English** for code, comments, UI text, issues and pull requests.

## Pull requests

Branch from `main`; never commit to `main` directly (a pre-commit hook refuses). Keep one pull request to one change.

**Title:** one or more tags in brackets, then what the change does, in the imperative.

```
[Sources] Collect Copilot sessions
[Fix][Board] Count a draft pull request once
[Docs] Explain the Gmail read-only scopes
```

| Tag | Use it for |
|---|---|
| `[Sources]` | `deskboard/sources/` |
| `[Board]` | Ranking, the state object, the page |
| `[Agent]` | `deskboard/agent/`, prompts, Pi |
| `[Recall]` | Session search |
| `[Shell]` | `app/`, `build.sh` |
| `[Config]` | Settings and customization |
| `[Docs]` | Documentation only |
| `[CI]` | Workflows, pre-commit, tooling |
| `[Test]` | Tests only |
| `[Fix]` | A bug fix; combine with the area, `[Fix][Agent]` |
| `[Refactor]` | No behaviour change |

**Description:** use the template. `Motivation` and `Modifications` must hold real text; the PR description check fails otherwise. Under `How it was checked`, write the commands you actually ran and what you actually saw, and list what you did not run.

**Review:** open as a draft while you work; the description check and reviewers skip drafts. Mark it Ready for review when the checks pass. A maintainer merges with a squash, so the pull request title becomes the commit message.

## CI

| Workflow | Runs on | What it checks |
|---|---|---|
| Lint | every pull request | `pre-commit run --all-files` |
| Unit Test | every pull request | `pytest` on Python 3.11 and 3.13 |
| Page Test | every pull request | `pytest tests/page` in headless WebKit and Chromium |
| Mac CI | pull requests that touch `app/`, `web/`, `deskboard/` or `build.sh` | The app builds and its bundled collector runs |
| PR description | every non-draft pull request | Title tag, Motivation, Modifications |

## Issues

Use the templates. Before pasting output from the board or from `python3 -m deskboard collect`, remove anything private: mail subjects, repository names, session titles.

Labels: `bug`, `enhancement`, `documentation`, `good first issue`, `help wanted`, `refactor`, and one area label (`area: sources`, `area: board`, `area: agent`, `area: recall`, `area: shell`, `area: infra`). Roadmap items carry `roadmap` and a milestone.

## Security

If you find a way for mail content, a session log or a model's answer to make the board run something, open a link that is not `https`, or act on an account, do not open a public issue. Report it through GitHub's private vulnerability reporting on this repository.
