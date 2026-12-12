# coding=utf-8
"""The touchscreen link: what the Snapmaker touchscreen keeps for itself, read and compared.

The touchscreen holds its own calibrations, apart from OctoBurn's: the laser's focus height on
the bare bed, a work origin, and the 10W camera's calibration that Luban's camera capture uses.
A job started from the touchscreen or from Luban uses those, never OctoBurn's. This module reads
them over the touchscreen's HTTP server (the one headcam.py asks for photos), lays them beside
OctoBurn's own, and can write OctoBurn's camera calibration to the touchscreen.

What is asked of the touchscreen, and nothing else (ALLOWED; every other path is refused here,
before anything is sent):

    POST /api/v1/connect                       form: token=<kept token>, or nothing
        200 {"token": ..., "series": "Snapmaker 2.0 A350", ...}; 403 while another program holds
        or awaits a session. A token the touchscreen has accepted before is accepted again
        without a tap; any other answer is a new token, which someone must accept on the screen.
    GET  /api/v1/status?token=                 200 JSON; 204 until the session is accepted on the
        screen; 401 when the session is gone (refused, or 5 s without a request).
    POST /api/v1/disconnect                    form: token=. Ends the session; the acceptance is kept.
    GET  /api/request_10w_laser_camera_calibration        no token. 200 {"points": [{x, y} x 4],
        "corners": [{x, y} x 4]}; 204 with none stored.
    POST /api/set_10w_laser_camera_calibration_matrix?matrix=<that JSON>   no token. 200.

None of these moves the head or switches the laser. The paths that do (a photo at a position,
the thickness measurement, running G-code, starting a job) are not in ALLOWED.

The camera calibration's meaning, worked out from the touchscreen's own calibration routine and
from how Luban uses the result, and checked against the head camera's model (docs/photogrammetry/
ARCHITECTURE.md, "The touchscreen link"):

- corners: four places in machine X, Y where the beam was when it burned the corners of a
  square on thin material on the bare bed, in the order back left, back right, front right,
  front left.
- points: where those four corners are in the photo the head camera takes from one fixed head
  position (PHOTO_POSE: on the A350 X232 Y178 Z290), in pixels of the upright 1024 x 1280 photo,
  x to the right and y down.
- Luban takes its one photo from the same position, raised by the material's thickness, and
  maps it to the bed with the perspective transform through those four pairs.

Plain Python; the plugin passes in the camera model and its own numbers.
"""
from __future__ import absolute_import

import json
import math
import os
import re
import time

from . import statefile

CONNECT = "/api/v1/connect"
DISCONNECT = "/api/v1/disconnect"
STATUS = "/api/v1/status"
CALIBRATION = "/api/request_10w_laser_camera_calibration"
SET_CALIBRATION = "/api/set_10w_laser_camera_calibration_matrix"
ALLOWED = frozenset([("POST", CONNECT), ("POST", DISCONNECT), ("GET", STATUS), ("GET", CALIBRATION),
                     ("POST", SET_CALIBRATION)])

TIMEOUT_S = 5.0                   # every request
MAX_BODY = 1 << 20                # no answer of the touchscreen's is near this
ACCEPT_S = 90.0                   # how long a request waits to be accepted on the touchscreen
POLL_S = 1.0                      # the touchscreen drops a session it has not heard from for 5 s
TOKEN_FILE = "screenlink_token.json"
BACKUP_DIR = "screenlink"
BACKUP_PREFIX = "screen_camera_calibration-"
BACKUPS_KEPT = 20

FOCUS_TOLERANCE = 1.0             # mm: the touchscreen keeps the focus height in whole millimetres
CAMERA_TOLERANCE = 1.5            # mm at the bed: a pixel is 0.35 mm there, and corners set by hand in Luban are no nearer than 1 mm
Z_BEYOND = 50.0                   # mm: how far past the calibrated heights the photo height may be

PHOTO_W, PHOTO_H = 1024, 1280
# Where the touchscreen and Luban put the head for the calibration photo, by machine: machine
# X, Y, Z as numbers, so with the Quick Swap Kit setting on they are another place than without.
PHOTO_POSE = {"A150": (155.0, 82.0, 150.0), "A250": (186.0, 130.0, 230.0), "A350": (232.0, 178.0, 290.0)}
SQUARE = {"A150": 80.0, "A250": 100.0, "A350": 100.0}       # the side of the square the touchscreen burns
LASER_HEADS = {"TOOLHEAD_LASER_1": "1.6W laser", "TOOLHEAD_LASER_2": "10W laser"}
HEADS = dict(LASER_HEADS, TOOLHEAD_3DPRINTING_1="3D printing", TOOLHEAD_CNC_1="CNC", unplugged="none fitted")
NOT_READABLE = "not readable from the touchscreen"
NOT_READ = "not read"


class ScreenError(ValueError):
    """The touchscreen did not answer, or answered what cannot be used. A sentence for the owner."""


class NotAllowed(ScreenError):
    """A request that is not in ALLOWED. Nothing was sent."""


# -- the address ------------------------------------------------------------------------------------

def base_url(setting):
    """The touchscreen's address from the Touchscreen address setting (headcam_url): scheme, host
    and port, nothing after. Raises ScreenError when it is not set or not an address."""
    from urllib.parse import urlsplit
    text = str(setting or "").strip()
    if not text:
        raise ScreenError("the touchscreen's address is not set: fill in Touchscreen address in the settings first "
                          "(for example http://touchscreen.example:8080)")
    parts = urlsplit(text)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ScreenError("the Touchscreen address in the settings must start with http:// and name the touchscreen")
    return "%s://%s" % (parts.scheme, parts.netloc)


# -- the HTTP client --------------------------------------------------------------------------------

def _send(method, url, body, timeout):
    """(status, bytes) of one request. Redirects are not followed and no proxy is used: the
    request goes to the address given or nowhere."""
    import urllib.error
    import urllib.request

    class _Stay(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _Stay)
    request = urllib.request.Request(url, data=body, method=method)
    if body is not None:
        request.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        response = opener.open(request, timeout=timeout)
        try:
            return response.getcode(), response.read(MAX_BODY)
        finally:
            response.close()
    except urllib.error.HTTPError as exception:
        try:
            return exception.code, exception.read(MAX_BODY)
        except Exception:                                    # noqa: BLE001
            return exception.code, b""


class ScreenClient(object):
    """Requests to the one configured touchscreen, and only the ones in ALLOWED."""

    def __init__(self, base, timeout=TIMEOUT_S, send=_send):
        self.base = base_url(base)
        self.timeout = float(timeout)
        self._send = send

    def request(self, method, path, query=None, form=None):
        """(status, bytes). Raises NotAllowed for anything not in ALLOWED (nothing is sent), and
        ScreenError when the touchscreen does not answer. The message never holds the token."""
        from urllib.parse import urlencode
        if (method, path) not in ALLOWED:
            raise NotAllowed("OctoBurn does not ask the touchscreen for %s %s: only its listed requests, none of "
                             "which moves the head or switches the laser" % (method, path))
        url = self.base + path + ("?" + urlencode(query) if query else "")
        body = None
        if method == "POST":
            body = urlencode(form).encode("ascii") if form else b""
        try:
            return self._send(method, url, body, self.timeout)
        except Exception as exception:                       # noqa: BLE001
            why = getattr(exception, "reason", None) or exception
            raise ScreenError("the touchscreen at %s did not answer (%s). Check that it is switched on, on the "
                              "network, and that Touchscreen address in the settings is right"
                              % (self.base, _no_token(str(why), query, form)))

    def json(self, method, path, query=None, form=None):
        """(status, parsed JSON or None)."""
        status, body = self.request(method, path, query, form)
        if status != 200 or not body.strip():
            return status, None
        try:
            return status, json.loads(body.decode("utf-8"))
        except ValueError:
            raise ScreenError("the touchscreen's answer to %s could not be read (it is not JSON)" % path)


def _no_token(text, *sent):
    for params in sent:
        token = (params or {}).get("token")
        if token:
            text = text.replace(str(token), "(token)")
    return text


# -- the token --------------------------------------------------------------------------------------

class TokenStore(object):
    """The session token the touchscreen gave, in a file of the plugin's data folder that only
    the plugin's user can read. Never a setting: settings are sent to every open page."""

    def __init__(self, path):
        self.path = path

    def load(self):
        try:
            with open(self.path, "r") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict) or not isinstance(data.get("token"), str) or not data["token"]:
            return {}
        return dict(token=data["token"], granted=bool(data.get("granted")), series=data.get("series"),
                    time=data.get("time"))

    def save(self, token, granted, series=None):
        statefile.write_json(self.path, dict(token=token, granted=bool(granted), series=series, time=time.time()))
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def forget(self):
        try:
            os.remove(self.path)
        except OSError:
            pass


# -- the session ------------------------------------------------------------------------------------

class Link(object):
    """A session with the touchscreen. open() asks for one with the kept token; the touchscreen
    takes a token it accepted before without a tap, and answers any other with a new token that
    someone must accept on the screen (wait() polls until then)."""

    def __init__(self, client, store):
        self.client = client
        self.store = store
        self.token = None

    def open(self):
        """("granted", status) or ("pending", None). The token is kept as soon as it is given."""
        kept = self.store.load()
        was = kept.get("token")
        status, data = self.client.json("POST", CONNECT, form=dict(token=was) if was else None)
        if status == 403:
            raise ScreenError("the touchscreen is busy with another connection (Luban, or a request that is still "
                              "waiting on its screen): close that one, then try again")
        token = (data or {}).get("token") if isinstance(data, dict) else None
        if status != 200 or not isinstance(token, str) or not token:
            raise ScreenError("the touchscreen did not give a session (HTTP %s)" % status)
        self.token = token
        series = data.get("series") if isinstance(data.get("series"), str) else None
        if token != was or series != kept.get("series"):
            self.store.save(token, granted=bool(kept.get("granted")) and token == was, series=series)
        return self.poll()

    def poll(self):
        """("granted", status), ("pending", None) or ("gone", None): one status request."""
        status, data = self.client.json("GET", STATUS, query=dict(token=self.token))
        if status == 200 and isinstance(data, dict):
            kept = self.store.load()
            if not kept.get("granted") or kept.get("token") != self.token:
                self.store.save(self.token, granted=True, series=kept.get("series"))
            return "granted", data
        if status == 204:
            return "pending", None
        if status == 401:
            return "gone", None
        raise ScreenError("the touchscreen answered the status request with HTTP %s" % status)

    def wait(self, timeout=ACCEPT_S, poll=POLL_S, clock=time.monotonic, sleep=time.sleep, stop=None):
        """Poll until the session is accepted: ("granted", status), ("refused", None) when the
        touchscreen dropped it, ("timeout", None) after timeout seconds or when stop() says so.
        It must poll more often than every 5 s, or the touchscreen drops the request."""
        deadline = clock() + timeout
        while True:
            state, data = self.poll()
            if state == "granted":
                return state, data
            if state == "gone":
                return "refused", None
            if clock() >= deadline or (stop is not None and stop()):
                return "timeout", None
            sleep(poll)

    def close(self):
        """End the session so that the touchscreen leaves its remote page at once. Best effort:
        it ends by itself 5 s after the last request."""
        if not self.token:
            return
        try:
            self.client.request("POST", DISCONNECT, form=dict(token=self.token))
        except ScreenError:
            pass


# -- the camera calibration: shape ------------------------------------------------------------------

def _pair(value, what):
    try:
        x, y = (value["x"], value["y"]) if isinstance(value, dict) else value
        x, y = float(x), float(y)
    except (TypeError, KeyError, ValueError):
        raise ScreenError("%s is not a pair of numbers x, y" % what)
    if not (math.isfinite(x) and math.isfinite(y)):
        raise ScreenError("%s is not a number" % what)
    return x, y


def clean_calibration(data):
    """dict(points=[(x, y)] * 4, corners=[(x, y)] * 4) from what the touchscreen stores, or raise
    ScreenError saying what is wrong with it."""
    if isinstance(data, (bytes, str)):
        try:
            data = json.loads(data.decode("utf-8") if isinstance(data, bytes) else data)
        except ValueError:
            raise ScreenError("the camera calibration is not JSON")
    if not isinstance(data, dict):
        raise ScreenError("the camera calibration is not a set of points and corners")
    out = {}
    for name in ("points", "corners"):
        values = data.get(name)
        if not isinstance(values, list) or len(values) != 4:
            raise ScreenError("the camera calibration does not hold four %s" % name)
        out[name] = [_pair(v, "one of its %s" % name) for v in values]
    for x, y in out["points"]:
        if not (0.0 <= x <= PHOTO_W and 0.0 <= y <= PHOTO_H):
            raise ScreenError("one of the camera calibration's points (%.0f, %.0f) is outside the %d x %d photo"
                              % (x, y, PHOTO_W, PHOTO_H))
    for name in ("points", "corners"):
        if abs(_area(out[name])) < 1.0:
            raise ScreenError("the camera calibration's four %s do not make a four-sided shape" % name)
    return out


def _area(quad):
    return 0.5 * sum(quad[i][0] * quad[(i + 1) % 4][1] - quad[(i + 1) % 4][0] * quad[i][1] for i in range(4))


def _number(value, places):
    value = round(float(value), places)
    return int(value) if value == int(value) else value


def matrix_text(calibration):
    """The text the touchscreen stores and Luban reads: {"points": [...], "corners": [...]}, pixels
    to 0.01 and millimetres to 0.001, no spaces. The touchscreen URL-decodes what it is sent once
    more than HTTP asks for, so the text holds no "%" and no "+" (no exponents)."""
    c = clean_calibration(calibration)
    data = dict(points=[dict(x=_number(x, 2), y=_number(y, 2)) for x, y in c["points"]],
                corners=[dict(x=_number(x, 3), y=_number(y, 3)) for x, y in c["corners"]])
    text = json.dumps(data, separators=(",", ":"))
    if "%" in text or "+" in text or re.search(r"\d[eE]", text):
        raise ScreenError("the camera calibration holds a number the touchscreen could misread")
    return text


def same_calibration(a, b, px=0.011, mm=0.0011):
    """Whether two calibrations are the same to what matrix_text keeps."""
    return (all(abs(p[i] - q[i]) <= px for p, q in zip(a["points"], b["points"]) for i in (0, 1))
            and all(abs(p[i] - q[i]) <= mm for p, q in zip(a["corners"], b["corners"]) for i in (0, 1)))


def read_calibration(client):
    """The touchscreen's stored 10W camera calibration (clean_calibration), or None with none stored."""
    status, body = client.request("GET", CALIBRATION)
    if status == 204 or (status == 200 and not body.strip()):
        return None
    if status != 200:
        raise ScreenError("the touchscreen answered the camera calibration request with HTTP %s" % status)
    return clean_calibration(body)


def write_calibration(client, calibration):
    """Write, read back and compare. Returns what the touchscreen holds afterwards; raises
    ScreenError (saying what it holds now) when that is not what was sent."""
    text = matrix_text(calibration)
    status, _ = client.request("POST", SET_CALIBRATION, query=dict(matrix=text))
    if status != 200:
        raise ScreenError("the touchscreen refused the camera calibration (HTTP %s): nothing was changed, as far as "
                          "it says" % status)
    try:
        now = read_calibration(client)
    except ScreenError as exception:
        raise ScreenError("the camera calibration was sent, but reading it back failed (%s): read the touchscreen "
                          "again before trusting it" % exception)
    if now is None or not same_calibration(now, clean_calibration(text)):
        raise ScreenError("the touchscreen does not hold what was sent: it holds %s. Restore the saved one, or "
                          "push again" % ("no camera calibration" if now is None else matrix_text(now)))
    return now


# -- the camera calibration: OctoBurn's own ---------------------------------------------------------

def machine_model(series):
    """"A350" from the touchscreen's "Snapmaker 2.0 A350", or None."""
    for name in PHOTO_POSE:
        if isinstance(series, str) and series.strip().upper().endswith(name):
            return name
    return None


def default_corners(pose, model, side):
    """A square of side mm in machine X, Y under the camera at pose, to whole millimetres, in
    the touchscreen's order: back left, back right, front right, front left."""
    cx, cy = round(pose[0] + model.t[0]), round(pose[1] + model.t[1])
    half = side / 2.0
    return [(cx - half, cy + half), (cx + half, cy + half), (cx + half, cy - half), (cx - half, cy - half)]


def own_points(model, pose, corners, d_bed=0.0, h=0.0):
    """Where the head camera's model puts the corners (machine X, Y of the beam, h above the
    bare bed) in the photo taken from pose: four (x, y) in pixels. Raises ScreenError when a
    corner is not in the photo."""
    try:
        px = model.project(pose, [(x, y, h) for x, y in corners], d_bed)
    except ValueError as exception:
        raise ScreenError(str(exception))
    points = [(float(u), float(v)) for u, v in px]
    for (u, v), (x, y) in zip(points, corners):
        if not (0.0 <= u <= PHOTO_W and 0.0 <= v <= PHOTO_H):
            raise ScreenError("the corner at machine X%.0f Y%.0f is not in the photo taken from X%.0f Y%.0f Z%.0f"
                              % (x, y, pose[0], pose[1], pose[2]))
    return points


def height_note(model, pose, d_bed=0.0):
    """None when the photo height is one the camera was calibrated at; a sentence when it is a
    little outside; raises ScreenError when it is more than Z_BEYOND outside."""
    if not model.z_range:
        return None
    z = pose[2] - d_bed
    low, high = model.z_range
    beyond = low - z if z < low else z - high if z > high else 0.0
    if beyond <= 0.0:
        return None
    if beyond > Z_BEYOND:
        raise ScreenError("the touchscreen's photo is taken from Z%.0f, and OctoBurn's camera calibration covers "
                          "Z%.0f to %.0f only: too far apart to work the points out" % (pose[2], low + d_bed, high + d_bed))
    return ("The touchscreen's photo is taken from Z%.0f, %.0f mm %s the heights OctoBurn's camera was calibrated at "
            "(Z%.0f to %.0f). The points are worked out from the same lens, a little less surely."
            % (pose[2], beyond, "below" if z < low else "above", low + d_bed, high + d_bed))


def differences(model, pose, screen, own, d_bed=0.0, h=0.0):
    """Per corner: how far the touchscreen's point is from OctoBurn's, in pixels (dx, dy, the
    distance) and in millimetres at the bed (the distance between the corner and the place the
    camera model says the touchscreen's point shows)."""
    seen = model.to_plane(pose, screen["points"], h, d_bed)
    out = []
    for i in range(4):
        dx, dy = screen["points"][i][0] - own["points"][i][0], screen["points"][i][1] - own["points"][i][1]
        mx, my = float(seen[i][0]) - screen["corners"][i][0], float(seen[i][1]) - screen["corners"][i][1]
        out.append(dict(px=[round(dx, 2), round(dy, 2)], px_off=round(math.hypot(dx, dy), 2),
                        mm=[round(mx, 3), round(my, 3)], mm_off=round(math.hypot(mx, my), 3)))
    return out


def as_lists(calibration):
    return None if calibration is None else dict(points=[[round(x, 2), round(y, 2)] for x, y in calibration["points"]],
                                                 corners=[[round(x, 3), round(y, 3)] for x, y in calibration["corners"]])


# -- the backups ------------------------------------------------------------------------------------

def backup_name(now=None):
    return BACKUP_PREFIX + time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + ".json"


def save_backup(folder, calibration, why, now=None):
    """Keep the touchscreen's calibration (None: it had none) in folder before it is replaced.
    Returns the file's name. Raises when it cannot be written: then nothing may be sent."""
    now = time.time() if now is None else now
    name, n = backup_name(now), 1
    while os.path.exists(os.path.join(folder, name)):        # two within a second
        n += 1
        name = backup_name(now)[:-5] + "-%d.json" % n
    statefile.write_json(os.path.join(folder, name), dict(time=now, why=why, calibration=as_lists(calibration),
                                                          matrix=None if calibration is None else matrix_text(calibration)))
    names = backups(folder)
    for old in names[BACKUPS_KEPT:]:
        try:
            os.remove(os.path.join(folder, old["name"]))
        except OSError:
            pass
    return name


def backups(folder):
    """The saved calibrations, newest first: dict(name, time, why, calibration or None)."""
    try:
        names = sorted((n for n in os.listdir(folder) if n.startswith(BACKUP_PREFIX) and n.endswith(".json")),
                       reverse=True)
    except OSError:
        return []
    out = []
    for name in names:
        try:
            with open(os.path.join(folder, name), "r") as handle:
                data = json.load(handle)
            out.append(dict(name=name, time=data.get("time"), why=data.get("why"),
                            calibration=data.get("calibration") if data.get("matrix") else None))
        except (OSError, ValueError, AttributeError):
            continue
    out.sort(key=lambda b: (b["time"] or 0, b["name"]), reverse=True)
    return out


def load_backup(folder, name=None):
    """(name, calibration) of the named backup, or of the newest that holds a calibration."""
    found = backups(folder)
    if name is not None:
        if os.path.basename(str(name)) != name or not any(b["name"] == name for b in found):
            raise ScreenError("there is no saved touchscreen calibration called %s" % name)
        found = [b for b in found if b["name"] == name]
    for b in found:
        if b["calibration"] is None:
            continue
        with open(os.path.join(folder, b["name"]), "r") as handle:
            return b["name"], clean_calibration(json.load(handle)["matrix"])
    raise ScreenError("that saved file says the touchscreen had no camera calibration then, and the touchscreen "
                      "has no way to take one away" if name is not None else
                      "no touchscreen camera calibration has been saved yet: one is saved each time OctoBurn's is pushed")


# -- the comparison ---------------------------------------------------------------------------------

def _row(key, label, screen, octoburn, verdict, tone="info"):
    return dict(key=key, label=label, screen=screen, octoburn=octoburn, verdict=verdict, tone=tone)


def _float(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def focus_row(status, own):
    """The laser's focus height on the bare bed. own: dict(focus=Z or None, focus_why, module)."""
    label = "Laser focus on the bare bed"
    mine = "Z%.2f (%s)" % (own["focus"], own.get("focus_from") or "bed height + focus offset") \
        if own.get("focus") is not None else "not known: %s" % (own.get("focus_why") or "set the bed height and the focus offset")
    if status is None:
        return _row("focus", label, NOT_READ, mine, "Accept the link on the touchscreen to read it.", "todo")
    theirs = _float(status.get("laserFocalLength"))
    if status.get("toolHead") not in LASER_HEADS or theirs is None:
        return _row("focus", label, "not given: the touchscreen gives it only with a laser fitted", mine,
                    "Read again with the laser fitted.", "todo")
    shown = "Z%g" % theirs
    if (status.get("moduleList") or {}).get("rotaryModule"):
        return _row("focus", label, shown + " (for the rotary module)", mine,
                    "Not compared: with the rotary module plugged in the touchscreen gives the focus above the "
                    "rotary module, not above the bed.", "info")
    if own.get("focus") is None:
        return _row("focus", label, shown, mine, "Not compared: OctoBurn's own is not known.", "todo")
    d = theirs - own["focus"]
    if abs(d) <= FOCUS_TOLERANCE:
        return _row("focus", label, shown, mine, "They agree: %.1f mm apart, and the touchscreen keeps whole "
                    "millimetres only." % abs(d), "good")
    return _row("focus", label, shown, mine,
                "They differ by %.1f mm. A laser job started from the touchscreen would focus %.1f mm too %s. "
                "OctoBurn's own jobs are not affected. To put the touchscreen right, run Touch Platform on it "
                "(its laser calibration)." % (abs(d), abs(d), "high" if d > 0 else "low"), "check")


def origin_row(status):
    label = "Work origin"
    mine = "OctoBurn uses none, and refuses a mode while one is set"
    if status is None:
        return _row("origin", label, NOT_READ, mine, "Accept the link on the touchscreen to read it.", "todo")
    offsets = [_float(status.get(k)) for k in ("offsetX", "offsetY", "offsetZ")]
    if any(v is None for v in offsets):
        return _row("origin", label, "not given", mine, "The touchscreen did not say.", "todo")
    if all(abs(v) < 0.005 for v in offsets):
        return _row("origin", label, "none set", mine, "Nothing in the way.", "good")
    return _row("origin", label, "set: X%g Y%g Z%g from the machine's own zero" % tuple(offsets), mine,
                "A work origin is set on the touchscreen. OctoBurn refuses its modes while it is active: home from "
                "OctoPrint (G28) to clear it. The touchscreen sets it again after its own Home.", "check")


def info_rows(status, own):
    """Homed, the head and the door: what each side says, no verdict to act on unless they differ."""
    out = []
    todo = "Accept the link on the touchscreen to read it."
    mine = "homed" if own.get("homed") else "not homed since the printer connected"
    if status is None:
        out.append(_row("homed", "Homed", NOT_READ, mine, todo, "todo"))
    else:
        theirs = bool(status.get("homed"))
        out.append(_row("homed", "Homed", "homed" if theirs else "not homed", mine,
                        "" if theirs == bool(own.get("homed")) else "They differ: OctoBurn only counts a home it has "
                        "seen since the printer connected.", "info"))
    mine = own.get("module") or "no laser module picked"
    if status is None:
        out.append(_row("head", "Head fitted", NOT_READ, mine, todo, "todo"))
    else:
        key = status.get("toolHead")
        out.append(_row("head", "Head fitted", HEADS.get(key, str(key)), mine, "", "info"))
    door = own.get("door")
    mine = {"open": "open", "closed": "shut", "none": "no enclosure"}.get(door, "not read lately")
    if status is None:
        out.append(_row("door", "Enclosure door", NOT_READ, mine, todo, "todo"))
    elif "isEnclosureDoorOpen" not in status:
        out.append(_row("door", "Enclosure door", "no enclosure", mine, "", "info"))
    else:
        out.append(_row("door", "Enclosure door", "open" if status.get("isEnclosureDoorOpen") else "shut", mine, "", "info"))
    return out


def camera_row(preview):
    """The 10W camera's calibration, from a preview (the plugin's _screen_preview) or its error."""
    label = "Camera calibration (Luban's camera capture)"
    if preview.get("error"):
        return _row("camera", label, preview.get("screen_text") or NOT_READ, preview.get("octoburn_text") or "not known",
                    "Not compared: %s." % str(preview["error"]).rstrip("."), "todo")
    if preview.get("screen") is None:
        return _row("camera", label, "none stored", preview["octoburn_text"],
                    "The touchscreen has no camera calibration: Luban's camera capture cannot place its photo. "
                    "OctoBurn's can be pushed to it (below).", "check")
    worst = preview["worst_mm"]
    if worst <= CAMERA_TOLERANCE:
        return _row("camera", label, "stored", preview["octoburn_text"],
                    "They agree: the corners are within %.1f mm at the bed." % worst, "good")
    return _row("camera", label, "stored", preview["octoburn_text"],
                "They differ by up to %.1f mm at the bed over the calibration square, and by more towards the edges. "
                "Luban's camera capture would show the work that far from where the laser burns. OctoBurn's own "
                "photos are not affected. OctoBurn's calibration can be pushed to the touchscreen (below)." % worst,
                "check")


def unreadable_rows(own):
    return [_row("thickness", "Thickness measurement (the red dot)", NOT_READABLE,
                 "calibrated" if own.get("dot") else "not calibrated",
                 "The touchscreen keeps its own and gives no way to read it.", "none"),
            _row("material", "Material thickness of the last job", NOT_READABLE,
                 "typed for each job", "The touchscreen gives no way to read it.", "none")]


def compare(status, preview, own):
    """The table: rows of dict(key, label, screen, octoburn, verdict, tone). status: the
    touchscreen's status, or None while the link is not accepted."""
    return [focus_row(status, own), origin_row(status), camera_row(preview)] + info_rows(status, own) + unreadable_rows(own)
