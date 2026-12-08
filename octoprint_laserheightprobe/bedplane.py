# coding=utf-8
"""The bed's slope against the head's travel: a plane fitted to red-dot readings. Pure, no OctoPrint.

Flat mode burns at one machine Z. A bed that is not parallel to the head's travel (an A350
measured about -0.25 mm per 100 mm in X and +0.25 in Y, 1.7 mm corner to corner) then leaves the
focus, which is good over about +-0.4 mm for the 10W, some 150 mm from where it was set. With one
stored slope, Flat mode writes Z = focus + ax * (X - x0) + ay * (Y - y0) (rotary_gcode.FlatEmitter).

Only the two slopes come from the measurement. The height does not: a red-dot reading is good to
about 0.2 mm in absolute terms, the differences between readings taken from one head height are
much better. The focus height a mode already has is taken as true at the ANCHOR (x0, y0), the
place where that focus was proven (a focus ladder's line, a red-dot reading), or the centre of the
readings when nothing says where.

A plane only: twist and bow are not followed. The readings are kept in the record, with what the
fit left over (rms, worst), so that a later fit can use them.

Everything here is in the machine's X and Y for the head with the beam on the point (LightBurn
plus the beam offset), and slopes are in mm per mm; the page and the API speak mm per 100 mm.
"""
from __future__ import absolute_import, division

import math

SLOPE_LIMIT = 0.5             # mm per 100 mm: a steeper "bed" is a sheet resting on something, not a bed
# The fail-safe bound: nowhere in the work area may the focus be more than Module gap - this LOWER
# than at the anchor. Then, even if the stored slope were entirely wrong and the bed flat, the
# module's lowest point (the Module gap under the focus) would still be this far above the work.
GAP_MARGIN = 0.5              # mm
REJECT_MM = 0.5               # a reading this far off the plane through the others is left out
MIN_READINGS = 6              # good readings a slope needs (a plane has three unknowns)
MIN_SPAN = 100.0              # mm the good readings must span in X and in Y
RMS_LIMIT = 0.3               # mm: what the plane may leave over (rms of the good readings)
GRID_DEFAULT = 3              # readings each way
GRID_RANGE = (2, 5)


class BedPlaneError(ValueError):
    pass


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def per_100(slope):
    """mm per mm -> mm per 100 mm."""
    return 100.0 * float(slope)


def slope_text(ax, ay):
    """"-0.25 / +0.25 mm per 100 mm": X first, then Y."""
    return "%+.2f / %+.2f mm per 100 mm" % (per_100(ax) + 0.0, per_100(ay) + 0.0)


def grid(x0, y0, x1, y1, nx=GRID_DEFAULT, ny=GRID_DEFAULT):
    """nx by ny points over the box, the near row first and each row the other way (a serpentine),
    as [(x, y)]."""
    low, high = GRID_RANGE
    if not (low <= nx <= high and low <= ny <= high):
        raise BedPlaneError("the readings are %d to %d each way (got %d by %d)" % (low, high, nx, ny))
    if nx * ny < MIN_READINGS:
        raise BedPlaneError("%d by %d is %d readings: a slope needs at least %d" % (nx, ny, nx * ny, MIN_READINGS))
    x0, x1 = sorted((float(x0), float(x1)))
    y0, y1 = sorted((float(y0), float(y1)))
    if x1 - x0 < MIN_SPAN or y1 - y0 < MIN_SPAN:
        raise BedPlaneError("the area is %g by %g mm: the readings must be at least %g mm apart both ways, or the "
                            "slope cannot be told from their noise" % (x1 - x0, y1 - y0, MIN_SPAN))
    out = []
    for j in range(ny):
        row = [(x0 + (x1 - x0) * i / float(nx - 1), y0 + (y1 - y0) * j / float(ny - 1)) for i in range(nx)]
        out += row if j % 2 == 0 else row[::-1]
    return out


def _plane(points):
    """Least squares h = c + ax * (x - mx) + ay * (y - my) through [(x, y, h)]: (ax, ay, mx, my, c),
    or None when the points do not span a plane (fewer than three, or all on one line)."""
    n = len(points)
    if n < 3:
        return None
    mx = sum(p[0] for p in points) / n
    my = sum(p[1] for p in points) / n
    mh = sum(p[2] for p in points) / n
    sxx = sum((p[0] - mx) ** 2 for p in points)
    syy = sum((p[1] - my) ** 2 for p in points)
    sxy = sum((p[0] - mx) * (p[1] - my) for p in points)
    sxh = sum((p[0] - mx) * (p[2] - mh) for p in points)
    syh = sum((p[1] - my) * (p[2] - mh) for p in points)
    det = sxx * syy - sxy * sxy
    if sxx < 1e-9 or syy < 1e-9 or det < 1e-6 * sxx * syy:
        return None
    return ((sxh * syy - syh * sxy) / det, (syh * sxx - sxh * sxy) / det, mx, my, mh)


def _at(plane, x, y):
    ax, ay, mx, my, c = plane
    return c + ax * (x - mx) + ay * (y - my)


def fit(readings, reject=REJECT_MM):
    """The plane through red-dot readings [dict(x, y, h)] (machine X, Y of the dot; h the surface's
    height, any zero). A reading more than `reject` mm off the plane through the OTHER readings
    is left out, the worst first, and the rest fitted again, until none is.

    Returns dict(ax, ay (mm per mm), centre [x, y] (of the good readings), n, rms, worst, span
    [x, y], readings: every reading with used and miss (mm off the final plane)). Raises
    BedPlaneError when no plane can be fitted at all. check() decides whether it may be stored."""
    pts = []
    for r in readings or []:
        if not (isinstance(r, dict) and all(_finite(r.get(k)) for k in ("x", "y", "h"))):
            raise BedPlaneError("a reading is not three numbers (x, y, h): %r" % (r,))
        pts.append((float(r["x"]), float(r["y"]), float(r["h"])))
    kept = list(range(len(pts)))
    while True:
        plane = _plane([pts[i] for i in kept])
        if plane is None:
            raise BedPlaneError("%d reading%s cannot give a slope: they must be at least three, and not all on one line"
                                % (len(kept), "" if len(kept) == 1 else "s"))
        worst, miss = None, 0.0
        for i in kept:
            others = _plane([pts[k] for k in kept if k != i])
            off = abs(pts[i][2] - _at(others if others is not None else plane, pts[i][0], pts[i][1]))
            if off > miss:
                worst, miss = i, off
        if worst is None or miss <= reject or len(kept) <= 3:
            break
        kept.remove(worst)
    ax, ay, mx, my, c = plane
    out = []
    for i, r in enumerate(readings):
        out.append(dict(r, used=i in kept, miss=round(pts[i][2] - _at(plane, pts[i][0], pts[i][1]), 4)))
    good = [r for r in out if r["used"]]
    xs, ys = [r["x"] for r in good], [r["y"] for r in good]
    return dict(ax=ax, ay=ay, centre=[round(mx, 3), round(my, 3)], n=len(good),
                rms=round(math.sqrt(sum(r["miss"] ** 2 for r in good) / len(good)), 4),
                worst=round(max(abs(r["miss"]) for r in good), 4),
                span=[round(max(xs) - min(xs), 2), round(max(ys) - min(ys), 2)], readings=out)


def check_slopes(ax, ay):
    """Refuse a slope steeper than SLOPE_LIMIT either way (mm per mm in)."""
    for name, value in (("X", ax), ("Y", ay)):
        if not _finite(value) or abs(per_100(value)) > SLOPE_LIMIT + 1e-9:
            raise BedPlaneError("the slope in %s would be %s mm per 100 mm, beyond +/-%g: a bed does not slope that "
                                "much. The sheet is probably resting on something, or is not of even thickness"
                                % (name, "%+.2f" % per_100(value) if _finite(value) else "not a number", SLOPE_LIMIT))


def check(found):
    """May this fit (fit()'s dict) be stored? Raises BedPlaneError with the reason when not."""
    left_out = len(found["readings"]) - found["n"]
    if found["n"] < MIN_READINGS:
        raise BedPlaneError("only %d good reading%s%s: a slope needs at least %d"
                            % (found["n"], "" if found["n"] == 1 else "s",
                               " (%d left out, more than %g mm off the others)" % (left_out, REJECT_MM) if left_out else "",
                               MIN_READINGS))
    if found["span"][0] < MIN_SPAN or found["span"][1] < MIN_SPAN:
        raise BedPlaneError("the good readings span %g mm in X and %g mm in Y: they must span at least %g mm both "
                            "ways, or the slope cannot be told from their noise"
                            % (found["span"][0], found["span"][1], MIN_SPAN))
    check_slopes(found["ax"], found["ay"])
    if found["rms"] > RMS_LIMIT:
        raise BedPlaneError("the readings do not lie on one flat slope: they are %.2f mm off it on average (%.2f at "
                            "the worst), and at most %g is allowed. Is the sheet flat on the bed, and matt?"
                            % (found["rms"], found["worst"], RMS_LIMIT))


def clean(record):
    """A stored slope (or a candidate) as it must be to be used, or None: not a dict, slopes that
    are not numbers or steeper than the limit, a centre (the middle of the readings; a typed slope
    has none) or an anchor (a place given with a measurement) that is there and is not two numbers."""
    if not isinstance(record, dict):
        return None
    ax, ay = record.get("ax"), record.get("ay")
    if not (_finite(ax) and _finite(ay)) or max(abs(per_100(ax)), abs(per_100(ay))) > SLOPE_LIMIT + 1e-9:
        return None
    for key in ("centre", "anchor"):
        if record.get(key) is not None and point(record.get(key)) is None:
            return None
    return record


def point(value):
    """(x, y) from a stored pair of numbers, or None."""
    if not isinstance(value, (list, tuple)) or len(value) != 2 or not all(_finite(v) for v in value):
        return None
    return float(value[0]), float(value[1])


def focus_range(focus_z, plane, corners):
    """(lowest, highest, where lowest, where highest) of the focus Z over the corners [(x, y)]
    (machine X, Y) for plane (ax, ay, x0, y0)."""
    ax, ay, x0, y0 = plane
    zs = [(focus_z + ax * (x - x0) + ay * (y - y0), (x, y)) for x, y in corners]
    low, high = min(zs), max(zs)
    return low[0], high[0], low[1], high[1]
