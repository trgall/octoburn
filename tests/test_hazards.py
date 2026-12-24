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


# -- the red dot's fixed reading heights against this machine's bed ------------------------------------
#
# The reading heights are machine Z chosen on a bed whose focus is Z22 under a bare hood (10 mm gap):
# at Z100 the module's lowest point is 88 mm above that bed. On a bed whose focus is Z37.7 with an
# air-assist nozzle (2 mm gap) it is 64.3 mm: 4.3 mm over a 60 mm object.

def moved(rig):
    return [c for c in rig.machine.sent if c.split()[0] in ("G0", "G1", "G28")]


def red_dot(module, tmp_path, **settings):
    """The real close-up setup over the fake machine, with a calibrated red dot and a probed map."""
    import os
    pytest.importorskip("numpy")
    from lhp_pkg import redot
    from test_closeup_plugin import ready
    p, rig, _ = ready(module, tmp_path, flat_bed_z=31.95, laser_modules="10W = 5.75, 2.0, -2.5", module_gap=2.0,
                      **settings)
    dm = redot.DotModel(10.11, 65707.8, 3.52, 641.0, 0.0, (19.4, -0.4, 0.0), (-0.5209, 0.0141, -0.8535), (100, 180))
    p._save_json(os.path.join(module.CLOSEUP_DIR, module.DOT_MODEL_FILE), dm.to_dict())
    p._map = dict(nodes=[[0.0] * 11 for _ in range(11)], start=[42.0, 34.0], spacing=[27.0, 29.0],
                  base=dict(x=60.0, y=116.0, z=31.95, machine_x=79.0, machine_y=126.0, machine_z=31.95,
                            focus=37.7, machine_focus=37.7),
                  samples=[dict(x=x, y=y) for x in (60.0, 300.0) for y in (80.0, 260.0)])
    reads = []

    def read(config, ctx, model, dm, target, z, h):
        reads.append(z)
        return dict(h=0.0, dot_b=list(target), px=[600.0, 641.0], head=[target[0] + 40.0, target[1], z],
                    mm_per_px=0.1, mapped=False)
    p._dot_read = read
    rig.machine.sent[:] = []
    return p, rig, reads


TOO_CLOSE = (r"is refused: it goes down to Z100, where the laser module's lowest point would be 64\.3 mm above the bed\. "
             r"That is 4\.3 mm above an object 60 mm tall \(Tallest object\), and the least allowed is 10 mm \(Hood "
             r"clearance\)\. If nothing taller than 54 mm is on the bed, set Tallest object to 54 mm or less")


def test_a_red_dot_measurement_is_refused_before_it_moves_when_the_module_would_pass_too_close(module, tmp_path):
    p, rig, reads = red_dot(module, tmp_path)
    with pytest.raises(ValueError, match="The red-dot measurement " + TOO_CLOSE):
        p._api_dot_measure(dict(x=150.0, y=150.0))
    assert reads == [] and moved(rig) == []


def test_focus_from_the_red_dot_is_refused_the_same_way_and_sets_no_mode(module, tmp_path):
    from lhp_pkg import grbl_bridge
    from test_plugin import BridgeSender
    p, rig, reads = red_dot(module, tmp_path)
    p._grbl = grbl_bridge.Bridge(BridgeSender())
    with pytest.raises(ValueError, match="The red-dot measurement " + TOO_CLOSE):
        p._api_dot_focus(dict(x=150.0, y=150.0))
    assert reads == [] and moved(rig) == [] and p._grbl.context is None


def test_a_red_dot_map_is_refused_before_it_moves_when_the_module_would_pass_too_close(module, tmp_path):
    p, rig, reads = red_dot(module, tmp_path)
    with pytest.raises(ValueError, match="The red-dot map " + TOO_CLOSE):
        p._api_dot_map(dict(x0=136, y0=152, x1=168, y1=232, step=16))
    assert reads == [] and moved(rig) == [] and p._map.get("source") != "red dot"


def test_the_red_dot_routines_run_once_the_tallest_object_setting_leaves_the_clearance(module, tmp_path):
    p, rig, reads = red_dot(module, tmp_path, closeup_max_height=54.0)
    out = p._api_dot_measure(dict(x=150.0, y=150.0))
    assert out["ok"] and reads == [170.0, 100.0]                           # the heights themselves are unchanged
    del reads[:]
    assert p._api_dot_map(dict(x0=136, y0=152, x1=168, y1=232, step=16))["ok"] and set(reads) == {100.0}


def test_a_red_dot_reading_from_higher_up_is_checked_at_the_height_it_really_goes_down_to(module, tmp_path):
    p, rig, reads = red_dot(module, tmp_path)
    # from Z110 there is no second, lower reading (it would be less than 15 mm lower): 74.3 mm over the bed
    assert p._api_dot_measure(dict(x=150.0, y=150.0, z=110.0))["ok"] and reads == [110.0]
    del reads[:]
    assert p._api_dot_map(dict(x0=136, y0=152, x1=168, y1=232, step=16, z=110.0))["ok"] and set(reads) == {110.0}
    del reads[:]
    with pytest.raises(ValueError, match="The red-dot measurement " + TOO_CLOSE):
        p._api_dot_measure(dict(x=150.0, y=150.0, z=116.0))                # Z116 first, then down to Z100: that is checked
    assert reads == []


def test_the_red_dot_calibration_is_checked_over_flat_paper_as_its_tick_box_says(module, tmp_path):
    from test_closeup_plugin import _calib_reads, _dot_map_plugin
    p = _dot_map_plugin(module, tmp_path)
    config, model, ctx = p._closeup_setup()
    ctx.update(hood_touch_z=35.7)                                          # focus Z37.7, a 2 mm gap
    p._dot_read = _calib_reads(0.1)
    assert p._api_dot_calibrate(dict(x=100.0, y=115.0, clear=True))["ok"]  # 64.3 mm over paper at its lowest, Z100
    ctx.update(hood_touch_z=93.0)                                          # a bed whose surface the module meets at Z93
    reads = []
    p._dot_read = lambda *a, **k: reads.append(a)
    with pytest.raises(ValueError, match=r"The red-dot calibration is refused: it goes down to Z100, where the laser "
                                         r"module's lowest point would be 7\.0 mm above the bed \(it meets the surface "
                                         r"at Z93\.0: the focus height less the Module gap\)\. The least allowed is "
                                         r"10 mm \(Hood clearance\)"):
        p._api_dot_calibrate(dict(x=100.0, y=115.0, clear=True))
    assert reads == []


def test_with_something_fitted_on_the_bed_the_red_dot_clearance_is_measured_from_its_top(module, tmp_path):
    p = make_plugin(module, Rig(), tmp_path)
    bare = dict(hood_touch_z=35.7, max_height=54.0, min_clearance=10.0)
    fitted = dict(bare, hood_touch_z=35.7 + 8.5, platform=8.5)
    assert p._dot_clearance(bare, 100.0, "The red-dot map") == pytest.approx(10.3)
    assert p._dot_clearance(fitted, 108.5, "The red-dot map") == pytest.approx(10.3)   # read from that much higher
    with pytest.raises(ValueError, match=r"55\.8 mm above what is on the bed\. That is 1\.8 mm above an object 54 mm tall"):
        p._dot_clearance(fitted, 100.0, "The red-dot map")
    with pytest.raises(ValueError, match=r"That is 6\.0 mm BELOW the top of an object 70\.3 mm tall"):
        p._dot_clearance(dict(bare, max_height=70.3), 100.0, "The red-dot map")


# -- fail closed: a print with a laser height map loaded, and the mesh guard's own failures ------------

def map_loaded(module, tmp_path):
    rig = Rig()
    p = make_plugin(module, rig, tmp_path)
    p._map = module.heightmap.build([dict(x=150.0, y=150.0, z=10.0), dict(x=180.0, y=150.0, z=11.0),
                                     dict(x=150.0, y=180.0, z=10.5)], (0.0, 0.0))
    p._api_map_load({})
    assert p._mesh is not None
    return p, rig


def test_a_print_with_a_laser_map_loaded_is_cancelled_when_the_head_cannot_be_read(module, tmp_path):
    p, rig = map_loaded(module, tmp_path)
    real = rig.machine.execute
    rig.machine.execute = lambda command: ["ok"] if command == "M1006" else real(command)   # no toolhead line
    p._check_mesh_before_print()
    assert p._printer.cancelled == 1 and p._mesh is not None
    said = p._status()["mesh"]["warning"]
    assert said.startswith("Print cancelled: a laser height map is still loaded in the printer, and which head is "
                           "fitted could not be read (the printer did not say which toolhead is fitted (M1006))")
    assert said in p._log[-1]
    assert [m for m in p._plugin_manager.sent if m.get("type") == "failed" and m.get("mode") == "mesh"][-1]["message"] == said
    assert p._printer.holds[-1] is False                                   # the job hold is released again


def test_a_print_with_a_laser_map_loaded_is_cancelled_when_asking_for_the_head_fails(module, tmp_path):
    p, rig = map_loaded(module, tmp_path)

    def dead(lines, timeout=0, *a, **k):
        raise RuntimeError("the printer did not answer in 30 s")
    p._bridge = type("Dead", (object,), dict(run=staticmethod(dead)))()
    p._check_mesh_before_print()
    assert p._printer.cancelled == 1
    assert "which head is fitted could not be read (the printer did not answer in 30 s)" in p._status()["mesh"]["warning"]


def test_a_print_with_a_laser_map_loaded_is_cancelled_when_the_printers_mesh_cannot_be_read(module, tmp_path, monkeypatch):
    p, rig = map_loaded(module, tmp_path)
    rig.machine.toolhead = "3DP"

    def unread(bridge, backup):
        raise RuntimeError("no mesh in the M420 V answer")
    monkeypatch.setattr(module.meshload, "matches", unread)
    p._check_mesh_before_print()
    assert p._printer.cancelled == 1 and p._mesh is not None
    assert "the printer's mesh could not be read to see whether it is the print mesh again (no mesh in the M420 V answer)" \
        in p._status()["mesh"]["warning"]


def test_a_laser_job_with_its_map_loaded_still_goes_ahead(module, tmp_path):
    p, rig = map_loaded(module, tmp_path)
    p._check_mesh_before_print()
    assert not getattr(p._printer, "cancelled", 0) and p._status()["mesh"]["warning"] is None


def broken_guard(module, tmp_path, monkeypatch, where="_bed_judge", **settings):
    """A print head on a levelled bed, and a guard whose own code raises."""
    from test_bedmesh_plugin import make
    p, machine = make(module, tmp_path, **settings)

    def fault(self, *args, **kwargs):
        raise KeyError("grid")
    if where:
        monkeypatch.setattr(type(p), where, fault)
    return p, machine


def bed_notes(p):
    return [m for m in p._plugin_manager.sent if m.get("type") == "bed_mesh"]


def test_the_mesh_guard_failing_in_hold_mode_cancels_the_print_and_says_so(module, tmp_path, monkeypatch):
    from test_bedmesh_plugin import start_print
    p, machine = broken_guard(module, tmp_path, monkeypatch)
    assert p._bed_modes()[0] == "hold"
    start_print(p)
    assert p._printer.cancelled == 1 and p._printer.held == 0
    note = bed_notes(p)[-1]
    assert note["level"] == "error" and note["title"] == "Print cancelled: the bed mesh could not be checked"
    assert "The bed mesh guard failed before it could check the mesh (KeyError: 'grid')" in note["message"]
    assert "The print was cancelled before its first move" in note["message"] and "Print anyway" in note["message"]
    assert any("Print cancelled: the bed mesh could not be checked" in line for line in p._log)
    assert p._status()["printing"]["guard"]["last"]["action"] == "held"


def test_the_mesh_guard_failing_in_warn_mode_warns_and_the_print_goes_on(module, tmp_path, monkeypatch):
    from test_bedmesh_plugin import start_print
    p, machine = broken_guard(module, tmp_path, monkeypatch, mesh_guard="warn")
    start_print(p)
    assert p._printer.cancelled == 0 and p._printer.held == 0
    note = bed_notes(p)[-1]
    assert note["level"] == "notice" and note["title"] == "Bed mesh warning"
    assert "The bed mesh guard failed before it could check the mesh (KeyError: 'grid')" in note["message"]
    assert "The mesh was not checked and the print goes on" in note["message"]


def test_print_anyway_still_lets_a_print_through_a_guard_that_fails(module, tmp_path, monkeypatch):
    from test_bedmesh_plugin import start_print
    p, machine = broken_guard(module, tmp_path, monkeypatch)
    p._api_mesh_allow({})
    start_print(p)
    assert p._printer.cancelled == 0 and bed_notes(p)[-1]["title"] == "Bed mesh warning"


def test_the_mesh_guard_failing_after_the_prints_home_cancels_it_in_hold_mode(module, tmp_path, monkeypatch):
    from test_bedmesh_plugin import start_print, wait_for_guard
    p, machine = broken_guard(module, tmp_path, monkeypatch, where=None)
    start_print(p)                                                         # the start's check passes
    assert p._printer.cancelled == 0

    def fault(self, *args, **kwargs):
        raise KeyError("levelling")
    monkeypatch.setattr(type(p), "_bed_judge", fault)
    p.gcode_sent(None, "sent", "G28", None, "G28", tags={"source:file"})   # the job's own home
    wait_for_guard(timeout=10.0)
    assert p._printer.cancelled == 1 and p._printer.held == 0
    assert "The print was cancelled straight after its home" in bed_notes(p)[-1]["message"]


def test_a_mesh_guard_that_cannot_even_start_cancels_the_print_in_hold_mode_once(module, tmp_path, monkeypatch):
    from test_bedmesh_plugin import start_print
    p, machine = broken_guard(module, tmp_path, monkeypatch, where="_bed_take_hold")
    start_print(p)                                                         # the hook, then the event: said once
    assert p._printer.cancelled == 1
    assert len(bed_notes(p)) == 1 and bed_notes(p)[0]["title"] == "Print cancelled: the bed mesh could not be checked"
    p.on_event("PrintCancelled", {})
    start_print(p)                                                         # started again straight away: cancelled again
    assert p._printer.cancelled == 2 and len(bed_notes(p)) == 2
    p, machine = broken_guard(module, tmp_path / "warn", monkeypatch, where="_bed_take_hold", mesh_guard="warn")
    start_print(p)
    assert p._printer.cancelled == 0 and bed_notes(p)[-1]["title"] == "Bed mesh warning"


# -- say what happened: log lines and messages ---------------------------------------------------------

def test_the_log_says_the_mode_is_withdrawn_wherever_the_bridge_is_disarmed(module, tmp_path):
    p, rig = flat(module, tmp_path)
    p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context is not None
    p._bridge_disarm("a close-up started")
    assert p._grbl.context is None
    assert p._log[-1].endswith("LightBurn bridge disarmed and the mode withdrawn: a close-up started.")
    lines = len(p._log)
    p._bridge_disarm("a close-up started")                                 # no mode: nothing withdrawn, nothing said
    assert len(p._log) == lines


def test_the_settle_move_before_a_close_up_with_a_map_loaded_is_logged(module, tmp_path):
    p, rig = flat(module, tmp_path)
    p._mesh_loaded = lambda: True
    p._head_over_map = lambda: False
    p._work_offset = lambda: (0.0, 0.0, 0.0)
    config = p._checked_loose()
    ctx = dict(current=(12.0, 340.0, 150.0))
    rig.machine.sent[:] = []
    assert p._closeup_settle(config, ctx) is True
    up = max(config["headcam_z"], 200.0)
    assert any(line.endswith("A height map is loaded in the printer and the head (X12.0 Y340.0) is outside its area: "
                             "moving the head up to Z%.1f and over the bed to X%.1f Y%.1f first."
                             % (up, config["headcam_x"], config["headcam_y"])) for line in p._log)
    assert "G0 Z%.1f F1500" % up in rig.machine.sent                       # the move itself is as before
    lines = len(p._log)
    p._head_over_map = lambda: True                                        # over the map already: no move, no line
    assert p._closeup_settle(config, ctx) is False and len(p._log) == lines


def test_the_lock_out_after_lightburns_camera_macro_is_logged_at_its_start_and_its_end(module, tmp_path):
    p, rig = flat(module, tmp_path)
    during = []

    def recompose(tiles, own_lock=False):
        during.append((p._grbl.locked is not None, list(p._log)))
    p._closeup_tiles = [dict()]
    p._closeup_recompose = recompose
    p._recompose_quietly()
    locked, log_then = during[0]
    assert locked and "LightBurn's moves are refused until that is done" in log_then[-1]
    assert p._log[-1].endswith("The close-up image is rebuilt: LightBurn's moves are accepted again.")
    assert p._grbl.locked is None

    def broken(tiles, own_lock=False):
        raise ValueError("no camera model")
    p._closeup_recompose = broken
    p._recompose_quietly()
    assert p._log[-1].endswith("The close-up image was not rebuilt (no camera model): LightBurn's moves are accepted again.")
    assert p._grbl.locked is None


def test_a_red_dot_map_that_adds_an_obstacle_by_itself_says_so_and_names_clear_obstacles(module, tmp_path):
    from test_closeup_plugin import _dot_map_plugin
    p = _dot_map_plugin(module, tmp_path)
    said = []
    p._log_line = said.append
    p._dot_read = lambda config, ctx, model, dm, target, z, h: dict(
        h=16.0 + 0.25 * (target[1] - 150.0), dot_b=list(target), px=[600.0, 641.0], head=[0, 0, z])
    p._api_dot_map(dict(x0=136, y0=152, x1=168, y1=232, step=16))
    assert len(p._obstacles()) == 1
    line = [text for text in said if "added that obstacle by itself" in text]
    assert len(line) == 1 and "press Clear obstacles (Camera tab)" in line[0] and "Module gap 10 mm" in line[0]
    assert said.index(line[0]) == [i for i, text in enumerate(said) if text.startswith("Obstacle:")][0] + 1


def test_the_automatic_flat_mode_says_which_material_thickness_it_used_again(module, tmp_path):
    p, rig = flat(module, tmp_path, flat_focus_height=3.0)
    p._homed = True
    p._api_detect({})
    assert p._auto_mode_step() is not None
    assert p._grbl.context.focus_z == pytest.approx(22.2 + 3.0)
    line = [text for text in p._log if "Mode set automatically" in text][-1]
    assert "(no rotary; the material thickness last used, 3 mm, is used again: check it before you burn): flat: focus " \
        "Z25.200" in line


def session(written):
    from lhp_pkg import grbl_bridge as gb

    class Backend(object):
        def status_report(self):
            return "<Idle|MPos:0.000,0.000,0.000|FS:0,0>"

        def jog_cancel(self, wait=True):
            return False
    return gb, gb.GrblSession(Backend(), written.append)


def test_lightburn_is_told_once_per_connection_that_its_override_sliders_are_ignored():
    written = []
    gb, s = session(written)
    s.receive(b"?")
    assert len(written) == 1
    s.receive(b"\x91")                                                     # feed override +10 %
    assert written[1:] == ["[MSG:%s]\r\n" % gb.OVERRIDES_IGNORED] and "ignored" in gb.OVERRIDES_IGNORED
    s.receive(b"\x92\x99\x9a\x9b\x95\x96\x97\x90\x9d")                     # more of them: feed, power, rapid
    assert len(written) == 2
    written2 = []
    gb, again = session(written2)                                          # the next connection is told again
    again.receive(b"\x9a")
    assert written2 == ["[MSG:%s]\r\n" % gb.OVERRIDES_IGNORED]


def test_other_real_time_bytes_bring_no_override_message():
    written = []
    gb, s = session(written)
    s.receive(b"\x85\x84\x9e\xa0\xa1\x80\xff")                             # jog cancel, door, spindle stop, coolant
    assert written == []
    s.receive(b"G90\n")                                                    # (a first whole line: the connection speaks GRBL)
    s.receive(b"G0 X1\x91 Y1")                                             # an override in the middle of a line
    assert s.buf == b"G0 X1 Y1" and len(written) == 1                      # leaves the line whole


# -- the "homed with the probe" note, without a probe board ----------------------------------------------

def homed_head_threads(p):
    started = []
    p._note_homed_head = lambda *a, **k: started.append(1)
    return started


@pytest.mark.parametrize("address", ["", "   ", None])
def test_with_no_probe_board_address_a_home_is_not_followed_by_the_homed_head_note(module, tmp_path, address):
    import threading
    p = make_plugin(module, Rig(), tmp_path)
    p._settings.values["esp_url"] = address
    started = homed_head_threads(p)
    p._homed_head = "laser"
    sent(p, "G28")
    for thread in threading.enumerate():
        if thread.name == "laserheightprobe-homed-head":
            thread.join(5.0)
    assert started == [] and p._homed is True
    assert p._homed_head is None                                           # an old note is still forgotten
    assert not any("Homed with the" in line for line in p._log)


def test_with_a_probe_board_address_the_homed_head_note_is_still_made(module, tmp_path):
    import threading
    p = make_plugin(module, Rig(), tmp_path)
    assert p._settings.values["esp_url"]
    started = homed_head_threads(p)
    sent(p, "G28")
    for thread in threading.enumerate():
        if thread.name == "laserheightprobe-homed-head":
            thread.join(5.0)
    assert started == [1]
