# coding=utf-8
"""Flat mode follows one stored bed slope: the fit, the emitter and the focus ladder (pure parts).

The bed is rarely parallel to the head's travel (an A350 measured about -0.25 mm per 100 mm in X
and +0.25 in Y), and the 10W's focus is good over about +-0.4 mm, so a job at one focus Z is out
of focus some 150 mm from where the focus was set. With a slope, every Z the flat emitter writes
at focus height is focus + ax * (X - x0) + ay * (Y - y0) for the point the move ends at. What
must hold: without a slope the output is what it was, byte for byte; with one every focus-height
Z lies on the slope; a lift never ends lower than before.
"""
import random
import re

import pytest

from lhp_pkg import bedplane
from lhp_pkg import calibration
from lhp_pkg import grbl_bridge as gb
from lhp_pkg import rotary_gcode as rg

# the slope the owner's machine measured, as the emitter takes it: mm per mm, focus right at machine X162 Y170
SLOPE = (-0.0025, 0.0025, 162.0, 170.0)


def _mv(u, v, g=0, fire=False, power=0.0, minutes=None):
    return dict(u=u, v=v, g=g, fire=fire, power=power, minutes=minutes)


# travels (short and long), burns cut into pieces, a burn that reverses in X (the backlash take-up),
# a beam-off G1 that goes nowhere, and LightBurn's finish move
JOB = [_mv(10.0, 10.0),
       _mv(30.0, 10.0, g=1, fire=True, power=128, minutes=20.0 / 1200),
       _mv(12.0, 14.0, g=1, fire=True, power=128, minutes=18.4 / 1200),
       _mv(14.0, 16.0),
       _mv(120.0, 60.0),
       _mv(120.0, 80.0, g=1, fire=True, power=200, minutes=20.0 / 600),
       _mv(120.0, 80.0, g=1),
       _mv(131.0, 80.0, g=1, fire=True, power=200, minutes=11.0 / 600),
       _mv(0.0, 300.0)]

# what the emitter wrote for JOB before it knew of a slope (focus Z21.4, beam offset X2, pieces of
# 5 mm, 0.52 mm of X backlash, the head found at Z150): made with the code as it was, kept here
BEFORE = [
    "G0 Z150.000 F1200",
    "G0 X10.000 Y10.000 F3000",
    "G0 X12.520 Y10.000 F3000",
    "G0 Z21.400 F600",
    "G0 X12.520 Y10.000 Z21.400 F3000",
    "M3 S0 ; beam on at zero: power is inline on each G1 (M3 waits for the planner)",
    "G1 X17.520 Y10.000 Z21.400 S128 F1200",
    "G1 X22.520 Y10.000 Z21.400 S128 F1200",
    "G1 X27.520 Y10.000 Z21.400 S128 F1200",
    "G1 X32.520 Y10.000 Z21.400 S128 F1200",
    "G1 X32.000 Y10.000 Z21.400 S128 F1203",
    "G1 X27.500 Y11.000 Z21.400 S128 F1203",
    "G1 X23.000 Y12.000 Z21.400 S128 F1203",
    "G1 X18.500 Y13.000 Z21.400 S128 F1203",
    "G1 X14.000 Y14.000 Z21.400 S128 F1203",
    "G0 X16.520 Y16.000 Z21.400 F3000",
    "G0 Z101.400 F1200",
    "G0 X122.520 Y60.000 F3000",
    "G0 Z21.400 F600",
    "G1 X122.520 Y65.000 Z21.400 S200 F600",
    "G1 X122.520 Y70.000 Z21.400 S200 F600",
    "G1 X122.520 Y75.000 Z21.400 S200 F600",
    "G1 X122.520 Y80.000 Z21.400 S200 F600",
    "G1 S0",
    "G1 X126.187 Y80.000 Z21.400 S200 F600",
    "G1 X129.853 Y80.000 Z21.400 S200 F600",
    "G1 X133.520 Y80.000 Z21.400 S200 F600",
    "G0 Z101.400 F1200",
    "G0 X2.000 Y300.000 F3000",
    "G0 Z21.400 F600",
]


def run(job=JOB, start_z=150.0, **kw):
    kw.setdefault("seg_max", 5.0)
    e = rg.FlatEmitter(21.4, 2.0, 0.0, z_max=330.0, **kw)
    e.start_z = start_z
    out = []
    for move in job:
        out += e.emit(move)
    return out


def words(line):
    return dict((k, float(v)) for k, v in re.findall(r"([XYZSF])(-?\d+\.?\d*)", line.split(";")[0]))


def rise(line):
    """A Z move on its own, upwards: the first move's rise or a lift (a descent is at F600)."""
    return re.match(r"G0 Z[\d.]+ F1200$", line) is not None


def on_slope(x, y, focus=21.4, slope=SLOPE):
    return focus + slope[0] * (x - slope[2]) + slope[1] * (y - slope[3])


# -- the emitter -----------------------------------------------------------------------------------

def test_without_a_slope_a_job_with_travels_lifts_burns_and_a_backlash_take_up_is_written_as_before():
    assert run(backlash_x=0.52) == BEFORE
    assert run(backlash_x=0.52, plane=None) == BEFORE
    # and through the context the bridge builds its emitters from
    ctx = gb.FlatContext(21.4, 2.0, 0.0, seg_max=5.0, backlash_x=0.52, z_max=330.0)
    assert ctx.plane is None and ctx.emitter().plane is None
    e = ctx.emitter()
    e.start_z = 150.0
    assert [line for move in JOB for line in e.emit(move)] == BEFORE


def test_a_slope_of_nothing_writes_the_same_job_as_no_slope():
    assert run(backlash_x=0.52, plane=(0.0, 0.0, 162.0, 170.0)) == BEFORE


def test_with_a_slope_every_focus_height_z_is_the_slope_at_the_point_the_move_ends_at():
    out = run(plane=SLOPE)                                   # no backlash term: X written is X meant
    assert len(out) == len(run())                            # nothing more is cut up: the firmware's own line follows a slope
    x = y = None
    checked = 0
    for line in out:
        w = words(line)
        x, y = w.get("X", x), w.get("Y", y)
        if "Z" not in w or rise(line):                       # a lift, or the first move's rise: checked below
            continue
        assert w["Z"] == pytest.approx(on_slope(x, y), abs=0.00051), line
        checked += 1
    assert checked == 20                                     # the first descent, both descents after a lift, every G0 and G1 piece
    # the first move comes down to the slope at its own end, and so does a lifted travel
    assert out[2] == "G0 Z%.3f F600" % on_slope(12.0, 10.0)
    assert out[out.index("G0 X122.000 Y60.000 F3000") + 1] == "G0 Z%.3f F600" % on_slope(122.0, 60.0)
    assert out[-1] == "G0 Z%.3f F600" % on_slope(2.0, 300.0)
    # tenths of a millimetre over the job, not one height
    zs = [words(line)["Z"] for line in out if line.startswith("G1 X")]
    assert max(zs) - min(zs) > 0.1 and words(out[-1])["Z"] - words(out[2])["Z"] > 0.7


def test_with_a_slope_and_x_backlash_the_height_is_that_of_the_point_meant_not_of_the_x_written():
    out = run(backlash_x=0.52, plane=SLOPE)
    assert len(out) == len(BEFORE)
    for line, before in zip(out, BEFORE):                    # the same moves in X and Y, only the heights differ
        assert re.sub(r" Z-?[\d.]+", "", line) == re.sub(r" Z-?[\d.]+", "", before)
    # moving +X the head is sent 0.52 further: the point meant is X written - 0.52
    assert out[6] == "G1 X17.520 Y10.000 Z%.3f S128 F1200" % on_slope(17.0, 10.0)
    assert out[9] == "G1 X32.520 Y10.000 Z%.3f S128 F1200" % on_slope(32.0, 10.0)
    # the take-up line: the beam stays on the point it is at, so does the height
    assert out[10] == "G1 X32.000 Y10.000 Z%.3f S128 F1203" % on_slope(32.0, 10.0)
    assert out[14] == "G1 X14.000 Y14.000 Z%.3f S128 F1203" % on_slope(14.0, 14.0)      # moving -X: no term
    assert out[15] == "G0 X16.520 Y16.000 Z%.3f F3000" % on_slope(16.0, 16.0)           # a short travel, +X again


def test_a_lift_never_ends_lower_than_without_a_slope_and_clears_the_higher_end():
    for slope in (SLOPE, (0.0025, -0.0025, 162.0, 170.0), (0.01, 0.01, 0.0, 0.0), (-0.01, -0.01, 320.0, 350.0)):
        flat, sloped = run(), run(plane=slope)
        lifts = [(words(a)["Z"], words(b)["Z"]) for a, b in zip(flat, sloped) if rise(a)]
        assert len(lifts) == 3                               # the first move's rise and two lifted travels
        for before, now in lifts:
            assert now >= before - 1e-9, slope
        # a lifted travel: 80 mm above the higher of its two ends
        i = sloped.index("G0 X122.000 Y60.000 F3000")
        ends = max(on_slope(16.0, 16.0, slope=slope), on_slope(122.0, 60.0, slope=slope), 21.4)
        assert words(sloped[i - 1])["Z"] == pytest.approx(ends + rg.FLAT_HOP, abs=0.00051)


def test_the_first_move_crosses_no_lower_than_the_highest_focus_in_the_work_area():
    steep = (0.01, 0.01, 0.0, 0.0)                           # 1 mm per 100 mm both ways: Z28.1 in the far corner
    e = rg.FlatEmitter(21.4, 2.0, 0.0, plane=steep, z_max=330.0)
    e.start_z = 21.4                                         # the head was left at focus height
    low, high = e.focus_range()
    assert low == pytest.approx(21.4 + 0.01 * 2.0) and high == pytest.approx(21.4 + 0.01 * 322.0 + 0.01 * 350.0)
    first = e.emit(_mv(10.0, 10.0))
    assert first[0] == "G0 Z%.3f F1200" % high and first[1] == "G0 X12.000 Y10.000 F3000"
    assert first[2] == "G0 Z%.3f F600" % (21.4 + 0.01 * 12.0 + 0.01 * 10.0)
    # with nothing known of the head it goes to the safe height, as before
    unknown = rg.FlatEmitter(21.4, 2.0, 0.0, plane=steep, z_max=330.0)
    assert unknown.emit(_mv(10.0, 10.0))[0] == "G0 Z200.000 F1200"


def test_a_lift_stops_at_the_z_limit_with_a_slope_too():
    e = rg.FlatEmitter(280.0, 0.0, 0.0, plane=(0.0025, 0.0, 0.0, 0.0), z_max=330.0)
    e.emit(_mv(10.0, 10.0))
    assert e.emit(_mv(300.0, 10.0))[0] == "G0 Z330.000 F1200"


def test_the_crosshair_pointer_moves_the_head_and_leaves_the_height_of_the_point_alone():
    e = rg.FlatEmitter(21.4, 2.0, 0.0, plane=SLOPE, z_max=330.0)
    e.shift(-20.0, 5.0)                                      # the cross is shown where the beam would land
    out = e.emit(_mv(100.0, 100.0))
    assert out[1] == "G0 X82.000 Y105.000 F3000" and out[-1] == "G0 X82.000 Y105.000 Z%.3f F3000" % on_slope(102.0, 100.0)
    e.shift(20.0, -5.0)
    assert e.plane == SLOPE


def test_a_slope_that_is_not_four_numbers_is_refused():
    for bad in ((0.0, 0.0, 1.0), (0.0, float("nan"), 0.0, 0.0), (0.0, 0.0, float("inf"), 0.0)):
        with pytest.raises(rg.TranslateError, match="the bed slope is not four numbers"):
            rg.FlatEmitter(21.4, plane=bad)


def test_the_context_hands_its_slope_to_every_emitter_and_surface_mode_has_none():
    ctx = gb.FlatContext(21.4, 2.0, 0.0, plane=SLOPE)
    assert ctx.plane == SLOPE and ctx.emitter().plane == SLOPE and ctx.emitter().plane == SLOPE
    assert gb.FlatContext(21.4).plane is None


# -- the fit ---------------------------------------------------------------------------------------

def readings(ax=-0.0025, ay=0.0025, noise=0.0, seed=1, n=3, box=(60.0, 60.0, 260.0, 300.0), c=0.3):
    rng = random.Random(seed)
    return [dict(x=x, y=y, h=c + ax * x + ay * y + rng.uniform(-noise, noise), lb=[x, y])
            for x, y in bedplane.grid(box[0], box[1], box[2], box[3], n, n)]


def test_the_fit_recovers_a_known_slope_from_noisy_readings():
    found = bedplane.fit(readings(noise=0.1))
    bedplane.check(found)
    assert bedplane.per_100(found["ax"]) == pytest.approx(-0.25, abs=0.08)
    assert bedplane.per_100(found["ay"]) == pytest.approx(0.25, abs=0.08)
    assert found["n"] == 9 and found["span"] == [200.0, 240.0] and found["centre"] == [160.0, 180.0]
    assert 0.0 < found["rms"] < 0.1 and found["rms"] <= found["worst"] <= 0.2
    assert all(r["used"] for r in found["readings"])
    assert bedplane.slope_text(-0.0025, 0.0025) == "-0.25 / +0.25 mm per 100 mm"
    # exact readings give the slope exactly, whatever their zero
    exact = bedplane.fit(readings(c=7.0))
    assert exact["ax"] == pytest.approx(-0.0025) and exact["ay"] == pytest.approx(0.0025) and exact["rms"] == 0.0


def test_a_reading_far_off_the_others_is_left_out_and_named():
    rows = readings(noise=0.05, n=4)
    rows[5]["h"] += 1.2                                      # a glint, a hole in the sheet
    found = bedplane.fit(rows)
    bedplane.check(found)
    left = [r for r in found["readings"] if not r["used"]]
    assert len(left) == 1 and left[0]["lb"] == rows[5]["lb"] and left[0]["miss"] == pytest.approx(1.2, abs=0.2)
    assert found["n"] == 15 and bedplane.per_100(found["ax"]) == pytest.approx(-0.25, abs=0.05)
    # in a corner, where one reading pulls the plane hardest, it is still told from the others
    rows = readings(noise=0.02)
    rows[0]["h"] -= 0.8
    found = bedplane.fit(rows)
    assert [r["used"] for r in found["readings"]] == [False] + [True] * 8
    assert bedplane.per_100(found["ay"]) == pytest.approx(0.25, abs=0.03)


def test_fewer_than_six_good_readings_are_refused():
    rows = readings()[:5]
    with pytest.raises(bedplane.BedPlaneError, match="only 5 good readings: a slope needs at least 6"):
        bedplane.check(bedplane.fit(rows))
    rows = readings()[:7]
    rows[1]["h"] += 3.0
    rows[4]["h"] -= 3.0
    with pytest.raises(bedplane.BedPlaneError, match=r"only 5 good readings \(2 left out, more than 0.5 mm off the others\)"):
        bedplane.check(bedplane.fit(rows))


def test_readings_that_span_less_than_100_mm_either_way_are_refused():
    narrow = [dict(x=100.0 + 30.0 * i, y=60.0 + 120.0 * j, h=0.0) for i in range(3) for j in range(3)]
    with pytest.raises(bedplane.BedPlaneError, match="span 60 mm in X and 240 mm in Y: they must span at least 100 mm"):
        bedplane.check(bedplane.fit(narrow))
    short = [dict(x=60.0 + 100.0 * i, y=100.0 + 40.0 * j, h=0.0) for i in range(3) for j in range(3)]
    with pytest.raises(bedplane.BedPlaneError, match="span 200 mm in X and 80 mm in Y"):
        bedplane.check(bedplane.fit(short))
    # and an area that small is refused before a reading is taken
    with pytest.raises(bedplane.BedPlaneError, match="the area is 90 by 240 mm"):
        bedplane.grid(60.0, 60.0, 150.0, 300.0)


def test_a_slope_beyond_half_a_mm_per_100_mm_is_refused():
    with pytest.raises(bedplane.BedPlaneError, match=r"the slope in X would be \+0.62 mm per 100 mm, beyond \+/-0.5: a bed "
                                                     r"does not slope that much. The sheet is probably resting on something"):
        bedplane.check(bedplane.fit(readings(ax=0.0062)))
    with pytest.raises(bedplane.BedPlaneError, match=r"the slope in Y would be -0.75 mm per 100 mm"):
        bedplane.check(bedplane.fit(readings(ay=-0.0075)))
    bedplane.check(bedplane.fit(readings(ax=0.0049, ay=-0.0049)))
    assert bedplane.SLOPE_LIMIT == 0.5 and bedplane.GAP_MARGIN == 0.5


def test_readings_that_do_not_lie_on_one_flat_slope_are_refused():
    rows = readings(n=5)
    for r in rows:                                           # a sheet bowed across X: no one reading is the odd one
        r["h"] += 0.195 * ((r["x"] - 160.0) / 50.0) ** 2
    found = bedplane.fit(rows)
    assert found["n"] == 25 and found["worst"] < bedplane.REJECT_MM
    with pytest.raises(bedplane.BedPlaneError, match=r"do not lie on one flat slope: they are 0.33 mm off it on average "
                                                     r"\(0.39 at the worst\), and at most 0.3 is allowed. Is the sheet flat"):
        bedplane.check(found)
    # a rippled one loses its readings one by one, and is refused for having too few left
    rows = readings()
    for r, bump in zip(rows, (0.4, -0.4, 0.4, -0.4, 0.4, -0.4, 0.4, -0.4, 0.4)):
        r["h"] += bump
    with pytest.raises(bedplane.BedPlaneError, match="good readings .* left out"):
        bedplane.check(bedplane.fit(rows))


def test_readings_on_one_line_or_not_numbers_give_no_slope():
    with pytest.raises(bedplane.BedPlaneError, match="not all on one line"):
        bedplane.fit([dict(x=float(i * 50), y=100.0, h=0.0) for i in range(6)])
    with pytest.raises(bedplane.BedPlaneError, match="a reading is not three numbers"):
        bedplane.fit([dict(x=1.0, y=2.0, h=float("nan"))])
    with pytest.raises(bedplane.BedPlaneError, match="2 to 5 each way"):
        bedplane.grid(0.0, 0.0, 200.0, 200.0, 6, 3)
    with pytest.raises(bedplane.BedPlaneError, match="2 by 2 is 4 readings: a slope needs at least 6"):
        bedplane.grid(0.0, 0.0, 200.0, 200.0, 2, 2)


def test_the_grid_starts_at_the_near_row_and_turns_at_each_end():
    assert bedplane.grid(260.0, 300.0, 60.0, 60.0, 3, 2) == [(60.0, 60.0), (160.0, 60.0), (260.0, 60.0),
                                                             (260.0, 300.0), (160.0, 300.0), (60.0, 300.0)]


def test_a_stored_slope_that_is_not_numbers_within_the_limit_is_not_used():
    good = dict(ax=-0.0025, ay=0.0025, centre=[160.0, 180.0], anchor=None)
    assert bedplane.clean(good) is good and bedplane.clean(dict(good, centre=None, anchor=[1.0, 2.0])) is not None
    assert bedplane.clean(dict(ax=0.001, ay=0.0)) is not None           # a typed slope: its place is kept beside it
    for bad in (None, [], dict(good, ax="0"), dict(good, ay=float("nan")), dict(good, ax=0.0051), dict(good, ax=True),
                dict(good, centre=[1.0]), dict(good, anchor=["a", 2.0])):
        assert bedplane.clean(bad) is None, bad


def test_the_focus_range_is_taken_over_the_corners():
    low, high, low_at, high_at = bedplane.focus_range(22.0, SLOPE, [(0.0, 0.0), (320.0, 0.0), (0.0, 350.0), (320.0, 350.0)])
    assert low == pytest.approx(22.0 - 0.0025 * 158.0 - 0.0025 * 170.0) and low_at == (320.0, 0.0)
    assert high == pytest.approx(22.0 + 0.0025 * 162.0 + 0.0025 * 180.0) and high_at == (0.0, 350.0)


# -- the focus ladder on the slope -------------------------------------------------------------------

def codes(lines):
    return [line.split(" ;")[0] for line in lines if not line.startswith(";")]


def test_a_ladder_without_a_slope_is_the_file_it_was():
    plain = calibration.bed_ladder(37.7, 120.0, 196.0, offset=(5.6, 5.7), module_gap=2.0, z_max=330.0)
    assert codes(plain["lines"])[6:12] == ["M5", "G0 X120.600 Y201.700 F3000", "G0 Z39.700 F600", "M3 S0",
                                           "G1 X138.600 Y201.700 S77 F1200", "M5"]
    assert "plane" not in plain and all("z_from" not in row for row in plain["rows"])
    assert not any("bed slope" in line for line in plain["lines"])
    flat = calibration.bed_ladder(37.7, 120.0, 196.0, offset=(5.6, 5.7), module_gap=2.0, z_max=330.0,
                                  plane=(0.0, 0.0, 100.0, 100.0))
    assert [row["z"] for row in flat["rows"]] == [row["z"] for row in plain["rows"]]


def test_with_a_slope_each_line_of_the_ladder_is_burned_at_its_offset_from_the_focus_on_the_slope():
    slope = (-0.0025, 0.0025, 165.6, 175.7)                  # focus right at LightBurn X160 Y170
    out = calibration.bed_ladder(37.7, 20.0, 300.0, offset=(5.6, 5.7), module_gap=2.0, z_max=330.0, plane=slope)

    def at(lx, ly):
        return 37.7 - 0.0025 * (lx - 160.0) + 0.0025 * (ly - 170.0)
    for row in out["rows"]:
        assert row["z_from"] == pytest.approx(at(row["x_from"], row["y"]) + row["offset"], abs=0.00051)
        assert row["z_to"] == pytest.approx(at(row["x_to"], row["y"]) + row["offset"], abs=0.00051)
        assert row["z"] == pytest.approx(at(20.0 + row["length"] / 2.0, row["y"]) + row["offset"], abs=0.00051)
        assert row["slope"] == pytest.approx(row["z"] - 37.7 - row["offset"], abs=0.0011)
    first, second = out["rows"][0], out["rows"][1]
    assert first["slope"] == pytest.approx(0.0025 * 133.5 + 0.0025 * 130.0, abs=0.001)     # 0.66 mm above the anchor's focus
    lines = codes(out["lines"])
    # line 1: across at the travel height, down to the slope at its start, and along the slope with the beam on
    assert lines[5:12] == ["G0 Z%.3f F1200" % out["travel_z"], "M5", "G0 X20.600 Y305.700 F3000",
                           "G0 Z%.3f F600" % first["z_from"], "M3 S0",
                           "G1 X38.600 Y305.700 Z%.3f S77 F1200" % first["z_to"], "M5"]
    # line 2: across at line 1's offset from the slope, then down to its own
    assert lines[12:15] == ["M5", "G0 X20.600 Y302.700 Z%.3f F3000" % (second["z_from"] + 0.25),
                            "G0 Z%.3f F600" % second["z_from"]]
    assert out["z_high"] == max(first["z_from"], first["z_to"]) and out["travel_z"] == pytest.approx(out["z_high"] + 5.0)
    assert out["plane"] == list(slope)
    said = [line for line in out["lines"] if "bed slope" in line][0]
    assert "-0.25 / +0.25 mm per 100 mm in X / Y, focus Z37.700 at machine X165.6 Y175.7" in said
    # the same ladder in the opposite corner sits lower by what the slope says: the proof by a burn
    far = calibration.bed_ladder(37.7, 280.0, 60.0, offset=(5.6, 5.7), module_gap=2.0, z_max=330.0, plane=slope)
    assert far["rows"][8]["offset"] == 0.0 and far["rows"][8]["z"] < 37.7 < out["rows"][8]["z"]
    assert out["rows"][8]["z"] - far["rows"][8]["z"] == pytest.approx(0.0025 * 260.0 + 0.0025 * 240.0, abs=0.002)


def test_a_ladder_on_the_slope_is_checked_at_the_heights_it_really_goes_to():
    with pytest.raises(calibration.CalibrationError, match="above the machine's Z limit"):
        calibration.bed_ladder(322.5, 20.0, 300.0, z_max=330.0, module_gap=2.0, plane=(0.0, 0.01, 0.0, 0.0))
    calibration.bed_ladder(322.5, 20.0, 300.0, z_max=330.0, module_gap=2.0)                # at one height it fits
    with pytest.raises(calibration.CalibrationError, match="below Z0"):
        calibration.bed_ladder(3.5, 300.0, 300.0, z_max=330.0, module_gap=2.0, plane=(-0.01, 0.0, 0.0, 0.0))


def test_the_ladders_place_is_checked_so_that_every_line_and_its_lead_in_stay_in_the_work_area():
    with pytest.raises(calibration.CalibrationError, match="outside what the laser can reach .*: move line 1"):
        calibration.bed_ladder(37.7, 4.0, 196.0, module_gap=2.0)                           # the lead-in would start at X-1
    with pytest.raises(calibration.CalibrationError, match="outside what the laser can reach"):
        calibration.bed_ladder(37.7, 305.0, 196.0, module_gap=2.0)                         # the long line would end at X321
    with pytest.raises(calibration.CalibrationError, match="outside what the laser can reach"):
        calibration.bed_ladder(37.7, 120.0, 30.0, module_gap=2.0)                          # line 13 would be at Y-6
    assert calibration.bed_ladder(37.7, 5.0, 36.0, module_gap=2.0)["span"] == [0.0, 0.0, 21.0, 36.0]


def test_the_middle_of_a_ladders_line_is_where_its_answer_was_read():
    assert calibration.bed_ladder_line_middle(9, 120.0, 196.0) == (128.0, 172.0)           # the long line, at the expected focus
    assert calibration.bed_ladder_line_middle(1, 120.0, 196.0) == (126.5, 196.0)           # a whole millimetre off: 13 mm long
    assert calibration.bed_ladder_line_middle(2, 120.0, 196.0) == (125.0, 193.0)
    with pytest.raises(calibration.CalibrationError, match="from 1 to 13"):
        calibration.bed_ladder_line_middle(14, 120.0, 196.0)
