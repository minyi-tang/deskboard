"""Pick the program that runs the agent: Copilot, Claude Code or Pi.

Every capability (triage, brief, mail search, the note's wording) calls ``run``
here, so ``agent.runner`` in config.toml decides for all of them at once.
"""

from deskboard.agent import claude_code, copilot_cli, pi


def run(settings, system_prompt, message, cwd):
    """Run the configured agent once and return its answer. Raises pi.PiError."""
    module = {"claude": claude_code, "copilot": copilot_cli}.get(settings["runner"], pi)
    return module.run(settings, system_prompt, message, cwd)
