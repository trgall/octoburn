# coding=utf-8
"""Two ways to burn a LightBurn job on a surface that is not flat, as pure planners. No OctoPrint,
no machine: moves and a height field in, the lines to send out.

Both take the moves rotary_gcode.Reader makes from LightBurn's lines (dict(g, fire, u, v, power,
minutes), LightBurn mm), a surface.HeightField, the machine Z at which the beam is in focus on
the bed (heights are added to it) and the machine's limits, and both give a Plan: steps in the
vocabulary the bridge's emitters already send (G53 machine coordinates, "G0 X Y Z F", "G1 X Y Z S
F", one "M3 S0" before the first burn, "M5" at the end), each burn carrying where it came from.

Follow (continuous Z), class Follower
-------------------------------------
Takes one move at a time, so the live bridge can use it as an emitter, with FlatEmitter's face;
plan_follow() feeds it a whole job. The streaming entry points:

    head = Follower(setup, chord_tol=0.02, knot_min=1.0, knot_max=2.5, min_block_s=0.02,
                    dead_band=0.05, min_factor=0.1, fixed=None)
    head.preamble() -> [str]          once, before the first move
    head.emit(mv, check=True) -> [str]
        mv: one rotary_gcode.Reader move, dict(g, fire, u, v, power, minutes[, n]) in LightBurn
        mm (check is taken for FlatEmitter's signature); the lines that carry it out, nothing
        held back for later (a knot may lie ahead of the move, on its line, but every line
        returned is final). Raises SurfaceError for a burn it refuses (setup.refuse="raise")
        and TranslateError for a move outside setup.bounds.
    head.feed(mv, n=None) -> [Step]   the same as Steps, with each burn's meta
    head.laser_off()                  an M5 went out: the next burn writes M3 S0 again
    head.forget(), head.prev = None   the head is no longer where the last move left it
    head.shift(dx, dy)                the crosshair pointer: later positions move by dx, dy
    head.end() -> [str]               M5
    head.dry_run = True               burns checked and timed as burns, written with S0

- Z is set at knots along each straight run of G1 moves and is linear between them. From a knot
  the next one is put as far on as the surface stays within chord_tol (0.02 mm) of the straight
  line between the two, at most knot_max (2.5 mm) and at least knot_min (1 mm) or 20 ms of
  motion. The knots lie on the run's line, ahead of the move in hand if need be, so every move
  of a dithered run (dots shorter than a knot spacing, beam on and off) lands on the straight
  line between two knots: Z does not turn at a dot. A move that turns starts a new run.
- Dead band: a knot keeps the Z of the knot before it while the surface is within dead_band
  (0.05 mm) of that, and otherwise takes the surface's height itself. Map noise below the band
  moves nothing, and a real slope is followed without a lag.
- The feed is written for the 3D length, so the beam crosses LightBurn's millimetres at
  LightBurn's speed. Where that asks more of Z than it has, the move is slowed and its power
  scaled by the same factor, as the rotary emitter does for B: Z speed (v tan(slope) <= v_z),
  and at each knot the bend (v <= sqrt(a_z R), R from the slopes either side, and the
  firmware's own junction rule for that bend, so the firmware never slows a burn by itself).
  A burn that would have to be slowed below min_factor (a tenth) of its speed is refused: that
  is a cliff or a crease, not a surface to follow. No burn's power is ever rounded down to S0.
- Beam-off G1 moves (overscan, the steps between scan lines) follow the surface too. A G0
  goes straight if the module clears the upper bound all the way, and otherwise up, across and
  down, only as high as the path needs. Over ground nobody measured the head never comes down.
- A burn over unmeasured ground, or where the module would come within margin of the surface, is
  refused: a SurfaceError naming the place (refuse="skip" drops the burn and lists it instead,
  for the simulator).
- No move of Z alone is written smaller than the firmware makes (Limits.min_steps steps; Marlin
  folds a smaller one into the next move): a smaller drop is left out, a smaller lift is made
  that smallest move. Both strategies share this.
- dynamic_power only changes "M3 S0" to "M4 S0" (the firmware then scales power with speed).
- dry_run (an attribute, as the bridge's contexts have one): burns are checked, refused, timed
  and slowed exactly as burns, and written with the beam off.

Bands, plan_bands()
-------------------
Needs the whole job. Heights are cut into bands T thick, band k from k T to (k + 1) T, burned
with Z fixed at its middle, so the focus error inside a band is at most T / 2.

- A stroke is a run of burns with nothing but short straight-on gaps between them (a scan line
  with its dots, or a vector path with its corners). It is cut where the surface under it
  crosses a band edge by more than the hysteresis (so the error is at most T / 2 + hysteresis),
  and a piece shorter than min_piece joins a neighbour. A joined piece is burned at the middle
  of the heights it covers, not at a band's middle, so its error is half its own height range:
  still within T / 2 + hysteresis on a gentle slope, more where a band is narrower than
  min_piece (the simulator reports it). A burn that straddles a cut is burned in two parts.
- Every piece gets a beam-off run-in and run-out along its own direction, long enough to reach
  speed (v * v / 2a, times run_factor). They cross the neighbouring bands, so their Z rises
  wherever the module would otherwise come within margin of the ground, by at most run_lift;
  past that, or over unmeasured ground with no ceiling, the run is cut short. A run is written
  as equal moves of at least 1 mm and 20 ms, as follow's knots are.
- Order: highest band first (order="down"). Z between bands then only ever steps down, with
  gravity; an error in the map or a Z axis that lost steps shows as a focus error on the high
  ground while the module is still clear of everything, and the closest pass, low beside higher
  ground, comes last. order="up" is there for a comparison. Within a band, pieces that lie beside
  each other form a region, burned in the job's own order (a two-way scan stays serpentine)
  before the next region.
- Between pieces the head travels as Follower's G0 does: straight if the module clears, else up
  first. A low band's Z beside higher ground is the collision case, and that rule covers it.
- Every burned millimetre of the job is in the plan exactly once, with its power (each burn's
  meta names the source move and the stretch t0..t1 of it).

plan_flat() is the baseline: the same job at one Z.
"""
from __future__ import absolute_import, division

import math

from .rotary_gcode import SAFE_HIGH, TRAVEL_FEED, Z_MAX, TranslateError
from .surface import INF, ModuleProfile, SurfaceError

STRAIGHT_ON = 0.999            # cos of the turn below which a G1 starts a new run
LATERAL = 0.02                 # mm a run's later points may lie off its line
SLIVER = 0.05                  # mm: a band cut this near the end of a burn moves to that end
BEAM_ON = "M3 S0 ; beam on at zero: power is inline on each G1 (M3 waits for the planner)"
BEAM_ON_DYNAMIC = "M4 S0 ; beam on at zero, dynamic: the firmware scales power with speed"


class Limits(object):
    """The machine's motion limits (mm, s). Defaults: the A350 with a laser (M503, 2026-12-07)."""

    # Surface mode uses these as they stand (the plugin passes none of its own, and does not read
    # them from the printer): a burn asked faster than v_xy (6000 mm/min), or needing more of Z
    # than v_z and a_z give, is slowed with its power scaled by the same factor. On a machine
    # whose M203 / M201 are lower the firmware slows a move itself, without scaling the power.

    def __init__(self, v_xy=100.0, a_xy=1000.0, v_z=40.0, a_z=100.0, steps=(160.0, 160.0, 400.0),
                 junction_deviation=0.02, lookahead=16, min_steps=6):
        self.v_xy, self.a_xy, self.v_z, self.a_z = float(v_xy), float(a_xy), float(v_z), float(a_z)
        self.steps = tuple(float(s) for s in steps)
        self.junction_deviation = float(junction_deviation)
        self.lookahead, self.min_steps = int(lookahead), int(min_steps)


class Setup(object):
    """What every strategy needs: the field, focus_z (machine Z of focus on the bed, height 0),
    the module's profile and the clearance margin kept to it, the bridge offset (machine minus
    LightBurn), the work area (LightBurn), and what to do with a burn that cannot be done."""

    def __init__(self, field, focus_z, profile=None, limits=None, offset=(0.0, 0.0), bounds=None, margin=0.5,
                 edge_margin=0.0, floor=-0.25, travel_feed=TRAVEL_FEED, z_max=Z_MAX, dynamic_power=False,
                 refuse="raise", check_clearance=True, start_z=None):
        if focus_z is None:
            raise SurfaceError("no focus height for the bed: set the bed height first")
        if refuse not in ("raise", "skip"):
            raise SurfaceError("refuse is 'raise' or 'skip'")
        self.field, self.focus_z = field, float(focus_z)
        self.profile = ModuleProfile.plate() if profile is None else profile
        self.limits = Limits() if limits is None else limits
        self.offset, self.bounds = (float(offset[0]), float(offset[1])), bounds
        self.margin, self.edge_margin, self.floor = float(margin), float(edge_margin), float(floor)
        self.travel_feed, self.z_max = float(travel_feed), float(z_max)
        self.dynamic_power, self.refuse, self.check_clearance = bool(dynamic_power), refuse, bool(check_clearance)
        self.start_z = start_z                            # machine Z of the head at the start, when known

    def copy(self, **changes):
        new = Setup.__new__(Setup)
        new.__dict__.update(self.__dict__)
        new.__dict__.update(changes)
        return new


class Step(object):
    """One line to send. kind: "cmd" (text), "z" (G0 Z), "travel" (G0 X Y Z), "feed" (G1 at S0)
    or "burn" (G1 with power). x, y, z are machine coordinates; f mm/min on the 3D length."""

    __slots__ = ("kind", "x", "y", "z", "s", "f", "text", "meta")

    def __init__(self, kind, x=None, y=None, z=None, s=0, f=None, text=None, meta=None):
        self.kind, self.x, self.y, self.z, self.s, self.f, self.text, self.meta = kind, x, y, z, s, f, text, meta

    def line(self):
        if self.kind == "cmd":
            return self.text
        if self.kind == "z":
            return "G0 Z%.3f F%d" % (self.z, self.f)
        if self.kind == "travel":
            return "G0 X%.3f Y%.3f Z%.3f F%d" % (self.x, self.y, self.z, self.f)
        return "G1 X%.3f Y%.3f Z%.3f S%d F%d" % (self.x, self.y, self.z, self.s, self.f)

    def __repr__(self):
        return "<%s %s>" % (self.kind, self.line())


class Plan(object):
    """A planned job: steps, the setup they were made for, the burns left out (refuse="skip":
    dict(n, x, y, mm, why) each) and a few counts in info."""

    def __init__(self, strategy, steps, setup, refused=(), info=None):
        self.strategy, self.steps, self.setup = strategy, steps, setup
        self.refused, self.info = list(refused), dict(info or {})

    def lines(self):
        return [s.line() for s in self.steps]

    def burns(self):
        return [s for s in self.steps if s.kind == "burn"]


def read_job(lines, s_max=255.0):
    """LightBurn lines (flat: X, Y) -> moves, each with n, the number of the line it came from."""
    from .rotary_gcode import Reader
    reader, out = Reader(("X", "Y"), s_max=s_max), []
    for raw in lines:
        mv = reader.feed_line(raw)
        if mv is not None:
            out.append(dict(mv, n=reader.n))
    return out


# -- what both strategies share: the head, travel, refusals ---------------------------------------
class _Head(object):
    def __init__(self, setup):
        self.setup = setup
        self.field = setup.field
        self.need_burn = setup.field.need(setup.profile, False)
        self.need_travel = setup.field.need(setup.profile, True)
        self.z_cap = setup.z_max - setup.focus_z          # the focal height with the head at the top
        self.pos, self.zf = None, None                    # LightBurn (u, v); focal height above the bed
        self.armed = False
        self.start_z = setup.start_z                      # machine Z of the head, when the caller knows
        self.out, self.refused = [], []
        self.burned = 0.0

    # -- steps ---------------------------------------------------------------------------------
    def _xyz(self, u, v, zf):
        return u + self.setup.offset[0], v + self.setup.offset[1], zf + self.setup.focus_z

    def _z_step(self, zf, feed):
        """A move of Z alone. The firmware leaves out a move of fewer than min_steps motor steps
        (it folds it into the next move), so none is written that small: a drop that small is
        left out (the head stays where it is, which is clearer, and the focus is off by less than
        that one smallest move, 0.015 mm on the A350), and a lift that small is made that
        smallest move instead, so the head is never lower than the plan says."""
        lim = self.setup.limits
        if self.zf is not None and abs(zf - self.zf) * lim.steps[2] < lim.min_steps:
            if zf <= self.zf:
                return
            zf = max(zf, min(self.zf + (lim.min_steps + 0.01) / lim.steps[2], self.z_cap))
        self.out.append(Step("z", z=zf + self.setup.focus_z, f=feed))
        self.zf = zf

    def _go(self, u, v, zf):
        x, y, z = self._xyz(u, v, zf)
        self.out.append(Step("travel", x, y, z, f=int(self.setup.travel_feed)))
        self.pos, self.zf = (u, v), zf

    def _g1(self, u, v, zf, power, speed, meta=None, lit=False):
        """A G1 to (u, v, zf): speed is mm/min across LightBurn's X, Y; F covers the 3D length.
        lit: a burn, at this power and never below S1 (a burn is refused or burned, never
        rounded away); otherwise the beam is off (S0)."""
        (pu, pv), pz = self.pos, self.zf
        flat = math.hypot(u - pu, v - pv)
        full = math.sqrt(flat * flat + (zf - pz) ** 2)
        feed = speed * (full / flat) if flat > 1e-9 else speed
        x, y, z = self._xyz(u, v, zf)
        s = max(1, int(round(power))) if lit else 0
        self.out.append(Step("burn" if lit else "feed", x, y, z, s=s, f=max(1, int(round(feed))), meta=meta))
        self.pos, self.zf = (u, v), zf

    def _arm(self):
        if not self.armed:
            self.out.append(Step("cmd", text=BEAM_ON_DYNAMIC if self.setup.dynamic_power else BEAM_ON))
            self.armed = True

    def preamble_steps(self):
        return [Step("cmd", text=t) for t in ("M5", "G53 ; machine coordinates: no G92 offset can move this job",
                                              "G90", "G21", "M211 S1")]

    def end_steps(self):
        self.armed = False
        return [Step("cmd", text="M5")]

    def laser_off(self):
        """An M5 went out (the end of a burst, or the bridge's starvation guard)."""
        self.armed = False

    # -- checks --------------------------------------------------------------------------------
    def check(self, mv):
        if self.setup.bounds is None:
            return
        x0, y0, x1, y1 = self.setup.bounds
        if not (x0 - 1e-6 <= mv["u"] <= x1 + 1e-6 and y0 - 1e-6 <= mv["v"] <= y1 + 1e-6):
            raise TranslateError("a move to X%.2f Y%.2f is outside the work area X%g..%g Y%g..%g"
                                 % (mv["u"], mv["v"], x0, x1, y0, y1))

    def _h(self, u, v):
        return self.field.height(u, v, self.setup.edge_margin)

    def _refuse(self, why, n, u, v, mm):
        if self.setup.refuse == "raise":
            raise SurfaceError(why)
        self.refused.append(dict(n=n, x=round(u, 3), y=round(v, 3), mm=mm, why=why))

    def _unmeasured(self, n, u, v):
        return ("a burn at LightBurn X%.2f Y%.2f%s is over ground the height map does not cover: move the design "
                "onto the measured area, or measure a wider one" % (u, v, "" if n is None else " (line %d)" % n))

    def _burn_fault(self, n, a, b, za, zb):
        """Why a burn from a at focal height za to b at zb cannot be done, or None."""
        if min(za, zb) < self.setup.floor:
            return ("a burn at LightBurn X%.2f Y%.2f%s needs the focus %.2f mm below the bed: the height map is "
                    "wrong there" % (b[0], b[1], "" if n is None else " (line %d)" % n, -min(za, zb)))
        if not self.setup.check_clearance:
            return None
        worst, where = INF, a
        for t in self.need_burn.stops(a, b):
            x, y = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
            gap = za + (zb - za) * t - self.need_burn.at(x, y)
            if gap < worst:
                worst, where = gap, (x, y)
        if worst >= self.setup.margin:
            return None
        if worst == -INF:
            return ("a burn at LightBurn X%.2f Y%.2f%s puts the laser module over ground nobody measured, and "
                    "nothing says how tall it may be: measure a wider area, or give the field a ceiling"
                    % (where[0], where[1], "" if n is None else " (line %d)" % n))
        return ("a burn at LightBurn X%.2f Y%.2f%s would bring the laser module within %.2f mm of the ground beside "
                "it (%.1f mm is kept; unmeasured ground counts as tall as its ceiling): too close for this module"
                % (where[0], where[1], "" if n is None else " (line %d)" % n, worst, self.setup.margin))

    def _need_at(self, u, v):
        """The lowest focal height at which the module touches, with the beam off at (u, v):
        against the measured ground where there is some, the upper bound elsewhere."""
        return (self.need_burn if self._h(u, v) is not None else self.need_travel).at(u, v)

    def _clear_along(self, a, b, za, zb):
        """True if a beam-off move from a at focal height za to b at zb keeps the margin all the way."""
        if not self.setup.check_clearance:
            return True
        for t in self.need_burn.stops(a, b):              # both ends and every grid line crossed
            if za + (zb - za) * t < self._need_at(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t) + self.setup.margin - 1e-9:
                return False
        return True

    def _lifted(self, u, v, want, speed):
        """A beam-off G1 to (u, v) where following the surface would not clear: up in place, level
        across, then down to `want` if the ground there is measured (no lower than is clear). Over
        unmeasured ground (want None) the head stays up: it never comes down there."""
        (pu, pv), level = self.pos, self.zf
        if self.setup.check_clearance:
            level = max(level, self._cap(self._need_over((pu, pv), (u, v)) + self.setup.margin))
        if level > self.zf + 1e-6:
            self._z_step(level, 1200)
        self._g1(u, v, level, 0.0, speed)
        if want is not None and self._h(u, v) is not None:
            down = want
            if self.setup.check_clearance:
                down = max(want, self._cap(self.need_burn.at(u, v) + self.setup.margin))
            if down < level - 1e-6:
                self._z_step(down, 600)

    def _need_over(self, a, b):
        """The highest _need_at along the straight line from a to b."""
        return max(self._need_at(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t) for t in self.need_burn.stops(a, b))

    def _cap(self, zf):
        return min(zf, self.z_cap)

    def _safe_everywhere(self):
        return self._cap(max(self.need_travel.highest, self.need_travel.beyond) + self.setup.margin)

    # -- travel --------------------------------------------------------------------------------
    def _first(self, u, v, want):
        """Nobody knows where the head is: up first (never down where it stands), across, down."""
        s = self.setup
        safe = s.focus_z + self._safe_everywhere()
        up = max(safe, SAFE_HIGH) if self.start_z is None else max(self.start_z, safe)
        up = min(up, s.z_max)
        self.out.append(Step("z", z=up, f=1200))
        self.zf = up - s.focus_z
        self._go(u, v, self.zf)
        down = self._land(u, v, want)
        if down < self.zf - 1e-6:
            self._z_step(down, 600)

    def _land(self, u, v, want):
        """The focal height to come down to at (u, v) after a travel: want, or higher where the
        module needs it; over unmeasured ground (want None) clear of the ceiling."""
        s = self.setup
        if not s.check_clearance:
            return self.zf if want is None else want
        on_ground = want is not None and self._h(u, v) is not None
        need = self._cap((self.need_burn if on_ground else self.need_travel).at(u, v) + s.margin)
        return need if want is None else max(want, need)

    def _travel(self, u, v, want):
        """A beam-off rapid to (u, v), ending at focal height `want` (None: unmeasured ground).
        Straight if the module clears the upper bound by the margin all the way, else up in
        place, across and down, as high as the path needs and no higher."""
        s = self.setup
        if self.pos is None:
            self._first(u, v, want)
            return
        (pu, pv), z0 = self.pos, self.zf
        dist = math.hypot(u - pu, v - pv)
        if not s.check_clearance:
            z1 = z0 if want is None else want
            if dist > 1e-9 or abs(z1 - z0) > 1e-9:
                self._go(u, v, z1)
            return
        z1 = self._land(u, v, want)
        if want is None:
            z1 = max(z1, z0)                              # over unmeasured ground: never down
        if dist < 1e-9:
            if abs(z1 - z0) > 1e-6:
                self._z_step(z1, 1200 if z1 > z0 else 600)
            return
        highest, straight = -INF, True
        for t in self.need_travel.stops((pu, pv), (u, v)):
            need = self.need_travel.at(pu + (u - pu) * t, pv + (v - pv) * t) + s.margin
            highest = max(highest, need)
            if z0 + (z1 - z0) * t < need - 1e-9:
                straight = False
        if straight:
            self._go(u, v, z1)
            return
        if highest != INF and highest > self.z_cap + 1e-6:
            raise SurfaceError("the travel to LightBurn X%.2f Y%.2f passes ground the head cannot rise above "
                               "(focus %.1f mm above the bed needed, %.1f possible)" % (u, v, highest, self.z_cap))
        across = max(self._cap(highest), z0, z1)
        if across > z0 + 1e-6:
            self._z_step(across, 1200)
        self._go(u, v, across)
        if z1 < across - 1e-6:
            self._z_step(z1, 600)


# -- follow: continuous Z -------------------------------------------------------------------------
class _Run(object):
    """A straight run of G1 moves: its line and the knots along it, [s, z] with z None where the
    ground is not measured."""

    __slots__ = ("ax", "ay", "dx", "dy", "s", "k", "knots")

    def __init__(self, ax, ay, dx, dy, z):
        self.ax, self.ay, self.dx, self.dy = ax, ay, dx, dy
        self.s, self.k, self.knots = 0.0, 0, [[0.0, z]]

    def at(self, s):
        return self.ax + self.dx * s, self.ay + self.dy * s


class Follower(_Head):
    """Continuous Z, one move at a time. See the module's text. fixed: one focal height for
    everything instead of the surface's (the flat baseline)."""

    def __init__(self, setup, chord_tol=0.02, knot_min=1.0, knot_max=2.5, min_block_s=0.02, dead_band=0.05,
                 min_factor=0.1, fixed=None):
        _Head.__init__(self, setup)
        self.chord_tol, self.knot_min, self.knot_max = float(chord_tol), float(knot_min), float(knot_max)
        self.min_block_s, self.dead_band, self.min_factor = float(min_block_s), float(dead_band), float(min_factor)
        self.fixed = None if fixed is None else float(fixed)
        self.run = None
        self.slowed = 0
        self.n = 0
        # A dry run: every burn is checked, timed and slowed as a burn, and written with the beam
        # off (S0, no "M3"). The bridge sets it from its context's dry_run.
        self.dry_run = False

    # -- the emitter's face, as FlatEmitter's ----------------------------------------------------
    def preamble(self):
        return [s.line() for s in self.preamble_steps()]

    def end(self):
        return [s.line() for s in self.end_steps()]

    def emit(self, mv, check=True):
        return [s.line() for s in self.feed(mv)]

    def forget(self):
        """The head is no longer where the last move left it: the next move goes up first."""
        self.pos = self.zf = self.run = None

    @property
    def prev(self):
        """Where the last move left the beam (LightBurn), or None: the bridge reads it, and sets
        it to None after a stop, as it does with the other emitters."""
        return self.pos

    @prev.setter
    def prev(self, value):
        if value is not None:
            raise TranslateError("the head's place can only be forgotten, not set")
        self.forget()

    def machine(self, mv):
        return mv["u"] + self.setup.offset[0], mv["v"] + self.setup.offset[1]

    def shift(self, dx, dy):
        """Move every following head position by dx, dy (the crosshair pointer). The surface is
        still read where LightBurn points; the beam itself now stands dx, dy short of where the
        last move put it, so the next move, even to the same place, carries the head over."""
        self.setup = self.setup.copy(offset=(self.setup.offset[0] + dx, self.setup.offset[1] + dy))
        if self.pos is not None:
            self.pos = (self.pos[0] - dx, self.pos[1] - dy)
        self.run = None

    # -- one move ------------------------------------------------------------------------------
    def feed(self, mv, n=None):
        """The steps for one Reader move. n: the source line's number (default mv["n"])."""
        self.out = []
        self.n = mv.get("n", self.n + 1) if n is None else n
        self.check(mv)
        u, v = mv["u"], mv["v"]
        if self.pos is None:
            self._first(u, v, self._want(u, v))
            self.run = None
        if mv["fire"] and not self.dry_run:
            self._arm()
        if mv["g"] == 0:
            self._travel(u, v, self._want(u, v))
            self.run = None
        else:
            self._feed(mv)
        return self.out

    def _want(self, u, v):
        return self.fixed if self.fixed is not None else self._h(u, v)

    def _snap(self, z_before, h):
        """The dead band: keep the Z before while the surface is within the band of it."""
        return z_before if z_before is not None and abs(h - z_before) < self.dead_band else h

    def _feed(self, mv):
        (pu, pv), u, v = self.pos, mv["u"], mv["v"]
        length = math.hypot(u - pu, v - pv)
        if length < 1e-9:
            if not mv["fire"]:
                self.out.append(Step("cmd", text="G1 S0"))
            return
        if mv["fire"] and not mv["minutes"]:
            raise TranslateError("a burn with no speed")
        speed = length / mv["minutes"] if mv["minutes"] else self.setup.travel_feed       # mm/min over X, Y
        dx, dy = (u - pu) / length, (v - pv) / length
        run = self.run
        if run is not None:
            along = (u - run.ax) * run.dx + (v - run.ay) * run.dy
            off = abs((u - run.ax) * run.dy - (v - run.ay) * run.dx)
            if dx * run.dx + dy * run.dy < STRAIGHT_ON or off > LATERAL or along < run.s:
                run = None
        if run is None:
            h = self._want(pu, pv)
            if h is not None and self.fixed is None and abs(h - self.zf) <= max(self.dead_band, self.chord_tol) + 1e-9:
                h = self.zf                               # carry on from where Z is: no step at a corner
            run = self.run = _Run(pu, pv, dx, dy, h)
        s0, s1, v_s = run.s, run.s + length, speed / 60.0
        s = s0
        while s < s1 - 1e-9:
            while len(run.knots) < run.k + 3:              # the knot interval, and one more knot for the bend at its end
                run.knots.append(self._next_knot(run, v_s))
            while run.knots[run.k + 1][0] <= s + 1e-9:
                run.k += 1
                run.knots.append(self._next_knot(run, v_s))
            e = min(s1, run.knots[run.k + 1][0])
            if s1 - e < 1e-6:
                e = s1
            t0, t1 = (s - s0) / length, (e - s0) / length
            self._piece(mv, run, s, e, t0, t1, (pu + (u - pu) * t1, pv + (v - pv) * t1), speed)
            s = e
        run.s = s1
        self.pos = (u, v)

    # -- knots ---------------------------------------------------------------------------------
    def _next_knot(self, run, v_s):
        s0, z0 = run.knots[-1]
        lmin = max(self.knot_min, v_s * self.min_block_s)
        lmax = max(self.knot_max, lmin)
        if self.fixed is not None:
            return [s0 + lmax, self.fixed]

        def h(s):
            x, y = run.at(s)
            return self._h(x, y)
        fine = 0.125
        if z0 is None:
            # over unmeasured ground: the next knot is where measured ground begins, if it is near
            s, before = s0, s0
            while s < s0 + lmax - 1e-9:
                s = min(s + fine, s0 + lmax)
                if h(s) is not None:
                    lo, hi = before, s
                    while hi - lo > 0.02:
                        mid = 0.5 * (lo + hi)
                        lo, hi = (lo, mid) if h(mid) is not None else (mid, hi)
                    return [hi, h(hi)]
                before = s
            return [s0 + lmax, None]
        h0 = h(s0)
        length = lmax
        while True:
            h1 = h(s0 + length)
            sag, known = 0.0, h1 is not None and h0 is not None
            if known:
                n = max(2, int(math.ceil(length / 0.5)))
                for k in range(1, n):
                    hk = h(s0 + length * k / n)
                    if hk is None:
                        known = False
                        break
                    sag = max(sag, abs(hk - (h0 + (h1 - h0) * k / n)))
            if known and sag <= self.chord_tol:
                return [s0 + length, self._snap(z0, h1)]
            if length <= lmin + 1e-9:
                break
            shrink = 0.7 if not known else min(0.9, max(0.5, 0.95 * math.sqrt(self.chord_tol / sag)))
            length = max(lmin, length * shrink)
        if known:
            return [s0 + length, self._snap(z0, h1)]       # the shortest allowed; its sag is the focus error
        # measured ground ends inside the shortest interval: a knot at its edge, then unmeasured
        s, last = s0, s0
        while s < s0 + length - 1e-9:
            s = min(s + fine, s0 + length)
            if h(s) is None:
                lo, hi = last, s
                while hi - lo > 0.02:
                    mid = 0.5 * (lo + hi)
                    lo, hi = (mid, hi) if h(mid) is not None else (lo, mid)
                if lo - s0 > 0.02:
                    return [lo, self._snap(z0, h(lo))]
                break
            last = s
        return [s0 + length, None]

    def _bend(self, run, j):
        """(d slope, 1 / R) at knot j: the change of Z slope there, and that over the mean of the
        two intervals. Zero at a run's first knot and beside unmeasured ground."""
        if j < 1 or j + 1 >= len(run.knots):
            return 0.0, 0.0
        (sa, za), (sb, zb), (sc, zc) = run.knots[j - 1], run.knots[j], run.knots[j + 1]
        if za is None or zb is None or zc is None:
            return 0.0, 0.0
        turn = (zc - zb) / (sc - sb) - (zb - za) / (sb - sa)
        return abs(turn), abs(turn) / (0.5 * (sc - sa))

    # -- one piece of a move, inside one knot interval ---------------------------------------------
    def _piece(self, mv, run, s, e, t0, t1, end, speed):
        lim = self.setup.limits
        (sa, za), (sb, zb) = run.knots[run.k], run.knots[run.k + 1]
        start = self.pos
        known = za is not None and zb is not None
        z_s = za + (zb - za) * (s - sa) / (sb - sa) if known else None
        z_e = za + (zb - za) * (e - sa) / (sb - sa) if known else None
        fire, power = mv["fire"], mv["power"]
        slope = (zb - za) / (sb - sa) if known else 0.0
        v_s, k, limit = speed / 60.0, 1.0, None
        if fire and known:
            if v_s > lim.v_xy:
                k, limit = lim.v_xy / v_s, "xy speed"
            if abs(slope) * v_s * k > lim.v_z:
                k, limit = lim.v_z / (abs(slope) * v_s), "z speed"
            for j in (run.k, run.k + 1):
                turn, bend = self._bend(run, j)
                if turn > 1e-9:
                    cap = min(math.sqrt(lim.a_z / bend), math.sqrt(8.0 * lim.a_z * lim.junction_deviation) / turn)
                    if v_s * k > cap:
                        k, limit = cap / v_s, "curvature"
        if fire:
            why = self._burn_fault(self.n, start, end, z_s, z_e) if known else self._unmeasured(self.n, end[0], end[1])
            if not why and k < self.min_factor:
                why = ("a burn at LightBurn X%.2f Y%.2f (line %s) crosses ground too steep or too sharply bent to "
                       "follow at %.0f mm/min: Z could only keep up at %.0f %% of that (%.0f %% is the least "
                       "allowed). Lower the speed, smooth the map, or keep the design off the edge"
                       % (end[0], end[1], self.n, speed, 100 * k, 100 * self.min_factor))
            if why:
                self._refuse(why, self.n, end[0], end[1], e - s)
                fire, power = False, 0.0
        if not fire:
            if known and self._clear_along(start, end, self.zf, z_e):
                self._g1(end[0], end[1], z_e, 0.0, speed)             # beam off, along the surface
            else:
                self._lifted(end[0], end[1], z_e, speed)
            return
        if abs(self.zf - z_s) > 1e-6:
            self._z_step(z_s, 1200 if z_s > self.zf else 600)   # arrived lifted: down to the line, beam off
        if k < 1.0:
            self.slowed += 1
        h0, h1 = self._h(start[0], start[1]), self._h(end[0], end[1])
        meta = dict(n=self.n, t0=t0, t1=t1, power=mv["power"], speed=speed, k=k, limit=limit, slope=slope,
                    err0=None if h0 is None else z_s - h0, err1=None if h1 is None else z_e - h1)
        self._g1(end[0], end[1], z_e, power * k, speed * k, meta, lit=not self.dry_run)
        self.burned += e - s


def plan_follow(moves, setup, **options):
    """The whole job followed with continuous Z: a Plan. options: Follower's."""
    head = Follower(setup, **options)
    steps = head.preamble_steps()
    for mv in moves:
        steps += head.feed(mv)
    steps += head.end_steps()
    return Plan("flat" if head.fixed is not None else "follow", steps, setup, head.refused,
                dict(burned_mm=head.burned, slowed=head.slowed))


def burn_heights(moves, field, every=0.5):
    """(lowest, highest) surface height under the job's burns, or None if none is over measured ground."""
    lo, hi, prev = INF, -INF, None
    for mv in moves:
        if mv["fire"] and prev is not None:
            n = max(1, int(math.ceil(math.hypot(mv["u"] - prev[0], mv["v"] - prev[1]) / every)))
            for k in range(n + 1):
                h = field.height(prev[0] + (mv["u"] - prev[0]) * k / n, prev[1] + (mv["v"] - prev[1]) * k / n)
                if h is not None:
                    lo, hi = min(lo, h), max(hi, h)
        prev = (mv["u"], mv["v"])
    return None if lo == INF else (lo, hi)


def plan_flat(moves, setup, at="mid"):
    """The baseline: the job at one focal height. at: "mid" (halfway between the lowest and the
    highest ground under the burns: the best one height can do), "low", "high", or a height in mm.
    Nothing is refused and no clearance is kept: it is there to be scored, not sent."""
    if at in ("mid", "low", "high"):
        span = burn_heights(moves, setup.field)
        if span is None:
            raise SurfaceError("none of the job's burns is over measured ground")
        z = dict(mid=0.5 * (span[0] + span[1]), low=span[0], high=span[1])[at]
    else:
        z = float(at)
    plan = plan_follow(moves, setup.copy(check_clearance=False, refuse="skip", floor=-INF), fixed=z)
    plan.info["z"] = z
    return plan


# -- bands ------------------------------------------------------------------------------------------
def _strokes(moves, gap_max):
    """The job's burns as strokes: lists of dict(n, a, b, length, fire, power, speed), each a run
    of G1 burns with only straight-on beam-off gaps of at most gap_max between them."""
    strokes, cur, prev = [], [], None

    def close():
        while cur and not cur[-1]["fire"]:
            cur.pop()
        if cur:
            strokes.append(list(cur))
        del cur[:]
    for mv in moves:
        here = (mv["u"], mv["v"])
        if prev is None or mv["g"] == 0:
            close()
            prev = here
            continue
        length = math.hypot(here[0] - prev[0], here[1] - prev[1])
        if length < 1e-9:
            continue
        if mv["fire"] and not mv["minutes"]:
            raise TranslateError("a burn with no speed")
        seg = dict(n=mv.get("n"), a=prev, b=here, length=length, fire=bool(mv["fire"]), power=mv["power"],
                   speed=length / mv["minutes"] if mv["minutes"] else None,
                   d=((here[0] - prev[0]) / length, (here[1] - prev[1]) / length))
        if seg["fire"]:
            if cur and not cur[-1]["fire"] and cur[-1]["d"][0] * seg["d"][0] + cur[-1]["d"][1] * seg["d"][1] < STRAIGHT_ON:
                close()                                   # the gap before does not lead straight in
            cur.append(seg)
        elif cur and length <= gap_max and cur[-1]["d"][0] * seg["d"][0] + cur[-1]["d"][1] * seg["d"][1] >= STRAIGHT_ON:
            cur.append(seg)                               # a gap in a dotted line
        else:
            close()
        prev = here
    close()
    return strokes


def _cut(stroke, field, thickness, hysteresis, min_piece, edge_margin, every=0.1):
    """A stroke cut into pieces [band, s from, s to, z]: band and z None where the ground is not
    measured. z is the middle of the band, or for a piece made by joining a short one to its
    neighbour the middle of the heights it covers (its band is then the one that z lies in)."""
    total = sum(seg["length"] for seg in stroke)
    n = max(1, int(math.ceil(total / every)))
    ds = total / n
    starts, base = [], 0.0
    for seg in stroke:
        starts.append(base)
        base += seg["length"]

    def height(s):
        k = len(stroke) - 1
        while k > 0 and starts[k] > s:
            k -= 1
        seg = stroke[k]
        t = min(max((s - starts[k]) / seg["length"], 0.0), 1.0)
        return field.height(seg["a"][0] + (seg["b"][0] - seg["a"][0]) * t,
                            seg["a"][1] + (seg["b"][1] - seg["a"][1]) * t, edge_margin)
    heights = [height(min(i * ds, total)) for i in range(n + 1)]
    pieces, band, start = [], None, 0.0
    for i, h in enumerate(heights):
        if h is None:
            here = None
        elif band is not None and band * thickness - hysteresis <= h <= (band + 1) * thickness + hysteresis:
            here = band
        else:
            here = int(math.floor(h / thickness))
        if i == 0:
            band = here
            continue
        if here == band:
            continue
        lo, hi, before = (i - 1) * ds, min(i * ds, total), heights[i - 1]
        if here is None or band is None:
            # the edge of the measured ground: the unmeasured piece takes all of the doubt
            for _ in range(8):
                mid = 0.5 * (lo + hi)
                if (height(mid) is None) == (before is None):
                    lo = mid
                else:
                    hi = mid
            cut = lo if here is None else hi
        else:
            limit = (band + 1) * thickness + hysteresis if h > before else band * thickness - hysteresis
            cut = lo + (hi - lo) * min(max((limit - before) / (h - before), 0.0), 1.0)
        edge = min(starts + [total], key=lambda b: abs(b - cut))
        if abs(edge - cut) < SLIVER and edge > start:
            cut = edge                                    # no sliver of a dot left on the far side of a cut
        pieces.append([band, start, cut, False])
        band, start = here, cut
    pieces.append([band, start, total, False])
    pieces = [p for p in pieces if p[2] - p[1] > 1e-9 or len(pieces) == 1]

    def span(lo, hi):
        hs = [h for i, h in enumerate(heights) if h is not None and lo <= i * ds <= hi]
        hs += [h for h in (height(lo + 1e-6), height(hi - 1e-6)) if h is not None]
        return min(hs), max(hs)
    while True:
        short = [i for i, p in enumerate(pieces) if p[0] is not None and p[2] - p[1] < min_piece - 1e-9
                 and any(0 <= j < len(pieces) and pieces[j][0] is not None for j in (i - 1, i + 1))]
        if not short:
            break
        i = min(short, key=lambda i: pieces[i][2] - pieces[i][1])
        near = [j for j in (i - 1, i + 1) if 0 <= j < len(pieces) and pieces[j][0] is not None]

        spans = [span(min(pieces[i][1], pieces[j][1]), max(pieces[i][2], pieces[j][2])) for j in near]
        j = near[min(range(len(near)), key=lambda k: spans[k][1] - spans[k][0])]     # the join that covers less height
        lo, hi = min(pieces[i][1], pieces[j][1]), max(pieces[i][2], pieces[j][2])
        pieces[min(i, j):max(i, j) + 1] = [[pieces[j][0], lo, hi, True]]
    out = []
    for band, lo, hi, was_joined in pieces:
        if band is None:
            out.append([None, lo, hi, None])
        elif was_joined:
            low, high = span(lo, hi)
            z = 0.5 * (low + high)
            out.append([int(math.floor(z / thickness)), lo, hi, z])
        else:
            out.append([band, lo, hi, (band + 0.5) * thickness])
    return out


def plan_bands(moves, setup, thickness=0.3, hysteresis=0.05, min_piece=1.0, order="down", seg_max=5.0,
               gap_max=5.0, run_factor=1.25, run_min=0.5, run_lift=2.0, link=1.0, knot_min=1.0, min_block_s=0.02):
    """The whole job in height bands: a Plan. See the module's text."""
    if not thickness > 0:
        raise SurfaceError("a band's thickness must be above 0")
    if order not in ("down", "up"):
        raise SurfaceError("order is 'down' (highest band first) or 'up'")
    head = _Head(setup)
    lim = setup.limits
    pieces = []                                   # dict(band, z, subs, stroke, box)
    for index, stroke in enumerate(_strokes(moves, gap_max)):
        starts, base = [], 0.0
        for seg in stroke:
            starts.append(base)
            base += seg["length"]
        for band, lo, hi, z in _cut(stroke, setup.field, thickness, hysteresis, min_piece, setup.edge_margin):
            subs = []
            for seg, s0 in zip(stroke, starts):
                a, b = max(lo, s0), min(hi, s0 + seg["length"])
                if b - a <= 1e-9:
                    continue
                t0, t1 = (a - s0) / seg["length"], (b - s0) / seg["length"]
                if t1 > 1 - 1e-9:
                    t1 = 1.0
                if t0 < 1e-9:
                    t0 = 0.0
                pa = (seg["a"][0] + (seg["b"][0] - seg["a"][0]) * t0, seg["a"][1] + (seg["b"][1] - seg["a"][1]) * t0)
                pb = (seg["a"][0] + (seg["b"][0] - seg["a"][0]) * t1, seg["a"][1] + (seg["b"][1] - seg["a"][1]) * t1)
                fire = seg["fire"]
                why = head._unmeasured(seg["n"], pb[0], pb[1]) if z is None else head._burn_fault(seg["n"], pa, pb, z, z)
                if fire and why:
                    head._refuse(why, seg["n"], pb[0], pb[1], b - a)
                    fire = False
                subs.append(dict(seg=seg, t0=t0, t1=t1, a=pa, b=pb, fire=fire, tight=bool(why)))
            while subs and not subs[0]["fire"]:
                subs.pop(0)
            while subs and not subs[-1]["fire"]:
                subs.pop()
            if subs:
                xs = [p[0] for sub in subs for p in (sub["a"], sub["b"])]
                ys = [p[1] for sub in subs for p in (sub["a"], sub["b"])]
                pieces.append(dict(band=band, z=z, subs=subs, stroke=index,
                                   box=(min(xs) - link, min(ys) - link, max(xs) + link, max(ys) + link)))
    # regions: within a band, a piece joins the region whose last piece it lies beside
    bands = {}
    for p in pieces:
        regions = bands.setdefault(p["band"], [])
        for region in reversed(regions):
            last = region[-1]
            if p["stroke"] - last["stroke"] > 2:
                continue
            a, b = last["box"], p["box"]
            if a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]:
                region.append(p)
                break
        else:
            regions.append([p])
    steps = head.preamble_steps()
    head.out = steps
    count = 0
    for band in sorted(bands, reverse=(order == "down")):
        for region in bands[band]:
            for p in region:
                _band_piece(head, p, lim, seg_max, run_factor, run_min, run_lift, knot_min, min_block_s)
                count += 1
    if moves and head.pos is not None and moves[-1]["g"] == 0:
        last = moves[-1]                          # LightBurn's own last travel, to its finish position
        head.check(last)
        head._travel(last["u"], last["v"], head._h(last["u"], last["v"]))
    steps += head.end_steps()
    return Plan("bands", steps, setup, head.refused,
                dict(burned_mm=head.burned, bands=len(bands), pieces=count, thickness=thickness, order=order))


def _run_points(head, start, d, length, z, run_lift, pitch):
    """A beam-off run of this length from start along d: ([(u, v, focal height)] going away from
    start in equal moves of at least pitch, the focal height the run has at start itself).
    Each point is at the band's Z, or as high as the module needs there. Where the straight line
    between two points would still not clear (a cliff between them), both are raised above
    everything along it. The run is cut short where it would need more than run_lift, leave the
    work area, or cannot be known."""
    n = max(1, int(length / pitch + 1e-9))
    bounds, check, margin = head.setup.bounds, head.setup.check_clearance, head.setup.margin
    pts, zs = [start], [z]
    for k in range(1, n + 1):
        s = length * k / n
        here = (start[0] + d[0] * s, start[1] + d[1] * s)
        if bounds is not None and not (bounds[0] <= here[0] <= bounds[2] and bounds[1] <= here[1] <= bounds[3]):
            break
        want = max(z, head._need_at(here[0], here[1]) + margin) if check else z
        before = zs[-1]
        if check and not head._clear_along(pts[-1], here, before, want):
            before = want = max(before, want, head._need_over(pts[-1], here) + margin)
        if want > z + run_lift:                           # also where nothing is known and there is no ceiling
            break
        zs[-1] = before
        pts.append(here)
        zs.append(want)
    return [(u, v, zf) for (u, v), zf in zip(pts[1:], zs[1:])], zs[0]


def _band_piece(head, piece, lim, seg_max, run_factor, run_min, run_lift, knot_min, min_block_s):
    subs, z = piece["subs"], piece["z"]
    first, last = subs[0], subs[-1]

    def reach(speed):
        return max(run_min, run_factor * (min(speed / 60.0, lim.v_xy) ** 2) / (2.0 * lim.a_xy))
    d_in, d_out = first["seg"]["d"], last["seg"]["d"]
    def pitch(speed):                                     # no move under knot_min or min_block_s of motion
        return max(knot_min, min(speed / 60.0, lim.v_xy) * min_block_s)
    run_in, z_in = _run_points(head, first["a"], (-d_in[0], -d_in[1]), reach(first["seg"]["speed"]), z, run_lift,
                               pitch(first["seg"]["speed"]))
    run_out, z_out = _run_points(head, last["b"], d_out, reach(last["seg"]["speed"]), z, run_lift,
                                 pitch(last["seg"]["speed"]))
    if run_in:
        u, v, zf = run_in[-1]
        head._travel(u, v, zf)
        head._arm()                                       # (a travel that lands higher than asked is only clearer)
        for u, v, zf in list(reversed(run_in))[1:]:
            head._g1(u, v, zf, 0.0, first["seg"]["speed"])
        head._g1(first["a"][0], first["a"][1], z_in, 0.0, first["seg"]["speed"])
    else:
        head._travel(first["a"][0], first["a"][1], z)
        head._arm()
    if abs(head.zf - z) > 1e-6:                           # a stop to set Z: only where the ground beside forces it
        head._z_step(z, 1200 if z > head.zf else 600)
    speed = first["seg"]["speed"]
    for sub in subs:
        seg = sub["seg"]
        speed = seg["speed"] or speed
        if not sub["fire"]:
            if sub["tight"]:
                head._lifted(sub["b"][0], sub["b"][1], z, speed)       # a gap the module cannot cross at the band's Z
            else:
                head._g1(sub["b"][0], sub["b"][1], z, 0.0, speed)
            continue
        if abs(head.zf - z) > 1e-6:
            head._z_step(z, 1200 if z > head.zf else 600)
        k = min(1.0, lim.v_xy * 60.0 / speed)
        length = math.hypot(sub["b"][0] - sub["a"][0], sub["b"][1] - sub["a"][1])
        n = max(1, int(math.ceil(length / float(seg_max) - 1e-9))) if seg_max else 1
        for i in range(1, n + 1):
            f0, f1 = (i - 1) / float(n), i / float(n)
            a = (sub["a"][0] + (sub["b"][0] - sub["a"][0]) * f0, sub["a"][1] + (sub["b"][1] - sub["a"][1]) * f0)
            b = (sub["a"][0] + (sub["b"][0] - sub["a"][0]) * f1, sub["a"][1] + (sub["b"][1] - sub["a"][1]) * f1)
            h0, h1 = head.field.height(a[0], a[1]), head.field.height(b[0], b[1])
            t0, t1 = sub["t0"] + (sub["t1"] - sub["t0"]) * f0, sub["t0"] + (sub["t1"] - sub["t0"]) * f1
            meta = dict(n=seg["n"], t0=t0, t1=t1, power=seg["power"], speed=speed, k=k,
                        limit="xy speed" if k < 1.0 else None, slope=0.0, band=piece["band"],
                        err0=None if h0 is None else z - h0, err1=None if h1 is None else z - h1)
            head._g1(b[0], b[1], z, seg["power"] * k, speed * k, meta, lit=True)
        head.burned += length
    if run_out and z_out > head.zf + 1e-6:
        head._z_step(z_out, 1200)                         # up in place before running out under higher ground
    for u, v, zf in run_out:
        head._g1(u, v, zf, 0.0, speed)


STRATEGIES = ("flat", "follow", "bands")


def plan(moves, setup, strategy="follow", **options):
    """A Plan by name: "flat", "follow" or "bands"."""
    if strategy == "flat":
        return plan_flat(moves, setup, **options)
    if strategy == "follow":
        return plan_follow(moves, setup, **options)
    if strategy == "bands":
        return plan_bands(moves, setup, **options)
    raise SurfaceError("unknown strategy %r: flat, follow or bands" % (strategy,))
