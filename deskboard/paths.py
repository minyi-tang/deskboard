"""Where Deskboard keeps its files."""

import os


def support_dir():
    """The folder for config, caches and the triage file.

    DESKBOARD_HOME overrides it, which is how the tests stay out of the real one.
    """
    override = os.environ.get("DESKBOARD_HOME")
    if override:
        return override
    home = os.path.expanduser("~")
    return os.path.join(home, "Library", "Application Support", "Deskboard")


def config_path():
    return os.path.join(support_dir(), "config.toml")
