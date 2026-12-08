# coding=utf-8
"""Which build of this fork is installed.

The original project's version is a fixed 0.1.0, so an installed copy of the fork could not be
told from it, or one fork build from the next. BUILD is the day the build was cut and a counter
within that day. It is a plain string in a file of its own because the plugin is installed from a
GitHub archive zip, which carries no git history to work a version out from.

`python tools/bump_build.py` writes the next value here and the matching version into
pyproject.toml ("0.1.0+fork.<date>.<n>", which is what OctoPrint's plugin list shows). The page
shows BUILD at the bottom of the OctoBurn tab and the status carries it as `build`.
tests/test_build.py checks the format and that the two files agree. CONTRIBUTING.md says when to
bump.
"""

BUILD = "2026.12.07.5"
