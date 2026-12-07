# coding=utf-8
"""The Stand-off setting against the heights the camera calibration covers.

2026-12-07: on the machine every close-up after a burn read "No close-up: head Z 50.0 is outside
the heights the camera was calibrated at (60..290)". The default stand-off is 50 mm; the A4 board
was not found below Z60, and a calibration from the large board or the two sheets starts at Z80.
The message gave no remedy. It now says what to set and to what, the status says what the
calibration in use covers, and the tab offers the change (the plugin never makes it by itself).
"""
import pytest

from test_calib_accept_plugin import candidate
from test_closeup_plan import cam, ctx
from test_closeup_plugin import ready
from test_plugin import _fake_tornado, module  # noqa: F401  (module is a fixture)
from lhp_pkg import closeup_plan as cp
from lhp_pkg import settings as config

BOX = (140.0, 160.0, 165.0, 185.0)


def refusal(z_range, h, standoff, **change):
    model = cam()
    model.z_range = z_range
    with pytest.raises(ValueError) as caught:
        cp.plan(BOX, h, standoff, ctx(**change), model)
    return str(caught.value)


def test_a_stand_off_below_what_the_calibration_covers_says_what_to_set_it_to():
    assert refusal((80.0, 330.0), 0.0, 50.0) == (
        "the camera is calibrated for the head from Z80 to Z330, and this close-up would put it at Z50 "
        "(Stand-off 50): set Stand-off to 80 mm or more "
        "(Camera tab, or Settings > OctoBurn > Head camera and close-ups)")
    # over an object the head is that much higher already
    assert "at Z70 (Stand-off 50 + the object's 20 mm): set Stand-off to 60 mm or more" in refusal((80.0, 330.0), 20.0, 50.0)
    # and with the bed reference 2 mm higher than at the calibration, 2 mm less still
    assert ("at Z72 (Stand-off 50 + the object's 20 mm + 2 mm for what is on the bed): set Stand-off to 58 mm or more"
            in refusal((80.0, 330.0), 20.0, 50.0, d_bed=2.0))


def test_a_stand_off_above_what_the_calibration_covers_says_how_far_down_to_bring_it():
    assert "would put it at Z190 (Stand-off 150 + the object's 40 mm): set Stand-off to 80 mm or less" \
        in refusal((40.0, 120.0), 40.0, 150.0)


def test_a_calibration_no_stand_off_can_reach_says_so():
    assert refusal((200.0, 330.0), 0.0, 50.0).endswith(
        "(Stand-off 50): no Stand-off from 35 to 150 mm fits this height with this calibration")


def test_the_stand_offs_a_calibration_covers_are_whole_millimetres_inside_the_settings_limits():
    limits = config.RANGES["closeup_standoff"]
    assert cp.standoff_span((80.0, 330.0), 0.0, 0.0, limits) == (80.0, 150.0)
    assert cp.standoff_span((59.6, 290.0), 0.0, 0.0, limits) == (60.0, 150.0)
    assert cp.standoff_span((40.0, 120.0), 40.0, 0.0, limits) == (35.0, 80.0)
    assert cp.standoff_span(None, 0.0, 0.0, limits) == (35.0, 150.0)       # an old model that names no heights
    assert cp.standoff_span((200.0, 330.0), 0.0, 0.0, limits) is None
    assert cp.standoff_check(50.0, (80.0, 330.0), 0.0, limits) == dict(value=50.0, lo=80.0, hi=150.0, ok=False, suggest=80.0)
    assert cp.standoff_check(90.0, (80.0, 330.0), 0.0, limits) == dict(value=90.0, lo=80.0, hi=150.0, ok=True, suggest=None)
    assert cp.standoff_check(120.0, (40.0, 100.0), 0.0, limits)["suggest"] == 100.0


def test_using_a_calibration_that_starts_higher_says_the_stand_off_no_longer_fits_and_changes_nothing(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    assert p._status()["closeup"]["standoff"] == dict(value=50.0, lo=40.0, hi=150.0, ok=True, suggest=None)
    candidate(tmp_path)                                            # fitted from Z80 to Z330
    out = p._api_closeup_calib_accept({})
    assert out["standoff"] == dict(value=50.0, lo=80.0, hi=150.0, ok=False, suggest=80.0)
    assert p._settings.get(["closeup_standoff"]) == 50.0           # said, never changed by itself
    assert p._status()["closeup"]["standoff"] == out["standoff"]
    with pytest.raises(ValueError, match="set Stand-off to 80 mm or more"):
        p._api_closeup_plan(dict(box=[115.0, 125.0, 205.0, 225.0], height=0.0))
    # the button the tab offers
    saves = p._settings.saves
    fixed = p._api_closeup_standoff(dict(value=80))
    assert fixed["value"] == 80.0 and fixed["standoff"]["ok"] and fixed["standoff"]["suggest"] is None
    assert p._settings.get(["closeup_standoff"]) == 80.0 and p._settings.saves == saves + 1
    assert p._api_closeup_plan(dict(box=[115.0, 125.0, 205.0, 225.0], height=0.0))["head_z"] == 80.0
    with pytest.raises(ValueError, match="closeup_standoff is 20"):
        p._api_closeup_standoff(dict(value=20))
    assert module.LaserHeightProbePlugin.COMMAND_PERMISSIONS["closeup_standoff"] == "PROBE"


def test_with_no_calibration_there_is_nothing_to_say_and_the_default_is_what_it_was(module, tmp_path):
    p, rig, screen = ready(module, tmp_path, model=False)
    assert p._status()["closeup"]["standoff"] is None
    assert config.DEFAULTS["closeup_standoff"] == 50.0


def test_the_page_and_the_settings_help_call_the_stand_off_the_head_z_the_plan_uses():
    import os
    import re
    from test_closeup_plan import cam, ctx
    model = cam()
    model.z_range = None
    assert cp.plan(BOX, 0.0, 50.0, ctx(), model)["head_z"] == 50.0                  # over the bare bed: the head is AT the stand-off
    assert cp.plan(BOX, 20.0, 50.0, ctx(), model)["head_z"] == 70.0                 # over an object: raised by its height
    root = os.path.join(os.path.dirname(__file__), os.pardir, "octoprint_laserheightprobe")
    js = open(os.path.join(root, "static", "js", "laserheightprobe.js")).read()
    page = open(os.path.join(root, "templates", "laserheightprobe_settings.jinja2")).read()
    help_text = re.search(r'closeup_standoff">.*?<span class="help-block">(.*?)</span>', page, re.S).group(1)
    assert "The head's Z (as OctoPrint shows it) for a close-up of the bare bed" in help_text
    assert "above the object's top" not in help_text
    for name in ("closeupStandoffHint", "closeupStandoffWarning"):
        body = js[js.index("self.%s = " % name):]
        body = body[:body.index("});")]
        assert "mm above the bed" not in body and "covers a Stand-off of" in body, name
