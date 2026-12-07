"""The LightBurn bridge's safety paths through the plugin: what happens to the beam and the head
when something other than LightBurn's own stream ends or interrupts a job (the plugin moving the
head, OctoPrint shutting down, the serial link hanging, the connection dying).

The plugin runs on the fake Snapmaker (fakes.py); the bridge is the real one on the plugin's own
sender, with OctoPrint's "sent" hook called for every line as OctoPrint would.
"""
import re

import pytest

from helpers import Rig
from test_plugin import HeadcamScreen, make_plugin, module  # noqa: F401  (module is a fixture)


class Hooked(object):
    """OctoPrint's printer as the plugin sees it: every line written also reaches the sent hook,
    and what was sent is kept with its tags and whether it jumped the queue (force)."""

    def __init__(self, plugin):
        self.plugin, self.inner, self.log = plugin, plugin._printer, []

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def commands(self, commands, tags=None, force=False, **kwargs):
        for c in commands:
            self.log.append((c, set(tags or ()), force))
            self.inner.commands([c], tags=tags)
            self.plugin.gcode_sent(None, "sent", c, None, c.split()[0], tags=set(tags or ()))

    def fake_ack(self):
        self.log.append(("<fake ok>", set(), False))
        self.inner.fake_ack()

    def lines(self, since=0):
        return [c for c, tags, force in self.log[since:]]


def flat_bridge(module, tmp_path, armed=False, focus=37.7):
    """A plugin with the bridge in flat mode (no listener, no threads): (plugin, rig, printer)."""
    import time
    from lhp_pkg import grbl_bridge
    rig = Rig()
    rig.machine.rotary = False
    p = make_plugin(module, rig, tmp_path)
    printer = p._printer = Hooked(p)
    p._grbl = grbl_bridge.Bridge(module._OctoSender(p), logger=p._logger)
    p._grbl.set_context(grbl_bridge.FlatContext(focus, offset_x=5.6, offset_y=5.7,
                                                laser_until=(time.monotonic() + 600) if armed else None))
    return p, rig, printer


def send(p, *lines):
    """LightBurn's lines through a session's handler, pumped to the printer."""
    from lhp_pkg import grbl_bridge
    session = grbl_bridge.GrblSession(p._grbl, lambda text: None)
    replies = []
    for line in lines:
        replies.append(session.handle(line))
        while p._grbl.pump():
            pass
    return replies


def words(line):
    return dict((k, float(v)) for k, v in re.findall(r"\b([XYZSF])(-?[\d.]+)", line.split(";")[0]))


# -- the plugin moves the head (E02) -------------------------------------------------------------

def test_after_a_head_photo_lightburns_next_move_goes_up_and_across_before_it_comes_down(module, tmp_path):
    p, rig, printer = flat_bridge(module, tmp_path)
    assert send(p, "G90", "G0 X10 Y10") == ["ok", "ok"]
    m = rig.machine
    assert (m.x, m.y, m.z) == pytest.approx((15.6, 15.7, 37.7))
    screen = HeadcamScreen(m)
    during = []

    def get(url, timeout):
        during.append((p._grbl.locked, send(p, "G0 X20 Y10")[0]))    # LightBurn tries to move meanwhile
        return screen.get(url, timeout)
    p._headcam_get = get
    p._settings.values["headcam_url"] = "http://screen.test:8080"
    p._api_head_photo({})
    assert during and all(locked and "error:" in reply for locked, reply in during)
    assert p._grbl.locked is None and p._grbl.state() == "Idle"
    assert (m.x, m.y, m.z) == pytest.approx((232.0, 178.0, 290.0))
    assert p._grbl.machine_z == pytest.approx(290.0)
    assert p._grbl.pos[:2] == pytest.approx((232.0 - 5.6, 178.0 - 5.7))   # what LightBurn's "?" now reads
    path = []
    m.listeners.append(lambda machine: path.append((machine.x, machine.y, machine.z)))
    assert send(p, "G0 X20 Y10") == ["ok"]
    assert path[0] == pytest.approx((232.0, 178.0, 290.0))            # stays up
    assert path[-1] == pytest.approx((25.6, 15.7, 37.7))
    # the head never moves sideways below the height the photo left it at
    here = (232.0, 178.0)
    for x, y, z in path:
        if (x, y) != pytest.approx(here):
            assert z == pytest.approx(290.0), (x, y, z)
        here = (x, y)


def test_a_failed_head_photo_still_lets_lightburn_back_in(module, tmp_path):
    p, rig, printer = flat_bridge(module, tmp_path)

    def get(url, timeout):
        raise IOError("the touchscreen did not answer")
    p._headcam_get = get
    p._settings.values["headcam_url"] = "http://screen.test:8080"
    with pytest.raises(Exception, match="did not answer"):
        p._api_head_photo({})
    assert p._grbl.locked is None
    assert p._grbl.machine_z == pytest.approx(rig.machine.z)          # read again where it stopped


# -- OctoPrint shuts down or restarts (E01) ------------------------------------------------------

def test_shutting_octoprint_down_stops_a_bridge_burn_and_turns_the_beam_off(module, tmp_path):
    # The starvation guard and the link guard die with the process, and the firmware leaves the PWM
    # at the last block's power: without a stop here the beam would sit on one spot.
    from lhp_pkg import grbl_bridge
    p, rig, printer = flat_bridge(module, tmp_path, armed=True)
    assert send(p, "G90", "M4", "G0 X10 Y10", "G1 X60 S200 F600") == ["ok"] * 4
    assert any(c.startswith("G1") and words(c).get("S", 0) > 0 for c in printer.lines())   # burning
    session = grbl_bridge.GrblSession(p._grbl, lambda text: None)
    assert session.handle("G1 X160 S200") == "ok"              # more of the job, not yet sent
    assert p._grbl.queue
    mark = len(printer.log)
    p.on_shutdown()
    after = printer.log[mark:]                                 # all of it before on_shutdown returned
    assert ("M410", True) in [(c, force) for c, tags, force in after]     # ahead of OctoPrint's queue
    assert "M5" in [c for c, tags, force in after]
    assert not p._grbl.queue and not p._grbl.inflight          # the rest of the job is dropped...
    assert not any(c.startswith("G1") or c.startswith("G0") for c, tags, force in after)
    assert "error:" in send(p, "G1 X80 S200")[0]               # ...and what LightBurn sends next refused
    assert not any(c.startswith("G1") for c in printer.lines(mark))
    assert not p._grbl.context.laser_armed()[0]
    assert p._grbl_stop.is_set()                               # the listener is closed as before


def test_shutting_octoprint_down_switches_the_hand_pointer_off(module, tmp_path):
    rig = Rig()
    p = make_plugin(module, rig, tmp_path)
    rig.machine.security, rig.machine.roll = 0, 0
    assert p._api_pointer(dict(on=True))["pointer"] == "spot"
    assert rig.machine.sent[-1] == "M3 S10"                    # the beam is on, held by a timer
    timer = p._pointer_timer
    mark = len(rig.machine.sent)
    p.on_shutdown()
    assert "M5" in rig.machine.sent[mark:] and "M3 S10" not in rig.machine.sent[mark:]
    assert timer.finished.is_set() and p._pointer_timer is None


def test_a_shutdown_with_no_mode_and_no_pointer_sends_nothing(module, tmp_path):
    from lhp_pkg import grbl_bridge
    rig = Rig()
    p = make_plugin(module, rig, tmp_path)
    printer = p._printer = Hooked(p)
    p._grbl = grbl_bridge.Bridge(module._OctoSender(p))
    p.on_shutdown()
    assert printer.log == [] and rig.machine.sent == []        # no M410 into somebody else's print


def test_a_shutdown_never_raises_and_every_step_still_runs(module, tmp_path):
    p, rig, printer = flat_bridge(module, tmp_path, armed=True)
    send(p, "G90", "M4", "G0 X10 Y10", "G1 X60 S200 F600")
    stopped = []

    def gone(commands, tags=None, force=False, **kwargs):
        raise RuntimeError("the serial port is gone")
    printer.commands = gone
    p._air_stop = lambda reason: stopped.append("air")
    p._stop_job = lambda reason: stopped.append("job")
    p.SHUTDOWN_FLUSH_S = 0.2
    p.on_shutdown()                                            # no exception
    assert stopped == ["job", "air"] and p._grbl_stop.is_set()

    def broken(reason):
        raise RuntimeError("boom")
    p._stop_job = broken
    p._grbl_stop.clear()
    p.on_shutdown()
    assert p._grbl_stop.is_set()


def test_a_shutdown_does_not_wait_long_for_a_printer_that_does_not_answer(module, tmp_path):
    import time
    p, rig, printer = flat_bridge(module, tmp_path, armed=True)
    send(p, "G90", "G0 X10 Y10")
    p._bridge.run = lambda commands, timeout=60.0: time.sleep(30.0)   # a routine holds the port
    p.SHUTDOWN_FLUSH_S = 0.2
    mark = len(printer.log)
    started = time.time()
    p.on_shutdown()
    assert time.time() - started < 3.0
    assert "M410" in printer.lines(mark) and "M5" in printer.lines(mark)


# -- the link guard's stop (E04) -----------------------------------------------------------------

def test_the_link_guards_stop_does_not_wait_for_a_printer_that_has_stopped_answering(module, tmp_path):
    # Its stop used to read the position (up to 15 s) on the guard's own thread, for a printer the
    # guard had just found silent: the plain M5 and the power-cut timer both waited behind that.
    import threading
    import time
    p, rig, printer = flat_bridge(module, tmp_path, armed=True)
    assert send(p, "G90", "M4", "G0 X10 Y10", "G1 X60 S200 F600") == ["ok"] * 4
    release, asked = threading.Event(), threading.Event()

    def silent(commands, timeout=60.0):                        # M114 never answered
        asked.set()
        release.wait(10.0)
        raise RuntimeError("the printer did not answer")
    p._bridge.run = silent
    mark = len(printer.log)
    started = time.time()
    p._link_stop()
    took = time.time() - started
    try:
        assert took < 0.5
        after = printer.log[mark:]
        assert after[0][0] == "M5"                             # beam off first, before anything else
        assert ("M410", True) in [(c, force) for c, tags, force in after]
        # OctoPrint's queue is released last: by then the bridge's queued lines are stale
        assert after[-1][0] == "<fake ok>" and [c for c, tags, force in after].count("<fake ok>") == 1
        assert p._grbl.state() == "Alarm" and not p._grbl.context.laser_armed()[0]
        assert asked.wait(2.0)                                 # the position is still read, elsewhere
    finally:
        release.set()


def test_the_link_guards_stop_still_sends_m5_and_frees_the_queue_when_the_bridge_stop_fails(module, tmp_path):
    p, rig, printer = flat_bridge(module, tmp_path, armed=True)

    def broken(message, **kw):
        raise RuntimeError("boom")
    p._grbl.fault = broken
    mark = len(printer.log)
    p._link_stop()                                             # no exception out of the guard's stop
    assert [c for c, tags, force in printer.log[mark:]] == ["M5", "<fake ok>"]
