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

A board may be several sheets laid side by side (BOARD_SPLIT: two of Letter card, which lies flat
but is too small for one board). They are placed by hand, so nothing is measured from one sheet to
another: each has its own place, turn, printed scale and shear in the fit, and the camera comes
out the same wherever the second sheet lies. What they share is what is not theirs: the camera
and the head's moves. The bed is the first sheet's: its plane is the fitted bed, and each later
sheet has its own plane over that (stiff card with something under it, or an edge up), free and
reported, so a sheet that is not down does not bend the bed or the camera.

Stage B uses crosses the beam burned at known LightBurn positions. Their B-frame position is
LB + o_burn, the bridge offset in force when they were burned. It fits t, the camera centre
relative to the head in the beam frame.

The solver is a small Levenberg-Marquardt with a numeric Jacobian, Huber reweighting and priors.
"""
from __future__ import absolute_import

import copy
import math

from .closeup_libs import CloseupError, np as _np

# 13 x 18 squares of 15 mm (195 x 270 mm) fits A4 inside printer margins.
BOARD = dict(squares=(13, 18), square=15.0, marker=11.0, dictionary="DICT_4X4_250", page=(210.0, 297.0),
             lowest_z=40.0)
# 13 x 17 squares of 20 mm (260 x 340 mm) on Tabloid / A3: it fills the bed, so photos from the
# top of the Z travel still see it edge to edge. The camera cannot find it below about Z80.
BOARD_LARGE = dict(squares=(13, 17), square=20.0, marker=15.0, dictionary="DICT_4X4_250", page=(279.4, 431.8),
                   lowest_z=80.0)
# Letter card lies flat, but one page is too small: two sheets, 13 x 10 and 13 x 6 squares of 20 mm
# (260 x 200 and 260 x 120 mm; the second page cut to 144.1 mm, so the pair is 360 mm long). Their
# marker ids do not overlap (0..64 and 120..158), so a photo of both is read sheet by sheet.
BOARD_SPLIT = dict(sheets=(
    dict(squares=(13, 10), square=20.0, marker=15.0, dictionary="DICT_4X4_250", first_id=0, page=(279.4, 215.9)),
    dict(squares=(13, 6), square=20.0, marker=15.0, dictionary="DICT_4X4_250", first_id=120, page=(279.4, 144.1))),
    lowest_z=80.0)
BOARDS = dict(a4=BOARD, large=BOARD_LARGE, split=BOARD_SPLIT)
STAGE_A = ("f", "aspect", "cx", "cy", "k1", "k2", "r0", "r1", "r2", "e", "bx", "by", "psi", "s")
STEPS_A = (1e-3, 1e-7, 1e-3, 1e-3, 1e-6, 1e-6, 1e-7, 1e-7, 1e-7, 1e-4, 1e-4, 1e-4, 1e-7, 1e-7)
# with the head's moves as the ruler: the board's y / x scale and shear, the machine's skew, the bed's tilt
RULER_A = ("ry", "shear", "skew", "tilt_x", "tilt_y")
STEPS_RULER = (1e-7, 1e-7, 1e-7, 1e-7, 1e-7)
# every sheet after the first, after those 19: its own place, turn, scale, y / x scale and shear,
# and its own plane over the bed's (how far its middle stands up, its slope along X and Y)
SHEET_A = ("bx", "by", "psi", "s", "ry", "shear")
SHEET_PLANE = ("up", "tilt_x", "tilt_y")
STEPS_SHEET = (1e-4, 1e-4, 1e-7, 1e-7, 1e-7, 1e-7, 1e-4, 1e-7, 1e-7)
SHEET_MIN = 6              # training photos that must show a sheet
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
STEP_WARN = 0.2            # mm one sheet stands above another, middle or edge: it is not down on the bed
GOOD_MM = 0.3              # held-back photos, and the crosses: within this a calibration is good (README, and the tab)
# A burned marker's side as the camera reads it against the side as burned: a burned edge lies about
# half a beam width outside the stroke (the side reads 0.1 to 0.2 mm large) and a fill's outermost
# lines may sit a line interval inside the drawn edge. Past this the camera's scale is in doubt
# (0.5 mm on a 16 mm marker is 3 %: the work 1.5 mm higher or lower than stated, seen from Z50).
MARKER_SIDE_WARN = 0.5


def board_spec(name=None):
    """The board called name ("a4", "large", "split"), or a spec passed straight through; None:
    the A4 one. A spec is one sheet (squares, square, marker, dictionary, page, lowest_z; first_id
    when its marker ids do not start at 0) or dict(sheets=(sheet, ...), lowest_z)."""
    if name is None:
        return BOARD
    if isinstance(name, dict):
        return name
    if name not in BOARDS:
        raise CloseupError("unknown board %r (%s)" % (name, " or ".join(sorted(BOARDS))))
    return BOARDS[name]


def solve_defaults(name):
    """What a solve of the board called name does unless it is asked otherwise: refine (every
    printed corner placed from the photos: the large board's thin sheet ripples, and the two
    sheets are measured the same way; the A4 board is taken as printed), heights (the corners'
    heights fitted too, with refine: not for the two sheets, whose card lies flat and whose
    own planes are fitted anyway) and ruler (the head's moves measure the print)."""
    return dict(refine=name != "a4", heights=name != "split", ruler=True)


def sheets_of(board):
    """The board's sheets: its own, or the one sheet it is."""
    return list(board.get("sheets") or (board,))


def sheet_name(k):
    return "ABCDEFGH"[k]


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
    """Every inner corner in its own sheet's mm, sheet after sheet: the board's corners numbered through."""
    return _np().vstack([board_corners(s["squares"], s["square"])[1] for s in sheets_of(board)])


def _sheet_of(board):
    """Which sheet each of those corners is on."""
    np = _np()
    return np.concatenate([np.full(len(_bxy(s)), k) for k, s in enumerate(sheets_of(board))])


def _through(obs, board):
    """obs with the corners numbered through the board's sheets. A photo of a board of several
    sheets says which sheet each corner is on ("sheet", beside "ids": the corner's number on that
    sheet); one sheet needs neither, and is passed as it is."""
    np = _np()
    if len(sheets_of(board)) == 1:
        return obs
    first = np.cumsum([0] + [len(_bxy(s)) for s in sheets_of(board)])
    return [dict(o, ids=[int(first[k] + i) for k, i in zip(o.get("sheet") or [0] * len(o["ids"]), o["ids"])])
            for o in obs]


def _flat(board, pose):
    """Where the fitted board's corners lie on the bed, each sheet by its own pose."""
    np = _np()
    return np.vstack([board_to_world(_bxy(s), p) for s, p in zip(sheets_of(board), pose.get("sheets") or [pose])])


def board_middle(board, pose):
    """The middle of the board's corners on the bed."""
    return _flat(board_spec(board), pose).mean(0)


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
    rest on the fitted board. ids are numbered through the board's sheets."""
    out = _flat(board_spec(board), pose)[list(ids)]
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
    """The board's pose from the highest photo, read through a nominal camera; of several
    sheets, each from the highest photo that shows it (the pose is then the first sheet's, with
    "sheets": every sheet's)."""
    np = _np()
    board = board_spec(board)
    obs = _through(obs, board)
    bxy, of = _bxy(board), _sheet_of(board)
    poses = []
    for k in range(len(sheets_of(board))):
        mine = [(o, [n for n, i in enumerate(o["ids"]) if of[i] == k]) for o in obs]
        best, pick = max(mine, key=lambda m: (len(m[1]) >= 3, m[0]["head"][2], len(m[1])))
        if len(pick) < 3:
            raise CloseupError("no photo found sheet %s of the board" % sheet_name(k))
        plane = model.to_plane(best["head"], np.asarray(best["px"], float)[pick], paper_h)
        poses.append(fit_similarity(bxy[np.asarray(best["ids"])[pick]], plane))
    return poses[0] if len(poses) == 1 else dict(poses[0], sheets=poses)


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
        text = ("the board looks about %.1f mm thick to the camera (going by the calibration in use), but you "
                "entered %g mm" % (apparent, stated))
    elif warn:
        text = ("the camera looks %.1f mm further from the board than the calibration in use says it is, with the "
                "board entered as %g mm thick" % (-difference, stated))
    return dict(apparent=round(apparent, 2), stated=stated, difference=round(difference, 2),
                against=float(was) if was is not None else 0.0, warn=bool(warn), refuse=bool(refuse), text=text)


# -- what the tab says about a candidate -----------------------------------------------------
def _row(label, value, tone=""):
    return dict(label=label, value=value, tone=tone,
                status=dict(good="Good", check="Check", redo="Redo", todo="To do").get(tone, ""))


def summary(board, cross=None, z_range=None):
    """A candidate calibration in plain words, from the reports the plugin keeps of its two steps
    (board: solve_board's, with the thickness check the plugin adds; cross: solve_tie's, None
    until the crosses are done). z_range: the head heights the candidate was fitted over.
    Returns dict(tone, verdict, rows, notes): rows are dict(label, value, tone, status), tone
    "good", "check", "redo" or "todo", and every row has its word (Good, Check, Redo, To do): a
    row that only reports something measured and allowed for is "good", so no verdict cell is
    left empty beside the others. notes are the solve's own warnings.

    Every judgement here is one of this module's limits (GOOD_MM for the held-back photos and
    the crosses, TILT_WARN, FLAT_WARN, the thickness limits) and the heights the photos were
    taken from: it promises no accuracy beyond what those say."""
    board = board or {}
    rows, held = [], board.get("holdout_rms_mm")
    again = bool(cross) and cross.get("tied_to") == "in_use"
    if again:
        # the calibration in use, tied to the beam again: its lens was not solved here
        fit = "good"
        rows.append(_row("Lens", "the calibration in use, kept as it is: only where the camera sits from the laser "
                         "beam was fitted again", fit))
    elif held is None:
        fit = "check"
        rows.append(_row("Camera fit", "not checked: no photo was held back to test it", fit))
    else:
        fit = "good" if held <= GOOD_MM else "redo"
        text = "held-back photos within %.2f mm" % held
        by = [r for r in board.get("heights") or [] if r.get("holdout_rms_mm") is not None]
        if len(by) > 1:
            text += " (%.2f mm with the head at Z%.0f, %.2f mm at Z%.0f)" % (
                by[0]["holdout_rms_mm"], by[0]["z"], by[-1]["holdout_rms_mm"], by[-1]["z"])
        rows.append(_row("Camera fit", text + "; good is %.1f mm or less" % GOOD_MM, fit))
    if board.get("mode") == "ruler":
        parts = board.get("sheets") or [board]
        sizes = ["%s%.1f x %.1f mm (nominal %.0f x %.0f)"
                 % ("sheet %s " % p["name"] if len(parts) > 1 else "", p["size_x_mm"], p["size_y_mm"],
                    p["size_x_mm"] / p["scale_x"], p["size_y_mm"] / p["scale_y"]) for p in parts]
        rows.append(_row("Your print", "measured %s: allowed for" % ", ".join(sizes), "good"))
    elif board:
        rows.append(_row("Your print", "taken as printed at true size (not measured)", "check"))
    if board.get("tilt_x_per_100") is not None:
        tilt = (board["tilt_x_per_100"], board["tilt_y_per_100"])
        steep = max(abs(tilt[0]), abs(tilt[1])) > TILT_WARN * 100.0
        rows.append(_row("Bed slope", "%+.2f mm per 100 mm along X, %+.2f along Y%s"
                         % (tilt[0], tilt[1], ": steep, is the board lying flat?" if steep else ": allowed for"),
                         "check" if steep else "good"))
    flat = board.get("flatness")
    if flat:
        uneven = flat["rms_mm"] > FLAT_WARN
        rows.append(_row("Board flatness", "its corners are %.2f mm from flat on average, %.1f mm from lowest to highest: "
                         "allowed for%s" % (flat["rms_mm"], flat["peak_to_peak_mm"],
                                            ", but that is a lot: is the board taped down flat?" if uneven else ""),
                         "check" if uneven else "good"))
    refused = bool(board.get("thickness_refused"))
    if board.get("apparent_thickness") is not None:
        off = abs(board.get("thickness_difference") or 0.0) > THICKNESS_WARN
        rows.append(_row("Board thickness", "looks %.1f mm to the camera; you entered %g mm"
                         % (board["apparent_thickness"], board["thickness_stated"]),
                         "redo" if refused else ("check" if off else "good")))
    if cross is None:
        tie = "todo"
        rows.append(_row("Camera to laser", "not lined up yet: burn the markers (or crosses), photograph them and press "
                         "Line the camera up with the laser", tie))
    else:
        tie = "good" if cross["rms_mm"] <= GOOD_MM else "redo"
        marks = "marker" if cross.get("targets") == "markers" else "cross"
        text = "the burned %s are within %.2f mm of where the camera expects them" % (
            "markers' corners" if marks == "marker" else "crosses", cross["rms_mm"])
        if cross.get("loo_max_mm") is not None:
            text += " (%.2f mm at worst with each %s left out in turn)" % (cross["loo_max_mm"], marks)
        rows.append(_row("Camera to laser", text + "; good is %.1f mm or less" % GOOD_MM, tie))
        aim = cross.get("direction") or {}
        levels = aim.get("by_height") or []
        if cross.get("moved"):
            text = "%+.2f mm along X, %+.2f mm along Y from where the calibration in use has it" % tuple(cross["moved"])
            if aim.get("fitted") and again and levels:
                # t is where the lens is; with a new direction what a close-up reads moves by much less
                low = levels[0]
                text += ("; with the camera's new direction, what is straight under it from Z%.0f reads %+.2f and %+.2f mm "
                         "from where it did" % (low["z"], low["after"][0] - low["before"][0], low["after"][1] - low["before"][1]))
            rows.append(_row("Camera's place", text, "good"))
        if aim.get("fitted"):
            left = max(math.hypot(*r["after"]) for r in levels)
            far = math.hypot(*aim["lean_mrad"]) > TIE_LEAN_WARN * 1e3 or left > GOOD_MM
            rows.append(_row("Camera's direction", "changed by %+.1f mrad along X and %+.1f along Y (give or take %.1f; "
                             "1 mrad is 0.1 mm for each 100 mm of height). Before, what is straight under the camera read "
                             "up to %.2f mm out (from Z%.0f); now within %.2f mm from every height photographed (Z%.0f to "
                             "Z%.0f)%s" % (aim["lean_mrad"][0], aim["lean_mrad"][1], max(aim["lean_sd_mrad"]),
                                           aim["off_before_mm"], aim["off_before_z"], left, levels[0]["z"], levels[-1]["z"],
                                           ": see the notes" if far else ""), "check" if far else "good"))
        elif aim:
            rows.append(_row("Camera's direction", "not checked, kept as the calibration has it: %s. What is read from high "
                             "photos (finding the paper, the marker search's first look) rests on it%s"
                             % (aim.get("why") or "it was not fitted",
                                "" if marks == "marker" else "; burned markers are photographed from more heights and "
                                "check it"), "check"))
        lifts = cross.get("lifts") or []
        fitted = [r for r in lifts if r.get("lift_from") == "fitted"]
        if fitted:
            ups = [r["lift_mm"] for r in fitted]
            odd = min(ups) < TIE_LIFT_WARN[0] or max(ups) > TIE_LIFT_WARN[1]
            rows.append(_row("Material height", "the %s lie %.1f to %.1f mm above the bed (each told to about %.1f mm "
                             "from how it moves between the photos): allowed for%s" % (
                                 "markers" if marks == "marker" else "crosses", min(ups), max(ups),
                                 max(r.get("lift_sd_mm") or 0.0 for r in fitted),
                                 "" if not odd else ", but that is not what flat material on the bed gives: see the notes"),
                             "check" if odd else "good"))
        flat = [r for r in lifts if r.get("lift_from") == "centred"]
        if flat and cross.get("heights") != "bed":
            rows.append(_row("Centred photos only", "%s: taken as lying on the bed, where a centred photo is not moved "
                             "by a wrong height" % ("every %s" % marks if not fitted else "%d of the %s" % (
                                 len(flat), "markers" if marks == "marker" else "crosses")), "good"))
        sized = [m for m in cross.get("markers") or [] if m.get("side_burned")]
        if sized:
            # the camera's scale, checked on something the laser drew: the offset does not enter it
            off = [m["side_seen"] - m["side_burned"] for m in sized]
            worst = max(off, key=abs)
            wide = abs(worst) > MARKER_SIDE_WARN
            rows.append(_row("Marker size", "burned %.1f mm across, the camera reads %.2f mm on average (%+.2f mm at worst)%s"
                             % (sum(m["side_burned"] for m in sized) / len(sized),
                                sum(m["side_seen"] for m in sized) / len(sized), worst,
                                ": more than a burned edge's width explains; is the material's thickness set right?"
                                if wide else "; a burned edge reads a little wide"),
                             "check" if wide else "good"))
    covers = "with the head from Z%.0f to Z%.0f" % tuple(z_range) if z_range else "at the heights photographed"
    if refused:
        tone, verdict = "redo", ("Not usable as it is: the board's thickness does not match what you entered. Correct "
                                 "it and press Solve the lens again.")
    elif fit == "redo":
        tone, verdict = "redo", ("The camera fit is %.2f mm and good is %.1f mm or less: check the board lies flat and is "
                                 "well lit, then photograph it again." % (held, GOOD_MM))
    elif tie == "todo":
        tone, verdict = "todo", "The lens is solved. Next: the markers or crosses (step 3)."
    elif tie == "redo":
        tone, verdict = "redo", ("The %s are %.2f mm from where the camera expects them and good is %.1f mm or less: "
                                 "burn fresh ones and photograph them before anything moves."
                                 % ("markers' corners" if marks == "marker" else "crosses", cross["rms_mm"], GOOD_MM))
    elif fit == "check":
        tone, verdict = "check", ("Lined up with the laser, but the camera fit could not be checked: photograph the "
                                  "board again for a calibration you can rely on.")
    elif again:
        tone, verdict = "good", ("The calibration in use, lined up with the laser again: good enough for close-ups and "
                                 "marker photos %s. Press Use this calibration to start using it." % covers)
    else:
        tone, verdict = "good", ("Good enough for close-ups and marker photos %s. Press Use this calibration to "
                                 "start using it." % covers)
    notes = [w[:1].upper() + w[1:] + ("" if w.endswith((".", "?")) else ".")
             for w in list(board.get("warnings") or []) + list((cross or {}).get("notes") or [])]
    return dict(tone=tone, verdict=verdict, rows=rows, notes=notes)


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


def _pose_a(x, k=0):
    i = 10 if k == 0 else 10 + 9 * k                         # sheet k's nine start there
    return dict(zip(SHEET_A, (float(v) for v in x[i:i + 6])))


def _world(bxy, x, sheet):
    """Board mm to the bed, each row by the pose of the sheet it is on."""
    out = board_to_world(bxy, _pose_a(x))
    for k in range(1, (len(x) - 19) // 9 + 1):
        out[sheet == k] = board_to_world(bxy[sheet == k], _pose_a(x, k))
    return out


def _stack(obs, board=None):
    np = _np()
    board = board_spec(board)
    bxy = _bxy(board)
    heads, pts, px, which, ids = [], [], [], [], []
    for n, o in enumerate(obs):
        k = len(o["ids"])
        heads.append(np.tile(np.asarray(o["head"], float), (k, 1)))
        pts.append(bxy[o["ids"]])
        px.append(np.asarray(o["px"], float).reshape(-1, 2))
        which.append(np.full(k, n))
        ids.append(np.asarray(o["ids"], int))
    ids = np.concatenate(ids)
    return np.vstack(heads), np.vstack(pts), np.vstack(px), np.concatenate(which), ids, _sheet_of(board)[ids]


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
    parameters): left free, the corners and the camera drift off together, further every round.
    Sheet by sheet: each sheet's pose is its own."""
    np = _np()
    heads, bxy, px, which, ids, sheet = tables
    seen_by = dict((int(i), np.where(ids == i)[0]) for i in np.unique(ids))
    seen_by = dict((i, k) for i, k in seen_by.items() if len(set(which[k])) >= REFINE_MIN)
    first = np.array([k[0] for k in seen_by.values()], int)
    off = np.zeros_like(px)                                  # per sighting: its corner's departure, bed mm
    x = x.copy()
    out = None

    def place():
        model = _model_a(x, model0)
        ideal = _world(bxy, x, sheet)
        table = ideal + off
        back = np.empty_like(table)
        for n, o in enumerate(train):
            k = which == n
            back[k] = model.to_plane(o["head"], px[k], height(x, table[k], sheet[k]))
        for k in seen_by.values():
            off[k] = np.median(back[k], axis=0) - ideal[k[0]]
        for s in np.unique(sheet[first]):
            mine = first[sheet[first] == s]
            rows = np.column_stack([ideal[mine], np.ones(len(mine))])
            whole = np.linalg.lstsq(rows, off[mine], rcond=None)[0]
            for k in seen_by.values():
                if sheet[k[0]] == s:
                    off[k] -= np.append(ideal[k[0]], 1.0).dot(whole)

    def resid(v):
        y = x.copy()
        y[free] = v
        table = _world(bxy, y, sheet) + off
        return (_model_a(y, model0).project_many(heads, np.column_stack([table, height(y, table, sheet)])) -
                px).ravel()

    for _ in range(REFINE_ROUNDS):
        place()
        out = lm(resid, x[free], steps[free], priors=priors, huber=HUBER_PX, max_iter=40)
        x[free] = out["x"]
    table = _world(bxy, x, sheet) + off
    refined = dict((str(i), [float(v) for v in table[k[0]]]) for i, k in seen_by.items())
    return x, refined, out


def parallax(tables, x, min_views=REFINE_MIN):
    """How far apart the directions are from which the photos see a corner: the rms spread of
    (corner - camera) / camera height, the median over the corners seen by min_views photos. A
    corner's height shows only as a shift with that direction, so no spread, no height."""
    np = _np()
    heads, bxy, _, which, ids, sheet = tables
    flat = _world(bxy, x, sheet)
    tan = (flat - heads[:, :2]) / (heads[:, 2] + x[9])[:, None]
    spread = [float(np.sqrt(tan[ids == i].var(0).sum())) for i in np.unique(ids)
              if len(set(which[ids == i])) >= min_views]
    return float(np.median(spread)) if spread else 0.0


def _refine_heights(x, free, steps, train, tables, model0, height, priors, board, stand):
    """A board that does not lie flat: the camera, the board and every corner's own place and
    height in one fit (the Jacobian is numeric, but a corner only moves its own sightings, so
    three shifts of all the corners at once give all their columns).

    What is not the corners' to take, held at zero over them (stiff rows in the fit):
    - a shift, turn, scale or shear of their places: those are the board's pose;
    - their mean height: the same as the camera's height e (or the board's thickness);
    - a slope of their heights across the board: the same as the bed's tilt.
    Of several sheets all this is held sheet by sheet: each has its own pose, and a later
    sheet's mean height and slope are its own plane's (stand(), over the first sheet's, which is
    the bed's). The low corners are then the lowest of all the sheets, planes and all.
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
    heads, bxy, px, which, ids, sheet = tables
    nominal, of, sheets = _bxy(board), _sheet_of(board), sheets_of(board)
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
        table = _world(bxy, y, sheet)
        table[ok] += p[ng:ng + 2 * n].reshape(n, 2)[ii]
        h = height(y, table, sheet)
        h[ok] += p[ch][ii]
        return (_model_a(y, model0).project_many(heads, np.column_stack([table, h])) - px).ravel()

    rows = []
    first = 0
    for k, spec in enumerate(sheets):
        mine = of[seen] == k
        where = np.column_stack([np.ones(n), (nominal[seen] - nominal[seen][mine].mean(0)) / 100.0]) * mine[:, None]
        for a in where.T:                                    # the gauge
            for start in (cd, cd + 1, ch):
                row = np.zeros(count)
                row[start] = a * 1e4
                rows.append(row)
        nx, ny = spec["squares"][0] - 1, spec["squares"][1] - 1
        grid = -np.ones((ny, nx), int)
        grid[(seen[mine] - first) // nx, (seen[mine] - first) % nx] = np.arange(n)[mine]
        first += nx * ny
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
    cov = np.linalg.pinv(a) * (c0 / max(len(residual) - count + 9 * len(sheets), 1))
    x = x.copy()
    x[free] = p[:ng]
    table = _world(nominal[seen], x, of[seen]) + p[ng:ng + 2 * n].reshape(n, 2)
    places = dict((str(i), [float(v) for v in table[k]]) for k, i in enumerate(seen))
    up = p[ch] + stand(x, table, of[seen])
    low = float(np.percentile(up, HEIGHT_LOW))
    x[9] -= low                                              # e, from the bed the troughs rest on
    high = dict((str(i), float(up[k] - low)) for k, i in enumerate(seen))
    sd = dict((str(i), float(np.sqrt(abs(cov[ch[k], ch[k]])))) for k, i in enumerate(seen))
    return x, places, high, sd, dict(residual=residual, cov=cov[:ng, :ng], iterations=it)


def _flatness(high, sd, board, first=0):
    """What the corners' heights say about how the board lies, for the report. Heights are from
    the sheet's low corners up (lift_mm: their mean, how far the sheet's plane stands off the
    bed); rms_mm is about that mean. The grid is the board's inner corners as printed, row 0 at
    the page's top (None: a corner not measured).
    Of several sheets: the same over all their corners (the low corners are the lowest of them
    all), and under "sheets" each sheet's own."""
    np = _np()
    if len(sheets_of(board)) > 1:
        parts = []
        for spec in sheets_of(board):
            parts.append(_flatness(high, sd, spec, first))
            first += len(_bxy(spec))
        h = np.array(list(high.values()))
        return dict(corners=len(h), rms_mm=float(h.std()), peak_to_peak_mm=float(np.ptp(h)), lift_mm=float(h.mean()),
                    sd_mm=float(np.median(list(sd.values()))), sheets=parts)
    nx, ny = board["squares"][0] - 1, board["squares"][1] - 1
    ids = sorted(int(i) - first for i in high if first <= int(i) < first + nx * ny)
    h = np.array([high[str(i + first)] for i in ids])
    s = np.array([sd[str(i + first)] for i in ids])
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
    mix of heights; of a board of several sheets also sheet: [...], the sheet each corner is on
    (ids are then the corners' numbers on their own sheets). A photo may show one sheet, all, or
    parts. board: its name or spec (None: the A4 one). paper_h: the printed surface's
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
    Several sheets: one camera and one ruler for all; each sheet's own pose, printed scale and
    shear (and, with refine, corners). The fitted bed is the first sheet's plane; each later
    sheet has its own plane over it (ruler fits), and the camera's height is measured from the
    lowest sheet. The pose is the first sheet's with "sheets": every sheet's, and "refined" and
    "heights" numbered through the sheets ("heights" always: at least the sheets' planes). The
    report's "sheets" has each one's size, corners and flatness, and where each later one was
    found from the first: offset_mm (along sheet A's x, down its page), turn_deg, and step_mm,
    slope_per_100 (X, Y) and step_max_mm of its plane over the bed's.
    Returns (model, board pose, report)."""
    np = _np()
    board = board_spec(board)
    sheets = sheets_of(board)
    paper_h = float(paper_h)
    raw, obs = obs, _through(obs, board)
    train = [o for o in obs if not o.get("holdout")]
    held = [o for o in obs if o.get("holdout")]
    if len(train) < 6:
        raise CloseupError("only %d calibration photos found the board: need at least 6" % len(train))
    rule = ruler(train)
    if ruler_fit and not rule["ok"]:
        raise CloseupError("the head moved only %.0f mm sideways across the photos: it needs %.0f mm both ways "
                           "to measure the board" % (min(rule["span_mm"]), RULER_MM))
    by_ruler = rule["ok"] if ruler_fit is None else bool(ruler_fit)
    tables = _stack(train, board)
    heads, bxy, px, which, ids, sheet = tables
    for k in range(len(sheets)) if len(sheets) > 1 else ():
        shown = len(set(which[sheet == k]))
        if shown < SHEET_MIN:
            raise CloseupError("only %d calibration photos found sheet %s of the board: need at least %d"
                               % (shown, sheet_name(k), SHEET_MIN))
    pose0 = dict(board0 or init_board(raw, model0, board, paper_h))
    poses0 = pose0.get("sheets") or [pose0]
    at = _flat(board, pose0).mean(0)                         # the tilt turns about the board's middle

    def posed(x):
        each = [_pose_a(x, k) for k in range(len(sheets))]
        return each[0] if len(each) == 1 else dict(each[0], sheets=each)

    more = range(1, len(sheets))
    mids = [board_to_world(_bxy(spec), own).mean(0) for spec, own in zip(sheets, poses0)]

    def stand(x, flat, sheet):                               # a later sheet's own plane, over the bed's
        h = np.zeros(len(flat))
        for k in more:
            m, i = sheet == k, 16 + 9 * k
            h[m] = x[i] + x[i + 1] * (flat[m, 0] - mids[k][0]) + x[i + 2] * (flat[m, 1] - mids[k][1])
        return h

    def height(x, flat, sheet):
        h = paper_h + x[17] * (flat[:, 0] - at[0]) + x[18] * (flat[:, 1] - at[1]) + stand(x, flat, sheet)
        return h + _heights(surface, flat, t_hint) if surface is not None else h

    def resid(v):
        y = x0.copy()
        y[free] = v
        flat = _world(bxy, y, sheet)
        return (_model_a(y, model0).project_many(heads, np.column_stack([flat, height(y, flat, sheet)])) -
                px).ravel()

    names = STAGE_A + RULER_A + tuple("%s_%s" % (name, sheet_name(k).lower()) for k in more
                                      for name in SHEET_A + SHEET_PLANE)
    steps = np.array(STEPS_A + STEPS_RULER + STEPS_SHEET * len(more))
    x0 = np.array([model0.f, model0.aspect, model0.cx, model0.cy, model0.k1, model0.k2] + list(model0.rvec) +
                  [model0.e, pose0["bx"], pose0["by"], pose0["psi"], pose0["s"], pose0.get("ry", 1.0),
                   pose0.get("shear", 0.0), model0.skew, 0.0, 0.0] +
                  [poses0[k].get(name, 1.0 if name == "ry" else 0.0) for k in more
                   for name in SHEET_A + SHEET_PLANE], float)
    free = list(range(14))
    if by_ruler:
        free += [14, 15, 16] + ([17, 18] if surface is None else [])
    for k in more:
        free += range(10 + 9 * k, (19 if by_ruler else 14) + 9 * k)
    priors = [(6, 0.0, TILT_PRIOR), (7, 0.0, TILT_PRIOR)]
    out = lm(resid, x0[free], steps[free], priors=priors, huber=HUBER_PX, max_iter=300)
    x = x0.copy()
    x[free] = out["x"]
    pose = posed(x)
    residual = out["residual"]
    corners = flatness = None
    spread = parallax(tables, x) if refine and by_ruler else None
    if refine and by_ruler:
        if heights and spread >= PARALLAX_MIN:
            x, refined, high, high_sd, out = _refine_heights(x, free, steps, train, tables, model0, height, priors,
                                                             board, stand)
            flatness = dict(_flatness(high, high_sd, board), parallax=spread)
        else:
            x, refined, out = _refine(x, free, steps, train, tables, model0, height, priors)
        pose, residual = posed(x), out["residual"]
        if flatness:
            pose["heights"] = high
        ideal = _flat(board, pose)[[int(i) for i in refined]]
        off = np.linalg.norm(np.array(list(refined.values())) - ideal, axis=1)
        pose["refined"] = refined
        corners = dict(refined=len(refined), rms_mm=float(np.sqrt((off ** 2).mean())), max_mm=float(off.max()))
    of = _sheet_of(board)
    up = stand(x, board_world(range(len(of)), pose, board), of)
    if by_ruler and not flatness and len(sheets) > 1:
        # the sheets' planes are their corners' heights, from the lowest sheet up: that one is down on the bed
        low = min([0.0] + [float(x[16 + 9 * k]) for k in more])
        x[9] -= low
        pose["heights"] = dict((str(i), float(v - low)) for i, v in enumerate(up))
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
    parts = []
    level = flatness.pop("sheets") if len(sheets) > 1 and flatness else None
    for k, (spec, own) in enumerate(zip(sheets, pose.get("sheets") or [pose])):
        scale = (own["s"], own["s"] * float(np.hypot(own["ry"], own["shear"])))
        part = dict(name=sheet_name(k), squares=list(spec["squares"]), photos=len(set(which[sheet == k])),
                    corners=len(set(ids[sheet == k])), scale_x=float(scale[0]), scale_y=float(scale[1]),
                    size_x_mm=float(spec["squares"][0] * spec["square"] * scale[0]),
                    size_y_mm=float(spec["squares"][1] * spec["square"] * scale[1]), shear=own["shear"],
                    flatness=level[k] if level else None)
        if k:
            # where it was laid, as found: its top-left corner from sheet A's, along A's x and down A's page
            first = parts[0]["pose"]
            c, sn = np.cos(first["psi"]), np.sin(first["psi"])
            dx, dy = own["bx"] - first["bx"], own["by"] - first["by"]
            part.update(offset_mm=[float(c * dx + sn * dy), float(sn * dx - c * dy)],
                        turn_deg=float(np.degrees(own["psi"] - first["psi"])))
            if by_ruler:                                     # its own plane over the bed's (sheet A's)
                i = 16 + 9 * k
                part.update(step_mm=float(x[i]), slope_per_100=[float(x[i + 1]) * 100.0, float(x[i + 2]) * 100.0],
                            step_max_mm=float(up[of == k][np.abs(up[of == k]).argmax()]))
        parts.append(dict(part, pose=own))
    scale = (parts[0]["scale_x"], parts[0]["scale_y"])
    size = (parts[0]["size_x_mm"], parts[0]["size_y_mm"])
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
        for part in parts:
            for axis, value in zip("xy", (part["scale_x"], part["scale_y"])):
                if abs(value - 1.0) > SCALE_WARN:
                    warnings.append("%s is printed %.2f %% %s along its %s (taken into account)"
                                    % ("sheet %s" % part["name"] if len(parts) > 1 else "the board",
                                       abs(value - 1.0) * 100.0, "long" if value > 1 else "short", axis))
        if bed is not None and max(abs(tilt[0]), abs(tilt[1])) > TILT_WARN:
            warnings.append("the bed under the board slopes %.2f / %.2f mm per 100 mm in X / Y, more than %.1f: "
                            "is the board lying flat?" % (tilt[0] * 100, tilt[1] * 100, TILT_WARN * 100))
    for part in parts[1:]:
        far = part.get("step_max_mm") or 0.0
        if abs(far) > STEP_WARN:
            warnings.append("sheet %s is not down on the same bed as sheet A: it stands up to %.2f mm %s it (%+.2f mm "
                            "at its middle, sloping %+.2f / %+.2f mm per 100 mm in X / Y). That is taken into account, "
                            "but is there something under a sheet, or an edge up?"
                            % ((part["name"], abs(far), "above" if far > 0 else "below", part["step_mm"]) +
                               tuple(part["slope_per_100"])))
    for part in parts if level else ():
        if part["flatness"]["rms_mm"] > FLAT_WARN:
            warnings.append("sheet %s does not lie flat: its corners stand up to %.1f mm apart in height (%.2f mm "
                            "rms about their mean). That is taken into account, but pressing or taping it down gives "
                            "a better calibration"
                            % (part["name"], part["flatness"]["peak_to_peak_mm"], part["flatness"]["rms_mm"]))
    if not level and flatness and flatness["rms_mm"] > FLAT_WARN:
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
        sheets=[dict((k, v) for k, v in part.items() if k != "pose") for part in parts] if len(parts) > 1 else None,
        sd=sd, corr=corr, warnings=warnings, board=pose)
    model.residuals = dict(stage_a=dict((k, report[k]) for k in (
        "photos", "holdout_photos", "fit_rms_px", "holdout_rms_mm", "holdout_max_mm", "mode", "paper_h",
        "scale_x", "scale_y", "tilt_x_per_100", "tilt_y_per_100")))
    return model, pose, report


TIE_HEIGHTS = ("free", "centred", "bed")
TIE_BASELINE = 5.0            # mm the camera must have moved sideways between a target's photos for its height to be fitted
TIE_CENTRED = 5.0             # mm: a photo taken from within this of straight above its target is "centred"
TIE_LIFT_WARN = (-0.5, 5.0)   # a fitted height outside this, mm above the bed, is said in the report's notes
TIE_DIRECTIONS = ("auto", "keep")
# Which way the camera looks is fitted only when the centred photos span this much height. A lean
# of L moves what is straight under the camera by L x the camera's height, and t moves it the same
# at every height, so the two are told apart only by photos from different heights. On the photos
# of 2026-12-22 (four markers, each centred from six heights) the lean came out to 0.4 mrad over
# all 225 mm, 0.55 over 150 mm and 0.8 over 100 mm (0.2 mm at Z275), the three within 0.4 mrad of
# each other along X; the uncertainty goes as 1 / span, so Z50 and Z60 alone (10 mm) would give it
# to 8 mrad, 2 mm at Z275: far worse than leaving it alone.
TIE_LEAN_SPAN = 100.0
TIE_LEAN_SD = 1.0e-3          # rad: a fitted lean less sure than this is not used (the report's notes say so)
TIE_LEAN_WARN = 10.0e-3       # rad: a camera that leans this much more than it did was knocked, or the photos are wrong


def _tie_key(o):
    return tuple(o.get("key") or o["lb"])


def _tie_plan(model, obs, o_burn, heights):
    """Which sightings a tie uses and which targets' heights it fits. Returns (obs kept, {key:
    how}, notes): how is "fitted" (the camera moved TIE_BASELINE or more sideways between the
    target's photos, so its height shows as parallax), "bed" (taken as lying on the bed) or
    "centred" (taken as on the bed, from its centred photos only, where a wrong height does not
    move it). A photo is centred when the camera was within TIE_CENTRED of straight above the
    target's middle."""
    np = _np()
    keys = sorted(set(_tie_key(o) for o in obs))
    if heights == "bed":
        return list(obs), dict((k, "bed") for k in keys), []
    kept, how, notes = [], {}, []
    for key in keys:
        mine = [o for o in obs if _tie_key(o) == key]
        cam = np.array([[o["head"][0] + model.t[0], o["head"][1] + model.t[1]] for o in mine])
        off = np.hypot(cam[:, 0] - key[0] - o_burn[0], cam[:, 1] - key[1] - o_burn[1])
        base = float(np.hypot(*(cam[:, None, :] - cam[None, :, :]).transpose(2, 0, 1)).max())
        if heights == "free" and base >= TIE_BASELINE:
            how[key] = "fitted"
            kept += mine
            continue
        near = [o for o, d in zip(mine, off) if d <= TIE_CENTRED]
        where = "at LightBurn X%g Y%g" % (key[0], key[1])
        if heights == "free" and near:
            notes.append("The photos of the target %s were all taken from one place, so its height above the bed "
                         "cannot be told: it is taken as lying on the bed, from its centred photos only" % where)
        elif heights == "free":
            notes.append("The target %s has no centred photo left and too few photos to tell its height above "
                         "the bed: it is left out" % where)
        elif not near:
            notes.append("The target %s has no centred photo: it is left out" % where)
        if near:
            how[key] = "centred"
            kept += near
    return kept, how, notes


def _tie_world(obs, o_burn, surface, lift, scale):
    """The B-frame points (N, 3) of the sightings: each target lifted by lift[key] above the bed
    under it, a marker's corners spread about its middle by scale[key] = (along X, along Y)."""
    np = _np()
    base = np.array([[o["lb"][0] + o_burn[0], o["lb"][1] + o_burn[1]] for o in obs], float)
    mid = np.array([[_tie_key(o)[0] + o_burn[0], _tie_key(o)[1] + o_burn[1]] for o in obs], float)
    grow = np.array([scale.get(_tie_key(o), (1.0, 1.0)) for o in obs], float).reshape(-1, 2)
    up = np.array([lift.get(_tie_key(o), 0.0) for o in obs], float)
    xy = mid + grow * (base - mid)
    return np.column_stack([xy, _heights(surface, base, (0.0, 0.0)) + up])


def _tie_fit(model, obs, o_burn, surface=None, how=None, sized=False, lean=False, turn=False):
    """t, and for each target whose how is "fitted" its height above the bed, by least squares
    on the pixels. sized: the targets are markers (four corners a photo), and each one's width
    and height are fitted too, so that how big a marker looks never decides how high it is taken
    to be: that comes only from how it moves between photos taken from different places. (Width
    and height apart: the ends of the fill's strokes and the sides of its first and last rows
    are different edges. On 2026-12-22 markers recorded as 16.2 x 15.9 mm read square.)
    lean: the camera's direction is fitted too (CameraModel.leaned: two numbers, along X and
    along Y); turn: and its turn about the vertical (kept for comparison: solve_tie says why it
    is not used). Returns (model with t and the direction, lift {key: mm}, scale {key: (along X,
    along Y)}, sd dict(t=(sx, sy), lift={key: mm}, lean=(sx, sy) or None, turn=s or None),
    dict(lean=(x, y), turn=radians): the direction's change from the model given)."""
    np = _np()
    how = how or {}
    heads = np.array([o["head"] for o in obs], float)
    px = np.array([o["px"] for o in obs], float)
    keys = sorted(set(_tie_key(o) for o in obs))
    high = [k for k in keys if how.get(k) == "fitted"]
    grown = [k for k in keys if sized and how.get(k, "bed") != "bed"]
    n_dir = (2 if lean else 0) + (1 if turn else 0)
    first = 2 + n_dir                            # x: t, the direction, the heights, the sizes

    def parts(x):
        lift = dict(zip(high, x[first:first + len(high)]))
        scale = dict(zip(grown, (tuple(v) for v in x[first + len(high):].reshape(-1, 2))))
        return lift, scale

    def aimed(x):
        m = copy.deepcopy(model)
        if n_dir:
            m = m.leaned((x[2], x[3]) if lean else (0.0, 0.0), x[first - 1] if turn else 0.0)
        m.t = (float(x[0]), float(x[1]))
        return m

    def resid(x):
        lift, scale = parts(x)
        return (aimed(x).project_many(heads, _tie_world(obs, o_burn, surface, lift, scale)) - px).ravel()

    x0 = np.concatenate([np.array(model.t, float), np.zeros(n_dir + len(high)), np.ones(2 * len(grown))])
    steps = np.concatenate([[1e-4, 1e-4], np.full(n_dir, 1e-6), np.full(len(high), 1e-3), np.full(2 * len(grown), 1e-5)])
    out = lm(resid, x0, steps, huber=HUBER_PX)
    x = out["x"]
    lift, scale = parts(x)
    # a photo's corners share the head's place, so they are not sightings of their own: the
    # uncertainties are those of as many sightings as there are photos
    shots = len(set((o.get("photo", n), _tie_key(o)) for n, o in enumerate(obs)))
    sd = np.sqrt(np.abs(np.diag(out["cov"])) * len(obs) / max(shots, 1))
    return (aimed(x), dict((k, float(v)) for k, v in lift.items()),
            dict((k, (float(v[0]), float(v[1]))) for k, v in scale.items()),
            dict(t=(float(sd[0]), float(sd[1])), lift=dict(zip(high, (float(v) for v in sd[first:first + len(high)]))),
                 lean=(float(sd[2]), float(sd[3])) if lean else None, turn=float(sd[first - 1]) if turn else None),
            dict(lean=(float(x[2]), float(x[3])) if lean else (0.0, 0.0), turn=float(x[first - 1]) if turn else 0.0))


def _tie_sightings(model, obs, o_burn, surface=None, lift=None, t_from=None):
    """One row for each photo of each target: dict(key, photo, z (the head's), up (the camera
    above the target, mm), off (the camera's distance from straight above it, mm), miss (x, y):
    where the model reads the target's middle less where it was burned, mm). A marker's middle
    is the mean of its corners, so its size does not enter. t_from: the model whose t says where
    "straight above" is (the model's own when None)."""
    np = _np()
    if not obs:
        return []
    world = _tie_world(obs, o_burn, surface, lift or {}, {})
    groups = {}
    for n, o in enumerate(obs):
        groups.setdefault((_tie_key(o), o.get("photo", n) if o.get("marker") is not None else n), []).append(n)
    at = (t_from or model).t
    rows = []
    for (key, photo), members in sorted(groups.items(), key=lambda g: g[1][0]):
        o = obs[members[0]]
        w = world[members]
        seen = model.to_plane(o["head"], [obs[n]["px"] for n in members], w[:, 2])
        miss = seen.mean(axis=0) - w[:, :2].mean(axis=0)
        cam = (o["head"][0] + at[0], o["head"][1] + at[1])
        rows.append(dict(key=key, photo=photo, z=float(o["head"][2]), up=float(o["head"][2] + model.e - w[:, 2].mean()),
                         off=float(np.hypot(cam[0] - key[0] - o_burn[0], cam[1] - key[1] - o_burn[1])),
                         miss=(float(miss[0]), float(miss[1]))))
    return rows


def _tie_drift(rows):
    """From the centred sightings (TIE_CENTRED): the misses' means by head height, [dict(z,
    photos, x, y)] from low to high, and the straight line through the misses against the
    camera's height: (along X, along Y) mm per 100 mm, None with fewer than two heights."""
    np = _np()
    near = [r for r in rows if r["off"] <= TIE_CENTRED]
    by = []
    for z in sorted(set(round(r["z"]) for r in near)):
        mine = np.array([r["miss"] for r in near if round(r["z"]) == z])
        by.append(dict(z=float(z), photos=len(mine), x=float(mine[:, 0].mean()), y=float(mine[:, 1].mean())))
    if len(by) < 2:
        return by, None
    up = np.array([r["up"] for r in near])
    miss = np.array([r["miss"] for r in near])
    slope = np.polyfit(up, miss, 1)[0] * 100.0
    return by, (float(slope[0]), float(slope[1]))


def _cross_errors(model, obs, o_burn, surface=None, lift=None, scale=None):
    """For each sighting, the mm on the work between where the target is (lifted and sized as
    given) and where the camera reads it from the photo."""
    np = _np()
    if not obs:
        return []
    world = _tie_world(obs, o_burn, surface, lift or {}, scale or {})
    out = []
    for o, w in zip(obs, world):
        seen = model.to_plane(o["head"], [o["px"]], w[2:3])[0]
        out.append(float(np.hypot(seen[0] - w[0], seen[1] - w[1])))
    return out


def solve_tie(model, obs, o_burn, surface=None, heights="free", direction="auto"):
    """Stage B. obs: [{head, px: [u, v], lb: (X, Y)}] for burned crosses at LightBurn (X, Y),
    burned with the bridge offset o_burn; head Z as the camera really was (with any height map
    lift added). surface(x, y): the bed's height at each cross. Returns (model with t and
    o_burn, report).

    Burned markers give four points each, their corners: such an obs also has key (the marker's
    centre: what "each left out in turn" leaves out is a whole marker, never one corner), marker
    (its id), corner (0 to 3), photo and side (mm, as burned). The report then has targets
    "markers" and markers: for each, the side as burned and as the tied camera reads it (the
    mean over its photos' four sides), a check of the camera's scale that the offset does not
    enter. A burned edge lies about half a beam width outside the stroke's end, so the side
    reads a little large.

    heights: what is taken for each target's height above the bed (TIE_HEIGHTS).
    - "free" (the default): each target has its own height, fitted with t. Paper that is not
      flat lifts a target, and a photo taken from 15 mm to one side of a target lifted 1 mm,
      with the camera 54 mm up, reads it 0.28 mm from where it is; the off-centre photos are all
      taken from the same side, so that does not average out. The height shows only as the
      target moving between photos taken from different places; a marker's size is fitted
      apart and never decides it (the burned edge, the camera's scale and the lift all change
      the size). A target whose photos cannot tell its height (_tie_plan) is taken as on the
      bed, from its centred photos only, and the report's notes say so.
    - "centred": every target taken as on the bed, from centred photos only. Straight under the
      camera a lifted target stays where it is, so t is right whatever the lift.
    - "bed": every target on the bed, every photo used: the tie as it was before 2026-12-22,
      kept for comparison.
    What is left with any of them: "straight under the camera" is where the model says it is. If
    that is d mm out, t is out by d / (the camera's height above the target) for each mm of
    lift: 0.02 mm per mm with d = 1 mm at Z50.

    direction (TIE_DIRECTIONS): "auto" (the default) also fits which way the camera looks, when
    the centred photos span TIE_LEAN_SPAN of height or more (burned markers are photographed
    from a series of heights for this: closeup_plan.marker_heights); "keep" never does. Two
    numbers, the lean along X and along Y (CameraModel.leaned), fitted together with t, the
    heights and the sizes. Why it is needed: a camera that leans L more than the model says reads
    what is straight under it L x (its height) to one side. t takes that up at the height of the
    close photos and leaves it at every other: on 2026-12-22, nine days after the gantry beam was
    levelled (which tilted the head by about 3 mrad), markers were read right at Z50 and 0.7 mm
    out from Z275.
    - It is the camera's rotation (rvec) that is fitted, not the lens centre (cx, cy). The two
      look nearly alike (a centre moved by f x L), and only one can be fitted; the head tilting
      turns the whole camera and leaves the lens where it is over the sensor, and cx, cy are also
      the middle of the lens's distortion, which did not move.
    - With t: the lean shows only as a miss that grows with height, t as one that does not; over
      the markers' series t's uncertainty grows by half (0.02 to 0.035 mm), and both are reported.
      t is where the lens is, so it moves by -(the camera's height) x lean when the lean is fitted
      (0.19 mm on 2026-12-22) while what a close-up reads stays where it was.
    - With the heights above the bed (and e): a target's height moves it only in a photo taken
      from one side, by (how far to the side) / (the camera's height); a lean moves every target
      alike, centred or not. Neither can pass for the other. e and f are not fitted: a wrong
      height of the camera scales the view about the point straight below, where the centred
      targets are.
    - The camera's turn about the vertical is not fitted. The photos of the marker each was aimed
      at give it to 1 mrad only (2026-12-22: +1.1, give or take 1.0). The other markers in view
      from high up would give it to 0.4 mrad, but 60 mm off-centre they also read the bed's X and
      Y not being square to each other and the photo's scale (there: 1.5 mrad of shear, the same
      at Z150, Z200 and Z275, against a turn of -0.4), which this fit cannot tell from a turn;
      and nothing that tilts the head turns the camera about the vertical. The board's fit, with
      corners over the whole photo, is what gives it. (_tie_fit's turn is there to compare.)
    - Only the photos of the marker each was aimed at are used, never the other markers in view:
      see the turn, above.
    The report's direction: dict(fitted, why (a sentence when not fitted), span_mm (of the
    centred photos' heights), lean_mrad and lean_sd_mrad [along X, along Y] (the change from the
    model given; 1 mrad is 0.1 mm for each 100 mm of height), by_height [dict(z, photos, before
    [x, y], after [x, y])] (the centred targets' mean miss with the model as given and as
    fitted, mm), drift_before and drift_after [x, y] (mm per 100 mm of height, a line through
    those misses; None unless the heights span TIE_LEAN_SPAN), off_before_mm and off_before_z
    (the largest of the by_height misses before, and its height)).

    The report's crosses rows (and markers rows) have lift_mm, lift_sd_mm (None unless fitted)
    and lift_from ("fitted", "centred" or "bed"); a markers row has side_seen read at the
    marker's fitted height and scale, its fitted (width, height) over those burned; rms_mm, max_mm and loo_max_mm are measured against the
    targets as fitted (lifted, and a marker at the size the photos show), over the photos used.
    Each left out in turn: t from the other targets, the left-out one at its own fitted height."""
    np = _np()
    if heights not in TIE_HEIGHTS:
        raise CloseupError("heights must be one of %s" % ", ".join(TIE_HEIGHTS))
    if len(obs) < 3:
        raise CloseupError("need at least 3 cross photos to tie the camera to the beam")
    by_marker = all(o.get("marker") is not None for o in obs)
    if direction not in TIE_DIRECTIONS:
        raise CloseupError("direction must be one of %s" % ", ".join(TIE_DIRECTIONS))
    used, how, notes = _tie_plan(model, obs, o_burn, heights)
    if len(used) < 3:
        raise CloseupError("too few photos are left to tie the camera to the beam: %s" % "; ".join(notes or [
            "none of them was taken from straight above its target"]))
    # the centred photos' heights: enough of a span, and the camera's direction is fitted too
    ups = [r["up"] for r in _tie_sightings(model, used, o_burn, surface) if r["off"] <= TIE_CENTRED]
    span = max(ups) - min(ups) if ups else 0.0
    lean = direction == "auto" and heights != "bed" and span >= TIE_LEAN_SPAN
    why = None
    if not lean:
        why = ("it was asked to be kept" if direction != "auto" else "every photo is used as it is (heights: bed)"
               if heights == "bed" else
               "the centred photos were taken from heights %.0f mm apart at most, and %.0f mm are needed to tell "
               "which way the camera looks from where it sits" % (span, TIE_LEAN_SPAN))
    fit, lift, scale, sd, turned = _tie_fit(model, used, o_burn, surface, how, by_marker, lean=lean)
    if lean and max(sd["lean"]) > TIE_LEAN_SD:
        why = ("the photos give it only to %.1f mrad, and %.1f is needed" % (max(sd["lean"]) * 1e3, TIE_LEAN_SD * 1e3))
        notes.append("Which way the camera looks was not fitted: %s" % why)
        lean = False
        fit, lift, scale, sd, turned = _tie_fit(model, used, o_burn, surface, how, by_marker)
    fit.o_burn = tuple(float(v) for v in o_burn)
    before, after = (_tie_drift(_tie_sightings(m, used, o_burn, surface, lift, t_from=fit)) for m in (model, fit))
    wide = span >= TIE_LEAN_SPAN
    worst = max(before[0], key=lambda r: math.hypot(r["x"], r["y"])) if before[0] else None
    aim = dict(fitted=lean, why=why, span_mm=float(span),
               lean_mrad=[v * 1e3 for v in turned["lean"]] if lean else None,
               lean_sd_mrad=[v * 1e3 for v in sd["lean"]] if lean else None,
               by_height=[dict(z=b["z"], photos=b["photos"], before=[b["x"], b["y"]], after=[a["x"], a["y"]])
                          for b, a in zip(before[0], after[0])],
               drift_before=list(before[1]) if wide and before[1] else None,
               drift_after=list(after[1]) if wide and after[1] else None,
               off_before_mm=math.hypot(worst["x"], worst["y"]) if worst else None,
               off_before_z=worst["z"] if worst else None)
    if lean and math.hypot(*turned["lean"]) > TIE_LEAN_WARN:
        notes.append("The camera looks %.0f mrad (%.1f mm for each 100 mm of height) another way than its calibration "
                     "says: was the module knocked or refitted? Photograph the board again if the check below is not "
                     "good" % (math.hypot(*turned["lean"]) * 1e3, math.hypot(*turned["lean"]) * 1e2))
    errs = _cross_errors(fit, used, o_burn, surface, lift, scale)

    def shots(some):
        return len(set(o["photo"] for o in some)) if by_marker else len(some)

    crosses, loo, markers = [], [], []
    for key in sorted(how):
        mine = [o for o in used if _tie_key(o) == key]
        rest = [o for o in used if _tie_key(o) != key]
        own = _cross_errors(fit, mine, o_burn, surface, lift, scale)
        up = lift.get(key, 0.0)
        crosses.append(dict(lb=list(key), photos=shots(mine), mean_mm=float(np.mean(own)), lift_mm=float(up),
                            lift_sd_mm=sd["lift"].get(key), lift_from=how[key]))
        low, top = TIE_LIFT_WARN
        if how[key] == "fitted" and not low <= up <= top:
            notes.append("The target at LightBurn X%g Y%g reads %.1f mm %s the bed: %s" % (
                key[0], key[1], abs(up), "above" if up > 0 else "below",
                "is the material lying flat?" if up > 0 else "nothing lies below the bed, so the photos or the "
                "bed's height are not what the camera's calibration expects"))
        if by_marker:
            sides = []
            for photo in sorted(set(o["photo"] for o in mine)):
                quad = dict((o["corner"], o) for o in mine if o["photo"] == photo)
                if len(quad) == 4:
                    b = np.array([[quad[k]["lb"][0] + o_burn[0], quad[k]["lb"][1] + o_burn[1]] for k in range(4)])
                    seen = fit.to_plane(quad[0]["head"], [quad[k]["px"] for k in range(4)],
                                        _heights(surface, b, (0.0, 0.0)) + up)
                    sides.append(float(np.linalg.norm(seen - np.roll(seen, -1, axis=0), axis=1).mean()))
            if sides:
                markers.append(dict(id=int(mine[0]["marker"]), lb=list(key), side_burned=float(mine[0]["side"]),
                                    side_seen=float(np.mean(sides)), photos=len(sides), lift_mm=float(up),
                                    lift_sd_mm=sd["lift"].get(key), lift_from=how[key],
                                    scale=list(scale[key]) if key in scale else None))
        if len(rest) >= 3:
            loo += _cross_errors(_tie_fit(model, rest, o_burn, surface, how, by_marker, lean=lean)[0], mine, o_burn,
                                 surface, lift, scale)
    report = dict(t=list(fit.t), t_sd=list(sd["t"]), rms_mm=float(np.sqrt(np.mean(np.square(errs)))),
                  max_mm=float(max(errs)), loo_max_mm=float(max(loo)) if loo else None, crosses=crosses,
                  photos=shots(used), photos_taken=shots(obs), heights=heights, notes=notes,
                  targets="markers" if by_marker else "crosses", direction=aim)
    if by_marker:
        report["markers"] = sorted(markers, key=lambda m: m["id"])
        report["points"] = len(used)
    residuals = dict(fit.residuals or {})
    residuals["stage_b"] = dict((k, report[k]) for k in ("rms_mm", "max_mm", "loo_max_mm", "photos", "heights"))
    if lean:
        residuals["stage_b"].update(lean_mrad=aim["lean_mrad"], lean_sd_mrad=aim["lean_sd_mrad"])
    fit.residuals = residuals
    return fit, report
