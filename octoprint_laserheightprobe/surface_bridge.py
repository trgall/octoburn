# coding=utf-8
"""Surface mode for the LightBurn bridge: a flat LightBurn job burned on a measured surface that
is not flat, the head's Z following the height map. Pure: no OctoPrint, no machine.

The planning is surface_plan.Follower's (its module text says how Z, the feed and the power are
written, and what it refuses). This adds what the live bridge needs on top of it:

- field_from_map(): the plugin's stored height map (heightmap.build's dict: probe or red-dot
  points) as a surface.HeightField in LightBurn mm. Its heights are above the map's lowest point,
  so the focus Z the Follower is given is the focus on that point. Ground nobody measured is
  taken as no taller than the tallest point measured (the ceiling "max"): anything taller beside
  the work belongs on the obstacle list, as in flat mode.
- SurfaceEmitter: the Follower as the bridge's emitter, with two checks the offline planner does
  not make. Before every move it asks `stale()` whether the map still holds (the plugin says no
  once the map was replaced, the machine homed, or the map loaded into the firmware's mesh as
  well), and refuses the move if not. After it, every line is checked against the obstacle list
  (the boxes flat mode's guard keeps the module off), with the module's real height on that line:
  a travel that would pass over an obstacle too low goes up over it, across and down; a feed or a
  burn that would is refused, naming the obstacle. A refusal is a TranslateError, which the
  bridge turns into its alarm: stop, laser off, LightBurn told why.
- lift (a dry run's only): every Z written that much higher (at most the Z limit), after the
  plan and its checks. A first rehearsal can then trace the job well above the object, with the
  same refusals as the real run.

Obstacle heights are above the bed and the module's are above the map's lowest point, which is
on or above the bed, so the comparison errs towards the module being lower than it is.
"""
from __future__ import absolute_import, division

import re

from .rotary_gcode import MODULE_REACH, OBSTACLE_MARGIN, TranslateError
from .surface import HeightField, SurfaceError
from .surface_plan import Follower

_WORD = re.compile(r"\b([XYZF])(-?\d*\.?\d+)")
_Z = re.compile(r"\bZ(-?\d*\.?\d+)")


def field_from_map(height_map, offset, cell=1.0):
    """The stored height map as a HeightField in LightBurn mm: its probed (or red-dot) points,
    flat triangles between them, unknown outside them. offset: machine minus LightBurn for the
    module the map was made with (its points are where that module's beam was). Heights are
    above the map's lowest point; ground nobody measured is no taller than its highest one."""
    if not height_map or len(height_map.get("samples") or []) < 3:
        raise SurfaceError("the height map has fewer than 3 measured points: make it again")
    field = HeightField.from_height_map(height_map, use="samples", offset=offset, datum=0.0, cell=cell,
                                        source="height map (%s)" % (height_map.get("source") or "probe"))
    return field.with_ceiling("max")


def grid_size(height_map):
    """(nx, ny) when the map's points form a full grid, else None: how the mode describes it."""
    samples = (height_map or {}).get("samples") or []
    xs = set(round(float(s["machine_x"]) * 2) for s in samples)
    ys = set(round(float(s["machine_y"]) * 2) for s in samples)
    if samples and len(xs) * len(ys) == len(samples):
        return len(xs), len(ys)
    return None


def points_text(height_map):
    size = grid_size(height_map)
    if size is not None:
        return "%d x %d points" % size
    n = len((height_map or {}).get("samples") or [])
    return "%d point%s" % (n, "" if n == 1 else "s")


class SurfaceEmitter(Follower):
    """surface_plan.Follower with the bridge's map check and obstacle guard (see the module's text).

    obstacles: [{"box": [x0, y0, x1, y1] (LightBurn mm), "top": mm above the bed, "name": ...}].
    stale: a function returning why the map no longer holds (refused), or None."""

    def __init__(self, setup, obstacles=None, stale=None, **options):
        Follower.__init__(self, setup, **options)
        self.obstacles = [ob for ob in (obstacles or []) if ob.get("box")]
        self.stale = stale
        self.obstacle_offset = setup.offset          # the obstacles stay where they are when the crosshair moves the head
        reach = setup.profile.reach
        self.reach = tuple(max(a, b) for a, b in zip(reach, MODULE_REACH))
        self.head = None                             # machine (x, y, z) after the last line; None parts unknown
        self.lift = 0.0                              # mm every Z is written higher (a raised dry run)

    def forget(self):
        Follower.forget(self)
        self.head = None

    def emit(self, mv, check=True):
        why = self.stale() if self.stale is not None else None
        if why:
            raise SurfaceError(why)
        lines = self._guard(Follower.emit(self, mv, check))
        if self.lift:
            top = self.setup.z_max
            lines = [_Z.sub(lambda m: "Z%.3f" % min(float(m.group(1)) + self.lift, top), line)
                     if line.startswith(("G0", "G1")) else line for line in lines]
        return lines

    # -- the obstacle guard ------------------------------------------------------------------
    def _guard(self, lines):
        out = []
        for line in lines:
            if not (line.startswith("G0") or line.startswith("G1")):
                out.append(line)
                continue
            w = dict((k, float(v)) for k, v in _WORD.findall(line.split(";", 1)[0]))
            a = self.head or (None, None, None)
            b = (w.get("X", a[0]), w.get("Y", a[1]), w.get("Z", a[2]))
            hits = self._hits(a, b)
            if not hits:
                out.append(line)
            elif line.startswith("G0") and "X" in w and a[2] is not None and b[2] is not None:
                out += self._over(a, b, hits, int(w.get("F", self.setup.travel_feed)))
            else:
                raise TranslateError(self._message(hits[0], b))
            self.head = b
        return out

    def _bottom(self, z):
        """The height of the module's lowest point above the map's zero with the head at machine z."""
        return z - self.setup.focus_z + self.setup.profile.lowest

    def _hits(self, a, b):
        """The obstacles the module's outline would come over too low on the move from a to b (machine)."""
        if not self.obstacles or b[0] is None or b[1] is None or b[2] is None:
            return []
        ox, oy = self.obstacle_offset
        if a[0] is None or a[1] is None:
            a = (b[0], b[1], a[2])                   # from nobody knows where: only the target is checked
        us, vs = (a[0] - ox, b[0] - ox), (a[1] - oy, b[1] - oy)
        rx0, ry0, rx1, ry1 = self.reach
        m = OBSTACLE_MARGIN
        sweep = (min(us) - rx0 - m, min(vs) - ry0 - m, max(us) + rx1 + m, max(vs) + ry1 + m)
        low = self._bottom(min(z for z in (a[2], b[2]) if z is not None))
        hits = []
        for ob in self.obstacles:
            x0, y0, x1, y1 = ob["box"]
            if sweep[0] < x1 and x0 < sweep[2] and sweep[1] < y1 and y0 < sweep[3] \
                    and low < float(ob.get("top", 0.0)) + self.setup.margin:
                hits.append(ob)
        return hits

    def _over(self, a, b, hits, feed):
        """A travel from a to b that would come over an obstacle too low: up in place, across
        above it, and down at b (where the module must clear everything)."""
        top = max(float(ob.get("top", 0.0)) for ob in hits)
        need = self.setup.focus_z + top + self.setup.margin - self.setup.profile.lowest
        hop = max(a[2], b[2], need)
        if hop > self.setup.z_max + 1e-6:
            raise TranslateError("the travel to machine X%.1f Y%.1f would pass over %s (%.0f mm tall), and the head "
                                 "cannot rise high enough to clear it (Z%.1f needed, Z%g possible)"
                                 % (b[0], b[1], hits[0].get("name") or "an obstacle", top, hop, self.setup.z_max))
        out = []
        if hop > a[2] + 1e-6:
            out.append("G0 Z%.3f F1200" % hop)
        out.append("G0 X%.3f Y%.3f Z%.3f F%d" % (b[0], b[1], hop, feed))
        if b[2] < hop - 1e-6:
            down = self._hits((b[0], b[1], hop), b)
            if down:
                raise TranslateError(self._message(down[0], b))
            out.append("G0 Z%.3f F600" % b[2])
        return out

    def _message(self, ob, b):
        x0, y0, x1, y1 = ob["box"]
        u, v = b[0] - self.obstacle_offset[0], b[1] - self.obstacle_offset[1]
        return ("the laser module would come down over %s (LightBurn X%.0f..%.0f Y%.0f..%.0f, %.0f mm tall) for the "
                "move to X%.1f Y%.1f: move the design, or take the object away and clear it from the obstacle list"
                % (ob.get("name") or "an obstacle", x0, x1, y0, y1, float(ob.get("top", 0.0)), u, v))
