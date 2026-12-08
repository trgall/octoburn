"""The height field for work on surfaces that are not flat, and the laser module's clearance over it."""
import json
import math

import pytest

np = pytest.importorskip("numpy")          # skipped, not a collection error, where numpy is not installed

from lhp_pkg import heightmap as hm
from lhp_pkg import rotary_gcode as rg
from lhp_pkg import settings
from lhp_pkg import surface as sf
from lhp_pkg import surface_sources as srcs

RECT = (0.0, 0.0, 60.0, 50.0)
TAN10 = math.tan(math.radians(10.0))


# -- heights, slopes, curvature -----------------------------------------------------------------
def test_a_plane_reads_its_height_and_slope_anywhere_inside_it():
    f = srcs.plane(RECT, 10.0)
    for x, y in ((0.0, 0.0), (12.3, 45.6), (59.99, 0.01), (60.0, 50.0)):
        assert f.height(x, y) == pytest.approx(x * TAN10, abs=1e-9)
    assert f.gradient(30.2, 25.1) == pytest.approx((TAN10, 0.0), abs=1e-9)
    assert f.slope_along(30, 25, 1, 0) == pytest.approx(TAN10)
    assert f.slope_along(30, 25, 0, 1) == pytest.approx(0.0, abs=1e-12)
    assert f.slope_along(30, 25, -3, 0) == pytest.approx(-TAN10)             # the direction need not be a unit one
    assert f.curvature_along(30, 25, 1, 1) == pytest.approx(0.0, abs=1e-9)
    assert f.range() == pytest.approx((0.0, 60 * TAN10))


def test_a_plane_can_rise_towards_any_direction():
    f = srcs.plane(RECT, 5.0, direction_deg=90.0)
    assert f.height(10, 40) == pytest.approx(40 * math.tan(math.radians(5)))
    assert f.slope_along(10, 20, 1, 0) == pytest.approx(0.0, abs=1e-12)


def test_a_cylinder_has_its_radius_as_curvature_across_and_none_along():
    f = srcs.cylinder(RECT, 40.0, axis="y", half_width=20.0)
    assert f.curvature_along(30, 25, 1, 0) == pytest.approx(-1 / 40.0, rel=0.01)
    assert f.curvature_along(30, 25, 0, 1) == pytest.approx(0.0, abs=1e-9)
    assert f.height(30, 10) - f.height(10, 10) == pytest.approx(40 - math.sqrt(40 ** 2 - 20 ** 2), abs=1e-3)
    assert f.range()[0] == pytest.approx(0.0, abs=1e-9)                      # the lowest measured point is the datum
    along_x = srcs.cylinder(RECT, 40.0, axis="x", half_width=20.0)
    assert along_x.curvature_along(30, 25, 0, 1) == pytest.approx(-1 / 40.0, rel=0.01)
    assert along_x.curvature_along(30, 25, 1, 0) == pytest.approx(0.0, abs=1e-9)


def test_a_dome_10_mm_high_on_an_80_mm_base_is_a_sphere_of_radius_85():
    f = srcs.dome((0, 0, 100, 100), 10.0, 40.0)
    assert f.height(50, 50) == pytest.approx(10.0)
    assert f.curvature_along(50, 50, 1, 0) == pytest.approx(-1 / 85.0, rel=0.01)
    assert f.curvature_along(50, 50, 0, 1) == pytest.approx(-1 / 85.0, rel=0.01)
    assert f.height(50 + 39, 50) == pytest.approx(10 - (85 - math.sqrt(85 ** 2 - 39 ** 2)), abs=2e-3)


def test_a_step_is_low_on_one_side_and_high_on_the_other():
    f = srcs.step_up((0, 0, 20, 20), 5.0)
    assert f.height(9.0, 5) == 0.0 and f.height(10.0, 5) == 5.0 and f.height(15, 5) == 5.0
    g = srcs.step_up((0, 0, 20, 20), 3.0, at=4.0, axis="y")
    assert g.height(10, 3.0) == 0.0 and g.height(10, 4.0) == 3.0


# -- never a guess ------------------------------------------------------------------------------
def test_outside_the_grid_the_height_is_unknown_not_carried_on():
    f = srcs.plane(RECT, 10.0)
    for x, y in ((-0.01, 10), (60.01, 10), (10, -0.01), (10, 50.01), (float("nan"), 10)):
        assert f.height(x, y) is None
        assert not f.measured(x, y)
        assert f.gradient(x, y) is None
        assert f.slope_along(x, y, 1, 0) is None
        assert f.curvature_along(x, y, 1, 0) is None


def test_a_dome_is_unknown_beyond_its_rim_and_a_cylinder_beyond_its_measured_width():
    d = srcs.dome((0, 0, 100, 100), 10.0, 40.0)
    assert d.height(50, 50 + 41) is None and d.height(5, 5) is None
    c = srcs.cylinder(RECT, 40.0, axis="y", half_width=15.0)
    assert c.height(30 - 14.9, 10) is not None and c.height(30 - 15.6, 10) is None


def test_a_hole_in_the_map_is_unknown_and_so_is_the_cell_beside_it():
    x, y = np.arange(0, 21.0), np.arange(0, 11.0)
    h = np.zeros((11, 21))
    h[5, 10] = np.nan                                     # one cell nobody measured
    f = sf.HeightField(x, y, h)
    assert f.height(10, 5) is None
    assert f.height(10.5, 5.5) is None and f.height(9.5, 4.5) is None      # bilinear would need the hole
    assert f.height(8.5, 5) == 0.0 and f.height(10, 3.9) == 0.0
    assert f.coverage() == pytest.approx(1 - 1 / 231.0)


def test_with_a_margin_a_point_near_unknown_ground_is_not_measured():
    f = srcs.plane((0, 0, 20, 20), 0.0)
    assert f.measured(1.0, 10.0) and f.measured(1.0, 10.0, margin=0.5)
    assert not f.measured(1.0, 10.0, margin=2.0)          # 1 mm from the edge of the map
    assert f.measured(3.0, 10.0, margin=2.0)
    assert f.height(1.0, 10.0, margin=2.0) is None
    hole = np.zeros((21, 21))
    hole[10, 10] = np.nan
    g = sf.HeightField(np.arange(21.0), np.arange(21.0), hole)
    assert g.measured(12.0, 10.0) and not g.measured(12.0, 10.0, margin=2.0) and g.measured(13.5, 10.0, margin=2.0)


def test_the_grid_must_be_regular_and_at_least_two_by_two():
    with pytest.raises(sf.SurfaceError, match="evenly spaced"):
        sf.HeightField([0, 1, 3], [0, 1], np.zeros((2, 3)))
    with pytest.raises(sf.SurfaceError, match="2 x 2"):
        sf.HeightField([0], [0, 1], np.zeros((2, 1)))
    with pytest.raises(sf.SurfaceError, match="no measured cell"):
        sf.HeightField([0, 1], [0, 1], np.full((2, 2), np.nan)).range()


# -- noise and smoothing ------------------------------------------------------------------------
def test_noise_is_seeded_and_smoothing_takes_most_of_it_out_without_inventing_ground():
    clean = srcs.dome((0, 0, 60, 60), 5.0, 28.0)
    noisy = srcs.noisy(clean, 0.1, seed=3)
    again = srcs.noisy(clean, 0.1, seed=3)
    assert np.array_equal(noisy.h, again.h, equal_nan=True)
    rough = np.nanstd(noisy.h - clean.h)
    assert rough == pytest.approx(0.1, rel=0.1)
    smooth = noisy.smoothed(2.0)
    inner = (np.hypot(*np.meshgrid(clean.x - 30, clean.y - 30)) < 20)
    assert np.nanstd((smooth.h - clean.h)[inner]) < 0.25 * rough
    assert np.array_equal(smooth.valid, clean.valid)       # unknown cells stay unknown, known stay known
    assert "smoothed 2 mm" in smooth.source
    assert noisy.smoothed(0) is noisy


# -- the plugin's own sources -------------------------------------------------------------------
def test_a_stereo_result_is_measured_only_where_stereo_trusts_it():
    x, y = np.arange(100.0, 131.0), np.arange(200.0, 221.0)
    height = np.full((21, 31), 4.0)
    trusted = np.ones((21, 31), bool)
    trusted[:, :10] = False                               # a blank strip: nothing to match
    f = srcs.from_stereo(dict(x=x, y=y, height=height), trusted=trusted, offset=(100.0, 200.0), datum=0.5)
    assert f.source == "stereo"
    assert f.bounds() == (0.0, 0.0, 30.0, 20.0)           # LightBurn = camera frame minus the offset
    assert f.height(20, 10) == pytest.approx(4.5)
    assert f.height(5, 10) is None


def test_a_fused_result_keeps_its_upper_bound_and_leaves_guesses_unknown():
    from lhp_pkg import fusion as fu
    x, y = np.arange(0, 41.0), np.arange(0, 21.0)
    height = np.full((21, 41), 2.0)
    source = np.full((21, 41), fu.STEREO, np.uint8)
    source[:, 20:30] = fu.FILL                            # a guess between samples
    source[:, 30:] = fu.CONFLICT                          # a height for a descent, not for focus
    source[0, 0] = fu.NONE
    height[0, 0] = np.nan
    upper = np.full((21, 41), 6.0)
    upper[0, 0] = np.inf
    fused = dict(x=x, y=y, height=height.astype(np.float32), source=source, upper=upper.astype(np.float32),
                 sigma=np.full((21, 41), 0.2, np.float32))
    f = srcs.from_fusion(fused, ceiling=20.0)
    assert f.height(10, 10) == pytest.approx(2.0)
    assert f.height(25, 10) is None and f.height(35, 10) is None
    assert srcs.from_fusion(fused, fill=True).height(25, 10) == pytest.approx(2.0)
    assert f.has_upper and f.top() == 20.0                # the unknown cell takes the ceiling
    pad = sf.ModuleProfile([(-2, -2, 2, 2, 3.0)])
    assert sf.clearance(f, 10, 10, 2.0, pad) == pytest.approx(3.0)                 # burning: the measured height
    assert sf.clearance(f, 10, 10, 2.0, pad, travel=True) == pytest.approx(-1.0)   # travelling: the upper bound


def test_scattered_points_make_a_surface_between_them_and_nothing_outside():
    pts = [(x, y, 1.0 + 0.1 * x + 0.05 * y) for x in range(0, 50, 10) for y in range(0, 40, 10)]
    f = sf.HeightField.from_points(pts)
    for x, y in ((22.0, 13.0), (0.0, 0.0), (40.0, 30.0), (5.5, 28.2)):
        assert f.height(x, y) == pytest.approx(1.0 + 0.1 * x + 0.05 * y, abs=1e-6)
    assert f.height(45.0, 5.0) is None and f.height(-1.0, 5.0) is None
    with pytest.raises(sf.SurfaceError, match="at least 3 points"):
        sf.HeightField.from_points(pts[:2])
    with pytest.raises(sf.SurfaceError, match="one line"):
        sf.HeightField.from_points([(0, 0, 1), (10, 0, 1), (20, 0, 1)])


def test_a_gap_in_the_points_stays_a_hole():
    pts = [(x, y, 2.0) for x in range(0, 100, 10) for y in range(0, 40, 10) if not 30 <= x <= 60]
    f = sf.HeightField.from_points(pts)
    assert f.height(10, 15) == pytest.approx(2.0) and f.height(85, 15) == pytest.approx(2.0)
    assert f.height(45, 15) is None                       # 40 mm between the columns either side: not bridged
    bridged = sf.HeightField.from_points(pts, max_edge=60.0)
    assert bridged.height(45, 15) == pytest.approx(2.0)


def probed_map():
    """A probed incline as map_build stores it: 4.5 mm per 100 mm in X, 16 points."""
    points = [dict(x=float(x), y=float(y), z=10.0 + 0.045 * x) for x in (60, 100, 140, 180) for y in (50, 90, 130, 170)]
    return hm.build(points, (2.0, 3.0))                   # machine = G-code + (2, 3)


def test_the_stored_height_map_gives_its_probed_samples_back_in_lightburn_mm():
    built = json.loads(json.dumps(probed_map()))          # as it comes back from height_map.json
    f = sf.HeightField.from_height_map(built, offset=(5.6, 5.7), datum=1.25)
    for s in built["samples"]:
        lx, ly = s["machine_x"] - 5.6, s["machine_y"] - 5.7
        assert f.height(lx, ly) == pytest.approx(s["height"] + 1.25, abs=1e-3)
    assert f.height(100, 100) == pytest.approx(0.045 * (100 + 5.6 - 2 - 60) + 1.25, abs=1e-3)
    assert f.height(30, 100) is None                      # outside the probed points


def test_the_firmware_mesh_field_is_what_the_printer_would_apply():
    built = probed_map()
    f = sf.HeightField.from_height_map(built, use="mesh", cell=2.0)
    rng = np.random.RandomState(1)
    for _ in range(40):
        mx, my = rng.uniform(63, 181), rng.uniform(54, 172)
        want = hm.evaluate(built["nodes"], built["start"], built["spacing"], mx, my)
        assert f.height(mx, my) == pytest.approx(want, abs=0.02)
    assert f.height(40.0, 100.0) is None                  # the mesh carries on past the points; the field does not
    with pytest.raises(sf.SurfaceError, match="samples"):
        sf.HeightField.from_height_map(dict(built, samples=[]))


def test_a_field_survives_its_own_file_and_the_plugins_files_load(tmp_path):
    f = srcs.dome((0, 0, 30, 30), 3.0, 14.0).with_ceiling(5.0)
    f.save(str(tmp_path / "field.json"))
    g = srcs.load(str(tmp_path / "field.json"))
    assert g.ceiling == 5.0 and g.source == f.source
    assert np.allclose(g.h, f.h, atol=1e-4, equal_nan=True)
    assert g.height(15, 15) == pytest.approx(3.0) and g.height(1, 1) is None
    (tmp_path / "height_map.json").write_text(json.dumps(probed_map()))
    assert srcs.load(str(tmp_path / "height_map.json"), offset=(2.0, 3.0)).height(100, 100) == pytest.approx(1.8, abs=1e-3)
    x, y = np.arange(0, 11.0), np.arange(0, 6.0)
    trusted = np.ones((6, 11), bool)
    trusted[0, 0] = False
    np.savez(str(tmp_path / "stereo.npz"), x=x, y=y, height=np.full((6, 11), 9.0), above=np.full((6, 11), 1.5),
             trusted=trusted)
    s = srcs.load(str(tmp_path / "stereo.npz"))
    assert s.height(5, 3) == pytest.approx(1.5) and s.height(0, 0) is None      # "above the sheet", trusted cells only
    (tmp_path / "other.json").write_text("{}")
    with pytest.raises(sf.SurfaceError, match="not a height field"):
        srcs.load(str(tmp_path / "other.json"))


def test_synthetic_surfaces_are_named_in_text():
    assert srcs.synthetic("plane:10deg", RECT).height(30, 0) == pytest.approx(30 * TAN10)
    assert srcs.synthetic("plane:10deg,dir=90", RECT).height(0, 30) == pytest.approx(30 * TAN10)
    assert srcs.synthetic("cylinder:r40,axis=x,w=20", RECT).curvature_along(30, 25, 0, 1) == pytest.approx(-0.025, rel=0.01)
    assert srcs.synthetic("dome:h10,r85", (0, 0, 80, 80)).range() == pytest.approx((0.0, 10.0), abs=1e-6)
    assert srcs.synthetic("step:5", RECT).height(45, 10) == 5.0
    assert srcs.synthetic("flat", RECT).range() == (0.0, 0.0)
    noisy = srcs.synthetic("plane:0deg,noise=0.05,seed=4", RECT)
    assert np.std(noisy.h) == pytest.approx(0.05, rel=0.1)
    for bad in ("ramp:10", "plane", "cylinder:axis=y", "dome:h10,r5", "plane:steep"):
        with pytest.raises(sf.SurfaceError):
            srcs.synthetic(bad, RECT)


# -- the module and its clearance ---------------------------------------------------------------
def test_the_default_profile_is_a_plate_the_size_of_the_module_at_the_settings_gap():
    assert sf.DEFAULT_GAP == settings.DEFAULTS["module_gap"]
    p = sf.ModuleProfile.plate()
    assert p.rects == [(-rg.MODULE_REACH[0], -rg.MODULE_REACH[1], rg.MODULE_REACH[2], rg.MODULE_REACH[3], sf.DEFAULT_GAP)]
    assert p.lowest == sf.DEFAULT_GAP and p.reach == tuple(rg.MODULE_REACH)
    again = sf.ModuleProfile.from_dict(json.loads(json.dumps(p.to_dict())))
    assert again.rects == p.rects
    with pytest.raises(sf.SurfaceError):
        sf.ModuleProfile([])
    with pytest.raises(sf.SurfaceError):
        sf.ModuleProfile([(5, 0, -5, 1, 2.0)])


def test_on_flat_ground_in_focus_the_clearance_is_the_modules_gap():
    f = srcs.plane((0, 0, 200, 200), 0.0, low=3.0).with_ceiling(3.0)
    assert sf.clearance(f, 100, 100, 3.0, sf.ModuleProfile.plate(2.0)) == pytest.approx(2.0)
    assert sf.clearance(f, 100, 100, 4.5, sf.ModuleProfile.plate(2.0)) == pytest.approx(3.5)     # 1.5 mm above focus
    assert sf.clearance(f, 100, 100, 3.0) == pytest.approx(sf.DEFAULT_GAP)                       # the default profile
    assert sf.clearance(f, 5, 5, 3.0, sf.ModuleProfile.plate(2.0)) == pytest.approx(2.0)         # hanging over the edge


@pytest.mark.parametrize("gap, r, degrees", [(2.0, 3.0, 27.0), (2.0, 5.0, 17.0), (2.0, 10.0, 9.0), (2.0, 20.0, 4.0),
                                             (10.0, 10.0, 44.0), (10.0, 20.0, 25.0)])
def test_a_part_at_radius_r_clears_the_slopes_the_design_note_lists_with_half_a_millimetre(gap, r, degrees):
    """The design study's table: the steepest plane a low part r from the beam clears with 0.5 mm to spare."""
    f = srcs.plane((0, 0, 80, 80), degrees, cell=0.25).with_ceiling("max")
    pad = sf.ModuleProfile([(-r, -r, r, r, gap)])
    exact = gap - r * math.tan(math.radians(degrees))
    got = sf.clearance(f, 40, 40, f.height(40, 40), pad)
    assert exact == pytest.approx(0.5, abs=0.2)           # the table's own figure
    assert got <= exact + 1e-9                            # never more than there is
    assert got == pytest.approx(exact, abs=0.6 * math.tan(math.radians(degrees)))    # short by two cells at most
    steeper = srcs.plane((0, 0, 80, 80), degrees + 8.0, cell=0.25).with_ceiling("max")
    assert sf.clearance(steeper, 40, 40, steeper.height(40, 40), pad) < 0.2


def test_the_module_meets_a_wall_beside_low_ground():
    f = srcs.step_up((0, 0, 100, 40), 5.0, at=50.0).with_ceiling(5.0)
    pad = sf.ModuleProfile([(-8, -8, 8, 8, 2.0)])
    assert sf.clearance(f, 30, 20, 0.0, pad) == pytest.approx(2.0)          # 20 mm from the wall: clear
    assert sf.clearance(f, 45, 20, 0.0, pad) == pytest.approx(-3.0)         # 5 mm from it: 3 mm into the block
    assert sf.clearance(f, 45, 20, 5.0, pad) == pytest.approx(2.0)          # lifted to the block's focus height
    assert sf.clearance(f, 60, 20, 5.0, pad) == pytest.approx(2.0)          # on the block
    lowest, where = sf.segment_clearance(f, (20, 20), (48, 20), 0.0, 0.0, pad)
    assert lowest == pytest.approx(-3.0) and where[0] >= 41.0
    assert sf.segment_clear(f, (10, 20), (38, 20), 0.0, 0.0, 0.5, pad)
    assert not sf.segment_clear(f, (10, 20), (48, 20), 0.0, 0.0, 0.5, pad)
    assert not sf.segment_clear(f, (10, 20), (48, 20), 0.0, 2.0, 0.5, pad)             # rising too little on the way
    assert sf.segment_clear(f, (10, 20), (48, 20), 0.0, 5.0, 0.5, pad)                 # rising enough before the wall
    assert sf.segment_clear(f, (10, 20), (48, 20), 5.0, 5.0, 0.5, pad)


def test_unmeasured_ground_under_the_module_is_an_obstacle_unless_a_ceiling_says_how_tall():
    f = srcs.plane((0, 0, 40, 40), 0.0)                     # no ceiling: beyond the map anything may stand
    pad = sf.ModuleProfile([(-8, -8, 8, 8, 2.0)])
    assert sf.clearance(f, 20, 20, 0.0, pad) == pytest.approx(2.0)          # the module wholly over measured ground
    assert sf.clearance(f, 5, 20, 0.0, pad) == -float("inf")
    assert sf.clearance(f, 5, 20, 300.0, pad) == -float("inf")
    assert sf.clearance(f, -50, 20, 0.0, pad) == -float("inf")
    walled = f.with_ceiling(7.0)
    assert sf.clearance(walled, 5, 20, 0.0, pad) == pytest.approx(-5.0)
    assert sf.clearance(walled, 5, 20, 8.0, pad) == pytest.approx(3.0)
    assert sf.clearance(walled, -500, 20, 8.0, pad) == pytest.approx(3.0)   # far beyond the map: the ceiling still
    hole = srcs.dome((0, 0, 60, 60), 5.0, 25.0).with_ceiling("max")
    assert hole.ceiling == pytest.approx(5.0)


def test_a_nozzle_profile_is_tight_under_the_beam_and_roomy_beyond():
    f = srcs.plane((0, 0, 160, 120), 10.0).with_ceiling("max")
    plate, nozzle = sf.ModuleProfile.plate(2.0), sf.ModuleProfile.nozzle(2.0, 5.0, 12.0)
    z = f.height(80, 60)
    assert sf.clearance(f, 80, 60, z, plate) < 0                              # the plate reaches 74 mm uphill
    got = sf.clearance(f, 80, 60, z, nozzle)
    assert got == pytest.approx(2.0 - 5.0 * TAN10, abs=0.2)                   # the nozzle's rim decides
    assert nozzle.lowest == 2.0 and nozzle.reach == tuple(rg.MODULE_REACH)
    assert "nozzle" in nozzle.name
