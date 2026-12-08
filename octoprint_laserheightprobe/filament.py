# coding=utf-8
"""Filament run-out for 3D prints streamed over USB to a Snapmaker 2.0.

The stock firmware watches the filament sensor only for jobs started at the touchscreen. A job
streamed by OctoPrint gets no pause and no message: the nozzle prints air. The sensor can still be
read (M119 prints "filament_extruder0: open|TRIGGERED"), and an optional patched firmware announces
changes by itself ("Filament OUT T0" / "Filament IN T0", docs/firmware/README.md).

This module holds everything that can be decided without OctoPrint:

- the parsers for those lines, for M114, M211 and M105;
- RunoutMonitor: when a stream of sensor readings means "the filament has run out";
- JobState: the job's modes, feed rate, extruder value and heater targets, followed from the lines
  that were sent, so a pause can put them back exactly;
- the G-code builders for the pause (retract, lift, park), the nozzle standby, unload, load and
  purge, and the way back (return above the pause point, lower, un-retract, restore). They are
  plain functions that return lines, and every number in a line is checked against the limits
  handed in;
- Controller: the order of things (OctoPrint's pause, then the park moves; the filament buttons;
  the standby timer; the resume). It talks to the plugin object it is given and imports nothing
  from OctoPrint.

Rules kept here:

- G27, M600, M25 and M76 are never sent (NEVER_SEND): on this firmware G27 parks outside the
  travel, and the other three are stubs for touchscreen jobs.
- A heater target is never set above the one the job had when it was paused.
- No extruder move is asked for below the firmware's cold-extrusion limit (170 C).
- Nothing moves unless a print is paused here for a filament change.
"""
from __future__ import absolute_import

import math
import re
import threading

EMPTY, LOADED, UNKNOWN = "empty", "loaded", "unknown"
RUNOUT, EMPTY_AT_START = "runout", "empty_at_start"
WORDS = ("TRIGGERED", "open")
# The firmware prints TRIGGERED when its cached sensor bit is 0, and a set bit means "filament
# present" (endstops.cpp M119, runout.h), so TRIGGERED should mean "no filament". Not yet seen
# with a real print head: "Filament is loaded now" on the card records which word it is.
DEFAULT_EMPTY_WORD = "TRIGGERED"
CAPABILITY_LINE = "Cap:FILAMENT_SENSOR_REPORT:1"
PRINT_HEAD = "3DP"                      # M1006's name for the single and the dual print head
TAG = "plugin:laserheightprobe-filament"
NEVER_SEND = ("G27", "M600", "M25", "M76")
# What a job file's line is not sent for, with a print head fitted (firmware 4.7.2).
JOB_CODES = {
    "M600": "on this firmware M600 is not a filament change: it only makes the firmware believe the "
            "filament is out, which pauses touchscreen jobs and nothing else",
    "M25": "on this firmware M25 asks the touchscreen to pause its own job, and is refused in a job "
           "streamed over USB",
    "M76": "on this firmware M76 asks the touchscreen to pause its own job, and is refused in a job "
           "streamed over USB",
}
FIRMWARE_MIN_EXTRUDE_C = 170.0          # EXTRUDE_MINTEMP in the firmware's Configuration.h
FIRMWARE_DEFAULT_FEED = 1500.0          # mm/min: Marlin's feed rate before any F word
MAX_NOZZLE_C = 300.0                    # no line asks for more, whatever the job had
Z_MARGIN = 1.0                          # mm the lift stays below the Z soft limit
POSITION_TOLERANCE = 0.05               # mm: M114 prints two decimals
UNLOAD_TIP_MM = 5.0                     # pushed out first, to soften the tip before pulling
PAUSE_WAIT_S = 180.0                    # for OctoPrint to report "paused" (the buffered moves finish first)
# How long a filament move (retract, lift and park, unload, load, purge) and a heat-up may take
# before they are reported as failed. Fixed, and not worked out from the lengths and feeds in the
# settings: the slowest move those allow (300 mm at 30 mm/min) takes longer than MOVE_TIMEOUT_S.
MOVE_TIMEOUT_S = 180.0
HEAT_TIMEOUT_S = 900.0
POLL_TIMEOUT_S = 15.0                   # an M119 with no answer is given up after this
TIMING_POLLS = 20


class FilamentError(ValueError):
    """A setting or a planned move was refused before it could reach the machine."""


# -- settings ---------------------------------------------------------------------

DEFAULTS = dict(
    # Off until three things are measured with the print head fitted: which M119 word means
    # "empty", what the polling costs, and the filament path lengths.
    filament_monitor=False,
    filament_poll_s=5.0,
    filament_confirm=2,
    filament_empty_word=DEFAULT_EMPTY_WORD,
    filament_polarity_learned=None,     # when "Filament is loaded now" was pressed
    filament_poll_ms=None,              # the idle timing test's mean, and when it was run
    filament_poll_timed=None,
    filament_lengths_set=False,         # the load and unload lengths were saved by hand
    filament_guard_codes=True,          # M600, M25, M76 from a job file are never sent
    filament_retract_mm=4.0,
    filament_retract_feed=1800,
    filament_lift_mm=10.0,
    filament_z_feed=600,
    filament_park_x=0.0,
    filament_park_y=0.0,
    filament_travel_feed=6000,
    filament_standby_temp=150.0,
    filament_standby_min=5.0,
    filament_unload_mm=80.0,
    filament_unload_feed=1500,
    filament_load_mm=60.0,
    filament_load_feed=300,
    filament_purge_mm=10.0,
    filament_purge_feed=150,
    filament_min_temp=FIRMWARE_MIN_EXTRUDE_C,
)
RANGES = dict(
    filament_poll_s=(1.0, 60.0),
    filament_confirm=(1, 10),
    filament_retract_mm=(0.0, 20.0),
    filament_retract_feed=(60, 6000),
    filament_lift_mm=(0.0, 50.0),
    filament_z_feed=(60, 3000),
    filament_park_x=(-50.0, 400.0),
    filament_park_y=(-50.0, 400.0),
    filament_travel_feed=(300, 12000),
    filament_standby_temp=(0.0, 200.0),
    filament_standby_min=(0.5, 120.0),
    filament_unload_mm=(0.0, 300.0),
    filament_unload_feed=(30, 3000),
    filament_load_mm=(0.0, 300.0),
    filament_load_feed=(30, 1200),
    filament_purge_mm=(1.0, 50.0),
    filament_purge_feed=(30, 600),
    filament_min_temp=(FIRMWARE_MIN_EXTRUDE_C, 280.0),
)
INTEGERS = ("filament_confirm", "filament_retract_feed", "filament_z_feed", "filament_travel_feed",
            "filament_unload_feed", "filament_load_feed", "filament_purge_feed")
BOOLEANS = ("filament_monitor", "filament_lengths_set", "filament_guard_codes")
# What the card's form may save. The "learned" and "timed" records are written by their buttons.
EDITABLE = tuple(sorted(RANGES)) + ("filament_monitor", "filament_guard_codes", "filament_empty_word")


def _finite(name, value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise FilamentError("%s is %r, which is not a number" % (name, value))
    if math.isnan(number) or math.isinf(number):
        raise FilamentError("%s is not a finite number" % name)
    return number


def _within(name, value, low, high):
    number = _finite(name, value)
    if not low <= number <= high:
        raise FilamentError("%s is %g. It must be from %g to %g" % (name, number, low, high))
    return number


def _boolean(value):
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def config(raw):
    """The checked filament settings, keyed without the "filament_" prefix. Raises FilamentError."""
    raw = dict(DEFAULTS, **dict((k, v) for k, v in (raw or {}).items() if k in DEFAULTS))
    out = {}
    for key, (low, high) in RANGES.items():
        number = _within(key, raw[key], low, high)
        out[key[9:]] = int(round(number)) if key in INTEGERS else number
    for key in BOOLEANS:
        out[key[9:]] = _boolean(raw[key])
    word = str(raw["filament_empty_word"] or "").strip()
    match = [w for w in WORDS if w.lower() == word.lower()]
    if not match:
        raise FilamentError("filament_empty_word is %r. It must be TRIGGERED or open" % raw["filament_empty_word"])
    out["empty_word"] = match[0]
    for key in ("filament_polarity_learned", "filament_poll_ms", "filament_poll_timed"):
        value = raw.get(key)
        out[key[9:]] = None if value in (None, "") else _finite(key, value)
    return out


def park_problem(cfg, limits):
    """Why the park position cannot be used with these soft limits, or None. `limits` is
    parse_m211()'s result; None (not read) is a problem of its own."""
    if not limits:
        return "the printer's soft limits are not known (M211)"
    for axis, value in (("x", cfg["park_x"]), ("y", cfg["park_y"])):
        low, high = limits[axis]
        if not low <= value <= high:
            return ("the park position %s %g is outside the printer's travel (%g to %g, from M211)"
                    % (axis.upper(), value, low, high))
    return None


# -- parsers ----------------------------------------------------------------------

_M119_RE = re.compile(r"^\s*(?:Recv:\s*)?filament_extruder(\d)\s*:\s*(open|TRIGGERED)\s*$")
_PUSHED_RE = re.compile(r"^(?:echo:)?Filament (OUT|IN) T(\d)$")
_TOOLHEAD_RE = re.compile(r"Tool Head:\s*([A-Za-z0-9 ]+?)\s*$")
_XYZ_RE = re.compile(r"X:\s*(-?\d+\.?\d*)\s+Y:\s*(-?\d+\.?\d*)\s+Z:\s*(-?\d+\.?\d*)")
_E_RE = re.compile(r"\bE:\s*(-?\d+\.?\d*)")
_M211_STATE_RE = re.compile(r"Soft endstops:\s*(On|Off)", re.I)
_M211_RE = {"lo": re.compile(r"Min:\s*X\s*(-?[\d.]+)\s*Y\s*(-?[\d.]+)\s*Z\s*(-?[\d.]+)"),
            "hi": re.compile(r"Max:\s*X\s*(-?[\d.]+)\s*Y\s*(-?[\d.]+)\s*Z\s*(-?[\d.]+)")}
_M105_RE = re.compile(r"\bT0?:\s*(-?\d+\.?\d*)\s*/\s*(-?\d+\.?\d*)")


def parse_m119(lines):
    """{extruder number: "open" | "TRIGGERED"} from an M119 reply ({} when it has no filament line)."""
    found = {}
    for line in lines or ():
        match = _M119_RE.match(line or "")
        if match:
            found[int(match.group(1))] = match.group(2)
    return found


def parse_pushed(line):
    """(extruder number, EMPTY | LOADED) from the patched firmware's "Filament OUT T0" /
    "Filament IN T0" (also M412's "echo:Filament IN T0"), or None for any other line."""
    match = _PUSHED_RE.match((line or "").strip())
    if not match:
        return None
    return int(match.group(2)), EMPTY if match.group(1) == "OUT" else LOADED


def word_state(word, empty_word):
    """An M119 word as EMPTY or LOADED, given which word means "empty"."""
    if word not in WORDS:
        return UNKNOWN
    return EMPTY if word == empty_word else LOADED


def other_word(word):
    return WORDS[1] if word == WORDS[0] else WORDS[0]


def parse_toolhead(line):
    match = _TOOLHEAD_RE.search((line or "").strip())
    return match.group(1).strip() if match else None


def is_print_head(toolhead):
    return bool(toolhead) and toolhead.strip().upper() == PRINT_HEAD


def parse_m114(lines):
    """dict(x, y, z, e) from the last M114 reply in `lines` (the part before "Count"), or None."""
    found = None
    for line in lines or ():
        if "Count" not in (line or ""):
            continue
        head = line.split("Count")[0]
        xyz, e = _XYZ_RE.search(head), _E_RE.search(head)
        if xyz:
            found = dict(x=float(xyz.group(1)), y=float(xyz.group(2)), z=float(xyz.group(3)),
                         e=float(e.group(1)) if e else None)
    return found


def parse_m211(lines):
    """dict(on, x=(low, high), y=..., z=...) from an M211 reply, or None."""
    text = " ".join(lines or ())
    low, high = _M211_RE["lo"].search(text), _M211_RE["hi"].search(text)
    if not low or not high:
        return None
    state = _M211_STATE_RE.search(text)
    lo, hi = [float(v) for v in low.groups()], [float(v) for v in high.groups()]
    if any(a > b for a, b in zip(lo, hi)):
        return None
    return dict(on=bool(state) and state.group(1).lower() == "on",
                x=(lo[0], hi[0]), y=(lo[1], hi[1]), z=(lo[2], hi[2]))


def parse_m105(lines):
    """(nozzle temperature, nozzle target) from the last M105 reply in `lines`, or None."""
    found = None
    for line in lines or ():
        match = _M105_RE.search(line or "")
        if match:
            found = (float(match.group(1)), float(match.group(2)))
    return found


# -- when readings mean "run out" -----------------------------------------------------

class RunoutMonitor(object):
    """Sensor readings in, at most one RUNOUT out per run-out.

    - Polled readings (M119): RUNOUT after `confirm` empty readings in a row. One "empty"
      followed by "loaded" is a blip and counts for nothing. A poll with no answer is neither.
    - Pushed lines (patched firmware): the firmware has already waited one second, so one
      "Filament OUT" is enough.
    - Nothing comes out unless the monitor is enabled, a job is printing and the print head is
      fitted.
    - It arms itself only once it has seen "loaded" in this job. A sensor that reads "empty"
      from the start (no working sensor, or the polarity setting is wrong) gives one
      EMPTY_AT_START, for a warning, and no pause.
    """

    def __init__(self, confirm=2):
        self.confirm = int(confirm)
        self.enabled = False
        self.printing = False
        self.print_head = False
        self.tool = 0
        self.state = UNKNOWN
        self.word = None
        self.at = None
        self.how = None
        self.empty_run = 0
        self.armed = False
        self.fired = False
        self.warned = False
        self.misses = 0

    def active(self):
        return bool(self.enabled and self.printing and self.print_head)

    def why_inactive(self):
        if not self.enabled:
            return "the monitor is switched off"
        if not self.print_head:
            return "the print head is not fitted"
        if not self.printing:
            return "nothing is printing"
        return ""

    def start_job(self):
        """A new job: what was read before it counts only if the firmware pushed it."""
        self.empty_run = 0
        self.fired = self.warned = False
        self.armed = self.how == "pushed" and self.state == LOADED

    def resumed(self, override=False):
        """The job goes on after a pause. With `override` (resumed although the sensor read
        empty) the monitor waits for a "loaded" reading before it can fire again."""
        self.empty_run = 0
        self.fired = False
        if override:
            self.armed = False
            self.warned = True

    def reading(self, state, at, how="m119", tool=0, word=None):
        """One reading. Returns RUNOUT, EMPTY_AT_START or None."""
        if tool != self.tool or state not in (EMPTY, LOADED):
            return None
        self.state, self.at, self.how, self.word = state, at, how, word
        if state == LOADED:
            self.empty_run = 0
            self.fired = False
            self.armed = True
            return None
        self.empty_run = self.confirm if how == "pushed" else self.empty_run + 1
        return self._decide()

    def check(self):
        """Between readings: a pushed "empty" stays true until the next line, so it is looked at
        again when a job starts or goes on."""
        if self.how == "pushed" and self.state == EMPTY:
            self.empty_run = max(self.empty_run, self.confirm)
            return self._decide()
        return None

    def missed(self):
        self.misses += 1

    def _decide(self):
        if not self.active() or self.fired:
            return None
        if not self.armed:
            if self.warned:
                return None
            self.warned = True
            return EMPTY_AT_START
        if self.empty_run >= self.confirm:
            self.fired = True
            return RUNOUT
        return None


# -- the job's modal state, from the lines that were sent ---------------------------

_WORD_RE = re.compile(r"([A-Za-z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")
_COMMENT_RE = re.compile(r"\(.*?\)|;.*$")


def words(line):
    """("G1", {"X": 1.0, ...}) from a G-code line, or (None, {}): comments, a line number and a
    checksum are dropped."""
    text = _COMMENT_RE.sub("", line or "").split("*")[0].strip()
    found = _WORD_RE.findall(text)
    if found and found[0][0].upper() == "N":
        found = found[1:]
    if not found:
        return None, {}
    letter, number = found[0][0].upper(), found[0][1]
    try:
        code = "%s%d" % (letter, int(float(number))) if float(number) == int(float(number)) \
            else "%s%s" % (letter, number)
    except ValueError:
        return None, {}
    params = {}
    for name, value in found[1:]:
        params[name.upper()] = float(value)
    return code, params


class JobState(object):
    """What the firmware's modes are, as far as the sent lines tell: positioning (G90 / G91),
    extrusion (M82 / M83), the last feed rate, the last E and X, Y, Z, the heater targets and the
    tool. None means "not seen". X, Y, Z and E are a cross-check for M114, which is the authority."""

    FIELDS = ("absolute", "e_absolute", "feed", "x", "y", "z", "e", "hotend_target", "bed_target", "tool")

    def __init__(self):
        self.absolute = True
        self.e_absolute = True
        self.feed = None
        self.x = self.y = self.z = self.e = None
        self.hotend_target = None
        self.bed_target = None
        self.tool = 0

    def copy(self):
        other = JobState()
        for name in self.FIELDS:
            setattr(other, name, getattr(self, name))
        return other

    def as_dict(self):
        return dict((name, getattr(self, name)) for name in self.FIELDS)

    def e_relative(self):
        """The firmware adds E to the current value when either M83 or G91 is in force."""
        return not self.e_absolute or not self.absolute

    def sent(self, line):
        code, params = words(line)
        if code is None:
            return
        if code == "G90":
            self.absolute = True
        elif code == "G91":
            self.absolute = False
        elif code == "M82":
            self.e_absolute = True
        elif code == "M83":
            self.e_absolute = False
        elif code in ("G0", "G1", "G2", "G3"):
            if "F" in params:
                self.feed = params["F"]
            for axis in "xyz":
                if axis.upper() in params:
                    self._move(axis, params[axis.upper()], not self.absolute)
            if "E" in params:
                self._move("e", params["E"], self.e_relative())
        elif code == "G92":
            given = [a for a in "xyze" if a.upper() in params]
            for axis in given or "xyze":
                setattr(self, axis, params[axis.upper()] if given else None)
        elif code == "G28":
            rest = _COMMENT_RE.sub("", line or "").upper().split("G28", 1)[-1]
            named = [a for a in "xyz" if a.upper() in rest]
            for axis in named or "xyz":
                setattr(self, axis, None)
        elif code in ("M104", "M109"):
            value = params.get("S", params.get("R") if code == "M109" else None)
            if value is not None and params.get("T", self.tool) == self.tool:
                self.hotend_target = value
        elif code in ("M140", "M190"):
            value = params.get("S", params.get("R") if code == "M190" else None)
            if value is not None:
                self.bed_target = value
        elif code[0] == "T" and code[1:].isdigit():
            self.tool = int(code[1:])

    def _move(self, axis, value, relative):
        if relative:
            now = getattr(self, axis)
            setattr(self, axis, None if now is None else now + value)
        else:
            setattr(self, axis, value)


# -- G-code builders ------------------------------------------------------------------

def _n(value, places=3):
    text = ("%.*f" % (places, value)).rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _feed(cfg, key):
    low, high = RANGES["filament_" + key]
    return int(round(_within(key, cfg[key], low, high)))


def _length(cfg, key):
    low, high = RANGES["filament_" + key]
    return _within(key, cfg[key], low, high)


def _axis(limits, axis, value, what):
    """`value` checked against the soft limit of `axis`, or FilamentError."""
    if not limits or axis not in limits:
        raise FilamentError("the printer's soft limits are not known (M211), so no move is planned")
    low, high = limits[axis]
    number = _finite(what, value)
    if not low - 1e-6 <= number <= high + 1e-6:
        raise FilamentError("%s %s %g is outside the printer's travel (%g to %g, from M211)"
                            % (what, axis.upper(), number, low, high))
    return number


def never_sent(lines):
    """The lines, after checking that none is a command this plugin must never send."""
    for line in lines:
        code, _ = words(line)
        if code in NEVER_SEND:
            raise FilamentError("refusing to send %s: it is not safe on this firmware" % code)
    return list(lines)


def pause_plan(position, limits, cfg, hot):
    """The moves after OctoPrint has paused and M400 / M114 gave `position`: relative extrusion,
    a retract (only with the nozzle hot enough to extrude), a lift that stays Z_MARGIN below the
    Z soft limit, and the park position. Returns dict(lines, lift_z, retracted, park, notes).

    The lift is an absolute move to a height worked out here, not "G91, G1 Z10, G90": the clamp
    is then a number that can be checked against the limit, and a line sent twice cannot lift
    twice. A park position outside the limits is left out (with a note), not clamped."""
    notes = []
    for axis in "xyz":
        _axis(limits, axis, position[axis], "the head's position")
    lines = ["G90", "M83"]
    retract = _length(cfg, "retract_mm")
    retracted = 0.0
    if retract > 0 and hot:
        lines.append("G1 E-%s F%d" % (_n(retract, 5), _feed(cfg, "retract_feed")))
        retracted = retract
    elif retract > 0:
        notes.append("no retract: the nozzle is below %g C" % cfg["min_temp"])
    top = limits["z"][1] - Z_MARGIN
    lift_z = max(position["z"], min(position["z"] + _length(cfg, "lift_mm"), top))
    if lift_z > position["z"] + 1e-6:
        lines.append("G1 Z%s F%d" % (_n(_axis(limits, "z", lift_z, "the lift")), _feed(cfg, "z_feed")))
        if lift_z < position["z"] + cfg["lift_mm"] - 1e-6:
            notes.append("the lift is %.2f mm, not %g: the head is near the top of its travel"
                         % (lift_z - position["z"], cfg["lift_mm"]))
    else:
        lift_z = position["z"]
        if cfg["lift_mm"] > 0:
            notes.append("no lift: the head is at the top of its travel")
    park = None
    problem = park_problem(cfg, limits)
    if problem is None:
        park = (cfg["park_x"], cfg["park_y"])
        lines.append("G1 X%s Y%s F%d" % (_n(park[0]), _n(park[1]), _feed(cfg, "travel_feed")))
    else:
        notes.append("not parked: %s" % problem)
    return dict(lines=never_sent(lines), lift_z=lift_z, retracted=retracted, park=park, notes=notes)


def job_target(job, reported=None):
    """The nozzle target to go back to: the last one the job's own lines set, or what the printer
    reported at the pause when the plugin saw no such line; the lower of the two when both are
    known, so nothing here ever raises a target."""
    known = [t for t in (job.hotend_target if job else None, reported) if t is not None and t > 0]
    return min(known) if known else None


def standby_lines(cfg, saved_target):
    """The nozzle down to the standby temperature while the print waits, or [] when that would
    not lower it (no target known, or the standby is not below it)."""
    low, high = RANGES["filament_standby_temp"]
    standby = _within("standby_temp", cfg["standby_temp"], low, high)
    if saved_target is None or standby >= saved_target:
        return []
    return ["M104 S%s" % _n(standby, 1)]


def restore_lines(saved_target):
    """Back to the job's own nozzle target, and wait. Refused when the plugin knows no target."""
    if saved_target is None:
        raise FilamentError("the nozzle target of this job is not known, so the nozzle cannot be reheated")
    return ["M109 S%s" % _n(_within("the nozzle target", saved_target, 0.0, MAX_NOZZLE_C), 1)]


def reheat_lines(cfg, saved_target):
    """The same, before filament is moved: also refused when the job's target itself is below
    the cold-extrusion limit."""
    lines = restore_lines(saved_target)
    if saved_target < cfg["min_temp"]:
        raise FilamentError("the job's nozzle target is %g C, below the %g C needed to move filament"
                            % (saved_target, cfg["min_temp"]))
    return lines


def hot_enough(cfg, actual):
    """None when filament may be moved at this nozzle temperature, else why not."""
    if actual is None:
        return "the nozzle temperature could not be read"
    if actual < cfg["min_temp"]:
        return ("the nozzle is at %.0f C, below the %g C needed to move filament (the firmware refuses "
                "colder moves too)" % (actual, cfg["min_temp"]))
    return None


def _extrude(cfg, moves):
    lines = ["M83"]
    for length, feed in moves:
        if abs(length) > 1e-9:
            lines.append("G1 E%s F%d" % (_n(length, 5), feed))
    return never_sent(lines)


def unload_lines(cfg):
    """Push a little to soften the tip, then pull the filament out."""
    return _extrude(cfg, [(UNLOAD_TIP_MM if cfg["unload_mm"] > 0 else 0.0, _feed(cfg, "purge_feed")),
                          (-_length(cfg, "unload_mm"), _feed(cfg, "unload_feed"))])


def load_lines(cfg):
    return _extrude(cfg, [(_length(cfg, "load_mm"), _feed(cfg, "load_feed"))])


def purge_lines(cfg):
    return _extrude(cfg, [(_length(cfg, "purge_mm"), _feed(cfg, "purge_feed"))])


def resume_plan(hold, cfg, limits):
    """The way back, from what the pause stored in `hold`. All moves are absolute, so the lines
    are right wherever the head stands now: up to the parked height, across to above the pause
    point, down, un-retract; then the extruder value, feed rate, positioning mode and extrusion
    mode exactly as the job had them. Returns dict(lines, notes).

    The nozzle is reheated first (M109 to the job's own target) when the standby cooled it. The
    extruder is moved only when the nozzle is known to be hot enough."""
    notes = []
    origin, job = hold.origin, hold.job
    for axis in "xyz":
        _axis(limits, axis, origin[axis], "the pause point")
    lines = []
    e_ok = bool(hold.hot) and not hold.cooled
    if hold.cooled and hold.saved_target is not None:
        lines += restore_lines(hold.saved_target)
        e_ok = hold.saved_target >= cfg["min_temp"]
    lines += ["G90", "M83"]
    pending = hold.retracted
    retract = _length(cfg, "retract_mm")
    if e_ok and pending <= 0 and retract > 0:
        lines.append("G1 E-%s F%d" % (_n(retract, 5), _feed(cfg, "retract_feed")))   # what a purge left
        pending = retract
    lift_z = _axis(limits, "z", max(hold.lift_z, origin["z"]), "the parked height")
    z_feed = _feed(cfg, "z_feed")
    lines.append("G1 Z%s F%d" % (_n(lift_z), z_feed))
    lines.append("G1 X%s Y%s F%d" % (_n(origin["x"]), _n(origin["y"]), _feed(cfg, "travel_feed")))
    lines.append("G1 Z%s F%d" % (_n(origin["z"]), z_feed))
    if pending > 0 and e_ok:
        lines.append("G1 E%s F%d" % (_n(pending, 5), _feed(cfg, "retract_feed")))
    elif pending > 0:
        notes.append("the %.1f mm retract was not undone: the nozzle is not known to be hot enough" % pending)
    if origin.get("e") is not None:
        lines.append("G92 E%s" % _n(_finite("the extruder value", origin["e"]), 5))
    if job.feed is not None and job.feed > 0:
        lines.append("G1 F%s" % _n(_finite("the feed rate", job.feed)))
    else:
        lines.append("G1 F%s" % _n(FIRMWARE_DEFAULT_FEED))
        notes.append("the job had set no feed rate yet: the firmware's default (F%d) is put back"
                     % FIRMWARE_DEFAULT_FEED)
    # The positioning mode first and the extrusion mode last: on newer Marlin G90 / G91 also set
    # the extrusion mode, on this firmware they do not, and this order is right for both.
    lines.append("G90" if job.absolute else "G91")
    lines.append("M82" if job.e_absolute else "M83")
    return dict(lines=never_sent(lines), notes=notes)


# -- the pause in progress -----------------------------------------------------------

class Hold(object):
    """A print paused here for a filament change, and everything needed to undo it."""

    def __init__(self, reason, since):
        self.reason = reason                # "runout", "m600" or "button"
        self.since = since
        self.phase = "pausing"              # pausing -> parking -> parked
        self.origin = None                  # dict(x, y, z, e): where the print stopped
        self.job = None                     # JobState at the pause
        self.limits = None
        self.lift_z = None
        self.park = None                    # (x, y), or None when the head could not be parked
        self.retracted = 0.0                # mm the filament stands retracted now
        self.saved_target = None            # the job's nozzle target
        self.bed_target = None
        self.hot = False                    # the nozzle is hot enough to move filament
        self.cooled = False                 # the standby temperature was applied
        self.standby_at = None
        self.error = None
        self.notes = []
        self.changed = False                # a filament button was used
        self.asked = False                  # the card's Resume was pressed (its checks were made)
        self.override = False               # ... although the sensor read empty

    def expected(self):
        """Where M114 should find the head while it waits."""
        if self.origin is None:
            return None
        x, y = self.park if self.park else (self.origin["x"], self.origin["y"])
        return dict(x=x, y=y, z=self.lift_z if self.lift_z is not None else self.origin["z"])


REASONS = {"runout": "the filament ran out", "m600": "the job asked for a filament change (M600)",
           "button": "Change filament was pressed"}


class Controller(object):
    """The order of things. `plugin` is the OctoPrint plugin object (or anything with the same
    few members): _printer, _bridge, _clock, _config(), _store(), _log_line(), _plugin_manager,
    _identifier, _detected, and optionally _event_bus.

    Threads: the received / sent / queuing hooks run in OctoPrint's serial threads and never wait
    for the printer. Whatever waits (the pause moves, heating, the buttons) runs through
    `spawn`, a thread of its own. The lock guards the hold; OctoPrint is never called with it held."""

    def __init__(self, plugin, spawn=None):
        self.p = plugin
        self.spawn = spawn or self._thread
        self.job = JobState()
        self.monitor = RunoutMonitor()
        self.capability = False             # the firmware pushes "Filament OUT / IN" lines
        self.head_seen = None               # from a "Tool Head:" line, when the plugin has not detected
        self.hold = None
        self.busy = None                    # the action running now
        self.message = ""
        self.error = None
        self.limits = None                  # the print head's soft limits, once read
        self.polls = dict(n=0, last_ms=None, total_ms=0.0, max_ms=None, wait_max_ms=None, missed=0)
        self._lock = threading.RLock()
        self._poll = None                   # dict(asked, sent) while an M119 is out
        self._next_poll = 0.0
        self._told = set()                  # once-per-job notices
        self._scripts = None                # (when read, OctoPrint's non-empty pause / resume scripts)
        self._ask_head = False              # a job started before the plugin knew what is fitted

    # -- the plugin's side ----------------------------------------------------------

    def _now(self):
        return self.p._clock.time()

    def _thread(self, target, name):
        threading.Thread(target=target, name="laserheightprobe-filament-" + name, daemon=True).start()

    def _say(self, text):
        self.message = text
        self.p._log_line("Filament: " + text)

    def _notify(self, level, title, text):
        self.p._plugin_manager.send_plugin_message(
            self.p._identifier, dict(type="filament", level=level, title=title, message=text))

    def _fire(self, reason):
        """OctoPrint's own "FilamentChange" event (the one it fires for an M600 it sends), so
        notification plugins that listen for it tell the user. The pause itself also fires
        OctoPrint's PrintPaused."""
        bus = getattr(self.p, "_event_bus", None)
        if bus is None:
            return
        try:
            bus.fire("FilamentChange", dict(plugin=self.p._identifier, reason=reason))
        except Exception:                                    # noqa: BLE001 - a notification never stops the pause
            pass

    def raw(self):
        return self.p._config()

    def cfg(self):
        return config(self.raw())

    def head(self):
        return (getattr(self.p, "_detected", None) or {}).get("toolhead") or self.head_seen

    def temps(self):
        """(nozzle temperature, nozzle target) as OctoPrint last read them, or (None, None)."""
        try:
            tool = (self.p._printer.get_current_temperatures() or {}).get("tool0") or {}
            return tool.get("actual"), tool.get("target")
        except Exception:                                    # noqa: BLE001
            return None, None

    def _is(self, name):
        try:
            check = getattr(self.p._printer, name, None)
            return bool(check()) if check is not None else False
        except Exception:                                    # noqa: BLE001
            return False

    def printing(self):
        """A job is streaming: not paused, and not on its way into a pause or out of the job."""
        return self._is("is_printing") and not (self._is("is_paused") or self._is("is_pausing")
                                                or self._is("is_cancelling") or self._is("is_finishing"))

    def paused(self):
        return self._is("is_paused")

    def _send(self, lines):
        self.p._printer.commands(never_sent(lines), tags={TAG})

    def _run(self, lines, timeout):
        return self.p._bridge.run(never_sent(lines), timeout)

    def _job_hold(self, value):
        """OctoPrint's "job on hold", taken only while lines of ours are on their way: a Resume
        pressed in OctoPrint in that moment waits in its queue (with the way back that on_script
        gave it) until our lines have run, so the two can never interleave."""
        try:
            return self.p._printer.set_job_on_hold(value) is not False     # False: OctoPrint did not take it
        except Exception as exception:                       # noqa: BLE001
            self.p._log_line("Filament: could not %s the job hold: %s" % ("take" if value else "release", exception))
            return False

    # -- the hooks (serial threads: quick, no waiting) -------------------------------

    def on_sent(self, cmd):
        if not cmd:
            return
        self.job.sent(cmd)
        poll = self._poll
        if poll is not None and poll["sent"] is None and cmd.strip().upper() == "M119":
            poll["sent"] = self._now()

    def on_received(self, line):
        if not line:
            return
        text = line.strip()
        if text == CAPABILITY_LINE:
            if not self.capability:
                self.capability = True
                self.spawn(self._ask_pushed_state, "m412")
            return
        if "Tool Head:" in text:
            self.head_seen = parse_toolhead(text) or self.head_seen
            return
        pushed = parse_pushed(text)
        if pushed is not None:
            self.capability = True
            self._reading(pushed[1], "pushed", pushed[0], None)
            return
        if "filament_extruder" in text:
            found = parse_m119([text])
            for tool, word in found.items():
                if tool == self.monitor.tool:
                    self._poll_answered()
                    try:
                        empty_word = self.cfg()["empty_word"]
                    except FilamentError:
                        empty_word = DEFAULT_EMPTY_WORD
                    if not self.capability:              # the pushed lines are the better source
                        self._reading(word_state(word, empty_word), "m119", tool, word)
                    else:
                        self.monitor.word = word

    def on_queuing(self, cmd, gcode, tags):
        """A job file's M600, M25 or M76 with the print head fitted: never sent. M600 starts the
        filament change. M25 pauses the job the way OctoPrint itself would (when M25 is one of
        its "pausing commands"). M76 is dropped. Lines the user types are not touched."""
        if gcode not in JOB_CODES or "source:file" not in (tags or ()):
            return None
        if not is_print_head(self.head()):
            return None
        try:
            if not _boolean(self.raw().get("filament_guard_codes")):
                return None
        except Exception:                                    # noqa: BLE001
            pass
        line_no = next((t.split(":", 1)[1] for t in tags if t.startswith("fileline:")), "?")
        what = "dropped"
        if gcode == "M600":
            what = "started a filament change instead"
            self._pause_now()
            self.spawn(lambda: self._pause_flow("m600"), "pause")
        elif gcode == "M25" and "M25" in self._pausing_commands():
            what = "paused the job in OctoPrint instead"
            self._pause_now()
        text = "%s on line %s of the job was not sent to the printer (%s): %s." % (gcode, line_no, JOB_CODES[gcode], what)
        self.p._log_line("Filament: " + text)
        if gcode not in self._told:
            self._told.add(gcode)
            self._notify("notice", "%s was not sent" % gcode, text)
        return (None,)

    def _pausing_commands(self):
        try:
            found = self.p._settings.global_get(["serial", "pausingCommands"])
        except Exception:                                    # noqa: BLE001
            found = None
        return ["M0", "M1", "M25"] if found is None else list(found)     # OctoPrint's default

    def _pause_now(self):
        """Pause from inside the queuing hook, as OctoPrint does for its own pausing commands:
        the state changes before the next line of the file can be read."""
        try:
            self.p._printer.pause_print()
        except Exception as exception:                       # noqa: BLE001
            self.p._log_line("Filament: could not pause the job: %s" % exception)

    def on_script(self, script_type, name):
        """OctoPrint is about to send its "beforePrintResumed" script, which it does for every
        resume, whoever asked. While a print is held here, the way back is handed to OctoPrint as
        that script's last lines: they are queued in front of the job's next line, so the head
        cannot go from the park position straight into the print. Returns (prefix, postfix) or None."""
        if script_type != "gcode" or name != "beforePrintResumed":
            return None
        plan = None
        with self._lock:
            hold = self.hold
            if hold is None:
                return None
            if hold.origin is None or hold.phase == "pausing":
                # nothing has moved yet: the pause flow sees the hold gone and stops
                self.hold = None
                self._after_resume(hold, [], "before the head was parked")
                return None
            try:
                plan = resume_plan(hold, self.cfg(), hold.limits)
            except Exception as exception:                   # noqa: BLE001
                self.error = "cannot work out the way back: %s" % exception
            else:
                self.hold = None
                self._after_resume(hold, plan["notes"], None)
        if plan is None:
            self.spawn(self._repause, "repause")             # the hold stays: the head has not gone back
            return None
        return None, plan["lines"]

    def _after_resume(self, hold, notes, early):
        asked = hold.asked
        self.monitor.resumed(override=hold.override)
        self.error = None
        text = "The print goes on%s." % (" (%s)" % early if early else
                                         ": back above the pause point, down, and the job's modes restored")
        if notes:
            text += " Note: %s." % "; ".join(notes)
        if not asked:
            text += (" It was resumed with OctoPrint's own Resume, so the sensor and the head's position were "
                     "not checked first")
            if self.monitor.state == EMPTY:
                text += ", and the sensor reads empty: the print will pause again"
            text += "."
        self.message = text
        self.p._log_line("Filament: " + text)

    def _repause(self):
        """The way back could not be worked out and OctoPrint is resuming: stop it again."""
        try:
            self.p._printer.pause_print()
        finally:
            self._notify("error", "Filament: could not resume", "%s. The print was paused again; the head has "
                         "not gone back. Check the Filament card." % (self.error or "The way back is not known"))

    def on_event(self, event, payload=None):
        if event == "Disconnected":
            self.capability = False
            self.head_seen = None
            self.limits = None
        if event == "PrintStarted":
            self._told = set()
            self.error = None
            self.polls = dict(n=0, last_ms=None, total_ms=0.0, max_ms=None, wait_max_ms=None, missed=0)
            self.monitor.start_job()
            self._scripts = None
            self._next_poll = 0.0
            self._ask_head = self.head() is None             # asked for by the next tick (M1006, read-only)
        elif event == "PrintResumed":
            with self._lock:
                hold = self.hold
                if hold is not None and hold.phase == "pausing":
                    self.hold = hold = None                  # nothing had moved: the pause flow stops
            if hold is not None:
                # OctoPrint resumed without asking for the resume script: the head is still parked
                self.error = "OctoPrint resumed the print without running the way back"
                self.spawn(self._repause, "repause")
        elif event in ("PrintCancelled", "PrintFailed", "PrintDone", "Disconnected", "Error"):
            with self._lock:
                hold, self.hold = self.hold, None
            if hold is not None:
                self._ended(event, hold)

    def _ended(self, event, hold):
        """The job ended while it was held here. Heaters off (OctoPrint's own cancel script does
        the same; this covers a script the user emptied), and no move: the head stays parked.
        A job that ended before the pause had moved anything (cancelled by the bed mesh guard or
        by hand in that moment) gets the heater lines and a line in the log, and no message of its
        own: whoever ended the print has said why, and there is no parked head to tell about."""
        where = hold.expected()
        how = "cancelled" if event in ("PrintCancelled", "PrintFailed") else "ended (%s)" % event
        if where is None:
            text = "The print was %s before the filament change began: nothing was moved. " % how
        else:
            text = "The print was %s while paused for a filament change. " % how
        if event not in ("Disconnected", "Error"):
            try:
                self._send(["M104 S0", "M140 S0"])
                text += "Heaters are off. "
            except Exception as exception:                   # noqa: BLE001
                text += "The heater-off lines could not be sent (%s). " % exception
        if where is None:
            self._say(text.strip())
            return
        text += "The head was not moved: it stays at X%s Y%s Z%s." % (_n(where["x"]), _n(where["y"]), _n(where["z"]))
        self._say(text)
        self._notify("notice", "Filament pause ended", text)

    def shutdown(self):
        """OctoPrint is stopping while a print waits here: the standby timer dies with it, so the
        nozzle goes to standby now."""
        with self._lock:
            hold = self.hold
        if hold is None or hold.cooled or hold.phase != "parked":
            return False
        try:
            lines = standby_lines(self.cfg(), hold.saved_target)
        except FilamentError:
            lines = []
        if lines:
            hold.cooled = True
            self._send(lines)
        return bool(lines)

    # -- readings ---------------------------------------------------------------------

    def _reading(self, state, how, tool, word):
        self._outcome(self.monitor.reading(state, self._now(), how=how, tool=tool, word=word))

    def _outcome(self, outcome):
        if outcome == RUNOUT:
            self.spawn(lambda: self._pause_flow("runout"), "pause")
        elif outcome == EMPTY_AT_START:
            text = ("The filament sensor reads \"empty\" although no filament has been seen in this print. "
                    "The print is NOT paused: the run-out monitor stays quiet until the sensor has read "
                    "\"loaded\" once. If filament is loaded, the head may have no working sensor, or the "
                    "setting for which word means \"empty\" is wrong (Filament card, \"Filament is loaded now\").")
            self._say(text)
            self._notify("notice", "Filament sensor reads empty", text)

    def _poll_answered(self):
        poll, self._poll = self._poll, None
        if poll is None:
            return
        now = self._now()
        took = (now - (poll["sent"] if poll["sent"] is not None else poll["asked"])) * 1000.0
        waited = ((poll["sent"] - poll["asked"]) * 1000.0) if poll["sent"] is not None else 0.0
        s = self.polls
        s["n"] += 1
        s["last_ms"] = took
        s["total_ms"] += took
        s["max_ms"] = took if s["max_ms"] is None else max(s["max_ms"], took)
        s["wait_max_ms"] = waited if s["wait_max_ms"] is None else max(s["wait_max_ms"], waited)
        if poll.get("done") is not None:
            poll["done"].append(took)

    def _ask(self, done=None):
        """One M119, by itself (no M400: that would stall a print). Never a second while the first
        is out."""
        if self._poll is not None:
            return False
        self._poll = dict(asked=self._now(), sent=None, done=done)
        try:
            self._send(["M119"])
        except Exception:                                    # noqa: BLE001
            self._poll = None
            raise
        return True

    def _ask_pushed_state(self):
        """Patched firmware: M412 without a parameter also prints the current sensor state."""
        try:
            if not self.printing():
                self._send(["M412"])
        except Exception as exception:                       # noqa: BLE001
            self.p._log_line("Filament: could not ask for the sensor state (M412): %s" % exception)

    def tick(self):
        """About once a second, from a thread of its own (never a serial thread): decide whether
        an M119 is due, give up a poll that got no answer, look at a pushed "empty" again, and
        let the nozzle go to standby when its time has come."""
        now = self._now()
        try:
            cfg = self.cfg()
        except FilamentError:
            cfg = None
        if self._ask_head:
            self._ask_head = False
            if self.head() is None:
                self._send(["M1006"])
        printing, head_ok = self.printing(), is_print_head(self.head())
        m = self.monitor
        m.enabled, m.printing, m.print_head = bool(cfg and cfg["monitor"]), printing, head_ok
        m.tool = self.job.tool if self.job.tool in (0, 1) else 0
        if cfg is not None:
            m.confirm = cfg["confirm"]
        with self._lock:
            hold = self.hold
        waiting = hold is not None and hold.phase == "parked" and self.paused() and self.busy is None
        poll = self._poll
        if poll is not None and now - poll["asked"] > POLL_TIMEOUT_S:
            self._poll = None
            self.polls["missed"] += 1
            m.missed()
        elif poll is None and cfg is not None and head_ok and not self.capability \
                and ((m.enabled and printing) or waiting) and now >= self._next_poll:
            self._next_poll = now + cfg["poll_s"]
            try:
                self._ask()
            except Exception as exception:                   # noqa: BLE001
                self.p._log_line("Filament: could not send M119: %s" % exception)
        if self.capability:
            self._outcome(m.check())
        if waiting and cfg is not None:
            self._standby(hold, cfg, now)

    def _standby(self, hold, cfg, now):
        with self._lock:
            if self.hold is not hold or hold.cooled or hold.standby_at is None or now < hold.standby_at:
                return
            hold.standby_at = None
            lines = standby_lines(cfg, hold.saved_target)
            hold.cooled = bool(lines)       # set before the line goes out: a resume from now on reheats
        if not lines:
            return
        self._send(lines)
        self._say("The nozzle goes to its standby temperature, %g C, after %g minutes of waiting; the bed "
                  "stays as it is. Any filament button, and Resume, reheat it to %g C first."
                  % (cfg["standby_temp"], cfg["standby_min"], hold.saved_target))
        with self._lock:
            gone = self.hold is not hold
        if gone:                            # resumed in the same moment: the job's target again
            self._send(["M104 S%s" % _n(hold.saved_target, 1)])

    # -- the pause ----------------------------------------------------------------------

    def _claim(self, name):
        with self._lock:
            if self.busy is not None:
                raise FilamentError("busy: %s is still running" % self.busy)
            self.busy = name

    def _pause_flow(self, reason):
        with self._lock:
            if self.hold is not None or self.busy is not None:
                self.monitor.fired = False                   # not started: the next reading asks again
                return
            hold = self.hold = Hold(reason, self._now())
            self.busy = "pause"
        self.error = None
        try:
            self._pause(hold, reason)
        except Exception as exception:                       # noqa: BLE001
            # asked before the lock is taken: is there still a job that is printing, pausing or paused
            over = not (self.printing() or self._is("is_pausing") or self.paused())
            with self._lock:
                mine = self.hold is hold
                if mine and hold.origin is None:
                    self.hold = None                         # nothing moved: a plain OctoPrint pause
                elif mine:
                    hold.phase, hold.error = "parked", str(exception)
            if mine and over and hold.origin is None:
                # cancelled, failed or finished in the moment the pause was asked for (the bed mesh
                # guard's cancel, say): there is no paused print to send anyone to look at
                self._say("The print ended before it could be paused for the filament change (%s): nothing was "
                          "moved." % exception)
            elif mine:
                self.error = "The pause did not go as planned: %s" % exception
                self._say(self.error)
                self._notify("error", "Filament pause: check the printer", "%s. The print is paused in OctoPrint%s."
                             % (self.error, "; the head was not moved" if hold.origin is None else ""))
        finally:
            self.busy = None

    def _pause(self, hold, reason):
        printer = self.p._printer
        why = REASONS.get(reason, reason)
        self._say("Pausing the print: %s." % why)
        self._fire(reason)
        if not self.paused():
            if not self._is("is_printing"):
                raise FilamentError("nothing is printing any more")
            printer.pause_print()
        deadline = self._now() + PAUSE_WAIT_S
        while not self.paused():
            if self._now() > deadline:
                raise FilamentError("OctoPrint did not report the print as paused within %d s" % PAUSE_WAIT_S)
            if not self._is("is_printing"):
                raise FilamentError("the print ended before it could be paused")
            self.p._clock.sleep(0.2)
        held = self._job_hold(True)
        try:
            self._park(hold, reason, why)
        finally:
            if held:
                self._job_hold(False)

    def _park(self, hold, reason, why):
        with self._lock:
            if self.hold is not hold:
                return                                       # resumed already
        job = self.job.copy()
        scripts = self.user_scripts()
        if scripts:
            self._notify("notice", "OctoPrint's own pause scripts are not empty",
                         "OctoPrint's GCODE script%s %s %s not empty and run%s as well as this plugin's moves. "
                         "If they move the head or the extruder, the two will fight: empty them (Settings, GCODE "
                         "Scripts) while the filament monitor is in use."
                         % ("s" if len(scripts) > 1 else "", " and ".join(scripts),
                            "are" if len(scripts) > 1 else "is", "" if len(scripts) > 1 else "s"))
        reply = self._run(["M211"], MOVE_TIMEOUT_S)          # the bridge adds M400 and M114
        position, limits = parse_m114(reply), parse_m211(reply)
        if position is None:
            raise FilamentError("the printer did not report its position (M114)")
        if is_print_head(self.head()) and limits:
            self.limits = limits
        cfg = self.cfg()
        actual, reported = self.temps()
        hold.saved_target = job_target(job, reported)
        hold.bed_target = job.bed_target
        hold.hot = hot_enough(cfg, actual) is None
        hold.notes = self._cross_check(position, job)
        plan = pause_plan(position, limits, cfg, hold.hot)
        still_paused = self.paused()                         # asked before the lock is taken
        with self._lock:
            if self.hold is not hold:
                return                                       # resumed before anything moved
            if not still_paused:
                # cancelled while the limits were read: OctoPrint changes the print's state at once
                # and tells plugins a moment later (its event queue), so the hold is still in place
                raise FilamentError("the print is no longer paused")
            hold.origin, hold.job, hold.limits = position, job, limits
            hold.lift_z, hold.park, hold.retracted = plan["lift_z"], plan["park"], plan["retracted"]
            hold.notes += plan["notes"]
            hold.phase = "parking"
        reply = self._run(plan["lines"], MOVE_TIMEOUT_S)
        at, want = parse_m114(reply), hold.expected()
        if at is None or any(abs(at[a] - want[a]) > POSITION_TOLERANCE for a in "xyz"):
            hold.notes.append("the head reports X%s Y%s Z%s, not the park position"
                              % tuple(_n(at[a]) if at else "?" for a in "xyz"))
        with self._lock:
            if self.hold is not hold:
                return
            hold.phase = "parked"
            hold.standby_at = self._now() + cfg["standby_min"] * 60.0
        self._next_poll = 0.0
        text = ("Paused because %s. The head is %s at X%s Y%s Z%s (the print stopped at X%s Y%s Z%s)%s. "
                "The bed stays at its temperature; %s."
                % (why, "parked" if hold.park else "lifted", _n(want["x"]), _n(want["y"]), _n(want["z"]),
                   _n(position["x"]), _n(position["y"]), _n(position["z"]),
                   ", filament retracted %g mm" % hold.retracted if hold.retracted else "",
                   "the nozzle goes from %g C to %g C after %g minutes" % (hold.saved_target, cfg["standby_temp"],
                                                                         cfg["standby_min"])
                   if standby_lines(cfg, hold.saved_target) else "the nozzle stays as it is"))
        if hold.notes:
            text += " Note: %s." % "; ".join(hold.notes)
        self._say(text)
        self._notify("error" if reason == "runout" else "notice",
                     "Filament run-out: change the filament" if reason == "runout" else "Ready for the filament change",
                     text + " Use the Filament card (OctoBurn tab, Printing): Unload, Load, Purge, then Resume there.")

    def _cross_check(self, position, job):
        """M114 prints two decimals. Where the job's own last value agrees with it, the exact
        value is used; where it does not, M114 stands and the difference is noted."""
        notes = []
        for axis in "xyze":
            seen, sent = position.get(axis), getattr(job, axis)
            if seen is None or sent is None:
                continue
            if abs(seen - sent) <= 0.0051:
                position[axis] = sent
            elif axis == "e" or job.absolute:
                notes.append("%s is %s by M114 and %s by the job's last line: M114 is used"
                             % (axis.upper(), _n(seen, 5), _n(sent, 5)))
        return notes

    def user_scripts(self):
        """OctoPrint's own pause and resume GCODE scripts that are not empty (looked at again at
        most once a minute, and at the start of every job)."""
        now = self._now()
        if self._scripts is not None and 0 <= now - self._scripts[0] < 60.0:
            return list(self._scripts[1])
        found = []
        store = getattr(getattr(self.p, "_settings", None), "settings", None)
        for name in ("afterPrintPaused", "beforePrintResumed"):
            try:
                text = store.loadScript("gcode", name, source=True)
            except Exception:                                # noqa: BLE001
                text = None
            if text and any(l.strip() and not l.strip().startswith(";") for l in str(text).splitlines()):
                found.append(name)
        self._scripts = (now, found)
        return list(found)

    # -- the buttons ----------------------------------------------------------------------

    def _need_print_head(self):
        head = self.head()
        if head is None:
            raise FilamentError("it is not known what is fitted: press Detect while nothing is printing")
        if not is_print_head(head):
            raise FilamentError("the print head is not fitted (the printer reports \"%s\")" % head)

    def change(self):
        """Change filament, during a print: the same pause as a run-out."""
        self._need_print_head()
        self.cfg()
        if not (self.printing() or self.paused()):
            raise FilamentError("nothing is printing")
        with self._lock:
            if self.hold is not None:
                raise FilamentError("the print is already paused for a filament change")
            if self.busy is not None:
                raise FilamentError("busy: %s is still running" % self.busy)
        self.spawn(lambda: self._pause_flow("button"), "pause")
        return dict(started="pause")

    def _parked(self):
        with self._lock:
            hold = self.hold
            if hold is None:
                raise FilamentError("no print is paused here for a filament change")
            if hold.phase != "parked":
                raise FilamentError("the pause is still in progress")
            return hold

    def move_filament(self, what):
        """Unload, Load or Purge, while a print waits here."""
        self._need_print_head()
        cfg = self.cfg()
        hold = self._parked()
        if what in ("unload", "load") and not cfg["lengths_set"]:
            raise FilamentError("the load and unload lengths have not been set for this machine yet: "
                                "measure them and save them on the Filament card first")
        if not self.paused():
            raise FilamentError("OctoPrint does not report the print as paused")
        reheat_lines(cfg, hold.saved_target)                 # refuses here, before anything is started
        lines = {"unload": unload_lines, "load": load_lines, "purge": purge_lines}[what](cfg)
        self._claim(what)
        self.spawn(lambda: self._move_flow(hold, cfg, what, lines), what)
        return dict(started=what)

    def _move_flow(self, hold, cfg, what, lines):
        held = False
        try:
            self._heat(hold, cfg)
            held = self._job_hold(True)
            with self._lock:
                if self.hold is not hold:
                    return                                   # resumed meanwhile: nothing is sent
                hold.changed = True
                hold.retracted = 0.0                         # the nozzle is primed or empty after this
            self._say("%s: %s." % (what.capitalize(), ", ".join(lines[1:])))
            self._run(lines, MOVE_TIMEOUT_S)
            self._say("%s done." % what.capitalize())
        except Exception as exception:                       # noqa: BLE001
            self.error = "%s did not finish: %s" % (what.capitalize(), exception)
            self._say(self.error)
            self._notify("error", "Filament: %s failed" % what, self.error)
        finally:
            if held:
                self._job_hold(False)
            self._rearm_standby(hold, cfg)
            self.busy = None

    def _rearm_standby(self, hold, cfg):
        """After a button, whether it worked or not: the nozzle is at (or on its way to) the job's
        target again, so the standby clock starts again."""
        with self._lock:
            if self.hold is hold and hold.standby_at is None and not hold.cooled:
                hold.standby_at = self._now() + cfg["standby_min"] * 60.0

    def _heat(self, hold, cfg):
        """The nozzle to the job's own target, wait, and read it: FilamentError unless it is hot
        enough to move filament."""
        lines = reheat_lines(cfg, hold.saved_target)
        self._say("Heating the nozzle to %g C and waiting." % hold.saved_target)
        with self._lock:
            hold.standby_at = None
        reply = self._run(lines + ["M105"], HEAT_TIMEOUT_S)
        read = parse_m105(reply)
        actual = read[0] if read else self.temps()[0]
        problem = hot_enough(cfg, actual)
        with self._lock:
            hold.cooled = False
            hold.hot = problem is None
        if problem:
            raise FilamentError(problem)

    def resume(self, override_empty=False, moved_ok=False):
        """The card's Resume. Refused while the sensor reads empty (override_empty), while the head
        is not where it was parked (moved_ok), and while the nozzle cannot be brought to
        temperature. Then OctoPrint's resume, which fetches the way back through on_script."""
        self._need_print_head()
        cfg = self.cfg()
        hold = self._parked()
        if not self.paused():
            raise FilamentError("OctoPrint does not report the print as paused")
        self._claim("resume")
        try:
            asked = self._now()
            reply = self._run(["M412" if self.capability else "M119"], MOVE_TIMEOUT_S)
            fresh = self.monitor.at is not None and self.monitor.at >= asked
            if self.monitor.state == EMPTY and not override_empty:
                raise FilamentError(
                    "the filament sensor reads empty%s. Load filament first. If filament is loaded and the "
                    "sensor is wrong, tick \"Resume although the sensor reads empty\"; the run-out monitor then "
                    "stays quiet until the sensor has read \"loaded\" again" % ("" if fresh else " (last reading)"))
            at, want = parse_m114(reply), hold.expected()
            if at is None:
                raise FilamentError("the printer did not report its position (M114)")
            moved = any(abs(at[a] - want[a]) > POSITION_TOLERANCE for a in "xyz")
            if moved and not moved_ok:
                raise FilamentError(
                    "the head is at X%s Y%s Z%s, not where it was parked (X%s Y%s Z%s). If it was only jogged, "
                    "tick \"The head was moved by hand\": it then goes up to the parked height first, across, "
                    "and down. If the machine was homed or its origin was changed, cancel the print instead"
                    % (_n(at["x"]), _n(at["y"]), _n(at["z"]), _n(want["x"]), _n(want["y"]), _n(want["z"])))
            can_heat = hold.saved_target is not None and hold.saved_target >= cfg["min_temp"]
            if hold.retracted > 0 and not can_heat and (hold.cooled or not hold.hot):
                raise FilamentError("the filament stands retracted by %g mm and the nozzle cannot be brought to "
                                    "the %g C needed to push it back: %s" % (
                                        hold.retracted, cfg["min_temp"],
                                        "this job's nozzle target is not known" if hold.saved_target is None
                                        else "the job's own target is %g C" % hold.saved_target))
            resume_plan(hold, cfg, hold.limits)              # refuses here if the way back cannot be planned
        except Exception:
            self.busy = None
            raise
        self.spawn(lambda: self._resume_flow(hold, cfg, bool(override_empty and self.monitor.state == EMPTY)), "resume")
        return dict(started="resume")

    def _resume_flow(self, hold, cfg, override):
        try:
            if hold.cooled or not hold.hot:
                if hold.saved_target is not None and hold.saved_target >= cfg["min_temp"]:
                    self._heat(hold, cfg)                    # wait, and see that it got there
                # else: the way back restores the job's own (low) target and moves no filament
            with self._lock:
                if self.hold is not hold:
                    return                                   # resumed from OctoPrint meanwhile
                hold.override, hold.asked = override, True
            self._say("Resuming: back above the pause point, down, un-retract, and the job's modes restored.")
            self.p._printer.resume_print()                   # on_script hands OctoPrint the way back
            with self._lock:
                stuck = self.hold is hold
            if stuck:
                self.error = "OctoPrint did not ask for the resume script, so the head has not gone back"
                self._repause()
                return
            self._notify("success", "Filament: the print goes on", self.message)
        except Exception as exception:                       # noqa: BLE001
            self.error = "Resume did not happen: %s" % exception
            self._say(self.error)
            self._notify("error", "Filament: not resumed", self.error)
        finally:
            self._rearm_standby(hold, cfg)
            self.busy = None

    # -- measuring -------------------------------------------------------------------------

    def _one_reading(self, timeout=5.0):
        """One M119 while nothing prints, waited for. Returns (word or None, milliseconds or None)."""
        if self.printing():
            raise FilamentError("a print is running: the monitor reads the sensor by itself")
        if not self._is("is_operational"):
            raise FilamentError("the printer is not connected")
        done = []
        deadline = self._now() + POLL_TIMEOUT_S
        while self._poll is not None:                        # one already out: wait for it
            if self._now() > deadline:
                self._poll = None
                break
            self.p._clock.sleep(0.05)
        self.monitor.word = None
        self._ask(done)
        deadline = self._now() + timeout
        while self._poll is not None and self._now() < deadline:
            self.p._clock.sleep(0.01)
        if self._poll is not None:
            self._poll = None
            self.polls["missed"] += 1
            return None, None
        return self.monitor.word, (done[0] if done else None)

    def read(self):
        word, took = self._one_reading()
        if word is None:
            raise FilamentError("the printer did not answer M119 with a filament line")
        return dict(word=word, state=self.monitor.state, ms=took)

    def learn(self):
        """"Filament is loaded now": whatever word M119 prints at this moment means "loaded", so
        the other one means "empty"."""
        self._need_print_head()
        self._claim("learn")
        try:
            word, _ = self._one_reading()
            if word is None:
                raise FilamentError("the printer did not answer M119 with a filament line")
            empty = other_word(word)
            self.p._store(dict(filament_empty_word=empty, filament_polarity_learned=self._now()))
            self.monitor.state, self.monitor.at, self.monitor.how = LOADED, self._now(), "m119"
            self._say("With filament loaded M119 says \"%s\": \"%s\" is saved as the word for \"empty\"." % (word, empty))
            return dict(loaded_word=word, empty_word=empty)
        finally:
            self.busy = None

    def time_polls(self, count=TIMING_POLLS):
        """M119 `count` times while nothing prints: how long the printer takes to answer. It says
        nothing about a stutter during a print; that has to be watched and heard."""
        count = int(_within("count", count, 1, 100))
        self._claim("timing")
        try:
            times, missed = [], 0
            for _ in range(count):
                word, took = self._one_reading()
                if took is None:
                    missed += 1
                else:
                    times.append(took)
                self.p._clock.sleep(0.2)
            if not times:
                raise FilamentError("the printer answered none of %d M119 polls" % count)
            mean = sum(times) / len(times)
            self.p._store(dict(filament_poll_ms=round(mean, 1), filament_poll_timed=self._now()))
            self._say("M119 timed %d times while idle: mean %.0f ms, longest %.0f ms, %d without an answer."
                      % (len(times), mean, max(times), missed))
            return dict(n=len(times), mean_ms=mean, max_ms=max(times), min_ms=min(times), missed=missed)
        finally:
            self.busy = None

    def read_limits(self):
        """The soft limits (M211), read while nothing prints, kept when the print head is fitted."""
        if self.printing() or self.paused() or not self._is("is_operational"):
            return self.limits
        limits = parse_m211(self._run(["M211"], 30.0))
        if limits and is_print_head(self.head()):
            self.limits = limits
        return limits

    def check_settings(self, merged, live=True):
        """A settings save: the ranges, and the park position against the soft limits when they
        are known (read now if the print head is fitted and nothing prints). Raises FilamentError."""
        cfg = config(merged)
        limits = self.limits
        if live and limits is None and is_print_head(self.head()):
            try:
                limits = self.read_limits()
            except Exception:                                # noqa: BLE001 - checked again at every pause
                limits = None
        if limits is not None:
            problem = park_problem(cfg, limits)
            if problem:
                raise FilamentError(problem)
        if cfg["monitor"] and not self.capability and cfg["polarity_learned"] is None:
            raise FilamentError(
                "the monitor cannot be switched on yet: it is not known which M119 word means \"empty\" on this "
                "print head. With filament loaded, press \"Filament is loaded now\" on the Filament card first")
        return cfg

    def save_settings(self, data):
        """The card's form: only the filament settings, checked as a whole before any is stored.
        The "I have measured the lengths" box counts only when the lengths are saved with it."""
        values = dict((k, v) for k, v in (data or {}).items() if k in EDITABLE)
        if not values:
            raise FilamentError("nothing to save")
        if "filament_load_mm" in values or "filament_unload_mm" in values:
            values["filament_lengths_set"] = (data or {}).get("lengths_measured") is True
        merged = dict(self.raw(), **values)
        cfg = self.check_settings(merged)
        stored = {}
        for key in values:
            short = key[9:]
            stored[key] = cfg[short] if short in cfg else values[key]
        self.p._store(stored)
        self._say("Settings saved%s." % (": the load and unload lengths count as measured"
                                         if stored.get("filament_lengths_set") else ""))
        return dict(saved=sorted(stored))

    # -- what the page shows ------------------------------------------------------------------

    def status(self):
        """Only what is already known: no serial traffic."""
        now = self._now()
        raw = self.raw()
        try:
            cfg, cfg_error = config(raw), None
        except FilamentError as exception:
            cfg, cfg_error = None, str(exception)
        head = self.head()
        head_ok = is_print_head(head)
        printing, paused = self.printing(), self.paused()
        m = self.monitor
        with self._lock:
            hold = self.hold
        actual, target = self.temps()
        unmeasured = []
        if cfg is not None:
            if cfg["polarity_learned"] is None and not self.capability:
                unmeasured.append("polarity")
            if cfg["poll_timed"] is None and not self.capability:
                unmeasured.append("polls")
            if not cfg["lengths_set"]:
                unmeasured.append("lengths")
        s = self.polls
        out = dict(
            monitor=bool(cfg and cfg["monitor"]),
            active=bool(cfg and cfg["monitor"] and printing and head_ok),
            head=head, print_head=head_ok, printing=printing, paused=paused,
            capability=self.capability,
            sensor=dict(state=m.state, word=m.word, at=m.at, how=m.how,
                        age_s=None if m.at is None else max(0, int(now - m.at)),
                        empty_run=m.empty_run, armed=m.armed),
            polls=dict(n=s["n"], last_ms=s["last_ms"], max_ms=s["max_ms"], wait_max_ms=s["wait_max_ms"],
                       mean_ms=(s["total_ms"] / s["n"]) if s["n"] else None, missed=s["missed"]),
            unmeasured=unmeasured,
            nozzle=dict(actual=actual, target=target),
            busy=self.busy, message=self.message, error=self.error,
            settings_error=cfg_error,
            settings=dict((k, raw.get(k)) for k in DEFAULTS),
            limits=self.limits,
            scripts=self.user_scripts(),
            hold=None,
        )
        if hold is not None:
            where = hold.expected()
            out["hold"] = dict(
                reason=hold.reason, why=REASONS.get(hold.reason, hold.reason), since=hold.since,
                for_s=max(0, int(now - hold.since)), phase=hold.phase, origin=hold.origin, parked=where,
                is_parked=bool(hold.park), retracted=hold.retracted, target=hold.saved_target,
                bed_target=hold.bed_target, cooled=hold.cooled, changed=hold.changed,
                standby_temp=cfg["standby_temp"] if cfg else None,
                standby_left_s=None if hold.standby_at is None else max(0, int(hold.standby_at - now)),
                error=hold.error, notes=list(hold.notes))
        out["why"] = self._reasons(cfg, cfg_error, head, head_ok, printing, paused, hold)
        return out

    def _reasons(self, cfg, cfg_error, head, head_ok, printing, paused, hold):
        """For each button: "" when it can be pressed, else why not."""
        if cfg_error:
            base = "Fix the filament settings first: %s." % cfg_error
        elif head is None:
            base = "Not known yet what is fitted: press Detect while nothing is printing."
        elif not head_ok:
            base = "The print head is not fitted (the printer reports \"%s\")." % head
        elif self.busy:
            base = "Busy: %s is running." % self.busy
        else:
            base = ""
        parked = hold is not None and hold.phase == "parked"
        waiting = "" if parked else ("The pause is still in progress." if hold is not None else
                                     "Only while a print is paused here for a filament change.")
        lengths = "" if cfg and cfg["lengths_set"] else "Set and save the load and unload lengths first."
        idle = "" if not printing else "A print is running."
        return dict(
            change=base or ("Already paused for a filament change." if hold is not None else
                            "" if (printing or paused) else "Nothing is printing."),
            unload=base or waiting or lengths,
            load=base or waiting or lengths,
            purge=base or waiting,
            resume=base or waiting,
            learn=base or idle,
            timing=("Busy: %s is running." % self.busy if self.busy else idle),
        )
