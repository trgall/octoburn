# coding=utf-8
"""The focus ladder on the bed (fork issue #89): the plugin's two routes and two commands.

The routes hand out a G-code file that fires the laser outside the bridge's arm, so what matters
most here is what they do NOT do: asking for the file sends nothing to the printer, sets no mode
and changes no setting. The commands change the fitted module's focus offset, which every later
burn uses, so they ask first, keep the old value and refuse while anything could be using it.

The machine is the fake Snapmaker (travel X0..320, Y0..350, Z up to 330) with the 10W fitted:
bed height 31.95, focus offset 5.75, beam offset the bridge's (2, 0) + the module's (3.6, 5.7).
"""
import json
import os
import types

import pytest

from helpers import Rig
from test_focus_ladder import codes
from test_plugin import BridgeSender, make_plugin, module  # noqa: F401  (module is a fixture)

MODULES = "10W = 5.75, 3.6, 5.7\n2W IR = , 0, 0"
USE = dict(line=11, module="10W", was=5.75, confirm=True)       # line 11 of the default ladder: 0.5 mm under


def rigged(module, tmp_path, monkeypatch, connected=True, homed=True, **settings):
    from lhp_pkg import grbl_bridge
    rig = Rig()
    rig.machine.rotary = False
    p = make_plugin(module, rig, tmp_path)
    p._grbl = grbl_bridge.Bridge(BridgeSender())
    p._settings.values.update(laser_modules=MODULES, flat_bed_z=31.95, module_gap=2.0)
    p._settings.values.update(settings)
    if connected:
        p._limits_read()                                       # what a detection at the connect reads (M211)
    p._homed = homed                                           # a G28 has gone through OctoPrint since the connect
    del rig.machine.sent[:]
    monkeypatch.setattr(module.flask, "request", types.SimpleNamespace(args={}), raising=False)
    return p, rig


def ask(module, monkeypatch, call, **args):
    """A GET of one of the two routes with these query arguments, which arrive as text."""
    monkeypatch.setattr(module.flask, "request",
                        types.SimpleNamespace(args=dict((k, str(v)) for k, v in args.items())), raising=False)
    return call()


def refusal(module, monkeypatch, p, **args):
    """Why both routes refuse these arguments: the file's plain text and the table's JSON say the same."""
    text, code = ask(module, monkeypatch, p.focus_ladder_gcode, **args)
    body, code2 = ask(module, monkeypatch, p.focus_ladder_table, **args)
    assert code == code2 == 400 and body == dict(error=text)
    assert text[0].isupper() and text.endswith(".")
    return text


def armed(p, rig):
    rig.machine.security, rig.machine.roll = 0, 1
    p._door = (0.0, "closed")
    p._api_bridge_mode(dict(mode="flat", height=0, laser=True))
    assert p._grbl.context.laser_until is not None


# -- the routes -----------------------------------------------------------------------------------

def test_the_file_is_a_download_made_from_the_live_settings_and_the_fitted_module(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch)
    out = p.focus_ladder_gcode()
    assert out.mimetype == "text/plain"
    assert out.headers == {"Content-Disposition": "attachment; filename=octoburn-focus-ladder.gcode"}
    lines = out.body.splitlines()
    assert out.body.endswith("\n") and codes(lines)[:6] == ["M5", "G53", "G90", "G21", "M211 S1", "G0 Z44.700 F1200"]
    # line 1 at LightBurn (120, 196): 5 mm of lead-in to its left, machine = LightBurn + (2 + 3.6, 0 + 5.7)
    assert codes(lines)[6:12] == ["M5", "G0 X120.600 Y201.700 F3000", "G0 Z39.700 F600", "M3 S0",
                                  "G1 X138.600 Y201.700 S77 F1200", "M5"]
    text = out.body
    assert "THIS FILE FIRES THE LASER" in text and "IT DOES NOT GO THROUGH OCTOBURN'S ARM" in text
    assert "Expected focus Z37.700 (bed Z31.95 + 10W focus offset 5.75)" in text
    assert "for the 10W." in text and "LightBurn X-5.6 to X314.4, Y-5.7 to Y344.3, Z up to Z330" in text
    assert "OctoBurn never uploads, selects or starts it" in text


def test_what_is_on_the_bed_and_the_material_both_raise_the_ladder(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch, platform_height=8.5)
    table = ask(module, monkeypatch, p.focus_ladder_table, thickness=0.4)
    assert table["focus_z"] == pytest.approx(31.95 + 8.5 + 0.4 + 5.75)
    assert table["source"] == "bed Z31.95 + 8.5 mm on the bed + 0.4 mm of material + 10W focus offset 5.75"
    assert (table["platform"], table["thickness"], table["bed_z"]) == (8.5, 0.4, 31.95)
    assert [row["z"] for row in table["rows"]] == [pytest.approx(46.6 + row["offset"]) for row in table["rows"]]


def test_the_table_has_a_row_for_each_line_and_what_use_this_focus_must_be_given_back(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch)
    table = p.focus_ladder_table()
    assert "lines" not in table and json.dumps(table)                       # the table, not the file; plain JSON
    assert [(r["n"], r["offset"], r["z"], r["y"], r["length"]) for r in table["rows"]][:2] == [
        (1, 2.0, 39.7, 196.0, 13.0), (2, 1.75, 39.45, 193.0, 10.0)]
    assert len(table["rows"]) == 13 and table["rows"][8]["expected"] is True
    assert (table["module"], table["focus_offset"]) == ("10W", 5.75)
    assert (table["count"], table["top"], table["step"], table["power"], table["feed"]) == (13, 2.0, 0.25, 30.0, 1200.0)
    assert table["homed"] is True


def test_the_query_arguments_choose_the_place_the_power_the_feed_and_the_ladder(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch)
    fine = dict(x=60, y=100, power=45, feed=3000, top=0.5, step=0.125, count=9)
    table = ask(module, monkeypatch, p.focus_ladder_table, **fine)
    assert [row["offset"] for row in table["rows"]] == [0.5, 0.375, 0.25, 0.125, 0.0, -0.125, -0.25, -0.375, -0.5]
    assert (table["rows"][0]["x_from"], table["rows"][0]["y"], table["rows"][-1]["y"]) == (55.0, 100.0, 76.0)
    assert (table["s"], table["feed"]) == (115, 3000.0)
    body = ask(module, monkeypatch, p.focus_ladder_gcode, **fine).body
    burns = [code for code in codes(body.splitlines()) if code.startswith("G1")]
    assert len(burns) == 9 and all(code.endswith("S115 F3000") for code in burns)


def test_asking_for_the_ladder_sends_nothing_to_the_printer_and_changes_nothing(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch)
    p._api_bridge_mode(dict(mode="flat", height=0))
    del rig.machine.sent[:]
    before, saves, context = dict(p._settings.values), p._settings.saves, p._grbl.context
    sender = p._grbl.sender
    queued = (list(sender.lines), list(sender.urgent_lines))
    for call in (p.focus_ladder_gcode, p.focus_ladder_table):
        assert ask(module, monkeypatch, call, thickness=0.3, power=30)
        assert ask(module, monkeypatch, call, power=500)[1] == 400              # and a refused one too
    assert rig.machine.sent == []                              # not a line: no M3, no move, not even a question
    assert (list(sender.lines), list(sender.urgent_lines)) == queued
    assert p._settings.values == before and p._settings.saves == saves
    assert p._grbl.context is context and context.laser_until is None      # the mode stays, and nothing is armed
    assert not p._running()
    assert os.listdir(str(tmp_path)) == []                     # and no file is written, uploaded or selected


def test_the_ladder_needs_a_login(module, tmp_path, monkeypatch):
    from test_routes import allow, status
    p, rig = rigged(module, tmp_path, monkeypatch)
    assert status(p.focus_ladder_gcode) == 200 and status(p.focus_ladder_table) == 200
    allow(module, monkeypatch, view=False)
    assert status(p.focus_ladder_gcode) == 403 and status(p.focus_ladder_table) == 403
    assert p.ROUTE_PERMISSIONS["/focus_ladder.gcode"] == p.ROUTE_PERMISSIONS["/focus_ladder.json"] == "VIEW"
    assert rig.machine.sent == []


def test_the_ladder_is_refused_in_plain_words_while_the_bed_height_is_not_set(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch, flat_bed_z=None)
    assert refusal(module, monkeypatch, p).startswith("The bed height is not set. Type it in Settings > OctoBurn")


def test_the_ladder_is_refused_while_the_fitted_modules_focus_offset_is_not_set(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch, selected_module="2W IR")
    assert refusal(module, monkeypatch, p).startswith("The 2W IR's focus offset is not set: set it first")
    p._settings.values["selected_module"] = "40W"              # not in the list: never another module's offset
    assert "does not know which laser module is fitted (40W)" in refusal(module, monkeypatch, p)


def test_the_ladder_is_refused_when_a_work_origin_is_known_to_be_set(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch)
    p._auto_offset = (-5.4, -5.7, -37.7)                      # what the automatic mode met when it was refused
    why = refusal(module, monkeypatch, p)
    assert "work origin set (a work offset of X-5.40 Y-5.70 Z-37.70" in why and "home the machine" in why


def test_the_file_is_not_handed_out_until_a_home_has_been_seen_and_its_header_still_says_to_home_first(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch, homed=False)
    text, code = p.focus_ladder_gcode()
    assert code == 400 and text.startswith("OctoBurn has not seen a home since the printer connected")
    assert "a work origin cannot be ruled out: home the machine from OctoPrint (G28) with the door shut" in text
    table = p.focus_ladder_table()                             # the preview still shows, and says why there is no file yet
    assert table["homed"] is False and len(table["rows"]) == 13
    assert rig.machine.sent == []                              # and OctoBurn does not home by itself for it
    p._homed = True
    body = p.focus_ladder_gcode().body                         # the file may be printed on another day: it says so itself
    assert "HOME THE MACHINE FIRST (G28 from OctoPrint): every height here is a machine Z, right only after a home." in body
    assert p.focus_ladder_table()["homed"] is True


def test_the_ladder_is_refused_until_the_machines_travel_has_been_read(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch, connected=False)
    assert "travel has not been read yet" in refusal(module, monkeypatch, p)
    assert rig.machine.sent == []                              # and it does not go and read it
    p._limits_read()
    assert p.focus_ladder_table()["bounds"] == [-5.6, -5.7, 314.4, 344.3]
    p._limits_seen = None                                      # as after a reconnect: a reading from before says nothing
    assert "travel has not been read yet" in refusal(module, monkeypatch, p)


def test_a_reconnect_forgets_the_travel_that_was_read_before_it(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch)
    assert p._limits_seen is not None
    source = open(os.path.join(os.path.dirname(__file__), os.pardir, "octoprint_laserheightprobe", "__init__.py")).read()
    forget = source[source.index("def on_event"):source.index("self._b_frame_reconnected()")]
    assert "self._frame_machine = self._kit_flag = None" in forget and "self._limits_seen = None" in forget
    assert "self._homed = False" in forget                     # and the home: the file is not handed out until the next one


def test_the_ladder_is_refused_when_the_machines_travel_is_not_the_one_the_heights_were_set_in(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch)
    rig.machine.set_kit(True)                                  # the touchscreen's kit setting: Y and Z max 15 mm lower
    p._limits_read()
    assert "the machine's travel now ends at" in refusal(module, monkeypatch, p).lower()


def test_the_ladder_is_refused_with_a_height_map_loaded_the_rotary_plugged_in_or_no_laser_fitted(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch)
    p._mesh = dict(loaded_at=1.0)
    assert refusal(module, monkeypatch, p).startswith("A height map is loaded into the printer")
    p._mesh = None
    p._detected = dict(toolhead="10W LASER", laser=True, rotary=True)
    assert refusal(module, monkeypatch, p).startswith("The rotary is plugged in")
    p._detected = dict(toolhead="DUAL EXTRUDER", laser=False, rotary=False)
    assert refusal(module, monkeypatch, p).startswith('No laser is fitted (the printer reports "DUAL EXTRUDER")')
    p._detected = dict(toolhead="10W LASER", laser=True, rotary=False)
    assert p.focus_ladder_table()["rows"]


@pytest.mark.parametrize("args, said", [
    (dict(x="nan"), "which is not a number the machine can use"), (dict(y=1e9), "it must be from -400 to 400 mm"),
    (dict(thickness=-1), "The material's thickness is -1: it must be from 0 to 150 mm"),
    (dict(thickness="thin"), "which is not a number"), (dict(power=0), "The power is 0: it must be from 1 to 100 %"),
    (dict(power=255), "it must be from 1 to 100 %"), (dict(feed=50), "The feed is 50: it must be from 100 to 6000 mm/min"),
    (dict(feed="inf"), "not a number the machine can use"), (dict(top=-1), "it must be from 0 to 5 mm"),
    (dict(step=0), "it must be from 0.05 to 1 mm"), (dict(count=2), "it must be from 3 to 41 lines"),
    (dict(count=7.5), "it must be a whole number"), (dict(count=14), "1.25 mm under the expected focus"),
    (dict(top=1.9), "whole number of 0.25 mm steps"), (dict(x=310), "outside what the laser can reach"),
    (dict(y=20), "outside what the laser can reach"),
])
def test_every_argument_is_range_checked_and_a_refused_ladder_says_why(module, tmp_path, monkeypatch, args, said):
    p, rig = rigged(module, tmp_path, monkeypatch)
    assert said in refusal(module, monkeypatch, p, **args)
    assert rig.machine.sent == []


def test_a_ladder_that_would_need_the_head_above_the_z_travel_is_refused(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch, platform_height=150.0)
    assert ask(module, monkeypatch, p.focus_ladder_table, thickness=130)["travel_z"] == pytest.approx(324.7)
    assert "above the machine's Z limit (Z330)" in refusal(module, monkeypatch, p, thickness=140)


def test_a_small_module_gap_shortens_how_far_under_the_focus_the_ladder_may_go(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch, module_gap=1.0)
    assert "must stay 0.5 mm above the surface" in refusal(module, monkeypatch, p)
    assert ask(module, monkeypatch, p.focus_ladder_table, count=11)["rows"][-1]["offset"] == -0.5


# -- "Use this focus" ---------------------------------------------------------------------------

def test_use_this_focus_adds_the_thinnest_lines_offset_to_the_fitted_modules_focus_offset(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch)
    out = p._api_focus_ladder_use(dict(USE))
    assert (out["changed"], out["module"], out["before"], out["shift"], out["offset"]) == (True, "10W", 5.75, -0.5, 5.25)
    assert p._settings.values["laser_modules"] == "10W = 5.25, 3.6, 5.7\n2W IR = , 0, 0"     # nothing else touched
    assert out["flat_focus"]["bed_z"] == pytest.approx(31.95 + 5.25)
    assert any("line 11 (-0.500 mm) was the thinnest, so the 10W's focus offset is +5.250 mm (it was +5.750, which is kept)"
               in line for line in p._log)
    assert rig.machine.sent == []                              # a setting: nothing goes to the printer
    # a line of the finer ladder
    p, rig = rigged(module, tmp_path / "fine", monkeypatch)
    out = p._api_focus_ladder_use(dict(USE, line=4, top=0.5, step=0.125, count=9))
    assert (out["shift"], out["offset"]) == (0.125, 5.875)


def test_use_this_focus_has_to_be_confirmed(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch)
    for confirm in (None, False, "yes", 1):
        with pytest.raises(ValueError, match="not changed: this moves the 10W's focus by -0.500 mm .its focus offset "
                                             "from \\+5.750 to \\+5.250 mm.*has to be confirmed"):
            p._api_focus_ladder_use(dict(USE, confirm=confirm))
    assert p._settings.values["laser_modules"] == MODULES and p._focus_ladder_kept() == []


def test_use_this_focus_keeps_the_old_value_and_going_back_brings_it_back(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch)
    assert p._status()["focus_ladder"]["previous"] is None
    p._api_focus_ladder_use(dict(USE))
    kept = p._status()["focus_ladder"]["previous"]
    assert (kept["module"], kept["offset"], kept["replaced_by"], kept["line"], kept["shift"]) == ("10W", 5.75, 5.25, 11, -0.5)
    with open(os.path.join(str(tmp_path), "focus_offset_kept.json")) as handle:
        assert json.load(handle)[0]["offset"] == 5.75            # on disk, so it outlives a restart
    with pytest.raises(ValueError, match="puts the 10W's focus offset back to \\+5.750 mm .it is \\+5.250..*confirmed"):
        p._api_focus_ladder_back({})
    out = p._api_focus_ladder_back(dict(confirm=True))
    assert (out["offset"], out["before"]) == (5.75, 5.25) and p._settings.values["laser_modules"] == MODULES
    assert out["focus_ladder"]["previous"]["offset"] == 5.25   # the one it replaced is kept in its turn
    assert p._api_focus_ladder_back(dict(confirm=True))["offset"] == 5.25      # twice ends where it started
    assert rig.machine.sent == []


def test_a_second_ladder_keeps_the_first_ones_value_too_and_only_the_last_five(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch)
    offset = 5.75
    for n in range(7):
        p._api_focus_ladder_use(dict(USE, line=10, was=offset))                 # 0.25 mm lower each time
        offset = round(offset - 0.25, 4)
    kept = p._focus_ladder_kept()
    assert [k["offset"] for k in kept] == [4.25, 4.5, 4.75, 5.0, 5.25] and offset == 4.0


def test_going_back_is_refused_when_nothing_is_kept_for_the_fitted_module(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="no earlier focus offset to go back to for the 10W"):
        p._api_focus_ladder_back(dict(confirm=True))
    p._api_focus_ladder_use(dict(USE))
    p._settings.values["selected_module"] = "2W IR"            # the 10W's kept value is not the 2W's
    with pytest.raises(ValueError, match="no earlier focus offset to go back to for the 2W IR"):
        p._api_focus_ladder_back(dict(confirm=True))
    (tmp_path / "focus_offset_kept.json").write_text('{"module": "10W", "offset": "5"}')     # not the list it should be
    p._settings.values["selected_module"] = "10W"
    with pytest.raises(ValueError, match="no earlier focus offset"):
        p._api_focus_ladder_back(dict(confirm=True))


def test_use_this_focus_withdraws_a_set_mode_so_the_next_one_uses_the_new_focus(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch)
    p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context.focus_z == pytest.approx(37.7)
    p._api_focus_ladder_use(dict(USE))
    assert p._grbl.context is None
    assert any("LightBurn bridge disarmed and the mode withdrawn: the focus offset changed" in line for line in p._log)
    p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context.focus_z == pytest.approx(37.2)
    p._api_focus_ladder_back(dict(confirm=True))               # and going back withdraws it again
    assert p._grbl.context is None


def test_use_this_focus_is_refused_while_the_laser_is_armed(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch)
    armed(p, rig)
    with pytest.raises(ValueError, match="the laser is armed: disarm it first"):
        p._api_focus_ladder_use(dict(USE))
    assert p._settings.values["laser_modules"] == MODULES
    assert p._grbl.context is not None and p._grbl.context.laser_until is not None    # and asking does not disarm
    (tmp_path / "focus_offset_kept.json").write_text(json.dumps([dict(module="10W", offset=6.0, replaced_by=5.75, time=1.0)]))
    with pytest.raises(ValueError, match="the laser is armed"):
        p._api_focus_ladder_back(dict(confirm=True))
    assert p._settings.values["laser_modules"] == MODULES


def test_use_this_focus_is_refused_while_a_job_runs(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch)
    (tmp_path / "focus_offset_kept.json").write_text(json.dumps([dict(module="10W", offset=6.0, replaced_by=5.75, time=1.0)]))

    def both(said):
        for call, data in ((p._api_focus_ladder_use, dict(USE)), (p._api_focus_ladder_back, dict(confirm=True))):
            with pytest.raises(ValueError, match=said):
                call(data)
        assert p._settings.values["laser_modules"] == MODULES

    p._running = lambda: True                                  # one of OctoBurn's own jobs
    both("a job is running")
    p._running = lambda: False
    p._moving = dict(what="the red dot", stop=None, why=None)  # a routine moving the head
    both("the red dot is still moving the head")
    p._moving = None
    p._printer.is_printing = lambda: True                      # a file printing in OctoPrint: the ladder itself, perhaps
    both("the printer is busy with a job")
    p._printer.is_printing = lambda: False
    p._grbl.state = lambda: "Run"                              # LightBurn, through the bridge
    both("LightBurn is running a job or a jog")


def test_pressing_use_this_focus_twice_does_not_move_the_focus_twice(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch)
    p._api_focus_ladder_use(dict(USE))
    with pytest.raises(ValueError, match="focus offset is \\+5.250 mm now and the ladder was made with \\+5.750 mm.*"
                                         "nothing was changed. Download and burn a new ladder"):
        p._api_focus_ladder_use(dict(USE))
    assert p._settings.values["laser_modules"].startswith("10W = 5.25,")


def test_a_ladder_made_for_another_module_is_not_used_for_the_fitted_one(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch)
    for name, said in (("2W IR", "made for the 2W IR and the 10W is selected now"), (None, "a module the request does not name"),
                       (7, "does not name")):
        with pytest.raises(ValueError, match=said):
            p._api_focus_ladder_use(dict(USE, module=name))
    p._settings.values["selected_module"] = "2W IR"            # and one whose offset is not set has nothing to correct
    with pytest.raises(ValueError, match="2W IR's focus offset is not set, so there is nothing to correct"):
        p._api_focus_ladder_use(dict(USE, module="2W IR"))
    assert p._settings.values["laser_modules"] == MODULES


@pytest.mark.parametrize("bad, said", [
    (dict(line=0), "from 1 to 13"), (dict(line=14), "from 1 to 13"), (dict(line=2.5), "whole number"),
    (dict(line=None), "is missing"), (dict(line=float("nan")), "not a number"), (dict(line=True), "not a number"),
    (dict(was=None), "is missing"), (dict(was=float("inf")), "not a number"), (dict(was="5.75x"), "not a number"),
    (dict(count=99), "from 3 to 41"), (dict(step=5), "from 0.05 to 1"), (dict(top=9), "from 0 to 5"),
    (dict(top=1.9), "whole number of 0.25 mm steps"), (dict(line=6, count=5, top=0.5), "from 1 to 5"),
])
def test_use_this_focus_checks_every_number_and_changes_nothing_when_one_is_refused(module, tmp_path, monkeypatch, bad, said):
    p, rig = rigged(module, tmp_path, monkeypatch)
    with pytest.raises(ValueError, match=said):
        p._api_focus_ladder_use(dict(USE, **bad))
    assert p._settings.values["laser_modules"] == MODULES and p._focus_ladder_kept() == []


def test_the_line_at_the_expected_focus_changes_nothing_and_leaves_the_mode_set(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch)
    p._api_bridge_mode(dict(mode="flat", height=0))
    out = p._api_focus_ladder_use(dict(USE, line=9))
    assert (out["changed"], out["offset"], out["shift"]) == (False, 5.75, 0.0)
    assert p._settings.values["laser_modules"] == MODULES and p._focus_ladder_kept() == []
    assert p._grbl.context is not None


def test_nothing_is_changed_when_the_old_value_cannot_be_kept(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch)

    def full(*args, **kwargs):
        raise OSError("No space left on device")
    monkeypatch.setattr(module.statefile, "write_json", full)
    with pytest.raises(ValueError, match="could not write focus_offset_kept.json"):
        p._api_focus_ladder_use(dict(USE))
    assert p._settings.values["laser_modules"] == MODULES


def test_the_commands_need_the_permission_that_changes_settings_and_answer_a_refusal_with_its_reason(module, tmp_path, monkeypatch):
    from test_routes import allow, status
    p, rig = rigged(module, tmp_path, monkeypatch)
    assert p.COMMAND_PERMISSIONS["focus_ladder_use"] == p.COMMAND_PERMISSIONS["focus_ladder_back"] == "PROBE"
    assert p.COMMAND_PERMISSIONS["set_platform"] == "PROBE"    # the same one as the other settings a button changes
    body, code = p.on_api_command("focus_ladder_use", dict(USE, confirm=False))
    assert code == 400 and "has to be confirmed" in body["error"]
    assert p.on_api_command("focus_ladder_use", dict(USE))["offset"] == 5.25
    allow(module, monkeypatch, probe=False)
    assert status(p.on_api_command, "focus_ladder_use", dict(USE, was=5.25)) == 403
    assert status(p.on_api_command, "focus_ladder_back", dict(confirm=True)) == 403
    assert p._settings.values["laser_modules"].startswith("10W = 5.25,") and rig.machine.sent == []


def test_the_status_gives_the_card_its_defaults_and_limits(module, tmp_path, monkeypatch):
    p, rig = rigged(module, tmp_path, monkeypatch)
    card = p._status()["focus_ladder"]
    assert (card["x"], card["y"], card["power"], card["feed"], card["lead_in"], card["floor"]) == (
        120.0, 196.0, 30.0, 1200.0, 5.0, 1.0)
    assert card["ladders"] == [dict(key="coarse", count=13, top=2.0, step=0.25), dict(key="fine", count=9, top=0.5, step=0.125)]
    assert card["ranges"] == dict(power=[1.0, 100.0], feed=[100.0, 6000.0], thickness=[0.0, 150.0])
    assert card["lengths"] == [16.0, 13.0, 10.0]
    assert "focus_ladder" not in p._status_light()             # a file is read for it: not with every poll
    for ladder in card["ladders"]:                             # both ladders it offers can be made
        assert ask(module, monkeypatch, p.focus_ladder_table, count=ladder["count"], top=ladder["top"], step=ladder["step"])["rows"]
