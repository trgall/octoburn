"""Objects from a height grid: outlines that err on the big side, tops, and honest bounds."""
import pytest

np = pytest.importorskip("numpy")          # skipped, not a collection error, where numpy is not installed

from lhp_pkg import locate as lo

X = np.arange(0.25, 100.0, 0.5)          # a 100 x 80 mm bed in 0.5 mm cells
Y = np.arange(0.25, 80.0, 0.5)
GX, GY = np.meshgrid(X, Y)


def bed(noise=0.1, seed=3):
    return np.random.RandomState(seed).normal(0.0, noise, GX.shape), np.ones(GX.shape, bool)


def inside(x0, y0, x1, y1):
    return (GX > x0) & (GX < x1) & (GY > y0) & (GY < y1)


def test_a_block_that_stereo_sees_all_over_is_found_with_its_box_top_and_a_bound():
    height, trusted = bed()
    block = inside(20, 30, 50, 60)
    height[block] = 8.0 + 0.3 * np.sin(GX[block])
    found = lo.find_objects(X, Y, height, trusted)
    assert len(found) == 1
    one = found[0]
    assert one["kind"] == "object" and not one["touches_border"]
    assert np.allclose(one["bbox"], (20, 30, 50, 60), atol=0.51)
    assert abs(one["area"] - 900.0) < 30 and one["coverage"] == 1.0
    assert abs(one["top_height"] - 8.0) < 0.15 and 8.2 < one["max_height"] < 8.31
    assert one["max_height"] < one["max_height_upper_bound"] <= one["max_height"] + lo.MARGIN
    assert sorted(round(v) for v in one["rect"]["size"]) == [30, 30]
    xs, ys = zip(*one["polygon"])
    assert min(xs) >= 19.5 and max(xs) <= 50.5 and min(ys) >= 29.5 and max(ys) <= 60.5


def test_a_dark_top_that_stereo_cannot_see_is_part_of_the_object_and_its_height_is_not_bounded():
    height, trusted = bed()
    block = inside(20, 30, 50, 60)
    height[block] = 11.0
    trusted[block] = False                                  # blank ...
    seen = inside(30, 40, 34, 44)                           # ... but for one pit with detail
    trusted[seen] = True
    objects, labels = lo.find_objects(X, Y, height, trusted, with_labels=True)
    assert len(objects) == 1
    one = objects[0]
    assert np.allclose(one["bbox"], (20, 30, 50, 60), atol=0.51)          # the outline is the blank patch's
    assert abs(one["coverage"] - 16.0 / 900.0) < 0.005 and abs(one["top_height"] - 11.0) < 1e-6
    assert one["max_height_upper_bound"] == float("inf")                   # 2 % seen: the rest could be anything
    assert (labels[block] == 1).all() and labels[~block].max() == 0
    # with an upper-bound grid (fusion's) the object's bound is that grid's highest value on it
    upper = np.where(block, 14.0, 0.5)
    upper[90, 60] = 15.5
    assert lo.find_objects(X, Y, height, trusted, upper=upper)[0]["max_height_upper_bound"] == 15.5


def test_a_blind_patch_with_nothing_raised_in_it_is_reported_as_unknown_not_as_empty():
    height, trusted = bed()
    trusted[inside(60, 10, 80, 25)] = False
    found = lo.find_objects(X, Y, height, trusted)
    assert [o["kind"] for o in found] == ["unknown"]
    assert found[0]["top_height"] is None and found[0]["max_height_upper_bound"] == float("inf")


def test_specks_noise_and_thin_blind_lines_are_not_objects_but_a_thin_raised_thing_is():
    height, trusted = bed(noise=0.2)
    trusted[inside(10, 10, 90, 11)] = False                 # a 1 mm blind line
    trusted[100:103, 20:23] = False                         # a speck
    assert lo.find_objects(X, Y, height, trusted) == []
    height[inside(10, 40, 90, 42)] = 3.0                    # a 2 mm strip, 3 mm tall, seen
    found = lo.find_objects(X, Y, height, trusted)
    assert len(found) == 1 and found[0]["kind"] == "object" and abs(found[0]["area"] - 160.0) < 10


def test_two_objects_come_biggest_first_and_one_cut_by_the_region_is_flagged():
    height, trusted = bed()
    height[inside(10, 10, 30, 30)] = 5.0
    height[inside(60, 20, 100, 70)] = 12.0                  # runs off the grid's right edge
    found = lo.find_objects(X, Y, height, trusted)
    assert [round(o["top_height"]) for o in found] == [12, 5]
    assert [o["touches_border"] for o in found] == [True, False] and [o["label"] for o in found] == [1, 2]
    cut = lo.find_objects(X, Y, height, trusted, region=(0, 0, 20, 80))
    assert len(cut) == 1 and cut[0]["touches_border"] and cut[0]["bbox"][2] <= 20.01
