"""The LightBurn bridge's safety paths through the plugin: what happens to the beam and the head
when something other than LightBurn's own stream ends or interrupts a job (the plugin moving the
head, OctoPrint shutting down, the serial link hanging, the connection dying).

The plugin runs on the fake Snapmaker (fakes.py); the bridge is the real one on the plugin's own
sender, with OctoPrint's "sent" hook called for every line as OctoPrint would.
"""
import re

import pytest

from helpers import Rig
from test_plugin import HeadcamScreen, make_plugin, module  # noqa: F401  (module is a fixture)


class Hooked(object):
    """OctoPrint's printer as the plugin sees it: every line written also reaches the sent hook,
    and what was sent is kept with its tags and whether it jumped the queue (force)."""

    def __init__(self, plugin):
        self.plugin, self.inner, self.log = plugin, plugin._printer, []

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def commands(self, commands, tags=None, force=False, **kwargs):
        for c in commands:
            self.log.append((c, set(tags or ()), force))
            self.inner.commands([c], tags=tags)
            self.plugin.gcode_sent(None, "sent", c, None, c.split()[0], tags=set(tags or ()))

    def lines(self, since=0):
        return [c for c, tags, force in self.log[since:]]


def flat_bridge(module, tmp_path, armed=False, focus=37.7):
    """A plugin with the bridge in flat mode (no listener, no threads): (plugin, rig, printer)."""
    import time
    from lhp_pkg import grbl_bridge
    rig = Rig()
    rig.machine.rotary = False
    p = make_plugin(module, rig, tmp_path)
    printer = p._printer = Hooked(p)
    p._grbl = grbl_bridge.Bridge(module._OctoSender(p), logger=p._logger)
    p._grbl.set_context(grbl_bridge.FlatContext(focus, offset_x=5.6, offset_y=5.7,
                                                laser_until=(time.monotonic() + 600) if armed else None))
    return p, rig, printer


def send(p, *lines):
    """LightBurn's lines through a session's handler, pumped to the printer."""
    from lhp_pkg import grbl_bridge
    session = grbl_bridge.GrblSession(p._grbl, lambda text: None)
    replies = []
    for line in lines:
        replies.append(session.handle(line))
        while p._grbl.pump():
            pass
    return replies


def words(line):
    return dict((k, float(v)) for k, v in re.findall(r"\b([XYZSF])(-?[\d.]+)", line.split(";")[0]))


# -- the plugin moves the head (E02) -------------------------------------------------------------

def test_after_a_head_photo_lightburns_next_move_goes_up_and_across_before_it_comes_down(module, tmp_path):
    p, rig, printer = flat_bridge(module, tmp_path)
    assert send(p, "G90", "G0 X10 Y10") == ["ok", "ok"]
    m = rig.machine
    assert (m.x, m.y, m.z) == pytest.approx((15.6, 15.7, 37.7))
    screen = HeadcamScreen(m)
    during = []

    def get(url, timeout):
        during.append((p._grbl.locked, send(p, "G0 X20 Y10")[0]))    # LightBurn tries to move meanwhile
        return screen.get(url, timeout)
    p._headcam_get = get
    p._settings.values["headcam_url"] = "http://screen.test:8080"
    p._api_head_photo({})
    assert during and all(locked and "error:" in reply for locked, reply in during)
    assert p._grbl.locked is None and p._grbl.state() == "Idle"
    assert (m.x, m.y, m.z) == pytest.approx((232.0, 178.0, 290.0))
    assert p._grbl.machine_z == pytest.approx(290.0)
    assert p._grbl.pos[:2] == pytest.approx((232.0 - 5.6, 178.0 - 5.7))   # what LightBurn's "?" now reads
    path = []
    m.listeners.append(lambda machine: path.append((machine.x, machine.y, machine.z)))
    assert send(p, "G0 X20 Y10") == ["ok"]
    assert path[0] == pytest.approx((232.0, 178.0, 290.0))            # stays up
    assert path[-1] == pytest.approx((25.6, 15.7, 37.7))
    # the head never moves sideways below the height the photo left it at
    here = (232.0, 178.0)
    for x, y, z in path:
        if (x, y) != pytest.approx(here):
            assert z == pytest.approx(290.0), (x, y, z)
        here = (x, y)


def test_a_failed_head_photo_still_lets_lightburn_back_in(module, tmp_path):
    p, rig, printer = flat_bridge(module, tmp_path)

    def get(url, timeout):
        raise IOError("the touchscreen did not answer")
    p._headcam_get = get
    p._settings.values["headcam_url"] = "http://screen.test:8080"
    with pytest.raises(Exception, match="did not answer"):
        p._api_head_photo({})
    assert p._grbl.locked is None
    assert p._grbl.machine_z == pytest.approx(rig.machine.z)          # read again where it stopped
