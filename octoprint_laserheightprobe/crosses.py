# coding=utf-8
"""The calibration crosses, found in what LightBurn burned, and the paper they go on.

The camera is lined up with the laser from crosses the beam burned (stage B). They used to have
to be at four fixed places, and paper that did not cover those places failed the step. Now the
crosses may be burned anywhere: every job burned through the bridge in flat mode leaves its
laser-on lines in the last burn's record (burns.BurnTracker), and find() picks the crosses out
of those lines. The plugin only reads what LightBurn burned: nothing here arms or fires.

A cross is two burned lines of about the same length (SIZE_MIN to SIZE_MAX mm), one along X
and one along Y (the photo reader, cvio.refine_cross, looks for the arms along the photo's
rows and columns), crossing near their middles, with nothing else burned close by. LightBurn
may send a line in pieces, in either direction and more than once (passes): pieces on one
line that touch or overlap are one stroke.

The paper: a light sheet on a darker bed, found in the overview photo (cvio.find_paper) and
turned into LightBurn mm by the plugin. inside() and safe_box() say where a cross fits on it.

Plain Python, no numpy, no OpenCV, no OctoPrint.
"""
from __future__ import absolute_import, division

import math

SIZE_MIN, SIZE_MAX = 8.0, 30.0     # mm: a cross's lines are this long (the file's crosses are 16)
AXIS_TOL_DEG = 3.0                 # a cross's lines run along X and Y to within this
LENGTH_RATIO = 0.8                 # the shorter line is at least this share of the longer
MIDDLE_SHARE = 0.1                 # the lines cross within this share of their length from each middle...
MIDDLE_MIN = 1.0                   # ... or this many mm, whichever is more
LINE_TOL = 0.3                     # mm sideways: pieces within this of one line are that line
GAP_TOL = 0.5                      # mm along the line: pieces this close end to end are one stroke
CLEAR_MM = 12.0                    # nothing else is burned within this of a cross's centre (the reader's window is 7)
LINES_MAX = 400                    # a burn with more lines than this is not looked at: crosses are a few dozen
NEED = 3                           # crosses needed (4 recommended)
SPREAD_MIN = 40.0                  # mm between the two crosses farthest apart, at least
OFF_LINE_MIN = 20.0                # mm: at least one cross this far off the line through those two
PAPER_MARGIN = 10.0                # mm a cross's centre stays inside the paper's edge
PAPER_MARGIN_ROUGH = 25.0          # the same while the camera is not lined up with the laser yet (placed to about 15 mm)

NOT_CROSSES = ("a cross is two lines %g to %g mm long, one along X and one along Y, crossing in their middles, "
               "with nothing else burned within %g mm" % (SIZE_MIN, SIZE_MAX, CLEAR_MM))


def _length(s):
    return math.hypot(s[2] - s[0], s[3] - s[1])


def _along(ref, x, y):
    """(along, sideways) of a point in the frame of the line ref: mm from its first end."""
    length = _length(ref)
    ux, uy = (ref[2] - ref[0]) / length, (ref[3] - ref[1]) / length
    dx, dy = x - ref[0], y - ref[1]
    return dx * ux + dy * uy, dy * ux - dx * uy


def _joined(a, b):
    """The one stroke a and b make, or None when they are not pieces of one line that touch."""
    ref, other = (a, b) if _length(a) >= _length(b) else (b, a)
    length = _length(ref)
    ends = [_along(ref, other[0], other[1]), _along(ref, other[2], other[3])]
    if max(abs(e[1]) for e in ends) > LINE_TOL:
        return None
    lo, hi = min(e[0] for e in ends), max(e[0] for e in ends)
    if lo > length + GAP_TOL or hi < -GAP_TOL:
        return None
    ux, uy = (ref[2] - ref[0]) / length, (ref[3] - ref[1]) / length
    t0, t1 = min(0.0, lo), max(length, hi)
    return (ref[0] + ux * t0, ref[1] + uy * t0, ref[0] + ux * t1, ref[1] + uy * t1)


def strokes(segments):
    """The burned lines as whole strokes [(x0, y0, x1, y1)]: pieces of one line that touch or
    overlap (a line sent in parts, back and forth, or in several passes) joined into one."""
    out = []
    for s in segments:
        s = tuple(float(v) for v in s[:4])
        if _length(s) < 1e-6:
            continue
        while True:                                # a piece may bridge two strokes: join until nothing joins
            for i, old in enumerate(out):
                both = _joined(old, s)
                if both is not None:
                    s = both
                    del out[i]
                    break
            else:
                break
        out.append(s)
    return out


def _axis(s):
    """"x" or "y" for a stroke along that axis (within AXIS_TOL_DEG), else None."""
    angle = math.degrees(math.atan2(abs(s[3] - s[1]), abs(s[2] - s[0])))
    if angle <= AXIS_TOL_DEG:
        return "x"
    return "y" if angle >= 90.0 - AXIS_TOL_DEG else None


def _meet(h, v):
    """Where the lines through two strokes cross (never parallel here: one along X, one along Y)."""
    x1, y1, x2, y2 = h
    x3, y3, x4, y4 = v
    d = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    a, b = x1 * y2 - y1 * x2, x3 * y4 - y3 * x4
    return (a * (x3 - x4) - (x1 - x2) * b) / d, (a * (y3 - y4) - (y1 - y2) * b) / d


def _near(s, x, y):
    """How close the stroke comes to a point, mm."""
    length = _length(s)
    t, _ = _along(s, x, y)
    t = min(length, max(0.0, t))
    return math.hypot(s[0] + (s[2] - s[0]) * t / length - x, s[1] + (s[3] - s[1]) * t / length - y)


def find(segments):
    """The crosses among burned lines: (crosses, other) with crosses [dict(x, y, size)] in
    LightBurn mm, sorted by Y then X, and other the number of burned strokes that belong to no
    cross. Checks nothing about how many there are or where: usable() does."""
    lines = strokes(segments)
    sized = [(i, s, _axis(s)) for i, s in enumerate(lines) if SIZE_MIN <= _length(s) <= SIZE_MAX]
    pairs = []
    for i, h, axis in sized:
        if axis != "x":
            continue
        for j, v, other in sized:
            if other != "y":
                continue
            lh, lv = _length(h), _length(v)
            if min(lh, lv) < LENGTH_RATIO * max(lh, lv):
                continue
            x, y = _meet(h, v)
            off = max(math.hypot(x - (s[0] + s[2]) / 2.0, y - (s[1] + s[3]) / 2.0) / max(MIDDLE_MIN, MIDDLE_SHARE * n)
                      for s, n in ((h, lh), (v, lv)))
            if off <= 1.0:
                pairs.append((i, j, x, y, (lh + lv) / 2.0))
    used = [k for p in pairs for k in p[:2]]
    crosses, taken = [], set()
    for i, j, x, y, size in pairs:
        if used.count(i) > 1 or used.count(j) > 1:
            continue                               # a line that could belong to two crosses belongs to neither
        if any(_near(s, x, y) < CLEAR_MM for k, s in enumerate(lines) if k not in (i, j)):
            continue                               # something else burned on top of it: the photo could not be read
        crosses.append(dict(x=round(x, 3), y=round(y, 3), size=round(size, 2)))
        taken.update((i, j))
    crosses.sort(key=lambda c: (c["y"], c["x"]))
    return crosses, len(lines) - len(taken)


def spread(points):
    """(far, off): the distance between the two points farthest apart, and how far the point
    farthest from the line through those two lies off it. (0, 0) with fewer than two points."""
    best = (0.0, None, None)
    for i, a in enumerate(points):
        for b in points[i + 1:]:
            d = math.hypot(b[0] - a[0], b[1] - a[1])
            if d > best[0]:
                best = (d, a, b)
    far, a, b = best
    if far <= 0.0:
        return 0.0, 0.0
    ref = (a[0], a[1], b[0], b[1])
    return far, max(abs(_along(ref, p[0], p[1])[1]) for p in points)


def places(crosses):
    """"(60, 100), (200, 100) and (60, 250)" for a message."""
    said = ["(%g, %g)" % (round(c["x"], 1), round(c["y"], 1)) for c in crosses]
    return said[0] if len(said) == 1 else ", ".join(said[:-1]) + " and " + said[-1]


def usable(record):
    """What the last burn's record gives the crosses step: dict(crosses, why, notes, other).

    crosses: [dict(x, y, size)] when the burn was a usable set of crosses, else [] with why
    saying, in plain words, what is wrong with it. notes: things to tell the user about a
    usable set (the burn was stopped, three crosses where four are better)."""
    out = dict(crosses=[], why=None, notes=[], other=0)
    if not record:
        out["why"] = "no burn sent from LightBurn has been recorded yet"
        return out
    if record.get("mode") != "flat":
        out["why"] = "the last burn was a %s job, and the crosses are burned in flat mode" % (record.get("mode") or "?")
        return out
    if record.get("segments_full") or len(record.get("segments") or []) > LINES_MAX:
        out["why"] = "the last burn has more than %d burned lines, too many to be the crosses" % LINES_MAX
        return out
    crosses, other = find(record.get("segments") or [])
    out["other"] = other
    if not crosses:
        out["why"] = "the last burn is not a set of crosses (%s)" % NOT_CROSSES
        return out
    if len(crosses) < NEED:
        out["why"] = ("the last burn has only %d cross%s, at %s: at least %d are needed, and 4 are better (%s)"
                      % (len(crosses), "" if len(crosses) == 1 else "es", places(crosses), NEED, NOT_CROSSES))
        return out
    far, off = spread([(c["x"], c["y"]) for c in crosses])
    if far < SPREAD_MIN:
        out["why"] = ("the last burn's crosses are all within %.0f mm of each other: spread them out, at least %g mm "
                      "between the two farthest apart" % (far, SPREAD_MIN))
        return out
    if off < OFF_LINE_MIN:
        out["why"] = ("the last burn's crosses are all on one line (within %.0f mm of it): put at least one %g mm or "
                      "more to the side, such as the corners of a box" % (off, OFF_LINE_MIN))
        return out
    out["crosses"] = crosses
    if record.get("alarm") or record.get("stopped"):
        out["notes"].append("That burn %s, so a cross may be missing or unfinished: look at the paper before "
                            "photographing" % ("ended in an alarm" if record.get("alarm") else "was stopped before it finished"))
    if len(crosses) == NEED:
        out["notes"].append("Only %d crosses: it works, and 4 give a better check" % NEED)
    return out


# -- the paper -------------------------------------------------------------------------------------

def inside(polygon, x, y):
    """How far inside a convex polygon [(x, y), ...] a point is, mm: the distance to the nearest
    edge's line, negative outside. The corners may run either way round."""
    n = len(polygon)
    area = sum(polygon[i][0] * polygon[(i + 1) % n][1] - polygon[(i + 1) % n][0] * polygon[i][1] for i in range(n))
    sign = 1.0 if area >= 0 else -1.0
    best = None
    for i in range(n):
        a, b = polygon[i], polygon[(i + 1) % n]
        if math.hypot(b[0] - a[0], b[1] - a[1]) < 1e-9:
            continue
        d = sign * _along((a[0], a[1], b[0], b[1]), x, y)[1]
        best = d if best is None else min(best, d)
    return best if best is not None else -1.0


def bounds(polygon):
    xs, ys = [p[0] for p in polygon], [p[1] for p in polygon]
    return [min(xs), min(ys), max(xs), max(ys)]


def safe_box(polygon, margin=PAPER_MARGIN, step=0.5):
    """[x0, y0, x1, y1]: a box along X and Y whose corners are all margin or more inside the
    polygon, or None when the polygon is too small for one. For a sheet lying square it is the
    sheet less the margin; for a turned one, that box drawn in further (by step mm at a time on
    every side) until it fits."""
    x0, y0, x1, y1 = bounds(polygon)
    inset = margin
    while x1 - x0 > 2 * inset and y1 - y0 > 2 * inset:
        box = [x0 + inset, y0 + inset, x1 - inset, y1 - inset]
        if all(inside(polygon, x, y) >= margin - 1e-6 for x in (box[0], box[2]) for y in (box[1], box[3])):
            return box
        inset += step
    return None


def off_paper(polygon, crosses, margin=2.0):
    """The crosses that do not lie wholly on the paper: an arm's end is less than margin mm
    inside its edge (or outside it)."""
    out = []
    for c in crosses:
        arm = c.get("size", 0.0) / 2.0
        ends = [(c["x"] - arm, c["y"]), (c["x"] + arm, c["y"]), (c["x"], c["y"] - arm), (c["x"], c["y"] + arm)]
        if min(inside(polygon, x, y) for x, y in ends) < margin:
            out.append(c)
    return out
