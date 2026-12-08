# coding=utf-8
"""The Snapmaker 2.0's 3D-printing bed mesh: read it, judge it, describe it, compare it, keep it.

What the firmware does (SM2-4.7.2; github.com/Snapmaker/Snapmaker2-Controller, tag v4.7.2):

- It keeps ONE mesh, up to 11 x 11 nodes. A node's value is the ABSOLUTE machine Z at which the
  nozzle touches the bed there (on an A350 with the quick-swap kit fitted about 23 mm while the
  touchscreen's Quick Swap Kit setting is off and about 8 mm with it on; 9 without the kit), not a
  small correction (Marlin/src/feature/bedlevel/abl/abl.cpp:548-553, Marlin/Configuration.h:1263).
  No temperature is stored with it.
- When it finds a laser or CNC head it overwrites every node with 50.0 and saves that to flash
  (snapmaker/src/module/module_base.cpp:311-330). A machine never levelled since a reset has 9.0
  everywhere. With the print head back, G28 turns levelling on with that flat mesh
  (Marlin/src/gcode/calibrate/G28.cpp:490-495): a print from OctoPrint would run far above the bed,
  and nothing tells OctoPrint.
- `M420 V` prints the mesh with 3 decimals, one row per Y index starting at the FRONT (J0), columns
  left to right, then a subdivided grid that is not the measured one. `M503` prints the same nodes
  as `G29 W I J Z` lines with 5 decimals (which cannot be loaded back: G29 W refuses |Z| > 10).
- `M421 I J Z` writes one node with no range check, in RAM only.
- Because the values are absolute, `M420 Z<h>` (fade) and `M420 C` (centre) are harmful, plain `G29`
  throws the Snapmaker grid away, `G1029 W` moves to absolute Z 13 (below a kit bed that reads 23)
  and `G27` parks outside the travel. screen() is the list of what must never be sent.

Grid convention everywhere in this module: grid[i][j], i along X (0 = left), j along Y (0 = front),
as gcode.bilinear_grid() returns it and heightmap.commands() writes it.

Plain Python: no numpy, no OctoPrint. The plugin class holds only the wiring.
"""
from __future__ import absolute_import, division

import json
import math
import os
import re
import tempfile
import threading
import time

from . import frame as machine_frame

# -- what the firmware's grid looks like ---------------------------------------------------------

GRID_MIN, GRID_MAX = 2, 11                 # nodes per side the firmware accepts (G1029 P)
# Where the probe SENSOR stands for the first node, and the spans the spacing is cut from, on the
# A350 (snapmaker/src/module/linear.cpp:638-649, abl.cpp:463-477). Logical coordinates, mm.
FIRST_NODE = (23.0, 24.0)
SPANS = (274.0, 304.0)
PLACEHOLDERS = {9.0: "the bed has not been levelled since the firmware's settings were reset",
                50.0: "the firmware erased the print mesh when a laser or CNC head was fitted"}
EQUAL_MM = 0.0005                          # nodes this close are the same number in an M420 V printout
SAME_MM = 0.002                            # two meshes this close everywhere are the same mesh
READBACK_MM = 0.0015                       # a node written with 3 decimals reads back this close
NODE_MIN, NODE_MAX = 0.0, 60.0             # mm: a nozzle touch height outside this is not a bed
# The highest node less the lowest, over the whole mesh (not neighbours): above this the mesh is
# "suspect" and, with the guard on Hold, the print is cancelled. A bed that really spans more
# needs "Print anyway" every time (fixed).
RANGE_MAX = 3.0                            # mm: more than this between two nodes is not a levelled bed
RESTORE_MARGIN = 0.01                      # mm a stored node may lie outside the range noted when it was saved
TILT_NOTHING = 0.05                        # mm across the bed below which a tilt is not worth naming
STORE_FILE = "bed_meshes.json"
AUTO_KEEP = 5                              # automatic "what was there" copies kept
NAME_MAX, TEXT_MAX = 60, 400

_ROW_RE = re.compile(r"^\s*(\d+)((?:\s+[+-]?(?:\d+\.\d+|nan|inf))+)\s*$", re.IGNORECASE)
_LEVELLING_RE = re.compile(r"Bed Leveling (ON|OFF)")
_FADE_RE = re.compile(r"Fade Height\s*:?\s*(Off|-?\d+(?:\.\d+)?)", re.IGNORECASE)
_G29W_RE = re.compile(r"G29\s+W\s+I(\d+)\s+J(\d+)\s+Z([+-]?(?:\d+\.?\d*|nan|inf))", re.IGNORECASE)
_M420_RE = re.compile(r"\bM420\s+S([01])(?:\s+Z(-?\d+(?:\.\d+)?))?")
_WORD_RE = re.compile(r"([A-Z])\s*([+-]?\d*\.?\d*)")
_HEAT_BED_RE = re.compile(r"^\s*M(?:140|190)\b[^;]*?\b[SR]\s*(\d+(?:\.\d+)?)", re.IGNORECASE)
_VERSION_RE = re.compile(r"^(?:echo:)?\s*(Marlin\s+\S+)\s*$")


class MeshRefused(ValueError):
    """A stored mesh that must not be written to the printer, or a name that cannot be used."""


# -- which head -------------------------------------------------------------------------------

def head_kind(name):
    """"print", "laser", "cnc" or "other" for an M1006 toolhead name; None when it is not known.
    The single extruder reports "3DP". The dual extruder's name has not been seen here: anything
    with 3DP or EXTRUDER in it counts as a print head."""
    if not name:
        return None
    text = name.upper()
    if "LASER" in text:
        return "laser"
    if "3DP" in text or "EXTRUDER" in text:
        return "print"
    if "CNC" in text:
        return "cnc"
    return "other"


def is_print_head(name):
    return head_kind(name) == "print"


def firmware_version(lines):
    """"Marlin SM2-4.7.2" from an M1005 reply, or None."""
    for line in lines or []:
        match = _VERSION_RE.match(_plain(line))
        if match is not None:
            return match.group(1)
    return None


# -- reading -----------------------------------------------------------------------------------

def _plain(line):
    return line[5:].strip() if line.startswith("Recv:") else line.strip()


def _number(text):
    try:
        return float(text)
    except ValueError:
        return float("nan")


def _rect(cells):
    """grid[i][j] from {(i, j): z} when the cells fill a rectangle, else None."""
    if not cells:
        return None
    nx = max(i for i, _ in cells) + 1
    ny = max(j for _, j in cells) + 1
    if len(cells) != nx * ny:
        return None
    return [[cells[(i, j)] for j in range(ny)] for i in range(nx)]


def parse_m420(lines):
    """An `M420 V` reply as dict(grid, nx, ny, levelling, fade, invalid).

    grid is None when the reply holds no complete mesh. levelling is True, False or None (not
    said); fade is the fade height in mm, 0.0 for "OFF", None when not said. invalid: the firmware
    said "Invalid mesh". The subdivided grid that follows the measured one is ignored."""
    cells, reading, levelling, fade, invalid = {}, False, None, None, False
    for raw in lines or []:
        line = _plain(raw)
        if "Bilinear Leveling Grid" in line:
            reading, cells = True, {}
            continue
        if "Subdivided" in line:
            reading = False
            continue
        if "Invalid mesh" in line:
            invalid = True
        match = _LEVELLING_RE.search(line)
        if match is not None:
            levelling = match.group(1) == "ON"
            reading = False
        match = _FADE_RE.search(line)
        if match is not None:
            fade = 0.0 if match.group(1).lower() == "off" else float(match.group(1))
        if reading:
            match = _ROW_RE.match(line)
            if match is not None:
                j = int(match.group(1))
                for i, value in enumerate(match.group(2).split()):
                    cells[(i, j)] = _number(value)
    grid = _rect(cells)
    return dict(grid=grid, nx=len(grid) if grid else 0, ny=len(grid[0]) if grid else 0,
                levelling=levelling, fade=fade, invalid=invalid)


def parse_m503(lines):
    """The same dict from an `M503` reply: the `G29 W I J Z` lines and `M420 S<n> Z<fade>`."""
    cells, levelling, fade = {}, None, None
    for raw in lines or []:
        line = _plain(raw)
        match = _G29W_RE.search(line)
        if match is not None:
            cells[(int(match.group(1)), int(match.group(2)))] = _number(match.group(3))
            continue
        match = _M420_RE.search(line)
        if match is not None:
            levelling = match.group(1) == "1"
            if match.group(2) is not None:
                fade = float(match.group(2))
    grid = _rect(cells)
    return dict(grid=grid, nx=len(grid) if grid else 0, ny=len(grid[0]) if grid else 0,
                levelling=levelling, fade=fade, invalid=False)


def _values(grid):
    return [z for column in grid for z in column]


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def well_formed(grid):
    """True for a rectangular list of lists of numbers, 2 to 11 nodes per side."""
    if not isinstance(grid, list) or not (GRID_MIN <= len(grid) <= GRID_MAX):
        return False
    if not all(isinstance(column, list) for column in grid):
        return False
    ny = len(grid[0])
    if not (GRID_MIN <= ny <= GRID_MAX) or any(len(column) != ny for column in grid):
        return False
    return all(isinstance(z, (int, float)) and not isinstance(z, bool) for z in _values(grid))


def classify(grid):
    """(kind, why): "none" (no mesh), "placeholder" (every node the same number: 9, 50 or any other
    constant, which no measured bed gives), "suspect" (a node that is not a number or outside
    0..60 mm, or more than 3 mm between two nodes) or "real"."""
    if not grid or not well_formed(grid):
        return "none", "the printer reported no bed mesh"
    values = _values(grid)
    bad = [z for z in values if not _finite(z)]
    if bad:
        return "suspect", "%d of its %d nodes are not numbers" % (len(bad), len(values))
    low, high = min(values), max(values)
    if high - low <= EQUAL_MM:
        why = PLACEHOLDERS.get(round(low, 3), "a measured bed is never exactly flat")
        return "placeholder", "every node is %.3f: %s" % (low, why)
    if low < NODE_MIN or high > NODE_MAX:
        return "suspect", ("it has a node at %.3f mm, outside the %g to %g mm a nozzle can touch at"
                           % (low if low < NODE_MIN else high, NODE_MIN, NODE_MAX))
    if high - low > RANGE_MAX:
        return "suspect", ("its nodes differ by %.2f mm, more than the %g mm a levelled bed has"
                           % (high - low, RANGE_MAX))
    return "real", "a measured mesh"


# -- where the nodes are -----------------------------------------------------------------------

def node_positions(nx, ny=None, first=FIRST_NODE, spans=SPANS):
    """(xs, ys): where the probe sensor stood for each node, in logical mm.

    Assumption, from the firmware source and not measured on a machine: an A350 without the
    bracing kit, whose grid starts at logical (23, 24) and steps by int(274 / (n - 1)) in X and
    int(304 / (n - 1)) in Y (the integer division is the firmware's: 68 and 76 mm for 5 x 5).
    The nozzle is at sensor - (13, 19.15). Tilt, twist and bow depend only on the spacing."""
    ny = nx if ny is None else ny
    dx = float(int(spans[0] / (nx - 1))) if nx > 1 else 0.0
    dy = float(int(spans[1] / (ny - 1))) if ny > 1 else 0.0
    return ([first[0] + dx * i for i in range(nx)], [first[1] + dy * j for j in range(ny)])


# -- statistics --------------------------------------------------------------------------------

def _solve(matrix, vector):
    """Gaussian elimination with partial pivoting, for the six unknowns at most used here."""
    n = len(vector)
    rows = [list(matrix[r]) + [vector[r]] for r in range(n)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(rows[r][col]))
        if abs(rows[pivot][col]) < 1e-12:
            raise ValueError("singular")
        rows[col], rows[pivot] = rows[pivot], rows[col]
        for r in range(col + 1, n):
            factor = rows[r][col] / rows[col][col]
            for c in range(col, n + 1):
                rows[r][c] -= factor * rows[col][c]
    out = [0.0] * n
    for r in range(n - 1, -1, -1):
        out[r] = (rows[r][n] - sum(rows[r][c] * out[c] for c in range(r + 1, n))) / rows[r][r]
    return out


def _fit(columns, z):
    """Least squares: the coefficients and the residuals z - fit."""
    k = len(columns)
    normal = [[sum(a * b for a, b in zip(columns[r], columns[c])) for c in range(k)] for r in range(k)]
    rhs = [sum(a * b for a, b in zip(columns[r], z)) for r in range(k)]
    coefficients = _solve(normal, rhs)
    fitted = [sum(coefficients[c] * columns[c][n] for c in range(k)) for n in range(len(z))]
    return coefficients, [value - f for value, f in zip(z, fitted)]


def _rms(values):
    return math.sqrt(sum(v * v for v in values) / len(values)) if values else 0.0


def _centred(nx, ny, spans):
    """Per node, in grid[i][j] order: x and y in mm from the middle of the grid."""
    xs, ys = node_positions(nx, ny, spans=spans)
    cx, cy = (xs[0] + xs[-1]) / 2.0, (ys[0] + ys[-1]) / 2.0
    x = [xs[i] - cx for i in range(nx) for _ in range(ny)]
    y = [ys[j] - cy for _ in range(nx) for j in range(ny)]
    return x, y, (xs[-1] - xs[0], ys[-1] - ys[0])


def _as_grid(flat, nx, ny):
    return [[flat[i * ny + j] for j in range(ny)] for i in range(nx)]


def _corner(i_high, j_high):
    return "%s %s" % ("back" if j_high else "front", "right" if i_high else "left")


def statistics(grid, spans=SPANS):
    """The shape of a mesh whose nodes are all numbers. Lengths in mm.

    tilt_x, tilt_y: the best-fit plane's slope in mm per 100 mm (positive: higher to the right,
    higher to the back). tilt: which side or corner of that plane is highest and lowest and by how
    much. rms_plane, max_plane: what is left after the plane. twist: how far one corner leaves the
    plane of the other three after the tilt is gone (the x*y term times the grid's width and
    depth; positive: back right and front left high). bow_x, bow_y: how far the middle stands
    above the ends along X and along Y (negative: a dip). rms_shape, max_shape: what is left after
    plane, twist and bows. flat: the mesh with the plane removed, grid[i][j]."""
    nx, ny = len(grid), len(grid[0])
    z = _values(grid)
    x, y, (span_x, span_y) = _centred(nx, ny, spans)
    ones = [1.0] * len(z)
    plane, after_plane = _fit([ones, x, y], z)
    columns = [ones, x, y, [a * b for a, b in zip(x, y)]]
    with_x, with_y = nx >= 3, ny >= 3
    if with_x:
        mean = sum(a * a for a in x) / len(x)
        columns.append([a * a - mean for a in x])
    if with_y:
        mean = sum(b * b for b in y) / len(y)
        columns.append([b * b - mean for b in y])
    shape, after_shape = _fit(columns, z)
    bow_x = -shape[4] * (span_x / 2.0) ** 2 if with_x else None
    bow_y = -shape[5 if with_x else 4] * (span_y / 2.0) ** 2 if with_y else None
    low, high = min(z), max(z)
    at_low, at_high = z.index(low), z.index(high)
    rise_x, rise_y = plane[1] * span_x, plane[2] * span_y
    named_x, named_y = abs(rise_x) >= TILT_NOTHING, abs(rise_y) >= TILT_NOTHING
    if named_x and named_y:
        high_name, low_name = _corner(rise_x > 0, rise_y > 0), _corner(rise_x < 0, rise_y < 0)
    elif named_x:
        high_name, low_name = ("right", "left") if rise_x > 0 else ("left", "right")
    elif named_y:
        high_name, low_name = ("back", "front") if rise_y > 0 else ("front", "back")
    else:
        high_name = low_name = None
    drop = (abs(rise_x) if named_x else 0.0) + (abs(rise_y) if named_y else 0.0)
    return dict(
        nx=nx, ny=ny, min=low, max=high, range=high - low, mean=sum(z) / len(z),
        lowest=dict(i=at_low // ny, j=at_low % ny, z=low), highest=dict(i=at_high // ny, j=at_high % ny, z=high),
        spacing=[span_x / (nx - 1), span_y / (ny - 1)], span=[span_x, span_y],
        tilt_x=plane[1] * 100.0, tilt_y=plane[2] * 100.0,
        tilt=dict(high=high_name, low=low_name, mm=drop),
        rms_plane=_rms(after_plane), max_plane=max(abs(v) for v in after_plane),
        twist=shape[3] * span_x * span_y, bow_x=bow_x, bow_y=bow_y,
        rms_shape=_rms(after_shape), max_shape=max(abs(v) for v in after_shape),
        flat=_as_grid(after_plane, nx, ny))


def describe(stats):
    """The statistics in plain words, a list of sentences."""
    tilt = stats["tilt"]
    if tilt["high"] is None:
        first = "The bed has no tilt worth naming (under %g mm across it)." % TILT_NOTHING
        then = "It is flat to %.2f mm" % stats["rms_plane"]
    else:
        first = ("The bed is %.2f mm higher at the %s than at the %s (%+.2f mm per 100 mm left to right, "
                 "%+.2f front to back)." % (tilt["mm"], tilt["high"], tilt["low"], stats["tilt_x"], stats["tilt_y"]))
        then = "After removing that tilt it is flat to %.2f mm" % stats["rms_plane"]
    out = [first, "%s (rms; the node furthest off is %.2f mm away)." % (then, stats["max_plane"])]
    parts = []
    if abs(stats["twist"]) >= TILT_NOTHING:
        parts.append("a twist of %.2f mm (the %s corners are the high pair)"
                     % (abs(stats["twist"]), "back right and front left" if stats["twist"] > 0
                        else "back left and front right"))
    for bow, along in ((stats["bow_x"], "left to right"), (stats["bow_y"], "front to back")):
        if bow is not None and abs(bow) >= TILT_NOTHING:
            parts.append("a %s of %.2f mm %s" % ("bow up in the middle" if bow > 0 else "dip in the middle",
                                                 abs(bow), along))
    if parts:
        out.append("What is left is mostly %s; with that removed too, %.3f mm rms is left."
                   % (" and ".join(parts), stats["rms_shape"]))
    return out


def json_grid(grid):
    """The grid with anything that is not a finite number as None (JSON has no NaN)."""
    return [[z if _finite(z) else None for z in column] for column in grid] if grid else None


def summary(grid):
    """What the page shows for one mesh: its kind, why, the numbers and the words."""
    kind, why = classify(grid)
    out = dict(kind=kind, why=why, grid=json_grid(grid) if kind != "none" else None, stats=None, words=[])
    if kind == "real" or (kind == "suspect" and all(_finite(z) for z in _values(grid))):
        out["stats"] = statistics(grid)
        out["words"] = describe(out["stats"])
    return out


def one_line(reading, head=None):
    """The machine's mesh in one line, for the status strip and the log."""
    if not reading:
        return "The printer's bed mesh has not been read."
    grid = reading.get("grid")
    kind, why = classify(grid)
    if kind == "none":
        return "The printer reported no bed mesh%s." % (" (\"Invalid mesh\")" if reading.get("invalid") else "")
    size = "%d x %d" % (len(grid), len(grid[0]))
    state = "levelling %s" % {True: "ON", False: "OFF", None: "not reported"}[reading.get("levelling")]
    if reading.get("fade"):
        state += ", fade height %g mm (must be off)" % reading["fade"]
    if kind == "placeholder":
        text = "%s placeholder, not a levelled bed (%s)" % (size, why)
    elif kind == "suspect":
        text = "%s mesh that cannot be right: %s" % (size, why)
    else:
        stats = statistics(grid)
        text = ("%s levelled mesh: %.2f mm between the highest and lowest node, flat to %.2f mm once the tilt "
                "is removed" % (size, stats["range"], stats["rms_plane"]))
    return "%s; %s%s." % (text, state, ", %s fitted" % head if head else "")


# -- comparing ---------------------------------------------------------------------------------

def resample(grid, nx, ny=None, spans=SPANS):
    """The mesh read off at the node positions of an nx x ny grid, by bilinear interpolation
    (straight on past the outer nodes: grids of different sizes end a few mm apart)."""
    ny = nx if ny is None else ny
    from_x, from_y = node_positions(len(grid), len(grid[0]), spans=spans)
    to_x, to_y = node_positions(nx, ny, spans=spans)

    def cell(axis, value):
        k = 0
        while k < len(axis) - 2 and value > axis[k + 1]:
            k += 1
        return k, (value - axis[k]) / (axis[k + 1] - axis[k])

    out = []
    for x in to_x:
        i, u = cell(from_x, x)
        column = []
        for y in to_y:
            j, v = cell(from_y, y)
            column.append((1 - u) * (1 - v) * grid[i][j] + u * (1 - v) * grid[i + 1][j]
                          + (1 - u) * v * grid[i][j + 1] + u * v * grid[i + 1][j + 1])
        out.append(column)
    return out


def difference(a, b, spans=SPANS):
    """a minus b, node by node. A b of another grid size is resampled to a's nodes first.

    max, at (the node), rms and mean of the difference; plane: the part a best-fit plane explains
    (offset = how much higher a is on average, tilt_x and tilt_y in mm per 100 mm, rms and max of
    that plane over the nodes), which is what a head refitted at a slightly different height or a
    re-seated bed gives; shape: what is left (rms, max), which is the bed itself having changed."""
    for grid in (a, b):
        if not well_formed(grid) or not all(_finite(z) for z in _values(grid)):
            raise ValueError("a mesh with a node that is not a number cannot be compared")
    nx, ny = len(a), len(a[0])
    resampled = (len(b), len(b[0])) != (nx, ny)
    other = resample(b, nx, ny, spans=spans) if resampled else b
    d = [p - q for p, q in zip(_values(a), _values(other))]
    x, y, _ = _centred(nx, ny, spans)
    plane, left = _fit([[1.0] * len(d), x, y], d)
    part = [value - r for value, r in zip(d, left)]
    worst = max(range(len(d)), key=lambda n: abs(d[n]))
    out = dict(grid=_as_grid(d, nx, ny), nx=nx, ny=ny, resampled=resampled,
               max=abs(d[worst]), at=dict(i=worst // ny, j=worst % ny, d=d[worst]), rms=_rms(d),
               mean=sum(d) / len(d), same=abs(d[worst]) <= SAME_MM,
               plane=dict(offset=plane[0], tilt_x=plane[1] * 100.0, tilt_y=plane[2] * 100.0,
                          rms=_rms(part), max=max(abs(v) for v in part)),
               shape=dict(rms=_rms(left), max=max(abs(v) for v in left)))
    out["words"] = describe_difference(out)
    return out


def describe_difference(diff, first="the first", second="the second"):
    if diff["same"]:
        return ["The two meshes are the same (no node differs by more than %.3f mm)." % SAME_MM]
    at = diff["at"]
    out = ["They differ by up to %.3f mm (%s is %s at column %d from the left, row %d from the front), %.3f mm rms."
           % (diff["max"], first, "higher" if at["d"] > 0 else "lower", at["i"] + 1, at["j"] + 1, diff["rms"])]
    plane, shape = diff["plane"], diff["shape"]
    tilt_x, tilt_y = round(plane["tilt_x"], 3) + 0.0, round(plane["tilt_y"], 3) + 0.0     # no "-0.000"
    out.append("A shift and tilt of the whole bed explains %.3f mm rms of that: %s is %.3f mm %s than %s on average, "
               "tilted %+.3f mm per 100 mm left to right and %+.3f front to back."
               % (plane["rms"], first, abs(plane["offset"]), "higher" if plane["offset"] > 0 else "lower", second,
                  tilt_x, tilt_y))
    out.append("The change in the bed's shape is %.3f mm rms, %.3f mm at the worst node." % (shape["rms"], shape["max"]))
    if diff["resampled"]:
        out.append("The grids have different sizes: the second was read off at the first one's nodes.")
    return out


def same(a, b, tolerance=SAME_MM):
    """True when both are meshes of one size and no node differs by more than the tolerance."""
    if not a or not b or len(a) != len(b) or any(len(p) != len(q) for p, q in zip(a, b)):
        return False
    pairs = [(p, q) for column_a, column_b in zip(a, b) for p, q in zip(column_a, column_b)]
    return all(_finite(p) and _finite(q) and abs(p - q) <= tolerance for p, q in pairs)


def largest_difference(a, b):
    """The largest node difference of two meshes of one size (inf when the sizes differ)."""
    if not a or not b or len(a) != len(b) or any(len(p) != len(q) for p, q in zip(a, b)):
        return float("inf")
    return max(abs(p - q) if _finite(p) and _finite(q) else float("inf")
               for column_a, column_b in zip(a, b) for p, q in zip(column_a, column_b))


# -- named meshes, kept outside the machine ----------------------------------------------------------

def clean_name(text):
    """A mesh name: 1 to 60 printable characters. Raises MeshRefused."""
    if not isinstance(text, str):
        raise MeshRefused("the mesh needs a name")
    name = " ".join(text.split())
    if not name:
        raise MeshRefused("the mesh needs a name")
    if len(name) > NAME_MAX or any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise MeshRefused("a mesh name is at most %d printable characters" % NAME_MAX)
    return name


def clean_text(text, limit=TEXT_MAX):
    """Free text (plate label, notes): control characters out, cut at the limit."""
    if text is None:
        return ""
    if not isinstance(text, str):
        raise MeshRefused("%r is not text" % (text,))
    return "".join(c for c in text.strip() if ord(c) >= 32 and ord(c) != 127)[:limit]


def checked_number(value, what, low, high, required=False):
    """A finite number within low..high from the API, or None when absent. Raises MeshRefused."""
    if value is None or value == "":
        if required:
            raise MeshRefused("%s is missing" % what)
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise MeshRefused("%s is %r, which is not a number" % (what, value))
    if isinstance(value, bool) or not math.isfinite(number) or not (low <= number <= high):
        raise MeshRefused("%s is %r: it must be a number from %g to %g" % (what, value, low, high))
    return number


def _temperature(value):
    return float(value) if _finite(value) else None


def make_entry(name, reading, head, temperatures=None, plate="", notes="", firmware=None, bed_temp=None,
               now=None, auto=False, frame=None):
    """A mesh as it is stored. temperatures: dict(bed_actual, bed_target, nozzle_actual,
    nozzle_target) from OctoPrint at this moment. bed_temp: the bed temperature the mesh belongs
    to, which is what a print's bed target is matched against; when not given it is the bed's
    target if the bed is being heated, else its actual temperature. frame: where the machine's Y
    and Z travel ended when the mesh was read (frame.py): its nodes are machine Z, so they hold in
    that frame only. None when it is not known (a mesh from pasted text, or from before it was kept)."""
    t = dict((key, _temperature((temperatures or {}).get(key)))
             for key in ("bed_actual", "bed_target", "nozzle_actual", "nozzle_target"))
    if bed_temp is None:
        bed_temp = t["bed_target"] if t["bed_target"] else t["bed_actual"]
    grid = reading["grid"]
    values = [z for z in _values(grid) if _finite(z)]
    now = time.time() if now is None else now
    return dict(name=clean_name(name), saved=now, date=time.strftime("%Y-%m-%d %H:%M", time.localtime(now)),
                n=[len(grid), len(grid[0])], grid=json_grid(grid), levelling=reading.get("levelling"),
                fade=reading.get("fade"), head=head, bed_temp=_temperature(bed_temp), plate=clean_text(plate, NAME_MAX),
                notes=clean_text(notes), firmware=firmware, auto=bool(auto), frame=machine_frame.as_list(frame),
                range=[min(values), max(values)] if values else None, **t)


def entry_grid(entry):
    """The stored grid with None back as NaN, or None when the entry holds no grid."""
    grid = (entry or {}).get("grid")
    if not isinstance(grid, list) or not grid or not all(isinstance(column, list) and column for column in grid):
        return None
    return [[float("nan") if z is None else z for z in column] for column in grid]


def entry_frame(entry, recorded=None):
    """The frame a stored mesh was read in: its own, else `recorded` (a mesh that does not say is
    taken as read in the frame the plugin's other heights were set in)."""
    return machine_frame.clean((entry or {}).get("frame")) or machine_frame.clean(recorded)


def other_frame(entry, machine, recorded=None):
    """Why this stored mesh must not go into the printer as it is now: it was read when the
    machine's travel ended somewhere else, so every node is that far out. None when the frames
    agree or either is not known."""
    made = entry_frame(entry, recorded)
    if not machine_frame.differs(made, machine):
        return None
    return machine_frame.file_message(
        "the stored mesh \"%s\" was read" % (entry or {}).get("name"), made, machine,
        "Do not put this mesh back: level the bed again at the touchscreen and save the new mesh")


def check_restorable(entry, machine=None, recorded=None):
    """Raise MeshRefused unless this stored mesh may be written to a printer: a square grid of 2
    to 11 nodes a side, every node a finite number between 0 and 60 mm and within 0.01 mm of the
    lowest and highest node noted when the mesh was saved (so a damaged or hand-edited file is not
    written), no more than 3 mm between two nodes, and not a placeholder. machine: the machine's
    frame now (frame.py), when known: a mesh read in another one (other_frame) is refused."""
    wrong = other_frame(entry, machine, recorded)
    if wrong:
        raise MeshRefused(wrong)
    grid = entry_grid(entry)
    if grid is None or not well_formed(grid):
        raise MeshRefused("the stored mesh \"%s\" holds no usable grid" % (entry or {}).get("name"))
    if len(grid) != len(grid[0]):
        raise MeshRefused("the firmware only takes square meshes, this one is %d x %d" % (len(grid), len(grid[0])))
    values = _values(grid)
    if not all(_finite(z) for z in values):
        raise MeshRefused("the stored mesh has a node that is not a number")
    kind, why = classify(grid)
    if kind != "real":
        raise MeshRefused("the stored mesh is not a levelled bed: %s" % why)
    noted = entry.get("range")
    if (not isinstance(noted, list) or len(noted) != 2 or not all(_finite(v) for v in noted)
            or noted[0] > noted[1]):
        raise MeshRefused("the stored mesh does not say what range it had when it was saved")
    low, high = noted[0] - RESTORE_MARGIN, noted[1] + RESTORE_MARGIN
    outside = [z for z in values if not (low <= z <= high)]
    if outside:
        raise MeshRefused("the stored mesh has a node at %.3f mm, outside the %.3f to %.3f mm it had when it was "
                          "saved: the file was changed" % (outside[0], noted[0], noted[1]))
    return grid


class MeshStore(object):
    """Named meshes in one JSON file in the plugin's data folder, written whole and atomically (a
    temporary file in the same folder, flushed, then renamed over the old one)."""

    def __init__(self, folder, name=STORE_FILE):
        self.path = os.path.join(folder, name)
        self._lock = threading.Lock()

    def _read(self):
        try:
            with open(self.path, "r") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return dict(version=1, meshes=[], last_used=None)
        meshes = [m for m in (data.get("meshes") if isinstance(data, dict) else None) or []
                  if isinstance(m, dict) and isinstance(m.get("name"), str) and entry_grid(m) is not None]
        last = data.get("last_used") if isinstance(data, dict) else None
        return dict(version=1, meshes=meshes, last_used=last if isinstance(last, str) else None)

    def _write(self, data):
        folder = os.path.dirname(self.path)
        handle, temporary = tempfile.mkstemp(prefix=".bed_meshes.", suffix=".tmp", dir=folder)
        try:
            with os.fdopen(handle, "w") as out:
                json.dump(data, out, indent=1)
                out.flush()
                os.fsync(out.fileno())
            os.replace(temporary, self.path)
        except BaseException:
            try:
                os.remove(temporary)
            except OSError:
                pass
            raise

    def list(self):
        """Every stored mesh, newest first."""
        with self._lock:
            return sorted(self._read()["meshes"], key=lambda m: -(m.get("saved") or 0))

    def get(self, name):
        with self._lock:
            for mesh in self._read()["meshes"]:
                if mesh["name"] == name:
                    return mesh
        raise MeshRefused("there is no stored mesh called \"%s\"" % name)

    def last_used(self):
        with self._lock:
            return self._read()["last_used"]

    def use(self, name):
        """Note the mesh that is in the printer now (saved from it, or put back into it)."""
        with self._lock:
            data = self._read()
            data["last_used"] = name
            self._write(data)

    def save(self, entry, overwrite=False):
        with self._lock:
            data = self._read()
            if any(m["name"] == entry["name"] for m in data["meshes"]) and not overwrite:
                raise MeshRefused("there is already a stored mesh called \"%s\": pick another name, or "
                                  "delete that one first" % entry["name"])
            meshes = [m for m in data["meshes"] if m["name"] != entry["name"]] + [entry]
            automatic = sorted((m for m in meshes if m.get("auto")), key=lambda m: -(m.get("saved") or 0))
            dropped = set(m["name"] for m in automatic[AUTO_KEEP:])
            data["meshes"] = [m for m in meshes if m["name"] not in dropped]
            if not entry.get("auto"):
                data["last_used"] = entry["name"]
            self._write(data)
        return entry

    def stamp(self, frame):
        """Write `frame` into every stored mesh that does not say which frame it was read in. For
        the moment the recorded frame changes: until then such a mesh is taken as read in the
        recorded one, and it must stay so. Returns how many were stamped."""
        frame = machine_frame.as_list(frame)
        if frame is None:
            return 0
        with self._lock:
            data = self._read()
            bare = [m for m in data["meshes"] if machine_frame.clean(m.get("frame")) is None]
            for mesh in bare:
                mesh["frame"] = list(frame)
            if bare:
                self._write(data)
        return len(bare)

    def delete(self, name):
        with self._lock:
            data = self._read()
            if not any(m["name"] == name for m in data["meshes"]):
                raise MeshRefused("there is no stored mesh called \"%s\"" % name)
            data["meshes"] = [m for m in data["meshes"] if m["name"] != name]
            if data["last_used"] == name:
                data["last_used"] = None
            self._write(data)


def listing(entries, last_used=None):
    """The stored meshes as the page shows them: each with its summary, without changing the store."""
    out = []
    for entry in entries:
        grid = entry_grid(entry)
        out.append(dict(entry, summary=summary(grid), in_use=entry["name"] == last_used))
    return out


# -- the guard before a print ----------------------------------------------------------------------

GUARD_MODES = ("off", "warn", "hold")
AUTO_MODES = ("off", "ask", "load")


def guard_problems(reading, after_home=False):
    """Why a print must not start on this mesh: a list of dict(code, text), empty when it is fine.

    Levelling being off only counts after the job's own G28: the firmware turns levelling on at
    every G28 with a print head, so "off" before the home says nothing about the print."""
    problems = []
    grid = (reading or {}).get("grid")
    kind, why = classify(grid)
    if kind == "none":
        problems.append(dict(code="no_mesh", text="the printer reported no bed mesh"))
    elif kind == "placeholder":
        problems.append(dict(code="placeholder", text="the bed mesh is a placeholder, not a levelled bed (%s)" % why))
    elif kind == "suspect":
        problems.append(dict(code="suspect", text="the bed mesh cannot be right: %s" % why))
    if (reading or {}).get("fade"):
        problems.append(dict(code="fade", text="a fade height of %g mm is set; this firmware's mesh values are "
                                               "absolute heights, so a fade puts the first layers at the wrong "
                                               "height (send M420 Z0 to switch it off)" % reading["fade"]))
    if after_home and (reading or {}).get("levelling") is False:
        problems.append(dict(code="levelling_off", text="bed levelling is OFF after homing: the print would ignore "
                                                        "the mesh (send M420 S1, or level again)"))
    return problems


def guard_action(mode, problems, allowed=False):
    """"pass", "warn", "hold", or "allowed" (problems, but the user chose to print anyway)."""
    if not problems or mode not in ("warn", "hold"):
        return "pass"
    if mode == "warn":
        return "warn"
    return "allowed" if allowed else "hold"


def heaters_text(temperatures):
    """What to say about the heaters when a job is stopped at its start."""
    t = temperatures or {}
    on = [(what, t.get(key)) for what, key in (("bed", "bed_target"), ("nozzle", "nozzle_target"))
          if _finite(t.get(key)) and t.get(key) > 0]
    if not on:
        return "No heater was on."
    return ("The %s set to heat (%s) before the job: OctoPrint's cancel script normally switches the heaters off, "
            "so check the temperatures and switch them off yourself if they stay on."
            % (" and ".join(what for what, _ in on) + (" were" if len(on) > 1 else " was"),
               ", ".join("%s %g C" % (what, value) for what, value in on)))


BEFORE_FIRST_MOVE = "before its first move"
AFTER_HOME = "straight after its home, before any other move"


def guard_message(problems, action, temperatures=None, stored=0, when=BEFORE_FIRST_MOVE):
    """The text for the user: what is wrong, what was done, and what to do next."""
    what = "; ".join(p["text"] for p in problems)
    what = what[:1].upper() + what[1:]
    if action == "warn":
        return "%s. The print goes on (the bed mesh guard is set to warn only)." % what
    if action == "allowed":
        return "%s. Printing anyway, as you chose." % what
    back = ("put a stored mesh back from the OctoBurn tab's Printing page" if stored
            else "save the mesh on the OctoBurn tab's Printing page afterwards, so it can be put back next time")
    return ("%s. The print was cancelled %s. Level the bed at the touchscreen, or %s; then "
            "start the print again. To print on this mesh all the same, press \"Print anyway\" on that page first. %s"
            % (what, when, back, heaters_text(temperatures)))


def stop_message(what, temperatures=None, when=BEFORE_FIRST_MOVE, then=""):
    """A print stopped for another reason than the mesh's own state (a stored mesh to ask about, a
    write that failed, a mesh that could not be read)."""
    return "%s. The print was cancelled %s. %s%s" % (what, when, then + " " if then else "", heaters_text(temperatures))


# -- the mesh for the bed temperature ------------------------------------------------------------------

def bed_target_in(lines, limit=400):
    """The first bed temperature above 0 that a job sets (M140 or M190 S), looking at up to `limit`
    G-code lines (comments and empty lines are not counted). None when there is none."""
    seen = 0
    for raw in lines or []:
        line = raw.split(";", 1)[0].strip()
        if not line:
            continue
        seen += 1
        match = _HEAT_BED_RE.match(line)
        if match is not None and float(match.group(1)) > 0:
            return float(match.group(1))
        if seen >= limit:
            break
    return None


def _plate(text):
    return " ".join((text or "").lower().split())


def pick_stored(entries, last_used, bed_temp, window, machine=None, recorded=None):
    """(entry, why): the stored mesh for this bed temperature, or (None, why not).

    Among the levelled meshes with the same plate label as the mesh last used (saved from the
    printer or put back into it), the one whose bed temperature is nearest, if it is within the
    window. Automatic copies are never picked, and neither is a mesh read in another frame than
    the machine's (machine, recorded: as for check_restorable)."""
    current = next((m for m in entries if m.get("name") == last_used), None)
    if current is None:
        return None, "no stored mesh has been saved or put back yet, so the plate is not known"
    if not _finite(bed_temp):
        return None, "the bed temperature of the print is not known"
    plate = _plate(current.get("plate"))
    fits, elsewhere = [], 0
    for mesh in entries:
        if mesh.get("auto") or _plate(mesh.get("plate")) != plate or not _finite(mesh.get("bed_temp")):
            continue
        if other_frame(mesh, machine, recorded):
            elsewhere += 1                                   # every node of it is out by the frame's shift
            continue
        grid = entry_grid(mesh)
        if grid is None or classify(grid)[0] != "real":
            continue
        fits.append((abs(mesh["bed_temp"] - bed_temp), -(mesh.get("saved") or 0), mesh))
    fits = [f for f in fits if f[0] <= window]
    if not fits:
        return None, ("no stored mesh for the plate \"%s\" is within %g C of the print's bed temperature (%g C)%s"
                      % (current.get("plate") or "(no label)", window, bed_temp,
                         "" if not elsewhere else
                         "; %d stored mesh%s left out, read when the machine's travel ended somewhere else (the "
                         "quick-swap kit setting was changed): level the bed again and save the new mesh"
                         % (elsewhere, " was" if elsewhere == 1 else "es were")))
    best = min(fits, key=lambda f: f[:2])[2]
    return best, "\"%s\" (bed %g C) is the stored mesh nearest to %g C for the plate \"%s\"" % (
        best["name"], best["bed_temp"], bed_temp, current.get("plate") or "(no label)")


def auto_plan(mode, machine_grid, entries, last_used, bed_temp, window, machine=None, recorded=None):
    """What to do at a print's start: dict(action, why, entry, difference).

    action: "none" (mode off, or no stored mesh fits), "same" (the printer already has it),
    "ask" or "load" (the printer's mesh differs from the stored one by more than SAME_MM)."""
    if mode not in ("ask", "load"):
        return dict(action="none", why="choosing a mesh by bed temperature is off", entry=None, difference=None)
    entry, why = pick_stored(entries, last_used, bed_temp, window, machine, recorded)
    if entry is None:
        return dict(action="none", why=why, entry=None, difference=None)
    stored = entry_grid(entry)
    if same(machine_grid, stored):
        return dict(action="same", why="%s, and the printer already has it" % why, entry=entry, difference=0.0)
    worst = largest_difference(machine_grid, stored)
    return dict(action=mode, why=why, entry=entry, difference=None if math.isinf(worst) else worst)


def differs_text(plan):
    """"The printer's mesh differs from it by up to 0.050 mm", for an auto_plan that found one."""
    if plan.get("difference") is None:
        return "The printer's mesh is not that one (another grid size, or not a mesh at all)"
    return "The printer's mesh differs from it by up to %.3f mm" % plan["difference"]


# -- G-code that must never reach this firmware -------------------------------------------------------

def _words(cmd):
    text = (cmd or "").split(";", 1)[0].upper()
    return [(letter, value) for letter, value in _WORD_RE.findall(text)]


def _code(words):
    if not words or not words[0][1] or not re.match(r"^\d+$", words[0][1]):
        return None
    return "%s%d" % (words[0][0], int(words[0][1]))


def is_motion(cmd):
    return _code(_words(cmd)) in ("G0", "G1", "G2", "G3")


def moves_xy(cmd):
    """A move across the bed (G0 to G3 with an X or Y word): what a print cannot do without."""
    words = _words(cmd)
    return _code(words) in ("G0", "G1", "G2", "G3") and any(letter in "XY" for letter, _ in words[1:])


def is_home(cmd):
    return _code(_words(cmd)) == "G28"


def screen(cmd):
    """None when the line may go to the printer, else dict(send, why): `send` is the line to send
    instead (the harmful word cut out) or None to drop it, `why` says it to the user.

    Stopped: `M420` with a fade height above 0 (`Z`) or `C`; `G29` without `W` (stock Marlin
    probing, which throws the Snapmaker grid away); `G1029 W` (moves to absolute Z 13); `G27` (parks
    outside the travel). Let through: `M420 S`, `M420 V`, `M420 Z0` or a negative Z (the firmware
    takes both as fade off), `G29 W I J Z`, `G1029 P / A / S / D`."""
    words = _words(cmd)
    code = _code(words)
    if code == "M420":
        bad, keep = [], []
        for letter, value in words[1:]:
            if letter == "C":
                bad.append("C would subtract the middle of the mesh (about the bed's whole height) from every node")
            elif letter == "Z" and _number(value) > 0:          # 0 or below: fade off (planner.h:452-456)
                bad.append("Z%s would set a fade height, which scales the whole height of the bed away with Z" % value)
            else:
                keep.append(letter + value)
        if not bad:
            return None
        return dict(send="M420 " + " ".join(keep) if keep else None,
                    why="%s: %s. This firmware's mesh values are absolute heights, not small corrections"
                        % (cmd.strip(), "; ".join(bad)))
    if code == "G29" and not any(letter == "W" for letter, _ in words[1:]):
        return dict(send=None, why="%s: stock G29 probing has no Snapmaker meaning; it re-grids the bed with other "
                                   "limits and throws the levelled mesh away. Level at the touchscreen instead"
                                   % cmd.strip())
    if code == "G1029" and any(letter == "W" for letter, _ in words[1:]):
        return dict(send=None, why="%s: G1029 W moves the nozzle to absolute Z 13, which can be below the bed's "
                                   "surface (a bed on the quick-swap kit reads about 23 with the touchscreen's kit "
                                   "setting off)" % cmd.strip())
    if code == "G27":
        return dict(send=None, why="%s: the firmware's park position is outside the machine's travel and is not "
                                   "clamped" % cmd.strip())
    return None
