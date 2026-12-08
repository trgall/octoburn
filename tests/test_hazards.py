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


# -- the Z ceiling when the printer reports none -------------------------------------------------------

def no_z_limit(rig):
    """A firmware whose M211 answer names no Z limit."""
    reply = "echo:Soft endstops: On  Min:  X0.00 Y0.00   Max:  X320.00 Y350.00"
    real = rig.machine.execute
    rig.machine.execute = lambda command: [reply, "ok"] if command == "M211" else real(command)


def flat(module, tmp_path, **settings):
    from lhp_pkg import grbl_bridge
    from test_plugin import BridgeSender
    rig = Rig()
    rig.machine.rotary = False
    p = make_plugin(module, rig, tmp_path)
    p._grbl = grbl_bridge.Bridge(BridgeSender())
    p._settings.values.update(laser_modules="10W = 8.6, 0, 0", flat_bed_z=13.6)
    p._settings.values.update(settings)
    return p, rig


def test_a_focus_above_the_recorded_travel_is_refused_when_the_printer_reports_no_z_limit(module, tmp_path):
    # the bed at Z200 with 130 mm fitted: a focus of Z338.6, under 400 and above the recorded Z330
    p, rig = flat(module, tmp_path, flat_bed_z=200.0, platform_height=130.0, frame_y_max=350.0, frame_z_max=330.0)
    no_z_limit(rig)
    with pytest.raises(ValueError, match=r"focus would be Z338\.6 .*outside the Z travel \(above Z0, up to Z330\)"):
        p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context is None
    p._settings.values["platform_height"] = 120.0                          # Z328.6: inside the recorded travel
    p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context.focus_z == pytest.approx(328.6)


def test_a_mode_is_refused_in_plain_words_when_the_top_of_z_is_known_from_nowhere(module, tmp_path):
    p, rig = flat(module, tmp_path)
    no_z_limit(rig)
    with pytest.raises(ValueError, match="the top of the machine's Z travel is not known: the printer's answer to M211 "
                                         "names no Z limit, and OctoBurn has none on record"):
        p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context is None and p._frame_recorded() is None
    p._homed = True
    p._api_detect({})
    assert p._auto_mode_step() is None and "Z travel is not known" in p._auto_why   # nor by itself


def test_the_top_of_z_is_the_live_reading_then_this_connections_then_the_recorded_one_and_never_400(module, tmp_path):
    p, rig = flat(module, tmp_path)
    assert p._z_top(334.0) == 334.0
    with pytest.raises(ValueError, match="Z travel is not known"):
        p._z_top(None)
    p._settings.values.update(frame_y_max=350.0, frame_z_max=330.0)
    assert p._z_top(None) == 330.0
    p._limits_seen = ((0.0, 0.0), (320.0, 335.0), 315.0)                   # read earlier on this connection
    assert p._z_top(None) == 315.0
    p._limits_seen = ((0.0, 0.0), (320.0, 350.0), None)
    assert p._z_top(None) == 330.0


def test_a_red_dot_reading_height_above_the_recorded_travel_is_refused_when_the_printer_reports_no_z_limit(module, tmp_path):
    p, _ = flat(module, tmp_path, frame_y_max=350.0, frame_z_max=330.0)
    ctx = dict(z_max=None)
    assert p._dot_z(dict(z=320), ctx, 170.0) == 320.0
    with pytest.raises(ValueError, match="the reading height z"):
        p._dot_z(dict(z=380), ctx, 170.0)                                  # under 400, above the machine
    p._settings.values.update(frame_y_max=None, frame_z_max=None)
    with pytest.raises(ValueError, match="Z travel is not known"):
        p._dot_z(dict(z=120), ctx, 170.0)


# -- the obstacle threshold with a small module gap ----------------------------------------------------

def test_the_obstacle_margin_is_two_millimetres_or_half_the_module_gap_when_that_is_less(module):
    margin = module._obstacle_margin
    assert margin(10.0) == 2.0 and margin(4.0) == 2.0 and margin(30.0) == 2.0
    assert margin(2.0) == 1.0 and margin(1.0) == 0.5 and margin(0.0) == 0.0
    assert all(gap - margin(gap) > 0 for gap in (0.1, 0.5, 1.0, 2.0, 3.0, 10.0))   # the threshold is above the work


def test_with_a_two_millimetre_gap_an_object_lower_than_the_burn_surface_plus_one_is_no_obstacle(module, tmp_path):
    p = make_plugin(module, Rig(), tmp_path)
    p._log_line = lambda text: None
    p._bed_focus = lambda config, module=None: (21.4, "")
    p._api_obstacle_add(dict(box=[0, 0, 20, 20], height=0.8))              # a sheet of card beside the work
    assert p._active_obstacles(dict(module_gap=2.0), 21.4) == []
    p._api_obstacle_add(dict(box=[40, 40, 60, 60], height=1.5))            # this the nozzle would not clear by 1 mm
    assert [ob["top"] for ob in p._active_obstacles(dict(module_gap=2.0), 21.4)] == [1.5]
    assert p._active_obstacles(dict(module_gap=10.0), 21.4) == []          # the bare hood clears both


def test_a_red_dot_map_of_flat_paper_adds_no_obstacle_with_a_two_millimetre_gap(module, tmp_path):
    from test_closeup_plugin import _dot_map_plugin
    p = _dot_map_plugin(module, tmp_path)
    config, model, ctx = p._closeup_setup()
    p._closeup_setup = lambda need_model=True, own_lock=False: (dict(config, module_gap=2.0), model, ctx)
    # paper on the bed, read to the red dot's accuracy: a few tenths of a millimetre up and down
    p._dot_read = lambda config, ctx, model, dm, target, z, h: dict(
        h=0.3 + 0.004 * (target[1] - 150.0), dot_b=list(target), px=[600.0, 641.0], head=[0, 0, z])
    p._api_dot_map(dict(x0=136, y0=152, x1=168, y1=232, step=16))
    assert p._obstacles() == []
    # an object 1.5 mm tall is one: the module's lowest point passes 2 mm above the bed's focus
    p._dot_read = lambda config, ctx, model, dm, target, z, h: dict(
        h=1.5, dot_b=list(target), px=[600.0, 641.0], head=[0, 0, z])
    p._api_dot_map(dict(x0=136, y0=152, x1=168, y1=232, step=16))
    assert len(p._obstacles()) == 1 and p._obstacles()[0]["source"] == "red dot"
