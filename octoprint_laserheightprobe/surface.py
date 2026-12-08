# coding=utf-8
"""A height field for laser work on a surface that is not flat, and the laser module's clearance
over it. Pure: numpy only (from closeup_libs, inside the functions), no OctoPrint, no machine.

The field
---------
HeightField is one object for every height source: a regular grid of heights in millimetres above
the bed, in LightBurn's X, Y, with a mask of the cells that were really measured.

- x (nx) and y (ny) are the grid lines, ascending and evenly spaced; the grids are (ny, nx), as
  stereo.measure and fusion.fuse return them.
- A cell that was not measured is unknown. Nothing here extrapolates: height() answers None
  outside the measured cells, and a caller must refuse to burn there. With a margin, a point
  counts as measured only if every cell within that distance is.
- upper, where the source gives one (fusion.fuse does), is "the surface is no higher than this".
  ceiling is the same statement for the cells nobody measured and for everything beyond the
  grid: the tallest thing that could be there. It is infinite unless the caller says otherwise,
  and then the module may not go near unmeasured ground at all.
- Between grid lines the height is bilinear. Slope and curvature along a direction are central
  differences over a stated span (1 mm by default), so one noisy cell does not decide them.

Sources: from_points (probe or red-dot points anywhere: a triangulated surface, unknown outside
the points and across gaps wider than max_edge), from_height_map (the plugin's stored
height_map.json: its probed samples, or the firmware mesh as the printer applies it) and
from_grid (any grid in its own frame). The sources the plugin does not use are not installed with
it: tools/offline/surface_sources.py makes a field from a stereo or fusion result, loads one from
a file, and has the synthetic ones the tests and the comparison tool use.

The module and its clearance
----------------------------
ModuleProfile is the underside of the laser module as rectangles round the beam, each with the
height of that part above the focal point. Until the module is measured the profile is a flat
plate the size of the module's outline (rotary_gcode.MODULE_REACH) at module_gap above the
focus: the lowest point of the module is assumed to be everywhere under it. That is
conservative, and on a slope it refuses a great deal; nozzle() is the shape to measure towards.

clearance(field, x, y, z, profile) is the smallest gap between the module and the surface with
the beam at LightBurn (x, y) and the FOCAL POINT at height z above the bed (z = the surface's
height there means "in focus"; a caller adds the machine Z of bed focus). While burning, the
surface is the measured height where there is one and the upper bound elsewhere; for travel
(travel=True) it is the upper bound everywhere. It is worked out once per profile as the height
the focal point needs at every grid node (the surface pushed up through the module's shape) and
read back bilinearly; each rectangle is widened by one cell, so the figure between nodes errs low.
"""
from __future__ import absolute_import, division

import json
import math

from .closeup_libs import CloseupError, cv as _cv, np as _np
from .rotary_gcode import MODULE_REACH, TranslateError

DEFAULT_GAP = 10.0            # mm: settings.DEFAULTS["module_gap"], the bare 10W hood
SPAN = 1.0                    # mm: the least length slope and curvature are taken over
INF = float("inf")


class SurfaceError(TranslateError):
    """The surface cannot be worked on as asked (a TranslateError, so the bridge reports it)."""


# -- the laser module ---------------------------------------------------------------------------
class ModuleProfile(object):
    """rects: [(x0, y0, x1, y1, gap)]: a part of the module's underside reaching from x0 to x1 and
    y0 to y1 round the beam (mm, LightBurn's axes), gap mm above the focal point."""

    def __init__(self, rects, name="measured"):
        self.rects = [tuple(float(v) for v in r) for r in rects]
        if not self.rects:
            raise SurfaceError("the module profile has no parts")
        for x0, y0, x1, y1, gap in self.rects:
            if not (x0 <= x1 and y0 <= y1 and all(math.isfinite(v) for v in (x0, y0, x1, y1, gap))):
                raise SurfaceError("module profile part %r: not a rectangle with a gap" % ((x0, y0, x1, y1, gap),))
        self.name = name
        self.lowest = min(r[4] for r in self.rects)
        self.reach = (max(-r[0] for r in self.rects), max(-r[1] for r in self.rects),
                      max(r[2] for r in self.rects), max(r[3] for r in self.rects))

    @classmethod
    def plate(cls, gap=DEFAULT_GAP, reach=MODULE_REACH):
        """The default: the whole outline (reach: -X, -Y, +X, +Y from the beam) at one gap."""
        return cls([(-reach[0], -reach[1], reach[2], reach[3], gap)], name="plate %g mm" % gap)

    @classmethod
    def nozzle(cls, gap, radius, body_gap, reach=MODULE_REACH):
        """A round nozzle of this radius round the beam at gap, the rest of the outline at
        body_gap. The disc is covered by five strips, so it errs wide."""
        rects = [(-reach[0], -reach[1], reach[2], reach[3], body_gap)]
        n = 5
        for k in range(n):
            y0, y1 = -radius + 2.0 * radius * k / n, -radius + 2.0 * radius * (k + 1) / n
            near = min(abs(y0), abs(y1)) if y0 * y1 > 0 else 0.0
            half = math.sqrt(max(radius * radius - near * near, 0.0))
            rects.append((-half, y0, half, y1, gap))
        return cls(rects, name="nozzle r%g at %g mm, body at %g mm" % (radius, gap, body_gap))

    def key(self):
        return tuple(self.rects)

    def to_dict(self):
        return dict(name=self.name, rects=[list(r) for r in self.rects])

    @classmethod
    def from_dict(cls, data):
        return cls(data["rects"], name=data.get("name", "measured"))


def _window_max(a, lo, hi, axis):
    """out[i] = max(a[i + lo .. i + hi]) along axis; cells past the ends do not count."""
    np = _np()
    a = np.moveaxis(a, axis, -1)
    n, w = a.shape[-1], hi - lo + 1
    left, right = max(0, -lo), max(0, hi)
    total = n + left + right + w
    total += (-total) % w
    b = np.full(a.shape[:-1] + (total,), -INF)
    b[..., left:left + n] = a
    blocks = b.reshape(a.shape[:-1] + (total // w, w))
    g = np.maximum.accumulate(blocks, axis=-1).reshape(b.shape)
    h = np.maximum.accumulate(blocks[..., ::-1], axis=-1)[..., ::-1].reshape(b.shape)
    start = np.arange(n) + lo + left
    return np.moveaxis(np.maximum(h[..., start], g[..., start + w - 1]), -1, axis)


class _Need(object):
    """The lowest height of the focal point at which the module touches the surface, at every
    node of the field's grid and out to the module's reach beyond it."""

    def __init__(self, field, profile, travel):
        np = _np()
        sx, sy = field.step
        surface = field.upper if travel else np.where(field.valid, field.h, field.upper)
        rx = int(math.ceil(max(profile.reach[0], profile.reach[2]) / sx)) + 2
        ry = int(math.ceil(max(profile.reach[1], profile.reach[3]) / sy)) + 2
        big = np.full((surface.shape[0] + 4 * ry, surface.shape[1] + 4 * rx), float(field.ceiling))
        big[2 * ry:2 * ry + surface.shape[0], 2 * rx:2 * rx + surface.shape[1]] = surface
        need = np.full(big.shape, -INF)
        for x0, y0, x1, y1, gap in profile.rects:
            lo_x, hi_x = int(math.floor(x0 / sx)) - 1, int(math.ceil(x1 / sx)) + 1
            lo_y, hi_y = int(math.floor(y0 / sy)) - 1, int(math.ceil(y1 / sy)) + 1
            need = np.maximum(need, _window_max(_window_max(big, lo_x, hi_x, 1), lo_y, hi_y, 0) - gap)
        keep = need[ry:-ry, rx:-rx]                     # the outer band's windows ran off the array
        self.x0, self.y0 = float(field.x[0]) - rx * sx, float(field.y[0]) - ry * sy
        self.sx, self.sy = sx, sy
        self.ny, self.nx = keep.shape
        self.grid = keep.tolist()
        self.beyond = float(field.ceiling) - profile.lowest
        self.highest = float(keep.max())

    def stops(self, a, b):
        """The places on the straight line from a to b (as fractions 0..1) at which to check a
        move's clearance: both ends and every crossing of a grid line. That is enough: each node
        covers the module's footprint widened by one cell on every side, so inside a cell the
        module needs no more than the lowest of the cell's four corners, and so no more than
        where the line enters or leaves the cell; Z is straight between the two."""
        ts = [0.0, 1.0]
        for p0, p1, origin, step, count in ((a[0], b[0], self.x0, self.sx, self.nx), (a[1], b[1], self.y0, self.sy, self.ny)):
            if abs(p1 - p0) < 1e-12:
                continue
            lo, hi = sorted(((p0 - origin) / step, (p1 - origin) / step))
            for k in range(max(0, int(math.ceil(lo))), min(count - 1, int(math.floor(hi))) + 1):
                ts.append((origin + k * step - p0) / (p1 - p0))
        return sorted(t for t in set(ts) if 0.0 <= t <= 1.0)

    def at(self, x, y):
        fx, fy = (x - self.x0) / self.sx, (y - self.y0) / self.sy
        if not (0.0 <= fx <= self.nx - 1 and 0.0 <= fy <= self.ny - 1):      # NaN lands here too
            return self.beyond if fx == fx and fy == fy else INF
        i, j = min(int(fx), self.nx - 2), min(int(fy), self.ny - 2)
        u, w = fx - i, fy - j
        r0, r1 = self.grid[j], self.grid[j + 1]
        a, b, c, d = r0[i], r0[i + 1], r1[i], r1[i + 1]
        if a == INF or b == INF or c == INF or d == INF:
            return INF
        return (a * (1 - u) + b * u) * (1 - w) + (c * (1 - u) + d * u) * w


# -- the height field ---------------------------------------------------------------------------
class HeightField(object):
    """Heights above the bed on a regular grid in LightBurn mm. See the module's text."""

    def __init__(self, x, y, height, valid=None, upper=None, sigma=None, ceiling=INF, source="grid"):
        np = _np()
        self.x, self.y = np.asarray(x, float).ravel(), np.asarray(y, float).ravel()
        h = np.array(height, float)
        if self.x.size < 2 or self.y.size < 2 or h.shape != (self.y.size, self.x.size):
            raise SurfaceError("a height field needs a grid of at least 2 x 2 heights, (ny, nx)")
        sx = (self.x[-1] - self.x[0]) / (self.x.size - 1)
        sy = (self.y[-1] - self.y[0]) / (self.y.size - 1)
        if not (sx > 0 and sy > 0 and np.allclose(np.diff(self.x), sx, atol=1e-6 + 1e-3 * sx)
                and np.allclose(np.diff(self.y), sy, atol=1e-6 + 1e-3 * sy)):
            raise SurfaceError("a height field's grid lines must be evenly spaced and ascending")
        self.step = (float(sx), float(sy))
        ok = np.isfinite(h) if valid is None else (np.asarray(valid, bool) & np.isfinite(h))
        self.valid = ok
        self.h = np.where(ok, h, np.nan)
        self.sigma = None if sigma is None else np.asarray(sigma, float)
        self.ceiling = float(ceiling)
        self.has_upper = upper is not None
        if upper is None:
            up = np.where(ok, self.h, self.ceiling)
        else:
            up = np.array(upper, float)
            if up.shape != h.shape:
                raise SurfaceError("the upper bound's grid does not match the heights'")
            up = np.where(np.isfinite(up), up, self.ceiling)
            up = np.where(ok, np.maximum(up, self.h), up)
        self.upper = up
        self.source = source
        self._h = self.h.tolist()
        self._masks, self._needs = {}, {}
        self._x0, self._y0 = float(self.x[0]), float(self.y[0])
        self.ny, self.nx = h.shape

    # -- what was measured ---------------------------------------------------------------------
    def _mask(self, margin):
        """Rows of booleans: the cell and everything within margin mm of it is measured."""
        key = round(float(margin), 3)
        if key not in self._masks:
            np = _np()
            ok = self.valid
            if key > 0:
                mx, my = int(math.ceil(key / self.step[0])), int(math.ceil(key / self.step[1]))
                bad = np.full((self.ny + 2 * my, self.nx + 2 * mx), 1.0)        # beyond the grid: unknown
                bad[my:my + self.ny, mx:mx + self.nx] = (~ok).astype(float)
                bad = _window_max(_window_max(bad, -mx, mx, 1), -my, my, 0)
                ok = bad[my:my + self.ny, mx:mx + self.nx] < 0.5
            self._masks[key] = ok.tolist()
        return self._masks[key]

    def _cell(self, x, y):
        fx, fy = (x - self._x0) / self.step[0], (y - self._y0) / self.step[1]
        if not (-1e-9 <= fx <= self.nx - 1 + 1e-9 and -1e-9 <= fy <= self.ny - 1 + 1e-9):   # NaN: outside
            return None
        i, j = min(max(int(fx), 0), self.nx - 2), min(max(int(fy), 0), self.ny - 2)
        return i, j, min(max(fx - i, 0.0), 1.0), min(max(fy - j, 0.0), 1.0)

    def measured(self, x, y, margin=0.0):
        """True if the height at (x, y) is measured, and everything within margin mm of it."""
        return self.height(x, y, margin) is not None

    def height(self, x, y, margin=0.0):
        """The height at (x, y), or None where it was not measured (never a guess)."""
        c = self._cell(x, y)
        if c is None:
            return None
        i, j, u, w = c
        ok = self._mask(margin)
        # a point on a grid line needs only that line's nodes
        iu, jw = (i + 1 if u > 1e-9 else i), (j + 1 if w > 1e-9 else j)
        i0, j0 = (i if u < 1 - 1e-9 else i + 1), (j if w < 1 - 1e-9 else j + 1)
        if not (ok[j0][i0] and ok[j0][iu] and ok[jw][i0] and ok[jw][iu]):
            return None
        r0, r1 = self._h[j0], self._h[jw]
        a, b, c2, d = r0[i0], r0[iu], r1[i0], r1[iu]
        return (a * (1 - u) + b * u) * (1 - w) + (c2 * (1 - u) + d * u) * w

    def heights(self, xs, ys, margin=0.0):
        """height() for arrays: NaN where not measured."""
        np = _np()
        xs, ys = np.asarray(xs, float), np.asarray(ys, float)
        flat = [self.height(float(px), float(py), margin) for px, py in zip(xs.ravel(), ys.ravel())]
        return np.array([np.nan if v is None else v for v in flat], float).reshape(xs.shape)

    def gradient(self, x, y):
        """(dh/dx, dh/dy) of the bilinear surface at (x, y), or None where not measured."""
        c = self._cell(x, y)
        if c is None or self.height(x, y) is None:
            return None
        i, j, u, w = c
        r0, r1 = self._h[j], self._h[j + 1]
        vals = (r0[i], r0[i + 1], r1[i], r1[i + 1])
        if any(v != v for v in vals):                    # on a grid line beside an unknown cell
            return None
        a, b, c2, d = vals
        return (((b - a) * (1 - w) + (d - c2) * w) / self.step[0],
                ((c2 - a) * (1 - u) + (d - b) * u) / self.step[1])

    def _span(self, span):
        return max(SPAN, 2.0 * max(self.step)) if span is None else float(span)

    def slope_along(self, x, y, dx, dy, span=None):
        """dh/ds at (x, y) along the direction (dx, dy): the central difference over span mm
        (default 1 mm, or two cells), the bilinear gradient beside unknown ground, None on it."""
        n = math.hypot(dx, dy)
        if n < 1e-12:
            return 0.0
        dx, dy, half = dx / n, dy / n, 0.5 * self._span(span)
        a, b = self.height(x - dx * half, y - dy * half), self.height(x + dx * half, y + dy * half)
        if a is not None and b is not None:
            return (b - a) / (2.0 * half)
        g = self.gradient(x, y)
        return None if g is None else g[0] * dx + g[1] * dy

    def curvature_along(self, x, y, dx, dy, span=None):
        """d2h/ds2 at (x, y) along (dx, dy), over span mm; None where any of the three heights is
        unknown. Following it at speed v needs a Z acceleration of v * v * this."""
        n = math.hypot(dx, dy)
        if n < 1e-12:
            return 0.0
        dx, dy, half = dx / n, dy / n, 0.5 * self._span(span)
        a, m, b = (self.height(x - dx * half, y - dy * half), self.height(x, y),
                   self.height(x + dx * half, y + dy * half))
        if a is None or m is None or b is None:
            return None
        return (a - 2.0 * m + b) / (half * half)

    # -- the whole field -----------------------------------------------------------------------
    def bounds(self):
        """(x0, y0, x1, y1) of the grid."""
        return float(self.x[0]), float(self.y[0]), float(self.x[-1]), float(self.y[-1])

    def range(self):
        """(lowest, highest) measured height."""
        np = _np()
        if not self.valid.any():
            raise SurfaceError("the height field has no measured cell")
        return float(np.nanmin(self.h)), float(np.nanmax(self.h))

    def top(self):
        """Nothing known or assumed is higher than this: the upper bound's highest value (it
        holds the ceiling wherever a cell is unknown) and the ceiling beyond the grid."""
        np = _np()
        return max(float(np.max(self.upper)), self.ceiling)

    def coverage(self):
        return float(self.valid.mean())

    def with_ceiling(self, ceiling):
        """The same field with another ceiling ("max": its own highest measured point)."""
        c = self.range()[1] if ceiling == "max" else float(ceiling)
        return HeightField(self.x, self.y, self.h, self.valid, self.upper if self.has_upper else None,
                           self.sigma, ceiling=c, source=self.source)

    def smoothed(self, radius):
        """A copy with every measured cell replaced by the mean of the measured cells within
        radius mm of it in X and in Y (a square window). Unknown cells stay unknown."""
        np = _np()
        if radius <= 0:
            return self
        rx, ry = int(round(radius / self.step[0])), int(round(radius / self.step[1]))
        if rx == 0 and ry == 0:
            return self

        def box(a):
            c = np.zeros((self.ny + 1, self.nx + 1))
            c[1:, 1:] = np.cumsum(np.cumsum(a, 0), 1)
            j0 = np.clip(np.arange(self.ny) - ry, 0, self.ny)[:, None]
            j1 = np.clip(np.arange(self.ny) + ry + 1, 0, self.ny)[:, None]
            i0 = np.clip(np.arange(self.nx) - rx, 0, self.nx)[None, :]
            i1 = np.clip(np.arange(self.nx) + rx + 1, 0, self.nx)[None, :]
            return c[j1, i1] - c[j0, i1] - c[j1, i0] + c[j0, i0]
        total, count = box(np.where(self.valid, self.h, 0.0)), box(self.valid.astype(float))
        mean = np.where(self.valid, total / np.maximum(count, 1.0), np.nan)
        return HeightField(self.x, self.y, mean, self.valid, self.upper if self.has_upper else None,
                           self.sigma, ceiling=self.ceiling, source=self.source + ", smoothed %g mm" % radius)

    def need(self, profile, travel=False):
        key = (profile.key(), bool(travel))
        if key not in self._needs:
            self._needs[key] = _Need(self, profile, travel)
        return self._needs[key]

    # -- files ---------------------------------------------------------------------------------
    def to_dict(self):
        np = _np()

        def rows(a):
            return [[None if not math.isfinite(v) else round(v, 4) for v in row] for row in np.asarray(a, float).tolist()]
        return dict(kind="octoburn height field", x0=float(self.x[0]), y0=float(self.y[0]), step=list(self.step),
                    nx=self.nx, ny=self.ny, height=rows(self.h), upper=rows(self.upper) if self.has_upper else None,
                    ceiling=self.ceiling if math.isfinite(self.ceiling) else None, source=self.source)

    @classmethod
    def from_dict(cls, data):
        np = _np()

        def grid(rows):
            return np.array([[np.nan if v is None else v for v in row] for row in rows], float)
        x = data["x0"] + data["step"][0] * np.arange(data["nx"])
        y = data["y0"] + data["step"][1] * np.arange(data["ny"])
        return cls(x, y, grid(data["height"]), upper=None if data.get("upper") is None else grid(data["upper"]),
                   ceiling=INF if data.get("ceiling") is None else data["ceiling"], source=data.get("source", "file"))

    def save(self, path):
        with open(path, "w") as handle:
            json.dump(self.to_dict(), handle)

    # -- sources -------------------------------------------------------------------------------
    @classmethod
    def from_grid(cls, x, y, height, valid=None, upper=None, sigma=None, offset=(0.0, 0.0), datum=0.0, **kw):
        """A grid in its own frame: LightBurn = its x, y minus offset; datum is added to every
        height (the height above the bed of the source's zero)."""
        np = _np()
        return cls(np.asarray(x, float) - offset[0], np.asarray(y, float) - offset[1],
                   np.asarray(height, float) + datum, valid=valid,
                   upper=None if upper is None else np.asarray(upper, float) + datum, sigma=sigma, **kw)

    @classmethod
    def from_points(cls, points, cell=1.0, max_edge=None, offset=(0.0, 0.0), datum=0.0, **kw):
        """Probe or red-dot points [(x, y, height), ...] anywhere: flat triangles between them
        (Delaunay, by OpenCV), sampled every cell mm or a little finer. Unknown outside the points' hull and inside
        any triangle with a side longer than max_edge (default: 3 times the typical spacing), so a
        hole in the points stays a hole."""
        np = _np()
        pts = {}
        for p in points:
            key = (round(float(p[0]) - offset[0], 3), round(float(p[1]) - offset[1], 3))
            pts.setdefault(key, []).append(float(p[2]) + datum)
        if len(pts) < 3:
            raise SurfaceError("a height field needs at least 3 points that are not in one place")
        xy = np.array(sorted(pts), float)
        hs = np.array([sum(pts[k]) / len(pts[k]) for k in sorted(pts)], float)
        if not (np.isfinite(xy).all() and np.isfinite(hs).all()):
            raise SurfaceError("a point's position or height is not a number")
        tris = _triangles(xy)
        if not len(tris):
            raise SurfaceError("the points lie on one line: no surface between them")
        if max_edge is None:
            d = np.hypot(xy[:, None, 0] - xy[None, :, 0], xy[:, None, 1] - xy[None, :, 1])
            d[d == 0] = INF
            max_edge = 3.0 * float(np.median(d.min(axis=1)))
        # grid lines from the first point to the last on each axis, so the outermost points lie on them
        (x0, y0), (x1, y1) = xy.min(axis=0), xy.max(axis=0)
        if x1 - x0 < 1e-6 or y1 - y0 < 1e-6:
            raise SurfaceError("the points lie on one line: no surface between them")
        x = np.linspace(x0, x1, max(1, int(math.ceil((x1 - x0) / cell - 1e-9))) + 1)
        y = np.linspace(y0, y1, max(1, int(math.ceil((y1 - y0) / cell - 1e-9))) + 1)
        grid = np.full((y.size, x.size), np.nan)
        for a, b, c in tris:
            (ax, ay), (bx, by), (cx, cy) = xy[a], xy[b], xy[c]
            if max(math.hypot(ax - bx, ay - by), math.hypot(bx - cx, by - cy), math.hypot(cx - ax, cy - ay)) > max_edge:
                continue
            det = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
            if abs(det) < 1e-12:
                continue
            i0, i1 = np.searchsorted(x, [min(ax, bx, cx) - 1e-9, max(ax, bx, cx) + 1e-9])
            j0, j1 = np.searchsorted(y, [min(ay, by, cy) - 1e-9, max(ay, by, cy) + 1e-9])
            gx, gy = np.meshgrid(x[i0:i1], y[j0:j1])
            wa = ((by - cy) * (gx - cx) + (cx - bx) * (gy - cy)) / det
            wb = ((cy - ay) * (gx - cx) + (ax - cx) * (gy - cy)) / det
            wc = 1.0 - wa - wb
            inside = (wa >= -1e-9) & (wb >= -1e-9) & (wc >= -1e-9)
            part = grid[j0:j1, i0:i1]
            part[inside] = (wa * hs[a] + wb * hs[b] + wc * hs[c])[inside]
        kw.setdefault("source", "points")
        return cls(x, y, grid, **kw)

    @classmethod
    def from_height_map(cls, height_map, use="samples", offset=(0.0, 0.0), datum=None, cell=1.0, **kw):
        """The plugin's stored map (heightmap.build's dict, as map_build and the red-dot map save
        it). Its heights are above its lowest point: datum (default its zero_h, else 0) is that
        point's height above the bed. offset: the bridge offset (machine minus LightBurn).
        use="samples": the probed points themselves, through from_points. use="mesh": the
        11 x 11 firmware mesh as the printer would apply it (compositor.surface_from_map), over
        the probed points' bounding box only: what today's firmware levelling follows."""
        np = _np()
        samples = height_map.get("samples") or []
        if datum is None:
            datum = float(height_map.get("zero_h") or 0.0)
        if len(samples) < 3:
            raise SurfaceError("the height map has no probed samples to make a field from")
        if use == "samples":
            kw.setdefault("source", "height map samples")
            return cls.from_points([(s["machine_x"], s["machine_y"], s["height"]) for s in samples],
                                   cell=cell, offset=offset, datum=datum, **kw)
        if use != "mesh":
            raise SurfaceError("use is 'samples' or 'mesh'")
        from . import compositor
        at = compositor.surface_from_map(height_map["nodes"], height_map["start"], height_map["spacing"], (0.0, 0.0))
        mx = [s["machine_x"] for s in samples]
        my = [s["machine_y"] for s in samples]
        x = min(mx) + cell * np.arange(max(2, int((max(mx) - min(mx)) / cell + 1e-9) + 1))
        y = min(my) + cell * np.arange(max(2, int((max(my) - min(my)) / cell + 1e-9) + 1))
        gx, gy = np.meshgrid(x, y)
        kw.setdefault("source", "firmware mesh")
        return cls.from_grid(x, y, at(gx, gy), offset=offset, datum=datum, **kw)


def _triangles(xy):
    """Delaunay triangles of the points (n, 2) as index triples."""
    np, cv2 = _np(), _cv()
    lo, hi = xy.min(axis=0), xy.max(axis=0)
    sub = cv2.Subdiv2D((int(math.floor(lo[0])) - 2, int(math.floor(lo[1])) - 2,
                        int(math.ceil(hi[0] - lo[0])) + 5, int(math.ceil(hi[1] - lo[1])) + 5))
    for px, py in xy:
        sub.insert((float(px), float(py)))
    index = dict(((round(float(np.float32(px)), 2), round(float(np.float32(py)), 2)), k) for k, (px, py) in enumerate(xy))
    out = []
    for t in sub.getTriangleList():
        ids = [index.get((round(float(t[k]), 2), round(float(t[k + 1]), 2))) for k in (0, 2, 4)]
        if None not in ids and len(set(ids)) == 3:
            out.append(tuple(ids))
    return out


# -- clearance ----------------------------------------------------------------------------------
def clearance(field, x, y, z, profile=None, travel=False):
    """The smallest gap (mm) between the laser module and the surface with the beam at LightBurn
    (x, y) and the focal point at height z above the bed. Negative: the module is in the surface.
    -inf: the module is over ground nobody measured and the field has no ceiling for it.
    travel=True measures against the upper bound instead of the measured heights."""
    profile = ModuleProfile.plate() if profile is None else profile
    need = field.need(profile, travel).at(x, y)
    return -INF if need == INF else z - need


def segment_clearance(field, p0, p1, z0, z1, profile=None, travel=False):
    """(lowest clearance, (x, y) where) along a straight move of the beam from p0 at focal height
    z0 to p1 at z1: looked at at both ends and wherever the move crosses a line of the field's grid."""
    profile = ModuleProfile.plate() if profile is None else profile
    need = field.need(profile, travel)
    worst, where = INF, p0
    for t in need.stops(p0, p1):
        x, y = p0[0] + (p1[0] - p0[0]) * t, p0[1] + (p1[1] - p0[1]) * t
        need_here = need.at(x, y)
        gap = -INF if need_here == INF else z0 + (z1 - z0) * t - need_here
        if gap < worst:
            worst, where = gap, (x, y)
    return worst, where


def segment_clear(field, p0, p1, z0, z1, margin=0.5, profile=None, travel=False):
    """True if the module stays at least margin mm clear of the surface along the move."""
    return segment_clearance(field, p0, p1, z0, z1, profile, travel)[0] >= margin


__all__ = ["CloseupError", "HeightField", "ModuleProfile", "SurfaceError", "clearance", "segment_clearance",
           "segment_clear"]
