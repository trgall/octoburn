# coding=utf-8
"""The touchscreen link in the plugin: the commands, the wait for a tap on the touchscreen, the
push with its backup and read-back, the restore, and that none of it reaches the printer.

The touchscreen is the fake of screen_fake.py. The plugin's camera is the A350's head camera in
the frame with the Quick Swap Kit setting on (bed height 16.95, 10W focus offset 5.6), and the
fake touchscreen holds a calibration made before that setting, about 5 mm off.
"""
import json
import os
import time

import pytest

from helpers import Rig
from screen_fake import STORED, FakeScreen
from test_plugin import BridgeSender, make_plugin, module  # noqa: F401  (module is a fixture)
from test_screenlink import CAMERA
from lhp_pkg import grbl_bridge as gb
from lhp_pkg import screenlink as sl
from lhp_pkg.camera_model import CameraModel

COMMANDS = ("screen_read", "screen_calib_preview", "screen_calib_push", "screen_calib_restore")


@pytest.fixture
def screen():
    fake = FakeScreen()
    fake.auto_accept = True
    yield fake
    fake.close()


def linked(module, tmp_path, screen, camera=True, **values):
    rig = Rig()
    rig.machine.rotary = False
    p = make_plugin(module, rig, tmp_path)
    p._grbl = gb.Bridge(BridgeSender())
    p._settings.values.update(laser_modules="10W = 5.6, 0, 0", flat_bed_z=16.95, headcam_url=screen.url + "/")
    p._settings.values.update(values)
    p.SCREEN_ACCEPT_S, p.SCREEN_POLL_S = 3.0, 0.02
    if camera:
        model = CameraModel(**dict(CAMERA, e=CAMERA["e"] + 15.0, bed_ref=16.95, z_range=(45.0, 275.0)))
        p._save_json(os.path.join(module.CLOSEUP_DIR, module.CAMERA_MODEL_FILE), model.to_dict())
    return p, rig


def row(out, key):
    return next(r for r in out["rows"] if r["key"] == key)


def wait_for(p, state, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        out = p._api_screen_read({})
        if out["state"] == state:
            return out
        time.sleep(0.02)
    raise AssertionError("never %s: %s" % (state, out["state"]))


def backups(tmp_path):
    folder = os.path.join(str(tmp_path), sl.BACKUP_DIR)
    return sorted(os.listdir(folder)) if os.path.isdir(folder) else []


# -- the commands -----------------------------------------------------------------------------------

def test_the_commands_need_the_permission_that_changes_things(module, tmp_path, screen):
    p, rig = linked(module, tmp_path, screen)
    for name in COMMANDS:
        assert p.COMMAND_PERMISSIONS[name] == "PROBE" and callable(getattr(p, "_api_" + name)), name
    assert "headcam_url" in module.config_module.DEFAULTS         # the one address: no second setting for the link
    assert not [k for k in module.config_module.DEFAULTS if k.startswith("screen")]


def test_reading_compares_every_value_and_sends_the_printer_nothing(module, tmp_path, screen):
    p, rig = linked(module, tmp_path, screen)
    out = p._api_screen_read({})
    assert out["state"] == "linked" and out["message"] is None
    assert [r["key"] for r in out["rows"]] == ["focus", "origin", "camera", "homed", "head", "door", "thickness", "material"]
    focus = row(out, "focus")
    assert focus["screen"] == "Z22" and focus["octoburn"] == "Z22.55 (bed height 16.95 + 10W focus offset 5.6)"
    assert focus["tone"] == "good"
    camera = row(out, "camera")
    assert camera["tone"] == "check" and camera["verdict"].startswith("They differ by up to 4.8 mm at the bed")
    assert row(out, "origin")["screen"] == "none set" and row(out, "head")["screen"] == "10W laser"
    assert row(out, "thickness")["screen"] == "not readable from the touchscreen"
    assert rig.machine.sent == []                               # not one line to the printer
    assert screen.forbidden == [] and screen.current is None    # and the session was ended
    assert set(screen.paths()) == {("GET", "/api/request_10w_laser_camera_calibration"), ("POST", "/api/v1/connect"),
                                   ("GET", "/api/v1/status"), ("POST", "/api/v1/disconnect")}


def test_the_token_is_in_the_data_folder_and_in_no_answer_setting_or_log(module, tmp_path, screen, caplog):
    p, rig = linked(module, tmp_path, screen)
    with caplog.at_level("DEBUG"):
        out = p._api_screen_read({})
        pushed = p._api_screen_calib_push(dict(confirm=True))
    token = json.load(open(os.path.join(str(tmp_path), sl.TOKEN_FILE)))["token"]
    assert token.startswith("token-1-")
    for text in (json.dumps(out), json.dumps(pushed), json.dumps(p._settings.values, default=str), caplog.text,
                 "\n".join(p._log), json.dumps(p._status(), default=str)):
        assert token not in text


def test_the_first_read_waits_for_a_tap_on_the_touchscreen(module, tmp_path, screen):
    screen.auto_accept = False
    p, rig = linked(module, tmp_path, screen)
    first = p._api_screen_read({})
    assert first["state"] == "waiting" and first["message"].startswith("Accept the request on the touchscreen now: it shows a prompt.")
    assert row(first, "focus")["screen"] == "not read" and row(first, "camera")["tone"] == "check"   # needs no session
    again = p._api_screen_read({})
    assert again["state"] == "waiting" and screen.issued == 1   # the same request, not a second prompt
    screen.accept()
    out = wait_for(p, "linked")
    assert row(out, "focus")["screen"] == "Z22" and screen.issued == 1
    assert any("the request was accepted on the touchscreen" in line for line in p._log)
    # from then on the kept token is taken without a tap
    assert p._api_screen_read({})["state"] == "linked" and screen.issued == 1
    assert rig.machine.sent == [] and screen.forbidden == []


def test_a_request_nobody_accepts_ends_and_the_next_press_asks_again(module, tmp_path, screen):
    screen.auto_accept = False
    p, rig = linked(module, tmp_path, screen)
    p.SCREEN_ACCEPT_S = 0.2
    assert p._api_screen_read({})["state"] == "waiting"
    out = wait_for(p, "refused")
    assert out["message"].startswith("The request was not accepted on the touchscreen (refused there, or not answered in")
    assert out["message"].endswith("Press Read the touchscreen to ask again.")
    assert p._api_screen_read({})["state"] == "waiting" and screen.issued == 2


def test_a_request_refused_on_the_touchscreen_is_said(module, tmp_path, screen):
    screen.auto_accept = False
    p, rig = linked(module, tmp_path, screen)
    assert p._api_screen_read({})["state"] == "waiting"
    screen.refuse()                                             # 401 from now on
    assert wait_for(p, "refused")["rows"][0]["screen"] == "not read"


def test_a_token_the_touchscreen_has_dropped_is_asked_for_again(module, tmp_path, screen):
    p, rig = linked(module, tmp_path, screen)
    assert p._api_screen_read({})["state"] == "linked"
    screen.accepted.clear()
    screen.auto_accept = False                                  # the touchscreen was reset: the kept token is worth nothing
    assert p._api_screen_read({})["state"] == "waiting" and screen.issued == 2
    screen.accept()
    assert wait_for(p, "linked")["state"] == "linked"


def test_a_touchscreen_that_does_not_answer_is_a_sentence_not_a_failure(module, tmp_path, screen, monkeypatch):
    p, rig = linked(module, tmp_path, screen)
    url = screen.url
    screen.close()
    screen.close = lambda: None                                 # the fixture's close: already done
    for name, data in (("screen_read", {}), ("screen_calib_preview", {}), ("screen_calib_push", dict(confirm=True))):
        with pytest.raises(ValueError) as caught:
            getattr(p, "_api_" + name)(data)
        assert str(caught.value).startswith("the touchscreen at %s did not answer" % url), name
    # through the API it is a 400 with that sentence
    import types
    monkeypatch.setattr(module, "flask", types.SimpleNamespace(
        jsonify=lambda *a, **k: k or a[0], make_response=lambda body, code: (body, code), abort=lambda *a: a), raising=False)
    monkeypatch.setattr(p, "_allowed", lambda key: True)
    body, code = p.on_api_command("screen_read", {})
    assert code == 400 and body["error"].startswith("the touchscreen at ") and "Traceback" not in body["error"]
    assert backups(tmp_path) == [] and rig.machine.sent == []


def test_without_the_address_the_setting_is_named(module, tmp_path, screen):
    p, rig = linked(module, tmp_path, screen, headcam_url="")
    for name in COMMANDS[:3]:                                   # a restore first needs something saved
        with pytest.raises(ValueError, match="the touchscreen's address is not set: fill in Touchscreen address"):
            getattr(p, "_api_" + name)(dict(confirm=True))
    assert screen.requests == []


def test_the_touchscreen_is_not_read_or_written_while_a_job_runs(module, tmp_path, screen):
    p, rig = linked(module, tmp_path, screen)
    p._grbl.state = lambda: "Run"
    for name, what in (("screen_read", "read the touchscreen"), ("screen_calib_push", "push the camera calibration"),
                       ("screen_calib_restore", "restore the touchscreen's camera calibration")):
        with pytest.raises(ValueError, match="LightBurn is running a job or a jog: %s when it is idle" % what):
            getattr(p, "_api_" + name)(dict(confirm=True))
    assert screen.requests == []


# -- the camera calibration: preview ----------------------------------------------------------------

def test_the_preview_gives_both_sides_and_the_difference_per_corner(module, tmp_path, screen):
    p, rig = linked(module, tmp_path, screen)
    p._api_screen_read({})                                      # the machine's name comes with the link
    before = len(screen.requests)
    out = p._api_screen_calib_preview({})["preview"]
    assert screen.paths()[before:] == [("GET", "/api/request_10w_laser_camera_calibration")]      # a read, and no session
    assert out["error"] is None and out["machine"] == "A350" and out["pose"] == [232.0, 178.0, 290.0]
    assert out["screen"]["points"][2] == [670.72, 782.08] and out["screen"]["corners"] == out["octoburn"]["corners"]
    assert len(out["differences"]) == 4 and all(set(d) == {"px", "px_off", "mm", "mm_off"} for d in out["differences"])
    assert 10.0 < out["worst_px"] < 15.0 and 4.0 < out["worst_mm"] < 5.5 and out["tolerance_mm"] == 1.5
    assert out["note"].startswith("The touchscreen's photo is taken from Z290, 15 mm above the heights")
    assert out["backups"] == [] and out["octoburn_text"].startswith("in use since 20")


def test_the_preview_says_what_is_missing_on_octoburns_side(module, tmp_path, screen):
    p, rig = linked(module, tmp_path, screen, camera=False)
    out = p._api_screen_read({})
    assert out["preview"]["error"].startswith("OctoBurn has no camera calibration in use: calibrate the close-up camera first")
    assert row(out, "camera")["verdict"].startswith("Not compared: OctoBurn has no camera calibration in use")
    with pytest.raises(ValueError, match="OctoBurn has no camera calibration in use"):
        p._api_screen_calib_push(dict(confirm=True))
    assert backups(tmp_path) == [] and json.loads(screen.calibration) == STORED

    p, rig = linked(module, tmp_path, screen)                   # a camera, but the link was never made
    os.remove(os.path.join(str(tmp_path), sl.TOKEN_FILE))
    out = p._api_screen_calib_preview({})["preview"]
    assert out["error"].startswith("which Snapmaker this is has not been read from the touchscreen yet")
    p._settings.values["flat_bed_z"] = None
    assert "the Bed height is not set" in p._api_screen_calib_preview({})["preview"]["error"]


def test_a_camera_calibrated_in_another_travel_is_not_pushed(module, tmp_path, screen):
    p, rig = linked(module, tmp_path, screen)
    p._api_screen_read({})
    p._limits_read()                                            # the machine's travel as it is now
    model = CameraModel(**dict(CAMERA, frame=(347.0, 334.0)))   # calibrated before the kit setting
    p._save_json(os.path.join(module.CLOSEUP_DIR, module.CAMERA_MODEL_FILE), model.to_dict())
    p._camera_model = None
    out = p._api_screen_calib_preview({})["preview"]
    assert out["error"] and "the close-up camera was calibrated" in out["error"] and out["octoburn"] is None
    with pytest.raises(ValueError, match="the close-up camera was calibrated"):
        p._api_screen_calib_push(dict(confirm=True))
    assert json.loads(screen.calibration) == STORED and backups(tmp_path) == []


def test_with_none_on_the_touchscreen_the_square_under_the_camera_is_offered(module, tmp_path, screen):
    screen.calibration = None
    p, rig = linked(module, tmp_path, screen)
    out = p._api_screen_read({})
    assert row(out, "camera")["screen"] == "none stored" and out["preview"]["differences"] is None
    assert out["preview"]["octoburn"]["corners"] == [[123.0, 227.0], [223.0, 227.0], [223.0, 127.0], [123.0, 127.0]]
    pushed = p._api_screen_calib_push(dict(confirm=True))
    assert pushed["restorable"] is False and json.loads(screen.calibration)["corners"][0] == dict(x=123, y=227)
    with pytest.raises(ValueError, match="the touchscreen had no camera calibration then"):
        p._api_screen_calib_restore(dict(confirm=True, name=pushed["backup"]))


# -- the push and the restore -----------------------------------------------------------------------

def test_a_push_needs_confirm_and_nothing_is_sent_without_it(module, tmp_path, screen):
    p, rig = linked(module, tmp_path, screen)
    p._api_screen_read({})
    before = len(screen.requests)
    for data in ({}, dict(confirm=False), dict(confirm="yes"), dict(confirm=1)):
        with pytest.raises(ValueError, match="this replaces the camera calibration the touchscreen holds: send confirm: true"):
            p._api_screen_calib_push(data)
        with pytest.raises(ValueError, match="send confirm: true"):
            p._api_screen_calib_restore(data)
    assert len(screen.requests) == before and backups(tmp_path) == [] and json.loads(screen.calibration) == STORED


def test_a_push_saves_the_touchscreens_own_first_then_writes_and_reads_back(module, tmp_path, screen):
    p, rig = linked(module, tmp_path, screen)
    p._api_screen_read({})
    before = len(screen.requests)
    out = p._api_screen_calib_push(dict(confirm=True))
    assert screen.paths()[before:] == [("GET", "/api/request_10w_laser_camera_calibration"),
                                       ("POST", "/api/set_10w_laser_camera_calibration_matrix"),
                                       ("GET", "/api/request_10w_laser_camera_calibration")]
    # the backup: the touchscreen's own, under the time, written before the POST was sent
    assert backups(tmp_path) == [out["backup"]] and out["restorable"] is True
    kept = json.load(open(os.path.join(str(tmp_path), sl.BACKUP_DIR, out["backup"])))
    assert json.loads(kept["matrix"]) == STORED and kept["why"] == "before a push" and abs(kept["time"] - time.time()) < 60
    # what the touchscreen holds now: OctoBurn's points for the same corners
    now = json.loads(screen.calibration)
    assert now["corners"] == STORED["corners"] and now["points"] != STORED["points"]
    assert abs(now["points"][0]["x"] - 390.5) < 1.0 and abs(now["points"][0]["y"] - 503.8) < 1.0
    assert out["preview"]["worst_px"] < 0.02 and out["preview"]["worst_mm"] < 0.01      # read back: the two are one
    assert out["preview"]["backups"][0]["name"] == out["backup"]
    assert any("written to the touchscreen and read back" in line and out["backup"] in line for line in p._log)
    assert row(p._api_screen_read({}), "camera")["tone"] == "good"
    assert rig.machine.sent == [] and screen.forbidden == []


def test_a_backup_that_cannot_be_written_stops_the_push(module, tmp_path, screen):
    p, rig = linked(module, tmp_path, screen)
    p._api_screen_read({})
    open(os.path.join(str(tmp_path), sl.BACKUP_DIR), "w").write("a file where the folder should be")
    with pytest.raises(ValueError, match="the touchscreen's own calibration could not be saved first .*: nothing was sent"):
        p._api_screen_calib_push(dict(confirm=True))
    assert ("POST", "/api/set_10w_laser_camera_calibration_matrix") not in screen.paths()
    assert json.loads(screen.calibration) == STORED


def test_a_push_the_touchscreen_did_not_keep_is_reported_and_the_backup_stays(module, tmp_path, screen):
    p, rig = linked(module, tmp_path, screen)
    p._api_screen_read({})
    screen.drop_writes = True
    with pytest.raises(ValueError, match="the touchscreen does not hold what was sent"):
        p._api_screen_calib_push(dict(confirm=True))
    assert len(backups(tmp_path)) == 1


def test_a_restore_writes_the_saved_calibration_back_and_can_itself_be_undone(module, tmp_path, screen):
    p, rig = linked(module, tmp_path, screen)
    p._api_screen_read({})
    pushed = p._api_screen_calib_push(dict(confirm=True))
    mine = json.loads(screen.calibration)
    out = p._api_screen_calib_restore(dict(confirm=True))        # the newest saved one: what the push replaced
    assert out["restored"] == pushed["backup"] and out["changed"] is True and json.loads(screen.calibration) == STORED
    assert len(backups(tmp_path)) == 2 and out["backup"] in backups(tmp_path)
    assert any("was written back to the touchscreen and read back" in line for line in p._log)
    # the same one again: the touchscreen holds it already, nothing is sent
    before = len(screen.requests)
    same = p._api_screen_calib_restore(dict(confirm=True, name=pushed["backup"]))
    assert same["changed"] is False and screen.paths()[before:] == [("GET", "/api/request_10w_laser_camera_calibration")]
    # and what the restore replaced is itself saved: by name it comes back
    back = p._api_screen_calib_restore(dict(confirm=True, name=out["backup"]))
    assert back["changed"] is True and json.loads(screen.calibration) == mine
    with pytest.raises(ValueError, match="there is no saved touchscreen calibration called"):
        p._api_screen_calib_restore(dict(confirm=True, name="../../config.yaml"))
    with pytest.raises(ValueError, match="name must be the name of a saved calibration"):
        p._api_screen_calib_restore(dict(confirm=True, name=5))
    assert rig.machine.sent == [] and screen.forbidden == []


def test_a_restore_with_nothing_saved_says_so(module, tmp_path, screen):
    p, rig = linked(module, tmp_path, screen)
    with pytest.raises(ValueError, match="no touchscreen camera calibration has been saved yet"):
        p._api_screen_calib_restore(dict(confirm=True))
    assert screen.requests == []


def test_nothing_is_asked_of_the_touchscreen_by_the_status_or_at_startup(module, tmp_path, screen):
    p, rig = linked(module, tmp_path, screen)
    p._status()
    p._status_light()
    assert screen.requests == [] and not os.path.exists(os.path.join(str(tmp_path), sl.TOKEN_FILE))
