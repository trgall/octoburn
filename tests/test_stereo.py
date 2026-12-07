"""Heights from overlapping photos (plane-sweep stereo).

Synthetic with an exact answer: a speckled surface of known shape is photographed through a
known camera (compositor.render_photo), and stereo must give its height back within 0.2 mm
wherever it says it is confident, and say it is not confident where there is nothing to see.
One test runs on the real slate photos when they are on this machine.
"""
import json
import os

import pytest

np = pytest.importorskip("numpy")          # skipped, not a collection error, where numpy is not installed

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


@pytest.mark.slow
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


@pytest.mark.slow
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
    xs, _ = grid(masked)
    for result in (banded, masked):
        ok = st.trusted(result)
        # past x = 142 only the right-hand column of cameras still sees the bed: one line, not trusted
        assert ok[xs < 138].mean() > 0.9 and not ok[xs > 146].any()
        assert np.abs(result["height"][ok] - 3.0).max() < 0.2
        assert np.median(result["confidence"]) > np.median(spoiled["confidence"]) + 0.05


def test_the_surface_callable_and_the_height_map_feed_the_compositor(flat):
    surface = st.surface(flat)
    xs = np.array([[90.0, 120.0], [150.0, 500.0]])            # one point far outside: the edge's height
    assert np.abs(surface(xs, xs) - 3.0).max() < 0.2 and surface(xs, xs).shape == (2, 2)
    hm = st.height_map(flat, (84, 78), (6, 6), grid=11, offset=(2.0, -1.5))
    assert np.array(hm["nodes"]).shape == (11, 11) and hm["coverage"] == 1.0
    again = co.surface_from_map(hm["nodes"], hm["start"], hm["spacing"], (2.0, -1.5))
    assert np.abs(again(np.array([90.0, 120.0, 140.0]), np.array([85.0, 120.0, 150.0])) - 3.0).max() < 0.1


# -- what must not be trusted: a texture that repeats, and cameras on one line ------------------
# ruled paper every 7 mm at h = 3, seen from 97 mm: photos 30 mm apart put the lines on each other
# again 7 x 97 / 30 = 22.6 mm higher, photos 40 mm apart 17 mm higher. Before the unique and
# baseline rules the square block below gave 93 % of its cells as trusted, a third of them at 25.6 mm.
def ruled(at, **kw):
    model = scenes.camera()
    raster, rgeom = scenes.grid_paper(7.0, 1.2)
    photos = scenes.shoot(model, raster, rgeom, at, h=3.0)
    return st.measure(photos, model, AREA, step=1.0, h_range=(-2.0, 30.0), shadow=None, **kw)


def test_cameras_on_one_line_over_ruled_paper_are_not_trusted_however_many_there_are():
    row = [(x, 120.0, Z) for x in (60.0, 90.0, 120.0, 150.0, 180.0)]
    result = ruled(row)
    assert result["views"].max() >= 4
    assert float(result["baseline"].max()) < 1e-3
    assert not st.trusted(result).any()


def test_ruled_paper_under_a_square_block_of_cameras_repeats_both_ways_and_is_refused():
    result = ruled(scenes.heads(Z, pitch=(30.0, 30.0)))
    middle = (slice(20, 70), slice(20, 60))
    assert float(result["baseline"][middle].min()) > st.MIN_BASELINE          # the views are fine: the texture is not
    assert float(np.median(result["unique"][middle])) < 0.3
    assert st.trusted(result)[middle].mean() < 0.05
    ok = st.trusted(result)
    assert not (ok & (np.abs(result["height"] - 3.0) > 0.5)).any()            # and never a repeat's height


def test_ruled_paper_under_unequal_pitches_has_one_answer_and_it_is_right():
    result = ruled(scenes.heads(Z, pitch=(30.0, 40.0)))
    ok = st.trusted(result)
    assert ok[20:70, 20:60].mean() > 0.8
    assert np.abs(result["height"][ok] - 3.0).max() < 0.3


def test_a_second_minimum_as_deep_as_the_best_is_not_unique():
    def curve(*values):
        return np.array(values, np.float32).reshape(-1, 1, 1)
    one = lambda *values: float(st._unique(curve(*values))[0, 0])
    assert one(1.0, 0.9, 0.5, 0.1, 0.5, 0.9, 1.0, 0.95, 1.0) == 1.0           # one valley; ripples near 1 do not count
    assert one(1.0, 0.1, 0.9, 1.0, 0.9, 0.12, 0.9, 1.0) < 0.1                 # a repeat
    assert 0.3 < one(1.0, 0.1, 0.9, 1.0, 0.9, 0.2, 0.9, 1.0) < 0.5            # a worse repeat: part of the way
    assert one(1.0, 0.3, 0.2, 0.1, 0.2, 0.3, 0.2) < 0.5                       # still falling at the range's end
    assert one(0.3, 0.2, 0.1, 0.2, 0.4, 0.8, 1.0) == 1.0                      # the valley's own slope is not a second one
    assert one(np.inf, 0.1, 0.9, np.inf, np.inf) == 1.0                       # not seen is no match


def test_the_baseline_is_the_smaller_spread_of_the_viewing_directions():
    result = measure(h=3.0)                                                   # 3 x 3 block, 30 x 40 mm, 97 mm up
    expect = 30.0 * np.sqrt(2.0 / 3.0) / 97.0                                 # the RMS spread of three columns
    assert abs(float(result["baseline"][45, 40]) - expect) < 0.01
    assert st.MIN_BASELINE < expect / 2


def test_one_photo_is_not_stereo():
    model = scenes.camera()
    with pytest.raises(cm.CloseupError, match="two photos"):
        st.measure([dict(head=(120.0, 120.0, Z), img=np.zeros((400, 320), np.uint8))], model, AREA)


# -- the real slate photos (2026-11-29), if they are on this machine ---------------------------
# The recorded photo sets are not in the repository: OCTOBURN_DATA, or octoburn-data beside the clone.
DATA = os.environ.get("OCTOBURN_DATA") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "octoburn-data")
SET = os.path.join(DATA, "sets", "2026-11-29_slate_paper_z200")
# The camera model and the sheet's plane as they were when the photos were taken and the areas below were
# written: a frozen copy in the repository. The working calibration file in the data directory has moved on.
MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "stereo", "camera_model_2026-11-29.json")


@pytest.mark.skipif(not os.path.isdir(SET), reason="the recorded photos are not here")
@pytest.mark.slow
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


LOW_SET = os.path.join(DATA, "sets", "2026-11-29_slate_paper_z110")


@pytest.mark.skipif(not os.path.isfile(os.path.join(LOW_SET, "poses.json")), reason="the recorded photos are not here")
@pytest.mark.slow
def test_the_real_rim_where_ruled_paper_and_bed_slats_repeat_offers_no_false_height():
    cv2 = pytest.importorskip("cv2")
    with open(MODEL) as handle:
        saved = json.load(handle)
    model, sheet = cm.CameraModel.from_dict(saved["model"]), saved["sheet"]
    with open(os.path.join(LOW_SET, "poses.json")) as handle:
        poses = [p for p in json.load(handle) if p["x"] <= 165 and p["y"] <= 160]
    photos = [dict(head=(p["x"], p["y"], p["z"]), img=cv2.imread(os.path.join(LOW_SET, p["file"]), 0)) for p in poses]
    assert len(photos) == 16
    # the bed's left and front edges, the paper's rim and the slate's end: the old rules trusted 15 to 55 mm here
    result = st.measure(photos, model, (60.0, 20.0, 180.0, 140.0), step=1.0, h_range=(-3.0, 55.0))
    xs, ys = grid(result)
    above = result["height"] - (sheet["gx"] * (xs - sheet["x0"]) + sheet["gy"] * (ys - sheet["y0"]))
    ok = st.trusted(result)
    assert ok.mean() > 0.1                                      # a corner of the coverage: most of it has too few views
    assert float(above[ok].max()) < 14.0 and float(above[ok].min()) > -1.5
    assert (ok & ~((above < 1.0) | (above > 9.0))).sum() < 0.01 * ok.sum()      # paper or slate, nothing between


# -- the height map's nodes are where the printer lays them (2026-12-07) -----------------------
# The A350 turns a stated spacing of 28 mm into 27 (whole mm // 3 * 3). The nodes were sampled 28 mm
# apart and read back 27 mm apart: every test above used spacings that divide by 3 and saw nothing.

def sloping_result(slope=0.05, step=2.0):
    """What stereo.measure would give for a plane rising `slope` mm per mm along X and Y, all trusted."""
    xs = ys = np.arange(0.0, 341.0, step)
    gx, gy = np.meshgrid(xs, ys)
    shape = gx.shape
    return dict(x=xs, y=ys, height=slope * (gx + gy), confidence=np.ones(shape), views=np.full(shape, 4),
                baseline=np.full(shape, 60.0), window=3)


def test_a_slope_is_read_at_the_printers_own_node_pitch_not_the_stated_spacing():
    from lhp_pkg import heightmap
    start, spacing = heightmap.firmware_geometry()            # (52, 43), (28, 28): the A350's mesh
    assert heightmap.node_pitch(spacing) == (27.0, 27.0) and heightmap.node_pitch((30.0, 33.0)) == (30.0, 33.0)
    hm = st.height_map(sloping_result(), start, spacing)
    nodes = np.array(hm["nodes"])
    for i, j in ((0, 0), (10, 0), (0, 10), (10, 10), (5, 7)):
        there = 0.05 * (start[0] + 27.0 * i + start[1] + 27.0 * j)      # the plane where that node really is
        assert nodes[i, j] == pytest.approx(there, abs=0.02), (i, j)
    # ... and so the surface the compositor reads back is the plane, out to the far corner (it read
    # 0.5 mm high there per axis when the nodes were sampled 28 mm apart)
    surface = co.surface_from_map(hm["nodes"], hm["start"], hm["spacing"], (0.0, 0.0))
    xs, ys = np.array([60.0, 180.0, 320.0, 320.0]), np.array([50.0, 200.0, 60.0, 310.0])
    assert np.abs(surface(xs, ys) - 0.05 * (xs + ys)).max() < 0.03
