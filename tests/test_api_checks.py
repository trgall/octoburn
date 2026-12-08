"""Numbers that arrive through the API are checked before they can reach a G-code line.

JSON carries NaN and Infinity, and every comparison with NaN is false, so a guard written as
"refuse when below the limit" lets NaN through. These tests give each motion-bearing parameter
the values no machine can use, and the values that are numbers but wrong, and expect a refusal
that says the range, with nothing sent to the printer.
"""
import os

import pytest

from helpers import Rig
from test_plugin import BridgeSender, make_plugin, module, rotary_result  # noqa: F401  (module is a fixture)
from lhp_pkg import checks

NAN, INF = float("nan"), float("inf")
NOT_NUMBERS = [NAN, INF, -INF, "NaN", "Infinity", "abc", True, [1], {}]


def moves(rig):
    return [c for c in rig.machine.sent if c.split()[0] in ("G0", "G1", "G28", "M3", "M4")]


# -- the helper ---------------------------------------------------------------------------

@pytest.mark.parametrize("value", NOT_NUMBERS)
def test_the_check_refuses_what_is_not_a_finite_number(value):
    with pytest.raises(ValueError, match="from 1 to 5 mm"):
        checks.number(value, "z", 1.0, 5.0, unit="mm")


def test_the_check_refuses_a_number_outside_its_range_and_says_the_range():
    for value in (0.999, 5.001, -3, 1e300):
        with pytest.raises(ValueError, match="z is .*: it must be from 1 to 5 mm"):
            checks.number(value, "z", 1.0, 5.0, unit="mm")
    assert checks.number("2.5", "z", 1.0, 5.0) == 2.5 and checks.number(5, "z", 1.0, 5.0) == 5.0


def test_the_check_gives_the_default_only_when_nothing_was_given():
    assert checks.number(None, "z", 1.0, 5.0, default=3.0) == 3.0
    assert checks.number("", "z", 1.0, 5.0, default=None) is None
    with pytest.raises(ValueError, match="z is missing: give a number from 1 to 5"):
        checks.number(None, "z", 1.0, 5.0)
    with pytest.raises(ValueError, match="from 1 to 5"):
        checks.number(0, "z", 1.0, 5.0, default=3.0)         # 0 is a value, not "not given"


def test_the_check_wants_whole_numbers_for_counts():
    assert checks.number(4.0, "points", 2, 12, whole=True) == 4
    assert isinstance(checks.number("6", "points", 2, 12, whole=True), int)
    with pytest.raises(ValueError, match="whole number from 2 to 12"):
        checks.number(4.5, "points", 2, 12, whole=True)


def test_a_list_of_numbers_is_checked_one_by_one():
    assert checks.numbers([1, "2", 3.5], "z", 0.0, 5.0) == [1.0, 2.0, 3.5]
    with pytest.raises(ValueError, match=r"z \(number 2\) is nan"):
        checks.numbers([1, NAN], "z", 0.0, 5.0)
    with pytest.raises(ValueError, match="must be 4 numbers"):
        checks.numbers([1, 2, 3], "box", 0.0, 5.0, count=4)
    with pytest.raises(ValueError, match="1 to 2 numbers"):
        checks.numbers([1, 2, 3], "z", 0.0, 5.0, most=2)
    for junk in (5, "12", None, dict(a=1)):
        with pytest.raises(ValueError, match="must be a list"):
            checks.numbers(junk, "z", 0.0, 5.0)


# -- flat mode's focus Z ------------------------------------------------------------------

def flat_plugin(module, tmp_path, **settings):
    from lhp_pkg import grbl_bridge
    rig = Rig()
    rig.machine.security, rig.machine.roll = 0, 0
    rig.machine.rotary = False
    p = make_plugin(module, rig, tmp_path)
    p._settings.values.update(laser_modules="10W = 5.75, 0, 0", flat_bed_z=31.95)
    p._settings.values.update(settings)
    p._grbl = grbl_bridge.Bridge(BridgeSender())
    return p, rig


@pytest.mark.parametrize("focus_z", [NAN, INF, -INF, "NaN", -1, 0, 3.77, 36.69, 330.01, 400])
def test_a_focus_z_below_the_bed_or_above_the_travel_sets_no_mode(module, tmp_path, focus_z):
    # 2026-12-07 review: focus_z 0 was accepted, and the first LightBurn move went G0 Z0.000.
    # The bed's own focus here is 31.95 + 5.75 = 37.70; the fake machine's Z limit is 330.
    p, rig = flat_plugin(module, tmp_path)
    with pytest.raises(ValueError, match="the focus Z is .* from 36.7 to 330 mm .*bare bed's focus Z37.70"):
        p._api_bridge_mode(dict(mode="flat", focus_z=focus_z))
    assert p._grbl.context is None and moves(rig) == []


def test_a_focus_z_at_the_bed_and_above_it_is_accepted(module, tmp_path):
    p, rig = flat_plugin(module, tmp_path)
    for focus_z in (36.7, 37.7, "37.7", 97.7, 330.0):
        assert p._api_bridge_mode(dict(mode="flat", focus_z=focus_z))["mode"] == "flat"
        assert p._grbl.context.focus_z == pytest.approx(float(focus_z))
        p._api_bridge_mode(dict(mode="off"))


@pytest.mark.parametrize("focus_z", [NAN, 0, 9.99, -5])
def test_with_no_bed_height_the_module_must_still_stay_above_z0(module, tmp_path, focus_z):
    p, rig = flat_plugin(module, tmp_path, flat_bed_z=None)
    with pytest.raises(ValueError, match="from 10 to 330 mm .*bed height is not set"):
        p._api_bridge_mode(dict(mode="flat", focus_z=focus_z))
    assert p._grbl.context is None
    assert p._api_bridge_mode(dict(mode="flat", focus_z=10.0))["mode"] == "flat"


def test_a_rotary_y_origin_that_is_not_a_number_sets_no_mode(module, tmp_path):
    from lhp_pkg import grbl_bridge
    rig = Rig()
    rig.machine.security, rig.machine.roll = 0, 0
    p = make_plugin(module, rig, tmp_path)
    p._settings.values.update(laser_modules="10W = 8.6, 0, 0")
    p._grbl = grbl_bridge.Bridge(BridgeSender())
    p._rotary = rotary_result()
    for y_origin in (NAN, INF, "NaN", 5000):
        with pytest.raises(ValueError, match="y_origin is .* from -400 to 400 mm"):
            p._api_bridge_mode(dict(mode="rotary", y_origin=y_origin))
        assert p._grbl.context is None
    assert p._api_bridge_mode(dict(mode="rotary", y_origin=30.0))["mode"] == "rotary"


def test_a_burn_at_a_y_that_is_not_a_number_is_outside_the_body():
    from lhp_pkg import rotary_gcode as rg
    surface = rg.Surface(rotary_result(), 8.6)
    emitter = rg.RotaryEmitter(surface, 25.0)
    emitter.check_burn(100.0)
    with pytest.raises(rg.TranslateError, match="outside the measured body"):
        emitter.check_burn(NAN)


# -- Probe here from a stated top ---------------------------------------------------------

def here_plugin(module, tmp_path, **settings):
    rig = Rig()
    p = make_plugin(module, rig, tmp_path)
    p._settings.values.update(safe_z=None, z_floor=None)
    p._settings.values.update(settings)
    p._api_tap_test({})
    p._job.join(10)
    assert p._session.ok
    rig.machine.sent[:] = []
    rig.machine.z = 100.0
    return p, rig


@pytest.mark.parametrize("top", [NAN, INF, -INF, 0, 5.4, 394.1, 4000])
def test_probe_here_refuses_a_top_below_the_bed_or_above_the_travel(module, tmp_path, top):
    # the head drops to 6 mm above `top` without probing: top 0 was a drop to Z6
    p, rig = here_plugin(module, tmp_path, flat_bed_z=6.5)
    with pytest.raises(ValueError, match="top .* from 5.5 to 394 mm"):
        p._api_here(dict(top=top))
    assert not p._running() and moves(rig) == []


def test_probe_here_refuses_a_top_when_no_floor_is_known(module, tmp_path):
    p, rig = here_plugin(module, tmp_path)
    with pytest.raises(ValueError, match="neither the bed height nor z_floor is set"):
        p._api_here(dict(top=20.0))
    assert moves(rig) == []


def test_probe_here_takes_the_probe_floor_when_the_bed_is_not_set(module, tmp_path):
    p, rig = here_plugin(module, tmp_path, safe_z=60.0, z_floor=3.0)
    with pytest.raises(ValueError, match="from 3 to 394 mm"):
        p._api_here(dict(top=2.0))
    p._api_here(dict(top=20.0))
    p._job.join(10)
    assert not p._job.is_alive()


@pytest.mark.parametrize("height", [NAN, INF, -0.1, 300.5, "x"])
def test_probe_here_refuses_a_height_above_the_bed_outside_0_to_300(module, tmp_path, height):
    p, rig = here_plugin(module, tmp_path, flat_bed_z=6.5)
    with pytest.raises(ValueError, match="the height above the bed is .* from 0 to 300 mm"):
        p._api_here(dict(height=height))
    assert moves(rig) == []


# -- the red dot --------------------------------------------------------------------------

def dot_plugin(module, tmp_path):
    from lhp_pkg import redot
    rig = Rig()
    p = make_plugin(module, rig, tmp_path)
    dm = redot.DotModel(10.11, 65707.8, 3.52, 641.0, 0.0, (19.4, -0.4, 0.0), (-0.5209, 0.0141, -0.8535), (100, 180))
    p._save_json(os.path.join(module.CLOSEUP_DIR, module.DOT_MODEL_FILE), dm.to_dict())
    p._map = dict(nodes=[[0.0] * 11 for _ in range(11)], start=[42.0, 34.0], spacing=[27.0, 29.0],
                  base=dict(x=60.0, y=116.0, z=12.8, machine_x=79.0, machine_y=126.0, machine_z=12.8,
                            focus=21.4, machine_focus=21.4),
                  samples=[dict(x=x, y=y) for x in (60.0, 300.0) for y in (80.0, 260.0)])
    ctx = dict(o=(4.0, -2.5), limits=((0, 0), (330, 350)), z_max=330.0, current=(100.0, 100.0, 200.0),
               hood_touch_z=12.2, max_height=60.0, min_clearance=10.0)
    p._closeup_setup = lambda need_model=True, own_lock=False, allow_rotary=False: (
        dict(headcam_url="http://screen", map_tolerance=0.5, map_focus_gap=None, module_gap=10.0, laser_modules=[],
             flat_bed_z=None, xy_feed=3000), object(), ctx)
    p._closeup_settle = lambda config, c: False
    return p, rig, ctx


@pytest.mark.parametrize("z", [NAN, INF, 0, 37.7, 89.9, 330.1])
def test_the_red_dot_reads_from_no_lower_than_z90_and_no_higher_than_the_travel(module, tmp_path, z):
    p, rig, ctx = dot_plugin(module, tmp_path)
    for command, args in (("dot_measure", dict(x=100.0, y=100.0)),
                          ("dot_map", dict(x0=60, y0=80, x1=260, y1=240, step=40))):
        with pytest.raises(ValueError, match="the reading height z is .* from 90 to 330 mm"):
            getattr(p, "_api_" + command)(dict(args, z=z))
    with pytest.raises(ValueError, match="from 90 to 330 mm"):
        p._api_dot_calibrate(dict(x=100.0, y=115.0, clear=True, z=[180.0, 160.0, 140.0, z]))
    assert moves(rig) == []


@pytest.mark.parametrize("bad", [dict(x=NAN), dict(y=INF), dict(x=1e6), dict(x=None)])
def test_the_red_dot_refuses_a_spot_that_is_not_a_position(module, tmp_path, bad):
    p, rig, ctx = dot_plugin(module, tmp_path)
    for command in ("dot_measure", "dot_calibrate"):
        with pytest.raises(ValueError, match="from -400 to 400 mm"):
            getattr(p, "_api_" + command)(dict(dict(x=100.0, y=100.0, clear=True), **bad))
    assert moves(rig) == []


@pytest.mark.parametrize("bad", [dict(x0=NAN), dict(y1=INF), dict(step=NAN), dict(step=5), dict(step=1e9)])
def test_a_red_dot_map_refuses_a_box_or_step_that_is_not_a_number(module, tmp_path, bad):
    p, rig, ctx = dot_plugin(module, tmp_path)
    with pytest.raises(ValueError, match="it must be from"):
        p._api_dot_map(dict(dict(x0=60, y0=80, x1=260, y1=240, step=40), **bad))
    assert moves(rig) == []


def test_the_red_dot_move_itself_refuses_a_height_below_z90_or_not_a_number(module, tmp_path):
    # whatever the caller checked: the one place every red-dot move is written
    p, rig, ctx = dot_plugin(module, tmp_path)
    config = dict(xy_feed=3000)
    for head in ((100.0, 100.0, NAN), (NAN, 100.0, 170.0), (100.0, 100.0, 0.0), (100.0, 100.0, 89.0)):
        with pytest.raises(ValueError, match="red.dot"):
            p._dot_go(config, ctx, head, 200.0)
    with pytest.raises(ValueError, match="not a position"):
        p._dot_go(config, ctx, (100.0, 100.0, 170.0), NAN)
    assert moves(rig) == []


# -- boxes, grids, the rotary routine -----------------------------------------------------

@pytest.mark.parametrize("box", [[NAN, 0, 10, 10], [0, 0, INF, 10], [0, 0, 10], "0,0,10,10", [0, 0, 10, "x"]])
def test_an_obstacle_or_close_up_box_must_be_four_finite_numbers(module, tmp_path, box):
    # a NaN corner made an obstacle that guarded nothing: every overlap test with it is false
    p = make_plugin(module, Rig(), tmp_path)
    with pytest.raises(ValueError, match="box"):
        p._api_obstacle_add(dict(box=box, height=20))
    with pytest.raises(ValueError, match="box"):
        p._closeup_args(dict(box=box, height=0), dict(closeup_standoff=50.0))
    assert p._obstacles() == []


@pytest.mark.parametrize("height", [NAN, INF, -1, 151])
def test_an_obstacle_height_must_be_a_height(module, tmp_path, height):
    p = make_plugin(module, Rig(), tmp_path)
    with pytest.raises(ValueError, match="closeup_height"):
        p._api_obstacle_add(dict(box=[0, 0, 10, 10], height=height))
    assert p._obstacles() == []


def test_a_grid_with_a_corner_that_is_not_a_number_is_refused(module, tmp_path):
    p = make_plugin(module, Rig(), tmp_path)
    for bad in (dict(x0=NAN), dict(y1=INF), dict(nx=INF), dict(ny=NAN)):
        with pytest.raises(ValueError, match="grid"):
            p._api_grid(dict(dict(x0=0, y0=0, x1=10, y1=10, nx=2, ny=2), **bad))


@pytest.mark.parametrize("bad", [dict(axis_x=NAN), dict(crown=INF), dict(stations=[60.0, NAN, 180.0]),
                                 dict(diameter="nan"), dict(ref_y=-INF)])
def test_the_rotary_routine_refuses_a_parameter_that_is_not_a_finite_number(bad):
    from lhp_pkg import rotary_job
    good = dict(axis_x=164.0, crown=143.0, stations=[60.0, 120.0, 180.0], diameter=78.0, y_chuck_limit=250.0)
    assert rotary_job.params(dict(good))["axis_x"] == 164.0
    with pytest.raises(rotary_job.RotaryError, match="not a number the machine can use"):
        rotary_job.params(dict(good, **bad))


@pytest.mark.parametrize("how", [dict(to=NAN), dict(by=INF), dict(to=721), dict(by="x")])
def test_turning_the_rotary_refuses_an_angle_that_is_not_a_number(module, tmp_path, how):
    rig = Rig()
    p = make_plugin(module, rig, tmp_path)
    with pytest.raises(ValueError, match="from -720 to 720 degrees"):
        p._api_rotary_turn(how)
    assert moves(rig) == []


def test_a_number_given_as_text_or_typed_wrong_is_refused_by_the_plain_reader(module):
    for value in (NAN, INF, "nan", "inf", True):
        with pytest.raises(ValueError, match="not a number"):
            module._float(dict(v=value), "v")
    assert module._float(dict(v="-1.5"), "v") == -1.5 and module._float({}, "v", required=False) is None


# -- a height map that dips into the laser module's gap -------------------------------------

def test_a_map_is_checked_against_the_module_gap_when_it_is_made_and_when_it_is_loaded(module, tmp_path):
    rig = Rig(surface=lambda x, y: 10.0 + 0.05 * (x - 120))    # a wedge: 3 mm over the probed 60 mm
    rig.machine.rotary = False
    p = make_plugin(module, rig, tmp_path)
    p._api_save_points(dict(text="\n".join("%d %d" % (x, y) for x in (120, 150, 180) for y in (100, 130, 160))))
    p._api_start({})
    p._job.join(20)
    p._settings.values["module_gap"] = 2.0
    with pytest.raises(ValueError, match="dips .* below the lowest probed point.*only 2.0 mm above the work.*Probe a wider area"):
        p._api_map_build({})
    assert p._map is None and not (tmp_path / "height_map.json").exists()
    p._settings.values["module_gap"] = 10.0                  # the bare 10W hood: the same dip leaves it clear
    built = p._api_map_build({})["height_map"]
    assert any("dips up to" in w for w in built["warnings"])
    assert not any("Set the laser's focus gap" in w for w in built["warnings"])      # module_gap is the gap
    assert built["focus_gap"] == 10.0
    p._settings.values["module_gap"] = 1.5                   # a nozzle fitted since: the one Module gap setting
    del rig.machine.sent[:]
    with pytest.raises(ValueError, match="the height map was not loaded: .*it could touch"):
        p._api_map_load({})
    assert not any(c.startswith(("M421", "G1029", "M420 S1")) for c in rig.machine.sent)
    p._settings.values["module_gap"] = 10.0
    p._settings.values["map_focus_gap"] = 1.5                # the old, separate setting is not read any more
    assert p._api_map_load({})["ok"]
