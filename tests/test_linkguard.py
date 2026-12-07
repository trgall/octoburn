"""The serial link guard, replayed against the real stalls of 2026-11-23."""
import os
import re
from datetime import datetime

from lhp_pkg import linkguard

DATA = os.path.join(os.path.dirname(__file__), "data", "serial")
LINE = re.compile(r"^(\S+ \S+) - (Send|Recv): (.*)$")


class Clock(object):
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def replay(name, guard=None, step=0.1, hang_s=0.0):
    """Feed a serial.log excerpt through a guard with a clock driven by the log's own times,
    stepping the guard every `step` seconds of log time. `hang_s` carries on past the excerpt's
    end for that long with only the 2 s temperature reports arriving, as the real hangs did (they
    lasted minutes). Returns (guard, actions)."""
    clock = Clock()
    acts = []
    g = guard or linkguard.LinkGuard(fake_ack=lambda: acts.append("fake_ack"), stop=lambda: acts.append("stop"),
                                     power_off=lambda: acts.append("power"), clock=clock)
    g.clock = clock
    last_step = None
    for raw in open(os.path.join(DATA, name), errors="replace"):
        m = LINE.match(raw.rstrip("\n"))
        if not m:
            continue
        t = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S,%f").timestamp()
        if last_step is None:
            last_step = t
        while last_step + step <= t:              # time passes between lines: the guard checks
            last_step += step
            clock.t = last_step
            g.step()
        clock.t = t
        if m.group(2) == "Send":
            g.sent(m.group(3))
            g.last_send_t = t
        else:
            g.received(m.group(3))
    end = last_step
    g.hang_end = end
    while last_step is not None and last_step + step <= end + hang_s:
        last_step += step
        clock.t = last_step
        if int((last_step - end) / 2.0) != int((last_step - step - end) / 2.0):
            g.received(" T:0.00 /0.00 B:-12.81 /0.00")
        g.step()
        if acts and not hasattr(g, "caught_at"):
            g.caught_at = last_step
    return g, acts


def test_a_burn_line_is_a_g1_that_fires():
    assert linkguard.is_burn("G1 X156.091 Y166.549 Z145.824 B-243.894 S46 F2219")
    assert not linkguard.is_burn("G1 X10 S0 F1200")
    assert not linkguard.is_burn("G0 X156.597 Y116.827 B217.716 F3000")
    assert not linkguard.is_burn("M3 S0")
    assert not linkguard.is_burn("M400")


def test_each_real_stall_is_caught_by_faking_the_lost_ok():
    for name in ("stall1_glued_report.log", "stall2_band_pass.log", "stall3_after_travel.log"):
        g, acts = replay(name, hang_s=30.0)
        assert acts[:1] == ["fake_ack"], (name, acts)
        # caught once the queued motion has had its time plus ok_s: within 10 s of the last line sent
        assert g.events[0][0] - g.last_send_t <= 10.0, (name, g.events[0][0] - g.last_send_t)


def test_normal_burning_and_a_long_m3_wait_are_left_alone():
    for name in ("normal_minute.log", "m3_wait_after_travel.log"):
        g, acts = replay(name)
        assert acts == [], (name, acts)


def test_a_silent_printer_stops_the_burn_then_cuts_the_power():
    clock = Clock()
    acts = []
    g = linkguard.LinkGuard(fake_ack=lambda: acts.append("fake_ack"), stop=lambda: acts.append("stop"),
                            power_off=lambda: acts.append("power"), clock=clock)
    g.sent("G1 X1 B10 S46 F2000")
    for t in (1.0, 2.5):                           # no temperature reports: the printer is silent
        clock.t = t
        g.step()
    assert acts == ["stop"]
    clock.t = 6.0
    g.step()
    assert acts == ["stop", "power"]


def test_a_second_lost_ok_before_a_real_one_stops_the_burn_and_a_real_ok_cancels_the_power_cut():
    clock = Clock()
    acts = []
    g = linkguard.LinkGuard(fake_ack=lambda: acts.append("fake_ack"), stop=lambda: acts.append("stop"),
                            power_off=lambda: acts.append("power"), clock=clock)
    g.sent("G1 X1 B10 S46 F2000")
    clock.t = 1.0
    g.received(" T:0.00 /0.00 B:-12.81 /0.00")
    clock.t = 2.2
    g.step()
    assert acts == ["fake_ack"]
    g.sent("G1 X2 B11 S46 F2000")                  # OctoPrint sends on after the fake ok
    clock.t = 3.0
    g.received(" T:0.00 /0.00 B:-12.81 /0.00")
    clock.t = 4.5
    g.step()
    assert acts == ["fake_ack", "stop"]
    clock.t = 5.0
    g.received("ok")                               # the printer answers again: no power cut
    clock.t = 9.0
    g.step()
    assert acts == ["fake_ack", "stop"]


def test_a_real_ok_resets_the_count_so_occasional_losses_each_get_one_fake():
    clock = Clock()
    acts = []
    g = linkguard.LinkGuard(fake_ack=lambda: acts.append("fake_ack"), stop=lambda: acts.append("stop"),
                            clock=clock)
    for k in range(3):
        base = k * 10.0
        clock.t = base
        g.sent("G1 X1 B10 S46 F2000")
        clock.t = base + 1.0
        g.received(" T:0.00 /0.00")
        clock.t = base + 2.5
        g.step()
        g.sent("G1 X2 B11 S46 F2000")
        clock.t = base + 2.6
        g.received("ok")
    assert acts == ["fake_ack"] * 3


def test_an_ok_held_back_by_a_full_queue_of_slow_moves_is_not_lost():
    # 21:30 and 21:34 on 2026-11-23: the guard faked oks that were only late behind a 6 s turn,
    # then stopped the burn; the oks all arrived at the quickstop
    for name in ("slow_queue_not_lost.log", "slow_queue_not_lost2.log"):
        g, acts = replay(name)
        assert acts == [], (name, acts)


def test_the_motion_estimate_uses_length_over_feed():
    g = linkguard.LinkGuard(fake_ack=lambda: None, stop=lambda: None)
    assert g.move_seconds("G0 X0 Y0 Z0 B0 F3000") == 0.0          # first sight of each axis: no estimate
    assert abs(g.move_seconds("G0 B-148 F1500") - 5.92) < 0.01
    assert abs(g.move_seconds("G1 X30 S10") - 60 * (30 ** 2) ** 0.5 / 1500) < 1e-9   # F is modal
    assert g.move_seconds("M400") == 0.0


def test_a_lost_ok_behind_a_long_travel_waits_for_the_travel_and_ok_s_only():
    # 23:54 on 2026-11-23: a real lost ok, 3 s after a 6.2 s travel (155 deg at the B ceiling) went
    # into the queue with 15 short burns behind it. The ok could not come before the travel ended;
    # the guard faked it ok_s after the estimated end of the queue, so the beam dwelt about 2 s
    g, acts = replay("stall4_short_moves.log", hang_s=10.0)
    assert acts[:1] == ["fake_ack"], acts
    assert g.events[0][0] - g.busy_until <= g.ok_s + 0.15, g.events[0][0] - g.busy_until
    assert g.events[0][0] - g.last_send_t <= 7.0


def test_the_queue_estimate_counts_only_the_moves_the_firmware_can_hold():
    clock = Clock()
    g = linkguard.LinkGuard(fake_ack=lambda: None, stop=lambda: None, clock=clock)
    g.sent("G0 X0 Y0 Z0 B0 F1500")
    for k in range(200):                      # 200 x 0.4 s of moves sent in a burst
        g.sent("G1 X%.1f S10 F1500" % (10.0 * (k + 1)))
    assert g.busy_until - clock.t <= linkguard.PLANNER_MOVES * 0.4 + 1e-6


# -- the power cut is retried (E04) --------------------------------------------------------------

def silent_stop(power_off, **kw):
    """A guard that has just stopped a burn on a silent printer (at t = 2.5)."""
    clock = Clock()
    acts = []
    g = linkguard.LinkGuard(fake_ack=lambda: acts.append("fake_ack"), stop=lambda: acts.append("stop"),
                            power_off=power_off, clock=clock, **kw)
    g.sent("G1 X1 B10 S46 F2000")
    for t in (1.0, 2.5):
        clock.t = t
        g.step()
    assert acts == ["stop"] and g.stopped_at == 2.5
    return g, clock


def test_a_power_cut_that_fails_is_tried_again_until_it_works():
    calls = []

    def power_off():
        calls.append(len(calls))
        if len(calls) < 3:
            raise IOError("the switch did not answer")
    g, clock = silent_stop(power_off)
    clock.t = 6.0
    g.step()
    assert len(calls) == 1 and not g.powered_off               # failed: not marked as done
    clock.t = 8.0
    g.step()
    assert len(calls) == 1                                     # not hammered: every few seconds
    clock.t = 6.0 + linkguard.POWER_RETRY_S + 0.1
    g.step()
    assert len(calls) == 2 and not g.powered_off
    clock.t += linkguard.POWER_RETRY_S + 0.1
    g.step()
    assert len(calls) == 3 and g.powered_off                   # worked
    clock.t += 600.0
    g.step()
    assert len(calls) == 3                                     # and is not repeated


def test_a_real_ok_ends_the_power_cut_retries():
    calls = []

    def power_off():
        calls.append(1)
        raise IOError("the switch did not answer")
    g, clock = silent_stop(power_off)
    clock.t = 6.0
    g.step()
    assert len(calls) == 1
    g.received("ok")                                           # the printer answers again
    clock.t = 60.0
    g.step()
    assert len(calls) == 1


def test_a_power_cut_that_keeps_failing_is_retried_more_slowly_but_never_given_up():
    calls = []

    def power_off():
        calls.append(1)
        raise IOError("the switch did not answer")
    g, clock = silent_stop(power_off)
    for _ in range(3000):                                      # ten minutes of the guard's steps
        clock.t += 0.2
        g.step()
    quick = linkguard.POWER_QUICK_TRIES
    assert quick + 5 <= len(calls) <= quick + 12 and not g.powered_off


def test_each_stop_gets_its_own_power_cut():
    calls = []
    g, clock = silent_stop(lambda: calls.append(1))
    clock.t = 6.0
    g.step()
    assert calls == [1] and g.powered_off
    g.received("ok")                                           # switched back on, burning again
    g.sent("G1 X2 B11 S46 F2000")
    since = clock.t
    for dt in (1.0, 2.5, 6.0):
        clock.t = since + dt
        g.step()
    assert calls == [1, 1]


def test_with_no_power_switch_the_cut_is_noted_once():
    g, clock = silent_stop(None)
    for t in (6.0, 12.0, 60.0):
        clock.t = t
        g.step()
    assert [k for _, k in g.events] == ["stop", "power"]


# -- three threads share the guard (E15) ---------------------------------------------------------

def test_the_guards_checks_survive_lines_being_sent_and_answered_on_other_threads():
    # OctoPrint's sender thread calls sent(), its serial reader calls received(), and the guard's own
    # thread calls step(). Without a lock, step() could find a line waiting and have it answered
    # before reading it (a TypeError that costs the check). Whether a thread switch can fall there
    # depends on the interpreter (CPython 3.12 has none between the two reads), so this is a guard
    # for the lock, not a test that failed before it.
    import sys
    import threading
    acts, errors = [], []
    g = linkguard.LinkGuard(fake_ack=lambda: acts.append("fake_ack"), stop=lambda: acts.append("stop"),
                            power_off=lambda: acts.append("power"), ok_s=1e9)   # never due: only the race
    done = threading.Event()

    def sender():
        while not done.is_set():
            g.sent("G1 X1 B10 S46 F2000")

    def reader():
        while not done.is_set():
            g.received("ok")

    threads = [threading.Thread(target=sender), threading.Thread(target=reader)]
    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        for t in threads:
            t.start()
        for _ in range(60000):
            try:
                g.step()
            except Exception as exception:                     # noqa: BLE001
                errors.append(repr(exception))
                break
    finally:
        done.set()
        sys.setswitchinterval(old)
        for t in threads:
            t.join(5)
    assert errors == [] and acts == []


def test_the_guard_never_holds_its_lock_while_it_acts():
    # The actions take time (the power switch is an HTTP call) and call back into OctoPrint, whose
    # threads call sent() and received(): if the guard held its lock meanwhile, the serial reader
    # would wait behind a power cut, and a stop that sends M5 would wait for itself.
    import threading
    clock = Clock()
    seen = []

    def hooks_from_another_thread(name):
        def act():
            def other():
                g.sent("M5")
                g.received(" T:0.00 /0.00 B:-12.81 /0.00")
                seen.append(name)
            t = threading.Thread(target=other)
            t.start()
            t.join(2.0)
            assert not t.is_alive(), "%s: the hooks waited for the guard" % name
            g.sent("M5")                                       # and on its own thread, as a stop does
        return act
    g = linkguard.LinkGuard(fake_ack=hooks_from_another_thread("fake_ack"), stop=hooks_from_another_thread("stop"),
                            power_off=hooks_from_another_thread("power"), clock=clock)
    g.sent("G1 X1 B10 S46 F2000")
    clock.t = 1.0
    g.received(" T:0.00 /0.00 B:-12.81 /0.00")
    clock.t = 2.5
    g.step()                                                   # fakes the lost ok
    g.waiting = None
    g.sent("G1 X2 B11 S46 F2000")
    clock.t = 3.5
    g.received(" T:0.00 /0.00 B:-12.81 /0.00")
    clock.t = 6.0
    g.step()                                                   # stops
    clock.t = 10.0
    g.step()                                                   # cuts the power
    assert seen == ["fake_ack", "stop", "power"] and g.powered_off


def test_the_guards_record_of_what_it_did_is_bounded():
    clock = Clock()
    g = linkguard.LinkGuard(fake_ack=lambda: None, stop=lambda: None, clock=clock)
    for n in range(5000):                                      # a lost ok faked, a real ok, and again
        g.sent("G1 X%d B10 S46 F2000" % n)
        clock.t += 1.0
        g.received(" T:0.00 /0.00 B:-12.81 /0.00")
        clock.t += 1.5
        g.step()
        g.received("ok")
    assert 0 < len(g.events) <= linkguard.EVENTS_KEPT and g.events[-1][1] == "fake_ack"
