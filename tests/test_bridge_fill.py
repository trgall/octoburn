"""A LightBurn fill (scan) job through the real session and bridge, on their real threads.

2026-12-22: the first fill ever sent through the bridge (the plugin's own marker project: four
16 mm ArUco markers, 0.1 mm interval, 3000 mm/min) burned one scan line and LightBurn reported
the connection lost. The head started at the home height, so the first move's descent kept the
firmware inside "M3 S0" (it waits for the planner) for 35 s; LightBurn's Stop arrived meanwhile,
and the socket reader then waited 15 s for a head position the firmware could not give: no
banner for the reset, no answer to any "?", and the next job's first lines left unread.

The stream here is an approximation of what LightBurn's GRBL driver sends for a scan layer, built
from the recorded fill in data/lightburn/stream_capture_2_1_04.log: relative moves with inline S
and no spaces, an overscan move at S0 at each end of a scan line, "G1 X..Y0.1" to the next line,
and a 127-byte window (GRBL's character counting: [OPT:VZ,15,128]).
"""
import collections
import queue
import threading
import time

from lhp_pkg import burnmarkers, burns
from lhp_pkg import grbl_bridge as gb

INTERVAL = 0.1
OVERSCAN = 1.25                    # mm: LightBurn's 2.5 % of 50 mm/s
WINDOW = 127                       # bytes LightBurn keeps outstanding


def _g(v):
    return ("%.3f" % v).rstrip("0").rstrip(".")


def marker_fill(ids=burnmarkers.FILE_IDS, at=burnmarkers.LBRN2_AT, side=burnmarkers.SIDE, pitch=burnmarkers.PITCH):
    """(lines, runs): the job LightBurn would send for burnmarkers.lbrn2(), and how many laser-on
    runs it holds. The markers that share a band of Y are scanned together, as LightBurn fills a
    layer's shapes at once; the scan lines run both ways."""
    cell = side / burnmarkers.CELLS
    places = burnmarkers.layout(ids, side, pitch)
    height = max(top for _, _, top in places) + side
    boxes = []                                               # black rectangles, LightBurn mm, Y up
    for marker_id, left, top in places:
        for c0, r0, c1, r1 in burnmarkers.rectangles(marker_id):
            boxes.append((at[0] + left + c0 * cell, at[1] + height - top - r1 * cell,
                          at[0] + left + c1 * cell, at[1] + height - top - r0 * cell))
    rows = []                                                # (y, [(x0, x1), ...]) bottom to top
    y = min(b[1] for b in boxes) + INTERVAL / 2.0
    while y < max(b[3] for b in boxes):
        spans = sorted((b[0], b[2]) for b in boxes if b[1] < y < b[3])
        merged = []
        for x0, x1 in spans:
            if merged and x0 <= merged[-1][1] + 1e-9:
                merged[-1] = (merged[-1][0], max(merged[-1][1], x1))
            else:
                merged.append((x0, x1))
        if merged:
            rows.append((y, merged))
        y += INTERVAL
    out = ["G00 G17 G40 G21 G54", "(lhp head=10W mode=flat)", "G90", "M4", "M8"]
    x = yy = None
    first, runs, direction = True, 0, 1
    for y, spans in rows:
        start = spans[0][0] - OVERSCAN if direction == 1 else spans[-1][1] + OVERSCAN
        if x is None or abs(y - yy) > INTERVAL * 1.5:        # the first line, and the jump to the next band
            if x is not None:
                out.append("G90")
            out += ["G0 X%sY%s" % (_g(start), _g(y)), "G91"]
        else:
            out.append("G1 X%sY%s" % (_g(start - x), _g(y - yy)))      # S0 still holds from the overscan move
        x, yy = start, y
        ends = [start + direction * OVERSCAN]
        for x0, x1 in (spans if direction == 1 else reversed(spans)):
            ends += [x0, x1] if direction == 1 else [x1, x0]
        ends.append(ends[-1] + direction * OVERSCAN)
        on = [k >= 2 and k % 2 == 0 for k in range(len(ends) - 1)] + [False]     # only from each x0 to its x1
        for target, fire in zip(ends, on):
            if abs(target - x) < 1e-9:
                continue
            word = "G1 X%s" % _g(target - x)
            if first:
                word, first = word + "F3000", False
            out.append(word + ("S51" if fire else "S0"))
            runs += 1 if fire else 0
            x = target
        direction = -direction
    return out + ["M5", "G90", "G0 X0Y0", "M2"], runs


class Printer(object):
    """OctoPrint and the firmware as the bridge sees them: lines go out in order on another
    thread (the sent hook). deaf: the position is not reported until `answer` is set, as while the
    firmware waits inside M3 or M5 for its planner."""

    def __init__(self):
        self.bridge = None
        self.lines = []
        self.out = queue.Queue()
        self.where = (-19.0, 332.0, 319.0, 0.0)              # home
        self.answer = threading.Event()
        self.answer.set()
        self.asked = threading.Event()
        self.timeout = 15.0
        threading.Thread(target=self._run, daemon=True).start()

    def send(self, lines, counted, gen=None):
        for line in lines:
            self.out.put((line, counted, gen))

    def urgent(self, lines):
        for line in lines:
            self.out.put((line, False, None))

    def position(self):
        self.asked.set()
        if not self.answer.wait(self.timeout):
            raise RuntimeError("the printer did not reach its marker")
        return self.where

    def _run(self):
        while True:
            line, counted, gen = self.out.get()
            if counted and self.bridge.stale(gen):
                continue                                     # the sending hook drops it
            self.lines.append(line)
            if counted:
                self.bridge.on_sent(line, gen)


class LightBurn(object):
    """The other end of the connection: counts replies, and times each "?" to its status report."""

    def __init__(self):
        self.cond = threading.Condition()
        self.buf = ""
        self.replies = []                                    # "ok" and "error:N", in order
        self.banners = 0
        self.asked = collections.deque()
        self.status = []                                     # (seconds waited, report)

    def write(self, text):                                   # the session's write: any thread
        with self.cond:
            self.buf += text
            while "\r\n" in self.buf:
                row, self.buf = self.buf.split("\r\n", 1)
                if row.startswith("<"):
                    self.status.append((time.monotonic() - self.asked.popleft(), row))
                elif row == "ok" or row.startswith("error"):
                    self.replies.append(row)
                elif row == gb.BANNER:
                    self.banners += 1
            self.cond.notify_all()

    def ask(self, session):
        with self.cond:
            self.asked.append(time.monotonic())
        session.receive(b"?")

    def wait(self, test, timeout):
        with self.cond:
            return self.cond.wait_for(test, timeout)

    def stream(self, session, lines, poll_every=25, timeout=60.0):
        """Send the lines as LightBurn does: as many as fit its window, the rest as the oks come."""
        sizes = collections.deque()                          # the lines not answered yet
        base = len(self.replies)
        deadline = time.monotonic() + timeout
        for n, line in enumerate(lines):
            with self.cond:
                while True:
                    while len(sizes) > n - (len(self.replies) - base):
                        sizes.popleft()                      # one reply, one line out of the window
                    if sum(sizes) + len(line) + 1 <= WINDOW:
                        break
                    assert self.cond.wait(max(0.0, deadline - time.monotonic())), "no ok for %r" % line
            sizes.append(len(line) + 1)
            session.receive(line.encode("ascii") + b"\n")
            if poll_every and n % poll_every == 0:
                self.ask(session)
        want = base + len(lines)
        assert self.wait(lambda: len(self.replies) >= want, max(0.0, deadline - time.monotonic())), "the stream stalled"


def rig(armed=True):
    printer = Printer()
    bridge = gb.Bridge(printer)
    printer.bridge = bridge
    tracker = burns.BurnTracker()
    bridge.burn_watch, bridge.stop_watch = tracker.move, tracker.stopped
    bridge.set_context(gb.FlatContext(22.65, offset_x=5.6, offset_y=-9.3, bounds=(0.0, 0.0, 320.0, 340.0),
                                      z_max=319.0, module="10W",
                                      laser_until=(time.monotonic() + 900) if armed else None))
    lightburn = LightBurn()
    session = gb.GrblSession(bridge, lightburn.write)
    session.start()
    stop = threading.Event()

    def pump():                                              # the plugin's pump thread
        while not stop.is_set():
            bridge.pump()
            stop.wait(0.002)
    threading.Thread(target=pump, daemon=True).start()
    return printer, bridge, tracker, lightburn, session, stop


def test_the_marker_project_as_a_fill_runs_to_its_end_and_its_lines_are_in_the_burn_record():
    job, runs = marker_fill()
    assert runs > 800 and len(job) > 2500                    # about 320 scan lines over four markers
    printer, bridge, tracker, lightburn, session, stop = rig()
    try:
        lightburn.stream(session, job)
        assert lightburn.replies == ["ok"] * len(job)        # every line answered, none refused
        assert not bridge.error
        # each "?" on the way was answered at once, however full the queue was
        assert len(lightburn.status) >= len(job) // 25 and not lightburn.asked
        assert max(waited for waited, _ in lightburn.status) < 1.0
        record = burns.last_record(dict(tracker.job))
        assert record["lines"] == runs == len(record["segments"]) and not record["segments_full"]
        assert burns.unpack(burns.pack(record))["segments"] == record["segments"]
        found = burnmarkers.find(record["segments"])
        assert sorted(m["id"] for m in found["markers"]) == list(burnmarkers.FILE_IDS) and not found["bad"]
        assert all(abs(m["side"] - burnmarkers.SIDE) < 0.15 for m in found["markers"])
        # the firmware got every burning piece: 4 markers' black area at 0.1 mm a line
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and (bridge.queue or bridge.inflight or not printer.out.empty()):
            time.sleep(0.01)
        burned = [line for line in printer.lines if line.startswith("G1") and " S51 " in line]
        assert len(burned) >= runs and not bridge.queue and not bridge.inflight
    finally:
        stop.set()
        session.close()


def test_a_stop_is_answered_at_once_while_the_printer_cannot_say_where_the_head_is():
    printer, bridge, tracker, lightburn, session, stop = rig()
    job, _ = marker_fill()
    try:
        lightburn.stream(session, job[:12], poll_every=0)    # the job's start and its first scan line
        printer.answer.clear()                               # the firmware is inside M3, behind the descent
        printer.asked.clear()
        printer.timeout = 30.0
        began = time.monotonic()
        session.receive(b"\x18")                             # LightBurn's Stop
        lightburn.ask(session)
        session.receive(b"\n")
        took = time.monotonic() - began
        assert took < 1.0                                    # the socket reader did not wait for the printer
        assert lightburn.wait(lambda: lightburn.banners == 2 and len(lightburn.status) == 1, 2.0)
        assert lightburn.status[0][0] < 1.0 and lightburn.status[0][1].startswith("<Idle|")
        assert printer.asked.wait(2.0)                       # the worker is reading the position meanwhile
        # stopped at once: nothing left to send, quickstop and laser off on their way
        assert not bridge.queue and not bridge.inflight and bridge.emitter.prev is None
        assert lightburn.wait(lambda: False, 0.2) is False
        sent = len(printer.lines)
        assert "M410" in printer.lines and "M5" in printer.lines[printer.lines.index("M410"):]
        # LightBurn's next job waits for the position: nothing of it is translated from a stale one
        answered = len(lightburn.replies)
        for line in job[:6]:
            session.receive(line.encode("ascii") + b"\n")
        time.sleep(0.3)
        assert len(lightburn.replies) == answered and len(printer.lines) == sent
        lightburn.ask(session)                               # and a "?" is still answered meanwhile
        assert lightburn.wait(lambda: len(lightburn.status) == 2, 2.0) and lightburn.status[1][0] < 1.0
        printer.where = (104.45, 120.75, 180.0, 0.0)         # where the stop left the head, half-way down
        printer.answer.set()
        assert lightburn.wait(lambda: len(lightburn.replies) == answered + 7, 5.0)     # the blank line and the six
        assert lightburn.replies[answered:] == ["ok"] * 7
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not any(l.startswith("G0 Z22.650") for l in printer.lines[sent:]):
            time.sleep(0.01)
        first = [line for line in printer.lines[sent:] if line.startswith("G0")]
        assert first[0] == "G0 Z180.000 F1200"               # from where the head is, not down or up to a guess
    finally:
        printer.answer.set()
        stop.set()
        session.close()


def test_a_second_stop_while_the_position_is_still_being_read_is_not_held_up_either():
    printer, bridge, tracker, lightburn, session, stop = rig()
    try:
        printer.answer.clear()
        printer.timeout = 30.0
        for _ in range(2):
            began = time.monotonic()
            session.receive(b"\x18")
            assert time.monotonic() - began < 1.0
        assert lightburn.wait(lambda: lightburn.banners == 3, 2.0)       # the connection's, and one for each stop
        printer.answer.set()
        session.receive(b"\n")
        assert lightburn.wait(lambda: lightburn.replies == ["ok"], 5.0)
        assert bridge.machine_z == 319.0
    finally:
        printer.answer.set()
        stop.set()
        session.close()
