"""Deskboard: a desktop board that shows what needs you.

Blocks, in the order data flows through them:

- ``deskboard.sources``: read one place each (Claude sessions, GitHub, the
  triage file) and return plain dicts. No source knows about another.
- ``deskboard.board``: rank what the sources returned into one state object.
- ``deskboard.agent``: run the Pi agent for the work that needs judgment.
- ``deskboard.recall``: search past sessions so an item can come with context.
- ``deskboard.config``: the user's settings for all of the above.

See docs/architecture.md.
"""

__version__ = "0.2.0"
