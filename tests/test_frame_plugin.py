"""The frame guard in the plugin: a machine whose travel ends somewhere else than when the heights
were set is refused, before anything moves.

The touchscreen's Quick Swap Kit setting lowers the firmware's Y max and Z max by 15 mm, and the
machine homes to those ends: switching it renumbers every physical point by 15 mm in Y and Z. The
bed height, the beam offset's Y, the camera and red-dot calibrations, stored meshes and height
maps are all machine numbers, so all are 15 mm out afterwards. With the setting switched OFF after
they were set the head would go 15 mm too LOW; the module clears the work by 2 mm at focus.

The fake machine's travel ends at Y350 Z330; set_kit(True) is the touchscreen's setting switched
on (Y335 Z315), as the firmware does it.
"""
import json
import os

import pytest

np = pytest.importorskip("numpy")          # skipped, not a collection error, where numpy is not installed

from test_bedmesh_plugin import JOB_60, levelled, start_print, two_meshes, wait_for_guard
from test_closeup_plugin import BOX, ready, true_model
from test_platform import dot_plugin, flat
from test_plugin import BridgeSender, _fake_tornado, make_plugin, module  # noqa: F401  (module is a fixture)
from test_settings_migration import started

BEFORE, AFTER = [350.0, 330.0], [335.0, 315.0]
MOVED = (r"the machine's travel now ends at Y335 Z315; the bed height and calibrations were set when it ended at Y350 "
         r"Z330 \(was the quick-swap kit setting changed on the touchscreen\?\)\. Heights stored before the change are "
         r"15\.0 mm off\. Re-set them, then confirm the new travel in OctoBurn's settings")
QUESTIONS = ("M211", "M1005", "M1006", "M114", "M400", "M118", "M2002", "M1010", "M503", "M420")


def asked_only(sent):
    """Nothing but questions went to the printer: no move, no beam, no mesh write, no home."""
    return all(command.split()[0] in QUESTIONS and not command.startswith("M420 S") for command in sent)


# -- record -------------------------------------------------------------------------------------

def test_the_first_reading_of_the_travel_records_it(module, tmp_path):
    p, rig = flat(module, tmp_path)
    assert p._settings.values["frame_y_max"] is None and p._settings.values["frame_z_max"] is None
    assert p._status_light()["frame"] == dict(recorded=None, machine=None, changed=False, message=None)
    p._api_bridge_mode(dict(mode="flat", height=0))
    assert (p._settings.values["frame_y_max"], p._settings.values["frame_z_max"]) == (350.0, 330.0)
    assert sum("Machine travel recorded: it ends at Y350 Z330." in line for line in p._log) == 1
    assert p._status_light()["frame"] == dict(recorded=BEFORE, machine=BEFORE, changed=False, message=None)
    assert p._grbl.context is not None
    # read again and again: recorded once, nothing more said
    p._api_bridge_mode(dict(mode="flat", height=0))
    p._api_detect({})
    assert sum("Machine travel recorded" in line for line in p._log) == 1


def test_the_travel_is_read_when_the_printer_is_detected_and_forgotten_when_it_disconnects(module, tmp_path):
    p, rig = flat(module, tmp_path)
    rig.machine.sent[:] = []
    p._api_detect({})
    assert "M211" in rig.machine.sent and "M1005" in rig.machine.sent and asked_only(rig.machine.sent)
    assert p._status_light()["frame"]["machine"] == BEFORE and p._status_light()["frame"]["recorded"] == BEFORE
    p.on_event("Disconnected", {})
    frame = p._status_light()["frame"]
    assert frame["machine"] is None and frame["recorded"] == BEFORE and frame["changed"] is False
    assert p._status_light()["kit"]["flag"] is None


def test_the_status_never_asks_the_printer_for_the_travel(module, tmp_path):
    p, rig = flat(module, tmp_path)
    rig.machine.sent[:] = []
    for _ in range(3):
        p._status_light()
        p._status()
    assert rig.machine.sent == [] and p._settings.values["frame_y_max"] is None


def test_an_update_leaves_every_stored_value_alone_and_records_nothing_until_the_travel_is_read(module, tmp_path):
    stored = dict(esp_url="http://probe.test", flat_bed_z=31.95, bridge_offset_y=5.7, bridge_backlash_x=0.0,
                  headcam_y=181.0, headcam_z=330.0, module_gap=2.0)
    for version in (1, 2, 3):
        p, _ = started(module, tmp_path / str(version), dict(stored), version)
        for key, value in stored.items():
            assert p._settings.stored[key] == value, key
        assert "frame_y_max" not in p._settings.stored and "frame_z_max" not in p._settings.stored
        assert "quick_swap_fitted" not in p._settings.stored
        assert p._frame_recorded() is None                    # an existing install: recorded at its first reading
    assert module.LaserHeightProbePlugin().get_settings_version() == 4     # no migration was needed for it (3 when it came; 4 is the Module gap's range)
    defaults = module.LaserHeightProbePlugin().get_settings_defaults()
    assert defaults["frame_y_max"] is None and defaults["frame_z_max"] is None and defaults["quick_swap_fitted"] == ""


def test_a_settings_save_cannot_change_the_recorded_travel(module, tmp_path):
    p, rig = flat(module, tmp_path)
    p._soft_limits()
    p.on_settings_save(dict(frame_y_max=1.0, frame_z_max=2.0, quick_swap_fitted="yes", map_tolerance=0.4))
    assert (p._settings.values["frame_y_max"], p._settings.values["frame_z_max"]) == (350.0, 330.0)
    assert p._settings.values["quick_swap_fitted"] == "yes" and p._settings.values["map_tolerance"] == 0.4
    with pytest.raises(ValueError, match="quick_swap_fitted .* must be yes, no or empty"):
        p.on_settings_save(dict(quick_swap_fitted="maybe"))
    assert p._settings.values["quick_swap_fitted"] == "yes"


# -- refuse -------------------------------------------------------------------------------------

def test_flat_mode_is_refused_when_the_travel_has_changed_and_nothing_but_questions_is_sent(module, tmp_path):
    p, rig = flat(module, tmp_path)
    p._api_bridge_mode(dict(mode="flat", height=0))
    p._api_bridge_mode(dict(mode="off"))
    rig.machine.set_kit(True)
    rig.machine.sent[:] = []
    for request in (dict(mode="flat", height=0), dict(mode="flat", focus_z=30.0), dict(mode="flat", height=0, laser=True)):
        with pytest.raises(ValueError, match=MOVED):
            p._api_bridge_mode(request)
        assert p._grbl.context is None
    assert asked_only(rig.machine.sent)
    assert p._settings.values["flat_bed_z"] == 13.6 and p._frame_recorded() == (350.0, 330.0)   # nothing was changed
    # the automatic mode is refused the same way, and says why
    p._homed, p._auto_paused = True, False
    assert p._auto_mode_step() is None and "travel now ends at Y335 Z315" in p._auto_why
    assert p._grbl.context is None


def test_the_rotary_mode_is_refused_too(module, tmp_path):
    p, rig = flat(module, tmp_path)
    p._soft_limits()
    rig.machine.set_kit(True)
    rig.machine.rotary = True
    with pytest.raises(ValueError, match=MOVED):
        p._api_bridge_mode(dict(mode="rotary"))
    assert p._grbl.context is None


def test_every_camera_routine_is_refused_when_the_travel_has_changed_and_nothing_moves(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    p._api_closeup_plan(dict(box=BOX, height=0))              # reads the travel: recorded
    assert p._frame_recorded() == (350.0, 330.0)
    rig.machine.set_kit(True)
    rig.machine.sent[:] = []
    del screen.requests[:]
    routines = (
        ("a close-up", lambda: p._api_closeup(dict(box=BOX, height=0))),
        ("a close-up plan", lambda: p._api_closeup_plan(dict(box=BOX, height=0))),
        ("the marker search", lambda: p._api_markers_find(dict(clear=True))),
        ("a red-dot reading", lambda: p._api_dot_measure(dict(x=160.0, y=175.0))),
        ("the red-dot focus", lambda: p._api_dot_focus(dict(x=160.0, y=175.0))),
        ("a red-dot map", lambda: p._api_dot_map(dict(box=BOX))),
        ("the red-dot calibration", lambda: p._api_dot_calibrate(dict(x=160.0, y=175.0, clear=True))),
        ("the board photos", lambda: p._api_closeup_calib_capture(dict(stage="board", clear=True))),
        ("the cross photos", lambda: p._api_closeup_calib_capture(dict(stage="cross", clear=True))),
        ("the overview photo", lambda: p._api_head_photo({})),
    )
    for what, call in routines:
        with pytest.raises(ValueError, match=MOVED):
            call()
        assert not p._running(), what
    assert asked_only(rig.machine.sent) and screen.requests == []
    assert (rig.machine.x, rig.machine.y, rig.machine.z) == (0.0, 0.0, 290.0)


def test_the_overview_photo_is_taken_while_the_travel_is_as_recorded(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    assert p._api_head_photo({})["ok"] and p._frame_recorded() == (350.0, 330.0)
    assert p._api_head_photo({})["ok"]


def test_a_set_mode_is_withdrawn_with_its_arm_when_the_travel_changes_and_the_page_is_told_once(module, tmp_path):
    p, rig = flat(module, tmp_path)
    rig.machine.security, rig.machine.roll = 0, 1
    p._door = (0.0, "closed")
    p._api_bridge_mode(dict(mode="flat", height=0, laser=True))
    assert p._grbl.context is not None and p._grbl.context.laser_until is not None
    del p._plugin_manager.sent[:]
    rig.machine.set_kit(True)
    p._api_detect({})                                         # the reading at a connect, or the Detect button
    assert p._grbl.context is None                            # the mode is gone, and the arm with it
    told = [m for m in p._plugin_manager.sent if m.get("type") == "refused"]
    assert len(told) == 1 and told[0]["title"] == "The machine's coordinates have moved"
    assert told[0]["message"].startswith("The machine's travel now ends at Y335 Z315; the bed height and calibrations")
    assert any("LightBurn bridge disarmed and the mode withdrawn: the machine's travel changed" in line for line in p._log)
    status = p._status_light()
    assert status["frame"] == dict(recorded=BEFORE, machine=AFTER, changed=True, message=told[0]["message"])
    assert status["bridge"]["mode"] is None
    assert p._status()["frame"]["changed"] is True
    # read again: still refused, and not announced a second time
    p._api_detect({})
    with pytest.raises(ValueError, match=MOVED):
        p._soft_limits()
    assert len([m for m in p._plugin_manager.sent if m.get("type") == "refused"]) == 1


def test_a_change_under_a_set_mode_is_caught_in_the_answer_to_the_jobs_own_m211(module, tmp_path):
    # the touchscreen's setting takes effect at once, with OctoPrint connected and a mode set; every job the
    # bridge sends begins with M211 S1, and its answer carries the travel's ends
    import threading
    p, rig = flat(module, tmp_path)
    rig.machine.security, rig.machine.roll = 0, 1
    p._door = (0.0, "closed")
    p._api_bridge_mode(dict(mode="flat", height=0, laser=True))
    assert "M211 S1" in p._grbl.context.emitter().preamble()
    del p._plugin_manager.sent[:]

    def hear(line):
        assert p.gcode_received(None, line) == line           # the line is passed on untouched, at once
        for thread in threading.enumerate():
            if thread.name == "laserheightprobe-frame":
                thread.join(10)
    hear("echo:Soft endstops: On  Min:  X0.00 Y0.00 Z0.00   Max:  X320.00 Y350.00 Z330.00")
    hear("X:10.00 Y:10.00 Z:22.20 E:0.00 Count X:4000 Y:4000 Z:8880")
    assert p._grbl.context is not None and p._plugin_manager.sent == []   # the travel as recorded: nothing happens
    rig.machine.set_kit(True)
    hear("echo:Soft endstops: On  Min:  X0.00 Y0.00 Z0.00   Max:  X320.00 Y335.00 Z315.00")
    assert p._grbl.context is None                            # withdrawn: LightBurn's next line is refused
    told = [m for m in p._plugin_manager.sent if m.get("type") == "refused"]
    assert len(told) == 1 and told[0]["title"] == "The machine's coordinates have moved"
    assert p._status_light()["frame"]["changed"] is True
    hear("echo:Soft endstops: On  Min:  X0.00 Y0.00 Z0.00   Max:  X320.00 Y335.00 Z315.00")
    assert len([m for m in p._plugin_manager.sent if m.get("type") == "refused"]) == 1     # said once
    # before anything is recorded a passing answer records nothing (that is for the plugin's own readings)
    q, _ = flat(module, tmp_path / "fresh")
    assert q.gcode_received(None, "echo:Soft endstops: On  Min:  X0.00 Y0.00 Z0.00   Max:  X320.00 Y335.00 Z315.00")
    assert q._frame_recorded() is None and q._status_light()["frame"]["machine"] is None


def test_arming_reads_the_travel_again_and_is_refused_when_it_changed_under_the_set_mode(module, tmp_path):
    p, rig = flat(module, tmp_path)
    rig.machine.security, rig.machine.roll = 0, 1
    p._door = (0.0, "closed")
    p._api_bridge_mode(dict(mode="flat", height=0))
    rig.machine.sent[:] = []
    assert p._api_bridge_laser(dict(laser=True))["laser"] is True and "M211" in rig.machine.sent
    p._api_bridge_laser(dict(laser=False))
    rig.machine.set_kit(True)                                 # at the touchscreen, with the mode still set
    rig.machine.sent[:] = []
    with pytest.raises(ValueError, match=MOVED):
        p._api_bridge_laser(dict(laser=True))
    assert p._grbl.context is None and asked_only(rig.machine.sent)       # not armed, and the mode is withdrawn
    assert not p._status_light()["bridge"].get("laser_seconds_left")


def test_the_setting_switched_back_makes_everything_usable_again_without_a_confirmation(module, tmp_path):
    p, rig = flat(module, tmp_path)
    p._soft_limits()
    rig.machine.set_kit(True)
    with pytest.raises(ValueError, match=MOVED):
        p._api_bridge_mode(dict(mode="flat", height=0))
    rig.machine.set_kit(False)
    p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context.focus_z == pytest.approx(22.2) and p._status_light()["frame"]["changed"] is False


def test_a_firmware_that_does_not_say_its_z_limit_is_neither_recorded_nor_refused(module, tmp_path):
    p, rig = flat(module, tmp_path)
    reply = "echo:Soft endstops: On  Min:  X0.00 Y0.00   Max:  X320.00 Y350.00"
    real = rig.machine.execute
    rig.machine.execute = lambda command: [reply, "ok"] if command == "M211" else real(command)
    lo, hi, top = p._soft_limits(with_z=True)
    assert hi == (320.0, 350.0) and top is None
    assert p._frame_recorded() is None and p._status_light()["frame"]["machine"] is None


# -- confirm ------------------------------------------------------------------------------------

def test_confirming_the_new_travel_needs_the_confirmation_and_changes_no_height(module, tmp_path):
    p, rig = flat(module, tmp_path, bridge_offset_y=5.7)
    p._soft_limits()
    rig.machine.set_kit(True)
    for unconfirmed in ({}, dict(confirm=False), dict(confirm="yes"), dict(confirm=1)):
        with pytest.raises(ValueError, match="has to be confirmed: press Confirm the machine's new travel and answer OK"):
            p._api_frame_accept(unconfirmed)
    assert p._frame_recorded() == (350.0, 330.0)
    heights = dict((key, p._settings.values[key]) for key in ("flat_bed_z", "bridge_offset_y", "headcam_y", "headcam_z",
                                                             "platform_height", "laser_modules"))
    rig.machine.sent[:] = []
    out = p._api_frame_accept(dict(confirm=True))
    assert out == dict(ok=True, frame=dict(recorded=AFTER, machine=AFTER, changed=False, message=None))
    assert asked_only(rig.machine.sent) and "M211" in rig.machine.sent      # the machine's travel now, read not assumed
    assert (p._settings.values["frame_y_max"], p._settings.values["frame_z_max"]) == (335.0, 315.0)
    assert dict((key, p._settings.values[key]) for key in heights) == heights
    assert any("Machine travel confirmed: it ends at Y335 Z315 now (it was Y350 Z330). No height was changed" in line
               for line in p._log)
    # usable again, with the heights as they are stored
    p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context.focus_z == pytest.approx(22.2)
    assert p.COMMAND_PERMISSIONS["frame_accept"] == p.COMMAND_PERMISSIONS["set_platform"] == "PROBE"


def test_confirming_the_travel_is_refused_while_the_laser_is_armed_or_anything_runs(module, tmp_path):
    p, rig = flat(module, tmp_path)
    rig.machine.security, rig.machine.roll = 0, 1
    p._door = (0.0, "closed")
    p._api_bridge_mode(dict(mode="flat", height=0, laser=True))
    with pytest.raises(ValueError, match="the laser is armed: disarm it first"):
        p._api_frame_accept(dict(confirm=True))
    p._api_bridge_mode(dict(mode="flat", height=0))           # set again without the arm
    p._grbl.state = lambda: "Run"
    with pytest.raises(ValueError, match="LightBurn is running a job or a jog"):
        p._api_frame_accept(dict(confirm=True))
    p._grbl.state = lambda: "Idle"
    p._moving = dict(what="the head photo", mode="photo", stop=None, why=None)
    with pytest.raises(ValueError, match="the head photo is still moving the head"):
        p._api_frame_accept(dict(confirm=True))
    p._moving = None
    p._running = lambda: True
    with pytest.raises(ValueError, match="a job is running"):
        p._api_frame_accept(dict(confirm=True))
    p._running = lambda: False
    p._printer.inner.operational = False
    with pytest.raises(ValueError, match="the printer is not connected"):
        p._api_frame_accept(dict(confirm=True))
    p._printer.inner.operational = True
    assert p._api_frame_accept(dict(confirm=True))["frame"]["recorded"] == BEFORE
    assert any("Machine travel confirmed: it ends at Y350 Z330, as recorded." in line for line in p._log)


# -- what is made from now on carries its frame ----------------------------------------------------

def test_a_camera_calibration_made_in_another_travel_is_refused_for_close_ups_but_not_for_a_new_calibration(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    made = true_model()
    made.frame = (365.0, 345.0)                              # calibrated with the kit setting off, confirmed since
    with open(os.path.join(str(tmp_path), "closeup", "camera_model.json"), "w") as handle:
        json.dump(made.to_dict(), handle)
    rig.machine.sent[:] = []
    said = (r"the close-up camera was calibrated when the machine's travel ended at Y365 Z345, and it now ends at Y350 "
            r"Z330 .*its heights are 15\.0 mm off\. Calibrate the camera again")
    for call in (lambda: p._api_closeup_plan(dict(box=BOX, height=0)), lambda: p._api_closeup(dict(box=BOX, height=0)),
                 lambda: p._api_markers_find(dict(clear=True)), lambda: p._api_dot_measure(dict(x=160.0, y=175.0))):
        with pytest.raises(ValueError, match=said):
            call()
    assert asked_only(rig.machine.sent) and screen.requests == []
    # a new calibration does not use the old one's heights: its photos may be taken
    config, model, ctx = p._closeup_setup(need_model=False)
    assert ctx["frame"] == BEFORE
    # a calibration that does not say (made before this was kept) is used as before
    legacy = true_model().to_dict()
    assert legacy.pop("frame") is None
    with open(os.path.join(str(tmp_path), "closeup", "camera_model.json"), "w") as handle:
        json.dump(legacy, handle)
    p._camera_model = None
    assert p._api_closeup_plan(dict(box=BOX, height=0))["tiles"]


def test_a_candidate_from_another_travel_is_not_tied_and_not_put_in_use(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    candidate = true_model()
    candidate.frame = (365.0, 345.0)
    candidate.residuals = dict(stage_b=dict(rms_mm=0.1))
    p._save_json(os.path.join("closeup", "camera_model_candidate.json"), candidate.to_dict())
    p._soft_limits()                                          # the machine's travel is known: Y350 Z330
    with pytest.raises(ValueError, match=r"the new calibration's photos were taken when the machine's travel ended at Y365 "
                                         r"Z345, and it now ends at Y350 Z330"):
        p._api_closeup_calib_accept({})
    assert p._closeup_model().frame is None                   # the one in use is untouched
    # crosses photographed after the change do not tie a board photographed before it
    session = os.path.join("closeup", "calib", "20261207-120000")
    p._save_json(os.path.join(session, "poses.json"), dict(stage="cross", o=[4.0, -2.5], poses=[], frame=BEFORE))
    p._save_json(os.path.join(session, "marks.json"), [dict(photo=0, head=[100.0, 100.0, 50.0], px=[512.0, 640.0], lb=[60.0, 100.0])])
    with pytest.raises(ValueError, match=r"the board was photographed when the machine's travel ended at Y365 Z345, and it "
                                         r"now ends at Y350 Z330 .*photograph the board again"):
        p._api_closeup_calib_tie({})
    # and the cross photos are not taken for it either
    rig.machine.sent[:] = []
    with pytest.raises(ValueError, match="the board was photographed when the machine's travel ended at Y365 Z345"):
        p._api_closeup_calib_capture(dict(stage="cross", clear=True))
    assert asked_only(rig.machine.sent) and not p._running()


def test_a_red_dot_calibrated_in_another_travel_is_refused_before_anything_moves(module, tmp_path):
    p, heads = dot_plugin(module, tmp_path, 0.0, 0.0)
    path = os.path.join(module.CLOSEUP_DIR, module.DOT_MODEL_FILE)
    p._save_json(path, dict(p._read_json(path), frame=[365.0, 345.0]))
    p._frame_machine = (350.0, 330.0)                         # as the routine's own reading of the limits leaves it
    with pytest.raises(ValueError, match=r"the red dot was calibrated when the machine's travel ended at Y365 Z345, and it "
                                         r"now ends at Y350 Z330 .*Calibrate the red dot again"):
        p._api_dot_measure(dict(x=210.0, y=40.0))
    assert heads == []
    p._save_json(path, dict(p._read_json(path), frame=[350.0, 330.0]))
    p._dot_platform_check(0.0)                                # made in this travel: used
    legacy = p._read_json(path)
    del legacy["frame"]
    p._save_json(path, legacy)
    p._dot_platform_check(0.0)                                # and one from before the frame was kept


# -- stored meshes ---------------------------------------------------------------------------------

def test_a_saved_mesh_says_which_travel_it_was_read_in(module, tmp_path):
    p, machine, hot = two_meshes(module, tmp_path)
    assert [m["frame"] for m in p._bed_store().list()] == [BEFORE, BEFORE]
    assert p._frame_recorded() == (350.0, 330.0)


def test_a_mesh_read_in_another_travel_is_not_put_back_and_nothing_is_written(module, tmp_path):
    p, machine, hot = two_meshes(module, tmp_path)
    machine.set_kit(True)
    with pytest.raises(ValueError, match=r'the stored mesh "PEI 60" was read when the machine\'s travel ended at Y350 Z330, '
                                         r"and it now ends at Y335 Z315 .*Do not put this mesh back: level the bed again"):
        p._api_mesh_restore(dict(name="PEI 60", confirm=True))
    assert asked_only(machine.sent) and machine.mesh["z"] == levelled() and machine.harmful == []
    assert not any(m.get("auto") for m in p._bed_store().list())            # and no "replaced" copy was made for it
    assert any('Stored bed mesh "PEI 60" NOT put back' in line for line in p._log)
    # a mesh stored before the frame was kept is taken as read in the recorded travel: refused the same way
    store = p._bed_store()
    old = dict(store.get("PEI 60"), frame=None)
    store.save(old, overwrite=True)
    with pytest.raises(ValueError, match="Do not put this mesh back"):
        p._api_mesh_restore(dict(name="PEI 60", confirm=True))
    assert machine.mesh["z"] == levelled()
    # a mesh saved since the change is in the machine's numbers as they are now: it is put back
    machine.mesh["z"] = [[round(z - 15.0, 3) for z in column] for column in hot]      # levelled again, 15 mm lower in number
    p._api_mesh_save(dict(name="PEI 60 new", plate="PEI", bed_temp=60))
    assert p._bed_store().get("PEI 60 new")["frame"] == AFTER
    machine.mesh["z"] = [[round(z - 15.0, 3) for z in column] for column in levelled()]
    out = p._api_mesh_restore(dict(name="PEI 60 new", confirm=True))
    assert out["restored"]["name"] == "PEI 60 new"


# -- confirming does not make what was calibrated before usable -------------------------------------

def test_confirming_marks_what_was_made_with_the_old_travel_so_each_stays_refused_until_made_again(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)                  # a camera calibration from before the travel was kept
    model_path = os.path.join(str(tmp_path), "closeup", "camera_model.json")
    os.utime(model_path, (1700000000, 1700000000))            # in use since then
    dot_path = os.path.join(module.CLOSEUP_DIR, module.DOT_MODEL_FILE)
    p._save_json(dot_path, dict(a=10.11, b=65707.8, c=3.52, u0=641.0, platform=0.0))
    p._save_json(module.MAP_FILE, dict(nodes=[[0.0]], base=dict(focus=22.2), created=1.0))
    p._map = p._read_json(module.MAP_FILE)
    grid = [[23.0 + 0.01 * i + 0.02 * j for j in range(3)] for i in range(3)]
    p._bed_store().save(module.bedmesh.make_entry("PEI cold", dict(grid=grid), "3DP", dict(bed_actual=21.0), plate="PEI"))
    new = module.bedmesh.make_entry("already new", dict(grid=grid), "3DP", dict(bed_actual=21.0), plate="PEI", frame=AFTER)
    p._bed_store().save(new)
    before = json.load(open(model_path))
    assert before["frame"] is None
    p._api_closeup_plan(dict(box=BOX, height=0))              # the travel is recorded: Y350 Z330
    rig.machine.set_kit(True)
    out = p._api_frame_accept(dict(confirm=True))
    assert out["frame"] == dict(recorded=AFTER, machine=AFTER, changed=False, message=None)
    # every file says which travel it was made with, and not one of its numbers has changed
    after = json.load(open(model_path))
    assert after.pop("frame") == BEFORE and before.pop("frame") is None and after == before
    assert os.path.getmtime(model_path) == 1700000000         # "in use since" is still when it was put in use
    assert p._read_json(dot_path) == dict(a=10.11, b=65707.8, c=3.52, u0=641.0, platform=0.0, frame=BEFORE)
    assert p._read_json(module.MAP_FILE)["frame"] == BEFORE and p._map["frame"] == BEFORE
    frames = dict((m["name"], m["frame"]) for m in p._bed_store().list())
    assert frames == {"PEI cold": BEFORE, "already new": AFTER}
    assert p._bed_store().last_used() == "already new"        # marking is not using
    assert any("Made with the old travel, and refused until made again: the camera calibration, the red-dot "
               "calibration, the height map, 1 stored bed mesh." in line for line in p._log)
    # so the old calibration is not used in the new numbers ...
    rig.machine.sent[:] = []
    with pytest.raises(ValueError, match="the close-up camera was calibrated when the machine's travel ended at Y350 Z330, "
                                         "and it now ends at Y335 Z315"):
        p._api_closeup(dict(box=BOX, height=0))
    with pytest.raises(ValueError, match="the height map was made when the machine's travel ended at Y350 Z330"):
        p._api_map_load({})
    with pytest.raises(module.bedmesh.MeshRefused, match="Do not put this mesh back"):
        module.bedmesh.check_restorable(p._bed_store().get("PEI cold"), machine=p._frame_machine, recorded=p._frame_recorded())
    assert asked_only(rig.machine.sent) and screen.requests == []
    # ... while a new calibration can be photographed
    config, model, ctx = p._closeup_setup(need_model=False)
    assert ctx["frame"] == AFTER
    # confirming again marks nothing a second time
    p._api_frame_accept(dict(confirm=True))
    assert json.load(open(model_path))["frame"] == BEFORE


def test_a_mesh_read_in_another_travel_is_not_loaded_by_itself_at_a_prints_start(module, tmp_path):
    p, machine, hot = two_meshes(module, tmp_path, mesh_auto="load")
    machine.set_kit(True)
    start_print(p, JOB_60, tmp_path)
    wait_for_guard()
    assert machine.mesh["z"] == levelled()                    # "PEI 60" was not written
    assert not any(command.split()[0] in ("M421", "G1029", "M500") for command in machine.sent)
    assert any("left out, read when the machine's travel ended somewhere else" in line for line in p._log)
    # with the travel as it was, the same print gets its mesh
    (tmp_path / "same").mkdir()
    q, machine2, hot2 = two_meshes(module, tmp_path / "same", mesh_auto="load")
    start_print(q, JOB_60, tmp_path / "same")
    wait_for_guard()
    assert machine2.mesh["z"] == hot2


# -- the page --------------------------------------------------------------------------------------

def _read(*parts):
    root = os.path.join(os.path.dirname(__file__), os.pardir, "octoprint_laserheightprobe")
    with open(os.path.join(root, *parts)) as handle:
        return handle.read()


def test_the_tab_shows_the_change_as_one_line_of_text_and_the_settings_page_has_the_button(module):
    import re
    tab, page, js = (_read("templates", "laserheightprobe_tab.jinja2"), _read("templates", "laserheightprobe_settings.jinja2"),
                     _read("static", "js", "laserheightprobe.js"))
    # on the tab: an alert whose words are bound as text (never markup), from the status' frame
    line = re.search(r'<div class="alert alert-error lhp-alert" role="alert" data-bind="visible: frameText">(.*?)</div>', tab, re.S)
    assert line and '<span data-bind="text: frameText"></span>' in line.group(1)
    assert "put(self.frameInfo, data.frame || {});" in js and "put(self.kitInfo, data.kit || {});" in js
    kit = re.search(r'<div class="alert lhp-alert" role="alert" data-bind="visible: kitText">(.*?)</div>', tab, re.S)
    assert kit and '<span data-bind="text: kitText"></span>' in kit.group(1)
    # on the settings page: a block of the tab's own view model inside OctoPrint's settings dialog
    block = re.search(r'<div class="controls" data-bind="allowBindings: false">\s*<div id="laserheightprobe_frame">(.*?)</div>\s*</div>\s*</div>',
                      page, re.S).group(1)
    words = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", block))
    assert "Machine travel when the heights were set:" in words and "Confirm the machine's new travel" in words
    assert "It changes no height itself" in words or "changes no height itself" in words
    assert '"#laserheightprobe_frame"' in js[js.index("OCTOPRINT_VIEWMODELS.push("):]
    members = set(re.findall(r"self\.([A-Za-z_][A-Za-z0-9_]*)\s*=", js))
    for binding in re.findall(r'data-bind="([^"]*)"', block):
        for name in re.findall(r":\s*([A-Za-z_]\w*)", binding):
            assert name in members, name
    assert "settings.plugins.laserheightprobe" not in block    # nothing in it is saved with the dialog
    # the button asks first, and sends the confirmation
    accept = js[js.index("self.frameAccept = function"):js.index("function platformNote")]
    assert "if (!window.confirm(" in accept and 'command("frame_accept", {confirm: true})' in accept
    assert accept.index("window.confirm(") < accept.index('command("frame_accept"')
    # the kit question is a field of the settings page, in the first group
    group = page[page.index("<h4>The bed and the laser module</h4>"):page.index("<h4>What OctoBurn does by itself</h4>")]
    assert 'id="lhp-set-quick_swap_fitted"' in group and "laserheightprobe_frame" in group
    assert [v for v in re.findall(r'<option value="([^"]*)">', group)] == ["", "yes", "no"]
    assert tuple(sorted(module.config_module.KIT_ANSWERS)) == ("", "no", "yes")
    assert "frame_y_max" in module.config_module.INTERNAL and "frame_z_max" in module.config_module.INTERNAL
