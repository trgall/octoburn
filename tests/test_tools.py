"""The command-line tools in tools/machine that move the head through the touchscreen.

They import a module (cam) that reads an API key file and talks to OctoPrint, so the tests give
them a stand-in for it: a position, a work offset, and a touchscreen that records what it was asked.
"""
import importlib.util
import os
import sys
import types

import pytest

TOOLS = os.path.join(os.path.dirname(__file__), os.pardir, "tools", "machine")


class Machine(object):
    def __init__(self, offset=(0.0, 0.0, 0.0), z_after=330.0):
        self.offset, self.z_after, self.asked, self.checked = offset, z_after, [], 0

    def module(self):
        cam = types.ModuleType("cam")
        cam.TOUCH, cam.OFFSET = "http://touchscreen.test:8080", (0.0, 0.0, 0.0)

        def position():
            cam.OFFSET = self.offset
            return (100.0, 100.0, self.z_after)

        def check_idle():
            self.checked += 1

        def get(url, timeout=20):
            self.asked.append(url)
            return b'{"status": true, "thickness": 1.23}'
        cam.position, cam.check_idle, cam.get = position, check_idle, get
        return cam


@pytest.fixture
def thick(monkeypatch):
    def load(machine):
        monkeypatch.setitem(sys.modules, "cam", machine.module())
        spec = importlib.util.spec_from_file_location("thick_under_test", os.path.join(TOOLS, "thick.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    return load


@pytest.mark.parametrize("offset", [(5.4, 5.7, 0.0), (0.0, 0.0, 37.7), (-0.03, 0.0, 0.0), (0.0, 0.05, 0.0)])
def test_a_thickness_reading_is_refused_while_a_work_origin_is_active(thick, tmp_path, offset):
    # the touchscreen takes work coordinates and the tool's limits are the machine's: with an origin
    # set the head would go somewhere the limits never checked
    machine = Machine(offset=offset)
    out = tmp_path / "readings.csv"
    with pytest.raises(SystemExit, match=r"a work offset is active .*home with G28.*nothing moved"):
        thick(machine).main(["thick.py", str(out), "100,200"])
    assert machine.asked == [] and machine.checked == 1 and not out.exists()


def test_with_no_work_origin_the_reading_is_asked_for_and_kept(thick, tmp_path):
    machine = Machine(offset=(0.0, 0.01, -0.02))             # within what the step counters round to
    out = tmp_path / "readings.csv"
    thick(machine).main(["thick.py", str(out), "100,200", "150.04,60"])
    assert len(machine.asked) == 2 and "request_Laser_Material_Thickness?x=100.0&y=200.0" in machine.asked[0]
    rows = out.read_text().splitlines()
    assert rows[0].startswith("req_x,req_y,thickness_mm") and rows[1].startswith("100.0,200.0,1.23,")
    assert rows[2].startswith("150.0,60.0,1.23,")


def test_a_point_outside_the_limits_is_refused_before_anything_is_asked(thick, tmp_path):
    machine = Machine()
    with pytest.raises(SystemExit, match="outside limits"):
        thick(machine).main(["thick.py", str(tmp_path / "r.csv"), "100,200", "330,50"])
    assert machine.asked == [] and machine.checked == 0
