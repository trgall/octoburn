"""Who may ask for what: the plugin's routes and API commands against the permissions.

OctoPrint's own login check is off for the plugin's routes, because LightBurn's network camera
cannot log in, so each route that is not LightBurn's must check the VIEW permission itself.
The stubs in test_plugin allow everything; here the permissions are switched off one at a time.
"""
import asyncio
import os
import re
import sys
import types

import pytest

from helpers import Rig
from test_plugin import _fake_tornado, make_plugin, module  # noqa: F401  (module is a fixture)

ROOT = os.path.join(os.path.dirname(__file__), os.pardir)
OPEN = {"/headcam.jpg", "/closeup.jpg", "/headcam.mjpg", "/closeup.mjpg"}        # LightBurn's network camera


class Denied(object):
    def can(self):
        return False


def allow(module, monkeypatch, view=True, probe=True):
    for key, ok in (("VIEW", view), ("PROBE", probe)):
        if not ok:
            monkeypatch.setattr(module.Permissions, "PLUGIN_LASERHEIGHTPROBE_" + key, Denied())


def plugin(module, tmp_path, monkeypatch, args=None):
    rig = Rig()
    p = make_plugin(module, rig, tmp_path)
    monkeypatch.setattr(module.flask, "request", types.SimpleNamespace(args=dict(args or {})), raising=False)
    return p, rig


def status(call, *args):
    """The HTTP status a route or the API answered with (200 when it returned a body)."""
    import flask
    try:
        out = call(*args)
    except flask.Abort as refused:
        return refused.args[0]
    return out[1] if isinstance(out, tuple) else 200


def files(tmp_path):
    """A calibration photo, a marker result and a burn's crop on disk, as the plugin leaves them."""
    calib = tmp_path / "closeup" / "calib" / "20261207-101010"
    calib.mkdir(parents=True)
    (calib / "003.jpg").write_bytes(b"\xff\xd8photo\xff\xd9")
    markers = tmp_path / "closeup" / "markers" / "20261207-111111"
    markers.mkdir(parents=True)
    (markers / "seen.json").write_text('{"markers": []}')
    (tmp_path / "closeup" / "closeup.jpg").write_bytes(b"\xff\xd8closeup\xff\xd9")
    (tmp_path / "headcam.jpg").write_bytes(b"\xff\xd8overview\xff\xd9")
    (tmp_path / "secret.json").write_text('{"token": "x"}')


def view_routes(p, burn_id):
    return {"/closeup_preview.jpg": (p.closeup_preview,), "/closeup_board.png": (p.closeup_board,),
            "/closeup_board.pdf": (p.closeup_board_pdf,), "/closeup_crosses.svg": (p.closeup_crosses,),
            "/focus_ladder.gcode": (p.focus_ladder_gcode,), "/focus_ladder.json": (p.focus_ladder_table,),
            "/closeup_calib/<session>/<int:n>.jpg": (p.closeup_calib_photo, "20261207-101010", 3),
            "/markers/<session>/seen.json": (p.markers_seen, "20261207-111111"),
            "/burns/<burn_id>.jpg": (p.burn_image, burn_id)}


def burn(p):
    e = p._burns().add(dict(time=1.8e9, duration_s=1.0))
    p._burns().save_image(e["id"], b"\xff\xd8burn\xff\xd9")
    p._burns().update(e["id"], image=True)
    return e["id"]


def test_every_route_is_listed_with_the_permission_it_asks_for(module):
    with open(os.path.join(ROOT, "octoprint_laserheightprobe", "__init__.py")) as handle:
        source = handle.read()
    rules = set(re.findall(r'BlueprintPlugin\.route\("([^"]+)"', source))
    rules |= set(re.findall(r'\(r"(/[\w.]+)", HeadcamStream', source))
    listed = module.LaserHeightProbePlugin.ROUTE_PERMISSIONS
    assert rules == set(listed) and len(rules) == 13
    assert set(rule for rule, needed in listed.items() if needed is None) == OPEN
    assert set(needed for needed in listed.values() if needed) == {"VIEW"}
    # each route that checks a permission does so before anything else in its body
    for rule, needed in listed.items():
        if needed is None or rule in OPEN:
            continue
        body = source[source.index('route("%s"' % rule):]
        body = body[:body.index("\n    def ", body.index("def ") + 1) if "\n    def " in body else len(body)]
        assert 'if not self._allowed("VIEW"):\n            return flask.abort(403)' in body, rule


def test_the_routes_left_open_are_the_ones_security_md_names():
    with open(os.path.join(ROOT, "SECURITY.md")) as handle:
        text = handle.read()
    for name in ("headcam.jpg", "closeup.jpg", "headcam.mjpg", "closeup.mjpg"):
        assert name in text, name
    for name in ("closeup_preview.jpg", "closeup_calib", "burns/", "closeup_board", "focus_ladder.gcode",
                 "focus_ladder.json"):
        assert name in text, name                              # said to need the VIEW permission


def test_every_route_that_is_not_lightburns_camera_refuses_without_the_view_permission(module, tmp_path, monkeypatch):
    p, rig = plugin(module, tmp_path, monkeypatch)
    files(tmp_path)
    # what the focus ladder is made from: the bed, the module's focus offset and the travel as a detection read it
    p._settings.values.update(laser_modules="10W = 5.75, 0, 0", flat_bed_z=31.95)
    p._limits_seen, p._homed = ((0.0, 0.0), (320.0, 350.0), 330.0), True
    routes = view_routes(p, burn(p))
    assert set(routes) | OPEN == set(p.ROUTE_PERMISSIONS)
    for rule, call in routes.items():
        assert status(*call) == 200, rule                      # with the permission: served
    allow(module, monkeypatch, view=False)
    for rule, call in routes.items():
        assert status(*call) == 403, rule
    assert rig.machine.sent == []


def test_lightburns_camera_is_served_without_a_login_and_only_the_last_images(module, tmp_path, monkeypatch):
    p, rig = plugin(module, tmp_path, monkeypatch)
    files(tmp_path)
    allow(module, monkeypatch, view=False, probe=False)
    assert p.headcam_image().body == b"\xff\xd8overview\xff\xd9"
    assert p.closeup_image().body == b"\xff\xd8closeup\xff\xd9"
    assert p.is_blueprint_protected() is False
    assert rig.machine.sent == []                              # serving a photo never asks the printer anything


@pytest.mark.parametrize("session", ["../../..", "..", "20261207-101010/../..", "20261207-101010\n", "", "x",
                                     "-", "%2e%2e", "2026/1207", "2026\\1207", "9" * 40, None, 7])
def test_a_name_that_is_not_a_sessions_is_not_found_and_never_becomes_a_path(module, tmp_path, monkeypatch, session):
    p, rig = plugin(module, tmp_path, monkeypatch)
    files(tmp_path)
    opened = []
    real_open = open

    def watching(path, *args, **kwargs):
        opened.append(str(path))
        return real_open(path, *args, **kwargs)
    monkeypatch.setattr(module, "open", watching, raising=False)
    assert status(p.closeup_calib_photo, session, 3) == 404
    assert status(p.markers_seen, session) == 404
    assert opened == []                                        # refused by its name, before any file is touched
    with pytest.raises(ValueError, match="not a calibration session"):
        p._calib_path(session, "003.jpg")
    with pytest.raises(ValueError, match="not a marker session"):
        p._markers_path(session, "seen.json")


def test_a_photo_that_is_not_there_is_not_found(module, tmp_path, monkeypatch):
    p, rig = plugin(module, tmp_path, monkeypatch)
    files(tmp_path)
    assert p.closeup_calib_photo("20261207-101010", 3).body == b"\xff\xd8photo\xff\xd9"
    for session, n in (("20261207-101010", 4), ("20261207-999999", 3), ("20261207-101010", -1),
                       ("20261207-101010", 1000), ("20261207-101010", "x")):
        assert status(p.closeup_calib_photo, session, n) == 404
    for burn_id in ("20990101-000000", "../closeup/closeup", "x", None):
        assert status(p.burn_image, burn_id) == 404


def test_a_cross_mark_names_its_session_before_any_file_is_read(module, tmp_path, monkeypatch):
    p, rig = plugin(module, tmp_path, monkeypatch)
    read = []
    monkeypatch.setattr(p, "_read_json", lambda name: read.append(name))
    with pytest.raises(ValueError, match="not a calibration session"):
        p._api_closeup_calib_mark(dict(session="../../..", photo=0, u=10, v=10))
    assert read == []


# -- the API ------------------------------------------------------------------------------

def test_a_command_needs_its_permission_and_a_refused_one_sends_nothing(module, tmp_path, monkeypatch):
    p, rig = plugin(module, tmp_path, monkeypatch)
    ran = []
    for command in p.COMMAND_PERMISSIONS:
        monkeypatch.setattr(p, "_api_" + command, lambda data, command=command: ran.append(command) or dict(ok=True))
    allow(module, monkeypatch, probe=False)
    for command, needed in sorted(p.COMMAND_PERMISSIONS.items()):
        assert status(p.on_api_command, command, {}) == (403 if needed == "PROBE" else 200), command
    assert sorted(ran) == sorted(c for c, needed in p.COMMAND_PERMISSIONS.items() if needed == "VIEW")
    assert rig.machine.sent == []
    # what only watching allows: reading, and stopping
    assert {"abort", "purifier_stop", "table", "grid", "probe_status", "markers_last", "rotary_template",
            "closeup_lightburn", "mesh_list", "mesh_compare"} == set(ran)


def test_without_the_view_permission_nothing_is_answered(module, tmp_path, monkeypatch):
    p, rig = plugin(module, tmp_path, monkeypatch)
    ran = []
    for command in p.COMMAND_PERMISSIONS:
        monkeypatch.setattr(p, "_api_" + command, lambda data, command=command: ran.append(command))
    allow(module, monkeypatch, view=False, probe=False)
    for command in p.COMMAND_PERMISSIONS:
        assert status(p.on_api_command, command, {}) == 403, command
    assert status(p.on_api_get, types.SimpleNamespace(args={})) == 403
    assert ran == [] and rig.machine.sent == []


def test_a_command_that_is_not_listed_is_refused_even_with_every_permission(module, tmp_path, monkeypatch):
    p, rig = plugin(module, tmp_path, monkeypatch)
    p._api_fire = lambda data: rig.machine.execute("M3 S255")
    for command in ("fire", "", "_status", "bridge_mode ", None):
        assert status(p.on_api_command, command, {}) == 400, command
    assert rig.machine.sent == []


def test_a_refused_value_is_a_400_with_the_reason_never_a_500(module, tmp_path, monkeypatch):
    p, rig = plugin(module, tmp_path, monkeypatch)
    nan = float("nan")
    for command, data in (("rotary_turn", dict(to=nan)), ("obstacle_add", dict(box=[nan, 0, 1, 1], height=5)),
                          ("grid", dict(x0=nan, y0=0, x1=1, y1=1, nx=2, ny=2)), ("set_height", dict(which="safe_z", value=nan)),
                          ("set_xy_offset", dict(module="10W", dx=nan, dy=0)), ("calibrate_probe", dict(x=nan, y=1)),
                          ("purifier_test", dict(seconds=nan)), ("closeup_standoff", dict(value=nan)),
                          ("rotary_verify", dict(positions=float("inf")))):
        body, code = p.on_api_command(command, data)
        assert code == 400 and body["error"], (command, body)
    assert [c for c in rig.machine.sent if c.split()[0] in ("G0", "G1", "G28", "M3", "M4")] == []


# -- the camera streams ---------------------------------------------------------------------

def test_the_camera_streams_are_capped_and_one_more_is_refused(module, tmp_path, monkeypatch):
    for name, stub in _fake_tornado().items():
        monkeypatch.setitem(sys.modules, name, stub)
    p, rig = plugin(module, tmp_path, monkeypatch)
    routes = p.route_hook([])
    streams = routes[0][2]["streams"]
    assert streams is routes[1][2]["streams"] and streams == dict(open=0, most=module.HEADCAM_STREAMS_MAX)
    kwargs = dict(routes[0][2], frames=lambda: b"\xff\xd8one\xff\xd9", interval=0.0)
    handler = routes[0][1](**kwargs)
    asyncio.run(handler.get())                                 # served, and counted off again when the client goes
    assert len(handler.written) == 4 and streams["open"] == 0
    streams["open"] = streams["most"]                          # as many open as allowed
    late = routes[1][1](**dict(routes[1][2], interval=0.0))
    asyncio.run(late.get())
    assert late.status == 503 and "Too many camera streams" in late.written[0]
    assert streams["open"] == streams["most"]                  # the refused one was never counted


def test_a_stream_with_no_photo_ends_when_its_client_goes(module, tmp_path, monkeypatch):
    # with nothing to send there is no write to fail, so the loop must be told the client has gone
    for name, stub in _fake_tornado().items():
        monkeypatch.setitem(sys.modules, name, stub)
    p, rig = plugin(module, tmp_path, monkeypatch)
    rule, handler_class, kwargs = p.route_hook([])[0]
    asked = []

    def frames():
        asked.append(1)
        if len(asked) == 3:
            handler.on_connection_close()
        return None
    handler = handler_class(**dict(kwargs, frames=frames, interval=0.0))
    asyncio.run(handler.get())
    assert len(asked) == 3 and kwargs["streams"]["open"] == 0 and handler.written == []
