"""The agent block: everything that needs a model goes through Pi.

- ``pi``: find the Pi binary and run it once, with an allowlist of tools.
- ``triage``: the scheduled read of mail and calendar that fills the board.
- ``brief``: on demand, the background for one item, from past sessions and mail.

Nothing a model returns reaches the board without passing ``triage.clean``.
See docs/agent.md.
"""
