"""filament.py without OctoPrint: the parsers, the run-out monitor, the job's modes and the builders.

Fixtures (tests/data/filament/):
- filament_m119_laser_fitted.txt: an M119 reply of firmware SM2-4.7.2, captured 2026-12-07 with the
  10W laser fitted (no print head, so no filament). Replies with the print head, filament in and
  out, are still to be recorded.
- filament_pushed_lines.txt: the patched firmware's lines as docs/firmware/README.md gives them
  (that firmware has not run on a machine yet), with lines that must not be taken for them.
"""
import math
import os

import pytest

from lhp_pkg import filament as f

DATA = os.path.join(os.path.dirname(__file__), "data", "filament")
LIMITS = dict(on=True, x=(0.0, 320.0), y=(0.0, 350.0), z=(0.0, 330.0))


def _lines(name):
    with open(os.path.join(DATA, name)) as handle:
        return handle.read().splitlines()


def _cfg(**changes):
    return f.config(dict(("filament_" + k, v) for k, v in changes.items()))


def _hold(**changes):
    hold = f.Hold("runout", 0.0)
    job = f.JobState()
    job.feed, job.hotend_target = 1800.0, 210.0
    hold.origin, hold.job, hold.limits = dict(x=100.0, y=50.0, z=0.3, e=62.5), job, LIMITS
    hold.lift_z, hold.park, hold.retracted, hold.saved_target, hold.hot = 10.3, (0.0, 0.0), 4.0, 210.0, True
    for key, value in changes.items():
        setattr(hold, key, value)
    return hold


# -- parsers ---------------------------------------------------------------------------------

def test_the_filament_lines_are_read_from_a_real_m119_reply():
    assert f.parse_m119(_lines("filament_m119_laser_fitted.txt")) == {0: "TRIGGERED", 1: "TRIGGERED"}
    assert f.parse_m119(["x_min: open", "ok"]) == {}
    assert f.parse_m119(["filament_extruder0: open"]) == {0: "open"}
    assert f.parse_m119(["filament_extruder0: maybe", "filament_extruder0: open ok"]) == {}


def test_which_word_means_empty_is_a_setting_with_the_firmware_source_as_the_default():
    assert f.DEFAULTS["filament_empty_word"] == "TRIGGERED"
    assert f.word_state("TRIGGERED", "TRIGGERED") == f.EMPTY and f.word_state("open", "TRIGGERED") == f.LOADED
    assert f.word_state("TRIGGERED", "open") == f.LOADED and f.word_state("open", "open") == f.EMPTY
    assert f.word_state("?", "open") == f.UNKNOWN
    assert f.other_word("open") == "TRIGGERED" and f.other_word("TRIGGERED") == "open"


def test_only_the_patched_firmwares_exact_lines_count_as_pushed_reports():
    rows = [row.split("\t") for row in _lines("filament_pushed_lines.txt") if row and not row.startswith("#")]
    assert len(rows) >= 12
    for line, expected in rows:
        got = f.parse_pushed(line)
        if expected == "-":
            assert got is None, line
        else:
            tool, state = expected.split()
            assert got == (int(tool), state), line


def test_position_limits_and_temperature_replies_are_parsed():
    m114 = "X:-19.00 Y:354.00 Z:325.00 E:12.34 Count X:0 Y:57280 Z:133600 B:0"
    assert f.parse_m114(["ok", m114, "ok"]) == dict(x=-19.0, y=354.0, z=325.0, e=12.34)
    assert f.parse_m114(["X:1.00 Y:2.00 Z:3.00 E:0.00"]) is None            # no counters: not an M114 reply
    m211 = "echo:Soft endstops: On  Min:  X-19.00 Y-10.00 Z0.00   Max:  X326.00 Y347.00 Z334.00"
    assert f.parse_m211([m211]) == dict(on=True, x=(-19.0, 326.0), y=(-10.0, 347.0), z=(0.0, 334.0))
    assert f.parse_m211(["ok"]) is None
    assert f.parse_m105(["ok T:209.8 /210.0 B:60.1 /60.0 @:64 B@:20"]) == (209.8, 210.0)
    assert f.parse_m105(["ok"]) is None
    assert f.is_print_head("3DP") and f.is_print_head(" 3dp ") and not f.is_print_head("10W LASER")
    assert not f.is_print_head(None)
    assert f.parse_toolhead("echo:Tool Head: 3DP") == "3DP"


# -- the monitor ---------------------------------------------------------------------------------

def _monitor(confirm=2, **state):
    m = f.RunoutMonitor(confirm)
    m.enabled = m.printing = m.print_head = True
    for key, value in state.items():
        setattr(m, key, value)
    m.start_job()
    return m


def test_no_reading_yet_is_unknown_not_loaded():
    m = f.RunoutMonitor()
    assert m.state == f.UNKNOWN and m.at is None and not m.active()


def test_run_out_is_confirmed_after_that_many_empty_readings_in_a_row_and_only_once():
    m = _monitor(confirm=3)
    assert m.reading(f.LOADED, 1.0) is None
    assert [m.reading(f.EMPTY, t) for t in (2.0, 3.0)] == [None, None]
    assert m.reading(f.EMPTY, 4.0) == f.RUNOUT
    assert m.reading(f.EMPTY, 5.0) is None and m.reading(f.EMPTY, 6.0) is None
    assert (m.state, m.at, m.how) == (f.EMPTY, 6.0, "m119")


def test_one_empty_reading_between_loaded_ones_is_a_blip_and_counts_for_nothing():
    m = _monitor(confirm=2)
    readings = [f.LOADED, f.EMPTY, f.LOADED, f.EMPTY, f.LOADED, f.EMPTY]
    assert [m.reading(state, float(t)) for t, state in enumerate(readings)] == [None] * 6
    assert m.reading(f.EMPTY, 9.0) == f.RUNOUT


def test_a_poll_without_an_answer_is_neither_empty_nor_loaded():
    m = _monitor(confirm=2)
    m.reading(f.LOADED, 1.0)
    assert m.reading(f.EMPTY, 2.0) is None
    m.missed()
    assert m.misses == 1 and m.empty_run == 1
    assert m.reading(f.EMPTY, 12.0) == f.RUNOUT


def test_a_pushed_line_is_already_debounced_so_one_is_enough():
    m = _monitor(confirm=5)
    m.reading(f.LOADED, 1.0, how="pushed")
    assert m.reading(f.EMPTY, 2.0, how="pushed") == f.RUNOUT
    assert m.reading(f.EMPTY, 3.0, how="pushed") is None


@pytest.mark.parametrize("off", ["enabled", "printing", "print_head"])
def test_it_never_fires_when_disabled_not_printing_or_without_the_print_head(off):
    m = _monitor(confirm=1)
    m.reading(f.LOADED, 1.0)
    setattr(m, off, False)
    assert [m.reading(f.EMPTY, t) for t in (2.0, 3.0, 4.0)] == [None] * 3
    assert m.check() is None and m.why_inactive()
    assert m.state == f.EMPTY                                  # the reading itself is still shown


def test_empty_from_the_start_of_a_job_is_a_warning_not_a_pause():
    m = _monitor(confirm=2)
    assert m.reading(f.EMPTY, 1.0) == f.EMPTY_AT_START
    assert [m.reading(f.EMPTY, t) for t in (2.0, 3.0, 4.0)] == [None] * 3      # warned once, never fires
    assert m.reading(f.LOADED, 5.0) is None                    # filament seen: armed from here on
    assert [m.reading(f.EMPTY, t) for t in (6.0, 7.0)] == [None, f.RUNOUT]


def test_readings_from_other_extruders_are_ignored():
    m = _monitor(confirm=1)
    m.reading(f.LOADED, 1.0)
    assert m.reading(f.EMPTY, 2.0, tool=1) is None and m.state == f.LOADED


def test_after_a_resume_it_can_fire_again_but_not_after_an_override_until_filament_is_seen():
    m = _monitor(confirm=2)
    m.reading(f.LOADED, 1.0)
    m.reading(f.EMPTY, 2.0)
    assert m.reading(f.EMPTY, 3.0) == f.RUNOUT
    m.resumed()
    assert [m.reading(f.EMPTY, t) for t in (4.0, 5.0)] == [None, f.RUNOUT]
    m.resumed(override=True)
    assert [m.reading(f.EMPTY, t) for t in (6.0, 7.0, 8.0)] == [None] * 3
    m.reading(f.LOADED, 9.0)
    assert [m.reading(f.EMPTY, t) for t in (10.0, 11.0)] == [None, f.RUNOUT]


def test_a_pushed_empty_that_is_still_true_when_the_job_goes_on_fires_at_the_next_look():
    m = _monitor(confirm=2)
    m.reading(f.LOADED, 1.0, how="pushed")
    assert m.reading(f.EMPTY, 2.0, how="pushed") == f.RUNOUT
    m.resumed()
    assert m.check() == f.RUNOUT and m.check() is None


# -- the job's modes --------------------------------------------------------------------------------

def test_the_jobs_modes_feed_rate_position_and_targets_are_followed_from_the_sent_lines():
    job = f.JobState()
    assert (job.absolute, job.e_absolute, job.feed, job.e, job.hotend_target, job.tool) == (True, True, None, None, None, 0)
    for line in ("M140 S60", "M104 S210 ; nozzle", "M190 S60", "M109 S210", "G90", "M82", "G92 E0",
                 "G1 Z0.3 F600", "G1 X50 Y50 F6000", "N12 G1 X100 Y50 E2.5 F1800*71", "g1 x100 y100 e5"):
        job.sent(line)
    assert job.as_dict() == dict(absolute=True, e_absolute=True, feed=1800.0, x=100.0, y=100.0, z=0.3, e=5.0,
                                 hotend_target=210.0, bed_target=60.0, tool=0)
    job.sent("M83")
    job.sent("G1 X110 E0.5")
    assert (job.e_absolute, job.e, job.x) == (False, 5.5, 110.0)
    job.sent("G91")
    job.sent("G1 X-10 Z0.2 E0.25 F900")
    assert (job.absolute, job.x, job.z, job.e, job.feed) == (False, 100.0, 0.5, 5.75, 900.0)
    job.sent("M82")                                            # under G91 the firmware still adds E
    job.sent("G1 E1")
    assert job.e == 6.75 and job.e_relative()
    job.sent("G90")
    job.sent("G1 E7")
    assert job.e == 7.0 and not job.e_relative()
    job.sent("T1")
    job.sent("M104 S0 T0")                                     # another tool's heater
    assert job.tool == 1 and job.hotend_target == 210.0
    job.sent("M104 S190")
    job.sent("M109 R185")
    assert job.hotend_target == 185.0


def test_a_home_or_a_bare_g92_makes_the_followed_position_unknown_not_wrong():
    job = f.JobState()
    for line in ("G1 X10 Y20 Z3 E4", "G28 X Y"):
        job.sent(line)
    assert (job.x, job.y, job.z, job.e) == (None, None, 3.0, 4.0)
    job.sent("G92 E0 Z5")
    assert (job.z, job.e) == (5.0, 0.0)
    job.sent("G92")
    assert (job.x, job.y, job.z, job.e) == (None, None, None, None)
    job.sent("G91")
    job.sent("G1 X5")                                          # relative from an unknown place: still unknown
    assert job.x is None
    copy = job.copy()
    job.sent("G90")
    assert copy.absolute is False and job.absolute is True
    for junk in ("", None, "; comment", "M117 Hello E5", "(note)"):
        job.sent(junk)


# -- settings -----------------------------------------------------------------------------------

def test_everything_is_off_by_default_and_the_defaults_pass_their_own_checks():
    assert f.DEFAULTS["filament_monitor"] is False
    assert f.DEFAULTS["filament_polarity_learned"] is None and f.DEFAULTS["filament_lengths_set"] is False
    cfg = f.config({})
    assert (cfg["monitor"], cfg["poll_s"], cfg["confirm"], cfg["empty_word"]) == (False, 5.0, 2, "TRIGGERED")
    assert (cfg["retract_mm"], cfg["lift_mm"], cfg["standby_temp"], cfg["standby_min"]) == (4.0, 10.0, 150.0, 5.0)
    assert cfg["min_temp"] == 170.0
    assert set(f.RANGES) < set(f.DEFAULTS) and all(k.startswith("filament_") for k in f.DEFAULTS)
    from lhp_pkg import settings
    assert all(settings.DEFAULTS[k] == v for k, v in f.DEFAULTS.items())     # OctoPrint knows them as settings


@pytest.mark.parametrize("key, value, message", [
    ("filament_poll_s", 0.2, "from 1 to 60"),
    ("filament_confirm", 0, "from 1 to 10"),
    ("filament_lift_mm", 51, "from 0 to 50"),
    ("filament_retract_mm", -1, "from 0 to 20"),
    ("filament_park_x", 401, "from -50 to 400"),
    ("filament_standby_temp", 201, "from 0 to 200"),
    ("filament_min_temp", 150, "from 170 to 280"),
    ("filament_load_mm", 301, "from 0 to 300"),
    ("filament_purge_feed", 5, "from 30 to 600"),
    ("filament_travel_feed", "fast", "not a number"),
    ("filament_lift_mm", float("nan"), "not a finite number"),
    ("filament_lift_mm", float("inf"), "not a finite number"),
    ("filament_unload_mm", None, "not a number"),
    ("filament_empty_word", "closed", "TRIGGERED or open"),
])
def test_a_filament_setting_out_of_range_or_not_a_number_is_refused(key, value, message):
    with pytest.raises(f.FilamentError, match=message):
        f.config({key: value})


def test_the_park_position_is_checked_against_the_soft_limits():
    assert f.park_problem(_cfg(), LIMITS) is None
    assert "X 330 is outside" in f.park_problem(_cfg(park_x=330), LIMITS)
    assert "Y -5 is outside" in f.park_problem(_cfg(park_y=-5), LIMITS)
    assert "not known" in f.park_problem(_cfg(), None)


# -- the builders --------------------------------------------------------------------------------

def test_the_pause_moves_are_retract_lift_and_park_in_that_order():
    plan = f.pause_plan(dict(x=100.0, y=50.0, z=0.3, e=62.5), LIMITS, _cfg(), hot=True)
    assert plan["lines"] == ["G90", "M83", "G1 E-4 F1800", "G1 Z10.3 F600", "G1 X0 Y0 F6000"]
    assert (plan["lift_z"], plan["retracted"], plan["park"], plan["notes"]) == (10.3, 4.0, (0.0, 0.0), [])
    plan = f.pause_plan(dict(x=1.0, y=2.0, z=5.0, e=0.0), LIMITS,
                        _cfg(retract_mm=1.5, retract_feed=900, lift_mm=2.5, z_feed=300, park_x=310.5, park_y=12,
                             travel_feed=4000), hot=True)
    assert plan["lines"] == ["G90", "M83", "G1 E-1.5 F900", "G1 Z7.5 F300", "G1 X310.5 Y12 F4000"]


def test_near_the_top_of_the_travel_the_lift_is_clamped_below_the_soft_limit():
    plan = f.pause_plan(dict(x=10.0, y=10.0, z=325.0, e=0.0), LIMITS, _cfg(), hot=True)
    assert "G1 Z329 F600" in plan["lines"] and plan["lift_z"] == 329.0
    assert "the lift is 4.00 mm, not 10" in plan["notes"][0]
    plan = f.pause_plan(dict(x=10.0, y=10.0, z=329.6, e=0.0), LIMITS, _cfg(), hot=True)
    assert not any(line.startswith("G1 Z") for line in plan["lines"]) and plan["lift_z"] == 329.6
    assert "no lift" in plan["notes"][0]
    for line in plan["lines"]:
        code, params = f.words(line)
        assert params.get("Z", 0) <= 330.0


def test_a_cold_nozzle_is_not_asked_to_retract():
    plan = f.pause_plan(dict(x=10.0, y=10.0, z=1.0, e=0.0), LIMITS, _cfg(), hot=False)
    assert plan["lines"] == ["G90", "M83", "G1 Z11 F600", "G1 X0 Y0 F6000"] and plan["retracted"] == 0.0
    assert "no retract" in plan["notes"][0]


def test_a_park_position_outside_the_limits_is_left_out_not_clamped():
    plan = f.pause_plan(dict(x=10.0, y=10.0, z=1.0, e=0.0), LIMITS, _cfg(park_x=325), hot=True)
    assert plan["lines"] == ["G90", "M83", "G1 E-4 F1800", "G1 Z11 F600"] and plan["park"] is None
    assert "not parked" in plan["notes"][0]


def test_no_move_is_planned_without_the_soft_limits_or_from_a_position_outside_them():
    with pytest.raises(f.FilamentError, match="soft limits are not known"):
        f.pause_plan(dict(x=10.0, y=10.0, z=1.0, e=0.0), None, _cfg(), hot=True)
    with pytest.raises(f.FilamentError, match="outside the printer's travel"):
        f.pause_plan(dict(x=-30.0, y=10.0, z=1.0, e=0.0), LIMITS, _cfg(), hot=True)
    with pytest.raises(f.FilamentError, match="not a finite"):
        f.pause_plan(dict(x=float("nan"), y=10.0, z=1.0, e=0.0), LIMITS, _cfg(), hot=True)


def test_the_way_back_goes_up_across_down_and_restores_the_job_exactly():
    plan = f.resume_plan(_hold(), _cfg(), LIMITS)
    assert plan["lines"] == ["G90", "M83", "G1 Z10.3 F600", "G1 X100 Y50 F6000", "G1 Z0.3 F600", "G1 E4 F1800",
                             "G92 E62.5", "G1 F1800", "G90", "M82"]
    assert plan["notes"] == []


def test_after_a_purge_the_way_back_retracts_first_and_undoes_exactly_that():
    plan = f.resume_plan(_hold(retracted=0.0), _cfg(), LIMITS)
    assert plan["lines"][:3] == ["G90", "M83", "G1 E-4 F1800"] and plan["lines"][6] == "G1 E4 F1800"
    e_moves = [f.words(line)[1]["E"] for line in plan["lines"] if line.startswith("G1 E")]
    assert sum(e_moves) == 0.0


def test_a_job_in_relative_extrusion_or_relative_positioning_gets_its_modes_back_last():
    hold = _hold()
    hold.job.e_absolute = False
    assert f.resume_plan(hold, _cfg(), LIMITS)["lines"][-4:] == ["G92 E62.5", "G1 F1800", "G90", "M83"]
    hold.job.absolute = False
    lines = f.resume_plan(hold, _cfg(), LIMITS)["lines"]
    assert lines[-2:] == ["G91", "M83"]
    assert lines[:2] == ["G90", "M83"] and "G1 X100 Y50 F6000" in lines      # the way back itself is absolute
    hold.job.e_absolute = True
    assert f.resume_plan(hold, _cfg(), LIMITS)["lines"][-2:] == ["G91", "M82"]


def test_a_job_that_had_set_no_feed_rate_gets_the_firmwares_default_back():
    hold = _hold()
    hold.job.feed = None
    plan = f.resume_plan(hold, _cfg(), LIMITS)
    assert "G1 F1500" in plan["lines"] and "no feed rate" in plan["notes"][0]
    assert not any(line.startswith("G1 F1800") for line in plan["lines"])


def test_a_cooled_nozzle_is_reheated_to_the_jobs_own_target_before_the_way_back():
    plan = f.resume_plan(_hold(cooled=True, hot=False), _cfg(), LIMITS)
    assert plan["lines"][0] == "M109 S210" and "G1 E4 F1800" in plan["lines"]


def test_the_way_back_moves_no_filament_when_the_nozzle_cannot_be_known_hot():
    plan = f.resume_plan(_hold(hot=False), _cfg(), LIMITS)
    assert not any(" E" in line and line.startswith("G1") for line in plan["lines"])
    assert "not undone" in plan["notes"][0]
    plan = f.resume_plan(_hold(cooled=True, hot=False, saved_target=None), _cfg(), LIMITS)
    assert not any(line.startswith(("M109", "M104", "G1 E")) for line in plan["lines"])
    plan = f.resume_plan(_hold(cooled=True, hot=False, saved_target=160.0), _cfg(), LIMITS)
    assert plan["lines"][0] == "M109 S160"                     # the job's own target back, but too cold to extrude
    assert not any(line.startswith("G1 E") for line in plan["lines"])


def test_filament_moves_are_relative_and_use_the_set_lengths_and_speeds():
    cfg = _cfg(unload_mm=75, unload_feed=1200, load_mm=55.5, load_feed=240, purge_mm=12, purge_feed=120)
    assert f.unload_lines(cfg) == ["M83", "G1 E5 F120", "G1 E-75 F1200"]
    assert f.load_lines(cfg) == ["M83", "G1 E55.5 F240"]
    assert f.purge_lines(cfg) == ["M83", "G1 E12 F120"]
    assert f.unload_lines(_cfg(unload_mm=0)) == ["M83"]
    with pytest.raises(f.FilamentError, match="from 0 to 300"):
        f.load_lines(dict(cfg, load_mm=500))                   # a number that skipped the settings check


def test_no_filament_move_is_planned_for_a_cold_or_unknown_nozzle():
    cfg = _cfg()
    assert f.reheat_lines(cfg, 210.0) == ["M109 S210"]
    with pytest.raises(f.FilamentError, match="not known"):
        f.reheat_lines(cfg, None)
    with pytest.raises(f.FilamentError, match="below the 170 C"):
        f.reheat_lines(cfg, 160.0)
    with pytest.raises(f.FilamentError, match="from 0 to 300"):
        f.reheat_lines(cfg, 400.0)
    assert f.restore_lines(160.0) == ["M109 S160"]             # putting a job's low target back is not a filament move
    assert f.hot_enough(cfg, 205.0) is None
    assert "below the 170 C" in f.hot_enough(cfg, 169.0) and "could not be read" in f.hot_enough(cfg, None)
    assert f.hot_enough(_cfg(min_temp=200), 190.0)


def test_heater_targets_are_never_raised_above_what_the_job_had_set():
    job = f.JobState()
    assert f.job_target(job) is None and f.job_target(job, 0.0) is None
    job.hotend_target = 210.0
    assert f.job_target(job, 215.0) == 210.0 and f.job_target(job, 200.0) == 200.0 and f.job_target(job) == 210.0
    cfg = _cfg(standby_temp=150)
    assert f.standby_lines(cfg, 210.0) == ["M104 S150"]
    assert f.standby_lines(cfg, 150.0) == [] and f.standby_lines(cfg, 140.0) == []     # would not lower it
    assert f.standby_lines(cfg, None) == []
    assert f.standby_lines(_cfg(standby_temp=0), 210.0) == ["M104 S0"]


def test_the_commands_that_are_unsafe_on_this_firmware_are_never_built_or_sent():
    assert set(f.NEVER_SEND) == {"G27", "M600", "M25", "M76"}
    for code in f.NEVER_SEND:
        with pytest.raises(f.FilamentError, match="refusing to send " + code):
            f.never_sent(["G90", code + " X1"])
    built = (f.pause_plan(dict(x=1.0, y=2.0, z=3.0, e=4.0), LIMITS, _cfg(), True)["lines"]
             + f.resume_plan(_hold(cooled=True), _cfg(), LIMITS)["lines"] + f.unload_lines(_cfg())
             + f.load_lines(_cfg()) + f.purge_lines(_cfg()) + f.standby_lines(_cfg(), 210.0))
    codes = {f.words(line)[0] for line in built}
    assert codes == {"G90", "M82", "M83", "G1", "G92", "M104", "M109"}
    for line in built:
        for value in f.words(line)[1].values():
            assert math.isfinite(value)
