# coding=utf-8
"""Resuming a stopped LightBurn job: what was sent, what is certain to be burned, where to go on.
Pure: no OctoPrint, no bridge, no threads, no clock; the only I/O is save() and load().

The bridge knows a line was sent, not that it was burned: the firmware holds about 32 moves in its
planner. So progress is a bracket. Its lower end, the floor, is the last line certain to have been
executed: `allowance` motion lines behind the last one sent, moved forward only when the position
read after the stop is found on the path (settle). Everything here assumes a line that was
executed was burned; a stop that kills the beam before the motion is not covered (see plan).

Vocabulary. Lines are numbered from the job marker (index 0). A seam is a motion line with its
target, digest and the modal state before it. N is the line a resume starts at, M the last line
that had been sent. Positions are LightBurn's (u, v), as the bridge's Reader keeps them.

The owner's rule: a fully burned line is never burned again, and nothing is left unburned. Where
those two pull apart (the stop is not known exactly), the plan starts at or before the floor and
burns the uncertainty twice rather than leave a gap.
"""
from __future__ import absolute_import, division

import collections
import hashlib
import json
import math
import os

FORMAT = 1                 # of the saved record; load() gives None for any other
ALLOWANCE = 40             # motion lines that may still sit unexecuted in the firmware's planner (32)
TOL = 0.05                 # mm: how close the stop position must be to the path to count as on it

PASS_OVER = "pass-over"            # before N: through the reader only, no motion
RESUME = "resume-here"             # line N: restore the state, approach beam-off, then continue
CONTINUE = "continue"              # after N: as any job line
EDITED = "edited"                  # this job, but a line up to M differs: alarm, nothing more moved
NOT_THIS_JOB = "not-this-job"      # nothing matched: another job, or this one edited before its first burn


class State(collections.namedtuple("State", "relative laser_on power feed g u v")):
    """The modal state a line leaves: G91?, M3/M4 on?, S, F, the G0/G1 mode, and the position.
    Plain values, so it compares with == and goes into JSON as a list."""
    __slots__ = ()

    @classmethod
    def of(cls, reader):
        """From the bridge's Reader (same attribute names), without importing it."""
        return cls(reader.relative, reader.laser_on, reader.power, reader.feed, reader.g, reader.u, reader.v)


START = State(False, False, 0.0, None, None, None, None)       # a fresh Reader

Seam = collections.namedtuple("Seam", "index u v burning digest before")
Settled = collections.namedtuple("Settled", "floor fraction uncertainty matched line")
Plan = collections.namedtuple("Plan", "index state target burning fraction beam_on checks first_burn sent")
Record = collections.namedtuple("Record", "sent sent_digest state floor fraction uncertainty matched first_burn "
                                          "seams allowance reason position fingerprint started stopped")


def normalise(line):
    """A line as it is hashed: leading and trailing whitespace and line ends off, nothing else
    rewritten (case, inner spaces and comments stay: LightBurn writes the same job the same way,
    and a rewrite that hid a real edit would be worse than a refusal)."""
    return line.strip()


class Chain(object):
    """Numbers a job's lines from the marker and chains a SHA-256 over them:
    digest_n = sha256(digest_(n-1) + line_n), so one digest vouches for every line up to it.

    Blank lines are not lines: LightBurn's status poll ("?" and a newline, once a second) puts a
    blank line into the stream wherever it happens to fall, and counting those would make the
    same job hash differently every time it is sent."""

    def __init__(self):
        self.n = 0                              # lines taken; the last one's index is n - 1
        self._digest = b"\0" * 32

    def add(self, line):
        """The line's index, or None for a blank one (not counted, not hashed)."""
        text = normalise(line)
        if not text:
            return None
        self._digest = hashlib.sha256(self._digest + text.encode("utf-8", "backslashreplace")).digest()
        self.n += 1
        return self.n - 1

    @property
    def digest(self):
        return self._digest.hex()


class Tracker(object):
    """Fed every line of a running job with the state it leaves; keeps what a resume needs.

    trail: the recent seams, deep enough to hold the bracket and `allowance` lines of overlap
    behind it. floor: every line up to it is certain to have been executed."""

    def __init__(self, allowance=ALLOWANCE, depth=None):
        if allowance < 0:
            raise ValueError("the planner allowance cannot be negative")
        self.allowance = allowance
        self.trail = collections.deque(maxlen=max(depth or 0, 2 * allowance + 2))
        self.chain = Chain()
        self.state = START
        self.moves = 0
        self.first_burn = None                  # (index, digest) of the first line that burned

    def feed(self, line, state, motion=False, burning=False):
        """One job line, the State after it, whether it moved and whether it burned. Returns its
        index (None for a blank line, which changes nothing)."""
        n = self.chain.add(line)
        if n is None:
            return None
        if motion:
            digest = self.chain.digest
            self.trail.append(Seam(n, state.u, state.v, bool(burning), digest, self.state))
            self.moves += 1
            if burning and self.first_burn is None:
                self.first_burn = (n, digest)
        self.state = state
        return n

    @property
    def sent(self):
        return self.chain.n - 1

    @property
    def floor(self):
        """The last line certain to be executed: the motion line `allowance` motion lines behind
        the last. Until that many have been sent, nothing that moves is certain."""
        if self.moves > self.allowance:
            return self.trail[-1 - self.allowance].index
        return self.trail[0].index - 1 if self.trail else self.sent

    def record(self, reason=None, position=None, fingerprint=None, started=None, stopped=None, tol=TOL):
        """The Record as of now. position: the (u, v) read after a stop, only if it can be trusted
        (None leaves the floor where it is: more burned twice, nothing skipped)."""
        found = Settled(self.floor, 0.0, 0.0, None, None)
        if position is not None:
            found = settle(self.trail, self.floor, position, tol)
            position = (position[0], position[1])
        return Record(self.sent, self.chain.digest, self.state, found.floor, found.fraction, found.uncertainty,
                      found.matched, self.first_burn, tuple(self.trail), self.allowance, reason, position,
                      dict(fingerprint or {}), started, stopped)


def settle(trail, floor, position, tol=TOL):
    """Where the stop position puts the head on the seams after the floor: a Settled.

    The seams are searched in the order they were sent and the EARLIEST one the position lies on
    wins. A raster or a second pass can put later seams on the same spot; the earliest is at or
    before the truth, so an ambiguous position burns more twice and never skips. On that seam:
    - "start": within tol of its start (also when its end is, a line shorter than tol): the
      floor is the seam before it, nothing of it counts as burned;
    - "end": within tol of its target: it becomes the floor;
    - "part": between: the floor is the seam before, `line` is this seam, and `fraction` is how
      much of it is known burned: the measured fraction less `uncertainty` (tol over its length).
    Off the path altogether: matched None and the floor stays."""
    p = (float(position[0]), float(position[1]))
    behind = floor
    for seam in trail:
        if seam.index <= floor:
            continue
        b = (seam.u, seam.v)
        a = (seam.before.u, seam.before.v)
        if a[0] is None or a[1] is None:        # the job's first move: where it began is not known
            if _dist(p, b) <= tol:
                return Settled(seam.index, 0.0, 0.0, "end", seam.index)
        else:
            length = _dist(a, b)
            t = 0.0 if length < 1e-9 else ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / length ** 2
            t = min(1.0, max(0.0, t))
            if _dist(p, (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))) <= tol:
                if _dist(p, a) <= tol:
                    return Settled(behind, 0.0, 0.0, "start", seam.index)
                if _dist(p, b) <= tol:
                    return Settled(seam.index, 0.0, 0.0, "end", seam.index)
                uncertainty = tol / length
                return Settled(behind, max(0.0, t - uncertainty), uncertainty, "part", seam.index)
        behind = seam.index
    return Settled(floor, 0.0, 0.0, None, None)


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def plan(record, overlap=0):
    """Where and how to go on: a Plan.

    index: line N, the first motion line after the floor (M + 1 if every line sent is known
    done). state: the State to restore before it. target, burning: line N's. fraction, beam_on:
    how much of line N is known burned and the point there: the head follows line N from its
    start with the beam off as far as beam_on, then the beam may come on (the start of the line
    if nothing of it is known burned). checks: {index: digest} to verify as the job is sent
    again: the first burn line, every seam from N to M, and M.

    Burned twice in the worst case: with no trusted stop position, the lines between the floor
    and where the firmware really was, at most `allowance` motion lines; with a position found on
    the path, at most 2 tol (0.1 mm) of the one unfinished line, or up to the earliest seam
    through that spot when the path crosses itself there. overlap adds that many whole motion
    lines before N (and line N from its start); it reaches no further back than the trail.
    Left unburned: nothing. The plan never starts after the floor, and every line up to the
    floor was executed. That holds only while the beam was on for as long as the head moved: if
    a stop cuts the beam and the head runs on (the door, perhaps: not yet measured), executed is
    not burned, and such a record must not be resumed from."""
    seams = record.seams
    at = next((k for k, seam in enumerate(seams) if seam.index > record.floor), len(seams))
    fraction = record.fraction
    if overlap > 0:
        at, fraction = max(0, at - int(overlap)), 0.0
    checks = dict((seam.index, seam.digest) for seam in seams[at:])
    checks[record.sent] = record.sent_digest
    first = None
    if record.first_burn:
        first = record.first_burn[0]
        checks[first] = record.first_burn[1]
    if at == len(seams):
        return Plan(record.sent + 1, record.state, None, False, 0.0, None, checks, first, record.sent)
    seam = seams[at]
    a, b = (seam.before.u, seam.before.v), (seam.u, seam.v)
    if a[0] is None or a[1] is None:
        fraction, beam_on = 0.0, None
    else:
        beam_on = (a[0] + fraction * (b[0] - a[0]), a[1] + fraction * (b[1] - a[1]))
    return Plan(seam.index, seam.before, b, seam.burning, fraction, beam_on, checks, first, record.sent)


class Verifier(object):
    """Fed the job as it is sent again (from its marker): says what to do with each line.

    Only the checkpoints of the plan are compared, not every line: a record cannot hold a digest
    for each of millions of lines, and the chain makes one digest answer for all lines before
    it. So an edit before N shows at N at the latest, after lines that were only passed over
    (nothing moved); an edit from N to M shows at the first motion line at or after it, before
    that line moves, or at M. An edit after M cannot be seen: those lines were never sent.

    The first checkpoint to fail, with none passed, is "not this job"; a failure after one has
    passed is "edited". Either verdict stays: every later line gets it too."""

    def __init__(self, record, overlap=0):
        self.plan = plan(record, overlap)
        self.chain = Chain()
        self.passed = 0
        self.failed = None
        self.why = ""

    def feed(self, line):
        """The verdict for this line, given before anything is done with it."""
        if self.failed:
            return self.failed
        n = self.chain.add(line)
        if n is None:                           # a blank line: whatever its place in the job is
            return PASS_OVER if self.chain.n <= self.plan.index else CONTINUE
        want = self.plan.checks.get(n)
        if want is not None:
            if want != self.chain.digest:
                self.failed = EDITED if self.passed else NOT_THIS_JOB
                self.why = ("line %d or one before it is not what was sent when the job stopped" % n if self.passed
                            else "this is not the job that stopped (it differs at or before line %d)" % n)
                return self.failed
            self.passed += 1
        return PASS_OVER if n < self.plan.index else RESUME if n == self.plan.index else CONTINUE


def to_dict(record):
    """The record as JSON-ready values, with the format version."""
    data = dict(record._asdict(), version=FORMAT, state=list(record.state),
                first_burn=list(record.first_burn) if record.first_burn else None,
                position=list(record.position) if record.position else None,
                seams=[[s.index, s.u, s.v, s.burning, s.digest, list(s.before)] for s in record.seams])
    return data


def _is_digest(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def from_dict(data):
    """A Record from to_dict's values. ValueError for another version or anything that does not
    hold together: a record that cannot be trusted is no record."""
    try:
        if data.get("version") != FORMAT:
            raise ValueError("resume record version %r, not %d" % (data.get("version"), FORMAT))
        seams = tuple(Seam(i, u, v, bool(burning), digest, State(*before))
                      for i, u, v, burning, digest, before in data["seams"])
        first = tuple(data["first_burn"]) if data["first_burn"] else None
        position = tuple(data["position"]) if data["position"] else None
        record = Record(data["sent"], data["sent_digest"], State(*data["state"]), data["floor"],
                        float(data["fraction"]), float(data["uncertainty"]), data["matched"], first, seams,
                        data["allowance"], data["reason"], position, dict(data["fingerprint"] or {}),
                        data["started"], data["stopped"])
        indexes = [s.index for s in seams]
        whole = [record.sent, record.floor, record.allowance] + indexes + ([first[0]] if first else [])
        sound = (all(type(i) is int for i in whole)
                 and indexes == sorted(set(indexes)) and all(0 <= i <= record.sent for i in indexes)
                 and -1 <= record.floor <= record.sent and 0.0 <= record.fraction < 1.0
                 and all(_is_digest(d) for d in [record.sent_digest] + [s.digest for s in seams])
                 and (first is None or (len(first) == 2 and 0 <= first[0] <= record.sent and _is_digest(first[1])))
                 and (position is None or len(position) == 2))
    except (AttributeError, KeyError, TypeError) as exception:
        raise ValueError("not a resume record: %s" % exception)
    if not sound:
        raise ValueError("the resume record does not hold together")
    return record


def save(path, record):
    """Write the record so that a reader sees the old file or the new one, never a part of one."""
    text = json.dumps(to_dict(record))          # before the file is touched: a failure here leaves all as it was
    temp = "%s.tmp" % path
    try:
        with open(temp, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    except Exception:
        try:
            os.remove(temp)
        except OSError:
            pass
        raise


def load(path):
    """The saved Record, or None if there is none, it cannot be read or it is another version:
    no record means no resume, which is always safe."""
    try:
        with open(path, encoding="utf-8") as handle:
            return from_dict(json.load(handle))
    except (OSError, ValueError):
        return None


def fingerprint_differences(a, b):
    """What changed between the set-up a job stopped in and the one now, in words; [] if nothing.
    A value missing on one side is a difference: an unknown is not a match."""
    a, b = a or {}, b or {}
    out = []
    for key in sorted(set(a) | set(b), key=str):
        if key not in b:
            out.append("%s was %r and is not known now" % (key, a[key]))
        elif key not in a:
            out.append("%s was not recorded and is now %r" % (key, b[key]))
        elif a[key] != b[key]:
            out.append("%s was %r and is now %r" % (key, a[key], b[key]))
    return out
