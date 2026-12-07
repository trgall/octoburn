# coding=utf-8
"""Printed ArUco markers seen by the head camera: where their corners are in LightBurn mm.

Generic: any ids, any marker size, any layout. What a set of markers means (which sheet, which
design) is the caller's business.

Frames and conventions:
- Pixels are OpenCV's: (0, 0) is the middle of the top-left pixel, u right, v down.
- B is the camera model's beam frame (camera_model.py); LightBurn mm = B - o, with o the bridge's
  beam offset. Both have their origin front-left and Y towards the back: no flip.
- A marker's four corners keep ArUco's order: the marker's own top-left, top-right, bottom-right,
  bottom-left as printed, whichever way the sheet lies on the bed.
- h is the height of the printed surface above the bare bed (the paper's thickness). A height
  wrong by dh moves a point dh / (camera height above the paper) of its distance from the
  camera: next to nothing under the camera, 0.03 mm at 40 mm off-centre for 0.1 mm at Z 150.
- A marker is a dict: id, corners_lb (4, 2), corners_px (4, 2), off_px and off_mm (its centre
  from the principal point in the photo, and from where the principal ray meets the paper),
  cut (a corner within the margin of the photo's edge) and head (where the photo was taken).

Accuracy (tests/test_markers.py): on rendered photos the corners are within 0.02 mm at Z 110 to
150, centred or not. On recorded photos of a sheet printed at true size the 16 mm sides read 15.88
to 16.09 and the sheet fits its layout to 0.06 mm rms; off-centre the camera model sets the error.
"""
from __future__ import absolute_import

import math

from . import cvio
from .closeup_libs import CloseupError, np as _np

DICTIONARY = "DICT_4X4_250"
EDGE_MARGIN = 8.0                       # px: a corner this near the photo's edge may be cut off
# check()'s limits: side (and diagonal) from nominal, fit rms mm, print scale from 1, and how far
# off-centre (mm) a marker is flagged (not refused)
LIMITS = dict(side=0.02, rms=0.3, scale=0.02, off_centre=10.0)
NEEDS = dict(affine=3, similarity=2)    # markers a fit needs


def to_lightburn(model, head, px, h, o, d_bed=0.0, surface=None):
    """LightBurn mm (N, 2) of pixels px (N, 2) on the plane h above the bed, seen from head.
    surface(x, y), B frame: the bed's own height under each point (a sloping bed moves a point
    read from high up by 0.2 mm and more), added to h."""
    np = _np()
    xy = model.to_plane(head, px, h, d_bed)
    if surface is not None:
        for _ in range(3):                       # the height depends on where the point is: settles at once
            xy = model.to_plane(head, px, h + np.asarray(surface(xy[:, 0], xy[:, 1]), float), d_bed)
    return xy - np.asarray(o, float)


def observe(model, head, gray, h, o, d_bed=0.0, dictionary=DICTIONARY, margin=EDGE_MARGIN, surface=None):
    """The markers in one photo taken at head (machine X, Y, Z), as marker dicts."""
    np = _np()
    if gray.shape[0] != model.height or gray.shape[1] != model.width:
        raise CloseupError("the photo is %d x %d, the camera model is for %d x %d"
                           % (gray.shape[1], gray.shape[0], model.width, model.height))
    head = tuple(float(v) for v in head)
    ids, corners = cvio.detect_aruco(gray, dictionary)
    nadir = np.array(model.nadir(head, h, d_bed)) - np.asarray(o, float)
    out = []
    for i, px in zip(ids, corners):
        lb = to_lightburn(model, head, px, h, o, d_bed, surface)
        cut = bool(px.min() < margin or px[:, 0].max() > model.width - 1 - margin
                   or px[:, 1].max() > model.height - 1 - margin)
        out.append(dict(id=int(i), corners_lb=lb, corners_px=px, head=head, cut=cut,
                        off_px=float(np.hypot(*(px.mean(0) - [model.cx, model.cy]))),
                        off_mm=float(np.hypot(*(lb.mean(0) - nadir)))))
    return out


def best(observations):
    """One marker per id, sorted by id: the sighting nearest the photo's centre, a whole one
    before one cut by the edge."""
    kept = {}
    for m in observations:
        rank = (bool(m.get("cut")), m["off_px"])
        if m["id"] not in kept or rank < kept[m["id"]][0]:
            kept[m["id"]] = (rank, m)
    return [kept[i][1] for i in sorted(kept)]


def close_poses(markers, model, limits, z, o, h=0.0, d_bed=0.0):
    """Where the head goes to photograph each marker from height z with the camera's principal
    ray on the marker's centre: [{id, x, y, z, clamped, off_mm, in_view}], to 0.1 mm as the
    touchscreen is sent. limits is ((min x, min y), (max x, max y)) of the head. A pose beyond
    them is clamped (the camera sits beside the beam, so markers near one side of the bed cannot
    be centred): clamped is then True, off_mm says how far the marker is from the photo's centre,
    and in_view whether its centre is in the photo at all."""
    np = _np()
    (minx, miny), (maxx, maxy) = limits
    nx, ny = model.nadir((0.0, 0.0, z), h, d_bed)
    z = round(z + 0.0, 1)
    poses = []
    for m in markers:
        cx, cy = (float(v) for v in np.asarray(m["corners_lb"], float).reshape(-1, 2).mean(0) + np.asarray(o, float))
        want = (cx - nx, cy - ny)
        x, y = _reach(want[0], minx, maxx), _reach(want[1], miny, maxy)
        off = math.hypot(want[0] - x, want[1] - y)
        u, v = model.project((x, y, z), [[cx, cy, h]], d_bed)[0]
        poses.append(dict(id=int(m["id"]), x=x, y=y, z=z, clamped=off > 0.1, off_mm=off,
                          in_view=bool(0 <= u <= model.width - 1 and 0 <= v <= model.height - 1)))
    return poses


def _reach(value, lo, hi):
    """value to 0.1 mm, or the nearest 0.1 mm inside lo..hi. Not a number: refused (min and max
    pass NaN through, and the pose would be reported as reached, not clamped)."""
    if not all(math.isfinite(v) for v in (value, lo, hi)):
        raise CloseupError("a marker's place came out as %s, which is not a position: its corners are not numbers"
                           % (value,))
    return min(max(round(value + 0.0, 1), math.ceil(lo * 10.0 - 1e-6) / 10.0), math.floor(hi * 10.0 + 1e-6) / 10.0)


def fit(src, dst, kind="affine"):
    """Least squares dst = A src + t over points (N, 2): (A, t, residual mm per point).
    "affine" is free; "similarity" is a rotation (or its mirror image), one scale and a shift."""
    np = _np()
    src, dst = np.asarray(src, float), np.asarray(dst, float)
    if kind == "affine":
        rows = np.column_stack([src, np.ones(len(src))])
        sol = np.linalg.lstsq(rows, dst, rcond=None)[0]
        A, t = sol[:2].T, sol[2]
    elif kind == "similarity":
        ms, md = src.mean(0), dst.mean(0)
        u, sig, vt = np.linalg.svd((dst - md).T.dot(src - ms))    # a mirror image is allowed: y may be down
        A = sig.sum() / ((src - ms) ** 2).sum() * u.dot(vt)
        t = md - A.dot(ms)
    else:
        raise CloseupError("unknown fit %r (affine or similarity)" % (kind,))
    return A, t, np.linalg.norm(src.dot(A.T) + t - dst, axis=1)


def decompose(A):
    """A = rotation . [[scale_x, k], [0, scale_y]]: rotation in degrees, the two scales, shear, as
    netcut's register.py does. scale_y is negative when the two frames' Y axes run opposite ways
    (a design drawn y down against LightBurn's y up)."""
    theta = math.atan2(A[1][0], A[0][0])
    c, s = math.cos(theta), math.sin(theta)
    upper_x, upper_y = c * A[0][1] + s * A[1][1], -s * A[0][1] + c * A[1][1]
    return dict(rotation_deg=math.degrees(theta), scale_x=math.hypot(A[0][0], A[1][0]), scale_y=upper_y,
                shear=upper_x / upper_y)


def check(markers, size=16.0, layout=None, fit="affine", limits=None):
    """Whether the markers can be trusted: a report dict with ok, refusals (sentences saying what
    is wrong, with the numbers), flags (worth knowing, not refused), markers (per id: sides,
    diagonals, side_error, off_px, off_mm, cut) and fit.

    size: the markers' printed side in mm, one number or {id: mm}. layout: {id: its four corners
    in design mm, in the same order}; with it the design is fitted to what was seen (fit "affine"
    needs 3 markers, "similarity" 2) and fit holds model, used, A, t (LightBurn = A design + t),
    rms, max, worst, residuals, scale_x, scale_y (negative for a layout drawn y down), rotation_deg,
    shear. Markers the layout does not name are listed in unknown and left out of the fit."""
    np = _np()
    lim = dict(LIMITS)
    lim.update(limits or {})
    if fit not in NEEDS:
        raise CloseupError("unknown fit %r (affine or similarity)" % (fit,))
    ids = [int(m["id"]) for m in markers]
    if len(set(ids)) != len(ids):
        raise CloseupError("a marker id is given twice: keep one sighting of each (best)")
    refusals, flags, rows, seen = [], [], [], {}
    if not markers:
        refusals.append("no marker was found")
    for m in markers:
        i = int(m["id"])
        nominal = size.get(i) if isinstance(size, dict) else size
        if nominal is None or not float(nominal) > 0:
            raise CloseupError("no printed size is given for marker %d" % i)
        nominal = float(nominal)
        c = np.asarray(m["corners_lb"], float)
        if c.shape != (4, 2) or not np.isfinite(c).all():
            raise CloseupError("marker %d needs four corners (x, y)" % i)
        seen[i] = c
        sides = np.linalg.norm(c - np.roll(c, -1, axis=0), axis=1)
        diagonals = np.linalg.norm(c[:2] - c[2:], axis=1)
        errors = np.concatenate([sides / nominal, diagonals / (nominal * math.sqrt(2.0))]) - 1.0
        worst = int(np.argmax(np.abs(errors).round(9)))          # a side before a diagonal as far out
        row = dict(id=i, size=nominal, sides=[float(v) for v in sides], diagonals=[float(v) for v in diagonals],
                   side_error=float(errors[worst]), cut=bool(m.get("cut")),
                   off_px=m.get("off_px"), off_mm=m.get("off_mm"))
        rows.append(row)
        if row["cut"]:
            refusals.append("marker %d is cut by the photo's edge" % i)
        if abs(errors[worst]) > lim["side"]:
            refusals.append("marker %d: a %s is %.2f mm, %+.1f %% from the nominal %.2f mm (limit %.0f %%)"
                            % (i, "side" if worst < 4 else "diagonal", np.concatenate([sides, diagonals])[worst],
                               100.0 * errors[worst], nominal * (1.0 if worst < 4 else math.sqrt(2.0)),
                               100.0 * lim["side"]))
        if row["off_mm"] is not None and row["off_mm"] > lim["off_centre"]:
            flags.append("marker %d was seen %.0f mm off the photo's centre" % (i, row["off_mm"]))
    report = dict(ok=False, refusals=refusals, flags=flags, markers=rows, fit=None, unknown=[])
    if layout is not None:
        design = dict((int(i), np.asarray(c, float)) for i, c in layout.items())
        if any(c.shape != (4, 2) for c in design.values()):
            raise CloseupError("the layout needs four corners (x, y) per marker")
        used = [i for i in sorted(seen) if i in design]
        report["unknown"] = [i for i in sorted(seen) if i not in design]
        if len(used) < NEEDS[fit]:
            refusals.append("%d of the layout's %d markers found: the %s fit needs %d"
                            % (len(used), len(design), fit, NEEDS[fit]))
        else:
            report["fit"] = result = _fit_report(design, seen, used, fit)
            if result["rms"] > lim["rms"]:
                refusals.append("the markers are %.2f mm rms (worst %.2f mm at marker %d) from the layout "
                                "(limit %.2f mm): the sheet is not flat, or a marker is misread"
                                % (result["rms"], result["max"], result["worst"], lim["rms"]))
            if max(abs(result["scale_x"] - 1.0), abs(abs(result["scale_y"]) - 1.0)) > lim["scale"]:
                refusals.append("the print's scale is %.4f across and %.4f along the layout, more than %.0f %% "
                                "from true size" % (result["scale_x"], abs(result["scale_y"]), 100.0 * lim["scale"]))
    report["ok"] = not refusals
    return report


def _fit_report(design, seen, used, kind):
    np = _np()
    A, t, res = fit(np.vstack([design[i] for i in used]), np.vstack([seen[i] for i in used]), kind)
    out = dict(model=kind, used=used, A=A.tolist(), t=t.tolist(), rms=float(np.sqrt((res ** 2).mean())),
               max=float(res.max()), worst=used[int(np.argmax(res)) // 4],
               residuals=dict((i, float(res[4 * n:4 * n + 4].max())) for n, i in enumerate(used)))
    out.update(decompose(A.tolist()))
    return out


def netcut_json(markers):
    """{"markers": [{"id": 3, "corners": [[x, y] * 4]}]} in LightBurn mm: what netcut's
    register.py --markers reads."""
    return dict(markers=[dict(id=int(m["id"]), corners=[[round(float(x), 4), round(float(y), 4)]
                                                        for x, y in m["corners_lb"]])
                         for m in markers])
