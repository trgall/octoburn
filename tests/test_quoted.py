"""Numbers in the page's sentences that are really settings come from the status.

2026-12-07 (the usability review): "Armed for 30 minutes at most", "over TCP (port 2323)", "the
whole-bed photo from Z290" and "the head never passes Y293.4" were written into the page, so an
owner who changed the setting read the old number. The page now quotes what the server sends.
"""
import os
import re

from helpers import Rig
from lhp_pkg import settings
from test_plugin import BridgeSender, make_plugin, module  # noqa: F401  (module is a fixture)

ROOT = os.path.join(os.path.dirname(__file__), os.pardir, "octoprint_laserheightprobe")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as handle:
        return handle.read()


def test_the_status_carries_the_settings_the_page_quotes(module, tmp_path):
    from lhp_pkg import grbl_bridge, rotary_gcode
    p = make_plugin(module, Rig(), tmp_path)
    off = p._status()["bridge"]                               # the bridge off in the settings: still said
    assert off == dict(enabled=False, port=2323, arm_minutes=30)
    p._grbl = grbl_bridge.Bridge(BridgeSender())
    p._settings.values.update(bridge_port="2400", bridge_arm_minutes=45, headcam_z=250.0, rotary_head_y_limit=280.5)
    status = p._status()
    assert (status["bridge"]["port"], status["bridge"]["arm_minutes"]) == (2400, 45)
    assert p._status_light()["bridge"]["arm_minutes"] == 45   # with the light status too: the armed display reads it
    quoted = status["quoted"]
    assert quoted["overview"] == [232.0, 178.0, 250.0] and quoted["rotary_head_y_limit"] == 280.5
    left, front, right, back = rotary_gcode.MODULE_REACH
    assert quoted["module_reach"] == dict(left=left, right=right, front=front, back=back, margin=rotary_gcode.OBSTACLE_MARGIN)
    p._settings.values["bridge_arm_minutes"] = "soon"         # a damaged value: the default, not an error on every poll
    assert p._status_light()["bridge"]["arm_minutes"] == settings.DEFAULTS["bridge_arm_minutes"]


def test_the_page_states_no_setting_as_a_number_of_its_own():
    tab, control, js = (_read("templates", "laserheightprobe_tab.jinja2"), _read("templates", "laserheightprobe_control.jinja2"),
                        _read("static", "js", "laserheightprobe.js"))
    for source in (tab, control, js):
        for literal in ("2323", "30 minutes", "Z290:", "293.4", "74 mm"):
            assert literal not in source, literal
    for binding in ("text: bridgeHowText", "text: uiArmNote", "attr: {title: overviewTitle}", "attr: {title: rotaryLimitTitle}",
                    "text: obstacleRuleText", "text: closeupCalibLowestText"):
        assert binding in tab, binding
    for said in ('(self.bridge() || {}).port', '(self.bridge() || {}).arm_minutes', '(self.quoted() || {}).overview',
                 '(self.quoted() || {}).rotary_head_y_limit', '(self.quoted() || {}).module_reach'):
        assert said in js, said
    assert "put(self.quoted, data.quoted || {});" in js


def test_the_tabs_own_number_fields_have_the_same_limits_as_the_settings_they_mirror():
    tab, control = _read("templates", "laserheightprobe_tab.jinja2"), _read("templates", "laserheightprobe_control.jinja2")

    def field(source, bound):
        return re.search(r'<input type="number"[^>]*data-bind="value: %s\b[^"]*"[^>]*>' % bound, source).group(0)

    def has(tag, **limits):
        for name, value in limits.items():
            assert '%s="%g"' % (name, value) in tag, (tag, name, value)
    low, high = settings.RANGES["closeup_standoff"]
    has(field(tab, "closeupStandoff"), min=low, max=high)
    low, high = settings.RANGES["closeup_height"]
    has(field(tab, "closeupHeight"), min=low, max=high)
    low, high = settings.RANGES["platform_height"]
    has(field(tab, "uiPlatformHeight"), min=low, max=high)
    low, high = settings.RANGES["flat_focus_height"]
    has(field(tab, "uiFocusHeight"), min=low, max=high)
    low, high = settings.RANGES["here_square_size"]
    has(field(control, "hereSquareSize"), min=low, max=high)
    low, high = settings.RANGES["here_square_n"]
    has(field(control, "hereSquareN"), min=low, max=high)
