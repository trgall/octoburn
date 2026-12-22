"""Burned calibration markers through the camera and the plugin: read in photos of a pale or
striped burn, chosen by the camera-to-laser step before crosses, and tied to the beam."""
import json
import os

import pytest

np = pytest.importorskip("numpy")          # skipped, not a collection error, where numpy is not installed

from lhp_pkg import burnmarkers as bm
from lhp_pkg import burns, calib_solve as cs, compositor as co, cvio
from lhp_pkg import markers as mk
from test_burnmarkers import BOX, fill, four, record
from test_burns import fake_closeup, plugin_with_bridge, settle
from test_closeup_plugin import O, SceneScreen, ready, true_model, wait
from test_crosses import cross_lines, overview, poses_of, stub_photos
from test_grbl_bridge import feed
from test_plugin import module  # noqa: F401  (module is a fixture)

LIMITS = ((-19.0, -10.0), (326.0, 347.0))
PLACES = [(60.0, 100.0), (130.0, 100.0), (60.0, 170.0), (130.0, 170.0)]


def scene(lines, material=235, burn=140, beam=0.15, noise=3.0, dpm=40.0, box=(30.0, 70.0, 180.0, 220.0)):
    """The work after a burn, as a raster in LightBurn mm: every burned line a stroke one beam
    wide and `burn` grey on `material`, the edges soft, the sensor's noise on top."""
    import cv2
    x0, y0, x1, y1 = box
    mask = np.zeros((int((y1 - y0) * dpm), int((x1 - x0) * dpm)), np.uint8)
    for a, b, c, d in lines:
        cv2.line(mask, (int(round((a - x0) * dpm)), int(round((y1 - b) * dpm))),
                 (int(round((c - x0) * dpm)), int(round((y1 - d) * dpm))), 255, max(1, int(round(beam * dpm))))
    share = cv2.GaussianBlur(mask.astype(float) / 255.0, (0, 0), 0.05 * dpm)
    img = material * (1.0 - share) + burn * share + np.random.RandomState(1).normal(0.0, noise, mask.shape)
    return np.clip(img, 0, 255).astype(np.uint8), dict(x0=x0, y1=y1, dpm=dpm)


def gcode(lines, extra=()):
    """The fill as LightBurn sends it: a travel to each line's start, then the line."""
    out = ["(lhp head=10W mode=flat)", "G90", "M4 S0"]
    for x0, y0, x1, y1 in lines:
        out += ["G0 X%.3fY%.3f" % (x0, y0), "G1 X%.3fY%.3fS50F3000" % (x1, y1)]
    return [line.encode() for line in out + list(extra) + ["G0 X0Y0S0", "M5", "M2"]]


# -- a burn is brown on the material, not black on white ---------------------------------------------

@pytest.mark.parametrize("name,material,burn,interval,z", [
    ("brown on white paper", 235, 140, 0.1, 50.0),
    ("a pale burn on white paper, its lines showing", 235, 190, 0.3, 50.0),
    ("a dark burn on mid-brown card", 115, 64, 0.1, 50.0),             # reflectance about 0.25 on 0.45
    ("a dark burn on mid-brown card, its lines showing", 115, 64, 0.3, 50.0),
    ("a pale burn on mid-brown card", 115, 90, 0.1, 60.0),
])
def test_a_burned_marker_is_read_in_a_blurred_low_contrast_photo(name, material, burn, interval, z):
    import cv2
    lines = fill(four(), interval=interval)
    raster, geom = scene(lines, material, burn)
    burned = bm.find(lines)["markers"][0]
    model = true_model()
    pose = mk.close_poses([dict(id=burned["id"], corners_lb=np.array(burned["corners"]))], model, LIMITS, z, O)[0]
    head = (pose["x"] + 15.0, pose["y"], pose["z"])            # as the calibration's off-centre photos
    photo = cv2.GaussianBlur(co.render_photo(raster, geom, model, head, O, 0.0, background=40), (0, 0), 2.0)
    photo = cvio.decode(cvio.encode(photo, 90))
    px_mm = model.f / (z + model.e)
    ids, px = cvio.detect_aruco(photo, smooth=cvio.FAINT_MM * px_mm)
    assert burned["id"] in ids, name
    seen = mk.to_lightburn(model, head, px[ids.index(burned["id"])], 0.0, O)
    # the burned edge lies half a beam (0.075 mm) outside the stroke's end, on every side alike:
    # each corner is that far out, the centre is not moved, the side reads a beam's width large
    assert np.abs(seen - np.array(burned["corners"])).max() <= 0.2
    assert np.abs(seen.mean(0) - [burned["x"], burned["y"]]).max() <= 0.05
    side = np.linalg.norm(seen - np.roll(seen, -1, axis=0), axis=1).mean()
    assert 0.0 <= side - burned["side"] <= 0.25


def test_the_plain_search_misses_a_pale_burn_that_the_second_look_reads():
    import cv2
    lines = fill(four(), interval=0.1)
    raster, geom = scene(lines, 115, 100)                      # 15 grey levels of 255 darker than the card
    model, burned = true_model(), bm.find(lines)["markers"][0]
    pose = mk.close_poses([dict(id=240, corners_lb=np.array(burned["corners"]))], model, LIMITS, 60.0, O)[0]
    head = (pose["x"], pose["y"], pose["z"])
    photo = cv2.GaussianBlur(co.render_photo(raster, geom, model, head, O, 0.0, background=40), (0, 0), 2.0)
    assert 240 not in cvio.detect_aruco(photo)[0]
    assert 240 in cvio.detect_aruco(photo, smooth=cvio.FAINT_MM * model.f / (60.0 + model.e))[0]


# -- the solve: four corners a marker, a marker left out at a time -----------------------------------

def test_the_tie_takes_a_markers_four_corners_and_reports_its_size():
    from lhp_pkg import camera_model as cm, closeup_plan as cp
    t_true, o_burn = (-56.7, 6.4), (4.0, -2.5)
    burned = bm.find(fill(four(), cross=True))["markers"]
    model = true_model()
    model.t = t_true
    poses = cp.calib_poses("cross", [(m["x"] + o_burn[0], m["y"] + o_burn[1]) for m in burned],
                           cm.CameraModel(f=814.0, e=5.0, t=(-57.0, 6.0)))
    rng, obs = np.random.default_rng(5), []
    for n, p in enumerate(poses):
        m, head = burned[p["cross"]], (p["x"], p["y"], p["z"])
        for k, (x, y) in enumerate(m["corners"]):
            # the burn shows 0.1 mm beyond each stroke's end: every corner that far out from the centre
            wide = (x + 0.1 * np.sign(x - m["x"]) + o_burn[0], y + 0.1 * np.sign(y - m["y"]) + o_burn[1])
            px = model.project(head, np.array([[wide[0], wide[1], 0.0]]))[0] + rng.normal(0, 0.3, 2)
            obs.append(dict(head=head, px=px.tolist(), lb=(x, y), key=(m["x"], m["y"]), marker=m["id"], corner=k,
                            side=m["side"], photo=n))
    start = true_model()
    start.t = (0.0, 0.0)
    fit, report = cs.solve_tie(start, obs, o_burn)
    assert fit.t == pytest.approx(t_true, abs=0.03)                 # the wide edges cancel: the offset is not moved
    assert report["targets"] == "markers" and report["photos"] == 16 and report["points"] == 64
    assert len(report["crosses"]) == 4 and all(row["photos"] == 4 for row in report["crosses"])
    assert report["loo_max_mm"] is not None and report["loo_max_mm"] <= 0.3      # a whole marker left out each time
    assert [m["id"] for m in report["markers"]] == [240, 241, 242, 243]
    for m in report["markers"]:
        assert m["side_burned"] == pytest.approx(16.0, abs=0.01) and m["side_seen"] == pytest.approx(16.2, abs=0.05)
    said = cs.summary(dict(holdout_rms_mm=0.1), report, [50.0, 290.0])
    rows = dict((r["label"], r) for r in said["rows"])
    assert "the burned markers' corners are within" in rows["Camera to laser"]["value"]
    assert "with each marker left out in turn" in rows["Camera to laser"]["value"]
    assert rows["Marker size"]["tone"] == "good" and "burned 16.0 mm across, the camera reads 16.2" in rows["Marker size"]["value"]
    report["markers"][0]["side_seen"] = 16.9                         # the camera's scale is off: said, not refused
    rows = dict((r["label"], r) for r in cs.summary(dict(holdout_rms_mm=0.1), report, None)["rows"])
    assert rows["Marker size"]["tone"] == "check" and "thickness" in rows["Marker size"]["value"]
    plain = cs.solve_tie(start, [dict(head=o["head"], px=o["px"], lb=o["lb"]) for o in obs[::4]], o_burn)[1]
    assert plain["targets"] == "crosses" and "markers" not in plain and plain["photos"] == 16


# -- through the plugin --------------------------------------------------------------------------------

def burn_markers(module, tmp_path, lines=None, extra=()):
    p, rig_, screen, clock, bridge, session = plugin_with_bridge(module, tmp_path)
    fake_closeup(p)                                           # no automatic close-up after the burn
    job = gcode(fill(four(), interval=0.2) if lines is None else lines, extra)
    assert all(r == "ok" for t, r in feed(session, bridge, clock, job))
    settle(clock, bridge, p._burns_step)
    return p, rig_, screen


def test_the_card_says_which_markers_the_last_burn_had_and_a_restart_keeps_them(module, tmp_path):
    p, rig_, screen = burn_markers(module, tmp_path)
    burn = p._status()["closeup"]["calib"]["burn"]
    assert burn["usable"] and burn["kind"] == "markers" and burn["crosses"] == []
    assert [m["id"] for m in burn["markers"]] == [240, 241, 242, 243]
    assert burn["text"] == ("4 markers found in the last burn: ids 240, 241, 242 and 243, at LightBurn (68, 108), "
                            "(138, 108), (68, 178) and (138, 178), 15.9 mm across.")      # lines 0.2 mm apart: the burned area is that much short
    path = os.path.join(str(tmp_path), burns.LAST_FILE)
    with open(path) as handle:
        kept = json.load(handle)
    assert "segments" not in kept and kept["lines"] == len(kept and burns.unpack(kept)["segments"]) > 500
    assert os.path.getsize(path) < 16 * kept["lines"]          # small on disk
    p._last_burn = p._calib_burn_cache = None                 # as after a restart: read from the file
    assert p._status()["closeup"]["calib"]["burn"]["markers"] == burn["markers"]


def test_a_burn_that_looks_like_markers_and_cannot_be_used_says_why_on_the_card(module, tmp_path):
    from test_burnmarkers import loops_of
    turned = four()[:-len(bm.outline(243))] + loops_of(243, 130.0, 170.0, turn=10.0)
    p, rig_, screen = burn_markers(module, tmp_path, lines=fill(turned, interval=0.2))
    burn = p._status()["closeup"]["calib"]["burn"]
    assert not burn["usable"] and burn["kind"] is None
    assert "cannot be used for the markers or the crosses: the filled square at (138, 178) is turned by about 10 degrees" in burn["text"]
    assert "fixed places (60, 100)" in burn["text"]


def test_the_photos_go_to_the_markers_before_the_crosses_and_the_fixed_places_last(module, tmp_path, monkeypatch):
    # markers and crosses in one burn: the markers are used, and the crosses still on request
    crosses_too = [line for x, y in ((200.0, 60.0), (250.0, 60.0), (200.0, 250.0), (250.0, 250.0))
                   for line in cross_lines(x, y)]
    p, rig_, screen = burn_markers(module, tmp_path, extra=crosses_too)
    stub_photos(p, module, monkeypatch)
    out = p._api_closeup_calib_capture(dict(stage="cross", clear=True))
    # four photos of each at Z50 and Z60, and four more from straight above, up to the top of the calibration's heights
    assert out["positions"] == "markers" and out["markers"] == [240, 241, 242, 243] and out["photos"] == 32
    assert out["lowest_z"] == 50.0 and out["highest_z"] == true_model().z_range[1]
    assert "Each marker is also photographed from Z%g, Z200, Z150, Z100" % true_model().z_range[1] in out["note"]
    assert [c == pytest.approx(want, abs=0.1) for c, want in zip(out["crosses"], [(68.0, 108.0), (68.0, 178.0), (138.0, 108.0), (138.0, 178.0)])] == [True] * 4
    assert "Photographing the 4 markers found in the last burn (ids 240, 241, 242 and 243)" in out["note"]
    info = poses_of(tmp_path, out["session"])
    assert info["positions"] == "markers" and [m["id"] for m in info["markers"]] == [240, 241, 242, 243]
    model = true_model()
    for q in info["poses"]:                                   # every photo has all of its own marker in it
        for x, y in info["markers"][q["cross"]]["corners"]:
            u, v = model.project((q["x"], q["y"], q["z"]), [[x + O[0], y + O[1], 0.0]])[0]
            assert 20 < u < model.width - 20 and 20 < v < model.height - 20
    # the crosses of that burn are 400 lines too many to look through beside a fill: said, not guessed
    with pytest.raises(ValueError, match="too many to be the crosses"):
        p._api_closeup_calib_capture(dict(stage="cross", clear=True, positions="burn"))
    fixed = p._api_closeup_calib_capture(dict(stage="cross", clear=True, positions="fixed"))
    assert fixed["positions"] == "fixed" and "markers" not in fixed
    with pytest.raises(ValueError, match="positions must be markers"):
        p._api_closeup_calib_capture(dict(stage="cross", clear=True, positions="anywhere"))


def test_without_usable_markers_the_step_falls_back_and_says_why(module, tmp_path, monkeypatch):
    # two markers only: not a set, and no crosses either: the fixed places, with the markers' reason
    p, rig_, screen = burn_markers(module, tmp_path, lines=fill(four(ids=(240, 241), places=BOX[:2]), interval=0.2))
    stub_photos(p, module, monkeypatch)
    out = p._api_closeup_calib_capture(dict(stage="cross", clear=True))
    assert out["positions"] == "fixed" and "not a set of markers (the last burn has only 2 markers" in out["note"]
    with pytest.raises(ValueError, match="only 2 markers.*burn the markers from LightBurn first"):
        p._api_closeup_calib_capture(dict(stage="cross", clear=True, positions="markers"))
    # a burn of crosses: as before, and asking for markers says there are none
    from test_crosses import burn_crosses
    p2, rig2, screen2 = burn_crosses(module, tmp_path / "two")
    stub_photos(p2, module, monkeypatch)
    assert p2._api_closeup_calib_capture(dict(stage="cross", clear=True))["positions"] == "burn"
    with pytest.raises(ValueError, match="The last burn has no marker in it"):
        p2._api_closeup_calib_capture(dict(stage="cross", clear=True, positions="markers"))


def card_overview(p, sheet, material, now, bed=40):
    """An overview photo of a sheet of any brightness on the bed."""
    raster = np.full((700, 640), bed, np.uint8)
    x0, y0, x1, y1 = sheet
    raster[int((350 - y1) * 2):int((350 - y0) * 2), int(x0 * 2):int(x1 * 2)] = material
    img = co.render_photo(raster, dict(x0=0.0, y1=350.0, dpm=2.0), true_model(), (160.0, 170.0, 290.0), O, 0.0,
                          background=215)
    p._headcam_jpeg = cvio.encode(img, 95)
    p._headcam_pose = dict(x=160.0, y=170.0, z=290.0, time=now, mesh=False)


def test_a_marker_off_the_sheet_is_warned_of_and_brown_card_is_found_too(module, tmp_path):
    p, rig_, screen = burn_markers(module, tmp_path)          # markers from X 60 to 146
    burnt = p._last_burn["end"]
    overview(p, (30.0, 60.0, 140.0, 330.0), now=burnt + 60)   # white paper that ends at X 140
    burn = p._status()["closeup"]["calib"]["burn"]
    assert [c[0] for c in burn["off_paper"]] == [138.0, 138.0]
    assert "The markers at (138, 108) and (138, 178) are not wholly on the sheet" in burn["notes"][-1]
    assert len(p._api_closeup_calib_paper({})["off_paper"]) == 2
    card_overview(p, (30.0, 60.0, 240.0, 330.0), 115, burnt + 120)     # mid-brown card on the dark bed: found
    out = p._api_closeup_calib_paper({})
    assert out["found"] and out["bounds"] == pytest.approx([30.0, 60.0, 240.0, 330.0], abs=3.0) and out["off_paper"] == []
    assert "Keep the centres of the markers (or crosses) inside" in out["text"]


def test_a_sheet_that_cannot_be_found_holds_nothing_back(module, tmp_path, monkeypatch):
    p, rig_, screen = burn_markers(module, tmp_path)
    burnt = p._last_burn["end"]
    for sheet, material, bed in (((55.0, 95.0, 105.0, 145.0), 235, 40),      # a piece 50 x 50 mm: too small to be sure of
                                 ((30.0, 60.0, 240.0, 330.0), 115, 100)):    # brown card on a bed hardly darker
        card_overview(p, sheet, material, burnt + 60, bed=bed)
        p._paper_cache = None
        out = p._api_closeup_calib_paper({})
        assert out["found"] is False and "could not be found reliably" in out["text"]
        assert "the photos can be taken all the same" in out["text"]
        burn = p._status()["closeup"]["calib"]["burn"]
        assert burn["usable"] and burn["off_paper"] == [] and burn["notes"] == []
    stub_photos(p, module, monkeypatch)
    assert p._api_closeup_calib_capture(dict(stage="cross", clear=True))["positions"] == "markers"


def test_the_marker_files_are_served_to_a_login_only(module, tmp_path, monkeypatch):
    import xml.etree.ElementTree as ElementTree
    p, rig, screen = ready(module, tmp_path, model=False)
    project, drawing = p.closeup_markers_project(), p.closeup_markers_svg()
    assert "octoburn-markers.lbrn2" in project.headers["Content-Disposition"] and project.body == bm.lbrn2()
    assert drawing.mimetype == "image/svg+xml" and drawing.body == bm.svg()
    assert ElementTree.fromstring(project.body.encode()).tag == "LightBurnProject"
    monkeypatch.setattr(p, "_allowed", lambda key: False)
    for route in (p.closeup_markers_project, p.closeup_markers_svg):
        with pytest.raises(module.flask.Abort) as refused:
            route()
        assert refused.value.args[0] == 403


@pytest.mark.parametrize("material,burn", [(235, 140), (115, 64)])     # white paper; mid-brown card
def test_burned_markers_photographed_through_the_plugin_tie_the_camera_to_the_beam(module, tmp_path, material, burn):
    p, rig, screen = ready(module, tmp_path)
    truth = true_model()
    # the lens is solved and the camera's place is still the last calibration's: 1.5 mm and 1 mm out
    candidate = true_model()
    candidate.t = (truth.t[0] + 1.5, truth.t[1] - 1.0)
    candidate.residuals = dict(stage_a=dict(holdout_rms_mm=0.05))
    p._save_json(os.path.join("closeup", "camera_model_candidate.json"), candidate.to_dict())
    lines = fill(four(places=PLACES), interval=0.1)
    p._last_burn = dict(record(lines), time=1.0e9, end=1.0e9 + 60)
    raster, rgeom = scene(lines, material, burn)
    p._headcam_get = SceneScreen(rig.machine, truth, raster, rgeom).get
    out = p._api_closeup_calib_capture(dict(stage="cross", clear=True))
    assert out["positions"] == "markers" and out["photos"] == 32
    wait(p, 300)
    assert p._last_error is None, p._last_error
    tied = p._api_closeup_calib_tie({})
    report = tied["report"]
    assert tied["model"]["t"] == pytest.approx(list(truth.t), abs=0.05)
    assert report["targets"] == "markers" and report["photos"] == 32 and report["points"] == 128
    # the photos from Z100 up to the top were read too, and say the camera looks the way its lens fit has it
    aim = report["direction"]
    assert aim["fitted"] and len(aim["by_height"]) == 6 and max(abs(v) for v in aim["lean_mrad"]) < 0.3
    assert max(aim["lean_sd_mrad"]) < 0.5
    assert report["rms_mm"] <= 0.2 and report["loo_max_mm"] <= 0.3
    assert [m["id"] for m in report["markers"]] == [240, 241, 242, 243]
    for m in report["markers"]:                               # a beam's width wider than the strokes, no more
        assert 0.0 <= m["side_seen"] - m["side_burned"] <= 0.25 and m["photos"] == 8
    shown = p._status()["closeup"]["calib"]["candidate"]
    assert shown["cross"]["targets"] == "markers" and len(shown["cross"]["markers"]) == 4
    assert any(row["label"] == "Marker size" and row["tone"] == "good" for row in shown["summary"]["rows"])
    assert any(row["label"] == "Camera's direction" and row["tone"] == "good" and "changed by" in row["value"]
               for row in shown["summary"]["rows"])
    assert shown["cross"]["direction"]["fitted"] and any("Camera's direction: changed by" in line for line in p._log)
    assert any("Marker 240: 0." in line and "the bed (give or take 0." in line and "; burned 1" in line for line in p._log)
    assert report["tied_to"] == "candidate" and all(abs(row["lift_mm"]) < 0.3 for row in shown["cross"]["lifts"])
    p._api_closeup_calib_accept({})
    assert p._status()["closeup"]["model"]["t"] == pytest.approx(list(truth.t), abs=0.05)


def test_a_photo_that_shows_another_marker_than_the_burn_has_there_is_left_out(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    p._save_json(os.path.join("closeup", "camera_model_candidate.json"), true_model().to_dict())
    lines = fill(four(places=PLACES), interval=0.1)
    p._last_burn = dict(record(lines), time=1.0e9, end=1.0e9 + 60)
    # on the work the four markers are other ones (244 to 247): no photo may be used
    raster, rgeom = scene(fill(four(ids=(244, 245, 246, 247), places=PLACES), interval=0.1))
    p._headcam_get = SceneScreen(rig.machine, true_model(), raster, rgeom).get
    p._api_closeup_calib_capture(dict(stage="cross", clear=True))
    wait(p, 300)
    assert p._last_error is None, p._last_error
    with pytest.raises(ValueError, match="read in the photos of only 0 of the 4 markers.*shows markers? 244.* there, not the 240"):
        p._api_closeup_calib_tie({})
    assert any("marker 240 was not read" in line for line in p._log)


# -- lining the calibration in use up again, with no new board photos ---------------------------------

def markers_session(p, rig, truth, t_was=None):
    """Four burned markers photographed with truth as the camera; the calibration in use has t_was."""
    if t_was is not None:
        used = true_model()
        used.t = t_was
        p._save_json(os.path.join("closeup", "camera_model.json"), used.to_dict())
        p._camera_model = None
    lines = fill(four(places=PLACES), interval=0.1)
    p._last_burn = dict(record(lines), time=1.0e9, end=1.0e9 + 60)
    raster, rgeom = scene(lines)
    p._headcam_get = SceneScreen(rig.machine, truth, raster, rgeom).get
    out = p._api_closeup_calib_capture(dict(stage="cross", clear=True))
    wait(p, 300)
    assert p._last_error is None, p._last_error
    return out["session"]


def test_with_no_new_lens_the_markers_line_the_calibration_in_use_up_again(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    truth = true_model()
    was = (truth.t[0] + 0.4, truth.t[1] - 0.3)                # the camera's place moved since it was calibrated
    session = markers_session(p, rig, truth, was)
    assert p._status()["closeup"]["calib"]["candidate"] is None
    tied = p._api_closeup_calib_tie({})
    report = tied["report"]
    assert report["tied_to"] == "in_use" and report["heights"] == "free" and report["session"] == session
    assert tied["model"]["t"] == pytest.approx(list(truth.t), abs=0.05)
    assert report["moved"] == pytest.approx([-0.4, 0.3], abs=0.05)
    # the lens is the one in use, to the last digit; only the camera's place and the tie's record are new
    used = p._closeup_model().to_dict()
    for name in ("f", "aspect", "cx", "cy", "k1", "k2", "e", "bed_ref", "z_range", "skew"):
        assert tied["model"][name] == used[name], name
    # ... and which way the camera looks, fitted from the markers' photos up to the top: it had not changed
    assert tied["model"]["rvec"] == pytest.approx(used["rvec"], abs=3e-4) and report["direction"]["fitted"]
    assert tied["model"]["created"] > used["created"] and tied["model"]["residuals"]["tied_again"]["session"] == session
    assert p._closeup_model().t == pytest.approx(was)         # nothing in use has changed
    shown = p._status()["closeup"]["calib"]["candidate"]
    rows = dict((row["label"], row) for row in shown["summary"]["rows"])
    assert "the calibration in use, kept as it is" in rows["Lens"]["value"] and "Camera fit" not in rows
    assert "-0.4" in rows["Camera's place"]["value"] and rows["Material height"]["tone"] == "good"
    assert shown["summary"]["tone"] == "good" and "The calibration in use, lined up with the laser again" in shown["summary"]["verdict"]
    assert any("stage B (the calibration in use, lined up again)" in line for line in p._log)
    # tied a second time, it is the calibration in use that is tied afresh, not the first result
    again = p._api_closeup_calib_tie(dict(heights="centred"))["report"]
    assert again["tied_to"] == "in_use" and again["heights"] == "centred" and again["photos"] == 24
    assert again["moved"] == pytest.approx([-0.4, 0.3], abs=0.05)
    with pytest.raises(ValueError, match="heights must be free"):
        p._api_closeup_calib_tie(dict(heights="guess"))
    p._api_closeup_calib_accept({})
    assert p._status()["closeup"]["model"]["t"] == pytest.approx(list(truth.t), abs=0.05)
    assert p._status()["closeup"]["calib"]["candidate"] is None


def test_with_no_calibration_at_all_there_is_nothing_to_line_up(module, tmp_path):
    p, rig, screen = ready(module, tmp_path, model=False)
    session = os.path.join("closeup", "calib", "20261222-120000")
    p._save_json(os.path.join(session, "poses.json"), dict(stage="cross", o=[4.0, -2.5], poses=[], flat_bed_z=13.6))
    p._save_json(os.path.join(session, "marks.json"), [dict(photo=0, head=[100.0, 100.0, 50.0], px=[512.0, 640.0], lb=[60.0, 100.0])])
    with pytest.raises(ValueError, match="there is no camera calibration to line up: photograph the board"):
        p._api_closeup_calib_tie({})


def test_a_lens_from_other_machine_coordinates_is_never_tied_to_these_photos(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    truth = true_model()
    session = markers_session(p, rig, truth)
    name = os.path.join("closeup", "calib", session, "poses.json")
    info = p._read_json(name)
    assert info["flat_bed_z"] == 13.6 and info["frame"] == [350.0, 330.0]
    # a board session solved before the machine's heights all moved by 15 mm, from before the travel
    # was kept with the photos: its bed height says so
    old = true_model()
    old.bed_ref, old.e, old.frame = 28.6, truth.e - 15.0, None
    old.residuals = dict(stage_a=dict(holdout_rms_mm=0.05))
    p._save_json(os.path.join("closeup", "camera_model_candidate.json"), old.to_dict())
    with pytest.raises(ValueError, match=r"the board was photographed with the bed surface at Z28\.60 and the markers with "
                                         r"it at Z13\.60, so the two do not belong together.*press Discard this attempt"):
        p._api_closeup_calib_tie({})
    assert p._read_candidate().bed_ref == 28.6                # left as it was
    p._api_closeup_calib_discard({})
    assert p._api_closeup_calib_tie({})["report"]["tied_to"] == "in_use"
    p._api_closeup_calib_discard({})
    # the other way round: old photos (no travel kept with them, the bed 15 mm off) and the calibration in use
    p._save_json(name, dict(info, flat_bed_z=28.6, frame=None))
    with pytest.raises(ValueError, match=r"these photos were taken with the bed surface at Z28\.60 and the calibration in "
                                         r"use was made with it at Z13\.60.*may be from before its coordinates changed"):
        p._api_closeup_calib_tie({})
    # photos that say the travel ended elsewhere than the machine's does now
    p._save_json(name, dict(info, frame=[365.0, 345.0]))
    p._soft_limits()
    with pytest.raises(ValueError, match=r"these markers or crosses were photographed when the machine's travel ended at "
                                         r"Y365 Z345"):
        p._api_closeup_calib_tie({})
    assert p._status()["closeup"]["calib"]["candidate"] is None


def test_the_bed_set_a_little_differently_since_the_calibration_is_allowed_for(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    truth = true_model()
    session = markers_session(p, rig, truth)
    flat = p._api_closeup_calib_tie({})["report"]
    p._api_closeup_calib_discard({})
    # the same photos, had the bed height been set 0.5 mm higher when they were taken: the camera was
    # that much nearer the surface than the calibration's own bed, so the markers read 0.5 mm lower
    name = os.path.join("closeup", "calib", session, "poses.json")
    p._save_json(name, dict(p._read_json(name), flat_bed_z=14.1))
    moved = p._api_closeup_calib_tie({})["report"]
    for a, b in zip(flat["lifts"], moved["lifts"]):
        assert b["lift_mm"] - a["lift_mm"] == pytest.approx(-0.5, abs=0.02)
    assert moved["t"] == pytest.approx(flat["t"], abs=0.01)


# -- which way the camera looks, and marks from another build -----------------------------------------

def test_a_camera_tilted_since_its_calibration_is_lined_up_with_its_direction(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    lean = (-0.003, 0.002)                                     # the head was tilted: 0.84 and 0.56 mm from the top
    truth = true_model().leaned(lean)
    was = (truth.t[0] - 0.16, truth.t[1] + 0.1)               # ... and lined up at Z50 since, which hid it there
    session = markers_session(p, rig, truth, was)
    info = poses_of(tmp_path, session)
    # each marker: one column from the top down at one place, reached from above; then the two off-centre photos
    first = [q for q in info["poses"] if q["cross"] == info["poses"][0]["cross"]]
    assert [q["z"] for q in first] == [true_model().z_range[1], 200.0, 150.0, 100.0, 60.0, 50.0, 50.0, 50.0]
    assert len(set((q["x"], q["y"]) for q in first[:6])) == 1
    assert first[0]["z_from_above"] == 2.0 and all(q["approach"] == [0.0, 0.0] for q in first[1:6])
    tied = p._api_closeup_calib_tie({})
    aim = tied["report"]["direction"]
    assert aim["fitted"] and aim["lean_mrad"] == pytest.approx([-3.0, 2.0], abs=0.3)
    assert aim["off_before_mm"] > 0.6 and max(max(map(abs, r["after"])) for r in aim["by_height"]) < 0.08
    fit = module.camera_model.CameraModel.from_dict(tied["model"])
    assert np.subtract(fit.down_lean(), true_model().down_lean()) == pytest.approx(lean, abs=3e-4)
    assert fit.t == pytest.approx(truth.t, abs=0.05)
    rows = dict((row["label"], row) for row in p._status()["closeup"]["calib"]["candidate"]["summary"]["rows"])
    assert rows["Camera's direction"]["tone"] == "good"
    assert rows["Camera's direction"]["value"].startswith("changed by -3.") and "what is straight under it from Z50 reads" in rows["Camera's place"]["value"]
    assert any("Camera's direction: changed by -3." in line and "before, a marker straight under the camera read up to 0."
               in line for line in p._log)
    # asked to keep it: only the camera's place, as before, and the row says it was not checked
    kept = p._api_closeup_calib_tie(dict(direction="keep"))
    assert kept["model"]["rvec"] == p._closeup_model().to_dict()["rvec"] and not kept["report"]["direction"]["fitted"]
    rows = dict((row["label"], row) for row in kept["summary"]["rows"])
    assert rows["Camera's direction"]["tone"] == "check" and "it was asked to be kept" in rows["Camera's direction"]["value"]
    assert any("Camera's direction: kept as it was (it was asked to be kept)." in line for line in p._log)
    with pytest.raises(ValueError, match="direction must be auto"):
        p._api_closeup_calib_tie(dict(direction="guess"))


def test_marks_made_by_another_build_or_detector_are_made_again_from_the_photos(module, tmp_path, monkeypatch):
    p, rig, screen = ready(module, tmp_path)
    truth = true_model()
    session = markers_session(p, rig, truth, (truth.t[0] + 0.4, truth.t[1] - 0.3))
    folder = os.path.join("closeup", "calib", session)
    whole = p._read_json(os.path.join(folder, "marks.json"))
    assert len(whole) == 128
    assert p._read_json(os.path.join(folder, "marks_by.json")) == dict(build=module.BUILD, detector=cvio.DETECTOR)
    part = [m for m in whole if m["photo"] % 4]               # as an older detector left them: 8 photos not read

    def tie(by, **data):
        p._save_json(os.path.join(folder, "marks.json"), part)
        if by is None:
            os.remove(os.path.join(p.get_plugin_data_folder(), folder, "marks_by.json"))
        else:
            p._save_json(os.path.join(folder, "marks_by.json"), by)
        p._log.clear()
        return p._api_closeup_calib_tie(data)["report"]["photos"]

    now = dict(build=module.BUILD, detector=cvio.DETECTOR)
    assert tie(now) == 24 and not any("read again" in line for line in p._log)        # this build's own: kept
    assert tie(now, remark=True) == 32                                                   # ... unless asked
    assert tie(dict(now, build="2026.12.20.1")) == 32                                    # an older build's
    assert any("Calibration photos of %s: read again" % session in line for line in p._log)
    assert p._read_json(os.path.join(folder, "marks_by.json")) == now
    assert tie(None) == 32                                                               # from before this was recorded
    assert tie(dict(now, detector=cvio.DETECTOR - 1)) == 32                       # the same build, another detector
    monkeypatch.setattr(cvio, "DETECTOR", cvio.DETECTOR + 1)
    assert tie(now) == 32
    # photos that are gone cannot be read again: the marks are kept as they are
    for name in os.listdir(os.path.join(p.get_plugin_data_folder(), folder)):
        if name.endswith(".jpg"):
            os.remove(os.path.join(p.get_plugin_data_folder(), folder, name))
    assert tie(dict(build="2026.12.20.1", detector=1)) == 24
