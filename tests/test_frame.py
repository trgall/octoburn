"""The machine's frame (frame.py): where the Y and Z travel end, and the quick-swap kit setting.

A Snapmaker 2.0 homes to the end of its Y and Z travel. The touchscreen's Quick Swap Kit setting
(M2000 S11) lowers the firmware's Y max and Z max by 15 mm, so switching it renumbers every
physical point by 15 mm in machine Y and Z, and everything stored as a machine Y or Z is then
15 mm out. Seen on an A350: M211 "Max: X326 Y347 Z334" with the setting off; the firmware's source
(Marlin/Configuration.h, snapmaker/src/gcode/M1005_1007.cpp) gives Y332 Z319 and a "kits:" line in
M1005 with it on.
"""
import pytest

from lhp_pkg import bedmesh, frame
from lhp_pkg import setup_guide as g
from test_setup_guide import done_facts

OFF = ["echo:Soft endstops: On  Min:  X-19.00 Y-10.00 Z0.00   Max:  X326.00 Y347.00 Z334.00", "ok"]
ON = ["echo:Soft endstops: On  Min:  X-19.00 Y-10.00 Z0.00   Max:  X326.00 Y332.00 Z319.00", "ok"]
M1005 = ["Marlin SM2-4.7.2", "Compiled: Jun  3 2024, 17:42:45", "PACKAGE: Snapmaker_V4.7.2",
         "linear_tmc X1 length: 356 mm, lead: 20 mm", "Machine Size: L", "ok"]
M1005_KIT = M1005[:4] + ["kits: quick_change_kit"] + M1005[4:]


def test_the_limits_and_the_frame_are_read_from_m211():
    assert frame.limits(OFF) == ((-19.0, -10.0), (326.0, 347.0), 334.0)
    assert frame.limits(ON) == ((-19.0, -10.0), (326.0, 332.0), 319.0)
    assert frame.limits(["echo:Soft endstops: On  Min:  X0.00 Y0.00   Max:  X320.00 Y350.00", "ok"])[2] is None
    assert frame.limits(["ok"]) is None and frame.limits([]) is None
    assert frame.of(347.0, 334.0) == (347.0, 334.0) and frame.of(347.0, None) is None


def test_frames_half_a_millimetre_apart_are_the_same_and_an_unknown_one_never_differs():
    assert not frame.differs((347.0, 334.0), (347.0, 334.0))
    assert not frame.differs((347.0, 334.0), (347.4, 333.6))
    assert frame.differs((347.0, 334.0), (332.0, 319.0))
    assert frame.differs((347.0, 334.0), (347.0, 333.4)) and frame.differs((347.0, 334.0), (346.4, 334.0))
    for unknown in (None, [], [347.0], ["a", "b"], [float("nan"), 334.0], "347 334", [True, False]):
        assert frame.clean(unknown) is None
        assert not frame.differs(unknown, (347.0, 334.0)) and not frame.differs((347.0, 334.0), unknown)
    assert frame.clean([347, 334]) == (347.0, 334.0) and frame.as_list((347.0, 334.0)) == [347.0, 334.0]
    assert frame.as_list(None) is None


def test_the_refusal_names_both_travels_how_far_the_heights_are_off_and_what_to_do():
    message = frame.changed_message((332.0, 319.0), (347.0, 334.0))
    assert message == (
        "the machine's travel now ends at Y332 Z319; the bed height and calibrations were set when it ended at Y347 "
        "Z334 (was the quick-swap kit setting changed on the touchscreen?). Heights stored before the change are "
        "15.0 mm off. Re-set them, then confirm the new travel in OctoBurn's settings (The bed and the laser module, "
        "Confirm the machine's new travel)")
    line = frame.sentence(message)
    assert line.startswith("The machine's travel now ends at Y332 Z319;") and line.endswith("travel).")
    # only Y moved (not the kit setting, but something did): said as it is
    assert "Y positions stored before the change are 3.0 mm off" in frame.changed_message((350.0, 334.0), (347.0, 334.0))
    assert frame.sentence("") == "" and frame.sentence(None) == ""


def test_a_file_made_in_another_frame_is_named_with_both_travels_and_what_to_do():
    message = frame.file_message("the red dot was calibrated", [347.0, 334.0], (332.0, 319.0), "Calibrate the red dot again")
    assert message == ("the red dot was calibrated when the machine's travel ended at Y347 Z334, and it now ends at "
                       "Y332 Z319 (was the quick-swap kit setting changed on the touchscreen?): its heights are 15.0 mm "
                       "off. Calibrate the red dot again")


# -- the touchscreen's kit setting ------------------------------------------------------------------

def test_the_kits_line_of_m1005_is_read_both_ways():
    assert frame.kit_flag(M1005_KIT) is True
    assert frame.kit_flag(M1005) is False                     # the whole reply, and no kits line: the setting is off
    assert frame.kit_flag(["kits: quick_change_kit reinforcement_kit", "Machine Size: L"]) is True
    assert frame.kit_flag(["echo:kits: quick_change_kit"]) is True
    assert frame.kit_flag(["kits: reinforcement_kit", "Machine Size: L"]) is False    # the bracing kit alone
    # no M1005 reply, or only its start: nothing can be said (never "off" by default)
    assert frame.kit_flag(["ok"]) is None and frame.kit_flag([]) is None and frame.kit_flag(None) is None
    assert frame.kit_flag(M1005[:3]) is None


def test_the_answer_is_yes_no_or_not_given():
    assert frame.fitted_answer("yes") == "yes" and frame.fitted_answer(" No ") == "no"
    for unanswered in ("", None, "maybe", 1, True):
        assert frame.fitted_answer(unanswered) is None


def test_each_way_round_of_a_mismatch_warns_and_says_what_to_do():
    on_screen_off = frame.kit_status(False, "yes")
    assert on_screen_off["mismatch"] is True and on_screen_off["flag"] is False and on_screen_off["fitted"] == "yes"
    assert "is fitted (your answer in OctoBurn's settings), but the touchscreen's Quick Swap Kit setting is off" in on_screen_off["why"]
    assert "switch 'Quick Swap Kit' on at the touchscreen BEFORE calibrating anything" in on_screen_off["why"]
    assert "Y and Z numbers move by 15 mm when you do, so heights set before must be set again" in on_screen_off["why"]
    on_screen_on = frame.kit_status(True, "no")
    assert on_screen_on["mismatch"] is True
    assert "is not fitted" in on_screen_on["why"] and "setting is on: switch 'Quick Swap Kit' off" in on_screen_on["why"]
    assert "move by 15 mm" in on_screen_on["why"]
    for flag, fitted in ((True, "yes"), (False, "no"), (None, "yes"), (None, "no"), (True, ""), (False, None), (None, None)):
        status = frame.kit_status(flag, fitted)
        assert status["mismatch"] is False and status["why"] is None, (flag, fitted)


def test_a_levelled_mesh_far_above_the_default_with_the_setting_off_is_a_hint_not_a_decision():
    kit_bed = [[22.63, 23.4], [23.9, 24.17]]                  # this A350, kit fitted, the touchscreen's setting off
    mean = frame.mesh_mean(kit_bed)
    assert mean == pytest.approx(23.525)
    hint = frame.mesh_hint(mean, False)
    assert hint.startswith("The kit looks fitted but the touchscreen setting is off: the levelled print mesh reads Z23.5")
    assert frame.mesh_hint(mean, True) is None and frame.mesh_hint(mean, None) is None     # the setting on, or not read
    assert frame.mesh_hint(8.1, False) is None and frame.mesh_hint(9.0, False) is None     # a bed without the kit
    assert frame.mesh_hint(15.0, False) is None and frame.mesh_hint(15.1, False) is not None
    assert frame.mesh_mean([]) is None and frame.mesh_mean([[float("nan"), 23.0]]) is None
    # the hint is shown while the question is unanswered; it never answers it, and never makes a mismatch
    status = frame.kit_status(False, "", hint)
    assert status["fitted"] is None and status["mismatch"] is False and status["why"].startswith("The kit looks fitted")
    assert "Answer \"Quick-swap kit fitted\"" in status["why"]
    assert frame.kit_status(False, "no", hint)["why"] is None             # answered: the owner knows best


def test_a_calibration_is_refused_on_a_mismatch_with_the_reason_and_the_override():
    assert frame.kit_refusal(frame.kit_status(True, "yes"), "the red-dot calibration") is None
    assert frame.kit_refusal(None, "the red-dot calibration") is None
    why = frame.kit_refusal(frame.kit_status(False, "yes"), "the red-dot calibration")
    assert why.startswith("the red-dot calibration is not started: The quick-swap kit is fitted")
    assert "kit_mismatch_ok: true" in why


# -- the Setup page's step --------------------------------------------------------------------------

def kit_step(**kit):
    facts = done_facts(kit=dict(dict(flag=None, fitted=None, mismatch=False, why=None), **kit))
    return dict((s["id"], s) for s in g.steps(facts))["kit"]


def test_the_kit_step_is_done_only_when_answered_and_the_touchscreen_agrees():
    done = kit_step(flag=True, fitted="yes")
    assert done["state"] == "done" and done["level"] == "minimum" and g.counted(done)
    assert done["title"] == "Is the quick-swap kit fitted? The touchscreen must say the same."
    assert done["detail"] == "The kit is fitted, and the touchscreen's Quick Swap Kit setting is on: they agree."
    assert kit_step(flag=False, fitted="no")["state"] == "done"
    # not answered: to do, whatever the touchscreen says
    for flag in (True, False, None):
        step = kit_step(flag=flag)
        assert step["state"] == "todo" and "Not answered" in step["detail"]
        assert step["go"]["settings"] == "lhp-set-quick_swap_fitted"
    assert "setting is off" in kit_step(flag=False)["detail"]
    # answered, but the setting has not been read from the printer: not done yet
    unread = kit_step(fitted="yes")
    assert unread["state"] == "todo" and "has not been read from the printer yet" in unread["detail"]
    # a fresh install: one more Minimum step to do
    fresh = dict((s["id"], s) for s in g.steps({}))["kit"]
    assert fresh["state"] == "todo"
    assert g.summary(done_facts(kit=None))["left"] == 1


def test_a_mismatch_makes_the_kit_step_need_attention_with_the_warning():
    for flag, fitted in ((False, "yes"), (True, "no")):
        status = frame.kit_status(flag, fitted)
        step = dict((s["id"], s) for s in g.steps(done_facts(kit=status)))["kit"]
        assert step["state"] == "attention" and step["detail"] == status["why"]
        assert g.summary(done_facts(kit=status))["next"]["id"] == "kit"


def test_the_mesh_hint_is_shown_on_the_unanswered_kit_step():
    hint = frame.mesh_hint(23.5, False)
    step = dict((s["id"], s) for s in g.steps(done_facts(kit=frame.kit_status(False, "", hint))))["kit"]
    assert step["state"] == "todo" and "The kit looks fitted but the touchscreen setting is off" in step["detail"]


# -- stored meshes ----------------------------------------------------------------------------------

def stored(name, frame_=None, temp=60.0):
    grid = [[23.0 + 0.01 * i + 0.02 * j for j in range(3)] for i in range(3)]
    return bedmesh.make_entry(name, dict(grid=grid), "3DP", dict(bed_actual=temp), plate="PEI", frame=frame_)


def test_a_mesh_entry_carries_the_frame_it_was_read_in():
    assert stored("a", (347.0, 334.0))["frame"] == [347.0, 334.0]
    assert stored("b")["frame"] is None and stored("c", "nonsense")["frame"] is None
    assert bedmesh.entry_frame(stored("a", (347.0, 334.0)), (332.0, 319.0)) == (347.0, 334.0)
    assert bedmesh.entry_frame(stored("b"), (332.0, 319.0)) == (332.0, 319.0)      # one that does not say: the recorded frame


def test_a_mesh_read_in_another_frame_is_not_restorable_and_says_to_level_again():
    now = (332.0, 319.0)
    with pytest.raises(bedmesh.MeshRefused, match=r'the stored mesh "old" was read when the machine\'s travel ended at Y347 '
                                                  r"Z334, and it now ends at Y332 Z319 .*15\.0 mm off\. Do not put this mesh "
                                                  r"back: level the bed again"):
        bedmesh.check_restorable(stored("old", (347.0, 334.0)), machine=now)
    # an entry from before the frame was kept is taken as read in the recorded one
    with pytest.raises(bedmesh.MeshRefused, match="Do not put this mesh back"):
        bedmesh.check_restorable(stored("legacy"), machine=now, recorded=(347.0, 334.0))
    assert bedmesh.check_restorable(stored("legacy"), machine=now, recorded=now)
    assert bedmesh.check_restorable(stored("new", now), machine=now, recorded=(347.0, 334.0))
    assert bedmesh.check_restorable(stored("unknown machine", (347.0, 334.0)))     # the machine's frame not read: no judgement


def test_a_mesh_read_in_another_frame_is_not_offered_for_the_automatic_load():
    old, now = (347.0, 334.0), (332.0, 319.0)
    entries = [stored("PEI 60", old), stored("PEI cold", old, temp=21.0)]
    assert bedmesh.pick_stored(entries, "PEI cold", 60.0, 10.0, machine=old)[0]["name"] == "PEI 60"
    picked, why = bedmesh.pick_stored(entries, "PEI cold", 60.0, 10.0, machine=now)
    assert picked is None and "2 stored meshes were left out, read when the machine's travel ended somewhere else" in why
    assert "level the bed again" in why
    machine_grid = bedmesh.entry_grid(entries[1])
    plan = bedmesh.auto_plan("load", machine_grid, entries, "PEI cold", 60.0, 10.0, machine=now)
    assert plan["action"] == "none" and plan["entry"] is None
    # legacy entries follow the recorded frame; a mesh saved since the change is offered again
    legacy = [dict(e, frame=None) for e in entries]
    assert bedmesh.pick_stored(legacy, "PEI cold", 60.0, 10.0, machine=now, recorded=old)[0] is None
    assert bedmesh.pick_stored(legacy, "PEI cold", 60.0, 10.0, machine=now, recorded=now)[0]["name"] == "PEI 60"
    fresh = entries + [stored("PEI 60 new", now)]
    assert bedmesh.pick_stored(fresh, "PEI cold", 60.0, 10.0, machine=now)[0]["name"] == "PEI 60 new"
