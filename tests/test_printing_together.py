# coding=utf-8
"""The bed mesh guard and the filament run-out monitor in one print.

Each was written and tested by itself. Here they run together in filament_fakes' simulated
OctoPrint: the guard's hold at the start, its reading of the mesh, the job's own G28, the look at
levelling after it, then the sensor polls, a run-out with its pause and its way back, a job's M600,
the guard cancelling while a filament pause is under way, the mesh for the bed temperature, and a
laser fitted, where neither may do anything at all.
"""
import os
import threading

import pytest

from fakes import recorded
from filament_fakes import FilamentRig, GUARD_THREAD
from lhp_pkg import bedmesh, gcode
from lhp_pkg import filament as f
from test_plugin import module  # noqa: F401  (a fixture)

DATA = os.path.join(os.path.dirname(__file__), "data", "filament")
READ = ["M1006", "M420 V", "M400", "M114"]                  # one reading of the mesh, then the bridge's marker


def job(name="filament_job_square.gcode"):
    with open(os.path.join(DATA, name)) as handle:
        return [line.strip() for line in handle if line.strip() and not line.startswith(";")]


def no_markers(lines):
    return [line for line in lines if not line.startswith("M118 ")]


def bed_notes(rig, level=None):
    return [m for m in rig.messages.of("bed_mesh") if level is None or m["level"] == level]


def run_out(rig, lines=None, ends_after=42.0):
    rig.machine.ends_after = ends_after
    rig.printer.start(lines or job())
    assert rig.printer.run() is False, "the print was not paused"
    return rig.fil.hold


def levelling_seen(rig):
    """What each M420 V of the guard found: levelling on or off at that moment."""
    seen = []
    rig.machine.hooks.append(lambda machine, command: seen.append(machine.levelling) if command == "M420 V" else None)
    return seen


@pytest.fixture
def rig(module, tmp_path):
    return FilamentRig(module, tmp_path)


# -- a normal print ------------------------------------------------------------------------------------

def test_the_rig_runs_both_features_as_shipped(module, tmp_path):
    defaults = module.LaserHeightProbePlugin().get_settings_defaults()
    assert (defaults["mesh_guard"], defaults["mesh_auto"], defaults["block_harmful_gcode"]) == ("hold", "off", True)
    assert (defaults["filament_monitor"], defaults["filament_guard_codes"]) == (False, True)
    rig = FilamentRig(module, tmp_path)
    values = rig.plugin._settings.values
    changed = dict((key, value) for key, value in values.items() if defaults[key] != value)
    assert sorted(changed) == ["esp_url", "filament_lengths_set", "filament_monitor", "filament_polarity_learned",
                               "filament_poll_ms", "filament_poll_timed"]
    # the printer of the rig: a levelled mesh, levelling off until a home, as after a power-up
    reading = bedmesh.parse_m420(rig.machine.execute("M420 V"))
    assert bedmesh.classify(reading["grid"])[0] == "real" and reading["levelling"] is False
    assert reading["grid"] == bedmesh.parse_m420(recorded("m420v_3dp_levelled_5x5.txt"))["grid"]


def test_a_print_at_the_shipped_defaults_is_held_twice_for_a_look_at_the_mesh_and_asked_nothing_else(module, tmp_path):
    rig = FilamentRig(module, tmp_path, settings=dict(filament_monitor=False))
    printer = rig.printer
    seen = levelling_seen(rig)
    printer.start(job())
    # before the job's first line: the hold, one reading, the release
    assert no_markers(printer.lines()) == READ and printer.holds == [True, False]
    assert printer.start_scripts == [None]                     # nothing is added to OctoPrint's start script
    assert printer.run() is True
    assert printer.job_lines() == job() and printer.dropped == []
    reads = printer.guard_reads()
    assert len(reads) == 2 and printer.lines()[reads[1] - 2] == "G28"      # the second: straight after the job's home
    assert seen == [False, True]                               # off before the home says nothing; on after it
    assert printer.others() == []                              # no sensor poll, nothing else
    assert printer.holds == [True, False] * 2 and printer.held == 0
    assert printer.events == ["PrintStarted", "PrintDone"] and rig.messages.sent == []
    assert rig.plugin._bed_job is None and rig.fil.hold is None and rig.fil.busy is None


def test_with_the_monitor_on_the_sensor_is_polled_through_the_guards_looks_and_the_print_runs_to_its_end(rig):
    printer = rig.printer
    seen = levelling_seen(rig)
    printer.start(job())
    assert printer.run() is True
    assert printer.job_lines() == job() and printer.dropped == [] and seen == [False, True]
    assert set(printer.others()) == {"M119"} and len(printer.guard_reads()) == 2
    polls = rig.fil.status()["polls"]
    assert polls["n"] == printer.lines().count("M119") >= 10 and polls["missed"] == 0
    assert rig.fil.monitor.state == f.LOADED and rig.fil.monitor.armed
    assert printer.holds == [True, False] * 2 and printer.held == 0
    assert printer.events == ["PrintStarted", "PrintDone"] and rig.messages.sent == []


def test_a_sensor_poll_answered_in_the_middle_of_the_guards_reading_spoils_neither(rig):
    """The monitor's clock does not wait for the guard: its M119 can go out between the guard's
    M1006 and M420 V, and the printer's answers then arrive mixed into what the guard collects."""
    printer = rig.printer

    def poll_now(machine, command):
        if command == "M420 V":
            rig.clock.sleep(6.0)                               # a poll is due
            rig.fil.tick()
    rig.machine.hooks.append(poll_now)
    seen = levelling_seen(rig)
    printer.start(job())
    first = printer.lines()
    assert first[:3] == ["M1006", "M420 V", "M119"] and rig.fil.monitor.state == f.LOADED
    assert rig.plugin._bed_reading["kind"] == "real" and rig.plugin._bed_reading["head"] == "3DP"
    assert printer.run() is True
    after_home = printer.lines().index("G28")
    assert printer.lines()[after_home + 1:after_home + 4] == ["M1006", "M420 V", "M119"]
    assert seen == [False, True] and printer.job_lines() == job() and rig.messages.sent == []
    assert rig.fil.status()["polls"]["missed"] == 0 and printer.held == 0


def test_neither_parser_can_take_the_others_reply_for_its_own(rig):
    mesh, endstops, head = recorded("m420v_3dp_levelled_5x5.txt"), recorded("m119_laser.txt")[:-1], \
        recorded("m1006_3dp.txt")[:-1]
    clean = bedmesh.parse_m420(mesh)
    assert clean["nx"] == clean["ny"] == 5
    for at in range(len(mesh) + 1):                            # an M119 answer anywhere in the M420 V answer
        assert bedmesh.parse_m420(mesh[:at] + endstops + mesh[at:]) == clean
        assert gcode.toolhead(head + mesh[:at] + endstops + mesh[at:]) == "3DP"
    assert f.parse_m119(mesh + head) == {} and f.parse_m114(mesh + head + endstops) is None
    assert all(f.parse_pushed(line) is None for line in mesh + head + endstops)
    # ... and the monitor, given the guard's whole reading on the received hook, has read no sensor
    for line in head + mesh:
        rig.plugin.gcode_received(None, line)
    assert (rig.fil.monitor.state, rig.fil.monitor.at) == (f.UNKNOWN, None) and rig.fil.head_seen == "3DP"


# -- a run-out in a print the guard let through -----------------------------------------------------------

def test_a_run_out_pause_and_its_way_back_pass_the_guard_untouched_and_start_no_second_check(rig):
    m, printer, plugin = rig.machine, rig.printer, rig.plugin
    hold = run_out(rig)
    guard_job = plugin._bed_job
    assert guard_job is not None and guard_job["homed"] and not guard_job["over"]
    assert hold.phase == "parked" and (m.x, m.y, m.z) == (0.0, 0.0, 10.3)
    m.set_filament(True)
    since = len(printer.wire)
    rig.api("filament_resume")
    back = no_markers(printer.lines(since))
    assert back[3:] == ["G90", "M83", "G1 Z10.3 F600", "G1 X%g Y%g F6000" % (hold.origin["x"], hold.origin["y"]),
                        "G1 Z0.3 F600", "G1 E4 F1800", "G92 E%g" % hold.origin["e"], "G1 F1800", "G90", "M82"]
    assert plugin._bed_job is guard_job and not guard_job["over"]          # the same print for the guard
    assert printer.run() is True
    assert printer.job_lines() == job() and printer.dropped == [] and m.e == 117.0
    assert len(printer.guard_reads()) == 2                     # the start and the home: the resume asked nothing
    assert printer.holds == [True, False] * 3 and printer.held == 0        # the guard twice, the pause moves once
    assert bed_notes(rig) == [] and printer.events == ["PrintStarted", "PrintPaused", "PrintResumed", "PrintDone"]
    # every line the filament change put on the wire is one the guard's screen leaves alone
    ours = [(line, tags) for line, tags in printer.wire if "source:file" not in tags]
    assert len(ours) > 30 and all(plugin._bed_queuing(line, tags) is None for line, tags in ours)


def test_octoprints_resume_script_is_not_taken_for_the_start_of_a_print(rig):
    printer, plugin = rig.printer, rig.plugin
    run_out(rig)
    rig.machine.set_filament(True)
    holds, reads = list(printer.holds), len(printer.guard_reads())
    printer.resume_print()                                      # OctoPrint's own button: "beforePrintResumed"
    assert printer.state == "printing" and rig.fil.hold is None
    assert printer.holds == holds and len(printer.guard_reads()) == reads
    assert plugin._bed_job is not None and not plugin._bed_job["over"]
    for name in ("afterPrintPaused", "beforePrintResumed", "afterPrintCancelled", "afterPrintDone"):
        assert plugin.gcode_script(None, "gcode", name) is None            # no hold of ours pending, nothing to add
    printer.settle()
    assert printer.holds == holds and printer.run() is True and printer.job_lines() == job()


def test_a_job_that_never_homes_is_only_warned_about_and_its_filament_change_still_parks_and_returns(module, tmp_path):
    """mesh_guard "warn": levelling is off and the job moves without a G28. The guard says so once
    and lets it print; the park move and the way back are not the job's moves and are left alone."""
    rig = FilamentRig(module, tmp_path, settings=dict(mesh_guard="warn"))
    lines = [line for line in job() if line != "G28"]
    hold = run_out(rig, lines)
    assert hold.phase == "parked" and (rig.machine.x, rig.machine.y) == (0.0, 0.0)
    rig.machine.set_filament(True)
    rig.api("filament_resume")
    assert rig.printer.run() is True and rig.printer.job_lines() == lines and rig.printer.dropped == []
    warned = bed_notes(rig)
    assert len(warned) == 1 and warned[0]["level"] == "notice" and "without homing first" in warned[0]["message"]
    assert rig.printer.held == 0 and rig.printer.holds == [True, False] * 2          # the start, the pause moves


def test_a_filament_change_before_the_first_move_of_a_job_that_never_homes_goes_through_and_the_move_is_stopped(
        module, tmp_path):
    """mesh_guard "hold": the rule is about the job's own moves across the bed. An M600 before
    them parks the head and brings it back; the job's first X/Y move is then stopped as always."""
    rig = FilamentRig(module, tmp_path, settings=dict(filament_monitor=False))
    m, printer = rig.machine, rig.printer
    printer.start(["M104 S210", "M109 S210", "G90", "M82", "G92 E0", "G1 Z5 F600", "M600", "G1 X50 Y50 F3000",
                   "G1 X60 Y50 E2"])
    assert printer.run() is False and rig.fil.hold.phase == "parked" and (m.x, m.y, m.z) == (0.0, 0.0, 15.0)
    rig.api("filament_resume")
    assert rig.fil.hold is None and m.z == 5.0
    assert printer.run() is False and printer.state == "operational"
    printer.settle()
    assert printer.dropped == ["M600", "G1 X50 Y50 F3000"] and printer.job_lines()[-1] == "G1 Z5 F600"
    stopped = bed_notes(rig, "error")
    assert len(stopped) == 1 and stopped[0]["title"] == "Print cancelled: bed levelling is off"
    # the move was never sent, so the monitor did not count it: X and Y are where the way back left them
    assert (rig.fil.job.x, rig.fil.job.y) == (0.0, 0.0) and (m.x, m.y) == (0.0, 0.0)
    assert rig.notices("error") == [] and printer.held == 0 and rig.fil.busy is None


# -- which of the two sees a line first ---------------------------------------------------------------------

def test_the_guard_looks_at_a_line_first_and_what_it_stops_the_filament_side_never_needed(module, tmp_path):
    rig = FilamentRig(module, tmp_path, settings=dict(filament_monitor=False))
    printer = rig.printer
    lines = job()
    at = lines.index("G90")
    lines = lines[:at] + ["G27", "M420 S1 Z10", "G29"] + lines[at:at + 20] + ["M600"] + lines[at + 20:]
    printer.start(lines)
    assert printer.run() is False                               # the M600: a filament change, not sent
    assert printer.dropped == ["G27", "G29", "M600"] and rig.machine.harmful == [] and rig.machine.unsafe == []
    assert "M420 S1" in printer.job_lines() and "M420 S1 Z10" not in printer.lines()   # sent without the fade height
    assert rig.fil.hold.reason == "m600" and rig.fil.hold.phase == "parked"
    rig.api("filament_resume")
    assert printer.run() is True
    stopped = [m["message"] for m in rig.messages.of("refused")]
    assert len(stopped) == 3 and all("M600" not in text for text in stopped)
    assert [n["title"] for n in rig.notices("notice") if "M600" in n["title"]] == ["M600 was not sent"]


def test_the_monitor_follows_the_jobs_modes_from_what_was_sent_with_the_guard_at_work(rig):
    """Positioning, extrusion mode, feed rate, targets: read from the sent hook, which also sees
    the guard's own lines (M1006, M420 V, M400, M114, the marker). They must change nothing."""
    printer = rig.printer
    printer.start(job())
    assert printer.run() is True
    alone = f.JobState()
    for line in job():
        alone.sent(line)
    assert rig.fil.job.as_dict() == alone.as_dict()
    assert (alone.absolute, alone.e_absolute, alone.feed, alone.e, alone.z) == (True, True, 600.0, 117.0, 10.3)


# -- the guard cancels --------------------------------------------------------------------------------------

def test_a_print_cancelled_for_its_mesh_gets_one_message_and_the_monitor_stays_quiet(module, tmp_path):
    rig = FilamentRig(module, tmp_path, mesh="never")
    m, printer = rig.machine, rig.printer
    m.set_filament(False)                                       # and no filament either
    printer.start(job())
    assert printer.run() is False and printer.state == "operational" and printer.job_lines() == []
    rig.wait(30)
    assert "M119" not in printer.lines()                        # nothing is printing: nothing is polled
    assert [n["title"] for n in rig.messages.sent] == ["Print cancelled: the bed mesh cannot be right"]
    assert printer.events == ["PrintStarted", "PrintCancelled", "PrintFailed"]
    assert printer.lines()[-4:] == ["M84", "M104 S0", "M140 S0", "M106 S0"]   # OctoPrint's cancel script: heaters off
    assert printer.holds == [True, False] and printer.held == 0
    assert rig.plugin._bed_job is None and rig.fil.hold is None and rig.fil.busy is None
    # the next print, on a levelled bed: checked afresh, polled, and warned once about the empty sensor
    m._set_mesh(bedmesh.parse_m420(recorded("m420v_3dp_levelled_5x5.txt"))["grid"])
    del rig.messages.sent[:]
    printer.start(job())
    assert printer.run() is True
    assert [n["title"] for n in rig.messages.sent] == ["Filament sensor reads empty"]


def test_an_empty_sensor_while_the_guard_still_holds_the_job_only_warns(rig):
    """The sensor reads empty before the job's first line, twice, while the guard has the job on
    hold (and again while it is held after its home): no filament has been seen in this print, so
    that is one warning and no pause, and the guard lets the print go as if nothing had been asked."""
    printer = rig.printer
    rig.machine.set_filament(False)
    held = []

    def poll_now(machine, command):
        if command == "M420 V":
            held.append((printer.held, len(printer.job_lines())))
            for _ in range(2):                                  # twice empty: a run-out, had filament been seen
                rig.clock.sleep(6.0)
                rig.fil.tick()
    rig.machine.hooks.append(poll_now)
    printer.start(job())
    assert held == [(1, 0)] and printer.lines().count("M119") == 2
    assert [n["title"] for n in rig.messages.sent] == ["Filament sensor reads empty"]
    assert "NOT paused" in rig.notices("notice")[0]["message"]
    assert printer.run() is True
    assert held == [(1, 0), (1, job().index("G28") + 1)]
    assert "PrintPaused" not in printer.events and printer.held == 0 and printer.job_lines() == job()
    assert [n["title"] for n in rig.messages.sent] == ["Filament sensor reads empty"]


def test_a_run_out_during_the_jobs_home_waits_for_the_guards_look_then_parks_and_the_print_can_go_on(module, tmp_path):
    """The patched firmware says "Filament OUT" while the head homes: the guard has the job on
    hold and its reading of the mesh under way. The pause takes its own hold, waits for the
    bridge, parks, and neither hold is left behind."""
    rig = FilamentRig(module, tmp_path, patched=True).threaded()
    m, printer = rig.machine, rig.printer
    printer.commands(["M115"])                                  # as OctoPrint does at connect
    rig.join()
    assert rig.fil.capability and rig.fil.monitor.state == f.LOADED

    def spool_ends(machine, command):
        if command == "G28":
            printer.push(machine.set_filament(False))           # "Filament OUT T0", in the middle of the home
    m.hooks.append(spool_ends)
    printer.start(job())
    assert printer.run() is False
    rig.join()
    hold = rig.fil.hold
    assert printer.state == "paused" and (hold.reason, hold.phase) == ("runout", "parked")
    assert printer.job_lines()[-1] == "G28" and len(printer.guard_reads()) == 2
    assert (m.x, m.y, m.z) == (0.0, 0.0, 330.0) and any("no lift" in note for note in hold.notes)
    assert printer.held == 0 and sorted(printer.holds) == [False] * 3 + [True] * 3     # the guard twice, the pause once
    assert bed_notes(rig) == [] and [n["title"] for n in rig.notices("error")] == ["Filament run-out: change the filament"]
    assert rig.plugin._bed_job["homed"] and not rig.plugin._bed_job["over"] and m.levelling is True
    printer.push(m.set_filament(True))
    rig.api("filament_resume")
    assert printer.state == "printing" and rig.fil.hold is None
    assert printer.run() is True and printer.job_lines() == job() and m.e == 117.0 and printer.held == 0


class Gate(object):
    """Stops the filament pause where it tells OctoPrint's event bus, until `go` is set."""

    def __init__(self, rig):
        self.reached, self.go = threading.Event(), threading.Event()
        inner = rig.bus.fire

        def fire(event, payload=None):
            self.reached.set()
            assert self.go.wait(20)
            inner(event, payload)
        rig.bus.fire = fire


def cancelled_mid_pause(module, tmp_path):
    """Change filament is pressed while the job is held for the look after its home, and that look
    finds levelling still off: the guard cancels a print whose filament pause has just begun."""
    rig = FilamentRig(module, tmp_path).threaded()
    m, printer = rig.machine, rig.printer
    gate = Gate(rig)

    def meddle(machine, command):
        if command == "M420 V" and "G28" in printer.job_lines():
            machine.levelling = False                           # a firmware that leaves levelling off
            assert rig.plugin._api_filament_change({}) == dict(started="pause")
            assert gate.reached.wait(20)                        # the pause has begun; nothing has moved
    m.hooks.append(meddle)
    printer.start(job())
    assert printer.run() is False
    return rig, gate


def test_the_guard_cancelling_while_a_filament_pause_begins_leaves_one_message_and_nothing_stuck(module, tmp_path):
    rig, gate = cancelled_mid_pause(module, tmp_path)
    m, printer = rig.machine, rig.printer
    assert printer.state == "operational" and rig.fil.hold is None
    gate.go.set()
    rig.join()
    assert rig.fil.busy is None and rig.fil.hold is None and rig.plugin._bed_job is None
    assert printer.held == 0 and printer.holds.count(True) == printer.holds.count(False)
    shown = rig.messages.sent
    assert [n["title"] for n in shown] == ["Print cancelled: the bed mesh cannot be right"]
    assert "levelling is OFF after homing" in shown[0]["message"] and "cancelled straight after its home" in shown[0]["message"]
    # heaters: OctoPrint's cancel script, and the filament side's own two lines for a script that was emptied
    assert (m.nozzle_target, m.bed_target) == (0.0, 0.0)
    after = printer.lines(printer.lines().index("M84"))
    assert [line for line in after if line.startswith(("M104", "M140"))] == ["M104 S0", "M140 S0"] * 2
    # nothing of the filament change was carried out: no retract, no lift, no park
    assert not any(line.startswith(("G1", "G0", "G90", "M83")) for line in printer.lines(printer.lines().index("G28") + 1))
    assert "before" in rig.fil.message and "nothing was moved" in rig.fil.message
    # and the next print is checked and polled as any other
    m.hooks.pop()
    del rig.messages.sent[:]
    printer.start(job())
    assert printer.run() is True and printer.job_lines()[-len(job()):] == job() and rig.messages.sent == []


@pytest.mark.parametrize("announced", [True, False])
def test_a_print_cancelled_before_octoprint_had_paused_it_is_not_reported_as_paused(rig, announced):
    """The pause for a filament change was asked for, and the print ended before OctoPrint
    reported it paused (the guard's cancel, or the user's): nothing moves, and nothing says that a
    print is paused. announced: whether OctoPrint's PrintCancelled event has arrived by then."""
    m, printer = rig.machine, rig.printer
    printer.start(job())
    printer.run(lines=20)
    at = (m.x, m.y, m.z, m.e)
    if announced:
        printer.pause_print = lambda *args, **kwargs: printer.cancel_print()
    else:
        printer.pause_print = lambda *args, **kwargs: setattr(printer, "state", "operational")
    rig.api("filament_change")
    assert printer.state == "operational" and rig.fil.hold is None and rig.fil.busy is None
    assert rig.notices() == [] and "paused in OctoPrint" not in rig.fil.message
    assert "nothing was moved" in rig.fil.message and (m.x, m.y, m.z, m.e) == at and printer.held == 0
    rig.plugin.on_event("PrintCancelled", {})                   # late, or once more: nothing left to end
    assert rig.notices() == [] and rig.fil.error is None


def test_a_cancel_while_the_pause_reads_the_limits_moves_nothing_afterwards(rig):
    m, printer = rig.machine, rig.printer
    printer.start(job())
    printer.run(lines=20)
    at = (m.x, m.y, m.z, m.e)
    m.hooks.append(lambda machine, command: printer.cancel_print() if command == "M211" else None)
    rig.api("filament_change")
    assert printer.state == "operational" and rig.fil.hold is None and rig.fil.busy is None
    assert (m.x, m.y, m.z, m.e) == at and printer.held == 0
    assert rig.notices() == [] and "nothing was moved" in rig.fil.message
    assert (m.nozzle_target, m.bed_target) == (0.0, 0.0)


def test_a_cancel_that_octoprint_has_not_yet_announced_still_stops_the_park_moves(rig):
    """OctoPrint tells plugins about a cancel through its event queue, a moment after the print's
    state has changed. The pause looks at the state itself before it moves anything."""
    m, printer = rig.machine, rig.printer
    printer.start(job())
    printer.run(lines=20)
    at = (m.x, m.y, m.z, m.e)
    late = []

    def cancel_quietly(machine, command):
        if command == "M211":
            printer.state = "operational"                       # cancelled; the event is still on its way
            late.append("PrintCancelled")
    m.hooks.append(cancel_quietly)
    rig.api("filament_change")
    assert late and (m.x, m.y, m.z, m.e) == at and rig.fil.hold is None and rig.fil.busy is None
    assert rig.notices() == [] and printer.held == 0 and "nothing was moved" in rig.fil.message
    assert no_markers(printer.lines())[-3:] == ["M211", "M400", "M114"]    # the reading of the limits was the last thing sent
    rig.plugin.on_event("PrintCancelled", {})                   # ... and when it arrives there is nothing left to end
    assert rig.notices() == []


# -- a reconnect or a restart during a filament pause ---------------------------------------------------------

def test_a_disconnect_during_a_filament_pause_ends_it_and_the_next_print_is_guarded_and_polled_again(rig):
    m, printer, plugin = rig.machine, rig.printer, rig.plugin
    run_out(rig)
    since = len(printer.wire)
    printer.state = "offline"
    plugin.on_event("Disconnected", {})
    assert rig.fil.hold is None and plugin._bed_job is None and plugin._bed_reading is None
    assert printer.lines(since) == [] and printer.held == 0     # nothing can be sent, nothing is tried
    ended = rig.notices("notice")[-1]
    assert ended["title"] == "Filament pause ended" and "stays at X0 Y0 Z10.3" in ended["message"]
    assert bed_notes(rig) == []
    # connected again (a power cycle in between: levelling is off, filament was loaded)
    printer.state = "operational"
    m.power_cycle()
    m.set_filament(True)
    del rig.messages.sent[:]
    reads = len(printer.guard_reads())
    printer.start(job())
    assert printer.run() is True and printer.job_lines()[-len(job()):] == job()
    assert len(printer.guard_reads()) == reads + 2 and rig.messages.sent == [] and printer.held == 0
    assert rig.fil.monitor.state == f.LOADED and rig.fil.status()["polls"]["missed"] == 0


def test_octoprint_shutting_down_during_a_filament_pause_sends_only_the_standby_and_asks_the_guard_nothing(rig):
    m, printer, plugin = rig.machine, rig.printer, rig.plugin
    run_out(rig)
    since, reads = len(printer.wire), len(printer.guard_reads())
    plugin.on_shutdown()
    sent = no_markers(printer.lines(since))
    assert sent[0] == "M104 S150" and set(sent[1:]) <= {"M400", "M114"}    # then only the wait for the printer
    assert (m.nozzle_target, m.bed_target) == (150.0, 60.0) and (m.x, m.y, m.z) == (0.0, 0.0, 10.3)
    assert len(printer.guard_reads()) == reads and printer.held == 0 and bed_notes(rig) == []


# -- the mesh for the bed temperature ---------------------------------------------------------------------------

def test_a_stored_mesh_is_put_back_at_the_start_with_the_sensor_polled_in_the_middle_of_the_writing(module, tmp_path):
    rig = FilamentRig(module, tmp_path, settings=dict(mesh_auto="load"))
    m, printer, plugin = rig.machine, rig.printer, rig.plugin
    cold = [list(column) for column in m.mesh["z"]]
    hot = [[round(z + 0.05, 3) for z in column] for column in cold]
    m.mesh["z"] = [list(column) for column in hot]
    m.bed, m.bed_target = 60.0, 60.0
    plugin._api_mesh_save(dict(name="PEI 60", plate="PEI"))
    m.mesh["z"] = [list(column) for column in cold]
    m.bed, m.bed_target = 21.0, 0.0
    plugin._api_mesh_save(dict(name="PEI cold", plate="PEI"))
    del printer.wire[:]
    del rig.messages.sent[:]
    polled = []

    def poll_now(machine, command):
        if command.startswith("M421") and len(polled) < 3:      # in the middle of the nodes being written
            polled.append(command)
            rig.clock.sleep(6.0)
            rig.fil.tick()
    m.hooks.append(poll_now)
    printer.start(job())                                        # M140 S60 in the file: "PEI 60" is the one
    assert len(polled) == 3 and printer.lines().count("M119") == 3
    assert m.mesh["z"] == hot and m.levelling is True and m.harmful == [] and printer.state == "printing"
    assert printer.holds == [True, False] and "M500" not in printer.lines()
    assert printer.run() is True and printer.job_lines() == job() and printer.dropped == []
    assert [n["title"] for n in rig.messages.sent] == ["Bed mesh put back for this print"]
    assert plugin._bed_store().last_used() == "PEI 60" and m.mesh["z"] == hot
    assert rig.fil.monitor.state == f.LOADED and rig.fil.status()["polls"]["missed"] == 0 and printer.held == 0
    alone = f.JobState()
    for line in job():
        alone.sent(line)
    assert rig.fil.job.as_dict() == alone.as_dict()            # G1029 P, M421 and M420 S changed no mode of the job


# -- a laser fitted ---------------------------------------------------------------------------------------------

class LaserSide(object):
    """Stands in for the air purifier's controller and the LightBurn bridge: records what the
    plugin's hooks hand them."""

    def __init__(self):
        self.queued, self.sent, self.bridge_sent, self.gear = [], [], [], ["M1011 F3"]

    def queuing(self, line):                                    # the purifier: a gear change after a laser-off line
        self.queued.append(line)
        if self.gear and line.startswith("M5"):
            return [line] + [self.gear.pop()]
        return None

    def on_sent(self, line, generation=None):                   # the purifier's and the bridge's sent hooks
        (self.sent if generation is None else self.bridge_sent).append(line)

    def stale(self, generation):                                # the bridge: a line from before a stop
        return generation == 1

    def status(self):
        return None

    context = None


LASER_JOB = ["G90", "M3 S0", "G0 X10 Y10 F3000", "G1 X20 Y10 S200", "M5", "G0 X0 Y0", "M600", "M25", "M76", "G27",
             "M420 S1 Z10", "G29", "G28", "G1 X5 Y5 S100", "M5"]


@pytest.mark.parametrize("monitor", [False, True])
def test_with_a_laser_fitted_a_job_printed_from_octoprint_is_sent_as_it_is_and_nothing_is_asked(module, tmp_path,
                                                                                               monitor):
    rig = FilamentRig(module, tmp_path, detected="10W LASER", settings=dict(filament_monitor=monitor))
    printer, plugin = rig.printer, rig.plugin
    plugin._detected["laser"] = True
    side = plugin._air = plugin._grbl = LaserSide()
    printer.start(LASER_JOB)
    assert printer.run() is True
    rig.wait(30)
    # every line of the file, in order, and the purifier's gear change straight after the first laser-off line
    assert printer.job_lines() == LASER_JOB and printer.dropped == []
    assert printer.lines() == LASER_JOB[:5] + ["M1011 F3"] + LASER_JOB[5:]
    assert printer.holds == [] and printer.start_scripts == [None] and rig.messages.sent == []
    assert plugin._bed_job is None and plugin._bed_reading is None and rig.fil.hold is None
    # the purifier saw every line in both hooks (its own gear change is kept from its sent hook)
    assert side.queued == LASER_JOB and side.sent == LASER_JOB
    # a pause and a resume: OctoPrint's scripts get nothing from either feature
    assert plugin.gcode_script(None, "gcode", "beforePrintResumed") is None and printer.holds == []


def test_a_job_started_before_the_head_was_detected_learns_it_from_the_guards_one_reading(module, tmp_path):
    """Straight after a connect the plugin does not yet know what is fitted. The guard then reads
    the mesh once (as it did before the filament monitor existed), and its M1006 answer is also
    the monitor's: no second question, and with a laser nothing more at all."""
    rig = FilamentRig(module, tmp_path, detected=None)
    rig.machine.fit_laser("10W LASER")
    printer = rig.printer
    printer.start(LASER_JOB)
    assert printer.run() is True
    rig.wait(30)
    assert no_markers(printer.lines()) == READ + LASER_JOB and printer.dropped == []
    assert printer.holds == [True, False] and rig.messages.sent == [] and rig.fil.head() == "10W LASER"
    # the print head: the guard's two readings, and the monitor polls without having asked
    rig = FilamentRig(module, tmp_path, detected=None)
    hold = run_out(rig)
    assert rig.printer.lines().count("M1006") == 2 == len(rig.printer.guard_reads())
    assert rig.fil.head() == "3DP" and hold.phase == "parked" and bed_notes(rig) == []


def test_with_a_laser_fitted_the_bridge_and_the_heat_refusal_still_get_their_lines(module, tmp_path):
    from lhp_pkg import grbl_bridge
    rig = FilamentRig(module, tmp_path, detected="10W LASER")
    printer, plugin = rig.printer, rig.plugin
    plugin._detected.update(laser=True, module="10W")
    side = plugin._air = plugin._grbl = LaserSide()
    printer.commands(["G1 X1 S10", "M5"], tags={grbl_bridge.TAG, grbl_bridge.TAG + "-gen:2"})
    assert printer.lines() == ["G1 X1 S10", "M5", "M1011 F3"] and side.bridge_sent == ["G1 X1 S10", "M5"]
    printer.commands(["G1 X2 S10"], tags={grbl_bridge.TAG, grbl_bridge.TAG + "-gen:1"})     # from before a stop
    assert printer.dropped == ["G1 X2 S10"] and "G1 X2 S10" not in printer.lines()
    printer.start(["G90", "M104 S200", "G1 X1"])
    printer.run()
    for thread in threading.enumerate():
        if thread.name == "laserheightprobe-cancel":
            thread.join(10)
    assert "M104 S200" in printer.dropped and printer.state == "operational"
    assert [m["title"] for m in rig.messages.sent] == ["Heating refused: a laser is fitted"]
    assert printer.holds == [] and "M119" not in printer.lines() and "M420 V" not in printer.lines()
    assert not [t for t in threading.enumerate() if t.name == GUARD_THREAD]


# -- the status the page asks for every 2.5 s ---------------------------------------------------------------------

def test_the_light_status_costs_no_serial_traffic_and_no_disk_read_per_poll_with_both_features(rig, monkeypatch):
    """GET ...?light=1, every 2.5 s from every open page. Measured here: nothing on the wire, no
    file opened, the stored meshes not read, OctoPrint's two pause scripts looked at once a minute,
    and one pass over the plugin's settings (in memory) for the Filament card."""
    printer, plugin = rig.printer, rig.plugin
    plugin._api_mesh_save(dict(name="PEI cold", plate="PEI"))  # a stored mesh, so there is a file to be tempted by
    run_out(rig)                                                # a guarded print, paused and parked for filament
    count = dict(scripts=0, meshes=0, settings=0, commands=0, files=0)
    opened = []

    def counting(name, inner, note=None):
        def counted(*args, **kwargs):
            count[name] += 1
            if note is not None:
                note.append(args[0])
            return inner(*args, **kwargs)
        return counted
    monkeypatch.setattr(plugin._settings.settings, "loadScript", counting("scripts", plugin._settings.settings.loadScript))
    monkeypatch.setattr(bedmesh.MeshStore, "_read", counting("meshes", bedmesh.MeshStore._read))
    monkeypatch.setattr(printer, "commands", counting("commands", printer.commands))
    monkeypatch.setattr("builtins.open", counting("files", open, opened))
    wire, holds = len(printer.wire), list(printer.holds)
    for _ in range(40):                                         # 100 s of the page's polling
        light = plugin._status_light()
        rig.clock.sleep(2.5)
    assert len(printer.wire) == wire and count["commands"] == 0 and printer.holds == holds
    assert opened == [] and count["meshes"] == 0               # the stored meshes are for the full status only
    assert count["scripts"] == 2                                # the two scripts, once in these 100 s (kept a minute)
    assert set(light["bed_mesh"]) == {"summary", "kind", "at", "guard_at"} and light["bed_mesh"]["kind"] == "real"
    assert light["filament"]["hold"]["phase"] == "parked" and light["filament"]["print_head"] is True
    # the two features' own parts of it: the mesh line reads no setting, the Filament card each setting once
    monkeypatch.setattr(plugin._settings, "get", counting("settings", plugin._settings.get))
    plugin._bed_status_light()
    assert count["settings"] == 0
    plugin._filament_quietly("status")
    assert count["settings"] == len(plugin.get_settings_defaults())
    assert len(printer.wire) == wire and opened == []
