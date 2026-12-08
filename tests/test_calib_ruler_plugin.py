"""The large calibration board through the plugin: the capture plan, the solve, the bed's slope.

The fake touchscreen renders each photo from wherever the fake machine's head is, of a large
ChArUco board printed 0.39 % long one way and lying on a bed that slopes against the head's XY
motion (test_closeup_plugin's rig and camera).
"""
import json
import os
import time

import pytest

np = pytest.importorskip("numpy")          # skipped, not a collection error, where numpy is not installed

from test_closeup_plugin import O, SceneScreen, cross_scene, ready, true_model, wait
from test_plugin import _fake_tornado, module  # noqa: F401  (module is a fixture)
from lhp_pkg import calib_solve as cs
from lhp_pkg import closeup_plan as cplan
from lhp_pkg import compositor as co
from lhp_pkg import cvio

DPM = 12.0
STRETCH = 4096.0 / 4080.0                  # the print is this much long along the board's y
SLOPE = (0.003, -0.002)                    # the bed, mm per mm along X, Y
PAPER = 0.1


def slope(x, y):
    return SLOPE[0] * (np.asarray(x, float) - 164.0) + SLOPE[1] * (np.asarray(y, float) - 172.5)


class OnSlope(object):
    """A camera whose rays end on the sloping bed: render_photo's own surface search is for
    objects with edges and takes ten times as long; a plane is met in two steps."""

    def __init__(self, model):
        self.model = model

    def __getattr__(self, name):
        return getattr(self.model, name)

    def to_plane(self, head, px, h, d_bed=0.0):
        first = self.model.to_plane(head, px, h, d_bed)
        return self.model.to_plane(head, px, h + slope(first[:, 0], first[:, 1]), d_bed)


class SlopedScreen(SceneScreen):
    """SceneScreen with the raster on paper on the sloping bed."""

    def get(self, url, timeout):
        if "request_capture_photo" in url:
            m = self.machine
            self.requests.append((m.x, m.y, m.z))
            img = co.render_photo(self.raster, self.rgeom, OnSlope(self.model), (m.x, m.y, m.z), O, PAPER)
            img[0, 0] = len(self.requests) % 256
            self.photo = cvio.encode(img, 95)
            return 200, b'{"status":true}'
        return 200, self.photo


def large_board_scene():
    import cv2
    img = cvio.charuco_board(cs.BOARD_LARGE).generateImage((int(260 * DPM), int(340 * DPM)), marginSize=0, borderBits=1)
    img = cv2.resize(img, (img.shape[1], 4096), interpolation=cv2.INTER_AREA)
    return img, dict(x0=30.0, y1=175.0 + 170.0 * STRETCH, dpm=DPM)      # centred on LightBurn (160, 175)


def moves_z(sent):
    return [float(w[1:]) for line in sent if line.startswith(("G0", "G1")) for w in line.split() if w[0] == "Z"]


@pytest.mark.slow
def test_the_large_board_through_the_plugin_gives_the_print_scale_and_the_bed_slope(module, tmp_path, monkeypatch):
    monkeypatch.setattr(cplan, "BOARD_LARGE_LEVELS", ((110.0, 30.0), (330.0, 60.0)))
    monkeypatch.setattr(cplan, "LARGE_MIN_LEVELS", 2)         # two heights are enough for this test
    p, rig, screen = ready(module, tmp_path, model=False)
    rig.machine.z_max = 334.0                                 # an A350 with the kit setting off: the top photos are from Z330
    truth = true_model()
    raster, rgeom = large_board_scene()
    p._headcam_get = SlopedScreen(rig.machine, truth, raster, rgeom).get
    rig.machine.sent.clear()
    out = p._api_closeup_calib_capture(dict(stage="board", board="large", clear=True))
    assert out["photos"] == 18 and out["lowest_z"] == 110.0 and out["highest_z"] == 330.0
    wait(p, 300)
    assert p._last_error is None, p._last_error
    assert min(moves_z(rig.machine.sent)) >= 110.0                 # nothing below the plan's lowest photo
    assert not any(w[:2] in ("M3", "M4") and not w[2:3].isdigit() for line in rig.machine.sent for w in line.split())
    first_move = min(i for i, line in enumerate(rig.machine.sent) if line.startswith(("G0", "G1")))
    assert "M5" in rig.machine.sent[:first_move]                   # beam off before the first move
    info = json.load(open(os.path.join(str(tmp_path), "closeup", "calib", out["session"], "poses.json")))
    assert info["board"] == "large" and info["paper_h"] == 0.1
    solved = p._api_closeup_calib_solve({})
    rep = solved["report"]
    assert rep["mode"] == "ruler" and rep["board_name"] == "large" and rep["paper_h"] == 0.1
    # the large board's corners are freed, sideways and in height, unless asked not to: this one lies flat
    assert rep["corners"]["refined"] >= 150 and rep["flatness"]["rms_mm"] <= 0.1 and "lie flat" not in rep["warning"]
    assert np.shape(rep["flatness"]["grid"]) == (16, 12)
    assert rep["scale_x"] == pytest.approx(1.0, abs=0.0005)
    assert rep["scale_y"] == pytest.approx(STRETCH, abs=0.0005)
    assert rep["size_y_mm"] == pytest.approx(340.0 * STRETCH, abs=0.2)
    assert rep["tilt_x_per_100"] == pytest.approx(0.3, abs=0.05) and rep["tilt_y_per_100"] == pytest.approx(-0.2, abs=0.05)
    assert rep["holdout_rms_mm"] <= 0.06 and abs(solved["model"]["f"] - truth.f) / truth.f < 0.002
    assert "0.39 % long along its y" in rep["warning"] and "middle (Z120 to Z220)" in rep["warning"]
    assert [row["z"] for row in rep["heights"]] == [110.0, 330.0]
    assert solved["model"]["z_range"] == [110.0, 330.0]
    assert solved["model"]["bed_plane"][:2] == pytest.approx(rep["bed"]["tilt"])
    shown = p._status()["closeup"]["calib"]["candidate"]["board"]
    assert shown["size_y_mm"] == rep["size_y_mm"] and shown["tilt_x_per_100"] == rep["tilt_x_per_100"]
    assert shown["flatness"]["rms_mm"] == rep["flatness"]["rms_mm"]       # the tab gets the heights with the rest
    plain = p._api_closeup_calib_solve(dict(refine=False))["report"]
    assert plain["corners"] is None and plain["flatness"] is None
    assert p._status()["closeup"]["calib"]["candidate"]["board"]["flatness"] is None
    level = p._api_closeup_calib_solve(dict(heights=False))["report"]
    assert level["corners"]["refined"] >= 150 and level["flatness"] is None
    # the older fit of the same photos, on request: the stretch goes into the camera
    old = p._api_closeup_calib_solve(dict(ruler=False))
    assert old["report"]["mode"] == "classic" and old["model"]["bed_plane"] is None
    assert old["report"]["holdout_rms_mm"] > 2 * rep["holdout_rms_mm"]
    p._api_closeup_calib_solve(dict(session=out["session"]))
    # the crosses: tied from the heights the camera was fitted at, on the same sloping bed
    raster, rgeom = cross_scene()
    p._headcam_get = SlopedScreen(rig.machine, truth, raster, rgeom).get
    rig.machine.sent.clear()
    crossed = p._api_closeup_calib_capture(dict(stage="cross", clear=True, crosses=[[60.0, 100.0], [200.0, 250.0]]))
    assert crossed["photos"] == 8
    assert crossed["lowest_z"] == 110.0 and crossed["highest_z"] == 120.0
    wait(p, 300)
    assert p._last_error is None, p._last_error
    assert min(moves_z(rig.machine.sent)) >= 110.0
    tied = p._api_closeup_calib_tie({})
    assert tied["model"]["t"] == pytest.approx(list(truth.t), abs=0.1) and tied["report"]["loo_max_mm"] <= 0.3
    p._api_closeup_calib_accept({})
    model = p._closeup_model()
    assert model.bed_plane is not None
    surface, lift = p._closeup_bed(model)                          # no height map: the fitted slope is the bed
    assert float(surface(264.0, 172.5)) - float(surface(164.0, 172.5)) == pytest.approx(0.3, abs=0.05)
    assert lift(100.0, 100.0) == 0.0


def test_the_large_board_is_refused_when_fewer_than_five_photo_heights_fit_under_the_z_limit(module, tmp_path):
    p, rig, screen = ready(module, tmp_path, model=False)
    rig.machine.z_max = 200.0                                 # a short Z travel: Z80, Z110, Z150 and Z196 fit
    rig.machine.sent.clear()
    with pytest.raises(ValueError, match=r"needs photos from at least 5 heights, and only 4 fit between Z80 and the "
                                         r"machine's Z limit \(Z200\): use the A4 board"):
        p._api_closeup_calib_capture(dict(stage="board", board="large", clear=True))
    assert not any(c.startswith(("G0", "G1")) for c in rig.machine.sent)


def test_the_large_boards_highest_photos_follow_the_machines_z_limit(module, tmp_path):
    # the touchscreen's Quick Swap Kit setting on: the travel ends at Z319 on an A350, not Z334
    assert cplan.large_levels(None) == cplan.BOARD_LARGE_LEVELS and cplan.large_levels(330.0) == cplan.BOARD_LARGE_LEVELS
    assert [z for z, _ in cplan.large_levels(315.0)] == [80.0, 110.0, 150.0, 195.0, 240.0, 285.0, 315.0]
    assert [z for z, _ in cplan.large_levels(290.0)] == [80.0, 110.0, 150.0, 195.0, 240.0, 285.0]    # 290 is too near 285
    assert [z for z, _ in cplan.large_levels(100.0)] == [80.0, 100.0]
    p, rig, screen = ready(module, tmp_path, model=False)
    rig.machine.z_max = 319.0
    rig.machine.z = 290.0
    out = p._api_closeup_calib_capture(dict(stage="board", board="large", clear=True))
    p._stop_job("test: the plan is what is checked here")
    wait(p, 60)
    assert out["highest_z"] == 315.0 and out["lowest_z"] == 80.0 and out["photos"] == 63
    info = json.load(open(os.path.join(str(tmp_path), "closeup", "calib", out["session"], "poses.json")))
    assert sorted(set(pose["z"] for pose in info["poses"])) == [80.0, 110.0, 150.0, 195.0, 240.0, 285.0, 315.0]
    assert info["frame"] == [350.0, 319.0]                    # and the session says which travel its photos were taken in


def test_the_large_board_needs_the_bed_declared_clear_and_a_known_board(module, tmp_path):
    p, rig, screen = ready(module, tmp_path, model=False)
    rig.machine.sent.clear()
    with pytest.raises(ValueError, match="nothing but the board.*Z80"):
        p._api_closeup_calib_capture(dict(stage="board", board="large"))
    with pytest.raises(ValueError, match="nothing but the board.*Z40"):
        p._api_closeup_calib_capture(dict(stage="board"))
    with pytest.raises(ValueError, match="board must be"):
        p._api_closeup_calib_capture(dict(stage="board", board="poster", clear=True))
    with pytest.raises(ValueError, match="thickness"):
        p._api_closeup_calib_capture(dict(stage="board", board="large", clear=True, paper_h=25))
    assert not any(c.startswith(("G0", "G1")) for c in rig.machine.sent)


def test_a_board_session_from_before_the_board_choice_still_solves(module, tmp_path):
    from test_calib_solve import board_obs, guess, poses_for, true_model as flat_model
    p, rig, screen = ready(module, tmp_path, model=False)
    folder = os.path.join(str(tmp_path), "closeup", "calib", "20261101-120000")
    os.makedirs(folder)
    obs = board_obs(flat_model(), poses_for())
    for o in obs:
        o["ids"] = [int(i) for i in o["ids"]]
    with open(os.path.join(folder, "obs.json"), "w") as handle:
        json.dump(obs, handle)
    with open(os.path.join(folder, "poses.json"), "w") as handle:          # no board, no paper_h: as written then
        json.dump(dict(stage="board", o=[4.0, -2.5], flat_bed_z=13.6, poses=[], guess=guess().to_dict(), mesh=False), handle)
    solved = p._api_closeup_calib_solve({})
    assert solved["report"]["board_name"] == "a4" and solved["report"]["paper_h"] == 0.0
    assert solved["report"]["holdout_rms_mm"] <= 0.05 and solved["model"]["f"] == pytest.approx(812.3, rel=0.002)


def test_the_board_page_can_be_asked_for_by_name():
    png = cvio.board_page(cs.BOARD_LARGE, dpi=100)
    page = cvio.decode(png)
    assert page.shape[:2] == (1700, 1100)                         # 11 x 17 in
    ids, px = cvio.detect_charuco(page, cs.BOARD_LARGE)
    assert len(ids) == 12 * 16
    step = np.median(np.diff(px[np.argsort(ids)][:12, 0]))
    assert step == pytest.approx(20.0 / 25.4 * 100, rel=0.005)


# -- the board's thickness against the calibration in use --------------------------------------
def board_session(tmp_path, thick, name="20261205-120000", stated=PAPER):
    """A large-board session as the capture leaves it, the board really thick mm thick (stated: paper)."""
    import test_calib_ruler as ruler
    folder = os.path.join(str(tmp_path), "closeup", "calib", name)
    os.makedirs(folder)
    with open(os.path.join(folder, "obs.json"), "w") as handle:
        json.dump(ruler.photos(paper=thick), handle)
    with open(os.path.join(folder, "poses.json"), "w") as handle:
        json.dump(dict(stage="board", o=[4.0, -2.5], flat_bed_z=13.6, poses=[], guess=ruler.guess().to_dict(),
                       mesh=False, board="large", paper_h=stated), handle)
    return ruler


# -- after a page reload (2026-12-07) ------------------------------------------------------------
# The page's board list, thickness and "uneven print" box lived only in the browser. A reload put
# them back to A4, 0.1 mm and unticked, and Solve the lens sent those: card photographed as
# 0.25 mm was solved as 0.1 mm paper, without the corner fit the large board gets.
def solves_asked(monkeypatch):
    """What each solve is asked for, as a list that grows. The fit itself is always the quick one
    (no corner by corner fit: the large board's takes 15 s, and these tests are about what is asked)."""
    asked, real = [], cs.solve_board

    def solve(obs, guess, **how):
        asked.append(how)
        return real(obs, guess, **dict(how, refine=False))

    monkeypatch.setattr(cs, "solve_board", solve)
    return asked


@pytest.mark.slow
def test_a_solve_that_says_nothing_uses_the_board_and_thickness_its_photos_were_taken_with(module, tmp_path, monkeypatch):
    p, rig, screen = ready(module, tmp_path, model=False)
    board_session(tmp_path, 0.25, stated=0.25)
    asked = solves_asked(monkeypatch)
    rep = p._api_closeup_calib_solve({})["report"]
    assert asked[-1] == dict(board="large", paper_h=0.25, refine=True, heights=True, ruler_fit=None)
    assert rep["board_name"] == "large" and rep["paper_h"] == 0.25
    assert rep["options"] == dict(refine=True, heights=True, ruler=True)
    # a field the page has nothing in is not a thickness of nothing
    p._api_closeup_calib_solve(dict(paper_h="", refine=None))
    assert asked[-1] == asked[0]
    # what the user did change wins, and the status says how the photos were solved
    p._api_closeup_calib_solve(dict(paper_h=0.4, refine=False, ruler=False))
    assert asked[-1] == dict(board="large", paper_h=0.4, refine=False, heights=True, ruler_fit=False)
    shown = p._status()["closeup"]["calib"]["candidate"]["board"]
    assert shown["options"] == dict(refine=False, heights=True, ruler=False)
    assert shown["paper_h"] == 0.4 and shown["session"] == "20261205-120000"


def test_the_status_says_which_board_and_thickness_the_newest_photos_are_of(module, tmp_path):
    p, rig, screen = ready(module, tmp_path, model=False)
    assert p._status()["closeup"]["calib"]["photos"] is None
    board_session(tmp_path, 0.25, stated=0.25)
    shown = p._status()["closeup"]["calib"]["photos"]
    assert shown["session"] == "20261205-120000" and shown["board"] == "large" and shown["paper_h"] == 0.25
    assert time.localtime(shown["time"])[:5] == (2026, 12, 5, 12, 0)
    assert shown["defaults"] == dict(refine=True, heights=True, ruler=True)
    assert cs.solve_defaults("a4") == dict(refine=False, heights=True, ruler=True)
    assert cs.solve_defaults("split") == dict(refine=True, heights=False, ruler=True)


def in_use(tmp_path, model):
    with open(os.path.join(str(tmp_path), "closeup", "camera_model.json"), "w") as handle:
        json.dump(model.to_dict(), handle)


def tied(tmp_path):
    """The candidate as after the crosses (stage B keeps what stage A left in the model)."""
    name = os.path.join(str(tmp_path), "closeup", "camera_model_candidate.json")
    model = json.load(open(name))
    model["residuals"]["stage_b"] = dict(rms_mm=0.1, max_mm=0.2, loo_max_mm=0.2, photos=16)
    with open(name, "w") as handle:
        json.dump(model, handle)


@pytest.mark.slow
def test_a_first_calibration_has_no_thickness_check(module, tmp_path):
    p, rig, screen = ready(module, tmp_path, model=False)
    board_session(tmp_path, 3.0)
    rep = p._api_closeup_calib_solve({})["report"]
    assert rep["apparent_thickness"] is None and rep["thickness_stated"] is None
    assert rep["thickness_difference"] is None and rep["thickness_refused"] is False
    assert "thick" not in (rep["warning"] or "")
    tied(tmp_path)
    assert p._api_closeup_calib_accept({})["ok"]


@pytest.mark.slow
def test_a_board_about_as_thick_as_stated_passes_without_a_word(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    ruler = board_session(tmp_path, 0.4)
    in_use(tmp_path, ruler.true_model())
    rep = p._api_closeup_calib_solve({})["report"]
    assert rep["apparent_thickness"] == pytest.approx(0.4, abs=0.05) and rep["thickness_stated"] == 0.1
    assert rep["thickness_difference"] == pytest.approx(0.3, abs=0.05) and rep["thickness_refused"] is False
    assert "thick" not in (rep["warning"] or "")
    assert p._status()["closeup"]["calib"]["candidate"]["board"]["apparent_thickness"] == rep["apparent_thickness"]
    tied(tmp_path)
    assert p._api_closeup_calib_accept({})["ok"]


@pytest.mark.slow
def test_a_board_somewhat_thicker_than_stated_is_mentioned_and_can_be_used(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    ruler = board_session(tmp_path, 0.9)
    in_use(tmp_path, ruler.true_model())
    rep = p._api_closeup_calib_solve({})["report"]
    assert rep["apparent_thickness"] == pytest.approx(0.9, abs=0.05) and rep["thickness_refused"] is False
    assert rep["warning"].endswith("the board looks about 0.9 mm thick to the camera (going by the calibration in "
                                   "use), but you entered 0.1 mm")
    tied(tmp_path)
    assert p._api_closeup_calib_accept({})["ok"]


@pytest.mark.slow
def test_card_entered_as_paper_is_not_accepted_until_corrected_or_overridden(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    ruler = board_session(tmp_path, 3.0)
    in_use(tmp_path, ruler.true_model())
    rep = p._api_closeup_calib_solve({})["report"]
    assert rep["apparent_thickness"] == pytest.approx(3.0, abs=0.05) and rep["thickness_refused"] is True
    assert "looks about 3.0 mm thick" in rep["warning"] and "correct its thickness and press Solve the lens again" in rep["warning"]
    assert p._status()["closeup"]["calib"]["candidate"]["board"]["thickness_refused"] is True
    tied(tmp_path)
    with pytest.raises(ValueError, match="about 3.0 mm thick.*you entered 0.1 mm. Correct the thickness and press Solve the lens again"):
        p._api_closeup_calib_accept({})
    assert p._closeup_model().e == pytest.approx(ruler.TRUE["e"])          # still the one in use
    # corrected: solved again with the true thickness
    rep = p._api_closeup_calib_solve(dict(paper_h=3.0))["report"]
    assert rep["apparent_thickness"] == pytest.approx(3.0, abs=0.05) and rep["thickness_refused"] is False
    assert "thick" not in (rep["warning"] or "")
    # or the camera really was moved: said so
    p._api_closeup_calib_solve({})
    tied(tmp_path)
    assert p._api_closeup_calib_accept(dict(thickness_ok=True))["ok"]
    assert p._closeup_model().e == pytest.approx(ruler.TRUE["e"] - 2.9, abs=0.05)


# -- two sheets side by side --------------------------------------------------------------------
def two_sheet_scene(gap=3.0, along=2.0, turn=0.7):
    """Sheet A, and under it sheet B as a hand lays it: gap mm away, along mm sideways, turned
    (degrees, clockwise seen from above), and printed STRETCH long along its y."""
    import cv2
    a, b = (cvio.charuco_board(s).generateImage((int(260 * DPM), int(s["squares"][1] * 20 * DPM)), marginSize=0, borderBits=1)
            for s in cs.BOARD_SPLIT["sheets"])
    b = cv2.resize(b, (b.shape[1], int(round(b.shape[0] * STRETCH))), interpolation=cv2.INTER_AREA)
    page = np.full((int(345 * DPM), int(290 * DPM)), 255, np.uint8)
    page[int(6 * DPM):int(6 * DPM) + a.shape[0], int(12 * DPM):int(12 * DPM) + a.shape[1]] = a
    c, s = np.cos(np.radians(turn)), np.sin(np.radians(turn))
    lay = np.array([[c, -s, (12.0 + along) * DPM], [s, c, (206.0 + gap) * DPM]])
    page = np.minimum(page, cv2.warpAffine(b, lay, (page.shape[1], page.shape[0]), flags=cv2.INTER_LINEAR, borderValue=255))
    return page, dict(x0=15.0, y1=347.5, dpm=DPM)                    # the pair about LightBurn (160, 175)


@pytest.mark.slow
def test_two_sheets_through_the_plugin_are_read_sheet_by_sheet_and_each_measured(module, tmp_path, monkeypatch):
    monkeypatch.setattr(cplan, "BOARD_LARGE_LEVELS", ((110.0, 30.0), (330.0, 60.0)))
    monkeypatch.setattr(cplan, "LARGE_MIN_LEVELS", 2)         # two heights are enough for this test
    p, rig, screen = ready(module, tmp_path, model=False)
    rig.machine.z_max = 334.0                                 # an A350 with the kit setting off: the top photos are from Z330
    truth = true_model()
    raster, rgeom = two_sheet_scene()
    p._headcam_get = SlopedScreen(rig.machine, truth, raster, rgeom).get
    rig.machine.sent.clear()
    out = p._api_closeup_calib_capture(dict(stage="board", board="split", clear=True))
    assert out["photos"] == 18 and out["lowest_z"] == 110.0 and out["highest_z"] == 330.0
    wait(p, 300)
    assert p._last_error is None, p._last_error
    assert min(moves_z(rig.machine.sent)) >= 110.0
    folder = os.path.join(str(tmp_path), "closeup", "calib", out["session"])
    assert json.load(open(os.path.join(folder, "poses.json")))["board"] == "split"
    obs = json.load(open(os.path.join(folder, "obs.json")))
    assert len(obs) == 18 and all(len(o["sheet"]) == len(o["ids"]) == len(o["px"]) for o in obs)
    assert any(set(o["sheet"]) == set([0]) for o in obs) and sum(1 for o in obs if 1 in o["sheet"]) >= 12
    for o in obs:                                                  # each corner numbered on its own sheet
        assert max(i for i, k in zip(o["ids"], o["sheet"]) if k == 0) <= 107
        assert max([i for i, k in zip(o["ids"], o["sheet"]) if k == 1] or [0]) <= 59
    whole = [o for o in obs if o["head"][2] == 330.0][0]
    assert whole["sheet"].count(0) == 108 and whole["sheet"].count(1) == 60
    solved = p._api_closeup_calib_solve({})
    rep = solved["report"]
    assert rep["mode"] == "ruler" and rep["board_name"] == "split"
    # the corners are freed sideways, not in height: card lies flat, and each sheet has its own plane anyway
    assert rep["corners"]["refined"] >= 150 and rep["flatness"] is None
    a, b = rep["sheets"]
    assert (a["size_x_mm"], a["size_y_mm"]) == pytest.approx((260.0, 200.0), abs=0.15)
    assert (b["size_x_mm"], b["size_y_mm"]) == pytest.approx((260.0, 120.0 * STRETCH), abs=0.15)
    assert b["scale_y"] - a["scale_y"] == pytest.approx(STRETCH - 1.0, abs=0.0008)       # sheet B's stretch is its own
    assert b["offset_mm"] == pytest.approx([2.0, 203.0], abs=0.15) and b["turn_deg"] == pytest.approx(-0.7, abs=0.03)
    assert abs(b["step_mm"]) <= 0.1 and "not down" not in (rep["warning"] or "")
    assert rep["tilt_x_per_100"] == pytest.approx(0.3, abs=0.05) and rep["tilt_y_per_100"] == pytest.approx(-0.2, abs=0.05)
    assert rep["holdout_rms_mm"] <= 0.06 and abs(solved["model"]["f"] - truth.f) / truth.f < 0.002
    assert "sheet B is printed 0.4" in rep["warning"] and "long along its y" in rep["warning"] and "sheet A is" not in rep["warning"]
    shown = p._status()["closeup"]["calib"]["candidate"]["board"]
    assert shown["sheets"][1]["size_y_mm"] == b["size_y_mm"] and shown["sheets"][1]["offset_mm"] == b["offset_mm"]
    assert shown["size_x_mm"] == a["size_x_mm"]
    high = p._api_closeup_calib_solve(dict(heights=True))["report"]       # the corners' heights, on request
    assert high["flatness"]["corners"] >= 150 and np.shape(high["sheets"][1]["flatness"]["grid"]) == (5, 12)
    assert high["sheets"][0]["flatness"]["rms_mm"] <= 0.1 and "lie flat" not in (high["warning"] or "")
    assert p._status()["closeup"]["calib"]["candidate"]["board"]["sheets"][0]["flatness"]["rms_mm"] <= 0.1
    plain = p._api_closeup_calib_solve(dict(refine=False))["report"]
    assert plain["corners"] is None and plain["sheets"][1]["size_y_mm"] == pytest.approx(120.0 * STRETCH, abs=0.15)


def test_each_sheet_of_the_two_has_its_own_page_and_is_told_apart_by_its_markers():
    sheets = cs.sheets_of(cs.BOARD_SPLIT)
    pages = [cvio.decode(cvio.board_page(s, dpi=100, name="Sheet %s. " % cs.sheet_name(k))) for k, s in enumerate(sheets)]
    assert [page.shape[:2] for page in pages] == [(850, 1100), (567, 1100)]      # Letter landscape; B's cut to 144.1 mm
    for k, (page, corners) in enumerate(zip(pages, (108, 60))):
        ids, px, sheet = cvio.detect_sheets(page, sheets)
        assert sorted(ids) == list(range(corners)) and set(sheet) == set([k]) and px.shape == (corners, 2)
        step = np.median(np.diff(px[np.argsort(ids)][:12, 0]))
        assert step == pytest.approx(20.0 / 25.4 * 100, rel=0.005)
    both = np.vstack([pages[0], pages[1]])                                # one photo of both
    ids, px, sheet = cvio.detect_sheets(both, sheets)
    assert sheet == [0] * 108 + [1] * 60 and sorted(ids[108:]) == list(range(60))
    assert px[108:, 1].min() > 850 > px[:108, 1].max()
    ids, px, sheet = cvio.detect_sheets(pages[0], [cs.BOARD_LARGE])        # one board is one sheet
    assert set(sheet) <= set([0])
    assert cvio.detect_sheets(np.full((400, 400, 3), 255, np.uint8), sheets) == ([], pytest.approx(np.zeros((0, 2))), [])


def test_the_printable_board_is_asked_for_sheet_by_sheet(module, tmp_path, monkeypatch):
    import types
    p, rig, screen = ready(module, tmp_path, model=False)
    ask = types.SimpleNamespace(args=dict(board="split"))
    monkeypatch.setattr(module.flask, "request", ask, raising=False)
    body, code = p.closeup_board()                                 # two pages: which one?
    assert code == 400 and "2 sheets" in body and "sheet=a or sheet=b" in body
    ask.args = dict(board="split", sheet="B")
    out = p.closeup_board()
    page = cvio.decode(out.body)
    assert out.mimetype == "image/png" and page.shape[:2] == (3404, 6600)      # 279.4 x 144.1 mm at 600 dpi
    ids, px, sheet = cvio.detect_sheets(page[::4, ::4], cs.sheets_of(cs.BOARD_SPLIT))
    assert set(sheet) == set([1]) and len(ids) == 60
    ask.args = dict(board="poster")
    with pytest.raises(module.flask.Abort):
        p.closeup_board()
