"""The two planners for a surface that is not flat: follow (continuous Z) and height bands."""
import collections
import math
import random

import pytest

np = pytest.importorskip("numpy")          # skipped, not a collection error, where numpy is not installed

from lhp_pkg import rotary_gcode as rg
from lhp_pkg import surface as sf
from lhp_pkg import surface_plan as sp
from lhp_pkg import surface_sim as ss
from lhp_pkg import surface_sources as srcs

FOCUS = 40.0                                # machine Z of focus on the bed
RECT = (0.0, 0.0, 100.0, 60.0)
PAD = sf.ModuleProfile([(-2, -2, 2, 2, 5.0)], name="small pad")      # a module that clears every test slope


def setup(field, **kw):
    kw.setdefault("profile", PAD)
    kw.setdefault("start_z", FOCUS + 30.0)
    return sp.Setup(field if field.ceiling != sf.INF else field.with_ceiling("max"), FOCUS, **kw)


def job(*lines):
    return sp.read_job(["G90", "M3"] + list(lines))


def raster(x0, x1, y0, rows, speed=3000, power=128, step=0.1, over=1.25):
    """A two-way fill as LightBurn streams it: absolute G0, then relative G1 runs with S0 overscan."""
    out = ["G0 X%.3fY%.3f" % (x0 - over, y0), "G91"]
    for row in range(rows):
        sign = 1 if row % 2 == 0 else -1
        if row:
            out.append("G1 Y%.3f" % step)
        out += ["G1 X%.3fF%dS0" % (sign * over, speed), "G1 X%.3fS%d" % (sign * (x1 - x0), power),
                "G1 X%.3fS0" % (sign * over)]
    return out + ["G90"]


def dotted(x0, y, pattern, speed=3000, power=200, dot=0.1, over=1.25):
    """One scan line of dots: pattern is run lengths in dots, on and off by turns, starting on."""
    out = ["G0 X%.3fY%.3f" % (x0 - over, y), "G91", "G1 X%.3fF%dS0" % (over, speed)]
    for k, n in enumerate(pattern):
        out.append("G1 X%.3fS%d" % (n * dot, power if k % 2 == 0 else 0))
    return out + ["G1 X%.3fS0" % over, "G90"]


def burn_length(moves):
    return sum(math.hypot(m["u"] - p["u"], m["v"] - p["v"]) for p, m in zip(moves, moves[1:]) if m["fire"])


def path(plan):
    """The plan's motion as dict(kind, a, b, s, f, meta): a and b are (u, v, focal height)."""
    ox, oy = plan.setup.offset
    out, pos = [], [None, None, None]
    for step in plan.steps:
        if step.kind == "cmd":
            continue
        end = [pos[0] if step.x is None else step.x - ox, pos[1] if step.y is None else step.y - oy,
               pos[2] if step.z is None else step.z - plan.setup.focus_z]
        out.append(dict(kind=step.kind, a=tuple(pos), b=tuple(end), s=step.s, f=step.f, meta=step.meta, step=step))
        pos = end
    return out


def burns_once(moves, plan, refused=()):
    """Every burned millimetre of the job is in the plan exactly once, with its power: each burn
    step lies on its source move from t0 to t1, and the stretches of a move tile it end to end."""
    src, prev = {}, None
    for mv in moves:
        if mv["fire"] and prev is not None and math.hypot(mv["u"] - prev[0], mv["v"] - prev[1]) > 1e-9:
            src[mv["n"]] = (prev, (mv["u"], mv["v"]), mv["power"])
        prev = (mv["u"], mv["v"])
    got = collections.defaultdict(list)
    for seg in path(plan):
        if seg["kind"] != "burn":
            continue
        m = seg["meta"]
        a, b, power = src[m["n"]]
        for t, at in ((m["t0"], seg["a"]), (m["t1"], seg["b"])):
            assert at[0] == pytest.approx(a[0] + (b[0] - a[0]) * t, abs=1e-6)
            assert at[1] == pytest.approx(a[1] + (b[1] - a[1]) * t, abs=1e-6)
        assert m["power"] == power and seg["s"] == max(1, int(round(power * m["k"])))
        got[m["n"]].append((m["t0"], m["t1"]))
    left_out = set(r["n"] for r in refused)
    assert set(got) | left_out == set(src)
    for n, parts in got.items():
        if n in left_out:
            continue
        parts.sort()
        assert parts[0][0] == pytest.approx(0.0, abs=1e-9) and parts[-1][1] == pytest.approx(1.0, abs=1e-9), n
        for (_, end), (start, _) in zip(parts, parts[1:]):
            assert start == pytest.approx(end, abs=1e-9), n          # no gap and no overlap
    return len(got)


SURFACES = {
    "plane": lambda: srcs.plane(RECT, 10.0),
    "plane across": lambda: srcs.plane(RECT, 12.0, direction_deg=70.0),
    "cylinder": lambda: srcs.cylinder(RECT, 40.0, axis="y", half_width=30.0),
    "dome": lambda: srcs.dome((0, -20, 100, 80), 10.0, 60.0),
}
MIXED = (raster(30, 70, 20, 12) + ["G0 X35Y40", "G1 X65Y45S90F1500", "G1 X60Y25", "G1 X35Y40"]
         + dotted(32, 48, [1, 2, 3, 1, 1, 4, 2, 2, 5, 1] * 6))


# -- follow -------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", sorted(SURFACES))
def test_follow_keeps_every_burn_within_the_chord_tolerance_of_focus(name):
    field = SURFACES[name]()
    plan = sp.plan_follow(job(*MIXED), setup(field), dead_band=0.0)
    assert not plan.refused
    score = ss.simulate(plan)
    assert score["burn_mm"] == pytest.approx(burn_length(job(*MIXED)), abs=0.1) and score["burn_mm"] > 560
    # within a run the tolerance; a run that starts at a corner carries on from the Z it arrives with,
    # itself within the tolerance, so twice that at most, and the motor steps' rounding
    assert abs(score["focus"]["worst"]) <= 2 * 0.02 + 0.003
    assert score["focus"]["rms"] <= 0.02 and score["focus"]["within"]["0.1"] == 1.0
    for seg in path(plan):
        if seg["kind"] == "burn":
            assert abs(seg["meta"]["err0"]) <= 2 * 0.02 + 1e-6 and abs(seg["meta"]["err1"]) <= 2 * 0.02 + 1e-6


@pytest.mark.parametrize("name", sorted(SURFACES))
def test_along_one_straight_burn_the_error_is_the_chord_tolerance_at_most(name):
    field = SURFACES[name]()
    plan = sp.plan_follow(job("G0 X25Y22", "G1 X75Y41S128F1500"), setup(field), dead_band=0.0)
    assert abs(ss.simulate(plan)["focus"]["worst"]) <= 0.02 + 0.003
    assert all(abs(s["meta"]["err1"]) < 1e-9 for s in path(plan)[:-1] if s["kind"] == "burn")       # exact at every knot


def test_with_the_dead_band_the_error_is_at_most_the_band_more():
    plan = sp.plan_follow(job(*MIXED), setup(SURFACES["cylinder"]()))
    worst = abs(ss.simulate(plan)["focus"]["worst"])
    assert 0.02 < worst <= 0.05 + 0.02 + 0.003


def test_map_noise_below_the_dead_band_does_not_move_z():
    noisy = srcs.noisy(srcs.plane(RECT, 0.0, low=2.0), 0.01, seed=7)
    lines = raster(30, 70, 20, 6)
    still = ss.simulate(sp.plan_follow(job(*lines), setup(noisy)))
    assert still["z"]["burning_mm"] == 0.0 and still["z"]["reversals"] <= 1
    jitter = ss.simulate(sp.plan_follow(job(*lines), setup(noisy), dead_band=0.0))
    assert jitter["z"]["burning_mm"] > 0.3 and jitter["z"]["reversals"] > 20
    assert abs(still["focus"]["worst"]) < 0.05


def test_a_real_slope_is_followed_without_a_lag_whatever_the_dead_band():
    plan = sp.plan_follow(job("G0 X20Y30", "G1 X80S128F1500"), setup(srcs.plane(RECT, 10.0)))
    for seg in path(plan):
        if seg["kind"] == "burn":
            assert abs(seg["meta"]["err1"]) < 1e-9


def test_the_feed_is_written_for_the_3d_length_so_the_beam_keeps_lightburns_speed():
    plan = sp.plan_follow(job("G0 X20Y30", "G1 X80S128F1500", "G0 X50Y10", "G1 Y50S128F1500"), setup(srcs.plane(RECT, 20.0)))
    along = [s for s in path(plan) if s["kind"] == "burn" and s["meta"]["n"] == 4]
    across = [s for s in path(plan) if s["kind"] == "burn" and s["meta"]["n"] == 6]
    assert along and across
    assert all(s["f"] == round(1500 / math.cos(math.radians(20))) for s in along)      # 1596 on the slope
    assert all(s["f"] == 1500 for s in across)
    for s in along:                                       # time = LightBurn's millimetres over LightBurn's speed
        full = math.dist(s["a"], s["b"])
        assert full / s["f"] == pytest.approx((s["b"][0] - s["a"][0]) / 1500.0, rel=1e-3)


def test_where_z_cannot_keep_up_the_feed_and_the_power_drop_together_and_nowhere_else():
    field = srcs.plane(RECT, 30.0)
    tan30 = math.tan(math.radians(30))
    plan = sp.plan_follow(job("G0 X20Y30", "G1 X80S200F6000",        # along the slope: Z would need 57.7 mm/s
                              "G0 X50Y10", "G1 Y50S200F6000",        # across it: no Z at all
                              "G0 X20Y20", "G1 X80S200F3000"),       # along it at half the speed: 28.9 mm/s
                          setup(field))
    k = 40.0 / (100.0 * tan30)
    fast = [s for s in path(plan) if s["kind"] == "burn" and s["meta"]["n"] == 4]
    assert len(fast) >= 20
    for s in fast:
        assert s["meta"]["limit"] == "z speed" and s["meta"]["k"] == pytest.approx(k)
        assert s["s"] == round(200 * k) == 139
        assert s["f"] == round(6000 * k / math.cos(math.radians(30))) == 4800
        seconds = math.dist(s["a"], s["b"]) / (s["f"] / 60.0)
        assert (s["b"][2] - s["a"][2]) / seconds == pytest.approx(40.0, rel=1e-3)        # Z at its limit, not over
    rest = [s for s in path(plan) if s["kind"] == "burn" and s not in fast]
    assert len(rest) >= 30
    for s in rest:
        assert s["meta"]["k"] == 1.0 and s["meta"]["limit"] is None and s["s"] == 200
    assert plan.info["slowed"] == len(fast)


def test_on_a_tight_curve_the_speed_is_held_to_what_z_can_accelerate_with_the_power_scaled():
    """v <= sqrt(a_z R): 44.7 mm/s on a 20 mm radius, so 3000 mm/min (50 mm/s) is slowed to 89 %."""
    field = srcs.cylinder(RECT, 20.0, axis="y", half_width=12.0, cell=0.25)
    plan = sp.plan_follow(job("G0 X40Y30", "G1 X60S200F3000", "G0 X40Y20", "G1 X60S200F1500"), setup(field), dead_band=0.0)
    crest = [s for s in path(plan) if s["kind"] == "burn" and s["meta"]["speed"] == 3000 and 47 <= s["b"][0] <= 53]
    assert crest
    for s in crest:
        assert s["meta"]["limit"] == "curvature"
        assert s["meta"]["k"] == pytest.approx(math.sqrt(100.0 * 20.0) / 50.0, rel=0.06)
        assert s["s"] == round(200 * s["meta"]["k"])
        flat = math.hypot(s["b"][0] - s["a"][0], s["b"][1] - s["a"][1])
        assert s["f"] == pytest.approx(3000 * s["meta"]["k"] * math.dist(s["a"], s["b"]) / flat, abs=0.51)
    slow = [s for s in path(plan) if s["kind"] == "burn" and s["meta"]["speed"] == 1500]
    assert all(s["meta"]["k"] == 1.0 for s in slow)       # 25 mm/s is within what Z can do
    # and the firmware model finds nothing more to slow there: over the crest it runs at the speed written
    blocks, _ = ss._blocks(plan.steps, plan.setup.limits, (None, None, plan.setup.start_z))
    ss._speeds(blocks, plan.setup.limits)
    over = [b for b in blocks if b.kind == "burn" and b.meta["speed"] == 3000 and 47 <= b.b[0] <= 53]
    assert len(over) == len(crest)
    for b in over:
        assert min(b.v0, b.v1) >= 0.98 * b.f and b.peak == pytest.approx(b.f)


def test_no_move_of_z_alone_is_written_smaller_than_the_firmware_makes():
    head = sp.Follower(setup(srcs.plane(RECT, 0.0)))        # A350: 400 steps/mm, 6 steps at least
    head.out, head.zf = [], 10.0
    head._z_step(10.004, 1200)                            # a lift too small to make: made 6 steps
    assert head.zf == pytest.approx(10.0 + 6.01 / 400) and head.out[-1].z == pytest.approx(FOCUS + head.zf)
    head._z_step(head.zf - 0.01, 600)                     # a drop too small: left out, the head stays higher
    assert len(head.out) == 1 and head.zf == pytest.approx(10.0 + 6.01 / 400)
    head._z_step(10.5, 1200)
    assert head.zf == 10.5 and len(head.out) == 2


def test_a_cliff_is_not_followed_at_a_crawl_but_refused_and_a_faint_burn_is_never_rounded_away():
    field = srcs.step_up(RECT, 3.0, at=50.0)                # a 3 mm cliff: one cell wide in the map
    across = job("G0 X40Y30", "G1 X60S128F3000")
    with pytest.raises(sf.SurfaceError, match=r"X\d+\.\d+ Y30\.00 \(line 4\) crosses ground too steep or too sharply bent "
                                              r"to follow at 3000 mm/min: Z could only keep up at \d+ %"):
        sp.plan_follow(across, setup(field))
    kept = sp.plan_follow(across, setup(field, refuse="skip"))
    assert 2.0 <= sum(r["mm"] for r in kept.refused) <= 8.0               # the knot intervals at the cliff
    assert burns_once(across, kept, kept.refused) == 1
    assert all(s.meta["k"] >= 0.1 and s.s >= 1 for s in kept.burns())
    slow = sp.plan_follow(job("G0 X40Y30", "G1 X60S128F60"), setup(field))        # at 1 mm/s Z keeps up
    assert not slow.refused
    faint = sp.plan_follow(job("G0 X20Y30", "G1 X80S2F6000"), setup(srcs.plane(RECT, 30.0)))
    assert [s.s for s in faint.burns()] == [1] * 24       # S2 slowed to 69 %: S1, not off
    assert sp.plan_bands(job("G0 X20Y30", "G1 X30S0.4F600"), setup(srcs.plane(RECT, 5.0))).burns()[0].s == 1


def test_a_gentle_dome_at_raster_speed_is_not_slowed():
    plan = sp.plan_follow(job(*raster(30, 70, 25, 6)), setup(SURFACES["dome"]()))
    assert plan.info["slowed"] == 0


def test_knots_are_between_one_and_two_and_a_half_millimetres_apart_by_chord_error():
    def pieces(field, speed, **kw):
        plan = sp.plan_follow(job("G0 X25Y30", "G1 X75S128F%d" % speed), setup(field), **kw)
        return [s["b"][0] - s["a"][0] for s in path(plan) if s["kind"] == "burn"]
    flat = pieces(srcs.plane(RECT, 10.0), 1500)
    assert flat == pytest.approx([2.5] * 20)              # a plane needs no more than the longest
    curved = pieces(srcs.cylinder(RECT, 40.0, half_width=30.0), 1500)
    assert max(curved) <= 2.5 + 1e-9 and min(curved[:-1]) >= 1.0 - 1e-9
    assert 1.9 <= sorted(curved)[len(curved) // 2] <= 2.5     # s * s / (8 R) = 0.02 at 2.5 mm on R 40
    def crest(speed):
        plan = sp.plan_follow(job("G0 X42Y30", "G1 X58S128F%d" % speed),
                              setup(srcs.cylinder(RECT, 12.0, half_width=10.0, cell=0.25)), dead_band=0.0, min_factor=0.0)
        return [s["b"][0] - s["a"][0] for s in path(plan) if s["kind"] == "burn"]
    tight = crest(1500)
    assert min(tight[:-1]) >= 1.0 - 1e-9 and max(tight) < 1.6           # 1.39 mm keeps 0.02 on R 12
    assert min(crest(6000)[:-1]) >= 100.0 * 0.02 - 1e-9   # never under 20 ms of motion: 2 mm at 100 mm/s


def test_every_dot_of_a_dithered_run_lies_on_the_line_between_two_knots():
    field = srcs.cylinder(RECT, 40.0, axis="y", half_width=30.0)
    pattern = [1, 1, 2, 1, 3, 2, 1, 1, 1, 4] * 20         # 340 dots of 0.1 mm, on and off
    moves = job(*dotted(33, 30, pattern))
    plan = sp.plan_follow(moves, setup(field), dead_band=0.0)
    g1 = [s for s in path(plan) if s["kind"] in ("burn", "feed") and abs(s["b"][0] - s["a"][0]) > 1e-9
          and 33 - 1e-6 <= s["a"][0] and s["b"][0] <= 67 + 1e-6]
    assert len(g1) >= len(pattern)                        # every dot and gap is its own move
    slopes = [(s["b"][2] - s["a"][2]) / (s["b"][0] - s["a"][0]) for s in g1]
    turns = [g1[i]["a"][0] for i in range(1, len(g1)) if abs(slopes[i] - slopes[i - 1]) > 1e-9]
    assert 10 <= len(turns) <= 34                         # Z turns at knots only, not at each of the 200 moves
    assert min(b - a for a, b in zip(turns, turns[1:])) >= 1.0 - 1e-6
    assert max(b - a for a, b in zip(turns, turns[1:])) <= 2.5 + 1e-6
    assert burns_once(moves, plan) == len(pattern) // 2
    assert abs(ss.simulate(plan)["focus"]["worst"]) <= 0.025


def test_beam_off_overscan_follows_the_surface_so_the_burn_starts_in_focus():
    field = srcs.plane(RECT, 10.0)
    plan = sp.plan_follow(job(*raster(30, 70, 20, 2)), setup(field))
    feeds = [s for s in path(plan) if s["kind"] == "feed"]
    assert len(feeds) >= 5
    for s in feeds:
        assert s["s"] == 0 and s["b"][2] == pytest.approx(field.height(s["b"][0], s["b"][1]), abs=0.051)
    first = next(s for s in path(plan) if s["kind"] == "burn")
    assert first["a"][2] == pytest.approx(field.height(30, 20), abs=0.051)
    assert not any(s["kind"] == "z" for s in path(plan)[3:])          # no stop to set Z once the job is under way


def test_the_first_move_goes_up_before_it_goes_across_and_down():
    field = srcs.plane(RECT, 10.0)
    plan = sp.plan_follow(job("G0 X30Y30", "G1 X50S128F1500"), setup(field, start_z=None))
    lines = plan.lines()
    assert lines[:5] == rg.FlatEmitter(40.0).preamble()
    assert lines[5] == "G0 Z%.3f F1200" % rg.SAFE_HIGH    # nobody knows where the head is: well up first
    assert lines[6] == "G0 X30.000 Y30.000 Z%.3f F3000" % rg.SAFE_HIGH
    assert lines[7] == "G0 Z%.3f F600" % (FOCUS + field.height(30, 30))
    assert lines[8].startswith("M3 S0") and lines[-1] == "M5"
    known = sp.plan_follow(job("G0 X30Y30", "G1 X50S128F1500"), setup(field, start_z=120.0)).lines()
    assert known[5] == "G0 Z120.000 F1200"                # never down where it stands
    low = sp.plan_follow(job("G0 X30Y30", "G1 X50S128F1500"), setup(field, start_z=41.0)).lines()
    top = FOCUS + field.range()[1] - PAD.lowest + 0.5     # the module clear of the highest ground
    assert low[5] == "G0 Z%.3f F1200" % top


def test_a_travel_goes_straight_over_clear_ground_and_hops_over_a_ridge():
    def ridge(x, y):
        return np.where((x >= 45) & (x <= 55), 6.0, 0.0)
    field = srcs.from_function(ridge, RECT).with_ceiling(6.0)
    pad = sf.ModuleProfile([(-4, -4, 4, 4, 2.0)])
    plan = sp.plan_follow(job("G0 X10Y30", "G1 X20S128F1500", "G0 X30Y40", "G1 X35S128F1500",      # straight
                              "G0 X80Y30", "G1 X90S128F1500"), setup(field, profile=pad))           # over the ridge
    p = path(plan)
    near = next(s for s in p if s["kind"] == "travel" and s["b"][:2] == (30.0, 40.0))
    assert near["a"][2] == near["b"][2] == 0.0
    i = next(k for k, s in enumerate(p) if s["kind"] == "travel" and s["b"][:2] == (80.0, 30.0))
    up, across, down = p[i - 1], p[i], p[i + 1]
    assert up["kind"] == "z" and down["kind"] == "z"
    assert across["a"][2] == across["b"][2] == pytest.approx(6.0 - 2.0 + 0.5)       # as high as needed, no higher
    assert down["b"][2] == 0.0
    assert up["step"].line() == "G0 Z44.500 F1200" and down["step"].line() == "G0 Z40.000 F600"
    for s in p[3:]:
        gap, _ = sf.segment_clearance(field, s["a"][:2], s["b"][:2], s["a"][2], s["b"][2], pad, travel=True)
        assert gap >= 0.5 - 1e-9
    assert ss.simulate(plan)["clearance"]["lowest"] >= 0.5 - 1e-6


def two_patches(ceiling):
    def fn(x, y):
        return np.where((x <= 40) | (x >= 60), 1.0, np.nan)
    field = srcs.from_function(fn, RECT)
    return field if ceiling is None else field.with_ceiling(ceiling)


def test_over_ground_nobody_measured_the_head_stays_above_the_ceiling_and_never_comes_down():
    pad = sf.ModuleProfile([(-4, -4, 4, 4, 2.0)])
    field = two_patches(9.0)
    plan = sp.plan_follow(job("G0 X10Y30", "G1 X20S128F1500", "G0 X80Y30", "G1 X90S128F1500", "G0 X50Y30"),
                          sp.Setup(field, FOCUS, profile=pad, start_z=60.0))
    p = path(plan)
    i = next(k for k, s in enumerate(p) if s["kind"] == "travel" and s["b"][:2] == (80.0, 30.0))
    assert p[i]["a"][2] == p[i]["b"][2] == pytest.approx(9.0 - 2.0 + 0.5)           # clear of anything 9 mm tall
    park = p[-1]
    assert park["kind"] == "travel" and park["b"][:2] == (50.0, 30.0)
    assert park["b"][2] == pytest.approx(7.5)             # parked over unmeasured ground: it stays up there
    for s in p[3:]:
        if field.height(s["b"][0], s["b"][1]) is None:
            assert s["b"][2] >= s["a"][2] - 1e-9          # never a descent onto ground nobody measured
    assert ss.simulate(plan)["clearance"]["lowest"] >= 0.5 - 1e-6


def test_with_no_ceiling_unmeasured_ground_is_crossed_at_the_top_of_the_machine():
    pad = sf.ModuleProfile([(-4, -4, 4, 4, 2.0)])
    plan = sp.plan_follow(job("G0 X10Y30", "G1 X20S128F1500", "G0 X80Y30", "G1 X90S128F1500"),
                          sp.Setup(two_patches(None), FOCUS, profile=pad, start_z=60.0))
    cross = next(s for s in plan.steps if s.kind == "travel" and (s.x, s.y) == (80.0, 30.0))
    assert cross.z == rg.Z_MAX
    assert "G0 Z330.000 F1200" in plan.lines()


def test_a_burn_over_unmeasured_ground_is_refused_with_the_place_named():
    field = two_patches(1.0)                              # nothing taller than the measured ground stands beyond it
    pad = sf.ModuleProfile([(-4, -4, 4, 4, 2.0)])
    moves = job("G0 X10Y30", "G1 X30S128F1500", "G1 X50")              # line 5 runs off the measured patch
    with pytest.raises(sf.SurfaceError, match=r"LightBurn X\d+\.\d+ Y30\.00 \(line 5\) is over ground the height map does not cover"):
        sp.plan_follow(moves, sp.Setup(field, FOCUS, profile=pad, start_z=60.0))
    assert issubclass(sf.SurfaceError, rg.TranslateError)                # the bridge reports it like any refused move
    plan = sp.plan_follow(moves, sp.Setup(field, FOCUS, profile=pad, start_z=60.0, refuse="skip"))
    lit = [s for s in path(plan) if s["kind"] == "burn"]
    assert lit and max(s["b"][0] for s in lit) <= 40.0 + 1e-6            # burned up to the edge of the map, no further
    assert max(s["b"][0] for s in lit) >= 39.9
    assert plan.refused and plan.refused[0]["n"] == 5 and "does not cover" in plan.refused[0]["why"]
    assert sum(r["mm"] for r in plan.refused) == pytest.approx(10.0, abs=0.1)
    with pytest.raises(sf.SurfaceError, match="does not cover"):          # a margin keeps burns off the map's rim
        sp.plan_follow(job("G0 X10Y30", "G1 X39S128F1500"), sp.Setup(field, FOCUS, profile=pad, start_z=60.0, edge_margin=3.0))


def test_a_burn_too_close_under_a_wall_is_refused_with_the_place_named():
    field = srcs.step_up(RECT, 6.0, at=50.0).with_ceiling(6.0)
    pad = sf.ModuleProfile([(-8, -8, 8, 8, 2.0)])
    ok = sp.plan_follow(job("G0 X10Y30", "G1 X38S128F1500"), setup(field, profile=pad))
    assert not ok.refused
    with pytest.raises(sf.SurfaceError, match=r"X4\d\.\d+ Y30\.00 \(line 4\) would bring the laser module within -?\d"):
        sp.plan_follow(job("G0 X10Y30", "G1 X46S128F1500"), setup(field, profile=pad))
    with pytest.raises(sf.SurfaceError, match="unmeasured ground counts as tall as its ceiling"):
        sp.plan_follow(job("G0 X10Y30", "G1 X38S128F1500"),          # 2 mm from the edge of a map with a 9 mm ceiling
                       sp.Setup(two_patches(9.0), FOCUS, profile=pad, start_z=60.0))
    plate = sp.Setup(srcs.plane(RECT, 10.0), FOCUS, start_z=80.0)       # the default plate, and no ceiling given
    with pytest.raises(sf.SurfaceError, match="over ground nobody measured"):
        sp.plan_follow(job("G0 X40Y30", "G1 X60S128F1500"), plate)


def test_a_move_outside_the_work_area_is_refused():
    with pytest.raises(rg.TranslateError, match="outside the work area"):
        sp.plan_follow(job("G0 X30Y30", "G1 X90S128F1500"), setup(srcs.plane(RECT, 5.0), bounds=(0, 0, 80, 60)))


def test_dynamic_power_only_changes_the_line_that_switches_the_beam_on():
    field = srcs.plane(RECT, 10.0)
    plain = sp.plan_follow(job(*raster(30, 60, 20, 3)), setup(field)).lines()
    dynamic = sp.plan_follow(job(*raster(30, 60, 20, 3)), setup(field, dynamic_power=True)).lines()
    differ = [(a, b) for a, b in zip(plain, dynamic) if a != b]
    assert len(plain) == len(dynamic) and len(differ) == 1
    assert differ[0][0].startswith("M3 S0") and differ[0][1].startswith("M4 S0")


def test_the_follower_is_an_emitter_the_bridge_can_feed_one_move_at_a_time():
    field = srcs.cylinder(RECT, 40.0, half_width=30.0)
    moves = job(*MIXED)
    whole = sp.plan_follow(moves, setup(field, offset=(5.6, 5.7))).lines()
    em = sp.Follower(setup(field, offset=(5.6, 5.7)))
    assert em.prev is None and not em.armed
    out = em.preamble()
    for mv in moves:
        out += em.emit(mv)
    out += em.end()
    assert out == whole
    assert em.machine(moves[0]) == (moves[0]["u"] + 5.6, moves[0]["v"] + 5.7)
    assert em.prev == (moves[-1]["u"], moves[-1]["v"]) and not em.armed
    em.prev = None                                        # the bridge after a stop: the next move goes up first
    again = em.emit(dict(g=0, fire=False, u=50.0, v=30.0, power=0.0, minutes=None))
    assert again[0].startswith("G0 Z") and again[1].startswith("G0 X55.600 Y35.700")
    em.shift(1.0, -2.0)                                   # the crosshair pointer moves the head, not the map
    assert em.emit(dict(g=0, fire=False, u=50.0, v=30.0, power=0.0, minutes=None))[-1].startswith("G0 X56.600 Y33.700")
    em.laser_off()
    lit = em.emit(dict(g=1, fire=True, u=52.0, v=30.0, power=100.0, minutes=2.0 / 1500))
    assert lit[0].startswith("M3 S0") and lit[-1].startswith("G1 X58.600 Y33.700")


def test_a_dry_run_checks_and_times_every_burn_but_keeps_the_beam_off():
    field = srcs.plane(RECT, 30.0)
    moves = job("G0 X20Y30", "G1 X80S200F6000")
    wet = sp.Follower(setup(field))
    dry = sp.Follower(setup(field))
    dry.dry_run = True
    wet_lines = [line for mv in moves for line in wet.emit(mv)]
    dry_lines = [line for mv in moves for line in dry.emit(mv)]
    assert not any(line.startswith("M3") for line in dry_lines) and not dry.armed
    assert [line.replace(" S139 ", " S0 ") for line in wet_lines if not line.startswith("M3")] == dry_lines
    assert sum(" S139 F4800" in line for line in wet_lines) == 24 == sum(" S0 F4800" in line for line in dry_lines)
    off_map = sp.Follower(sp.Setup(two_patches(1.0), FOCUS, profile=PAD, start_z=60.0))
    off_map.dry_run = True
    off_map.emit(dict(g=0, fire=False, u=10.0, v=30.0, power=0.0, minutes=None))
    with pytest.raises(sf.SurfaceError, match="does not cover"):          # a dry run finds what the burn would refuse
        off_map.emit(dict(g=1, fire=True, u=50.0, v=30.0, power=100.0, minutes=40.0 / 1500))


def test_follow_burns_every_millimetre_once_with_its_power():
    moves = job(*MIXED)
    for name in sorted(SURFACES):
        plan = sp.plan_follow(moves, setup(SURFACES[name]()))
        assert burns_once(moves, plan) == 12 + 3 + 30
        assert plan.info["burned_mm"] == pytest.approx(burn_length(moves), abs=1e-6)


def test_a_vector_path_keeps_z_continuous_round_its_corners():
    plan = sp.plan_follow(job("G0 X35Y40", "G1 X65Y45S90F1500", "G1 X60Y25", "G1 X35Y40"), setup(SURFACES["dome"]()))
    assert not any(s["kind"] == "z" for s in path(plan)[3:])          # no beam-off Z step in the middle of a path
    assert [s.kind for s in plan.steps].count("cmd") == 5 + 1 + 1     # the preamble, one beam-on, one M5


def test_the_flat_baseline_keeps_one_height_and_refuses_nothing():
    field = srcs.plane(RECT, 10.0)
    moves = job(*raster(30, 70, 20, 4))
    plan = sp.plan_flat(moves, setup(field))
    mid = 50 * math.tan(math.radians(10))
    assert plan.strategy == "flat" and plan.info["z"] == pytest.approx(mid)
    assert set(round(s["b"][2], 6) for s in path(plan)[3:]) == {round(mid, 6)}
    assert sp.plan_flat(moves, setup(field), at="low").info["z"] == pytest.approx(30 * math.tan(math.radians(10)))
    assert sp.plan_flat(moves, setup(field), at=1.5).info["z"] == 1.5
    assert burns_once(moves, plan) == 4
    with pytest.raises(sf.SurfaceError, match="none of the job's burns"):
        sp.plan_flat(job("G0 X200Y200", "G1 X210S128F1500"), setup(field))


def test_strategies_are_planned_by_name():
    moves, s = job(*raster(30, 60, 20, 2)), setup(srcs.plane(RECT, 5.0))
    assert [sp.plan(moves, s, name).strategy for name in sp.STRATEGIES] == ["flat", "follow", "bands"]
    with pytest.raises(sf.SurfaceError, match="unknown strategy"):
        sp.plan(moves, s, "spiral")
    with pytest.raises(sf.SurfaceError, match="focus height"):
        sp.Setup(srcs.plane(RECT, 5.0), None)


# -- bands --------------------------------------------------------------------------------------
def band_pieces(plan):
    """The plan's pieces: each a list of path segments from a piece's first burn to its last."""
    pieces, cur = [], []
    for seg in path(plan):
        if seg["kind"] == "burn":
            cur.append(seg)
        elif seg["kind"] == "feed" and cur and abs(seg["b"][2] - cur[-1]["b"][2]) < 1e-9:
            cur.append(seg)                               # a gap inside the piece, or the start of its run-out
        elif cur:
            pieces.append(cur)
            cur = []
        if seg["kind"] in ("travel", "z") and cur:
            pieces.append(cur)
            cur = []
    if cur:
        pieces.append(cur)
    out = []
    for piece in pieces:
        while piece and piece[-1]["kind"] != "burn":
            piece.pop()
        out.append(piece)
    return out


def random_job(rng, box=(25.0, 15.0, 75.0, 45.0)):
    """Scan lines of random dots and runs, and random polylines, inside the box."""
    lines = []
    for _ in range(rng.randint(3, 6)):
        y = rng.uniform(box[1], box[3])
        x0 = rng.uniform(box[0], box[0] + 15)
        pattern, room = [], box[2] - x0
        while room > 3.0 and len(pattern) < 40:
            n = rng.choice([1, 1, 2, 3, 5, 20, 60])
            pattern.append(n)
            room -= n * 0.1
        if len(pattern) % 2 == 0:
            pattern.pop()
        lines += dotted(x0, y, pattern, speed=rng.choice([1500, 3000, 6000]), power=rng.randint(20, 255), over=0.0)
    for _ in range(rng.randint(1, 3)):
        pts = [(rng.uniform(box[0], box[2]), rng.uniform(box[1], box[3])) for _ in range(rng.randint(2, 6))]
        lines.append("G0 X%.3fY%.3f" % pts[0])
        for k, (x, y) in enumerate(pts[1:]):
            lines.append("G1 X%.3fY%.3f%s" % (x, y, "S%dF%d" % (rng.randint(20, 255), rng.choice([300, 900, 1500])) if k == 0 else ""))
    return job(*lines)


def random_surface(rng):
    kind = rng.choice(["plane", "cylinder", "dome", "noisy plane", "step"])
    if kind == "plane":
        return srcs.plane(RECT, rng.uniform(0, 25), direction_deg=rng.uniform(0, 360))
    if kind == "cylinder":
        return srcs.cylinder(RECT, rng.uniform(35, 120), axis=rng.choice("xy"), half_width=30.0)
    if kind == "dome":
        return srcs.dome((0, -20, 100, 80), rng.uniform(2, 12), 60.0)
    if kind == "step":
        return srcs.step_up(RECT, rng.uniform(0.2, 1.5), at=rng.uniform(35, 65), axis=rng.choice("xy"))
    return srcs.noisy(srcs.plane(RECT, rng.uniform(0, 8), direction_deg=rng.uniform(0, 360)), 0.03, seed=rng.randint(0, 99))


@pytest.mark.parametrize("seed", range(12))
def test_bands_burn_every_millimetre_of_any_job_exactly_once_with_its_power(seed):
    rng = random.Random(seed)
    field, moves = random_surface(rng), random_job(rng)
    thickness = rng.choice([0.2, 0.3, 0.5, 1.0])
    plan = sp.plan_bands(moves, setup(field, refuse="skip"), thickness=thickness, order=rng.choice(["down", "up"]))
    n = burns_once(moves, plan, plan.refused)
    assert n >= 4
    assert plan.info["burned_mm"] + sum(r["mm"] for r in plan.refused) == pytest.approx(burn_length(moves), abs=1e-6)
    follow = sp.plan_follow(moves, setup(field, refuse="skip"))           # and so does follow
    burns_once(moves, follow, follow.refused)


@pytest.mark.parametrize("seed", range(6))
def test_no_band_piece_is_shorter_than_the_minimum_unless_its_whole_stroke_is(seed):
    rng = random.Random(100 + seed)
    field = random_surface(rng)
    moves = job(*[line for k in range(6) for line in dotted(30, 18 + 4 * k, [400])])      # six 40 mm scan lines
    plan = sp.plan_bands(moves, setup(field), thickness=0.3)
    pieces = band_pieces(plan)
    assert len(pieces) >= 6
    for piece in pieces:
        length = sum(math.hypot(s["b"][0] - s["a"][0], s["b"][1] - s["a"][1]) for s in piece)
        assert length >= 1.0 - 1e-6
    strokes = sp._strokes(moves, 5.0)
    for stroke in strokes:
        for band, lo, hi, z in sp._cut(stroke, field, 0.3, 0.05, 1.0, 0.0):
            assert hi - lo >= 1.0 - 1e-9 and band is not None


@pytest.mark.parametrize("name, field", [
    ("plane 4 degrees", lambda: srcs.plane(RECT, 4.0)),
    ("plane 3 degrees, askew", lambda: srcs.plane(RECT, 3.0, direction_deg=40.0)),
    ("cylinder radius 300", lambda: srcs.cylinder(RECT, 300.0, axis="y", half_width=28.0)),
])
@pytest.mark.parametrize("thickness", [0.3, 0.5])
def test_inside_a_band_the_focus_error_is_at_most_half_its_thickness_and_the_hysteresis(name, field, thickness):
    field = field()
    plan = sp.plan_bands(job(*MIXED), setup(field), thickness=thickness, hysteresis=0.05)
    limit = thickness / 2 + 0.05
    score = ss.simulate(plan)
    assert abs(score["focus"]["worst"]) <= limit + 0.01   # the steps' rounding, a cut moved to a dot's end
    assert score["focus"]["rms"] <= limit * 0.75
    for seg in path(plan):
        if seg["kind"] == "burn":
            assert abs(seg["meta"]["err0"]) <= limit + 0.01 and abs(seg["meta"]["err1"]) <= limit + 0.01
    assert plan.info["bands"] >= 2
    for piece in band_pieces(plan):
        zs = set(round(s["b"][2], 9) for s in piece)
        assert len(zs) == 1                               # Z does not move while a piece burns


def test_a_piece_joined_from_short_ones_is_burned_at_the_middle_of_its_own_heights():
    """On a slope where a band is narrower than the shortest piece the bound cannot hold: the
    joined piece's error is half the height it covers, and nothing is dropped to hide it."""
    field = srcs.plane(RECT, 30.0)                          # a 0.3 mm band is 0.52 mm wide
    moves = job("G0 X30Y30", "G1 X70S128F1500")
    plan = sp.plan_bands(moves, setup(field), thickness=0.3)
    assert burns_once(moves, plan) == 1
    tan30 = math.tan(math.radians(30))
    for piece in band_pieces(plan):
        length = piece[-1]["b"][0] - piece[0]["a"][0]
        assert 1.0 - 1e-6 <= length < 2.0
        assert piece[0]["a"][2] == pytest.approx(field.height(0.5 * (piece[0]["a"][0] + piece[-1]["b"][0]), 30), abs=0.03)
        assert abs(piece[0]["meta"]["err0"]) == pytest.approx(0.5 * length * tan30, abs=0.03)
    assert 0.25 < abs(ss.simulate(plan)["focus"]["worst"]) < 0.5 * 2.0 * tan30


def test_hysteresis_keeps_a_noisy_band_edge_from_shredding_a_line():
    # a line that runs along a band edge (height 0.6 = 2 x 0.3) on ground with +-0.03 of noise
    field = srcs.noisy(srcs.plane(RECT, 0.0, low=0.6), 0.015, seed=2)
    moves = job("G0 X20Y30", "G1 X80S128F1500")
    stroke = sp._strokes(moves, 5.0)[0]
    raw = sp._cut(stroke, field, 0.3, 0.0, 0.0, 0.0)
    assert len(raw) > 20                                  # no hysteresis, no minimum: specks
    held = sp._cut(stroke, field, 0.3, 0.05, 1.0, 0.0)
    assert len(held) == 1
    plan = sp.plan_bands(moves, setup(field), thickness=0.3)
    assert plan.info["pieces"] == 1 and abs(ss.simulate(plan)["focus"]["worst"]) <= 0.15 + 0.05 + 0.01


def test_bands_are_burned_highest_first_unless_asked_otherwise():
    field = srcs.plane(RECT, 5.0)
    moves = job(*raster(30, 70, 20, 8))
    down = sp.plan_bands(moves, setup(field), thickness=0.5)
    bands = [s.meta["band"] for s in down.burns()]
    assert bands == sorted(bands, reverse=True) and len(set(bands)) == down.info["bands"] >= 7
    for s in down.burns():                                # each burn's Z lies in its band: from band to band Z only steps down
        assert s.meta["band"] * 0.5 - 1e-9 <= s.z - FOCUS <= (s.meta["band"] + 1) * 0.5 + 1e-9
    up = sp.plan_bands(moves, setup(field), thickness=0.5, order="up")
    assert [s.meta["band"] for s in up.burns()] == sorted(bands)
    assert down.info["order"] == "down" and up.info["order"] == "up"
    with pytest.raises(sf.SurfaceError, match="order"):
        sp.plan_bands(moves, setup(field), order="sideways")
    with pytest.raises(sf.SurfaceError, match="thickness"):
        sp.plan_bands(moves, setup(field), thickness=0)


def test_a_two_way_scan_stays_two_way_inside_a_band_region():
    field = srcs.plane(RECT, 5.0)
    plan = sp.plan_bands(job(*raster(30, 70, 20, 8)), setup(field), thickness=0.5)
    by_band = collections.defaultdict(list)
    for piece in band_pieces(plan):
        by_band[piece[0]["meta"]["band"]].append(piece)
    full = [pieces for pieces in by_band.values() if len(pieces) == 8]
    assert len(full) >= 4
    for pieces in full:
        signs = [1 if p[-1]["b"][0] > p[0]["a"][0] else -1 for p in pieces]
        assert signs == [signs[0] * (-1) ** k for k in range(8)]          # serpentine: each line back the other way
        for a, b in zip(pieces, pieces[1:]):                             # and the next piece starts beside the last
            assert math.hypot(b[0]["a"][0] - a[-1]["b"][0], b[0]["a"][1] - a[-1]["b"][1]) < 2.0


def test_every_band_piece_has_a_beam_off_run_in_and_run_out_long_enough_to_reach_speed():
    field = srcs.plane(RECT, 5.0)
    plan = sp.plan_bands(job(*raster(30, 70, 20, 4, speed=3000)), setup(field), thickness=0.5)
    p = path(plan)
    need = 50.0 ** 2 / (2 * 1000.0)                        # 1.25 mm from rest to 50 mm/s
    starts = [k for k, s in enumerate(p) if s["kind"] == "burn" and p[k - 1]["kind"] != "burn"]
    ends = [k for k, s in enumerate(p) if s["kind"] == "burn" and p[k + 1]["kind"] != "burn"]
    assert len(starts) == len(ends) == plan.info["pieces"] >= 20
    for k in starts:
        run, j = 0.0, k - 1
        while p[j]["kind"] == "feed":
            assert p[j]["s"] == 0 and p[j]["f"] >= 3000
            assert math.hypot(p[j]["b"][0] - p[j]["a"][0], p[j]["b"][1] - p[j]["a"][1]) >= 1.0      # no move under 1 mm
            run += math.hypot(p[j]["b"][0] - p[j]["a"][0], p[j]["b"][1] - p[j]["a"][1])
            j -= 1
        assert run >= need * 1.2 and p[j]["kind"] in ("travel", "z")
        assert abs(p[k - 1]["b"][1] - p[k]["b"][1]) < 1e-9             # along the scan line
    for k in ends:
        run, j = 0.0, k + 1
        while j < len(p) and p[j]["kind"] == "feed":
            run += math.hypot(p[j]["b"][0] - p[j]["a"][0], p[j]["b"][1] - p[j]["a"][1])
            j += 1
        assert run >= need * 1.2
    score = ss.simulate(plan)
    assert score["dose"]["over"]["10"] < 0.02             # so every piece is burned at speed


WALL = sf.ModuleProfile([(-4, -4, 4, 4, 2.0)], name="pad 8 mm, 2 mm gap")


def wall_job():
    """Low ground beside a 6 mm block, a burn on each: the collision case for bands."""
    field = srcs.step_up(RECT, 6.0, at=50.0).with_ceiling(6.0)
    moves = job("G0 X20Y30", "G1 X40S128F1500", "G0 X60Y30", "G1 X80S128F1500", "G0 X25Y34", "G1 X40S128F1500")
    return field, moves


@pytest.mark.parametrize("order", ["down", "up"])
def test_between_a_low_band_and_higher_ground_the_head_rises_before_it_crosses(order):
    field, moves = wall_job()
    plan = sp.plan_bands(moves, setup(field, profile=WALL), thickness=0.5, order=order)
    assert burns_once(moves, plan) == 3 and plan.info["bands"] == 2
    p = path(plan)
    for s in p[3:]:
        gap, where = sf.segment_clearance(field, s["a"][:2], s["b"][:2], s["a"][2], s["b"][2], WALL)
        assert gap >= 0.5 - 1e-6, (s["step"].line(), where)
    assert ss.simulate(plan)["clearance"]["lowest"] >= 0.5 - 1e-6
    cross = [k for k, s in enumerate(p) if k > 3 and s["kind"] == "travel" and (s["a"][0] - 50) * (s["b"][0] - 50) < 0]
    assert len(cross) == 1                                # the low pieces are done together: one crossing
    k = cross[0]
    assert p[k]["a"][2] == p[k]["b"][2] >= 6.0 - 2.0 + 0.5 - 1e-9          # level, and clear of the block
    if order == "up":
        assert p[k - 1]["kind"] == "z" and p[k - 1]["b"][2] > p[k - 1]["a"][2]     # up first, in place, then across
    else:
        assert p[k + 1]["kind"] == "z" and p[k + 1]["b"][2] < p[k + 1]["a"][2]     # across first, then down


def test_without_that_rule_the_same_job_puts_the_module_into_the_block():
    field, moves = wall_job()
    blind = sp.plan_bands(moves, setup(field, profile=WALL, check_clearance=False), thickness=0.5, order="up")
    assert ss.simulate(blind)["clearance"]["lowest"] < -1.0


def test_a_band_run_in_beside_a_wall_is_lifted_or_cut_short_never_driven_into_it():
    field = srcs.step_up(RECT, 6.0, at=50.0).with_ceiling(6.0)
    # a burn on the low ground that ends 5 mm from the wall, at a speed whose run-out is 6.25 mm long
    moves = job("G0 X20Y30", "G1 X45S128F6000", "G0 X20Y32", "G1 X30S128F6000")
    plan = sp.plan_bands(moves, setup(field, profile=sf.ModuleProfile([(-1, -1, 1, 1, 2.0)])), thickness=0.5)
    assert burns_once(moves, plan) == 2
    score = ss.simulate(plan)
    assert score["clearance"]["lowest"] >= 0.5 - 1e-6
    out = [s for s in path(plan) if s["kind"] == "feed" and s["b"][0] > 45.0]
    assert out and max(s["b"][0] for s in out) < 49.0     # cut short of the 6.25 mm it would like
    free = [s for s in path(plan) if s["kind"] == "feed" and 30.0 < s["b"][0] < 40.0 and abs(s["b"][1] - 32) < 1e-9]
    assert max(s["b"][0] for s in free) == pytest.approx(30.0 + 1.25 * 100.0 ** 2 / 2000.0)
    assert [round(s["b"][0] - s["a"][0], 4) for s in free] == [2.0833] * 3     # equal moves, none under 20 ms at 100 mm/s


def test_bands_cross_unmeasured_ground_above_its_ceiling_and_refuse_to_burn_on_it():
    field = two_patches(9.0)
    pad = sf.ModuleProfile([(-4, -4, 4, 4, 2.0)])
    moves = job("G0 X10Y30", "G1 X30S128F1500", "G0 X70Y30", "G1 X90S128F1500")
    plan = sp.plan_bands(moves, sp.Setup(field, FOCUS, profile=pad, start_z=60.0), thickness=0.5)
    p = path(plan)
    cross = [s for s in p[3:] if s["kind"] == "travel" and (s["a"][0] - 50) * (s["b"][0] - 50) < 0]
    assert len(cross) == 1 and cross[0]["a"][2] == cross[0]["b"][2] == pytest.approx(7.5)
    for s in p[3:]:
        if field.height(s["b"][0], s["b"][1]) is None:
            assert s["b"][2] >= s["a"][2] - 1e-9
    assert ss.simulate(plan)["clearance"]["lowest"] >= 0.5 - 1e-6
    off, bare = job("G0 X10Y30", "G1 X50S128F1500"), two_patches(1.0)
    with pytest.raises(sf.SurfaceError, match=r"\(line 4\) is over ground the height map does not cover"):
        sp.plan_bands(off, sp.Setup(bare, FOCUS, profile=pad, start_z=60.0))
    kept = sp.plan_bands(off, sp.Setup(bare, FOCUS, profile=pad, start_z=60.0, refuse="skip"))
    assert kept.info["burned_mm"] == pytest.approx(30.0, abs=0.05)        # the measured part is burned, the rest listed
    assert sum(r["mm"] for r in kept.refused) == pytest.approx(10.0, abs=0.05)
    assert max(s["b"][0] for s in path(kept) if s["kind"] == "burn") == pytest.approx(40.0, abs=0.05)


def test_a_dotted_line_is_cut_between_bands_with_its_gaps_and_dots_kept_whole_where_it_can():
    field = srcs.plane(RECT, 6.0)
    moves = job(*dotted(30, 30, [3, 2, 1, 1, 5, 3] * 25))
    plan = sp.plan_bands(moves, setup(field), thickness=0.3)
    assert burns_once(moves, plan) == 75
    assert plan.info["pieces"] >= 8
    lengths = [math.hypot(s["b"][0] - s["a"][0], s["b"][1] - s["a"][1]) for s in path(plan) if s["kind"] == "burn"]
    assert min(lengths) >= 0.05 - 1e-9                    # no sliver of a dot left beside a cut
    for piece in band_pieces(plan):
        assert piece[0]["kind"] == "burn" and piece[-1]["kind"] == "burn"      # a piece starts and ends on a burn
        assert any(s["kind"] == "feed" for s in piece)    # and runs through its gaps at the same Z


# -- anything, anywhere: the invariants that keep the module off the work ------------------------
def rough_surface(rng):
    kind = rng.choice(["plane", "cylinder", "dome", "step", "ridge", "noisy", "hole", "bumps"])
    if kind == "plane":
        f = srcs.plane(RECT, rng.uniform(0, 35), direction_deg=rng.uniform(0, 360))
    elif kind == "cylinder":
        r = rng.uniform(15, 120)
        f = srcs.cylinder(RECT, r, axis=rng.choice("xy"), half_width=min(rng.uniform(8, 30), 0.95 * r))
    elif kind == "dome":
        f = srcs.dome((0, -20, 100, 80), rng.uniform(2, 25), rng.uniform(25, 60))
    elif kind == "step":
        f = srcs.step_up(RECT, rng.uniform(0.2, 8), at=rng.uniform(30, 70), axis=rng.choice("xy"))
    elif kind == "ridge":
        a, w, h = rng.uniform(30, 60), rng.uniform(2, 15), rng.uniform(1, 9)
        f = srcs.from_function(lambda x, y: np.where((x >= a) & (x <= a + w), h, 0.0), RECT)
    elif kind == "noisy":
        f = srcs.noisy(srcs.plane(RECT, rng.uniform(0, 12), direction_deg=rng.uniform(0, 360)), rng.uniform(0.01, 0.15),
                     seed=rng.randint(0, 99))
    elif kind == "hole":
        cx, cy, r = rng.uniform(30, 70), rng.uniform(15, 45), rng.uniform(3, 12)
        tilt = math.tan(math.radians(rng.uniform(0, 15)))
        f = srcs.from_function(lambda x, y: np.where((x - cx) ** 2 + (y - cy) ** 2 < r * r, np.nan, tilt * x), RECT)
    else:
        k1, k2, amp = rng.uniform(0.1, 0.5), rng.uniform(0.1, 0.5), rng.uniform(0.3, 3)
        f = srcs.from_function(lambda x, y: amp * (2 + np.sin(k1 * x) + np.cos(k2 * y)), RECT)
    ceiling = rng.choice(["max", "max", None, 0.0, 3.0])
    return f if ceiling is None else f.with_ceiling(ceiling)


def some_module(rng):
    kind = rng.choice(["pad", "nozzle", "plate"])
    if kind == "pad":
        r = rng.uniform(1, 6)
        return sf.ModuleProfile([(-r, -r, r, r, rng.uniform(1.5, 6))])
    if kind == "nozzle":
        return sf.ModuleProfile.nozzle(rng.uniform(1.5, 3), rng.uniform(2, 6), rng.uniform(8, 15))
    return sf.ModuleProfile.plate(rng.uniform(2, 12))


def anything(seed):
    rng = random.Random(1000 + seed)
    field, module = rough_surface(rng), some_module(rng)
    moves = random_job(rng, box=(10.0, 5.0, 90.0, 55.0))
    if rng.random() < 0.5:
        moves += job(*raster(rng.uniform(15, 40), rng.uniform(50, 85), rng.uniform(10, 40), rng.randint(2, 8),
                             speed=rng.choice([1500, 3000, 6000])))
        for i, mv in enumerate(moves):
            mv["n"] = i + 1
    margin = rng.choice([0.3, 0.5, 1.0])
    s = sp.Setup(field, FOCUS, profile=module, margin=margin, refuse="skip", start_z=rng.choice([None, 60.0, 45.0]),
                 edge_margin=rng.choice([0.0, 0.0, 1.0]))
    plans = [sp.plan_follow(moves, s, dead_band=rng.choice([0.0, 0.05])),
             sp.plan_bands(moves, s, thickness=rng.choice([0.2, 0.3, 0.5, 1.0]), order=rng.choice(["up", "down"]))]
    for plan in plans:
        burns_once(moves, plan, plan.refused)             # every burn is burned once, or listed as refused: never lost
        assert plan.info["burned_mm"] + sum(r["mm"] for r in plan.refused) == pytest.approx(burn_length(moves), abs=1e-6)
        assert all(step.s >= 1 for step in plan.burns())
        z = None
        for step in plan.steps:                           # no move of Z alone that the firmware would leave out
            if step.kind == "z" and z is not None:
                assert abs(step.z - z) * s.limits.steps[2] >= s.limits.min_steps, step.line()
            z = step.z if step.z is not None else z
        # on the path as planned (a machine with no motor steps) the module keeps its margin
        # everywhere, burning or not, exactly
        exact = ss.simulate(plan, sp.Limits(steps=(1e7, 1e7, 1e7), min_steps=1))["clearance"]
        assert exact["lowest"] is None or exact["lowest"] >= margin - 1e-6, plan.strategy
        # on the machine every point is rounded to a motor step, which can only take off what
        # half a step moves the module's need (steepest at a cliff in the map); no move of Z is
        # written so small that the firmware leaves it out; the score is given to 0.001 mm
        score = ss.simulate(plan)
        if field.ceiling != sf.INF:
            assert not score["clearance"]["over_unknown"]
        least = score["clearance"]["lowest"]
        assert least is None or least >= margin - step_rounding(field, module, s.limits) - 0.0005, plan.strategy


def step_rounding(field, module, limits):
    """The most that rounding a point to the motor steps can lower the clearance over this field:
    half a step on each axis, times the steepest rise of the module's need between grid lines."""
    need = field.need(module, False)
    grid = np.array(need.grid)
    with np.errstate(invalid="ignore"):
        rise = [np.abs(np.diff(grid, axis=axis)) / step for axis, step in ((1, need.sx), (0, need.sy))]
    rise = [r[np.isfinite(r)].max(initial=0.0) for r in rise]
    return 0.5 * (rise[0] / limits.steps[0] + rise[1] / limits.steps[1] + 1.0 / limits.steps[2])


@pytest.mark.parametrize("seed", range(8))
def test_on_any_surface_with_any_module_no_burn_is_lost_and_the_margin_is_kept(seed):
    anything(seed)


@pytest.mark.slow
@pytest.mark.parametrize("seed", range(8, 68))
def test_on_many_more_surfaces_no_burn_is_lost_and_the_margin_is_kept(seed):
    anything(seed)
