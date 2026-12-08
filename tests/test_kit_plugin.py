"""The quick-swap kit: the touchscreen's setting (read from M1005) against what the owner says is fitted.

Owners fit the kit, calibrate, and only later switch the kit on at the touchscreen, which then
moves every stored height by 15 mm. So the plugin asks once whether the kit is fitted
(quick_swap_fitted), reads the touchscreen's setting whenever it reads what is fitted, warns when
the two disagree, and does not start a calibration that stores machine heights while they do.
"""
import json
import os

import pytest

np = pytest.importorskip("numpy")          # skipped, not a collection error, where numpy is not installed

from test_bedmesh_plugin import make
from test_closeup_plugin import ready, wait
from test_platform import flat
from test_plugin import _fake_tornado, module  # noqa: F401  (module is a fixture)


def kit_step(p):
    return dict((s["id"], s) for s in p._status()["setup"]["steps"])["kit"]


def test_the_touchscreens_kit_setting_is_read_with_what_is_fitted_and_never_from_a_page_view(module, tmp_path):
    p, rig = flat(module, tmp_path)
    assert p._status_light()["kit"] == dict(flag=None, fitted=None, mismatch=False, why=None)
    assert rig.machine.sent == []                             # the status asked nothing
    p._api_detect({})
    assert p._status_light()["kit"]["flag"] is False          # M1005 answered, with no kits line
    # known on this connection: M1005 is not asked again with every detection or mode ...
    rig.machine.sent[:] = []
    p._api_detect({})
    p._api_bridge_mode(dict(mode="flat", height=0))
    assert "M211" in rig.machine.sent and "M1005" not in rig.machine.sent
    # ... until the travel is seen to have moved, which is what the setting does (it needs no reconnect)
    rig.machine.set_kit(True)
    p._api_detect({})
    assert "M1005" in rig.machine.sent and p._status_light()["kit"]["flag"] is True
    p.on_event("Disconnected", {})
    assert p._status_light()["kit"]["flag"] is None           # a reconnect: not known until it is read again
    p._api_detect({})
    assert p._status_light()["kit"]["flag"] is True and "M1005" in rig.machine.sent
    # a printer that does not answer M1005 leaves it unknown, and the detection still works
    real = rig.machine.execute
    rig.machine.execute = lambda command: ["ok"] if command == "M1005" else real(command)
    p.on_event("Disconnected", {})
    assert p._api_detect({})["detected"]["laser"] is True and p._status_light()["kit"]["flag"] is None


def test_the_kit_step_follows_the_answer_and_the_touchscreen(module, tmp_path):
    p, rig = flat(module, tmp_path)
    assert kit_step(p)["state"] == "todo" and "Not answered" in kit_step(p)["detail"]
    p._settings.values["quick_swap_fitted"] = "no"
    assert kit_step(p)["state"] == "todo" and "has not been read from the printer yet" in kit_step(p)["detail"]
    p._api_detect({})
    assert kit_step(p)["state"] == "done"                     # not fitted, and the touchscreen's setting is off
    assert p._status_light()["kit"] == dict(flag=False, fitted="no", mismatch=False, why=None)
    left = p._status_light()["setup_left"]
    p._settings.values["quick_swap_fitted"] = ""
    assert p._status_light()["setup_left"] == left + 1        # unanswered: one more Minimum step to do


def test_fitted_with_the_touchscreen_setting_off_warns_on_the_status_and_the_setup_step(module, tmp_path):
    p, rig = flat(module, tmp_path, quick_swap_fitted="yes")
    p._api_detect({})
    kit = p._status_light()["kit"]
    assert kit["mismatch"] is True and kit["flag"] is False and kit["fitted"] == "yes"
    assert "the touchscreen's Quick Swap Kit setting is off: switch 'Quick Swap Kit' on at the touchscreen BEFORE" in kit["why"]
    assert "move by 15 mm" in kit["why"]
    step = kit_step(p)
    assert step["state"] == "attention" and step["detail"] == kit["why"]
    # a mismatch by itself does not refuse a laser mode: the stored heights may agree with each other
    p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context is not None


def test_not_fitted_with_the_touchscreen_setting_on_warns_the_other_way_round(module, tmp_path):
    p, rig = flat(module, tmp_path, quick_swap_fitted="no")
    rig.machine.set_kit(True)
    p._api_detect({})
    kit = p._status_light()["kit"]
    assert kit["mismatch"] is True and kit["flag"] is True and kit["fitted"] == "no"
    assert "is not fitted" in kit["why"] and "setting is on: switch 'Quick Swap Kit' off at the touchscreen BEFORE" in kit["why"]
    assert kit_step(p)["state"] == "attention"
    p._settings.values["quick_swap_fitted"] = "yes"           # the answer corrected: they agree
    assert p._status_light()["kit"]["mismatch"] is False and kit_step(p)["state"] == "done"


REFUSED = (r"is not started: The quick-swap kit is fitted \(your answer in OctoBurn's settings\), but the touchscreen's Quick "
           r"Swap Kit setting is off: .* kit_mismatch_ok: true")


def test_the_camera_calibration_is_not_started_on_a_mismatch_unless_the_request_says_so(module, tmp_path):
    p, rig, screen = ready(module, tmp_path, model=False, quick_swap_fitted="yes")
    p._api_detect({})
    rig.machine.sent[:] = []
    with pytest.raises(ValueError, match="the camera calibration " + REFUSED):
        p._api_closeup_calib_capture(dict(stage="board", clear=True))
    assert rig.machine.sent == [] and not p._running() and screen.requests == []
    out = p._api_closeup_calib_capture(dict(stage="board", clear=True, kit_mismatch_ok=True))
    p._stop_job("test: only the start is checked here")
    wait(p, 60)
    assert out["photos"] > 0
    info = json.load(open(os.path.join(str(tmp_path), "closeup", "calib", out["session"], "poses.json")))
    assert info["frame"] == [350.0, 330.0]


def test_the_red_dot_calibration_is_not_started_on_a_mismatch_unless_the_request_says_so(module, tmp_path):
    p, rig, screen = ready(module, tmp_path, quick_swap_fitted="yes")
    p._api_detect({})
    rig.machine.sent[:] = []
    with pytest.raises(ValueError, match="the red-dot calibration " + REFUSED):
        p._api_dot_calibrate(dict(x=160.0, y=175.0, clear=True))
    assert rig.machine.sent == [] and screen.requests == []
    seen = []
    p._closeup_setup = lambda need_model=True, own_lock=False, allow_rotary=False: seen.append("setup") or (_ for _ in ()).throw(
        ValueError("test: past the kit check"))
    with pytest.raises(ValueError, match="past the kit check"):
        p._api_dot_calibrate(dict(x=160.0, y=175.0, clear=True, kit_mismatch_ok=True))
    assert seen == ["setup"]


def test_the_bed_height_is_not_set_from_a_probe_result_on_a_mismatch_unless_the_request_says_so(module, tmp_path):
    p, rig = flat(module, tmp_path, quick_swap_fitted="yes")
    p._api_detect({})
    p._here = dict(points=[dict(x=10.0, y=10.0, z=22.1, time=1.0)], datum=None)
    with pytest.raises(ValueError, match="setting the bed height " + REFUSED):
        p._api_here_as_bed({})
    assert p._settings.values["flat_bed_z"] == 13.6
    assert p._api_here_as_bed(dict(kit_mismatch_ok=True))["bed_z"] == 22.1
    # with the touchscreen and the answer in agreement nothing is asked
    rig.machine.set_kit(True)
    p._api_detect({})
    p._here = dict(points=[dict(x=10.0, y=10.0, z=7.1, time=1.0)], datum=None)
    assert p._api_here_as_bed({})["bed_z"] == 7.1


def test_a_named_mesh_is_not_saved_on_a_mismatch_unless_the_request_says_so(module, tmp_path):
    p, machine = make(module, tmp_path, quick_swap_fitted="yes")
    with pytest.raises(ValueError, match="saving the mesh " + REFUSED):
        p._api_mesh_save(dict(name="PEI cold", plate="PEI"))           # the save reads M1005 itself: the setting is off
    assert p._bed_store().list() == []
    assert not any(c.split()[0] in ("M421", "G1029", "M500") for c in machine.sent)
    p._api_mesh_save(dict(name="PEI cold", plate="PEI", kit_mismatch_ok=True))
    assert [m["name"] for m in p._bed_store().list()] == ["PEI cold"]
    machine.set_kit(True)                                     # the setting switched on: they agree, nothing is asked
    p._api_mesh_save(dict(name="PEI cold 2", plate="PEI"))
    assert len(p._bed_store().list()) == 2 and p._status_light()["kit"]["flag"] is True


def test_a_levelled_mesh_that_reads_like_a_kit_bed_prompts_the_unanswered_question(module, tmp_path):
    p, machine = make(module, tmp_path)                       # the 5 x 5 levelled on this A350: 22.6 to 24.2
    p._api_mesh_read({})
    assert p._status()["printing"]["machine"]["kit_hint"] is None        # the touchscreen's setting has not been read
    p._api_detect({})                                         # M1005: no kits line, the setting is off
    p._api_mesh_read({})
    hint = p._status()["printing"]["machine"]["kit_hint"]
    assert hint.startswith("The kit looks fitted but the touchscreen setting is off: the levelled print mesh reads Z23.")
    kit = p._status_light()["kit"]
    assert kit["mismatch"] is False and kit["fitted"] is None and hint in kit["why"]
    step = kit_step(p)
    assert step["state"] == "todo" and hint in step["detail"]
    assert p._settings.values["quick_swap_fitted"] == ""      # a prompt, never an answer
    # answered: the hint has done its work
    p._settings.values["quick_swap_fitted"] = "no"
    assert p._status_light()["kit"]["why"] is None
    # with the setting on a kit bed reads about 8, and nothing is hinted; nor for a mesh that is not a levelled bed
    q, erased = make(module, tmp_path / "erased", mesh="erased")
    q._api_detect({})
    q._api_mesh_read({})
    assert q._status()["printing"]["machine"]["kit_hint"] is None and q._status_light()["kit"]["why"] is None
    machine.set_kit(True)
    p._settings.values["quick_swap_fitted"] = ""
    p._api_detect({})
    p._api_mesh_read({})
    assert p._status()["printing"]["machine"]["kit_hint"] is None


def test_the_mesh_card_shows_the_hint_as_text(module):
    import re
    root = os.path.join(os.path.dirname(__file__), os.pardir, "octoprint_laserheightprobe")
    tab = open(os.path.join(root, "templates", "laserheightprobe_tab.jinja2")).read()
    js = open(os.path.join(root, "static", "js", "laserheightprobe.js")).read()
    assert re.search(r'<p class="lhp-small" data-bind="text: bedKitHint, visible: bedKitHint"></p>', tab)
    assert "self.bedKitHint = ko.pureComputed(" in js and "m.kit_hint" in js
