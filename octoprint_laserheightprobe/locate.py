# coding=utf-8
"""Finding what stands on the bed from a height grid: outlines, tops and how much was seen.

Input is a regular grid as stereo.measure() gives it (x and y cell centres ascending, grids
(ny, nx)) with heights above the bed's own plane and a mask of the cells that are trusted. Each
cell is one of:

- bed: trusted and lower than min_height;
- raised: trusted and at least min_height;
- unknown: not trusted (no detail, hidden behind an edge, outside the photos).

An object is a connected patch of raised and unknown cells that holds raised cells: unknown cells
are counted as part of it, because a dark smooth top is exactly what stereo cannot see, and the
strip of bed hidden behind an object's edge is unknown too. So an outline is never smaller than
the trusted bed allows, and is usually a few mm too big on the sides the cameras did not look
down. A patch with no raised cell at all is reported as kind "unknown": nothing says it is empty.

What this cannot do: an object lower than min_height is bed; two objects joined by unknown cells
are one; an object that runs out of the region is cut there and flagged (touches_border).
"""
from __future__ import absolute_import

from .closeup_libs import cv as _cv, np as _np

MIN_HEIGHT = 1.0          # mm above the bed plane: lower is bed (stereo noise on paper is about 0.15 mm)
SPECK_MM = 3.0            # unknown patches narrower than this between bed cells are not objects
MIN_AREA = 25.0           # mm2: a smaller patch is not reported
MIN_RAISED = 4.0          # mm2 of raised cells a patch needs to be an object and not "unknown"
MIN_COVERAGE = 0.95       # of an object trusted before its highest cell alone bounds its height
MARGIN = 1.0              # mm added to the highest trusted cell for that bound


def find_objects(x, y, height, trusted, min_height=MIN_HEIGHT, region=None, upper=None, min_area=MIN_AREA,
                 speck_mm=SPECK_MM, with_labels=False):
    """A list of objects, biggest first, each a dict:

    kind          "object", or "unknown" for a blind patch with no raised cell
    label         its number in the label grid (from 1)
    bbox          (x0, y0, x1, y1), mm, the cells' outer edges
    polygon       [(x, y), ...] the outline, mm
    rect          dict(centre, size, angle): the smallest rotated rectangle around it (cv2.minAreaRect)
    area          mm2
    coverage      the share of its cells that are trusted
    top_height    the median of its raised cells, None for "unknown"
    max_height    the highest raised cell, None for "unknown"
    max_height_upper_bound   "no part of it is higher than this": the highest value of upper (a
                  grid such as fusion.fuse()'s) over the object when upper is given; else the highest
                  trusted cell plus MARGIN, but only when coverage reaches MIN_COVERAGE. Otherwise
                  inf: a height nobody measured is not bounded.
    touches_border   it reaches the edge of the region or grid: the outline is cut there

    region: (x0, y0, x1, y1) to look inside (the sheet, the work area); cells outside are ignored.
    with_labels=True returns (objects, labels), labels an int32 grid, 0 = bed or ignored."""
    np, cv2 = _np(), _cv()
    x, y = np.asarray(x, float), np.asarray(y, float)
    height = np.asarray(height, float)
    trusted = np.asarray(trusted, bool) & np.isfinite(height)
    step = float(x[1] - x[0])
    inside = np.ones(height.shape, bool)
    if region is not None:
        inside = ((x >= region[0]) & (x <= region[2]))[None, :] & ((y >= region[1]) & (y <= region[3]))[:, None]
    with np.errstate(invalid="ignore"):
        raised = trusted & inside & (height >= min_height)
        bed = trusted & (height < min_height)
    k = 2 * int(round(0.5 * speck_mm / step)) + 1           # odd: an even kernel shifts the patch by a cell
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    blind = (inside & ~bed).astype(np.uint8)
    patch = (cv2.dilate(cv2.morphologyEx(blind, cv2.MORPH_OPEN, kernel), kernel) > 0) & (blind > 0)   # corners back
    patch |= raised                                        # a thin raised thing is still a thing
    count, labels, stats, _ = cv2.connectedComponentsWithStats(patch.astype(np.uint8), connectivity=8)
    border = np.zeros(height.shape, bool)
    border[0], border[-1], border[:, 0], border[:, -1] = True, True, True, True
    border |= inside & ~(cv2.erode(inside.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)
    out = []
    final = np.zeros(height.shape, np.int32)
    order = sorted(range(1, count), key=lambda i: -stats[i, cv2.CC_STAT_AREA])
    for i in order:
        area = float(stats[i, cv2.CC_STAT_AREA]) * step * step
        if area < min_area:
            continue
        x0, y0 = stats[i, cv2.CC_STAT_LEFT], stats[i, cv2.CC_STAT_TOP]
        w, h = stats[i, cv2.CC_STAT_WIDTH], stats[i, cv2.CC_STAT_HEIGHT]
        part = (slice(y0, y0 + h), slice(x0, x0 + w))
        mask = labels[part] == i
        up = raised[part] & mask
        is_object = up.sum() * step * step >= MIN_RAISED
        label = len(out) + 1
        final[part][mask] = label
        contours = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[-2]
        contour = max(contours, key=cv2.contourArea)
        outline = cv2.approxPolyDP(contour, 1.0, True).reshape(-1, 2) if len(contour) > 2 else contour.reshape(-1, 2)
        (rx, ry), (rw, rh), angle = cv2.minAreaRect(contour)
        to_mm = lambda px, py, x0=x0, y0=y0: (float(x[0] + (px + x0) * step), float(y[0] + (py + y0) * step))
        heights = height[part][up]
        coverage = float((trusted[part] & mask).sum()) / float(mask.sum())
        if upper is not None:
            bound = float(np.max(np.asarray(upper)[part][mask]))
        elif is_object and coverage >= MIN_COVERAGE:
            bound = float(heights.max()) + MARGIN
        else:
            bound = float("inf")
        out.append(dict(
            kind="object" if is_object else "unknown", label=label,
            bbox=(float(x[x0] - step / 2), float(y[y0] - step / 2),
                  float(x[x0 + w - 1] + step / 2), float(y[y0 + h - 1] + step / 2)),
            polygon=[to_mm(px, py) for px, py in outline],
            rect=dict(centre=to_mm(rx, ry), size=(float((rw + 1) * step), float((rh + 1) * step)), angle=float(angle)),
            area=area, coverage=coverage,
            top_height=float(np.median(heights)) if is_object else None,
            max_height=float(heights.max()) if is_object else None,
            max_height_upper_bound=bound,
            touches_border=bool((border[part] & mask).any())))
    return (out, final) if with_labels else out
