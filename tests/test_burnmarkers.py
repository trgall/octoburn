"""Burned calibration markers: the files to burn, and the markers found in the bridge's record of
what LightBurn burned (burnmarkers.py), however the fill's lines run."""
import json
import math
import re
import xml.etree.ElementTree as ElementTree

import pytest

from lhp_pkg import burnmarkers as bm
from lhp_pkg import burns, crosses

BOX = [(60.0, 100.0), (130.0, 100.0), (60.0, 170.0), (130.0, 170.0)]     # bottom-left corners of four markers


# -- a stand-in for LightBurn's fill ---------------------------------------------------------------

def loops_of(marker_id, left, bottom, side=16.0, turn=0.0, quarter=0):
    """A marker's black outline as closed loops in LightBurn mm (Y up), its bottom-left at
    (left, bottom) before it is turned about its centre by turn degrees and quarter turns."""
    cell, a = side / 6.0, math.radians(turn + 90.0 * quarter)
    cx, cy = left + side / 2.0, bottom + side / 2.0
    out = []
    for loop in bm.outline(marker_id):
        points = []
        for x, y in loop:
            px, py = left + x * cell - cx, bottom + side - y * cell - cy
            points.append((cx + px * math.cos(a) - py * math.sin(a), cy + px * math.sin(a) + py * math.cos(a)))
        out.append(points)
    return out


def fill(loops, interval=0.1, angle=0.0, bidir=True, cross=False, outline=False, phase=None):
    """The laser-on lines of a fill of closed loops (even-odd, all shapes at once, as LightBurn
    does it): scan lines interval apart at angle degrees from X, back and forth when bidir, a
    second set at right angles when cross, the loops themselves traced when outline. The scan
    lines lie on one lattice for the whole job, so each shape meets it at its own phase. Runs
    that touch (two rectangles side by side) are sent as one line."""
    segments = []
    for turn in ([angle, angle + 90.0] if cross else [angle]):
        a = math.radians(turn)
        ca, sa = math.cos(a), math.sin(a)
        turned = [[(x * ca + y * sa, y * ca - x * sa) for x, y in loop] for loop in loops]
        ys = [y for loop in turned for _, y in loop]
        y, row = min(ys) + (interval * 0.37 if phase is None else phase), 0
        while y < max(ys):
            hits = []
            for loop in turned:
                for (x0, y0), (x1, y1) in zip(loop, loop[1:] + loop[:1]):
                    if (y0 <= y < y1) or (y1 <= y < y0):
                        hits.append(x0 + (x1 - x0) * (y - y0) / (y1 - y0))
            hits.sort()
            runs = []
            for x0, x1 in zip(hits[0::2], hits[1::2]):
                if runs and abs(runs[-1][1] - x0) < 1e-9:
                    runs[-1][1] = x1
                elif x1 - x0 > 1e-9:
                    runs.append([x0, x1])
            if bidir and row % 2:
                runs = [[x1, x0] for x0, x1 in reversed(runs)]
            for x0, x1 in runs:
                segments.append([round(x0 * ca - y * sa, 3), round(x0 * sa + y * ca, 3),
                                 round(x1 * ca - y * sa, 3), round(x1 * sa + y * ca, 3)])
            y, row = y + interval, row + 1
    if outline:
        for loop in loops:
            for (x0, y0), (x1, y1) in zip(loop, loop[1:] + loop[:1]):
                segments.append([round(x0, 3), round(y0, 3), round(x1, 3), round(y1, 3)])
    return segments


def four(ids=bm.FILE_IDS, side=16.0, places=BOX, **kw):
    return [loop for i, (left, bottom) in zip(ids, places) for loop in loops_of(i, left, bottom, side, **kw)]


def record(segments, **kw):
    return dict(dict(time=1.0, end=2.0, mode="flat", segments=segments, segments_full=False, alarm=False,
                     stopped=False), **kw)


def lbrn2_loops(text):
    """Every closed path of a .lbrn2 as a loop in LightBurn mm."""
    root = ElementTree.fromstring(text.encode())
    out = []
    for shape in root.iter("Shape"):
        if shape.get("Type") != "Path":
            continue
        points = [(float(x), float(y)) for x, y in re.findall(r"V(-?[\d.]+) (-?[\d.]+)", shape.find("VertList").text)]
        prims = re.findall(r"L(\d+) (\d+)", shape.find("PrimList").text)
        assert [(int(a), int(b)) for a, b in prims] == [(i, (i + 1) % len(points)) for i in range(len(points))]   # closed
        out.append(points)
    return root, out


def svg_loops(text, height):
    """Every subpath of the SVG's paths as a loop in mm, turned over to Y up."""
    root = ElementTree.fromstring(text)
    out = {}
    for path in root.iter("{http://www.w3.org/2000/svg}path"):
        for sub in re.findall(r"M([^Z]+)Z", path.get("d")):
            numbers = [float(v) for v in re.findall(r"-?[\d.]+", sub)]
            out.setdefault(int(path.get("id").split("-")[1]), []).append(
                [(x, height - y) for x, y in zip(numbers[0::2], numbers[1::2])])
    return root, out


def expected(marker_id, left, bottom, side=16.0, quarter=0):
    """The corners find() should give: the marker's own top-left, top-right, bottom-right, bottom-left."""
    square = [[left, bottom + side], [left + side, bottom + side], [left + side, bottom], [left, bottom]]
    return [square[(i - quarter) % 4] for i in range(4)]


# -- the dictionary and the files ------------------------------------------------------------------

def test_the_table_is_opencvs_dictionary():
    cv2 = pytest.importorskip("cv2")
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
    for marker_id in range(250):
        image = cv2.aruco.generateImageMarker(dictionary, marker_id, 6)     # one pixel a cell
        assert [[bool(v < 128) for v in row] for row in image] == bm.black(marker_id), marker_id
    assert len(bm.BITS) == 250


def test_a_markers_cells_are_looked_up_in_any_quarter_turn_and_nothing_else_is():
    cells = bm.inner(243)
    for turns in range(4):
        assert bm.lookup(cells) == (243, turns)
        cells = bm._turned(cells)
    assert bm.lookup([[1, 1, 1, 1]] * 4) is None
    assert bm.lookup([row[::-1] for row in bm.inner(243)]) is None          # a mirror image is no marker
    with pytest.raises(ValueError, match="has no marker 250"):
        bm.inner(250)


@pytest.mark.parametrize("marker_id", list(bm.IDS) + [0, 17, 124])
def test_the_outline_and_the_rectangles_both_cover_exactly_the_black_cells(marker_id):
    cells = bm.black(marker_id)
    for r in range(6):
        for c in range(6):
            x, y = c + 0.5, r + 0.5
            inside = 0
            for loop in bm.outline(marker_id):                 # even-odd: edges crossed going right
                for (x0, y0), (x1, y1) in zip(loop, loop[1:] + loop[:1]):
                    if ((y0 <= y < y1) or (y1 <= y < y0)) and x0 + (x1 - x0) * (y - y0) / (y1 - y0) > x:
                        inside += 1
            assert bool(inside % 2) == cells[r][c]
            assert sum(1 for a, b, d, e in bm.rectangles(marker_id) if a < x < d and b < y < e) == int(cells[r][c])
    rects = bm.rectangles(marker_id)
    assert sum((d - a) * (e - b) for a, b, d, e in rects) == sum(v for row in cells for v in row)   # none overlap


def test_the_svg_is_true_size_and_opencv_reads_its_markers():
    text = bm.svg()
    root, loops = svg_loops(text, 76.0)
    assert root.get("width") == "76mm" and root.get("height") == "76mm" and root.get("viewBox") == "0 0 76 76"
    assert sorted(loops) == [240, 241, 242, 243]
    for marker_id, (i, left, top) in zip(sorted(loops), bm.layout()):
        xs = [x for loop in loops[marker_id] for x, _ in loop]
        ys = [76.0 - y for loop in loops[marker_id] for _, y in loop]
        assert (min(xs), max(xs), min(ys), max(ys)) == pytest.approx((left, left + 16.0, top, top + 16.0))
    assert 'fill="#000000"' in text and "evenodd" in text
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    scale, pad = 20, 100
    image = np.full((76 * scale + 2 * pad, 76 * scale + 2 * pad), 255, np.uint8)
    for marker_id in loops:                                   # fillPoly fills several contours by the even-odd rule
        cv2.fillPoly(image, [np.round(np.array([(x, 76.0 - y) for x, y in loop]) * scale + pad).astype(np.int32)
                             for loop in loops[marker_id]], 0)
    detector = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250),
                                       cv2.aruco.DetectorParameters())
    corners, ids, _ = detector.detectMarkers(image)
    assert sorted(int(i) for i in ids.ravel()) == [240, 241, 242, 243]
    for quad, i in zip(corners, ids.ravel()):
        left, top = [(a, b) for m, a, b in bm.layout() if m == int(i)][0]
        assert (quad.reshape(4, 2)[0] - pad) / scale == pytest.approx([left, top], abs=0.1)     # its own top-left


def test_the_lightburn_project_has_a_fill_layer_and_the_markers_at_true_size():
    text = bm.lbrn2()
    root, loops = lbrn2_loops(text)
    assert root.tag == "LightBurnProject" and root.get("FormatVersion") == "1"
    layers = root.findall("CutSetting")
    assert len(layers) == 1 and layers[0].get("type") == "Scan"         # LightBurn's name for Fill
    value = dict((child.tag, child.get("Value")) for child in layers[0])
    assert value["index"] == "0" and value["bidir"] == "1" and value["crossHatch"] == "0"
    # starting values only, kept low: 20 % at 3000 mm/min (the file keeps mm/s), lines 0.1 mm apart
    assert (float(value["maxPower"]), float(value["speed"]), float(value["interval"])) == (20.0, 50.0, 0.1)
    assert "untested starting values" in root.find("Notes").get("Notes")
    groups = [shape for shape in root.findall("Shape") if shape.get("Type") == "Group"]
    assert len(groups) == 4 and all(len(group.find("Children")) >= 3 for group in groups)
    assert all(shape.get("CutIndex") == "0" for shape in root.iter("Shape") if shape.get("Type") == "Path")
    # every rectangle is whole cells of one marker, and each marker's black area is its cells'
    cell = 16.0 / 6.0
    for marker_id, left, top in bm.layout():
        x0, y1 = bm.LBRN2_AT[0] + left, bm.LBRN2_AT[1] + 76.0 - top
        mine = [loop for loop in loops if x0 - 0.01 <= loop[0][0] <= x0 + 16.01 and y1 - 16.01 <= loop[0][1] <= y1 + 0.01]
        area = 0.0
        for loop in mine:
            xs, ys = sorted(set(x for x, _ in loop)), sorted(set(y for _, y in loop))
            assert len(loop) == 4 and len(xs) == 2 and len(ys) == 2
            for v in [(x - x0) / cell for x in xs] + [(y1 - y) / cell for y in ys]:
                assert abs(v - round(v)) < 1e-3 and -1e-3 <= v <= 6.001
            area += (xs[1] - xs[0]) * (ys[1] - ys[0])
        assert area == pytest.approx(cell * cell * sum(v for row in bm.black(marker_id) for v in row), abs=0.01)


def test_the_lightburn_project_filled_as_lightburn_would_is_found_and_read():
    root, loops = lbrn2_loops(bm.lbrn2())
    found = bm.find(fill(loops, interval=0.1))
    assert [m["id"] for m in found["markers"]] == [242, 243, 240, 241] and not found["bad"] and not found["other"]
    for m in found["markers"]:
        left, top = [(a, b) for i, a, b in bm.layout() if i == m["id"]][0]
        want = expected(m["id"], bm.LBRN2_AT[0] + left, bm.LBRN2_AT[1] + 60.0 - top)
        assert m["turns"] == 0 and m["clear"] == 1.0
        for got, real in zip(m["corners"], want):             # across the scan lines the burned edge is the last line
            assert got[0] == pytest.approx(real[0], abs=1e-3) and got[1] == pytest.approx(real[1], abs=0.1)
    assert bm.usable(record(fill(loops)))["markers"]


def test_a_file_with_markers_too_close_or_twice_the_same_is_not_made():
    with pytest.raises(ValueError, match="24 mm or more apart"):
        bm.svg(pitch=20.0)
    with pytest.raises(ValueError, match="different ids"):
        bm.lbrn2(ids=(240, 240))
    with pytest.raises(ValueError, match="8 to 30 mm"):
        bm.lbrn2(side=50.0)


# -- the markers in a burn -------------------------------------------------------------------------

@pytest.mark.parametrize("kw", [
    dict(interval=0.1), dict(interval=0.1, bidir=False), dict(interval=0.3), dict(interval=0.05),
    dict(interval=0.1, angle=90.0), dict(interval=0.1, cross=True), dict(interval=0.25, cross=True, outline=True),
    dict(interval=0.1, outline=True), dict(interval=0.2, angle=45.0), dict(interval=0.3, angle=30.0, outline=True),
    dict(interval=0.3, phase=0.299), dict(interval=0.3, phase=0.001)])
def test_markers_are_found_however_the_fill_runs(kw):
    found = bm.find(fill(four(), **kw))
    assert not found["bad"] and not found["other"]
    assert [m["id"] for m in found["markers"]] == [240, 241, 242, 243]
    step = kw["interval"]
    exact = kw.get("outline") or kw.get("cross")              # then every edge has a line on it or ending at it
    for m, (left, bottom) in zip(found["markers"], BOX):
        for got, real in zip(m["corners"], expected(m["id"], left, bottom)):
            for axis in (0, 1):
                # a fill's first and last lines lie up to one interval inside the edge they run along
                assert abs(got[axis] - real[axis]) <= (0.002 if exact else step * (1.5 if kw.get("angle", 0) % 90 else 1.0))
        assert m["clear"] >= 0.5 and abs(m["side"] - 16.0) <= (0.002 if exact else 1.5 * step)


def test_a_marker_burned_one_and_a_half_times_the_size_is_found_at_that_size():
    found = bm.find(fill(four(side=24.0, places=[(40, 60), (140, 60), (40, 180), (140, 180)]), cross=True))
    assert [m["id"] for m in found["markers"]] == [240, 241, 242, 243]
    assert all(m["side"] == pytest.approx(24.0, abs=0.002) for m in found["markers"])
    assert found["markers"][3]["corners"] == [[140.0, 204.0], [164.0, 204.0], [164.0, 180.0], [140.0, 180.0]]


@pytest.mark.parametrize("quarter", [1, 2, 3])
def test_a_marker_turned_by_quarter_turns_keeps_its_own_corner_order(quarter):
    found = bm.find(fill(loops_of(247, 60.0, 100.0, quarter=quarter), outline=True))
    marker = found["markers"][0]
    assert (marker["id"], marker["turns"]) == (247, quarter)
    assert marker["corners"] == expected(247, 60.0, 100.0, quarter=quarter)


@pytest.mark.parametrize("turn,said", [(10.0, "about 10 degrees"), (-3.0, "about 3 degrees"), (0.5, "about 0.5 degrees"),
                                       (45.0, "about 45 degrees")])
def test_a_marker_turned_out_of_square_is_refused_with_the_angle(turn, said):
    loops = four()[:-len(bm.outline(243))] + loops_of(243, 130.0, 170.0, turn=turn)
    for kw in (dict(), dict(angle=90.0), dict(cross=True, outline=True)):
        found = bm.find(fill(loops, **kw))
        assert len(found["markers"]) == 3 and len(found["bad"]) == 1
        assert "(138, 178) is turned by %s" % said in found["bad"][0] and "set its rotation back to 0" in found["bad"][0]
    why = bm.usable(record(fill(loops)))
    assert why["markers"] == [] and "turned by" in why["why"] and why["attempt"]


def test_two_markers_too_close_together_are_both_refused():
    close = fill(four(places=[(60, 100), (78, 100), (60, 170), (130, 170)]))       # 2 mm between the first two
    found = bm.find(close)
    assert [m["id"] for m in found["markers"]] == [242, 243] and len(found["bad"]) == 2
    assert "marker 240 at (68, 108) has something else burned 2.0 mm from it: leave 4 mm or more clear" in found["bad"][0]
    assert "and 1 more like it" in bm.usable(record(close))["why"]
    touching = bm.find(fill(four(places=[(60, 100), (76.5, 100), (60, 170), (130, 170)])))    # one burned area: no marker
    assert [m["id"] for m in touching["markers"]] == [242, 243] and touching["other"] == 1


def test_what_is_not_a_filled_marker_is_said_or_passed_over():
    crossing = [[22.0, 60.0, 38.0, 60.0], [30.0, 52.0, 30.0, 68.0]]
    found = bm.find(fill(four()) + crossing)
    assert len(found["markers"]) == 4 and found["other"] == 1 and not found["bad"]       # a cross elsewhere is no matter
    outlined = bm.find(fill([[(60, 100), (76, 100), (76, 116), (60, 116)]], interval=99.0, outline=True))
    assert "burned as an outline, not filled: put the markers' layer in Fill mode" in outlined["bad"][0]
    plain = bm.find(fill([[(60, 100), (76, 100), (76, 116), (60, 116)]]))
    assert "not a marker that can be read" in plain["bad"][0]
    flipped = [[(136.0 - x, y) for x, y in loop] for loop in loops_of(240, 60.0, 100.0)]
    assert "reads as a mirrored marker" in bm.find(fill(flipped))["bad"][0]
    disc = [[(100 + 10 * math.cos(math.radians(a)), 100 + 10 * math.sin(math.radians(a))) for a in range(0, 360, 5)]]
    big = [[(10, 10), (60, 10), (60, 60), (10, 60)]]
    other = bm.find(fill(disc) + fill(big))
    assert other["other"] == 2 and not other["bad"] and not other["markers"]
    assert bm.find([]) == dict(markers=[], bad=[], other=0)


def test_a_usable_set_is_three_or_more_spread_out_markers_each_burned_once():
    assert [m["id"] for m in bm.usable(record(fill(four())))["markers"]] == [240, 241, 242, 243]
    three = bm.usable(record(fill(four()[:-len(bm.outline(243))])))
    assert len(three["markers"]) == 3 and three["notes"] == ["Only 3 markers: it works, and 4 give a better check"]
    two = bm.usable(record(fill(four(ids=(240, 241), places=BOX[:2]))))
    assert two["markers"] == [] and "only 2 markers (id 240 and 241, at (68, 108) and (138, 108)): at least 3" in two["why"]
    line = bm.usable(record(fill(four(places=[(40, 100), (100, 100), (160, 100), (220, 105)]))))
    assert "all on one line" in line["why"]
    near = bm.usable(record(fill(four(places=[(60, 100), (82, 100), (60, 122), (82, 122)]))))
    assert "all within 31 mm of each other" in near["why"]
    twice = bm.usable(record(fill(four(ids=(240, 241, 240, 243)))))
    assert "marker 240 was burned 2 times, at (68, 108) and (68, 178)" in twice["why"]
    assert all(out["attempt"] for out in (three, two, line, near, twice))


def test_the_record_must_be_a_flat_burn_that_was_kept_and_a_stopped_one_is_said():
    assert "no burn sent from LightBurn" in bm.usable(None)["why"]
    assert "was a rotary job" in bm.usable(record(fill(four()), mode="rotary"))["why"]
    full = bm.usable(record([], segments_full=True, lines_max=burns.SEGMENTS_MAX))
    assert "more than 20000 burned lines, too many to be kept" in full["why"] and not full["attempt"]
    stopped = bm.usable(record(fill(four()), stopped=True))
    assert len(stopped["markers"]) == 4 and "was stopped before it finished, so a marker may be unfinished" in stopped["notes"][0]
    # a burn stopped half way through the last marker: that one cannot be read, and the set is refused
    lines = fill(four())
    cut = bm.usable(record(lines[:len(lines) - 150], stopped=True))
    assert cut["markers"] == [] and cut["attempt"]
    none = bm.usable(record([[42.0, 90.0, 58.0, 90.0], [50.0, 82.0, 50.0, 98.0]]))
    assert "has no marker in it" in none["why"] and not none["attempt"]


def test_a_marker_with_a_corner_off_the_sheet_is_named():
    sheet = [(50.0, 90.0), (200.0, 90.0), (200.0, 250.0), (50.0, 250.0)]
    markers = bm.find(fill(four(places=[(60, 100), (130, 100), (51, 170), (130, 170)])))["markers"]
    assert [m["id"] for m in bm.off_paper(sheet, markers)] == [242]


# -- the record: large enough for a fill, small on disk ----------------------------------------------

def test_four_filled_markers_fit_the_record_many_times_over_and_pack_small():
    lines = fill(four(), interval=0.1)
    assert 1000 < len(lines) < burns.SEGMENTS_MAX / 10
    worst = fill(four(side=30.0, places=[(20, 40), (150, 40), (20, 200), (150, 200)]), interval=0.05, cross=True)
    assert len(worst) < burns.SEGMENTS_MAX
    kept = record(lines)
    packed = burns.pack(kept)
    assert "segments" not in packed and burns.unpack(json.loads(json.dumps(packed))) == kept
    assert len(json.dumps(packed, indent=1)) < 16 * len(lines) and 3 * len(json.dumps(packed, indent=1)) < len(json.dumps(kept, indent=1))
    mixed = record(fill(four(), interval=0.25, angle=30.0, cross=True, outline=True))
    assert burns.unpack(burns.pack(mixed)) == mixed            # every line, its direction and its place in the order
    old = record([[42.0, 90.0, 58.0, 90.0]])
    assert burns.unpack(old) is old and burns.unpack(None) is None      # a file from before the packing
    assert burns.unpack(dict(time=1.0, runs=["h 1 2", 7]))["segments"] == []


def test_crosses_are_not_looked_for_among_the_lines_of_a_fill():
    lines = fill(four())
    assert len(lines) > crosses.LINES_MAX
    assert "too many to be the crosses" in crosses.usable(record(lines))["why"]
