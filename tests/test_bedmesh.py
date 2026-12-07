# coding=utf-8
"""The 3D printing bed mesh, away from the machine: parsing the firmware's printouts, telling a
levelled bed from a placeholder, its shape in numbers and words, comparing, the named meshes on
disk, the print-start guard's decisions, the mesh for a bed temperature, and the G-code that must
never reach this firmware.

The replies in tests/data/printer are the real printer's (Snapmaker 2.0 A350, Marlin SM2-4.7.2),
one file per command, from the first reply line to the ok, temperature reports left out:

    m420v_3dp_placeholder_3x3.txt    M420 V, print head, never levelled: 3 x 3 of 9.000, levelling on
    m420v_3dp_levelled_5x5.txt       M420 V, print head, after the touchscreen's 5 x 5 auto-level (cold, 2026-12-06)
    m420v_laser_placeholder_5x5.txt  M420 V, 10W laser: the print mesh erased, 5 x 5 of 50.000, levelling off
    m503_3dp_placeholder_3x3.txt     M503, the same placeholder as G29 W lines
    m503_3dp_levelled_5x5.txt        M503, the levelled mesh as G29 W lines (5 decimals)
    m1005_3dp.txt                    M1005, the firmware version (the "Module 0x..." lines are left out)
    m1006_3dp.txt, m1006_laser_10w.txt   M1006 with each head
    m119_laser.txt                   M119 with the laser fitted (not yet recorded with the print head)

Nothing in them names a machine.
"""
import json
import math
import os
import re

import pytest

from fakes import recorded
from lhp_pkg import bedmesh, gcode

LEVELLED = "m420v_3dp_levelled_5x5.txt"
NEVER = "m420v_3dp_placeholder_3x3.txt"
ERASED = "m420v_laser_placeholder_5x5.txt"


def levelled():
    return bedmesh.parse_m420(recorded(LEVELLED))["grid"]


# -- parsing ---------------------------------------------------------------------------------------

def test_the_levelled_mesh_is_read_front_row_first_and_the_subdivided_grid_is_ignored():
    r = bedmesh.parse_m420(recorded(LEVELLED))
    assert (r["nx"], r["ny"]) == (5, 5) and r["levelling"] is True and r["fade"] == 0.0 and not r["invalid"]
    g = r["grid"]
    assert g[0][0] == 23.070 and g[4][0] == 22.625          # the front row, left and right
    assert g[0][4] == 24.170 and g[4][4] == 23.114          # the back row
    assert g == gcode.bilinear_grid(recorded(LEVELLED))     # the plugin's older parser agrees


def test_the_never_levelled_and_the_erased_meshes_are_read():
    never, erased = bedmesh.parse_m420(recorded(NEVER)), bedmesh.parse_m420(recorded(ERASED))
    assert never["grid"] == [[9.0] * 3] * 3 and never["levelling"] is True and never["fade"] == 0.0
    assert erased["grid"] == [[50.0] * 5] * 5 and erased["levelling"] is False and erased["fade"] == 0.0


def test_lines_copied_from_octoprints_terminal_parse_the_same():
    lines = ["Recv: " + line for line in recorded(LEVELLED)]
    assert bedmesh.parse_m420(lines)["grid"] == levelled()


def test_a_fade_height_and_an_invalid_mesh_are_reported():
    lines = recorded(LEVELLED)[:-2] + ["echo:Fade Height 10.00", "ok"]
    assert bedmesh.parse_m420(lines)["fade"] == 10.0
    r = bedmesh.parse_m420(["echo:Invalid mesh.", "echo:Bed Leveling OFF", "ok"])
    assert r["grid"] is None and r["invalid"] and r["levelling"] is False
    assert bedmesh.parse_m420(["ok"])["grid"] is None
    assert bedmesh.parse_m420([])["levelling"] is None


def test_a_reply_with_a_row_missing_is_no_mesh():
    lines = [line for line in recorded(LEVELLED) if not line.startswith("2 +23.801")]
    assert len(lines) == len(recorded(LEVELLED)) - 1
    assert bedmesh.parse_m420(lines)["grid"] is None


def test_a_node_that_is_not_a_number_is_kept_as_one_so_the_mesh_is_not_trusted():
    lines = [line.replace("+23.425", "nan") for line in recorded(LEVELLED)]
    g = bedmesh.parse_m420(lines)["grid"]
    assert math.isnan(g[2][2]) and bedmesh.classify(g)[0] == "suspect"
    assert bedmesh.json_grid(g)[2][2] is None
    assert "NaN" not in json.dumps(bedmesh.summary(g))        # still JSON a browser can read


def test_m503_gives_the_same_mesh_with_five_decimals():
    r = bedmesh.parse_m503(recorded("m503_3dp_levelled_5x5.txt"))
    assert (r["nx"], r["ny"]) == (5, 5) and r["levelling"] is True and r["fade"] == 0.0
    assert r["grid"][0][0] == 23.06999 and r["grid"][4][4] == 23.11374
    assert bedmesh.same(r["grid"], levelled(), tolerance=0.0006)
    never = bedmesh.parse_m503(recorded("m503_3dp_placeholder_3x3.txt"))
    assert never["grid"] == [[9.0] * 3] * 3
    assert bedmesh.parse_m503(["ok"])["grid"] is None


def test_the_firmware_version_is_read_from_m1005_and_no_fixture_names_a_machine():
    assert bedmesh.firmware_version(recorded("m1005_3dp.txt")) == "Marlin SM2-4.7.2"
    assert bedmesh.firmware_version(["ok"]) is None
    folder = os.path.join(os.path.dirname(__file__), "data", "printer")
    names = os.listdir(folder)
    assert len(names) >= 9
    for name in names:
        with open(os.path.join(folder, name)) as handle:
            text = handle.read()
        assert "Module 0x" not in text and "UUID" not in text and "/home" not in text, name
        assert not re.search(r"\d+\.\d+\.\d+\.\d+", text), name


def test_the_head_is_told_from_m1006():
    assert gcode.toolhead(recorded("m1006_3dp.txt")) == "3DP"
    assert bedmesh.head_kind("3DP") == "print" and bedmesh.is_print_head("3DP")
    assert bedmesh.head_kind(gcode.toolhead(recorded("m1006_laser_10w.txt"))) == "laser"
    assert bedmesh.head_kind("CNC") == "cnc" and bedmesh.head_kind(None) is None
    assert not bedmesh.is_print_head("10W LASER") and not bedmesh.is_print_head(None)


# -- placeholder, real, suspect ---------------------------------------------------------------------

def test_a_mesh_of_one_number_is_a_placeholder_whatever_the_number():
    kind, why = bedmesh.classify([[50.0] * 5] * 5)
    assert kind == "placeholder" and "erased" in why and "50.000" in why
    kind, why = bedmesh.classify([[9.0] * 3] * 3)
    assert kind == "placeholder" and "not been levelled" in why
    assert bedmesh.classify([[23.4] * 5] * 5)[0] == "placeholder"


def test_the_levelled_mesh_is_real():
    assert bedmesh.classify(levelled()) == ("real", "a measured mesh")


def test_absurd_meshes_are_suspect_and_no_mesh_is_none():
    g = levelled()
    far = [list(c) for c in g]
    far[1][1] = 50.0                                        # one node left at the erase value
    assert bedmesh.classify(far)[0] == "suspect" and "differ by" in bedmesh.classify(far)[1]
    low = [[z - 30.0 for z in c] for c in g]
    assert bedmesh.classify(low)[0] == "suspect" and "outside" in bedmesh.classify(low)[1]
    inf = [list(c) for c in g]
    inf[0][0] = float("inf")
    assert bedmesh.classify(inf)[0] == "suspect"
    for nothing in (None, [], [[1.0]], [[1.0, 2.0], [1.0]], "x", [[True, False], [True, False]]):
        assert bedmesh.classify(nothing)[0] == "none"


# -- the shape -------------------------------------------------------------------------------------

def test_node_spacing_follows_the_firmwares_integer_division():
    xs, ys = bedmesh.node_positions(5)
    assert xs == [23.0, 91.0, 159.0, 227.0, 295.0] and ys == [24.0, 100.0, 176.0, 252.0, 328.0]
    xs, ys = bedmesh.node_positions(7)
    assert xs[1] - xs[0] == 45.0 and ys[1] - ys[0] == 50.0   # int(274 / 6), int(304 / 6)
    xs, ys = bedmesh.node_positions(11)
    assert xs[-1] == 23.0 + 270.0 and ys[-1] == 24.0 + 300.0


def test_the_statistics_match_the_numbers_worked_out_on_2026_12_06():
    s = bedmesh.statistics(levelled())
    assert s["min"] == 22.625 and s["max"] == 24.170 and s["range"] == pytest.approx(1.545)
    assert s["lowest"] == dict(i=4, j=0, z=22.625) and s["highest"] == dict(i=0, j=4, z=24.170)
    assert s["spacing"] == [68.0, 76.0]
    assert s["tilt_x"] == pytest.approx(-0.288, abs=0.001) and s["tilt_y"] == pytest.approx(0.271, abs=0.001)
    assert s["rms_plane"] == pytest.approx(0.126, abs=0.001)
    assert s["twist"] == pytest.approx(-0.678, abs=0.001)            # 0.68 mm corner to corner
    assert s["bow_y"] == pytest.approx(0.196, abs=0.001)             # 0.2 mm high in the middle
    assert s["bow_x"] == pytest.approx(0.008, abs=0.001)
    assert s["rms_shape"] == pytest.approx(0.0444, abs=0.0002)
    assert s["tilt"]["high"] == "back left" and s["tilt"]["low"] == "front right"
    assert s["tilt"]["mm"] == pytest.approx(1.606, abs=0.002)
    flat = [z for c in s["flat"] for z in c]
    assert abs(sum(flat)) < 1e-9 and max(abs(z) for z in flat) == pytest.approx(s["max_plane"])


def test_the_words_say_which_corner_is_high_and_how_flat_the_rest_is():
    words = bedmesh.describe(bedmesh.statistics(levelled()))
    assert words[0].startswith("The bed is 1.61 mm higher at the back left than at the front right")
    assert "-0.29 mm per 100 mm left to right" in words[0] and "+0.27 front to back" in words[0]
    assert words[1].startswith("After removing that tilt it is flat to 0.13 mm")
    assert "a twist of 0.68 mm" in words[2] and "back left and front right" in words[2]
    assert "bow up in the middle of 0.20 mm front to back" in words[2] and "0.044 mm rms is left" in words[2]


def test_a_plane_a_twist_and_a_bow_are_each_recovered_exactly():
    xs, ys = bedmesh.node_positions(5)
    cx, cy = 159.0, 176.0
    plane = [[20.0 + 0.002 * (x - cx) - 0.001 * (y - cy) for y in ys] for x in xs]
    s = bedmesh.statistics(plane)
    assert s["tilt_x"] == pytest.approx(0.2) and s["tilt_y"] == pytest.approx(-0.1)
    assert s["rms_plane"] < 1e-9 and s["tilt"]["high"] == "front right" and s["tilt"]["low"] == "back left"
    twisted = [[20.0 + 1e-5 * (x - cx) * (y - cy) for y in ys] for x in xs]
    s = bedmesh.statistics(twisted)
    assert s["twist"] == pytest.approx(1e-5 * 272 * 304) and s["rms_shape"] < 1e-9 and s["tilt"]["high"] is None
    assert "no tilt worth naming" in bedmesh.describe(s)[0] and "back right and front left" in bedmesh.describe(s)[2]
    dipped = [[20.0 + 0.3 * ((x - cx) / 136.0) ** 2 for _ in ys] for x in xs]
    s = bedmesh.statistics(dipped)
    assert s["bow_x"] == pytest.approx(-0.3) and abs(s["bow_y"]) < 1e-9 and s["rms_shape"] < 1e-9
    assert "dip in the middle of 0.30 mm left to right" in bedmesh.describe(s)[2]
    sideways = [[20.0 + 0.002 * (x - cx) for _ in ys] for x in xs]
    assert bedmesh.statistics(sideways)["tilt"] == dict(high="right", low="left", mm=pytest.approx(0.544))


def test_the_smallest_and_the_largest_grids_have_statistics():
    s = bedmesh.statistics([[20.0, 20.4], [20.2, 20.8]])
    assert s["bow_x"] is None and s["bow_y"] is None and s["rms_shape"] < 1e-9 and s["twist"] == pytest.approx(0.2)
    big = bedmesh.resample(levelled(), 11)
    s = bedmesh.statistics(big)
    assert (s["nx"], s["ny"]) == (11, 11) and s["tilt_x"] == pytest.approx(-0.288, abs=0.01)


def test_the_summary_and_the_one_line_name_a_placeholder_instead_of_measuring_it():
    assert bedmesh.summary([[50.0] * 5] * 5)["stats"] is None
    assert bedmesh.summary(levelled())["kind"] == "real" and len(bedmesh.summary(levelled())["words"]) == 3
    assert bedmesh.summary(None) == dict(kind="none", why="the printer reported no bed mesh", grid=None, stats=None,
                                         words=[])
    line = bedmesh.one_line(bedmesh.parse_m420(recorded(ERASED)), "10W LASER")
    assert "5 x 5 placeholder" in line and "levelling OFF" in line and "10W LASER fitted" in line
    line = bedmesh.one_line(bedmesh.parse_m420(recorded(LEVELLED)), "3DP")
    assert "5 x 5 levelled mesh: 1.5" in line and "flat to 0.13 mm" in line and "levelling ON" in line
    assert "not been read" in bedmesh.one_line(None)
    assert "fade height 10 mm" in bedmesh.one_line(dict(grid=levelled(), levelling=True, fade=10.0))
    assert "no bed mesh" in bedmesh.one_line(dict(grid=None, invalid=True))


# -- comparing -------------------------------------------------------------------------------------

def test_a_mesh_compared_with_itself_is_the_same():
    d = bedmesh.difference(levelled(), levelled())
    assert d["same"] and d["max"] == 0.0 and "are the same" in d["words"][0]


def test_a_lifted_and_tilted_copy_differs_by_a_plane_and_not_in_shape():
    g = levelled()
    xs, ys = bedmesh.node_positions(5)
    moved = [[g[i][j] + 0.10 + 0.001 * (xs[i] - 159.0) for j in range(5)] for i in range(5)]
    d = bedmesh.difference(moved, g)
    assert d["plane"]["offset"] == pytest.approx(0.10) and d["plane"]["tilt_x"] == pytest.approx(0.1)
    assert d["plane"]["tilt_y"] == pytest.approx(0.0, abs=1e-9) and d["shape"]["rms"] < 1e-9
    assert d["max"] == pytest.approx(0.10 + 0.136) and not d["same"] and not d["resampled"]
    assert d["at"]["i"] == 4 and "0.100 mm higher" in d["words"][1]


def test_one_changed_node_shows_as_a_change_of_shape():
    g = levelled()
    dented = [list(c) for c in g]
    dented[2][2] -= 0.25
    d = bedmesh.difference(dented, g)
    assert d["max"] == pytest.approx(0.25) and d["at"] == dict(i=2, j=2, d=pytest.approx(-0.25))
    assert d["shape"]["max"] > 0.2 and d["plane"]["rms"] < 0.02
    assert "lower at column 3 from the left, row 3 from the front" in d["words"][0]


def test_meshes_of_different_grid_sizes_are_compared_after_resampling():
    g = levelled()
    assert bedmesh.same(bedmesh.resample(g, 5), g, tolerance=1e-9)          # onto its own nodes: unchanged
    plane = lambda x, y: 20.0 + 0.002 * x - 0.001 * y                         # noqa: E731
    seven = [[plane(x, y) for y in bedmesh.node_positions(7)[1]] for x in bedmesh.node_positions(7)[0]]
    five = [[plane(x, y) for y in bedmesh.node_positions(5)[1]] for x in bedmesh.node_positions(5)[0]]
    d = bedmesh.difference(five, seven)                      # bilinear is exact on a plane, past the edge too
    assert d["resampled"] and d["max"] < 1e-9
    d = bedmesh.difference(g, bedmesh.resample(g, 7))
    assert d["resampled"] and 0 < d["max"] < 0.08 and "different sizes" in d["words"][-1]   # the bow, cut by straight lines


def test_a_mesh_with_a_missing_node_cannot_be_compared():
    bad = [list(c) for c in levelled()]
    bad[0][0] = float("nan")
    with pytest.raises(ValueError, match="not a number"):
        bedmesh.difference(bad, levelled())
    assert not bedmesh.same(bad, bad) and math.isinf(bedmesh.largest_difference(bad, levelled()))
    assert math.isinf(bedmesh.largest_difference(levelled(), [[9.0] * 3] * 3))


# -- named meshes on disk ---------------------------------------------------------------------------

def entry(name="PEI cold", bed=21.0, target=0.0, plate="PEI", grid=None, **more):
    reading = dict(grid=grid or levelled(), levelling=True, fade=0.0)
    temps = dict(bed_actual=bed, bed_target=target, nozzle_actual=20.5, nozzle_target=0.0)
    return bedmesh.make_entry(name, reading, "3DP", temps, plate=plate, firmware="Marlin SM2-4.7.2", **more)


def test_a_stored_mesh_keeps_everything_it_was_saved_with_and_comes_back_the_same(tmp_path):
    store = bedmesh.MeshStore(str(tmp_path))
    e = entry(notes="after the 5 x 5 auto-level", now=1765000000.0)
    store.save(e)
    back = bedmesh.MeshStore(str(tmp_path)).get("PEI cold")
    assert back == e and bedmesh.entry_grid(back) == levelled()
    assert back["n"] == [5, 5] and back["head"] == "3DP" and back["levelling"] is True and back["fade"] == 0.0
    assert back["bed_actual"] == 21.0 and back["bed_target"] == 0.0 and back["nozzle_actual"] == 20.5
    assert back["bed_temp"] == 21.0 and back["plate"] == "PEI" and back["firmware"] == "Marlin SM2-4.7.2"
    assert back["notes"] == "after the 5 x 5 auto-level" and back["range"] == [22.625, 24.170]
    assert back["saved"] == 1765000000.0 and back["date"].startswith("20")
    assert store.last_used() == "PEI cold"


def test_the_bed_temperature_of_a_mesh_is_the_target_while_heating_or_what_the_user_says():
    assert entry(bed=58.7, target=60.0)["bed_temp"] == 60.0
    assert entry(bed=58.7, target=60.0, bed_temp=70.0)["bed_temp"] == 70.0
    assert bedmesh.make_entry("x", dict(grid=levelled()), "3DP")["bed_temp"] is None


def test_the_store_is_written_through_a_temporary_file_and_a_failed_write_leaves_the_old_one(tmp_path, monkeypatch):
    store = bedmesh.MeshStore(str(tmp_path))
    store.save(entry("one", now=1.0))
    replaced = []
    real = os.replace

    def watched(source, target):
        replaced.append((source, target))
        real(source, target)
    monkeypatch.setattr(bedmesh.os, "replace", watched)
    store.save(entry("two", now=2.0))
    assert len(replaced) == 1 and replaced[0][1] == store.path
    assert os.path.dirname(replaced[0][0]) == str(tmp_path) and replaced[0][0] != store.path
    assert sorted(os.listdir(str(tmp_path))) == ["bed_meshes.json"]          # no temporary file left

    def broken(source, target):
        raise OSError("disk full")
    monkeypatch.setattr(bedmesh.os, "replace", broken)
    with open(store.path) as handle:
        before = handle.read()
    with pytest.raises(OSError):
        store.save(entry("three", now=3.0))
    with open(store.path) as handle:
        assert handle.read() == before
    assert sorted(os.listdir(str(tmp_path))) == ["bed_meshes.json"]
    assert [m["name"] for m in store.list()] == ["two", "one"]


def test_names_are_unique_unless_overwriting_and_deleting_forgets_the_mesh(tmp_path):
    store = bedmesh.MeshStore(str(tmp_path))
    store.save(entry("one", now=1.0))
    with pytest.raises(bedmesh.MeshRefused, match="already a stored mesh"):
        store.save(entry("one"))
    store.save(entry("one", bed=60.0, now=2.0), overwrite=True)
    assert len(store.list()) == 1 and store.get("one")["bed_actual"] == 60.0
    store.delete("one")
    assert store.list() == [] and store.last_used() is None
    for call in (lambda: store.delete("one"), lambda: store.get("one")):
        with pytest.raises(bedmesh.MeshRefused, match="no stored mesh"):
            call()


def test_names_and_text_are_cleaned_and_bad_ones_refused():
    assert bedmesh.clean_name("  PEI   cold ") == "PEI cold"
    for bad in ("", "   ", None, 7, "x" * 61, "a\x00b"):
        with pytest.raises(bedmesh.MeshRefused):
            bedmesh.clean_name(bad)
    assert bedmesh.clean_text(" two\nlines\t") == "twolines" and bedmesh.clean_text(None) == ""
    assert len(bedmesh.clean_text("x" * 900)) == 400
    with pytest.raises(bedmesh.MeshRefused):
        bedmesh.clean_text(5)


def test_numbers_from_the_api_must_be_finite_and_in_range():
    assert bedmesh.checked_number("60", "the bed temperature", -20, 150) == 60.0
    assert bedmesh.checked_number(None, "the bed temperature", -20, 150) is None
    for bad in ("warm", float("nan"), float("inf"), 151, -21, True, [60]):
        with pytest.raises(bedmesh.MeshRefused, match="bed temperature"):
            bedmesh.checked_number(bad, "the bed temperature", -20, 150)
    with pytest.raises(bedmesh.MeshRefused, match="missing"):
        bedmesh.checked_number("", "the bed temperature", -20, 150, required=True)


def test_a_damaged_store_file_reads_as_empty_and_bad_entries_are_skipped(tmp_path):
    store = bedmesh.MeshStore(str(tmp_path))
    with open(store.path, "w") as handle:
        handle.write("{not json")
    assert store.list() == [] and store.last_used() is None
    with open(store.path, "w") as handle:
        json.dump(dict(meshes=[dict(name="no grid"), "junk", entry("good")], last_used=5), handle)
    assert [m["name"] for m in store.list()] == ["good"] and store.last_used() is None


def test_only_the_newest_automatic_copies_are_kept(tmp_path):
    store = bedmesh.MeshStore(str(tmp_path))
    store.save(entry("mine", now=1.0))
    for k in range(bedmesh.AUTO_KEEP + 3):
        store.save(entry("before %d" % k, now=10.0 + k, auto=True))
    names = [m["name"] for m in store.list()]
    assert "mine" in names and len(names) == bedmesh.AUTO_KEEP + 1 and "before 0" not in names
    assert store.last_used() == "mine"                       # an automatic copy is not "the mesh in use"


def test_the_listing_gives_each_stored_mesh_its_summary_and_marks_the_one_in_use(tmp_path):
    store = bedmesh.MeshStore(str(tmp_path))
    store.save(entry("a", now=1.0))
    store.save(entry("b", now=2.0))
    rows = bedmesh.listing(store.list(), store.last_used())
    assert [(r["name"], r["in_use"], r["summary"]["kind"]) for r in rows] == [("b", True, "real"), ("a", False, "real")]
    assert json.dumps(rows)


# -- what may be written to a printer ----------------------------------------------------------------

def test_a_stored_levelled_mesh_may_be_written_back():
    assert bedmesh.check_restorable(entry()) == levelled()


def test_a_stored_mesh_that_was_changed_or_is_not_a_bed_is_refused():
    def changed(**fields):
        return dict(entry(), **fields)

    g = bedmesh.json_grid(levelled())
    nan = [list(c) for c in g]
    nan[1][1] = None
    out = [list(c) for c in g]
    out[1][1] = 24.3                                         # inside 0..60 and under 3 mm of range, outside the noted range
    cases = [
        (changed(grid=nan), "not a number"),
        (changed(grid=[[50.0] * 5] * 5, range=[50.0, 50.0]), "not a levelled bed"),
        (changed(grid=[c[:4] for c in g]), "square"),
        (changed(grid=out), "outside the 22.625 to 24.170 mm it had when it was saved"),
        (changed(range=None), "does not say what range"),
        (changed(range=[24.0, 22.0]), "does not say what range"),
        (changed(range=[float("nan"), 30.0]), "does not say what range"),
        (changed(grid=[[z + 40.0 for z in c] for c in g], range=[62.0, 65.0]), "not a levelled bed"),
        (changed(grid=None), "no usable grid"),
        (changed(grid=[[1.0]]), "no usable grid"),
    ]
    for bad, why in cases:
        with pytest.raises(bedmesh.MeshRefused, match=why):
            bedmesh.check_restorable(bad)


# -- the guard's decisions --------------------------------------------------------------------------

def codes(reading, **kwargs):
    return [p["code"] for p in bedmesh.guard_problems(reading, **kwargs)]


def test_the_three_recorded_meshes_are_judged_as_a_print_would_find_them():
    assert codes(bedmesh.parse_m420(recorded(LEVELLED))) == []
    assert codes(bedmesh.parse_m420(recorded(NEVER))) == ["placeholder"]
    assert codes(bedmesh.parse_m420(recorded(ERASED))) == ["placeholder"]
    text = bedmesh.guard_problems(bedmesh.parse_m420(recorded(ERASED)))[0]["text"]
    assert "50.000" in text and "erased the print mesh" in text


def test_levelling_off_only_counts_after_the_jobs_own_home():
    off = dict(grid=levelled(), levelling=False, fade=0.0)
    assert codes(off) == [] and codes(off, after_home=True) == ["levelling_off"]
    assert codes(dict(grid=levelled(), levelling=None, fade=None), after_home=True) == []


def test_a_fade_height_a_missing_mesh_and_an_absurd_mesh_are_problems():
    assert codes(dict(grid=levelled(), levelling=True, fade=10.0)) == ["fade"]
    assert codes(dict(grid=None, levelling=True, fade=0.0)) == ["no_mesh"] and codes(None) == ["no_mesh"]
    far = [list(c) for c in levelled()]
    far[0][0] = 50.0
    assert codes(dict(grid=far, levelling=False, fade=5.0), after_home=True) == ["suspect", "fade", "levelling_off"]


def test_each_guard_setting_decides_as_it_says():
    problem = bedmesh.guard_problems(bedmesh.parse_m420(recorded(ERASED)))
    assert bedmesh.guard_action("hold", problem) == "hold"
    assert bedmesh.guard_action("hold", problem, allowed=True) == "allowed"
    assert bedmesh.guard_action("warn", problem) == "warn" and bedmesh.guard_action("warn", problem, allowed=True) == "warn"
    assert bedmesh.guard_action("off", problem) == "pass"
    for mode in ("off", "warn", "hold", "nonsense"):
        assert bedmesh.guard_action(mode, []) == "pass"
    assert bedmesh.guard_action("nonsense", problem) == "pass"


def test_the_guards_message_says_what_is_wrong_what_was_done_and_what_to_do():
    problem = bedmesh.guard_problems(bedmesh.parse_m420(recorded(ERASED)))
    held = bedmesh.guard_message(problem, "hold", dict(bed_target=60.0, nozzle_target=0.0), stored=2)
    assert held.startswith("The bed mesh is a placeholder") and "cancelled before its first move" in held
    assert "Level the bed at the touchscreen" in held and "put a stored mesh back" in held and "Print anyway" in held
    assert "bed was set to heat (bed 60 C)" in held and "switch them off yourself" in held
    cold = bedmesh.guard_message(problem, "hold", dict(bed_target=0.0, nozzle_target=0.0))
    assert "No heater was on." in cold and "save the mesh" in cold
    both = bedmesh.heaters_text(dict(bed_target=60.0, nozzle_target=205.0))
    assert "bed and nozzle were set to heat (bed 60 C, nozzle 205 C)" in both
    assert "goes on" in bedmesh.guard_message(problem, "warn") and "as you chose" in bedmesh.guard_message(problem, "allowed")


# -- the mesh for the bed temperature -----------------------------------------------------------------

def test_the_first_bed_temperature_a_job_sets_is_found_past_comments_and_zeroes():
    job = ["; generated by a slicer", "", "M140 S0 ; off", "M104 S150", "M190 S60 ; wait", "M140 S65"]
    assert bedmesh.bed_target_in(job) == 60.0
    assert bedmesh.bed_target_in(["m140 s55.5"]) == 55.5 and bedmesh.bed_target_in(["M190 R45"]) == 45.0
    assert bedmesh.bed_target_in(["G28", "G1 X1", "; M140 S60"]) is None and bedmesh.bed_target_in([]) is None
    assert bedmesh.bed_target_in(["M1400 S60"]) is None
    assert bedmesh.bed_target_in(["G1 X%d" % k for k in range(500)] + ["M140 S60"]) is None      # not in the start


def stored():
    other = [[z + 0.05 for z in c] for c in levelled()]
    return [entry("PEI cold", bed=21.0, now=1.0), entry("PEI 60", bed=59.0, target=60.0, grid=other, now=2.0),
            entry("PEI 70", bed=70.0, target=70.0, now=3.0),
            entry("glass 60", bed=60.0, target=60.0, plate="Glass", now=4.0),
            entry("copy", bed=60.0, target=60.0, auto=True, now=5.0)]


def picked(temp, last="PEI cold", window=10.0):
    return (bedmesh.pick_stored(stored(), last, temp, window)[0] or {}).get("name")


def test_the_nearest_stored_mesh_for_the_same_plate_within_the_window_is_picked():
    assert picked(60.0) == "PEI 60" and picked(64.0) == "PEI 60" and picked(66.0) == "PEI 70"
    assert picked(25.0) == "PEI cold"
    assert picked(40.5) is None and picked(90.0) is None                 # nothing within 10 C
    assert picked(40.5, window=20.0) == "PEI 60"
    assert picked(60.0, last="glass 60") == "glass 60" and picked(21.0, last="glass 60") is None
    assert picked(60.0, last="gone") is None and picked(None) is None and picked(float("nan")) is None
    why = bedmesh.pick_stored(stored(), "PEI cold", 40.5, 10.0)[1]
    assert "no stored mesh for the plate \"PEI\" is within 10 C" in why and "40.5 C" in why


def test_placeholders_and_automatic_copies_are_never_picked():
    flat = dict(entry("flat", bed=60.0, target=60.0, now=9.0), grid=[[50.0] * 5] * 5)
    entries = [entry("PEI cold", now=1.0), flat, entry("copy", bed=60.0, target=60.0, auto=True, now=5.0)]
    assert bedmesh.pick_stored(entries, "PEI cold", 60.0, 10.0)[0] is None


def test_the_plan_for_each_setting_of_mesh_by_temperature():
    entries, machine = stored(), levelled()
    assert bedmesh.auto_plan("off", machine, entries, "PEI cold", 60.0, 10.0)["action"] == "none"
    plan = bedmesh.auto_plan("ask", machine, entries, "PEI cold", 60.0, 10.0)
    assert plan["action"] == "ask" and plan["entry"]["name"] == "PEI 60" and plan["difference"] == pytest.approx(0.05)
    assert bedmesh.auto_plan("load", machine, entries, "PEI cold", 60.0, 10.0)["action"] == "load"
    same = bedmesh.auto_plan("load", machine, entries, "PEI cold", 22.0, 10.0)
    assert same["action"] == "same" and same["entry"]["name"] == "PEI cold" and "already has" in same["why"]
    none = bedmesh.auto_plan("load", machine, entries, "PEI cold", 40.5, 10.0)
    assert none["action"] == "none" and none["entry"] is None
    erased = bedmesh.auto_plan("load", [[50.0] * 5] * 5, entries, "PEI cold", 22.0, 10.0)
    assert erased["action"] == "load" and erased["difference"] > 25
    other_size = bedmesh.auto_plan("ask", [[9.0] * 3] * 3, entries, "PEI cold", 22.0, 10.0)
    assert other_size["action"] == "ask" and other_size["difference"] is None


# -- G-code that must never reach this firmware --------------------------------------------------------

@pytest.mark.parametrize("line", ["M420 S1", "M420 S0", "M420 V", "M420 Z0", "M420 S1 Z0", "M420 Z", "M420 Z-1", "M420 S1 Z-0.5", "m420 v",
                                  "G1029 P5", "G1029 A", "G1029 S", "G1029 S1", "G1029 D0.1",
                                  "G29 W I0 J0 Z9.0", "G28", "G1 X10 Z0.2", "M421 I0 J0 Z23.1", "M4200 Z5",
                                  "G270", "G2 X1 Y1 I1", "M117 fade Z10 C", "", "; G27"])
def test_harmless_lines_are_let_through(line):
    assert bedmesh.screen(line) is None


@pytest.mark.parametrize("line, send, why", [
    ("M420 Z10", None, "fade height"),
    ("M420 S1 Z10", "M420 S1", "fade height"),
    ("M420 S1 Z2.5 ; from the slicer", "M420 S1", "fade height"),
    ("m420 s1 z10", "M420 S1", "fade height"),
    ("M420S1Z10", "M420 S1", "fade height"),
    ("M420 C", None, "subtract the middle"),
    ("M420 S1 C V", "M420 S1 V", "subtract the middle"),
    ("M420 Z5 C", None, "absolute heights"),
    ("G29", None, "throws the levelled mesh away"),
    ("G29 Q", None, "throws the levelled mesh away"),
    ("g29 ; level", None, "throws the levelled mesh away"),
    ("G029", None, "throws the levelled mesh away"),
    ("G1029 W I1 J1", None, "absolute Z 13"),
    ("G1029 W", None, "absolute Z 13"),
    ("G27", None, "outside the machine's travel"),
    ("G27 P2", None, "outside the machine's travel"),
])
def test_each_harmful_line_is_stopped_or_has_the_harmful_word_cut_out(line, send, why):
    found = bedmesh.screen(line)
    assert found is not None and found["send"] == send and why in found["why"]
    assert line.strip() in found["why"]


def test_motion_and_homing_lines_are_told_apart():
    assert all(bedmesh.is_motion(c) for c in ("G0 X1", "G1 Z0.2 F600", "g1x5", "G2 X1 Y1 I1", "G3 X1 Y1 J1", "G01 X1"))
    assert not any(bedmesh.is_motion(c) for c in ("G28", "G10", "G11", "M104 S200", "G92 E0", "", "; G1 X1", "G1029 P5"))
    assert bedmesh.is_home("G28") and bedmesh.is_home("G28 X Y") and bedmesh.is_home("g28 ; home")
    assert not bedmesh.is_home("G280") and not bedmesh.is_home("G1 X1") and not bedmesh.is_home("G28.1")


def test_the_settings_help_and_the_filter_agree_on_which_fade_heights_are_stopped():
    import os
    page = open(os.path.join(os.path.dirname(__file__), os.pardir, "octoprint_laserheightprobe", "templates",
                             "laserheightprobe_settings.jinja2")).read()
    assert "<code>Z</code> above 0; <code>Z0</code> or below turns fade off and is sent" in page
    assert bedmesh.screen("M420 Z0.1")["why"].startswith("M420 Z0.1: Z0.1 would set a fade height")
    for off in ("M420 Z0", "M420 Z-0.1", "M420 Z-10"):         # planner.h: a height of 0 or below is fade off
        assert bedmesh.screen(off) is None, off
