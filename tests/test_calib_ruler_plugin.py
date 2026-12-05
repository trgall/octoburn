"""The large calibration board through the plugin: the capture plan, the solve, the bed's slope.

The fake touchscreen renders each photo from wherever the fake machine's head is, of a large
ChArUco board printed 0.39 % long one way and lying on a bed that slopes against the head's XY
motion (test_closeup_plugin's rig and camera).
"""
import json
import os

import numpy as np
import pytest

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


def test_the_large_board_through_the_plugin_gives_the_print_scale_and_the_bed_slope(module, tmp_path, monkeypatch):
    monkeypatch.setattr(cplan, "BOARD_LARGE_LEVELS", ((110.0, 30.0), (330.0, 60.0)))
    p, rig, screen = ready(module, tmp_path, model=False)
    truth = true_model()
    raster, rgeom = large_board_scene()
    p._headcam_get = SlopedScreen(rig.machine, truth, raster, rgeom).get
    rig.machine.sent.clear()
    out = p._api_closeup_calib_capture(dict(stage="board", board="large", clear=True))
    assert out["photos"] == 18 and out["lowest_z"] == 110.0 and out["highest_z"] == 330.0
    wait(p, 300)
    assert p._last_error is None, p._last_error
    assert min(moves_z(rig.machine.sent)) >= 110.0                 # nothing below the plan's lowest photo
    assert "M3" not in " ".join(rig.machine.sent) and rig.machine.sent[0] == "M5" or "M5" in rig.machine.sent
    info = json.load(open(os.path.join(str(tmp_path), "closeup", "calib", out["session"], "poses.json")))
    assert info["board"] == "large" and info["paper_h"] == 0.1
    solved = p._api_closeup_calib_solve({})
    rep = solved["report"]
    assert rep["mode"] == "ruler" and rep["board_name"] == "large" and rep["paper_h"] == 0.1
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


def test_the_large_board_is_refused_when_the_head_cannot_reach_its_highest_photo(module, tmp_path, monkeypatch):
    monkeypatch.setattr(cplan, "BOARD_LARGE_LEVELS", ((110.0, 30.0), (334.0, 60.0)))     # the fake's travel ends at Z330
    p, rig, screen = ready(module, tmp_path, model=False)
    rig.machine.sent.clear()
    with pytest.raises(ValueError, match="Z limit is Z330"):
        p._api_closeup_calib_capture(dict(stage="board", board="large", clear=True))
    assert not any(c.startswith(("G0", "G1")) for c in rig.machine.sent)


def test_the_large_board_needs_the_bed_declared_clear_and_a_known_board(module, tmp_path):
    p, rig, screen = ready(module, tmp_path, model=False)
    rig.machine.sent.clear()
    with pytest.raises(ValueError, match="clear.*Z80"):
        p._api_closeup_calib_capture(dict(stage="board", board="large"))
    with pytest.raises(ValueError, match="clear.*Z40"):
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
