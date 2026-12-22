# coding=utf-8
"""Where the head goes for close-up photos. Plain Python.

Every head position is target - model.centre_offset(z, h), rounded to 0.1 mm. The touchscreen
is sent X, Y, Z to one decimal (headcam.request_url) and must find the head already there, or it
moves the head itself.
"""
from __future__ import absolute_import

# Stage A (printed ChArUco board): 3x3 head offsets at each close-up height, wider higher up,
# then a few higher photos so the fit spans the overview height too.
BOARD_LEVELS = ((40.0, 15.0), (45.0, 15.0), (50.0, 20.0), (60.0, 20.0), (80.0, 25.0))
BOARD_HIGH = ((120.0, ((0, 0), (-40, -40), (40, -40), (-40, 40), (40, 40))),
              (200.0, ((0, 0), (-60, 0), (60, 0))),
              (290.0, ((0, 0), (0, -60), (0, 60))))
HOLDOUT_Z = 45.0                       # the whole level, plus one corner of each other level
# Stage A with the large board (13 x 17 squares of 20 mm): a 3x3 head grid at every height from
# the lowest the camera can find its squares (Z80: none at Z60, 2026-12-04) to the top of the
# travel. A fit from close photos alone was 0.3-0.45 mm out across the photo at Z255-330, and one
# from high photos alone drifted 0.1 mm at the photo's centre by Z80. Nothing goes below Z80.
BOARD_LARGE_LEVELS = ((80.0, 25.0), (110.0, 30.0), (150.0, 60.0), (195.0, 60.0), (240.0, 60.0), (285.0, 60.0),
                      (330.0, 60.0))
# The top of the Z travel is not the same on every machine (Z334 on an A350; 15 mm less with the
# touchscreen's Quick Swap Kit setting on; less again with something fitted on the bed), so the
# highest level follows the machine: nothing above this far under its Z limit, no two levels closer
# than LARGE_MIN_GAP, and at least LARGE_MIN_LEVELS of them or the board is not photographed.
LARGE_TOP_MARGIN = 4.0
LARGE_MIN_GAP = 10.0
LARGE_MIN_LEVELS = 5
CROSS_Z0 = 50.0                        # the lowest cross photo
# Stage B (burned crosses): each cross centred, then moved across the photo, and one higher.
CROSS_POSES = ((50.0, 0.0, 0.0), (50.0, 15.0, 0.0), (50.0, 0.0, 15.0), (60.0, 0.0, 0.0))
# Burned markers are also photographed, centred, from a series of heights up to the top of what
# the camera's calibration covers: which way the camera looks shows only as a miss that grows
# with height (calib_solve.solve_tie). A 16 mm marker was read in every photo from Z275
# (2026-12-22: 47 px across); a cross's 0.2 mm line is under a pixel wide there, so crosses keep
# the four photos above. Heights are the head's, over the bare platform, like CROSS_POSES'.
MARKER_HEIGHTS = (100.0, 150.0, 200.0)
MARKER_MIN_GAP = 20.0                  # mm between two heights of the series, and above the highest close photo
# Each marker's centred photos are one column: the head arrives over the marker once (from -X, -Y,
# like every photo) and from Z_FROM_ABOVE higher, then only comes down, without moving sideways,
# from the top of the series to the lowest photo. So within a marker no photo differs from another
# by the slack of an axis taken up the other way, which would look like the camera leaning.
Z_FROM_ABOVE = 2.0


def _r(value):
    return round(value + 0.0, 1)


def _pose(target, dx, dy, z, model, **extra):
    ox, oy = model.centre_offset(z, 0.0)
    pose = dict(x=_r(target[0] + dx - ox), y=_r(target[1] + dy - oy), z=_r(z), dx=float(dx), dy=float(dy))
    pose.update(extra)
    return pose


BED_W, BED_H = 320.0, 350.0   # mm: LightBurn's work area on an A350 (fixed: not read from the machine's travel)
MIN_BOX = 2.0
# Every camera routine (close-up, calibration photos, marker search, bed-camera photo, the settle
# move, a low red-dot reading) goes up to at least this machine Z before it moves sideways outside
# the area it has checked, and ends here: the head is not brought back down to where it was. 200
# was chosen to clear the rotary's chuck and an object in it (about Z145), though these routines
# now refuse with the rotary fitted; it also clears anything a close-up allows on the bare bed.
# The settings keep headcam_z and bedcam_park_z at or above it. Fixed, and not raised by what is
# fitted on the bed: a platform too tall for it is refused (_closeup_setup).
TRAVEL_FLOOR = 200.0          # head Z for any XY move outside the module sweep (rotary clearance)
XY_FEED_MM_S = 3000 / 60.0
Z_FEED_MM_S = 1500 / 60.0
LATER_TILE = 0.6                # a later tile's photo, as a share of capture_s
COMPOSE_S = 20.0              # the test machine, 2026-11-21: 15-30 s for 1-3 tiles


# The head's shadow on a close-up photo (room light, 2026-11-21, Z50): its left edge was at photo
# column 660 with the head at X144.4 and 846 at X242.6, moving with the head. One machine in one
# room: every close-up is planned with it (narrower tiles, so more of them than the box suggests).
# The Head shadow band setting moves the least share of a photo it takes; nothing switches it off.
SHADOW_COL = (660.0, 144.4, (846.0 - 660.0) / (242.6 - 144.4))
SHADOW_SPARE = 0.05
# The 10W module's outline round its beam, in mm (-X, -Y, +X, +Y), from Snapmaker's
# Snap-LASER-10W-ASSY.STEP: the body is 114 x 67 mm with the beam 17 mm right of its middle; the
# camera side (-X) reaches 74 mm. Front and back are taken as the larger, 37 mm, both ways.
MODULE_REACH = (74.0, 37.0, 40.0, 37.0)


def shadow_frac(head_x, z=50.0, width=1024):
    """The share of a photo's right side the head's shadow may cover with the head at head_x."""
    col = SHADOW_COL[0] + SHADOW_COL[2] * (head_x - SHADOW_COL[1])
    return min(0.6, max(0.15, (width - col) / float(width) + SHADOW_SPARE))


def _shadow_columns(x0, x1, head_z, h, d_bed, margin, ox, step, model):
    """(head X, view x0, view x1) per column, left to right: each column's view is as wide as the
    head's shadow at that head X allows, and neighbours overlap by (1 - step) of the narrower."""
    left, top, _, bottom = margin if isinstance(margin, (tuple, list)) else (margin,) * 4

    def view(hx):
        frac = shadow_frac(hx, head_z, model.width)
        fx0, _, fx1, _ = model.footprint(head_z, h, (left, top, left + int(frac * model.width), bottom), d_bed)
        return hx - ox + fx0, hx - ox + fx1

    fx0 = model.footprint(head_z, h, (left, top, left, bottom), d_bed)[0]
    columns = []
    edge = x0
    for _ in range(60):
        hx = _r(edge + ox - fx0 - 0.15)          # 0.15 mm spare: the 0.1 mm rounding
        v0, v1 = view(hx)
        columns.append((hx, v0, v1))
        if v1 - 0.1 >= x1:
            break
        edge = v1 - (1.0 - step) * (v1 - v0)
    if len(columns) == 1:                    # one tile: centre it on the box
        v0, v1 = columns[0][1:]
        shift = (x0 + x1) / 2.0 - (v0 + v1) / 2.0
        if v0 + shift <= x0 + 1e-6 and v1 + shift >= x1 - 1e-6:
            hx = _r(columns[0][0] + shift)
            columns = [(hx,) + view(hx)]
    return columns


def _spread(lo, hi, size, step):
    """Tile centres along one axis: one tile if the box fits, else evenly spread so the outer
    tiles meet the box edges, no further apart than step."""
    import math
    width = hi - lo
    if width <= size:
        return [(lo + hi) / 2.0]
    n = int(math.ceil((width - size) / step - 1e-9)) + 1
    first, last = lo + size / 2.0, hi - size / 2.0
    return [first + (last - first) * i / (n - 1) for i in range(n)]


STANDOFF_WHERE = "Camera tab, or Settings > OctoBurn > Head camera and close-ups"


def head_z_parts(standoff, h, d_bed):
    """What a close-up's head Z is made of, in words: the Stand-off is the head's Z over the bed
    the camera was calibrated on (normally the bare bed), and the head goes up by the object's
    height and by how far the bed has risen since (something fitted on it)."""
    words = "Stand-off %g" % standoff
    if h:
        words += " + the object's %g mm" % h
    if abs(d_bed) >= 0.05:
        words += " %s %g mm for %s" % ("+" if d_bed > 0 else "-", abs(round(d_bed, 1)),
                                       "what is on the bed" if d_bed > 0 else "a bed lower than at the camera calibration")
    return words


def standoff_span(z_range, h, d_bed, limits):
    """(lo, hi) in whole mm: the stand-offs that keep the head inside the heights the camera was
    calibrated at (z_range) over an object h high, and inside the setting's own limits. None when
    no stand-off does. A model that does not say its heights allows the whole of limits."""
    import math
    if not z_range:
        return float(limits[0]), float(limits[1])
    lo = max(limits[0], math.ceil(z_range[0] - 0.05 - h - d_bed - 1e-9))
    hi = min(limits[1], math.floor(z_range[1] + 0.05 - h - d_bed + 1e-9))
    return (float(lo), float(hi)) if lo <= hi else None


def standoff_check(standoff, z_range, d_bed, limits):
    """The stand-off setting against a calibration, for flat work (the height most close-ups are
    taken at): dict(value, lo, hi, ok, suggest). suggest is the nearest stand-off that works, None
    when the setting already does or none can."""
    span = standoff_span(z_range, 0.0, d_bed, limits)
    if span is None:
        return dict(value=standoff, lo=None, hi=None, ok=False, suggest=None)
    ok = span[0] <= standoff <= span[1]
    return dict(value=standoff, lo=span[0], hi=span[1], ok=ok,
                suggest=None if ok else (span[0] if standoff < span[0] else span[1]))


def plan(box_lb, h, standoff, ctx, model):
    """The tile plan for a close-up of box_lb = (x0, y0, x1, y1) in LightBurn mm, of an object
    whose top (the tallest thing under the module sweep) is h above the bare bed, with the head
    standoff above it. ctx: o (bridge offset), limits ((minx, miny), (maxx, maxy)) of the head,
    current (x, y, z), hood_touch_z (head Z where the 10W hood meets the bare bed), d_bed, and
    the settings (overlap, min_clearance, max_height, hood_radius (margin), max_tiles, capture_s,
    margin_px, standoff_range). ValueError says why a close-up cannot be done."""
    x0, y0, x1, y1 = [float(v) for v in box_lb]
    if x0 > x1:
        x0, x1 = x1, x0
    if y0 > y1:
        y0, y1 = y1, y0
    if x0 < 0 or y0 < 0 or x1 > BED_W or y1 > BED_H:
        raise ValueError("the box must be inside the bed (LightBurn 0..%g x 0..%g mm)" % (BED_W, BED_H))
    if x1 - x0 < MIN_BOX or y1 - y0 < MIN_BOX:
        raise ValueError("the box must be at least 2 mm each way")
    if h is None:
        raise ValueError("say the object's height (the tallest thing under the dashed area, 0 = flat)")
    h = float(h)
    if not 0.0 <= h <= ctx["max_height"]:
        raise ValueError("the object height %.1f mm is outside 0..%.0f mm" % (h, ctx["max_height"]))
    lo, hi = ctx["standoff_range"]
    if not lo <= standoff <= hi:
        raise ValueError("the stand-off %.1f mm is outside %.0f..%.0f mm" % (standoff, lo, hi))
    d_bed = ctx.get("d_bed", 0.0)
    head_z = _r(standoff + h + d_bed)
    if model.z_range and not model.z_range[0] - 0.05 <= head_z <= model.z_range[1] + 0.05:
        # say what to change and to what: the default stand-off is below what a calibration from
        # the large board or the two sheets covers, and "outside (80..330)" left the owner guessing
        span = standoff_span(model.z_range, h, d_bed, ctx["standoff_range"])
        text = ("the camera is calibrated for the head from Z%.0f to Z%.0f, and this close-up would put it at Z%.0f "
                "(%s)" % (model.z_range[0], model.z_range[1], head_z, head_z_parts(standoff, h, d_bed)))
        if span is None:
            raise ValueError("%s: no Stand-off from %g to %g mm fits this height with this calibration"
                             % ((text,) + tuple(ctx["standoff_range"])))
        raise ValueError("%s: set Stand-off to %s (%s)" % (
            text, "%g mm or more" % span[0] if standoff < span[0] else "%g mm or less" % span[1], STANDOFF_WHERE))
    clearance = head_z - (ctx["hood_touch_z"] + h)
    if clearance < ctx["min_clearance"]:
        raise ValueError("the 10W's hood would be %.1f mm above the object (minimum clearance %.0f mm): "
                         "raise the stand-off" % (clearance, ctx["min_clearance"]))
    margin = ctx.get("margin_px", 40)
    fx0, fy0, fx1, fy1 = model.footprint(head_z, h, margin, d_bed)
    fw, fh = fx1 - fx0, fy1 - fy0
    cx_off, cy_off = (fx0 + fx1) / 2.0, (fy0 + fy1) / 2.0
    ox, oy = ctx["o"]
    step = 1.0 - ctx["overlap"]
    # spread with the view 0.2 mm smaller, so rounding the head to 0.1 mm never leaves the
    # outer tiles short of the box edge
    rows = _spread(y0, y1, fh - 0.2, (fh - 0.2) * step)
    if ctx.get("shadow"):
        # columns, left to right, each as wide as its own head's shadow allows (wider to the right)
        columns = _shadow_columns(x0, x1, head_z, h, d_bed, margin, ox, step, model)
    else:
        heads = [_r(tx + ox - cx_off) for tx in _spread(x0, x1, fw - 0.2, (fw - 0.2) * step)]
        columns = [(hx, hx + cx_off - ox - fw / 2.0, hx + cx_off - ox + fw / 2.0) for hx in heads]
    cols = columns
    if len(cols) * len(rows) > ctx["max_tiles"]:
        raise ValueError("the box needs %d tiles at this stand-off (maximum %d): make it smaller or "
                         "raise the stand-off" % (len(cols) * len(rows), ctx["max_tiles"]))
    (minx, miny), (maxx, maxy) = ctx["limits"]
    cur = ctx["current"]
    rows.sort(key=lambda ty: abs(ty + oy - cy_off - cur[1]))
    rows = [rows[0]] + sorted(rows[1:], key=lambda ty: abs(ty - rows[0]))
    tiles = []
    # serpentine: the first row from its end nearer the head, then alternate
    ascending = abs(cols[0][0] - cur[0]) <= abs(cols[-1][0] - cur[0])
    for ty in rows:
        line = sorted(cols, reverse=not ascending)
        ascending = not ascending
        for hx, vx0, vx1 in line:
            hy = _r(ty + oy - cy_off)
            if not minx <= hx <= maxx:
                reach = (maxx + cx_off - ox + fw / 2.0, minx + cx_off - ox - fw / 2.0)
                raise ValueError("a tile needs head X %.1f, beyond the machine's X limit (%.0f..%.0f): the "
                                 "camera sees LightBurn X up to %.0f (and from %.0f) at this height"
                                 % (hx, minx, maxx, reach[0], max(reach[1], 0.0)))
            if not miny <= hy <= maxy:
                raise ValueError("a tile needs head Y %.1f, beyond the machine's Y limit (%.0f..%.0f)"
                                 % (hy, miny, maxy))
            vy = hy + cy_off - oy                                  # the view centre in LB
            tiles.append(dict(i=len(tiles), x=hx, y=hy, z=head_z, target_lb=((vx0 + vx1) / 2.0, ty),
                              view_lb=(vx0, vy - fh / 2.0, vx1, vy + fh / 2.0)))
    m = ctx["hood_radius"]                     # the margin round the module's outline
    rx0, ry0, rx1, ry1 = MODULE_REACH
    beams = [(t["x"] - ox, t["y"] - oy) for t in tiles]
    sweep = (min(b[0] for b in beams) - rx0 - m, min(b[1] for b in beams) - ry0 - m,
             max(b[0] for b in beams) + rx1 + m, max(b[1] for b in beams) + ry1 + m)
    travel_z = max(float(cur[2]), TRAVEL_FLOOR)
    path = [(cur[0], cur[1])] + [(t["x"], t["y"]) for t in tiles]
    xy = sum(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 for a, b in zip(path, path[1:]))
    # later photos are quicker than the first (the head is already low; 2026-11-21: 15 tiles took
    # 314-326 s, one took 87-105 s)
    seconds = (ctx["capture_s"] * (1 + LATER_TILE * (len(tiles) - 1)) + xy / XY_FEED_MM_S
               + 2 * (travel_z - head_z) / Z_FEED_MM_S + COMPOSE_S + ctx.get("extra_s", 0.0))
    return dict(box_lb=(x0, y0, x1, y1), h=h, standoff=float(standoff), head_z=head_z, travel_z=travel_z,
                nx=len(cols), ny=len(rows), view_mm=(cols[0][2] - cols[0][1], fh), tiles=tiles, sweep_lb=sweep,
                seconds=seconds, o=(ox, oy), clearance=clearance)


CROSS_ARM = 8.0               # mm from a calibration cross's centre to the end of each arm (16 mm across)


def crosses_svg(crosses, arm=CROSS_ARM):
    """The calibration crosses as an SVG to import into LightBurn and burn from there: crosses
    at LightBurn (x, y) mm, each two lines 2 * arm long. The page is the bed (BED_W x BED_H mm,
    its bottom left LightBurn's origin; SVG y runs down, so y is turned over), outlined in blue
    so the import's place can be checked against the work area before anything is burned: the
    outline is its own colour, so LightBurn gives it its own layer to switch off."""
    lines = ['<svg xmlns="http://www.w3.org/2000/svg" width="%gmm" height="%gmm" viewBox="0 0 %g %g">'
             % (BED_W, BED_H, BED_W, BED_H),
             '<rect x="0" y="0" width="%g" height="%g" fill="none" stroke="#0000FF" stroke-width="0.1"/>' % (BED_W, BED_H)]
    for x, y in crosses:
        x, y = float(x), BED_H - float(y)
        if not (arm <= x <= BED_W - arm and arm <= y <= BED_H - arm):
            raise ValueError("a cross at LightBurn (%g, %g) does not fit the bed" % (x, BED_H - y))
        lines.append('<line x1="%g" y1="%g" x2="%g" y2="%g" stroke="#000000" stroke-width="0.1"/>' % (x - arm, y, x + arm, y))
        lines.append('<line x1="%g" y1="%g" x2="%g" y2="%g" stroke="#000000" stroke-width="0.1"/>' % (x, y - arm, x, y + arm))
    return "\n".join(lines + ["</svg>", ""])


def board_floor(floor):
    """The lowest whole-mm head Z at or above floor (None: no floor)."""
    import math
    return None if floor is None else float(math.ceil(floor - 1e-9))


def large_levels(top=None):
    """BOARD_LARGE_LEVELS with nothing above `top` (a head Z; None: as they are): a level above it
    is taken from `top` instead, and a level closer than LARGE_MIN_GAP to the one below it is left
    out. The caller refuses fewer than LARGE_MIN_LEVELS."""
    if top is None:
        return BOARD_LARGE_LEVELS
    levels = []
    for z, d in BOARD_LARGE_LEVELS:
        at = min(z, float(top))
        if levels and at - levels[-1][0] < LARGE_MIN_GAP - 1e-9:
            continue
        levels.append((at, d))
    return tuple(levels)


def marker_heights(low, top):
    """The head heights of the markers' series above their close photos, from the top down:
    MARKER_HEIGHTS and `top` (the highest the calibration covers and the machine reaches; None:
    no series), none above `top`, none within MARKER_MIN_GAP of `low` (the highest close photo)
    or of the one below it."""
    if top is None:
        return ()
    out = []
    for z in MARKER_HEIGHTS + (float(top),):
        z = min(z, float(top))
        if z - (out[-1] if out else low) >= MARKER_MIN_GAP - 1e-9:
            out.append(z)
    return tuple(reversed(out))


def calib_poses(stage, target, model, board="a4", lift=0.0, floor=None, top=None, series=None):
    """Head positions for calibration photos. stage "board": target is the board's middle in the
    B frame; board "a4" picks the plan, or "large" or "split" (two sheets about as big together:
    the same plan, target the middle of the pair). stage "cross": target is the list of burned
    crosses in the B frame (LB + o), and lift raises every cross photo (a camera fitted from Z80 up
    is tied from Z80 up, not from below what it was fitted at). floor (A4 board): the lowest head
    Z the module may come down to over the board; a level below it is taken from the floor
    instead (rounded up to a whole mm), and levels that then meet are taken once. top (large
    board and the two sheets): the highest head Z a photo may be taken from (large_levels).
    series (stage "cross", burned markers): the head heights of more centred photos of each one,
    from the top down (marker_heights); each marker's centred photos are then one column taken
    from the top down at one place (a pose's z_from_above and approach say how the job reaches
    it), and its two off-centre photos follow."""
    if stage == "board" and board in ("large", "split"):
        poses = []
        for z, d in large_levels(top):
            for j, dy in enumerate((-d, 0.0, d)):
                for i, dx in enumerate((-d, 0.0, d)):
                    held = (i == 2 and j == 2) or (i == 0 and j == 1)     # a corner and an edge of every level
                    poses.append(_pose(target, dx, dy, z, model, holdout=held))
        return poses
    if stage == "board" and board != "a4":
        raise ValueError("unknown board %r (a4, large or split)" % (board,))
    if stage == "board":
        low = board_floor(floor)
        levels = []                                       # [z, d, the held-out level]
        for z, d in BOARD_LEVELS:
            at = z if low is None or z >= low else low
            same = [level for level in levels if level[0] == at and level[1] == d]
            if same:
                same[0][2] = same[0][2] or z == HOLDOUT_Z
            else:
                levels.append([at, d, z == HOLDOUT_Z])
        poses = []
        for z, d, held in levels:
            for j, dy in enumerate((-d, 0.0, d)):
                for i, dx in enumerate((-d, 0.0, d)):
                    corner = i == 2 and j == 2
                    poses.append(_pose(target, dx, dy, z, model, holdout=(held or corner)))
        for z, offsets in BOARD_HIGH:
            for dx, dy in offsets:
                poses.append(_pose(target, dx, dy, z if low is None else max(z, low), model, holdout=False))
        return poses
    if stage == "cross":
        if lift < 0:
            raise ValueError("cross photos are never taken lower than Z%.0f" % CROSS_Z0)
        if not series:
            return [_pose(cross, dx, dy, z + lift, model, cross=n, holdout=False)
                    for n, cross in enumerate(target) for z, dx, dy in CROSS_POSES]
        poses = []
        for n, cross in enumerate(target):
            close = [_pose(cross, dx, dy, z + lift, model, cross=n, holdout=False) for z, dx, dy in CROSS_POSES]
            centred = sorted((p for p in close if not p["dx"] and not p["dy"]), key=lambda p: p["z"])
            column = [dict(centred[0], z=_r(z)) for z in series] + centred[::-1]
            for k, p in enumerate(column):
                # one place over the marker for the whole column (the lowest centred photo's), reached
                # once and from above; every photo after it is a move straight down
                p.update(x=centred[0]["x"], y=centred[0]["y"])
                p.update(dict(z_from_above=Z_FROM_ABOVE) if k == 0 else dict(approach=[0.0, 0.0]))
            poses += column + [p for p in close if p["dx"] or p["dy"]]
        return poses
    raise ValueError("unknown calibration stage %r (board or cross)" % (stage,))
