#!/usr/bin/env python3
# coding=utf-8
"""Give the fork its next build number.

    python tools/bump_build.py            # today's date; the counter goes up within one day
    python tools/bump_build.py --show     # print the current build and change nothing

Writes BUILD = "YYYY.MM.DD.N" into octoprint_laserheightprobe/_build.py and the matching
version = "<base>+fork.YYYYMMDD.N" into pyproject.toml (a PEP 440 local version: <base> stays the
original project's). Both files are read and checked before either is written. Commit them with
the change they mark.
"""
import argparse
import datetime
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD_FILE = os.path.join("octoprint_laserheightprobe", "_build.py")
PROJECT_FILE = "pyproject.toml"
BUILD_RE = re.compile(r'^BUILD = "(\d{4})\.(\d{2})\.(\d{2})\.(\d+)"$', re.M)
VERSION_RE = re.compile(r'^version = "(\d+(?:\.\d+)*)(?:\+fork\.\d{8}\.\d+)?"$', re.M)


def next_build(current, today):
    """The build after `current` ("YYYY.MM.DD.N") cut on `today` (a date): N + 1 on the same day,
    else 1. A build dated after `today` (a clock set wrong) is counted on from, not gone back from."""
    year, month, day, n = (int(part) for part in current.split("."))
    last = datetime.date(year, month, day)
    if today <= last:
        return "%04d.%02d.%02d.%d" % (last.year, last.month, last.day, n + 1)
    return "%04d.%02d.%02d.1" % (today.year, today.month, today.day)


def version_for(base, build):
    year, month, day, n = build.split(".")
    return "%s+fork.%s%s%s.%s" % (base, year, month, day, n)


def read(root):
    """(build, base version, the two files' text). ValueError when either file is not as expected."""
    with open(os.path.join(root, BUILD_FILE)) as handle:
        build_text = handle.read()
    with open(os.path.join(root, PROJECT_FILE)) as handle:
        project_text = handle.read()
    build, version = BUILD_RE.findall(build_text), VERSION_RE.findall(project_text)
    if len(build) != 1:
        raise ValueError("%s has no single line BUILD = \"YYYY.MM.DD.N\"" % BUILD_FILE)
    if len(version) != 1:
        raise ValueError("%s has no single line version = \"X.Y.Z\" or \"X.Y.Z+fork.YYYYMMDD.N\"" % PROJECT_FILE)
    return ".".join(build[0]), version[0], build_text, project_text


def bump(root=ROOT, today=None):
    """Write the next build into both files and return it."""
    current, base, build_text, project_text = read(root)
    new = next_build(current, today or datetime.date.today())
    build_text = BUILD_RE.sub('BUILD = "%s"' % new, build_text)
    project_text = VERSION_RE.sub('version = "%s"' % version_for(base, new), project_text)
    for name, text in ((BUILD_FILE, build_text), (PROJECT_FILE, project_text)):
        with open(os.path.join(root, name), "w") as handle:
            handle.write(text)
    return new


def main(argv=None):
    parser = argparse.ArgumentParser(description="Give the fork its next build number.")
    parser.add_argument("--show", action="store_true", help="print the current build and change nothing")
    args = parser.parse_args(argv)
    try:
        if args.show:
            current, base, _, _ = read(ROOT)
            print("%s (%s)" % (current, version_for(base, current)))
        else:
            print(bump())
    except (OSError, ValueError) as exception:
        print("bump_build: %s" % exception, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
