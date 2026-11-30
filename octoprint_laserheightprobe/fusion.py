# coding=utf-8
"""One height grid from stereo and sparse point heights (red dot, probe), and what it is safe to
assume: a per-cell upper bound for a descent rule.

Stereo gives a dense grid but only where the surface has detail; a dark smooth top is blank.
A point sensor reads any surface but only where it was sent. fuse() takes both on stereo's grid
(x, y cell centres ascending, grids (ny, nx)) and returns dict(x, y, height, sigma, source,
upper, anchor, objects).

1. Anchor. The two zeros differ (stereo: the calibration sheet; the sensor: its own bed zero,
   which drifts between runs). b = median(point - stereo) over the points that have trusted
   stereo cells within ANCHOR_MM. It needs MIN_ANCHOR points agreeing within ANCHOR_MAD (robust
   sd); otherwise fusion is refused (CloseupError) rather than mixing two datums. Stereo is
   shifted by b: the result is in the points' datum. anchor=False says the datums are one.
2. Where both measured (a point, and trusted stereo cells of the same object within ANCHOR_MM):
   within 3 sigma of each other, the weighted mean ("both"); otherwise the HIGHER one, with
   its own sigma ("conflict": right for a descent, not a height to focus on).
3. Where only one measured: that one ("stereo", "point").
4. Blind cells ("fill"): a cell nobody measured takes the height of the nearest measured cell
   of the same object (labels, from locate.find_objects) if that is within reach mm; on the bed
   (label 0) only within guard mm. Inside an object that nearest-sample height is then averaged
   over a disc as wide as the cell is far from its nearest sample (natural-neighbour
   interpolation on the grid), so a slope between sparse samples comes out as a slope and not as
   terraces. Where the samples around a cell differ by more than EDGE (a step, or a point whose
   dot fell just off the object's edge) nothing is averaged: the cell keeps its nearest sample.
   Either way it is a guess between samples, always within their range and wrong by up to the
   object's own relief, which is why sigma of a filled cell includes that relief and why upper
   (below) does not use the filled height at all.
   Further than reach from every sample, or in an object with fewer than MIN_SAMPLES, a cell
   stays unknown (NaN).

upper, "the surface is no higher than this":
- bed cells: height + k sigma;
- every measured or filled cell of an object: the object's highest sample + k sigma + relief,
  where relief = max(RELIEF_MIN, highest sample - median sample): the top is assumed to rise
  no further above the highest sample than that sample stands above the typical one;
- unknown cells: ceiling (the tallest thing that could be there; inf by default);
- then every cell takes the highest value within guard mm, because stereo gives an object's
  rim to the bed (stereo.py) and positions are only so good.

Limits, stated plainly: the bound holds only if (a) the object's unsampled top is not a spike
taller than relief above the samples - a nail standing between two red-dot points is not seen
by anything here; (b) the points' XY are right to within guard; (c) stereo's range covered the
scene. It is an input to a descent rule, not the rule.
"""
from __future__ import absolute_import

from .closeup_libs import CloseupError, cv as _cv, np as _np

NONE, STEREO, POINT, BOTH, CONFLICT, FILL = 0, 1, 2, 3, 4, 5
SOURCES = ("none", "stereo", "point", "both", "conflict", "fill")
STEREO_SIGMA = 0.2        # mm: stereo on textured paper scatters 0.15, two photo sets differ by 0.1 to 0.2
K = 3.0                   # sigmas in the upper bound
GUARD = 4.0               # mm: half a stereo window, the rim an object loses to the bed
REACH = 30.0              # mm: how far a sample speaks for blind cells of its own object
ANCHOR_MM = 3.0           # trusted stereo cells this near a point are compared with it
MIN_ANCHOR = 3
ANCHOR_MAD = 0.3          # mm
MIN_SAMPLES = 3           # measured cells an object needs before its blind cells are filled
RELIEF_MIN = 0.5          # mm
EDGE = 3.0                # mm: samples further apart in height than this are a step, not a slope to interpolate


def _disc(radius_cells):
    np, cv2 = _np(), _cv()
    r = max(0, int(round(radius_cells)))
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)) if r else np.ones((1, 1), np.uint8)


def _nearest(known):
    """(distance in cells, flat index of the nearest known cell) for every cell."""
    np, cv2 = _np(), _cv()
    dist, lab = cv2.distanceTransformWithLabels((~known).astype(np.uint8), cv2.DIST_L2, 5,
                                                labelType=cv2.DIST_LABEL_PIXEL)
    index = np.zeros(int(lab.max()) + 1, np.int64)
    index[lab[known]] = np.flatnonzero(known)
    return dist, index[lab]


def _between(nearest, mine, dist, fill, edge):
    """nearest: the grid with every cell of mine holding a sample or its nearest sample's height;
    dist: cells to that sample. The fill cells again, each the mean of nearest over the disc of
    mine around it with radius dist (the next of 1, 2, 3, 4, 5, 7, 9, 12, ... cells), unless the
    heights in that disc span more than edge. A mean of sample heights: never outside their range."""
    np, cv2 = _np(), _cv()
    out = nearest[fill].copy()
    far = float(dist[fill].max()) if fill.any() else 0.0
    field, weight = np.where(mine, nearest, 0.0), mine.astype(np.float64)
    top = np.where(mine, nearest, -np.inf).astype(np.float32)
    bottom = np.where(mine, nearest, np.inf).astype(np.float32)
    radii, lower = [1], 0.0
    while radii[-1] < far:
        radii.append(max(radii[-1] + 1, int(1.4 * radii[-1])))
    for r in radii:
        ring = fill & (dist > lower) & (dist <= r)
        lower = r
        if not ring.any():
            continue
        disc = _disc(r)
        span = (cv2.dilate(top, disc, borderType=cv2.BORDER_CONSTANT, borderValue=-np.inf) -
                cv2.erode(bottom, disc, borderType=cv2.BORDER_CONSTANT, borderValue=np.inf))
        total = cv2.filter2D(field, cv2.CV_64F, disc.astype(np.float64), borderType=cv2.BORDER_CONSTANT)
        count = cv2.filter2D(weight, cv2.CV_64F, disc.astype(np.float64), borderType=cv2.BORDER_CONSTANT)
        smooth = (ring & (span <= edge))[fill]
        out[smooth] = (total[fill] / np.maximum(count[fill], 1.0))[smooth]
    return out


def fuse(x, y, height, trusted, points=(), labels=None, sigma=STEREO_SIGMA, k=K, guard=GUARD, reach=REACH,
         ceiling=float("inf"), anchor=True, interpolate=True):
    """points: rows of (x, y, height, sigma) in the grid's frame. labels: an int grid, 0 = bed,
    from locate.find_objects(with_labels=True); None = no objects known (blind cells are then
    only filled within guard). interpolate=False leaves blind cells at their nearest sample's height.
    See the module's text for the rules.

    Returns dict(x, y, height, sigma, source (codes NONE..FILL, names in SOURCES), upper,
    anchor=dict(offset, sd, samples, applied), objects={label: dict(samples, points, highest,
    relief, upper)}, points_used)."""
    np, cv2 = _np(), _cv()
    x, y = np.asarray(x, float), np.asarray(y, float)
    step = float(x[1] - x[0])
    trusted = np.asarray(trusted, bool) & np.isfinite(height)
    value = np.where(trusted, height, np.nan).astype(np.float64)
    spread = np.where(trusted, float(sigma), np.inf)
    source = np.where(trusted, STEREO, NONE).astype(np.uint8)
    labels = np.zeros(value.shape, np.int32) if labels is None else np.asarray(labels, np.int32)
    pts = np.asarray(points, float).reshape(-1, 4)
    col = np.round((pts[:, 0] - x[0]) / step).astype(int)
    row = np.round((pts[:, 1] - y[0]) / step).astype(int)
    on_grid = (col >= 0) & (col < len(x)) & (row >= 0) & (row < len(y)) & np.isfinite(pts[:, 2])
    pts, col, row = pts[on_grid], col[on_grid], row[on_grid]
    # -- what stereo says at each point: the median of the trusted cells around it
    near = np.full(len(pts), np.nan)
    r = int(np.ceil(ANCHOR_MM / step))
    for n, (i, j, p) in enumerate(zip(col, row, pts)):
        j0, i0 = max(0, j - r), max(0, i - r)
        cells = value[j0:j + r + 1, i0:i + r + 1]
        dx = (x[i0:i + r + 1] - p[0])[None, :]
        dy = (y[j0:j + r + 1] - p[1])[:, None]
        pick = (np.isfinite(cells) & (dx * dx + dy * dy <= ANCHOR_MM ** 2) &
                (labels[j0:j + r + 1, i0:i + r + 1] == labels[j, i]))
        if pick.sum() >= 3:
            near[n] = np.median(cells[pick])
    gap = pts[:, 2] - near
    have = np.isfinite(gap)
    info = dict(offset=0.0, sd=None, samples=int(have.sum()), applied=False)
    if anchor:
        if have.sum() < MIN_ANCHOR:
            raise CloseupError("only %d point heights lie where stereo measured: %d are needed to tie the two "
                               "together" % (have.sum(), MIN_ANCHOR))
        offset = float(np.median(gap[have]))
        sd = 1.4826 * float(np.median(np.abs(gap[have] - offset)))
        if sd > ANCHOR_MAD:
            raise CloseupError("the point heights and stereo disagree by %.2f mm (robust sd) where both measured: "
                               "not fused" % sd)
        info = dict(offset=offset, sd=sd, samples=int(have.sum()), applied=True)
        value += offset
        near += offset
    # -- the points into their cells
    for n, (i, j, p) in enumerate(zip(col, row, pts)):
        h, s = float(p[2]), float(p[3])
        if np.isfinite(near[n]):
            if abs(h - near[n]) <= 3.0 * np.hypot(s, sigma):
                w1, w2 = 1.0 / (s * s), 1.0 / (sigma * sigma)
                new = ((h * w1 + near[n] * w2) / (w1 + w2), (w1 + w2) ** -0.5, BOTH)
            else:
                new = (max(h, near[n]), s if h > near[n] else float(sigma), CONFLICT)
        else:
            new = (h, s, POINT)
        if source[j, i] in (POINT, BOTH, CONFLICT) and value[j, i] >= new[0]:
            continue                                        # two points in one cell: the higher stays
        value[j, i], spread[j, i], source[j, i] = new
    # -- blind cells from the nearest sample of their own object; the upper bound
    known = source != NONE
    upper = np.full(value.shape, float(ceiling))
    objects = {}
    flat_v, flat_s = value.ravel().copy(), spread.ravel().copy()
    for label in np.unique(labels):
        mine = labels == label
        samples = known & mine
        if not samples.any():
            continue
        dist, index = _nearest(samples)
        if label == 0:
            fill = mine & ~known & (dist * step <= guard)
            value[fill], spread[fill], source[fill] = flat_v[index[fill]], flat_s[index[fill]], FILL
            done = mine & (known | fill)
            upper[done] = value[done] + k * spread[done]
            continue
        vals = flat_v[np.flatnonzero(samples)]
        highest = float(np.max(vals + k * flat_s[np.flatnonzero(samples)]))
        relief = max(RELIEF_MIN, float(vals.max() - np.median(vals)))
        entry = dict(samples=int(samples.sum()), points=int((samples & (source != STEREO)).sum()),
                     highest=float(vals.max()), relief=relief, upper=float(ceiling))
        objects[int(label)] = entry
        if samples.sum() < MIN_SAMPLES:
            continue
        fill = mine & ~known & (dist * step <= reach)
        value[fill], source[fill] = flat_v[index[fill]], FILL
        spread[fill] = np.hypot(flat_s[index[fill]], relief)
        if interpolate:
            value[fill] = _between(value, mine & (known | fill), dist, fill, EDGE)
        entry["upper"] = highest + relief
        upper[mine & (known | fill)] = entry["upper"]
    upper = cv2.dilate(upper, _disc(guard / step), borderType=cv2.BORDER_REPLICATE)
    return dict(x=x, y=y, height=value.astype(np.float32), sigma=spread.astype(np.float32), source=source,
                upper=upper.astype(np.float32), anchor=info, objects=objects, points_used=int(len(pts)))
