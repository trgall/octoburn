# coding=utf-8
"""Calibrating the 10W head camera from photos taken at known head positions.

The camera only translates (camera_model.py), so every photo of a flat target is fronto-parallel
and cv2.calibrateCamera cannot separate focal length from distance. Here the head position of
every photo is known from M114:
- moving in Z separates f from e (px/mm = f / (Z + e));
- moving in X/Y fixes f absolutely and the camera's yaw;
- the printed board's scale s stays a free parameter, so printer scaling does no harm.

Stage A uses a printed ChArUco board (OpenCV DICT_4X4_250; BOARDS: 13 x 18 squares of 15 mm on A4,
or 13 x 17 of 20 mm, which fills the bed and is seen whole from the top of the travel). It fits f,
cx, cy, k1, k2, R and e, plus the board's pose on the bed (bx, by, psi) and scale s. t stays 0
because the board's position absorbs it.

With sideways head moves in the set (ruler()), the moves are the ruler and the board need not be
true: its scale along x and y and its shear are fitted (a printer 0.38 % long one way had gone
into aspect, 2026-12-04), and so are the machine's skew and the bed's tilt against the head's XY
motion (about 0.3 mm per 100 mm here). The tilt belongs to the bed, not the camera: it is fitted
and returned as a surface (plane_surface(), the same kind of thing as the height map's surface
argument, zero at the board's middle like surface_ref), and it is not fitted when a surface is
given. refine also frees every printed corner (an uneven print: 0.16 mm rms on the large board),
and its height: thin paper ripples where the ink went on (0.30 mm rms, 1.4 mm from trough to
crest on the large board, 2026-12-05), and a raised corner moves in the photo with the viewing
angle, which a flat board cannot follow. The many viewpoints give each corner's height by
parallax, and the camera's height is then measured from the bed the sheet's troughs rest on, not
from the plane through its waves.
Without sideways moves the fit is the old one: one board scale, no tilt.

Stage B uses crosses the beam burned at known LightBurn positions. Their B-frame position is
LB + o_burn, the bridge offset in force when they were burned. It fits t, the camera centre
relative to the head in the beam frame.

The solver is a small Levenberg-Marquardt with a numeric Jacobian, Huber reweighting and priors.
"""
from __future__ import absolute_import

import copy

from .camera_model import CameraModel
from .closeup_libs import CloseupError, np as _np

# 13 x 18 squares of 15 mm (195 x 270 mm) fits A4 inside printer margins.
BOARD = dict(squares=(13, 18), square=15.0, marker=11.0, dictionary="DICT_4X4_250", page=(210.0, 297.0),
             lowest_z=40.0)
# 13 x 17 squares of 20 mm (260 x 340 mm) on Tabloid / A3: it fills the bed, so photos from the
# top of the Z travel still see it edge to edge. The camera cannot find it below about Z80.
BOARD_LARGE = dict(squares=(13, 17), square=20.0, marker=15.0, dictionary="DICT_4X4_250", page=(279.4, 431.8),
                   lowest_z=80.0)
BOARDS = dict(a4=BOARD, large=BOARD_LARGE)
STAGE_A = ("f", "aspect", "cx", "cy", "k1", "k2", "r0", "r1", "r2", "e", "bx", "by", "psi", "s")
STEPS_A = (1e-3, 1e-7, 1e-3, 1e-3, 1e-6, 1e-6, 1e-7, 1e-7, 1e-7, 1e-4, 1e-4, 1e-4, 1e-7, 1e-7)
# with the head's moves as the ruler: the board's y / x scale and shear, the machine's skew, the bed's tilt
RULER_A = ("ry", "shear", "skew", "tilt_x", "tilt_y")
STEPS_RULER = (1e-7, 1e-7, 1e-7, 1e-7, 1e-7)
TILT_PRIOR = 0.0175        # rad (1 degree): a tilt and a principal point shift look alike
HUBER_PX = 1.0
TANGLED = 0.95             # |corr(f, s)| above this: f and the board scale are not separated (a good fit: about 0.2)
GROSS_MM = 0.5             # a held-out corner further out than this (or 5x the median) is a misread
RULER_MM = 20.0            # the head must have moved this far sideways, both ways, to be the ruler
SCALE_WARN = 0.002         # a board more than 0.2 % off true size: say so (it is fitted either way)
TILT_WARN = 0.006          # mm per mm: a bed (or board) sloping more than 0.6 mm per 100 mm
BANDS = ((0.0, 120.0, "close (below Z120)"), (120.0, 220.0, "middle (Z120 to Z220)"), (220.0, 1e9, "high (above Z220)"))
# the board's thickness cannot be fitted (a thicker board looks exactly like a lower camera), but
# the camera does not move on the head: a new fit's e against the one in use gives it away. e has
# moved about 0.3 mm between fits of the same photos, so this tells card or foam board from paper,
# not 0.1 mm from 0.2
THICKNESS_WARN = 0.5       # mm between the board's apparent and stated thickness: say so
THICKNESS_REFUSE = 1.0     # mm: the calibration is not accepted as it is
REFINE_ROUNDS = 6
REFINE_MIN = 3             # a corner is placed from its own sightings only when this many photos saw it
# a board that does not lie flat: every corner's height, fitted with its place
PARALLAX_MIN = 0.1         # the corners' viewing directions must spread this much (tan, rms) to give heights
HEIGHT_PRIOR = 1.0         # mm against a pixel: a corner seen from too few sides stays near the plane
HEIGHT_SMOOTH = 0.7        # mm against a pixel, three corners in a row: paper ripples in waves, not spikes
HEIGHT_ROUNDS = 30
HEIGHT_LOW = 2.0           # percent: the corners this low are taken to rest on the bed
FLAT_WARN = 0.2            # mm rms about their mean: say the board is not flat (taped paper at its best: 0.14)


def board_spec(name=None):
    """The board called name ("a4", "large"), or a spec passed straight through; None: the A4 one."""
    if name is None:
        return BOARD
    if isinstance(name, dict):
        return name
    if name not in BOARDS:
        raise CloseupError("unknown board %r (%s)" % (name, " or ".join(sorted(BOARDS))))
    return BOARDS[name]


# -- the board -------------------------------------------------------------------------------
def board_corners(squares=BOARD["squares"], square=BOARD["square"]):
    """ChArUco inner-corner ids and their board positions (mm, x right, y up from the top-left),
    in OpenCV's order: id = row * (squares_x - 1) + col."""
    np = _np()
    nx, ny = squares[0] - 1, squares[1] - 1
    ids = list(range(nx * ny))
    xy = np.array([[(i % nx + 1) * square, -(i // nx + 1) * square] for i in ids], float)
    return ids, xy


def _bxy(board):
    return board_corners(board["squares"], board["square"])[1]


def board_to_world(bxy, pose):
    """Board mm to the bed: scaled (s along x, s * ry along y), sheared, turned by psi, moved."""
    np = _np()
    b = np.asarray(bxy, float)
    b = np.column_stack([b[:, 0] + pose.get("shear", 0.0) * b[:, 1], pose.get("ry", 1.0) * b[:, 1]])
    c, s = np.cos(pose["psi"]), np.sin(pose["psi"])
    rot = np.array([[c, -s], [s, c]]) * pose["s"]
    return b.dot(rot.T) + np.array([pose["bx"], pose["by"]])


def board_world(ids, pose, board=None):
    """Where the corners ids lie on the bed: each refined corner where the photos put it, the
    rest on the fitted board."""
    out = board_to_world(_bxy(board_spec(board))[list(ids)], pose)
    refined = pose.get("refined") or {}
    for n, i in enumerate(ids):
        if str(int(i)) in refined:
            out[n] = refined[str(int(i))]
    return out


def board_heights(ids, pose):
    """How far each of the corners ids stands above the sheet's low corners, taken as resting
    on the bed (mm; 0 where not measured, and for a pose fitted without heights)."""
    np = _np()
    high = pose.get("heights") or {}
    return np.array([high.get(str(int(i)), 0.0) for i in ids], float)


def fit_similarity(src, dst):
    """(bx, by, psi, s) with dst = s R(psi) src + (bx, by), least squares (no reflection)."""
    np = _np()
    a, b = np.asarray(src, float), np.asarray(dst, float)
    ma, mb = a.mean(0), b.mean(0)
    a0, b0 = a - ma, b - mb
    cov = b0.T.dot(a0) / len(a)
    u, d, vt = np.linalg.svd(cov)
    sign = np.sign(np.linalg.det(u.dot(vt)))
    dd = np.diag([1.0, sign])
    rot = u.dot(dd).dot(vt)
    s = np.trace(np.diag(d).dot(dd)) / (a0 ** 2).sum(1).mean()
    t = mb - s * rot.dot(ma)
    return dict(bx=float(t[0]), by=float(t[1]), psi=float(np.arctan2(rot[1, 0], rot[0, 0])), s=float(s))


def init_board(obs, model, board=None, paper_h=0.0):
    """The board's pose from the highest photo, read through a nominal camera."""
    best = max(obs, key=lambda o: (o["head"][2], len(o["ids"])))
    bxy = _bxy(board_spec(board))
    plane = model.to_plane(best["head"], best["px"], paper_h)
    return fit_similarity(bxy[best["ids"]], plane)


def ruler(obs):
    """Can the head's moves be the ruler? They can when the photos' head positions spread at
    least RULER_MM along both of their principal directions: a move of known length in X and one
    in Y fix the photo's scale each way, so the board's own size is no longer needed. Photos
    along one line (or from one spot) leave the board's scale and the focal length tangled.
    Returns dict(ok, span_mm=(major, minor), positions)."""
    np = _np()
    xy = np.array([o["head"][:2] for o in obs], float).reshape(-1, 2)
    positions = len(set((round(float(x), 1), round(float(y), 1)) for x, y in xy))
    if len(xy) < 3:
        return dict(ok=False, span_mm=(0.0, 0.0), positions=positions)
    along = (xy - xy.mean(0)).dot(np.linalg.svd(xy - xy.mean(0), full_matrices=False)[2].T)
    span = tuple(float(v) for v in np.ptp(along, axis=0))
    return dict(ok=bool(min(span) >= RULER_MM), span_mm=span, positions=positions)


def plane_surface(tilt, at, t=(0.0, 0.0)):
    """surface(x, y), B frame: the bed's fitted plane, tilt = (mm per mm along X, along Y), zero
    at the board's middle. at is that middle as the fit saw it (camera-centred, t = 0); t is the
    camera offset that puts it in the B frame."""
    np = _np()
    ax, ay = float(tilt[0]), float(tilt[1])
    x0, y0 = float(at[0]) + float(t[0]), float(at[1]) + float(t[1])
    return lambda x, y: ax * (np.asarray(x, float) - x0) + ay * (np.asarray(y, float) - y0)


def apparent_thickness(model, accepted, paper_h):
    """How thick the board looks to the camera model in use. The camera is Z + e - h above a point
    at height h, so a board really T thick solved as paper_h gives e = (the true e) - T + paper_h:
    T = paper_h + accepted e - new e, with the accepted e moved to the new fit's bed reference.
    The accepted model's e is taken as measured from the bare bed: whatever thickness it was
    solved with (residuals.stage_a.paper_h, reported as "against"; an older model has none and
    was solved as 0) is taken as true. None when there is nothing to compare with: no model in
    use, or one of another photo size.
    Returns dict(apparent, stated, difference, against, warn, refuse, text)."""
    if accepted is None or (accepted.width, accepted.height) != (model.width, model.height):
        return None
    moved = model.bed_ref - accepted.bed_ref if None not in (model.bed_ref, accepted.bed_ref) else 0.0
    stated = float(paper_h)
    difference = accepted.e - moved - model.e
    apparent = stated + difference
    was = ((accepted.residuals or {}).get("stage_a") or {}).get("paper_h")
    warn, refuse = abs(difference) > THICKNESS_WARN, abs(difference) > THICKNESS_REFUSE
    text = None
    if warn and apparent >= 0:
        text = ("the board looks about %.1f mm thick against the calibration in use, but its thickness was given "
                "as %g mm" % (apparent, stated))
    elif warn:
        text = ("the camera looks %.1f mm further from the board than the calibration in use puts it, with the "
                "board's thickness given as %g mm" % (-difference, stated))
    return dict(apparent=round(apparent, 2), stated=stated, difference=round(difference, 2),
                against=float(was) if was is not None else 0.0, warn=bool(warn), refuse=bool(refuse), text=text)


# -- the solver ------------------------------------------------------------------------------
def lm(fun, x0, steps, priors=(), huber=None, max_iter=100, tol=1e-12):
    """Levenberg-Marquardt on fun(x) -> residual vector. priors: (index, mean, sigma) rows.
    huber: residuals above it are down-weighted (IRLS, weights fixed within an iteration)."""
    np = _np()
    x = np.asarray(x0, float).copy()
    steps = np.asarray(steps, float)

    def weights(r):
        if not huber:
            return np.ones_like(r)
        a = np.abs(r)
        return np.where(a <= huber, 1.0, np.sqrt(huber / np.maximum(a, 1e-30)))

    def full(x, w):
        r = fun(x) * w
        if priors:
            r = np.concatenate([r, [(x[i] - m) / s for i, m, s in priors]])
        return r

    w = weights(fun(x))
    r = full(x, w)
    cost = r.dot(r)
    lam, it = 1e-3, 0
    for it in range(1, max_iter + 1):
        jac = np.empty((len(r), len(x)))
        for k in range(len(x)):
            dx = np.zeros_like(x)
            dx[k] = steps[k]
            jac[:, k] = (full(x + dx, w) - full(x - dx, w)) / (2 * steps[k])
        jtj, jtr = jac.T.dot(jac), jac.T.dot(r)
        improved = False
        for _ in range(12):
            a = jtj + lam * np.diag(np.diag(jtj) + 1e-12)
            try:
                step = -np.linalg.solve(a, jtr)
            except np.linalg.LinAlgError:
                step = -np.linalg.lstsq(a, jtr, rcond=None)[0]
            xn = x + step
            rn = full(xn, w)
            cn = rn.dot(rn)
            if cn < cost:
                improved = True
                small = cost - cn <= tol * max(cost, 1e-30) or np.all(np.abs(step) <= steps * 1e-3)
                x, cost, lam = xn, cn, max(lam / 3.0, 1e-12)
                break
            lam *= 4.0
        w = weights(fun(x))
        r = full(x, w)
        cost = r.dot(r)
        if not improved or small:
            break
    dof = max(len(r) - len(x), 1)
    cov = np.linalg.pinv(jtj) * (cost / dof)
    return dict(x=x, cov=cov, cost=cost, iterations=it, residual=fun(x))


def _corr(cov, i, j):
    np = _np()
    d = np.sqrt(abs(cov[i, i] * cov[j, j]))
    return float(cov[i, j] / d) if d > 0 else 0.0


def _model_a(x, base):
    m = copy.deepcopy(base)
    m.f, m.aspect, m.cx, m.cy, m.k1, m.k2 = x[0], x[1], x[2], x[3], x[4], x[5]
    m.rvec = (x[6], x[7], x[8])
    m.e = x[9]
    m.t = (0.0, 0.0)
    if len(x) > 16:
        m.skew = x[16]
    return m


def _pose_a(x):
    return dict(bx=float(x[10]), by=float(x[11]), psi=float(x[12]), s=float(x[13]), ry=float(x[14]), shear=float(x[15]))


def _stack(obs, board=None):
    np = _np()
    bxy = _bxy(board_spec(board))
    heads, pts, px, which, ids = [], [], [], [], []
    for n, o in enumerate(obs):
        k = len(o["ids"])
        heads.append(np.tile(np.asarray(o["head"], float), (k, 1)))
        pts.append(bxy[o["ids"]])
        px.append(np.asarray(o["px"], float).reshape(-1, 2))
        which.append(np.full(k, n))
        ids.append(np.asarray(o["ids"], int))
    return np.vstack(heads), np.vstack(pts), np.vstack(px), np.concatenate(which), np.concatenate(ids)


def _heights(surface, xy, t_hint):
    np = _np()
    if surface is None:
        return np.zeros(len(xy))
    return np.asarray(surface(xy[:, 0] + t_hint[0], xy[:, 1] + t_hint[1]), float)


def _plane_errors(model, pose, obs, surface=None, t_hint=(0.0, 0.0), board=None, paper_h=0.0):
    """Per photo: the mm distances on the bed between where each corner is and where the model
    reads it from the photo (each corner at its own height when the bed's surface is given)."""
    np = _np()
    out = []
    for o in obs:
        world = board_world(o["ids"], pose, board)
        seen = model.to_plane(o["head"], o["px"], paper_h + _heights(surface, world, t_hint) +
                              board_heights(o["ids"], pose))
        out.append(np.linalg.norm(seen - world, axis=1))
    return out


def _refine(x, free, steps, train, tables, model0, height, priors):
    """An uneven print: in turn, give every corner the median of where the photos see it, and
    refit the camera and the board to those corners. Only each corner's departure from the fitted
    board is kept, less any shift, turn, scale or shear of the whole (those stay the fit's own
    parameters): left free, the corners and the camera drift off together, further every round."""
    np = _np()
    heads, bxy, px, which, ids = tables
    seen_by = dict((int(i), np.where(ids == i)[0]) for i in np.unique(ids))
    seen_by = dict((i, k) for i, k in seen_by.items() if len(set(which[k])) >= REFINE_MIN)
    first = np.array([k[0] for k in seen_by.values()], int)
    off = np.zeros_like(px)                                  # per sighting: its corner's departure, bed mm
    x = x.copy()
    out = None

    def place():
        model = _model_a(x, model0)
        ideal = board_to_world(bxy, _pose_a(x))
        table = ideal + off
        back = np.empty_like(table)
        for n, o in enumerate(train):
            k = which == n
            back[k] = model.to_plane(o["head"], px[k], height(x, table[k]))
        for k in seen_by.values():
            off[k] = np.median(back[k], axis=0) - ideal[k[0]]
        rows = np.column_stack([ideal[first], np.ones(len(first))])
        whole = np.linalg.lstsq(rows, off[first], rcond=None)[0]
        for k in seen_by.values():
            off[k] -= np.append(ideal[k[0]], 1.0).dot(whole)

    def resid(v):
        y = x.copy()
        y[free] = v
        table = board_to_world(bxy, _pose_a(y)) + off
        return (_model_a(y, model0).project_many(heads, np.column_stack([table, height(y, table)])) - px).ravel()

    for _ in range(REFINE_ROUNDS):
        place()
        out = lm(resid, x[free], steps[free], priors=priors, huber=HUBER_PX, max_iter=40)
        x[free] = out["x"]
    table = board_to_world(bxy, _pose_a(x)) + off
    refined = dict((str(i), [float(v) for v in table[k[0]]]) for i, k in seen_by.items())
    return x, refined, out


def parallax(tables, x, min_views=REFINE_MIN):
    """How far apart the directions are from which the photos see a corner: the rms spread of
    (corner - camera) / camera height, the median over the corners seen by min_views photos. A
    corner's height shows only as a shift with that direction, so no spread, no height."""
    np = _np()
    heads, bxy, _, which, ids = tables
    flat = board_to_world(bxy, _pose_a(x))
    tan = (flat - heads[:, :2]) / (heads[:, 2] + x[9])[:, None]
    spread = [float(np.sqrt(tan[ids == i].var(0).sum())) for i in np.unique(ids)
              if len(set(which[ids == i])) >= min_views]
    return float(np.median(spread)) if spread else 0.0


def _refine_heights(x, free, steps, train, tables, model0, height, priors, board):
    """A board that does not lie flat: the camera, the board and every corner's own place and
    height in one fit (the Jacobian is numeric, but a corner only moves its own sightings, so
    three shifts of all the corners at once give all their columns).

    What is not the corners' to take, held at zero over them (stiff rows in the fit):
    - a shift, turn, scale or shear of their places: those are the board's pose;
    - their mean height: the same as the camera's height e (or the board's thickness);
    - a slope of their heights across the board: the same as the bed's tilt.
    The mean is then given back: a rippled sheet rests on the bed at its troughs, so its plane
    stands above the bed (0.4 mm on 2026-12-05) and a camera height measured from that plane is
    that much short. The heights are returned from the low corners up (HEIGHT_LOW) and e with
    them; no photo fits better or worse for it, but a sheet of markers read from one photo with
    the 12-05 camera, Z150 to Z330, came out 0.14 to 0.20 mm rms instead of 0.19 to 0.34 (flat
    fit: 0.17 to 0.31), the same as with the camera from the flatter board of the day before.
    A corner seen from few directions has little to say about its height, so each height is
    drawn to 0 (HEIGHT_PRIOR) and to the line through its neighbours along the rows and columns
    (HEIGHT_SMOOTH): two halves of one photo set then give the same ripples (0.13 mm rms apart
    for 0.30 mm rms of ripple; without the smoothing 0.22 for 0.38), and a synthetic 80 mm wave
    keeps its size (stiffer, 0.2, flattened it by a fifth).
    Returns (x, places {id: [x, y]}, heights {id: mm}, their formal sd {id: mm}, fit)."""
    np = _np()
    heads, bxy, px, which, ids = tables
    nominal = _bxy(board)
    nx, ny = board["squares"][0] - 1, board["squares"][1] - 1
    seen = np.array([i for i in np.unique(ids) if len(set(which[ids == i])) >= REFINE_MIN], int)
    n, ng = len(seen), len(free)
    col = -np.ones(len(nominal), int)
    col[seen] = np.arange(n)
    ok = col[ids] >= 0
    ii = col[ids][ok]
    count = ng + 3 * n                                      # the camera and board, then x y per corner, then heights
    cd, ch = ng + 2 * np.arange(n), ng + 2 * n + np.arange(n)
    steps_g = np.asarray(steps, float)[free]

    def resid(p):
        y = x.copy()
        y[free] = p[:ng]
        table = board_to_world(bxy, _pose_a(y))
        table[ok] += p[ng:ng + 2 * n].reshape(n, 2)[ii]
        h = height(y, table)
        h[ok] += p[ch][ii]
        return (_model_a(y, model0).project_many(heads, np.column_stack([table, h])) - px).ravel()

    rows = []
    where = np.column_stack([np.ones(n), (nominal[seen] - nominal[seen].mean(0)) / 100.0])
    for a in where.T:                                        # the gauge
        for start in (cd, cd + 1, ch):
            row = np.zeros(count)
            row[start] = a * 1e4
            rows.append(row)
    grid = -np.ones((ny, nx), int)
    grid[seen // nx, seen % nx] = np.arange(n)
    for a, b, c in ((grid[:, :-2], grid[:, 1:-1], grid[:, 2:]), (grid[:-2], grid[1:-1], grid[2:])):
        for ka, kb, kc in zip(a.ravel(), b.ravel(), c.ravel()):
            if min(ka, kb, kc) >= 0:
                row = np.zeros(count)
                row[ch[[ka, kb, kc]]] = np.array([1.0, -2.0, 1.0]) / HEIGHT_SMOOTH
                rows.append(row)
    rows = np.array(rows)
    held = rows.T.dot(rows)
    held[ch, ch] += 1.0 / HEIGHT_PRIOR ** 2
    mean = np.zeros(count)
    for i, m, s in priors:
        held[i, i] += 1.0 / s ** 2
        mean[i] = m

    def weights(r):
        a = np.abs(r)
        return np.where(a <= HUBER_PX, 1.0, np.sqrt(HUBER_PX / np.maximum(a, 1e-30)))

    def cost(p, w):
        r = resid(p) * w
        return r.dot(r) + (p - mean).dot(held).dot(p - mean)

    def normal(p, w):
        r = resid(p) * w
        jg = np.empty((len(r), ng))
        for k in range(ng):
            dp = np.zeros(count)
            dp[k] = steps_g[k]
            jg[:, k] = (resid(p + dp) - resid(p - dp)) * w / (2 * steps_g[k])
        jc = np.empty((len(r) // 2, 2, 3))
        for k, start in enumerate((cd, cd + 1, ch)):
            dp = np.zeros(count)
            dp[start] = 1e-4
            jc[:, :, k] = ((resid(p + dp) - resid(p - dp)) * w / 2e-4).reshape(-1, 2)
        jc, g2, r2 = jc[ok], jg.reshape(-1, 2, ng)[ok], r.reshape(-1, 2)[ok]
        a, g = np.zeros((count, count)), np.zeros(count)
        a[:ng, :ng], g[:ng] = jg.T.dot(jg), jg.T.dot(r)
        cross, own, grad = np.zeros((n, ng, 3)), np.zeros((n, 3, 3)), np.zeros((n, 3))
        np.add.at(cross, ii, np.einsum("sig,sij->sgj", g2, jc))
        np.add.at(own, ii, np.einsum("sij,sik->sjk", jc, jc))
        np.add.at(grad, ii, np.einsum("sij,si->sj", jc, r2))
        cols = (cd, cd + 1, ch)
        for k in range(3):
            a[:ng, cols[k]], a[cols[k], :ng], g[cols[k]] = cross[:, :, k].T, cross[:, :, k], grad[:, k]
            for m in range(3):
                a[cols[k], cols[m]] = own[:, k, m]
        return a + held, g + held.dot(p - mean), r.dot(r) + (p - mean).dot(held).dot(p - mean)

    p = np.zeros(count)
    p[:ng] = x[free]
    lam, it = 1e-3, 0
    for it in range(1, HEIGHT_ROUNDS + 1):
        w = weights(resid(p))
        a, g, c0 = normal(p, w)
        small = True
        for _ in range(10):
            pn = p - np.linalg.solve(a + lam * np.diag(np.diag(a) + 1e-12), g)
            cn = cost(pn, w)
            if cn < c0:
                small = c0 - cn <= 1e-6 * c0
                p, lam = pn, max(lam / 3.0, 1e-12)
                break
            lam *= 4.0
        if small:
            break
    w = weights(resid(p))
    a, g, c0 = normal(p, w)
    residual = resid(p)
    cov = np.linalg.pinv(a) * (c0 / max(len(residual) - count + 9, 1))
    x = x.copy()
    x[free] = p[:ng]
    table = board_to_world(nominal[seen], _pose_a(x)) + p[ng:ng + 2 * n].reshape(n, 2)
    places = dict((str(i), [float(v) for v in table[k]]) for k, i in enumerate(seen))
    low = float(np.percentile(p[ch], HEIGHT_LOW))
    x[9] -= low                                              # e, from the bed the troughs rest on
    high = dict((str(i), float(p[ch[k]] - low)) for k, i in enumerate(seen))
    sd = dict((str(i), float(np.sqrt(abs(cov[ch[k], ch[k]])))) for k, i in enumerate(seen))
    return x, places, high, sd, dict(residual=residual, cov=cov[:ng, :ng], iterations=it)


def _flatness(high, sd, board):
    """What the corners' heights say about how the board lies, for the report. Heights are from
    the sheet's low corners up (lift_mm: their mean, how far the sheet's plane stands off the
    bed); rms_mm is about that mean. The grid is the board's inner corners as printed, row 0 at
    the page's top (None: a corner not measured)."""
    np = _np()
    nx, ny = board["squares"][0] - 1, board["squares"][1] - 1
    ids = sorted(int(i) for i in high)
    h = np.array([high[str(i)] for i in ids])
    s = np.array([sd[str(i)] for i in ids])
    edge = np.array([i % nx in (0, nx - 1) or i // nx in (0, ny - 1) for i in ids])
    grid = [[None] * nx for _ in range(ny)]
    for i, v in zip(ids, h):
        grid[i // nx][i % nx] = round(float(v), 2)
    top, low = ids[int(h.argmax())], ids[int(h.argmin())]
    return dict(corners=len(ids), rms_mm=float(h.std()), peak_to_peak_mm=float(np.ptp(h)), lift_mm=float(h.mean()),
                highest=dict(mm=float(h.max()), col=top % nx, row=top // nx),
                lowest=dict(mm=float(h.min()), col=low % nx, row=low // nx),
                sd_mm=float(np.median(s)), sd_edge_mm=float(np.median(s[edge])) if edge.any() else None,
                sd_inner_mm=float(np.median(s[~edge])) if (~edge).any() else None,
                cols=nx, rows=ny, grid=grid)


def _by_height(train, held, errs_train, errs_held, px_train, cut):
    """Per head height: how well the fit holds, in the photo (px) and on the bed (mm)."""
    np = _np()
    rows = []
    for z in sorted(set(round(float(o["head"][2])) for o in train + held)):
        tr = [n for n, o in enumerate(train) if round(float(o["head"][2])) == z]
        he = [n for n, o in enumerate(held) if round(float(o["head"][2])) == z]
        row = dict(z=float(z), photos=len(tr), holdout_photos=len(he), rms_px=None, rms_mm=None, max_mm=None,
                   holdout_rms_mm=None, holdout_max_mm=None)
        if tr:
            mm = np.concatenate([errs_train[n] for n in tr])
            mm = mm[mm <= max(cut, 5.0 * float(np.median(mm)))]
            r = np.concatenate([px_train[n] for n in tr])
            row.update(rms_px=float(np.sqrt((r ** 2).sum(1).mean())), rms_mm=float(np.sqrt((mm ** 2).mean())),
                       max_mm=float(mm.max()))
        if he:
            mm = np.concatenate([errs_held[n] for n in he])
            mm = mm[mm <= cut]
            if mm.size:
                row.update(holdout_rms_mm=float(np.sqrt((mm ** 2).mean())), holdout_max_mm=float(mm.max()))
        rows.append(row)
    return rows


def solve_board(obs, model0, board0=None, surface=None, t_hint=(0.0, 0.0), board=None, paper_h=0.0,
                ruler_fit=None, refine=False, heights=True):
    """Stage A. obs: [{head: (x, y, z), ids: [...], px: [[u, v], ...], holdout: bool}], from any
    mix of heights. board: its name or spec (None: the A4 one). paper_h: the printed surface's
    height above the bare bed (0.1 for paper), so e is measured from the bed itself.
    surface(x, y), B frame: the bed's height under the board (it is ~1.8 mm uneven), with
    t_hint the camera offset guess that turns the fit's camera-centred points into the B frame.
    ruler_fit: None fits the board's x / y scale and shear, the machine's skew and the bed's tilt
    when ruler() says the head's moves allow it, else the old model (one scale, flat); False
    keeps the old model; True insists (CloseupError when the moves do not allow it). The tilt is
    never fitted when surface is given: the map already has it. refine: also free every corner
    (an uneven print), ruler fits only; and, unless heights is False, every corner's height off
    the board's plane (paper that does not lie flat), when the photos see the corners from
    directions far enough apart (parallax()). The pose then carries "refined" and "heights" and
    the report "flatness" (rms, peak to peak, a grid of the heights).
    Returns (model, board pose, report)."""
    np = _np()
    board = board_spec(board)
    paper_h = float(paper_h)
    train = [o for o in obs if not o.get("holdout")]
    held = [o for o in obs if o.get("holdout")]
    if len(train) < 6:
        raise CloseupError("only %d calibration photos found the board: need at least 6" % len(train))
    rule = ruler(train)
    if ruler_fit and not rule["ok"]:
        raise CloseupError("the head moved only %.0f mm sideways across the photos: it needs %.0f mm both ways "
                           "to measure the board" % (min(rule["span_mm"]), RULER_MM))
    by_ruler = rule["ok"] if ruler_fit is None else bool(ruler_fit)
    pose0 = dict(board0 or init_board(obs, model0, board, paper_h))
    tables = _stack(train, board)
    heads, bxy, px, which, _ = tables
    at = board_to_world(_bxy(board), pose0).mean(0)          # the tilt turns about the board's middle

    def height(x, flat):
        h = paper_h + x[17] * (flat[:, 0] - at[0]) + x[18] * (flat[:, 1] - at[1])
        return h + _heights(surface, flat, t_hint) if surface is not None else h

    def resid(v):
        y = x0.copy()
        y[free] = v
        flat = board_to_world(bxy, _pose_a(y))
        return (_model_a(y, model0).project_many(heads, np.column_stack([flat, height(y, flat)])) - px).ravel()

    names = STAGE_A + RULER_A
    steps = np.array(STEPS_A + STEPS_RULER)
    x0 = np.array([model0.f, model0.aspect, model0.cx, model0.cy, model0.k1, model0.k2] + list(model0.rvec) +
                  [model0.e, pose0["bx"], pose0["by"], pose0["psi"], pose0["s"], pose0.get("ry", 1.0),
                   pose0.get("shear", 0.0), model0.skew, 0.0, 0.0], float)
    free = list(range(14))
    if by_ruler:
        free += [14, 15, 16] + ([17, 18] if surface is None else [])
    priors = [(6, 0.0, TILT_PRIOR), (7, 0.0, TILT_PRIOR)]
    out = lm(resid, x0[free], steps[free], priors=priors, huber=HUBER_PX, max_iter=300)
    x = x0.copy()
    x[free] = out["x"]
    pose = _pose_a(x)
    residual = out["residual"]
    corners = flatness = None
    spread = parallax(tables, x) if refine and by_ruler else None
    if refine and by_ruler:
        if heights and spread >= PARALLAX_MIN:
            x, refined, high, high_sd, out = _refine_heights(x, free, steps, train, tables, model0, height, priors,
                                                             board)
            flatness = dict(_flatness(high, high_sd, board), parallax=spread)
        else:
            x, refined, out = _refine(x, free, steps, train, tables, model0, height, priors)
        pose, residual = _pose_a(x), out["residual"]
        if flatness:
            pose["heights"] = high
        ideal = board_to_world(_bxy(board)[[int(i) for i in refined]], pose)
        off = np.linalg.norm(np.array(list(refined.values())) - ideal, axis=1)
        pose["refined"] = refined
        corners = dict(refined=len(refined), rms_mm=float(np.sqrt((off ** 2).mean())), max_mm=float(off.max()))
    model = _model_a(x, model0)
    zs = [o["head"][2] for o in obs]
    model.z_range = (float(min(zs)), float(max(zs)))
    tilt = (float(x[17]), float(x[18]))
    bed = plane_surface(tilt, at) if by_ruler and surface is None else None
    # the slope goes with the camera fitted against it (CameraModel.bed_surface)
    model.bed_plane = (tilt[0], tilt[1], float(at[0]), float(at[1])) if bed is not None else None

    def lie(xs, ys):                                         # the bed under the board, as the fit had it
        h = bed(xs, ys) if bed is not None else 0.0
        return h + surface(xs + t_hint[0], ys + t_hint[1]) if surface is not None else h

    r = residual.reshape(-1, 2)
    fit_rms = float(np.sqrt((r ** 2).sum(1).mean()))
    errs_train = _plane_errors(model, pose, train, lie, (0.0, 0.0), board, paper_h)
    errs_held = _plane_errors(model, pose, held, lie, (0.0, 0.0), board, paper_h)
    held_all = np.concatenate(errs_held) if held else np.zeros(0)
    # a wild corner detection (a misread marker) is counted, not averaged in
    cut = max(GROSS_MM, 5.0 * float(np.median(held_all))) if held_all.size else GROSS_MM
    held_err = held_all[held_all <= cut]
    cov = np.zeros((len(names), len(names)))
    cov[np.ix_(free, free)] = out["cov"]
    sd = dict((name, float(np.sqrt(abs(cov[i, i])))) for i, name in enumerate(names) if i in free)
    corr = dict(f_s=_corr(cov, 0, 13), f_e=_corr(cov, 0, 9), cx_r1=_corr(cov, 2, 7), cy_r0=_corr(cov, 3, 6),
                f_aspect=_corr(cov, 0, 1))
    scale = (pose["s"], pose["s"] * float(np.hypot(pose["ry"], pose["shear"])))
    size = (board["squares"][0] * board["square"] * scale[0], board["squares"][1] * board["square"] * scale[1])
    by_z = _by_height(train, held, errs_train, errs_held, [r[which == n] for n in range(len(train))], cut)
    warnings = []
    if abs(corr["f_s"]) > TANGLED:
        warnings.append("focal length and board scale are tangled (%.3f): the photos need sideways "
                        "head moves" % corr["f_s"])
    if not by_ruler:
        warnings.append("the board is taken as printed true and the bed as level: %s"
                        % ("asked for" if ruler_fit is False else "the head moved only %.0f mm sideways across the "
                           "photos (it needs %.0f mm both ways to measure them)" % (min(rule["span_mm"]), RULER_MM)))
    else:
        for axis, value in zip("xy", scale):
            if abs(value - 1.0) > SCALE_WARN:
                warnings.append("the board is printed %.2f %% %s along its %s (taken into account)"
                                % (abs(value - 1.0) * 100.0, "long" if value > 1 else "short", axis))
        if bed is not None and max(abs(tilt[0]), abs(tilt[1])) > TILT_WARN:
            warnings.append("the bed under the board slopes %.2f / %.2f mm per 100 mm in X / Y, more than %.1f: "
                            "is the board lying flat?" % (tilt[0] * 100, tilt[1] * 100, TILT_WARN * 100))
    if flatness and flatness["rms_mm"] > FLAT_WARN:
        warnings.append("the board does not lie flat: its corners stand up to %.1f mm apart in height (%.2f mm rms "
                        "about their mean). That is taken into account, but heavier paper or card, or taping it "
                        "down again, gives a better calibration" % (flatness["peak_to_peak_mm"], flatness["rms_mm"]))
    elif refine and by_ruler and heights and flatness is None:
        warnings.append("the corners' heights were not fitted: the photos see them from directions too close "
                        "together (%.2f, needs %.2f)" % (spread, PARALLAX_MIN))
    for lo, hi, label in BANDS:
        if not any(lo <= o["head"][2] < hi for o in train):
            warnings.append("no photos found the board from the %s heights: the camera is not checked there" % label)
    report = dict(
        photos=len(train), holdout_photos=len(held), points=int(len(bxy)), iterations=out["iterations"],
        fit_rms_px=fit_rms,
        holdout_rms_mm=float(np.sqrt((held_err ** 2).mean())) if held_err.size else None,
        holdout_max_mm=float(held_err.max()) if held_err.size else None,
        holdout_rejected=int(held_all.size - held_err.size),
        mode="ruler" if by_ruler else "classic", ruler=rule, paper_h=paper_h,
        scale_x=float(scale[0]), scale_y=float(scale[1]), size_x_mm=float(size[0]), size_y_mm=float(size[1]),
        shear=pose["shear"], skew=float(model.skew),
        tilt_x_per_100=tilt[0] * 100.0 if bed is not None else None,
        tilt_y_per_100=tilt[1] * 100.0 if bed is not None else None,
        bed=dict(source="fitted" if bed is not None else ("surface" if surface is not None else "flat"),
                 tilt=list(tilt) if bed is not None else None, at=[float(at[0]), float(at[1])]),
        heights=by_z, corners=corners, flatness=flatness,
        sd=sd, corr=corr, warnings=warnings, board=pose)
    model.residuals = dict(stage_a=dict((k, report[k]) for k in (
        "photos", "holdout_photos", "fit_rms_px", "holdout_rms_mm", "holdout_max_mm", "mode", "paper_h",
        "scale_x", "scale_y", "tilt_x_per_100", "tilt_y_per_100")))
    return model, pose, report


def _tie_fit(model, obs, o_burn, surface=None):
    np = _np()
    heads = np.array([o["head"] for o in obs], float)
    px = np.array([o["px"] for o in obs], float)
    world = np.array([[o["lb"][0] + o_burn[0], o["lb"][1] + o_burn[1], 0.0] for o in obs])
    world[:, 2] = _heights(surface, world[:, :2], (0.0, 0.0))

    def resid(t):
        m = copy.deepcopy(model)
        m.t = (t[0], t[1])
        return (m.project_many(heads, world) - px).ravel()

    out = lm(resid, np.array(model.t, float), np.array([1e-4, 1e-4]), huber=HUBER_PX)
    m = copy.deepcopy(model)
    m.t = (float(out["x"][0]), float(out["x"][1]))
    return m


def _cross_errors(model, obs, o_burn, surface=None):
    np = _np()
    out = []
    for o in obs:
        b = np.array([[o["lb"][0] + o_burn[0], o["lb"][1] + o_burn[1]]])
        seen = model.to_plane(o["head"], [o["px"]], _heights(surface, b, (0.0, 0.0)))[0]
        out.append(float(np.hypot(seen[0] - o["lb"][0] - o_burn[0], seen[1] - o["lb"][1] - o_burn[1])))
    return out


def solve_tie(model, obs, o_burn, surface=None):
    """Stage B. obs: [{head, px: [u, v], lb: (X, Y)}] for burned crosses at LightBurn (X, Y),
    burned with the bridge offset o_burn; head Z as the camera really was (with any height map
    lift added). surface(x, y): the bed's height at each cross. Returns (model with t and
    o_burn, report)."""
    np = _np()
    if len(obs) < 3:
        raise CloseupError("need at least 3 cross photos to tie the camera to the beam")
    fit = _tie_fit(model, obs, o_burn, surface)
    fit.o_burn = tuple(float(v) for v in o_burn)
    errs = _cross_errors(fit, obs, o_burn, surface)
    keys = sorted(set(tuple(o["lb"]) for o in obs))
    crosses, loo = [], []
    for key in keys:
        mine = [o for o in obs if tuple(o["lb"]) == key]
        rest = [o for o in obs if tuple(o["lb"]) != key]
        own = _cross_errors(fit, mine, o_burn, surface)
        crosses.append(dict(lb=list(key), photos=len(mine), mean_mm=float(np.mean(own))))
        if len(rest) >= 3:
            loo += _cross_errors(_tie_fit(model, rest, o_burn, surface), mine, o_burn, surface)
    report = dict(t=list(fit.t), rms_mm=float(np.sqrt(np.mean(np.square(errs)))), max_mm=float(max(errs)),
                  loo_max_mm=float(max(loo)) if loo else None, crosses=crosses, photos=len(obs))
    residuals = dict(fit.residuals or {})
    residuals["stage_b"] = dict((k, report[k]) for k in ("rms_mm", "max_mm", "loo_max_mm", "photos"))
    fit.residuals = residuals
    return fit, report
