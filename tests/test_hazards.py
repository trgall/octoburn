"""Safety gaps a review of the plugin found, each with the test that fails without its fix."""
import time

import pytest

from helpers import Rig
from test_plugin import make_plugin, module  # noqa: F401  (module is a fixture)


def laser(module, tmp_path):
    """A plugin that has detected the 10W on the head."""
    rig = Rig()
    p = make_plugin(module, rig, tmp_path)
    p._api_detect({})
    assert p._detected["laser"]
    return p, rig


def queued(p, line):
    return p.gcode_queuing(None, "queuing", line, None, line.split()[0][:4])


# -- heating with a laser fitted -------------------------------------------------------------------

@pytest.mark.parametrize("line", ["M109 R200", "M190 R60", "M109 R 200", "M190 S0 R60", "M104S210", "M140 S 60",
                                  "M109 T0 R185.5 ; wait"])
def test_heating_is_refused_with_a_laser_fitted_however_the_target_is_written(module, tmp_path, line):
    p, _ = laser(module, tmp_path)
    assert queued(p, line) == (None,)
    assert "refused \"%s\"" % line in " ".join(p._log)


@pytest.mark.parametrize("line", ["M104 S0", "M140 S0", "M109 R0", "M190 R0", "M109 S0 R0", "M104", "M190 ; R60",
                                  "M140 S0 ; was S60"])
def test_a_heater_off_is_always_fine_with_a_laser_fitted(module, tmp_path, line):
    p, _ = laser(module, tmp_path)
    assert queued(p, line) is None


def test_a_wait_for_temperature_with_r_cancels_the_print_it_came_from(module, tmp_path):
    p, _ = laser(module, tmp_path)
    cancelled = []
    p._printer.cancel_print = lambda: cancelled.append(True)
    p._printer.is_printing = lambda: True
    assert queued(p, "M190 R60") == (None,)
    time.sleep(0.05)
    assert cancelled and "refused \"M190 R60\", and cancelled the print" in " ".join(p._log)


def test_a_3d_print_head_with_thermalrunaway_off_refuses_an_r_target_too(module, tmp_path):
    rig = Rig()
    rig.machine.toolhead = "3DP"
    p = make_plugin(module, rig, tmp_path)
    p._api_detect({})
    p._thermal_state = lambda: "disabled"
    assert queued(p, "M109 R200") == (None,)
    p._thermal_state = lambda: "enabled"
    assert queued(p, "M109 R200") is None


# -- homed means all three axes ----------------------------------------------------------------------

def sent(p, line):
    """What OctoPrint's sent hook tells the plugin once a line has gone out."""
    p.gcode_sent(None, "sent", line, None, line.split()[0].upper(), tags=set())


@pytest.mark.parametrize("line", ["G28 Z", "G28 X Y", "G28 X", "G28 Y Z", "G28 Z0", "g28 x y", "G28 Y ; then X and Z",
                                  "G28XY"])
def test_a_home_of_one_or_two_axes_does_not_make_the_machine_homed(module, tmp_path, line):
    p = make_plugin(module, Rig(), tmp_path)
    p._note_homed_head = lambda *a, **k: None
    sent(p, line)
    assert p._homed is False


@pytest.mark.parametrize("line", ["G28", "G28 X Y Z", "G28 X0 Y0 Z0", "G28 Z Y X", "g28", "G28 ; all axes", " G28 O"])
def test_a_home_of_all_three_axes_makes_the_machine_homed(module, tmp_path, line):
    """A bare G28 is what the plugin's own routines and the automatic home send, "G28 X Y Z" what
    the bridge sends for LightBurn's Home button."""
    p = make_plugin(module, Rig(), tmp_path)
    p._note_homed_head = lambda *a, **k: None
    sent(p, line)
    assert p._homed is True


def test_the_homes_the_plugin_sends_itself_all_count(module, tmp_path):
    from lhp_pkg import grbl_bridge
    from test_plugin import BridgeSender, _auto_home_plugin
    p = _auto_home_plugin(module, tmp_path)
    p._note_homed_head = lambda *a, **k: None
    assert p._auto_home_step() == "connect"
    home = [c for c in p._printer.sent_commands if c.startswith("G28")]
    assert home == ["G28"] and module._g28_homes_all(home[0])              # the automatic home
    sender = BridgeSender()
    bridge = grbl_bridge.Bridge(sender)
    bridge.context = object()                                              # a mode is set
    bridge._refuse_if_locked = lambda: None
    bridge.home()
    homes = [entry[0] for entry in bridge.queue if "G28" in entry[0]]
    assert homes and all(module._g28_homes_all(line) for line in homes)    # LightBurn's Home button
    import inspect
    from lhp_pkg import routine
    assert '"G28", "G90"' in inspect.getsource(routine) and module._g28_homes_all("G28")   # the probe job's home


def test_the_automatic_mode_is_not_set_after_a_home_of_z_alone(module, tmp_path):
    from test_plugin import _auto_home_plugin
    p = _auto_home_plugin(module, tmp_path, on=False)
    p._note_homed_head = lambda *a, **k: None
    p._settings.values.update(auto_mode=True)
    for line in ("G28 Z", "G28 X Y"):
        sent(p, line)
        p._homed_at = 0.0                                                  # the 45 s a home is given are over
        assert p._auto_mode_step() is None and p._grbl.context is None, line
    assert any("once the printer has been homed (G28)" in c["text"] for c in p._status()["ready"])
    sent(p, "G28")
    p._homed_at = 0.0
    p._auto_mode_step()
    assert p._grbl.context is not None and p._grbl.context.mode == "flat"


def test_a_home_of_x_and_y_and_then_one_of_z_is_still_not_a_whole_home(module, tmp_path):
    p = make_plugin(module, Rig(), tmp_path)
    p._note_homed_head = lambda *a, **k: None
    sent(p, "G28 X Y")
    assert p._homed is False
    sent(p, "G28 Z")                                                       # the two halves, one after the other,
    assert p._homed is False                                               # are still not a whole home


def test_a_home_of_any_axis_still_dates_the_height_map_and_makes_the_automatic_mode_wait(module, tmp_path):
    p = make_plugin(module, Rig(), tmp_path)
    p._note_homed_head = lambda *a, **k: None
    before = time.time()
    sent(p, "G28 Z")
    assert p._homed is False and p._homed_at >= before
