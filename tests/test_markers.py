"""Printed ArUco markers: found in rendered photos where they were drawn, and in recorded ones."""
import json
import os

import pytest

np = pytest.importorskip("numpy")          # skipped, not a collection error, where numpy is not installed

from lhp_pkg import camera_model as cm
from lhp_pkg import compositor as co
from lhp_pkg import cvio
from lhp_pkg import markers as mk
from lhp_pkg.closeup_libs import CloseupError

O = (5.6, 5.7)
LIMITS = ((-19.0, -10.0), (326.0, 347.0))
RECT = (40.0, 40.0, 280.0, 320.0)         # the white sheet, LightBurn mm
DPM = 15.0
# id: (left, top, side mm, quarter turns anticlockwise) of each marker as it lies on the sheet
SHEET = {7: (60.0, 300.0, 16.0, 0), 23: (150.0, 190.0, 16.0, 0), 101: (240.0, 300.0, 16.0, 1),
         200: (60.0, 80.0, 24.0, 2), 249: (250.0, 80.0, 16.0, 3)}
DATA = os.path.join(os.path.dirname(__file__), "data", "markers")


def model():
    """The owner's camera, near enough: the camera 59 mm to the -X side of the beam."""
    return cm.CameraModel(f=820.3, aspect=0.937, cx=521.7, cy=631.8, k1=-0.018, k2=0.024,
                          rvec=(-0.013, 0.008, 0.033), t=(-59.08, -1.34), e=-10.7, skew=0.003)


def truth(i):
    """The four corners in LightBurn mm, in the marker's own order."""
    left, top, s, turns = SHEET[i]
    square = np.array([[left, top], [left + s, top], [left + s, top - s], [left, top - s]])
    return np.roll(square, turns, axis=0)


@pytest.fixture(scope="module")
def sheet():
    import cv2
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
    w, h = int((RECT[2] - RECT[0]) * DPM), int((RECT[3] - RECT[1]) * DPM)
    img = np.full((h, w), 255, np.uint8)
    for i, (left, top, s, turns) in SHEET.items():
        n = int(round(s * DPM))
        c, r = int(round((left - RECT[0]) * DPM)), int(round((RECT[3] - top) * DPM))
        img[r:r + n, c:c + n] = np.rot90(cv2.aruco.generateImageMarker(dictionary, i, n), turns)
    return img, dict(x0=RECT[0], y1=RECT[3], dpm=DPM)


@pytest.fixture(scope="module")
def shoot(sheet):
    """shoot(head, h=0) -> a grey photo of the sheet lying h above the bed, through a JPEG."""
    taken = {}

    def photo(head, h=0.0):
        key = tuple(head) + (h,)
        if key not in taken:
            img = co.render_photo(sheet[0], sheet[1], model(), head, O, h)
            taken[key] = cvio.decode(cvio.encode(img, 95))[:, :, 0]
        return taken[key]
    return photo


def centred(i, z):
    pose = mk.close_poses([dict(id=i, corners_lb=truth(i))], model(), LIMITS, z, O)[0]
    return (pose["x"], pose["y"], pose["z"])


def one(found, i):
    return [m for m in found if m["id"] == i][0]


def square(i, centre, size=16.0, angle=0.0):
    """A marker dict as seen: a true square of side size about centre, turned angle degrees."""
    a = np.radians(angle)
    rot = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    half = size / 2.0 * np.array([[-1, 1], [1, 1], [1, -1], [-1, -1]])
    return dict(id=i, corners_lb=half.dot(rot.T) + centre, cut=False, off_px=5.0, off_mm=1.0)


# -- detection and conversion --------------------------------------------------------------
@pytest.mark.parametrize("z", [150.0, 110.0])
@pytest.mark.parametrize("i", sorted(SHEET))
def test_a_centred_marker_is_found_where_it_was_printed(shoot, i, z):
    head = centred(i, z)
    m = one(mk.observe(model(), head, shoot(head), 0.0, O), i)
    assert np.abs(m["corners_lb"] - truth(i)).max() < 0.02
    assert m["off_px"] < 1.0 and m["off_mm"] < 0.15 and not m["cut"]
    assert m["corners_px"].shape == (4, 2) and m["head"] == head


def test_the_corners_keep_the_markers_own_order_however_it_lies(shoot):
    # 101 lies a quarter turn anticlockwise: its own top-left corner is at the bottom-left
    head = centred(101, 150.0)
    m = one(mk.observe(model(), head, shoot(head), 0.0, O), 101)
    left, top, s, _ = SHEET[101]
    assert np.allclose(m["corners_lb"][0], (left, top - s), atol=0.05)
    assert np.allclose(m["corners_lb"][1], (left, top), atol=0.05)


@pytest.mark.parametrize("z, shift", [(150.0, (60.0, 80.0)), (150.0, (-70.0, -85.0)), (110.0, (45.0, -60.0))])
def test_a_marker_far_off_centre_is_still_found_where_it_was_printed(shoot, z, shift):
    # with the true camera model; on the real machine the model's own error off-centre
    # (0.1 to 0.5 mm near the photo's edge) is far larger than this
    x, y, _ = centred(23, z)
    head = (x + shift[0], y + shift[1], z)
    m = one(mk.observe(model(), head, shoot(head), 0.0, O), 23)
    assert m["off_mm"] == pytest.approx(np.hypot(*shift), abs=0.2)
    assert m["off_px"] > 350 and not m["cut"]
    assert np.abs(m["corners_lb"] - truth(23)).max() < 0.04


def test_a_wrong_paper_height_moves_an_off_centre_marker_by_the_parallax(shoot):
    m, z, dh = model(), 150.0, 1.0
    x, y, _ = centred(23, z)
    head = (x + 40.0, y, z)                              # the marker 40 mm left of the photo's centre
    right = one(mk.observe(m, head, shoot(head), 0.0, O), 23)["corners_lb"]
    wrong = one(mk.observe(m, head, shoot(head), dh, O), 23)["corners_lb"]
    camera = m.centre(head)
    predicted = -(right + O - camera[:2]) * dh / camera[2]
    assert np.abs(wrong - right - predicted).max() < 0.002
    assert predicted[:, 0].mean() == pytest.approx(40.0 * dh / (z + m.e), abs=0.02)      # 0.29 mm
    # and under the camera it hardly matters (the principal ray leans about a degree: 0.02 mm)
    head = centred(23, z)
    moved = (one(mk.observe(m, head, shoot(head), dh, O), 23)["corners_lb"] - truth(23))
    assert np.abs(moved.mean(0)).max() < 0.03


def test_a_marker_at_the_photos_edge_is_marked_cut(shoot):
    m = model()
    x, y, z = centred(23, 150.0)
    # put the marker's left side 4 px inside the photo's left edge
    px_mm = m.f / (z + m.e)
    head = (x + (m.cx - 4.0) / px_mm - 8.0, y, z)
    found = one(mk.observe(m, head, shoot(head), 0.0, O), 23)
    assert found["corners_px"][:, 0].min() < mk.EDGE_MARGIN and found["cut"]
    report = mk.check([found], 16.0)
    assert not report["ok"] and any("marker 23 is cut" in r for r in report["refusals"])


def test_the_photo_must_be_the_size_the_camera_model_is_for():
    with pytest.raises(CloseupError, match="640 x 480"):
        mk.observe(model(), (100.0, 100.0, 150.0), np.zeros((480, 640), np.uint8), 0.0, O)


def test_to_lightburn_is_the_beam_frame_less_the_beam_offset():
    m, head = model(), (150.0, 160.0, 150.0)
    px = np.array([[100.0, 200.0], [900.0, 1100.0]])
    assert np.allclose(mk.to_lightburn(m, head, px, 0.3, O, d_bed=0.2), m.to_plane(head, px, 0.3, 0.2) - O)
    back = m.project(head, np.column_stack([mk.to_lightburn(m, head, px, 0.3, O) + O, [0.3, 0.3]]))
    assert np.allclose(back, px, atol=1e-6)


# -- where to photograph from --------------------------------------------------------------
def test_a_close_pose_puts_the_cameras_centre_on_the_marker():
    m = model()
    pose = mk.close_poses([dict(id=23, corners_lb=truth(23))], m, LIMITS, 150.0, O)[0]
    centre = np.append(truth(23).mean(0) + O, 0.0)
    px = m.project((pose["x"], pose["y"], pose["z"]), [centre])[0]
    assert np.hypot(*(px - [m.cx, m.cy])) < 0.6                  # the head goes to 0.1 mm
    assert pose["id"] == 23 and not pose["clamped"] and pose["off_mm"] < 0.08 and pose["in_view"]
    assert pose["x"] == round(pose["x"], 1) and pose["y"] == round(pose["y"], 1)


def test_a_marker_the_camera_cannot_centre_is_taken_from_the_limit_and_flagged(shoot):
    # the camera looks down 60 mm to the -X side of the beam: with the head's travel ending at
    # X 300, a marker at LightBurn X 258 would need head X 323.8
    m = model()
    limits = ((-19.0, -10.0), (300.0, 347.0))
    free = mk.close_poses([dict(id=249, corners_lb=truth(249))], m, LIMITS, 150.0, O)[0]
    pose = mk.close_poses([dict(id=249, corners_lb=truth(249))], m, limits, 150.0, O)[0]
    assert not free["clamped"] and free["x"] == 323.8
    assert pose["clamped"] and pose["x"] == 300.0 and pose["y"] == free["y"] and pose["in_view"]
    assert pose["off_mm"] == pytest.approx(free["x"] - 300.0, abs=0.1)
    head = (pose["x"], pose["y"], pose["z"])
    found = one(mk.observe(m, head, shoot(head), 0.0, O), 249)
    assert found["off_mm"] == pytest.approx(pose["off_mm"], abs=0.2)
    assert np.abs(found["corners_lb"] - truth(249)).max() < 0.1
    report = mk.check([found], 16.0)
    assert report["ok"] and report["flags"] == ["marker 249 was seen 24 mm off the photo's centre"]


def test_a_clamped_pose_stays_inside_limits_that_are_not_on_the_tenth():
    pose = mk.close_poses([square(1, (300.0, 400.0))], model(), ((0.0, 0.0), (325.96, 346.93)), 150.0, O)[0]
    assert (pose["x"], pose["y"]) == (325.9, 346.9) and pose["clamped"]


def test_a_marker_too_far_to_see_from_the_limit_is_said_to_be_out_of_view():
    pose = mk.close_poses([square(1, (310.0, 100.0))], model(), ((-19.0, -10.0), (200.0, 347.0)), 150.0, O)[0]
    assert pose["clamped"] and not pose["in_view"] and pose["off_mm"] > 150


# -- one sighting per marker ---------------------------------------------------------------
def test_the_sighting_nearest_the_photos_centre_is_kept(shoot):
    m = model()
    x, y, z = centred(23, 150.0)
    seen = []
    for head in ((x + 50.0, y - 30.0, z), (x, y, z), (x - 20.0, y + 60.0, z)):
        seen += mk.observe(m, head, shoot(head), 0.0, O)
    kept = mk.best(seen)
    assert len([s for s in seen if s["id"] == 23]) == 3
    assert [k["id"] for k in kept] == sorted(set(s["id"] for s in seen))
    assert one(kept, 23)["head"] == (x, y, z) and one(kept, 23)["off_px"] < 1.0


def test_a_whole_sighting_is_kept_before_a_nearer_one_cut_by_the_edge():
    near, far = square(4, (50.0, 50.0)), square(4, (50.0, 50.0))
    near.update(off_px=100.0, cut=True)
    far.update(off_px=400.0)
    assert mk.best([near, far]) == [far]


# -- the checks ----------------------------------------------------------------------------
def design():
    """A layout in design mm, y down, and the same markers as a camera would see them on the
    bed: turned 3 degrees and shifted, y up."""
    layout = {5: (20.0, 20.0), 6: (190.0, 20.0), 9: (190.0, 250.0), 12: (20.0, 250.0)}
    corners = dict((i, np.array([[-8.0, -8.0], [8.0, -8.0], [8.0, 8.0], [-8.0, 8.0]]) + c) for i, c in layout.items())
    a = np.radians(3.0)
    A = np.array([[np.cos(a), np.sin(a)], [np.sin(a), -np.cos(a)]])          # a turn, and y flipped
    seen = [dict(id=i, corners_lb=c.dot(A.T) + (40.0, 300.0), cut=False, off_px=3.0, off_mm=0.5)
            for i, c in corners.items()]
    return corners, seen


def test_a_true_size_sheet_passes_and_reports_its_fit(shoot):
    m, seen = model(), []
    for i in SHEET:
        head = centred(i, 150.0)
        seen.append(one(mk.observe(m, head, shoot(head), 0.0, O), i))
    a = np.radians(-5.0)                                         # the design: the sheet before it was
    turn = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])   # turned 5 degrees and shifted
    layout = dict((i, (truth(i) - (7.0, -3.0)).dot(turn.T)) for i in SHEET)
    report = mk.check(seen, {7: 16.0, 23: 16.0, 101: 16.0, 200: 24.0, 249: 16.0}, layout)
    assert report["ok"] and report["refusals"] == [] and report["flags"] == [] and report["unknown"] == []
    assert [row["id"] for row in report["markers"]] == sorted(SHEET)
    for row in report["markers"]:
        assert np.allclose(row["sides"], row["size"], atol=0.06)
        assert np.allclose(row["diagonals"], row["size"] * np.sqrt(2), atol=0.08)
        assert abs(row["side_error"]) < 0.005
    fit = report["fit"]
    assert fit["model"] == "affine" and fit["used"] == sorted(SHEET)
    assert fit["rms"] < 0.05 and fit["max"] < 0.08
    assert fit["scale_x"] == pytest.approx(1.0, abs=3e-4) and fit["scale_y"] == pytest.approx(1.0, abs=3e-4)
    assert np.allclose(fit["t"], (7.0, -3.0), atol=0.05) and fit["rotation_deg"] == pytest.approx(5.0, abs=0.02)
    json.dumps(report)                                           # plain numbers: it goes out as JSON


def test_a_sheet_turned_on_the_bed_fits_its_layout_exactly():
    layout, seen = design()
    report = mk.check(seen, 16.0, layout)
    fit = report["fit"]
    # the layout is drawn y down, LightBurn is y up: the fit says so with a negative scale_y
    assert report["ok"] and fit["rms"] < 1e-9 and fit["rotation_deg"] == pytest.approx(3.0)
    assert fit["scale_x"] == pytest.approx(1.0) and fit["scale_y"] == pytest.approx(-1.0)
    assert np.allclose(fit["t"], (40.0, 300.0))
    for i in layout:                                             # the same layout drawn y up
        layout[i] = layout[i] * (1.0, -1.0)
    fit = mk.check(seen, 16.0, layout)["fit"]
    assert fit["rms"] < 1e-9 and fit["scale_y"] == pytest.approx(1.0) and fit["rotation_deg"] == pytest.approx(3.0)


def test_a_marker_three_percent_too_big_is_refused():
    seen = [square(5, (50.0, 60.0)), square(6, (150.0, 60.0), size=16.48, angle=20.0)]
    report = mk.check(seen, 16.0)
    assert not report["ok"]
    assert report["refusals"] == ["marker 6: a side is 16.48 mm, +3.0 % from the nominal 16.00 mm (limit 2 %)"]
    assert mk.check(seen, {5: 16.0, 6: 16.48})["ok"]
    assert mk.check(seen, 16.0, limits=dict(side=0.05))["ok"]


def test_a_marker_seen_as_a_rhombus_is_refused_by_its_diagonals():
    m = square(5, (50.0, 60.0))
    m["corners_lb"] = m["corners_lb"] + np.outer(m["corners_lb"][:, 1] - 60.0, (0.06, 0.0))     # sheared
    report = mk.check([m], 16.0)
    assert len(report["refusals"]) == 1 and "diagonal" in report["refusals"][0]


def test_too_few_markers_for_the_fit_is_refused():
    layout, seen = design()
    report = mk.check(seen[:2], 16.0, layout)
    assert report["refusals"] == ["2 of the layout's 4 markers found: the affine fit needs 3"]
    assert report["fit"] is None
    two = mk.check(seen[:2], 16.0, layout, fit="similarity")
    assert two["ok"] and two["fit"]["model"] == "similarity" and two["fit"]["rms"] < 1e-9
    assert two["fit"]["scale_x"] == pytest.approx(1.0) and two["fit"]["scale_y"] == pytest.approx(-1.0)
    assert mk.check(seen[:1], 16.0, layout, fit="similarity")["refusals"] == [
        "1 of the layout's 4 markers found: the similarity fit needs 2"]


def test_no_marker_at_all_is_refused():
    assert mk.check([], 16.0)["refusals"] == ["no marker was found"]


def test_a_marker_out_of_place_is_refused_by_the_fit():
    layout, seen = design()
    seen[2]["corners_lb"] = seen[2]["corners_lb"] + (1.5, 0.0)
    report = mk.check(seen, 16.0, layout)
    assert not report["ok"] and len(report["refusals"]) == 1
    assert "mm rms" in report["refusals"][0] and report["fit"]["rms"] > 0.3
    assert mk.check(seen, 16.0, layout, limits=dict(rms=1.0))["ok"]


def test_a_print_stretched_three_percent_is_refused():
    layout, seen = design()
    for m in seen:
        m["corners_lb"] = m["corners_lb"] * (1.03, 1.0)
    report = mk.check(seen, 16.0, layout)
    assert any("scale" in r and "2 %" in r for r in report["refusals"])
    assert max(report["fit"]["scale_x"], abs(report["fit"]["scale_y"])) == pytest.approx(1.03, abs=0.002)
    assert report["fit"]["rms"] < 0.05                           # an affine fit takes the stretch up


def test_markers_the_layout_does_not_name_are_listed_and_left_out():
    layout, seen = design()
    report = mk.check(seen + [square(77, (150.0, 150.0))], 16.0, layout)
    assert report["ok"] and report["unknown"] == [77] and report["fit"]["used"] == [5, 6, 9, 12]


def test_bad_input_is_an_error_not_a_report():
    _, seen = design()
    with pytest.raises(CloseupError, match="twice"):
        mk.check(seen + seen[:1], 16.0)
    with pytest.raises(CloseupError, match="no printed size is given for marker 6"):
        mk.check(seen, {5: 16.0})
    with pytest.raises(CloseupError, match="unknown fit"):
        mk.check(seen, 16.0, fit="projective")
    with pytest.raises(CloseupError, match="four corners"):
        mk.check([dict(id=1, corners_lb=[[0, 0], [1, 0], [1, 1]])], 16.0)


def test_the_netcut_file_is_ids_and_corners_in_lightburn_millimetres():
    _, seen = design()
    out = json.loads(json.dumps(mk.netcut_json(seen)))
    assert list(out) == ["markers"] and [m["id"] for m in out["markers"]] == [5, 6, 9, 12]
    for m, s in zip(out["markers"], seen):
        assert sorted(m) == ["corners", "id"] and isinstance(m["id"], int)
        assert np.shape(m["corners"]) == (4, 2) and np.allclose(m["corners"], s["corners_lb"], atol=1e-4)


# -- recorded photos: printed sheets on the owner's bed --------------------------------------
def _recorded(name):
    folder = os.path.join(DATA, name)
    with open(os.path.join(folder, "sheet.json")) as handle:
        sheet = json.load(handle)
    with open(os.path.join(folder, "poses.json")) as handle:
        poses = json.load(handle)
    m = cm.CameraModel.from_dict(sheet["model"])
    seen = []
    for pose in poses:
        with open(os.path.join(folder, pose["file"]), "rb") as handle:
            photo = cvio.decode(handle.read())
        seen += mk.observe(m, (pose["x"], pose["y"], pose["z"]), photo, sheet["paper_h"], sheet["o"],
                           dictionary=sheet["dictionary"])
    sheet["layout"] = dict((int(i), c) for i, c in sheet["layout"].items())
    return sheet, mk.best(seen)


@pytest.fixture(scope="module")
def tetra():
    """2026-12-01: a sheet whose print was 0.6 % short along its length (scale 0.9988, 0.9938)."""
    return _recorded("tetra")


@pytest.fixture(scope="module")
def snub():
    """2026-12-03: a sheet printed at true size, its markers measured 16.00 mm."""
    return _recorded("snub")


def test_the_tetra_sheets_markers_are_found_where_the_offline_run_found_them(tetra):
    sheet, seen = tetra
    assert [m["id"] for m in seen] == [0, 1, 2, 3]
    for m in seen:
        # the offline run refined each corner on its own (cornerSubPix), which put every corner
        # inside the marker: measured here, each corner is 0.04 to 0.16 mm further out along its
        # diagonal (mean 0.10), and the centres agree within 0.07 mm
        offline = np.array(sheet["offline"][str(m["id"])])
        assert np.abs(m["corners_lb"].mean(0) - offline.mean(0)).max() < 0.1
        outward = ((m["corners_lb"] - offline) * (offline - offline.mean(0))).sum(1) / (8.0 * np.sqrt(2.0))
        assert 0.02 < outward.min() and outward.max() < 0.2 and 0.06 < outward.mean() < 0.14
        assert np.abs(m["corners_lb"] - offline).max() < 0.3
        assert not m["cut"] and m["off_mm"] < 11.0


def test_the_tetra_sheet_fits_its_layout(tetra):
    sheet, seen = tetra
    report = mk.check(seen, sheet["size"], sheet["layout"])
    assert report["ok"] and report["flags"] == ["marker 3 was seen 11 mm off the photo's centre"]
    for row in report["markers"]:                 # measured: 15.79 to 16.14, each marker's mean 15.83 to 16.03
        assert np.abs(np.array(row["sides"]) / 16.0 - 1.0).max() < 0.015
        assert abs(np.mean(row["sides"]) / 16.0 - 1.0) < 0.012
    fit = report["fit"]                           # measured: rms 0.108, max 0.200
    assert fit["used"] == [0, 1, 2, 3] and fit["rms"] <= 0.14 and fit["max"] <= 0.26
    assert abs(fit["scale_x"] - 0.9988) < 0.001 and abs(fit["scale_y"] - 0.9938) < 0.001
    assert fit["rotation_deg"] == pytest.approx(-178.93, abs=0.05)
    assert len(mk.netcut_json(seen)["markers"]) == 4


def test_the_true_size_sheet_reads_true_size_and_passes_the_default_limits(snub):
    sheet, seen = snub
    assert [m["id"] for m in seen] == [0, 1, 2, 3]
    report = mk.check(seen, sheet["size"], sheet["layout"])
    # marker 1 was taken with the head at its X limit: flagged, not refused
    assert report["ok"] and report["refusals"] == []
    assert report["flags"] == ["marker 1 was seen 20 mm off the photo's centre"]
    assert [round(m["off_mm"]) for m in seen] == [0, 20, 0, 0]
    sides = np.array([row["sides"] for row in report["markers"]])     # measured: 15.88 to 16.09, mean 15.97
    assert np.abs(sides / 16.0 - 1.0).max() < 0.01 and abs(sides.mean() / 16.0 - 1.0) < 0.004
    fit = report["fit"]                           # measured: rms 0.059, max 0.105, scales 0.9997, 1.0002
    assert fit["rms"] <= 0.09 and fit["max"] <= 0.15
    assert abs(fit["scale_x"] - 1.0) < 0.003 and abs(fit["scale_y"] - 1.0) < 0.003
