# coding=utf-8
"""Image input and output for the close-up camera: the only module that calls OpenCV."""
from __future__ import absolute_import

from .closeup_libs import CloseupError, cv as _cv, np as _np


def decode(jpeg):
    """BGR uint8 image of JPEG bytes."""
    np, cv2 = _np(), _cv()
    img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise CloseupError("the photo is not a readable JPEG")
    return img


def encode(img, quality=90):
    cv2 = _cv()
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, int(quality)])
    if not ok:
        raise CloseupError("could not encode the image as JPEG")
    return buf.tobytes()


def remap(img, map_u, map_v, cubic=True, border=0):
    """img sampled at (map_u, map_v); outside the image gives border."""
    cv2 = _cv()
    return cv2.remap(img, map_u, map_v, cv2.INTER_CUBIC if cubic else cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_CONSTANT, borderValue=(border, border, border))


def gray(img):
    np, cv2 = _np(), _cv()
    if img.ndim == 2:
        return img.astype(np.float32)
    return cv2.cvtColor(np.clip(img, 0, 255).astype(np.uint8), cv2.COLOR_BGR2GRAY).astype(np.float32)


def phase_shift(a, b):
    """(dx, dy) to move b onto a, by phase correlation with a Hanning window, and the response."""
    cv2 = _cv()
    ga, gb = gray(a), gray(b)
    win = cv2.createHanningWindow((ga.shape[1], ga.shape[0]), cv2.CV_32F)
    (dx, dy), response = cv2.phaseCorrelate(gb - gb.mean(), ga - ga.mean(), win)
    return float(dx), float(dy), float(response)


def blur(img, sigma):
    cv2 = _cv()
    return cv2.GaussianBlur(img, (0, 0), sigma) if sigma > 0 else img


def shrink(img, k):
    """img made k times smaller by area averaging (k = 1: unchanged)."""
    cv2 = _cv()
    if k <= 1:
        return img
    return cv2.resize(img, (max(1, img.shape[1] // k), max(1, img.shape[0] // k)), interpolation=cv2.INTER_AREA)


def shrink_to(img, width):
    """img scaled (area averaging) to width pixels wide, keeping its shape."""
    cv2 = _cv()
    h = int(round(width * img.shape[0] / float(img.shape[1])))
    return cv2.resize(img, (int(width), h), interpolation=cv2.INTER_AREA)


def grow(img, size):
    """img resized to size = (width, height), smoothly."""
    cv2 = _cv()
    if (img.shape[1], img.shape[0]) == tuple(size):
        return img
    return cv2.resize(img, tuple(size), interpolation=cv2.INTER_LINEAR)


def erode(img, size):
    """The minimum over a size x size square around each pixel."""
    cv2 = _cv()
    return cv2.erode(img, cv2.getStructuringElement(cv2.MORPH_RECT, (size, size)))


def distance_inside(mask):
    """Pixels from each True pixel to the nearest False one."""
    np, cv2 = _np(), _cv()
    return cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 5)


# -- the printed ChArUco board (calib_solve.BOARD) -----------------------------------------
def charuco_board(spec):
    """One sheet's board. Its marker ids start at first_id (0 unless the spec says: the sheets of a
    board of several have ids that do not overlap)."""
    np, cv2 = _np(), _cv()
    dictionary = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, spec["dictionary"]))
    size = tuple(spec["squares"])
    if not spec.get("first_id"):
        return cv2.aruco.CharucoBoard(size, spec["square"] / 1000.0, spec["marker"] / 1000.0, dictionary)
    ids = spec["first_id"] + np.arange(size[0] * size[1] // 2)
    return cv2.aruco.CharucoBoard(size, spec["square"] / 1000.0, spec["marker"] / 1000.0, dictionary, ids)


def detect_charuco(img, spec):
    """(ids, px (N, 2)) of the board's inner corners found in a photo; ([], empty) if none."""
    np, cv2 = _np(), _cv()
    detector = cv2.aruco.CharucoDetector(charuco_board(spec))
    corners, ids, _, _ = detector.detectBoard(gray(img).astype(np.uint8))
    if ids is None or len(ids) == 0:
        return [], np.zeros((0, 2))
    return [int(i) for i in ids.ravel()], corners.reshape(-1, 2).astype(float)


def detect_sheets(img, sheets):
    """detect_charuco for each sheet of a board (calib_solve.sheets_of), whichever of them the
    photo shows: (ids, px (N, 2), sheet), each corner's number on its own sheet and which sheet
    that is."""
    np = _np()
    ids, px, sheet = [], [np.zeros((0, 2))], []
    for k, spec in enumerate(sheets):
        found, at = detect_charuco(img, spec)
        ids += found
        px.append(at)
        sheet += [k] * len(found)
    return ids, np.vstack(px), sheet


def aruco_dictionary(name):
    """OpenCV's predefined ArUco dictionary of that name (DICT_4X4_250, ...), or CloseupError."""
    cv2 = _cv()
    code = getattr(cv2.aruco, str(name), None) if str(name).startswith("DICT_") else None
    if not isinstance(code, int):
        raise CloseupError("unknown ArUco dictionary %r (for example DICT_4X4_250)" % (name,))
    return cv2.aruco.getPredefinedDictionary(code)


# What reads the marks of a calibration's photos (detect_aruco and its second look, refine_cross):
# a number to raise whenever one of them would read the same photo differently. Marks kept from
# another number are made again from the photos (the plugin's _calib_marks). 2: a square found
# and not read is read again from its cells (_read_square, 2026-12-22).
DETECTOR = 2
FAINT_MM = 0.15               # detect_aruco's second look: the photo smoothed by this many mm on the work


def detect_aruco(img, dictionary="DICT_4X4_250", smooth=0.0):
    """(ids, px (N, 4, 2)) of the single ArUco markers of a predefined dictionary found in a photo,
    corners to a fraction of a pixel and in ArUco's order (the marker's own top-left, top-right,
    bottom-right, bottom-left as printed); ([], empty) if none.

    Each corner is where the straight lines along two of the marker's sides cross (_edge_corners).
    A corner refined on its own (cornerSubPix, or the detector's own refinements) lands inside
    the black square, because a blurred corner is rounded: on the head camera's photos that made
    16 mm markers read 15.8 (2026-12-03). cornerSubPix is kept for a marker whose sides cannot
    be followed.

    smooth: for burned markers, which are brown on the material instead of black on white, with
    soft edges and the fill's lines showing. With smooth (pixels, about FAINT_MM on the work)
    the markers are looked for in a copy blurred by that much, with OpenCV's local threshold
    taken over wider windows (up to 53 px, for cells 40 px across) and at 3 grey levels instead
    of 7; the corners are still fitted on the photo as it is. On rendered photos that reads
    burns 25 grey levels darker than the material, where the plain search needs about 50.

    With smooth, a square that OpenCV found and then could not read is read again here
    (_read_square). OpenCV reads a marker's cells inside the outline it traced, at 4 samples a
    cell and with no wrong cell allowed in this dictionary; the outline of a soft burn traced on
    the blurred copy lies up to a quarter of a cell outside the burn, so a lone dark cell between
    two pale ones falls half on each and the marker is thrown away: 4 of 16 plain photos of
    burned markers, 2026-12-22. The second reading takes the cells' middles inside the corners
    fitted to the burn's sides, and takes nothing but a whole, exact marker."""
    np, cv2 = _np(), _cv()
    g = gray(img)
    g8 = np.ascontiguousarray(np.clip(g, 0, 255).astype(np.uint8))
    parameters, look = cv2.aruco.DetectorParameters(), g8
    if smooth and smooth > 0:
        look = cv2.GaussianBlur(g8, (0, 0), float(smooth))
        parameters.adaptiveThreshWinSizeMax = 53
        parameters.adaptiveThreshConstant = 3
    detector = cv2.aruco.ArucoDetector(aruco_dictionary(dictionary), parameters)
    corners, ids, rejected = detector.detectMarkers(look)
    cells = detector.getDictionary().markerSize + 2          # across the marker, with its black border
    stop = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 40, 0.01)
    found, px = [] if ids is None else [int(i) for i in np.asarray(ids).ravel()], []
    for c in corners if found else ():
        rough = np.asarray(c, float).reshape(4, 2)
        fine = _edge_corners(g, rough, cells)
        if fine is None:
            fine = cv2.cornerSubPix(g8, rough.astype(np.float32).reshape(-1, 1, 2), (3, 3), (-1, -1), stop)
        px.append(np.asarray(fine, float).reshape(4, 2))
    if smooth and smooth > 0:
        for c in rejected or ():
            again = _read_square(look, g, np.asarray(c, float).reshape(4, 2), detector.getDictionary())
            if again is not None and not any(_same_square(again[1], q) for q in px):
                found.append(again[0])
                px.append(again[1])
    if not found:
        return [], np.zeros((0, 4, 2))
    return found, np.asarray(px, float)


READ_PX = 8                   # _read_square: samples across a cell; the middle half of them is the cell's value
READ_CONTRAST = 10.0          # grey levels of 255 between a marker's dark and pale cells, at least
READ_CLEAR = 0.2              # every cell this far (of that contrast) from the level that splits dark from pale


def _same_square(a, b):
    """Two sightings of one square: their centres closer than a quarter of a side."""
    np = _np()
    return float(np.hypot(*(a.mean(0) - b.mean(0)))) < 0.25 * float(np.hypot(*(a[0] - a[1])))


def _read_square(look, g, quad, dictionary):
    """(id, corners (4, 2) in the marker's own order) for a square outline that is a marker of the
    dictionary, or None. look: the picture the cells are read from (smoothed); g: the photo as it
    is, which the corners are fitted on (_edge_corners); quad: the outline's rough corners, in
    order round the square.

    The cells are laid out inside the fitted corners and each is the mean of its middle half, so
    the soft rim of a burn does not reach it. A marker is taken only whole and exact: every
    border cell dark, every cell READ_CLEAR clear of the splitting level, the pale cells
    READ_CONTRAST lighter than the border, and the 16 inner cells one of the dictionary's
    markers with no cell wrong."""
    np, cv2 = _np(), _cv()
    n = dictionary.markerSize + 2
    fine = _edge_corners(g, quad, n)
    if fine is None:
        return None
    size = n * READ_PX
    to = np.array([[0, 0], [size, 0], [size, size], [0, size]], np.float32) - 0.5
    flat = cv2.warpPerspective(look, cv2.getPerspectiveTransform(fine.astype(np.float32), to), (size, size),
                               flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).astype(float)
    q = READ_PX // 4
    cell = flat.reshape(n, READ_PX, n, READ_PX)[:, q:READ_PX - q, :, q:READ_PX - q].mean((1, 3))
    inner = cell[1:-1, 1:-1]
    border = np.concatenate([cell[0], cell[-1], cell[1:-1, 0], cell[1:-1, -1]])
    dark = float(np.median(border))
    pale = inner[inner > (dark + inner.max()) / 2.0]
    if pale.size == 0 or pale.mean() - dark < READ_CONTRAST:
        return None
    split, clear = (dark + pale.mean()) / 2.0, READ_CLEAR * (pale.mean() - dark)
    if border.max() > split - clear or (np.abs(inner - split) < clear).any():
        return None
    bits = np.ascontiguousarray((inner > split).astype(np.uint8))
    ok, which, turns = dictionary.identify(bits, 0.0)
    if not ok:
        return None
    # the outline goes round the square as the photo shows it (clockwise or not), from any corner:
    # put it in the marker's own order, top-left first
    return int(which), np.roll(fine, int(turns), axis=0)


def _edge_corners(g, quad, cells=6, passes=2):
    """The corners (4, 2) of a dark square on a light ground, from its rough corners: each side's
    edge is found on lines across it, a straight line is fitted to each side, and neighbouring
    lines are crossed. None if a side cannot be followed (off the photo, no contrast).

    The edge on a line across a side is where the step would be if it were sharp: the brightness
    lost to the blur on the light side equals that gained on the dark side (the mean of the
    brightness gradient's position). That does not move when the blur is lopsided, as it is on
    the real photos (a long tail on the paper side), where the steepest point lies inside the
    square. The lines stay 0.12 of a side clear of the corners, reach 0.4 of a cell (at most
    5 px) into the black border and half a cell out onto the paper."""
    np, cv2 = _np(), _cv()
    quad = np.asarray(quad, float)
    start = quad
    for _ in range(passes):
        centre, lines = quad.mean(0), []
        for k in range(4):
            a, b = quad[k], quad[(k + 1) % 4]
            length = float(np.hypot(*(b - a)))
            if length < 3.0 * cells:                         # under 3 px a cell: nothing to follow
                return None
            along = (b - a) / length
            out = np.array([along[1], -along[0]])
            if out.dot((a + b) / 2.0 - centre) < 0:
                out = -out
            cell = length / cells
            s = np.arange(0.12 * length, 0.88 * length, 1.0)
            r = np.arange(-min(0.4 * cell, 5.0), 0.5 * cell + 0.01, 0.5)
            at = a + s[:, None, None] * along + r[None, :, None] * out
            profile = cv2.remap(g, at[..., 0].astype(np.float32), at[..., 1].astype(np.float32),
                                cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            step = np.diff(profile, axis=1)                  # dark inside to light outside: positive
            rise = step.sum(1)
            good = rise > 0.3 * np.median(rise)
            if np.median(rise) <= 0 or good.sum() < 6:
                return None
            edge = (step[good] * (r[:-1] + r[1:]) / 2.0).sum(1) / rise[good]
            spread = np.abs(edge - np.median(edge))
            keep = spread <= 2.5 * 1.4826 * np.median(spread) + 0.05      # a speck or a fold on the side
            points = (a + s[good][:, None] * along + edge[:, None] * out)[keep]
            mean = points.mean(0)
            lines.append((mean, np.linalg.svd(points - mean)[2][0]))
        new = []
        for k in range(4):
            (m1, d1), (m2, d2) = lines[k - 1], lines[k]
            if abs(d1[0] * d2[1] - d1[1] * d2[0]) < 0.2:     # neighbouring sides nearly parallel
                return None
            u = np.linalg.solve(np.column_stack([d1, -d2]), m2 - m1)
            new.append(m1 + u[0] * d1)
        quad = np.array(new)
    side = np.linalg.norm(start - np.roll(start, -1, axis=0), axis=1).min()
    if not np.isfinite(quad).all() or np.abs(quad - start).max() > 0.5 * side / cells:
        return None
    return quad


def board_page(spec, dpi=600, page_mm=None, name=""):
    """A printable page (PNG; the board's own page size, A4 unless it says otherwise) with the
    board centred at its true size when printed at dpi, 100 %, and a caption saying so. spec is
    one sheet; name ("Sheet A. ") starts the caption."""
    np, cv2 = _np(), _cv()
    mm = dpi / 25.4
    page_mm = page_mm or spec.get("page") or (210.0, 297.0)
    bw, bh = spec["squares"][0] * spec["square"], spec["squares"][1] * spec["square"]
    board = charuco_board(spec).generateImage((int(round(bw * mm)), int(round(bh * mm))), marginSize=0, borderBits=1)
    page = np.full((int(round(page_mm[1] * mm)), int(round(page_mm[0] * mm))), 255, np.uint8)
    y0, x0 = (page.shape[0] - board.shape[0]) // 2, (page.shape[1] - board.shape[1]) // 2
    page[y0:y0 + board.shape[0], x0:x0 + board.shape[1]] = board
    caption = name + ("ChArUco %dx%d, %g mm squares, %s. Print at %d dpi, 100%% (no fit to page). Tape flat."
                      % (spec["squares"][0], spec["squares"][1], spec["square"], spec["dictionary"], dpi))
    cv2.putText(page, caption, (x0, y0 + board.shape[0] + int(5 * mm)), cv2.FONT_HERSHEY_SIMPLEX,
                dpi / 600.0, 0, max(1, int(dpi / 300)), cv2.LINE_AA)
    ok, buf = cv2.imencode(".png", page)
    return buf.tobytes()


PDF_PX_PER_MM = 24          # 609.6 dpi: every cell of the boards here is a whole number of pixels
PDF_CHECK_MM = 100.0        # the line to lay a ruler on after printing
PDF_FONT_PT = 6.0           # Courier: every character is 0.6 of that wide, so a row's length is known
PDF_ROWS_MM = (2.5, 2.4)    # the first row of words from the board's edge, and from row to row


def board_pdf(spec, name="", page_mm=None, keep_mm=None):
    """A printable page (PDF bytes) with one sheet's board at its true size, a 100 mm line to
    check the print with a ruler, and two rows of words saying what it is and how to print it.

    A PDF carries its own size, so there is no "print at 600 dpi" to get wrong: the board is a
    one-bit image placed at exactly its millimetres. page_mm: the paper (default: the sheet's own
    page). keep_mm: the page is cut to this height from its top after printing (the second of the
    two Letter sheets), so the board is centred in that part and a dashed line shows the cut.
    name ("Sheet A") starts the words. The line and the words go below the board, or up its left
    side when there is more room there. CloseupError when the board does not fit the paper."""
    import zlib
    np = _np()
    pw, ph = [float(v) for v in (page_mm or spec.get("page") or (210.0, 297.0))]
    band = float(keep_mm) if keep_mm else ph
    bw, bh = spec["squares"][0] * spec["square"], spec["squares"][1] * spec["square"]
    side, below = (pw - bw) / 2.0, (band - bh) / 2.0
    if min(side, below) < 4.0:
        raise CloseupError("the board (%g x %g mm) does not fit %g x %g mm paper with a margin to print in"
                           % (bw, bh, pw, band))
    k = PDF_PX_PER_MM
    img = charuco_board(spec).generateImage((int(round(bw * k)), int(round(bh * k))), marginSize=0, borderBits=1)
    bits = np.packbits(img > 127, axis=1)                       # 1 is white; each row ends on a whole byte
    pt = 72.0 / 25.4
    left, bottom = side, ph - below - bh                        # the board's bottom left corner, mm from the page's
    words = ["%g mm when printed at true size. %s%d x %d squares of %g mm."
             % (PDF_CHECK_MM, name + ": " if name else "", spec["squares"][0], spec["squares"][1], spec["square"]),
             "Print at 100 % (actual size, no fit to page). Tape it down flat."]
    upright = below < 9.0 and side > below                      # no room under the board: up its left side
    first, pitch = PDF_ROWS_MM
    ops = ["q %.4f 0 0 %.4f %.4f %.4f cm /Im0 Do Q" % (bw * pt, bh * pt, left * pt, bottom * pt), "0.5 w"]

    def at(along, away):
        """A point along the board's edge from its corner and away from the board, in points."""
        return ((left - away) * pt, (bottom + along) * pt) if upright else ((left + along) * pt, (bottom - away) * pt)

    rule = first + 0.6                                          # the check line: level with the first row's letters
    for a, b in (((0.0, rule), (PDF_CHECK_MM, rule)), ((0.0, rule - 1.0), (0.0, rule + 1.0)),
                 ((PDF_CHECK_MM, rule - 1.0), (PDF_CHECK_MM, rule + 1.0))):
        ops.append("%.4f %.4f m %.4f %.4f l S" % (at(*a) + at(*b)))
    for row, text in enumerate(words):
        x, y = at(PDF_CHECK_MM + 3.0, first + row * pitch + (0.0 if upright else 1.2))
        ops.append("BT /F1 %g Tf %s %.4f %.4f Tm (%s) Tj ET"
                   % (PDF_FONT_PT, "0 1 -1 0" if upright else "1 0 0 1", x, y,
                      text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")))
    if keep_mm:
        y = (ph - band) * pt
        ops.append("[6 4] 0 d 0 %.4f m %.4f %.4f l S [] 0 d" % (y, pw * pt, y))
        ops.append("BT /F1 %g Tf 1 0 0 1 %.4f %.4f Tm (Cut along the dashed line, %g mm from the top of the page: "
                   "the two sheets then fit the bed together.) Tj ET" % (PDF_FONT_PT, left * pt, y - 3.5 * pt, band))
    content = "\n".join(ops).encode("ascii")
    image = zlib.compress(bits.tobytes(), 6)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        ("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.4f %.4f] /Contents 4 0 R /Resources << /Font << /F1 6 0 R >> "
         "/XObject << /Im0 5 0 R >> >> >>" % (pw * pt, ph * pt)).encode("ascii"),
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        ("<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceGray /BitsPerComponent 1 "
         "/Filter /FlateDecode /Length %d >>\nstream\n" % (img.shape[1], img.shape[0], len(image))).encode("ascii")
        + image + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for n, body in enumerate(objects):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % (n + 1) + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)


# -- the burned alignment crosses --------------------------------------------------------
def thin_dark(g, px_per_mm, width_mm=1.5):
    """Dark lines narrower than width_mm (a black-hat): a burned line stands out, while a broad
    dark area or a shadow's edge gives nothing (seen 2026-11-20: the head's shadow at Z50)."""
    np, cv2 = _np(), _cv()
    k = max(3, int(round(width_mm * px_per_mm)) | 1)
    return cv2.morphologyEx(g.astype(np.float32), cv2.MORPH_BLACKHAT,
                            cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))


def refine_cross(img, uv, px_per_mm, window_mm=7.0):
    """The centre of a burned cross near a rough click uv: the column and row of the window with
    the most thin dark line (the arms carry most of the burn), refined to a fraction of a pixel."""
    np = _np()
    g = gray(img)
    half = max(2, int(round(0.6 * px_per_mm)))          # about the burned line's width

    def peak(p, refine):
        i = int(np.argmax(p))
        if not refine:
            return float(i)
        lo, hi = max(0, i - half), min(len(p), i + half + 1)
        w = np.clip(p[lo:hi] - np.median(p), 0, None)
        return float((w * np.arange(lo, hi)).sum() / w.sum()) if w.sum() > 0 else float(i)

    u, v = float(uv[0]), float(uv[1])
    # pass 1 from the click; pass 2 re-centred, so the window is even about the cross
    for refine in (False, True):
        r = int(round(window_mm * px_per_mm))
        u0, v0 = int(round(u)), int(round(v))
        x0, y0 = max(0, u0 - r), max(0, v0 - r)
        x1, y1 = min(g.shape[1], u0 + r + 1), min(g.shape[0], v0 + r + 1)
        win = g[y0:y1, x0:x1]
        if win.size == 0:
            raise CloseupError("the click is outside the photo")
        dark = thin_dark(win, px_per_mm)
        u, v = x0 + peak(dark.sum(0), refine), y0 + peak(dark.sum(1), refine)
    return u, v


# -- the paper the crosses are burned on ----------------------------------------------------
PAPER_WIDTH = 256             # the photo is looked at this many pixels wide
PAPER_CONTRAST = 40.0         # grey levels the sheet must be lighter than the rest of what is looked at
PAPER_SHARE = (0.03, 0.9)     # the sheet is between these shares of what is looked at
PAPER_OPEN = 21               # px of the small photo: light things narrower than this (tape, glints) are not the sheet
PAPER_SOLID = 0.9             # the sheet fills this share of its own outline (a sheet has straight edges)
PAPER_SECOND = 0.25           # another light patch this share of the sheet's size: which one is the paper?


def find_paper(img, keep=None):
    """A light sheet of paper on a darker bed, in a photo: dict(polygon, edges, contrast, share).

    keep: the part of the photo to look at, a polygon [[u, v], ...] in photo pixels (the work
    area as the camera sees it: what lies beside the bed is often light too); None for all of it.
    polygon: the sheet's outline in photo pixels [[u, v], ...] (convex, a few corners); edges:
    which of the photo's edges ("left", "right", "top", "bottom") the sheet runs off, so its
    real edge on that side is not in the photo. The part looked at is split into light and dark
    at the level that separates them best (Otsu's), light things narrower than about a twelfth
    of the photo are dropped (tape on the sheet's corners), and the largest light patch left is
    the sheet. A corner under tape, or a dark printed corner, is cut off rather than guessed.

    CloseupError, saying why, when that cannot be trusted: light and dark too close together,
    no patch big enough or nearly everything light, two light patches, or a patch that is not
    the shape of a sheet (glare, a shadow across it, a pale object with holes or notches)."""
    np, cv2 = _np(), _cv()
    g = gray(img)
    k = g.shape[1] / float(PAPER_WIDTH)
    small = cv2.resize(g, (PAPER_WIDTH, max(8, int(round(g.shape[0] / k)))), interpolation=cv2.INTER_AREA)
    small = np.clip(cv2.GaussianBlur(small, (0, 0), 1.0), 0, 255).astype(np.uint8)
    looked = np.ones(small.shape, bool)
    if keep is not None:
        area = np.zeros(small.shape, np.uint8)
        cv2.fillPoly(area, [np.round((np.asarray(keep, float) + 0.5) / k - 0.5).astype(np.int32)], 1)
        looked = area > 0
        if looked.sum() < 0.05 * small.size:
            raise CloseupError("the overview photo shows too little of the work area to look for the paper in")
    level = cv2.threshold(small[looked].reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[0]
    on = (small > level) & looked
    if not on.any() or on.sum() == looked.sum():
        raise CloseupError("the overview photo is one even brightness: no sheet of paper stands out in it")
    contrast = float(small[on].mean() - small[looked & ~on].mean())
    if contrast < PAPER_CONTRAST:
        raise CloseupError("the paper does not stand out from the bed in the overview photo (the light and dark parts "
                           "differ by %.0f grey levels of 255, and %.0f are needed)" % (contrast, PAPER_CONTRAST))
    light = cv2.morphologyEx(on.astype(np.uint8), cv2.MORPH_OPEN, np.ones((PAPER_OPEN, PAPER_OPEN), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(light, connectivity=8)
    sizes = sorted(((int(stats[i, cv2.CC_STAT_AREA]), i) for i in range(1, count)), reverse=True)
    share = sizes[0][0] / float(looked.sum()) if sizes else 0.0
    if share < PAPER_SHARE[0]:
        raise CloseupError("no sheet of paper found in the overview photo (the largest light patch is %.0f %% of "
                           "the work area in it)" % (100 * share))
    if share > PAPER_SHARE[1]:
        raise CloseupError("nearly all of the work area in the overview photo is light (%.0f %%): the paper's edges "
                           "cannot be told from the bed" % (100 * share))
    if len(sizes) > 1 and sizes[1][0] > PAPER_SECOND * sizes[0][0]:
        raise CloseupError("there is more than one light patch in the overview photo, so which is the paper cannot be "
                           "told: take everything else off the bed")
    patch = (labels == sizes[0][1]).astype(np.uint8)
    contours = cv2.findContours(patch, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[-2]
    hull = cv2.convexHull(max(contours, key=cv2.contourArea))
    solid = sizes[0][0] / max(1.0, float(cv2.contourArea(hull)))
    if solid < PAPER_SOLID:
        raise CloseupError("the light patch in the overview photo is not the shape of a sheet of paper (it fills %.0f %% "
                           "of its own outline): glare, a shadow across it, or something lying on it" % (100 * solid))
    outline = cv2.approxPolyDP(hull, 0.003 * cv2.arcLength(hull, True), True).reshape(-1, 2).astype(float)
    h, w = small.shape
    edges = [name for name, off in (("left", outline[:, 0].min()), ("right", w - 1 - outline[:, 0].max()),
                                    ("top", outline[:, 1].min()), ("bottom", h - 1 - outline[:, 1].max())) if off <= 2.0]
    polygon = [[float((u + 0.5) * k - 0.5), float((v + 0.5) * k - 0.5)] for u, v in outline]
    return dict(polygon=polygon, edges=edges, contrast=contrast, share=share)


# -- the fixed USB bed camera (bedcam.py) ---------------------------------------------------
def undistort_points(px, K, dist, P=None):
    """Pixels (N, 2) with the lens distortion taken out: normalised camera coordinates, or
    pixels again with camera matrix P (P = K keeps the photo's scale)."""
    np, cv2 = _np(), _cv()
    pts = np.asarray(px, np.float64).reshape(-1, 1, 2)
    out = cv2.undistortPoints(pts, np.asarray(K, np.float64), np.asarray(dist, np.float64),
                              P=None if P is None else np.asarray(P, np.float64))
    return out.reshape(-1, 2)


def _cross_template(px_per_mm, arm_mm, sigma=1.2):
    np, cv2 = _np(), _cv()
    r = int(round((arm_mm + 1.5) * px_per_mm))
    a = int(round(arm_mm * px_per_mm))
    t = np.zeros((2 * r + 1, 2 * r + 1), np.float32)
    t[r, r - a:r + a + 1] = 1.0
    t[r - a:r + a + 1, r] = 1.0
    return cv2.GaussianBlur(t, (0, 0), sigma)


def find_cross(img, uv, px_per_mm, search_mm=15.0, arm_mm=8.0):
    """A burned cross (arms arm_mm from its centre) in a coarse photo (the bed camera, about
    2 px/mm, where a burned line is under a pixel wide): the best match of a cross shape to the
    photo's darkness within search_mm of uv, then the darkness-weighted centre over the arms.
    Returns (u, v, score) with score the match (0 to 1), or None if the window is off the photo.
    On the real bed camera (2026-11-21) it repeats to about 1 px between frames."""
    np, cv2 = _np(), _cv()
    g = gray(img)
    dark = cv2.GaussianBlur(g, (0, 0), 3.0 * px_per_mm) - g        # darker than the paper round it
    t = _cross_template(px_per_mm, arm_mm)
    r = t.shape[0] // 2
    s = int(round(search_mm * px_per_mm))
    u0, v0 = int(round(uv[0])), int(round(uv[1]))
    y0, y1 = max(0, v0 - s - r), min(g.shape[0], v0 + s + r + 1)
    x0, x1 = max(0, u0 - s - r), min(g.shape[1], u0 + s + r + 1)
    win = dark[y0:y1, x0:x1]
    if win.shape[0] < t.shape[0] or win.shape[1] < t.shape[1]:
        return None
    match = cv2.matchTemplate(win, t, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(match)
    pu, pv = x0 + loc[0] + r, y0 + loc[1] + r
    a = int(round(arm_mm * px_per_mm))
    yy, xx = np.mgrid[-a:a + 1, -a:a + 1]
    u, v = float(pu), float(pv)
    for _ in range(4):
        if pv - a < 0 or pu - a < 0 or pv + a + 1 > g.shape[0] or pu + a + 1 > g.shape[1]:
            break
        c = cv2.GaussianBlur(dark[pv - a:pv + a + 1, pu - a:pu + a + 1], (0, 0), 1.0)
        w = np.clip(c - 0.5 * c.max(), 0, None)
        if w.sum() <= 0:
            break
        du, dv = float((w * xx).sum() / w.sum()), float((w * yy).sum() / w.sum())
        u, v = pu + du, pv + dv
        if abs(du) < 0.5 and abs(dv) < 0.5:
            break
        pu, pv = int(round(u)), int(round(v))
    return u, v, float(score)
