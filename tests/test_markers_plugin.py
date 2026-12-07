"""Finding printed markers through the plugin: the job, its files, its refusals and its safe end.

The fake touchscreen renders each photo from wherever the fake machine's head is, of a sheet
with four ArUco markers at known LightBurn corners (test_closeup_plugin's rig and camera).
"""
import json
import os

import pytest

np = pytest.importorskip("numpy")          # skipped, not a collection error, where numpy is not installed

from test_closeup_plugin import O, SceneScreen, _Sender, ready, true_model, wait
from test_plugin import _fake_tornado, module  # noqa: F401  (module is a fixture)
from lhp_pkg import markers as mk

RECT = (30.0, 40.0, 300.0, 320.0)         # the white sheet, LightBurn mm
DPM = 12.0
SIZE = 16.0
# id: (left, top) of each marker. With the head's X travel ending at 320 and the camera 60 mm to
# the -X side of the beam, marker 40 (centre X 273) cannot be centred: it is taken 13 mm off.
SHEET = {3: (50.0, 300.0), 8: (200.0, 290.0), 21: (60.0, 90.0), 40: (265.0, 80.0)}


def truth(i):
    left, top = SHEET[i]
    return np.array([[left, top], [left + SIZE, top], [left + SIZE, top - SIZE], [left, top - SIZE]])


_RASTER = {}


def sheet(ids=tuple(SHEET)):
    import cv2
    if ids not in _RASTER:
        dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
        img = np.full((int((RECT[3] - RECT[1]) * DPM), int((RECT[2] - RECT[0]) * DPM)), 255, np.uint8)
        n = int(SIZE * DPM)
        for i in ids:
            c, r = int((SHEET[i][0] - RECT[0]) * DPM), int((RECT[3] - SHEET[i][1]) * DPM)
            img[r:r + n, c:c + n] = cv2.aruco.generateImageMarker(dictionary, i, n)
        _RASTER[ids] = img
    return _RASTER[ids], dict(x0=RECT[0], y1=RECT[3], dpm=DPM)


class Blanking(SceneScreen):
    """The sheet's photos, except those blank(n, head) picks: a plain grey photo instead (glare,
    a hand in the way). n counts the photos from 0."""

    def __init__(self, machine, model, raster, rgeom, blank=lambda n, head: False, before=None):
        SceneScreen.__init__(self, machine, model, raster, rgeom)
        self.blank, self.before = blank, before

    def get(self, url, timeout):
        if "request_capture_photo" in url:
            n, head = len(self.requests), (self.machine.x, self.machine.y, self.machine.z)
            if self.before:
                self.before(n, head)
            if self.blank(n, head):
                from lhp_pkg import cvio
                self.requests.append(head)
                img = np.full((self.model.height, self.model.width, 3), 128, np.uint8)
                img[0, 0] = n % 256
                self.photo = cvio.encode(img, 95)
                return 200, b'{"status":true}'
        return SceneScreen.get(self, url, timeout)


def bed(module, tmp_path, ids=tuple(SHEET), rig=None, **screen):   # noqa: F811
    p, rig, _ = ready(module, tmp_path, rig=rig)
    raster, rgeom = sheet(ids)
    view = Blanking(rig.machine, true_model(), raster, rgeom, **screen)
    p._headcam_get = view.get
    return p, rig, view


def session_file(tmp_path, session, name):
    return os.path.join(str(tmp_path), "closeup", "markers", session, name)


def read(tmp_path, session, name):
    with open(session_file(tmp_path, session, name)) as handle:
        return json.load(handle)


@pytest.mark.slow
def test_the_markers_on_the_bed_are_found_and_reported_in_lightburn_millimetres(module, tmp_path):   # noqa: F811
    from lhp_pkg import grbl_bridge as gb
    p, rig, view = bed(module, tmp_path)
    p._grbl = gb.Bridge(_Sender())
    locked = []
    view.before = lambda n, head: locked.append((p._grbl.locked, p._held))
    rig.machine.sent.clear()
    out = p._api_markers_find(dict(clear=True))
    assert out["started"] is True and out["z"] == 150.0
    wait(p)
    assert p._last_error is None, p._last_error
    # one photo from the overview pose, then one over each marker from Z150
    assert view.requests[0] == (232.0, 178.0, 290.0) and len(view.requests) == 5
    assert all(r[2] == 150.0 for r in view.requests[1:])
    report = read(tmp_path, out["session"], "report.json")
    assert report["ok"] and report["refusals"] == [] and report["ids"] == [3, 8, 21, 40]
    assert report["missing"] == [] and report["skipped"] == [] and report["fit"] is None
    assert report["z"] == 150.0 and report["paper_h"] == 0.1 and report["session"] == out["session"]
    for row in report["markers"]:
        assert np.abs(np.array(row["corners"]) - truth(row["id"])).max() < 0.1
        assert np.allclose(row["sides"], SIZE, atol=0.1)
    # marker 40 was taken with the head at its X limit: flagged, not refused
    assert [row["clamped"] for row in report["markers"]] == [False, False, False, True]
    assert view.requests[4][0] == 320.0
    assert report["flags"] == ["marker 40 was seen 13 mm off the photo's centre"]
    # netcut's file, and the same through the API and the download
    seen = read(tmp_path, out["session"], "seen.json")
    assert [m["id"] for m in seen["markers"]] == [3, 8, 21, 40]
    assert all(np.abs(np.array(m["corners"]) - truth(m["id"])).max() < 0.1 for m in seen["markers"])
    last = p._api_markers_last({})
    assert last["seen"] == seen and last["report"]["session"] == out["session"]
    assert json.loads(p.markers_seen(out["session"]).body) == seen
    with pytest.raises(module.flask.Abort):
        p.markers_seen("../../closeup")
    st = p._status()["closeup"]["markers"]
    assert st["ok"] and st["ids"] == [3, 8, 21, 40] and st["session"] == out["session"] and st["seen"]
    assert st["flags"] == report["flags"] and st["refusals"] == [] and st["rms"] is None
    # the photos and where they were taken
    poses = read(tmp_path, out["session"], "poses.json")
    assert [s["file"] for s in poses["shots"]] == ["high_00.jpg", "000.jpg", "001.jpg", "002.jpg", "003.jpg"]
    assert [s["id"] for s in poses["shots"]] == [None, 3, 8, 21, 40] and poses["o"] == list(O)
    assert all(os.path.getsize(session_file(tmp_path, out["session"], s["file"])) > 10000 for s in poses["shots"])
    assert poses["model"]["f"] == true_model().f and poses["args"]["paper_h"] == 0.1
    # safe: beam off, never switched on, nothing below the close height, the head back up
    assert "M5" in rig.machine.sent
    assert not any(c.split()[0] in ("M3", "M4", "G1", "G2", "G3") for c in rig.machine.sent)
    assert min(rig.gcode_z_commands()) == 150.0 and rig.machine.z == 290.0
    assert locked and all(lock and held for lock, held in locked)
    assert p._grbl.locked is None and p._held is False
    kinds = [(m.get("type"), m.get("mode")) for m in p._plugin_manager.sent if m.get("mode") == "markers"]
    assert kinds[0] == ("started", "markers") and kinds[-1] == ("done", "markers")
    assert kinds.count(("progress", "markers")) == 5
    assert any("Markers: 4 markers found (3, 8, 21, 40)." in line for line in p._log), p._log[-3:]


@pytest.mark.slow
def test_a_marker_the_camera_cannot_reach_is_skipped_and_said_so(module, tmp_path):   # noqa: F811
    # the head's X travel ends at 200: marker 8 can only be seen 68 mm off-centre, marker 40 not at all
    p, rig, view = bed(module, tmp_path)
    rig.machine.xy_max = (200.0, 350.0)
    p._settings.values.update(headcam_x=180.0)
    out = p._api_markers_find(dict(clear=True))
    wait(p)
    assert p._last_error is None, p._last_error
    report = read(tmp_path, out["session"], "report.json")
    assert report["ok"] and report["ids"] == [3, 8, 21] and report["skipped"] == [40] and report["missing"] == []
    assert len(view.requests) == 4 and max(r[0] for r in view.requests) == 200.0
    assert "marker 8 was seen 68 mm off the photo's centre" in report["flags"]
    assert "marker 40 is 133 mm beyond what the camera can reach: not photographed" in report["flags"]
    for row in report["markers"]:
        assert np.abs(np.array(row["corners"]) - truth(row["id"])).max() < 0.1
    assert [m["id"] for m in read(tmp_path, out["session"], "seen.json")["markers"]] == [3, 8, 21]


@pytest.mark.slow
def test_a_second_high_photo_is_taken_when_the_first_shows_too_few(module, tmp_path):   # noqa: F811
    p, rig, view = bed(module, tmp_path, ids=(3, 8, 21), blank=lambda n, head: n == 0)
    out = p._api_markers_find(dict(clear=True))
    wait(p)
    assert p._last_error is None, p._last_error
    # the overview pose, then 70 mm along X to the side with more room
    assert view.requests[:2] == [(232.0, 178.0, 290.0), (162.0, 178.0, 290.0)] and len(view.requests) == 5
    poses = read(tmp_path, out["session"], "poses.json")
    assert [s["file"] for s in poses["shots"]][:3] == ["high_00.jpg", "high_01.jpg", "000.jpg"]
    assert poses["shots"][0]["found"] == [] and poses["shots"][1]["found"] == [3, 8, 21]
    assert read(tmp_path, out["session"], "report.json")["ids"] == [3, 8, 21]


@pytest.mark.slow
def test_only_the_markers_asked_for_are_photographed(module, tmp_path):   # noqa: F811
    p, rig, view = bed(module, tmp_path)
    out = p._api_markers_find(dict(clear=True, ids=[21, 3, 99], z=120, size={"3": 16, "21": 16.0}))
    wait(p)
    assert p._last_error is None, p._last_error
    # 99 is not on the bed: a second look for it, then the two that are there, from Z120
    assert [r[2] for r in view.requests] == [290.0, 290.0, 120.0, 120.0]
    report = read(tmp_path, out["session"], "report.json")
    assert report["ok"] and report["ids"] == [3, 21] and report["missing"] == [99] and report["z"] == 120.0
    assert report["flags"] == ["marker 99 was not seen in the overview photos"]
    assert min(rig.gcode_z_commands()) == 120.0


@pytest.mark.slow
def test_a_close_photo_without_its_marker_is_taken_once_more(module, tmp_path):   # noqa: F811
    # the first close photo (marker 3) is blank once; every photo over marker 8 (head X about 269) is blank
    p, rig, view = bed(module, tmp_path, blank=lambda n, head: n == 1 or (head[2] == 150.0 and 260 < head[0] < 280))
    out = p._api_markers_find(dict(clear=True))
    wait(p)
    assert p._last_error is None, p._last_error
    assert len(view.requests) == 1 + 4 + 2                         # each of the two again, after the others
    assert view.requests[5] == view.requests[1] and view.requests[6] == view.requests[2]
    report = read(tmp_path, out["session"], "report.json")
    assert report["ok"] and report["ids"] == [3, 21, 40] and report["missing"] == [8]
    assert "marker 8 was not found in its close photo" in report["flags"]


@pytest.mark.slow
def test_a_stretched_print_is_refused_against_its_layout_and_gives_netcut_nothing(module, tmp_path):   # noqa: F811
    p, rig, view = bed(module, tmp_path)
    # the design: this sheet before the printer stretched it 3 % across
    layout = dict((str(i), (truth(i) / (1.03, 1.0)).tolist()) for i in SHEET)
    out = p._api_markers_find(dict(clear=True, layout=layout))
    wait(p)
    assert p._last_error is None, p._last_error                    # the search worked: its answer is a refusal
    report = read(tmp_path, out["session"], "report.json")
    assert not report["ok"] and len(report["refusals"]) == 1 and "scale is 1.03" in report["refusals"][0]
    assert report["fit"]["scale_x"] == pytest.approx(1.03, abs=0.002) and report["fit"]["used"] == [3, 8, 21, 40]
    assert not os.path.exists(session_file(tmp_path, out["session"], "seen.json"))
    last = p._api_markers_last({})
    assert last["seen"] is None and last["report"]["ok"] is False
    st = p._status()["closeup"]["markers"]
    assert st["ok"] is False and st["seen"] is False and st["refusals"] == report["refusals"]
    assert st["scale_x"] == pytest.approx(1.03, abs=0.002) and st["rms"] < 0.1
    assert any("Markers refused: the print's scale" in line for line in p._log), p._log[-3:]
    with pytest.raises(module.flask.Abort):
        p.markers_seen(out["session"])


@pytest.mark.slow
def test_a_true_size_print_fits_its_layout(module, tmp_path):   # noqa: F811
    p, rig, view = bed(module, tmp_path)
    out = p._api_markers_find(dict(clear=True, layout=dict((str(i), truth(i).tolist()) for i in SHEET), fit="similarity"))
    wait(p)
    report = read(tmp_path, out["session"], "report.json")
    assert report["ok"] and report["fit"]["model"] == "similarity" and report["fit"]["rms"] < 0.05 and report["fit"]["scale_x"] == pytest.approx(1.0, abs=5e-4)
    st = p._status()["closeup"]["markers"]
    assert st["rms"] == report["fit"]["rms"] and st["scale_y"] == pytest.approx(1.0, abs=5e-4) and st["seen"]


def test_an_empty_bed_fails_plainly_and_lets_go_of_everything(module, tmp_path):   # noqa: F811
    from lhp_pkg import grbl_bridge as gb
    p, rig, view = bed(module, tmp_path, ids=())
    p._grbl = gb.Bridge(_Sender())
    out = p._api_markers_find(dict(clear=True))
    wait(p)
    assert "no marker was found in the overview photos" in p._last_error
    assert len(view.requests) == 2 and all(r[2] == 290.0 for r in view.requests)
    assert rig.machine.z == 290.0 and p._grbl.locked is None and p._held is False
    assert not os.path.exists(session_file(tmp_path, out["session"], "report.json"))
    assert p._status()["closeup"]["markers"] is None
    with pytest.raises(ValueError, match="no marker search"):
        p._api_markers_last({})
    assert any("Markers failed: no marker" in line for line in p._log), p._log[-3:]
    assert not any(c.split()[0] in ("M3", "M4") for c in rig.machine.sent)


# Not marked slow, though it takes a few seconds: the quick run keeps the tests of the lock-out.
def test_stop_during_the_search_raises_the_head_and_lets_lightburn_back_in(module, tmp_path):   # noqa: F811
    from lhp_pkg import grbl_bridge as gb
    p, rig, view = bed(module, tmp_path)
    p._grbl = gb.Bridge(_Sender())
    view.before = lambda n, head: p._api_abort({}) if n == 2 else None      # during the second close photo
    out = p._api_markers_find(dict(clear=True))
    wait(p)
    assert len(view.requests) <= 3 and rig.machine.z == 290.0
    assert p._grbl.locked is None and p._held is False and p._last_error is None
    assert not os.path.exists(session_file(tmp_path, out["session"], "report.json"))
    assert not os.path.exists(session_file(tmp_path, out["session"], "seen.json"))
    assert [m["message"] for m in p._plugin_manager.sent if m.get("type") == "aborted"] == ["Marker search stopped."]


@pytest.mark.parametrize("state,message", [
    ("printing", "busy"), ("bridge", "LightBurn"), ("offset", "work offset"), ("unhomed", "G28"),
    ("no model", "calibrate"), ("z low", "close height Z 100 is outside 110..200"),
    ("z high", "close height Z 250 is outside 110..200"), ("paper", "paper height"), ("fit", "affine or similarity"),
    ("dictionary", "unknown ArUco dictionary"), ("size", "size must be"), ("layout", "four corners"),
    ("ids", "list of marker ids")])
def test_a_marker_search_is_refused_before_anything_moves(module, tmp_path, state, message):   # noqa: F811
    from lhp_pkg import grbl_bridge as gb
    p, rig, view = ready(module, tmp_path, model=state != "no model")
    data = dict(clear=True)
    if state == "printing":
        p._printer.is_printing = lambda: True
    if state == "bridge":
        p._grbl = gb.Bridge(_Sender())
        p._grbl.lock_out("a test job")
    if state == "offset":
        rig.machine.shift = 0.5
    if state == "unhomed":
        p._homed = False
    data.update({"z low": dict(z=100), "z high": dict(z=250), "paper": dict(paper_h=-1), "fit": dict(fit="projective"),
                 "dictionary": dict(dictionary="DICT_NONE"), "size": dict(size=0),
                 "layout": dict(layout={"1": [[0, 0], [1, 0]]}), "ids": dict(ids=["a"])}.get(state, {}))
    rig.machine.sent.clear()
    with pytest.raises(ValueError, match=message):
        p._api_markers_find(data)
    assert not any(c.startswith(("G0", "G1")) for c in rig.machine.sent)
    assert view.requests == [] and not p._running() and p._held is False


def test_a_marker_search_needs_the_bed_declared_clear_and_says_how_tall_is_too_tall(module, tmp_path):   # noqa: F811
    # the head crosses the bed at the close height. Here the hood touches the bed at head Z
    # 13.6 + 8.6 - 10 = 12.2 and must stay 10 mm clear: at Z150 that leaves 127.8 mm
    p, rig, view = bed(module, tmp_path)
    rig.machine.sent.clear()
    for data in ({}, dict(clear="yes"), dict(clear=False)):
        with pytest.raises(ValueError, match="crosses the bed at Z150: press Find sheet markers and answer OK .* more than 127 mm high"):
            p._api_markers_find(data)
    with pytest.raises(ValueError, match="at Z120: .* more than 97 mm high"):
        p._api_markers_find(dict(z=120))
    # asking first (the tab's confirmation) moves nothing and takes no photo
    dry = p._api_markers_find(dict(dry=True))
    assert dry == dict(started=False, clear_height=127, z=150.0, overview=[232.0, 178.0, 290.0])
    assert p._api_markers_find(dict(dry=True, clear=True, z=110))["clear_height"] == 87
    assert not any(c.startswith(("G0", "G1")) for c in rig.machine.sent)
    assert view.requests == [] and not p._running() and p._held is False
    assert not os.path.exists(os.path.join(str(tmp_path), "closeup", "markers"))
    # the owner's machine: bed 31.95, focus offset 5.75, 2 mm under the module at focus
    from lhp_pkg import calibration, markers_job
    assert markers_job.clear_height(150.0, calibration.hood_touch_z(31.95, 5.75, 2.0), 10.0) == 104
    with pytest.raises(ValueError, match="minimum clearance"):
        markers_job.clear_height(110.0, 105.0, 10.0)


def test_a_second_marker_search_waits_for_the_first(module, tmp_path):   # noqa: F811
    p, rig, view = bed(module, tmp_path)
    p._api_markers_find(dict(clear=True))
    try:
        with pytest.raises(ValueError, match="running"):
            p._api_markers_find(dict(clear=True))
    finally:
        p._stop_job("test")
        wait(p)
    assert rig.machine.z == 290.0


def test_the_newest_search_is_the_one_reported(module, tmp_path):   # noqa: F811
    p, rig, view = bed(module, tmp_path)
    for name, ok in (("20261201-101010", True), ("20261203-090000", False), ("not a session", True)):
        p._save_json(os.path.join("closeup", "markers", name, "report.json"),
                     dict(session=name, ok=ok, ids=[1], refusals=[] if ok else ["no"], flags=[], fit=None))
    assert p._status()["closeup"]["markers"]["session"] == "20261203-090000"
    assert p._api_markers_last({})["report"]["ok"] is False
    assert mk.DICTIONARY == "DICT_4X4_250"
