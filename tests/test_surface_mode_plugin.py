"""Surface mode through the plugin (#87): how it is entered from the stored height map, what is
refused, the printer's bed levelling around it, and the plugin's own stops (Disarm, the door, the
link guard, LightBurn's Stop) in the middle of a surface job, compared with flat mode.

The plugin runs on the fake Snapmaker (fakes.py) with the real bridge on its own sender, as in
test_bridge_plugin.py.
"""
import re
import time

import pytest

np = pytest.importorskip("numpy")          # skipped, not a collection error, where numpy is not installed

from helpers import Rig
from test_bridge_plugin import Hooked, send
from test_plugin import make_plugin, module  # noqa: F401  (module is a fixture)

OFFSET = 8.6                                 # the 10W's focus offset in these tests (focus Z - surface Z)
BEAM = (2.0, 0.0)                            # bridge_offset_x, _y (the default); the 10W's dx, dy are 0


def ramp(x, y):
    """The object: surface Z (the probe's frame) at machine X, Y; 2.9 degrees up along X."""
    return 10.0 + 0.05 * (x - 120.0)


def plugin(module, tmp_path, built=True, **settings):
    """A plugin on the fake machine, homed a minute ago, with the real bridge on its own sender and
    (built) an 11 x 11 height map of the ramp made since: (plugin, rig, printer)."""
    from lhp_pkg import grbl_bridge
    rig = Rig()
    rig.machine.rotary = False
    p = make_plugin(module, rig, tmp_path)
    printer = p._printer = Hooked(p)
    p._grbl = grbl_bridge.Bridge(module._OctoSender(p), logger=p._logger)
    p._settings.values.update(laser_modules="10W = %g, 0, 0" % OFFSET, flat_bed_z=13.6, surface_mode_enabled=True)
    p._settings.values.update(settings)
    p._homed, p._homed_at = True, time.time() - 60.0
    if built:
        p._last = dict(points=[dict(x=100.0 + 10 * i, y=100.0 + 10 * j, z=ramp(100.0 + 10 * i, 0),
                                    focus=ramp(100.0 + 10 * i, 0) + OFFSET)
                               for i in range(11) for j in range(11)],
                       machine_shift=[0.0, 0.0], complete=True, module="10W")
        p._api_map_build({})
    return p, rig, printer


def motions(lines):
    """(line, words) of each motion line."""
    out = []
    for line in lines:
        if line.startswith(("G0", "G1")):
            out.append((line, dict((k, float(v)) for k, v in re.findall(r"\b([XYZSF])(-?[\d.]+)", line.split(";")[0]))))
    return out


def burned(printer, since=0):
    """Machine (x, y, z) at the end of every powered line sent since the mark."""
    pos, out = [None, None, None], []
    for line, w in motions(printer.lines(since)):
        pos = [w.get("X", pos[0]), w.get("Y", pos[1]), w.get("Z", pos[2])]
        if w.get("S", 0) > 0:
            out.append(tuple(pos))
    return out


JOB = ("(lhp head=10W mode=flat)", "G90", "M4", "G0 X120 Y150", "G1 X170 S100 F600", "M5")


def armed(p):
    """The laser armed for the mode that is set (the owner's action, in the tests by hand)."""
    p._grbl.context.laser_until = time.monotonic() + 600


# -- entering the mode ---------------------------------------------------------------------------

def test_surface_mode_follows_the_stored_map_with_the_fitted_modules_focus_offset(module, tmp_path):
    p, rig, printer = plugin(module, tmp_path)
    out = p._api_bridge_mode(dict(mode="surface"))
    assert out["mode"] == "surface" and p._grbl.context.mode == "surface"
    assert out["describe"].startswith("Surface mode: following the height map (11 x 11 points, built %s)"
                                      % time.strftime("%H:%M", time.localtime(p._map["created"])))
    lowest = ramp(100.0, 0)
    assert p._grbl.context.focus_z == pytest.approx(lowest + OFFSET)
    assert "focus Z%.3f on its lowest point (lowest point Z%.3f + 10W offset %.2f)" % (lowest + OFFSET, lowest, OFFSET) in out["describe"]
    armed(p)
    mark = len(printer.log)
    assert send(p, *JOB) == ["ok"] * len(JOB)
    ends = burned(printer, mark)
    assert len(ends) >= 20
    for x, y, z in ends:                                   # every burn: the ramp's Z under the beam, plus the offset
        assert z == pytest.approx(ramp(x, y) + OFFSET, abs=0.08), (x, y, z)
    assert ends[-1][0] == pytest.approx(170.0 + BEAM[0])
    ready = [c for c in p._status_light()["ready"] if c["key"] == "mode"]
    assert ready and ready[0]["text"].startswith("Surface mode: following the height map (11 x 11 points")
    assert p._bridge_status()["mode"] == "surface"


def test_another_focus_offset_for_the_fitted_module_moves_every_z_by_the_difference(module, tmp_path):
    zs = {}
    for offset in (OFFSET, OFFSET + 1.5):
        p, rig, printer = plugin(module, tmp_path / str(offset))
        p._settings.values["laser_modules"] = "10W = %g, 0, 0" % offset      # the map was made before
        p._api_bridge_mode(dict(mode="surface"))
        armed(p)
        mark = len(printer.log)
        assert send(p, *JOB) == ["ok"] * len(JOB)
        zs[offset] = [z for x, y, z in burned(printer, mark)]
    assert len(zs[OFFSET]) == len(zs[OFFSET + 1.5])
    assert [b - a for a, b in zip(zs[OFFSET], zs[OFFSET + 1.5])] == pytest.approx([1.5] * len(zs[OFFSET]), abs=1e-6)


def test_a_map_made_on_what_is_fitted_is_followed_without_adding_its_height_twice(module, tmp_path):
    # the map's heights are the machine's own Z on the fitted board: the board is already in them
    p, rig, printer = plugin(module, tmp_path, platform_height=8.5)
    assert p._map["platform"] == 8.5
    p._api_bridge_mode(dict(mode="surface"))
    assert p._grbl.context.focus_z == pytest.approx(ramp(100.0, 0) + OFFSET)
    p._api_set_platform(dict(height=0))                    # taken off: the mode is withdrawn...
    assert p._grbl.context is None
    with pytest.raises(ValueError, match="made with something 8.5 mm tall on the bed, and the bare laser platform is set now"):
        p._api_bridge_mode(dict(mode="surface"))           # ...and the map no longer holds


# -- refusals --------------------------------------------------------------------------------------

def refused(p, rig, match):
    sent = len(rig.machine.sent)
    with pytest.raises(ValueError, match=match):
        p._api_bridge_mode(dict(mode="surface"))
    assert p._grbl.context is None
    assert "M420 S0" not in rig.machine.sent[sent:]         # nothing touched the printer's levelling


def test_surface_mode_is_refused_while_its_setting_is_off(module, tmp_path):
    p, rig, printer = plugin(module, tmp_path, surface_mode_enabled=False)
    refused(p, rig, "surface mode is switched off. It is new and not yet tried on a machine")


def test_surface_mode_is_refused_with_no_map(module, tmp_path):
    p, rig, printer = plugin(module, tmp_path, built=False)
    refused(p, rig, "there is no height map to follow")


def test_surface_mode_is_refused_with_a_map_made_before_the_last_home(module, tmp_path):
    p, rig, printer = plugin(module, tmp_path)
    p.gcode_sent(None, "sent", "G28", None, "G28")          # a home since the map was made
    refused(p, rig, "the height map was made before the last home")


def test_surface_mode_is_refused_before_the_printer_has_been_homed(module, tmp_path):
    p, rig, printer = plugin(module, tmp_path)
    p._homed = False                                       # a reconnect
    refused(p, rig, "has not been homed since it connected")


def test_surface_mode_is_refused_with_a_map_made_with_something_else_on_the_bed(module, tmp_path):
    p, rig, printer = plugin(module, tmp_path)
    p._settings.values["platform_height"] = 5.0
    refused(p, rig, "made with the bare laser platform on the bed, and something 5 mm tall is set now")


def test_surface_mode_is_refused_with_the_rotary_plugged_in(module, tmp_path):
    p, rig, printer = plugin(module, tmp_path)
    rig.machine.rotary = True
    refused(p, rig, "the rotary module is attached .* for a surface job")


def test_surface_mode_is_refused_while_the_map_is_loaded_into_the_printers_mesh(module, tmp_path):
    p, rig, printer = plugin(module, tmp_path)
    p._api_map_load({})
    with pytest.raises(ValueError, match="loaded into the printer's bed mesh, which would lift the head a second time"):
        p._api_bridge_mode(dict(mode="surface"))
    assert p._grbl.context is None and rig.machine.levelling is True   # the loaded map keeps its levelling


# -- the printer's levelling ------------------------------------------------------------------------

def test_entering_surface_mode_switches_levelling_off_and_the_flat_height_map_path_still_works_after(module, tmp_path):
    p, rig, printer = plugin(module, tmp_path)
    n = rig.machine.mesh["n"]
    rig.machine.mesh["z"] = [[0.0] * n for _ in range(n)]
    rig.machine.levelling = True                           # left on (over a mesh that adds nothing yet)
    p._api_bridge_mode(dict(mode="surface"))
    assert rig.machine.levelling is False and "M420 S0" in rig.machine.sent
    assert any("Bed levelling switched off (M420 S0) for surface mode" in line for line in p._log)
    # back to the path where the printer follows the map: load it, flat mode on its base focus
    p._api_map_load({})
    assert rig.machine.levelling is True
    out = p._api_bridge_mode(dict(mode="flat", height=0))
    assert out["mode"] == "flat" and rig.machine.levelling is True
    assert p._grbl.context.focus_z == pytest.approx(p._map["base"]["focus"]) == pytest.approx(ramp(100.0, 0) + OFFSET)


def test_loading_the_map_into_the_printer_while_surface_mode_is_set_refuses_the_next_move(module, tmp_path):
    p, rig, printer = plugin(module, tmp_path)
    p._api_bridge_mode(dict(mode="surface"))
    assert send(p, "G90", "G0 X120 Y150") == ["ok", "ok"]
    p._api_map_load({})                                    # the firmware would now lift the head as well
    reply = send(p, "G0 X130 Y150")[0]
    assert "loaded into the printer's bed mesh" in reply and p._grbl.state() == "Alarm"
    bad = [c for c in p._status_light()["ready"] if c["key"] == "mode"]
    assert bad and bad[0]["level"] == "bad"


def test_a_home_or_a_new_map_after_surface_mode_was_set_refuses_the_next_move(module, tmp_path):
    p, rig, printer = plugin(module, tmp_path)
    p._api_bridge_mode(dict(mode="surface"))
    p._api_map_build({})                                   # made again
    assert "the height map was replaced" in send(p, "G90", "G0 X120 Y150")[1]
    p._api_bridge_mode(dict(mode="surface"))               # setting the mode again clears it
    p.gcode_sent(None, "sent", "G28", None, "G28")
    assert "homed after the height map was made" in send(p, "G90", "G0 X120 Y150")[1]


def test_a_dry_run_from_the_plugin_traces_the_job_with_no_power(module, tmp_path):
    p, rig, printer = plugin(module, tmp_path)
    out = p._api_bridge_mode(dict(mode="surface", dry_run=True))
    assert "DRY RUN" in out["describe"] and p._grbl.context.laser_until is None
    mark = len(printer.log)
    assert send(p, *JOB) == ["ok"] * len(JOB)             # not armed, yet every move is accepted
    lines = printer.lines(mark)
    assert not any(w.get("S", 0) > 0 for line, w in motions(lines)) and not any(l.startswith("M3") for l in lines)
    zs = [w["Z"] for line, w in motions(lines) if line.startswith("G1") and "Z" in w]
    assert max(zs) - min(zs) > 2.0                         # Z followed the ramp all the same


# -- the plugin's stops, mid-job, as in flat mode ------------------------------------------------------

def in_mode(module, tmp_path, kind):
    """A plugin with an armed job half run in this mode (flat at the ramp's middle, or surface)."""
    from lhp_pkg import grbl_bridge
    p, rig, printer = plugin(module, tmp_path)
    if kind == "surface":
        p._api_bridge_mode(dict(mode="surface"))
    else:
        p._grbl.set_context(grbl_bridge.FlatContext(25.0, offset_x=BEAM[0], offset_y=BEAM[1], module="10W"))
    armed(p)
    rig.machine.security, rig.machine.roll = 0, 1
    p._door = (0.0, "closed")
    assert send(p, "(lhp head=10W mode=flat)", "G90", "M4", "G0 X120 Y150", "G1 X160 S100 F300") == ["ok"] * 5   # 8 s of burn
    return p, rig, printer


def stop(p, event):
    if event == "stop":
        p._grbl.reset()
    elif event == "disarm":
        p._api_bridge_laser(dict(laser=False))
    elif event == "door":
        p._door_seen("open")
    else:
        p._link_stop()


@pytest.mark.parametrize("event", ["stop", "disarm", "door", "link guard"])
def test_stop_disarm_door_and_link_guard_end_a_surface_job_as_they_end_a_flat_one(module, tmp_path, event):
    seen = {}
    for kind in ("flat", "surface"):
        p, rig, printer = in_mode(module, tmp_path / kind, kind)
        mark = len(printer.log)
        stop(p, event)
        after = printer.log[mark:]
        state, error = p._grbl.state(), p._grbl.error
        reply = send(p, "G1 X165 S100 F300")[0]           # the rest of LightBurn's job
        seen[kind] = dict(state=state, alarm=bool(error), refused="error:" in reply,
                          m5="M5" in [c for c, tags, force in after],
                          m410=("M410", True) in [(c, force) for c, tags, force in after],
                          armed=bool(p._grbl.context and p._grbl.context.laser_until))
        assert seen[kind]["m5"] and seen[kind]["m410"], (kind, after, reply)
        # a Stop is LightBurn's own (it starts afresh); the others latch an alarm that refuses the rest
        assert seen[kind]["state"] == ("Idle" if event == "stop" else "Alarm")
        assert seen[kind]["refused"] is (event != "stop")
        assert seen[kind]["armed"] is (event == "stop")    # LightBurn's Stop keeps the arm; the others withdraw it
    assert seen["surface"] == seen["flat"]


def test_a_dry_run_can_be_raised_above_the_object_and_a_burning_run_cannot(module, tmp_path):
    p, rig, printer = plugin(module, tmp_path)
    with pytest.raises(ValueError, match="a lift is for a dry run only"):
        p._api_bridge_mode(dict(mode="surface", lift=20))
    with pytest.raises(ValueError, match="the dry run's lift"):
        p._api_bridge_mode(dict(mode="surface", dry_run=True, lift=80))
    out = p._api_bridge_mode(dict(mode="surface", dry_run=True, lift=20))
    assert "every Z raised 20 mm" in out["describe"] and "DRY RUN" in out["describe"]
    mark = len(printer.log)
    send(p, *JOB)
    zs = [w["Z"] for line, w in motions(printer.lines(mark)) if line.startswith("G1") and "Z" in w]
    xs = [w["X"] for line, w in motions(printer.lines(mark)) if line.startswith("G1") and "Z" in w]
    assert zs and all(z == pytest.approx(ramp(x, 0) + OFFSET + 20.0, abs=0.08) for x, z in zip(xs, zs))
