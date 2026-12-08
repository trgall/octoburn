"""What is on the bed (the platform_height setting).

The bed height the plugin keeps (flat_bed_z) is the BARE laser platform's. With the 3D-printing
bed, a spoil board or a jig left on it, that height is below the surface, and flat mode's focus
(set by itself after every connect and home when the automatic mode is on) would drive the
module's underside into it: at focus the 10W with an air-assist nozzle clears the work by 2 mm.

The setting is how tall the fitted thing is. It may only ever RAISE a height: these tests run
the same request with nothing fitted and with 8.5 mm fitted and compare every Z that is sent.
The fake touchscreen's camera is moved 8.5 mm nearer the scene for the second run, which is what
a surface 8.5 mm higher looks like, so the photos are right for the raised bed too.
"""
import json
import os

import pytest

np = pytest.importorskip("numpy")          # skipped, not a collection error, where numpy is not installed

from helpers import Rig
from test_closeup_plugin import BOX, DOTS, _dot_photo, ready, true_model, wait
from test_plugin import BridgeSender, _fake_tornado, make_plugin, module  # noqa: F401  (module is a fixture)
from lhp_pkg import compositor as co
from lhp_pkg import cvio

FITTED = 8.5


def flat(module, tmp_path, **settings):
    from lhp_pkg import grbl_bridge
    rig = Rig()
    rig.machine.rotary = False
    p = make_plugin(module, rig, tmp_path)
    p._grbl = grbl_bridge.Bridge(BridgeSender())
    p._settings.values.update(laser_modules="10W = 8.6, 0, 0", flat_bed_z=13.6)
    p._settings.values.update(settings)
    return p, rig


def emitted_z(context):
    """Every Z a small flat job is sent to: the first move, a burn, a short travel and a long one (which hops)."""
    e = context.emitter()
    lines = []
    for u, v, fire in ((230.0, 120.0, False), (240.0, 120.0, True), (250.0, 130.0, False), (0.0, 300.0, False)):
        lines += e.emit(dict(u=u, v=v, g=1 if fire else 0, fire=fire, power=76 if fire else 0.0,
                             minutes=10.0 / 1200 if fire else None))
    return [float(word[1:]) for line in lines for word in line.split()[1:] if word.startswith("Z")]


def raised(camera, by=FITTED):
    """The same camera seen from a surface `by` mm higher: that much nearer."""
    camera.e -= by
    return camera


# -- flat mode ---------------------------------------------------------------------------------

def test_flat_mode_focuses_on_top_of_what_is_fitted_and_every_z_it_sends_is_that_much_higher(module, tmp_path):
    bare, _ = flat(module, tmp_path / "bare")
    res0 = bare._api_bridge_mode(dict(mode="flat", height=3.0))
    fitted, _ = flat(module, tmp_path / "fitted", platform_height=FITTED)
    res = fitted._api_bridge_mode(dict(mode="flat", height=3.0))
    assert bare._grbl.context.focus_z == pytest.approx(25.2)
    assert fitted._grbl.context.focus_z == pytest.approx(25.2 + FITTED)
    z0, z1 = emitted_z(bare._grbl.context), emitted_z(fitted._grbl.context)
    assert len(z0) == len(z1) >= 6
    assert z1[0] == z0[0] > 100.0                            # the first lift, to the fixed travel height: not lowered
    assert [b - a for a, b in zip(z0[1:], z1[1:])] == pytest.approx([FITTED] * (len(z0) - 1))
    # the mode's description, the focus preview and the Ready list all say so
    assert "platform" not in res0["describe"]
    assert "bed Z13.60 + 10W offset 8.60 + platform 8.5 + 3.0 mm above the bed" in res["describe"]
    status = fitted._status_light()
    assert status["platform_height"] == FITTED and bare._status_light()["platform_height"] == 0.0
    assert status["flat_focus"]["bed_z"] == pytest.approx(22.2 + FITTED)
    assert status["flat_focus"]["source"].endswith("+ platform 8.5")
    assert any(c["key"] == "platform" and "8.5 mm tall" in c["text"] for c in status["ready"])
    assert not any(c["key"] == "platform" for c in bare._status_light()["ready"])


def test_flat_mode_with_the_2w_infrared_fitted_focuses_with_the_2ws_offset_not_the_10ws(module, tmp_path):
    p, rig = flat(module, tmp_path, laser_modules="10W = 8.6, 0, 0\n2W IR = 2.5, 1, 2")
    rig.machine.toolhead = "2W RED LASER"
    res = p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._settings.values["selected_module"] == "2W IR"
    assert p._grbl.context.focus_z == pytest.approx(13.6 + 2.5)
    assert "bed Z13.60 + 2W IR offset 2.50" in res["describe"] and "10W" not in res["describe"]
    assert p._status_light()["flat_focus"]["bed_z"] == pytest.approx(16.1)


def test_flat_mode_refuses_rather_than_borrow_the_10ws_offset_when_the_fitted_modules_is_not_set(module, tmp_path):
    p, rig = flat(module, tmp_path, laser_modules="10W = 8.6, 0, 0\n2W IR = , 1, 2")
    rig.machine.toolhead = "2W RED LASER"
    with pytest.raises(ValueError, match=r"the 2W IR's focus offset"):
        p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context is None


def test_the_bed_focus_is_refused_for_a_module_the_settings_do_not_know(module, tmp_path):
    p, _ = flat(module, tmp_path, selected_module="1.6W")
    assert "does not know which laser module is fitted (1.6W)" in p._flat_focus_status()["error"]
    with pytest.raises(ValueError, match="Pick it under Laser module"):
        p._bed_focus(p._checked_loose())


def test_the_automatic_flat_mode_uses_what_is_fitted_too(module, tmp_path):
    p, _ = flat(module, tmp_path, platform_height=FITTED, flat_focus_height=0.0)
    p._homed = True
    p._api_detect({})
    assert p._auto_mode_step() is not None
    assert p._grbl.context.mode == "flat" and p._grbl.context.focus_z == pytest.approx(22.2 + FITTED)


def test_a_focus_above_the_machines_z_limit_is_refused(module, tmp_path):
    # the fake machine's Z ends at 330 (M211): a bed at Z200 with 130 mm fitted cannot be focused on
    p, _ = flat(module, tmp_path, flat_bed_z=200.0, platform_height=130.0)
    with pytest.raises(ValueError, match=r"focus would be Z338\.6 \(bed Z200\.00 \+ 10W offset 8\.60 \+ platform 130\), outside "
                                         r"the Z travel \(above Z0, up to Z330\)"):
        p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context is None
    p._homed = True
    p._api_detect({})
    assert p._auto_mode_step() is None and "outside the Z travel" in p._auto_why   # and it is not set automatically either
    p._settings.values["platform_height"] = 120.0                          # Z328.6: inside
    p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context.focus_z == pytest.approx(328.6)


def test_the_height_never_lowers_anything(module, tmp_path):
    p, _ = flat(module, tmp_path)
    for bad in (-1, -0.01, 150.5, "tall", None):
        with pytest.raises(ValueError, match="0 to 150 mm"):
            p._api_set_platform(dict(height=bad))
        with pytest.raises(ValueError):
            p.on_settings_save(dict(platform_height=bad if bad is not None else "x"))
    assert p._settings.values["platform_height"] == 0.0
    p._settings.values["platform_height"] = -5.0             # a damaged config.yaml: every routine refuses it
    with pytest.raises(ValueError, match="platform_height"):
        p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._platform(dict(platform_height=-5.0)) == 0.0    # and the helper itself never goes below the bare platform


def test_changing_what_is_on_the_bed_withdraws_the_mode_and_the_arm(module, tmp_path):
    p, rig = flat(module, tmp_path)
    rig.machine.security, rig.machine.roll = 0, 1
    p._door = (0.0, "closed")
    p._api_bridge_mode(dict(mode="flat", height=0, laser=True))
    assert p._grbl.context.laser_until is not None
    out = p._api_set_platform(dict(height=FITTED))
    assert out["platform_height"] == FITTED and p._settings.values["platform_height"] == FITTED
    assert p._grbl.context is None                           # the old focus is gone, and the arm with it
    assert out["flat_focus"]["bed_z"] == pytest.approx(22.2 + FITTED)
    assert any("What is on the bed: something 8.5 mm tall (it was the bare laser platform)" in line for line in p._log)
    p._api_bridge_mode(dict(mode="flat", height=0))
    assert p._grbl.context.focus_z == pytest.approx(22.2 + FITTED)
    # the same from the settings page
    p.on_settings_save(dict(platform_height=0))
    assert p._grbl.context is None and p._settings.values["platform_height"] == 0
    # saving something else leaves the mode alone
    p._api_bridge_mode(dict(mode="flat", height=0))
    p.on_settings_save(dict(map_tolerance=0.4))
    assert p._grbl.context is not None
    # not while LightBurn is running a job
    p._grbl.state = lambda: "Run"
    with pytest.raises(ValueError, match="LightBurn is running"):
        p._api_set_platform(dict(height=3))
    assert p._settings.values["platform_height"] == 0


def test_use_last_result_as_bed_is_refused_with_something_fitted(module, tmp_path):
    # the bed height is the bare platform's: a touch on top of what is fitted would count it twice
    p, _ = flat(module, tmp_path, platform_height=FITTED)
    p._here = dict(points=[dict(x=10.0, y=10.0, z=22.1, time=1.0)], datum=None)
    with pytest.raises(ValueError, match="take it off and set that to the bare platform first"):
        p._api_here_as_bed({})
    assert p._settings.values["flat_bed_z"] == 13.6
    p._settings.values["platform_height"] = 0.0
    assert p._api_here_as_bed({})["bed_z"] == 22.1


def test_a_loaded_height_map_is_lifted_only_by_what_was_added_since_it_was_probed(module, tmp_path):
    p, _ = flat(module, tmp_path, platform_height=FITTED)
    p._mesh = dict(loaded_at=1.0)
    config = p._checked_loose()
    p._map = dict(base=dict(focus=24.0))                                  # an old map: probed on the bare platform
    assert p._dot_bed_focus(config)[0] == pytest.approx(24.0 + FITTED)
    p._map = dict(base=dict(focus=32.5), platform=FITTED)                 # probed on what is fitted now
    assert p._dot_bed_focus(config) == (32.5, "the height map's base focus Z32.50")
    p._map = dict(base=dict(focus=40.0), platform=20.0)                   # probed on something taller, since taken off:
    assert p._dot_bed_focus(config)[0] == 40.0                            # never lowered (out of focus, not a crash)


# -- close-ups ---------------------------------------------------------------------------------

def test_a_close_up_over_what_is_fitted_is_planned_that_much_higher_with_the_same_clearance(module, tmp_path):
    bare, _, _ = ready(module, tmp_path / "bare")
    plan0 = bare._api_closeup_plan(dict(box=BOX, height=2.0))
    p, rig, _ = ready(module, tmp_path / "fitted", platform_height=FITTED)
    plan = p._api_closeup_plan(dict(box=BOX, height=2.0))
    assert plan0["head_z"] == 52.0 and plan["head_z"] == 52.0 + FITTED
    assert [t["z"] for t in plan["tiles"]] == [t["z"] + FITTED for t in plan0["tiles"]]
    assert plan["clearance"] == pytest.approx(plan0["clearance"])         # above the object, as on the bare platform
    assert plan["travel_z"] == plan0["travel_z"]                           # the crossing height is not lowered
    assert rig.machine.z == 290.0                                          # planning moves nothing


@pytest.mark.slow
def test_a_close_up_over_what_is_fitted_sends_no_z_lower_than_on_the_bare_platform_and_lands_every_dot(module, tmp_path):
    runs = []
    for folder, fitted in (("bare", 0.0), ("fitted", FITTED)):
        p, rig, screen = ready(module, tmp_path / folder, platform_height=fitted)
        screen.model = raised(true_model(), fitted)
        rig.machine.sent.clear()
        p._api_closeup(dict(box=BOX, height=0))
        wait(p)
        assert p._last_error is None, p._last_error
        runs.append((rig.gcode_z_commands(), [r[2] for r in screen.requests]))
        found = co.find_dots(cvio.decode(p.closeup_image().body), co.canvas_geometry(10.0), DOTS)
        assert max(np.hypot(a - x, b - y) for (a, b), (x, y) in zip(found, DOTS)) <= 0.15
    (z0, shots0), (z1, shots1) = runs
    assert len(z0) == len(z1) and all(b >= a for a, b in zip(z0, z1))
    assert min(z0) == 50.0 and min(z1) == 50.0 + FITTED
    assert [b - a for a, b in zip(z0, z1) if a < 200.0] == pytest.approx([FITTED] * sum(1 for a in z0 if a < 200.0))
    assert shots1[1:] == [z + FITTED for z in shots0[1:]]                  # every tile's photo (the first is the overview)


def test_something_too_tall_for_the_camera_routines_to_cross_is_refused(module, tmp_path):
    # they cross the bed at Z200: 125 mm fitted plus a 60 mm object would not clear the module
    p, rig, _ = ready(module, tmp_path, platform_height=125.0)
    rig.machine.sent.clear()
    for call in (lambda: p._api_closeup_plan(dict(box=BOX, height=0)), lambda: p._api_markers_find(dict(dry=True)),
                 lambda: p._api_closeup_calib_capture(dict(stage="board", clear=True))):
        with pytest.raises(ValueError, match="too tall for the camera routines"):
            call()
    assert not any(c.startswith(("G0", "G1")) for c in rig.machine.sent)


# -- sheet markers -----------------------------------------------------------------------------

def test_a_marker_search_over_what_is_fitted_asks_for_the_same_clear_height_from_higher_up(module, tmp_path):
    from test_markers_plugin import bed
    p, rig, view = bed(module, tmp_path / "bare")
    assert p._api_markers_find(dict(dry=True)) == dict(started=False, clear_height=127, z=150.0, overview=[232.0, 178.0, 290.0])
    p, rig, view = bed(module, tmp_path / "fitted")
    p._settings.values["platform_height"] = FITTED
    rig.machine.sent.clear()
    assert p._api_markers_find(dict(dry=True)) == dict(started=False, clear_height=127, z=158.5, overview=[232.0, 178.0, 290.0])
    with pytest.raises(ValueError, match="crosses the bed at Z158: press Find sheet markers and answer OK .* more than 127 mm high"):
        p._api_markers_find({})
    # with nothing tall allowed on it, 150 mm fitted passes the crossing check; the photo height then has to fit under Z330
    p._settings.values.update(platform_height=150.0, closeup_max_height=0.0)
    with pytest.raises(ValueError, match=r"photo height would be Z350, above the machine's Z limit \(Z330\)"):
        p._api_markers_find(dict(dry=True, z=200))
    assert not any(c.startswith(("G0", "G1")) for c in rig.machine.sent) and view.requests == []


@pytest.mark.slow
def test_the_markers_on_what_is_fitted_are_found_from_that_much_higher(module, tmp_path):
    from test_markers_plugin import bed, read, truth
    p, rig, view = bed(module, tmp_path)
    p._settings.values["platform_height"] = FITTED
    view.model = raised(true_model())
    rig.machine.sent.clear()
    out = p._api_markers_find(dict(clear=True))
    assert out["z"] == 150.0 + FITTED
    wait(p)
    assert p._last_error is None, p._last_error
    assert view.requests[0] == (232.0, 178.0, 290.0) and all(r[2] == 158.5 for r in view.requests[1:])
    assert min(rig.gcode_z_commands()) == 158.5
    report = read(tmp_path, out["session"], "report.json")
    assert report["ok"] and report["ids"] == [3, 8, 21, 40]
    for row in report["markers"]:
        assert np.abs(np.array(row["corners"]) - truth(row["id"])).max() < 0.1
    poses = read(tmp_path, out["session"], "poses.json")
    assert poses["flat_bed_z"] == pytest.approx(13.6 + FITTED) and poses["platform_height"] == FITTED


# -- the red dot -------------------------------------------------------------------------------

def dot_plugin(module, tmp_path, platform, calibrated_with):
    """A plugin whose red dot was calibrated with `calibrated_with` on the bed (None: before that was kept)."""
    from lhp_pkg import redot
    p = make_plugin(module, Rig(), tmp_path)
    true = dict(a=10.11, b=65707.8, c=3.52)
    dm = redot.DotModel(true["a"], true["b"], true["c"], 641.0, 0.0, (19.4, -0.4, 0.0), (-0.5209, 0.0141, -0.8535), (100, 180))
    saved = dm.to_dict() if calibrated_with is None else dict(dm.to_dict(), platform=calibrated_with)
    p._save_json(os.path.join(module.CLOSEUP_DIR, module.DOT_MODEL_FILE), saved)

    class Model(object):
        def to_plane(self, head, px, h, d_bed=0.0):
            return np.array([[head[0] - 40.0, head[1] + 1.0]])
    ctx = dict(o=(4.0, -2.5), limits=((0, 0, 0), (330, 350, 330)), z_max=330.0, current=(100.0, 100.0, 200.0), platform=platform,
               hood_touch_z=12.2 + platform, max_height=60.0, min_clearance=10.0)
    p._closeup_setup = lambda need_model=True, own_lock=False: (dict(headcam_url="http://screen"), Model(), ctx)
    p._closeup_settle = lambda config, c: False
    heads = []

    def go(config, c, head, travel):
        heads.append(head)
        c["current"] = head
    p._dot_go = go

    def pair(config, x, y, z):                    # the surface is 2.7 mm above where the dot was calibrated
        col = true["a"] + true["b"] / (z + true["c"] - 2.7)
        return _dot_photo(col), _dot_photo(col, on=False)
    p._dot_pair = pair
    return p, heads


@pytest.mark.slow
def test_red_dot_readings_over_what_is_fitted_are_taken_that_much_higher(module, tmp_path):
    p, heads = dot_plugin(module, tmp_path, FITTED, FITTED)
    out = p._api_dot_measure(dict(x=210.0, y=40.0))
    assert out["height"] == pytest.approx(2.7, abs=0.05)
    assert [h[2] for h in heads] == [170.0 + FITTED, 102.7 + FITTED]
    json.dumps(out)


def test_the_red_dot_is_refused_when_it_was_calibrated_with_something_else_on_the_bed(module, tmp_path):
    for n, (now, then, said) in enumerate(((FITTED, None, "before OctoBurn kept what was on the bed"),
                                           (FITTED, 0.0, "with the bare laser platform"),
                                           (0.0, FITTED, "with something 8.5 mm tall on the bed"),
                                           (FITTED, 3.0, "with something 3 mm tall on the bed"))):
        p, heads = dot_plugin(module, tmp_path / str(n), now, then)
        with pytest.raises(ValueError, match="red dot was calibrated %s, .* calibrate the red dot again" % said):
            p._api_dot_measure(dict(x=210.0, y=40.0))
        assert heads == []                                    # refused before anything moves
    # an older calibration is still good for the bare platform it was made on
    p, heads = dot_plugin(module, tmp_path / "old", 0.0, None)
    p._dot_platform_check(0.0)


# -- camera calibration ------------------------------------------------------------------------

def test_calibration_photos_over_what_is_fitted_must_fit_under_the_z_limit(module, tmp_path):
    p, rig, _ = ready(module, tmp_path, model=False, platform_height=FITTED)
    rig.machine.sent.clear()
    with pytest.raises(ValueError, match="head goes down to Z48.5"):
        p._api_closeup_calib_capture(dict(stage="board"))
    with pytest.raises(ValueError, match="head goes down to Z88.5"):
        p._api_closeup_calib_capture(dict(stage="board", board="large"))
    # the large board's photo heights must fit between the board and the machine's Z limit: with 150 mm on the
    # bed only four of them do (8.5 mm only lowers the top one, test_calib_ruler_plugin)
    p._settings.values.update(platform_height=150.0, closeup_max_height=0.0)
    with pytest.raises(ValueError, match=r"at least 5 heights, and only 4 fit between Z230 and the machine's Z limit "
                                         r"\(Z330\) with 150 mm on the bed: use the A4 board"):
        p._api_closeup_calib_capture(dict(stage="board", board="large", clear=True))
    p._settings.values.update(platform_height=50.0, closeup_max_height=60.0)   # the A4 board's top photo, Z290, would be Z340
    with pytest.raises(ValueError, match="with 50 mm on the bed .* up to Z340, above the machine's Z limit"):
        p._api_closeup_calib_capture(dict(stage="board", clear=True))
    assert not any(c.startswith(("G0", "G1")) for c in rig.machine.sent)


def test_with_a_small_module_gap_the_a4_boards_low_photos_are_raised_before_the_capture_starts(module, tmp_path):
    # this machine: the bed in focus at Z37.7, an air-assist nozzle 2 mm above the work at focus
    p, rig, _ = ready(module, tmp_path, model=False, flat_bed_z=31.95, module_gap=2.0,
                      laser_modules="10W = 5.75, 2.0, -2.5\n2W IR = 73.95, 1.0, 3.6")
    out = p._api_closeup_calib_capture(dict(stage="board", clear=True))
    p._stop_job("test: the plan is what is checked here")
    wait(p, 60)
    assert out["lowest_z"] == 46.0 and out["photos"] == 4 * 9 + 5 + 3 + 3
    assert out["note"] == ("The board's photos from Z40 and Z45 are taken from Z46 instead: with a module gap of 2 mm "
                           "the module would come closer than 10 mm to the board.")
    assert any(out["note"] in line for line in p._log)
    info = json.load(open(os.path.join(str(tmp_path), "closeup", "calib", out["session"], "poses.json")))
    assert min(pose["z"] for pose in info["poses"]) == 46.0
    assert all(pose["holdout"] for pose in info["poses"] if pose["z"] == 46.0)


def test_a_calibration_photo_the_module_cannot_clear_is_refused_before_anything_moves(module, tmp_path):
    p, rig, _ = ready(module, tmp_path, model=False, flat_bed_z=74.25, module_gap=2.0,
                      laser_modules="10W = 5.75, 2.0, -2.5\n2W IR = 73.95, 1.0, 3.6")
    rig.machine.sent.clear()
    with pytest.raises(ValueError, match=r"the module's lowest point would come within 1\.9 mm of the board \(it must stay 10 mm "
                                         r"above it, with a module gap of 2 mm\): photos from Z88\.1 or higher are needed"):
        p._api_closeup_calib_capture(dict(stage="board", board="large", clear=True))
    p._settings.values["flat_bed_z"] = 80.0
    with pytest.raises(ValueError, match="would come down into the board"):
        p._api_closeup_calib_capture(dict(stage="board", board="large", clear=True))
    assert not any(c.startswith(("G0", "G1")) for c in rig.machine.sent) and not p._running()


@pytest.mark.slow
def test_a_camera_calibrated_over_what_is_fitted_is_right_there_and_on_the_bare_platform(module, tmp_path, monkeypatch):
    from lhp_pkg import closeup_plan as cplan
    from test_closeup_plugin import SceneScreen, board_scene
    monkeypatch.setattr(cplan, "BOARD_LEVELS", ((45.0, 15.0), (60.0, 20.0)))
    monkeypatch.setattr(cplan, "BOARD_HIGH", ((200.0, ((0, 0), (-60, 0), (60, 0))),
                                              (280.0, ((0, 0), (0, -60), (0, 60)))))
    p, rig, _ = ready(module, tmp_path, model=False, platform_height=FITTED)
    truth = true_model()
    raster, rgeom = board_scene()
    board = SceneScreen(rig.machine, raised(true_model()), raster, rgeom)
    p._headcam_get = board.get
    out = p._api_closeup_calib_capture(dict(stage="board", target=[162.5, 175.0], clear=True))
    assert out["lowest_z"] == 45.0 + FITTED and out["highest_z"] == 280.0 + FITTED
    wait(p, 300)
    assert p._last_error is None, p._last_error
    assert min(r[2] for r in board.requests) == 53.5 and min(rig.gcode_z_commands()) == 53.5
    solved = p._api_closeup_calib_solve({})
    model = solved["model"]
    assert solved["report"]["holdout_rms_mm"] <= 0.05 and abs(model["f"] - truth.f) / truth.f < 0.005
    # its bed is the top of what was fitted, and the camera sits where it really is over it
    assert model["bed_ref"] == pytest.approx(13.6 + FITTED) and model["e"] == pytest.approx(truth.e - FITTED, abs=0.3)
    assert model["frame"] == [350.0, 330.0]                               # and it says which machine travel it was made in
    fitted = module.camera_model.CameraModel.from_dict(model)
    config = p._checked_loose()
    assert p._d_bed(p._bed_z(config), FITTED, fitted) == pytest.approx(0.0)
    assert p._d_bed(13.6, 0.0, fitted) == pytest.approx(-FITTED)          # the thing taken off: the bed is that much lower


# -- the page ----------------------------------------------------------------------------------

def _read(*parts):
    root = os.path.join(os.path.dirname(__file__), os.pardir, "octoprint_laserheightprobe")
    with open(os.path.join(root, *parts)) as handle:
        return handle.read()


def test_the_burn_pane_and_the_settings_page_both_ask_what_is_on_the_bed():
    import re
    from lhp_pkg import settings
    tab, page, js = (_read("templates", "laserheightprobe_tab.jinja2"), _read("templates", "laserheightprobe_settings.jinja2"),
                     _read("static", "js", "laserheightprobe.js"))
    burn = tab[tab.index("BURN -->"):tab.index("CAMERA -->")]
    group = re.search(r'<fieldset class="lhp-platform">.*?</fieldset>', burn, re.S).group(0)
    words = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", group))
    assert "What is on the bed" in words and "The bare laser platform" in words
    assert "mm tall fitted (print bed, spoil board, jig)" in words
    low, high = settings.RANGES["platform_height"]
    assert 'min="%g" max="%g"' % (low, high) in group and "PLATFORM_MAX = %g;" % high in js
    assert burn.index("lhp-platform") < burn.index('value="bed"')         # next to the focus, before its choices
    assert "settings.plugins.laserheightprobe.platform_height" in page
    assert settings.DEFAULTS["platform_height"] == 0.0 and low == 0.0     # never below the bare platform
    # saved with its own button, and a lower height asks first
    save = js[js.index("self.uiPlatformSave = function"):js.index("function platformNote")]
    assert 'command("set_platform", {height: want})' in save and "want < had && !window.confirm(" in save
    # the Laser chip and the armed chip carry it when it is not zero
    assert "laser.value += platformNote();" in js and '"ARMED " + self.uiArmClock() + platformNote()' in js


# -- the floors the API checks added (merged 2026-12-07) -----------------------------------------------

def test_a_focus_given_as_a_number_may_not_be_below_the_top_of_what_is_fitted(module, tmp_path):
    bare, _ = flat(module, tmp_path / "bare")
    bare._api_bridge_mode(dict(mode="flat", focus_z=21.5))                # 0.7 mm under the bare bed's focus, 22.2: allowed
    assert bare._grbl.context.focus_z == 21.5
    p, _ = flat(module, tmp_path / "fitted", platform_height=FITTED)
    config = p._checked_loose()
    module_10w = module.config_module.find_module(config["laser_modules"], "10W")
    low, high, why = p._focus_range(config, module_10w, 330.0)
    assert low == pytest.approx(22.2 + FITTED - 1.0) and high == 330.0
    assert why == "1 mm under the focus Z30.70 on top of the 8.5 mm that is on the bed"
    assert bare._focus_range(bare._checked_loose(), module_10w, 330.0)[0] == pytest.approx(21.2)
    with pytest.raises(ValueError):
        p._api_bridge_mode(dict(mode="flat", focus_z=21.5))               # that is inside what is fitted
    assert p._grbl.context is None
    p._api_bridge_mode(dict(mode="flat", focus_z=31.0))
    assert p._grbl.context.focus_z == 31.0


def test_probe_here_from_a_top_does_not_start_inside_what_is_fitted(module, tmp_path):
    from test_api_checks import here_plugin, moves
    p, rig = here_plugin(module, tmp_path, flat_bed_z=13.6, platform_height=FITTED)     # the tap test done
    with pytest.raises(ValueError, match="top .* from 21.1 to 394 mm"):
        p._api_here(dict(top=15.0))                           # above the bare bed (13.6) but 7 mm inside what is on it
    assert moves(rig) == [] and not p._running()
