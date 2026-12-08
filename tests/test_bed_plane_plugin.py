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

COMMANDS = ("bed_plane_measure", "bed_plane_use", "bed_plane_discard", "bed_plane_follow", "bed_plane_set")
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
        assert status(p.on_api_command, name, dict(SLOPE, on=True, **AREA)) == 403, name
    assert p._settings.values["bed_plane_follow"] is False and rig.machine.sent.count("G28") == 0
    assert not [c for c in rig.machine.sent if c.split()[0] in ("G0", "G1", "M3", "M4")]


def test_a_typed_slope_is_range_checked_and_needs_the_place_where_the_focus_is_right(module, tmp_path):
    p, rig = flat(module, tmp_path)
    for bad, said in ((dict(SLOPE, ax=1.2), r"ax \(the slope in X\) is 1.2: it must be from -1 to 1 mm per 100 mm"),
                      (dict(SLOPE, ay=-1.01), r"ay \(the slope in Y\) is -1.01: it must be from -1 to 1 mm per 100 mm"),
                      (dict(SLOPE, ax=None), r"ax \(the slope in X\)"),
                      (dict(SLOPE, ay="nan"), r"ay \(the slope in Y\)"),
                      (dict(SLOPE, anchor=[160.0]), "anchor"),
                      (dict(SLOPE, anchor="160,170"), "anchor"),
                      (dict(SLOPE, anchor=[160.0, 400.0]), r"outside the work area \(X-2 to X318, Y0 to Y350\)"),
                      (dict(SLOPE, anchor=None), "say where the focus is right: anchor"),
                      (dict(SLOPE, confirm="yes"), "has to be confirmed")):
        with pytest.raises(ValueError, match=said):
            p._api_bed_plane_set(bad)
    assert not os.path.exists(os.path.join(str(tmp_path), "bed_plane.json"))
    out = p._api_bed_plane_set(dict(SLOPE, ax=1.0, ay=-1.0))["bed_plane"]["stored"]
    assert (out["x"], out["y"], out["anchor"], out["anchor_source"], out["source"]) == (
        1.0, -1.0, [160.0, 170.0], "given with the slope", "typed")
    saved = stored_file(tmp_path)
    assert saved["stored"]["ax"] == 0.01 and saved["stored"]["frame"] == [350.0, 330.0]      # mm per mm, and the travel it was stored in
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
    # the red dot's own focus command hands the place over
    asked = []
    p._dot_bed_focus = lambda config: (22.2, "bed")
    p._api_dot_measure = lambda data: dict(height=2.7, lb=[214.0, 38.0])
    real, p._api_bridge_mode = p._api_bridge_mode, lambda data: asked.append(data) or real(data)
    p._api_dot_focus(dict(x=214, y=38))
    assert asked == [dict(mode="flat", focus_z=24.9, anchor=[214.0, 38.0])]
    assert p._grbl.context.plane[2:] == (216.0, 38.0)
    # a focus Z with no place is taken as right at the stored anchor, and the description says where
    out = real(dict(mode="flat", focus_z=24.9))
    assert p._grbl.context.plane[2:] == (162.0, 170.0) and "focus right at LightBurn X160.0 Y170.0 (given with the slope)" in out["describe"]
    for bad in ([40.0], "40,300", [40.0, float("nan")], [40.0, 5000.0]):
        with pytest.raises(ValueError, match="anchor"):
            real(dict(mode="flat", focus_z=24.9, anchor=bad))


def test_a_probe_here_focus_is_anchored_where_the_pin_touched(module, tmp_path):
    import time
    p, rig = following(module, tmp_path, laser_modules="10W = 8.6, 3.0, -4.0")
    p._here["points"].append(dict(x=100.0, y=200.0, z=16.0, machine_z=16.0, time=time.time()))
    out = p._api_bridge_mode(dict(mode="flat"))
    # the head position that puts the beam where the pin touched: the pin is dx, dy from the beam
    assert p._grbl.context.plane[2:] == (103.0, 196.0) and p._grbl.context.focus_z == pytest.approx(24.6)
    assert "(the Probe here point)" in out["describe"]


def test_the_mode_is_refused_when_the_lowest_corner_would_put_the_module_at_z0(module, tmp_path):
    p, rig = flat(module, tmp_path, read=False, flat_bed_z=2.0)                 # the bed's focus Z10.6, the module gap 10
    p._api_bed_plane_set(dict(SLOPE))
    p._api_bed_plane_follow(dict(on=True, confirm=True))       # the travel is not read yet: checked when the mode is set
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
    # and with the travel known the switch itself refuses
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
    seen = []

    def read(config, ctx, model, dm, target, z, h_guess):
        n = len(seen)
        seen.append((target, z))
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
    (dict(ax=0.013), r"the slope in X would be \+1.30 mm per 100 mm, beyond \+/-1"),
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
    with pytest.raises(ValueError, match="the enclosure door is open, and the bed slope measurement moves the head by itself"):
        p._api_bed_plane_measure(dict(x0=60, y0=80, x1=200, y1=240, clear=True))
    assert not [c for c in rig.machine.sent if c.startswith("G0")] and lights == []
    rig.machine.door = "closed"

    def stop_at_the_third(machine_, command):
        if command.startswith("G0 X") and len([c for c in machine_.sent if c.startswith("G0 X")]) == 3:
            p._api_abort({})
    rig.machine.hooks.append(stop_at_the_third)
    with pytest.raises(ValueError, match="the bed slope measurement was stopped: stopped by the user"):
        p._api_bed_plane_measure(dict(x0=60, y0=80, x1=200, y1=240, clear=True))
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
    assert card["limits"] == dict(slope=1.0, rms=0.3, reject=0.5, readings=6, span=100.0, grid=[2, 5], grid_default=3,
                                  z=100.0)
    stored = card["stored"]
    assert (stored["x"], stored["y"], stored["across"], stored["stale"]) == (-0.25, 0.25, 1.68, None)
    assert stored["time"] > 0 and stored["readings"] == [] and stored["rms"] is None
    assert bedplane.SLOPE_LIMIT == 1.0 and bedplane.REJECT_MM == 0.5 and bedplane.RMS_LIMIT == 0.3
