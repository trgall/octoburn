# coding=utf-8
"""The fork's build identity: _build.py, the version in pyproject.toml, tools/bump_build.py, and
where the page and the status show it."""
import datetime
import importlib.util
import os
import re
import shutil

import pytest

from lhp_pkg import _build
from test_plugin import module  # noqa: F401  (a fixture)

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir)
# PEP 440: a public version and an optional local part of letters and digits separated by dots
PEP_440 = re.compile(r"^\d+(\.\d+)*((a|b|rc)\d+)?(\.post\d+)?(\.dev\d+)?(\+[a-z0-9]+(\.[a-z0-9]+)*)?$")


def project_version(root=ROOT):
    with open(os.path.join(root, "pyproject.toml")) as handle:
        found = re.findall(r'^version = "([^"]+)"$', handle.read(), re.M)
    assert len(found) == 1
    return found[0]


@pytest.fixture
def bumper():
    spec = importlib.util.spec_from_file_location("bump_build", os.path.join(ROOT, "tools", "bump_build.py"))
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


def copy_of_the_project(tmp_path):
    os.makedirs(str(tmp_path / "octoprint_laserheightprobe"))
    shutil.copy(os.path.join(ROOT, "pyproject.toml"), str(tmp_path / "pyproject.toml"))
    shutil.copy(os.path.join(ROOT, "octoprint_laserheightprobe", "_build.py"),
                str(tmp_path / "octoprint_laserheightprobe" / "_build.py"))
    return str(tmp_path)


def test_the_build_is_a_real_date_and_a_counter_from_one():
    match = re.match(r"^(\d{4})\.(\d{2})\.(\d{2})\.([1-9]\d*)$", _build.BUILD)
    assert match is not None, _build.BUILD
    year, month, day = (int(part) for part in match.groups()[:3])
    assert datetime.date(year, month, day) >= datetime.date(2026, 12, 7)


def test_the_package_version_is_the_originals_with_the_build_as_a_valid_local_part():
    version = project_version()
    year, month, day, n = _build.BUILD.split(".")
    assert version == "0.1.0+fork.%s%s%s.%s" % (year, month, day, n)        # the two files agree
    assert PEP_440.match(version), version
    try:
        from packaging.version import Version
    except ImportError:
        return
    parsed = Version(version)
    assert parsed.public == "0.1.0" and parsed.local == "fork.%s%s%s.%s" % (year, month, day, n)
    assert parsed > Version("0.1.0")                                         # newer than the original's to pip


def test_a_bump_counts_up_within_a_day_and_starts_at_one_on_a_new_day(bumper, tmp_path):
    root = copy_of_the_project(tmp_path)
    year, month, day, n = (int(part) for part in _build.BUILD.split("."))
    same_day, next_day = datetime.date(year, month, day), datetime.date(year, month, day) + datetime.timedelta(days=1)
    assert bumper.bump(root, same_day) == "%04d.%02d.%02d.%d" % (year, month, day, n + 1)
    assert bumper.bump(root, same_day) == "%04d.%02d.%02d.%d" % (year, month, day, n + 2)
    new = bumper.bump(root, next_day)
    assert new == next_day.strftime("%Y.%m.%d") + ".1"
    assert bumper.read(root)[:2] == (new, "0.1.0")
    assert project_version(root) == "0.1.0+fork.%s.1" % next_day.strftime("%Y%m%d")
    with open(os.path.join(root, "octoprint_laserheightprobe", "_build.py")) as handle:
        text = handle.read()
    assert 'BUILD = "%s"\n' % new in text and text.count("BUILD = ") == 1
    # a clock that went backwards never gives a build that sorts before the last one
    assert bumper.bump(root, same_day) == next_day.strftime("%Y.%m.%d") + ".2"


def test_a_bump_changes_only_the_two_lines(bumper, tmp_path):
    root = copy_of_the_project(tmp_path)
    before = dict((name, open(os.path.join(root, name)).read().splitlines())
                  for name in ("pyproject.toml", os.path.join("octoprint_laserheightprobe", "_build.py")))
    bumper.bump(root, datetime.date(2031, 1, 2))
    for name, lines in before.items():
        after = open(os.path.join(root, name)).read().splitlines()
        changed = [(old, new) for old, new in zip(lines, after) if old != new]
        assert len(after) == len(lines) and len(changed) == 1, name
    assert project_version(root) == "0.1.0+fork.20310102.1"


def test_a_bump_refuses_files_it_does_not_recognise_and_writes_nothing(bumper, tmp_path):
    root = copy_of_the_project(tmp_path)
    path = os.path.join(root, "octoprint_laserheightprobe", "_build.py")
    with open(path, "w") as handle:
        handle.write('BUILD = "tomorrow"\n')
    with pytest.raises(ValueError, match="BUILD"):
        bumper.bump(root, datetime.date(2031, 1, 2))
    assert project_version(root) == project_version()
    assert bumper.main(["--show"]) == 0                                      # the real files are fine


def test_the_tab_shows_the_build_at_its_foot_and_the_status_carries_it(module, tmp_path):
    from filament_fakes import FilamentRig
    p = FilamentRig(module, tmp_path).plugin
    assert p._status_light()["build"] == p._status()["build"] == _build.BUILD     # the polled status and the full one
    assert p.get_template_vars() == dict(build=_build.BUILD)
    with open(os.path.join(ROOT, "octoprint_laserheightprobe", "templates", "laserheightprobe_tab.jinja2")) as handle:
        tab = handle.read()
    line = "OctoBurn fork build {{ plugin_laserheightprobe_build }}"         # OctoPrint prefixes the variable
    assert tab.count(line) == 1 and tab.rstrip().endswith("</div>")
    assert tab.index(line) > tab.index("laserheightprobe_log")              # below the log: the foot of the tab
