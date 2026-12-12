# coding=utf-8
"""The touchscreen link's own module: what it may ask the touchscreen, the session and its token,
the camera calibration's shape and meaning, and the comparison's verdicts.

The touchscreen is the fake of screen_fake.py, a real HTTP server on this machine. The camera is
the head camera as it was calibrated on the A350 before the Quick Swap Kit setting moved the
machine's Y and Z (CAMERA), and STORED is what that machine's touchscreen held then: a calibration
its own routine made, with two corners set by hand in Luban. That the camera model puts the four
corners within three pixels of the touchscreen's points is the proof of what the points mean.
"""
import json
import os
import stat

import pytest

from screen_fake import STORED, STATUS, FakeScreen
from lhp_pkg import screenlink as sl
from lhp_pkg.camera_model import CameraModel

CAMERA = dict(f=820.369, aspect=0.93869, cx=523.958, cy=633.780, k1=-0.024449, k2=0.032201,
              rvec=(-0.010576, 0.005435, 0.029979), t=(-59.082, -1.337), e=-10.757, bed_ref=31.95, z_range=(60.0, 290.0))
POSE = sl.PHOTO_POSE["A350"]
OWN = dict(focus=22.55, focus_from="bed height 16.95 + 10W focus offset 5.6", module="10W", homed=True, door="closed", dot=True)


@pytest.fixture
def screen():
    fake = FakeScreen()
    yield fake
    fake.close()


def link(screen, tmp_path):
    return sl.Link(sl.ScreenClient(screen.url, timeout=2.0), sl.TokenStore(os.path.join(str(tmp_path), sl.TOKEN_FILE)))


def old_frame():
    return CameraModel(**CAMERA)


def new_frame():
    """The same camera after the kit setting: every machine Z is 15 lower in number."""
    return CameraModel(**dict(CAMERA, e=CAMERA["e"] + 15.0, bed_ref=16.95, z_range=(45.0, 275.0)))


# -- what may be asked ------------------------------------------------------------------------------

def test_only_the_listed_requests_are_ever_sent(screen):
    client = sl.ScreenClient(screen.url)
    never = [("GET", "/api/request_capture_photo"), ("GET", "/api/request_Laser_Material_Thickness"),
             ("POST", "/api/v1/execute_code"), ("POST", "/api/v1/start_print"), ("POST", "/api/v1/prepare_print"),
             ("POST", "/api/v1/camera_take_photo"), ("POST", "/api/v1/override_laser_power"), ("POST", "/api/v1/enclosure"),
             ("POST", "/api/set_camera_calibration_matrix"), ("GET", "/api/v1/connect"), ("POST", "/api/v1/status"),
             ("GET", "/api/set_10w_laser_camera_calibration_matrix"), ("GET", "/api/v1/status/../execute_code"),
             ("GET", "/"), ("DELETE", "/api/v1/status")]
    for method, path in never:
        with pytest.raises(sl.NotAllowed, match="does not ask the touchscreen for"):
            client.request(method, path, query=dict(x=1))
    assert screen.requests == [] and screen.forbidden == []
    assert sl.ALLOWED == {("POST", "/api/v1/connect"), ("POST", "/api/v1/disconnect"), ("GET", "/api/v1/status"),
                          ("GET", "/api/request_10w_laser_camera_calibration"),
                          ("POST", "/api/set_10w_laser_camera_calibration_matrix")}
    for _, path in sl.ALLOWED:                                 # nothing that moves the head or fires
        assert not any(word in path.lower() for word in ("capture", "photo", "thickness", "execute", "print", "power", "upload"))


def test_the_address_is_the_settings_one_and_nothing_after_the_host():
    assert sl.base_url("http://touchscreen.example:8080/") == "http://touchscreen.example:8080"
    assert sl.base_url(" http://touchscreen.example:8080/api/v1/status?x=1 ") == "http://touchscreen.example:8080"
    with pytest.raises(sl.ScreenError, match="the touchscreen's address is not set: fill in Touchscreen address"):
        sl.base_url("")
    for bad in ("touchscreen.example:8080", "ftp://touchscreen.example", "http://"):
        with pytest.raises(sl.ScreenError, match="must start with http://"):
            sl.base_url(bad)


def test_a_redirect_to_another_host_is_not_followed():
    other, sent = FakeScreen(), []
    try:
        def send(method, url, body, timeout):
            sent.append(url)
            return sl._send(method, url, body, timeout)
        import http.server
        import threading

        class Redirect(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", other.url + "/api/request_capture_photo?index=0&x=1&y=1&z=1&feedRate=3000")
                self.send_header("Content-Length", "0")
                self.end_headers()

        server = http.server.HTTPServer(("127.0.0.1", 0), Redirect)
        thread = threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=0.02), daemon=True)
        thread.start()
        try:
            client = sl.ScreenClient("http://127.0.0.1:%d" % server.server_address[1], timeout=2.0, send=send)
            status, _ = client.request("GET", sl.CALIBRATION)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5.0)
        assert status == 302 and len(sent) == 1 and other.requests == []
    finally:
        other.close()


def test_a_touchscreen_that_is_not_there_is_said_in_a_sentence_without_the_token():
    spare = FakeScreen()
    url = spare.url
    spare.close()                                               # nothing listens there any more
    client = sl.ScreenClient(url, timeout=1.0)
    with pytest.raises(sl.ScreenError) as caught:
        client.request("GET", sl.STATUS, query=dict(token="secret-token-123"))
    said = str(caught.value)
    assert said.startswith("the touchscreen at %s did not answer (" % url)
    assert "Check that it is switched on, on the network, and that Touchscreen address in the settings is right" in said
    assert "secret-token-123" not in said and "Traceback" not in said
    assert isinstance(caught.value, ValueError)                 # the API answers it as a refusal, not a failure


def test_every_request_has_a_timeout():
    seen = []
    client = sl.ScreenClient("http://touchscreen.example:8080", send=lambda m, u, b, timeout: seen.append(timeout) or (200, b"{}"))
    client.request("GET", sl.CALIBRATION)
    client.request("POST", sl.CONNECT)
    assert seen == [sl.TIMEOUT_S, sl.TIMEOUT_S] and 0 < sl.TIMEOUT_S <= 10


# -- the session and its token ----------------------------------------------------------------------

def test_the_first_request_waits_for_a_tap_and_the_token_is_kept_in_a_private_file(screen, tmp_path):
    lk = link(screen, tmp_path)
    assert lk.open() == ("pending", None)                       # 204: nobody has accepted it yet
    path = os.path.join(str(tmp_path), sl.TOKEN_FILE)
    kept = json.load(open(path))
    assert kept["token"] == screen.current and kept["granted"] is False and kept["series"] == "Snapmaker 2.0 A350"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert lk.poll() == ("pending", None)
    screen.accept()
    state, status = lk.poll()
    assert state == "granted" and status["laserFocalLength"] == 22
    assert json.load(open(path))["granted"] is True
    lk.close()
    assert screen.current is None and screen.paths()[-1] == ("POST", "/api/v1/disconnect")
    assert screen.requests[0][3] == {} and screen.requests[-1][3] == dict(token=kept["token"])   # the token goes as a form
    assert screen.forbidden == []


def test_an_accepted_token_is_used_again_without_a_tap(screen, tmp_path):
    screen.auto_accept = True
    first = link(screen, tmp_path)
    assert first.open()[0] == "granted"
    first.close()
    again = link(screen, tmp_path)
    state, status = again.open()
    assert state == "granted" and status["homed"] is True
    assert again.token == first.token and screen.issued == 1
    assert screen.requests[-2][:2] == ("POST", "/api/v1/connect") and screen.requests[-2][3] == dict(token=first.token)


def test_a_token_the_touchscreen_has_forgotten_is_asked_for_again(screen, tmp_path):
    screen.auto_accept = True
    first = link(screen, tmp_path)
    first.open()
    first.close()
    screen.accepted.clear()                                     # the touchscreen was reset
    screen.auto_accept = False
    again = link(screen, tmp_path)
    assert again.open() == ("pending", None)                    # a new token: it must be accepted on the screen
    kept = json.load(open(os.path.join(str(tmp_path), sl.TOKEN_FILE)))
    assert again.token != first.token and kept["token"] == again.token and kept["granted"] is False


def test_a_session_that_has_expired_answers_401_and_waiting_ends_as_refused(screen, tmp_path):
    lk = link(screen, tmp_path)
    lk.open()
    screen.refuse()                                             # 401 from now on
    assert lk.poll() == ("gone", None)
    assert lk.wait(timeout=5.0, poll=0.0) == ("refused", None)


def test_waiting_polls_until_the_tap_and_gives_up_after_its_time(screen, tmp_path):
    lk = link(screen, tmp_path)
    lk.open()
    polls = []

    def sleep(seconds):
        polls.append(seconds)
        if len(polls) == 3:
            screen.accept()
    state, status = lk.wait(timeout=30.0, poll=1.0, sleep=sleep)
    assert state == "granted" and status["toolHead"] == "TOOLHEAD_LASER_2" and polls == [1.0, 1.0, 1.0]
    assert sl.POLL_S < 5.0                                      # the touchscreen drops a request it has not heard from for 5 s

    screen.accepted.clear()
    now = [0.0]
    assert lk.wait(timeout=10.0, poll=1.0, clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s)) == ("timeout", None)
    assert lk.wait(timeout=10.0, poll=1.0, sleep=lambda s: None, stop=lambda: True) == ("timeout", None)


def test_a_touchscreen_busy_with_another_program_is_said(screen, tmp_path):
    screen.busy = True
    with pytest.raises(sl.ScreenError, match="busy with another connection \\(Luban, or a request that is still waiting"):
        link(screen, tmp_path).open()


def test_a_damaged_token_file_is_no_token(tmp_path):
    path = os.path.join(str(tmp_path), sl.TOKEN_FILE)
    store = sl.TokenStore(path)
    assert store.load() == {}
    for text in ("{", "[]", '{"token": 5}', '{"token": ""}'):
        open(path, "w").write(text)
        assert store.load() == {}
    store.save("abc", True, "Snapmaker 2.0 A350")
    assert store.load()["token"] == "abc" and store.load()["granted"] is True
    store.forget()
    assert store.load() == {} and not os.path.exists(path)


# -- the camera calibration: shape and wire format --------------------------------------------------

def test_the_stored_calibration_is_read_as_four_points_and_four_corners(screen):
    c = sl.read_calibration(sl.ScreenClient(screen.url))
    assert c["points"] == [(382.0, 496.0), (676.0, 504.0), (670.72, 782.08), (373.76, 769.28)]
    assert c["corners"] == [(122.0, 228.0), (222.0, 228.0), (222.0, 128.0), (122.0, 128.0)]
    screen.calibration = None
    assert sl.read_calibration(sl.ScreenClient(screen.url)) is None        # 204: none stored


@pytest.mark.parametrize("bad, why", [
    (b"not json", "is not JSON"),
    ([1, 2], "is not a set of points and corners"),
    (dict(points=STORED["points"]), "does not hold four corners"),
    (dict(STORED, points=STORED["points"][:3]), "does not hold four points"),
    (dict(STORED, points=[dict(x=1, y="a")] * 4), "one of its points is not a pair of numbers x, y"),
    (dict(STORED, points=[dict(x=float("nan"), y=1)] * 4), "one of its points is not a number"),
    (dict(STORED, points=[dict(x=2000, y=1)] * 4), r"\(2000, 1\) is outside the 1024 x 1280 photo"),
    (dict(STORED, corners=[dict(x=1, y=1)] * 4), "four corners do not make a four-sided shape"),
])
def test_a_calibration_of_the_wrong_shape_is_refused_with_the_reason(bad, why):
    with pytest.raises(sl.ScreenError, match=why):
        sl.clean_calibration(bad)


def test_what_is_written_is_the_text_the_touchscreen_stores_and_it_survives_a_second_url_decode():
    text = sl.matrix_text(dict(points=[(390.4712, 503.7849), (668.36, 511.75), (660.68, 772.9), (381.0, 764.4)],
                               corners=[(122, 228), (222.0, 228.0), (222, 128), (122, 128)]))
    assert text == ('{"points":[{"x":390.47,"y":503.78},{"x":668.36,"y":511.75},{"x":660.68,"y":772.9},{"x":381,"y":764.4}],'
                    '"corners":[{"x":122,"y":228},{"x":222,"y":228},{"x":222,"y":128},{"x":122,"y":128}]}')
    from urllib.parse import unquote_plus
    assert unquote_plus(text) == text and "%" not in text and "+" not in text and " " not in text
    assert sl.clean_calibration(text) == sl.clean_calibration(json.loads(text))


def test_a_write_is_one_post_with_the_matrix_in_the_query_then_a_read_back(screen):
    client = sl.ScreenClient(screen.url)
    new = dict(points=[(390.47, 503.78), (668.36, 511.75), (660.68, 772.91), (381.79, 764.4)], corners=sl.clean_calibration(STORED)["corners"])
    now = sl.write_calibration(client, new)
    assert sl.same_calibration(now, new)
    assert screen.paths() == [("POST", "/api/set_10w_laser_camera_calibration_matrix"),
                              ("GET", "/api/request_10w_laser_camera_calibration")]
    method, path, query, form = screen.requests[0]
    assert set(query) == {"matrix"} and form == {} and json.loads(query["matrix"]) == json.loads(sl.matrix_text(new))
    assert json.loads(screen.calibration)["points"][0] == dict(x=390.47, y=503.78)


def test_a_write_the_touchscreen_did_not_keep_is_found_by_the_read_back(screen):
    client = sl.ScreenClient(screen.url)
    new = dict(points=[(390.0, 503.0), (668.0, 511.0), (660.0, 772.0), (381.0, 764.0)], corners=sl.clean_calibration(STORED)["corners"])
    screen.drop_writes = True
    with pytest.raises(sl.ScreenError, match="the touchscreen does not hold what was sent: it holds .*\"x\":382"):
        sl.write_calibration(client, new)
    screen.refuse_writes = True
    with pytest.raises(sl.ScreenError, match="the touchscreen refused the camera calibration \\(HTTP 500\\)"):
        sl.write_calibration(client, new)


# -- the camera calibration: what the points mean ---------------------------------------------------

def test_the_camera_model_puts_the_corners_where_the_touchscreen_found_them():
    """The check of the meaning: the photo is the upright 1024 x 1280 one from X232 Y178 Z290, the
    corners are the beam's machine X, Y on the bare bed, in the touchscreen's order."""
    stored = sl.clean_calibration(STORED)
    own = dict(points=sl.own_points(old_frame(), POSE, stored["corners"]), corners=stored["corners"])
    diffs = sl.differences(old_frame(), POSE, stored, own)
    assert max(d["px_off"] for d in diffs) < 3.0                # 2.9 px at the worst corner, one set by hand in Luban
    assert max(d["mm_off"] for d in diffs) < 1.1 and sl.height_note(old_frame(), POSE) is None
    # the wrong reading of any part of it is tens of pixels off, not three
    for wrong in ([stored["corners"][i] for i in (3, 2, 1, 0)],                       # front and back swapped
                  [(x + 59.0, y) for x, y in stored["corners"]],                      # the camera's place, not the beam's
                  [(y, x) for x, y in stored["corners"]]):
        try:
            px = sl.own_points(old_frame(), POSE, wrong)
        except sl.ScreenError:
            continue                                            # not even in the photo
        assert max(abs(p[i] - q[i]) for p, q in zip(px, stored["points"]) for i in (0, 1)) > 30.0


def test_a_calibration_made_before_the_kit_setting_is_five_millimetres_off_after_it():
    """The touchscreen's photo position is the same numbers with the kit setting on, so the head is
    15 mm higher and the photo's scale is 5 % smaller: the old calibration no longer fits."""
    stored = sl.clean_calibration(STORED)
    model = new_frame()
    d_bed = 16.95 - model.bed_ref
    own = dict(points=sl.own_points(model, POSE, stored["corners"], d_bed), corners=stored["corners"])
    diffs = sl.differences(model, POSE, stored, own, d_bed)
    assert 10.0 < max(d["px_off"] for d in diffs) < 15.0 and 3.0 < min(d["mm_off"] for d in diffs)
    assert max(d["mm_off"] for d in diffs) < 5.5
    # the new points are the old ones drawn in towards the middle of the square
    cx = sum(p[0] for p in stored["points"]) / 4.0
    assert all(abs(o[0] - cx) < abs(s[0] - cx) for o, s in zip(own["points"], stored["points"]))
    assert sl.height_note(model, POSE, d_bed) == (
        "The touchscreen's photo is taken from Z290, 15 mm above the heights OctoBurn's camera was calibrated at "
        "(Z45 to 275). The points are worked out from the same lens, a little less surely.")


def test_a_photo_height_far_from_the_calibrated_ones_is_refused():
    model = CameraModel(**dict(CAMERA, z_range=(60.0, 200.0)))
    with pytest.raises(sl.ScreenError, match="taken from Z290, and OctoBurn's camera calibration covers Z60 to 200 only"):
        sl.height_note(model, POSE)
    assert sl.Z_BEYOND == 50.0


def test_a_corner_outside_the_photo_is_refused():
    with pytest.raises(sl.ScreenError, match="the corner at machine X900 Y228 is not in the photo taken from X232 Y178 Z290"):
        sl.own_points(old_frame(), POSE, [(900.0, 228.0), (222.0, 228.0), (222.0, 128.0), (122.0, 128.0)])


def test_with_nothing_on_the_touchscreen_the_square_is_the_one_under_the_camera():
    corners = sl.default_corners(POSE, old_frame(), sl.SQUARE["A350"])
    assert corners == [(123.0, 227.0), (223.0, 227.0), (223.0, 127.0), (123.0, 127.0)]     # back left first, as the touchscreen's
    px = sl.own_points(old_frame(), POSE, corners)
    assert px[0][0] < px[1][0] and px[0][1] < px[3][1]          # back left is up and to the left in the photo


def test_the_machine_is_told_from_what_the_touchscreen_calls_itself():
    assert sl.machine_model("Snapmaker 2.0 A350") == "A350" and sl.machine_model("Snapmaker 2.0 A250") == "A250"
    assert sl.machine_model("Unknown") is None and sl.machine_model(None) is None


# -- the backups ------------------------------------------------------------------------------------

def test_a_backup_is_a_file_under_its_time_and_the_newest_is_the_one_restored(tmp_path):
    folder = os.path.join(str(tmp_path), sl.BACKUP_DIR)
    stored = sl.clean_calibration(STORED)
    first = sl.save_backup(folder, stored, "before a push", now=1796700000.0)
    other = dict(stored, points=[(x + 5.0, y) for x, y in stored["points"]])
    second = sl.save_backup(folder, other, "before a restore", now=1796700100.0)
    twin = sl.save_backup(folder, other, "before a push", now=1796700100.0)       # the same second: another name
    assert first.startswith("screen_camera_calibration-") and first.endswith(".json") and len({first, second, twin}) == 3
    names = [b["name"] for b in sl.backups(folder)]
    assert names[-1] == first and set(names[:2]) == {second, twin}
    assert sl.load_backup(folder, first) == (first, stored)
    assert sl.load_backup(folder)[1] == other
    with pytest.raises(sl.ScreenError, match="there is no saved touchscreen calibration called"):
        sl.load_backup(folder, "../" + first)
    with pytest.raises(sl.ScreenError, match="there is no saved touchscreen calibration called nothing.json"):
        sl.load_backup(folder, "nothing.json")


def test_a_backup_of_no_calibration_cannot_be_restored(tmp_path):
    folder = os.path.join(str(tmp_path), sl.BACKUP_DIR)
    with pytest.raises(sl.ScreenError, match="no touchscreen camera calibration has been saved yet"):
        sl.load_backup(folder)
    name = sl.save_backup(folder, None, "before a push", now=1796700000.0)
    assert sl.backups(folder)[0]["calibration"] is None
    with pytest.raises(sl.ScreenError, match="the touchscreen had no camera calibration then"):
        sl.load_backup(folder, name)


def test_only_the_newest_backups_are_kept(tmp_path):
    folder = os.path.join(str(tmp_path), sl.BACKUP_DIR)
    for i in range(sl.BACKUPS_KEPT + 3):
        sl.save_backup(folder, sl.clean_calibration(STORED), "before a push", now=1796700000.0 + 60 * i)
    found = sl.backups(folder)
    assert len(found) == sl.BACKUPS_KEPT and found[0]["time"] == 1796700000.0 + 60 * (sl.BACKUPS_KEPT + 2)


# -- the comparison ---------------------------------------------------------------------------------

def row(rows, key):
    return next(r for r in rows if r["key"] == key)


def preview(**over):
    return dict(dict(error=None, screen={}, worst_mm=0.6, octoburn_text="in use since 2026-12-07", screen_text="stored"), **over)


def test_a_focus_within_a_millimetre_agrees_because_the_touchscreen_keeps_whole_millimetres():
    for theirs in (22, 23, 21.6, 23.5):
        r = sl.focus_row(dict(STATUS, laserFocalLength=theirs), OWN)
        assert r["tone"] == "good" and r["verdict"].startswith("They agree: %.1f mm apart" % abs(theirs - 22.55)), theirs
        assert "the touchscreen keeps whole millimetres only" in r["verdict"]
    assert r["screen"] == "Z23.5" and r["octoburn"] == "Z22.55 (bed height 16.95 + 10W focus offset 5.6)"
    assert sl.FOCUS_TOLERANCE == 1.0


def test_a_focus_more_than_a_millimetre_off_says_what_a_touchscreen_job_would_do_and_the_fix():
    high = sl.focus_row(dict(STATUS, laserFocalLength=37), OWN)
    assert high["tone"] == "check" and high["verdict"] == (
        "They differ by 14.4 mm. A laser job started from the touchscreen would focus 14.4 mm too high. OctoBurn's own jobs "
        "are not affected. To put the touchscreen right, run Touch Platform on it (its laser calibration).")
    low = sl.focus_row(dict(STATUS, laserFocalLength=21), OWN)
    assert low["tone"] == "check" and "would focus 1.6 mm too low" in low["verdict"]
    assert sl.focus_row(dict(STATUS, laserFocalLength=21.5), OWN)["tone"] == "check"        # 1.05 mm: past the whole millimetre


def test_a_focus_that_cannot_be_compared_says_why():
    assert sl.focus_row(None, OWN)["screen"] == "not read"
    no_laser = sl.focus_row(dict(STATUS, toolHead="TOOLHEAD_3DPRINTING_1"), OWN)
    assert no_laser["tone"] == "todo" and "only with a laser fitted" in no_laser["screen"]
    rotary = sl.focus_row(dict(STATUS, laserFocalLength=115, moduleList=dict(rotaryModule=True)), OWN)
    assert rotary["tone"] == "info" and rotary["verdict"].startswith("Not compared: with the rotary module plugged in")
    unknown = sl.focus_row(dict(STATUS), dict(OWN, focus=None, focus_why="the Bed height is not set (Settings > OctoBurn)"))
    assert unknown["octoburn"] == "not known: the Bed height is not set (Settings > OctoBurn)" and unknown["tone"] == "todo"


def test_a_work_origin_on_the_touchscreen_is_said_with_what_octoburn_does_about_it():
    assert sl.origin_row(dict(STATUS))["tone"] == "good" and sl.origin_row(dict(STATUS))["screen"] == "none set"
    r = sl.origin_row(dict(STATUS, offsetX=-5.4, offsetY=-5.7, offsetZ=-37.7))
    assert r["tone"] == "check" and r["screen"] == "set: X-5.4 Y-5.7 Z-37.7 from the machine's own zero"
    assert "OctoBurn refuses its modes while it is active: home from OctoPrint (G28) to clear it." in r["verdict"]
    assert sl.origin_row(dict(STATUS, offsetZ=0.3))["tone"] == "check"
    assert sl.origin_row(dict(homed=True))["screen"] == "not given"


def test_the_camera_row_agrees_differs_or_says_why_not():
    assert sl.camera_row(preview())["verdict"] == "They agree: the corners are within 0.6 mm at the bed."
    off = sl.camera_row(preview(worst_mm=4.8))
    assert off["tone"] == "check" and off["verdict"].startswith("They differ by up to 4.8 mm at the bed over the calibration square")
    assert "Luban's camera capture would show the work that far from where the laser burns." in off["verdict"]
    assert "can be pushed to the touchscreen (below)" in off["verdict"]
    none = sl.camera_row(preview(screen=None, worst_mm=None))
    assert none["screen"] == "none stored" and none["tone"] == "check"
    err = sl.camera_row(preview(error="OctoBurn has no camera calibration in use.", octoburn_text="no calibration in use"))
    assert err["verdict"] == "Not compared: OctoBurn has no camera calibration in use." and err["tone"] == "todo"


def test_the_table_has_every_row_and_what_cannot_be_read_is_said_not_left_out():
    rows = sl.compare(dict(STATUS, isEnclosureDoorOpen=True), preview(), OWN)
    assert [r["key"] for r in rows] == ["focus", "origin", "camera", "homed", "head", "door", "thickness", "material"]
    assert all(set(r) == {"key", "label", "screen", "octoburn", "verdict", "tone"} for r in rows)
    assert row(rows, "thickness")["screen"] == row(rows, "material")["screen"] == "not readable from the touchscreen"
    assert row(rows, "thickness")["octoburn"] == "calibrated" and row(rows, "thickness")["tone"] == "none"
    assert row(rows, "head")["screen"] == "10W laser" and row(rows, "head")["octoburn"] == "10W"
    assert row(rows, "door")["screen"] == "open" and row(rows, "door")["octoburn"] == "shut"
    assert row(rows, "homed")["screen"] == "homed" and row(rows, "homed")["verdict"] == ""
    differ = row(sl.compare(dict(STATUS, homed=False), preview(), OWN), "homed")
    assert differ["verdict"].startswith("They differ: OctoBurn only counts a home it has seen")


def test_before_the_link_is_accepted_the_rows_say_not_read_and_the_camera_row_still_answers():
    rows = sl.compare(None, preview(), OWN)
    for key in ("focus", "origin", "homed", "head", "door"):
        assert row(rows, key)["screen"] == "not read" and row(rows, key)["tone"] == "todo", key
        assert row(rows, key)["verdict"] == "Accept the link on the touchscreen to read it."
    assert row(rows, "camera")["tone"] == "good"
