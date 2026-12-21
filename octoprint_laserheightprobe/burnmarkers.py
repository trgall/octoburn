# coding=utf-8
"""Burned ArUco markers for lining the camera up with the laser: the file to burn, and the
markers found in what LightBurn burned.

Stage B of the camera calibration ties the camera to the beam from marks the beam itself made.
Crosses give one point each (crosses.py). A burned marker gives four corners, an id that says
which marker a photo shows, and a side whose length checks the camera's scale. svg() draws the
markers to import into LightBurn and burn on a Fill layer; find() picks the markers out of the
last flat burn's laser-on lines (burns.BurnTracker), wherever they were dragged and at whatever
size they were burned. The plugin only reads what LightBurn burned: nothing here arms or fires.

How a marker is found in the burned lines:
- The lines are grouped into separate burned areas (lines within JOIN_MM of each other, or
  inside another area's bounds, are one area).
- A marker has a black border all round, so the extreme laser-on points of its area are its outer
  edges: the area's bounds are the marker's outline, and its four corners.
- The area must be filled (FILL_MIN mm of line per mm2), square (the sides equal within
  SQUARE_TOL mm + SQUARE_SHARE: a fill's first and last scan lines may each sit up to one line
  interval inside the drawn edge, so the side across the scan lines can be two intervals short)
  and SIZE_MIN to SIZE_MAX mm across (at SIZE_MAX the marker still fits in the calibration
  photos taken 15 mm off-centre from the lowest height).
- It must lie square to X and Y. A turned marker filled with level scan lines has bounds larger
  than the marker, so its corners would be wrong: the convex hull of the line ends covers less
  than HULL_SQUARE of the bounds then (a turn of 0.15 degrees and more is seen; less than that
  moves a 16 mm marker's corners by under 0.04 mm) and the area is refused.
- The burned line length in the middle of each of the 6 x 6 cells, against the border cells',
  says which cells are black, whichever way the fill's lines run (along X, along Y, both,
  at an angle, or as offset outlines) and with or without an outline pass. The 4 x 4 inner
  cells are looked up in DICT_4X4_250 in all four quarter turns.

Corner order is ArUco's, as markers.py keeps it: the marker's own top-left, top-right,
bottom-right, bottom-left as drawn, so a marker turned by quarter turns in LightBurn still has
its corners matched to the camera's.

Physical limits, stated and not corrected:
- The burned edge lies about half a beam width outside the end of the stroke. That is the same
  on all four sides, so a marker's centre is not moved and its side reads a little large in
  the photo (the scale check allows for it).
- Scanning in one direction only, with a laser that switches on or off late, would move every
  edge the same way along the scan and so bias the result along that axis. Bidirectional
  scanning (LightBurn's default) has the lag on both sides alike. Neither is measured here.

Plain Python, no numpy, no OpenCV, no OctoPrint. The dictionary's bit patterns are a table
(tests/test_burnmarkers.py checks it against OpenCV's).
"""
from __future__ import absolute_import, division

import math

from . import crosses

DICTIONARY = "DICT_4X4_250"
CELLS = 6                          # across a marker: 4 cells of bits inside a black border one cell wide
IDS = tuple(range(240, 250))       # kept for this purpose: no printed sheet of the project uses them
FILE_IDS = IDS[:4]                 # the markers in the file
SIDE = 16.0                        # mm: the file's markers, border included
PITCH = 60.0                       # mm between the file's markers' centres (2 x 2)
SIZE_MIN, SIZE_MAX = 8.0, 30.0     # mm: a burned marker's side
SQUARE_TOL, SQUARE_SHARE = 0.6, 0.01   # the two sides may differ by this many mm plus this share of the side
JOIN_MM = 1.0                      # burned lines this close are one area (a fill's lines are 0.3 mm apart at most)
FILL_MIN = 1.0                     # mm of burned line per mm2: a filled area (lines 0.3 mm apart give 1.8 and more)
HULL_SQUARE = 0.995                # the line ends' convex hull covers this share of the bounds: lying square to X and Y
QUIET_SHARE, QUIET_MIN = 0.25, 3.0     # nothing else burned within this share of the side (or mm) of a marker
CELL_INSET = 0.15                  # the outer share of each cell left out of its reading (an outline pass runs there)
CELL_BLACK, CELL_WHITE = 0.6, 0.4  # a cell burned this much of a border cell is black; this little, white
NEED = 3                           # markers needed (4 recommended), as for the crosses
SPREAD_MIN = crosses.SPREAD_MIN    # mm between the two markers farthest apart, at least
OFF_LINE_MIN = crosses.OFF_LINE_MIN    # mm: at least one marker this far off the line through those two

NOT_MARKERS = ("a marker is a filled square %g to %g mm across lying square to X and Y, burned from the "
               "markers' file on a Fill layer, with nothing else burned within a quarter of its side"
               % (SIZE_MIN, SIZE_MAX))

# DICT_4X4_250: each marker's 4 x 4 inner cells, row by row from its top-left, 1 = white
BITS = (
    0xB532, 0x0F9A, 0x332D, 0x9946, 0x549E, 0x79CD, 0x9E2E, 0xC4F2, 0xFEDA, 0xCF56,
    0xF991, 0x11A7, 0x0EB7, 0x2A0F, 0x24B1, 0x263E, 0x4665, 0x6600, 0x6C5E, 0x76AF,
    0x868B, 0xB02B, 0xCCD5, 0xDD82, 0xFE47, 0x9471, 0xACE4, 0xA554, 0x2123, 0x346F,
    0x4415, 0x57B2, 0x9ECF, 0xF0CB, 0x08AE, 0x0929, 0x1875, 0x04FF, 0x0DF6, 0x1C5A,
    0x1718, 0x2A28, 0x328C, 0x38B2, 0x24E8, 0x2EEB, 0x2D3F, 0x4B64, 0x502E, 0x5013,
    0x5194, 0x5568, 0x5D41, 0x5F97, 0x6801, 0x6867, 0x6124, 0x61E9, 0x6B12, 0x6FE5,
    0x67DF, 0x7E1B, 0x80A0, 0x8344, 0x8BA2, 0x937A, 0x846C, 0x852A, 0x859C, 0x9C89,
    0x9FA1, 0xBB7C, 0xBC04, 0xB65B, 0xBFC8, 0xB7AB, 0xCA1F, 0xC962, 0xD958, 0xD3D5,
    0xCC98, 0xC7A0, 0xC537, 0xE95D, 0xF925, 0xFBBB, 0xEE2A, 0xF74D, 0x3575, 0x8AAD,
    0x7617, 0x0ACF, 0x064B, 0x2DC1, 0x49D8, 0x43F4, 0x4F36, 0x4FD3, 0x69E4, 0x70C7,
    0x7A6E, 0xB4EA, 0xED4F, 0xFCE7, 0xFEA6, 0x0025, 0x0043, 0x0A88, 0x0A86, 0x026F,
    0x001C, 0x0097, 0x0837, 0x0A31, 0x09C6, 0x0B01, 0x09FB, 0x0B58, 0x1082, 0x182D,
    0x1078, 0x1073, 0x1274, 0x12B1, 0x1AF9, 0x1306, 0x0C0E, 0x0CF1, 0x0433, 0x0C9F,
    0x0EF2, 0x0EFD, 0x074C, 0x0FA4, 0x072F, 0x05B5, 0x0F91, 0x07DB, 0x1EE4, 0x1439,
    0x1D80, 0x15C8, 0x1F8B, 0x15BA, 0x1DB1, 0x2080, 0x28E9, 0x22A2, 0x2853, 0x2AF0,
    0x22F7, 0x2940, 0x2146, 0x29B9, 0x2B9C, 0x2BB2, 0x38CA, 0x382E, 0x3007, 0x38E7,
    0x3A49, 0x3A65, 0x325D, 0x3B88, 0x391D, 0x3BD3, 0x2647, 0x2780, 0x2FAA, 0x2D14,
    0x25DE, 0x2553, 0x2F77, 0x3448, 0x3CA8, 0x3C41, 0x340D, 0x34FB, 0x369A, 0x3DE0,
    0x356A, 0x3D09, 0x3DED, 0x3FC4, 0x3F6C, 0x37CE, 0x3D5C, 0x3D76, 0x37B0, 0x3F17,
    0x3FFF, 0x48E5, 0x4268, 0x4A2D, 0x4160, 0x4951, 0x41DD, 0x4BDF, 0x584F, 0x5A48,
    0x5816, 0x505D, 0x5AFA, 0x5AB5, 0x5123, 0x5B8A, 0x5919, 0x5135, 0x4C69, 0x46C1,
    0x4E0B, 0x445F, 0x4E59, 0x4D83, 0x4D7D, 0x47D8, 0x4773, 0x5C85, 0x5E44, 0x562B,
    0x5CBB, 0x55C3, 0x5F6E, 0x5FEB, 0x5D12, 0x555E, 0x6270, 0x6215, 0x61C2, 0x6B20,
    0x6345, 0x6B5C, 0x6B5B, 0x780C, 0x7ACF, 0x787F, 0x7980, 0x71E5, 0x7174, 0x79B6,
    0x71D3, 0x7B33, 0x646A, 0x66A8, 0x6EA7, 0x6E91, 0x6522, 0x6DCB, 0x678D, 0x6D31,
)


# -- the dictionary ----------------------------------------------------------------------------

def inner(marker_id):
    """A marker's 4 x 4 inner cells as rows of 0 / 1 (1 = white), from its own top-left."""
    if not (isinstance(marker_id, int) and 0 <= marker_id < len(BITS)):
        raise ValueError("%s has no marker %r (0 to %d)" % (DICTIONARY, marker_id, len(BITS) - 1))
    value = BITS[marker_id]
    return [[(value >> (15 - 4 * r - c)) & 1 for c in range(4)] for r in range(4)]


def black(marker_id):
    """The whole marker as CELLS x CELLS rows of True (burned) / False, border included."""
    bits = inner(marker_id)
    return [[not (0 < r < CELLS - 1 and 0 < c < CELLS - 1 and bits[r - 1][c - 1]) for c in range(CELLS)]
            for r in range(CELLS)]


def _turned(rows):
    """Rows of cells a quarter turn anticlockwise (as numpy.rot90)."""
    n = len(rows)
    return [[rows[c][n - 1 - r] for c in range(n)] for r in range(n)]


def _value(rows):
    return sum(bit << (15 - 4 * r - c) for r, row in enumerate(rows) for c, bit in enumerate(row))


_LOOKUP = {}


def lookup(rows):
    """(id, quarter turns anticlockwise) of 4 x 4 inner cells as they lie, or None when they are
    no marker of the dictionary in any quarter turn."""
    if not _LOOKUP:
        for marker_id in range(len(BITS)):
            cells = inner(marker_id)
            for turns in range(4):
                _LOOKUP.setdefault(_value(cells), (marker_id, turns))
                cells = _turned(cells)
    return _LOOKUP.get(_value(rows))


# -- the file to burn --------------------------------------------------------------------------

def outline(marker_id):
    """The black part of a marker as closed loops [[(x, y), ...], ...] in cells (0 to CELLS, y
    down from the marker's top): filled by the even-odd rule they give the marker, holes and
    the cells inside holes included. No two loops share an edge, so a fill never meets a seam
    and an outline pass follows only real edges."""
    cells = black(marker_id)

    def is_black(r, c):
        return 0 <= r < CELLS and 0 <= c < CELLS and cells[r][c]
    edges = {}                                   # start corner -> where the edges from it go, black on the right hand
    for r in range(CELLS):
        for c in range(CELLS):
            if not cells[r][c]:
                continue
            for (dr, dc), a, b in (((-1, 0), (c, r), (c + 1, r)), ((0, 1), (c + 1, r), (c + 1, r + 1)),
                                   ((1, 0), (c + 1, r + 1), (c, r + 1)), ((0, -1), (c, r + 1), (c, r))):
                if not is_black(r + dr, c + dc):
                    edges.setdefault(a, []).append(b)
    loops = []
    while edges:
        start = sorted(edges)[0]
        loop, at, heading = [start], start, None
        while True:
            options = edges[at]
            pick = options[0]
            if heading is not None and len(options) > 1:
                # two cells touching at this corner: keep round the same cell (turn right)
                right = (at[0] - heading[1], at[1] + heading[0])
                pick = right if right in options else pick
            options.remove(pick)
            if not options:
                del edges[at]
            heading, at = (pick[0] - at[0], pick[1] - at[1]), pick
            if at == start:
                break
            loop.append(at)
        # only the corners: points in the middle of a straight run are left out
        n = len(loop)
        loops.append([p for i, p in enumerate(loop)
                      if (p[0] - loop[i - 1][0]) * (loop[(i + 1) % n][1] - p[1])
                      != (p[1] - loop[i - 1][1]) * (loop[(i + 1) % n][0] - p[0])])
    return loops


def layout(ids=FILE_IDS, side=SIDE, pitch=PITCH):
    """Where the file's markers are: [(id, left, top)] in the file's mm (y down), two to a row."""
    return [(i, (n % 2) * pitch, (n // 2) * pitch) for n, i in enumerate(ids)]


def svg(ids=FILE_IDS, side=SIDE, pitch=PITCH):
    """The markers as an SVG at true size to import into LightBurn: each marker one black path
    of closed loops (shapes for a Fill layer), two to a row, pitch mm between centres. The page
    is just the markers: they may be dragged anywhere, and resized, as long as they stay square
    to X and Y; where and how large they were burned is read from the burn, not from this file."""
    _check_file(ids, side, pitch)
    side, pitch = float(side), float(pitch)
    places = layout(ids, side, pitch)
    width = max(left for _, left, _ in places) + side
    height = max(top for _, _, top in places) + side
    cell = side / CELLS
    lines = ['<svg xmlns="http://www.w3.org/2000/svg" width="%gmm" height="%gmm" viewBox="0 0 %g %g">'
             % (width, height, width, height),
             "<title>OctoBurn calibration markers: %s ids %s, %g mm across</title>"
             % (DICTIONARY, ", ".join(str(i) for i in ids), side)]
    for marker_id, left, top in places:
        d = " ".join("M " + " L ".join("%.4f %.4f" % (left + x * cell, top + y * cell) for x, y in loop) + " Z"
                     for loop in outline(marker_id))
        lines.append('<path id="marker-%d" d="%s" fill="#000000" fill-rule="evenodd" stroke="#000000" stroke-width="0.01"/>'
                     % (marker_id, d))
    return "\n".join(lines + ["</svg>", ""])


def rectangles(marker_id):
    """The black part of a marker as rectangles [(left, top, right, bottom), ...] in cells (y
    down from the marker's top) that touch and never overlap: runs of black cells along each
    row, joined downwards where the row below has the same run. Filled each by itself or all
    together, by any rule, they give the marker: nothing is burned twice and no hole depends on
    how the fill treats a shape inside another."""
    cells = black(marker_id)
    done, open_runs = [], {}
    for r in range(CELLS + 1):
        runs, c = set(), 0
        while r < CELLS and c < CELLS:
            if cells[r][c]:
                start = c
                while c < CELLS and cells[r][c]:
                    c += 1
                runs.add((start, c))
            else:
                c += 1
        for run in list(open_runs):
            if run not in runs:
                done.append((run[0], open_runs.pop(run), run[1], r))
        for run in runs:
            open_runs.setdefault(run, r)
    return sorted(done, key=lambda b: (b[1], b[0]))


# The file's layer: values to start from, not tested for a fill on any material. A fill puts more
# heat into the work than a line at the same power and speed, so they are set low.
LAYER = dict(name="OctoBurn markers", power=20.0, speed_mm_min=3000.0, interval=0.1)
LBRN2_AT = (100.0, 130.0)          # LightBurn mm: the bottom-left of the file's markers (they are dragged from there)


def lbrn2(ids=FILE_IDS, side=SIDE, pitch=PITCH, at=LBRN2_AT, layer=None):
    """The markers as a LightBurn project (.lbrn2): the same markers as svg(), on one layer
    already set to Fill (LightBurn's "Scan"), bidirectional, with LAYER's starting values. Each
    marker is a group of rectangles that touch and never overlap (rectangles()), in LightBurn mm
    with Y up, its top row at the high-Y side. The structure follows the files LightBurn 2
    itself opens (LightBurnProject, CutSetting, Shape with VertList and PrimList)."""
    layer = dict(LAYER, **(layer or {}))
    _check_file(ids, side, pitch)
    cell = float(side) / CELLS
    height = max(top for _, _, top in layout(ids, side, pitch)) + side
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<LightBurnProject AppVersion="2.0.00" FormatVersion="1" MaterialHeight="0" MirrorX="False" MirrorY="False">',
           '    <Thumbnail Source=""/>',
           '    <CutSetting type="Scan">',
           '        <index Value="0"/>',
           '        <name Value="%s"/>' % layer["name"],
           '        <minPower Value="%g"/>' % layer["power"],
           '        <maxPower Value="%g"/>' % layer["power"],
           '        <maxPower2 Value="%g"/>' % layer["power"],
           '        <speed Value="%g"/>' % (layer["speed_mm_min"] / 60.0),       # the file keeps mm/s
           '        <interval Value="%g"/>' % layer["interval"],
           '        <bidir Value="1"/>',
           '        <crossHatch Value="0"/>',
           '        <numPasses Value="1"/>',
           '        <priority Value="0"/>',
           '    </CutSetting>']
    for marker_id, left, top in layout(ids, side, pitch):
        out.append('    <Shape Type="Group"><XForm>1 0 0 1 0 0</XForm><Children>')
        for c0, r0, c1, r1 in rectangles(marker_id):
            x0, x1 = at[0] + left + c0 * cell, at[0] + left + c1 * cell
            y0, y1 = at[1] + height - top - r1 * cell, at[1] + height - top - r0 * cell
            verts = "".join("V%.4f %.4fc0x1c1x1" % p for p in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)))
            out.append('        <Shape Type="Path" CutIndex="0"><XForm>1 0 0 1 0 0</XForm><VertList>%s</VertList>'
                       '<PrimList>L0 1L1 2L2 3L3 0</PrimList></Shape>' % verts)
        out.append('    </Children></Shape>')
    notes = ("OctoBurn calibration markers (%s ids %s, %g mm across). The layer's power, speed and interval are "
             "untested starting values: try them on scrap of the same material first. Keep the markers square to "
             "X and Y." % (DICTIONARY, ", ".join(str(i) for i in ids), side))
    out.append('    <Notes ShowOnLoad="0" Notes="%s"/>' % notes)
    out.append('</LightBurnProject>')
    return "\n".join(out) + "\n"


def _check_file(ids, side, pitch):
    side, pitch = float(side), float(pitch)
    if not ids or len(set(ids)) != len(ids):
        raise ValueError("the markers' file needs one or more different ids")
    if not SIZE_MIN <= side <= SIZE_MAX:
        raise ValueError("a marker's side must be %g to %g mm" % (SIZE_MIN, SIZE_MAX))
    if pitch < side * (1.0 + 2.0 * QUIET_SHARE):
        raise ValueError("markers %g mm across need their centres %g mm or more apart" % (side, side * (1.0 + 2.0 * QUIET_SHARE)))


# -- the markers in a burn ---------------------------------------------------------------------

def _hull(points):
    """The convex hull of points, anticlockwise (Andrew's monotone chain)."""
    points = sorted(set(points))
    if len(points) < 3:
        return points

    def half(seq):
        out = []
        for p in seq:
            while len(out) >= 2 and ((out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                                     - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]
    return half(points) + half(reversed(points))


def _area(polygon):
    n = len(polygon)
    return abs(sum(polygon[i][0] * polygon[(i + 1) % n][1] - polygon[(i + 1) % n][0] * polygon[i][1]
                   for i in range(n))) / 2.0


def _areas(segments):
    """The burned lines grouped into separate areas: [[segment, ...], ...]. Lines that come
    within JOIN_MM of each other are one area, and so is an area lying inside (or across) the
    bounds of another: a marker's inner cells stand clear of its border."""
    parent = {}

    def root(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    def join(a, b):
        a, b = root(a), root(b)
        if a != b:
            parent[b] = a
    first = []
    for x0, y0, x1, y1 in segments:
        steps = int(math.hypot(x1 - x0, y1 - y0) / JOIN_MM) + 1
        cells = [(int(math.floor((x0 + (x1 - x0) * n / steps) / JOIN_MM)),
                  int(math.floor((y0 + (y1 - y0) * n / steps) / JOIN_MM))) for n in range(steps + 1)]
        for cell in cells:
            parent.setdefault(cell, cell)
            join(cells[0], cell)
        first.append(cells[0])
    for i, j in list(parent):
        for near in ((i + 1, j - 1), (i + 1, j), (i + 1, j + 1), (i, j + 1)):
            if near in parent:
                join((i, j), near)
    groups = {}
    for cell, s in zip(first, segments):
        groups.setdefault(root(cell), []).append(s)
    areas = [dict(lines=lines, box=_box(lines)) for lines in groups.values()]
    merged = True
    while merged:                                # an area inside or across another's bounds is part of it
        merged = False
        for i, a in enumerate(areas):
            for b in areas[i + 1:]:
                if (a["box"][0] <= b["box"][2] and b["box"][0] <= a["box"][2]
                        and a["box"][1] <= b["box"][3] and b["box"][1] <= a["box"][3]):
                    a["lines"] += b["lines"]
                    a["box"] = _box(a["lines"])
                    areas.remove(b)
                    merged = True
                    break
            if merged:
                break
    return areas


def _box(lines):
    return [min(min(s[0], s[2]) for s in lines), min(min(s[1], s[3]) for s in lines),
            max(max(s[0], s[2]) for s in lines), max(max(s[1], s[3]) for s in lines)]


def _clipped(s, x0, y0, x1, y1):
    """The length of the part of a line inside a box (Liang-Barsky)."""
    dx, dy = s[2] - s[0], s[3] - s[1]
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, s[0] - x0), (dx, x1 - s[0]), (-dy, s[1] - y0), (dy, y1 - s[1])):
        if p == 0:
            if q < 0:
                return 0.0
        elif p < 0:
            t0 = max(t0, q / p)
        else:
            t1 = min(t1, q / p)
    return max(0.0, t1 - t0) * math.hypot(dx, dy)


def _cells(lines, box):
    """How much line was burned in the middle of each cell of a marker with these bounds:
    CELLS x CELLS rows from the top (the high Y side, as LightBurn shows it), in mm."""
    w, h = (box[2] - box[0]) / CELLS, (box[3] - box[1]) / CELLS
    burned = [[0.0] * CELLS for _ in range(CELLS)]
    for s in lines:
        c0 = max(0, int((min(s[0], s[2]) - box[0]) / w))
        c1 = min(CELLS - 1, int((max(s[0], s[2]) - box[0]) / w))
        r0 = max(0, int((box[3] - max(s[1], s[3])) / h))
        r1 = min(CELLS - 1, int((box[3] - min(s[1], s[3])) / h))
        for r in range(r0, r1 + 1):
            for c in range(c0, c1 + 1):
                burned[r][c] += _clipped(s, box[0] + (c + CELL_INSET) * w, box[3] - (r + 1 - CELL_INSET) * h,
                                         box[0] + (c + 1 - CELL_INSET) * w, box[3] - (r + CELL_INSET) * h)
    return burned


def _read(lines, box):
    """(id, quarter turns, how clear the cells are (0 to 1)) of the marker with these bounds, or
    (None, why not)."""
    burned = _cells(lines, box)
    border = sorted(burned[r][c] for r in range(CELLS) for c in range(CELLS)
                    if r in (0, CELLS - 1) or c in (0, CELLS - 1))
    full = border[len(border) // 2]
    if full <= 0.0:
        return None, "its border is not burned"
    share = [[v / full for v in row] for row in burned]
    flat = [v for row in share for v in row]
    if any(CELL_WHITE < v < CELL_BLACK for v in flat):
        return None, "some of its cells are only partly burned"
    dark = [[v >= CELL_BLACK for v in row] for row in share]
    if not all(dark[r][c] for r in range(CELLS) for c in range(CELLS) if r in (0, CELLS - 1) or c in (0, CELLS - 1)):
        return None, "its border is not black all round"
    bits = [[0 if dark[r][c] else 1 for c in range(1, CELLS - 1)] for r in range(1, CELLS - 1)]
    hit = lookup(bits)
    if hit is None:
        mirrored = lookup([row[::-1] for row in bits])
        return None, ("it reads as a mirrored marker: burn it as the file draws it, not flipped" if mirrored else
                      "its cells are no marker of %s" % DICTIONARY)
    clear = min(min(1.0, abs(v - 0.5) / 0.5) for v in flat)
    return hit + (round(clear, 2),), None


def _turn(hull, box):
    """(angle in degrees, side in mm) of a filled square that is turned from lying along X and
    Y, from the hull of its line ends and its bounds; None when the hull fills its bounds (not
    turned) or is no turned square. The angle is the one at which a box round the hull is
    smallest; the hull must then fill that box and the box be square."""
    w, h = box[2] - box[0], box[3] - box[1]
    cover = _area(hull)
    if cover >= HULL_SQUARE * w * h:
        return None

    def boxed(degrees):
        ca, sa = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
        us, vs = [x * ca + y * sa for x, y in hull], [y * ca - x * sa for x, y in hull]
        return max(us) - min(us), max(vs) - min(vs)
    best, step = 0.0, 1.0
    for _ in range(3):                           # to a degree, then a tenth, then a hundredth
        around = [best + step * n for n in range(-45 if step == 1.0 else -10, 46 if step == 1.0 else 11)]
        best = min(around, key=lambda d: boxed(d)[0] * boxed(d)[1])
        step /= 10.0
    u, v = boxed(best)
    if abs(best) < 0.05 or cover < 0.97 * u * v or abs(u - v) > SQUARE_TOL + SQUARE_SHARE * max(u, v):
        return None
    return abs(best), (u + v) / 2.0


def _gap(a, b):
    """The clear distance between two boxes, mm (0 when they touch or overlap)."""
    return math.hypot(max(0.0, a[0] - b[2], b[0] - a[2]), max(0.0, a[1] - b[3], b[1] - a[3]))


def find(segments):
    """The markers among burned lines [[x0, y0, x1, y1], ...] in LightBurn mm: dict(markers, bad,
    other).

    markers: [dict(id, corners, x, y, side, width, height, turns, clear)], sorted by Y then X.
    corners are the four outer corners in ArUco's order (the marker's own top-left, top-right,
    bottom-right, bottom-left); x, y the centre; side the mean of width and height; turns the
    quarter turns anticlockwise it lies at; clear how far the least clear cell is from the
    black / white line (1: every cell wholly burned or not at all).
    bad: sentences about burned areas that look like a marker and cannot be used (turned, too
    close to something else, not readable). other: the number of burned areas that are neither.
    Checks nothing about how many markers there are or where: usable() does."""
    lines = []
    for s in segments:
        s = tuple(float(v) for v in s[:4])
        if math.hypot(s[2] - s[0], s[3] - s[1]) > 1e-6:
            lines.append(s)
    out = dict(markers=[], bad=[], other=0)
    areas = _areas(lines)
    found = []
    for area in areas:
        box = area["box"]
        w, h = box[2] - box[0], box[3] - box[1]
        where = "(%g, %g)" % (round((box[0] + box[2]) / 2.0, 1), round((box[1] + box[3]) / 2.0, 1))
        hull = _hull([p for s in area["lines"] for p in ((s[0], s[1]), (s[2], s[3]))])
        cover = _area(hull) if len(hull) >= 3 else 0.0
        length = sum(math.hypot(s[2] - s[0], s[3] - s[1]) for s in area["lines"])
        square = abs(w - h) <= SQUARE_TOL + SQUARE_SHARE * max(w, h) and SIZE_MIN <= max(w, h) <= SIZE_MAX
        if cover <= 0.0 or length < FILL_MIN * cover:
            if square and cover >= HULL_SQUARE * w * h:
                out["bad"].append("the square %.1f mm across at %s was burned as an outline, not filled: put the markers' "
                                  "layer in Fill mode" % (max(w, h), where))
            else:
                out["other"] += 1
            continue
        turned = _turn(hull, box)
        if turned is not None:
            if SIZE_MIN <= turned[1] <= SIZE_MAX:
                out["bad"].append("the filled square at %s is turned by about %.*f degrees: a marker must lie square to X "
                                  "and Y (quarter turns are fine), so set its rotation back to 0"
                                  % (where, 0 if turned[0] >= 2 else 1, turned[0]))
            else:
                out["other"] += 1
            continue
        if not square or cover < HULL_SQUARE * w * h:        # some other filled shape
            out["other"] += 1
            continue
        hit, why = _read(area["lines"], box)
        if hit is None:
            out["bad"].append("the filled square %.1f mm across at %s is not a marker that can be read: %s"
                              % (max(w, h), where, why))
            continue
        marker_id, turns, clear = hit
        own = [(box[0], box[3]), (box[2], box[3]), (box[2], box[1]), (box[0], box[1])]    # as it lies: from the top-left, clockwise
        found.append((area, dict(
            id=marker_id, corners=[[round(v, 3) for v in own[(i - turns) % 4]] for i in range(4)],
            x=round((box[0] + box[2]) / 2.0, 3), y=round((box[1] + box[3]) / 2.0, 3),
            side=round((w + h) / 2.0, 3), width=round(w, 3), height=round(h, 3), turns=turns, clear=clear)))
    for area, marker in found:
        quiet = max(QUIET_MIN, QUIET_SHARE * marker["side"])
        near = min([_gap(area["box"], b["box"]) for b in areas if b is not area] or [quiet])
        if near < quiet:
            out["bad"].append("marker %d at (%g, %g) has something else burned %.1f mm from it: leave %g mm or more clear "
                              "all round, or the camera cannot pick it out"
                              % (marker["id"], round(marker["x"], 1), round(marker["y"], 1), near, round(quiet, 1)))
        else:
            out["markers"].append(marker)
    out["markers"].sort(key=lambda m: (m["y"], m["x"]))
    return out


def ids_text(markers):
    """"240, 241 and 242" for a message."""
    said = [str(m["id"]) for m in markers]
    return said[0] if len(said) == 1 else ", ".join(said[:-1]) + " and " + said[-1]


def usable(record):
    """What the last burn's record gives the markers step: dict(markers, why, notes, other,
    attempt).

    markers: find()'s markers when the burn was a usable set, else [] with why saying, in plain
    words, what is wrong with it. notes: things to tell the user about a usable set. attempt:
    the burn had markers, or areas that look like markers, in it (so why is about markers and
    worth showing even when the burn is no set of crosses either)."""
    out = dict(markers=[], why=None, notes=[], other=0, attempt=False)
    if not record:
        out["why"] = "no burn sent from LightBurn has been recorded yet"
        return out
    if record.get("mode") != "flat":
        out["why"] = "the last burn was a %s job, and the markers are burned in flat mode" % (record.get("mode") or "?")
        return out
    if record.get("segments_full"):
        out["why"] = ("the last burn has more than %d burned lines, too many to be kept: burn the markers by themselves, "
                      "with the fill's lines 0.05 mm or more apart" % (record.get("lines_max") or len(record.get("segments") or [])))
        return out
    found = find(record.get("segments") or [])
    markers = found["markers"]
    out["other"] = found["other"]
    out["attempt"] = bool(markers or found["bad"])
    if found["bad"]:
        out["why"] = found["bad"][0] + ("" if len(found["bad"]) == 1 else " (and %d more like it)" % (len(found["bad"]) - 1))
        return out
    if not markers:
        out["why"] = "the last burn has no marker in it (%s)" % NOT_MARKERS
        return out
    twice = sorted(set(m["id"] for m in markers if sum(1 for n in markers if n["id"] == m["id"]) > 1))
    if twice:
        same = [m for m in markers if m["id"] == twice[0]]
        out["why"] = ("marker %d was burned %d times, at %s: the photos tell the markers apart by their ids, so burn each "
                      "marker of the file once" % (twice[0], len(same), crosses.places(same)))
        return out
    if len(markers) < NEED:
        out["why"] = ("the last burn has only %d marker%s (id %s, at %s): at least %d are needed, and 4 are better"
                      % (len(markers), "" if len(markers) == 1 else "s", ids_text(markers), crosses.places(markers), NEED))
        return out
    far, off = crosses.spread([(m["x"], m["y"]) for m in markers])
    if far < SPREAD_MIN:
        out["why"] = ("the last burn's markers are all within %.0f mm of each other: spread them out, at least %g mm "
                      "between the centres of the two farthest apart" % (far, SPREAD_MIN))
        return out
    if off < OFF_LINE_MIN:
        out["why"] = ("the last burn's markers are all on one line (within %.0f mm of it): put at least one %g mm or "
                      "more to the side, such as the corners of a box" % (off, OFF_LINE_MIN))
        return out
    out["markers"] = markers
    if record.get("alarm") or record.get("stopped"):
        out["notes"].append("That burn %s, so a marker may be unfinished: look at the paper before photographing"
                            % ("ended in an alarm" if record.get("alarm") else "was stopped before it finished"))
    if len(markers) == NEED:
        out["notes"].append("Only %d markers: it works, and 4 give a better check" % NEED)
    return out


def off_paper(polygon, markers, margin=2.0):
    """The markers that do not lie wholly on the paper: a corner is less than margin mm inside
    its edge (or outside it)."""
    return [m for m in markers if min(crosses.inside(polygon, x, y) for x, y in m["corners"]) < margin]
