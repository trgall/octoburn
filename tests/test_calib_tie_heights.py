"""The camera-to-laser tie when the material does not lie flat: each target's height above the bed
is fitted from how it moves between photos taken from different places (calib_solve.solve_tie),
and the real photos of 2026-12-22 (burned markers on crumpled bag paper) are read and tied."""
import pytest

np = pytest.importorskip("numpy")          # skipped, not a collection error, where numpy is not installed

from lhp_pkg import calib_solve as cs, camera_model as cm, closeup_plan as cp
from lhp_pkg.closeup_libs import CloseupError
from test_burned_marker_photos import read, real

O = (5.6, -9.3)
T_TRUE = (-59.1, -1.4)
PLACES = [(108.0, 138.0), (168.0, 138.0), (108.0, 198.0), (168.0, 198.0)]
LIFTS = [0.2, 1.8, 0.7, 0.0]               # mm above the bed: crumpled paper


def camera(t=T_TRUE):
    return cm.CameraModel(f=820.4, aspect=0.9387, cx=524.0, cy=633.8, k1=-0.024, k2=0.032,
                          rvec=(-0.0106, 0.0054, 0.03), e=4.24, t=t, bed_ref=16.95)


def sightings(lifts=LIFTS, markers=True, noise=0.3, grow=(1.0, 1.0), keep=None, seed=3):
    """What the cross photos (closeup_plan.CROSS_POSES) show of targets lifted off the bed: a
    marker's four corners (16 mm, grown about its middle by grow), or a cross's centre."""
    truth, rng, obs = camera(), np.random.default_rng(seed), []
    poses = cp.calib_poses("cross", [(x + O[0], y + O[1]) for x, y in PLACES], camera((-59.0, -1.3)))
    for n, p in enumerate(poses):
        if keep is not None and not keep(p["cross"], n % 4):
            continue
        (x, y), head, lift = PLACES[p["cross"]], (p["x"], p["y"], p["z"]), lifts[p["cross"]]
        corners = [(x - 8.0, y + 8.0), (x + 8.0, y + 8.0), (x + 8.0, y - 8.0), (x - 8.0, y - 8.0)] if markers else [(x, y)]
        for k, (cx, cy) in enumerate(corners):
            at = [x + grow[0] * (cx - x) + O[0], y + grow[1] * (cy - y) + O[1], lift]
            px = truth.project(head, [at])[0] + rng.normal(0.0, noise, 2)
            row = dict(head=head, px=px.tolist(), lb=(cx, cy))
            if markers:
                row.update(key=(x, y), marker=240 + p["cross"], corner=k, side=16.0, photo=n)
            obs.append(row)
    return obs


@pytest.mark.parametrize("markers", [True, False])
def test_each_targets_height_is_fitted_and_the_offset_is_right(markers):
    fit, report = cs.solve_tie(camera((-58.0, -0.5)), sightings(markers=markers), O)
    assert fit.t == pytest.approx(T_TRUE, abs=0.03) and report["heights"] == "free"
    assert max(report["t_sd"]) < 0.05 and report["notes"] == []
    rows = dict((tuple(r["lb"]), r) for r in report["crosses"])
    for place, lift in zip(PLACES, LIFTS):
        row = rows[place]
        assert row["lift_from"] == "fitted" and row["lift_mm"] == pytest.approx(lift, abs=0.25)
        assert 0.02 < row["lift_sd_mm"] < 0.3
        assert abs(row["lift_mm"] - lift) < 4.0 * row["lift_sd_mm"]        # the stated uncertainty is honest
    assert report["rms_mm"] < 0.05 and report["max_mm"] < 0.15 and report["loo_max_mm"] < 0.15
    assert fit.residuals["stage_b"]["heights"] == "free"


def test_the_old_way_is_biased_by_lifted_material_and_still_reachable():
    obs = sightings(noise=0.0)
    old, report = cs.solve_tie(camera((-58.0, -0.5)), obs, O, heights="bed")
    # two of each marker's four photos are from 15 mm to one side, both on the + side: each reads a
    # target lifted L mm about 15 L / 54 mm short, so the mean lift (0.675 mm) moves t by about a
    # quarter of that along X and along Y
    bias = np.subtract(old.t, T_TRUE)
    assert 0.02 < bias[0] < 0.08 and 0.02 < bias[1] < 0.08
    assert report["heights"] == "bed" and report["max_mm"] > 0.4 and report["photos"] == 16
    assert all(r["lift_from"] == "bed" and r["lift_mm"] == 0.0 and r["lift_sd_mm"] is None for r in report["crosses"])
    free = cs.solve_tie(camera((-58.0, -0.5)), obs, O)[0]
    assert free.t == pytest.approx(T_TRUE, abs=0.002)
    # the lifted marker reads large on the bed's plane, and its true size at its fitted height
    sizes = dict((m["id"], m["side_seen"]) for m in report["markers"])
    assert sizes[241] == pytest.approx(16.0 * 54.24 / (54.24 - 1.8), abs=0.06)
    assert all(m["side_seen"] == pytest.approx(16.0, abs=0.01) for m in cs.solve_tie(camera(), obs, O)[1]["markers"])


def test_centred_photos_alone_give_the_offset_whatever_the_lift():
    fit, report = cs.solve_tie(camera((-58.0, -0.5)), sightings(noise=0.0), O, heights="centred")
    # the pixel straight below this camera is 9 px from the middle of the photo, where the targets
    # are put: 0.6 mm at Z50, so a millimetre of lift still moves a centred target 0.01 mm
    assert fit.t == pytest.approx(T_TRUE, abs=0.02)
    assert report["photos"] == 8 and report["photos_taken"] == 16
    assert all(r["lift_from"] == "centred" and r["photos"] == 2 for r in report["crosses"])


def test_a_markers_size_never_decides_its_height():
    # burned 2 % narrower and 1 % taller than the record says, as a soft or wide burn reads
    obs = sightings(noise=0.0, grow=(0.98, 1.01))
    fit, report = cs.solve_tie(camera((-58.0, -0.5)), obs, O)
    assert fit.t == pytest.approx(T_TRUE, abs=0.002)
    for m, lift in zip(sorted(report["markers"], key=lambda m: m["id"]), LIFTS):
        assert m["lift_mm"] == pytest.approx(lift, abs=0.01)
        assert m["scale"] == pytest.approx([0.98, 1.01], abs=0.0005)
    assert report["rms_mm"] < 0.005


def test_a_target_whose_height_cannot_be_told_is_tied_from_its_centred_photos():
    # of the second marker (lifted 1.8 mm) only the two centred photos were read; of the third, only
    # the one taken from 15 mm along X
    def kept(cross, shot):
        return (cross != 1 or shot in (0, 3)) and (cross != 2 or shot == 1)
    obs = sightings(noise=0.0, keep=kept)
    fit, report = cs.solve_tie(camera((-58.0, -0.5)), obs, O)
    assert fit.t == pytest.approx(T_TRUE, abs=0.02)
    rows = dict((tuple(r["lb"]), r) for r in report["crosses"])
    assert rows[PLACES[1]]["lift_from"] == "centred" and rows[PLACES[1]]["lift_sd_mm"] is None
    assert PLACES[2] not in rows                              # nothing centred, nothing to tell its height: left out
    assert rows[PLACES[0]]["lift_from"] == "fitted" and rows[PLACES[3]]["lift_from"] == "fitted"
    assert len(report["notes"]) == 2
    assert "X108 Y198 has no centred photo left" in report["notes"][0] and "left out" in report["notes"][0]
    assert "X168 Y138 were all taken from one place" in report["notes"][1] and "centred photos only" in report["notes"][1]
    assert report["photos"] == 10 and report["photos_taken"] == 11
    # one off-centre photo beside a centred one is enough for a height
    two = cs.solve_tie(camera(), sightings(noise=0.0, keep=lambda cross, shot: shot in (0, 2)), O)[1]
    assert [r["lift_mm"] for r in two["crosses"]] == pytest.approx([LIFTS[0], LIFTS[2], LIFTS[1], LIFTS[3]], abs=0.01)


def test_a_height_no_flat_material_has_is_said_and_too_few_photos_are_refused():
    report = cs.solve_tie(camera(), sightings(lifts=[0.0, 7.0, -1.5, 0.0], noise=0.0), O)[1]
    assert len(report["notes"]) == 2
    assert "X108 Y198 reads 1.5 mm below the bed" in report["notes"][0]
    assert "X168 Y138 reads 7.0 mm above the bed: is the material lying flat?" in report["notes"][1]
    said = cs.summary(None, dict(report, tied_to="in_use", moved=[0.04, -0.01],
                                 lifts=report["crosses"]), [45.0, 275.0])
    rows = dict((r["label"], r) for r in said["rows"])
    assert rows["Material height"]["tone"] == "check" and "-1.5 to 7.0 mm above the bed" in rows["Material height"]["value"]
    assert "the calibration in use, kept as it is" in rows["Lens"]["value"] and "Camera fit" not in rows
    assert "+0.04 mm along X, -0.01 mm along Y" in rows["Camera's place"]["value"]
    assert said["verdict"].startswith("The calibration in use, lined up with the laser again")
    assert any("is the material lying flat?" in note for note in said["notes"])
    with pytest.raises(CloseupError, match="heights must be one of free, centred, bed"):
        cs.solve_tie(camera(), sightings(), O, heights="guess")
    off = sightings(markers=False, keep=lambda cross, shot: shot in (1, 2))
    with pytest.raises(CloseupError, match="too few photos are left"):
        cs.solve_tie(camera(), off, O, heights="centred")


# -- the real photos of 2026-12-22 (tests/data/burned_markers) ------------------------------------------

def test_the_real_markers_tie_the_camera_and_show_the_paper_standing_off_the_bed():
    data = real()
    model = cm.CameraModel.from_dict(data["model"])
    burned = dict((m["id"], m) for m in data["markers"])
    obs = []
    for photo in data["photos"]:
        ids, px = read(photo)
        marker = burned[photo["id"]]
        for k in range(4):
            obs.append(dict(head=tuple(photo["head"]), px=px[0][k].tolist(), lb=tuple(marker["corners"][k]),
                            key=tuple(photo["lb"]), marker=marker["id"], corner=k, side=marker["side"], photo=photo["photo"]))
    o = tuple(data["o"])
    fit, free = cs.solve_tie(model, obs, o)
    lifts = dict((m["id"], m) for m in free["markers"])
    # marker 243 stood about 1.8 mm off the bed, the others a quarter to three quarters of a millimetre
    assert lifts[243]["lift_mm"] == pytest.approx(1.77, abs=0.2) and lifts[243]["lift_sd_mm"] < 0.3
    assert all(0.0 < lifts[i]["lift_mm"] < 1.0 for i in (240, 241, 242))
    # how big each marker looks was not used for its height, and agrees with it: at their fitted
    # heights the four read the same size to 0.05 mm, where on the bed's plane they differ by 0.4 mm
    sides = [m["side_seen"] for m in free["markers"]]
    assert max(sides) - min(sides) < 0.06
    old_fit, old = cs.solve_tie(model, obs, o, heights="bed")
    flat = [m["side_seen"] for m in old["markers"]]
    assert max(flat) - min(flat) > 0.35
    assert free["rms_mm"] < 0.5 * old["rms_mm"] and free["max_mm"] < 0.5 * old["max_mm"]
    centred = cs.solve_tie(model, obs, o, heights="centred")[0]
    assert fit.t == pytest.approx(centred.t, abs=0.01)             # the two ways that allow for the lift agree
    assert fit.t == pytest.approx((-59.09, -1.38), abs=0.02)       # 0.04 mm from the calibration in use that day
    assert 0.02 < old_fit.t[0] - fit.t[0] < 0.06 and 0.02 < old_fit.t[1] - fit.t[1] < 0.06     # the old way's bias
