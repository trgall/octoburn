"""The Setup page in the plugin: the status carries it, the polled status its count, and the ticks are saved.

Fork issue #24. The page only shows where to go: nothing here may move the machine, set a mode or arm.
"""
import pytest

from helpers import Rig
from test_plugin import flat_bridge, make_plugin, module  # noqa: F401  (module is a fixture)
from lhp_pkg import setup_guide


def test_the_full_status_carries_the_setup_page_and_the_polled_status_its_minimum_count(module, tmp_path):
    p = make_plugin(module, Rig(), tmp_path)
    status = p._status()
    setup = status["setup"]
    assert [s["id"] for s in setup["steps"]] == [i for i in setup_guide.STEP_IDS
                                                 if i not in ("bed_mesh", "filament")]
    assert setup["left"] == status["setup_left"] == p._status_light()["setup_left"] > 0
    assert setup["next"]["id"] == "safety"
    steps = dict((s["id"], s) for s in setup["steps"])
    assert steps["bridge"]["state"] == "todo"                  # the bridge is off in a fresh install
    assert steps["red_dot"]["detail"].startswith("Not calibrated")      # read from the files by the full status
    assert steps["first_burn"]["state"] == "todo"


def test_the_setup_follows_what_the_plugin_knows(module, tmp_path):
    p, sender, session, written, stream = flat_bridge(module, tmp_path)
    p._homed = True
    p._settings.values.update(flat_bed_z=31.95)
    steps = dict((s["id"], s) for s in p._status()["setup"]["steps"])
    assert steps["bridge"]["state"] == "done" and steps["home"]["state"] == "done"
    assert steps["bed_focus"]["state"] == "done" and "Z 37.70" in steps["bed_focus"]["detail"]
    assert "Flat mode is set" in steps["first_burn"]["detail"]


def test_a_broken_fact_source_is_named_in_damaged_and_the_status_still_answers(module, tmp_path, monkeypatch):
    p = make_plugin(module, Rig(), tmp_path)

    def broken(*args, **kwargs):
        raise RuntimeError("a fact that cannot be read")
    monkeypatch.setattr(p, "_setup_facts", broken)
    status, light = p._status(), p._status_light()
    assert status["setup"] is None and light["setup_left"] is None
    for answer in (status, light):
        assert "bridge" in answer and "ready" in answer and "door" in answer
        assert "status: setup" in [d["what"] for d in answer["damaged"]]
        assert "status: setup_left" in [d["what"] for d in answer["damaged"]]


def test_a_status_part_that_cannot_be_made_leaves_its_setup_facts_unknown(module, tmp_path, monkeypatch):
    p = make_plugin(module, Rig(), tmp_path)
    p._settings.values.update(headcam_url="http://screen.test")

    def broken():
        raise RuntimeError("a damaged file")
    monkeypatch.setattr(p, "_closeup_status", broken)
    monkeypatch.setattr(p, "_burns_status", broken)
    status = p._status()
    steps = dict((s["id"], s) for s in status["setup"]["steps"])
    assert steps["camera"]["detail"].startswith("Not read yet") and steps["camera_calibration"]["state"] == "todo"
    assert steps["first_burn"]["state"] == "todo"
    assert "status: closeup" in [d["what"] for d in status["damaged"]]


def test_asking_for_the_setup_count_again_and_again_reads_no_file_and_sends_nothing(module, tmp_path, monkeypatch):
    p, sender, session, written, stream = flat_bridge(module, tmp_path)
    p._status()                                               # the facts read from files are kept from here

    touched = []

    def no_files(*args, **kwargs):
        touched.append(args)
        raise AssertionError("the polled status touched the disk: %r" % (args,))
    serial, saves = list(p._printer.machine.sent), p._settings.saves
    with monkeypatch.context() as m:                          # os itself, so only for the loop
        m.setattr(p, "_read_json", no_files)
        for name in ("listdir", "scandir"):
            m.setattr(module.os, name, no_files)
        m.setattr("builtins.open", no_files)
        for _ in range(20):
            light = p._status_light()
        m.setattr(module.os, "stat", no_files)                # the setup's own facts do not even look for a file
        left = setup_guide.left(setup_guide.steps(p._setup_facts()))
    assert touched == [] and isinstance(light["setup_left"], int) and left == light["setup_left"]
    assert p._printer.machine.sent == serial and sender.urgent_lines == [] and p._settings.saves == saves


def test_a_tick_is_saved_dated_and_cleared_and_moves_nothing(module, tmp_path):
    p, sender, session, written, stream = flat_bridge(module, tmp_path)
    before = p._status()["setup_left"]
    mode, armed, serial = p._grbl.context.mode, p._grbl.context.laser_until, list(p._printer.machine.sent)
    out = p._api_setup_tick(dict(id="safety", done=True))
    ticks = p._settings.values["setup_ticks"]
    assert list(ticks) == ["safety"] and setup_guide.DATE.match(ticks["safety"])
    assert out["ok"] and out["setup"]["left"] == before - 1 == p._status_light()["setup_left"]
    assert p._settings.saves >= 1
    p._api_setup_tick(dict(id="safety", done=False))
    assert p._settings.values["setup_ticks"] == {} and p._status_light()["setup_left"] == before
    assert p._grbl.context.mode == mode and p._grbl.context.laser_until == armed
    assert p._printer.machine.sent == serial and sender.urgent_lines == []


@pytest.mark.parametrize("data", [dict(id="machine", done=True), dict(id="nonsense", done=True), dict(done=True),
                                  dict(id="safety", done="true"), dict(id="safety", done=1), dict(id="safety")])
def test_a_tick_for_an_unknown_step_or_not_true_or_false_is_refused_and_nothing_is_saved(module, tmp_path, data):
    p = make_plugin(module, Rig(), tmp_path)
    with pytest.raises(ValueError):
        p._api_setup_tick(data)
    assert p._settings.values["setup_ticks"] == {} and p._settings.saves == 0


def test_the_tick_needs_the_same_permission_as_the_tabs_other_settings(module):
    plugin = module.LaserHeightProbePlugin
    assert plugin.COMMAND_PERMISSIONS["setup_tick"] == plugin.COMMAND_PERMISSIONS["set_option"] == "PROBE"


def test_a_settings_save_leaves_the_ticks_alone(module, tmp_path):
    p = make_plugin(module, Rig(), tmp_path)
    p._api_setup_tick(dict(id="arming", done=True))
    ticked = dict(p._settings.values["setup_ticks"])
    p.on_settings_save(dict(setup_ticks={}, module_gap=2.0))   # a settings dialog opened before the tick
    assert p._settings.values["setup_ticks"] == ticked and p._settings.values["module_gap"] == 2.0


def test_stored_ticks_from_another_version_do_not_break_the_page(module, tmp_path):
    p = make_plugin(module, Rig(), tmp_path)
    p._settings.values["setup_ticks"] = {"safety": "2026-12-07", "old_step": "2026-01-01", "arming": True}
    steps = dict((s["id"], s) for s in p._status()["setup"]["steps"])
    assert steps["safety"]["state"] == "done" and steps["arming"]["state"] == "todo"
    p._api_setup_tick(dict(id="lightburn", done=True))
    assert set(p._settings.values["setup_ticks"]) == {"safety", "lightburn"}
