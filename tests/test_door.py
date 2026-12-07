"""The enclosure door and the routines that move the head by themselves.

The firmware pauses only its own jobs when the door opens. The plugin's routines (the red dot,
the head photo, the bed camera's park, close-ups, calibration photos, the marker search, the
automatic home) send their moves through OctoPrint, so the plugin asks for the door before each
one starts and stops it when the door opens. A printer that reports no door has no enclosure
and is not held back; one that has a door and does not say where it is, is.

The fake machine's `door` is "open", "closed" or None (no enclosure): a bare M1010 reports it.
"""
import os
import time

import pytest

np = pytest.importorskip("numpy")

from helpers import Rig
from test_closeup_plugin import BOX, _dot_photo, ready
from test_plugin import BridgeSender, HeadcamScreen, make_plugin, module  # noqa: F401  (module is a fixture)

MOVES = ("G0", "G1", "G28")


def moves(rig):
    return [c for c in rig.machine.sent if c.split()[0] in MOVES]


def with_red_dot(p, module):
    """A calibrated red dot and a probed bed map, as the red-dot routines need them."""
    from lhp_pkg import redot
    dm = redot.DotModel(10.11, 65707.8, 3.52, 641.0, 0.0, (19.4, -0.4, 0.0), (-0.5209, 0.0141, -0.8535), (100, 180))
    p._save_json(os.path.join(module.CLOSEUP_DIR, module.DOT_MODEL_FILE), dm.to_dict())
    p._map = dict(nodes=[[0.0] * 11 for _ in range(11)], start=[42.0, 34.0], spacing=[27.0, 29.0],
                  base=dict(x=60.0, y=116.0, z=12.8, machine_x=79.0, machine_y=126.0, machine_z=12.8,
                            focus=21.4, machine_focus=21.4),
                  samples=[dict(x=x, y=y) for x in (60.0, 300.0) for y in (80.0, 260.0)])


# Every routine that starts moving the head by itself from one request, as the API calls it.
SELF_MOVING = dict(
    head_photo=dict(),
    closeup=dict(box=BOX, height=0),
    closeup_calib_capture=dict(stage="board", clear=True),
    markers_find=dict(clear=True),
    dot_measure=dict(x=150.0, y=150.0),
    dot_map=dict(x0=60, y0=80, x1=260, y1=240, step=40),
    dot_calibrate=dict(x=150.0, y=150.0, clear=True),
)


@pytest.mark.parametrize("command", sorted(SELF_MOVING))
def test_a_routine_that_moves_the_head_by_itself_does_not_start_with_the_door_open(module, tmp_path, command):
    p, rig, screen = ready(module, tmp_path)
    with_red_dot(p, module)
    rig.machine.door = "open"
    with pytest.raises(ValueError, match="the enclosure door is open, and .* moves the head by itself: shut the door first"):
        getattr(p, "_api_" + command)(SELF_MOVING[command])
    assert moves(rig) == [] and not p._running() and p._moving is None
    assert p._status()["door"]["state"] == "open"


@pytest.mark.parametrize("command", sorted(SELF_MOVING))
def test_nor_when_the_printer_does_not_answer_for_the_door(module, tmp_path, command):
    p, rig, screen = ready(module, tmp_path)
    with_red_dot(p, module)
    real = p._bridge.run

    def silent(commands, timeout=60.0):
        if commands == ["M1010"]:
            raise RuntimeError("the printer did not reach marker 7 in 30 s")
        return real(commands, timeout)
    p._bridge.run = silent
    with pytest.raises(ValueError, match="the enclosure door could not be read .*: not started"):
        getattr(p, "_api_" + command)(SELF_MOVING[command])
    assert moves(rig) == [] and not p._running()


def test_a_door_that_was_reported_and_is_missing_from_the_answer_is_not_no_enclosure(module, tmp_path):
    # this printer has a door (it said so on this connection): an answer without it is a lost line
    p, rig, screen = ready(module, tmp_path)
    p._door = (time.time() - 5.0, "closed")
    rig.machine.door = None
    with pytest.raises(ValueError, match="could not be read .*did not say whether the enclosure door is open"):
        p._api_head_photo({})
    assert moves(rig) == [] and p._door[1] == "closed"       # the old reading stays, and ages
    assert p._door_known() == "closed" and p._door_now() == "closed"


def test_a_printer_with_no_enclosure_is_not_held_back(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    assert rig.machine.door is None
    assert p._api_head_photo({})["ok"]
    assert p._door is None and p._door_known() == "none"
    assert [c["level"] for c in p._ready_checks() if c["key"] == "door"] in (["info"], [])
    assert p._status()["door"] is None


def test_with_the_door_shut_the_routine_runs_and_the_reading_has_an_age(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    rig.machine.door = "closed"
    assert p._api_head_photo({})["ok"]
    door = p._status()["door"]
    assert door["state"] == "closed" and 0 <= door["age_s"] <= 2
    p._door = (time.time() - 3600.0, "closed")
    assert p._status()["door"]["age_s"] >= 3599
    assert p._door_known() is None                          # an hour old: not known where it gates motion
    assert p._door_now() == "closed" and p._door_known() == "closed"     # asked again


def test_the_bed_cameras_park_does_not_start_with_the_door_open(module, tmp_path):
    p, rig, screen = ready(module, tmp_path, closeup_base="usb", bedcam_url="http://cam.test/frame.jpeg")
    p._bedcam_guard = lambda config, need_model=True: None
    p._bedcam_get = lambda url, timeout: (200, b"\xff\xd8bed\xff\xd9")
    p._bedcam_settle_s = 0.0
    rig.machine.door = "open"
    with pytest.raises(ValueError, match="door is open, and the bed camera's photo moves the head by itself"):
        p._api_head_photo({})
    assert moves(rig) == []
    rig.machine.door = "closed"
    assert p._api_head_photo({})["source"] == "usb"


def test_a_reading_from_before_the_printer_connected_is_forgotten(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    p._detect_quietly = lambda: None
    for event in ("Connected", "Disconnected", "Error"):
        p._door, p._door_none = (time.time(), "closed"), None
        p.on_event(event, {})
        assert p._door is None and p._door_none is None and p._door_known() is None, event
        assert p._status()["door"] is None


# -- the door opens while something is moving ------------------------------------------------

class Running(object):
    def __init__(self, mode):
        self.mode, self.phase, self.aborted = mode, "moving", 0

    def is_alive(self):
        return True

    def abort(self):
        self.aborted += 1


@pytest.mark.parametrize("mode", ["job", "here", "calibrate", "rotary", "closeup", "closeup_calib", "markers"])
def test_the_door_opening_stops_whatever_job_is_moving_the_head(module, tmp_path, mode):
    p = make_plugin(module, Rig(), tmp_path)
    p._door = (time.time(), "closed")
    p._job = Running(mode)
    p.gcode_received(None, "laser limit: 255")                # still shut: nothing
    assert p._job.aborted == 0
    p.gcode_received(None, "laser limit: 10")                 # the firmware's word that the door opened
    assert p._job.aborted == 1
    assert any("The enclosure door opened: stopping %s" % p.JOB_NAMES[mode] in line for line in p._log)
    p.gcode_received(None, "Enclosure door: Open")            # said again: not stopped twice
    assert p._job.aborted == 1


def test_the_door_opening_leaves_the_tap_test_alone(module, tmp_path):
    # it moves nothing, and the pin is tapped with a finger: through the open door
    p = make_plugin(module, Rig(), tmp_path)
    p._door = (time.time(), "closed")
    p._job = Running("tap")
    p.gcode_received(None, "laser limit: 10")
    assert p._job.aborted == 0


def measuring(module, tmp_path):
    """A red-dot measurement on the fake machine: real moves, drawn photos."""
    p, rig, screen = ready(module, tmp_path)
    with_red_dot(p, module)
    rig.machine.door = "closed"
    lights = []

    def pair(config, x, y, z):
        p._moving_check()
        lights.append(z)
        col = 10.11 + 65707.8 / (z + 3.52 - 2.7)
        return _dot_photo(col), _dot_photo(col, on=False)
    p._dot_pair = pair
    return p, rig, lights


def test_the_door_opening_during_a_red_dot_measurement_ends_it_before_its_next_move(module, tmp_path):
    p, rig, lights = measuring(module, tmp_path)
    assert p._api_dot_measure(dict(x=150.0, y=150.0))["readings"]        # shut: both readings
    assert len(lights) == 2
    del lights[:], rig.machine.sent[:]
    p._dot_last = None

    def opens(machine, command):
        if command.startswith("G0 X") and not opened:
            opened.append(command)
            p.gcode_received(None, "laser limit: 10")
    opened = []
    rig.machine.hooks.append(opens)
    with pytest.raises(ValueError, match="the red-dot measurement was stopped: the enclosure door opened"):
        p._api_dot_measure(dict(x=150.0, y=150.0))
    assert len([c for c in rig.machine.sent if c.startswith("G0 X")]) == 1      # no move after the one it was in
    assert lights == [] and p._dot_last is None and p._moving is None
    assert any("The red-dot measurement stopped: the enclosure door opened." in line for line in p._log)
    rig.machine.hooks.remove(opens)
    rig.machine.door = "open"
    with pytest.raises(ValueError, match="door is open"):
        p._api_dot_measure(dict(x=150.0, y=150.0))
    rig.machine.door = "closed"
    assert p._api_dot_measure(dict(x=150.0, y=150.0))["readings"]        # shut again: it works again


def test_a_stopped_red_dot_map_makes_no_map_from_the_points_it_had(module, tmp_path):
    p, rig, lights = measuring(module, tmp_path)
    before = dict(p._map)

    def opens(machine, command):
        if command.startswith("G0 X") and len([c for c in machine.sent if c.startswith("G0 X")]) == 3:
            p.gcode_received(None, "Enclosure door: Open")
    rig.machine.hooks.append(opens)
    with pytest.raises(ValueError, match="the red-dot map was stopped: the enclosure door opened"):
        p._api_dot_map(dict(x0=60, y0=80, x1=260, y1=240, step=40))
    assert len(lights) == 3 and p._map == before
    assert not os.path.exists(os.path.join(str(tmp_path), module.MAP_PREVIOUS_FILE))


def test_the_door_opening_during_the_head_photo_keeps_no_photo(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    rig.machine.door = "closed"

    def opens(machine, command):
        if command.startswith("G0 X232"):
            p.gcode_received(None, "laser limit: 10")
    rig.machine.hooks.append(opens)
    with pytest.raises(ValueError, match="the head photo was stopped: the enclosure door opened"):
        p._api_head_photo({})
    assert screen.requests == [] and p._headcam_bytes() is None and p._moving is None


def test_only_one_routine_moves_the_head_at_a_time(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    with p._moving_head("the red-dot map"):
        with pytest.raises(ValueError, match="the red-dot map is still moving the head"):
            p._api_head_photo({})
    assert moves(rig) == [] and p._moving is None
    assert p._api_head_photo({})["ok"]


# -- the automatic home ------------------------------------------------------------------------

def auto_home(module, tmp_path, door):
    from lhp_pkg import grbl_bridge
    rig = Rig()
    rig.machine.rotary = False
    rig.machine.door = door
    p = make_plugin(module, rig, tmp_path)
    p._grbl = grbl_bridge.Bridge(BridgeSender())
    p._settings.values.update(laser_modules="10W = 8.6, 0, 0", flat_bed_z=13.6, auto_home=True)
    p._detect_quietly = lambda: None
    p.on_event("Connected", {})
    return p, rig


def homes(p):
    return [c for c in getattr(p._printer, "sent_commands", []) if c.startswith("G28")]


def detected(p):
    p._api_detect({})
    p._detected["at"] = 0.0


def test_the_automatic_home_does_not_run_while_the_door_was_never_read(module, tmp_path):
    p, rig = auto_home(module, tmp_path, "closed")
    detected(p)
    p._door = p._door_none = None                            # as when the detection's M1010 got no answer
    assert p._auto_home_wait() == "the enclosure door has not been read since the printer connected"
    assert p._auto_home_step() is None and homes(p) == []
    assert any("once it can: the enclosure door has not been read" in c["text"] for c in p._status()["ready"])
    detected(p)                                              # read now: shut
    assert p._door[1] == "closed" and p._auto_home_step() == "connect" and homes(p) == ["G28"]


def test_the_automatic_home_runs_on_a_printer_that_reports_no_enclosure(module, tmp_path):
    p, rig = auto_home(module, tmp_path, None)
    assert p._auto_home_step() is None                       # not detected yet, so not asked yet
    detected(p)
    assert p._door is None and p._door_none is not None
    assert p._auto_home_step() == "connect" and homes(p) == ["G28"]


def test_the_automatic_home_asks_again_when_shut_was_heard_long_ago(module, tmp_path):
    p, rig = auto_home(module, tmp_path, "closed")
    detected(p)
    p._door = (time.time() - 10 * module.DOOR_FRESH_S, "closed")
    rig.machine.door = "open"                                # opened since, and the report was lost
    assert p._auto_home_wait() is None                       # the status reads nothing from the printer
    assert p._auto_home_step() is None and homes(p) == []
    assert p._door[1] == "open" and p._auto_home_wait() == "the enclosure door is open"
    rig.machine.door = "closed"
    p.gcode_received(None, "laser limit: 255")               # shut again
    assert p._auto_home_step() == "connect" and homes(p) == ["G28"]


def test_the_automatic_home_does_not_run_when_the_printer_will_not_say(module, tmp_path):
    p, rig = auto_home(module, tmp_path, "closed")
    detected(p)
    p._door = (time.time() - 10 * module.DOOR_FRESH_S, "closed")
    real = p._bridge.run

    def silent(commands, timeout=60.0):
        if commands == ["M1010"]:
            raise RuntimeError("no answer")
        return real(commands, timeout)
    p._bridge.run = silent
    assert p._auto_home_step() is None and homes(p) == []
