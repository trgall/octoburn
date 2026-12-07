"""Calibrating the head camera from photos of any flat, textured sheet (no ChArUco board).

Synthetic with an exact answer: a speckled sheet, sloping a little and with a block standing on
it, is photographed at two head heights through a known camera; the fit starts from a nominal
camera and must come back to the known one.
"""
import pytest

np = pytest.importorskip("numpy")          # skipped, not a collection error, where numpy is not installed

import scenes
from lhp_pkg import camera_model as cm
from lhp_pkg import sheet_calib as sc

pytestmark = pytest.mark.slow

SLOPE = (0.003, -0.002)                  # mm per mm: the sheet against the machine's travel
MID = (120.0, 120.0)


def sheet_with_block(x, y):
    flat = SLOPE[0] * (x - MID[0]) + SLOPE[1] * (y - MID[1])
    return flat + scenes.block(100.0, 105.0, 125.0, 135.0, 8.0)(x, y)


def nominal():
    return scenes.camera(f=290.0, aspect=0.95, cx=160.0, cy=200.0, k1=0.0, k2=0.0, rvec=(0.0, 0.0, 0.0),
                         e=-8.0, skew=0.0)


@pytest.fixture(scope="module")
def photos():
    truth = scenes.camera()
    raster, rgeom = scenes.speckle()
    at = scenes.heads(110.0) + scenes.heads(150.0, pitch=(35.0, 45.0))
    return scenes.shoot(truth, raster, rgeom, at, surface=sheet_with_block)


@pytest.fixture(scope="module")
def matches(photos):
    return sc.collect(photos, nominal(), max_pair=60, max_features=1200)       # fewer: a faster test


@pytest.fixture(scope="module")
def fit(matches):
    return sc.solve(matches, nominal())


def test_the_known_camera_comes_back_from_a_nominal_start(fit):
    model, _, report = fit
    truth = scenes.camera()
    assert model.f == pytest.approx(truth.f, rel=0.004)
    assert model.e == pytest.approx(truth.e, abs=0.5)
    assert model.aspect == pytest.approx(truth.aspect, abs=0.002)
    assert model.skew == pytest.approx(truth.skew, abs=0.001)
    assert model.rvec[2] == pytest.approx(truth.rvec[2], abs=0.001)
    assert model.k1 == pytest.approx(truth.k1, abs=0.01)
    assert (model.cx, model.cy) == pytest.approx((truth.cx, truth.cy), abs=6.0)
    assert report["fitted_e"] and report["warnings"] == []
    assert report["rms_mm"] < 0.1 and report["rms_px"] < 0.3
    assert model.z_range == (110.0, 150.0) and model.residuals["sheet"]["rms_mm"] == report["rms_mm"]


def test_what_matters_is_where_the_fitted_camera_puts_things_on_the_sheet(fit):
    # cx, cy and the tilt trade against each other; the reading of the sheet is what must be right
    model, sheet, _ = fit
    truth = scenes.camera()
    us, vs = np.meshgrid(np.linspace(20, 300, 8), np.linspace(20, 380, 9))
    px = np.column_stack([us.ravel(), vs.ravel()])
    worst = 0.0
    for z in (110.0, 130.0, 150.0):
        heads = np.tile([120.0, 120.0, z], (len(px), 1))
        a = sc.on_sheet(model, heads, px, (sheet["gx"], sheet["gy"]), (sheet["x0"], sheet["y0"]))
        b = sc.on_sheet(truth, heads, px, SLOPE, MID)
        gap = a - b
        worst = max(worst, float(np.abs(gap - gap.mean(0)).max()))       # a common shift is t: not observable
    assert worst < 0.15


def test_the_sheets_slope_is_found_and_the_block_on_it_is_ignored(fit, matches):
    _, sheet, report = fit
    assert (sheet["gx"], sheet["gy"]) == pytest.approx(SLOPE, abs=0.0006)
    assert abs(sheet["x0"] - MID[0]) < 25 and abs(sheet["y0"] - MID[1]) < 25
    assert report["used"] > 1500 and report["used"] <= report["matches"] == len(matches["px_a"])
    assert report["p95_mm"] < 0.2


def test_the_camera_to_beam_offset_is_kept_not_fitted(fit):
    assert fit[0].t == nominal().t


def test_photos_at_one_height_keep_the_camera_height_and_say_so(matches):
    low = matches["heads_a"][:, 2] + matches["heads_b"][:, 2] == 220.0
    one = dict((k, v[low]) for k, v in matches.items())
    model, _, report = sc.solve(one, nominal())
    assert model.e == pytest.approx(-8.0, abs=1e-3) and not report["fitted_e"]
    assert "kept" in report["warnings"][0]
    # px/mm is still right: f follows the wrong e
    truth = scenes.camera()
    assert model.f / (110.0 + model.e) == pytest.approx(truth.f / (110.0 + truth.e), rel=0.004)


def test_reading_the_sheet_inverts_the_projection():
    model = scenes.camera()
    heads = np.array([[100.0, 110.0, 120.0], [140.0, 90.0, 150.0], [90.0, 150.0, 110.0]])
    px = np.array([[40.0, 60.0], [300.0, 380.0], [166.0, 193.0]])
    xy = sc.on_sheet(model, heads, px, SLOPE, MID)
    h = SLOPE[0] * (xy[:, 0] - MID[0]) + SLOPE[1] * (xy[:, 1] - MID[1])
    assert np.abs(model.project_many(heads, np.column_stack([xy, h])) - px).max() < 1e-6


def test_matching_keeps_only_what_one_map_explains(photos):
    a, b = sc.detect(photos[0]["img"]), sc.detect(photos[1]["img"])
    ia, ib = sc.match_pair(a, b)
    assert len(ia) == len(ib) > 50
    shift = b[0][ib] - a[0][ia]                        # one 30 mm head move in X: 90 px
    assert np.abs(shift - np.median(shift, 0)).max() < 8 and abs(abs(np.median(shift[:, 0])) - 90) < 5


def test_photos_with_nothing_in_common_are_refused():
    blank = [dict(head=(100.0 + 30 * i, 120.0, 110.0), img=np.full((400, 320), 128, np.uint8)) for i in range(3)]
    with pytest.raises(cm.CloseupError, match="detail"):
        sc.collect(blank, nominal())
