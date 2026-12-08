# coding=utf-8
"""The focus ladder on the bed (fork issue #89): the file's generator.

A focus ladder is a burn, so OctoBurn only ever writes the FILE: the owner uploads it and presses
Print. These tests read the file the way the printer would, line by line, and check what it can
make the machine do: where the beam is on, how low the head goes, where the lines land.

The numbers are the ladder first run by hand on 2026-12-07: 13 lines from 2.0 mm above the
expected focus to 1.0 mm below it, 0.25 mm apart, 3 mm apart on the bed.
"""
import re

import pytest

from lhp_pkg import calibration as cal

FOCUS = 37.7                                 # the bed 31.95 + the 10W's 5.75, nothing fitted, no material
OFFSET = (5.6, 5.7)                          # the bridge's beam offset: machine = LightBurn + this


def ladder(**kw):
    args = dict(focus_z=FOCUS, x=120.0, y=196.0, offset=OFFSET, module_gap=2.0, z_max=334.0)
    args.update(kw)
    return cal.bed_ladder(**args)


def codes(lines):
    """The file as the printer gets it: comments and blank lines dropped."""
    return [code for code in (line.split(";")[0].strip() for line in lines) if code]


def word(code, letter):
    found = re.search(r"\b%s(-?[\d.]+)" % letter, code)
    return float(found.group(1)) if found else None


# -- the table ----------------------------------------------------------------------------------

def test_the_ladder_is_13_lines_from_2_mm_above_the_expected_focus_to_1_mm_below_it():
    rows = ladder()["rows"]
    assert [row["n"] for row in rows] == list(range(1, 14))
    assert [row["offset"] for row in rows] == [2.0, 1.75, 1.5, 1.25, 1.0, 0.75, 0.5, 0.25, 0.0, -0.25, -0.5, -0.75, -1.0]
    assert [row["z"] for row in rows] == [pytest.approx(FOCUS + row["offset"]) for row in rows]
    assert rows[0]["z"] == pytest.approx(39.7) and rows[-1]["z"] == pytest.approx(36.7)


def test_line_1_is_the_furthest_from_the_front_and_each_next_line_is_3_mm_nearer():
    rows = ladder()["rows"]
    assert [row["y"] for row in rows] == [196.0 - 3.0 * n for n in range(13)]
    assert rows[-1]["y"] == 160.0


def test_the_line_at_the_expected_focus_is_16_mm_the_whole_millimetres_13_and_the_rest_10():
    rows = ladder()["rows"]
    assert [row["length"] for row in rows] == [13.0, 10.0, 10.0, 10.0, 13.0, 10.0, 10.0, 10.0, 16.0,
                                               10.0, 10.0, 10.0, 13.0]
    assert [row["n"] for row in rows if row["expected"]] == [9]
    assert max(rows, key=lambda row: row["length"])["offset"] == 0.0


def test_a_finer_ladder_around_the_expected_focus_has_one_long_line_in_the_middle():
    rows = ladder(count=9, top=0.5, step=0.125)["rows"]
    assert [row["offset"] for row in rows] == [0.5, 0.375, 0.25, 0.125, 0.0, -0.125, -0.25, -0.375, -0.5]
    assert [row["length"] for row in rows] == [10.0] * 4 + [16.0] + [10.0] * 4


def test_the_offset_of_a_line_is_read_from_the_same_table():
    assert cal.bed_ladder_line_offset(1) == 2.0
    assert cal.bed_ladder_line_offset(9) == 0.0
    assert cal.bed_ladder_line_offset(11) == -0.5
    assert cal.bed_ladder_line_offset(4, count=9, top=0.5, step=0.125) == 0.125
    for line in (0, 14, 2.5, "x", None, True):
        with pytest.raises(cal.CalibrationError, match="from 1 to 13"):
            cal.bed_ladder_line_offset(line)


# -- the file -----------------------------------------------------------------------------------

def test_the_file_starts_with_the_beam_off_in_machine_coordinates_and_rises_above_the_top_line():
    out = ladder()
    assert codes(out["lines"])[:6] == ["M5", "G53", "G90", "G21", "M211 S1", "G0 Z44.700 F1200"]
    assert out["travel_z"] == pytest.approx(39.7 + 5.0)


def test_each_line_is_beam_off_travel_height_beam_on_at_zero_one_burn_beam_off():
    body = codes(ladder()["lines"])[6:-2]
    assert len(body) == 13 * 6
    first = body[:6]
    assert first == ["M5", "G0 X120.600 Y201.700 F3000", "G0 Z39.700 F600", "M3 S0",
                     "G1 X138.600 Y201.700 S77 F1200", "M5"]
    for n in range(13):
        m5, travel, down, on, burn, off = body[6 * n:6 * n + 6]
        assert (m5, on, off) == ("M5", "M3 S0", "M5")
        assert travel.startswith("G0 X") and down.startswith("G0 Z") and burn.startswith("G1 X")


def test_the_beam_is_never_on_while_z_moves_or_during_a_travel():
    beam = False
    for code in codes(ladder()["lines"]):
        if code.startswith("M3"):
            beam = True
            assert code == "M3 S0"                             # on at zero: the power is on the G1 only
        elif code.startswith("M5"):
            beam = False
        elif code.startswith("G0"):
            assert not beam, code
        elif code.startswith("G1"):
            assert beam and word(code, "S") == 77 and word(code, "Z") is None, code
    assert not beam


def test_the_highest_line_is_burned_first_so_z_only_goes_down_and_it_ends_beam_off_and_risen():
    lines = codes(ladder()["lines"])
    zs = [word(code, "Z") for code in lines if code.startswith("G0 Z")]
    assert zs[0] == zs[-1] == 44.7
    assert zs[1:-1] == sorted(zs[1:-1], reverse=True) and len(zs) == 15
    assert lines[-2:] == ["M5", "G0 Z44.700 F1200"]


def test_the_lead_in_is_burned_to_the_left_of_the_line_and_is_not_part_of_its_length():
    out = ladder()
    for row in out["rows"]:
        assert row["x_from"] == 115.0 and row["x_to"] == 120.0 + row["length"]
    burns = [code for code in codes(out["lines"]) if code.startswith("G1")]
    travels = [code for code in codes(out["lines"]) if code.startswith("G0 X")]
    assert all(word(code, "X") == pytest.approx(115.0 + OFFSET[0]) for code in travels)   # every line starts at the same X
    assert [word(code, "X") for code in burns] == [pytest.approx(120.0 + row["length"] + OFFSET[0]) for row in out["rows"]]
    none = ladder(lead_in=0.0)
    assert all(row["x_from"] == 120.0 for row in none["rows"])


def test_the_lines_land_where_lightburn_would_put_them_through_the_bridge_offset():
    out = ladder(offset=(2.0, -1.5))
    burns = [code for code in codes(out["lines"]) if code.startswith("G1")]
    assert [word(code, "Y") for code in burns] == [pytest.approx(row["y"] - 1.5) for row in out["rows"]]
    assert word(burns[0], "X") == pytest.approx(120.0 + 13.0 + 2.0)


def test_the_power_is_given_in_percent_and_sent_as_s_of_255():
    for percent, s in ((1, 3), (30, 77), (50, 128), (100, 255)):
        out = ladder(power=percent)
        assert out["s"] == s
        assert all(word(code, "S") == s for code in codes(out["lines"]) if code.startswith("G1"))


def test_the_file_sends_nothing_but_moves_and_the_laser_lines_and_never_homes_or_sets_an_origin():
    for code in codes(ladder()["lines"]):
        assert code.split()[0] in ("M5", "M3", "G0", "G1", "G53", "G90", "G21", "M211"), code
        assert not code.startswith(("M4", "G92", "G28", "M104", "M109", "M140", "M190", "M106"))


def test_the_header_says_in_capitals_that_it_fires_the_laser_outside_octoburns_arm():
    out = ladder(source="bed Z31.95 + 10W offset 5.75", notes=["one more line"])
    header = [line for line in out["lines"][:out["lines"].index("M5")]]
    assert all(line.startswith("; ") for line in header)
    text = "\n".join(header)
    assert "THIS FILE FIRES THE LASER" in text and "IT DOES NOT GO THROUGH OCTOBURN'S ARM" in text
    assert "HOME THE MACHINE FIRST" in text
    # the travel height is 5 mm above the top line, which is 2 mm above the focus, where the module's gap is 2 mm
    assert "CLEAR THE BED" in text and "lowest point ; about 9 mm above the material" in text.replace("\n", " ")
    assert "Expected focus Z37.700 (bed Z31.95 + 10W offset 5.75)" in text
    assert "line 1 at Z39.700, line 13 at Z36.700, travel at Z44.700" in text
    assert "LightBurn X120 Y196 (machine X125.6 Y201.7)" in text
    assert "Power 30 % (S77 of 255), 1200 mm/min" in text
    assert "The 16 mm line is the expected focus" in text and "; one more line" in text


# -- what it refuses ----------------------------------------------------------------------------

def test_a_line_more_than_1_mm_under_the_expected_focus_is_refused():
    with pytest.raises(cal.CalibrationError, match="1.25 mm under the expected focus: no line may be more than 1 mm"):
        ladder(count=14)
    with pytest.raises(cal.CalibrationError, match="under the expected focus"):
        ladder(top=1.0, step=0.5, count=6)
    assert ladder(count=12)["rows"][-1]["offset"] == -0.75


def test_a_small_module_gap_brings_the_floor_up_so_the_module_stays_half_a_millimetre_above_the_surface():
    assert cal.bed_ladder_floor(10.0) == 1.0
    assert cal.bed_ladder_floor(2.0) == 1.0
    assert cal.bed_ladder_floor(1.2) == pytest.approx(0.7)
    assert cal.bed_ladder_floor(0.3) == 0.0                    # nothing under the expected focus at all
    with pytest.raises(cal.CalibrationError, match="Module gap.*must stay 0.5 mm above the surface"):
        ladder(module_gap=1.2)                                 # the default ladder goes 1.0 under
    assert ladder(module_gap=1.2, count=11)["rows"][-1]["offset"] == -0.5
    with pytest.raises(cal.CalibrationError):
        ladder(module_gap=0.3, count=10)                       # -0.25
    assert ladder(module_gap=0.3, count=9)["rows"][-1]["offset"] == 0.0


def test_a_ladder_that_needs_the_head_above_the_z_travel_is_refused():
    with pytest.raises(cal.CalibrationError, match="above the machine's Z limit .Z40."):
        ladder(z_max=40.0)                                     # the travel height is Z44.7
    assert ladder(z_max=44.7)
    assert ladder(z_max=None)                                  # a firmware that does not say: not checked here


def test_an_expected_focus_that_would_put_the_module_under_z0_is_refused():
    with pytest.raises(cal.CalibrationError, match="below Z0"):
        ladder(focus_z=2.5)


@pytest.mark.parametrize("kw", [dict(x=3.0), dict(x=310.0), dict(y=30.0), dict(y=352.0),
                                dict(bounds=(0.0, 0.0, 130.0, 350.0)), dict(bounds=(0.0, 165.0, 320.0, 350.0))])
def test_a_ladder_that_leaves_what_the_laser_can_reach_is_refused(kw):
    with pytest.raises(cal.CalibrationError, match="outside what the laser can reach"):
        ladder(**kw)


def test_a_ladder_that_just_fits_the_bounds_is_made():
    out = ladder(x=5.0, y=36.0, bounds=(0.0, 0.0, 21.0, 36.0))
    assert out["span"] == [0.0, 0.0, 21.0, 36.0]


@pytest.mark.parametrize("power", [0, 0.5, 101, 255, -5, float("nan"), "x", None])
def test_power_outside_1_to_100_percent_is_refused(power):
    with pytest.raises(cal.CalibrationError):
        ladder(power=power)


@pytest.mark.parametrize("feed", [0, 99, 6001, -1200, float("inf"), "fast"])
def test_a_feed_outside_100_to_6000_is_refused(feed):
    with pytest.raises(cal.CalibrationError):
        ladder(feed=feed)


@pytest.mark.parametrize("kw", [dict(count=2), dict(count=42), dict(count=4.5), dict(count=True), dict(step=0.01),
                                dict(step=1.5), dict(top=-0.25), dict(top=5.25), dict(top=float("nan")),
                                dict(lead_in=-1.0), dict(lead_in=25.0), dict(pitch=0.2), dict(travel_feed=100.0),
                                dict(focus_z=float("nan")), dict(x="left"), dict(floor=-1.0)])
def test_the_ladder_checks_every_number_it_is_given(kw):
    with pytest.raises(cal.CalibrationError):
        ladder(**kw)


def test_a_ladder_with_no_line_at_the_expected_focus_is_refused():
    with pytest.raises(cal.CalibrationError, match="whole number of 0.25 mm steps"):
        ladder(top=1.9)
    with pytest.raises(cal.CalibrationError, match="above the expected focus: use more lines"):
        ladder(top=2.0, count=5)                               # +2.0 down to +1.0 only


def test_the_probe_ladder_is_still_written_the_way_it_was():
    lines = cal.focus_ladder(150.0, 150.0, 100.0, (0.0, 0.0, 0.0))
    assert codes(lines)[:5] == ["M5", "G53", "G90", "G21", "M211 S1"] and len(codes(lines)) == 6 + 13 * 6 + 2
