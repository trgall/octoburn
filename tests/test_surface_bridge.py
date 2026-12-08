"""The LightBurn bridge's surface mode (#87): a flat LightBurn job burned on a measured surface
that is not flat, the head's Z following the height map through surface_plan.Follower.

Recorded LightBurn traffic (the fill from stream_capture_2_1_04.log) through the real bridge over
synthetic surfaces, with the same Sender and Clock as the flat and rotary bridge tests.
"""
import re

import pytest

np = pytest.importorskip("numpy")          # skipped, not a collection error, where numpy is not installed

from lhp_pkg import grbl_bridge as gb
from lhp_pkg import surface as sf
from lhp_pkg import surface_bridge as sb
from lhp_pkg import surface_plan as sp
from lhp_pkg import surface_sources as srcs
from test_grbl_bridge import Clock, axis_words, capture, feed, rig, sent_since

FOCUS = 40.0                                # machine Z of focus on the field's zero
OX, OY = 5.6, 5.7                           # machine minus LightBurn
BOUNDS = (0.0, 0.0, 300.0, 300.0)
RECT = (40.0, 70.0, 150.0, 140.0)           # the measured area: the recorded fill is at X72..113 Y104..107
PAD = sf.ModuleProfile([(-2, -2, 2, 2, 5.0)], name="small pad")      # a module that clears every test slope
TOL = 0.02 + 0.05 + 0.01                    # the Follower's chord tolerance and dead band, and rounding
FIELDS = {
    "ramp": lambda: srcs.plane(RECT, 5.0),
    "ramp along Y": lambda: srcs.plane(RECT, 8.0, direction_deg=90.0),
    "cylinder": lambda: srcs.cylinder(RECT, 40.0, axis="y"),
}
FILL = capture("start-3", "pause-3")        # LightBurn 2.1.04's fill as it streamed it (G91, S51, F1200)


def surface(field, armed=True, clock=None, profile=PAD, **kw):
    """A surface-mode context over this field: (context, clock)."""
    clock = clock or Clock()
    if field.ceiling == sf.INF:
        field = field.with_ceiling("max")
    setup = sp.Setup(field, FOCUS, profile=profile, offset=(OX, OY), bounds=BOUNDS)
    return gb.SurfaceContext(setup, OX, OY, bounds=BOUNDS, laser_until=(clock.t + 900) if armed else None,
                             clock=clock, **kw), clock


def flat(armed=True, clock=None, **kw):
    clock = clock or Clock()
    return gb.FlatContext(FOCUS, OX, OY, bounds=BOUNDS, laser_until=(clock.t + 900) if armed else None,
                          clock=clock, **kw), clock


def segments(lines):
    """Each motion line as (line, (x, y, z) before, (x, y, z) after, power); None where unknown."""
    pos, out = (None, None, None), []
    for line in lines:
        if not line.startswith(("G0", "G1")):
            continue
        w = axis_words(line)
        end = (w.get("X", pos[0]), w.get("Y", pos[1]), w.get("Z", pos[2]))
        out.append((line, pos, end, w.get("S", 0.0)))
        pos = end
    return out


def off_focus(field, a, b):
    """How far the focus is from the surface at both ends and the middle of a move (machine)."""
    worst = 0.0
    for t in (0.0, 0.5, 1.0):
        x, y, z = (a[k] + (b[k] - a[k]) * t for k in range(3))
        h = field.height(x - OX, y - OY)
        assert h is not None, (x, y)
        worst = max(worst, abs(z - FOCUS - h))
    return worst


def power(line):
    """The S of a motion line (0 for anything else)."""
    return axis_words(line).get("S", 0.0) if line.startswith(("G0", "G1")) else 0.0


def run(ctx, clock, lines):
    clock, sender, bridge, session, written = rig(ctx)
    replies = feed(session, bridge, clock, [l.encode() if isinstance(l, str) else l for l in lines])
    return sender, bridge, session, replies


# -- following ----------------------------------------------------------------------------------

@pytest.mark.parametrize("name", sorted(FIELDS))
def test_a_recorded_lightburn_fill_burns_with_every_z_on_the_surface_plus_focus(name):
    field = FIELDS[name]()
    ctx, clock = surface(field)
    sender, bridge, session, replies = run(ctx, clock, FILL)
    assert all(r == "ok" for t, r in replies), [r for t, r in replies if r != "ok"][:3]
    lit = [(a, b) for line, a, b, s in segments(l for l, c in sender.lines) if s > 0]
    assert len(lit) > 60
    assert max(off_focus(field, a, b) for a, b in lit) <= TOL
    zs = [b[2] for a, b in lit]
    hs = [field.height(b[0] - OX, b[1] - OY) for a, b in lit]
    assert max(hs) - min(hs) > 0.25                       # the burns cross real height...
    assert max(zs) - min(zs) >= max(hs) - min(hs) - 2 * TOL   # ...and Z followed it: not one flat Z


def test_the_fill_burns_lightburns_power_at_lightburns_speed_across_the_surface():
    field = FIELDS["cylinder"]()
    ctx, clock = surface(field)
    sender, bridge, session, replies = run(ctx, clock, FILL)
    for line, a, b, s in segments(l for l, c in sender.lines):
        if s > 0:
            w = axis_words(line)
            flat_len = ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5
            full = (flat_len ** 2 + (b[2] - a[2]) ** 2) ** 0.5
            assert s == 51                                # no stretch here needs slowing, so no power scaled
            assert w["F"] == pytest.approx(1200.0 * full / flat_len, abs=1.0)   # the feed for the 3D length


def test_no_powered_line_while_the_head_hops_or_travels():
    # over the crest of a cylinder: burn on one side, travel to the other, burn there
    field = srcs.cylinder(RECT, 40.0, axis="y")
    ctx, clock = surface(field, profile=sf.ModuleProfile.plate(5.0, reach=(3.0, 3.0, 3.0, 3.0)))
    job = ["G90", "M4", "G0 X70Y100", "G1 X75S120F600", "G0 X115Y100", "G1 X120S120F600", "M5", "G0 X70Y130"]
    sender, bridge, session, replies = run(ctx, clock, job)
    assert all(r == "ok" for t, r in replies), replies
    out = [l for l, c in sender.lines]
    segs = segments(out)
    for line, a, b, s in segs:
        if line.startswith("G0"):
            assert " S" not in line                       # a G0 never carries power (the firmware zeroes it too)
        if s > 0:
            assert off_focus(field, a, b) <= TOL          # power only on the surface, never on a lift
    # between the two burns the head went up over the crest (height 22.6 + 5 gap) with G0 only
    first = max(i for i, (line, a, b, s) in enumerate(segs) if s > 0 and b[0] < 90)
    second = min(i for i, (line, a, b, s) in enumerate(segs) if s > 0 and b[0] > 110)
    between = segs[first + 1:second]
    assert between and all(s == 0 for line, a, b, s in between)
    assert max(b[2] for line, a, b, s in between) >= FOCUS + field.range()[1] - 5.0 + 0.5 - 1e-3    # (3 decimals)


def test_the_first_move_and_every_move_after_a_stop_start_with_the_preamble_and_go_up_first():
    ctx, clock = surface(FIELDS["ramp"]())
    clock, sender, bridge, session, written = rig(ctx)
    bridge.machine_z = 250.0
    feed(session, bridge, clock, [b"G90\nG0 X80Y100\n"])
    out = [l for l, c in sender.lines]
    assert out[:5] == ["M5", "G53 ; machine coordinates: no G92 offset can move this job", "G90", "G21", "M211 S1"]
    assert axis_words(out[5]).keys() - {"F"} == {"Z"} and axis_words(out[5])["Z"] >= 250.0
    bridge.reset()                                        # LightBurn's Stop
    mark = len(sender.lines)
    feed(session, bridge, clock, [b"G90\nG0 X90Y100\n"])
    again = sent_since(sender, mark)
    assert again[0] == "M5" and again[1].startswith("G53")
    assert axis_words(next(l for l in again if l.startswith("G0")))["Z"] >= FOCUS + 10.0


# -- refusals end the job in the bridge's alarm -------------------------------------------------

def test_a_burn_over_ground_the_map_does_not_cover_ends_the_job_in_an_alarm_with_the_place_named():
    ctx, clock = surface(FIELDS["ramp"]())
    clock, sender, bridge, session, written = rig(ctx)
    replies = feed(session, bridge, clock, [b"G90", b"M4", b"G0 X120Y100", b"G1 X140S100F600"])
    assert [r for t, r in replies] == ["ok"] * 4
    mark = len(sender.lines)
    reply = session.handle("G1 X170S100F600")             # off the measured area (it ends at X150)
    assert "error:20" in reply and re.search(r"a burn at LightBurn X15\d\.\d\d Y100\.00 .*does not cover", reply)
    assert bridge.state() == "Alarm" and "does not cover" in bridge.error
    assert sender.urgent_lines == ["M410"] and sent_since(sender, mark) == ["M5"]     # beam off, nothing of the move sent
    assert "alarm" in session.handle("G1 X120S100F600")   # everything after it is refused
    bridge.reset()                                        # LightBurn's Stop clears it
    assert bridge.state() == "Idle" and bridge.error is None


def test_a_burn_too_close_under_higher_ground_beside_it_ends_the_job_in_an_alarm():
    wall = srcs.step_up(RECT, 20.0, at=100.0, axis="x")     # 20 mm higher from X100 on
    ctx, clock = surface(wall, profile=sf.ModuleProfile.plate(5.0, reach=(10.0, 10.0, 10.0, 10.0)))
    clock, sender, bridge, session, written = rig(ctx)
    replies = feed(session, bridge, clock, [b"G90", b"M4", b"G0 X60Y100", b"G1 X70S100F600"])
    assert [r for t, r in replies] == ["ok"] * 4          # 30 mm from the wall: clear
    mark = len(sender.lines)
    reply = session.handle("G1 X95S100F600")              # the module's edge reaches over the wall
    assert "error:20" in reply and "laser module within" in reply
    assert bridge.state() == "Alarm" and sender.urgent_lines == ["M410"] and sent_since(sender, mark) == ["M5"]
    assert not any(axis_words(l).get("X", 0) > 90.0 + OX and power(l) > 0 for l in sent_since(sender, 0))


def test_a_map_that_no_longer_holds_refuses_the_next_move_with_the_reason():
    why = []
    ctx, clock = surface(FIELDS["ramp"](), stale=lambda: why[0] if why else None)
    clock, sender, bridge, session, written = rig(ctx)
    assert [r for t, r in feed(session, bridge, clock, [b"G90", b"G0 X80Y100"])] == ["ok", "ok"]
    why.append("the machine was homed after the height map was made: make the map again")
    reply = session.handle("G0 X90Y100")
    assert "homed after the height map" in reply and bridge.state() == "Alarm"
    assert "homed after" in session.handle("$J=G91G21 X5 F800")      # a jog too


def test_the_obstacle_guard_takes_a_travel_over_an_obstacle_and_refuses_a_burn_beside_it():
    field = srcs.plane((0.0, 0.0, 200.0, 250.0), 3.0)
    box = dict(box=[55.0, 100.0, 75.0, 110.0], top=30.0, name="a tape roll")
    ctx, clock = surface(field, obstacles=[box])
    clock, sender, bridge, session, written = rig(ctx)
    replies = feed(session, bridge, clock, [b"G90", b"M4", b"G0 X60Y50", b"G1 X70S100F600",
                                            b"G0 X65Y160", b"G1 X75S100F600"])
    assert [r for t, r in replies] == ["ok"] * 6          # both burns are clear of the roll by the module's reach + 5 mm
    segs = segments(l for l, c in sender.lines)
    i = max(k for k, (line, a, b, s) in enumerate(segs) if s > 0 and b[1] < 100)
    up, across, down = segs[i + 1:i + 4]
    lift = FOCUS + 30.0 + 0.5 - PAD.lowest                # the module's underside 0.5 mm over the roll's top
    assert up[0].startswith("G0 Z") and up[2][2] >= lift - 1e-6                         # up in place first
    assert across[0].startswith("G0 X") and across[2][:2] == pytest.approx((65.0 + OX, 160.0 + OY)) and across[2][2] == up[2][2]
    assert down[0].startswith("G0 Z") and down[2][2] < lift
    assert all(s == 0 for line, a, b, s in (up, across, down))
    reply = session.handle("G1 X65Y95S100F600")           # a burn that brings the module down over the roll
    assert "would come down over a tape roll" in reply and bridge.state() == "Alarm"


# -- dry run ------------------------------------------------------------------------------------

def test_a_dry_run_traces_the_same_path_with_the_beam_never_on():
    field = FIELDS["cylinder"]()
    wet_ctx, clock = surface(field)
    wet, _, _, _ = run(wet_ctx, clock, FILL)
    dry_ctx, clock = surface(field, armed=False, dry_run=True)
    dry, bridge, session, replies = run(dry_ctx, clock, FILL)
    assert all(r == "ok" for t, r in replies)             # no arm needed
    dry_lines = [l for l, c in dry.lines]
    assert not any(l.startswith(("M3", "M4")) for l in dry_lines)
    assert not any(power(l) > 0 for l in dry_lines)
    wet_lines = [re.sub(r" S\d+ ", " S0 ", l) for l, c in wet.lines if not l.startswith("M3")]
    assert dry_lines == wet_lines                         # the same Z, the same feeds: only the beam differs


def test_a_dry_run_refuses_what_the_burn_would_refuse():
    ctx, clock = surface(FIELDS["ramp"](), armed=False, dry_run=True)
    clock, sender, bridge, session, written = rig(ctx)
    feed(session, bridge, clock, [b"G90", b"M4", b"G0 X120Y100"])
    reply = session.handle("G1 X170S100F600")
    assert "does not cover" in reply and bridge.state() == "Alarm"
    assert not any(power(l) > 0 for l, c in sender.lines)


# -- the bridge's other stops, as in flat mode ---------------------------------------------------

def mid_job(kind):
    """A marked flat job half sent in this mode: (sender, bridge, session, clock)."""
    ctx, clock = (surface(FIELDS["ramp"](), module="10W") if kind == "surface" else flat(module="10W"))
    clock, sender, bridge, session, written = rig(ctx, window=1, depth=500)
    sender.instant = False
    for line in ("(lhp head=10W mode=flat)", "G90", "M4", "G0 X80Y100", "G1 X100S120F600", "G1 X110S120F600"):
        assert session.handle(line) == "ok", line
    bridge.pump()
    return sender, bridge, session, clock


def outcome(sender, bridge, session):
    return dict(state=bridge.state(), urgent=list(sender.urgent_lines), last=sender.lines[-1],
                queue=len(bridge.queue), next=session.handle("G1 X115S120F600").split("error:")[-1][:2]
                if bridge.error else "ok", armed=bridge.job_armed)


@pytest.mark.parametrize("event", ["stop", "disarm", "door", "link guard"])
def test_stop_disarm_door_and_link_guard_mid_job_behave_as_in_flat_mode(event):
    seen = {}
    for kind in ("flat", "surface"):
        sender, bridge, session, clock = mid_job(kind)
        if event == "stop":
            bridge.reset()
        elif event in ("disarm", "door"):
            bridge.context.laser_until = None
            assert bridge.disarmed("%s in the middle of the job" % event, wait=(event == "disarm")) is True
        else:
            bridge.fault("the printer stopped answering mid-burn", wait=False)
        seen[kind] = outcome(sender, bridge, session)
        assert seen[kind]["urgent"] == ["M410"] and seen[kind]["last"] == ("M5", False) and seen[kind]["queue"] == 0
        # after LightBurn's Stop the next motion starts again from the preamble, going up first
        bridge.reset()
        mark = len(sender.lines)
        sender.instant = True
        feed(session, bridge, clock, [b"G90\nG0 X90Y100\n"])
        again = sent_since(sender, mark)
        assert again[0] == "M5" and again[1].startswith("G53"), (kind, again[:3])
        assert set(axis_words(next(l for l in again if l.startswith("G0")))) - {"F"} == {"Z"}
    assert seen["surface"] == seen["flat"]
    assert seen["flat"]["state"] == ("Idle" if event == "stop" else "Alarm")


def test_after_a_red_dot_reading_the_next_move_starts_with_the_preamble_and_goes_up_before_across():
    ctx, clock = surface(FIELDS["ramp"]())
    clock, sender, bridge, session, written = rig(ctx)
    feed(session, bridge, clock, [b"G90\nG0 X80Y100\n"])
    bridge.lock_out("measuring a height with the red dot")
    assert "red dot" in session.handle("G0 X90Y100")      # LightBurn waits meanwhile
    sender.where = (150.0, 150.0, 170.0, 0.0)             # where the reading left the head
    bridge.lock_release()
    mark = len(sender.lines)
    assert [r for t, r in feed(session, bridge, clock, [b"G0 X90Y100\n"])] == ["ok"]
    out = sent_since(sender, mark)
    assert out[0] == "M5" and out[1].startswith("G53")
    x, y, z = 150.0, 150.0, 170.0
    for line in out:
        if not line.startswith("G0"):
            continue
        w = axis_words(line)
        if (w.get("X", x), w.get("Y", y)) != (x, y):
            assert z >= 170.0 and w.get("Z", z) >= 170.0, line        # across only at the height it was left
        x, y, z = w.get("X", x), w.get("Y", y), w.get("Z", z)
    assert (x, y) == pytest.approx((90.0 + OX, 100.0 + OY))
    assert z - FOCUS == pytest.approx(FIELDS["ramp"]().height(90.0, 100.0), abs=TOL)


# -- the job marker ------------------------------------------------------------------------------

@pytest.mark.parametrize("marker, ok", [("(lhp head=10W mode=flat)", True), ("(lhp head=10W mode=surface)", True),
                                        ("(lhp head=10W mode=rotary dia=78)", False), ("(lhp head=2W IR mode=flat)", False)])
def test_surface_mode_burns_a_job_from_the_flat_device_and_refuses_one_for_rotary_or_another_laser(marker, ok):
    ctx, clock = surface(FIELDS["ramp"](), module="10W")
    clock, sender, bridge, session, written = rig(ctx)
    replies = [session.handle(l) for l in (marker, "G90", "M4", "G0 X80Y100", "G1 X90S100F600")]
    assert (replies == ["ok"] * 5) is ok, replies
    if not ok:
        assert bridge.state() == "Alarm"


def test_a_burn_with_no_marker_names_the_flat_device_to_send_it_from():
    ctx, clock = surface(FIELDS["ramp"](), module="10W")
    clock, sender, bridge, session, written = rig(ctx)
    replies = [session.handle(l) for l in ("G90", "M4", "G0 X80Y100", "G1 X90S100F600")]
    assert 'device "Snapmaker 10W flat via OctoPrint"' in replies[-1]


# -- the map, as the plugin stores it -------------------------------------------------------------

def test_the_stored_height_map_becomes_a_field_in_lightburn_mm_above_its_lowest_point():
    samples = [dict(machine_x=100.0 + 10 * i, machine_y=50.0 + 10 * j, height=0.1 * i)
               for i in range(5) for j in range(4)]
    field = sb.field_from_map(dict(samples=samples), offset=(2.0, 0.0))
    assert field.height(98.0, 50.0) == pytest.approx(0.0) and field.height(138.0, 80.0) == pytest.approx(0.4)
    assert field.height(97.0, 60.0) is None               # nothing is guessed outside the points
    assert field.ceiling == pytest.approx(0.4)            # unmeasured ground: no taller than the tallest point
    assert sb.points_text(dict(samples=samples)) == "5 x 4 points"
    assert sb.points_text(dict(samples=samples[:-1])) == "19 points"
    with pytest.raises(sf.SurfaceError, match="fewer than 3"):
        sb.field_from_map(dict(samples=samples[:2]), offset=(0.0, 0.0))


def test_a_raised_dry_run_traces_the_same_job_that_much_higher_and_refuses_the_same_burns():
    field = FIELDS["cylinder"]()
    dry_ctx, clock = surface(field, armed=False, dry_run=True)
    dry, _, _, _ = run(dry_ctx, clock, FILL)
    high_ctx, clock = surface(field, armed=False, dry_run=True, lift=20.0)
    high, bridge, session, replies = run(high_ctx, clock, FILL)
    assert all(r == "ok" for t, r in replies)
    low_lines, high_lines = [l for l, c in dry.lines], [l for l, c in high.lines]
    assert len(low_lines) == len(high_lines)
    for a, b in zip(low_lines, high_lines):
        za, zb = axis_words(a).get("Z"), axis_words(b).get("Z")
        assert re.sub(r"Z-?[\d.]+", "", a) == re.sub(r"Z-?[\d.]+", "", b)      # the same lines but for Z
        assert (za is None) == (zb is None) and (za is None or zb == pytest.approx(min(za + 20.0, 330.0), abs=1e-3))
    assert not any(power(l) > 0 for l in high_lines)
    refusals = []
    for ctx_session in (session, run(surface(field, armed=False, dry_run=True)[0], clock, FILL)[2]):
        ctx_session.handle("G90")
        refusals.append(ctx_session.handle("G1 X170S100F600"))
    assert "error:20" in refusals[0] and refusals[0] == refusals[1]   # the same refusal as at focus


def test_a_lift_is_never_applied_to_a_run_that_burns():
    ctx, clock = surface(FIELDS["ramp"](), lift=20.0)              # not a dry run
    sender, bridge, session, replies = run(ctx, clock, FILL)
    lit = [(a, b) for line, a, b, s in segments(l for l, c in sender.lines) if s > 0]
    assert lit and max(off_focus(FIELDS["ramp"](), a, b) for a, b in lit) <= TOL
