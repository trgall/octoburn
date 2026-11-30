"""Heights from overlapping photos (plane-sweep stereo).

Synthetic with an exact answer: a speckled surface of known shape is photographed through a
known camera (compositor.render_photo), and stereo must give its height back within 0.2 mm
wherever it says it is confident, and say it is not confident where there is nothing to see.
One test runs on the real slate photos when they are on this machine.
"""
import json
import os

import numpy as np
import pytest

import scenes
from lhp_pkg import camera_model as cm
from lhp_pkg import compositor as co
from lhp_pkg import stereo as st

AREA = (80.0, 75.0, 160.0, 165.0)        # what every test measures, B frame
Z = 110.0                                # 3 px/mm


def grid(result):
    return np.meshgrid(result["x"], result["y"])


def measure(surface=None, h=0.0, raster=None, spoil=None, **kw):
    model = scenes.camera()
    raster, rgeom = raster or scenes.speckle()
    photos = scenes.shoot(model, raster, rgeom, scenes.heads(Z), surface=surface, h=h)
    if spoil:
        spoil(photos)
    return st.measure(photos, model, AREA, step=1.0, h_range=(-2.0, 12.0), shadow=None, **kw)


@pytest.fixture(scope="module")
def flat():
    return measure(h=3.0)


def test_a_flat_surface_is_found_at_its_height_within_a_fifth_of_a_millimetre(flat):
    ok = st.trusted(flat)
    assert ok.mean() > 0.95
    assert np.abs(flat["height"][ok] - 3.0).max() < 0.2
    assert abs(float(np.median(flat["height"][ok])) - 3.0) < 0.05
    assert flat["confidence"][ok].min() >= st.MIN_CONFIDENCE and flat["views"].max() == 9


def test_the_grid_is_cell_centres_in_ascending_x_and_y(flat):
    assert flat["x"][0] == 80.5 and flat["x"][-1] == 159.5 and flat["y"][0] == 75.5 and flat["y"][-1] == 164.5
    assert flat["height"].shape == flat["confidence"].shape == (90, 80)


def test_a_block_on_the_bed_is_found_at_both_levels():
    truth = scenes.block(105.0, 100.0, 140.0, 140.0, 8.0)
    result = measure(surface=truth)
    xs, ys = grid(result)
    ok = st.trusted(result)
    # on top, half a matching window from the edge is clear of it. Beside the block the outer photos
    # lose up to 5 mm of bed behind it (8 mm tall, seen from 60 mm off at 100 mm), plus half a window
    top, beside = 6.0, 9.0
    on = (xs > 105 + top) & (xs < 140 - top) & (ys > 100 + top) & (ys < 140 - top)
    off = (xs < 105 - beside) | (xs > 140 + beside) | (ys < 100 - beside) | (ys > 140 + beside)
    assert (ok & on).sum() > 0.9 * on.sum() and (ok & off).sum() > 0.8 * off.sum()
    assert np.abs(result["height"][ok & on] - 8.0).max() < 0.2
    assert np.abs(result["height"][ok & off]).max() < 0.2
    # and nowhere, edge included, is a trusted height outside the two levels
    assert result["height"][ok].min() > -0.5 and result["height"][ok].max() < 8.5


def test_a_slope_is_followed():
    truth = lambda x, y: 3.0 + 0.04 * (x - 120.0) - 0.02 * (y - 120.0)       # 2.3 and 1.1 degrees
    result = measure(surface=truth)
    xs, ys = grid(result)
    ok = st.trusted(result)
    assert ok.mean() > 0.9
    assert np.abs(result["height"][ok] - truth(xs, ys)[ok]).max() < 0.2


def test_a_surface_with_no_detail_has_no_confidence_and_no_height_is_offered():
    result = measure(h=3.0, raster=scenes.plain())
    assert result["confidence"].max() < 0.2
    assert not st.trusted(result).any()
    with pytest.raises(cm.CloseupError, match="detail"):
        st.surface(result)
    with pytest.raises(cm.CloseupError, match="detail"):
        st.height_map(result, (60, 60), (12, 12))


def test_glare_that_moves_with_the_camera_is_left_out():
    def glare(photos):
        for p in photos:
            p["img"][150:230, 120:200] = 255              # the same pixels of every photo
    result = measure(h=3.0, spoil=glare)
    ok = st.trusted(result)
    assert ok.mean() > 0.9
    assert np.abs(result["height"][ok] - 3.0).max() < 0.2


def test_a_photo_mask_and_the_head_shadow_band_are_left_out():
    model = scenes.camera()
    raster, rgeom = scenes.speckle()
    photos = scenes.shoot(model, raster, rgeom, scenes.heads(Z), h=3.0)
    for p in photos:
        p["img"][:, 250:] = np.random.RandomState(2).randint(0, 255, p["img"][:, 250:].shape)   # a shadow's mess
    spoiled = st.measure(photos, model, AREA, step=1.0, h_range=(-2.0, 12.0), shadow=None)
    banded = st.measure(photos, model, AREA, step=1.0, h_range=(-2.0, 12.0), shadow=(Z + 1.0, 250))
    for p in photos:
        p["mask"] = np.full(p["img"].shape, 255, np.uint8)
        p["mask"][:, 250:] = 0
    masked = st.measure(photos, model, AREA, step=1.0, h_range=(-2.0, 12.0), shadow=None)
    for result in (banded, masked):
        ok = st.trusted(result)
        assert ok.mean() > 0.8 and np.abs(result["height"][ok] - 3.0).max() < 0.2      # fewer photos at the rim
        assert np.median(result["confidence"]) > np.median(spoiled["confidence"]) + 0.05


def test_the_surface_callable_and_the_height_map_feed_the_compositor(flat):
    surface = st.surface(flat)
    xs = np.array([[90.0, 120.0], [150.0, 500.0]])            # one point far outside: the edge's height
    assert np.abs(surface(xs, xs) - 3.0).max() < 0.2 and surface(xs, xs).shape == (2, 2)
    hm = st.height_map(flat, (84, 78), (6, 6), grid=11, offset=(2.0, -1.5))
    assert np.array(hm["nodes"]).shape == (11, 11) and hm["coverage"] == 1.0
    again = co.surface_from_map(hm["nodes"], hm["start"], hm["spacing"], (2.0, -1.5))
    assert np.abs(again(np.array([90.0, 120.0, 140.0]), np.array([85.0, 120.0, 150.0])) - 3.0).max() < 0.1


def test_one_photo_is_not_stereo():
    model = scenes.camera()
    with pytest.raises(cm.CloseupError, match="two photos"):
        st.measure([dict(head=(120.0, 120.0, Z), img=np.zeros((400, 320), np.uint8))], model, AREA)


# -- the real slate photos (2026-11-29), if they are on this machine ---------------------------
DATA = os.path.expanduser("~/octoburn-data")
SET = os.path.join(DATA, "sets", "2026-11-29_slate_paper_z200")
MODEL = os.path.join(DATA, "results", "camera_model.json")


@pytest.mark.skipif(not (os.path.isdir(SET) and os.path.exists(MODEL)), reason="the recorded photos are not here")
def test_the_real_paper_is_flat_and_the_slate_stands_eleven_to_twelve_millimetres_above_it():
    cv2 = pytest.importorskip("cv2")
    with open(MODEL) as handle:
        saved = json.load(handle)
    model, sheet = cm.CameraModel.from_dict(saved["model"]), saved["sheet"]
    photos = []
    for name in sorted(os.listdir(SET)):
        if name.endswith(".jpg"):
            x, y, z = [float(part[1:]) for part in name[:-4].split("_")[1:]]
            if 90 <= x <= 240 and 110 <= y <= 250:
                photos.append(dict(head=(x, y, z), img=cv2.imread(os.path.join(SET, name), 0)))
    assert len(photos) == 12
    result = st.measure(photos, model, (130.0, 90.0, 250.0, 210.0), step=1.0, h_range=(-3.0, 25.0))
    xs, ys = grid(result)
    above = result["height"] - (sheet["gx"] * (xs - sheet["x0"]) + sheet["gy"] * (ys - sheet["y0"]))
    ok = st.trusted(result)
    paper, slate = ok & (above < 4.0), ok & (above >= 4.0)
    assert paper.sum() > 2000 and slate.sum() > 200
    assert abs(float(np.median(above[paper]))) < 0.3 and float(above[paper].std()) < 0.3
    assert 10.0 < float(np.median(above[slate])) < 13.0        # this part of the slate: 11.9 (2026-11-29)
