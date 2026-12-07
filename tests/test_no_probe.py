"""An owner without the probe board (it is a home-made part: a BLTouch on an ESP32).

2026-12-07: the bed height (flat mode, close-ups, sheet markers and the red dot all need it) could
only be set by "Use last result as bed" after a probe touch, and with no probe the Control-tab
panel read "ESP ?" and "Tap test needed" as if something were broken. Now the bed height has a
field, and with the probe board's address left empty everything that needs the probe says so.
"""
import os
import re

import pytest

from helpers import Rig
from lhp_pkg import settings
from lhp_pkg.settings import SettingsError, routine_config
from test_plugin import BridgeSender, make_plugin, module  # noqa: F401  (module is a fixture)

ROOT = os.path.join(os.path.dirname(__file__), os.pardir, "octoprint_laserheightprobe")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as handle:
        return handle.read()


def _words(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).replace("&gt;", ">")


def test_an_empty_probe_board_address_means_no_probe_board():
    for empty in ("", "   ", None):
        assert routine_config(dict(esp_url=empty), require_heights=False)["esp_url"] is None
    # the default is unchanged: nobody loses a probe
    assert routine_config({}, require_heights=False)["esp_url"] == "http://laserprobe.local"
    with pytest.raises(SettingsError, match="esp_url"):
        routine_config(dict(esp_url="laserprobe.local"), require_heights=False)   # a typing mistake is still refused


def no_probe(module, tmp_path):
    from lhp_pkg import grbl_bridge
    rig = Rig()
    rig.machine.rotary = False
    p = make_plugin(module, rig, tmp_path)
    del p._esp                                                # the real one, which reads the setting
    p._settings.values.update(esp_url="", laser_modules="10W = 0, 0, 0")
    p._grbl = grbl_bridge.Bridge(BridgeSender())
    return p, rig


def test_without_a_probe_board_its_buttons_say_they_need_it_and_nothing_is_asked_of_it(module, tmp_path):
    p, rig = no_probe(module, tmp_path)
    assert p._api_probe_status({}) == dict(configured=False, reachable=None, deployed=False,
                                           session=dict(ok=False, reason=p._session.reason))
    p._settings.values["points"] = "80 80\n120 80"
    rig.machine.sent.clear()
    for command, data in (("deploy", {}), ("stow", {}), ("reset", {}), ("check", {}), ("set_od_mode", {}),
                          ("tap_test", {}), ("here", {}), ("start", {}), ("rotary", {})):
        with pytest.raises(ValueError, match="needs the probe board, and none is set up"):
            getattr(p, "_api_" + command)(data)
    assert not any(c.startswith(("G0", "G1", "G28")) for c in rig.machine.sent) and not p._running()
    assert p._status()["esp_url"] == ""


def test_without_a_probe_board_the_bed_height_is_typed_and_flat_mode_focuses_on_it(module, tmp_path):
    p, rig = no_probe(module, tmp_path)
    with pytest.raises(ValueError, match=r"Bed height \(Settings > OctoBurn > The bed and the laser module\)"):
        p._api_bridge_mode(dict(mode="flat", height=0))
    assert "Bed height" in p._flat_focus_status()["error"]
    # the settings page's field: the Z at which the laser is in focus on the bare platform, less the offset (0 here)
    p.on_settings_save(dict(flat_bed_z="37.7"))
    res = p._api_bridge_mode(dict(mode="flat", height=3))
    assert p._grbl.context.focus_z == pytest.approx(40.7) and "bed Z37.70 + 10W offset 0.00" in res["describe"]
    for bad in (-1, 401, "high"):
        with pytest.raises(ValueError, match="flat_bed_z"):
            p.on_settings_save(dict(flat_bed_z=bad))
    p.on_settings_save(dict(flat_bed_z=""))                   # cleared: not set
    assert p._checked_loose()["flat_bed_z"] is None


def test_the_camera_routines_say_where_to_type_the_bed_height(module, tmp_path):
    np = pytest.importorskip("numpy")                         # noqa: F841
    from test_closeup_plugin import BOX, ready
    p, rig, _ = ready(module, tmp_path)
    p._settings.values["flat_bed_z"] = None
    with pytest.raises(ValueError, match=r"Type it in Settings > OctoBurn > The bed and the laser module > Bed height, or, with the probe board, "
                                         r"touch the bare bed with Probe here and press \"Use last result as bed\""):
        p._api_closeup_plan(dict(box=BOX, height=0))


def test_the_settings_page_has_the_bed_height_with_how_to_find_it_without_the_probe():
    page = _read("templates", "laserheightprobe_settings.jinja2")
    group = [g for g in page.split('<div class="control-group">') if "laserheightprobe.flat_bed_z" in g]
    assert len(group) == 1
    field = re.search(r"<input[^>]*laserheightprobe\.flat_bed_z[^>]*>", group[0]).group(0)
    low, high = settings.RANGES["flat_bed_z"]
    assert 'type="number"' in field and 'min="%g"' % low in field and 'max="%g"' % high in field
    words = _words(group[0])
    assert words.strip().startswith("Bed height")
    for said in ("bare laser platform", "With the probe board", "Use last result as bed", "Without the probe board:",
                 "in focus on the bare platform", "minus the module's focus offset", "focus ladder", "Empty: not set"):
        assert said in words, said
    address = [g for g in page.split('<div class="control-group">') if "laserheightprobe.esp_url" in g][0]
    assert "No probe board? Leave this empty" in _words(address)
    readme = open(os.path.join(ROOT, os.pardir, "README.md")).read()
    assert "### Without the probe" in readme and "(#without-the-probe)" in readme


def test_the_probe_parts_of_the_page_say_needs_the_probe_board_instead_of_looking_broken():
    control, tab, js = (_read("templates", "laserheightprobe_control.jinja2"), _read("templates", "laserheightprobe_tab.jinja2"),
                        _read("static", "js", "laserheightprobe.js"))
    # the Control-tab panel: one notice, the probe's status line and the tap-test nag only with a probe board
    notice = re.search(r'<div class="alert alert-info laserheightprobe-compact" data-bind="visible: !probeConfigured\(\)">(.*?)</div>',
                       control, re.S).group(1)
    assert "No probe board set up." in notice and "nothing is broken" in _words(notice)
    assert "Settings > OctoBurn > Probe board" in _words(notice) and "Settings > OctoBurn > The bed and the laser module" in _words(notice)
    assert '<p class="laserheightprobe-status" data-bind="visible: probeConfigured">' in control
    assert "<!-- ko if: probeConfigured() && !sessionOk() -->" in control
    assert "ESP ?" not in control and "ESP not reachable" not in control and "ESP ok" not in control
    # every probe button waits for a probe board; nothing is hidden from an owner who has one
    for source in (control, tab):
        for click in (r"probeButton\('deploy'\)", r"probeButton\('stow'\)", r"probeButton\('reset'\)"):
            binds = re.findall(r'data-bind="(click: function \(\) \{ %s; \}[^"]*)"' % click, source)
            assert binds and all("probeConfigured()" in b for b in binds), (click, binds)
    for click in ("tapTest", "checkWiring", "setOdMode", "readProbe"):
        binds = re.findall(r'data-bind="(click: %s,[^"]*)"' % click, control + tab)
        assert binds and all("probeConfigured()" in b for b in binds), (click, binds)
    assert "visible: probeConfigured() &&" not in tab and "ko if: probeConfigured" not in tab     # switched off, not removed
    # the Probe page and the Burn pane's Probe here choice
    probe = tab[tab.index("PROBE -->"):tab.index("CALIBRATE -->")]
    assert "This page needs the probe board" in probe and probe.index("needs the probe board") < probe.index("Measure points")
    assert "'(needs the probe board)'" in tab and 'value="here" data-bind="checked: uiFocusMode, enable: probeConfigured"' in tab
    # what the view model believes: true until the settings are read, then whether an address is set
    assert "self.probeConfigured = ko.observable(true);" in js
    assert 'self.probeConfigured(!!String(data.esp_url || "").trim());' in js
    assert "if (!self.probeConfigured()) { self.probeStatus({configured: false}); return; }" in js
    here = js[js.index("self.canProbeHere = ko.pureComputed"):]
    assert "self.probeConfigured()" in here[:here.index("});")]
