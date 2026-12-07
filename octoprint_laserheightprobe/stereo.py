# coding=utf-8
"""Heights from overlapping head-camera photos: multi-view plane-sweep stereo.

The camera only translates with the head, and the head position of every photo is known, so a
bed point at B-frame (X, Y) and height h lands at a known pixel of every photo
(CameraModel.pixel_maps). For each cell of a regular X/Y grid the sweep tries heights and keeps
the one at which the photos agree best about what is there.

- Photos are compared as local texture (high-passed, divided by the local contrast), so the
  lighting, which moves with the head, mostly drops out.
- The cost of a height is how much the photos differ from each other at a cell, summed over a
  window, as a share of what unrelated texture would differ: 0 = identical, about 1 = unrelated.
  confidence = 1 - cost. A surface with no detail has nothing to agree about and gets about 0;
  it is reported as unknown, never guessed.
- Clipped pixels (glare moves with the head), the head's shadow band on the photo's right at low
  heights and a caller's own mask are left out per photo.
- Coarse to fine: a coarse grid and shrunken photos search the whole height range, then the
  full grid searches a narrow band around that, per cell, with a parabola through the three
  best costs for the sub-step height. Near an edge both levels beside it are tried.

Heights are in the camera model's own h: above the surface the model was calibrated on.

What is trusted, and which way the errors fall
----------------------------------------------
These heights gate how low the head may go, so the two kinds of error are not equal. Calling a
cell unknown, or too high, costs a probe reading or some stand-off. Calling it LOWER than it is
(the bed's height over a tall object) can put the head into the object. Every rule below turns a
doubtful cell into "unknown"; none of them moves a height. trusted() needs all of:

1. Agreement: confidence at least MIN_CONFIDENCE.
2. One answer in the whole range searched (unique). A repeating texture (grid paper, a slatted
   bed, weave) matches itself again wherever the photos' shifts are a whole number of periods:
   the cost then has a second minimum as deep as the first, at a false height that may be above
   OR below the true one. unique is 1 where no other minimum over the full height range comes
   within UNIQUE of the best cost and falls to 0 as it gets as good; confidence is multiplied by
   it. Two levels inside one window (the rim of an object) look the same and are refused too.
3. Views that do not lie on one line (baseline). Cameras along one line only shift the picture
   along that line: detail running that way (a grid line) has no parallax at all, and every pair
   repeats a periodic texture at the same false height, so more photos on the line prove
   nothing. baseline is the smaller RMS spread of the viewing directions (camera minus cell,
   over the camera's height above it; 0 = on one line), the worst within the matching window.
   It must reach MIN_BASELINE, which also bounds the height noise: about the matching error over
   the baseline. Three or more photos (MIN_VIEWS) follow from it; two never suffice.
4. A patch, not a speck: neighbours within 1 mm over a quarter of a window (MIN_PATCH).

What these rules cannot see, and the caller must cover:
- A surface outside h_range. If the true height is beyond the range, the best height inside it is
  a false one and may look unique. Search up to the tallest thing that can be on the bed. A best
  height at the end of the range is never trusted.
- Rule 2 only sees repeats inside the range, and rule 3 does not help when the texture's periods
  along the two baseline directions are in the same ratio as the baselines (a square grid under
  a square block of poses). Use unequal pose pitches in X and Y.
- A window that straddles an object's edge takes the better-textured side's height. Dark,
  smooth objects on textured paper therefore lose up to half a window (plus the strip hidden
  behind them) to the paper: the trusted map's outline of an object is too SMALL, which is the
  dangerous direction. A descent rule must not read "paper" next to an object as free space:
  take the highest value within WINDOW_MM around a cell and treat unknown cells as an obstacle
  (fusion.py's upper bound does both).
- A surface with no detail is unknown, not low.

photos: [{"head": (x, y, z), "img": grey or BGR uint8 array, "mask": optional uint8 (0 = ignore)}].
measure() returns dict(x, y, height, confidence, views, baseline, unique, step, window): x (nx)
and y (ny) are the cell centres, ascending; the grids are (ny, nx); height is NaN where it was
never measurable; views is how many photos see each cell at its height; window is the matching
window in cells.
"""
from __future__ import absolute_import

from .closeup_libs import CloseupError, cv as _cv, np as _np

STEP = 0.5                # mm, the height grid's cell
WINDOW_MM = 7.5           # the matching window
DETAIL_MM = 1.5           # texture finer than about this is what gets compared
NOISE = 2.0               # grey levels: local contrast below this is not stretched into texture
CLIP = 250                # a grey level this bright is glare or burnt-out paper
CLIP_GROW_MM = 1.5        # ... and so is this much around it
EDGE_PX = 8               # a photo's outer rim is not used
SHADOW = (150.0, 840)     # below this head Z, columns from this one rightwards are the head's shadow
COARSE = 2                # the coarse pass: cells this many times bigger
COARSE_H = 1.0            # ... and height steps of this many mm
FINE_H = 0.25             # the fine pass's height step, mm
FINE_SPAN = 1.25          # ... over this far each side of the coarse height
MIN_CONFIDENCE = 0.5      # below this a height is not trusted (surface, height_map)
MIN_WINDOW = 0.6          # a window needs this share of its cells seen by two or more photos
MIN_VIEWS = 3             # two photos alone can agree by accident along the line between them
MIN_BASELINE = 0.08       # the viewing directions' smaller RMS spread (tan of an angle): 0 = cameras on one line
UNIQUE = 0.25             # another cost minimum must be this much worse than the best to count for nothing
MIN_PATCH = 0.25          # of a window: a smaller patch at a height of its own is not believed


def _prepare(photo, model, shrink, shadow):
    """A photo as texture and a 0/1 usable mask, shrunk shrink times."""
    np, cv2 = _np(), _cv()
    img = photo["img"]
    grey = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    head = tuple(float(v) for v in photo["head"])
    px_mm = model.f / (head[2] + model.e)
    ok = (grey < CLIP).astype(np.uint8)
    grow = int(round(CLIP_GROW_MM * px_mm))
    if grow > 0:
        ok = cv2.erode(ok, np.ones((2 * grow + 1, 2 * grow + 1), np.uint8))
    if photo.get("mask") is not None:
        ok[np.asarray(photo["mask"]) == 0] = 0
    if shadow is not None and head[2] < shadow[0]:
        ok[:, int(shadow[1]):] = 0
    ok[:EDGE_PX], ok[-EDGE_PX:], ok[:, :EDGE_PX], ok[:, -EDGE_PX:] = 0, 0, 0, 0
    g = grey.astype(np.float32)
    if shrink > 1:
        size = (max(1, grey.shape[1] // shrink), max(1, grey.shape[0] // shrink))
        g = cv2.resize(g, size, interpolation=cv2.INTER_AREA)
        ok = (cv2.resize(ok.astype(np.float32), size, interpolation=cv2.INTER_AREA) > 0.999).astype(np.uint8)
    sigma = max(DETAIL_MM * px_mm / shrink, 1.0)
    high = g - cv2.GaussianBlur(g, (0, 0), sigma)
    contrast = np.sqrt(cv2.GaussianBlur(high * high, (0, 0), sigma)) + NOISE
    tex = np.clip(high / contrast, -3.0, 3.0)
    return dict(head=head, tex=tex, ok=ok.astype(np.float32), shrink=float(shrink), z=head[2])


def _reach(prep, model, xs, ys, h_lo, h_hi):
    """(j0, j1, i0, i1): the grid slice a photo can see of anything between the two heights."""
    np = _np()
    w, h = model.width, model.height
    corners = [[0, 0], [w, 0], [0, h], [w, h]]
    pts = np.vstack([model.to_plane(prep["head"], corners, hh) for hh in (h_lo, h_hi)])
    i0, i1 = np.searchsorted(xs, [pts[:, 0].min(), pts[:, 0].max()])
    j0, j1 = np.searchsorted(ys, [pts[:, 1].min(), pts[:, 1].max()])
    return int(j0), int(j1), int(i0), int(i1)


def _cost(preps, model, gx, gy, h, window, reaches):
    """(cost, views) of the grid at height h (one number or one per cell): how far the photos
    disagree, 0 to about 1, and inf where fewer than two see enough of the window."""
    np, cv2 = _np(), _cv()
    shape = gx.shape
    s1, s2, n = np.zeros(shape, np.float32), np.zeros(shape, np.float32), np.zeros(shape, np.float32)
    per_cell = np.ndim(h) > 0
    for prep, (j0, j1, i0, i1) in zip(preps, reaches):
        if j1 <= j0 or i1 <= i0:
            continue
        part = (slice(j0, j1), slice(i0, i1))
        u, v = model.pixel_maps(prep["head"], h[part] if per_cell else h, gx[part], gy[part])
        k = prep["shrink"]
        if k > 1:
            u, v = (u + 0.5) / k - 0.5, (v + 0.5) / k - 0.5
        seen = cv2.remap(prep["ok"], u, v, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
        val = cv2.remap(prep["tex"], u, v, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0) * seen
        s1[part] += val
        s2[part] += val * val
        n[part] += seen
    two = n >= 2
    safe = np.maximum(n, 1.0)
    across = np.where(two, s2 - s1 * s1 / safe, 0.0)             # sum over photos of (value - their mean)^2
    unrelated = np.where(two, s2 * (safe - 1.0) / safe, 0.0)     # what that would be for unrelated texture
    box = (window, window)
    a = cv2.boxFilter(across, -1, box, normalize=False, borderType=cv2.BORDER_CONSTANT)
    t = cv2.boxFilter(unrelated, -1, box, normalize=False, borderType=cv2.BORDER_CONSTANT)
    cells = cv2.boxFilter(two.astype(np.float32), -1, box, normalize=False, borderType=cv2.BORDER_CONSTANT)
    enough = cells >= MIN_WINDOW * window * window
    textured = t > 1e-3 * np.maximum(cells, 1.0)                 # texture is ~1 per cell and photo; flat grey is 0
    cost = np.where(enough & textured, a / np.maximum(t, 1e-9), np.where(enough, 1.0, np.inf))
    return cost.astype(np.float32), n


def _best(costs, heights):
    """(height, cost) at each cell's lowest cost, with a parabola through its neighbours.
    costs: (K, ny, nx); heights: (K,) or (K, ny, nx). NaN where no height was measurable."""
    np = _np()
    k = len(costs)
    filled = np.where(np.isfinite(costs), costs, np.float32(1e9))
    idx = np.argmin(filled, axis=0)
    take = lambda arr, i: np.take_along_axis(arr, i[None], axis=0)[0]
    best = take(filled, idx)
    lo, hi = np.clip(idx - 1, 0, k - 1), np.clip(idx + 1, 0, k - 1)
    c0, c1 = take(filled, lo), take(filled, hi)
    inner = (idx > 0) & (idx < k - 1) & (c0 < 1e8) & (c1 < 1e8)
    den = c0 - 2.0 * best + c1
    with np.errstate(invalid="ignore", divide="ignore"):
        off = np.where(inner & (den > 1e-9), 0.5 * (c0 - c1) / den, 0.0)
    off = np.clip(off, -0.5, 0.5)
    hs = np.asarray(heights, np.float32)
    if hs.ndim == 1:
        step = float(hs[1] - hs[0]) if k > 1 else 0.0
        height = hs[idx] + off * step
    else:
        step = take(hs, hi) - take(hs, lo)
        height = take(hs, idx) + off * step / np.maximum(hi - lo, 1)
    known = best < 1e8
    return np.where(known, height, np.nan).astype(np.float32), np.where(known, best, np.inf).astype(np.float32), inner


def _unique(costs):
    """0 to 1 per cell: how alone the best height is in the whole sweep. costs: (K, ny, nx).
    1 = no other minimum of the cost over height comes within UNIQUE of the best; 0 = another is
    as good (a repeating texture, or two levels in one window). A cost still falling at an end
    of the range counts as a minimum there: the better match may be outside."""
    np = _np()
    k = len(costs)
    filled = np.where(np.isfinite(costs), costs, np.float32(1.0))     # not seen: no match, as unrelated texture
    idx = np.argmin(filled, axis=0)
    best = np.take_along_axis(filled, idx[None], axis=0)[0]
    big = np.float32(1e9)
    edge = np.full((1,) + best.shape, big, np.float32)
    minimum = (filled < np.concatenate([edge, filled[:-1]])) & (filled <= np.concatenate([filled[1:], edge]))
    # the best one's own basin: out from it for as long as the cost keeps rising
    falls = filled[1:] < filled[:-1]                                   # from level k to k + 1
    basin = np.arange(k).reshape((k,) + (1,) * best.ndim) == idx[None]
    for _ in range(k):
        grown = basin.copy()
        grown[1:] |= basin[:-1] & ~falls
        grown[:-1] |= basin[1:] & falls
        if (grown == basin).all():
            break
        basin = grown
    other = np.where(minimum & ~basin, filled, big).min(axis=0)
    return np.clip((other - best) / UNIQUE, 0.0, 1.0).astype(np.float32)


def _baseline(preps, model, gx, gy, height, reaches, window):
    """(baseline, views) at each cell's height: the smaller RMS spread of the directions the cell
    is seen from, (camera - cell) / (camera's height above it), worst over the matching window;
    and how many photos see it. 0 when the cameras that see a cell lie on one line."""
    np, cv2 = _np(), _cv()
    sums = [np.zeros(gx.shape, np.float64) for _ in range(6)]          # n, x, y, xx, yy, xy
    for prep, (j0, j1, i0, i1) in zip(preps, reaches):
        if j1 <= j0 or i1 <= i0:
            continue
        part = (slice(j0, j1), slice(i0, i1))
        u, v = model.pixel_maps(prep["head"], height[part], gx[part], gy[part])
        seen = cv2.remap(prep["ok"], u, v, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
        c = model.centre(prep["head"])
        up = np.maximum(c[2] - height[part], 1e-6)
        dx, dy = (c[0] - gx[part]) / up * seen, (c[1] - gy[part]) / up * seen
        for total, value in zip(sums, (seen, dx, dy, dx * dx, dy * dy, dx * dy)):
            total[part] += value
    n = np.maximum(sums[0], 1.0)
    mx, my = sums[1] / n, sums[2] / n
    a, c, b = sums[3] / n - mx * mx, sums[4] / n - my * my, sums[5] / n - mx * my
    small = 0.5 * (a + c) - np.sqrt(0.25 * (a - c) ** 2 + b * b)       # the covariance's smaller eigenvalue
    spread = np.sqrt(np.maximum(small, 0.0)).astype(np.float32)
    spread[sums[0] < 2] = 0.0
    return cv2.erode(spread, np.ones((window, window), np.uint8)), sums[0].astype(np.float32)


def _fill(height, known):
    """height with the unknown cells taken from their nearest known neighbours."""
    np, cv2 = _np(), _cv()
    if not known.any():
        return np.zeros(height.shape, np.float32)
    h = np.where(known, height, 0).astype(np.float32)
    w = known.astype(np.float32)
    for _ in range(max(height.shape)):
        if (w > 0).all():
            break
        hb, wb = cv2.blur(h, (5, 5)), cv2.blur(w, (5, 5))
        new = (w == 0) & (wb > 0)
        h[new] = hb[new] / wb[new]
        w[new] = 1
    return h


def _axes(rect, step):
    np = _np()
    x0, y0, x1, y1 = rect
    nx, ny = int(round((x1 - x0) / step)), int(round((y1 - y0) / step))
    if nx < 3 or ny < 3:
        raise CloseupError("the area to measure is smaller than three cells")
    return x0 + (np.arange(nx) + 0.5) * step, y0 + (np.arange(ny) + 0.5) * step


def _odd(n):
    n = max(3, int(round(n)))
    return n if n % 2 else n + 1


def measure(photos, model, rect, step=STEP, h_range=(-2.0, 30.0), window_mm=WINDOW_MM, shadow=SHADOW,
            edges=True, progress=None):
    """Heights over rect (x0, y0, x1, y1), B frame, on a grid of step mm, searched between
    h_range. shadow: (z, column) as SHADOW, or None when the whole photo is lit. edges=False
    skips the second look near height steps (about a third faster). progress(done, total)."""
    np, cv2 = _np(), _cv()
    if len(photos) < 2:
        raise CloseupError("stereo needs at least two photos")
    h_lo, h_hi = float(h_range[0]), float(h_range[1])
    px_mm = model.f / (min(p["head"][2] for p in photos) + model.e)
    # -- coarse: the whole height range on big cells, photos shrunk to about 1.5 px per cell
    cstep = step * COARSE
    cx, cy = _axes(rect, cstep)
    cgx, cgy = np.meshgrid(cx, cy)
    shrink = max(1, int(cstep * px_mm / 1.5))
    preps = [_prepare(p, model, shrink, shadow) for p in photos]
    reaches = [_reach(p, model, cx, cy, h_lo, h_hi) for p in preps]
    heights = np.arange(h_lo, h_hi + 1e-9, COARSE_H)
    fine_heights = np.arange(-FINE_SPAN, FINE_SPAN + 1e-9, FINE_H)
    total = len(heights) + len(fine_heights) * (2 if edges else 1)
    done = [0]

    def tick():
        done[0] += 1
        if progress:
            progress(done[0], total)

    cwin = _odd(window_mm / cstep)
    costs = np.empty((len(heights),) + cgx.shape, np.float32)
    for k, h in enumerate(heights):
        costs[k], _ = _cost(preps, model, cgx, cgy, float(h), cwin, reaches)
        tick()
    ch, cc, inner = _best(costs, heights)
    unique = _unique(costs)
    del costs
    known = np.isfinite(ch) & inner & (cc < 1.0 - 0.5 * MIN_CONFIDENCE)
    guess = cv2.medianBlur(_fill(ch, known), 5)
    # -- fine: the full grid, a narrow band of heights around the coarse answer at each cell
    xs, ys = _axes(rect, step)
    gx, gy = np.meshgrid(xs, ys)
    size = (len(xs), len(ys))
    preps = [_prepare(p, model, 1, shadow) for p in photos]
    reaches = [_reach(p, model, xs, ys, h_lo, h_hi) for p in preps]
    win = _odd(window_mm / step)
    reach = np.ones((_odd(window_mm / cstep),) * 2, np.uint8)
    bases = [cv2.resize(guess, size, interpolation=cv2.INTER_LINEAR)]
    if edges:
        # beside a height step the coarse answer may be the other level: try the highest and the
        # lowest coarse height within a window, wherever they differ
        low, high = cv2.erode(guess, reach), cv2.dilate(guess, reach)
        bases = [cv2.resize(low, size, interpolation=cv2.INTER_LINEAR),
                 cv2.resize(high, size, interpolation=cv2.INTER_LINEAR)]
        if float(np.max(bases[1] - bases[0])) < FINE_H:
            bases = bases[:1]
            done[0] += len(fine_heights)
    height = np.full(gx.shape, np.nan, np.float32)
    cost = np.full(gx.shape, np.inf, np.float32)
    for base in bases:
        stack = np.empty((len(fine_heights),) + gx.shape, np.float32)
        hs = np.empty_like(stack)
        for k, d in enumerate(fine_heights):
            hs[k] = base + np.float32(d)
            stack[k], _ = _cost(preps, model, gx, gy, hs[k], win, reaches)
            tick()
        fh, fc, inner = _best(stack, hs)
        fc = np.where(inner, fc, np.maximum(fc, 1.0))        # a best at the band's end is not a measurement
        better = fc < cost
        height[better], cost[better] = fh[better], fc[better]
    # the coarse sweep saw the whole range: a cell beside an ambiguous coarse cell is ambiguous
    unique = cv2.resize(cv2.erode(unique, np.ones((3, 3), np.uint8)), size, interpolation=cv2.INTER_LINEAR)
    confidence = np.where(np.isfinite(cost), np.clip(1.0 - cost, 0.0, 1.0), 0.0) * unique
    baseline, views = _baseline(preps, model, gx, gy, np.where(np.isfinite(height), height, bases[0]), reaches, win)
    return dict(x=xs, y=ys, height=height, confidence=confidence.astype(np.float32), views=views.astype(np.uint8),
                baseline=baseline, unique=unique.astype(np.float32), step=float(step), window=int(win))


def trusted(result, min_confidence=MIN_CONFIDENCE, min_views=MIN_VIEWS, min_baseline=MIN_BASELINE):
    """The cells whose height is measured (the module's rules 1 to 4): confident with one answer
    in the range, seen by min_views photos that are not on one line, and part of a patch of like
    heights (neighbours within 1 mm) at least a quarter of a matching window big."""
    np, cv2 = _np(), _cv()
    ok = (np.isfinite(result["height"]) & (result["confidence"] >= min_confidence) &
          (result["views"] >= min_views) & (result["baseline"] >= min_baseline))
    if not ok.any():
        return ok
    filled = _fill(result["height"], ok)
    three = np.ones((3, 3), np.uint8)
    smooth = ok & (cv2.dilate(filled, three) - cv2.erode(filled, three) < 1.0)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(smooth.astype(np.uint8), connectivity=4)
    big = stats[:, cv2.CC_STAT_AREA] >= MIN_PATCH * result["window"] ** 2
    big[0] = False
    return big[labels]


def surface(result, min_confidence=MIN_CONFIDENCE):
    """surface(x, y): the measured height at B-frame points (vectorised, like
    compositor.surface_from_map's), bilinear between cells; untrusted cells take their nearest
    trusted neighbours' height, and points outside the grid its edge's. Raises CloseupError if
    nothing was measured."""
    np = _np()
    ok = trusted(result, min_confidence)
    if not ok.any():
        raise CloseupError("stereo found no height it trusts: the surface needs visible detail")
    grid = _fill(result["height"], ok).astype(float)
    x0, y0, step = float(result["x"][0]), float(result["y"][0]), float(result["step"])
    ny, nx = grid.shape

    def at(x, y):
        fx = np.clip((np.asarray(x, float) - x0) / step, 0, nx - 1)
        fy = np.clip((np.asarray(y, float) - y0) / step, 0, ny - 1)
        i, j = np.clip(np.floor(fx).astype(int), 0, nx - 2), np.clip(np.floor(fy).astype(int), 0, ny - 2)
        u, w = fx - i, fy - j
        return ((grid[j, i] * (1 - u) + grid[j, i + 1] * u) * (1 - w) +
                (grid[j + 1, i] * (1 - u) + grid[j + 1, i + 1] * u) * w)

    return at


def height_map(result, start, spacing, grid=11, offset=(0.0, 0.0), min_confidence=MIN_CONFIDENCE, reach=None):
    """The result as the plugin's height-map dict (nodes[i][j], i along X; start; spacing; grid), for
    compositor.surface_from_map(nodes, start, spacing, offset). start and spacing are the mesh's,
    in machine mm (heightmap.firmware_geometry()); offset is machine minus B frame. Each node is
    the median of the trusted cells within reach mm (default: half a node spacing); a node with
    none takes its nearest measured neighbour's. coverage is the share of nodes that had cells.

    The nodes are sampled where the printer lays them, heightmap.node_pitch(spacing) apart (the
    A350 makes 28 mm into 27), which is also where surface_from_map reads them back. Sampled at
    the stated spacing, a slope of 5 mm per 100 mm read 0.5 mm high at the tenth node."""
    from . import heightmap
    np = _np()
    ok = trusted(result, min_confidence)
    if not ok.any():
        raise CloseupError("stereo found no height it trusts: the surface needs visible detail")
    pitch = heightmap.node_pitch(spacing)
    reach = 0.5 * min(pitch) if reach is None else float(reach)
    xs, ys, h = np.asarray(result["x"]), np.asarray(result["y"]), result["height"]
    nodes = np.full((grid, grid), np.nan)
    for i in range(grid):
        bx = start[0] + i * pitch[0] - offset[0]
        i0, i1 = np.searchsorted(xs, [bx - reach, bx + reach])
        for j in range(grid):
            by = start[1] + j * pitch[1] - offset[1]
            j0, j1 = np.searchsorted(ys, [by - reach, by + reach])
            cells = h[j0:j1, i0:i1][ok[j0:j1, i0:i1]]
            if cells.size:
                nodes[i, j] = float(np.median(cells))
    have = np.isfinite(nodes)
    filled = _fill(nodes, have)
    return dict(nodes=[[round(float(v), 3) for v in col] for col in filled], start=list(start),
                spacing=list(spacing), grid=int(grid), coverage=float(have.mean()), source="stereo")
