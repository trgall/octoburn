# coding=utf-8
"""Flat mode follows one stored bed slope: the plugin's record, commands, checks and measurement.

The slope is two numbers and the place where the focus is known to be right (the anchor). It is
measured with the red dot (no laser), kept as a candidate until the owner uses it, and followed
only while "Follow the bed slope" is on. What matters most: with nothing stored nothing changes;
with the switch on and no usable slope Flat mode is refused, never set flat in silence; the
lowest and highest focus over the work area are checked before a mode is set; and the slope of a
job that is running is never changed.

The machine is the fake Snapmaker (travel X0..320, Y0..350, Z up to 330) with the 10W fitted:
bed height 13.6, focus offset 8.6 (the bed's focus is Z22.2), beam offset (2, 0), module gap 10.
"""
import json
import os

import pytest

from helpers import Rig
from test_closeup_plugin import _dot_map_plugin
from test_plugin import BridgeSender, make_plugin, module  # noqa: F401  (module is a fixture)
from lhp_pkg import bedplane
from lhp_pkg import grbl_bridge as gb

COMMANDS = ("bed_plane_measure", "bed_plane_use", "bed_plane_discard", "bed_plane_follow", "bed_plane_set",
            "bed_plane_anchor")
SLOPE = dict(ax=-0.25, ay=0.25, anchor=[160.0, 170.0], confirm=True)       # per 100 mm; machine X162 Y170
AREA = dict(x0=40, y0=60, x1=240, y1=300, clear=True)


def flat(module, tmp_path, read=True, **values):
    rig = Rig()
    rig.machine.rotary = False
    p = make_plugin(module, rig, tmp_path)
    p._grbl = gb.Bridge(BridgeSender())
    p._settings.values.update(laser_modules="10W = 8.6, 0, 0", flat_bed_z=13.6)
    p._settings.values.update(values)
    if read:
        p._limits_read()                                       # what a detection at the connect reads (M211)
    return p, rig


def following(module, tmp_path, slope=SLOPE, **values):
    p, rig = flat(module, tmp_path, **values)
    p._api_bed_plane_set(dict(slope))
    p._api_bed_plane_follow(dict(on=True, confirm=True))
    return p, rig


def on_slope(x, y, focus=22.2):
    """The focus at machine X, Y for SLOPE."""
    return focus - 0.0025 * (x - 162.0) + 0.0025 * (y - 170.0)


def stored_file(tmp_path):
    with open(os.path.join(str(tmp_path), "bed_plane.json")) as handle:
        return json.load(handle)


def write_file(p, module, **parts):
    p._save_json(module.BED_PLANE_FILE, parts)


# -- nothing stored, nothing changed -------------------------------------------------------------------

def test_with_nothing_stored_flat_mode_is_what_it_was(module, tmp_path):
    p, rig = flat(module, tmp_path)
    out = p._api_bridge_mode(dict(mode="flat", height=0))
    ctx = p._grbl.context
    assert ctx.plane is None and ctx.emitter().plane is None and ctx.slope is None
    assert "bed slope" not in out["describe"] and p._bridge_status()["slope"] is None
    assert not any(c["key"] == "slope" for c in p._ready_checks())
    status = p._status()["bed_plane"]
    assert status["follow"] is False and status["stored"] is None and status["candidate"] is None
    assert status["usable"] is False and status["why"] == "No bed slope is stored: measure the bed slope first (Calibrate tab, Bed slope)."
    assert not os.path.exists(os.path.join(str(tmp_path), "bed_plane.json"))      # reading the status writes nothing
    assert "bed_plane" not in p._status_light()                # a file is read for it: not with every poll


def test_a_stored_slope_is_not_followed_until_the_switch_is_on(module, tmp_path):
    p, rig = flat(module, tmp_path)
    p._api_bed_plane_set(dict(SLOPE))
    out = p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context.plane is None and "bed slope" not in out["describe"]
    assert module.config_module.DEFAULTS["bed_plane_follow"] is False
    assert "bed_plane_follow" in module.config_module.BOOLEANS and "Bed slope card" in module.config_module.INTERNAL["bed_plane_follow"]


def test_follow_cannot_be_switched_on_with_nothing_stored(module, tmp_path):
    p, rig = flat(module, tmp_path)
    with pytest.raises(ValueError, match="not switched on: no bed slope is stored: measure the bed slope first"):
        p._api_bed_plane_follow(dict(on=True, confirm=True))
    assert p._settings.values["bed_plane_follow"] is False
    for wrong in (None, "true", 1):
        with pytest.raises(ValueError, match='"Follow the bed slope" must be true or false'):
            p._api_bed_plane_follow(dict(on=wrong, confirm=True))
    assert p._api_bed_plane_follow(dict(on=False))["follow"] is False           # off needs no slope and no confirmation


def test_the_settings_dialog_cannot_switch_following_on(module, tmp_path):
    p, rig = flat(module, tmp_path)
    p.on_settings_save(dict(bed_plane_follow=True, bridge_arm_minutes=20))
    assert p._settings.values["bed_plane_follow"] is False and p._settings.values["bridge_arm_minutes"] == 20


# -- the commands: who may run them, and what must be confirmed ---------------------------------------

def test_the_commands_need_the_permission_that_moves_the_head_and_a_confirmation(module, tmp_path, monkeypatch):
    from test_routes import allow, status
    p, rig = flat(module, tmp_path)
    for name in COMMANDS:
        assert p.COMMAND_PERMISSIONS[name] == "PROBE" and callable(getattr(p, "_api_" + name)), name
    body, code = p.on_api_command("bed_plane_set", dict(SLOPE, confirm=False))
    assert code == 400 and "has to be confirmed" in body["error"] and not os.path.exists(os.path.join(str(tmp_path), "bed_plane.json"))
    assert p.on_api_command("bed_plane_set", dict(SLOPE))["bed_plane"]["stored"]["text"] == "-0.25 / +0.25 mm per 100 mm"
    body, code = p.on_api_command("bed_plane_follow", dict(on=True))
    assert code == 400 and "the head's height changes during every Flat job (-0.25 / +0.25 mm per 100 mm, 1.7 mm across " \
        "the work area), so it has to be confirmed" in body["error"]
    assert p._settings.values["bed_plane_follow"] is False
    body, code = p.on_api_command("bed_plane_use", dict(confirm=True))
    assert code == 400 and "there is no measured bed slope to use" in body["error"]
    body, code = p.on_api_command("bed_plane_measure", dict(AREA, clear=False))
    assert code == 400 and 'tick "A flat sheet covers the area and nothing else is on the bed"' in body["error"]
    allow(module, monkeypatch, probe=False)
    for name in COMMANDS:
        assert status(p.on_api_command, name, dict(SLOPE, on=True, x=100.0, y=100.0, **AREA)) == 403, name
    assert p._settings.values["bed_plane_follow"] is False and rig.machine.sent.count("G28") == 0
    assert not [c for c in rig.machine.sent if c.split()[0] in ("G0", "G1", "M3", "M4")]


def test_a_typed_slope_is_range_checked_and_needs_the_place_where_the_focus_is_right(module, tmp_path):
    p, rig = flat(module, tmp_path)
    for bad, said in ((dict(SLOPE, ax=0.6), r"ax \(the slope in X\) is 0.6: it must be from -0.5 to 0.5 mm per 100 mm"),
                      (dict(SLOPE, ay=-0.51), r"ay \(the slope in Y\) is -0.51: it must be from -0.5 to 0.5 mm per 100 mm"),
                      (dict(SLOPE, ax=None), r"ax \(the slope in X\)"),
                      (dict(SLOPE, ay="nan"), r"ay \(the slope in Y\)"),
                      (dict(SLOPE, anchor=[160.0]), "anchor"),
                      (dict(SLOPE, anchor="160,170"), "anchor"),
                      (dict(SLOPE, anchor=[160.0, 400.0]), r"outside the work area \(X-2 to X318, Y0 to Y350\)"),
                      (dict(SLOPE, anchor=[-400.0, 400.0]), r"outside the work area"),
                      (dict(SLOPE, anchor=None), "say where the focus is right: anchor"),
                      (dict(SLOPE, confirm="yes"), "has to be confirmed")):
        with pytest.raises(ValueError, match=said):
            p._api_bed_plane_set(bad)
    assert not os.path.exists(os.path.join(str(tmp_path), "bed_plane.json"))
    out = p._api_bed_plane_set(dict(SLOPE, ax=0.5, ay=-0.5))["bed_plane"]["stored"]
    assert (out["x"], out["y"], out["anchor"], out["anchor_source"], out["source"]) == (
        0.5, -0.5, [160.0, 170.0], "given with the slope", "typed")
    saved = stored_file(tmp_path)
    assert saved["stored"]["ax"] == 0.005 and saved["stored"]["frame"] == [350.0, 330.0]     # mm per mm, and the travel it was stored in
    assert saved["anchor"]["at"] == [162.0, 170.0] and saved["anchor"]["frame"] == [350.0, 330.0]   # machine X, Y
    # the place stays on record: the next slope may leave it out
    assert p._api_bed_plane_set(dict(ax=-0.25, ay=0.25, confirm=True))["bed_plane"]["stored"]["anchor"] == [160.0, 170.0]


# -- the mode ----------------------------------------------------------------------------------------

def test_flat_mode_follows_the_stored_slope_and_says_so(module, tmp_path):
    p, rig = following(module, tmp_path)
    out = p._api_bridge_mode(dict(mode="flat", height=0))
    ctx = p._grbl.context
    assert ctx.plane == (-0.0025, 0.0025, 162.0, 170.0) and ctx.focus_z == pytest.approx(22.2)
    assert p._grbl.emitter.plane == ctx.plane
    low, high = on_slope(320.0, 0.0), on_slope(0.0, 350.0)
    assert ("following the bed slope: -0.25 / +0.25 mm per 100 mm, 1.7 mm across the work area (Z%.2f to Z%.2f), focus "
            "right at LightBurn X160.0 Y170.0 (given with the slope)" % (low, high)) in out["describe"]
    assert ctx.slope == dict(text="-0.25 / +0.25 mm per 100 mm, 1.7 mm across the work area", low=round(low, 3),
                             high=round(high, 3))
    assert p._bridge_status()["slope"] == ctx.slope and p._status_light()["bridge"]["slope"] == ctx.slope
    said = [c for c in p._ready_checks() if c["key"] == "slope"][0]
    assert said["level"] == "info" and said["text"] == ("Following the bed slope: -0.25 / +0.25 mm per 100 mm, 1.7 mm "
                                                        "across the work area. The head's height changes a little during the job.")
    # every focus-height Z the bridge's emitter writes lies on the slope
    e = p._grbl.emitter
    first = e.emit(dict(u=20.0, v=300.0, g=0, fire=False, power=0.0, minutes=None))
    assert first[-1] == "G0 X22.000 Y300.000 Z%.3f F3000" % on_slope(22.0, 300.0)
    burn = e.emit(dict(u=25.0, v=300.0, g=1, fire=True, power=128, minutes=5.0 / 1200))
    assert burn[-1] == "G1 X27.000 Y300.000 Z%.3f S128 F1200" % on_slope(27.0, 300.0)
    json.dumps(p._status())


def test_the_thickness_is_added_at_the_anchor_and_the_slope_carries_it_everywhere(module, tmp_path):
    p, rig = following(module, tmp_path)
    p._api_bridge_mode(dict(mode="flat", height=3.0))
    ctx = p._grbl.context
    assert ctx.focus_z == pytest.approx(25.2) and ctx.plane[2:] == (162.0, 170.0)
    assert ctx.emitter().focus_at(162.0, 170.0) == pytest.approx(25.2)
    assert ctx.emitter().focus_at(262.0, 70.0) == pytest.approx(25.2 - 0.25 - 0.25)


def test_without_a_place_on_record_the_anchor_is_the_middle_of_the_readings(module, tmp_path):
    p, rig = flat(module, tmp_path)
    write_file(p, module, stored=dict(ax=-0.0025, ay=0.0025, centre=[142.0, 180.0], anchor=None, source="red dot",
                                      frame=[350.0, 330.0], readings=[]))
    p._api_bed_plane_follow(dict(on=True, confirm=True))
    out = p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context.plane == (-0.0025, 0.0025, 142.0, 180.0)
    assert "focus right at LightBurn X140.0 Y180.0 (the middle of the readings)" in out["describe"]


def test_a_focus_measured_at_a_place_is_anchored_at_that_place(module, tmp_path):
    p, rig = following(module, tmp_path)
    # a red-dot reading: the focus Z given is right where the dot measured it
    out = p._api_bridge_mode(dict(mode="flat", focus_z=24.9, anchor=[40.0, 300.0]))
    ctx = p._grbl.context
    assert ctx.plane == (-0.0025, 0.0025, 42.0, 300.0) and ctx.emitter().focus_at(42.0, 300.0) == pytest.approx(24.9)
    assert "focus right at LightBurn X40.0 Y300.0 (where the focus Z given was measured)" in out["describe"]
    # a focus Z with no place is taken as right at the stored anchor, and the description says where
    out = p._api_bridge_mode(dict(mode="flat", focus_z=24.9))
    assert p._grbl.context.plane[2:] == (162.0, 170.0) and "focus right at LightBurn X160.0 Y170.0 (given with the slope)" in out["describe"]
    # the place must be two numbers inside the work area
    for bad in ([40.0], "40,300", [40.0, float("nan")], [40.0, 5000.0], [40.0, 351.0], [-3.0, 300.0]):
        with pytest.raises(ValueError, match="anchor"):
            p._api_bridge_mode(dict(mode="flat", focus_z=24.9, anchor=bad))


def test_a_probe_here_focus_is_anchored_where_the_pin_touched(module, tmp_path):
    import time
    p, rig = following(module, tmp_path, laser_modules="10W = 8.6, 3.0, -4.0")
    p._here["points"].append(dict(x=100.0, y=200.0, z=16.0, machine_z=16.0, time=time.time()))
    out = p._api_bridge_mode(dict(mode="flat"))
    # the head position that puts the beam where the pin touched: the pin is dx, dy from the beam
    assert p._grbl.context.plane[2:] == (103.0, 196.0) and p._grbl.context.focus_z == pytest.approx(24.6)
    assert "(the Probe here point)" in out["describe"]


def test_the_mode_is_refused_when_the_lowest_corner_would_put_the_module_at_z0(module, tmp_path):
    p, rig = flat(module, tmp_path, flat_bed_z=2.0)                             # the bed's focus Z10.6, the module gap 10
    p._api_bed_plane_set(dict(SLOPE))
    p._settings.values["bed_plane_follow"] = True              # ticked while the bed height was another
    with pytest.raises(ValueError) as refused:
        p._api_bridge_mode(dict(mode="flat", height=0))
    said = str(refused.value)
    assert said.startswith("following the bed slope (-0.25 / +0.25 mm per 100 mm, focus Z10.600 at LightBurn X160.0 Y170.0), "
                           "the focus would be Z9.780 at LightBurn X318 Y0, the lowest corner of the work area: the module's "
                           "lowest point, 10 mm under the focus (the Module gap), would be at or below Z0. Not set.")
    assert 'untick "Follow the bed slope" (Calibrate tab, Bed slope)' in said and p._grbl.context is None
    # one focus height for the whole bed is still allowed there
    p._api_bed_plane_follow(dict(on=False))
    assert p._api_bridge_mode(dict(mode="flat", height=0))["ok"] and p._grbl.context.plane is None
    # and the switch itself refuses
    p._api_bridge_mode(dict(mode="off"))
    with pytest.raises(ValueError, match="the lowest corner of the work area"):
        p._api_bed_plane_follow(dict(on=True, confirm=True))
    assert p._settings.values["bed_plane_follow"] is False


def test_the_mode_is_refused_when_the_highest_corner_would_pass_the_z_limit(module, tmp_path):
    p, rig = following(module, tmp_path)
    with pytest.raises(ValueError) as refused:
        p._api_bridge_mode(dict(mode="flat", focus_z=329.5))
    assert ("focus Z329.500 at LightBurn X160.0 Y170.0), the focus would be Z330.355 at LightBurn X-2 Y350, above the Z "
            "limit (Z330): not set.") in str(refused.value)
    assert p._grbl.context is None
    assert p._api_bridge_mode(dict(mode="flat", focus_z=329.1))["ok"]
    assert max(p._grbl.context.emitter().focus_range()) == pytest.approx(329.955)


def test_a_focus_given_far_below_the_sloping_bed_is_refused_where_the_beds_focus_is_known(module, tmp_path):
    p, rig = following(module, tmp_path)
    assert p._api_bridge_mode(dict(mode="flat", focus_z=21.3))["ok"]             # 0.9 under the bed's focus at the anchor: allowed
    with pytest.raises(ValueError) as refused:                                  # the same Z, said to be right in the high corner
        p._api_bridge_mode(dict(mode="flat", focus_z=21.3, anchor=[-2.0, 350.0]))
    assert ("this focus comes to Z20.445 at LightBurn X160.0 Y170.0, where the bed's own focus is known. That is lower "
            "than a focus may be there (Z21.200: 1 mm under the bare bed's focus Z22.20). Not set.") in str(refused.value)


def test_obstacles_are_judged_from_the_lowest_focus(module, tmp_path):
    p, rig = following(module, tmp_path, module_gap=2.0)
    # 1.8 mm tall: under the module at the anchor's focus (gap 2 less its 1 mm margin... it clears 1.0), so
    # it is guarded either way; one 0.5 mm tall is only in the way where the head is lowest
    p._add_obstacle([250.0, 10.0, 270.0, 30.0], 0.5, "a shim", "test")
    p._api_bed_plane_follow(dict(on=False))
    p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context.obstacles == []                      # at one height it clears: 0.5 < 2 - 1
    p._api_bridge_mode(dict(mode="off"))
    p._api_bed_plane_follow(dict(on=True, confirm=True))
    out = p._api_bridge_mode(dict(mode="flat", height=0))
    assert [o["name"] for o in p._grbl.context.obstacles] == ["a shim"] and "1 obstacle guarded" in out["describe"]


def test_with_the_switch_on_and_no_slope_flat_mode_is_refused_and_names_the_fix(module, tmp_path):
    p, rig = flat(module, tmp_path, bed_plane_follow=True)
    with pytest.raises(ValueError) as refused:
        p._api_bridge_mode(dict(mode="flat", height=0))
    assert str(refused.value) == ('"Follow the bed slope" is switched on, but no bed slope is stored: measure the bed '
                                  'slope first (Calibrate tab, Bed slope), or untick "Follow the bed slope" (Calibrate '
                                  'tab, Bed slope)')
    assert p._grbl.context is None
    # the automatic mode does not set it flat in silence either: it says why
    p._homed, p._homed_at = True, 0.0
    p._detected = dict(laser=True, rotary=False, at=0.0)
    assert p._auto_mode_step() is None and p._grbl.context is None
    assert "no bed slope is stored" in p._auto_why
    assert any("The mode cannot be set" in c["text"] and "no bed slope is stored" in c["text"] for c in p._ready_checks())
    # a file that cannot be used counts as none
    write_file(p, module, stored=dict(ax="steep", ay=0.0, centre=[1.0, 2.0]))
    with pytest.raises(ValueError, match="no bed slope is stored"):
        p._api_bridge_mode(dict(mode="flat", height=0))


def test_a_slope_from_before_the_machines_travel_changed_is_refused(module, tmp_path):
    p, rig = flat(module, tmp_path)
    write_file(p, module, stored=dict(ax=-0.0025, ay=0.0025, centre=[162.0, 185.0], anchor=None, source="red dot",
                                      frame=[365.0, 345.0], readings=[]))
    status = p._status()["bed_plane"]
    assert status["usable"] is False and status["stored"]["stale"] == status["why"]
    assert status["why"].startswith("The bed slope was measured when the machine's travel ended at Y365 Z345, and it now "
                                    "ends at Y350 Z330")
    assert status["why"].endswith("Measure the bed slope again (Calibrate tab, Bed slope).")
    with pytest.raises(ValueError, match="not switched on: the bed slope was measured when the machine's travel ended"):
        p._api_bed_plane_follow(dict(on=True, confirm=True))
    p._settings.values["bed_plane_follow"] = True              # switched on before the travel changed
    with pytest.raises(ValueError) as refused:
        p._api_bridge_mode(dict(mode="flat", height=0))
    assert '"Follow the bed slope" is switched on, but the bed slope was measured when' in str(refused.value)
    assert "Measure the bed slope again (Calibrate tab, Bed slope), or untick" in str(refused.value)
    assert p._grbl.context is None


def test_confirming_a_new_travel_marks_a_slope_that_does_not_say_its_own(module, tmp_path):
    p, rig = flat(module, tmp_path)
    write_file(p, module, stored=dict(ax=-0.0025, ay=0.0025, centre=[162.0, 185.0]),
               anchor=dict(at=[162.0, 170.0], source="focus ladder, line 9"))
    assert "the bed slope" in p._frame_stamp((365.0, 345.0))
    saved = stored_file(tmp_path)
    assert saved["stored"]["frame"] == [365.0, 345.0] and saved["anchor"]["frame"] == [365.0, 345.0]
    assert "the bed slope" not in p._frame_stamp((350.0, 330.0))                # it says its own now: left alone
    assert p._status()["bed_plane"]["usable"] is False


def test_with_a_height_map_loaded_into_the_printer_following_is_refused(module, tmp_path):
    p, rig = following(module, tmp_path)
    config = p._checked_loose()
    mod = config["laser_modules"][0]
    args = (config, mod, 24.0, None, None, (2.0, 0.0), (-2.0, 0.0, 318.0, 350.0), 330.0)
    assert p._flat_plane(*args)["plane"] == (-0.0025, 0.0025, 162.0, 170.0)
    p._mesh_loaded = lambda: True                              # the firmware lifts the head by the map already
    with pytest.raises(ValueError, match="a height map is loaded into the printer, which already lifts the head by the "
                                         "bed's shape: the slope would be counted twice. Press Restore print mesh"):
        p._flat_plane(*args)


# -- a job that is running keeps its slope ---------------------------------------------------------------

def test_the_slope_of_a_running_job_is_not_changed(module, tmp_path):
    p, rig = following(module, tmp_path)
    p._api_bridge_mode(dict(mode="flat", height=0))
    ctx, emitter = p._grbl.context, p._grbl.emitter
    plane = ctx.plane
    p._grbl.gcode("(lhp head=10W mode=flat)")                  # the job's marker: a job until its M2
    for call in (lambda: p._api_bed_plane_follow(dict(on=False)),
                 lambda: p._api_bed_plane_set(dict(SLOPE, ax=0.5)),
                 lambda: p._api_bed_plane_set(dict(SLOPE, anchor=[20.0, 20.0]))):
        with pytest.raises(ValueError, match="LightBurn is running a job or a jog"):
            call()
    assert p._settings.values["bed_plane_follow"] is True and stored_file(tmp_path)["stored"]["ax"] == -0.0025
    assert stored_file(tmp_path)["anchor"]["at"] == [162.0, 170.0]
    # even a file changed behind the plugin's back does not reach the job: the mode holds its own copy
    write_file(p, module, stored=dict(ax=0.009, ay=0.009, centre=[0.0, 0.0], frame=[350.0, 330.0]))
    assert p._grbl.context is ctx and p._grbl.emitter is emitter and emitter.plane == plane == ctx.plane
    assert emitter.focus_at(262.0, 170.0) == pytest.approx(22.2 - 0.25)
    # nor while the job's lines are still running after its M2, nor under an alarm that says why a job stopped
    p._grbl.gcode("M2")
    p._grbl.busy_until = p._grbl.clock() + 60.0
    with pytest.raises(ValueError, match="LightBurn is running a job or a jog"):
        p._api_bed_plane_follow(dict(on=False))
    p._grbl.busy_until = 0.0
    p._grbl.error = "the link was lost"
    with pytest.raises(ValueError, match="the bridge holds an alarm: clear it first"):
        p._api_bed_plane_follow(dict(on=False))
    p._grbl.error = None
    assert p._grbl.context is ctx and emitter.plane == plane
    # between jobs a change withdraws the mode: the next one is built on the new slope
    out = p._api_bed_plane_set(dict(SLOPE, ax=0.5))
    assert out["withdrawn"] is True and p._grbl.context is None
    p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context.plane == (0.005, 0.0025, 162.0, 170.0)
    assert p._api_bed_plane_follow(dict(on=False))["withdrawn"] is True and p._grbl.context is None


def test_a_change_is_refused_while_the_laser_is_armed_or_a_routine_runs(module, tmp_path):
    p, rig = following(module, tmp_path)
    rig.machine.security, rig.machine.roll = 0, 1
    p._door = (0.0, "closed")
    p._api_bridge_mode(dict(mode="flat", height=0, laser=True))
    with pytest.raises(ValueError, match="the laser is armed: disarm it first"):
        p._api_bed_plane_follow(dict(on=False))
    with pytest.raises(ValueError, match="the laser is armed: disarm it first"):
        p._api_bed_plane_set(dict(SLOPE))
    assert p._grbl.context.laser_until is not None and p._settings.values["bed_plane_follow"] is True
    p._api_bridge_mode(dict(mode="off"))
    p._moving = dict(what="the red-dot map", mode="dot")
    with pytest.raises(ValueError, match="the red-dot map is still moving the head"):
        p._api_bed_plane_follow(dict(on=False))


def test_a_rotary_mode_is_left_alone_when_the_slope_changes(module, tmp_path):
    p, rig = flat(module, tmp_path)
    p._api_bed_plane_set(dict(SLOPE))

    class Rotary(object):
        mode, laser_until = "rotary", None
    p._grbl.context = rotary = Rotary()
    assert p._api_bed_plane_follow(dict(on=True, confirm=True))["withdrawn"] is False and p._grbl.context is rotary
    assert p._api_bed_plane_set(dict(SLOPE, ax=0.1))["withdrawn"] is False and p._grbl.context is rotary


# -- measuring it with the red dot -----------------------------------------------------------------------

def measuring(module, tmp_path, ax=-0.0025, ay=0.0025, noise=(), bad=()):
    """The red-dot rig of the map's tests (beam offset (4, -2.5), travel X0..330, Y0..350), over a
    sheet that slopes ax, ay; noise: mm added to the readings in turn; bad: readings that fail."""
    p = _dot_map_plugin(module, tmp_path)
    p._map = None
    p._settings.values.update(laser_modules="10W = 8.6, 2.0, -2.5", flat_bed_z=13.6)
    p._limits_seen = ((0.0, 0.0), (330.0, 350.0), 330.0)       # the travel the rig's routines are given
    seen = []

    def read(config, ctx, model, dm, target, z, h_guess):
        n = len(seen)
        seen.append((target, z))
        ctx["moved"] = True                                    # the real reading sends the head there first (_dot_go)
        if n in bad:
            raise ValueError("no red dot in the photo")
        bx, by = target
        return dict(h=0.31 + ax * bx + ay * by + (noise[n] if n < len(noise) else 0.0), dot_b=[bx, by],
                    px=[600.0, 641.0], head=[bx + 41.6, by, z], lift=0.0, seconds=dict(move=2.0, photos=6.0))
    p._dot_read = read
    return p, seen


def test_the_measurement_reads_a_grid_from_one_height_and_keeps_the_slope_as_a_candidate(module, tmp_path):
    p, seen = measuring(module, tmp_path, noise=(0.05, -0.04, 0.03, -0.05, 0.02, 0.04, -0.03, 0.05, -0.02))
    out = p._api_bed_plane_measure(dict(AREA))
    assert len(seen) == 9 and {z for target, z in seen} == {100.0} and out["z"] == 100.0
    # the near row first, each row the other way, in machine X, Y (LightBurn + the beam offset)
    assert [t for t, z in seen][:4] == [(44.0, 57.5), (144.0, 57.5), (244.0, 57.5), (244.0, 177.5)]
    c = out["candidate"]
    assert c["x"] == pytest.approx(-0.25, abs=0.04) and c["y"] == pytest.approx(0.25, abs=0.04)
    assert (c["n"], c["n_read"], c["source"], c["span"], c["left_out"]) == (9, 9, "red dot", [200.0, 240.0], [])
    assert c["anchor"] == [140.0, 180.0] and c["anchor_source"] == "the middle of the readings"
    assert 0.0 < c["rms"] < 0.06 and len(c["readings"]) == 9 and out["seconds"][0] == dict(move=2.0, photos=6.0)
    saved = stored_file(tmp_path)
    assert saved["candidate"]["readings"][0]["lb"] == [40.0, 60.0] and saved.get("stored") is None
    assert saved["candidate"]["box"] == [40.0, 60.0, 240.0, 300.0] and saved["candidate"]["z"] == 100.0
    # nothing follows a candidate
    status = p._status()["bed_plane"]
    assert status["stored"] is None and status["usable"] is False and status["candidate"]["text"] == c["text"]
    said = [(m["type"], m.get("mode")) for m in p._plugin_manager.sent if m.get("mode") == "bed_plane"]
    assert said == [("progress", "bed_plane")] * 9 + [("done", "bed_plane")]
    assert p._plugin_manager.sent[-1]["message"] == "Bed slope measured: %s. Not used yet." % c["text"]
    json.dumps(out)


def test_using_the_candidate_stores_it_and_discarding_drops_it(module, tmp_path):
    p, seen = measuring(module, tmp_path)
    p._api_bed_plane_measure(dict(AREA))
    with pytest.raises(ValueError, match="not stored: this makes -0.25 / \\+0.25 mm per 100 mm the bed slope .* press Use "
                                         "this slope and answer OK"):
        p._api_bed_plane_use({})
    out = p._api_bed_plane_use(dict(confirm=True))["bed_plane"]
    assert out["candidate"] is None and out["usable"] is True and out["stored"]["text"] == "-0.25 / +0.25 mm per 100 mm"
    assert out["stored"]["anchor"] == [140.0, 180.0] and out["follow"] is False
    with pytest.raises(ValueError, match="there is no measured bed slope to use"):
        p._api_bed_plane_use(dict(confirm=True))
    # a second measurement does not touch the stored one until it is used; discarding leaves it
    p2, _ = measuring(module, tmp_path, ax=0.004)
    p2._api_bed_plane_measure(dict(AREA))
    assert p2._status()["bed_plane"]["stored"]["x"] == pytest.approx(-0.25) and p2._status()["bed_plane"]["candidate"]["x"] == pytest.approx(0.4)
    # the candidate cannot be stored before the machine's travel is read: its place could not be checked
    p2._limits_seen = None
    with pytest.raises(ValueError, match="the work area is not known yet, so the place cannot be checked against it"):
        p2._api_bed_plane_use(dict(confirm=True))
    p2._limits_seen = ((0.0, 0.0), (330.0, 350.0), 330.0)
    assert p2._api_bed_plane_discard({})["discarded"] is True
    status = p2._status()["bed_plane"]
    assert status["candidate"] is None and status["stored"]["x"] == pytest.approx(-0.25)
    assert p2._api_bed_plane_discard({})["discarded"] is False


def test_an_anchor_given_with_the_measurement_becomes_the_place_the_focus_is_right_at(module, tmp_path):
    p, seen = measuring(module, tmp_path)
    c = p._api_bed_plane_measure(dict(AREA, anchor=[120.0, 196.0]))["candidate"]
    assert c["anchor"] == [120.0, 196.0] and c["anchor_source"] == "given with the measurement"
    out = p._api_bed_plane_use(dict(confirm=True))["bed_plane"]["stored"]
    assert out["anchor"] == [120.0, 196.0] and stored_file(tmp_path)["anchor"]["at"] == [124.0, 193.5]
    for bad in ([120.0], [120.0, 900.0], "120,196"):
        with pytest.raises(ValueError, match="anchor"):
            p._api_bed_plane_measure(dict(AREA, anchor=bad))
    assert len(seen) == 9                                      # the refused ones moved nothing


def test_a_reading_far_off_the_others_is_left_out_and_named_on_the_card(module, tmp_path):
    p, seen = measuring(module, tmp_path, noise=(0.0, 0.0, 0.0, 0.0, 1.4))
    said = []
    p._log_line = said.append
    c = p._api_bed_plane_measure(dict(AREA))["candidate"]
    assert c["n"] == 8 and c["n_read"] == 9 and c["x"] == pytest.approx(-0.25, abs=0.01)
    assert c["left_out"] == [dict(lb=[140.0, 180.0], miss=pytest.approx(1.4, abs=0.01))]
    assert said[0] == ("Bed slope: 9 red-dot readings over LightBurn X40 to X240, Y60 to Y300. The head reads from Z100 "
                       "and goes no lower. No laser.")
    assert "from 8 of 9 readings" in said[-1] and "left out: LightBurn X140 Y180 (+1.40 mm)" in said[-1]
    assert said[-1].endswith("It is a candidate: press Use this slope (Calibrate tab, Bed slope) to store it.")


def test_the_measurement_refuses_before_anything_moves(module, tmp_path):
    p, seen = measuring(module, tmp_path)
    for data, said in ((dict(AREA, clear=None), "lay a flat, matt sheet of even thickness on the bed"),
                       (dict(AREA, clear="yes"), "the bare slatted platform is a poor target for the red dot"),
                       (dict(AREA, x1=120), "the area is 80 by 240 mm: the readings must be at least 100 mm apart both ways"),
                       (dict(AREA, y0=250), "the area is 200 by 50 mm"),
                       (dict(AREA, nx=6), "nx is 6: it must be from 2 to 5 readings"),
                       (dict(AREA, ny=1), "ny is 1: it must be from 2 to 5 readings"),
                       (dict(AREA, nx=2, ny=2), "2 by 2 is 4 readings: a slope needs at least 6"),
                       (dict(AREA, x0=None), "x0"),
                       (dict(AREA, y1=400), "outside the work area"),
                       (dict(AREA, z=80), "the reading height z"),
                       (dict(AREA, x1=300), "needs the head at X345.6 Y56.2, past its travel .* the red dot lands 42 mm "
                                            "to the left of the head, so keep the area inside LightBurn X-46 to X284")):
        with pytest.raises(ValueError, match=said):
            p._api_bed_plane_measure(data)
    assert seen == [] and not os.path.exists(os.path.join(str(tmp_path), "bed_plane.json"))
    assert not [m for m in p._plugin_manager.sent if m.get("mode") == "bed_plane"]
    p._mesh = dict(loaded_at=1.0)
    with pytest.raises(ValueError, match="a height map is loaded into the printer"):
        p._api_bed_plane_measure(dict(AREA))
    p._mesh = None
    os.remove(os.path.join(str(tmp_path), module.CLOSEUP_DIR, module.DOT_MODEL_FILE))
    with pytest.raises(ValueError, match="calibrate the red dot first"):
        p._api_bed_plane_measure(dict(AREA))
    assert seen == []


def test_the_measurement_is_checked_against_the_module_gap_at_its_lowest_height(module, tmp_path):
    p, seen = measuring(module, tmp_path)
    config, model, ctx = p._closeup_setup()
    ctx["hood_touch_z"] = 25.0                                 # a higher bed: Z100 clears a 60 mm object by 15, Z95 by 10
    assert p._api_bed_plane_measure(dict(AREA, z=95))["z"] == 95.0
    ctx["hood_touch_z"] = 35.0
    del seen[:]
    with pytest.raises(ValueError, match="The bed slope measurement is refused: it goes down to Z100"):
        p._api_bed_plane_measure(dict(AREA))
    assert seen == []


@pytest.mark.parametrize("kwargs, said", [
    (dict(ax=0.0062), r"the slope in X would be \+0.62 mm per 100 mm, beyond \+/-0.5: a bed does not slope that much. "
                      r"The sheet is probably resting on something"),
    (dict(bad=(1, 3, 5, 7)), r"only 5 of 9 red-dot readings worked \(no red dot in the photo\): a slope needs at least 6"),
    (dict(noise=(0.9, -0.9, 0.9, -0.9, 0.9, -0.9, 0.9, -0.9, 0.9)), "good readings"),
])
def test_a_measurement_that_cannot_be_trusted_stores_nothing_and_says_where_the_head_is(module, tmp_path, kwargs, said):
    p, seen = measuring(module, tmp_path, **kwargs)
    with pytest.raises(ValueError) as refused:
        p._api_bed_plane_measure(dict(AREA))
    import re
    assert re.search(said, str(refused.value)), str(refused.value)
    assert str(refused.value).endswith("No bed slope was stored. The laser stayed off, and the head is where it stopped, "
                                       "no lower than Z100")
    assert not os.path.exists(os.path.join(str(tmp_path), "bed_plane.json"))
    assert p._plugin_manager.sent[-1]["type"] == "failed" and p._plugin_manager.sent[-1]["mode"] == "bed_plane"


def test_the_readings_are_taken_in_the_machines_frame_not_above_a_bed_map(module, tmp_path):
    p, seen = measuring(module, tmp_path, ax=0.0, ay=0.0)
    real = p._dot_read
    # a probed bed map makes each reading "above the mapped bed": its term (lift) is taken out again
    p._dot_read = lambda config, ctx, model, dm, target, z, h: dict(
        real(config, ctx, model, dm, target, z, h), lift=0.002 * target[0])
    c = p._api_bed_plane_measure(dict(AREA))["candidate"]
    assert c["x"] == pytest.approx(-0.2) and c["y"] == pytest.approx(0.0, abs=1e-6)


def test_the_measurement_sends_no_laser_command_and_stops_like_the_red_dot_map(module, tmp_path):
    import inspect
    source = inspect.getsource(module.LaserHeightProbePlugin._bed_plane_measure) + inspect.getsource(
        module.LaserHeightProbePlugin._dot_grid)
    for word in ('"M3', '"M4', '"G1', "laser=True", "bridge_laser"):
        assert word not in source, word
    # the map and the slope share one grid routine: the door, the lock, Stop and the progress messages
    assert "_dot_grid(" in inspect.getsource(module.LaserHeightProbePlugin._dot_map)
    grid = inspect.getsource(module.LaserHeightProbePlugin._dot_grid)
    for step in ("self._door_shut(what)", "self._closeup_settle(config, ctx)", "self._grbl.lock_out(busy)",
                 "with self._moving_head(what):", "self._grbl.lock_release()"):
        assert step in grid, step


def test_the_door_and_stop_end_a_measurement_before_its_next_move(module, tmp_path):
    from test_door import measuring as machine
    p, rig, lights = machine(module, tmp_path)
    rig.machine.door = "open"
    with pytest.raises(ValueError) as refused:
        p._api_bed_plane_measure(dict(x0=60, y0=80, x1=200, y1=240, clear=True))
    # refused before any move: the head is where it was (which may be at focus height), and the message says so
    assert str(refused.value) == ("the enclosure door is open, and the bed slope measurement moves the head by itself: shut "
                                  "the door first. No bed slope was stored. The laser stayed off and the head has not moved")
    assert not [c for c in rig.machine.sent if c.startswith("G0")] and lights == []
    rig.machine.door = "closed"

    def stop_at_the_third(machine_, command):
        if command.startswith("G0 X") and len([c for c in machine_.sent if c.startswith("G0 X")]) == 3:
            p._api_abort({})
    rig.machine.hooks.append(stop_at_the_third)
    with pytest.raises(ValueError, match="the bed slope measurement was stopped: stopped by the user") as stopped:
        p._api_bed_plane_measure(dict(x0=60, y0=80, x1=200, y1=240, clear=True))
    # stopped after it had moved: the message says where the head is
    assert str(stopped.value).endswith("No bed slope was stored. The laser stayed off, and the head is where it stopped, no "
                                       "lower than Z100")
    said = [(m["type"], m.get("mode")) for m in p._plugin_manager.sent if m.get("mode") == "bed_plane"]
    assert said[-1] == ("aborted", "bed_plane") and len(lights) < 9
    sent = rig.machine.sent
    assert not [c for c in sent if c.split()[0] in ("M3", "M4", "G1")]          # no laser, no powered move
    zs = [float(w[1:]) for c in sent if c.startswith("G0") for w in c.split()[1:] if w.startswith("Z")]
    assert zs and min(zs) >= 100.0                             # never below the reading height
    assert p._moving is None and not os.path.exists(os.path.join(str(tmp_path), "bed_plane.json"))


# -- the focus ladder --------------------------------------------------------------------------------------

def ladder_rig(module, tmp_path, monkeypatch, **values):
    import types
    p, rig = flat(module, tmp_path, **values)
    p._homed = True
    monkeypatch.setattr(module.flask, "request", types.SimpleNamespace(args={}), raising=False)
    return p, rig


def test_with_following_on_the_ladders_lines_are_written_on_the_slope(module, tmp_path, monkeypatch):
    p, rig = ladder_rig(module, tmp_path, monkeypatch, module_gap=2.0)
    flat_ladder = p._focus_ladder(dict(x=20, y=300))
    assert flat_ladder["followed"] is False and flat_ladder["slope"] is None and "z_from" not in flat_ladder["rows"][0]
    p._api_bed_plane_set(dict(SLOPE))
    assert p._focus_ladder(dict(x=20, y=300))["lines"][-40:] == flat_ladder["lines"][-40:]   # stored, not followed: unchanged
    p._api_bed_plane_follow(dict(on=True, confirm=True))
    ladder = p._focus_ladder(dict(x=20, y=300))
    assert ladder["followed"] is True and ladder["slope"] == "-0.25 / +0.25 mm per 100 mm"
    assert ladder["plane"] == [-0.0025, 0.0025, 162.0, 170.0]
    for row, plain in zip(ladder["rows"], flat_ladder["rows"]):
        assert row["offset"] == plain["offset"] and row["y"] == plain["y"]
        assert row["z_from"] == pytest.approx(on_slope(row["x_from"] + 2.0, row["y"]) + row["offset"], abs=0.00051)
        assert row["z_to"] == pytest.approx(on_slope(row["x_to"] + 2.0, row["y"]) + row["offset"], abs=0.00051)
        assert row["z"] == pytest.approx(plain["z"] + row["slope"], abs=0.0011) and row["slope"] > 0.5
    text = "\n".join(ladder["lines"])
    assert "following the bed slope -0.25 / +0.25 mm per 100 mm from LightBurn X160.0 Y170.0 (given with the slope)" in text
    assert "; Following the bed slope (-0.25 / +0.25 mm per 100 mm in X / Y" in text
    # the three places of the proof: the same line sits lower where the bed is lower
    middle = p._focus_ladder(dict(x=150, y=190))["rows"][8]
    far = p._focus_ladder(dict(x=280, y=60))["rows"][8]
    assert ladder["rows"][8]["z"] > middle["z"] > far["z"] and middle["z"] == pytest.approx(22.2, abs=0.1)
    # the table tells the page how it was made, and the file is the same ladder
    table = p.focus_ladder_table()
    assert table["followed"] is True and "lines" not in table


def test_a_ladder_is_refused_when_following_is_on_and_the_slope_cannot_be_used(module, tmp_path, monkeypatch):
    p, rig = ladder_rig(module, tmp_path, monkeypatch, module_gap=2.0, bed_plane_follow=True)
    with pytest.raises(ValueError, match='"Follow the bed slope" is switched on, but no bed slope is stored: measure the '
                                         'bed slope first .*, or untick the box'):
        p._focus_ladder({})
    text, code = p.focus_ladder_gcode()
    assert code == 400 and text.startswith('"Follow the bed slope" is switched on, but no bed slope is stored')


def test_the_ladders_place_is_chosen_through_the_route_and_checked_against_the_work_area(module, tmp_path, monkeypatch):
    p, rig = ladder_rig(module, tmp_path, monkeypatch, module_gap=2.0)
    assert p._focus_ladder(dict(x="250", y="320"))["span"] == [245.0, 284.0, 266.0, 320.0]
    for place, said in ((dict(x=2, y=196), "outside what the laser can reach"),      # the lead-in would start at X-3
                        (dict(x=305, y=196), "outside what the laser can reach"),
                        (dict(x=120, y=30), "outside what the laser can reach"),
                        (dict(x=5000, y=196), "x .where line 1 starts, LightBurn. is 5000: it must be from -400 to 400 mm"),
                        (dict(x=120, y="here"), "y .where line 1 starts")):
        with pytest.raises(ValueError, match=said):
            p._focus_ladder(place)
    assert not [c for c in rig.machine.sent if c.startswith("G")]


USE = dict(line=11, module="10W", was=8.6, confirm=True, x=40.0, y=300.0)      # line 11: 0.5 mm under, 10 mm long


def test_a_ladder_burned_at_one_height_proves_the_focus_where_its_line_lies(module, tmp_path, monkeypatch):
    p, rig = ladder_rig(module, tmp_path, monkeypatch, module_gap=2.0)
    p._api_bed_plane_set(dict(SLOPE))
    assert p._api_focus_ladder_use(dict(USE))["offset"] == 8.1
    saved = stored_file(tmp_path)
    # the middle of line 11: 5 mm along it, 30 mm nearer the front than line 1; machine = LightBurn + (2, 0)
    assert saved["anchor"]["at"] == [47.0, 270.0] and saved["anchor"]["source"] == "focus ladder, line 11"
    stored = p._status()["bed_plane"]["stored"]
    assert stored["anchor"] == [45.0, 270.0] and stored["anchor_source"] == "focus ladder, line 11"
    # going back puts the old place back with the old focus, and once more ends where it started
    p._api_focus_ladder_back(dict(confirm=True))
    assert stored_file(tmp_path)["anchor"]["at"] == [162.0, 170.0]
    p._api_focus_ladder_back(dict(confirm=True))
    assert stored_file(tmp_path)["anchor"]["at"] == [47.0, 270.0]
    # with no slope stored the place is kept all the same, for the slope that is measured next
    q, _ = ladder_rig(module, tmp_path / "bare", monkeypatch, module_gap=2.0)
    q._api_focus_ladder_use(dict(USE, line=9))                 # the expected focus itself: nothing changes but the place
    assert stored_file(tmp_path / "bare")["anchor"]["at"] == [50.0, 276.0]
    assert q._settings.values["laser_modules"] == "10W = 8.6, 0, 0"


def test_a_ladder_written_on_the_slope_moves_the_focus_everywhere_and_leaves_the_anchor(module, tmp_path, monkeypatch):
    p, rig = ladder_rig(module, tmp_path, monkeypatch, module_gap=2.0)
    p._api_bed_plane_set(dict(SLOPE))
    with pytest.raises(ValueError, match='the ladder was made on the bed slope and "Follow the bed slope" is off now'):
        p._api_focus_ladder_use(dict(USE, followed=True))
    p._api_bed_plane_follow(dict(on=True, confirm=True))
    with pytest.raises(ValueError, match='the ladder was made at one height for each line and "Follow the bed slope" is on '
                                         'now, .* nothing was changed'):
        p._api_focus_ladder_use(dict(USE))
    assert p._settings.values["laser_modules"] == "10W = 8.6, 0, 0"
    assert p._api_focus_ladder_use(dict(USE, followed=True))["offset"] == 8.1
    assert stored_file(tmp_path)["anchor"]["at"] == [162.0, 170.0]
    with pytest.raises(ValueError, match="followed"):
        p._api_focus_ladder_use(dict(USE, was=8.1, followed="yes"))


def test_the_status_gives_the_card_its_numbers_and_limits(module, tmp_path):
    p, rig = following(module, tmp_path)
    card = p._status()["bed_plane"]
    assert card["follow"] is True and card["usable"] is True and card["why"] is None
    assert card["bounds"] == [-2.0, 0.0, 318.0, 350.0]
    assert card["limits"] == dict(slope=0.5, rms=0.3, reject=0.5, readings=6, span=100.0, grid=[2, 5], grid_default=3,
                                  z=100.0, gap_margin=0.5, drop=9.5)
    assert card["anchor"]["at"] == [160.0, 170.0] and card["anchor"]["source"] == "given with the slope"
    stored = card["stored"]
    assert (stored["x"], stored["y"], stored["across"], stored["stale"]) == (-0.25, 0.25, 1.68, None)
    assert stored["time"] > 0 and stored["readings"] == [] and stored["rms"] is None
    assert bedplane.SLOPE_LIMIT == 0.5 and bedplane.REJECT_MM == 0.5 and bedplane.RMS_LIMIT == 0.3


# -- what ties the lowest focus to the bed ------------------------------------------------------------
# The numbers of the machine this was built on: bed Z16.95, 10W focus offset 5.6 (the bed's focus is
# Z22.55), module gap 1.8 mm, so the module's lowest point meets a flat bed at Z20.75.

REAL = dict(laser_modules="10W = 5.6, 0, 0", flat_bed_z=16.95, module_gap=1.8)
MIDDLE = [127.0, 178.0]


def test_with_a_real_module_gap_a_focus_set_mid_bed_is_followed_and_one_set_in_a_corner_is_refused(module, tmp_path):
    p, rig = flat(module, tmp_path, **REAL)
    p._api_bed_plane_set(dict(SLOPE, anchor=MIDDLE))
    p._api_bed_plane_follow(dict(on=True, confirm=True))
    out = p._api_bridge_mode(dict(mode="flat", height=0))
    low, high = p._grbl.context.slope["low"], p._grbl.context.slope["high"]
    # the lowest corner (LightBurn X318 Y0) is 0.92 mm under the focus at the anchor: inside gap - 0.5 = 1.3
    assert low == pytest.approx(22.55 - 0.0025 * 191.0 - 0.0025 * 178.0, abs=0.001) and 22.55 - low < 1.3
    assert low > 22.55 - 1.8 + 0.5                             # a flat bed would still be 0.5 mm under the module there
    assert high == pytest.approx(22.55 + 0.0025 * 129.0 + 0.0025 * 172.0, abs=0.001) and "following the bed slope" in out["describe"]
    assert p._status()["bed_plane"]["limits"]["drop"] == 1.3 and p._status()["bed_plane"]["usable"] is True
    p._api_bridge_mode(dict(mode="off"))
    # the same slope with the focus said to be right in the high corner: 1.65 mm down to the low one
    with pytest.raises(ValueError) as refused:
        p._api_bed_plane_anchor(dict(x=0.0, y=340.0, confirm=True))
    said = str(refused.value)
    assert said == ("following the bed slope (-0.25 / +0.25 mm per 100 mm) from LightBurn X0.0 Y340.0, the focus would be "
                    "1.65 mm lower at LightBurn X318 Y0 than where it was set. At most 1.30 mm lower is allowed anywhere in "
                    "the work area: the Module gap (1.8 mm) less 0.5 mm, so that the laser module's lowest point would "
                    "still be 0.5 mm above the work even if the stored slope were wrong and the bed flat. Set the focus "
                    "nearer the middle of the bed, so that the drop is shared (Calibrate tab, Bed slope: the place the "
                    "focus is right at), or measure the bed slope again")
    assert stored_file(tmp_path)["anchor"]["at"] == [129.0, 178.0]
    with pytest.raises(ValueError, match="1.65 mm lower at LightBurn X318 Y0 than where it was set"):
        p._api_bed_plane_set(dict(SLOPE, anchor=[0.0, 340.0]))
    # a corner place stored while the box was unticked: the box, the mode and the status all refuse it
    p._api_bed_plane_follow(dict(on=False))
    p._api_bed_plane_anchor(dict(x=0.0, y=340.0, confirm=True))
    with pytest.raises(ValueError, match="not switched on: following the bed slope .* 1.65 mm lower"):
        p._api_bed_plane_follow(dict(on=True, confirm=True))
    assert p._settings.values["bed_plane_follow"] is False
    status = p._status()["bed_plane"]
    assert status["usable"] is False and "1.65 mm lower" in status["why"]
    p._settings.values["bed_plane_follow"] = True
    with pytest.raises(ValueError, match="1.65 mm lower at LightBurn X318 Y0"):
        p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context is None


def test_the_steepest_slope_that_can_be_stored_cannot_take_the_module_to_a_flat_bed(module, tmp_path):
    # the reviewer's case: slopes at the limit from a corner. With the bound, whatever is accepted keeps
    # every focus above (the focus at the anchor) - gap + 0.5
    for slope, anchor in ((dict(ax=-0.5, ay=0.5), [0.0, 340.0]), (dict(ax=0.5, ay=0.5), [318.0, 350.0]),
                          (dict(ax=-0.5, ay=0.5), MIDDLE), (dict(ax=0.27, ay=-0.22), [20.0, 330.0]),
                          (dict(ax=-0.1, ay=0.1), [0.0, 340.0]), (dict(ax=0.5, ay=-0.5), [159.0, 175.0])):
        p, rig = flat(module, tmp_path / ("%s%s" % (slope["ax"], anchor[0])), **REAL)
        p._api_bed_plane_set(dict(slope, anchor=anchor, confirm=True))
        p._settings.values["bed_plane_follow"] = True
        try:
            p._api_bridge_mode(dict(mode="flat", height=0))
        except ValueError as refused:
            assert "mm lower at LightBurn" in str(refused) and p._grbl.context is None
            continue
        low, _ = p._grbl.context.emitter().focus_range()
        assert low >= 22.55 - 1.3 - 1e-9, (slope, anchor)
    assert p._grbl.context is None                              # the last one, 0.5 / -0.5 from the middle, drops 1.68


def test_a_place_outside_the_work_area_is_refused_when_it_is_read(module, tmp_path):
    # a hand-edited file: a small slope carried from far away puts the whole bed under the focus
    p, rig = flat(module, tmp_path, **REAL)
    write_file(p, module, stored=dict(ax=-0.0025, ay=0.0025, centre=[162.0, 185.0], source="red dot", frame=[350.0, 330.0],
                                      readings=[]),
               anchor=dict(at=[-380.0, 2000.0], source="hand", frame=[350.0, 330.0]))
    status = p._status()["bed_plane"]
    assert status["usable"] is False and status["why"].startswith(
        "The place the focus was set at (LightBurn X-382.0 Y2000.0) is outside the work area (X-2 to X318, Y0 to Y350): "
        "measure the bed slope again, or give the place (Calibrate tab, Bed slope)")
    with pytest.raises(ValueError, match="not switched on: the place the focus was set at .* is outside the work area"):
        p._api_bed_plane_follow(dict(on=True, confirm=True))
    p._settings.values["bed_plane_follow"] = True
    with pytest.raises(ValueError, match=r"the place the focus was set at \(LightBurn X-382.0 Y2000.0\) is outside the work area"):
        p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context is None
    # the middle of the readings, hand-edited, is checked the same way
    write_file(p, module, stored=dict(ax=-0.0025, ay=0.0025, centre=[900.0, 185.0], source="red dot", frame=[350.0, 330.0]))
    with pytest.raises(ValueError, match="is outside the work area"):
        p._api_bridge_mode(dict(mode="flat", height=0))
    # giving the place puts it right
    p._settings.values["bed_plane_follow"] = False
    p._api_bed_plane_anchor(dict(x=127.0, y=178.0, confirm=True))
    p._api_bed_plane_follow(dict(on=True, confirm=True))
    assert p._api_bridge_mode(dict(mode="flat", height=0))["ok"] and p._grbl.context.plane[2:] == (129.0, 178.0)


def test_a_slope_is_not_stored_before_the_machines_travel_has_been_read(module, tmp_path):
    p, rig = flat(module, tmp_path, read=False, **REAL)
    for call in (lambda: p._api_bed_plane_set(dict(SLOPE, anchor=[-400.0, 400.0])),
                 lambda: p._api_bed_plane_set(dict(SLOPE)),
                 lambda: p._api_bed_plane_anchor(dict(x=127.0, y=178.0, confirm=True))):
        with pytest.raises(ValueError, match="the work area is not known yet, so the place cannot be checked against it: "
                                             "connect the printer"):
            call()
    assert not os.path.exists(os.path.join(str(tmp_path), "bed_plane.json"))
    p._limits_read()
    with pytest.raises(ValueError, match="outside the work area"):
        p._api_bed_plane_set(dict(SLOPE, anchor=[-400.0, 400.0]))
    assert p._api_bed_plane_set(dict(SLOPE))["ok"]


def test_a_slope_beyond_half_a_mm_per_100_mm_in_the_file_is_not_used(module, tmp_path):
    p, rig = flat(module, tmp_path, bed_plane_follow=True)
    write_file(p, module, stored=dict(ax=-0.01, ay=0.01, centre=[160.0, 170.0], source="red dot", frame=[350.0, 330.0]))
    assert p._status()["bed_plane"]["stored"] is None
    with pytest.raises(ValueError, match="no bed slope is stored"):
        p._api_bridge_mode(dict(mode="flat", height=0))


# -- the place the focus is right at, from the card -----------------------------------------------------

def test_the_place_the_focus_is_right_at_can_be_given_and_is_checked_against_the_work_area(module, tmp_path):
    p, rig = flat(module, tmp_path)
    assert p.COMMAND_PERMISSIONS["bed_plane_anchor"] == "PROBE"
    for bad, said in ((dict(x=None, y=178.0), "x .where the focus is right"), (dict(x=127.0, y="here"), "y .where the focus is right"),
                      (dict(x=319.0, y=178.0), r"x \(where the focus is right, LightBurn; inside the work area\) is 319: it must "
                                               r"be from -2 to 318 mm"),
                      (dict(x=127.0, y=-1.0), "it must be from 0 to 350 mm"),
                      (dict(x=127.0, y=178.0), "the focus you set is right at LightBurn X127 Y178, and the bed slope is followed "
                                               "from there, so it has to be confirmed: press Set this place and answer OK")):
        with pytest.raises(ValueError, match=said):
            p._api_bed_plane_anchor(dict(bad))
    assert not os.path.exists(os.path.join(str(tmp_path), "bed_plane.json"))
    # with no slope stored the place is kept for the next one
    out = p._api_bed_plane_anchor(dict(x=127.0, y=178.0, confirm=True))
    assert out["withdrawn"] is False and out["bed_plane"]["anchor"]["at"] == [127.0, 178.0]
    assert out["bed_plane"]["anchor"]["source"] == "given by you" and out["bed_plane"]["stored"] is None
    assert stored_file(tmp_path)["anchor"]["at"] == [129.0, 178.0] and stored_file(tmp_path)["anchor"]["frame"] == [350.0, 330.0]
    stored = p._api_bed_plane_set(dict(ax=-0.25, ay=0.25, confirm=True))["bed_plane"]["stored"]
    assert stored["anchor"] == [127.0, 178.0] and stored["anchor_source"] == "given by you"
    # a following flat mode is withdrawn, and the next one is anchored at the new place
    p._api_bed_plane_follow(dict(on=True, confirm=True))
    p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context.plane[2:] == (129.0, 178.0)
    out = p._api_bed_plane_anchor(dict(x=200.0, y=100.0, confirm=True))
    assert out["withdrawn"] is True and p._grbl.context is None and out["bed_plane"]["stored"]["anchor"] == [200.0, 100.0]
    p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context.plane[2:] == (202.0, 100.0)
    # refused in the same states as the other changes
    p._grbl.gcode("(lhp head=10W mode=flat)")
    with pytest.raises(ValueError, match="LightBurn is running a job or a jog"):
        p._api_bed_plane_anchor(dict(x=127.0, y=178.0, confirm=True))
    p._grbl.gcode("M2")
    rig.machine.security, rig.machine.roll = 0, 1
    p._door = (0.0, "closed")
    p._api_bridge_mode(dict(mode="flat", height=0, laser=True))
    with pytest.raises(ValueError, match="the laser is armed: disarm it first"):
        p._api_bed_plane_anchor(dict(x=127.0, y=178.0, confirm=True))
    assert stored_file(tmp_path)["anchor"]["at"] == [202.0, 100.0] and p._grbl.context.plane[2:] == (202.0, 100.0)


# -- a height map loaded into the printer -------------------------------------------------------------

def mapped(module, tmp_path):
    """A plugin with a probed height map built (not loaded), as the height map's own tests make it."""
    rig = Rig(surface=lambda x, y: 10.0 + 0.05 * (x - 120))
    p = make_plugin(module, rig, tmp_path)
    p._api_save_points(dict(text="120 100\n150 100\n180 100\n120 140\n150 140\n180 140"))
    p._api_start({})
    p._job.join(10)
    p._api_map_build({})
    rig.machine.rotary = False
    p._grbl = gb.Bridge(BridgeSender())
    p._settings.values.update(laser_modules="10W = 8.6, 0, 0", flat_bed_z=13.6)
    p._limits_read()
    return p, rig


def test_a_height_map_is_not_loaded_into_the_printer_while_the_bed_slope_is_followed(module, tmp_path):
    p, rig = mapped(module, tmp_path)
    p._api_bed_plane_set(dict(SLOPE))
    p._api_bed_plane_follow(dict(on=True, confirm=True))
    p._api_bridge_mode(dict(mode="flat", height=0))
    ctx = p._grbl.context
    assert ctx.plane is not None
    before = [list(row) for row in rig.machine.mesh["z"]]
    body, code = p.on_api_command("map_load", {})              # the Load into the printer button
    assert code == 400 and body["error"] == (
        'the height map was not loaded: "Follow the bed slope" is ticked (Calibrate tab, Bed slope), and a map loaded into '
        "the printer lifts the head by the bed's shape as well, so the bed's slope would be counted twice. Untick the box "
        "first, then load the map")
    assert not p._mesh_loaded() and rig.machine.levelling is False and rig.machine.mesh["z"] == before
    assert p._grbl.context is ctx and ctx.plane is not None    # the mode that follows the slope is as it was
    # with the box unticked the map loads, and then the box cannot be ticked
    p._api_bed_plane_follow(dict(on=False))
    assert p.on_api_command("map_load", {})["ok"] and p._mesh_loaded() and rig.machine.levelling is True
    with pytest.raises(ValueError, match="not switched on: a height map is loaded into the printer, which already lifts the "
                                         "head by the bed's shape, so the bed's slope would be counted twice. Press Restore "
                                         "print mesh first"):
        p._api_bed_plane_follow(dict(on=True, confirm=True))
    assert p._settings.values["bed_plane_follow"] is False


# -- focus from the red dot while the slope is followed ---------------------------------------------------

def dot_focus(module, tmp_path):
    p, rig = flat(module, tmp_path, **REAL)
    p._api_bed_plane_set(dict(SLOPE, anchor=[130.0, 175.0]))
    p._api_bed_plane_follow(dict(on=True, confirm=True))
    asked = []
    real = p._api_bridge_mode
    p._api_bridge_mode = lambda data: asked.append(dict(data)) or real(data)
    return p, asked


def bed_at(x, y):
    """How far the bed at LightBurn x, y is above the bed at the anchor (130, 175), for SLOPE."""
    return -0.0025 * (x - 130.0) + 0.0025 * (y - 175.0)


def test_with_no_bed_map_the_red_dots_reading_is_a_thickness_above_the_sloping_bed_where_it_read(module, tmp_path):
    p, asked = dot_focus(module, tmp_path)
    # the reading is in the machine's own frame, zero on the bed where the focus is right: on the low
    # side thin paper reads NEGATIVE (the bed there is 0.81 mm lower), on the high side positive
    for place, paper in (((300.0, 20.0), 0.1), ((20.0, 330.0), 0.1), ((130.0, 175.0), 3.0), ((300.0, 20.0), 0.0)):
        h = round(bed_at(*place) + paper, 2)
        p._api_dot_measure = lambda data, h=h, place=place: dict(height=h, lb=list(place))
        out = p._api_dot_focus(dict(x=place[0], y=place[1]))
        assert set(asked[-1]) == {"mode", "focus_z"} and asked[-1]["focus_z"] == pytest.approx(22.55 + paper, abs=0.011)
        ctx = p._grbl.context
        assert ctx.plane == (-0.0025, 0.0025, 132.0, 175.0)
        # the focus where the dot read is the true one there: the sloping bed plus the paper
        assert ctx.emitter().focus_at(place[0] + 2.0, place[1]) == pytest.approx(22.55 + bed_at(*place) + paper, abs=0.011)
        assert out["thickness"] == pytest.approx(paper, abs=0.011) and out["bed_there"] == pytest.approx(bed_at(*place), abs=0.001)
    low = [a for a in asked if a["mode"] == "flat"][0]
    assert low["focus_z"] == pytest.approx(22.65, abs=0.011)   # it was 22.55 at the dot's place: 0.81 mm too high there
    # a reading far under the bed where it read is still refused, and nothing is set
    p._api_bridge_mode(dict(mode="off"))
    p._api_dot_measure = lambda data: dict(height=round(bed_at(300.0, 20.0) - 1.3, 2), lb=[300.0, 20.0])
    with pytest.raises(ValueError, match=r"the red dot read -2.11 mm, and the bed slope puts the bed there at -0.81 mm: 1.30 mm "
                                         r"below the bed, not trusted for focus"):
        p._api_dot_focus(dict(x=300.0, y=20.0))
    assert p._grbl.context is None


def test_above_a_probed_bed_map_the_red_dots_reading_is_the_thickness_already(module, tmp_path):
    p, asked = dot_focus(module, tmp_path)
    # a probed map on disk, not loaded: _dot_lift has taken the bed's height under the dot out of the reading
    p._map = dict(nodes=[[0.0] * 11 for _ in range(11)], start=[42.0, 34.0], spacing=[27.0, 29.0], source="probe",
                  base=dict(x=60.0, y=116.0, z=12.8, machine_x=79.0, machine_y=126.0, machine_z=12.8, focus=21.4),
                  samples=[dict(x=x, y=y) for x in (60.0, 300.0) for y in (80.0, 260.0)])
    assert p._dot_bed_mapped() is True
    for place in ((300.0, 20.0), (20.0, 330.0)):
        p._api_dot_measure = lambda data, place=place: dict(height=0.1, lb=list(place))
        out = p._api_dot_focus(dict(x=place[0], y=place[1]))
        assert asked[-1] == dict(mode="flat", focus_z=22.65) and out["thickness"] == 0.1 and out["bed_there"] == 0.0
        ctx = p._grbl.context
        assert ctx.plane[2:] == (132.0, 175.0)                 # not at the dot: that shifted the whole slope by its rise to there
        assert ctx.emitter().focus_at(place[0] + 2.0, place[1]) == pytest.approx(22.65 + bed_at(*place), abs=0.001)


def test_with_following_off_the_red_dots_focus_is_what_it_was(module, tmp_path):
    p, asked = dot_focus(module, tmp_path)
    p._api_bed_plane_follow(dict(on=False))
    for h, focus in ((2.7, 25.25), (-0.4, 22.55)):             # clipped at the bed, as before
        p._api_dot_measure = lambda data, h=h: dict(height=h, lb=[300.0, 20.0])
        out = p._api_dot_focus(dict(x=300.0, y=20.0))
        assert asked[-1] == dict(mode="flat", focus_z=focus) and p._grbl.context.plane is None
        assert "thickness" not in out and out["focus_z"] == focus
    p._api_dot_measure = lambda data: dict(height=-1.2, lb=[300.0, 20.0])
    with pytest.raises(ValueError, match="the red dot read -1.20 mm, below the bed: not trusted for focus"):
        p._api_dot_focus(dict(x=300.0, y=20.0))


def test_the_red_dot_does_not_move_for_a_focus_that_the_slope_would_refuse(module, tmp_path):
    p, asked = dot_focus(module, tmp_path)
    write_file(p, module)                                      # the slope has gone
    moved = []
    p._api_dot_measure = lambda data: moved.append(data) or dict(height=0.1, lb=[100.0, 100.0])
    with pytest.raises(ValueError, match='"Follow the bed slope" is switched on, but no bed slope is stored'):
        p._api_dot_focus(dict(x=100.0, y=100.0))
    assert moved == [] and asked == []


# -- from the red dot's own geometry to the height the emitter writes ----------------------------------

def test_a_tilted_sheet_read_by_the_red_dot_ends_as_a_head_that_goes_down_where_the_sheet_does(module, tmp_path):
    """No hand-made heights in between: the photos are drawn where redot.DotModel puts the dot on a
    tilted surface, the routine reads them, the fit makes the slope, the mode follows it, and the
    emitter's Z is lower on the side where the surface is lower."""
    from lhp_pkg import redot
    from test_closeup_plugin import _dot_photo
    from test_door import measuring as machine
    p, rig, lights = machine(module, tmp_path)
    p._map = None                                              # no probed map: readings in the machine's own frame
    dm = redot.DotModel(10.11, 65707.8, 3.52, 641.0, 0.0, (19.4, -0.4, 0.0), (-0.5209, 0.0141, -0.8535), (100, 180))
    tilt_x, tilt_y = -0.004, 0.003                             # the sheet drops towards +X and rises towards +Y

    def surface(x, y):
        return tilt_x * (x - 150.0) + tilt_y * (y - 150.0)

    def pair(config, x, y, z):                                 # the head is at x, y, z: where its dot lands, and how high
        p._moving_check()
        dx, dy = dm.offset(z, 0.0)
        h = surface(x + dx, y + dy)
        column = dm.a + dm.b / (z + dm.c - h)                  # the photo column at which DotModel.height gives h
        assert dm.height(z, column) == pytest.approx(h, abs=1e-9)
        return _dot_photo(column), _dot_photo(column, on=False)
    p._dot_pair = pair
    c = p._api_bed_plane_measure(dict(x0=60, y0=80, x1=200, y1=240, clear=True))["candidate"]
    assert c["n"] == 9 and c["x"] == pytest.approx(-0.4, abs=0.08) and c["y"] == pytest.approx(0.3, abs=0.08)
    assert c["x"] < 0 < c["y"] and c["rms"] < 0.1
    p._api_bed_plane_use(dict(confirm=True))
    p._grbl = gb.Bridge(BridgeSender())
    p._api_bed_plane_follow(dict(on=True, confirm=True))
    p._api_bridge_mode(dict(mode="flat", height=0))
    e = p._grbl.emitter

    def z_written(u, v):
        e.forget()
        line = e.emit(dict(u=u, v=v, g=0, fire=False, power=0.0, minutes=None))[-1]
        return float(line.split(" Z")[1].split()[0])
    low_side, high_side, middle = z_written(220.0, 60.0), z_written(40.0, 260.0), z_written(130.0, 160.0)
    assert low_side < middle < high_side                       # down where the sheet is lower, up where it is higher
    # and by about what the sheet does between those two places: -0.4 * 1.8 - 0.3 * 2.0 = -1.32 mm
    assert low_side - high_side == pytest.approx(tilt_x * 180.0 - tilt_y * 200.0, abs=0.3)


# -- the ladder, with a place that cannot be right --------------------------------------------------------

def test_a_ladder_on_the_slope_gets_the_same_checks_as_the_mode(module, tmp_path, monkeypatch):
    p, rig = ladder_rig(module, tmp_path, monkeypatch, **REAL)
    p._api_bed_plane_set(dict(SLOPE, anchor=MIDDLE))
    p._api_bed_plane_follow(dict(on=True, confirm=True))
    assert p._focus_ladder(dict(x=20, y=300))["followed"] is True
    p._api_bed_plane_follow(dict(on=False))
    p._api_bed_plane_anchor(dict(x=0.0, y=340.0, confirm=True))
    p._settings.values["bed_plane_follow"] = True
    with pytest.raises(ValueError, match="1.65 mm lower at LightBurn X318 Y0 than where it was set"):
        p._focus_ladder(dict(x=20, y=300))
    write_file(p, module, stored=dict(ax=-0.0025, ay=0.0025, centre=[162.0, 185.0], source="red dot", frame=[350.0, 330.0]),
               anchor=dict(at=[-380.0, 2000.0], source="hand", frame=[350.0, 330.0]))
    text, code = p.focus_ladder_gcode()
    assert code == 400 and "is outside the work area" in text


def test_use_this_focus_refuses_a_ladder_that_cannot_have_lain_in_the_work_area(module, tmp_path, monkeypatch):
    p, rig = ladder_rig(module, tmp_path, monkeypatch, module_gap=2.0)
    with pytest.raises(ValueError, match=r"line 11 of that ladder \(LightBurn X385.0 Y270.0\) is outside the work area "
                                         r"\(X-2 to X318, Y0 to Y350\). Nothing was changed: say where line 1 started"):
        p._api_focus_ladder_use(dict(USE, x=380.0))
    assert p._settings.values["laser_modules"] == "10W = 8.6, 0, 0" and not os.path.exists(os.path.join(str(tmp_path), "bed_plane.json"))
