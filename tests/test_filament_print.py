"""A simulated print with a filament run-out, played through the plugin's hooks.

filament_fakes.FilamentPrinter streams tests/data/filament/filament_job_square.gcode to a fake
Snapmaker with the print head: every line goes through the plugin's queuing, sending and sent
hooks, every reply through the received hook, a pause and a resume behave as OctoPrint's do. The
spool ends in the middle of the job. Time is the fake clock: one second per job line.
"""
import os

import pytest

from filament_fakes import FilamentRig
from lhp_pkg import filament as f
from test_plugin import module  # noqa: F401  (a fixture)

DATA = os.path.join(os.path.dirname(__file__), "data", "filament")


def job(name="filament_job_square.gcode"):
    with open(os.path.join(DATA, name)) as handle:
        return [line.strip() for line in handle if line.strip() and not line.startswith(";")]


def no_markers(lines):
    """The bridge's numbered sync echoes are not part of what is being checked."""
    return [line for line in lines if not line.startswith("M118 ")]


def run_out(rig, lines=None, ends_after=42.0):
    """Start the job and let the spool end: returns once the print has paused and parked."""
    rig.machine.ends_after = ends_after
    rig.printer.start(lines or job())
    assert rig.printer.run() is False, "the print was not paused"
    return rig.fil.hold


def last_job_line(rig):
    return rig.printer.job[rig.printer.cursor - 1]


@pytest.fixture
def rig(module, tmp_path):
    return FilamentRig(module, tmp_path)


# -- the whole flow ------------------------------------------------------------------------------

def test_a_run_out_pauses_parks_waits_and_resumes_exactly_where_the_job_was(rig):
    m, printer = rig.machine, rig.printer
    hold = run_out(rig)

    # confirmed after two empty readings in a row, not one
    wire = printer.lines()
    ended = wire.index("G1 X100 Y50 E42.5")                    # the line that used up the spool
    assert wire[ended:].count("M119") == 2 and wire.count("M119") >= 4
    assert rig.fil.monitor.fired and rig.fil.monitor.state == f.EMPTY

    # OctoPrint's own pause was asked for, and its event and the FilamentChange event fired
    assert printer.state == "paused" and printer.events == ["PrintStarted", "PrintPaused"]
    assert [event for event, _ in rig.bus.fired] == ["FilamentChange"]
    assert rig.bus.fired[0][1]["reason"] == "runout"
    shown = rig.notices("error")
    assert len(shown) == 1 and "ran out" in shown[0]["message"] and "Filament run-out" in shown[0]["title"]

    # where the print stopped, from the job's own last line
    stopped = f.words(last_job_line(rig))[1]
    x0, y0, e0 = stopped["X"], stopped["Y"], stopped["E"]
    assert hold.origin == dict(x=x0, y=y0, z=0.3, e=e0)
    assert (hold.reason, hold.phase, hold.saved_target, hold.bed_target) == ("runout", "parked", 210.0, 60.0)

    # the exact lines after the job's last one: the reading that confirmed it, OctoPrint's own M400 /
    # M114, the limits and the position (M400 first, so the buffered moves have finished), the moves
    after = no_markers(wire[wire.index(last_job_line(rig), ended) + 1:])
    assert after == ["M119", "M400", "M114", "M211", "M400", "M114",
                     "G90", "M83", "G1 E-4 F1800", "G1 Z10.3 F600", "G1 X0 Y0 F6000", "M400", "M114"]
    assert (m.x, m.y, m.z) == (0.0, 0.0, 10.3) and m.e == pytest.approx(e0 - 4.0)
    # the job hold: the bed mesh guard's two looks (the start, after the home), then only while the moves ran
    assert printer.holds == [True, False] * 3 and printer.held == 0
    assert (m.nozzle_target, m.bed_target) == (210.0, 60.0)    # nothing has touched the heaters yet

    # standby: the nozzle after five minutes, never the bed
    status = rig.fil.status()
    assert status["hold"]["standby_left_s"] == 300 and status["hold"]["why"] == "the filament ran out"
    rig.wait(298)
    assert "M104 S150" not in printer.lines() and m.nozzle_target == 210.0
    rig.wait(3)
    assert printer.lines().count("M104 S150") == 1
    assert (m.nozzle_target, m.bed_target) == (150.0, 60.0) and hold.cooled
    rig.wait(120)
    assert m.nozzle == pytest.approx(150.0) and printer.lines().count("M104 S150") == 1

    # Resume is refused while the sensor reads empty
    with pytest.raises(ValueError, match="sensor reads empty"):
        rig.api("filament_resume")
    assert printer.state == "paused" and rig.fil.hold is hold

    # unload: reheated to the job's own target first, then the moves
    since = len(printer.wire)
    assert rig.api("filament_unload") == dict(started="unload")
    assert no_markers(printer.lines(since)) == ["M109 S210", "M105", "M400", "M114",
                                                "M83", "G1 E5 F150", "G1 E-80 F1500", "M400", "M114"]
    assert m.nozzle == pytest.approx(210.0) and not hold.cooled

    # new filament in: load, purge twice
    m.set_filament(True)
    since = len(printer.wire)
    rig.api("filament_load")
    rig.api("filament_purge")
    rig.api("filament_purge")
    moves = [line for line in printer.lines(since) if line.startswith(("G1", "M83"))]
    assert moves == ["M83", "G1 E60 F300", "M83", "G1 E10 F150", "M83", "G1 E10 F150"]
    assert m.cold == [] and (m.x, m.y, m.z) == (0.0, 0.0, 10.3)

    # resume: the sensor and the position are read, then the way back runs before the job's next line
    since, next_line = len(printer.wire), printer.job[printer.cursor]
    assert rig.api("filament_resume") == dict(started="resume")
    back = no_markers(printer.lines(since))
    assert back == ["M119", "M400", "M114",
                    "G90", "M83", "G1 E-4 F1800", "G1 Z10.3 F600", "G1 X%g Y%g F6000" % (x0, y0), "G1 Z0.3 F600",
                    "G1 E4 F1800", "G92 E%g" % e0, "G1 F1800", "G90", "M82"]
    assert (m.x, m.y, m.z, m.e) == (x0, y0, 0.3, e0)
    assert (m.relative, m.e_relative, m.feed) == (False, False, 1800.0)
    assert printer.state == "printing" and rig.fil.hold is None
    assert rig.notices("success")

    # ... and the job goes on to its end: every line sent once, in order, none of ours among them
    since = len(printer.wire)
    assert printer.run() is True
    assert printer.lines(since)[0] == next_line and printer.job_lines() == job()
    assert m.e == 117.0 and m.unsafe == [] and printer.dropped == []
    assert printer.events == ["PrintStarted", "PrintPaused", "PrintResumed", "PrintDone"]
    targets = [f.words(line)[1].get("S") for line in printer.lines() if line.startswith(("M104", "M109"))]
    assert max(targets) == 210.0                               # never above what the job had set


def test_the_same_flow_with_the_work_in_threads_of_its_own_as_in_octoprint(module, tmp_path):
    """In OctoPrint the pause, the buttons and the resume each run in a thread; the hooks do not wait."""
    rig = FilamentRig(module, tmp_path).threaded()
    m, printer = rig.machine, rig.printer
    hold = run_out(rig)
    rig.join()
    assert hold.phase == "parked" and (m.x, m.y, m.z) == (0.0, 0.0, 10.3) and rig.fil.busy is None
    rig.wait(301)
    assert m.nozzle_target == 150.0
    with pytest.raises(ValueError, match="sensor reads empty"):
        rig.api("filament_resume")
    rig.api("filament_unload")
    m.set_filament(True)
    rig.api("filament_load")
    rig.api("filament_purge")
    assert rig.fil.busy is None and rig.fil.error is None and m.nozzle == pytest.approx(210.0)
    rig.api("filament_resume")
    assert printer.state == "printing" and rig.fil.hold is None and rig.fil.busy is None
    assert printer.run() is True and printer.job_lines() == job() and m.e == 117.0 and m.unsafe == []
    # the bed mesh guard's two looks, then the pause moves and the three buttons
    assert printer.holds == [True, False] * 6 and printer.held == 0


def test_a_button_that_fails_leaves_the_pause_in_place_and_the_standby_clock_running(rig):
    hold = run_out(rig)
    rig.machine.set_filament(True)
    rig.printer.state = "offline"                               # the printer drops off in the middle
    rig.printer.is_paused = lambda: True
    rig.api("filament_purge")
    assert "Purge did not finish" in rig.fil.error and rig.notices("error")[-1]["title"] == "Filament: purge failed"
    assert rig.fil.hold is hold and rig.fil.busy is None and hold.standby_at is not None


def test_the_number_of_readings_needed_is_a_setting(module, tmp_path):
    rig = FilamentRig(module, tmp_path, settings=dict(filament_confirm=4, filament_poll_s=2.0))
    run_out(rig)
    wire = rig.printer.lines()
    assert wire[wire.index("G1 X100 Y50 E42.5"):].count("M119") == 4


def test_a_blip_of_the_sensor_does_not_pause_the_print(rig):
    seen = []

    def between(printer):
        if printer.cursor == 20:
            rig.machine.filament = False
        rig.step()
        if rig.fil.monitor.empty_run == 1 and not rig.machine.filament:
            seen.append(printer.cursor)
            rig.machine.filament = True
    rig.printer.between = between
    rig.printer.start(job())
    assert rig.printer.run() is True
    assert len(seen) == 1 and "PrintPaused" not in rig.printer.events
    assert rig.fil.monitor.state == f.LOADED and rig.fil.monitor.empty_run == 0 and rig.fil.hold is None
    assert rig.printer.job_lines() == job() and rig.notices() == []


def test_with_the_patched_firmware_the_pushed_line_pauses_at_once_and_nothing_is_polled(module, tmp_path):
    rig = FilamentRig(module, tmp_path, patched=True, settings=dict(filament_polarity_learned=None))
    m, printer = rig.machine, rig.printer
    printer.commands(["M115"])                                 # as OctoPrint does at connect
    assert rig.fil.capability and printer.lines() == ["M115", "M412"]
    assert (rig.fil.monitor.state, rig.fil.monitor.how) == (f.LOADED, "pushed")

    hold = run_out(rig)
    assert "M119" not in printer.lines()
    assert last_job_line(rig) == "G1 X100 Y50 E42.5"           # paused on the very line that ended the spool
    assert (hold.reason, hold.phase) == ("runout", "parked") and (m.x, m.y, m.z) == (0.0, 0.0, 10.3)

    with pytest.raises(ValueError, match="sensor reads empty"):
        rig.api("filament_resume")
    printer.push(m.set_filament(True))                         # "Filament IN T0"
    assert rig.fil.monitor.state == f.LOADED
    since = len(printer.wire)
    rig.api("filament_resume")
    assert printer.lines(since)[0] == "M412" and "M119" not in printer.lines()
    assert printer.run() is True and printer.job_lines() == job() and m.e == 117.0


def test_a_missing_m119_reply_is_waited_for_and_polls_never_stack(rig):
    m, printer = rig.machine, rig.printer
    printer.start(job())
    printer.run(lines=10)
    polls = printer.lines().count("M119")
    m.silent_m119 = 1                                          # the next reply has no filament lines
    for _ in range(14):
        rig.step()
    assert printer.lines().count("M119") == polls + 1          # one out, none stacked behind it
    assert rig.fil.polls["missed"] == 0
    for _ in range(8):
        rig.step()
    assert rig.fil.polls["missed"] == 1 and rig.fil.monitor.misses == 1
    assert printer.lines().count("M119") == polls + 2          # given up after 15 s, then the next one
    assert rig.fil.monitor.state == f.LOADED and printer.state == "printing"


def test_each_poll_is_timed_for_the_card(rig):
    rig.printer.start(job())
    rig.printer.run(lines=12)
    polls = rig.fil.status()["polls"]
    assert polls["n"] >= 2 and polls["missed"] == 0
    assert polls["last_ms"] == pytest.approx(30.0, abs=1.5) and polls["mean_ms"] == pytest.approx(30.0, abs=1.5)
    assert polls["max_ms"] >= polls["last_ms"] - 1e-6
    sensor = rig.fil.status()["sensor"]
    assert (sensor["state"], sensor["word"], sensor["how"]) == ("loaded", "open", "m119") and sensor["age_s"] <= 5


# -- when nothing is sent ----------------------------------------------------------------------

def test_nothing_is_polled_when_nothing_prints_and_nothing_moves_on_a_page_view(rig):
    for _ in range(30):
        rig.step()
        rig.fil.status()
    assert rig.printer.wire == [] and rig.fil.status()["active"] is False


def test_nothing_is_polled_while_the_monitor_is_off(module, tmp_path):
    rig = FilamentRig(module, tmp_path, settings=dict(filament_monitor=False))
    rig.machine.ends_after = 42.0
    rig.printer.start(job())
    assert rig.printer.run() is True                            # the print runs dry: the monitor is off
    assert "M119" not in rig.printer.lines() and rig.printer.others() == []


def test_with_a_laser_fitted_nothing_is_polled_and_the_buttons_are_refused(module, tmp_path):
    rig = FilamentRig(module, tmp_path, detected="10W LASER")
    rig.plugin._detected["laser"] = True
    rig.printer.start(["G90", "G1 X10 Y10 F3000", "G1 X20 Y10", "G1 X20 Y20", "G1 X10 Y20", "G1 X10 Y10"] * 4)
    assert rig.printer.run() is True
    assert "M119" not in rig.printer.lines()
    status = rig.fil.status()
    assert status["print_head"] is False and "print head is not fitted" in status["why"]["change"]
    for command in ("filament_change", "filament_unload", "filament_load", "filament_purge", "filament_resume",
                    "filament_learn"):
        with pytest.raises(ValueError, match="print head is not fitted"):
            rig.api(command)


def test_a_job_started_before_the_head_was_detected_asks_once_what_is_fitted(module, tmp_path):
    rig = FilamentRig(module, tmp_path, detected=None, settings=dict(mesh_guard="off"))   # the monitor by itself
    rig.machine.ends_after = 42.0
    rig.printer.start(job())
    assert rig.printer.run() is False
    assert rig.printer.lines().count("M1006") == 1 and rig.fil.head() == "3DP"
    assert rig.fil.hold.phase == "parked"


def test_empty_at_the_start_of_a_job_warns_and_does_not_pause(rig):
    rig.machine.filament = False
    rig.printer.start(job())
    assert rig.printer.run() is True
    assert "PrintPaused" not in rig.printer.events
    warned = rig.notices("notice")
    assert len(warned) == 1 and "NOT paused" in warned[0]["message"] and "Filament is loaded now" in warned[0]["message"]


# -- M600, M25, M76 -------------------------------------------------------------------------------

def with_line(code, at=30):
    lines = job()
    return lines[:at] + [code] + lines[at:], lines[at - 1], lines[at]


def test_m600_in_a_job_is_not_sent_and_starts_the_filament_change(module, tmp_path):
    rig = FilamentRig(module, tmp_path, settings=dict(filament_monitor=False))
    m, printer = rig.machine, rig.printer
    lines, before, after = with_line("M600")
    printer.start(lines)
    assert printer.run() is False
    assert printer.job_lines()[-1] == before and printer.dropped == ["M600"] and m.unsafe == []
    hold = rig.fil.hold
    assert (hold.reason, hold.phase) == ("m600", "parked") and (m.x, m.y, m.z) == (0.0, 0.0, 10.3)
    told = [n for n in rig.notices("notice") if "M600" in n["title"]]
    assert len(told) == 1 and "line 31" in told[0]["message"] and "not a filament change" in told[0]["message"]
    assert [event for event, _ in rig.bus.fired] == ["FilamentChange"]
    since = len(printer.wire)
    rig.api("filament_resume")                                  # the sensor reads loaded: a colour change
    assert printer.run() is True
    assert printer.job_lines(since)[0] == after and printer.job_lines() == job()
    assert "M600" not in printer.lines() and m.e == 117.0


def test_m25_pauses_the_job_as_octoprint_would_and_m76_is_dropped_neither_is_sent(module, tmp_path):
    rig = FilamentRig(module, tmp_path, settings=dict(filament_monitor=False))
    m, printer = rig.machine, rig.printer
    lines = job()
    printer.start(lines[:20] + ["M76"] + lines[20:30] + ["M25"] + lines[30:] + ["M76"])
    assert printer.run() is False
    assert printer.state == "paused" and rig.fil.hold is None  # a plain pause: the head is not parked
    assert printer.job_lines()[-1] == lines[29] and (m.x, m.y, m.z) != (0.0, 0.0, 10.3)
    printer.resume_print()
    assert printer.run() is True
    assert printer.dropped == ["M76", "M25", "M76"] and m.unsafe == [] and printer.job_lines() == lines
    titles = [n["title"] for n in rig.notices("notice")]
    assert titles == ["M76 was not sent", "M25 was not sent"]   # each once per job, however often it comes

    rig.plugin._settings.globals = {("serial", "pausingCommands"): ["M0", "M1"]}
    printer.start(lines[:20] + ["M25"] + lines[20:])
    assert printer.run() is True                                # M25 is not one of OctoPrint's pausing commands here
    assert m.unsafe == []


def test_lines_the_user_types_and_jobs_with_another_head_are_not_touched(module, tmp_path):
    rig = FilamentRig(module, tmp_path)
    rig.printer.commands(["M600", "M25", "M76"])                # typed in the terminal: no "source:file" tag
    assert rig.machine.unsafe == ["M600", "M25", "M76"] and rig.fil.hold is None
    rig = FilamentRig(module, tmp_path, detected="10W LASER")
    rig.printer.start(["G90", "M600", "G1 X1"])
    assert rig.printer.run() is True and rig.machine.unsafe == ["M600"]
    rig = FilamentRig(module, tmp_path, settings=dict(filament_guard_codes=False))
    rig.printer.start(["G28", "G90", "M600", "M76", "G1 X1"])
    assert rig.printer.run() is True and rig.machine.unsafe == ["M600", "M76"]


# -- other kinds of job ----------------------------------------------------------------------------

def test_a_job_in_relative_extrusion_gets_m83_back(rig):
    lines = ["M104 S210", "M109 S210", "G28", "G90", "M83", "G1 Z0.3 F600", "G1 X50 Y50 F6000"]
    lines += ["G1 X%d Y%d E2.5 F1500" % (50 + 50 * (i % 2), 50 + (i // 2) % 2 * 50) for i in range(60)]
    hold = run_out(rig, lines)
    e0 = rig.machine.e + 4.0
    assert hold.job.e_absolute is False and hold.origin["e"] == pytest.approx(e0)
    rig.machine.set_filament(True)
    rig.api("filament_purge")
    since = len(rig.printer.wire)
    rig.api("filament_resume")
    back = [line for line in rig.printer.lines(since) if not line.startswith(("M1", "M4"))]
    assert back[-4:] == ["G92 E%g" % e0, "G1 F1500", "G90", "M83"]
    assert rig.machine.e == pytest.approx(e0) and rig.machine.e_relative is True
    assert rig.printer.run() is True and rig.printer.job_lines() == lines
    assert rig.machine.e == pytest.approx(150.0)                # 60 moves of 2.5 mm: none lost, none doubled


def test_a_job_in_relative_positioning_is_parked_with_absolute_moves_and_gets_g91_back(rig):
    lines = ["M104 S210", "M109 S210", "G28", "G90", "M82", "G92 E0", "G1 X50 Y50 Z0.3 F3000", "G91"]
    lines += ["G1 X%d Y%d E2.5" % ((10, 0), (0, 10), (-10, 0), (0, -10))[i % 4] for i in range(60)]
    hold = run_out(rig, lines)
    m = rig.machine
    assert hold.job.absolute is False and (m.x, m.y, m.z) == (0.0, 0.0, 10.3) and m.relative is False
    origin = dict(hold.origin)
    m.set_filament(True)
    since = len(rig.printer.wire)
    rig.api("filament_resume")
    back = no_markers(rig.printer.lines(since))
    assert back[3:5] == ["G90", "M83"] and back[-2:] == ["G91", "M82"]
    assert (m.x, m.y, m.z) == (origin["x"], origin["y"], 0.3) and m.relative is True and m.e_relative is False
    assert rig.printer.run() is True
    assert (m.x, m.y) == (50.0, 50.0) and m.e == pytest.approx(150.0)      # sixty relative moves end where they began


def test_a_job_that_has_set_no_feed_rate_yet_gets_the_firmware_default_back(rig):
    lines = ["M104 S210", "M109 S210", "G28", "G90", "M82", "G92 E0", "G1 Z0.3"]
    lines += ["G1 X%d Y50 E%g" % (50 + 10 * (i % 2), 2.5 * (i + 1)) for i in range(40)]
    hold = run_out(rig, lines)
    assert hold.job.feed is None
    rig.machine.set_filament(True)
    since = len(rig.printer.wire)
    rig.api("filament_resume")
    assert "G1 F1500" in rig.printer.lines(since) and rig.machine.feed == 1500.0
    assert "no feed rate" in rig.fil.message


def test_near_the_top_of_the_travel_the_lift_is_clamped(rig):
    lines = ["M104 S210", "M109 S210", "G28", "G90", "M82", "G92 E0", "G1 Z325 F600"]
    lines += ["G1 X%d Y50 E%g F1800" % (50 + 10 * (i % 2), 2.5 * (i + 1)) for i in range(40)]
    hold = run_out(rig, lines)
    assert hold.lift_z == 329.0 and rig.machine.z == 329.0 and "G1 Z329 F600" in rig.printer.lines()
    assert any("near the top" in note for note in hold.notes)
    assert max(f.words(line)[1].get("Z", 0) for line in rig.printer.lines()) <= 330.0
    rig.machine.set_filament(True)
    rig.api("filament_resume")
    assert rig.machine.z == 325.0 and rig.printer.run() is True


# -- settings ----------------------------------------------------------------------------------------

def test_a_park_position_outside_the_soft_limits_is_refused_when_it_is_saved(rig):
    with pytest.raises(ValueError, match="park position X 330 is outside the printer's travel"):
        rig.api("filament_settings", values=dict(filament_park_x=330))
    assert rig.printer.lines()[0] == "M211"                     # read from the printer, not assumed
    with pytest.raises(ValueError, match="park position Y 351 is outside"):
        rig.plugin.on_settings_save(dict(filament_park_y=351))  # OctoPrint's own settings save: the same check
    assert rig.plugin._settings.values["filament_park_x"] == 0.0 and rig.plugin._settings.values["filament_park_y"] == 0.0
    assert rig.api("filament_settings", values=dict(filament_park_x=310, filament_park_y="340.5")) \
        == dict(saved=["filament_park_x", "filament_park_y"])
    assert rig.plugin._settings.values["filament_park_y"] == 340.5
    assert not any(line.startswith(("G0", "G1")) for line in rig.printer.lines())      # saving moves nothing


@pytest.mark.parametrize("values, message", [
    (dict(filament_lift_mm="1e999"), "not a finite number"),
    (dict(filament_lift_mm="nan"), "not a finite number"),
    (dict(filament_poll_s=0), "from 1 to 60"),
    (dict(filament_retract_feed="quick"), "not a number"),
    (dict(filament_standby_temp=260), "from 0 to 200"),
    (dict(filament_empty_word="shut"), "TRIGGERED or open"),
    (dict(not_a_setting=1), "nothing to save"),
])
def test_the_cards_form_is_checked_on_the_server_too(rig, values, message):
    before = dict(rig.plugin._settings.values)
    with pytest.raises(ValueError, match=message):
        rig.api("filament_settings", values=values)
    assert rig.plugin._settings.values == before
    with pytest.raises(ValueError, match="values is missing"):
        rig.api("filament_settings")


def test_the_monitor_cannot_be_switched_on_before_the_polarity_is_learned(module, tmp_path):
    rig = FilamentRig(module, tmp_path, settings=dict(filament_monitor=False, filament_polarity_learned=None,
                                                      filament_lengths_set=False, filament_poll_timed=None))
    assert rig.fil.status()["unmeasured"] == ["polarity", "polls", "lengths"]
    with pytest.raises(ValueError, match="Filament is loaded now"):
        rig.api("filament_settings", values=dict(filament_monitor=True))
    assert rig.plugin._settings.values["filament_monitor"] is False

    # learn it: this head says TRIGGERED with filament in, the opposite of the default guess
    rig.machine.empty_word = "open"
    assert rig.api("filament_learn") == dict(loaded_word="TRIGGERED", empty_word="open")
    values = rig.plugin._settings.values
    assert values["filament_empty_word"] == "open" and values["filament_polarity_learned"] == rig.clock.time()
    assert rig.printer.lines().count("M119") == 1 and rig.printer.lines()[-1] == "M119"
    rig.api("filament_settings", values=dict(filament_monitor=True))
    assert values["filament_monitor"] is True and rig.fil.status()["unmeasured"] == ["polls", "lengths"]

    # ... and with that word the run-out is caught
    hold = run_out(rig)
    assert hold.reason == "runout" and rig.fil.monitor.word == "open"

    # load and unload wait for their lengths; purge does not
    with pytest.raises(ValueError, match="lengths have not been set"):
        rig.api("filament_load")
    with pytest.raises(ValueError, match="lengths have not been set"):
        rig.api("filament_unload")
    rig.api("filament_settings", values=dict(filament_load_mm=70, filament_unload_mm=90), lengths_measured=True)
    assert values["filament_lengths_set"] is True and rig.fil.status()["unmeasured"] == ["polls"]
    since = len(rig.printer.wire)
    rig.api("filament_load")
    assert "G1 E70 F300" in rig.printer.lines(since)
    # the box is unticked again with new lengths: back to "not measured"; other saves leave it alone
    rig.api("filament_settings", values=dict(filament_monitor=True, filament_park_x=5))
    assert values["filament_lengths_set"] is True
    rig.api("filament_settings", values=dict(filament_load_mm=65), lengths_measured=False)
    assert values["filament_lengths_set"] is False and rig.fil.status()["why"]["load"].startswith("Set and save")


def test_twenty_idle_polls_are_timed_and_the_result_is_kept(module, tmp_path):
    rig = FilamentRig(module, tmp_path, settings=dict(filament_poll_timed=None, filament_poll_ms=None))
    rig.machine.m119_s = 0.042
    out = rig.api("filament_time_polls")
    assert rig.printer.lines() == ["M119"] * 20
    assert out["n"] == 20 and out["missed"] == 0 and out["mean_ms"] == pytest.approx(42.0, abs=0.5)
    values = rig.plugin._settings.values
    assert values["filament_poll_ms"] == pytest.approx(42.0, abs=0.5) and values["filament_poll_timed"] is not None
    rig.machine.silent_m119 = 2
    out = rig.api("filament_time_polls", count=5)
    assert (out["n"], out["missed"]) == (3, 2)
    with pytest.raises(ValueError, match="from 1 to 100"):
        rig.api("filament_time_polls", count=5000)
    rig.printer.start(job())
    rig.printer.run(lines=3)
    with pytest.raises(ValueError, match="a print is running"):
        rig.api("filament_time_polls")                          # the monitor reads the sensor by itself then


def test_read_the_sensor_now_shows_the_word_and_what_it_is_taken_to_mean(rig):
    assert rig.api("filament_read") == dict(word="open", state="loaded", ms=pytest.approx(30.0, abs=1.0))
    rig.machine.set_filament(False)
    assert rig.api("filament_read")["state"] == "empty" and rig.fil.status()["sensor"]["word"] == "TRIGGERED"
    rig.machine.silent_m119 = 1
    with pytest.raises(ValueError, match="did not answer M119"):
        rig.api("filament_read")


# -- heat ------------------------------------------------------------------------------------------

def test_the_plugin_never_asks_for_a_cold_extrusion(rig):
    # a "print" whose nozzle target is below the firmware's limit: every extruder move is refused by the firmware
    lines = ["M104 S150", "G28", "G90", "M82", "G92 E0", "G1 Z0.3 F600"]
    lines += ["G1 X%d Y50 F3000" % (50 + i) for i in range(20)]
    rig.printer.start(lines)
    rig.printer.run(lines=12)
    cold_before = list(rig.machine.cold)
    rig.api("filament_change")
    hold = rig.fil.hold
    assert hold.phase == "parked" and hold.retracted == 0.0 and hold.hot is False
    assert not any(line.startswith("G1 E") for line in rig.printer.lines())           # no retract was asked for
    assert any("no retract" in note for note in hold.notes)
    for command in ("filament_purge", "filament_load", "filament_unload"):
        with pytest.raises(ValueError, match="below the 170 C needed to move filament"):
            rig.api(command)
    since = len(rig.printer.wire)
    rig.api("filament_resume")                                  # allowed: there is nothing to un-retract
    back = rig.printer.lines(since)
    assert not any(line.startswith(("G1 E", "M109", "M104")) for line in back) and "G1 Z0.3 F600" in back
    assert rig.machine.cold == cold_before == [] and rig.printer.state == "printing"


def test_filament_is_not_moved_when_the_jobs_nozzle_target_is_not_known(rig):
    lines = ["G28", "G90", "M82", "G92 E0", "G1 Z0.3 F600"] + ["G1 X%d Y50 F3000" % (50 + i) for i in range(20)]
    rig.printer.start(lines)
    rig.printer.run(lines=10)
    rig.api("filament_change")
    assert rig.fil.hold.saved_target is None
    with pytest.raises(ValueError, match="nozzle target of this job is not known"):
        rig.api("filament_purge")
    rig.wait(400)
    assert not any(line.startswith(("M104", "M109")) for line in rig.printer.lines())   # no standby without a target


def test_the_standby_never_raises_the_nozzle_and_a_standby_of_zero_switches_it_off(module, tmp_path):
    lines = ["M104 S190", "M109 S190"] + job()[4:]
    rig = FilamentRig(module, tmp_path, settings=dict(filament_standby_temp=200.0))
    lines = [line for line in lines if not line.startswith(("M104 S210", "M109 S210"))]
    run_out(rig, lines)
    rig.wait(900)
    assert not any(line.startswith("M104") and line != "M104 S190" for line in rig.printer.lines())
    assert rig.machine.nozzle_target == 190.0 and rig.fil.hold.cooled is False

    rig = FilamentRig(module, tmp_path, settings=dict(filament_standby_temp=0.0, filament_standby_min=1.0))
    hold = run_out(rig)
    rig.wait(61)
    assert rig.machine.nozzle_target == 0.0 and rig.machine.bed_target == 60.0 and hold.cooled
    rig.wait(300)
    rig.machine.set_filament(True)
    since = len(rig.printer.wire)
    rig.api("filament_resume")                                  # reheats and waits before the way back
    back = no_markers(rig.printer.lines(since))
    assert back[3:5] == ["M109 S210", "M105"] and rig.machine.nozzle == pytest.approx(210.0)
    assert rig.machine.cold == [] and rig.printer.run() is True


# -- resume and cancel -------------------------------------------------------------------------------

def test_resume_although_the_sensor_reads_empty_needs_the_override_and_quiets_the_monitor(rig):
    run_out(rig)
    with pytest.raises(ValueError, match="Resume although the sensor reads empty"):
        rig.api("filament_resume")
    with pytest.raises(ValueError, match="sensor reads empty"):
        rig.api("filament_resume", override_empty="yes")        # only a real true counts
    rig.api("filament_resume", override_empty=True)
    assert rig.printer.state == "printing"
    assert rig.printer.run() is True                            # the sensor still reads empty: no second pause
    assert rig.printer.events.count("PrintPaused") == 1 and rig.printer.job_lines() == job()


def test_octoprints_own_resume_also_takes_the_head_back_before_the_jobs_next_line(rig):
    hold = run_out(rig)
    m, printer = rig.machine, rig.printer
    origin = dict(hold.origin)
    m.set_filament(True)
    rig.wait(400)                                               # long enough for the standby
    assert m.nozzle_target == 150.0
    since = len(printer.wire)
    printer.resume_print()                                      # the Resume button of OctoPrint itself
    back = printer.lines(since)
    assert back == ["M109 S210", "G90", "M83", "G1 Z10.3 F600", "G1 X%g Y%g F6000" % (origin["x"], origin["y"]),
                    "G1 Z0.3 F600", "G1 E4 F1800", "G92 E%g" % origin["e"], "G1 F1800", "G90", "M82"]
    assert (m.x, m.y, m.z, m.e) == (origin["x"], origin["y"], 0.3, origin["e"])
    assert m.nozzle == pytest.approx(210.0) and m.cold == [] and rig.fil.hold is None
    assert "OctoPrint's own Resume" in rig.fil.message
    assert printer.run() is True and printer.job_lines() == job() and m.e == 117.0


def test_octoprints_own_resume_with_an_empty_sensor_goes_back_safely_and_pauses_again(rig):
    run_out(rig)
    printer = rig.printer
    printer.resume_print()
    assert printer.state == "printing" and "the sensor reads empty" in rig.fil.message
    resumed_at = printer.cursor
    assert printer.run() is False                               # two more empty readings: paused and parked again
    assert printer.events.count("PrintPaused") == 2 and rig.fil.hold.phase == "parked"
    assert 5 <= printer.cursor - resumed_at <= 11
    assert (rig.machine.x, rig.machine.y) == (0.0, 0.0)
    rig.machine.set_filament(True)
    rig.api("filament_purge")
    rig.api("filament_resume")
    assert printer.run() is True and printer.job_lines() == job() and rig.machine.e == 117.0


def test_the_users_own_resume_script_runs_first_and_the_way_back_has_the_last_word(rig):
    rig.printer.scripts["afterPrintPaused"] = ["; mine", "G91", "G1 Z2", "G90"]
    rig.printer.scripts["beforePrintResumed"] = ["G91", "G1 Z-2", "M83"]
    hold = run_out(rig)
    told = [n for n in rig.notices("notice") if "pause scripts" in n["title"]]
    assert len(told) == 1 and "afterPrintPaused and beforePrintResumed" in told[0]["message"]
    assert rig.fil.status()["scripts"] == ["afterPrintPaused", "beforePrintResumed"]
    origin = dict(hold.origin)
    rig.machine.set_filament(True)
    since = len(rig.printer.wire)
    rig.api("filament_resume", moved_ok=True)
    back = rig.printer.lines(since)
    assert back.index("G1 Z-2") < back.index("G1 Z%g F600" % hold.lift_z) and back[-2:] == ["G90", "M82"]
    m = rig.machine
    assert (m.x, m.y, m.z, m.relative, m.e_relative) == (origin["x"], origin["y"], origin["z"], False, False)


def test_a_head_moved_by_hand_during_the_pause_is_noticed_and_goes_back_up_first(rig):
    hold = run_out(rig)
    m, printer = rig.machine, rig.printer
    origin = dict(hold.origin)
    m.set_filament(True)
    printer.commands(["G91", "G1 X30 Z-6 F3000", "G90"])        # jogged from OctoPrint's Control tab
    with pytest.raises(ValueError, match=r"the head is at X30 Y0 Z4.3, not where it was parked \(X0 Y0 Z10.3\)"):
        rig.api("filament_resume")
    assert printer.state == "paused" and rig.fil.busy is None
    since = len(printer.wire)
    rig.api("filament_resume", moved_ok=True)
    moves = [line for line in printer.lines(since) if line.startswith("G1 ") and ("Z" in line or "X" in line)]
    assert moves == ["G1 Z10.3 F600", "G1 X%g Y%g F6000" % (origin["x"], origin["y"]), "G1 Z0.3 F600"]
    assert (m.x, m.y, m.z) == (origin["x"], origin["y"], 0.3) and printer.run() is True


def test_cancel_while_paused_switches_the_heaters_off_and_leaves_the_head_parked(rig):
    run_out(rig)
    m, printer = rig.machine, rig.printer
    since = len(printer.wire)
    printer.cancel_print()
    after = printer.lines(since)
    assert after == ["M84", "M104 S0", "M140 S0", "M106 S0", "M104 S0", "M140 S0"]     # OctoPrint's script, then ours
    assert (m.nozzle_target, m.bed_target) == (0.0, 0.0)
    assert (m.x, m.y, m.z) == (0.0, 0.0, 10.3) and rig.fil.hold is None
    assert "stays at X0 Y0 Z10.3" in rig.notices("notice")[-1]["message"]
    rig.wait(900)                                               # no standby, no poll, nothing after the cancel
    assert printer.lines(since) == after
    for command in ("filament_purge", "filament_resume"):
        with pytest.raises(ValueError, match="no print is paused here"):
            rig.api(command)


def test_the_cards_change_filament_button_pauses_a_running_print_the_same_way(rig):
    m, printer = rig.machine, rig.printer
    with pytest.raises(ValueError, match="nothing is printing"):
        rig.api("filament_change")
    printer.start(job())
    printer.run(lines=30)
    assert rig.api("filament_change") == dict(started="pause")
    hold = rig.fil.hold
    assert printer.state == "paused" and (hold.reason, hold.phase) == ("button", "parked")
    assert (m.x, m.y, m.z) == (0.0, 0.0, 10.3)
    with pytest.raises(ValueError, match="already paused for a filament change"):
        rig.api("filament_change")
    rig.api("filament_unload")
    rig.api("filament_load")
    rig.api("filament_purge")
    rig.api("filament_resume")
    assert printer.run() is True and printer.job_lines() == job() and m.e == 117.0 and m.unsafe == []


def test_a_restart_of_octoprint_during_the_pause_sends_the_nozzle_to_standby_first(rig):
    run_out(rig)
    since = len(rig.printer.wire)
    assert rig.fil.shutdown() is True
    assert rig.printer.lines(since) == ["M104 S150"] and rig.machine.bed_target == 60.0
    assert rig.fil.shutdown() is False                          # once


# -- the page and the wiring ----------------------------------------------------------------------------

def test_the_status_says_what_can_be_pressed_and_why_not(rig):
    status = rig.fil.status()
    why = status["why"]
    assert why["change"] == "Nothing is printing." and why["resume"] == why["purge"] \
        == "Only while a print is paused here for a filament change."
    assert why["learn"] == "" and why["timing"] == ""
    assert status["monitor"] is True and status["active"] is False and status["hold"] is None
    assert status["sensor"]["state"] == "unknown" and status["settings"]["filament_retract_mm"] == 4.0
    rig.printer.start(job())
    rig.printer.run(lines=10)
    status = rig.fil.status()
    assert status["active"] is True and status["why"]["change"] == "" and status["why"]["learn"] == "A print is running."
    assert status["nozzle"] == dict(actual=210.0, target=210.0)
    rig.machine.ends_after = 42.0
    rig.printer.run()
    status = rig.fil.status()
    assert status["why"]["change"] == "Already paused for a filament change."
    assert status["why"]["resume"] == status["why"]["purge"] == status["why"]["load"] == ""
    hold = status["hold"]
    assert hold["is_parked"] and hold["parked"] == dict(x=0.0, y=0.0, z=10.3) and hold["target"] == 210.0
    assert hold["retracted"] == 4.0 and hold["standby_temp"] == 150.0 and hold["cooled"] is False


def test_the_filament_commands_need_the_permission_to_move_the_machine(module):
    p = module.LaserHeightProbePlugin()
    commands = [name for name in p.COMMAND_PERMISSIONS if name.startswith("filament_")]
    assert sorted(commands) == ["filament_change", "filament_learn", "filament_load", "filament_purge",
                                "filament_read", "filament_resume", "filament_settings", "filament_time_polls",
                                "filament_unload"]
    assert all(p.COMMAND_PERMISSIONS[name] == "PROBE" for name in commands)
    module.__plugin_load__()
    assert module.__plugin_hooks__["octoprint.comm.protocol.scripts"] == module.__plugin_implementation__.gcode_script
    assert module.__plugin_implementation__.gcode_script(None, "gcode", "beforePrintResumed") is None
    assert all(module.DEFAULTS[key] == value for key, value in f.DEFAULTS.items())


def test_the_plugin_itself_never_sends_g27_m600_m25_or_m76(rig):
    """Over a whole run-out with every button, and against a firmware that records them."""
    run_out(rig)
    rig.wait(301)
    rig.api("filament_unload")
    rig.machine.set_filament(True)
    rig.api("filament_load")
    rig.api("filament_purge")
    rig.api("filament_resume")
    rig.printer.run()
    assert rig.machine.unsafe == []
    codes = {line.split()[0] for line, tags in rig.printer.wire if "source:file" not in tags}
    assert codes == {"M119", "M400", "M114", "M211", "M118", "G90", "M83", "M82", "G1", "G92", "M104", "M109", "M105",
                     "M1006", "M420"}                           # the last two: the bed mesh guard's readings
    assert {line.split()[0] for line in rig.printer.others()} == codes - {"M1006", "M420"}
