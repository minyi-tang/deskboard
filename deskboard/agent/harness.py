"""Pick the program that runs the agent: Pi or Claude Code.

Every capability (triage, brief, mail search, the note's wording) calls ``run``
here, so ``agent.runner`` in config.toml decides for all of them at once.
"""

from deskboard.agent import claude_code, pi


def run(settings, system_prompt, message, cwd):
    """Run the configured agent once and return its answer. Raises pi.PiError."""
    module = claude_code if settings["runner"] == "claude" else pi
    return module.run(settings, system_prompt, message, cwd)
