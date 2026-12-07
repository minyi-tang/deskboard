import sys

# Checked before anything is imported: the package needs tomllib, so on an older Python the
# import itself fails and ``doctor`` could never say why.
if sys.version_info < (3, 11):
    sys.exit(
        "fix   Python  %d.%d is too old; install Python 3.11 or newer, e.g. brew install python"
        % sys.version_info[:2]
    )

from deskboard.cli import main  # noqa: E402

sys.exit(main())
