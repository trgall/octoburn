"""The simulator that scores a planned surface job, the scan-direction advisor, the comparison
pattern and the command-line tool."""
import importlib.util
import json
import math
import os
import re

import pytest

np = pytest.importorskip("numpy")          # skipped, not a collection error, where numpy is not installed

from lhp_pkg import surface as sf
from lhp_pkg import surface_plan as sp
from lhp_pkg import surface_sim as ss
from lhp_pkg import surface_sources as srcs

HERE = os.path.dirname(__file__)
STREAM = os.path.join(HERE, "data", "lightburn", "stream_capture_2_1_04.log")
FOCUS = 40.0
RECT = (0.0, 0.0, 100.0, 60.0)
PAD = sf.ModuleProfile([(-2, -2, 2, 2, 5.0)], name="small pad")
TAN10 = math.tan(math.radians(10.0))


def setup(field, **kw):
    kw.setdefault("profile", PAD)
    return sp.Setup(field if field.ceiling != sf.INF else field.with_ceiling("max"), FOCUS, **kw)


def job(*lines):
    return sp.read_job(["G90", "M3"] + list(lines))


def raster(x0, x1, y0, rows, speed=3000, power=128, step=0.1, over=1.25):
    out = ["G0 X%.3fY%.3f" % (x0 - over, y0), "G91"]
    for row in range(rows):
        sign = 1 if row % 2 == 0 else -1
        if row:
            out.append("G1 Y%.3f" % step)
        out += ["G1 X%.3fF%dS0" % (sign * over, speed), "G1 X%.3fS%d" % (sign * (x1 - x0), power),
                "G1 X%.3fS0" % (sign * over)]
    return out + ["G90"]


def dots(x0, y, n, speed, size=0.1):
    """n burning dots end to end, each its own move (the power alternates so they stay apart)."""
    return ["G0 X%.3fY%.3f" % (x0, y), "G91"] + ["G1 X%.3fS%d%s" % (size, 200 if k % 2 else 100, "F%d" % speed if k == 0 else "")
                                                for k in range(n)] + ["G90"]


def flat_at_focus(height=2.0):
    """Flat ground, and a head that already stands at its focus height: nothing but the job moves."""
    field = srcs.plane(RECT, 0.0, low=height)
    return field, setup(field, start_z=FOCUS + height)


# -- the motion model against hand calculations ---------------------------------------------------
def test_a_straight_burn_on_flat_ground_takes_its_length_over_its_speed_plus_one_acceleration():
    field, s = flat_at_focus()
    score = ss.simulate(sp.plan_flat(job("G0 X0Y30", "G1 X100S128F3000"), s))
    # 100 mm at 50 mm/s, from rest and to rest at 1000 mm/s2: 100 / 50 + 50 / 1000
    assert score["time"] == dict(total_s=2.05, burn_s=2.05, travel_s=0.0, hops_s=0.0)
    assert score["burn_mm"] == 100.0 and score["lines"]["moves"] == 40           # split 2.5 mm apart, all in line
    assert score["focus"]["rms"] == 0.0 and score["z"] == dict(travel_mm=0.0, burning_mm=0.0, reversals=0)


def test_a_right_angle_is_taken_at_the_junction_deviation_speed():
    field, s = flat_at_focus()
    score = ss.simulate(sp.plan_flat(job("G0 X10Y10", "G1 X50S128F1500", "G1 Y50"), s))
    v, a = 25.0, 1000.0
    corner = math.sqrt(a * 0.02 * math.sqrt(0.5) / (1 - math.sqrt(0.5)))         # 6.95 mm/s
    leg = v / a + (v - corner) / a + (40.0 - v * v / (2 * a) - (v * v - corner ** 2) / (2 * a)) / v
    assert corner == pytest.approx(6.95, abs=0.01)
    assert score["time"]["total_s"] == pytest.approx(2 * leg, abs=0.006)
    assert 3.2 < score["time"]["total_s"] < 3.28


def test_a_move_of_z_alone_is_held_to_the_z_axis_speed_and_acceleration():
    field, s = flat_at_focus(0.0)
    lines = ["G0 Z50.000 F1200", "G0 X10.000 Y10.000 Z50.000 F3000", "G0 Z40.000 F600", "G0 Z140.000 F6000"]
    score = ss.simulate_lines(lines, s)
    # 10 mm at 20 mm/s and 100 mm/s2: 0.5 + 0.2; back at 10 mm/s: 1.0 + 0.1; 100 mm at the 40 mm/s cap: 2.5 + 0.4
    assert score["time"]["hops_s"] == pytest.approx(0.7 + 1.1 + 2.9, abs=0.011)
    assert score["time"]["total_s"] == score["time"]["hops_s"] and score["time"]["burn_s"] == 0.0
    assert score["z"] == dict(travel_mm=120.0, burning_mm=0.0, reversals=2)


def test_a_burn_from_rest_is_over_dosed_while_the_head_gets_up_to_speed():
    field, s = flat_at_focus()
    bare = ss.simulate(sp.plan_flat(job("G0 X20Y30", "G1 X40S128F3000"), s))
    # slower than 50 / 1.1 for the first and last 45.45^2 / 2000 = 1.03 mm, than 50 / 1.25 for 0.8 mm
    assert bare["dose"]["over"]["10"] == pytest.approx(2 * 1.033 / 20, abs=0.001)
    assert bare["dose"]["over"]["25"] == pytest.approx(2 * 0.8 / 20, abs=0.001)
    assert bare["dose"]["mean"] == bare["dose"]["slow_time"] == pytest.approx((0.4 + 0.05) / 0.4, abs=0.001)
    # LightBurn's 1.25 mm of overscan is just enough to reach 50 mm/s. Only the job's first burn still starts
    # from rest: the "M3 S0" before it waits for the planner, as it does in a flat job through the bridge.
    run_in = ss.simulate(sp.plan_flat(job(*raster(20, 40, 30, 4)), s))
    assert run_in["dose"]["over"]["10"] == pytest.approx(1.033 / 80, abs=0.0005)
    assert run_in["dose"]["over"]["25"] == pytest.approx(0.8 / 80, abs=0.0005)
    assert run_in["dose"]["mean"] == pytest.approx(1.0 + 0.025 / 1.6, abs=0.001)
    dynamic = ss.simulate(sp.plan_flat(job("G0 X20Y30", "G1 X40S128F3000"), setup(field, start_z=FOCUS + 2.0, dynamic_power=True)))
    assert dynamic["dose"]["over"] == {"10": 0.0, "25": 0.0} and dynamic["dose"]["mean"] == 1.0     # M4: power follows speed
    assert dynamic["dose"]["dynamic_power"] and dynamic["dose"]["slow_time"] == bare["dose"]["slow_time"]


def test_the_focus_error_of_a_flat_job_on_a_ramp_is_the_ramps_own_height():
    field = srcs.plane(RECT, 10.0)
    score = ss.simulate(sp.plan_flat(job("G0 X20Y30", "G1 X80S128F1500"), setup(field, start_z=60.0)))
    f = score["focus"]
    assert f["rms"] == pytest.approx(60 * TAN10 / (2 * math.sqrt(3)), abs=0.005)      # even from -5.29 to +5.29
    assert abs(f["worst"]) == pytest.approx(30 * TAN10, abs=0.03) and f["mean"] == pytest.approx(0.0, abs=0.005)
    assert f["within"]["0.5"] == pytest.approx(0.5 / (30 * TAN10), abs=0.01)
    assert f["within"]["0.1"] == pytest.approx(0.1 / (30 * TAN10), abs=0.01)
    assert f["unmeasured_mm"] == 0.0
    low = ss.simulate(sp.plan_flat(job("G0 X20Y30", "G1 X80S128F1500"), setup(field, start_z=60.0), at="low"))
    assert low["focus"]["worst"] == pytest.approx(-60 * TAN10, abs=0.03)              # the head too low at the top


def test_dots_shorter_than_a_millimetre_are_held_back_as_the_firmware_holds_them():
    """As the firmware's planner reads: a block under 1 mm is capped at v2 = length / 0.18 x
    acceleration: 0.1 mm dots at 23.6 mm/s on flat work, so 3000 mm/min dots take about twice their time."""
    field, s = flat_at_focus()
    fast = ss.simulate(sp.plan_flat(job(*dots(30, 30, 400, 3000)), s))
    cap = math.sqrt(0.1 / 0.18 * 1000.0)
    per_dot = 2 * (math.sqrt(cap * cap + 1000.0 * 0.1) - cap) / 1000.0            # up and down inside each dot
    assert cap == pytest.approx(23.57, abs=0.01)
    assert fast["time"]["burn_s"] == pytest.approx(400 * per_dot, rel=0.03)     # and a start and an end from rest
    assert fast["dose"]["slow_time"] == pytest.approx(2.03, abs=0.08) and fast["dose"]["over"]["25"] > 0.95
    assert fast["lines"]["under_1mm"] == 400 and fast["lines"]["under_20ms"] == 400
    assert 230 <= fast["lines"]["peak_per_s"] <= 260      # about 245 lines a second
    slow = ss.simulate(sp.plan_flat(job(*dots(30, 30, 200, 1200)), s))            # 20 mm/s is under the cap
    assert slow["dose"]["slow_time"] == pytest.approx(1.0, abs=0.06) and slow["dose"]["over"]["25"] < 0.02


def test_the_model_holds_followed_dots_on_a_slope_back_further_because_z_shares_each_block():
    field = srcs.plane(RECT, 10.0)
    moves = job(*dots(30, 30, 200, 3000))
    flat = ss.simulate(sp.plan_flat(moves, setup(field, start_z=60.0)))
    follow = ss.simulate(sp.plan_follow(moves, setup(field, start_z=60.0)))
    bands = ss.simulate(sp.plan_bands(moves, setup(field, start_z=60.0), thickness=0.3))
    assert follow["time"]["burn_s"] > 1.25 * flat["time"]["burn_s"]              # Z's 100 mm/s2 is in every block
    assert bands["time"]["burn_s"] == pytest.approx(flat["time"]["burn_s"], rel=0.1)       # a band burns with Z still
    assert bands["z"]["burning_mm"] == 0.0 and follow["z"]["burning_mm"] == pytest.approx(20 * TAN10, abs=0.02)
    assert abs(follow["focus"]["worst"]) < 0.01 < abs(bands["focus"]["worst"]) <= 0.2 + 0.05


def test_a_move_of_fewer_than_six_steps_is_dropped_into_the_next_as_the_firmware_does():
    field, s = flat_at_focus()
    score = ss.simulate(sp.plan_flat(job(*dots(30, 30, 100, 600, size=0.03)), s))           # 4.8 steps each
    assert score["lines"]["dropped"] >= 45 and score["lines"]["moves"] <= 55
    assert score["burn_mm"] == pytest.approx(3.0, abs=0.04)                      # the distance is still covered


def test_z_travel_and_reversals_are_counted_per_scan_line():
    field = srcs.plane(RECT, 10.0)
    plan = sp.plan_follow(job(*raster(30, 70, 20, 6)), setup(field, start_z=60.0))
    score = ss.simulate(plan)
    assert score["z"]["burning_mm"] == pytest.approx(6 * 40 * TAN10, abs=0.05)
    down = 60.0 - FOCUS - field.height(28.75, 20)         # from where the head starts to the first line
    assert score["z"]["travel_mm"] == pytest.approx(down + 6 * 42.5 * TAN10, abs=0.05)     # the lines with their overscan
    assert score["z"]["reversals"] == 6                   # down, then up one line and down the next
    across = ss.simulate(sp.plan_follow(job(*raster(30, 70, 20, 6)), setup(srcs.plane(RECT, 10.0, direction_deg=90.0), start_z=60.0)))
    assert across["z"]["burning_mm"] == 0.0               # the slope runs across the lines: Z moves between them only
    assert across["z"]["travel_mm"] < 0.2 + 60.0


def test_the_emitters_own_lines_score_the_same_as_the_plan_they_came_from():
    field = srcs.cylinder(RECT, 40.0, half_width=30.0)
    s = setup(field, start_z=60.0, offset=(5.6, 5.7))
    plan = sp.plan_follow(job(*raster(30, 70, 20, 5)), s)
    a, b = ss.simulate(plan), ss.simulate_lines(plan.lines(), s)
    steps = ss.steps_from_lines(plan.lines())
    assert [x.kind for x in steps] == [x.kind for x in plan.steps]
    assert b["burn_mm"] == pytest.approx(a["burn_mm"], abs=0.01) and b["lines"] == a["lines"]
    assert b["time"]["total_s"] == pytest.approx(a["time"]["total_s"], rel=0.002)
    assert b["focus"]["rms"] == pytest.approx(a["focus"]["rms"], abs=0.001)
    assert b["z"]["burning_mm"] == pytest.approx(a["z"]["burning_mm"], abs=0.05)
    assert b["clearance"]["lowest"] == pytest.approx(a["clearance"]["lowest"], abs=0.005)
    assert b["strategy"] == "lines" and json.loads(json.dumps(a)) == a             # plain numbers: straight into JSON
    assert ss.simulate_job(["G90", "M3"] + raster(30, 70, 20, 5), s) == a           # and from LightBurn's lines in one call
    assert ss.simulate_job(["G90", "M3"] + raster(30, 70, 20, 5), s, "bands", thickness=0.5)["options"]["thickness"] == 0.5


def test_the_lowest_clearance_and_its_place_are_reported():
    field = srcs.step_up(RECT, 6.0, at=50.0).with_ceiling(6.0)
    pad = sf.ModuleProfile([(-4, -4, 4, 4, 2.0)], name="pad")
    moves = job("G0 X20Y30", "G1 X48S128F1500")           # to 2 mm from the block: the pad reaches over it
    blind = ss.simulate(sp.plan_flat(moves, setup(field, profile=pad, start_z=60.0), at=0.0))
    assert blind["clearance"]["lowest"] == pytest.approx(2.0 - 6.0, abs=0.01)     # the pad 4 mm into the block
    assert 44.0 <= blind["clearance"]["at"][0] <= 48.0 and blind["clearance"]["profile"] == "pad"
    kept = ss.simulate(sp.plan_follow(moves, setup(field, profile=pad, start_z=60.0, refuse="skip")))
    assert kept["clearance"]["lowest"] >= 0.5 - 1e-6
    assert kept["refused"]["count"] >= 1 and 3.0 <= kept["refused"]["mm"] <= 6.0           # whole knot intervals
    assert "would bring the laser module within" in kept["refused"]["first"]
    assert kept["burn_mm"] + kept["refused"]["mm"] == pytest.approx(28.0, abs=0.01)
    unknown = ss.simulate(sp.plan_flat(job("G0 X20Y30", "G1 X48S128F1500"),
                                       sp.Setup(srcs.plane(RECT, 0.0), FOCUS, profile=sf.ModuleProfile.plate(2.0), start_z=60.0)))
    assert unknown["clearance"]["over_unknown"] and unknown["clearance"]["lowest"] is None      # no ceiling: nothing to state
    assert "over ground with no ceiling" in ss.report(unknown) and not kept["clearance"]["over_unknown"]


# -- both strategies, side by side ------------------------------------------------------------------
def test_compare_scores_flat_follow_and_bands_on_the_same_job_and_field():
    field = srcs.plane(RECT, 10.0)
    moves = job(*raster(30, 70, 20, 10))
    results = ss.compare(moves, setup(field), ["flat", "follow", "bands 0.3", "bands 0.5"],
                         {"bands 0.3": dict(thickness=0.3), "bands 0.5": dict(thickness=0.5)})
    assert list(results) == ["flat", "follow", "bands 0.3", "bands 0.5"]
    flat, follow, b3, b5 = (results[k] for k in results)
    assert flat["burn_mm"] == follow["burn_mm"] == b3["burn_mm"] == b5["burn_mm"] == 400.0
    assert flat["focus"]["rms"] > 1.5 and follow["focus"]["rms"] < 0.01
    assert b3["focus"]["rms"] == pytest.approx(0.3 / math.sqrt(12), abs=0.02)     # even over +-T/2
    assert b5["focus"]["rms"] == pytest.approx(0.5 / math.sqrt(12), abs=0.03)
    assert b3["options"]["thickness"] == 0.3 and b5["options"]["thickness"] == 0.5
    assert b3["options"]["bands"] > b5["options"]["bands"] > 10
    assert follow["time"]["total_s"] < b5["time"]["total_s"] < b3["time"]["total_s"]       # thinner bands, more pieces
    assert b3["time"]["total_s"] > 3 * flat["time"]["total_s"]
    assert follow["z"]["reversals"] >= 9 and b3["z"]["burning_mm"] == 0.0
    text = ss.table(results)
    head = text.splitlines()[0].split()
    assert head == ["flat", "follow", "bands", "0.3", "bands", "0.5"]
    for label in ("focus error rms, mm", "dose over +10 % / +25 %", "Z reversals", "time, s", "lowest clearance, mm",
                  "burns refused, mm", "bands / pieces", "lines (most in one second)"):
        assert label in text
    md = ss.table(results, markdown=True)
    assert md.startswith("|  | flat | follow | bands 0.3 | bands 0.5 |\n|---|---|---|---|---|")
    assert "strategy" in ss.report(follow) and "follow" in ss.report(follow)


def test_compare_counts_a_burn_it_cannot_do_and_says_when_a_strategy_cannot_be_planned():
    field = srcs.plane((0, 0, 50, 60), 5.0).with_ceiling("max")                    # the job runs 20 mm off this map
    results = ss.compare(job("G0 X20Y30", "G1 X70S128F1500"), setup(field))
    assert results["follow"]["refused"]["mm"] == pytest.approx(20.0, abs=0.1)
    assert results["bands"]["refused"]["mm"] == pytest.approx(20.0, abs=0.1)
    assert results["follow"]["burn_mm"] == pytest.approx(30.0, abs=0.1)
    assert results["flat"]["focus"]["unmeasured_mm"] == pytest.approx(20.0, abs=0.3)       # the baseline burns it blind
    nowhere = ss.compare(job("G0 X200Y30", "G1 X220S128F1500"), setup(field))
    assert "none of the job's burns" in nowhere["flat"]["error"]
    assert nowhere["follow"]["burn_mm"] == 0.0 and nowhere["follow"]["refused"]["mm"] == pytest.approx(20.0)
    assert "could not be planned" in ss.table(nowhere)


# -- which way to scan ------------------------------------------------------------------------------
def test_the_advisor_picks_the_scan_direction_that_runs_along_a_cylinders_contours():
    moves = job(*raster(35, 65, 15, 30, step=1.0))        # scan lines along X
    across = ss.advise_scan(moves, srcs.cylinder(RECT, 40.0, axis="y", half_width=30.0))
    assert across["scan"] == "X" and across["better"] == "turned 90" and across["ratio"] > 20
    assert across["as_given"]["z_burning_mm"] == pytest.approx(30 * 2 * (40 - math.sqrt(40 ** 2 - 15 ** 2)), rel=0.02)
    assert across["turned"]["z_burning_mm"] < 1.0
    assert "turn the scan angle" in across["advice"] and "along Y" in across["advice"]
    along = ss.advise_scan(moves, srcs.cylinder(RECT, 40.0, axis="x", half_width=25.0))
    assert along["better"] == "as given" and along["as_given"]["z_burning_mm"] < 1.0 and "keep it" in along["advice"]
    assert along["turned"]["z_burning_mm"] > 50.0


def test_the_advisor_sees_no_difference_on_a_dome_and_will_not_compare_off_the_map():
    moves = job(*raster(35, 65, 15, 30, step=1.0))
    dome = ss.advise_scan(moves, srcs.dome((0, -20, 100, 80), 10.0, 60.0))
    assert dome["better"] == "no difference" and dome["ratio"] == pytest.approx(1.0, abs=0.1)
    diagonal = ss.advise_scan(moves, srcs.plane(RECT, 10.0, direction_deg=45.0))
    assert diagonal["better"] == "no difference"
    narrow = srcs.plane((30, 10, 70, 50), 10.0)             # wide enough for the job as it is, not turned
    wide = job(*raster(32, 68, 28, 5, step=1.0))
    off = ss.advise_scan(wide, narrow.__class__(narrow.x, narrow.y[36:46], narrow.h[36:46]))
    assert off["better"] == "as given" and "leaves the measured ground" in off["advice"]
    with pytest.raises(sf.SurfaceError, match="nothing in the job burns"):
        ss.advise_scan(job("G0 X10Y10", "G1 X20S0F800"), narrow)


# -- the comparison pattern, in LightBurn's dialect ----------------------------------------------------
SHAPES = [r"G00 G17 G40 G21 G54", r"G9[01]", r"M[34589]", r"M2", r"G1 S0",
          r"G0 X-?[\d.]+Y-?[\d.]+",
          r"G1 (X-?[\d.]+)?(Y-?[\d.]+)?(S[\d.]+)?(F[\d.]+)?(S[\d.]+)?"]


def in_dialect(line):
    return any(re.fullmatch(shape, line) for shape in SHAPES) and line != "G1 "


def test_the_comparison_pattern_is_written_as_lightburn_streams_a_job():
    recorded = ss.load_job(STREAM, after="start-3", until="pause-3")
    assert recorded[:5] == ["G00 G17 G40 G21 G54", "G90", "M4", "M8", "G0 X92.638Y104.05"]
    assert len(recorded) == 94 and all(in_dialect(line) for line in recorded)    # the shapes cover the real stream
    pattern = ss.comparison_pattern()
    assert pattern == ss.comparison_pattern() and pattern != ss.comparison_pattern(seed=2)       # seeded
    assert pattern[:4] == recorded[:4] and pattern[-5:] == ["M9", "G1 S0", "M5", "G90", "M2"]
    odd = [line for line in pattern if not in_dialect(line)]
    assert odd == []
    assert not any(" " in line[3:] for line in pattern[1:])                      # words run together, as LightBurn's do
    assert not any(re.search(r"\.\d*0(\D|$)", line) for line in pattern)         # and no trailing zeros
    assert pattern.count("G91") == 2 and "G1 X1.25F3000S0" in pattern and "G1 Y0.1" in pattern


def test_the_comparison_pattern_holds_what_the_protocol_asks_for():
    moves = sp.read_job(ss.comparison_pattern(origin=(100.0, 50.0)))
    burns = [(p, m) for p, m in zip(moves, moves[1:]) if m["fire"]]
    xs = [v for p, m in burns for v in (p["u"], m["u"])]
    ys = [v for p, m in burns for v in (p["v"], m["v"])]
    assert (min(xs), min(ys), max(xs), max(ys)) == pytest.approx((100.0, 50.0, 140.0, 80.0), abs=0.01)
    assert ss.PATTERN_SIZE == (40.0, 30.0)

    def speed(p, m):
        return round(math.hypot(m["u"] - p["u"], m["v"] - p["v"]) / m["minutes"])
    speeds = set(speed(p, m) for p, m in burns)
    assert speeds == {300, 900, 1500, 3000}
    hair = [(p, m) for p, m in burns if math.hypot(m["u"] - p["u"], m["v"] - p["v"]) > 29]
    assert sorted(speed(p, m) for p, m in hair) == [300, 300, 900, 900, 1500, 1500]         # along X and along Y
    assert sum(1 for p, m in hair if abs(m["v"] - p["v"]) < 1e-9) == 3
    fill = [(p, m) for p, m in burns if speed(p, m) == 3000 and abs(abs(m["u"] - p["u"]) - 10.0) < 1e-6]
    assert len(fill) == 80 and all(m["power"] == 128 for p, m in fill)
    assert sorted(set(round(m["v"] - 50.0, 3) for p, m in fill)) == [round(12.0 + 0.1 * k, 3) for k in range(80)]
    dither = [(p, m) for p, m in burns if speed(p, m) == 3000 and 113.9 < min(p["u"], m["u"]) and max(p["u"], m["u"]) < 124.1]
    lit = sum(abs(m["u"] - p["u"]) for p, m in dither)
    assert len(dither) > 1500 and lit == pytest.approx(0.5 * 80 * 10.0, rel=0.05)           # half the dots on
    assert min(abs(m["u"] - p["u"]) for p, m in dither) == pytest.approx(0.1)
    circles = [(p, m) for p, m in burns if speed(p, m) == 1500 and max(p["v"], m["v"]) < 60.0]
    assert sum(math.hypot(m["u"] - p["u"], m["v"] - p["v"]) for p, m in circles) == pytest.approx(2 * math.pi * 10.5, rel=0.01)


def test_the_pattern_can_be_written_a_part_at_a_time_each_where_it_lies_in_the_whole():
    whole = sp.read_job(ss.comparison_pattern())
    total = 0.0
    for part in ss.PATTERN_PARTS:
        moves = sp.read_job(ss.comparison_pattern(parts=[part]))
        burnt = sum(math.hypot(m["u"] - p["u"], m["v"] - p["v"]) for p, m in zip(moves, moves[1:]) if m["fire"])
        assert burnt > 50.0
        total += burnt
    assert total == pytest.approx(sum(math.hypot(m["u"] - p["u"], m["v"] - p["v"]) for p, m in zip(whole, whole[1:]) if m["fire"]))
    dither = sp.read_job(ss.comparison_pattern(parts=["dither"]))
    assert min(m["u"] for m in dither if m["fire"]) >= 14.0 - 1e-6 and max(m["u"] for m in dither if m["fire"]) <= 24.0 + 1e-6
    assert ss.comparison_pattern(parts=["dither"])[4] == "G0 X12.75Y12"
    with pytest.raises(sf.SurfaceError, match="no part 'stars'"):
        ss.comparison_pattern(parts=["fill", "stars"])


def test_a_saved_gcode_file_is_read_as_it_is_and_a_stream_log_without_its_status_queries(tmp_path):
    path = tmp_path / "job.gcode"
    path.write_text("G90\nM3\nG0 X1Y1\n; a comment\nG1 X5S10F600\n")
    assert ss.load_job(str(path)) == ["G90", "M3", "G0 X1Y1", "; a comment", "G1 X5S10F600"]
    whole = ss.load_job(STREAM)
    assert not any(line.startswith(("?", "$", "!")) or "\x18" in line for line in whole)
    lines = ss.load_job(STREAM, after="frame-rubberband-3", until="goto-origin-3")
    assert lines[:4] == ["G00 G17 G40 G21 G54", "G90", "G0 X80.004Y110.004", "G1 X77.501Y113.038S0F800"] and lines[-1] == "G90"
    frame = sp.read_job(lines)
    assert len(frame) == 33 and not any(mv["fire"] for mv in frame)              # LightBurn's Frame never burns


# -- the tool ---------------------------------------------------------------------------------------
@pytest.fixture
def tool():
    path = os.path.join(HERE, os.pardir, "tools", "surface_compare.py")
    spec = importlib.util.spec_from_file_location("surface_compare", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_tool_scores_a_recorded_lightburn_stream_on_a_synthetic_surface(tool, tmp_path, capsys):
    out = tmp_path / "scores.json"
    code = tool.main(["--job", STREAM, "--after", "start-3", "--until", "pause-3", "--synthetic", "plane:8deg",
                      "--band", "0.3,0.5", "--gap", "10", "--json", str(out)])
    text = capsys.readouterr().out
    assert code == 0
    assert "stream_capture_2_1_04.log: 89 moves, burns from X85.4 Y104.0 to X103.6 Y106.1" in text
    assert "surface: plane 8 deg towards 0 deg" in text and "module: plate 10 mm; 0.5 mm kept clear" in text
    head = next(line for line in text.splitlines() if "follow" in line and "flat" in line)
    assert head.split() == ["flat", "follow", "bands", "0.3", "bands", "0.5"]
    assert "scan direction: most of the burning runs along X" in text and "turn the scan angle" in text
    data = json.loads(out.read_text())
    assert sorted(data["results"]) == ["bands 0.3", "bands 0.5", "flat", "follow"]
    burned = data["results"]["flat"]["burn_mm"]
    assert burned == pytest.approx(274.3, abs=0.2)        # the 22 fill lines LightBurn had sent before Pause
    assert all(r["burn_mm"] == pytest.approx(burned, abs=0.01) for r in data["results"].values())
    assert data["results"]["follow"]["focus"]["rms"] < 0.02 < data["results"]["bands 0.3"]["focus"]["rms"] < 0.12
    assert data["results"]["flat"]["focus"]["rms"] > 0.5 and data["advice"]["better"] == "turned 90"
    assert all(r["refused"]["mm"] == 0.0 and r["clearance"]["lowest"] > 0.5 for r in data["results"].values())


def test_the_tool_reads_a_saved_map_and_takes_a_nozzle_profile(tool, tmp_path, capsys):
    field = srcs.cylinder((60, 90, 130, 125), 60.0, axis="x", half_width=17.0)
    field.save(str(tmp_path / "map.json"))
    code = tool.main(["--job", STREAM, "--after", "start-3", "--until", "pause-3", "--field", str(tmp_path / "map.json"),
                      "--nozzle", "5,2,12", "--strategies", "follow,bands", "--ceiling", "0", "--markdown", "--m4"])
    text = capsys.readouterr().out
    assert code == 0
    assert "| follow | bands 0.3 |" in text and "flat" not in text.split("scan direction")[0].split("\n\n")[1]
    assert "module: nozzle r5 at 2 mm, body at 12 mm" in text and "M4 (power follows speed)" in text
    assert "ceiling 0.00 mm" in text and "keep it as it is" in text


def test_the_tool_writes_the_test_pattern_and_says_what_is_missing(tool, tmp_path, capsys):
    out = tmp_path / "pattern.gcode"
    assert tool.main(["--make-test-pattern", str(out), "--at", "100", "60"]) == 0
    assert "40 x 30 mm from X100 Y60" in capsys.readouterr().out
    assert out.read_text().splitlines() == ss.comparison_pattern(origin=(100.0, 60.0))
    assert tool.main(["--make-test-pattern", str(tmp_path / "grid.gcode"), "--parts", "grid"]) == 0
    assert (tmp_path / "grid.gcode").read_text().splitlines() == ss.comparison_pattern(parts=["grid"])
    assert tool.main(["--job", str(out), "--synthetic", "ramp:10"]) == 2
    assert "unknown synthetic surface" in capsys.readouterr().err
    assert tool.main(["--job", str(tmp_path / "missing.gcode"), "--synthetic", "flat"]) == 2
    with pytest.raises(SystemExit):
        tool.main(["--job", str(out)])                    # neither a map nor a synthetic surface


@pytest.mark.slow
def test_the_tool_scores_the_whole_test_pattern_on_the_notes_cylinder(tool, tmp_path, capsys):
    out = tmp_path / "pattern.gcode"
    tool.main(["--make-test-pattern", str(out), "--at", "100", "100"])
    assert tool.main(["--job", str(out), "--synthetic", "cylinder:r40,axis=y,w=30", "--json", str(tmp_path / "s.json")]) == 0
    r = json.loads((tmp_path / "s.json").read_text())["results"]
    assert r["flat"]["burn_mm"] == r["follow"]["burn_mm"] == r["bands 0.3"]["burn_mm"] > 1500
    assert r["follow"]["focus"]["rms"] < 0.03 and abs(r["follow"]["focus"]["worst"]) < 0.08
    assert r["flat"]["time"]["total_s"] < r["follow"]["time"]["total_s"] < r["bands 0.3"]["time"]["total_s"]
    assert r["bands 0.3"]["z"]["burning_mm"] == 0.0 and r["follow"]["z"]["burning_mm"] > 300
