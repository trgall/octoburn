"""Which way the camera looks, fitted with its place in the camera-to-laser tie.

A camera that leans more than its calibration says reads what is straight under it to one side by
(lean) x (its height): right at the height of the close photos once t has taken it up, and out
everywhere else. Burned markers are therefore photographed, centred, from a series of heights
(closeup_plan.marker_heights), and calib_solve.solve_tie fits the lean with t and the markers'
heights above the bed. Synthetic sightings here; the real ones of 2026-12-22 at the end (the
gantry beam had been levelled nine days before, which tilted the head by about 3 mrad)."""
import json
import os

import pytest

np = pytest.importorskip("numpy")          # skipped, not a collection error, where numpy is not installed

from lhp_pkg import calib_solve as cs, camera_model as cm, closeup_plan as cp
from lhp_pkg.closeup_libs import CloseupError
from test_burned_marker_photos import DATA, read, real

O = (5.6, -9.3)
T_TRUE = (-59.1, -1.4)
LEAN = (-0.0034, 0.0015)                   # rad: what the head's tilt did to the camera, along X and along Y
PLACES = [(108.0, 138.0), (168.0, 138.0), (108.0, 198.0), (168.0, 198.0)]
LIFTS = [0.2, 1.8, 0.7, 0.0]               # mm above the bed: crumpled paper
SERIES = cp.marker_heights(60.0, 275.0)


def camera(t=T_TRUE):
    """The calibration: what the lens fit has, from before the head was tilted."""
    return cm.CameraModel(f=820.4, aspect=0.9387, cx=524.0, cy=633.8, k1=-0.024, k2=0.032,
                          rvec=(-0.0106, 0.0054, 0.03), e=4.24, t=t, bed_ref=16.95, z_range=(45.0, 275.0))


def sightings(series=SERIES, lean=LEAN, lifts=LIFTS, markers=True, noise=0.3, keep=None, seed=5):
    """What the photos of the plan show of targets lifted off the bed, through the camera as it
    really looks (leaned): a marker's four corners, or a cross's centre."""
    truth, rng, obs = camera().leaned(lean), np.random.default_rng(seed), []
    poses = cp.calib_poses("cross", [(x + O[0], y + O[1]) for x, y in PLACES], camera((-59.0, -1.3)), series=series)
    for n, p in enumerate(poses):
        if keep is not None and not keep(p):
            continue
        (x, y), head, lift = PLACES[p["cross"]], (p["x"], p["y"], p["z"]), lifts[p["cross"]]
        corners = [(x - 8.0, y + 8.0), (x + 8.0, y + 8.0), (x + 8.0, y - 8.0), (x - 8.0, y - 8.0)] if markers else [(x, y)]
        for k, (cx, cy) in enumerate(corners):
            px = truth.project(head, [[cx + O[0], cy + O[1], lift]])[0] + rng.normal(0.0, noise, 2)
            row = dict(head=head, px=px.tolist(), lb=(cx, cy))
            if markers:
                row.update(key=(x, y), marker=240 + p["cross"], corner=k, side=16.0, photo=n)
            obs.append(row)
    return obs


def straight_under(model, truth, z):
    """Where model reads a point of the bed that is straight under the true camera from head Z z,
    less where it is: (x, y) mm."""
    head = (170.0, 160.0, z)
    at = [head[0] + truth.t[0], head[1] + truth.t[1], 0.0]
    return model.to_plane(head, truth.project(head, [at]), [0.0])[0] - at[:2]


# -- the camera model's own part -------------------------------------------------------------------

def test_a_leaned_camera_reads_what_is_straight_under_it_to_one_side_by_its_height():
    model = camera()
    for lean in ((0.003, 0.0), (0.0, -0.002), (0.001, 0.004)):
        tilted = model.leaned(lean)
        for z in (50.0, 150.0, 275.0):
            head, up = (100.0, 120.0, z), z + model.e
            under = [head[0] + model.t[0], head[1] + model.t[1], 0.0]
            # the pixel that looked straight down now looks at a point (lean x height) further along
            seen = tilted.to_plane(head, model.project(head, [under]), [0.0])[0]
            assert seen - under[:2] == pytest.approx([lean[0] * up, lean[1] * up], abs=2e-4 * up * max(map(abs, lean)) + 1e-9)
        assert np.subtract(tilted.down_lean(), model.down_lean()) == pytest.approx(lean, abs=1e-6)
        # the lens and the camera's place are the same; leaning back gives the camera back
        for name in ("f", "aspect", "cx", "cy", "k1", "k2", "skew", "t", "e", "z_range", "bed_ref"):
            assert getattr(tilted, name) == getattr(model, name)
        assert tilted.leaned((-lean[0], -lean[1])).rvec == pytest.approx(model.rvec, abs=1e-5)
    # a turn about the vertical: anticlockwise seen from above, and what is straight under stays
    turned = model.leaned((0.0, 0.0), 0.01)
    head = (100.0, 120.0, 95.76)
    under = np.array([head[0] + model.t[0], head[1] + model.t[1]])
    east = turned.to_plane(head, model.project(head, [[under[0] + 10.0, under[1], 0.0]]), [0.0])[0] - under
    assert east == pytest.approx([10.0, 0.1], abs=1e-3)
    assert cm.rvec_of(cm.rodrigues((0.3, -0.2, 0.5))) == pytest.approx((0.3, -0.2, 0.5), abs=1e-12)
    assert cm.rvec_of(np.eye(3)) == (0.0, 0.0, 0.0)


# -- the tie ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("markers", [True, False])
def test_the_lean_is_fitted_with_the_cameras_place_and_the_targets_heights(markers):
    given = camera((-58.6, -1.0))                             # its place is half a millimetre out as well
    loose = 1.0 if markers else 3.0                           # a cross is one point a photo, a marker four
    fit, report = cs.solve_tie(given, sightings(markers=markers), O)
    aim = report["direction"]
    assert aim["fitted"] and aim["why"] is None and aim["span_mm"] == pytest.approx(225.0, abs=0.5)
    assert aim["lean_mrad"] == pytest.approx([LEAN[0] * 1e3, LEAN[1] * 1e3], abs=0.15 if markers else 0.5)
    assert 0.01 < max(aim["lean_sd_mrad"]) < 0.5
    assert all(abs(got - want * 1e3) < 4.0 * sd for got, want, sd in zip(aim["lean_mrad"], LEAN, aim["lean_sd_mrad"]))
    assert fit.t == pytest.approx(T_TRUE, abs=0.03) and max(report["t_sd"]) < 0.06
    rows = dict((tuple(r["lb"]), r) for r in report["crosses"])
    for place, lift in zip(PLACES, LIFTS):
        assert rows[place]["lift_from"] == "fitted" and rows[place]["lift_mm"] == pytest.approx(lift, abs=0.25)
    # the lens is the calibration's; only the camera's rotation and place are new
    for name in ("f", "aspect", "cx", "cy", "k1", "k2", "skew", "e", "z_range"):
        assert getattr(fit, name) == getattr(given, name)
    assert np.subtract(fit.down_lean(), given.down_lean()) == pytest.approx(LEAN, abs=1.5e-4 if markers else 5e-4)
    truth = camera().leaned(LEAN)
    for z in (50.0, 150.0, 275.0):
        assert np.abs(straight_under(fit, truth, z)).max() < 0.05 * loose
    # what the report says of before and after: the centred targets' misses, height by height
    assert [r["z"] for r in aim["by_height"]] == [50.0, 60.0, 100.0, 150.0, 200.0, 275.0]
    assert all(r["photos"] == 4 for r in aim["by_height"])
    top = aim["by_height"][-1]
    want = (given.t[0] - T_TRUE[0] - LEAN[0] * 279.24, given.t[1] - T_TRUE[1] - LEAN[1] * 279.24)
    assert top["before"] == pytest.approx(want, abs=0.05 * loose) and max(map(abs, top["after"])) < 0.05 * loose
    assert aim["drift_before"] == pytest.approx([-LEAN[0] * 1e2, -LEAN[1] * 1e2], abs=0.02 * loose)
    assert aim["drift_after"] == pytest.approx([0.0, 0.0], abs=0.02 * loose)
    assert aim["off_before_z"] == 275.0 and aim["off_before_mm"] == pytest.approx(float(np.hypot(*want)), abs=0.05 * loose)
    assert report["rms_mm"] < 0.1 and report["loo_max_mm"] < 0.3 and report["photos"] == 32 and report["notes"] == []
    assert fit.residuals["stage_b"]["lean_mrad"] == aim["lean_mrad"]


def test_without_the_height_series_the_lean_cannot_be_told_and_high_photos_stay_wrong():
    # the four photos at Z50 and Z60 only (the crosses' plan): t takes the lean up at that height
    given = camera((-58.6, -1.0))
    fit, report = cs.solve_tie(given, sightings(series=None, noise=0.0), O)
    aim = report["direction"]
    assert not aim["fitted"] and aim["lean_mrad"] is None and aim["drift_before"] is None and aim["drift_after"] is None
    assert "10 mm apart at most, and 100 mm are needed" in aim["why"] and aim["span_mm"] == pytest.approx(10.0, abs=0.1)
    assert fit.rvec == given.rvec and "lean_mrad" not in fit.residuals["stage_b"]
    truth = camera().leaned(LEAN)
    assert np.abs(straight_under(fit, truth, 50.0)).max() < 0.03             # close-ups are right
    far = straight_under(fit, truth, 275.0)
    assert far == pytest.approx([-LEAN[0] * 222.0, -LEAN[1] * 222.0], abs=0.04)       # 0.75 mm out along X from the top
    # with the series the same camera is right from every height
    whole = cs.solve_tie(given, sightings(noise=0.0), O)[0]
    assert np.abs(straight_under(whole, truth, 275.0)).max() < 0.005
    # a series too short to tell: Z60 to Z100 is 50 mm of height
    short = cs.solve_tie(given, sightings(series=(100.0,), noise=0.0), O)[1]["direction"]
    assert not short["fitted"] and "50 mm apart at most" in short["why"]
    # ... and one of 100 mm is enough
    enough = cs.solve_tie(given, sightings(series=(150.0, 100.0), noise=0.0), O)[1]["direction"]
    assert enough["fitted"] and enough["lean_mrad"] == pytest.approx([LEAN[0] * 1e3, LEAN[1] * 1e3], abs=0.01)


def test_the_direction_is_kept_when_asked_and_in_the_old_way():
    given = camera((-58.6, -1.0))
    obs = sightings(noise=0.0)
    kept, report = cs.solve_tie(given, obs, O, direction="keep")
    assert kept.rvec == given.rvec and report["direction"]["why"] == "it was asked to be kept"
    # the misses it leaves grow with height, and the report shows them
    assert report["direction"]["drift_after"] == pytest.approx([-LEAN[0] * 1e2, -LEAN[1] * 1e2], abs=0.02)
    assert report["max_mm"] > 0.3
    old = cs.solve_tie(given, obs, O, heights="bed")
    assert old[0].rvec == given.rvec and "heights: bed" in old[1]["direction"]["why"]
    centred = cs.solve_tie(given, obs, O, heights="centred")[1]
    assert centred["direction"]["fitted"] and centred["photos"] == 24
    assert centred["direction"]["lean_mrad"] == pytest.approx([LEAN[0] * 1e3, LEAN[1] * 1e3], abs=0.05)
    with pytest.raises(CloseupError, match="direction must be one of auto, keep"):
        cs.solve_tie(given, obs, O, direction="guess")


def test_a_lean_the_photos_cannot_tell_well_enough_is_not_used():
    # one marker, its high photos read badly (3 px): the lean comes out to several mrad either way
    def one(p):
        return p["cross"] == 0
    given = camera((-58.6, -1.0))
    fit, report = cs.solve_tie(given, sightings(noise=3.0, keep=one), O)
    aim = report["direction"]
    assert not aim["fitted"] and "the photos give it only to" in aim["why"] and "1.0 is needed" in aim["why"]
    assert fit.rvec == given.rvec
    assert any(note.startswith("Which way the camera looks was not fitted: the photos give it only to") for note in report["notes"])


def test_a_camera_that_looks_far_from_where_its_calibration_says_is_noted():
    report = cs.solve_tie(camera(), sightings(lean=(0.015, 0.0), noise=0.0), O)[1]
    assert report["direction"]["lean_mrad"] == pytest.approx([15.0, 0.0], abs=0.05)
    assert any("looks 15 mrad (1.5 mm for each 100 mm of height) another way" in note for note in report["notes"])
    said = cs.summary(None, dict(report, tied_to="in_use", moved=[0.1, 0.0], lifts=report["crosses"]), [45.0, 275.0])
    row = dict((r["label"], r) for r in said["rows"])["Camera's direction"]
    assert row["tone"] == "check" and "changed by +15.0 mrad along X" in row["value"] and "see the notes" in row["value"]


# -- what the card says ----------------------------------------------------------------------------

def test_the_result_table_says_what_was_fitted_and_when_it_could_not_be():
    given = camera((-58.6, -1.0))
    report = cs.solve_tie(given, sightings(noise=0.0), O)[1]
    moved = [report["t"][0] - given.t[0], report["t"][1] - given.t[1]]
    said = cs.summary(None, dict(report, tied_to="in_use", moved=moved, lifts=report["crosses"]), [45.0, 275.0])
    rows = dict((r["label"], r) for r in said["rows"])
    row = rows["Camera's direction"]
    assert row["tone"] == "good" and row["status"] == "Good"
    assert row["value"].startswith("changed by -3.4 mrad along X and +1.5 along Y (give or take 0.")
    aim = report["direction"]
    assert 1.3 < aim["off_before_mm"] < 1.6                   # 0.64 mm of place and 0.95 of lean, from the top
    assert ("Before, what is straight under the camera read up to %.2f mm out (from Z275); now within 0.00 mm from every "
            "height photographed (Z50 to Z275)" % aim["off_before_mm"]) in row["value"]
    # the camera's place is the lens's, 54 mm up: it moved by half a millimetre and more, a close-up by its own miss only
    place = rows["Camera's place"]["value"]
    assert place.startswith("-0.50 mm along X, -0.40 mm along Y from where the calibration in use has it")
    low = aim["by_height"][0]
    assert low["z"] == 50.0 and low["before"] == pytest.approx([0.5 - LEAN[0] * 54.24, 0.4 - LEAN[1] * 54.24], abs=0.01)
    assert "what is straight under it from Z50 reads %+.2f and %+.2f mm from where it did" % (-low["before"][0], -low["before"][1]) in place
    assert said["tone"] == "good"
    # crosses, or markers read at Z50 and Z60 only: not checked, and said so
    low = cs.solve_tie(given, sightings(series=None, markers=False, noise=0.0), O)[1]
    said = cs.summary(None, dict(low, tied_to="in_use", moved=[0.1, 0.0], lifts=low["crosses"]), [45.0, 275.0])
    row = dict((r["label"], r) for r in said["rows"])["Camera's direction"]
    assert row["tone"] == "check" and row["value"].startswith("not checked, kept as the calibration has it: the centred "
                                                              "photos were taken from heights 10 mm apart at most")
    assert "burned markers are photographed from more heights and check it" in row["value"]
    assert said["tone"] == "good"                             # the verdict is the tie's and the lens's, as before
    # a report from before the direction was looked at has no such row
    old = dict((k, v) for k, v in low.items() if k != "direction")
    assert "Camera's direction" not in [r["label"] for r in cs.summary(None, dict(old, lifts=low["crosses"]))["rows"]]


# -- the real photos of 2026-12-22 -----------------------------------------------------------------

def real_sightings():
    """The stage's 16 photos (read here from their crops) and the height series' 16 (each marker
    centred from Z275, Z200, Z150 and Z100; series.json has the corners as read from the photos)."""
    data = real()
    burned = dict((m["id"], m) for m in data["markers"])
    with open(os.path.join(DATA, "series.json")) as handle:
        series = json.load(handle)
    obs = []
    for photo in data["photos"] + series:
        corners = photo["px"] if "px" in photo else read(photo)[1][0].tolist()
        marker = burned[photo["id"]]
        for k in range(4):
            obs.append(dict(head=tuple(photo["head"]), px=corners[k], lb=tuple(marker["corners"][k]),
                            key=tuple(photo["lb"]), marker=marker["id"], corner=k, side=marker["side"], photo=photo["photo"]))
    return cm.CameraModel.from_dict(data["model"]), obs, tuple(data["o"])


def test_the_real_markers_show_the_head_tilted_by_the_levelling_and_the_fit_takes_it_out():
    model, obs, o = real_sightings()
    fit, report = cs.solve_tie(model, obs, o)
    aim = report["direction"]
    # about 3 mrad along X is what levelling the beam did (its right end came down about 0.5 mm in 163 mm)
    assert aim["fitted"] and aim["lean_mrad"] == pytest.approx([-3.45, -1.45], abs=0.15)
    assert max(aim["lean_sd_mrad"]) < 0.5 and report["photos"] == 32
    before = dict((r["z"], r["before"]) for r in aim["by_height"])
    after = dict((r["z"], r["after"]) for r in aim["by_height"])
    assert before[275.0] == pytest.approx([0.78, 0.48], abs=0.03) and before[50.0] == pytest.approx([0.03, -0.04], abs=0.03)
    assert aim["off_before_mm"] == pytest.approx(0.91, abs=0.03) and aim["off_before_z"] == 275.0
    assert aim["drift_before"] == pytest.approx([0.33, 0.21], abs=0.02)
    assert aim["drift_after"] == pytest.approx([-0.01, 0.07], abs=0.02)
    for z in (50.0, 60.0, 100.0, 150.0, 200.0):
        assert float(np.hypot(*after[z])) < 0.08, z
    # what a straight line cannot take out: from the top of the travel the markers still read 0.17 mm along Y
    assert after[275.0] == pytest.approx([-0.03, 0.17], abs=0.03)
    # the paper's heights and the fit's quality are those of the close photos alone
    lifts = dict((m["id"], m["lift_mm"]) for m in report["markers"])
    assert lifts[243] == pytest.approx(1.77, abs=0.2) and all(0.0 < lifts[i] < 1.0 for i in (240, 241, 242))
    assert report["rms_mm"] < 0.2 and report["loo_max_mm"] < 0.5
    # what a close-up reads has not moved; the lens's place has, by (its height) x (the lean)
    close = cs.solve_tie(model, [ob for ob in obs if ob["photo"] < 100], o)[0]
    assert close.rvec == model.rvec
    assert np.subtract(fit.t, close.t) == pytest.approx([3.45e-3 * 54.2, 1.45e-3 * 54.2], abs=0.04)
    # kept as it was, the same photos are 1.1 mm out at worst
    kept = cs.solve_tie(model, obs, o, direction="keep")[1]
    assert kept["max_mm"] > 1.0 and kept["rms_mm"] > 2.0 * report["rms_mm"]
    # the result holds with any one marker left out, and without the photos from the top of the travel
    for left_out in (240, 241, 242, 243):
        part = cs.solve_tie(model, [ob for ob in obs if ob["marker"] != left_out], o)[1]["direction"]
        assert part["lean_mrad"] == pytest.approx(aim["lean_mrad"], abs=0.25), left_out
    lower = cs.solve_tie(model, [ob for ob in obs if ob["head"][2] < 250.0], o)[1]["direction"]
    assert lower["lean_mrad"][0] == pytest.approx(aim["lean_mrad"][0], abs=0.25)
    assert lower["lean_mrad"][1] == pytest.approx(-0.97, abs=0.2)             # along Y the top photos pull it by 0.5 mrad
