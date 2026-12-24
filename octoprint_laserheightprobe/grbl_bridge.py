# coding=utf-8
"""A GRBL 1.1 face for LightBurn, in front of the Snapmaker. Pure, no OctoPrint.

LightBurn (any computer) connects to OctoPrint over TCP as a "GRBL, Ethernet/TCP" device. This
module speaks GRBL to it (GrblSession) and turns what it sends into Snapmaker lines through the
same Reader and emitters as the file translator (Bridge), so jog, Frame, Start, Pause and Stop
all work from LightBurn while OctoPrint keeps the serial port.

What LightBurn 2.1.04 sends (recorded, tests/data/lightburn/stream_capture_2_1_04.log):
- On connect: "G0", "$I", "$#"; then "?\\n" about once a second. The "\\n" after "?" is a blank
  line, and GRBL answers a blank line with "ok": LightBurn counts it against its 128-byte buffer,
  so without that ok it stalls after about two minutes.
- Jog: "$J=G91G21  X10 Y0 F800", "$J=G91G21  Z0 A10 F800" (rotate buttons), "$J=G90G21 X0 Y0
  F800" (Go to Origin). In rotary mode the Y arrows still send Y (mm around the object).
- Frame: G0 to a corner, then "G1 ... S0 F800" round the box or outline: never fires.
- Start: "G00 G17 G40 G21 G54", G90, M4, M8, G0, then G91 relative G1 lines with inline S; no
  comments. Pause: "!" (twice). Stop: 0x18 (soft reset), then "M5".

Safety (with Bridge):
- Nothing fires unless the context says the laser is armed (OctoPrint, with an expiry); framing
  and jogging (S0) only need a mode with its measurement.
- Bounded queues: at most `window` lines inside OctoPrint and `depth` in the bridge, and moves are
  split short (emitter seg_max), so a stop waits behind little.
- Stop (0x18) and a disconnect: the queue is dropped, then M410 (quickstop) and M5. The firmware
  has no emergency parser, so M410 still waits behind the few lines already sent.
- The firmware leaves the PWM at the last block's power when its queue runs dry (stepper.cpp:
  nothing turns it off). So when LightBurn goes quiet after a burn and the queued motion is nearly
  done, the bridge sends M5 (it waits for the planner, then turns the beam off), and re-arms with
  "M3 S0" before the next burn. Pause does the same at once. This covers a LightBurn or network
  stall, not an OctoPrint or serial one.

A job's start (2026-12-22). The first move after a connect or a stop goes up, across and down to
the focus height (from the home height: 30 s and more), and a later job starts with a travel from
where the last one parked. The firmware answers nothing while "M3 S0" waits for that travel to end
(or once its 16 planner blocks are full), so OctoPrint stood still behind it, the queue here
filled, and LightBurn got no "ok" for half a minute and gave the connection up. Two things, both
only while the beam is off (from an M5 written to the printer until the first burning line is):
- What follows a long G0 travel is kept here until the travel is all but done (its time is
  worked out from the lines: Bridge._travel_s). The printer then has only the travel and stays
  free to hear a Stop (M410), which so stops the head at once, and to report its position.
- While that lasts LightBurn still gets an "ok" about once a second (ok_s), each for one more of
  its lines kept in the queue here beyond `depth`: at most start_lines of them, and never with
  more than start_bytes bytes queued. A stop drops them with the rest. Once a burning line has
  gone out the extra room is given back, one line for every two the printer takes, so the queue
  is back at `depth` soon after.
"""
from __future__ import absolute_import, division

import collections
import re
import threading
import time

import math

from .rotary_gcode import _PAREN, FlatEmitter, Reader, RotaryEmitter, TranslateError

# A web page on an allowed computer can make its browser connect here and send G-code in a request's
# body. No GRBL sender starts a line with one of these; 0x16 opens a TLS handshake.
_HTTP = re.compile(br"^\s*(?:\x16|(?:GET|HEAD|POST|PUT|PATCH|DELETE|OPTIONS|CONNECT|TRACE|PRI) |[^\n]*\bHTTP/\d)")

BANNER = "Grbl 1.1h ['$' for help]"
TAG = "lhp-bridge"

# GRBL error codes LightBurn knows how to show.
ERR_UNSUPPORTED = 20          # unsupported or invalid g-code command
ERR_SETTING = 3               # "$" statement not recognised
ERR_LOCKED = 9                # g-code locked out (here: not armed / no mode)
ERR_TRAVEL = 15               # jog target exceeds machine travel
ERR_LINE = 14                 # line too long

# Snapmaker's crosshair command, sent by a LightBurn macro: handed to the plugin's pointer switch
# (offset read, head shifted, beam held off, timeout) rather than passed to the printer.
_CROSSHAIR = re.compile(r"^M0*2002\s+T0*3\s+P([01])\s*$", re.I)
# Marlin's "trigger camera": M240 (or P0) the 10W overview photo, M240 P1 the last close-up again
_CAMERA = re.compile(r"^M0*240(?:\s+P(\d+))?\s*$", re.I)

SETTINGS = [
    ("$0", "10"), ("$1", "25"), ("$2", "0"), ("$3", "0"), ("$4", "0"), ("$5", "0"), ("$6", "0"),
    ("$10", "1"), ("$11", "0.010"), ("$12", "0.002"), ("$13", "0"), ("$20", "0"), ("$21", "0"),
    ("$22", "0"), ("$23", "0"), ("$24", "25.000"), ("$25", "500.000"), ("$26", "250"),
    ("$27", "1.000"), ("$30", "255"), ("$31", "0"), ("$32", "1"),
    ("$100", "400.000"), ("$101", "400.000"), ("$102", "400.000"), ("$103", "888.890"),
    ("$110", "7200.000"), ("$111", "7200.000"), ("$112", "2400.000"), ("$113", "2700.000"),
    ("$120", "3000.000"), ("$121", "3000.000"), ("$122", "100.000"), ("$123", "3000.000"),
    ("$130", "320.000"), ("$131", "350.000"), ("$132", "330.000"), ("$133", "360.000"),
]

_PARENS = re.compile(r"\([^)]*\)")                 # "( )" comments
_JOG_WORD = re.compile(r"([XYZAF])\s*(-?\d*\.?\d+)", re.I)
_MOTION = re.compile(r"[XYZA]\s*-?\d")
_OUT_WORD = re.compile(r"([XYZBF])\s*(-?\d+(?:\.\d*)?)")   # the axis and feed words of a line written for the printer
# The job marker each LightBurn device sends at the start of a job (its Start GCode):
# "(lhp head=10W mode=rotary)". LightBurn drops ";" comments from Start GCode but sends "( )"
# ones, and only on Start (not Frame or jog).
_MARKER = re.compile(r"^\s*\(\s*lhp\b(.*)\)\s*$", re.I)
_MARKER_FIELD = re.compile(r"(\w+)\s*=\s*(.*?)\s*(?=\w+\s*=|$)")
# LightBurn's end of job, as it sends it ("M2") or as an End GCode might write it ("M02", "M2 ; end")
_JOB_END = re.compile(r"(?:^|\s)M0*2(?:\s|$)", re.I)
MODES = ("rotary", "flat", "surface")


# LightBurn's rotary diameter (dia= in the marker) may differ from the measured one by this much:
# 0.5 mm is 0.6 % of a 78 mm flask, about 1.5 mm over a full wrap.
DIA_TOLERANCE = 0.5


def job_marker(line):
    """{"head": "2W IR", "mode": "rotary", "dia": 78.0} from "(lhp head=2W IR mode=rotary dia=78)"
    (any field may be missing; dia is None unless it is a number), or None for any other line."""
    m = _MARKER.match(line)
    if not m:
        return None
    fields = dict((k.lower(), v) for k, v in _MARKER_FIELD.findall(m.group(1).strip()))
    mode = fields.get("mode")
    try:
        dia = float(fields["dia"]) if fields.get("dia") else None
    except ValueError:
        dia = None
    if dia is not None and not math.isfinite(dia):
        dia = None                                 # "dia=nan" would pass every comparison with the measured one
    return dict(head=fields.get("head") or None, mode=mode.lower() if mode else None, dia=dia)


# OctoPrint writes a line once the one before it has its "ok", and an M400 gets that when the head has
# arrived. So the second one going out proves the burn is over. The time estimate does not: it can be
# seconds early (a G0 counts as nothing), and then an opening door found nothing to stop.
_DRAINED = ["M400", "M400"]
_SETS_BEAM = re.compile(r"M0*[34](?![\d.])|S\s*[\d.]")
_ENDS_JOB = re.compile(r"M0*2(?![\d.])")            # M2, M02, "M5 M2": never M2002


def bare_code(line):
    """The line's G-code words in capitals, without "( )" and ";" comments."""
    return _PAREN.sub(" ", line.split(";", 1)[0]).strip().upper()


def device_name(module, mode):
    """The LightBurn device that sends this module and mode's marker."""
    return "Snapmaker %s %s via OctoPrint" % (module, mode)


def same_head(a, b):
    return "".join(a.split()).lower() == "".join(b.split()).lower()


# GRBL's real-time override commands: feed (0x90 to 0x94), rapid (0x95 to 0x97) and spindle, which
# is the laser's power (0x99 to 0x9D). LightBurn's override sliders send them.
OVERRIDE_FIRST, OVERRIDE_LAST = 0x90, 0x9D
OVERRIDES_IGNORED = ("Speed and power overrides are ignored: OctoBurn's bridge does not support them. The job keeps "
                     "the speed and power it was sent with")


class BridgeError(Exception):
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code
        self.message = message


class Reset(Exception):
    """The line was overtaken by a soft reset or a disconnect: drop it, reply nothing."""


_REAL_TIME = b"\x18?!~ \t\r\n" + bytes(bytearray(range(0x80, 0x100)))   # bytes that are no part of a line


class GrblSession(object):
    """GRBL protocol on one connection. receive() is called from the socket reader with raw
    bytes; real-time bytes act at once, lines go to a worker thread so a full queue (the backend
    blocks) never delays a "?" or a stop. write(text) sends to LightBurn.

    Nothing in receive() may wait for the printer. A soft reset (LightBurn's Stop) and a jog cancel
    stop at once there, and the head position is read again on the worker thread, before the next
    line is handled: the firmware answers nothing while an M3 or M5 waits for its planner (the
    first move's descent from the home height takes 30 s), and the position read then gives up only
    after 15 s. Read in receive(), that left LightBurn without the reset's banner and without an
    answer to any "?" for those 15 s, and its next job waiting unread (2026-12-22)."""

    MAX_LINE = 256
    _REREAD = object()                 # in place of a line: read the head position again (after a stop)

    def __init__(self, backend, write, logger=None):
        self.backend = backend
        self._write = write
        self.log = logger
        self.buf = b""
        self.lines = collections.deque()
        self.cond = threading.Condition()
        self.gen = 0
        self.alive = True
        self.overrides_said = False                # the "overrides are ignored" message, once per connection
        self.too_long = False                                  # inside a line already refused for its length
        self.refused = False                                   # a web browser: nothing it sent was used
        self.first = b""                                       # the first line so far, until it is known to be GRBL's
        self.worker = threading.Thread(target=self._work, name="lhp-grbl-lines")
        self.worker.daemon = True

    def write(self, text):
        try:
            self._write(text)
        except Exception:                                      # noqa: BLE001
            self.alive = False

    def start(self):
        self.write("\r\n" + BANNER + "\r\n")
        self.worker.start()

    def close(self):
        with self.cond:
            self.alive = False
            self.gen += 1
            self.lines.clear()
            self.cond.notify_all()
        if self.refused:
            return False                                       # a refused browser must not stop anything
        return self.backend.disconnect()

    # -- bytes in ------------------------------------------------------------

    def receive(self, data):
        for ch in bytearray(data):
            if self.refused:
                return
            if self.first is None:
                self._byte(ch)
                continue
            # The first line with anything on it says who this is. Until it is all there nothing in
            # it counts, a "!" or a 0x18 included; a lone one before it (LightBurn's Stop) does, and
            # so does a lone real-time byte above 0x7F (an override slider: it is told they are ignored).
            self.first += bytes(bytearray([ch]))
            if not self.first.strip(_REAL_TIME):
                self.first = b""
                self._byte(ch)
            elif _HTTP.match(self.first) or len(self.first) > self.MAX_LINE:
                with self.cond:
                    self.refused, self.alive = True, False
                    self.gen += 1
                    self.lines.clear()
                    self.buf = b""
                    self.cond.notify_all()
                if self.log:
                    self.log.warning("GRBL bridge: refused a connection that does not speak GRBL: %r", self.first[:60])
            elif ch == 0x0A:
                line, self.first = self.first, None
                for held in bytearray(line):
                    self._byte(held)

    def _byte(self, ch):
        """One byte of a connection known to speak GRBL."""
        if ch == 0x3F:                                     # "?"
            self.write(self.backend.status_report() + "\r\n")
        elif ch == 0x21:                                   # "!" feed hold
            self.backend.hold()
        elif ch == 0x7E:                                   # "~" cycle start / resume
            self.backend.resume()
        elif ch == 0x18:                                   # soft reset (LightBurn's Stop)
            with self.cond:
                self.gen += 1
                self.lines.clear()
                self.buf, self.too_long = b"", False
                self.cond.notify_all()
            if self.backend.reset(wait=False) is not False:    # stopped, laser off: now
                self._reread()                                 # where the head stopped: before the next line
            self.write("\r\n" + BANNER + "\r\n")
        elif ch == 0x85:                                   # jog cancel
            if self.backend.jog_cancel(wait=False):
                self._reread()
        elif ch >= 0x80:
            # GRBL's real-time overrides (LightBurn's speed and power override sliders): not
            # supported, and dropped, so a job keeps the speed and power it was sent with.
            # LightBurn is told so once per connection, the first time one arrives.
            if OVERRIDE_FIRST <= ch <= OVERRIDE_LAST and not self.overrides_said:
                self.overrides_said = True
                self.write("[MSG:%s]\r\n" % OVERRIDES_IGNORED)
        elif ch == 0x0D:
            pass
        elif ch == 0x0A:
            line, self.buf = self.buf, b""
            if self.too_long:
                self.too_long = False                      # the tail of a line already refused
                return
            with self.cond:
                self.lines.append((self.gen, line.decode("ascii", "replace")))
                self.cond.notify_all()
        else:
            if self.too_long:
                return
            self.buf += bytes(bytearray([ch]))
            if len(self.buf) > self.MAX_LINE:
                self.buf, self.too_long = b"", True
                with self.cond:
                    self.lines.append((self.gen, "\x00too long"))
                    self.cond.notify_all()

    # -- lines ---------------------------------------------------------------

    def _reread(self):
        """Have the worker read the head position again before it handles the next line, so that
        whatever LightBurn sends after a stop starts from where the head really is."""
        with self.cond:
            self.lines.append((self.gen, self._REREAD))
            self.cond.notify_all()

    def _work(self):
        while True:
            with self.cond:
                while self.alive and not self.lines:
                    self.cond.wait(0.5)
                if not self.alive:
                    return
                gen, line = self.lines.popleft()
                if gen != self.gen:
                    continue
            if line is self._REREAD:
                try:
                    self.backend.reread()
                except Exception:                              # noqa: BLE001
                    if self.log:
                        self.log.exception("GRBL bridge: reading the head position after a stop")
                continue
            try:
                reply = self.handle(line, gen)
            except Reset:
                continue
            with self.cond:
                if gen != self.gen:
                    continue                                   # a reset overtook it: no reply
            self.write(reply + "\r\n")

    def current(self, gen):
        return gen == self.gen and self.alive

    def handle(self, line, gen=None):
        s = line.strip()
        if s == "\x00too long":
            self.backend.fail("a line longer than %d characters" % self.MAX_LINE)
            return "error:%d" % ERR_LINE
        if not s:
            return "ok"
        u = s.upper()

        def current():
            return gen is None or self.current(gen)
        try:
            if u.startswith("$"):
                return self._dollar(s, u, current)
            self.backend.gcode(s, current)
            return "ok"
        except BridgeError as exception:
            if self.log:
                self.log.info("GRBL bridge refused %r: %s", s, exception.message)
            return "[MSG:%s]\r\nerror:%d" % (exception.message.replace("\r", " ").replace("\n", " "),
                                             exception.code)
        except Reset:
            raise
        except Exception as exception:                         # noqa: BLE001
            return self._crashed(s, exception)

    def _crashed(self, s, exception):
        """A line the bridge could not handle at all (a bug): the worker must outlive it, or every
        later line would get no reply, an M5 included, and LightBurn would wait for ever. Stop, laser
        off, hold an alarm (LightBurn's Stop clears it), and answer this line with an error. With no
        mode picked nothing of the bridge's is running, and nothing is stopped (Bridge.fail)."""
        message = "internal error on %r (%s: %s): stopped, laser off" % (s[:60], type(exception).__name__, exception)
        if self.log:
            self.log.exception("GRBL bridge: unexpected error handling %r", s)
        try:
            self.backend.fail(message)
        except Exception:                                      # noqa: BLE001
            if self.log:
                self.log.exception("GRBL bridge: could not raise the alarm after an unexpected error")
        return "[MSG:%s]\r\nerror:%d" % (message.replace("\r", " ").replace("\n", " "), ERR_UNSUPPORTED)

    def _dollar(self, s, u, current=lambda: True):
        if u == "$$":
            return "\r\n".join("%s=%s" % kv for kv in SETTINGS) + "\r\nok"
        if u == "$I":
            return "[VER:1.1h.20190825:OctoPrint-LaserHeightProbe]\r\n[OPT:VZ,15,128]\r\nok"
        if u == "$#":
            return ("[G54:0.000,0.000,0.000,0.000]\r\n[G92:0.000,0.000,0.000,0.000]\r\n"
                    "[TLO:0.000]\r\nok")
        if u == "$G":
            return "[GC:G0 G54 G17 G21 G90 G94 M5 M9 T0 F0 S0]\r\nok"
        if u == "$X":
            return "ok"
        if u == "$H":
            self.backend.home(current)
            return "ok"
        if u.startswith("$J="):
            self.backend.jog(s[3:], current)
            return "ok"
        return "error:%d" % ERR_SETTING


class Bridge(object):
    """The backend: LightBurn lines -> Snapmaker lines -> sender, with a bounded queue.

    sender: send(lines, counted, gen=None) hands lines to the printer; a counted line (tagged
    with the generation, so a stop can drop it if it is still queued) comes back through
    on_sent once it has gone out (the queue's lines), an uncounted one does not (M5 from hold,
    stop or the starvation guard); urgent(lines) jumps the queue (M410); position() -> machine
    (x, y, z, b) or None.
    context: None until OctoPrint picks a mode; then an object with mode ("flat"/"rotary"),
    reader(), emitter(), laser_armed() -> (bool, reason), jog_limits, to_lightburn(x, y, z, b).
    """

    # Whether lines wait here for a beam-off travel to end (_held). The wait is on the clock, so a
    # test rig whose clock stands still while its printer takes every line at once switches it off
    # (tests/conftest.py); the plugin never does.
    HOLD_TRAVEL = True

    def __init__(self, sender, clock=time.monotonic, logger=None, window=4, depth=24,
                 starve_s=0.3, low_water_s=0.6, pointer_switch=None, camera_trigger=None,
                 ok_s=1.0, start_lines=90, start_bytes=262144, travel_lead_s=0.5, tick_s=0.2,
                 hold_travel=None):
        self.sender = sender
        self.pointer_switch = pointer_switch                   # fn(on): the crosshair macro; ValueError = refused
        self.camera_trigger = camera_trigger                   # fn(variant): M240 (0) / M240 P1 (1); ValueError = refused
        self.locked = None                                     # why the plugin holds the machine (a close-up)
        self.clock = clock
        self.log = logger
        # The stop distance, fixed: at most `window` (4) lines wait inside OctoPrint and `depth` (24)
        # here, so LightBurn's Stop or a disarm has little to drop and the head stops within the few
        # short moves the firmware already holds (it has no emergency parser: M410 waits its turn).
        # starve_s / low_water_s: LightBurn quiet for 0.3 s after a burn with under 0.6 s of motion
        # left queued gets an M5, because the firmware leaves the beam at the last power when its
        # queue runs dry (the module notes). A burn that follows re-arms with "M3 S0".
        self.window, self.depth = window, depth
        self.starve_s, self.low_water_s = starve_s, low_water_s
        # A job's start (the module notes). Only while the beam is off (self.dark): what follows a G0
        # travel waits here until the travel has travel_lead_s left by the estimate, and meanwhile
        # LightBurn gets an ok every ok_s, each for one of its lines queued beyond `depth` (self.slack
        # is the extra room, in the printer's lines: a long line of LightBurn's is cut into several).
        # At most start_lines of LightBurn's lines each time the beam goes off (90: a minute and a
        # half; the longest start, from the home height, takes 35 s), and none once start_bytes
        # bytes are queued (about 6,000 lines).
        # tick_s: how often a held ok looks again when nothing wakes it.
        self.ok_s, self.start_lines, self.start_bytes = ok_s, start_lines, start_bytes
        self.travel_lead_s, self.tick_s = travel_lead_s, tick_s
        self.hold_travel = self.HOLD_TRAVEL if hold_travel is None else bool(hold_travel)
        self.dark = False                                      # an M5 has gone out and no burning line since
        self.slack = 0                                         # queue room beyond depth, given during a dark travel
        self.ok_at = 0.0                                       # when the last such ok was let through
        self.given = 0                                         # how many since the beam went off
        self.paid = 0                                          # lines the printer took since: two give one line back
        self.travel_until = 0.0                                # when the G0 travel written so far ends (estimate)
        self.at = [None, None, None, None]                     # machine X, Y, Z, B after the last line queued
        self.feed = None                                       # the last F written (mm/min)
        self.cond = threading.Condition(threading.RLock())
        self.context = None
        self.reader = self.emitter = None
        self.queue = collections.deque()                       # (line, lb_pos or None, seconds, kind)
        self.inflight = collections.deque()                    # what went to the sender, in order
        self.paused = False
        self.gen = 0
        self.pointer_lit = False                                # the Fire button holds the spot pointer on
        self.taken = 0                                         # moves accepted, ever
        self.beam = False                                      # an M3 went to the printer and no M5 since
        self.rearm = False                                     # a pause cut a burn short: M3 S0 before the rest of it
        self.burning = False                                   # a real burn (not the pointer's) is queued or moving
        self.pos = (0.0, 0.0, 0.0, 0.0)                         # LightBurn X, Y, Z, A of the last sent move
        self.busy_until = 0.0
        self.last_input = 0.0
        self.jogging = False
        self.error = None
        self.job_armed = False
        self.job = None                                        # this job's marker: dict(head, mode)
        self.frame_session = None                              # the moves of the stream in progress
        self.last_frame = None                                 # the last stream that burned nothing
        self.pointer = None                                    # dict(kind, s_max | dx, dy, until)
        self.machine_z = None                                  # where the head is, from M114 at a stop
        self.burn_watch = None                                 # fn(mv, start, context): each burn move (Recent burns)
        self.stop_watch = None                                 # fn(): a stop that cut moves short (the last burn's record)
        self.rehearse_watch = None                             # the same for a dry run: each move that WOULD burn
        self.air = False                                       # an M8 went to the printer and no M9 since

    # -- context -------------------------------------------------------------

    # -- the pointer: where the beam would land, without burning ----------------

    def set_pointer(self, pointer):
        """pointer: None (off), dict(kind="spot", s_max=S) for a laser whose beam is the pointer
        (burns are capped at s_max and need no arm), or dict(kind="cross", dx, dy) for a module
        with a crosshair (beam held off, crosshair on, head shifted by -dx, -dy so the cross
        lands where the beam would; dx, dy = crosshair - beam). until: a clock() deadline."""
        with self.cond:
            self._pointer_off_locked()
            if pointer is None or self.context is None:
                return
            self.pointer = dict(pointer)
            if pointer["kind"] == "cross":
                self.sender.send(["M2002 T3 P1"], False)
                if self.emitter is not None:
                    self.emitter.shift(-pointer["dx"], -pointer["dy"])

    def _pointer_off_locked(self):
        old, self.pointer = self.pointer, None
        self._pointer_dark_locked()
        if old and old["kind"] == "cross":
            self.sender.send(["M2002 T3 P0"], False)
            if self.emitter is not None:
                self.emitter.shift(old["dx"], old["dy"])

    def _pointer_dark_locked(self):
        """The Fire button's beam off now, whatever the button is doing: an M5, and a press still
        waiting in the queue must not light it again."""
        if self.pointer_lit:
            self.pointer_lit = False
            self.queue = collections.deque(q for q in self.queue if q[3] != "pointer")
            self._m5_now_locked()

    def _m5_now_locked(self):
        """An M5 straight to the sender, past whatever waits in the queue."""
        self.sender.send(["M5"], False)
        self.beam = False

    def pointer_state(self):
        with self.cond:
            self._pointer_expired_locked()
            return dict(self.pointer) if self.pointer else None

    def _pointer_expired_locked(self):
        if self.pointer and self.pointer.get("until") is not None and self.clock() > self.pointer["until"]:
            self._pointer_off_locked()
        return self.pointer

    def set_context(self, context):
        """A new mode/measurement (or None to disarm). Anything moving is stopped first."""
        with self.cond:
            self._pointer_off_locked()
            if self.context is not None:
                if self.queue or self.inflight or self.paused or self.jogging or self.burning:
                    self._stop_locked()                # something is still being sent: stop it
                else:
                    # nothing left to send: no quickstop. The job's last moves (LightBurn's finish
                    # move) may still be running past the time estimate, and M410 would abort them
                    # and lose the position (2026-11-21, a slope job's finish move). M5 queues
                    # behind them.
                    self._soft_stop_locked()
            self.context = context
            self.reader = context.reader() if context else None
            self.emitter = context.emitter() if context else None
            self.error = None
            self.gen += 1
            self.cond.notify_all()
        self._resync()

    def set_hop(self, on):
        """Flat mode's lift on long travels (FlatEmitter.hop), switched on or off for the moves that
        follow, without setting the mode again: the arm, the focus and the last position all stay.
        Only between jobs, so that no job is travelled two ways: refused (BridgeError) while
        anything is queued, moving, held or locked, while an alarm is latched, and while a job's
        marker is open. Returns whether a flat mode took it (no mode, rotary and surface: nothing
        here to change)."""
        with self.cond:
            if self.error:
                raise BridgeError(ERR_LOCKED, "the bridge holds an alarm: clear it first (Stop in LightBurn, a "
                                              "reconnect, or set the mode again), then change the lift on long moves")
            if self.locked:
                raise BridgeError(ERR_LOCKED, "OctoBurn is %s: change the lift on long moves when it has finished"
                                  % self.locked)
            if self.job is not None or self.state() != "Idle":
                raise BridgeError(ERR_LOCKED, "LightBurn is running a job or a jog: change the lift on long moves "
                                              "when it is idle")
            c = self.context
            if c is None or c.mode != "flat":
                return False
            c.set_hop(on)
            self.emitter.hop = c.hop
            return True

    def _need_context(self, line=""):
        if self.context is None:
            raise BridgeError(ERR_LOCKED, "pick rotary or flat in OctoPrint first (OctoBurn tab, "
                                          "Burn)")

    # -- LightBurn side ------------------------------------------------------

    def status_report(self):
        with self.cond:
            state = self.state()
            x, y, z, a = self.pos
        return "<%s|MPos:%.3f,%.3f,%.3f,%.3f|FS:0,0>" % (state, x, y, z, a)

    def state(self):
        if self.error:
            return "Alarm"
        if self.locked:
            return "Run"
        if self.paused:
            return "Hold:0"
        if self.queue or self.inflight or self.clock() < self.busy_until:
            return "Jog" if self.jogging else "Run"
        return "Idle"

    def at_rest(self):
        """Nothing running, paused or waiting: a connection may be closed without ending a job."""
        with self.cond:
            return self.state() in ("Idle", "Alarm") and not self.burning

    def lock_out(self, reason):
        """The plugin moves the head itself (a close-up): refuse LightBurn's motion until released."""
        with self.cond:
            self._pointer_dark_locked()                        # never carry a lit beam along
            self.locked = reason

    def lock_release(self):
        """The plugin has finished moving the head. It is not where the bridge last sent it, so the
        last point is forgotten and the position read again BEFORE LightBurn is let back in: its
        next move then starts with the preamble and goes up, across and down, instead of one
        straight line from wherever the head was left down to the work."""
        try:
            self.resync()
        finally:
            with self.cond:
                self.locked = None

    def _refuse_if_locked(self):
        if self.locked:
            raise BridgeError(ERR_LOCKED, "the OctoPrint plugin is %s: wait for it to finish" % self.locked)

    def gcode(self, line, still_current=lambda: True):
        bare = line.split(";", 1)[0].strip()
        camera = _CAMERA.match(bare)
        if self.locked and (camera or _MOTION.search(bare.upper())):
            self._refuse_if_locked()
        if camera:
            variant = int(camera.group(1) or 0)
            if variant not in (0, 1):
                raise BridgeError(ERR_UNSUPPORTED, "M240 P%d: the plugin's camera macros are M240 (overview) "
                                                   "and M240 P1 (close-up again)" % variant)
            self._camera_macro(variant)
            return
        cross = _CROSSHAIR.match(line.split(";", 1)[0].strip())
        if cross:                                              # outside the lock: the switch takes it
            if self.pointer_switch is None:
                raise BridgeError(ERR_UNSUPPORTED, "the crosshair is switched by the OctoPrint plugin, "
                                                   "which is not connected to this bridge")
            try:
                self.pointer_switch(cross.group(1) == "1")
            except ValueError as exception:
                raise BridgeError(ERR_LOCKED, str(exception))
            return
        with self.cond:
            self._still_current(still_current)                 # a Stop overtook it on the way here
            self.last_input = self.clock()
            marker = job_marker(line)
            if marker is not None:
                self.job = marker
                self.job_armed = False                         # a new job: its first burn checks the arm
                why = self._head_mismatch() if self.context is not None and not self.error else None
                if why:
                    self._alarm(why)
                    raise BridgeError(ERR_LOCKED, why)
                return
            if _ENDS_JOB.search(bare_code(line)):
                self.job = None                                # LightBurn's end of job
                self.job_armed = False
            if self.context is None:
                if _MOTION.search(line.split(";", 1)[0].upper()):
                    self._need_context()
                return                                         # no motion: harmless, accept
            if self.error:
                raise BridgeError(ERR_LOCKED, "alarm: %s. Press Stop in LightBurn to clear it" % self.error)
            gen = self.gen
            try:
                self._gcode_locked(line)
            except (BridgeError, TranslateError) as exception:
                message = exception.message if isinstance(exception, BridgeError) else str(exception)
                code = exception.code if isinstance(exception, BridgeError) else ERR_UNSUPPORTED
                self._alarm(message)
                raise BridgeError(code, message)
            except Exception as exception:                     # noqa: BLE001 - a bug, or a line nobody foresaw
                # The same as a refusal: carrying on after half a line would burn from a wrong state
                if self.log:
                    self.log.exception("GRBL bridge: could not handle %r", line)
                message = "could not handle %r (%s: %s)" % (line[:60], type(exception).__name__, exception)
                self._alarm(message)
                raise BridgeError(ERR_UNSUPPORTED, message)
            self._wait_room(gen, still_current)

    STARVED_S = 4.0            # no line for this long and nothing waiting: LightBurn is not coming back soon
    # A marked job at rest for longer than this has its arm checked again (a job streams without gaps:
    # in 33.7 hours of serial logs with motion streaming the longest silence was 2.1 s). A job whose
    # arm has not run out carries on whatever the gap.
    JOB_HOLD_GAP_S = 10.0
    # A stream counts as a Frame (for "focus after a Frame" and the tab's last-frame box) when it had
    # at least 3 moves, burned nothing and enclosed more than 1 mm2 (_close_stream): a jog is not one.
    FRAME_GAP_S = 2.5          # a pause this long between moves ends a stream (a frame or a job)

    def _track(self, mv, burns):
        """Group LightBurn's moves into streams: a stream that burned nothing (LightBurn's Frame, or a
        dry run) leaves its outline in last_frame, for focusing there before the job."""
        now = self.clock()
        s = self.frame_session
        if s is None or now - s["last"] > self.FRAME_GAP_S:
            self._close_stream()
            s = self.frame_session = dict(x0=mv["u"], y0=mv["v"], x1=mv["u"], y1=mv["v"], n=0, burn=False,
                                          last=now)
        s["x0"], s["x1"] = min(s["x0"], mv["u"]), max(s["x1"], mv["u"])
        s["y0"], s["y1"] = min(s["y0"], mv["v"]), max(s["y1"], mv["v"])
        s["n"] += 1
        s["burn"] = s["burn"] or burns
        s["last"] = now

    def _close_stream(self):
        s, self.frame_session = self.frame_session, None
        if s and s["n"] >= 3 and not s["burn"] and (s["x1"] - s["x0"]) * (s["y1"] - s["y0"]) > 1.0:
            self.last_frame = dict(bounds=[round(s["x0"], 2), round(s["y0"], 2), round(s["x1"], 2), round(s["y1"], 2)],
                                   time=time.time(), mode=getattr(self.context, "mode", None))

    def frame(self):
        """The last frame's outline (LightBurn mm) and when, or None. A stream still going is not one."""
        with self.cond:
            s = self.frame_session
            if s is not None and self.clock() - s["last"] > self.FRAME_GAP_S:
                self._close_stream()
            return self.last_frame

    def _gcode_locked(self, line):
        was_on = self.reader.laser_on
        was_air = self.reader.air
        start = (self.reader.u, self.reader.v)
        mv = self.reader.feed_line(line)
        if was_on and not self.reader.laser_on:
            self._enqueue(["M5"], None, 0.0, "off")             # LightBurn's own M5
            if self.burning:
                self._enqueue(_DRAINED, None, 0.0, "off")
            self.pointer_lit = False
            self.emitter.laser_off()
        if self.reader.air != was_air:
            self._air_locked(self.reader.air)
        pointer = self._pointer_expired_locked()
        armed = self.context.laser_armed()[0]
        if mv is not None:
            self._track(mv, bool(mv["fire"] and mv["power"] > 0 and armed
                                 and not getattr(self.context, "dry_run", False)))
        if mv is None:
            # LightBurn's Fire button: the laser on with a power and no motion. 2.1.04 sends
            # "M3 S40", "G1 F1000"; another build (recorded 2026-11-30) sends "M3", then
            # "G1 F100 S10.2", and on release "S0", "G0", "M5". So a line with M3/M4 or an S word
            # sets the beam. Only the spot pointer answers it, capped; anything else leaves the
            # beam off.
            # A dry run fires nothing, and nothing lights while the plugin moves the head itself.
            if not _SETS_BEAM.search(bare_code(line)) or not self.reader.laser_on:
                return
            if self.reader.power <= 0:
                if self.pointer_lit:
                    self._enqueue(["M5"], None, 0.0, "off")     # the button was released (S0)
                    self.pointer_lit = False
            elif (pointer and pointer["kind"] == "spot" and not armed and not self.paused and not self.locked
                    and not getattr(self.context, "dry_run", False)):
                self._enqueue(["M3 S%d" % int(min(self.reader.power, pointer["s_max"]))], None, 0.0, "pointer")
                self.pointer_lit = True
            return
        if mv["fire"] and pointer and not armed and not getattr(self.context, "dry_run", False):
            if pointer["kind"] == "spot":
                mv = dict(mv, power=min(mv["power"], pointer["s_max"]))
            else:
                mv = dict(mv, fire=False, power=0.0)           # the crosshair shows it instead
            lines = self._start_lines() + self.emitter.emit(mv)
            self.jogging = False
            self._enqueue_move(lines, mv)
            return
        rehearse = None
        if mv["fire"] and getattr(self.context, "dry_run", False):
            if self.context.mode == "rotary":
                self.emitter.check_burn(self.emitter.machine(mv)[0])
            elif getattr(self.emitter, "dry_run", False):
                rehearse = mv                                  # surface: checked, refused and timed as a burn, written at S0
            if self.rehearse_watch is not None and mv["power"] > 0:
                try:
                    self.rehearse_watch(mv, start, self.context)   # what would have burned, for the job queue's check
                except Exception:                              # noqa: BLE001 - a watcher never stops a rehearsal
                    if self.log:
                        self.log.exception("GRBL bridge: rehearsal watcher")
            mv = dict(mv, fire=False, power=0.0)               # same path and timing, beam off
        if mv["fire"]:
            if self.state() == "Idle" and (self.job is None
                                           or self.clock() - self.busy_until > self.JOB_HOLD_GAP_S):
                # a new job: check the arm again. A job that named itself (its Start GCode marker)
                # is one job until its M2: its queue running dry for a moment does not end it, but
                # a long silence does (the M2 may never have come)
                self.job_armed = False
            if self.context.laser_until is None:
                # disarmed since (the door opened, Disarm, the link guard): the hold is for a
                # timer that runs out mid-job, never for a disarm (2026-12-02: a job started 11
                # minutes after the door disarmed the laser burned for 29 s before this noticed)
                self.job_armed = False
            if not self.job_armed:
                ok, why = self.context.laser_armed()
                if ok:
                    why = self._head_mismatch(need=True)
                if why:
                    raise BridgeError(ERR_LOCKED, why)
                self.job_armed = True                          # held for the rest of this job
            self.burning = True
        lines = self._start_lines() + self.emitter.emit(rehearse or mv)
        self._watch_burn(mv, start)
        self.jogging = False
        self._enqueue_move(lines, mv)

    def _air_locked(self, on):
        """Air assist on (M8) or off (M9), LightBurn's per-layer setting. The firmware runs the
        pump on the 20W and 40W only (M7-M9.cpp) and ignores it on the others. M8 and M9 wait for
        the planner, and the PWM stays at the last block's power while it drains (LightBurn sends
        M9 straight after the last burn, before its M5), so the beam goes off first."""
        lines = []
        if self.emitter is not None and self.emitter.armed:
            lines.append("M5")
            self.emitter.laser_off()                           # the next burn re-arms with M3 S0
        lines.append("M8" if on else "M9")
        if lines[0] == "M5" and self.burning:
            lines += _DRAINED                                  # this M5 may be the burn's last
        self._enqueue(lines, None, 0.0, "air")

    def _air_off_now_locked(self):
        """A stop, a disarm or a disconnect: the pump off behind the M5 (the firmware's own
        quickstop also stops it)."""
        if self.air:
            self.sender.send(["M9"], False)
            self.air = False

    def _head_mismatch(self, need=False):
        """Why this job may not run on the module and mode OctoPrint picked, or None. need: a
        burn, which must come from a device that says which laser and mode it is for."""
        module = getattr(self.context, "module", None)
        if module is None:
            return None
        mode = self.context.mode
        # surface mode takes a flat job (LightBurn's side is the same: X, Y on the bed), from the
        # flat device or from one whose marker says mode=surface
        device = "flat" if mode == "surface" else mode
        job = self.job or {}
        if need and self.job is None:
            # no marker at all: said in the order a user meets it. LightBurn's Frame with its Fire
            # button latched, or with a frame power above 0 % (it then shows no latch at all: the
            # owner's, 2026-12-22), sends powered moves with no Start GCode (seen 2026-12-07), which
            # is far more often the cause than a device without the marker
            return ("a burn move arrived outside a job (no Start GCode marker). If you pressed Frame, LightBurn "
                    "is framing with the laser on: set its frame (Fire) power to 0 %% or switch its Fire button "
                    "off, and frame again. Otherwise send the job from the LightBurn device \"%s\""
                    % device_name(module, device))
        if need and (not job.get("head") or not job.get("mode")):
            return ("this job does not say which laser and mode it is for: send it from the LightBurn "
                    "device \"%s\"" % device_name(module, device))
        if job.get("head") and not same_head(job["head"], module):
            return ("this job is for the %s but OctoPrint has the %s selected: fit the %s and pick it "
                    "in OctoPrint, or switch the LightBurn device" % (job["head"], module, job["head"]))
        if job.get("mode") and job["mode"] != mode and not (mode == "surface" and job["mode"] == "flat"):
            return ("this job is for %s but OctoPrint has %s picked: pick %s in OctoPrint, or use the "
                    "LightBurn device \"%s\"" % (job["mode"], mode, job["mode"], device_name(module, device)))
        measured = getattr(self.context, "diameter", None)
        if mode == "rotary" and measured:
            if job.get("dia") is None:
                if need:
                    return ("this job does not say LightBurn's rotary diameter: add dia=%.1f to the Start "
                            "GCode of the LightBurn device \"%s\", and set its rotary diameter to %.1f"
                            % (measured, device_name(module, mode), measured))
            elif abs(job["dia"] - measured) > DIA_TOLERANCE:
                return ("LightBurn's rotary diameter is %g but the object measures %.1f mm: set the "
                        "rotary diameter in LightBurn and dia= in the Start GCode of \"%s\" to %.1f"
                        % (job["dia"], measured, device_name(module, mode), measured))
        return None

    def _start_lines(self):
        """The preamble (G53, G90, G21, M211 S1, M5) before the first motion after a connect, a
        mode change or a stop; the emitter then goes up before it goes across."""
        if self.emitter.prev is not None:
            return []
        self.emitter.start_z = self.machine_z
        self.emitter.laser_off()                               # the preamble's M5: a burn after it re-arms (M3 S0)
        self.dark = True                                       # nothing queued here burns before that M5
        self.ok_at, self.given = self.clock(), 0
        return self.emitter.preamble()

    def fault(self, message, resync=True, wait=True):
        """Stop and hold an alarm from outside the stream (the link guard): LightBurn's next line
        gets an error and its job ends; a reset (LightBurn's Stop, or disarming in OctoPrint) clears it.
        resync=False: nothing will follow (OctoPrint is shutting down), so the position is not read.
        wait=False: the position is read on another thread, for a caller that must not wait for a
        printer which may not answer (the link guard, whose power-cut timer runs on the same thread)."""
        with self.cond:
            self._pointer_off_locked()
            self._alarm(message)
            self.cond.notify_all()
        if not resync:
            return
        if wait:
            self._resync()
        else:
            threading.Thread(target=self._resync, name="grbl-bridge-resync", daemon=True).start()

    def disarmed(self, message, wait=True):
        """The laser was disarmed in OctoPrint, or the door opened (wait=False: the caller is the serial
        reader's thread, which cannot wait for the position report it would itself deliver). In the middle of a job that is a fault: a quiet reset
        would forget M4 and G91 while LightBurn streams on, and the rest of the job would be accepted
        and run as beam-off travel. A job is in progress while its marker is open (until its M2), or
        while lines other than a jog are queued, being sent or still running. Returns whether a job
        was ended; if not, nothing was touched (the caller resets a bridge that is merely busy)."""
        with self.cond:
            self.job_armed = False                             # whatever comes next asks for the arm
            moving = self.queue or self.inflight or self.clock() < self.busy_until
            if self.burning and not moving and not self.paused and not self.beam:
                self.burning = False                           # the burn is over (pump() says so too, when it next runs)
            if self.error or not (self.job is not None or self.burning or (moving and not self.jogging)):
                return False
            self._pointer_off_locked()
            self._alarm(message)
            self.cond.notify_all()
        if wait:
            self._resync()
        else:
            threading.Thread(target=self._resync, name="grbl-bridge-resync", daemon=True).start()
        return True

    def fail(self, message):
        """A line that broke the bridge somewhere gcode() does not cover: stop and hold an alarm."""
        with self.cond:
            if self.context is not None and not self.error:    # no mode picked: nothing of ours is running
                self._pointer_off_locked()
                self._alarm(message)

    def door_opened(self, message):
        """The enclosure door opened, whether or not the laser was still armed. A burn in progress is
        stopped and held in alarm, what is queued and what the printer has planned with it: refusing
        the next burn line would let all of that burn first. True when it stopped one. This is the
        narrow rule (a real burn queued, moving or not yet proven over: self.burning); an armed laser
        gets the wider one as well (disarmed: any job in progress). The caller reads the position
        again (resync), away from the serial thread."""
        with self.cond:
            self.job_armed = False                             # whatever comes next asks for the arm
            if not self.burning or self.error:
                return False
            self._pointer_off_locked()
            self._alarm(message)
            self.cond.notify_all()
            return True

    def _alarm(self, message):
        """A refusal in the middle of a stream: whatever follows would be drawn from a position
        LightBurn did not mean, so stop, laser off, and refuse everything until a reset."""
        self._stop_locked(cut=True)                            # whatever LightBurn sends next is refused: not finished
        self.error = message
        if self.log:
            self.log.warning("GRBL bridge alarm: %s", message)

    def _still_current(self, still_current):
        """A line whose session was reset or closed after it was taken off its queue must not be
        acted on: the stop it lost to has already run, and whatever it queued now would move the head
        after that stop (or land in the session that replaced it). Checked under the lock the stop
        takes, so the line is either queued before the stop (and dropped by it) or never queued."""
        if not still_current():
            raise Reset()

    def jog(self, text, still_current=lambda: True):
        with self.cond:
            self._still_current(still_current)
            self._refuse_if_locked()
            self.last_input = self.clock()
            self._need_context()
            if self.error:
                raise BridgeError(ERR_LOCKED, "alarm: %s. Press Stop in LightBurn to clear it" % self.error)
            gen = self.gen
            body = text.upper()
            relative = "G91" in body
            words = dict((k.upper(), float(v)) for k, v in _JOG_WORD.findall(body.replace("G91", "")
                                                                             .replace("G90", "")
                                                                             .replace("G21", "")))
            if words.get("Z", 0.0) != 0.0:
                raise BridgeError(ERR_UNSUPPORTED, "Z is set by the probe measurement, not jogged")
            feed = words.get("F")
            if not feed:
                raise BridgeError(ERR_UNSUPPORTED, "a jog needs F")
            if not (feed > 0 and math.isfinite(feed)):
                raise BridgeError(ERR_UNSUPPORTED, "a jog's F must be above 0")
            u0, v0 = self._target()
            mv = self.context.jog_move(u0, v0, words, relative, feed)
            try:
                lines = self._start_lines() + self.emitter.emit(mv)
            except TranslateError as exception:
                raise BridgeError(ERR_TRAVEL, str(exception))
            self.reader.u, self.reader.v = mv["u"], mv["v"]   # the next move starts here
            self.jogging = True
            self._enqueue_move(lines, mv)
            self._wait_room(gen, still_current)

    def _target(self):
        """The LightBurn (u, v) the next move starts from."""
        if self.reader is not None and self.reader.u is not None and self.reader.v is not None:
            return self.reader.u, self.reader.v
        return self.context.lb_uv(self.pos)

    def hold(self):
        with self.cond:
            if self.paused:
                return
            self.paused = True
            rearm = self.beam                                  # a burn's; the pointer's M5 below clears it
            self._pointer_dark_locked()
            if self.context is not None:
                # Always an M5, once the planner drains: the job's own may be waiting in the queue
                # behind burns that will not go out now, and the firmware holds the last power until
                # one comes. The burn lines still queued need the laser on again: see resume.
                self.rearm = rearm
                self._m5_now_locked()
            self.cond.notify_all()

    def resume(self):
        with self.cond:
            if self.paused and self.rearm:
                self.queue.appendleft(("M3 S0", None, 0.0, "rearm"))
            self.paused = self.rearm = False
            self.cond.notify_all()

    def _stop_locked(self, cut=False):
        """Drop everything not yet written to the printer (the glue's sending hook drops lines
        of an old generation that are still in OctoPrint's queue), quickstop, laser off.
        cut: the stream was cut short whatever was queued (an alarm), for the stop watcher."""
        cut = cut or bool(self.queue or self.inflight) or self.clock() < self.busy_until
        self.gen += 1
        self.queue.clear()
        self.inflight.clear()
        self.paused = self.rearm = self.burning = False
        self.jogging = False
        self.job_armed = False
        self.job = None
        self.pointer_lit = False                               # the M5 below puts the Fire button's spot out
        self.busy_until = 0.0
        self._forget_motion()
        self.sender.urgent(["M410"])
        self._m5_now_locked()
        self._air_off_now_locked()
        if self.reader is not None:
            self.reader.reset()
        if self.emitter is not None:
            self.emitter.laser_off()
            self.emitter.prev = None                           # next motion: preamble, then up
        if cut and self.stop_watch is not None:
            try:
                self.stop_watch()                              # told only; a watcher failure never gets in a stop's way
            except Exception:                                  # noqa: BLE001
                if self.log:
                    self.log.exception("GRBL bridge: stop watcher")
        self.cond.notify_all()

    def _soft_stop_locked(self):
        """Beam off behind whatever the printer is still doing; nothing aborted."""
        self.gen += 1
        self.job_armed = self.burning = False
        self.job = None
        self.pointer_lit = False
        self.busy_until = 0.0
        self._forget_motion()
        self._m5_now_locked()
        self._air_off_now_locked()
        if self.reader is not None:
            self.reader.reset()
        if self.emitter is not None:
            self.emitter.laser_off()
            self.emitter.prev = None
        self.cond.notify_all()

    def _forget_motion(self):
        """After a stop: no travel is waited for, no extra queue room is left, and the head is not
        where the queued lines would have taken it (the position is read again afterwards)."""
        self.dark = False
        self.slack = self.paid = self.given = 0
        self.travel_until = 0.0
        self.at = [None, None, None, None]

    def reset(self, wait=True):
        """LightBurn's Stop (0x18), or a disconnect. Also clears an alarm and the pointer.
        wait=False: the stop only, for a caller that must not wait for the printer (the socket
        reader). The head position is then not known (the next move would start from the safe
        height) until that caller has reread() called, before LightBurn's next line is handled."""
        with self.cond:
            self._pointer_off_locked()
            if self.context is None and not self.error and not self.queue and not self.inflight:
                self.gen += 1                                  # no mode picked: what the printer does is not ours
                return False                                   # (and its position is not asked for either)
            self._stop_locked()
            self.error = None
            if not wait:
                self.machine_z = None
        if wait:
            self._resync()

    def jog_cancel(self, wait=True):
        """Stop a jog. Returns whether there was one. wait=False: as for reset()."""
        with self.cond:
            if not self.jogging:
                return False
            self._stop_locked()
            if not wait:
                self.machine_z = None
        if wait:
            self._resync()
        return True

    def reread(self):
        """Read where the head is, after a reset() or jog_cancel() that did not wait for it."""
        self._resync()

    def home(self, still_current=lambda: True):
        with self.cond:
            self._still_current(still_current)
            self._refuse_if_locked()
            self._need_context()
            # LightBurn's Home button ($H) homes all three axes; 30 s is the bridge's guess of how long
            # that takes, for the Run state it shows LightBurn meanwhile
            self._enqueue(["G28 X Y Z"], None, 30.0, "home")
            self.at = [None, None, None, None]
            if self.emitter is not None:
                self.emitter.prev = None
            if self.reader is not None:
                self.reader.u = self.reader.v = None

    def disconnect(self):
        """LightBurn's connection has ended: stop, laser off, and the arm is withdrawn. The arm was
        given for the job about to be sent on that connection; whatever connects next must not find
        the laser already armed (it used to stay armed for the rest of its time, up to hours).
        Returns whether an arm was withdrawn."""
        with self.cond:
            armed = self.context is not None and self.context.laser_until is not None
            if armed:
                self.context.laser_until = None
        self.reset()
        return armed

    def _camera_macro(self, variant=0):
        """LightBurn's camera macro (M240): the plugin moves the head to the photo spot and asks
        the touchscreen for the 10W's photo. Outside the lock (it takes seconds); only on an idle
        bridge, since the plugin moves the head itself. Then the head position is read again."""
        if self.camera_trigger is None:
            raise BridgeError(ERR_UNSUPPORTED, "the head camera is run by the OctoPrint plugin, "
                                               "which is not connected to this bridge")
        with self.cond:
            if self.state() != "Idle":
                raise BridgeError(ERR_LOCKED, "the head photo needs an idle machine: wait for the "
                                              "job or jog to finish")
        try:
            self.camera_trigger(variant)
        except ValueError as exception:
            raise BridgeError(ERR_LOCKED, str(exception))
        finally:
            self.resync()

    def resync(self):
        """The head moved outside the bridge (a head photo, a close-up, a red-dot reading): forget
        the last point sent, so the next move starts again with the preamble (M5 first, then up
        before across, with only the target checked against the obstacles), and read where it is."""
        with self.cond:
            if self.emitter is not None:
                self.emitter.forget()
        self._resync()

    def _resync(self):
        taken = self.taken
        try:
            where = self.sender.position()
        except Exception:                                      # noqa: BLE001
            where = None
        with self.cond:
            self.machine_z = where[2] if where is not None else None
            if self.taken != taken:
                return                                         # moves taken meanwhile start from where they know
            if not (self.queue or self.inflight):              # nothing queued from an older position
                self.at = (list(where[:4]) + [None] * 4)[:4] if where is not None else [None, None, None, None]
            if where is not None and self.context is not None:
                if self.pointer and self.pointer["kind"] == "cross":
                    # the head sits -dx, -dy off so the cross is where LightBurn put the beam
                    where = (where[0] + self.pointer["dx"], where[1] + self.pointer["dy"]) + tuple(where[2:])
                self.pos = self.context.to_lightburn(*where)
                if self.reader is not None:
                    self.reader.u, self.reader.v = self.context.lb_uv(self.pos)

    # -- queue ---------------------------------------------------------------

    def _travel_s(self, line):
        """How long the printer takes over a G0 or G1 line at its feed, in seconds, from where the
        line before left the head; and the head is then where this line ends. Never more than the
        move really takes (no acceleration, and the firmware may cap the feed), and 0 for whatever
        is not known: an axis whose position has not been read, a line with no feed yet. The lines
        are the emitters' own: absolute machine coordinates."""
        words = dict((k, float(v)) for k, v in _OUT_WORD.findall(line.split(";", 1)[0][2:].upper()))
        if "F" in words:
            self.feed = words["F"]
        moved = []
        for n, axis in enumerate("XYZB"):
            if axis in words:
                moved.append(None if self.at[n] is None else abs(words[axis] - self.at[n]))
                self.at[n] = words[axis]
            else:
                moved.append(0.0)
        if not self.feed or self.feed <= 0:
            return 0.0
        mm = math.sqrt(sum(d * d for d in moved[:3] if d is not None))
        if mm < 1e-6:
            mm = moved[3] or 0.0                               # the rotary alone: F is degrees a minute
        return min(60.0 * mm / self.feed, 120.0)

    def _enqueue_move(self, lines, mv):
        """One move's lines into the queue. A G1 takes its share of the time LightBurn means the
        move to take; a G0 (the emitters' travels: the first approach, a hop, LightBurn's own G0)
        the time worked out from its length and feed, so the bridge says Run while the head
        travels. kind: "travel" a G0, "burn" a G1 with the beam on, "off" an M5."""
        self.taken += 1
        g1 = [l for l in lines if l.startswith("G1")]
        sec = ((mv.get("minutes") or 0.0) * 60.0) / max(1, len(g1))
        burns = bool(mv.get("fire")) and (mv.get("power") or 0.0) > 0
        for line in lines:
            g0, moving = line.startswith("G0"), line.startswith("G1") or line.startswith("G0")
            took = self._travel_s(line) if moving else 0.0
            if g0:
                kind = "travel"
            elif line.split(";", 1)[0].strip() == "M5":
                kind = "off"
            elif burns and moving:
                kind = "burn"
            else:
                kind = "jog" if self.jogging else "move"
            self.queue.append((line, (mv["u"], mv["v"]) if moving else None,
                               took if g0 else sec if moving else 0.0, kind))
        self.cond.notify_all()

    def _enqueue(self, lines, lb, sec, kind):
        for line in lines:
            self.queue.append((line, lb, sec, kind))
        self.cond.notify_all()

    def _wait_room(self, gen, still_current):
        """Hold this line's ok while the queue is over its depth (LightBurn sends no more than its
        window without one). During a travel with the beam off an ok is let through every ok_s
        all the same (_start_ok)."""
        while len(self.queue) > self.depth + self.slack:
            if gen != self.gen or not still_current():
                raise Reset()
            if self.pump() or self._start_ok():                # the pump thread does this too
                continue
            wait = self.tick_s
            if self.dark:
                wait = min(wait, max(0.001, self.ok_s - (self.clock() - self.ok_at)))
            self.cond.wait(wait)
        if gen != self.gen:
            raise Reset()

    def _start_ok(self):
        """Room for one more of LightBurn's lines beyond the depth, at most every ok_s and only
        while the beam is off: from an M5 written to the printer until the first burning line is
        (a job's first descent and the travel to its start, with "M3 S0" waiting behind them).
        Nothing queued then is burning, and a stop drops all of it. Bounded: start_lines of
        LightBurn's lines since the beam went off, and start_bytes bytes in the queue."""
        if not self.dark or self.paused:
            return False
        now = self.clock()
        if now - self.ok_at < self.ok_s:
            return False
        if self.given >= self.start_lines or sum(len(q[0]) for q in self.queue) > self.start_bytes:
            return False
        self.given += 1
        self.ok_at = now
        self.slack = len(self.queue) - self.depth
        return True

    def _held(self):
        """Whether the next line must wait here for a G0 travel written before it: only with the
        beam off, and until the travel has travel_lead_s left. The firmware would take the line
        and then answer nothing until the travel ends ("M3 S0" waits for the planner; so does any
        line once the 16 planner blocks are full): not the ok OctoPrint waits for, not a Stop's
        M410, not a position report. Kept here, a Stop stops the head at once."""
        if not self.hold_travel or not self.dark or self.queue[0][3] == "travel":
            return False
        if any(q[3] == "travel" for q in self.inflight):
            return True                                        # not written yet: its time is not counted yet
        return self.travel_until - self.clock() > self.travel_lead_s

    def pump(self):
        """Move lines from the queue to the sender while there is room. Call often (the glue
        runs it on a thread); returns how many lines went out."""
        sent = 0
        with self.cond:
            while self.queue and not self.paused and len(self.inflight) < self.window and not self._held():
                line, lb, sec, kind = self.queue.popleft()
                self.inflight.append((line, lb, sec, kind))
                self.sender.send([line], True, self.gen)
                if line.startswith("M3"):
                    self.beam = kind != "pointer"              # the pointer's beam is never lit again by a resume
                elif line.startswith("M5"):
                    self.beam = False
                sent += 1
            if self.pointer_lit:
                self._pointer_expired_locked()                 # the timeout ends a held Fire button too
            self._starvation_guard()
            if self.burning and self.state() == "Idle" and not self.beam:
                self.burning = False                           # the burn is over
            if sent:
                self.cond.notify_all()
        return sent

    def _starvation_guard(self):
        e = self.emitter
        if e is None or not e.armed or self.queue or self.paused:
            return
        now, quiet = self.clock(), self.clock() - self.last_input
        # Near the end of what was sent; or, since that is an estimate that can be many seconds late,
        # quiet for so long with nothing left to send. The M5 waits for the moves before it either way.
        if quiet >= self.starve_s and self.busy_until - now <= self.low_water_s or \
                quiet >= self.STARVED_S and not self.inflight:
            self._m5_now_locked()
            self._enqueue(_DRAINED, None, 0.0, "off")
            e.laser_off()
            if self.log:
                self.log.info("GRBL bridge: LightBurn went quiet after a burn: M5 sent")

    def stale(self, gen):
        """A queued line of an older generation (before a stop): the glue drops it unsent."""
        return gen is not None and gen != self.gen

    def on_sent(self, line, gen=None):
        """The printer connection has written one of our lines (OctoPrint's sent hook)."""
        with self.cond:
            if not self.inflight or self.stale(gen):
                return
            l, lb, sec, kind = self.inflight.popleft()
            if l in ("M8", "M9"):
                self.air = l == "M8"                           # once written: a stop drops an M9 still waiting
            now = self.clock()
            self.busy_until = max(now, self.busy_until) + sec
            if kind == "travel":
                self.travel_until = self.busy_until
            elif kind == "off":
                if not self.dark:
                    # LightBurn's M5: beam off until the next burning line
                    self.dark, self.ok_at, self.given = True, now, 0
            elif kind in ("burn", "pointer"):
                self.dark = False                              # the beam is on from here: no more room is given
            if self.slack:
                if not self.dark:
                    self.paid += 1
                    if self.paid % 2 == 0:
                        self.slack -= 1                        # the extra room goes back, a line for every two taken
                self.slack = max(0, min(self.slack, len(self.queue) - self.depth))
            if lb is not None and self.context is not None:
                self.pos = self.context.lightburn_pos(lb)
            self.cond.notify_all()


    def _watch_burn(self, mv, start):
        """Tell the burn watcher about a move with the beam on (never the pointer's or a dry
        run's: those reach here with the beam off). A watcher failure never stops a burn."""
        if self.burn_watch is None or not mv.get("fire"):
            return
        try:
            self.burn_watch(mv, start, self.context)
        except Exception:                                      # noqa: BLE001
            if self.log:
                self.log.exception("GRBL bridge: burn watcher")


class _Context(object):
    """Shared by the two modes: the laser arm (with an expiry) and a description."""

    def __init__(self, laser_until=None, clock=time.monotonic, describe="", dry_run=False, module=None):
        self.module = module                       # the laser module name it was built for ("10W")
        self.laser_until = laser_until
        self.clock = clock
        self.describe = describe
        self.dry_run = dry_run                     # every burn goes out at S0: a laser-off rehearsal

    def laser_armed(self):
        until = self.laser_until                   # read once: the door clears it from another thread
        if until is None:
            return False, ("the laser is not armed: arm it in OctoPrint (LightBurn bridge) once the "
                           "laser module is in the bay and the work is in place")
        if self.clock() > until:
            return False, "the laser arm has expired: arm it again in OctoPrint"
        return True, ""


class RotaryContext(_Context):
    """Rotary: LightBurn X along the object, A in degrees, Y jogs as mm round the surface."""

    mode = "rotary"

    def __init__(self, surface, y_origin, y_sign=1, b_sign=-1, seg_max=5.0, beam_dx=0.0, beam_dy=0.0,
                 b_shift=0.0, max_b_feed=None, envelope=None, **kw):
        _Context.__init__(self, **kw)
        self.envelope = envelope                             # the module's body (rotary_gcode.module_envelope)
        self.max_b_feed = max_b_feed                         # deg/min ceiling for B (None: the emitter's)
        self.surface, self.y_origin, self.y_sign, self.b_sign = surface, y_origin, y_sign, b_sign
        self.beam_dx, self.beam_dy = float(beam_dx or 0.0), float(beam_dy or 0.0)
        self.b_shift = float(b_shift or 0.0)                 # object angle = firmware B + b_shift
        self.seg_max = seg_max
        self.diameter = 2 * surface.r
        self.deg_per_mm = 360.0 / (math.pi * self.diameter)
        lo = (surface.y_lo - y_origin) * y_sign
        hi = (surface.y_hi - y_origin) * y_sign
        self.u_range = (min(lo, hi), max(lo, hi))

    def reader(self):
        return Reader(("X", "A"), deg_per_mm=self.deg_per_mm)

    def emitter(self):
        kw = dict(max_b_feed=self.max_b_feed) if self.max_b_feed else {}
        return RotaryEmitter(self.surface, self.y_origin, self.y_sign, self.b_sign,
                             seg_max=self.seg_max, beam_dx=self.beam_dx, beam_dy=self.beam_dy,
                             b_shift=self.b_shift, envelope=self.envelope, **kw)

    def jog_move(self, u0, v0, words, relative, feed):
        u, v = u0, v0
        if relative:
            u += words.get("X", 0.0)
            v += words.get("A", 0.0) + words.get("Y", 0.0) * self.deg_per_mm
        else:
            u = words.get("X", u)
            if "A" in words:
                v = words["A"]
            elif "Y" in words:
                v = words["Y"] * self.deg_per_mm
        lo, hi = self.u_range
        if not lo - 0.5 <= u <= hi + 0.5:
            raise BridgeError(ERR_TRAVEL, "X%.1f is off the measured body (X%.1f to X%.1f)" % (u, lo, hi))
        du, dv = abs(u - u0), abs(v - v0)
        if du > 1e-9:
            minutes = du / feed
        elif "A" in words or not relative:
            minutes = dv / feed
        else:
            minutes = (dv / self.deg_per_mm) / feed
        return dict(g=1, fire=False, u=u, v=v, power=0.0, minutes=minutes)

    def lb_uv(self, pos):
        return pos[0], pos[3]

    def lightburn_pos(self, uv):
        return (uv[0], 0.0, 0.0, uv[1])

    def to_lightburn(self, x, y, z, b):
        return ((y - self.beam_dy - self.y_origin) / self.y_sign, 0.0, 0.0, (b + self.b_shift) / self.b_sign)


class FlatContext(_Context):
    """Flat: LightBurn X, Y on the bed (plus the beam offset), one focus Z.

    hop: long beam-off travels go up, across and down (FlatEmitter.hop). False is the owner's
    choice on the Burn pane, and the description says so for as long as it holds.

    plane: None, or the bed's slope (ax, ay, x0, y0) that every emitter made from here follows
    (FlatEmitter.plane): focus_z is then the focus at machine X x0, Y y0. It is fixed when the
    mode is set and never changed afterwards: another slope means setting the mode again."""

    mode = "flat"
    NO_HOP = ", no lift on long moves (keep the bed clear of anything taller than the work)"

    def __init__(self, focus_z, offset_x=0.0, offset_y=0.0, bounds=(0.0, 0.0, 320.0, 350.0),
                 seg_max=5.0, backlash_x=0.0, obstacles=None, z_max=None, hop=True, plane=None, **kw):
        _Context.__init__(self, **kw)
        self.focus_z, self.ox, self.oy, self.bounds = focus_z, offset_x, offset_y, bounds
        self.plane = None if plane is None else tuple(float(v) for v in plane)
        self.z_max = z_max                    # the machine's Z limit (M211), None when not known: a hop's ceiling
        self.seg_max = seg_max
        self.backlash_x = backlash_x
        self.obstacles = list(obstacles or [])
        self.hop = True
        self.set_hop(hop)

    def set_hop(self, on):
        """The lift on long travels for the emitters made from here on, and the description's note
        while it is off (taken out again when it is switched back on)."""
        self.hop = bool(on)
        self.describe = str(self.describe or "").replace(self.NO_HOP, "") + ("" if self.hop else self.NO_HOP)

    def reader(self):
        return Reader(("X", "Y"))

    def emitter(self):
        return FlatEmitter(self.focus_z, self.ox, self.oy, self.bounds, seg_max=self.seg_max,
                           backlash_x=self.backlash_x, obstacles=self.obstacles, z_max=self.z_max, hop=self.hop,
                           plane=self.plane)

    def jog_move(self, u0, v0, words, relative, feed):
        if words.get("A", 0.0):
            raise BridgeError(ERR_UNSUPPORTED, "no rotary in flat mode")
        if relative:
            u, v = u0 + words.get("X", 0.0), v0 + words.get("Y", 0.0)
        else:
            u, v = words.get("X", u0), words.get("Y", v0)
        x0, y0, x1, y1 = self.bounds
        if not (x0 <= u <= x1 and y0 <= v <= y1):
            raise BridgeError(ERR_TRAVEL, "X%.1f Y%.1f is outside X%g..%g Y%g..%g" % (u, v, x0, x1, y0, y1))
        return dict(g=1, fire=False, u=u, v=v, power=0.0, minutes=math.hypot(u - u0, v - v0) / feed)

    def lb_uv(self, pos):
        return pos[0], pos[1]

    def lightburn_pos(self, uv):
        return (uv[0], uv[1], 0.0, 0.0)

    def to_lightburn(self, x, y, z, b):
        return (x - self.ox, y - self.oy, 0.0, 0.0)


class SurfaceContext(FlatContext):
    """Surface: a flat LightBurn job on a measured surface that is not flat, the head's Z following
    the height map (surface_bridge.SurfaceEmitter, a surface_plan.Follower). LightBurn's side is
    flat mode's: X, Y on the bed plus the beam offset, the same jogs and the same work area.

    setup: the Follower's surface_plan.Setup (the field, the focus Z on the map's zero, the module
    profile, the offset and the bounds). stale: a function saying why the map no longer holds, or
    None. follow: the Follower's options."""

    mode = "surface"

    def __init__(self, setup, offset_x=0.0, offset_y=0.0, bounds=(0.0, 0.0, 320.0, 350.0), obstacles=None,
                 stale=None, follow=None, lift=0.0, **kw):
        kw.pop("backlash_x", None)                 # the Follower writes every Z itself: no X slack term
        FlatContext.__init__(self, setup.focus_z, offset_x, offset_y, bounds=bounds, obstacles=obstacles, **kw)
        self.setup, self.stale, self.follow = setup, stale, dict(follow or {})
        self.lift = float(lift or 0.0)             # a dry run's: every Z written this much higher

    def emitter(self):
        from .surface_bridge import SurfaceEmitter
        e = SurfaceEmitter(self.setup, obstacles=self.obstacles, stale=self.stale, **self.follow)
        e.dry_run = bool(self.dry_run)
        e.lift = self.lift if e.dry_run else 0.0   # never a burn out of focus: the plugin refuses a lift without a dry run
        return e
