"""Stereo and point heights in one grid, and the upper bound a descent rule may lean on."""
import pytest

np = pytest.importorskip("numpy")          # skipped, not a collection error, where numpy is not installed

from lhp_pkg import camera_model as cm
from lhp_pkg import fusion as fu
from lhp_pkg import locate as lo

X = np.arange(0.25, 100.0, 0.5)
Y = np.arange(0.25, 80.0, 0.5)
GX, GY = np.meshgrid(X, Y)
BLOCK = (GX > 20) & (GX < 60) & (GY > 20) & (GY < 60)        # a 40 x 40 mm slab
PIT = (GX > 30) & (GX < 34) & (GY > 30) & (GY < 34)         # the only part of its top with detail
TOP = 11.0


def scene(top=TOP):
    """Paper at 0 seen everywhere; the slab's top blank but for one pit."""
    height = np.random.RandomState(5).normal(0.0, 0.1, GX.shape)
    height[BLOCK] = top
    trusted = ~BLOCK | PIT
    objects, labels = lo.find_objects(X, Y, height, trusted, with_labels=True)
    assert len(objects) == 1
    return height, trusted, labels


def dots(*rows, **kw):
    """Point rows (x, y, h, sigma) with the sensor's zero zero mm off stereo's."""
    zero = kw.get("zero", 0.0)
    return [(x, y, h + zero, 0.15) for x, y, h in rows]


PAPER_DOTS = [(10.0, 10.0, 0.0), (80.0, 10.0, 0.0), (80.0, 70.0, 0.0), (10.0, 70.0, 0.0)]


def test_stereo_alone_keeps_its_heights_and_leaves_the_blind_top_to_the_ceiling():
    height, trusted, labels = scene()
    out = fu.fuse(X, Y, height, trusted, labels=labels, anchor=False, reach=5.0, ceiling=40.0)
    assert (out["source"][~BLOCK] == fu.STEREO).all()
    assert np.allclose(out["height"][~BLOCK], height[~BLOCK], atol=1e-6)
    far = BLOCK & (GX > 45) & (GY > 45)                      # more than reach from the pit
    assert np.isnan(out["height"][far]).all() and (out["upper"][far] == 40.0).all()
    assert (out["upper"] >= np.where(BLOCK, TOP, 0.0)).all()                # never below the truth


def test_points_fill_the_blind_top_of_their_own_object_and_never_the_bed_beside_it():
    height, trusted, labels = scene()
    points = dots((40.0, 40.0, 11.2), (50.0, 50.0, 11.6), (25.0, 55.0, 10.9), *PAPER_DOTS)
    out = fu.fuse(X, Y, height, trusted, points, labels=labels)
    names = np.array(fu.SOURCES)[out["source"]]
    assert out["anchor"]["applied"] and abs(out["anchor"]["offset"]) < 0.1 and out["anchor"]["samples"] == 4
    assert names[np.searchsorted(Y, 40.0), np.searchsorted(X, 40.0)] == "point"
    assert set(names[BLOCK]) == {"stereo", "point", "fill"} and (names[~BLOCK] != "fill").all()
    assert np.isfinite(out["height"][BLOCK]).all()
    # nearest sample: beside the 11.6 point it is 11.6
    assert abs(out["height"][np.searchsorted(Y, 52.0), np.searchsorted(X, 52.0)] - 11.6) < 0.11
    assert 10.8 < out["height"][BLOCK].min() and out["height"][BLOCK].max() < 11.71
    # a filled cell's sigma owns up to the object's relief
    assert out["sigma"][np.searchsorted(Y, 52.0), np.searchsorted(X, 52.0)] > 0.5
    info = out["objects"][1]
    assert info["points"] == 3 and abs(info["highest"] - 11.6) < 0.11
    # the bound: highest sample + 3 sigma + relief, the same all over the object, and on a guard rim around it
    assert 12.3 < info["upper"] < 13.5
    assert np.allclose(out["upper"][BLOCK], info["upper"])
    rim = ~BLOCK & (GX > 17.5) & (GX < 62.5) & (GY > 17.5) & (GY < 62.5)
    assert np.allclose(out["upper"][rim], info["upper"])
    away = (GX < 15) | (GX > 65) | (GY < 15) | (GY > 65)
    assert out["upper"][away].max() < 1.0


def test_the_sensors_zero_is_found_on_the_bed_and_stereo_moves_to_it():
    height, trusted, labels = scene()
    points = dots((40.0, 40.0, 11.2), (50.0, 50.0, 11.6), (25.0, 55.0, 10.9), *PAPER_DOTS, zero=0.45)
    out = fu.fuse(X, Y, height, trusted, points, labels=labels)
    assert abs(out["anchor"]["offset"] - 0.45) < 0.1 and out["anchor"]["sd"] < 0.15
    assert abs(float(np.median(out["height"][~BLOCK])) - 0.45) < 0.05
    assert abs(out["height"][np.searchsorted(Y, 32.0), np.searchsorted(X, 32.0)] - (TOP + 0.45)) < 0.11


def test_too_few_or_disagreeing_ties_refuse_the_fusion():
    height, trusted, labels = scene()
    with pytest.raises(cm.CloseupError, match="are needed"):
        fu.fuse(X, Y, height, trusted, dots((40.0, 40.0, 11.2), (10.0, 10.0, 0.0)), labels=labels)
    wild = [(10.0, 10.0, 0.0), (80.0, 10.0, 1.5), (80.0, 70.0, -1.2), (10.0, 70.0, 3.0)]
    with pytest.raises(cm.CloseupError, match="disagree"):
        fu.fuse(X, Y, height, trusted, dots(*wild), labels=labels)


def test_where_both_measured_they_are_averaged_or_the_higher_one_wins():
    height, trusted, labels = scene()
    agree = fu.fuse(X, Y, height, trusted, dots((32.0, 32.0, 11.3), *PAPER_DOTS), labels=labels)
    j, i = np.searchsorted(Y, 32.0), np.searchsorted(X, 32.0)
    assert agree["source"][j, i] == fu.BOTH and 11.0 < agree["height"][j, i] < 11.3
    assert agree["sigma"][j, i] < 0.15
    # stereo says paper, the dot says 9 mm: a thin dark post stereo matched straight through
    clash = fu.fuse(X, Y, height, trusted, dots((80.0, 40.0, 9.0), *PAPER_DOTS), labels=labels)
    j, i = np.searchsorted(Y, 40.0), np.searchsorted(X, 80.0)
    assert clash["source"][j, i] == fu.CONFLICT and abs(clash["height"][j, i] - 9.0) < 0.2
    assert clash["upper"][j, i] > 9.0 and clash["upper"][j + 6, i] > 9.0     # and its guard rim
    # the other way round the higher one still wins
    low = fu.fuse(X, Y, height, trusted, dots((32.0, 32.0, 2.0), *PAPER_DOTS), labels=labels)
    j, i = np.searchsorted(Y, 32.0), np.searchsorted(X, 32.0)
    assert low["source"][j, i] == fu.CONFLICT and abs(low["height"][j, i] - TOP) < 0.2


@pytest.mark.slow
def test_the_upper_bound_is_never_below_a_surface_that_meets_the_stated_assumptions():
    rng = np.random.RandomState(11)
    for trial in range(20):
        top = rng.uniform(3.0, 30.0)
        relief = rng.uniform(0.0, 1.5)
        height, trusted, labels = scene(top)
        truth = np.where(BLOCK, top + relief * np.sin(GX / 7.0) * np.cos(GY / 5.0), 0.0)
        height[BLOCK] = truth[BLOCK]
        at = rng.uniform(22.0, 58.0, (6, 2))
        rows = [(px, py, truth[np.searchsorted(Y, py), np.searchsorted(X, px)] + rng.normal(0, 0.1)) for px, py in at]
        out = fu.fuse(X, Y, height, trusted, dots(*(rows + PAPER_DOTS), zero=rng.uniform(-0.6, 0.6)), labels=labels,
                      ceiling=60.0)
        datum = out["anchor"]["offset"]
        assert (out["upper"] >= truth + datum - 0.3).all(), trial      # 0.3: the anchor's own noise, well inside 3 sigma
        reached = BLOCK & (out["upper"] < 60.0)                         # a corner far from every sample keeps the ceiling
        assert reached.mean() > 0.5 * BLOCK.mean()
        assert out["upper"][reached].max() < top + datum + 3 * relief + 1.5      # and not absurdly above it


def test_unknown_cells_take_the_ceiling_and_it_spreads_by_the_guard():
    height, trusted, labels = scene()
    trusted[90:130, 140:180] = False                        # a 20 mm blind patch on the bed, no object known there
    out = fu.fuse(X, Y, height, trusted, labels=labels, anchor=False)
    assert np.isinf(out["upper"][110, 160]) and np.isinf(out["upper"][110, 176]) and out["upper"][110, 185] < 1.0
    assert np.isnan(out["height"][110, 160]) and out["source"][110, 160] == fu.NONE
    assert out["source"][91, 141] == fu.FILL                 # within guard of the bed around it


def test_points_off_the_grid_are_ignored_and_no_points_is_stereo():
    height, trusted, labels = scene()
    out = fu.fuse(X, Y, height, trusted, dots((500.0, 10.0, 3.0), (-5.0, 10.0, 3.0), *PAPER_DOTS), labels=labels)
    assert out["points_used"] == 4
    bare = fu.fuse(X, Y, height, trusted, anchor=False)
    assert bare["points_used"] == 0 and (bare["source"][~BLOCK] == fu.STEREO).all()


def grid_of_dots(truth, pitch=10.0):
    """A sensor grid over the slab's top, as a thickness scan gives it."""
    at = [(px, py) for px in np.arange(25.0, 56.0, pitch) for py in np.arange(25.0, 56.0, pitch)]
    return [(px, py, truth[np.searchsorted(Y, py), np.searchsorted(X, px)]) for px, py in at]


def test_between_sparse_points_a_slope_is_interpolated_and_the_bound_does_not_move():
    height, trusted, labels = scene()
    trusted &= ~PIT                                          # the whole top blind: the points alone carry it
    truth = np.where(BLOCK, 10.0 + 0.05 * (GX - 20.0) + 0.02 * (GY - 20.0), 0.0)        # a wedge, 2 mm along X
    points = dots(*(grid_of_dots(truth) + PAPER_DOTS))
    smooth = fu.fuse(X, Y, height, trusted, points, labels=labels)
    steps = fu.fuse(X, Y, height, trusted, points, labels=labels, interpolate=False)
    inner = BLOCK & (GX > 25) & (GX < 55) & (GY > 25) & (GY < 55)           # between the points, not beyond them
    wrong = lambda out: np.abs(out["height"] - truth)[inner]
    assert wrong(steps).max() > 0.3                         # nearest sample: terraces half a pitch wide
    assert wrong(smooth).max() < 0.15 and wrong(smooth).mean() < 0.4 * wrong(steps).mean()
    # a mean of samples: never outside their range, so never above the highest one
    samples = smooth["height"][BLOCK & (smooth["source"] != fu.FILL)]
    assert samples.min() - 1e-6 <= smooth["height"][BLOCK].min() and smooth["height"][BLOCK].max() <= samples.max() + 1e-6
    # the bound and the stated uncertainty are those of the nearest-sample fill
    assert np.array_equal(smooth["upper"], steps["upper"]) and np.array_equal(smooth["sigma"], steps["sigma"])
    assert np.array_equal(smooth["source"], steps["source"])
    assert (smooth["upper"] >= truth).all()


def test_a_step_between_samples_is_not_smeared_into_a_ramp():
    """A dot that fell just off the slab reads paper inside the object's outline (the outline is a few
    mm too big where the cameras could not see down the edge): no cell may land between the levels."""
    height, trusted, labels = scene()
    trusted &= ~PIT
    truth = np.where(BLOCK, TOP, 0.0)
    points = dots(*(grid_of_dots(truth) + [(21.0, 40.0, 0.0), (40.0, 21.0, 0.05)] + PAPER_DOTS))
    out = fu.fuse(X, Y, height, trusted, points, labels=labels)
    inside = out["height"][BLOCK]
    assert ((inside < 0.5) | (inside > TOP - 0.5)).all()
    assert (out["upper"][BLOCK] >= TOP).all()
