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
    p._homed = True                                          # as after a G28 since connecting
    assert send(p, "G90", "G0 X10 Y10") == ["ok", "ok"]
    m = rig.machine
    assert (m.x, m.y, m.z) == pytest.approx((15.6, 15.7, 37.7))
    assert p._grbl.state() == "Run"                          # the bridge counts the travel's time: a photo would be refused
    p._grbl.busy_until = 0.0                                 # the head has arrived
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
    p._homed = True                                          # as after a G28 since connecting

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


# -- LightBurn's connection dies, or it connects again (E05) -------------------------------------

class Client(object):
    """LightBurn's end of the TCP connection."""

    def __init__(self, port, source="127.0.0.1"):
        import socket
        self.sock = socket.socket()
        self.sock.bind((source, 0))
        self.sock.settimeout(5.0)
        self.sock.connect(("127.0.0.1", port))
        self.file = self.sock.makefile("rb")

    def line(self):
        return self.file.readline().decode().strip()

    def banner(self):
        """True once the GRBL banner arrives; False if the bridge closed the connection instead."""
        while True:
            raw = self.file.readline()
            if not raw:
                return False
            if raw.decode().startswith("Grbl"):
                return True

    def ask(self, data, replies=1):
        self.sock.sendall(data)
        return [self.line() for _ in range(replies)]

    def close(self):
        self.file.close()
        self.sock.close()


def listening(module, tmp_path, allow="127.0.0.1"):
    """A plugin with the bridge's real listener and threads on a free port: (plugin, rig, printer, port)."""
    import socket
    rig = Rig()
    rig.machine.rotary = False
    p = make_plugin(module, rig, tmp_path)
    printer = p._printer = Hooked(p)
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    p._settings.values.update(bridge_enabled=True, bridge_port=port, bridge_allow=allow,
                              laser_modules="10W = 5.75, 0, 0")
    p._bridge_start()
    return p, rig, printer, port


def flat_mode(p, armed=False):
    import time
    from lhp_pkg import grbl_bridge
    p._grbl.set_context(grbl_bridge.FlatContext(37.7, offset_x=5.6, offset_y=5.7,
                                                laser_until=(time.monotonic() + 600) if armed else None))


def until(check, timeout=5.0):
    import time
    deadline = time.time() + timeout
    while time.time() < deadline:
        if check():
            return True
        time.sleep(0.02)
    return bool(check())


def test_lightburn_connecting_again_takes_over_from_its_old_connection_once_that_is_stopped(module, tmp_path):
    # The LightBurn computer slept or dropped off the network in the middle of a job: its connection
    # is still open as far as the bridge can tell. Before, the bridge never noticed, and LightBurn
    # coming back was refused ("already connected") until OctoPrint was restarted.
    p, rig, printer, port = listening(module, tmp_path)
    try:
        old = Client(port)
        assert old.banner()
        flat_mode(p, armed=True)
        assert old.ask(b"G90\nM4\nG0 X10 Y10\nG1 X60 S200 F600\n", 4) == ["ok"] * 4
        assert until(lambda: any(c.startswith("G1") and words(c).get("S", 0) > 0 for c in printer.lines()))
        mark = len(printer.log)
        new = Client(port)                                     # the old one is neither closed nor used again
        assert new.banner()
        stopped = printer.lines(mark)                          # as it was when the new one was let in
        assert "M410" in stopped and "M5" in stopped
        assert old.file.readline() == b""                      # the old connection was closed
        assert p._grbl_client == "127.0.0.1" and p._grbl_session["conn"] is not None
        status = new.ask(b"?\n", 2)
        assert status[0].startswith("<Idle|") and status[1] == "ok"
        assert new.ask(b"G0 X20 Y20\n") == ["ok"]              # and it works: no alarm, the mode is kept
        new.close()
        assert until(lambda: p._grbl_client is None)
        old.close()
    finally:
        p._bridge_stop()


def test_a_connection_from_another_computer_is_refused_while_one_is_connected(module, tmp_path):
    import socket
    probe = socket.socket()
    try:
        probe.bind(("127.0.0.2", 0))                           # a second loopback address (Linux)
    except OSError:
        pytest.skip("no second loopback address on this system")
    finally:
        probe.close()
    p, rig, printer, port = listening(module, tmp_path, allow="127.0.0.1, 127.0.0.2")
    try:
        # both arrive together: the listener decides, so only the first is ever served
        first, second = Client(port), Client(port, source="127.0.0.2")
        assert first.banner()
        assert not second.banner()
        assert p._grbl_client == "127.0.0.1"
        assert first.ask(b"?\n", 2)[1] == "ok"                  # and the first is untouched
        first.close()
        second.close()
        assert until(lambda: p._grbl_client is None)
        third = Client(port, source="127.0.0.2")               # free again: the other one may connect
        assert third.banner() and p._grbl_client == "127.0.0.2"
        third.close()
    finally:
        p._bridge_stop()


def test_an_address_not_on_the_allow_list_is_refused(module, tmp_path):
    p, rig, printer, port = listening(module, tmp_path, allow="192.0.2.10")
    try:
        client = Client(port)
        assert not client.banner()
        assert p._grbl_client is None and p._grbl_session is None
        client.close()
    finally:
        p._bridge_stop()


def test_lightburns_connection_is_watched_with_tcp_keepalive(module, tmp_path):
    import socket
    p, rig, printer, port = listening(module, tmp_path)
    try:
        client = Client(port)
        assert client.banner()
        conn = p._grbl_session["conn"]
        assert conn.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE)
        idle, interval, count = p.BRIDGE_KEEPALIVE
        assert idle + interval * count <= 30                   # a dead peer is noticed within half a minute
        if hasattr(socket, "TCP_KEEPIDLE"):
            assert conn.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE) == idle
            assert conn.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL) == interval
            assert conn.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT) == count
        client.close()
    finally:
        p._bridge_stop()


class DeadEnd(object):
    """The bridge's end of a connection whose reads are scripted: "quiet" is a second with no
    bytes, an exception is raised, bytes are received. After the script the peer has closed
    (then=b""), or stays silent for ever (then="quiet")."""

    def __init__(self, script, then=b""):
        self.script, self.then, self.wrote, self.options, self.closed = list(script), then, [], [], False

    def setsockopt(self, level, option, value):
        self.options.append((level, option, value))

    def settimeout(self, seconds):
        pass

    def recv(self, size):
        import socket
        import time
        if not self.script and self.then == "quiet":
            time.sleep(0.005)
        step = self.script.pop(0) if self.script else self.then
        if step == "quiet":
            raise socket.timeout("timed out")
        if isinstance(step, Exception):
            raise step
        return step

    def sendall(self, data):
        self.wrote.append(data.decode())

    def shutdown(self, how):
        pass

    def close(self):
        self.closed = True


def test_a_lightburn_computer_that_dies_mid_burn_is_noticed_and_the_job_stopped(module, tmp_path):
    # Keepalive probes go unanswered: the read fails with "timed out". That is a disconnect like any
    # other: queue dropped, M410, M5, and the bridge is free for LightBurn to connect again.
    import errno
    import socket
    p, rig, printer = flat_bridge(module, tmp_path, armed=True)
    assert send(p, "G90", "M4", "G0 X10 Y10", "G1 X60 S200 F600") == ["ok"] * 4
    # from Python 3.10 the system's error is the same class as the 1 s read timeout (TimeoutError):
    # it must end the session, not be taken for one more quiet second
    dead = OSError(errno.ETIMEDOUT, "Connection timed out")
    conn = DeadEnd(["quiet", "quiet", dead], then="quiet")
    mark = len(printer.log)
    try:
        assert p._bridge_admit(conn, "192.0.2.10", ["192.0.2.10"])
        assert until(lambda: p._grbl_client is None and conn.closed)
        assert (socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1) in conn.options
        assert "M410" in printer.lines(mark) and "M5" in printer.lines(mark)
        assert p._grbl_session is None
    finally:
        p._grbl_stop.set()                                     # ends the thread if the assertions failed


def test_a_lightburn_that_is_only_quiet_is_never_dropped(module, tmp_path):
    # LightBurn does not poll all the time: the recording has 24 s without a byte in a paused job,
    # then Stop on the same connection. So silence alone ends nothing, however long.
    p, rig, printer = flat_bridge(module, tmp_path)
    conn = DeadEnd(["quiet"] * 120 + [b"?\n"] + ["quiet"] * 5)
    mark = len(printer.log)
    assert p._bridge_admit(conn, "192.0.2.10", ["192.0.2.10"])
    assert until(lambda: conn.closed)
    assert any(w.startswith("<Idle|") for w in conn.wrote)     # still served after two minutes of nothing
    assert "M410" in printer.lines(mark)                       # and then it closed: stop, laser off


# -- the arm ends with LightBurn's connection (E12) -----------------------------------------------

def test_the_laser_does_not_stay_armed_after_lightburn_disconnects(module, tmp_path):
    # Armed for up to bridge_arm_minutes, the laser used to stay armed after LightBurn had gone:
    # whatever connected next from an allowed address found it ready to fire.
    p, rig, printer, port = listening(module, tmp_path)
    try:
        first = Client(port)
        assert first.banner()
        flat_mode(p, armed=True)
        assert p._grbl.context.laser_armed()[0]
        first.close()
        assert until(lambda: p._grbl_client is None)
        assert not p._grbl.context.laser_armed()[0]
        assert p._grbl.context.laser_until is None             # withdrawn, not merely held back
        assert any("laser disarmed" in line for line in p._status()["log"])
        second = Client(port)
        assert second.banner()
        replies = second.ask(b"G90\nM4\nG0 X10 Y10\n", 3)
        assert replies == ["ok"] * 3                           # moving is as before
        refusal = second.ask(b"G1 X60 S200 F600\n", 2)
        assert "not armed" in refusal[0] and refusal[1] == "error:9"
        assert not any(c.startswith("G1") and words(c).get("S", 0) > 0 for c in printer.lines())
        second.close()
    finally:
        p._bridge_stop()


def test_a_connection_that_takes_over_does_not_inherit_the_arm(module, tmp_path):
    p, rig, printer, port = listening(module, tmp_path)
    try:
        old = Client(port)
        assert old.banner()
        flat_mode(p, armed=True)
        new = Client(port)
        assert new.banner()
        assert not p._grbl.context.laser_armed()[0]
        new.close()
        old.close()
    finally:
        p._bridge_stop()
