"""A stored file that is damaged is reported, and nothing else stops working because of it.

The status is what shows whether the laser is armed and the door open. It used to read the
camera calibration on every poll with nothing between a wrong-shaped file and the answer, so
one bad file took the whole page with it.
"""
import json
import os

import pytest

np = pytest.importorskip("numpy")

from helpers import Rig
from test_closeup_plugin import ready, true_model
from test_plugin import make_plugin, module  # noqa: F401  (module is a fixture)
from lhp_pkg import camera_model as cm
from lhp_pkg import heightmap, markers, redot
from lhp_pkg.closeup_libs import CloseupError

NAN = float("nan")


def write(tmp_path, name, content):
    path = os.path.join(str(tmp_path), name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(content if isinstance(content, str) else json.dumps(content))


CAMERA = os.path.join("closeup", "camera_model.json")
DOT = os.path.join("closeup", "dot_model.json")
BAD_CAMERAS = {
    "half written": '{"f": 812.3, "cx": 54',
    "a list": [1, 2, 3],
    "a word where a number goes": dict(true_model().to_dict(), f="wide"),
    "the wrong shape": dict(true_model().to_dict(), rvec=5),
    "not a number": json.dumps(dict(true_model().to_dict(), f=NAN)),
    "an infinity": json.dumps(dict(true_model().to_dict(), t=[float("inf"), 0.0])),
}


@pytest.mark.parametrize("kind", sorted(BAD_CAMERAS))
def test_a_damaged_camera_calibration_is_reported_and_the_status_still_answers(module, tmp_path, kind):
    p, rig, screen = ready(module, tmp_path)
    write(tmp_path, CAMERA, BAD_CAMERAS[kind])
    p._camera_model = None
    for _ in range(3):                                       # every poll, not only the first
        status = p._status()
        light = p._status_light()
    assert status["closeup"]["model"] is None
    for answer in (status, light):
        assert [d["what"] for d in answer["damaged"]] == [CAMERA]
        assert "bridge" in answer and "door" in answer and "ready" in answer
    assert "cannot be read" in status["damaged"][0]["why"]
    with pytest.raises(ValueError, match="cannot be read"):   # and not "calibrate first": a calibration exists
        p._api_closeup_plan(dict(box=[115.0, 125.0, 205.0, 225.0], height=0))
    # put right: the report goes
    write(tmp_path, CAMERA, true_model().to_dict())
    assert p._status()["damaged"] == [] and p._status()["closeup"]["model"] is not None


def test_a_damaged_red_dot_calibration_is_reported_and_reads_as_not_calibrated(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    good = redot.DotModel(10.11, 65707.8, 3.52, 641.0, 0.0, (19.4, -0.4, 0.0), (-0.5209, 0.0141, -0.8535), (100, 180))
    for bad in ("{", [1], dict(a=1.0), dict(good.to_dict(), b="x"), json.dumps(dict(good.to_dict(), c=NAN)),
                dict(good.to_dict(), d=[0.0, 0.0, 0.0])):
        write(tmp_path, DOT, bad)
        p._dot_known = None
        status = p._status()
        assert status["dot"] == dict(last=None, calibrated=False), bad
        assert [d["what"] for d in status["damaged"]] == [DOT], bad
        with pytest.raises(ValueError, match="calibrate the red dot first"):
            p._api_dot_measure(dict(x=150.0, y=150.0))
    write(tmp_path, DOT, good.to_dict())
    p._dot_known = None
    assert p._status()["dot"]["calibrated"] is True and p._status()["damaged"] == []


@pytest.mark.parametrize("attribute, value", [("_rotary", [1, 2]), ("_map", "a map"), ("_last", dict(points=5)),
                                              ("_mesh", [0])])
def test_a_wrong_shaped_result_takes_only_its_own_part_of_the_status(module, tmp_path, attribute, value):
    p, rig, screen = ready(module, tmp_path)
    whole = set(p._status())
    setattr(p, attribute, value)
    status = p._status()
    assert set(status) == whole                              # every key still there
    assert status["bridge"] is not None and "door" in status and isinstance(status["ready"], list)
    assert status["damaged"] and all(d["what"].startswith("status: ") for d in status["damaged"])
    json.dumps(status)


def test_a_file_that_is_not_json_is_named_in_the_status(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    write(tmp_path, "obstacles.json", "[{")
    status = p._status()
    assert status["obstacles"] == [] and [d["what"] for d in status["damaged"]] == ["obstacles.json"]
    write(tmp_path, "obstacles.json", [])
    assert p._status()["damaged"] == []


def test_the_page_shows_what_is_damaged():
    root = os.path.join(os.path.dirname(__file__), os.pardir, "octoprint_laserheightprobe")
    with open(os.path.join(root, "static", "js", "laserheightprobe.js")) as handle:
        source = handle.read()
    assert "self.damagedText((data.damaged || [])" in source
    with open(os.path.join(root, "templates", "laserheightprobe_tab.jinja2")) as handle:
        assert 'data-bind="text: damagedText"' in handle.read()


# -- numbers that are not numbers ---------------------------------------------------------------

def test_a_camera_model_says_which_of_its_numbers_are_not_numbers():
    assert true_model().not_numbers() is None
    m = true_model()
    m.f, m.bed_plane = NAN, (0.0, float("inf"), 0.0, 0.0)
    assert m.not_numbers() == "bed_plane[1], f are not a number"
    assert m.problems() == ["bed_plane[1], f are not a number"]
    with pytest.raises(ValueError, match="not a list"):
        cm.CameraModel.from_dict([1, 2])


def test_one_point_that_is_not_a_number_makes_no_map():
    points = [dict(x=120.0 + 30 * i, y=100.0 + 30 * j, z=10.0) for i in range(3) for j in range(3)]
    assert heightmap.build(points, (0.0, 0.0))["range"] == 0.0
    for bad in (dict(z=NAN), dict(x=float("inf")), dict(y=NAN), dict(z="tall")):
        with pytest.raises(heightmap.MapError, match="not numbers a map can be made from"):
            heightmap.build(points[:4] + [dict(points[4], **bad)] + points[5:], (0.0, 0.0))
    with pytest.raises(heightmap.MapError, match="not numbers"):
        heightmap.build(points, (NAN, 0.0))


def test_a_marker_whose_place_is_not_a_number_is_refused_not_reported_as_reached():
    assert markers._reach(12.34, 0.0, 320.0) == 12.3 and markers._reach(400.0, 0.0, 320.0) == 320.0
    for value in (NAN, float("inf")):
        with pytest.raises(CloseupError, match="not a position"):
            markers._reach(value, 0.0, 320.0)
    with pytest.raises(CloseupError, match="not a position"):
        markers.close_poses([dict(id=3, corners_lb=[[NAN, 0], [1, 0], [1, 1], [0, 1]])], true_model(),
                            ((0.0, 0.0), (320.0, 350.0)), 150.0, (4.0, -2.5))


def test_a_red_dot_lost_in_glare_is_a_refusal_not_a_division_by_zero():
    glare = np.full((1280, 1024), 255.0)                     # the whole window saturated
    with pytest.raises(CloseupError, match="bright patch"):
        redot.core(glare, (500.0, 640.0))
    with pytest.raises(CloseupError, match="outside the photo"):
        redot.core(glare, (5000.0, 640.0))
    spot = np.full((1280, 1024), 40.0)
    spot[636:645, 496:505] = 200.0
    x, y, area = redot.core(spot, (500.0, 640.0))
    assert (x, y) == pytest.approx((500.0, 640.0), abs=0.01) and area == 81


# -- the photo the touchscreen holds ------------------------------------------------------------

class SlowScreen(object):
    """A touchscreen that still serves the photo it held for one read after each request."""

    def __init__(self):
        self.photo, self.new, self.lag, self.n = b"\xff\xd8startup\xff\xd9", None, 0, 0

    def get(self, url, timeout):
        if "request_capture_photo" in url:
            self.n += 1
            self.new, self.lag = b"\xff\xd8photo %d\xff\xd9" % self.n, 1
            return 200, b'{"status":true}'
        if self.lag:
            self.lag -= 1
        elif self.new is not None:
            self.photo, self.new = self.new, None
        return 200, self.photo


def test_the_red_dots_pair_knows_the_photo_another_routine_left_on_the_touchscreen(module, tmp_path, monkeypatch):
    """After a head photo the touchscreen holds that photo. The red dot's pair used to compare
    against the last photo of its own, so its first read took the head photo for "light on"."""
    from lhp_pkg import cvio, headcam
    monkeypatch.setattr(headcam, "POLL_S", 0.0)               # the waits for the photo, and for the light
    monkeypatch.setattr(module.time, "sleep", lambda seconds: None)
    rig = Rig()
    rig.machine.rotary = False
    p = make_plugin(module, rig, tmp_path)
    p._homed = True                                          # as after a G28 since connecting
    p._settings.values["headcam_url"] = "http://screen.test:8080"
    p._headcam_get = SlowScreen().get
    config = dict(headcam_url="http://screen.test:8080", headcam_quality=8)
    monkeypatch.setattr(cvio, "decode", lambda jpeg: jpeg)
    assert p._dot_pair(config, 232.0, 178.0, 170.0) == (b"\xff\xd8photo 1\xff\xd9", b"\xff\xd8photo 2\xff\xd9")
    p._api_head_photo({})                                     # another routine's photo: number 3
    assert p._screen_photo == b"\xff\xd8photo 3\xff\xd9"
    assert p._dot_pair(config, 232.0, 178.0, 170.0) == (b"\xff\xd8photo 4\xff\xd9", b"\xff\xd8photo 5\xff\xd9")


def test_a_photo_that_failed_leaves_nothing_assumed_about_the_touchscreen(module, tmp_path):
    from lhp_pkg import headcam
    p = make_plugin(module, Rig(), tmp_path)
    p._screen_photo = b"\xff\xd8old\xff\xd9"
    p._headcam_get = lambda url, timeout: (500, b"busy")
    with pytest.raises(headcam.HeadcamError):
        p._screen_capture("http://screen.test:8080", 1.0, 2.0, 100.0, 8)
    assert p._screen_photo is None
