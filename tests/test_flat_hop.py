"""Flat mode's lift on long moves, and the option to switch it off (the flat_hop setting).

In flat mode a beam-off travel of 30 mm or more goes up 80 mm, across and down: at focus height
the laser module is a few millimetres above the work and drags across anything taller beside it
(2026-11-22: LightBurn's finish move crossed a 50 mm tape roll). It costs about 12 s a move, so
the owner may switch it off with a box beside Arm the laser, after a question that says what
will be hit. What must hold with it off: the first move after a mode change or a stop still goes
up before it goes across, a marked obstacle is still lifted over, the page keeps saying that the
lift is off, and nothing changes in the middle of a job.
"""
import os
import re

import pytest

from helpers import Rig
from test_grbl_bridge import Clock, feed, rig
from test_plugin import BridgeSender, make_plugin, module  # noqa: F401  (module is a fixture)
from lhp_pkg import grbl_bridge as gb
from lhp_pkg import rotary_gcode as rg
from lhp_pkg import settings

ROOT = os.path.join(os.path.dirname(__file__), os.pardir)
PACKAGE = os.path.join(ROOT, "octoprint_laserheightprobe")
WARNING = "No lift on long moves: keep the bed clear of anything taller than the work"
ROLL = dict(box=[90.0, 0.0, 110.0, 20.0], name="a tape roll", top=50.0)


def _mv(u, v, g=0, fire=False, power=0.0, minutes=None):
    return dict(u=u, v=v, g=g, fire=fire, power=power, minutes=minutes)


def _read(*parts):
    with open(os.path.join(*parts)) as handle:
        return handle.read()


def flat(module, tmp_path, **values):
    rig_ = Rig()
    rig_.machine.rotary = False
    p = make_plugin(module, rig_, tmp_path)
    p._grbl = gb.Bridge(BridgeSender())
    p._settings.values.update(laser_modules="10W = 8.6, 0, 0", flat_bed_z=13.6)
    p._settings.values.update(values)
    return p, rig_


def armed(module, tmp_path, **values):
    p, rig_ = flat(module, tmp_path, **values)
    rig_.machine.security, rig_.machine.roll = 0, 1
    p._door = (0.0, "closed")
    p._api_bridge_mode(dict(mode="flat", height=0, laser=True))
    return p, rig_


# -- the emitter -----------------------------------------------------------------------------------

def test_a_long_travel_still_lifts_unless_the_lift_is_switched_off():
    e = rg.FlatEmitter(21.4)
    assert e.hop is True
    e.emit(_mv(230.0, 120.0))
    assert e.emit(_mv(130.0, 120.0)) == ["G0 Z101.400 F1200", "G0 X130.000 Y120.000 F3000", "G0 Z21.400 F600"]
    assert gb.FlatContext(21.4).emitter().hop is True and settings.DEFAULTS["flat_hop"] is True


def test_with_the_lift_off_a_100_mm_travel_is_one_move_at_focus_height():
    e = rg.FlatEmitter(21.4, hop=False)
    e.emit(_mv(230.0, 120.0))
    assert e.emit(_mv(130.0, 120.0)) == ["G0 X130.000 Y120.000 Z21.400 F3000"]        # exactly like a short one
    assert e.emit(_mv(140.0, 120.0)) == ["G0 X140.000 Y120.000 Z21.400 F3000"]
    assert e.emit(_mv(0.0, 300.0)) == ["G0 X0.000 Y300.000 Z21.400 F3000"]            # LightBurn's finish move too
    # the burns are what they were
    burn = e.emit(_mv(10.0, 300.0, g=1, fire=True, power=76, minutes=10.0 / 1200))
    lifted = rg.FlatEmitter(21.4)
    lifted.emit(_mv(0.0, 300.0))
    assert burn == lifted.emit(_mv(10.0, 300.0, g=1, fire=True, power=76, minutes=10.0 / 1200))


def test_with_the_lift_off_the_first_move_still_goes_up_before_it_goes_across():
    e = rg.FlatEmitter(21.4, hop=False)
    assert e.emit(_mv(230.0, 120.0))[:3] == ["G0 Z200.000 F1200", "G0 X230.000 Y120.000 F3000", "G0 Z21.400 F600"]
    e.emit(_mv(130.0, 120.0))
    e.forget()                                                   # something else moved the head
    assert e.emit(_mv(30.0, 120.0))[:3] == ["G0 Z200.000 F1200", "G0 X30.000 Y120.000 F3000", "G0 Z21.400 F600"]
    assert rg.FlatEmitter(21.4, hop=False).emit(_mv(230.0, 120.0)) == rg.FlatEmitter(21.4).emit(_mv(230.0, 120.0))


def test_with_the_lift_off_a_travel_across_a_marked_obstacle_still_lifts_over_it():
    e = rg.FlatEmitter(21.4, hop=False, obstacles=[ROLL])
    e.emit(_mv(10.0, 100.0))
    assert e.emit(_mv(250.0, 100.0)) == ["G0 X250.000 Y100.000 Z21.400 F3000"]        # clear of the roll: stays down
    e.emit(_mv(250.0, 10.0))
    assert e.emit(_mv(10.0, 10.0)) == ["G0 Z101.400 F1200", "G0 X10.000 Y10.000 F3000", "G0 Z21.400 F600"]
    with pytest.raises(rg.TranslateError, match="a tape roll"):
        e.emit(_mv(100.0, 10.0))                                 # coming down onto it is refused, as before
    short = rg.FlatEmitter(21.4, hop=False, obstacles=[ROLL])
    short.emit(_mv(30.0, 10.0))
    with pytest.raises(rg.TranslateError, match="a tape roll"):
        short.emit(_mv(50.0, 10.0))                              # a short move into it at focus height: refused, as before


# -- the bridge ------------------------------------------------------------------------------------

def test_with_the_lift_off_the_first_move_after_a_mode_set_and_after_a_stop_still_rises_first():
    clock = Clock()
    ctx = gb.FlatContext(37.7, laser_until=None, clock=clock, hop=False)
    clock, sender, bridge, session, written = rig(ctx)
    sender.where = (10.0, 10.0, 37.7, 0.0)

    def moves(text):
        before = len(sender.lines)
        assert [r for t, r in feed(session, bridge, clock, [text])] == ["ok"] * text.count(b"\n")
        return [l.split(" ;")[0] for l, counted in sender.lines[before:] if l.startswith(("G0", "G53"))]
    first = moves(b"G90\nG0 X150 Y100\n")
    assert first[0] == "G53" and first[1].startswith("G0 Z") and float(first[1].split()[1][1:]) >= 37.7 + 80.0
    assert first[2:4] == ["G0 X150.000 Y100.000 F3000", "G0 Z37.700 F600"]
    assert moves(b"G0 X20 Y100\n") == ["G0 X20.000 Y100.000 Z37.700 F3000"]           # 130 mm, at focus height
    bridge.reset()                                               # LightBurn's Stop
    again = moves(b"G90\nG0 X150 Y100\n")
    assert again[0] == "G53" and again[1].startswith("G0 Z") and again[2] == "G0 X150.000 Y100.000 F3000"


def test_the_lift_is_switched_between_jobs_without_setting_the_mode_again():
    clock = Clock()
    ctx = gb.FlatContext(37.7, laser_until=clock.t + 900, clock=clock, describe="flat: focus Z37.700 (bed)")
    clock, sender, bridge, session, written = rig(ctx)
    feed(session, bridge, clock, [b"G90\nG0 X150 Y100\n"])
    emitter, gen = bridge.emitter, bridge.gen
    with pytest.raises(gb.BridgeError):
        bridge.set_hop(False)                                    # the head is still on its way down: not idle
    clock.t += 60.0
    assert bridge.set_hop(False) is True
    assert bridge.emitter is emitter and bridge.gen == gen and bridge.context is ctx   # the same mode, in place
    assert ctx.laser_until is not None and emitter.prev is not None                    # still armed, position kept
    assert ctx.hop is False and ctx.emitter().hop is False
    assert ctx.describe == "flat: focus Z37.700 (bed), no lift on long moves (keep the bed clear of anything taller than the work)"
    before = len(sender.lines)
    feed(session, bridge, clock, [b"G0 X20 Y100\n"])
    assert [l for l, c in sender.lines[before:]] == ["G0 X20.000 Y100.000 Z37.700 F3000"]
    clock.t += 60.0
    assert bridge.set_hop(True) is True and ctx.describe == "flat: focus Z37.700 (bed)"
    before = len(sender.lines)
    feed(session, bridge, clock, [b"G0 X150 Y100\n"])
    assert [l for l, c in sender.lines[before:]] == ["G0 Z117.700 F1200", "G0 X150.000 Y100.000 F3000", "G0 Z37.700 F600"]


def test_the_bridge_refuses_to_change_the_lift_during_a_job():
    clock = Clock()
    ctx = gb.FlatContext(37.7, laser_until=clock.t + 900, clock=clock)
    clock, sender, bridge, session, written = rig(ctx)
    assert session.handle("(lhp mode=flat)") == "ok"             # the job's marker: a job until its M2
    for line in ("G90", "M4", "G0 X50 Y50", "G1 X60 S100 F1200"):
        assert session.handle(line) == "ok"
    with pytest.raises(gb.BridgeError, match="running a job"):
        bridge.set_hop(False)
    while bridge.pump():
        pass
    clock.t += 3600.0                                            # its queue has run dry, its M2 has not come
    assert bridge.state() == "Idle"
    with pytest.raises(gb.BridgeError, match="running a job"):
        bridge.set_hop(False)
    assert ctx.hop is True and bridge.emitter.hop is True
    assert session.handle("M5") == "ok" and session.handle("M2") == "ok"
    while bridge.pump():
        pass
    clock.t += 60.0
    assert bridge.set_hop(False) is True and bridge.emitter.hop is False
    # held (paused) and in alarm: not idle either
    bridge.set_hop(True)
    bridge.paused = True
    with pytest.raises(gb.BridgeError, match="running a job"):
        bridge.set_hop(False)
    bridge.paused = False
    bridge.lock_out("taking a close-up")                        # the plugin is moving the head itself
    with pytest.raises(gb.BridgeError, match="OctoBurn is taking a close-up: change the lift on long moves when it has finished"):
        bridge.set_hop(False)
    bridge.lock_release()
    bridge.fault("the link was lost", resync=False)
    with pytest.raises(gb.BridgeError, match="holds an alarm: clear it first"):
        bridge.set_hop(False)
    assert ctx.hop is True and bridge.emitter.hop is True


def test_the_lift_option_is_flat_modes_only():
    clock, sender, bridge, session, written = rig()
    assert bridge.set_hop(False) is False                        # no mode: nothing to change
    from test_grbl_bridge import rotary
    ctx, _ = rotary()
    bridge.set_context(ctx)
    assert bridge.set_hop(False) is False and not hasattr(ctx, "hop")
    import inspect
    from lhp_pkg import surface_bridge, surface_plan
    for source in (inspect.getsource(surface_bridge), inspect.getsource(surface_plan)):
        assert "flat_hop" not in source and ".hop" not in source   # surface mode keeps its own travel logic


# -- the setting -----------------------------------------------------------------------------------

def test_the_setting_is_a_yes_or_no_that_is_set_on_the_burn_tab_only(module, tmp_path):
    assert settings.DEFAULTS["flat_hop"] is True and "flat_hop" in settings.BOOLEANS
    assert "Lift the head on long moves" in settings.INTERNAL["flat_hop"]
    assert settings.routine_config(dict(flat_hop="false"), require_heights=False)["flat_hop"] is False
    assert settings.routine_config(dict(flat_hop=True), require_heights=False)["flat_hop"] is True
    assert settings.routine_config({}, require_heights=False)["flat_hop"] is True
    # a settings dialog cannot switch it off: no question was asked there, and the mode would not hear of it
    p, _ = flat(module, tmp_path)
    p.on_settings_save(dict(flat_hop=False, map_tolerance=0.4))
    assert p._settings.values["flat_hop"] is True and p._settings.values["map_tolerance"] == 0.4
    assert "laserheightprobe.flat_hop" not in _read(PACKAGE, "templates", "laserheightprobe_settings.jinja2")
    assert module.LaserHeightProbePlugin.COMMAND_PERMISSIONS["flat_hop"] == "PROBE"


# -- the command -----------------------------------------------------------------------------------

def test_switching_the_lift_off_has_to_be_confirmed(module, tmp_path):
    p, _ = armed(module, tmp_path)
    for data in (dict(on=False), dict(on=False, confirm="yes"), dict(on=False, confirm=1)):
        with pytest.raises(ValueError, match='untick "Lift the head on long moves" on the Burn tab and answer OK'):
            p._api_flat_hop(data)
    for bad in (None, "false", 0, "off"):
        with pytest.raises(ValueError, match="must be true or false"):
            p._api_flat_hop(dict(on=bad, confirm=True))
    assert p._settings.values["flat_hop"] is True and p._grbl.context.hop is True
    out = p._api_flat_hop(dict(on=False, confirm=True))
    assert out["flat_hop"] is False and p._settings.values["flat_hop"] is False
    assert p._api_flat_hop(dict(on=True))["flat_hop"] is True    # switching it back on asks nothing
    assert p._settings.values["flat_hop"] is True


def test_switching_the_lift_off_tells_the_set_mode_and_leaves_it_armed(module, tmp_path):
    p, rig_ = armed(module, tmp_path)
    context, emitter = p._grbl.context, p._grbl.emitter
    sent = len(rig_.machine.sent)
    out = p._api_flat_hop(dict(on=False, confirm=True))
    assert p._grbl.context is context and p._grbl.emitter is emitter and context.laser_until is not None
    assert emitter.hop is False and context.hop is False
    assert len(rig_.machine.sent) == sent and p._grbl.sender.lines == []               # nothing was sent, nothing moved
    assert out["describe"] == context.describe and "no lift on long moves" in out["describe"]
    assert any(WARNING in line for line in p._log)
    status = p._status_light()
    assert status["flat_hop"] is False and "no lift on long moves" in status["bridge"]["describe"]
    assert [c for c in status["ready"] if c["key"] == "lift"] == [dict(
        key="lift", level="warn", text=WARNING + ". Marked obstacles are still lifted over.", fix=None)]
    e = context.emitter()
    e.emit(_mv(230.0, 120.0))
    assert e.emit(_mv(130.0, 120.0)) == ["G0 X132.000 Y120.000 Z22.200 F3000"]        # LightBurn X130 + the beam offset
    p._api_flat_hop(dict(on=True))
    status = p._status_light()
    assert status["flat_hop"] is True and "no lift" not in status["bridge"]["describe"]
    assert not any(c["key"] == "lift" for c in status["ready"]) and emitter.hop is True
    assert any("lifts the head on long moves again" in line for line in p._log)


def test_a_flat_mode_set_with_the_lift_off_says_so_in_its_description_and_the_log(module, tmp_path):
    p, _ = flat(module, tmp_path, flat_hop=False)
    assert p._status_light()["flat_hop"] is False                # before any mode: what the next flat mode will do
    out = p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context.hop is False and p._grbl.emitter.hop is False
    note = ", no lift on long moves (keep the bed clear of anything taller than the work)"
    assert out["describe"].startswith("flat: focus Z22.200 (") and out["describe"].endswith(note)
    assert any("LightBurn bridge: flat: focus Z22.200" in line and note in line for line in p._log)
    # the page takes the description apart with this pattern: the note comes through as its last sentence
    js = _read(PACKAGE, "static", "js", "laserheightprobe.js")
    pattern = re.search(r"var FLAT_LINE = /(.*)/;", js).group(1)
    assert re.match(pattern, out["describe"]).group(9) == note
    dry = p._api_bridge_mode(dict(mode="flat", height=0, dry_run=True))
    assert note in dry["describe"] and dry["describe"].endswith("(DRY RUN: every burn at S0)")
    with_lift, _ = flat(module, tmp_path / "lift")
    out = with_lift._api_bridge_mode(dict(mode="flat", height=0))
    assert "lift" not in out["describe"] and with_lift._grbl.emitter.hop is True
    assert with_lift._status_light()["flat_hop"] is True


def test_the_lift_cannot_be_changed_while_a_job_is_running(module, tmp_path):
    p, _ = armed(module, tmp_path)
    p._grbl.job = dict(mode="flat")                              # LightBurn's job marker is open
    with pytest.raises(ValueError, match="LightBurn is running a job or a jog: change the lift on long moves when it is idle"):
        p._api_flat_hop(dict(on=False, confirm=True))
    p._grbl.job = None
    state = p._grbl.state
    p._grbl.state = lambda: "Run"
    with pytest.raises(ValueError, match="LightBurn is running a job or a jog"):
        p._api_flat_hop(dict(on=False, confirm=True))
    p._grbl.state = state
    p._running = lambda: True                                    # a probe job of the plugin's own
    with pytest.raises(ValueError, match="a job is running: change the lift on long moves when it has finished"):
        p._api_flat_hop(dict(on=False, confirm=True))
    del p._running
    assert p._settings.values["flat_hop"] is True and p._grbl.context.hop is True and p._status_light()["flat_hop"] is True
    assert p._api_flat_hop(dict(on=False, confirm=True))["flat_hop"] is False


def test_with_no_flat_mode_set_the_choice_is_kept_for_the_next_one(module, tmp_path):
    p, _ = flat(module, tmp_path)
    out = p._api_flat_hop(dict(on=False, confirm=True))
    assert out == dict(ok=True, flat_hop=False, describe=None) and p._settings.values["flat_hop"] is False
    p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context.hop is False
    off, _ = flat(module, tmp_path / "off")                      # and with the bridge switched off in the settings
    off._grbl = None
    assert off._api_flat_hop(dict(on=False, confirm=True))["flat_hop"] is False


# -- the page --------------------------------------------------------------------------------------

def _tab():
    return _read(PACKAGE, "templates", "laserheightprobe_tab.jinja2")


def _js():
    return _read(PACKAGE, "static", "js", "laserheightprobe.js")


def test_the_box_is_on_the_laser_card_beside_the_arm_button_and_shows_what_the_server_says():
    tab = _tab()
    card = tab[tab.index('id="lhp-go-laser"'):tab.index('id="lhp-go-purifier"')]
    assert card.index("click: uiArm,") < card.index("click: uiSetFlatHop")
    box = re.search(r"<label class=\"checkbox[^>]*>\s*(<input[^>]*>)\s*(.*?)</label>", card, re.S)
    assert box.group(2).strip() == "Lift the head on long moves (80 mm up, across, down)"
    # one way: the tick follows the status, a click only asks the server (and is refused while a job runs)
    assert 'data-bind="checked: uiFlatHop(), click: uiSetFlatHop, enable: canProbe() && !running()"' in box.group(1)
    js = _js()
    assert "self.uiFlatHop = ko.observable(true);" in js         # ticked until the status says otherwise
    from test_js import _function
    assert "self.uiFlatHop(data.flat_hop !== false);" in _function(js, "applyState")
    assert re.search(r"<!-- ko ifnot: rotaryOn -->\s*<label class=\"checkbox[^>]*>\s*<input[^>]*uiSetFlatHop", card)


def test_unticking_the_box_asks_first_and_says_what_will_be_hit():
    from test_js import _function
    body = re.sub(r'"\s*\+\s*"', "", re.sub(r"\s+", " ", _function(_js(), "uiSetFlatHop")))
    assert "var on = !self.uiFlatHop();" in body
    assert ('if (!on && !window.confirm("With this off the head stays at burning height for every move, a few millimetres '
            'above the work. Anything on the bed taller than the work (clamps, weights, a tape roll, the edge of a fixture) '
            'will be hit. Keep the bed clear.")) return false;') in body
    assert body.index("window.confirm(") < body.index('command("flat_hop", {on: on, confirm: !on})')
    assert ".fail(fail(self.laserMessage))" in body and "PNotify" not in body
    assert body.rstrip().endswith("return false;")               # the tick itself never moves on a click


def test_while_the_lift_is_off_the_warning_stays_up_by_the_arm_button_in_the_armed_bar_and_on_every_tab():
    tab, js = _tab(), _js()
    assert 'self.uiNoLiftText = "%s.";' % WARNING in js
    assert 'return !self.uiFlatHop() && (self.bridge() || {}).mode === "flat";' in js
    card = tab[tab.index('id="lhp-go-laser"'):tab.index('id="lhp-go-purifier"')]
    line = re.search(r'<p class="lhp-preview text-warning"[^>]*data-bind="visible: !uiFlatHop\(\)">(.*?)</p>', card, re.S).group(1)
    assert 'data-bind="text: uiNoLiftText"' in line and "fa-exclamation-triangle" in line
    assert "it still lifts over an obstacle marked on the Camera tab" in re.sub(r"\s+", " ", line)
    bar = re.search(r'<div class="lhp-bar lhp-bar-armed"[^>]*>(.*?)</div>', tab, re.S).group(1)
    assert 'data-bind="visible: uiNoLift, text: uiNoLiftText"' in bar
    for name in ("laserheightprobe_sidebar.jinja2", "laserheightprobe_control.jinja2"):
        source = _read(PACKAGE, "templates", name)
        assert ('<div class="text-warning" data-bind="visible: uiNoLift"><i class="fas fa-exclamation-triangle"></i> '
                '<span data-bind="text: uiNoLiftText"></span></div>') in source, name


def test_the_documents_say_what_the_lift_is_and_how_to_switch_it_off():
    readme = re.sub(r"\s+", " ", _read(ROOT, "README.md"))
    assert "(`flat_hop`)" in readme and "Lift the head on long moves" in readme
    guide = re.sub(r"\s+", " ", _read(ROOT, "docs", "USER_GUIDE.md").replace("\n> ", "\n"))   # a quoted block's line starts
    for said in ("Lift the head on long moves", "80 mm", "tape roll", WARNING):
        assert said in guide, said
    trouble = _read(ROOT, "docs", "TROUBLESHOOTING.md")
    assert "The head goes up between shapes" in trouble and "Lift the head on long moves" in trouble
    # the page of what OctoBurn does by itself no longer calls the lift fixed
    why = _read(ROOT, "docs", "WHY_IT_DOES_THAT.md")
    entry = why[why.index("### The head goes up between shapes"):why.index("### The head goes up before the first move")]
    entry = re.sub(r"\s+", " ", entry)
    assert "**Change it:** fixed" not in entry and "Lift the head on long moves" in entry and "keep the bed clear" in entry
