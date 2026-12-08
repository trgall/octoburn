"""Stage A when the printed board is not true to size and the bed is not level.

The head's own moves are the ruler: the same board seen from head positions a known distance
apart fixes the photo's scale each way, so the board's printed size along x and y, the bed's
slope against the head's XY motion and the machine's skew can all be fitted (measured on the
A350, 2026-12-04: a printer 0.38 % long one way, a bed sloping 0.3 mm per 100 mm). Photos from
close and from high go into one fit. Without sideways moves the old fit is used, and says so.
"""
import json

import pytest

np = pytest.importorskip("numpy")          # skipped, not a collection error, where numpy is not installed

from lhp_pkg import calib_solve as cs
from lhp_pkg import camera_model as cm
from lhp_pkg import closeup_plan as cp
from lhp_pkg import markers as mk
from lhp_pkg.closeup_libs import CloseupError

TRUE = dict(f=821.2, aspect=0.9371, cx=522.5, cy=631.9, k1=-0.023, k2=0.030, rvec=(-0.0126, 0.0068, 0.0313),
            e=-10.6, skew=0.0022)
# the large board's top-left corner on the bed (camera-centred): it then lies about the plan's target
POSE = dict(bx=30.0, by=345.0, psi=0.008, s=0.9993, ry=1.0038 / 0.9993, shear=-0.0008)
TILT = (-0.0032, 0.0032)            # mm per mm along X, Y
TARGET = (160.0, 175.0)
PAPER = 0.1


def true_model():
    return cm.CameraModel(t=(0.0, 0.0), **TRUE)


def guess():
    """What the plugin starts from: the camera in use, calibrated the old way."""
    return cm.CameraModel(f=820.4, aspect=0.9387, cx=524.0, cy=633.8, k1=-0.0244, k2=0.0322,
                          rvec=(-0.0106, 0.0054, 0.03), e=-10.76, t=(0.0, 0.0))


def bed(xy, tilt=TILT, at=TARGET):
    return tilt[0] * (xy[:, 0] - at[0]) + tilt[1] * (xy[:, 1] - at[1])


def photos(poses=None, pose=POSE, tilt=TILT, paper=PAPER, noise=0.0, seed=4, bumps=None, lift=0.0):
    """Board sightings rendered through the true camera: a stretched board on a sloping bed.
    bumps: each corner's sideways departure from the board (mm); lift: its height off the sheet's plane."""
    rng = np.random.default_rng(seed)
    model = true_model()
    ids, bxy = cs.board_corners(cs.BOARD_LARGE["squares"], cs.BOARD_LARGE["square"])
    world = cs.board_to_world(bxy, pose) + (0.0 if bumps is None else bumps)
    pts = np.column_stack([world, paper + bed(world, tilt) + lift])
    obs = []
    for p in (cp.calib_poses("board", TARGET, guess(), "large") if poses is None else poses):
        head = (p["x"], p["y"], p["z"])
        px = model.project(head, pts)
        keep = (px[:, 0] > 25) & (px[:, 0] < 999) & (px[:, 1] > 25) & (px[:, 1] < 1255)
        if keep.sum() >= 6:
            obs.append(dict(head=head, ids=[int(i) for i in np.where(keep)[0]],
                            px=(px[keep] + rng.normal(0, noise, (int(keep.sum()), 2))).tolist(), holdout=p["holdout"]))
    return obs


def same_view(fit, pose, head=(224.0, 181.0, 150.0)):
    """The largest mm difference, over a whole photo, between where the fitted and the true camera
    put a pixel on the bed."""
    grid = np.array([[u, v] for u in np.linspace(60, 964, 7) for v in np.linspace(60, 1220, 7)])
    truth = true_model().to_plane(head, grid, PAPER)
    for _ in range(3):
        truth = true_model().to_plane(head, grid, PAPER + bed(truth))
    mine = fit.to_plane(head, grid, PAPER)
    for _ in range(3):
        mine = fit.to_plane(head, grid, PAPER + bed(mine))
    return float(np.abs(mine - truth).max())


def test_a_stretched_board_on_a_sloping_bed_is_measured_by_the_heads_moves():
    fit, pose, rep = cs.solve_board(photos(), guess(), board="large", paper_h=PAPER)
    assert rep["mode"] == "ruler" and rep["ruler"]["ok"]
    assert rep["scale_x"] == pytest.approx(0.9993, abs=0.0002)             # within 0.02 %
    assert rep["scale_y"] == pytest.approx(1.0038, abs=0.0002)
    assert rep["size_x_mm"] == pytest.approx(260.0 * 0.9993, abs=0.05)
    assert rep["size_y_mm"] == pytest.approx(340.0 * 1.0038, abs=0.07)
    assert rep["tilt_x_per_100"] == pytest.approx(-0.32, abs=0.02)         # mm per 100 mm
    assert rep["tilt_y_per_100"] == pytest.approx(0.32, abs=0.02)
    assert rep["bed"]["source"] == "fitted"
    assert fit.aspect == pytest.approx(TRUE["aspect"], abs=0.0001)         # the stretch is not in the camera
    assert fit.skew == pytest.approx(TRUE["skew"], abs=0.0001)
    assert fit.e == pytest.approx(TRUE["e"], abs=0.02)
    assert rep["holdout_photos"] >= 10 and rep["holdout_max_mm"] <= 0.02   # held-out photos, every corner
    assert same_view(fit, pose) <= 0.02
    assert fit.z_range == (80.0, 330.0)


def test_noisy_corners_still_give_the_board_and_the_bed():
    fit, pose, rep = cs.solve_board(photos(noise=0.2), guess(), board="large", paper_h=PAPER)
    assert rep["scale_x"] == pytest.approx(0.9993, abs=0.0002) and rep["scale_y"] == pytest.approx(1.0038, abs=0.0002)
    assert rep["tilt_x_per_100"] == pytest.approx(-0.32, abs=0.03) and rep["tilt_y_per_100"] == pytest.approx(0.32, abs=0.03)
    assert rep["holdout_rms_mm"] <= 0.1 and same_view(fit, pose) <= 0.05       # 0.2 px is 0.08 mm from Z330


def test_the_old_fit_puts_the_boards_stretch_into_the_camera():
    obs = photos()
    old, _, old_rep = cs.solve_board(obs, guess(), board="large", paper_h=PAPER, ruler_fit=False)
    new, _, new_rep = cs.solve_board(obs, guess(), board="large", paper_h=PAPER)
    assert old_rep["mode"] == "classic" and old_rep["tilt_x_per_100"] is None and old_rep["bed"]["source"] == "flat"
    assert old_rep["scale_x"] == old_rep["scale_y"]                        # one scale: the board taken as true
    assert abs(old.aspect - TRUE["aspect"]) > 0.001                        # 0.45 % of stretch has to go somewhere
    assert old_rep["holdout_rms_mm"] > 5 * new_rep["holdout_rms_mm"] + 0.05
    assert "taken as printed true" in " ".join(old_rep["warnings"])


def test_the_heads_moves_are_a_ruler_only_when_they_spread_both_ways():
    at = lambda *xyz: dict(head=xyz)
    grid = [at(x, y, 150.0) for x in (0.0, 30.0) for y in (0.0, 30.0)]
    assert cs.ruler(grid)["ok"] and cs.ruler(grid)["positions"] == 4
    line = [at(x, 2.0 * x, z) for x in (0.0, 30.0, 60.0) for z in (100.0, 200.0)]      # far, but all along one line
    assert not cs.ruler(line)["ok"] and cs.ruler(line)["span_mm"][1] < 1.0
    small = [at(x, y, 150.0) for x in (0.0, 15.0) for y in (0.0, 15.0)]                # under RULER_MM across
    assert not cs.ruler(small)["ok"]
    assert not cs.ruler([at(0.0, 0.0, z) for z in (80.0, 150.0, 330.0)])["ok"]         # one spot, three heights
    assert not cs.ruler(grid[:2])["ok"]                                                # two photos are a line


@pytest.mark.slow
def test_photos_from_one_spot_fall_back_to_the_old_fit_and_say_so():
    poses = [p for p in cp.calib_poses("board", TARGET, guess(), "large") if p["dx"] == 0 and p["dy"] == 0]
    for p in poses:
        p["holdout"] = False
    obs = photos(poses, pose=dict(POSE, s=1.0, ry=1.0, shear=0.0), tilt=(0.0, 0.0))
    fit, pose, rep = cs.solve_board(obs, guess(), board="large", paper_h=PAPER)
    assert rep["mode"] == "classic" and not rep["ruler"]["ok"]
    assert rep["bed"]["tilt"] is None and fit.skew == 0.0
    assert pose["ry"] == 1.0 and pose["shear"] == 0.0
    said = " ".join(rep["warnings"])
    assert "taken as printed true" in said and "sideways" in said
    with pytest.raises(CloseupError, match="sideways"):
        cs.solve_board(obs, guess(), board="large", paper_h=PAPER, ruler_fit=True)


def test_a_height_map_given_to_the_fit_keeps_the_slope_from_being_fitted_twice():
    surface = lambda x, y: TILT[0] * (np.asarray(x, float) - TARGET[0]) + TILT[1] * (np.asarray(y, float) - TARGET[1])
    fit, pose, rep = cs.solve_board(photos(), guess(), board="large", paper_h=PAPER, surface=surface)
    assert rep["mode"] == "ruler" and rep["bed"] == dict(source="surface", tilt=None, at=rep["bed"]["at"])
    assert rep["tilt_x_per_100"] is None and "tilt_x" not in rep["sd"]
    assert rep["scale_y"] == pytest.approx(1.0038, abs=0.0002) and rep["holdout_max_mm"] <= 0.02
    assert fit.e == pytest.approx(TRUE["e"], abs=0.02)


def test_the_boards_thickness_is_an_input_so_the_camera_is_measured_from_the_bed():
    obs = photos(paper=3.0)                                               # a board on 3 mm card
    right, _, _ = cs.solve_board(obs, guess(), board="large", paper_h=3.0)
    wrong, _, _ = cs.solve_board(obs, guess(), board="large", paper_h=0.1)
    assert right.e == pytest.approx(TRUE["e"], abs=0.02)
    assert wrong.e == pytest.approx(TRUE["e"] - 2.9, abs=0.05)             # the camera 2.9 mm too close to the bed


@pytest.mark.slow
def test_an_uneven_print_is_put_right_corner_by_corner():
    _, bxy = cs.board_corners(cs.BOARD_LARGE["squares"], cs.BOARD_LARGE["square"])
    rng = np.random.default_rng(11)
    # a print that wanders: a slow wave across the page plus a little per corner (0.16 mm rms seen)
    bumps = np.column_stack([0.2 * np.sin(bxy[:, 1] / 60.0), 0.15 * np.cos(bxy[:, 0] / 50.0)]) + rng.normal(0, 0.03, bxy.shape)
    obs = photos(bumps=bumps, noise=0.1)
    plain, _, plain_rep = cs.solve_board(obs, guess(), board="large", paper_h=PAPER)
    fit, pose, rep = cs.solve_board(obs, guess(), board="large", paper_h=PAPER, refine=True)
    assert plain_rep["corners"] is None
    assert rep["corners"]["refined"] >= 180 and 0.1 <= rep["corners"]["rms_mm"] <= 0.25
    assert rep["fit_rms_px"] < 0.5 * plain_rep["fit_rms_px"]
    assert rep["holdout_rms_mm"] < 0.5 * plain_rep["holdout_rms_mm"] and rep["holdout_rms_mm"] <= 0.07
    truth = cs.board_to_world(bxy, POSE) + bumps
    seen = cs.board_world(range(len(bxy)), pose, "large")
    placed = [int(i) for i in pose["refined"]]
    assert np.abs(seen[placed] - truth[placed]).max() <= 0.06              # each corner where it really is
    assert same_view(fit, pose) <= 0.06


# -- a board that does not lie flat -----------------------------------------------------------
def ripples(amplitude=0.5):
    """Thin paper as the ink leaves it: waves 80 mm long running across the page, a little askew,
    held down at the taped edges, resting on the bed at its troughs. Each corner's height."""
    _, bxy = cs.board_corners(cs.BOARD_LARGE["squares"], cs.BOARD_LARGE["square"])
    x, y = bxy[:, 0], -bxy[:, 1]
    wave = amplitude * np.sin(2 * np.pi * (y + 0.35 * x) / 80.0) * np.sin(np.pi * x / 260.0) * np.sin(np.pi * y / 340.0)
    return wave - wave.min()


def heights_of(pose, truth):
    """(the fitted heights, the true ones) of the corners the fit placed, each less its mean and
    its slope across the board: those look exactly like the camera's height and the bed's tilt."""
    _, bxy = cs.board_corners(cs.BOARD_LARGE["squares"], cs.BOARD_LARGE["square"])
    ids = sorted(int(i) for i in pose["heights"])
    plane = np.column_stack([np.ones(len(ids)), bxy[ids]])
    level = lambda h: h - plane.dot(np.linalg.lstsq(plane, h, rcond=None)[0])
    return level(np.array([pose["heights"][str(i)] for i in ids])), level(np.asarray(truth, float)[ids])


@pytest.mark.slow
def test_a_rippled_board_is_measured_corner_by_corner_in_height():
    wave = ripples(0.7)                                                    # up to 1.4 mm from trough to crest
    obs = photos(lift=wave, noise=0.2)
    flat, flat_pose, flat_rep = cs.solve_board(obs, guess(), board="large", paper_h=PAPER)
    fit, pose, rep = cs.solve_board(obs, guess(), board="large", paper_h=PAPER, refine=True)
    high, truth = heights_of(pose, wave)
    assert len(high) >= 180
    assert np.sqrt(((high - truth) ** 2).mean()) <= 0.06                   # each corner's height to 0.06 mm rms
    assert np.abs(high - truth).max() <= 0.15
    level = rep["flatness"]
    assert level["rms_mm"] == pytest.approx(truth.std(), abs=0.05) and level["rms_mm"] > 0.2
    assert level["peak_to_peak_mm"] == pytest.approx(np.ptp(wave), abs=0.15)
    # how far the sheet's plane stands off the bed: most of it (few corners are right in a trough)
    assert 0.6 * wave.mean() <= level["lift_mm"] <= wave.mean() + 0.05
    # the flat fit measures the camera from the sheet's plane, 0.6 mm above the bed the troughs rest on
    assert wave.mean() > 0.6 and flat.e == pytest.approx(TRUE["e"] - wave.mean(), abs=0.08)
    assert fit.e == pytest.approx(TRUE["e"], abs=0.25)
    assert level["sd_inner_mm"] <= level["sd_edge_mm"] <= 0.1              # the edge corners are seen from fewer sides
    assert (level["cols"], level["rows"]) == (12, 16) and np.shape(level["grid"]) == (16, 12)
    assert level["grid"][level["highest"]["row"]][level["highest"]["col"]] == pytest.approx(level["highest"]["mm"], abs=0.006)
    assert "does not lie flat" in " ".join(rep["warnings"]) and "heavier paper" in " ".join(rep["warnings"])
    assert flat_rep["flatness"] is None and "lie flat" not in " ".join(flat_rep["warnings"])
    # the flat fit cannot follow the waves; with the heights the photos fit and the held-out ones agree
    assert flat_rep["fit_rms_px"] > 0.6 and rep["fit_rms_px"] < 0.35       # 0.2 px of noise is 0.28 over both axes
    assert flat_rep["holdout_rms_mm"] > 0.13 and rep["holdout_rms_mm"] < 0.1
    assert rep["holdout_max_mm"] < flat_rep["holdout_max_mm"]
    assert rep["size_x_mm"] == pytest.approx(260.0 * 0.9993, abs=0.05) and rep["size_y_mm"] == pytest.approx(340.0 * 1.0038, abs=0.07)
    assert fit.aspect == pytest.approx(TRUE["aspect"], abs=0.0001) and fit.f == pytest.approx(TRUE["f"], abs=0.25)
    assert same_view(fit, pose) <= 0.2 and same_view(flat, flat_pose) >= 0.4      # mm over a whole photo from Z150


@pytest.mark.slow
def test_a_flat_board_gets_heights_near_zero_and_the_same_camera():
    obs = photos(noise=0.2)
    old, _, old_rep = cs.solve_board(obs, guess(), board="large", paper_h=PAPER, refine=True, heights=False)
    fit, pose, rep = cs.solve_board(obs, guess(), board="large", paper_h=PAPER, refine=True)
    assert old_rep["flatness"] is None and "heights" not in pose_of(old_rep)
    assert rep["flatness"]["rms_mm"] <= 0.05 and rep["flatness"]["peak_to_peak_mm"] <= 0.3
    assert "lie flat" not in " ".join(rep["warnings"])
    for name, close in (("f", 0.15), ("aspect", 0.0001), ("cx", 0.2), ("cy", 0.2), ("k1", 0.0005), ("k2", 0.001), ("e", 0.1)):
        assert getattr(fit, name) == pytest.approx(TRUE[name], abs=close), name
        assert getattr(fit, name) == pytest.approx(getattr(old, name), abs=close), name
    assert rep["size_y_mm"] == pytest.approx(old_rep["size_y_mm"], abs=0.03)
    assert rep["tilt_x_per_100"] == pytest.approx(-0.32, abs=0.03) and rep["tilt_y_per_100"] == pytest.approx(0.32, abs=0.03)
    assert rep["holdout_rms_mm"] <= 0.1 and same_view(fit, pose) <= 0.05


def pose_of(report):
    return report["board"]


@pytest.mark.slow
def test_a_lifted_or_sloping_sheet_is_the_cameras_height_and_the_beds_tilt_not_the_corners():
    wave = ripples(0.4)
    _, bxy = cs.board_corners(cs.BOARD_LARGE["squares"], cs.BOARD_LARGE["square"])
    world = cs.board_to_world(bxy, POSE)
    slope = (0.002, -0.001)                                                # the sheet's own, on top of the bed's
    lift = 0.6 + slope[0] * (world[:, 0] - world[:, 0].mean()) + slope[1] * (world[:, 1] - world[:, 1].mean())
    fit, pose, rep = cs.solve_board(photos(lift=lift), guess(), board="large", paper_h=PAPER, refine=True)
    assert rep["flatness"]["rms_mm"] <= 0.01 and rep["flatness"]["peak_to_peak_mm"] <= 0.05     # nothing left for the corners
    assert fit.e == pytest.approx(TRUE["e"] - 0.6, abs=0.02)               # 0.6 mm up is a camera 0.6 mm nearer
    assert rep["tilt_x_per_100"] == pytest.approx(-0.32 + 0.2, abs=0.02) and rep["tilt_y_per_100"] == pytest.approx(0.32 - 0.1, abs=0.02)
    # and the waves come out the same with the lift and the slope under them
    fit, pose, rep = cs.solve_board(photos(lift=lift + wave), guess(), board="large", paper_h=PAPER, refine=True)
    high, truth = heights_of(pose, wave)
    assert np.abs(high - truth).max() <= 0.12
    ids = sorted(int(i) for i in pose["heights"])
    raw = np.array([pose["heights"][str(i)] for i in ids])
    plane = np.column_stack([np.ones(len(ids)), (bxy[ids] - bxy[ids].mean(0)) / 100.0])
    assert np.abs(np.linalg.lstsq(plane, raw, rcond=None)[0][1:]).max() <= 1e-3      # no slope left in the corners
    assert np.percentile(raw, cs.HEIGHT_LOW) == pytest.approx(0.0, abs=1e-9)          # measured from the corners that rest on the bed
    assert fit.e == pytest.approx(TRUE["e"] - 0.6, abs=0.2)                # the waves hardly move the camera
    places = np.array([pose["refined"][str(i)] for i in ids]) - cs.board_to_world(bxy[ids], pose)
    assert np.abs(places).max() <= 0.03                                    # a true print: the corners stay put sideways


@pytest.mark.slow
def test_corner_heights_need_the_corners_seen_from_apart_and_can_be_left_out():
    near = [dict(x=TARGET[0] - 60.0 + dx, y=TARGET[1] + dy, z=z, holdout=(n % 5 == 4))
            for n, (z, dx, dy) in enumerate((z, dx, dy) for z in (330.0, 300.0) for dx in (-12.0, 0.0, 12.0) for dy in (-12.0, 0.0, 12.0))]
    obs = photos(poses=near, noise=0.1)
    assert cs.ruler(obs)["ok"]
    _, pose, rep = cs.solve_board(obs, guess(), board="large", paper_h=PAPER, refine=True)
    assert rep["flatness"] is None and "heights" not in pose and rep["corners"]["refined"] >= 150
    assert "heights were not fitted" in " ".join(rep["warnings"])
    _, pose, rep = cs.solve_board(photos(noise=0.1), guess(), board="large", paper_h=PAPER, refine=True, heights=False)
    assert rep["flatness"] is None and "heights" not in pose and "not fitted" not in " ".join(rep["warnings"])
    _, pose, rep = cs.solve_board(photos(noise=0.1), guess(), board="large", paper_h=PAPER, refine=True)
    assert rep["flatness"]["parallax"] >= 0.2 and len(pose["heights"]) == rep["corners"]["refined"]
    json.dumps(rep)


@pytest.mark.slow
def test_the_report_gives_every_height_and_warns_about_what_was_not_covered():
    obs = photos(noise=0.2)
    _, _, rep = cs.solve_board(obs, guess(), board="large", paper_h=PAPER)
    assert [row["z"] for row in rep["heights"]] == [80.0, 110.0, 150.0, 195.0, 240.0, 285.0, 330.0]
    for row in rep["heights"]:
        assert row["photos"] >= 6 and row["holdout_photos"] >= 1
        assert 0.1 <= row["rms_px"] <= 0.4 and row["rms_mm"] <= 0.15 and row["holdout_rms_mm"] <= 0.15
    assert rep["heights"][0]["rms_mm"] < rep["heights"][-1]["rms_mm"]      # the same pixels are more mm from high up
    said = " ".join(rep["warnings"])
    assert "0.38 % long along its y" in said and "along its x" not in said  # x is 0.07 % short: under 0.2 %
    assert "heights" not in said
    low = [o for o in obs if o["head"][2] <= 110.0]
    _, _, low_rep = cs.solve_board(low, guess(), board="large", paper_h=PAPER)
    said = " ".join(low_rep["warnings"])
    assert "middle (Z120 to Z220)" in said and "high (above Z220)" in said and "close" not in said
    steep = photos(tilt=(0.009, 0.0))
    _, _, steep_rep = cs.solve_board(steep, guess(), board="large", paper_h=PAPER)
    assert "is the board lying flat" in " ".join(steep_rep["warnings"])


@pytest.mark.slow
def test_the_report_and_the_model_survive_json():
    fit, pose, rep = cs.solve_board(photos(), guess(), board="large", paper_h=PAPER, refine=True)
    json.dumps(rep)
    assert fit.residuals["stage_a"]["mode"] == "ruler" and fit.residuals["stage_a"]["paper_h"] == PAPER
    assert cm.CameraModel.from_dict(json.loads(json.dumps(fit.to_dict()))).skew == fit.skew


# -- the bed's slope travels with the camera fitted against it --------------------------------
@pytest.mark.slow
def test_the_fit_leaves_its_slope_in_the_model_and_drops_one_it_did_not_fit():
    obs = photos()
    fit, pose, rep = cs.solve_board(obs, guess(), board="large", paper_h=PAPER)
    assert fit.bed_plane == pytest.approx(tuple(rep["bed"]["tilt"]) + tuple(rep["bed"]["at"]))
    assert rep["bed"]["at"] == pytest.approx(TARGET, abs=8.0)             # the board's middle, as first read
    across = fit.bed_surface()(np.array([60.0, 160.0]), np.array([175.0, 175.0]))
    assert across[1] - across[0] == pytest.approx(-0.32, abs=0.02)
    stale = guess()
    stale.bed_plane = (0.01, 0.01, 0.0, 0.0)                               # the camera in use had a slope
    old, _, _ = cs.solve_board(obs, stale, board="large", paper_h=PAPER, ruler_fit=False)
    assert old.bed_plane is None


OLD_MODEL = dict(width=1024, height=1280, f=820.37, aspect=0.93869, cx=523.96, cy=633.78, k1=-0.0244, k2=0.0322,
                 rvec=[-0.0106, 0.0054, 0.03], t=[-59.05, -1.39], e=-10.757, bed_ref=31.95, o_burn=[5.6, 5.7],
                 z_range=[60.0, 290.0], residuals=dict(stage_a=dict(photos=26)), created=1796023381.5,
                 surface_ref=None, skew=0.0)


def test_a_model_saved_before_the_bed_slope_existed_loads_unchanged():
    model = cm.CameraModel.from_dict(OLD_MODEL)
    assert model.bed_plane is None and model.bed_surface() is None
    again = model.to_dict()
    assert again.pop("bed_plane") is None and again.pop("frame") is None and again == OLD_MODEL
    head, px = (200.0, 150.0, 150.0), [[100.0, 200.0], [900.0, 1100.0]]
    fresh = cm.CameraModel(**dict((k, v) for k, v in OLD_MODEL.items() if v is not None))
    assert np.array_equal(model.to_plane(head, px, 0.1), fresh.to_plane(head, px, 0.1))


def test_the_bed_slope_is_kept_with_the_model_and_follows_the_tie_to_the_beam():
    model = cm.CameraModel.from_dict(dict(OLD_MODEL, bed_plane=[-0.0032, 0.0032, 224.0, 181.0]))
    surface = model.bed_surface()
    # zero at the board's middle, which the fit saw camera-centred: t puts it in the beam frame
    assert float(surface(224.0 - 59.05, 181.0 - 1.39)) == pytest.approx(0.0, abs=1e-12)
    assert float(surface(324.0 - 59.05, 181.0 - 1.39)) == pytest.approx(-0.32)
    assert list(surface(np.array([164.95, 164.95]), np.array([179.61, 279.61]))) == pytest.approx([0.0, 0.32])
    assert cm.CameraModel.from_dict(json.loads(json.dumps(model.to_dict()))).bed_plane == model.bed_plane
    same = cs.plane_surface((-0.0032, 0.0032), (224.0, 181.0), model.t)
    assert float(same(100.0, 50.0)) == pytest.approx(float(surface(100.0, 50.0)))


def test_a_point_on_a_sloping_bed_is_read_at_its_own_height():
    model = cm.CameraModel.from_dict(dict(OLD_MODEL, bed_plane=[-0.0032, 0.0032, 224.0, 181.0]))
    surface, o, head = model.bed_surface(), (5.6, 5.7), (224.0, 181.0, 330.0)
    spots = np.array([[40.0, 300.0], [165.0, 180.0], [290.0, 60.0]])       # B frame, across the slope
    px = model.project(head, np.column_stack([spots, 0.1 + surface(spots[:, 0], spots[:, 1])]))
    flat = mk.to_lightburn(model, head, px, 0.1, o) + o
    sloped = mk.to_lightburn(model, head, px, 0.1, o, surface=surface) + o
    assert np.abs(sloped - spots).max() < 1e-4
    assert np.abs(flat - spots).max() > 0.2                               # 0.8 mm of height, far off the axis


# -- the capture plan ---------------------------------------------------------------------------
class Offset(object):
    """The A350's camera, as far as aiming goes: it looks about 59 mm to the -X side of the beam."""

    def centre_offset(self, z, h, margin=0, d_bed=0.0):
        return -59.0 + 0.006 * z, -1.4 - 0.011 * z


def test_the_large_board_is_photographed_on_a_grid_at_every_height_and_never_low():
    poses = cp.calib_poses("board", (165.6, 180.7), Offset(), "large")       # LightBurn (160, 175) on the A350
    assert sorted(set(p["z"] for p in poses)) == [80.0, 110.0, 150.0, 195.0, 240.0, 285.0, 330.0]
    assert len(poses) == 7 * 9
    assert min(p["z"] for p in poses) >= cs.BOARD_LARGE["lowest_z"] == 80.0
    for z in (80.0, 110.0, 150.0, 195.0, 240.0, 285.0, 330.0):
        level = [p for p in poses if p["z"] == z]
        assert len(set((p["x"], p["y"]) for p in level)) == 9
        assert sum(1 for p in level if p["holdout"]) == 2                  # a corner and an edge of every level
        assert cs.ruler([dict(head=(p["x"], p["y"], p["z"])) for p in level if not p["holdout"]])["ok"]
    # inside the A350's soft limits (X -19..326, Y -10..347, Z 0..334), the 2 mm approach step included
    assert min(p["x"] for p in poses) - 2.0 >= -19.0 and max(p["x"] for p in poses) <= 326.0
    assert min(p["y"] for p in poses) - 2.0 >= -10.0 and max(p["y"] for p in poses) <= 347.0
    assert max(p["z"] for p in poses) <= 334.0
    assert max(abs(p["dx"]) for p in poses) == 60.0 and max(abs(p["dx"]) for p in poses if p["z"] == 80.0) == 25.0
    for p in poses:
        assert round(p["x"], 1) == p["x"] and round(p["y"], 1) == p["y"]
    with pytest.raises(ValueError, match="unknown board"):
        cp.calib_poses("board", (165.6, 180.7), Offset(), "huge")


def test_the_a4_boards_plan_is_what_it_was():
    assert cp.calib_poses("board", (160.0, 175.0), Offset()) == cp.calib_poses("board", (160.0, 175.0), Offset(), "a4")
    assert len(cp.calib_poses("board", (160.0, 175.0), Offset())) == 56


def test_cross_photos_can_be_lifted_but_never_lowered():
    crosses = [(65.6, 105.7), (205.6, 105.7)]
    low = cp.calib_poses("cross", crosses, Offset())
    high = cp.calib_poses("cross", crosses, Offset(), lift=30.0)
    assert sorted(set(p["z"] for p in low)) == [50.0, 60.0] and sorted(set(p["z"] for p in high)) == [80.0, 90.0]
    assert [(p["dx"], p["dy"], p["cross"]) for p in low] == [(p["dx"], p["dy"], p["cross"]) for p in high]
    with pytest.raises(ValueError, match="never"):
        cp.calib_poses("cross", crosses, Offset(), lift=-5.0)


def test_both_boards_are_known_by_name():
    assert cs.board_spec() is cs.BOARD and cs.board_spec("a4") is cs.BOARD and cs.board_spec("large") is cs.BOARD_LARGE
    ids, xy = cs.board_corners(cs.BOARD_LARGE["squares"], cs.BOARD_LARGE["square"])
    assert len(ids) == 12 * 16 and xy[1][0] - xy[0][0] == pytest.approx(20.0)
    with pytest.raises(CloseupError, match="unknown board"):
        cs.board_spec("poster")


# -- the board's thickness, checked against the camera in use ----------------------------------
@pytest.mark.slow
def test_a_board_thicker_than_stated_shows_as_its_true_thickness_against_the_camera_in_use():
    for thick in (0.1, 1.3, 3.0):
        fit, _, _ = cs.solve_board(photos(paper=thick), guess(), board="large", paper_h=0.1)
        seen = cs.apparent_thickness(fit, true_model(), 0.1)
        assert seen["apparent"] == pytest.approx(thick, abs=0.05) and seen["stated"] == 0.1
        assert seen["difference"] == pytest.approx(thick - 0.1, abs=0.05)
        assert (seen["warn"], seen["refuse"]) == (thick > 0.6, thick > 1.1)
    assert seen["text"] == "the board looks about 3.0 mm thick to the camera (going by the calibration in use), " \
                           "but you entered 0.1 mm"
    # foam board entered as it is, and paper entered as foam board
    fit, _, _ = cs.solve_board(photos(paper=3.0), guess(), board="large", paper_h=3.0)
    assert cs.apparent_thickness(fit, true_model(), 3.0)["warn"] is False
    fit, _, _ = cs.solve_board(photos(paper=0.1), guess(), board="large", paper_h=3.0)
    thin = cs.apparent_thickness(fit, true_model(), 3.0)
    assert thin["apparent"] == pytest.approx(0.1, abs=0.05) and thin["refuse"] and "0.1 mm thick" in thin["text"]


def test_the_thickness_check_has_its_limits_and_compares_like_with_like():
    new = true_model()
    assert cs.apparent_thickness(new, None, 0.1) is None                  # a first calibration
    assert cs.apparent_thickness(new, cm.CameraModel(width=640, height=480, **TRUE), 0.1) is None
    for off, warn, refuse in ((0.4, False, False), (-0.4, False, False), (0.7, True, False), (1.2, True, True)):
        seen = cs.apparent_thickness(new, cm.CameraModel(**dict(TRUE, e=TRUE["e"] + off)), 0.1)
        assert seen["apparent"] == pytest.approx(0.1 + off) and (seen["warn"], seen["refuse"]) == (warn, refuse)
        assert (seen["text"] is None) == (not warn) and seen["against"] == 0.0
    low = cs.apparent_thickness(new, cm.CameraModel(**dict(TRUE, e=TRUE["e"] - 0.8)), 0.1)
    assert low["apparent"] == pytest.approx(-0.7) and "0.8 mm further from the board" in low["text"]
    # the bed reference moved up 2 mm between the two calibrations: the camera is that much nearer it
    new.bed_ref = 15.6
    old = cm.CameraModel(bed_ref=13.6, residuals=dict(stage_a=dict(paper_h=0.2)), **dict(TRUE, e=TRUE["e"] + 2.0))
    seen = cs.apparent_thickness(new, old, 0.1)
    assert seen["apparent"] == pytest.approx(0.1) and seen["against"] == 0.2
    json.dumps(seen)


def test_a_model_saved_before_the_thickness_was_recorded_is_compared_as_it_is():
    old = cm.CameraModel.from_dict(OLD_MODEL)                              # stage_a has no paper_h
    seen = cs.apparent_thickness(cm.CameraModel.from_dict(dict(OLD_MODEL, e=-11.657)), old, 0.1)
    assert seen["against"] == 0.0 and seen["apparent"] == pytest.approx(1.0) and seen["warn"] and not seen["refuse"]


# -- a board of two sheets, laid side by side by hand --------------------------------------------
SHEET_A = dict(bx=30.0, by=336.5, psi=0.008, s=0.9993, ry=1.0038 / 0.9993, shear=-0.0008)


def sheet_b(gap=3.0, turn=0.7, along=0.0, s=1.0006, sy=1.0021, shear=0.0005):
    """Sheet B's pose: its top edge gap mm below sheet A's bottom edge, moved along it, turned (degrees),
    and printed to its own scale."""
    down = 200.0 * 1.0038 + gap
    c, sn = np.cos(SHEET_A["psi"]), np.sin(SHEET_A["psi"])
    return dict(bx=SHEET_A["bx"] + along * c + down * sn, by=SHEET_A["by"] + along * sn - down * c,
                psi=SHEET_A["psi"] + np.radians(turn), s=s, ry=sy / s, shear=shear)


def split_photos(b=None, noise=0.0, seed=4, lift=(0.0, 0.0), poses=None):
    """Sightings of the two sheets through the true camera, as the plugin stores them: each corner's
    number on its own sheet, and which sheet. lift: each sheet's height off the bed (mm, or per corner)."""
    rng = np.random.default_rng(seed)
    model = true_model()
    pts = []
    for spec, pose, up in zip(cs.BOARD_SPLIT["sheets"], (SHEET_A, b or sheet_b()), lift):
        world = cs.board_to_world(cs.board_corners(spec["squares"], spec["square"])[1], pose)
        pts.append(np.column_stack([world, PAPER + bed(world) + up]))
    obs = []
    for p in (cp.calib_poses("board", TARGET, guess(), "split") if poses is None else poses):
        head, ids, px, sheet = (p["x"], p["y"], p["z"]), [], [], []
        for k, at in enumerate(pts):
            uv = model.project(head, at)
            keep = (uv[:, 0] > 25) & (uv[:, 0] < 999) & (uv[:, 1] > 25) & (uv[:, 1] < 1255)
            ids += [int(i) for i in np.where(keep)[0]]
            px += (uv[keep] + rng.normal(0, noise, (int(keep.sum()), 2))).tolist()
            sheet += [k] * int(keep.sum())
        if len(ids) >= 6:
            obs.append(dict(head=head, ids=ids, px=px, sheet=sheet, holdout=p["holdout"]))
    return obs


def e_at_target(fit):
    """The camera's height constant where the truth's bed is zero: the fit measures e from its own
    bed plane, which is zero at the middle of the corners wherever the sheets lay."""
    return fit.e - float(fit.bed_surface()(*TARGET))


def close_to_truth(fit, loose=1.0):
    for name, close in (("f", 0.01), ("aspect", 1e-5), ("cx", 0.01), ("cy", 0.01), ("k1", 1e-5), ("k2", 1e-5), ("skew", 1e-5)):
        assert getattr(fit, name) == pytest.approx(TRUE[name], abs=close * loose), name
    assert e_at_target(fit) == pytest.approx(TRUE["e"], abs=0.005 * loose)


def test_two_sheets_laid_by_hand_are_each_measured_on_their_own():
    obs = split_photos()                                                   # 3 mm apart, 0.7 degrees askew
    alone = [o for o in obs if len(set(o["sheet"])) == 1]
    assert len(alone) == 12 and all(o["head"][2] <= 150.0 for o in alone)  # from close, some photos show one sheet
    fit, pose, rep = cs.solve_board(obs, guess(), board="split", paper_h=PAPER)
    assert rep["mode"] == "ruler" and rep["photos"] == sum(1 for o in obs if not o["holdout"])
    assert rep["points"] == sum(len(o["ids"]) for o in obs if not o["holdout"])
    close_to_truth(fit)
    assert rep["tilt_x_per_100"] == pytest.approx(-0.32, abs=0.005) and rep["tilt_y_per_100"] == pytest.approx(0.32, abs=0.005)
    a, b = rep["sheets"]
    assert (a["name"], b["name"]) == ("A", "B") and (a["corners"], b["corners"]) == (108, 60)
    assert 6 <= b["photos"] < a["photos"] == rep["photos"]                 # sheet A is in every photo, B in those that reach it
    # each sheet's printed size, for a ruler: they are not the same print
    assert (a["size_x_mm"], a["size_y_mm"]) == pytest.approx((260.0 * 0.9993, 200.0 * 1.0038), abs=0.01)
    assert (b["size_x_mm"], b["size_y_mm"]) == pytest.approx((260.0 * 1.0006, 120.0 * 1.0021), abs=0.01)
    assert (a["shear"], b["shear"]) == pytest.approx((-0.0008, 0.0005), abs=2e-5)
    assert (rep["size_x_mm"], rep["size_y_mm"]) == (a["size_x_mm"], a["size_y_mm"])       # the first sheet's
    # where sheet B was found from sheet A: told, not used
    assert b["offset_mm"] == pytest.approx([0.0, 200.0 * 1.0038 + 3.0], abs=0.01) and b["turn_deg"] == pytest.approx(0.7, abs=0.002)
    assert b["step_mm"] == pytest.approx(0.0, abs=0.005) and "offset_mm" not in a
    assert rep["holdout_photos"] >= 10 and rep["holdout_max_mm"] <= 0.02 and same_view(fit, pose) <= 0.02
    said = " ".join(rep["warnings"])
    assert "sheet A is printed 0.38 % long along its y" in said and "sheet B is printed 0.21 % long along its y" in said
    assert "not down" not in said and rep["flatness"] is None and a["flatness"] is None
    assert [row["z"] for row in rep["heights"]] == [80.0, 110.0, 150.0, 195.0, 240.0, 285.0, 330.0]
    assert all(row["photos"] >= 6 and row["holdout_photos"] >= 1 for row in rep["heights"])
    assert set(rep["sd"]) >= set(("f", "s", "ry", "s_b", "ry_b", "shear_b", "up_b", "tilt_x_b"))
    assert len(pose["sheets"]) == 2 and pose["bx"] == pose["sheets"][0]["bx"]
    seen = cs.board_world(range(168), pose, "split")                       # corners numbered through the sheets
    assert np.abs(seen[108:] - cs.board_to_world(cs.board_corners((13, 6), 20.0)[1], sheet_b())).max() <= 0.01
    assert cs.board_middle("split", pose) == pytest.approx(seen.mean(0))
    json.dumps(rep)


@pytest.mark.slow
def test_the_camera_does_not_change_with_where_the_second_sheet_lies():
    fits = []
    for gap, turn, along in ((3.0, 0.7, 0.0), (14.0, -1.6, 6.0), (0.5, 0.0, -4.0)):
        fit, pose, rep = cs.solve_board(split_photos(sheet_b(gap=gap, turn=turn, along=along)), guess(), board="split",
                                        paper_h=PAPER)
        close_to_truth(fit)
        b = rep["sheets"][1]
        assert b["offset_mm"] == pytest.approx([along, 200.0 * 1.0038 + gap], abs=0.01) and b["turn_deg"] == pytest.approx(turn, abs=0.002)
        fits.append([fit.f, fit.aspect * 1e3, fit.cx, fit.cy, fit.k1 * 1e3, fit.k2 * 1e3, e_at_target(fit),
                     rep["sheets"][0]["size_y_mm"], b["size_x_mm"], b["size_y_mm"]])
    assert np.abs(np.array(fits) - fits[0]).max() <= 0.01                  # nothing was measured from sheet to sheet


def test_a_photo_with_a_few_corners_of_one_sheet_gives_what_it_has_and_a_sheet_must_be_seen():
    obs = split_photos()
    both = [o for o in obs if len(set(o["sheet"])) == 2 and not o["holdout"]]
    for o in both[:6]:                                                     # all but two of sheet B's corners lost
        keep = [n for n, k in enumerate(o["sheet"]) if k == 0] + [n for n, k in enumerate(o["sheet"]) if k == 1][:2]
        o["ids"], o["px"], o["sheet"] = [o["ids"][n] for n in keep], [o["px"][n] for n in keep], [o["sheet"][n] for n in keep]
    fit, pose, rep = cs.solve_board(obs, guess(), board="split", paper_h=PAPER)
    assert rep["points"] == sum(len(o["ids"]) for o in obs if not o["holdout"])
    assert rep["sheets"][1]["photos"] == sum(1 for o in obs if 1 in o["sheet"] and not o["holdout"])
    close_to_truth(fit)
    few = [o for o in obs if 1 not in o["sheet"] or o["holdout"]] + [o for o in obs if 1 in o["sheet"] and not o["holdout"]][:5]
    with pytest.raises(CloseupError, match="only 5 calibration photos found sheet B"):
        cs.solve_board(few, guess(), board="split", paper_h=PAPER)
    with pytest.raises(CloseupError, match="found sheet B"):
        cs.solve_board([o for o in obs if 1 not in o["sheet"]], guess(), board="split", paper_h=PAPER)


@pytest.mark.slow
def test_a_sheet_that_is_not_down_is_reported_and_leaves_the_camera_alone():
    # card with something under it: sheet B 0.3 mm up. Its plane is its own, so the bed and the camera stay
    fit, pose, rep = cs.solve_board(split_photos(lift=(0.0, 0.3)), guess(), board="split", paper_h=PAPER)
    close_to_truth(fit)
    b = rep["sheets"][1]
    assert b["step_mm"] == pytest.approx(0.3, abs=0.005) and b["step_max_mm"] == pytest.approx(0.3, abs=0.005)
    assert rep["tilt_y_per_100"] == pytest.approx(0.32, abs=0.005) and rep["holdout_max_mm"] <= 0.02
    assert (b["size_x_mm"], b["size_y_mm"]) == pytest.approx((260.0 * 1.0006, 120.0 * 1.0021), abs=0.01)
    assert "sheet B is not down on the same bed as sheet A: it stands up to 0.30 mm above it" in " ".join(rep["warnings"])
    # sheet A up instead: the bed is under the lower sheet, and the camera is measured from there
    fit, pose, rep = cs.solve_board(split_photos(lift=(0.3, 0.0)), guess(), board="split", paper_h=PAPER)
    close_to_truth(fit)
    assert rep["sheets"][1]["step_mm"] == pytest.approx(-0.3, abs=0.005) and "0.30 mm below it" in " ".join(rep["warnings"])
    assert rep["holdout_max_mm"] <= 0.02
    # one edge of sheet B up: flat at its top edge, 0.5 mm up at its bottom
    edge = 0.5 * (np.arange(60) // 12) / 4.0
    fit, pose, rep = cs.solve_board(split_photos(lift=(0.0, edge)), guess(), board="split", paper_h=PAPER)
    close_to_truth(fit)
    b = rep["sheets"][1]
    assert b["step_mm"] == pytest.approx(0.25, abs=0.01) and b["step_max_mm"] == pytest.approx(0.5, abs=0.01)
    assert b["slope_per_100"][1] == pytest.approx(-0.5 / 0.8, abs=0.02) and abs(b["slope_per_100"][0]) <= 0.02
    assert "stands up to 0.50 mm above it" in " ".join(rep["warnings"]) and rep["holdout_max_mm"] <= 0.02


@pytest.mark.slow
def test_two_sheets_with_noisy_corners_and_one_of_them_up_still_give_the_camera():
    obs = split_photos(lift=(0.0, 0.3), noise=0.2)
    plain, _, plain_rep = cs.solve_board(obs, guess(), board="split", paper_h=PAPER)
    fit, pose, rep = cs.solve_board(obs, guess(), board="split", paper_h=PAPER, refine=True, heights=False)
    for model in (plain, fit):
        for name, close in (("f", 0.15), ("aspect", 0.0001), ("cx", 0.2), ("cy", 0.2), ("k1", 0.0005), ("k2", 0.001)):
            assert getattr(model, name) == pytest.approx(TRUE[name], abs=close), name
        assert e_at_target(model) == pytest.approx(TRUE["e"], abs=0.05)
    assert rep["corners"]["refined"] == 168 and rep["flatness"] is None
    for out in (plain_rep, rep):
        assert out["sheets"][1]["step_mm"] == pytest.approx(0.3, abs=0.06) and "not down" in " ".join(out["warnings"])
        assert out["sheets"][0]["size_y_mm"] == pytest.approx(200.0 * 1.0038, abs=0.05)
        assert out["sheets"][1]["size_y_mm"] == pytest.approx(120.0 * 1.0021, abs=0.06)
        assert out["holdout_rms_mm"] <= 0.1
    assert same_view(fit, pose) <= 0.06
    # with the corners' heights as well: each sheet's own flatness, and the low corners are sheet A's
    fit, pose, rep = cs.solve_board(obs, guess(), board="split", paper_h=PAPER, refine=True)
    a, b = rep["sheets"]
    assert np.shape(a["flatness"]["grid"]) == (9, 12) and np.shape(b["flatness"]["grid"]) == (5, 12)
    assert a["flatness"]["rms_mm"] <= 0.06 and b["flatness"]["rms_mm"] <= 0.08 and "lie flat" not in " ".join(rep["warnings"])
    assert b["flatness"]["lift_mm"] - a["flatness"]["lift_mm"] == pytest.approx(0.3, abs=0.08)
    assert rep["flatness"]["corners"] == 168 and "grid" not in rep["flatness"] and len(pose["heights"]) == 168
    assert e_at_target(fit) == pytest.approx(TRUE["e"], abs=0.15) and rep["holdout_rms_mm"] <= 0.1


@pytest.mark.slow
def test_a_single_board_solves_to_the_same_numbers_as_before_there_were_sheets():
    # f, aspect, cx, cy, k1, e, the board's size, the bed's slope, the fit: as the solver gave them before
    was = (821.1989130337491, 0.9370996042609185, 522.5534335039998, 631.8917010818785, -0.023029644808282203,
           -10.598196149257436, 259.82026227533845, 341.29011947748205, -0.3128138681703655, 0.28247353529719843,
           0.08693401014720512)
    high = (821.1817992313437, 0.9370969107731388, 522.5305273156697, 631.9064379016684, -0.022834619765896624,
            -10.78254986020937, 259.8254810029724, 341.29953682898923, -0.3216187742607359, 0.2799134852557482,
            0.09065553598665385)
    for obs, kw, old in ((photos(noise=0.2), {}, was), (photos(lift=ripples(0.7), noise=0.2), dict(refine=True), high)):
        fit, pose, rep = cs.solve_board(obs, guess(), board="large", paper_h=PAPER, **kw)
        now = (fit.f, fit.aspect, fit.cx, fit.cy, fit.k1, fit.e, rep["size_x_mm"], rep["size_y_mm"], rep["tilt_x_per_100"],
               rep["fit_rms_px"], rep["holdout_rms_mm"])
        assert now == pytest.approx(old, rel=1e-9, abs=1e-9)
        assert rep["sheets"] is None and "sheets" not in pose
    assert rep["flatness"]["rms_mm"] == pytest.approx(0.23762961406532326, abs=1e-9)
    assert pose["heights"]["100"] == pytest.approx(-0.08277862011210424, abs=1e-9)
    assert pose["refined"]["100"] == pytest.approx([131.51424037147024, 165.12317646295372], abs=1e-9)


def test_the_two_sheets_are_photographed_as_the_large_board_is():
    poses = cp.calib_poses("board", (165.6, 180.7), Offset(), "split")
    assert poses == cp.calib_poses("board", (165.6, 180.7), Offset(), "large")
    assert min(p["z"] for p in poses) >= cs.BOARD_SPLIT["lowest_z"] == 80.0
    obs = split_photos()
    for z in (80.0, 110.0, 150.0, 195.0, 240.0, 285.0, 330.0):
        level = [o for o in obs if o["head"][2] == z]
        assert len(level) == 9 and sum(1 for o in level if o["holdout"]) == 2
        assert cs.ruler([o for o in level if not o["holdout"]])["ok"]
        assert all(any(k in o["sheet"] for o in level if not o["holdout"]) for k in (0, 1))     # both sheets, every height
    assert all(set(o["sheet"]) == set((0, 1)) for o in obs if o["head"][2] >= 195.0)
    # the middle of the pair is on sheet A, so from close sheet B is in fewer photos: 3 of 9 at Z80, 6 at Z110 and Z150
    assert [sum(1 for o in obs if o["head"][2] == z and 1 in o["sheet"]) for z in (80.0, 110.0, 150.0)] == [3, 6, 6]


def test_the_board_of_two_sheets_is_known_by_name_and_numbers_its_corners_through():
    board = cs.board_spec("split")
    assert board is cs.BOARD_SPLIT and [s["squares"] for s in cs.sheets_of(board)] == [(13, 10), (13, 6)]
    assert [s["first_id"] for s in cs.sheets_of(board)] == [0, 120] and cs.sheets_of(cs.BOARD_LARGE) == [cs.BOARD_LARGE]
    assert sum(s["page"][1] for s in board["sheets"]) == pytest.approx(360.0) and board["sheets"][0]["page"] == (279.4, 215.9)
    old = [dict(head=(0.0, 0.0, 100.0), ids=[0, 5], px=[[1.0, 2.0], [3.0, 4.0]])]
    assert cs._through(old, cs.BOARD_LARGE) is old                           # a session of one board: as it is
    two = cs._through([dict(old[0], ids=[0, 5, 0, 59], sheet=[0, 0, 1, 1])], board)
    assert two[0]["ids"] == [0, 5, 108, 167]
