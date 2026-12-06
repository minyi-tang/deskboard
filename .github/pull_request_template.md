<!-- Thank you for contributing. Title the pull request `[Tag] What it does`, with a tag from CONTRIBUTING.md (for example `[Sources] Collect Copilot sessions`). Fill in Motivation and Modifications before you mark it Ready for review: the PR description check fails while either is empty. -->

## Motivation

<!-- What problem does this solve, and for whom? -->

## Modifications

<!-- What did you change? Name the block: sources, board, agent, recall, shell, page, config. -->

## Related Issues

<!-- For example "Fixes #12" or "Part of #3". -->

## How it was checked

<!-- The commands you ran and what you saw. For a change to the page or the shell, say what you looked at, with a screenshot if the look changed. List anything you did not run. -->

## Checklist

- [ ] `pre-commit run --all-files` passes.
- [ ] `pytest` passes, and new behaviour has a unit test.
- [ ] If the state object changed: the page, `docs/architecture.md` and the tests changed with it.
- [ ] If a setting was added: it has a default in `deskboard/config.py`, a line in `config.example.toml` and a row in `docs/customization.md`.
- [ ] Anything a model or a remote service returns is validated before the board shows it.
