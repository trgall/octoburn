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
import re
import threading
import time

import pytest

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
        self.at = []                                         # when each came
        self.banners = 0
        self.asked = collections.deque()
        self.asked_at = []                                   # when each "?" was sent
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
                    self.at.append(time.monotonic())
                elif row == gb.BANNER:
                    self.banners += 1
            self.cond.notify_all()

    def ask(self, session):
        with self.cond:
            self.asked.append(time.monotonic())
            self.asked_at.append(self.asked[-1])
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


# -- a job's start, against a printer that takes its time -------------------------------------
#
# 2026-12-22: with the head at the home height the job's first move is 30 s of travel and descent,
# and the firmware answers nothing while "M3 S0" waits behind it. Machine is OctoPrint's queue and
# the firmware with that timing (the serial log data/serial/m3_wait_after_travel.log shows the
# wait), run `speed` times faster than life; the bridge runs on the same fast clock.

SPEED = 10.0                       # 0.1 s of the test is a second of the machine's: the bounds below leave room for a loaded computer


class Ask(object):
    """A position request (M400, M114) in OctoPrint's queue."""

    def __init__(self):
        self.done = threading.Event()
        self.where = None


class Machine(object):
    """OctoPrint's queue and the firmware, in time. One line at a time, the next only after the
    ok. A move's ok comes as soon as the planner (16 blocks) has room; M3, M5 and M400 wait until
    the planner is empty; M410 drops what is planned and stops the head where it is, but like
    every line it is heard only when the command before it has been answered (no emergency
    parser). A travel takes ACCEL_S longer than its length over its feed, so the bridge's own
    estimate is always a little short, as on the machine."""

    PLANNER = 16
    ACCEL_S = 0.3

    def __init__(self, speed=SPEED, where=(-19.0, 332.0, 319.0)):
        self.speed = speed
        self.bridge = None
        self.cond = threading.Condition()
        self.queue = collections.deque()                     # OctoPrint's: (line, counted, gen) or an Ask
        self.front = collections.deque()                     # forced lines (M410): ahead of the queue
        self.lines = []                                      # (when, line) written to the printer
        self.blocks = []                                     # the planner: [start, end, from, to, power]
        self.pos, self.feed, self.armed = list(where), 1500.0, False
        self.cuts = []                                       # when each M410 was carried out
        self.beam = []                                       # [start, end] of each block with the beam on
        threading.Thread(target=self._run, daemon=True).start()

    def clock(self):
        return time.monotonic() * self.speed

    # the bridge's sender
    def send(self, lines, counted, gen=None):
        with self.cond:
            self.queue.extend((line, counted, gen) for line in lines)
            self.cond.notify_all()

    def urgent(self, lines):
        with self.cond:
            self.front.extend((line, False, None) for line in lines)
            self.cond.notify_all()

    def position(self):
        ask = Ask()
        with self.cond:
            self.queue.append(ask)
            self.cond.notify_all()
        if not ask.done.wait(15.0 / self.speed):
            raise RuntimeError("the printer did not reach its marker")
        return tuple(ask.where) + (0.0,)

    # the firmware
    def written(self):
        return [line for _, line in self.lines]

    def head(self, now=None):
        """Where the head is now (machine X, Y, Z)."""
        now = self.clock() if now is None else now
        for start, end, a, b, _ in self.blocks:
            if now < end:
                t = 0.0 if now <= start else (now - start) / (end - start)
                return [p + (q - p) * t for p, q in zip(a, b)]
        return list(self.blocks[-1][3]) if self.blocks else list(self.pos)

    def _sleep_until(self, when):
        while True:
            left = (when - self.clock()) / self.speed
            if left <= 0:
                return
            time.sleep(min(left, 0.05))

    def _end(self):
        return self.blocks[-1][1] if self.blocks else 0.0

    def _run(self):
        while True:
            with self.cond:
                while not (self.front or self.queue):
                    self.cond.wait()
                item = self.front.popleft() if self.front else self.queue.popleft()
            if isinstance(item, Ask):
                self._sleep_until(self._end())               # M400, then M114
                item.where = self.head()
                item.done.set()
                continue
            line, counted, gen = item
            if counted and self.bridge.stale(gen):
                continue                                     # OctoPrint's sending hook drops it
            self.lines.append((self.clock(), line))
            if counted:
                self.bridge.on_sent(line, gen)
            word = line.split(";", 1)[0].strip()
            if word[:2] in ("G0", "G1"):
                self._move(word)
            elif word.startswith("M3") or word == "M5":
                self._sleep_until(self._end())               # waits for the planner
                self.armed = word.startswith("M3")
            elif word == "M410":
                now = self.clock()
                where = self.head(now)
                self.blocks = [b for b in self.blocks if b[0] < now]
                if self.blocks and self.blocks[-1][1] > now:
                    self.blocks[-1][1], self.blocks[-1][3] = now, where
                self.beam = [[a, min(b, now)] for a, b in self.beam if a < now]
                self.pos = where
                self.cuts.append(now)

    def _move(self, word):
        words = dict((k, float(v)) for k, v in gb._OUT_WORD.findall(word[2:]))
        power = re.search(r"S(\d+)", word)
        self.feed = words.pop("F", self.feed)
        if not words:
            return
        to = [words.get(axis, p) for axis, p in zip("XYZ", self.pos)]
        active = [b for b in self.blocks if b[1] > self.clock()]
        if len(active) >= self.PLANNER:
            self._sleep_until(active[len(active) - self.PLANNER][1])     # no ok until a block is done
        mm = sum((q - p) ** 2 for p, q in zip(self.pos, to)) ** 0.5
        start = max(self.clock(), self._end())
        end = start + 60.0 * mm / self.feed + (self.ACCEL_S if word.startswith("G0") else 0.0)
        self.blocks.append([start, end, list(self.pos), to, 0])
        if self.armed and word.startswith("G1") and power and int(power.group(1)) > 0:
            self.beam.append([start, end])
        self.pos = to


def timed_rig(armed=True, speed=SPEED, where=(-19.0, 332.0, 319.0), **bridge_kw):
    machine = Machine(speed, where)
    kw = dict(hold_travel=True, tick_s=0.2 / speed)
    kw.update(bridge_kw)
    bridge = gb.Bridge(machine, clock=machine.clock, **kw)
    machine.bridge = bridge
    tracker = burns.BurnTracker(clock=machine.clock)
    bridge.burn_watch, bridge.stop_watch = tracker.move, tracker.stopped
    context = gb.FlatContext(22.65, offset_x=5.6, offset_y=-9.3, bounds=(0.0, 0.0, 320.0, 340.0), z_max=319.0,
                             module="10W", clock=machine.clock,
                             laser_until=(machine.clock() + 90000) if armed else None)
    bridge.set_context(context)
    lightburn = LightBurn()
    session = gb.GrblSession(bridge, lightburn.write)
    session.start()
    stop = threading.Event()
    seen = dict(queue=[], states=[])

    def pump():                                              # the plugin's pump thread, and a look at the queue
        while not stop.is_set():
            bridge.pump()
            seen["queue"].append((machine.clock(), len(bridge.queue)))
            stop.wait(0.002)
    threading.Thread(target=pump, daemon=True).start()
    return machine, bridge, tracker, lightburn, session, stop, seen


def one_marker():
    return marker_fill(ids=burnmarkers.FILE_IDS[:1])


def run_fill(job, speed=SPEED, timeout=60.0, **bridge_kw):
    """The job from the home height, with LightBurn asking "?" all the way. Returns the rig and
    what LightBurn saw: (the longest it went without a reply, in the machine's seconds; when the
    stream began)."""
    machine, bridge, tracker, lightburn, session, stop, seen = rig_ = timed_rig(speed=speed, **bridge_kw)
    asking = threading.Event()

    def ask():
        while not asking.wait(0.5 / speed):
            lightburn.ask(session)
    threading.Thread(target=ask, daemon=True).start()
    began = time.monotonic()
    try:
        lightburn.stream(session, job, poll_every=0, timeout=timeout)
    finally:
        asking.set()
    times = [began] + list(lightburn.at)
    gap = max(b - a for a, b in zip(times, times[1:])) * speed
    return rig_, gap, began * speed


def settle(machine, bridge, timeout=20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with machine.cond:
            idle = not (machine.queue or machine.front)
        if idle and not bridge.queue and not bridge.inflight and machine.clock() > machine._end():
            return True
        time.sleep(0.01)
    return False


def test_a_fill_started_from_the_home_height_gets_an_ok_every_second_or_so_and_runs_to_its_end():
    job, runs = one_marker()
    assert runs > 150 and len(job) > 600
    (machine, bridge, tracker, lightburn, session, stop, seen), gap, began = run_fill(job)
    try:
        assert lightburn.replies == ["ok"] * len(job) and not bridge.error
        # 35 s of travel and descent before the first burn (it was 35.7 s without one ok here, and
        # is 1.0 s now): never 4 s without an ok, and every "?" answered at once, with Run while
        # the head comes down
        assert gap < 4.0, gap
        assert len(lightburn.status) > 50 and max(waited for waited, _ in lightburn.status) < 0.5
        written = machine.written()
        arm = written.index("M3 S0 ; beam on at zero: power is inline on each G1 (M3 waits for the planner)")
        down = written.index("G0 Z22.650 F600")
        assert down < arm
        arrived = machine.blocks[[b[3][2] for b in machine.blocks].index(22.65)][1]
        assert arrived - began > 30.0                        # the descent this is about
        early = [report for (waited, report), at in zip(lightburn.status, lightburn.asked_at)
                 if 2.0 < at * SPEED - began < arrived - began - 2.0]
        assert len(early) > 20 and all(r.startswith("<Run|") for r in early)
        # the printer was left free meanwhile: "M3 S0" went out only as the head arrived (half a
        # second before, by an estimate that leaves the accelerations out), so its wait was short
        sent_arm, after_arm = machine.lines[arm][0], machine.lines[arm + 1][0]
        assert arrived - 2.0 < sent_arm < arrived and after_arm - sent_arm < 5.0
        # the room beyond the depth: bounded, only before the first burning line went out, and
        # given back soon after it
        first_burn = min(when for when, line in machine.lines if line.startswith("G1") and " S51 " in line)
        most = max(n for when, n in seen["queue"])       # each 16 mm scan line is four lines for the printer
        assert bridge.depth + 20 < most <= bridge.depth + 4 * 45 and 30 <= bridge.given <= 45
        late = [n for when, n in seen["queue"] if when > first_burn + 20.0]
        assert late and max(late) <= bridge.depth + 5 and bridge.slack == 0     # the depth, and one line's pieces
        # all of it burned, in order, and the record is whole
        assert settle(machine, bridge)
        burned = [line for line in machine.written() if line.startswith("G1") and " S51 " in line]
        assert len(burned) >= runs and len(machine.beam) == len(burned) and not machine.cuts
        record = burns.last_record(dict(tracker.job))
        assert record["lines"] == runs == len(record["segments"]) and not record["stopped"]
        found = burnmarkers.find(record["segments"])
        assert [m["id"] for m in found["markers"]] == list(burnmarkers.FILE_IDS[:1]) and not found["bad"]
    finally:
        stop.set()
        session.close()


def start_and_wait(job, seconds, **kw):
    """The job's start sent as LightBurn would (it stops at its window), and the head `seconds`
    into its travel."""
    machine, bridge, tracker, lightburn, session, stop, seen = rig_ = timed_rig(**kw)
    def quiet():
        try:
            lightburn.stream(session, job, poll_every=0, timeout=30.0)
        except AssertionError:
            pass                                             # the stop ends the stream
    sender = threading.Thread(target=quiet, daemon=True)
    began = machine.clock()
    sender.start()
    machine._sleep_until(began + seconds)
    return rig_


@pytest.mark.parametrize("how", ["stop", "disconnect", "disarm"])
def test_a_stop_a_disconnect_or_a_disarm_on_the_way_down_stops_the_head_at_once_with_nothing_queued(how):
    job, _ = one_marker()
    machine, bridge, tracker, lightburn, session, stop, seen = start_and_wait(job, 15.0)
    try:
        z = machine.head()[2]
        assert 100.0 < z < 319.0 and len(bridge.queue) > bridge.depth       # coming down, the job's lines waiting
        assert bridge.job is not None and bridge.context.laser_until is not None
        at = machine.clock()
        if how == "stop":
            session.receive(b"\x18")                         # LightBurn's Stop
        elif how == "disconnect":
            threading.Thread(target=session.close, daemon=True).start()
        else:
            # Disarm in OctoPrint, and the door opening (wait=False: from the serial reader's thread)
            bridge.context.laser_until = None
            assert bridge.disarmed("the laser was disarmed", wait=False) is True
        assert not bridge.queue and not bridge.inflight or how == "disconnect"
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not machine.cuts:
            time.sleep(0.002)
        # the firmware was not inside "M3 S0": it heard the M410 at once and the head stopped there
        assert machine.cuts and machine.cuts[0] - at < 2.0
        assert settle(machine, bridge)
        assert not bridge.queue and not bridge.inflight and bridge.slack == 0 and not bridge.dark
        stopped_z = machine.head()[2]
        assert z - 25.0 < stopped_z <= z and machine.clock() > machine._end()
        written = machine.written()
        assert not any(line.startswith("M3") for line in written) and machine.beam == [] and not machine.armed
        assert "M5" in written[written.index("M410"):]
        assert not any(line.startswith("G1") and " S51 " in line for line in written)
        assert tracker.job is None or tracker.job["stopped"]
        if how == "stop":
            assert lightburn.wait(lambda: lightburn.banners == 2, 2.0) and bridge.error is None
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and bridge.machine_z is None:
                time.sleep(0.005)
            assert bridge.machine_z == pytest.approx(stopped_z)          # the position was read without a wait
            assert bridge.status_report().startswith("<Idle|")
        elif how == "disconnect":
            assert bridge.context.laser_until is None                    # the arm went with the connection
        else:
            assert bridge.error == "the laser was disarmed" and bridge.status_report().startswith("<Alarm|")
            session.receive(b"G1 X1S51\n")                               # the rest of the job is refused
            assert lightburn.wait(lambda: any(r.startswith("error") for r in lightburn.replies), 2.0)
    finally:
        stop.set()
        session.close()


@pytest.mark.parametrize("bound", [dict(start_lines=10), dict(start_bytes=1500)])
def test_the_room_given_on_the_way_down_is_bounded_and_none_is_given_once_the_beam_is_on(bound):
    job, _ = one_marker()
    machine, bridge, tracker, lightburn, session, stop, seen = start_and_wait(job, 30.0, **bound)
    try:
        # so many of LightBurn's lines beyond the depth (or so many bytes queued) and no more,
        # however long the descent: the oks stop there
        size = sum(len(q[0]) for q in bridge.queue)
        assert bridge.dark and len(bridge.queue) > bridge.depth + 5
        assert bridge.given == 10 if "start_lines" in bound else (0 < bridge.given < 20 and 1500 < size < 1800)
        answered, queued = len(lightburn.replies), len(bridge.queue)
        machine._sleep_until(machine.clock() + 3.0)
        assert len(lightburn.replies) == answered and len(bridge.queue) == queued
        # once burning lines go out the queue is taken back to its depth and stays there
        first = None
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and first is None:
            first = next((when for when, line in machine.lines if " S51 " in line), None)
            time.sleep(0.005)
        assert first is not None
        machine._sleep_until(first + 15.0)
        assert not bridge.dark and bridge.slack == 0
        late = [n for when, n in seen["queue"] if when > first + 10.0]
        assert late and max(late) <= bridge.depth + 5        # the depth, and the pieces of the line just taken
    finally:
        stop.set()
        session.close()


def test_a_job_that_is_not_armed_is_refused_at_its_first_burn_line_during_the_descent():
    job, _ = one_marker()
    machine, bridge, tracker, lightburn, session, stop, seen = start_and_wait(job, 5.0, armed=False)
    try:
        assert lightburn.wait(lambda: any(r.startswith("error:9") for r in lightburn.replies), 2.0)
        assert bridge.error and "not armed" in bridge.error and not bridge.queue
        assert settle(machine, bridge)
        assert not any(line.startswith("M3") for line in machine.written()) and machine.beam == []
    finally:
        stop.set()
        session.close()


def test_a_second_job_whose_start_is_a_long_travel_is_not_left_without_an_ok_either():
    # after a job LightBurn parks the head and sends M5; the next job's first burn then has "M3 S0"
    # again, behind the travel from the park position (up, across and down: 16 s)
    burn = ["G1 X%sS0" % _g(1.25)] + ["G1 X0.1S51", "G1 X0.1S0"] * 60
    job = (["G00 G17 G40 G21 G54", "(lhp head=10W mode=flat)", "G90", "M4", "M8", "G0 X150Y150", "G91",
            "G1 X1.25F3000S0"] + burn + ["M5", "G90", "G0 X0Y0", "M2"])
    machine, bridge, tracker, lightburn, session, stop, seen = timed_rig(where=(155.6, 140.7, 22.65))
    try:
        gaps = []
        for _ in range(2):
            began = time.monotonic()
            lightburn.stream(session, job, poll_every=0, timeout=30.0)
            times = [began] + lightburn.at[-len(job):]
            gaps.append(max(b - a for a, b in zip(times, times[1:])) * SPEED)
        assert lightburn.replies == ["ok"] * (2 * len(job)) and not bridge.error
        assert max(gaps) < 4.0, gaps                         # it was 34.5 s
        assert settle(machine, bridge)
        arms = [n for n, line in enumerate(machine.written()) if line.startswith("M3 S0")]
        assert len(arms) == 2
        waited = [machine.lines[n + 1][0] - machine.lines[n][0] for n in arms]
        travel = [b for b in machine.blocks if b[2][2] == 102.65 and b[3][2] == 22.65]     # each way down from a hop
        assert len(travel) == 3 and all(b[1] - b[0] > 8.0 for b in travel)
        assert max(waited) < 5.0, waited                     # not the 16 s of the travel before it
        assert len(machine.beam) == 120 and not machine.cuts
    finally:
        stop.set()
        session.close()
