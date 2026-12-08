"""The guided setup (setup_guide.py) over dicts of facts: what each step says for what the plugin knows.

Fork issue #24: the owner asked for "a guided setup (minimum / medium / fine)". The steps are worked
out only from facts the plugin holds; what it cannot see is a manual tick.
"""
import pytest

from lhp_pkg import setup_guide as g

TODAY = "2026-12-07"
ALL_TICKS = dict((key, TODAY) for key in g.TICKS if key != "printing")


def done_facts(**changes):
    """A machine where everything is set up: a 10W with its camera, calibrated, burned, ticked."""
    facts = dict(
        ticks=dict(ALL_TICKS),
        detected=dict(laser=True, module="10W", toolhead="10W LASER", security=0),
        door="shut", no_door=False, thermal="missing", homed=True, auto_home=False,
        bridge=True, bridge_setting=True, bridge_port=2323, lightburn_connected=True, mode="flat", focus_z=37.7,
        flat_bed_z=31.95, focus_offset=5.75, module_name="10W", probe=False, platform_height=0.0,
        module_gap=2.0, module_gap_default=10.0, beam_offset=(5.6, 5.7), beam_offset_default=(2.0, 0.0),
        backlash_x=0.0, purifier=dict(enabled=True, linked=True, sensor=True), has_camera=True, touchscreen=True,
        height_map=True, filament=dict(monitor=True, lengths=True, polarity=True, timed=True),
        camera_libs=True, overview=True,
        camera_model=dict(z_range=[80.0, 330.0], bed_plane=True, since="2026-12-05"),
        standoff=dict(value=80.0, lo=80.0, hi=150.0, ok=True, suggest=None),
        dot_calibrated=True, burns=3, markers=dict(ok=True, found=4, rms=0.06, message=None), meshes=2,
        kit=dict(flag=True, fitted="yes", mismatch=False, why=None),
    )
    facts.update(changes)
    return facts


def by_id(facts):
    return dict((s["id"], s) for s in g.steps(facts))


def test_a_fresh_install_has_every_minimum_step_to_do_and_the_safety_kit_comes_first():
    out = g.summary({})
    steps = dict((s["id"], s) for s in out["steps"])
    minimum = [s for s in out["steps"] if s["level"] == "minimum" and g.counted(s)]
    assert all(s["state"] == "todo" for s in minimum)
    assert out["left"] == len(minimum) == out["levels"][0]["total"] and out["levels"][0]["done"] == 0
    assert out["next"]["id"] == "safety"
    assert "press Detect" in steps["machine"]["detail"]
    assert steps["purifier"]["state"] == "optional" and steps["height_map"]["state"] == "optional"
    assert [lv["id"] for lv in out["levels"]] == ["minimum", "medium", "fine"]      # no 3D printing until asked
    assert 12 <= len(out["steps"]) <= 19


def test_an_owner_without_the_probe_board_is_told_to_type_the_bed_height_in_the_settings():
    step = by_id(done_facts(flat_bed_z=None, probe=False))["bed_focus"]
    assert step["state"] == "todo"
    assert "Settings > OctoBurn > The bed and the laser module > Bed height" in step["detail"] and "Probe here" not in step["detail"]
    assert step["go"]["settings"] == "lhp-set-flat_bed_z"
    with_probe = by_id(done_facts(flat_bed_z=None, probe=True))["bed_focus"]
    assert "Use last result as bed" in with_probe["detail"] and "Bed height" in with_probe["detail"]


def test_the_bed_focus_height_is_said_as_a_number_with_what_it_is_made_of():
    step = by_id(done_facts(platform_height=8.5))["bed_focus"]
    assert step["state"] == "done"
    assert "Bed focus height: Z 46.20 (bed Z 31.95 + 10W offset 5.75 + 8.5 fitted)." in step["detail"]
    missing = by_id(done_facts(focus_offset=None))["bed_focus"]
    assert missing["state"] == "todo" and "focus offset is not set" in missing["detail"]
    assert missing["go"]["settings"] == "lhp-set-laser_modules"


def test_goggles_enclosure_and_extinguisher_stay_to_do_until_the_owner_ticks_them():
    ticks = dict(ALL_TICKS)
    del ticks["safety"]
    out = g.summary(done_facts(ticks=ticks))
    steps = dict((s["id"], s) for s in out["steps"])
    assert steps["safety"]["state"] == "todo" and steps["safety"]["tick"]["done"] is False
    assert "goggles" in steps["safety"]["tick"]["label"]
    assert out["left"] == 1 and out["next"]["id"] == "safety"
    ticked = by_id(done_facts())["safety"]
    assert ticked["state"] == "done" and ticked["tick"]["date"] == TODAY and TODAY in ticked["detail"]


def test_a_calibration_whose_range_excludes_the_stand_off_needs_attention_and_names_the_fix():
    facts = done_facts(standoff=dict(value=50.0, lo=80.0, hi=150.0, ok=False, suggest=80.0))
    step = by_id(facts)["camera_calibration"]
    assert step["state"] == "attention"
    assert "Stand-off (50 mm) is outside it" in step["detail"] and "press Set Stand-off to 80 mm" in step["detail"]
    assert "Z 80 to 330" in step["detail"]
    assert step["go"] == dict(tab="setup", card="lhp-go-calib", where="Calibrate tab, Close-up camera and red dot")
    none_fits = by_id(done_facts(standoff=dict(value=50.0, lo=None, hi=None, ok=False, suggest=None)))
    assert none_fits["camera_calibration"]["state"] == "attention"
    assert "calibrate again" in none_fits["camera_calibration"]["detail"]


def test_with_everything_done_nothing_is_left_and_there_is_no_next_step():
    out = g.summary(done_facts())
    assert out["left"] == 0 and out["next"] is None
    assert all(s["state"] == "done" for s in out["steps"]), [(s["id"], s["state"]) for s in out["steps"]]
    assert all(lv["done"] == lv["total"] for lv in out["levels"])


def test_values_changed_from_the_shipped_ones_count_as_set_and_the_shipped_ones_need_a_tick():
    ticks = dict(ALL_TICKS)
    for key in ("module_gap", "beam_offset", "backlash"):
        del ticks[key]
    shipped = by_id(done_facts(ticks=ticks, module_gap=10.0, beam_offset=(2.0, 0.0), backlash_x=0.0))
    for key in ("module_gap", "beam_offset", "backlash"):
        assert shipped[key]["state"] == "todo" and shipped[key]["tick"]["done"] is False, key
    assert "air-assist nozzle" in shipped["module_gap"]["detail"]
    measured = by_id(done_facts(ticks=ticks, backlash_x=0.52))
    for key in ("module_gap", "beam_offset", "backlash"):
        assert measured[key]["state"] == "done", key
    assert measured["backlash"]["detail"] == "X backlash: 0.52 mm."


def test_the_laser_link_and_the_first_burn_are_read_from_the_bridge_and_the_burn_history():
    ticks = dict(ALL_TICKS)
    del ticks["lightburn"], ticks["first_burn"]
    off = by_id(done_facts(ticks=ticks, bridge=False, bridge_setting=False, lightburn_connected=False, burns=0,
                           mode=None))
    assert off["bridge"]["state"] == "todo" and off["lightburn"]["state"] == "todo"
    assert off["first_burn"]["state"] == "todo" and "No mode is set" in off["first_burn"]["detail"]
    restart = by_id(done_facts(bridge=False, bridge_setting=True))["bridge"]
    assert restart["state"] == "attention" and "restart OctoPrint" in restart["detail"]
    burned = by_id(done_facts(ticks=ticks, lightburn_connected=False, burns=1))
    assert burned["first_burn"]["state"] == "done" and burned["lightburn"]["state"] == "todo"


def test_a_laser_that_will_not_fire_or_thermal_runaway_on_needs_attention():
    unseated = by_id(done_facts(detected=dict(laser=True, module="10W", toolhead="10W LASER", security=4)))
    assert unseated["machine"]["state"] == "attention" and "will not fire" in unseated["machine"]["detail"]
    thermal = by_id(done_facts(thermal="enabled"))["machine"]
    assert thermal["state"] == "attention" and "Set up for the laser" in thermal["detail"]
    no_enclosure = by_id(done_facts(door=None, no_door=True))["machine"]
    assert no_enclosure["state"] == "done" and "no enclosure door" in no_enclosure["detail"]
    unread = by_id(done_facts(door=None, no_door=False))["machine"]
    assert unread["state"] == "todo" and "door has not been read" in unread["detail"]


def test_a_module_without_a_camera_makes_the_camera_steps_not_apply_and_not_count():
    out = g.summary(done_facts(has_camera=False, camera_model=None, dot_calibrated=False, markers=None))
    steps = dict((s["id"], s) for s in out["steps"])
    for key in ("camera", "camera_calibration", "red_dot", "wide_calibration", "markers"):
        assert steps[key]["state"] == "not_applicable", key
    medium = [lv for lv in out["levels"] if lv["id"] == "medium"][0]
    assert medium["total"] == 0 and out["next"] is None


def test_missing_camera_libraries_need_attention():
    step = by_id(done_facts(camera_libs=False))["camera"]
    assert step["state"] == "attention" and "numpy and OpenCV" in step["detail"]


def test_the_printing_steps_show_only_with_the_i_also_3d_print_tick():
    hidden = g.summary(done_facts(meshes=0))
    assert not [s for s in hidden["steps"] if s["level"] == "printing"]
    assert hidden["printing"]["done"] is False and hidden["next"] is None
    shown = g.summary(done_facts(ticks=dict(ALL_TICKS, printing=TODAY), meshes=0,
                                 filament=dict(monitor=True, lengths=True, polarity=False, timed=True)))
    steps = dict((s["id"], s) for s in shown["steps"])
    assert steps["bed_mesh"]["state"] == "todo" and steps["filament"]["state"] == "todo"
    assert "Filament is loaded now" in steps["filament"]["detail"]
    assert shown["printing"]["done"] is True and shown["levels"][-1]["id"] == "printing"
    assert shown["left"] == 0                                    # a first burn does not wait for 3D printing


def test_ticks_round_trip_and_unknown_ids_or_non_booleans_are_refused():
    ticks = g.tick({}, "safety", True, TODAY)
    assert ticks == {"safety": TODAY}
    assert g.tick(ticks, "arming", True, "2026-12-08") == {"safety": TODAY, "arming": "2026-12-08"}
    assert g.tick(ticks, "safety", False, TODAY) == {}
    assert g.tick({}, "safety", False, TODAY) == {}                 # clearing what is not there is fine
    for bad_id in ("machine", "nonsense", "", None, 3, ["safety"]):
        with pytest.raises(ValueError, match="setup step"):
            g.tick({}, bad_id, True, TODAY)
    for bad_done in (1, 0, "true", "yes", None, [True], {}):
        with pytest.raises(ValueError, match="done must be true or false"):
            g.tick({}, "safety", bad_done, TODAY)


def test_stored_ticks_that_cannot_be_used_are_left_out_not_an_error():
    stored = {"safety": TODAY, "gone_in_a_later_version": TODAY, "arming": True, "lightburn": "yesterday",
              "module_gap": None}
    assert g.clean_ticks(stored) == {"safety": TODAY}
    for junk in (None, "safety", [1, 2], 5):
        assert g.clean_ticks(junk) == {}
        assert g.summary(dict(ticks=junk))["left"] > 0


def test_every_step_has_the_fields_the_page_reads():
    for facts in ({}, done_facts(), done_facts(ticks=dict(ALL_TICKS, printing=TODAY)), done_facts(has_camera=False)):
        steps = g.steps(facts)
        ids = [s["id"] for s in steps]
        assert ids == list(g.STEP_IDS)                         # one each, in the order shown
        for s in steps:
            assert s["level"] in g.LEVELS and s["state"] in g.STATES, s["id"]
            assert s["title"] and s["detail"], s["id"]
            assert s["why"].endswith(".") and s["why"].count(". ") == 0, s["id"]      # one sentence
            assert set(s["needs"]) <= set(g.STEP_IDS) and s["id"] not in s["needs"], s["id"]
            assert g.STEP_IDS.index(s["id"]) > max([g.STEP_IDS.index(n) for n in s["needs"]] or [-1]), s["id"]
            if s["tick"] is not None:
                assert s["tick"]["id"] == s["id"] and s["id"] in g.TICKS
            if s["go"] is not None:
                assert s["go"]["where"] and len([k for k in ("tab", "settings", "octoprint") if k in s["go"]]) == 1
    assert set(g.TICKS) - {"printing"} <= set(g.STEP_IDS)
