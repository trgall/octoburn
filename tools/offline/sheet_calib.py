# coding=utf-8
"""Calibrating the 10W head camera from photos of any flat, textured sheet.

calib_solve.py needs a printed ChArUco board. This needs only something flat with random detail
on it (a speckle print, a newspaper) and overlapping photos at known head positions: the same
detail found in two photos must land on the same spot of the sheet when each photo is read
through the camera model. No detail's position is known, so the sheet's print scale does not
matter; the head moves between the photos set the scale.

What the photos decide:
- sideways head moves fix px/mm, the yaw, the lens distortion and the skew (how far the
  machine's X and Y travel are from square: to this camera that is a sheared photo);
- two or more head heights separate f from e (px/mm = f / (Z + e)); at one height e stays at
  its starting value and the report says so;
- the sheet's slope against the machine's X/Y travel (gx, gy in mm per mm) is fitted too, since
  a bed is rarely level: the sheet is h = gx (X - x0) + gy (Y - y0) with h = 0 at (x0, y0), the
  middle of the matched points. e is the camera height above the sheet there.

What they cannot decide: t, where the camera looks relative to the beam. Every photo shifts by
the same amount, so t is kept from the starting model and needs burned crosses
(calib_solve.solve_tie).

Robustness: matches are SIFT with a ratio test, then kept per photo pair only where they agree
with one affine map (RANSAC), which drops objects standing on the sheet and repeated patterns.
The fit is Huber-weighted and refitted after dropping matches that still disagree.

photos: [{"head": (x, y, z), "img": grey or BGR uint8 array, "mask": optional uint8 (0 = ignore)}].
"""
from __future__ import absolute_import

import copy

from . import calib_solve
from .closeup_libs import CloseupError, cv as _cv, np as _np

PARAMS = ("f", "aspect", "cx", "cy", "k1", "k2", "r0", "r1", "r2", "e", "gx", "gy", "skew")
STEPS = (1e-3, 1e-7, 1e-3, 1e-3, 1e-6, 1e-6, 1e-7, 1e-7, 1e-7, 1e-4, 1e-8, 1e-8, 1e-7)
MAX_FEATURES = 4000
RATIO = 0.8               # Lowe's ratio test
PAIR_TOL_PX = 3.0         # a match must agree with its pair's affine map this well
MIN_PAIR = 12             # matches a pair needs to count
MAX_PAIR = 150            # matches kept per pair (evenly thinned): the fit's cost is per match
MIN_OVERLAP = 0.3         # of the smaller footprint, through the starting model
MIN_Z_SPREAD = 20.0       # mm between head heights before e is fitted
TRIM_PX = 2.0             # refits drop matches worse than this (or 4 robust sigmas, if larger)


def detect(img, mask=None, max_features=MAX_FEATURES):
    """(points (N, 2) float, descriptors) of a photo's SIFT features."""
    np, cv2 = _np(), _cv()
    grey = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    keys, desc = cv2.SIFT_create(nfeatures=int(max_features)).detectAndCompute(grey, mask)
    if desc is None:
        return np.zeros((0, 2)), np.zeros((0, 128), np.float32)
    return np.array([k.pt for k in keys], float).reshape(-1, 2), desc


def match_pair(a, b, ratio=RATIO, tol_px=PAIR_TOL_PX):
    """Index arrays (ia, ib) of the features of a and b (from detect) that match and agree with
    one affine map between the two photos."""
    np, cv2 = _np(), _cv()
    none = np.zeros(0, int), np.zeros(0, int)
    if len(a[0]) < 2 or len(b[0]) < 2:
        return none
    found = cv2.BFMatcher(cv2.NORM_L2).knnMatch(a[1], b[1], k=2)
    good = [m[0] for m in found if len(m) == 2 and m[0].distance < ratio * m[1].distance]
    if len(good) < MIN_PAIR:
        return none
    ia = np.array([m.queryIdx for m in good])
    ib = np.array([m.trainIdx for m in good])
    cv2.setRNGSeed(1)
    _, inl = cv2.estimateAffine2D(a[0][ia].astype(np.float32), b[0][ib].astype(np.float32),
                                  method=cv2.RANSAC, ransacReprojThreshold=float(tol_px))
    if inl is None:
        return none
    keep = inl.ravel() > 0
    return ia[keep], ib[keep]


def _overlap(prints, head_a, head_b):
    """The share of the smaller photo's footprint on the sheet that the other photo also sees.
    prints: {z: the model's footprint from that head height}."""
    ra, rb = prints[head_a[2]], prints[head_b[2]]
    ra = (ra[0] + head_a[0], ra[1] + head_a[1], ra[2] + head_a[0], ra[3] + head_a[1])
    rb = (rb[0] + head_b[0], rb[1] + head_b[1], rb[2] + head_b[0], rb[3] + head_b[1])
    w = min(ra[2], rb[2]) - max(ra[0], rb[0])
    h = min(ra[3], rb[3]) - max(ra[1], rb[1])
    if w <= 0 or h <= 0:
        return 0.0
    area = lambda r: (r[2] - r[0]) * (r[3] - r[1])
    return w * h / min(area(ra), area(rb))


def collect(photos, model0, region=None, min_overlap=MIN_OVERLAP, max_pair=MAX_PAIR, tol_px=PAIR_TOL_PX,
            max_features=MAX_FEATURES):
    """The matches of every overlapping photo pair: dict(heads_a, px_a, heads_b, px_b, pair), one
    row per match. region (x0, y0, x1, y1), B frame through model0: only matches on it are kept
    (the sheet, when the photos also show what is around it)."""
    np = _np()
    feats = [detect(p["img"], p.get("mask"), max_features) for p in photos]
    prints = dict((z, model0.footprint(z, 0.0)) for z in set(p["head"][2] for p in photos))
    rows = dict(heads_a=[], px_a=[], heads_b=[], px_b=[], pair=[])
    pairs = 0
    for i in range(len(photos)):
        for j in range(i + 1, len(photos)):
            ha, hb = photos[i]["head"], photos[j]["head"]
            if _overlap(prints, ha, hb) < min_overlap:
                continue
            ia, ib = match_pair(feats[i], feats[j], tol_px=tol_px)
            pa, pb = feats[i][0][ia], feats[j][0][ib]
            if region is not None and len(ia):
                at = model0.to_plane(ha, pa, 0.0)
                keep = ((at[:, 0] >= region[0]) & (at[:, 0] <= region[2]) &
                        (at[:, 1] >= region[1]) & (at[:, 1] <= region[3]))
                pa, pb = pa[keep], pb[keep]
            if len(pa) < MIN_PAIR:
                continue
            if len(pa) > max_pair:
                thin = np.linspace(0, len(pa) - 1, max_pair).round().astype(int)
                pa, pb = pa[thin], pb[thin]
            rows["heads_a"].append(np.tile(np.asarray(ha, float), (len(pa), 1)))
            rows["heads_b"].append(np.tile(np.asarray(hb, float), (len(pa), 1)))
            rows["px_a"].append(pa)
            rows["px_b"].append(pb)
            rows["pair"].append(np.full(len(pa), pairs))
            pairs += 1
    if not pairs:
        raise CloseupError("no two photos share enough detail to calibrate from")
    return dict((k, np.concatenate(v)) for k, v in rows.items())


def _model(x, base):
    m = copy.deepcopy(base)
    m.f, m.aspect, m.cx, m.cy, m.k1, m.k2 = x[0], x[1], x[2], x[3], x[4], x[5]
    m.rvec = (x[6], x[7], x[8])
    m.e = x[9]
    m.skew = x[12]
    return m


def on_sheet(model, heads, px, slope=(0.0, 0.0), origin=(0.0, 0.0)):
    """B-frame X, Y (N, 2) where pixels px (N, 2), each from its own head position (N, 3), meet
    the sheet h = gx (X - x0) + gy (Y - y0)."""
    np = _np()
    heads = np.asarray(heads, float)
    # the sideways travel of each pixel's ray per mm of drop (rays are straight: one plane gives it)
    drift = model.to_plane((0.0, 0.0, 0.0), px, model.e - 1.0) - np.asarray(model.t)
    cxy = heads[:, :2] + np.asarray(model.t)
    cz = heads[:, 2] + model.e
    g, o = np.asarray(slope, float), np.asarray(origin, float)
    drop = (cz - (cxy - o).dot(g)) / (1.0 + drift.dot(g))
    return cxy + drift * drop[:, None]


def solve(matches, model0, slope0=(0.0, 0.0), fit_e=None):
    """Fits the camera to collect()'s matches. Returns (model, sheet, report): sheet is
    dict(gx, gy, x0, y0); the report has the fit's residuals in px and in mm on the sheet, the
    parameters' standard deviations and warnings. fit_e: None decides from the head heights."""
    np = _np()
    ha, hb = matches["heads_a"], matches["heads_b"]
    pa, pb = matches["px_a"], matches["px_b"]
    zs = np.concatenate([ha[:, 2], hb[:, 2]])
    spread = float(zs.max() - zs.min())
    warnings = []
    if fit_e is None:
        fit_e = spread >= MIN_Z_SPREAD
        if not fit_e:
            warnings.append("all photos are within %.0f mm of one height: e (the camera's height) is kept at "
                            "%.2f, and f is only right if that is" % (MIN_Z_SPREAD, model0.e))
    origin = on_sheet(model0, ha, pa).mean(0)
    origin = (float(origin[0]), float(origin[1]))
    # one match's weight: px per mm at its two photos, so the residual is in pixels
    scale = model0.f / (0.5 * (ha[:, 2] + hb[:, 2]) + model0.e)
    x0 = np.array([model0.f, model0.aspect, model0.cx, model0.cy, model0.k1, model0.k2] + list(model0.rvec) +
                  [model0.e, slope0[0], slope0[1], model0.skew], float)
    priors = [(6, 0.0, calib_solve.TILT_PRIOR), (7, 0.0, calib_solve.TILT_PRIOR)]
    if not fit_e:
        priors.append((9, model0.e, 1e-6))
    keep = np.ones(len(pa), bool)

    def gaps(x, rows):
        m = _model(x, model0)
        a = on_sheet(m, ha[rows], pa[rows], (x[10], x[11]), origin)
        b = on_sheet(m, hb[rows], pb[rows], (x[10], x[11]), origin)
        return a - b

    x, out = x0, None
    for _ in range(4):
        rows = keep
        out = calib_solve.lm(lambda v, rows=rows: (gaps(v, rows) * scale[rows][:, None]).ravel(), x, STEPS,
                             priors=priors, huber=calib_solve.HUBER_PX, max_iter=60)
        x = out["x"]
        miss = np.linalg.norm(gaps(x, slice(None)) * scale[:, None], axis=1)
        sigma = 1.4826 * float(np.median(miss[keep]))
        new = miss <= max(TRIM_PX, 4.0 * sigma)
        if (new == keep).all():
            break
        keep = new
    if keep.sum() < 50:
        raise CloseupError("only %d matches agree with a flat sheet: not enough to calibrate" % keep.sum())
    model = _model(x, model0)
    model.z_range = (float(zs.min()), float(zs.max()))
    sheet = dict(gx=float(x[10]), gy=float(x[11]), x0=origin[0], y0=origin[1])
    gap = gaps(x, keep)
    mm = np.linalg.norm(gap, axis=1)
    px = mm * scale[keep]
    cov = out["cov"]
    sd = dict((name, float(np.sqrt(abs(cov[i, i])))) for i, name in enumerate(PARAMS))
    corr = dict(f_e=calib_solve._corr(cov, 0, 9), cx_r1=calib_solve._corr(cov, 2, 7),
                cy_r0=calib_solve._corr(cov, 3, 6), f_aspect=calib_solve._corr(cov, 0, 1))
    if fit_e and abs(corr["f_e"]) > 0.999:
        warnings.append("focal length and camera height are tangled (%.4f): the photos need more "
                        "difference in head height" % corr["f_e"])
    report = dict(
        matches=int(len(pa)), used=int(keep.sum()), pairs=int(len(np.unique(matches["pair"][keep]))),
        photos_z=sorted(set(float(z) for z in np.unique(zs))), fitted_e=bool(fit_e),
        # how far apart two photos put the same detail on the sheet
        rms_px=float(np.sqrt((px ** 2).mean())), rms_mm=float(np.sqrt((mm ** 2).mean())),
        median_mm=float(np.median(mm)), p95_mm=float(np.percentile(mm, 95)),
        sd=sd, corr=corr, warnings=warnings, sheet=sheet, kept=keep)
    model.residuals = dict(sheet=dict((k, report[k]) for k in ("used", "pairs", "rms_px", "rms_mm", "p95_mm")))
    return model, sheet, report


def calibrate(photos, model0, region=None, slope0=(0.0, 0.0)):
    """collect() then solve(): (model, sheet, report) from photos of a flat textured sheet."""
    return solve(collect(photos, model0, region=region), model0, slope0=slope0)
