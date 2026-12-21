"""The calibration crosses wherever LightBurn burned them: the last burn's record, the crosses
found in it, their use by the crosses step of the camera calibration, and the paper check."""
import json
import os
import re
import time

import pytest

from lhp_pkg import burns, crosses
from test_burns import fake_closeup, flat, plugin_with_bridge, settle
from test_grbl_bridge import feed
from test_plugin import module  # noqa: F401  (module is a fixture)

FOUR = [(50.0, 90.0), (150.0, 90.0), (50.0, 200.0), (150.0, 210.0)]


def cross_lines(x, y, arm=8.0, parts=1, back=False, passes=1):
    """One cross as LightBurn sends it in line mode: a travel to each line's end, then the line
    (in `parts` pieces, from either end, `passes` times, back and forth)."""
    out = []
    for dx, dy in ((1, 0), (0, 1)):
        ends = [(x - dx * arm, y - dy * arm), (x + dx * arm, y + dy * arm)]
        if back:
            ends.reverse()
        out.append("G0 X%.3fY%.3f" % ends[0])
        for _ in range(passes):
            (x0, y0), (x1, y1) = ends
            for n in range(1, parts + 1):
                out.append("G1 X%.3fY%.3fS120F1200" % (x0 + (x1 - x0) * n / parts, y0 + (y1 - y0) * n / parts))
            ends.reverse()
    return out


def job(centres, **kw):
    lines = ["(lhp head=10W mode=flat)", "G90", "M4 S0"]
    for x, y in centres:
        lines += cross_lines(x, y, **kw)
    return [line.encode() for line in lines + ["G0 X0Y0S0", "M5", "M2"]]


def segments(centres, **kw):
    """The burned lines of job(centres), as the record keeps them."""
    out, at = [], None
    for line in (l.decode() for l in job(centres, **kw)):
        if line[:2] in ("G0", "G1"):
            x, y = (float(v) for v in re.match(r"G[01] X([\d.]+)Y([\d.]+)", line).groups())
            if line.startswith("G1"):
                out.append([at[0], at[1], x, y])
            at = (x, y)
    return out


def burned(lines):
    """The record of a job fed through a real bridge in flat mode."""
    clock, bridge, session, tracker = flat()
    bridge.stop_watch = tracker.stopped
    assert all(r == "ok" for t, r in feed(session, bridge, clock, lines))
    return burns.last_record(settle(clock, bridge, lambda: tracker.step(bridge.state())))


# -- the record -------------------------------------------------------------------------------

def test_the_bridge_leaves_the_burned_lines_of_a_flat_job_in_lightburn_mm():
    record = burned(job(FOUR[:1]))
    assert record["segments"] == [[42.0, 90.0, 58.0, 90.0], [50.0, 82.0, 50.0, 98.0]]   # never the travels
    assert record["mode"] == "flat" and record["focus_z"] == 22.2 and record["time"] <= record["end"]
    assert not record["alarm"] and not record["stopped"] and not record["segments_full"]
    json.dumps(record)                                        # it is kept as a file


def test_a_big_job_is_marked_too_large_instead_of_growing_without_limit():
    lines = ["(lhp head=10W mode=flat)", "G90", "M4 S0", "G0 X10Y10"]
    lines += ["G1 X%.1fY%.2fS100F3000" % (10 + (n % 2) * 50, 10 + (n // 2) * 0.01) for n in range(1, burns.SEGMENTS_MAX + 60)]
    record = burned([line.encode() for line in lines + ["M5", "M2"]])
    # none of its lines are kept: it is no calibration burn, and an engraving must not cost memory
    assert record["segments"] == [] and record["segments_full"] and record["lines"] == burns.SEGMENTS_MAX + 59
    assert "too many to be the crosses" in crosses.usable(record)["why"]
    assert burns.unpack(burns.pack(record)) == record


def test_a_stop_in_the_middle_of_the_burn_is_noted_and_a_stop_after_it_is_not():
    clock, bridge, session, tracker = flat()
    bridge.stop_watch = tracker.stopped
    for line in job(FOUR)[:8]:                                # no pumping: the lines wait in the bridge
        session.handle(line.decode())
    assert bridge.queue
    bridge.reset()                                            # LightBurn's Stop
    assert burns.last_record(settle(clock, bridge, lambda: tracker.step(bridge.state())))["stopped"] is True
    clock, bridge, session, tracker = flat()
    bridge.stop_watch = tracker.stopped
    feed(session, bridge, clock, job(FOUR))
    clock.t = bridge.busy_until + 0.5
    bridge.reset()                                            # everything was sent and done: a disconnect, say
    assert burns.last_record(settle(clock, bridge, lambda: tracker.step(bridge.state())))["stopped"] is False


def test_a_failing_stop_watcher_never_gets_in_the_way_of_a_stop():
    clock, bridge, session, tracker = flat()
    bridge.stop_watch = lambda: 1 / 0
    for line in job(FOUR)[:8]:
        session.handle(line.decode())
    bridge.reset()
    assert not bridge.queue and bridge.state() == "Idle"


# -- the crosses in it ------------------------------------------------------------------------

@pytest.mark.parametrize("kw", [dict(), dict(parts=4), dict(back=True), dict(passes=2), dict(passes=3, parts=3, back=True),
                                dict(arm=4.0), dict(arm=15.0)])
def test_crosses_are_found_however_lightburn_sends_them(kw):
    found, other = crosses.find(segments(FOUR, **kw))
    assert [(c["x"], c["y"]) for c in found] == sorted(FOUR, key=lambda c: (c[1], c[0])) and other == 0
    assert all(c["size"] == 2 * kw.get("arm", 8.0) for c in found)


def test_the_crosses_come_through_the_bridge_too():
    out = crosses.usable(burned(job(FOUR, parts=2, passes=2)))
    assert [(c["x"], c["y"]) for c in out["crosses"]] == [(50.0, 90.0), (150.0, 90.0), (50.0, 200.0), (150.0, 210.0)]
    assert out["why"] is None and out["notes"] == []


def test_pieces_of_one_line_are_one_stroke_and_separate_lines_are_not():
    assert crosses.strokes([[0, 0, 5, 0], [10, 0, 5, 0], [10.3, 0.1, 16, 0.1]]) == [(0.0, 0.0, 16.0, 0.0)]
    assert len(crosses.strokes([[0, 0, 5, 0], [6, 0, 10, 0]])) == 2          # a 1 mm gap: two lines
    assert len(crosses.strokes([[0, 0, 5, 0], [0, 1, 5, 1]])) == 2           # side by side: two lines
    assert len(crosses.strokes([[0, 0, 5, 0], [5, 0, 5, 5]])) == 2           # a corner: two lines
    assert crosses.strokes([[0, 0, 4, 0], [6, 0, 10, 0], [3.8, 0, 6.2, 0]]) == [(0.0, 0.0, 10.0, 0.0)]   # the bridging piece


@pytest.mark.parametrize("lines,why", [
    ([[10, 10, 90, 10], [90, 10, 90, 90], [90, 90, 10, 90], [10, 90, 10, 10]], "not a set of crosses"),   # a box
    ([[0, 0, 16, 16], [0, 16, 16, 0]], "not a set of crosses"),                     # an X: its lines are not along X and Y
    ([[42, 90, 58, 90], [42, 82, 42, 98]], "not a set of crosses"),                 # a T on its side: not crossing in the middle
    ([[42, 90, 58, 90], [50, 88, 50, 92]], "not a set of crosses"),                 # one line far too short
    ([[20, 90, 80, 90], [50, 60, 50, 120]], "not a set of crosses"),                # 60 mm: too big
    ([], "not a set of crosses"),
])
def test_a_job_that_is_not_crosses_is_refused_in_plain_words(lines, why):
    out = crosses.usable(dict(mode="flat", segments=lines, time=1.0))
    assert out["crosses"] == [] and why in out["why"] and "two lines 8 to 30 mm long" in out["why"]


def test_three_crosses_are_enough_two_are_not_and_four_are_better():
    three = crosses.usable(dict(mode="flat", segments=segments(FOUR[:3])))
    assert len(three["crosses"]) == 3 and "4 give a better check" in three["notes"][0]
    two = crosses.usable(dict(mode="flat", segments=segments(FOUR[:2])))
    assert two["crosses"] == [] and "only 2 crosses, at (50, 90) and (150, 90): at least 3 are needed" in two["why"]
    assert crosses.usable(dict(mode="flat", segments=segments(FOUR)))["notes"] == []


def test_crosses_on_one_line_or_all_close_together_are_refused():
    row = crosses.usable(dict(mode="flat", segments=segments([(40.0, 100.0), (120.0, 100.0), (200.0, 105.0)])))
    assert row["crosses"] == [] and "all on one line" in row["why"]
    huddle = crosses.usable(dict(mode="flat", segments=segments([(100.0, 100.0), (125.0, 100.0), (100.0, 125.0)])))
    assert huddle["crosses"] == [] and "within 35 mm of each other" in huddle["why"]
    assert crosses.spread([(0, 0), (100, 0), (50, 30)]) == (100.0, 30.0)


def test_a_cross_with_something_burned_on_it_does_not_count_and_marks_elsewhere_do_not_matter():
    label = [[100.0, 300.0, 140.0, 300.0], [100.0, 305.0, 140.0, 305.0]]         # two lines far from every cross
    found, other = crosses.find(segments(FOUR) + label)
    assert len(found) == 4 and other == 2
    scribble = [[45.0, 95.0, 55.0, 99.0]]                                        # across the first cross
    found, other = crosses.find(segments(FOUR) + scribble)
    assert [(c["x"], c["y"]) for c in found] == [(150.0, 90.0), (50.0, 200.0), (150.0, 210.0)]


def test_the_record_must_be_a_flat_burn_and_a_stopped_one_is_said():
    assert "no burn" in crosses.usable(None)["why"]
    assert "rotary job" in crosses.usable(dict(mode="rotary", segments=[]))["why"]
    out = crosses.usable(dict(mode="flat", segments=segments(FOUR), stopped=True))
    assert len(out["crosses"]) == 4 and "was stopped before it finished" in out["notes"][0]
    out = crosses.usable(dict(mode="flat", segments=segments(FOUR), alarm=True))
    assert "ended in an alarm" in out["notes"][0]


# -- the paper's outline ------------------------------------------------------------------------

SHEET = [(20.0, 30.0), (230.0, 30.0), (230.0, 300.0), (20.0, 300.0)]


def test_how_far_inside_the_paper_a_point_is_whichever_way_round_its_corners_run():
    for polygon in (SHEET, SHEET[::-1]):
        assert crosses.inside(polygon, 30.0, 100.0) == pytest.approx(10.0)
        assert crosses.inside(polygon, 10.0, 100.0) == pytest.approx(-10.0)
        assert crosses.inside(polygon, 125.0, 165.0) == pytest.approx(105.0)


def test_the_safe_box_is_the_sheet_less_the_margin_and_smaller_for_a_turned_sheet():
    assert crosses.safe_box(SHEET, 10.0) == pytest.approx([30.0, 40.0, 220.0, 290.0], abs=0.01)
    turned = [(100.0, 20.0), (240.0, 160.0), (140.0, 260.0), (0.0, 120.0)]
    box = crosses.safe_box(turned, 10.0)
    assert all(crosses.inside(turned, x, y) >= 10.0 - 1e-6 for x in (box[0], box[2]) for y in (box[1], box[3]))
    assert box[2] - box[0] > 60 and box[3] - box[1] > 60
    assert crosses.safe_box([(0, 0), (15, 0), (15, 15), (0, 15)], 10.0) is None


def test_a_cross_with_an_arm_off_the_paper_is_named():
    marks = [dict(x=60.0, y=100.0, size=16.0), dict(x=226.0, y=100.0, size=16.0), dict(x=300.0, y=100.0, size=16.0)]
    assert crosses.off_paper(SHEET, marks) == marks[1:]


# -- the paper in a photo -----------------------------------------------------------------------

np = pytest.importorskip("numpy")

from lhp_pkg import compositor as co, cvio  # noqa: E402
from lhp_pkg.closeup_libs import CloseupError  # noqa: E402
from test_closeup_plugin import O, true_model  # noqa: E402


def photo(paint, dark=40, w=1024, h=1280):
    import cv2
    img = np.full((h, w), dark, np.uint8)
    paint(img, cv2)
    return np.dstack([img] * 3)


def test_a_light_sheet_on_a_dark_bed_is_found_with_its_corners():
    found = cvio.find_paper(photo(lambda img, cv2: cv2.rectangle(img, (200, 300), (700, 1000), 230, -1)))
    assert found["edges"] == [] and found["contrast"] > 150
    us, vs = [u for u, v in found["polygon"]], [v for u, v in found["polygon"]]
    for got, real in zip((min(us), max(us), min(vs), max(vs)), (200, 700, 300, 1000)):
        assert abs(got - real) <= 8                            # the photo is looked at 4x smaller
    for u, v in ((205, 305), (695, 305), (205, 995), (695, 995)):   # its corners are not cut off
        assert crosses.inside(found["polygon"], u, v) > -6


def test_tape_on_the_corners_and_light_things_beside_the_work_area_are_not_the_sheet():
    def paint(img, cv2):
        cv2.rectangle(img, (200, 300), (700, 1000), 230, -1)
        cv2.rectangle(img, (660, 260), (760, 320), 200, -1)    # tape over a corner, sticking out
        cv2.rectangle(img, (0, 1150), (1023, 1279), 220, -1)   # the enclosure's light floor in front of the bed
    with pytest.raises(CloseupError, match="more than one light patch"):
        cvio.find_paper(photo(paint))
    found = cvio.find_paper(photo(paint), keep=[[60, 100], [960, 100], [960, 1100], [60, 1100]])
    assert max(u for u, v in found["polygon"]) <= 708 and min(v for u, v in found["polygon"]) >= 292


def test_a_sheet_that_runs_off_the_photo_says_which_edge():
    found = cvio.find_paper(photo(lambda img, cv2: cv2.rectangle(img, (0, 300), (600, 1000), 230, -1)))
    assert found["edges"] == ["left"]


@pytest.mark.parametrize("paint,why", [
    (lambda img, cv2: None, "one even brightness"),
    (lambda img, cv2: cv2.rectangle(img, (200, 300), (700, 1000), 60, -1), "does not stand out"),
    (lambda img, cv2: cv2.rectangle(img, (500, 600), (560, 660), 230, -1), "no sheet of paper found"),
    (lambda img, cv2: cv2.rectangle(img, (10, 10), (1010, 1270), 230, -1), "nearly all"),
    (lambda img, cv2: (cv2.rectangle(img, (100, 200), (500, 600), 230, -1),
                       cv2.rectangle(img, (600, 700), (950, 1100), 230, -1)), "more than one light patch"),
    (lambda img, cv2: (cv2.rectangle(img, (200, 300), (800, 1000), 230, -1),
                       cv2.rectangle(img, (500, 600), (800, 1000), 40, -1)), "not the shape of a sheet"),
])
def test_when_the_paper_cannot_be_trusted_it_says_why_and_guesses_nothing(paint, why):
    with pytest.raises(CloseupError, match=why):
        cvio.find_paper(photo(paint))


# -- through the plugin -------------------------------------------------------------------------

def burn_crosses(module, tmp_path, centres=FOUR, **kw):
    p, rig_, screen, clock, bridge, session = plugin_with_bridge(module, tmp_path)
    fake_closeup(p)                                           # no automatic close-up after the burn
    assert all(r == "ok" for t, r in feed(session, bridge, clock, job(centres, **kw)))
    settle(clock, bridge, p._burns_step)
    return p, rig_, screen


def test_the_card_says_where_the_crosses_of_the_last_burn_are_and_a_restart_keeps_them(module, tmp_path):
    p, rig_, screen = burn_crosses(module, tmp_path)
    assert p._status()["closeup"]["calib"]["burn"] is not None
    burn = p._status()["closeup"]["calib"]["burn"]
    assert burn["usable"] and burn["crosses"] == [[50.0, 90.0], [150.0, 90.0], [50.0, 200.0], [150.0, 210.0]]
    assert burn["text"] == "4 crosses found in the last burn, at LightBurn (50, 90), (150, 90), (50, 200) and (150, 210)."
    assert burn["time"] > 1e9 and burn["notes"] == []
    assert os.path.exists(os.path.join(str(tmp_path), burns.LAST_FILE))
    p._last_burn = p._calib_burn_cache = None                 # as after a restart: read from the file
    assert p._status()["closeup"]["calib"]["burn"]["crosses"] == burn["crosses"]


def test_before_any_burn_and_after_a_job_that_is_not_crosses_the_card_says_so(module, tmp_path):
    from test_burns import JOB
    p, rig_, screen, clock, bridge, session = plugin_with_bridge(module, tmp_path)
    assert p._status()["closeup"]["calib"]["burn"] is None
    fake_closeup(p)
    feed(session, bridge, clock, JOB)
    settle(clock, bridge, p._burns_step)
    burn = p._status()["closeup"]["calib"]["burn"]
    assert not burn["usable"] and burn["crosses"] == []
    assert "cannot be used for the markers or the crosses" in burn["text"] and "fixed places (60, 100)" in burn["text"]
    assert burn["kind"] is None and burn["markers"] == []


def poses_of(tmp_path, session):
    with open(os.path.join(str(tmp_path), "closeup", "calib", session, "poses.json")) as handle:
        return json.load(handle)


def stub_photos(p, module, monkeypatch):
    """The capture's checks and plan run; the photo job itself does not."""
    class Still(object):
        def __init__(self, *a, **kw):
            pass

        def start(self):
            p._closeup_finished()

        def is_alive(self):
            return False
    monkeypatch.setattr(module, "_CloseupThread", Still)


def test_the_cross_photos_go_to_the_crosses_of_the_last_burn(module, tmp_path, monkeypatch):
    p, rig_, screen = burn_crosses(module, tmp_path)
    stub_photos(p, module, monkeypatch)
    out = p._api_closeup_calib_capture(dict(stage="cross", clear=True))
    assert out["positions"] == "burn" and out["crosses"] == sorted(FOUR)
    assert "Photographing the 4 crosses found in the last burn" in out["note"]
    info = poses_of(tmp_path, out["session"])
    assert info["positions"] == "burn" and out["photos"] == 16
    assert sorted(set(tuple(q["lb"]) for q in info["poses"])) == sorted(FOUR)
    model = true_model()
    for q in info["poses"]:                                   # every photo has its own cross well inside it
        u, v = model.project((q["x"], q["y"], q["z"]), [[q["lb"][0] + O[0], q["lb"][1] + O[1], 0.0]])[0]
        assert 100 < u < model.width - 100 and 100 < v < model.height - 100


def test_the_fixed_places_stay_as_the_explicit_choice_and_the_fallback(module, tmp_path, monkeypatch):
    fixed = [(60.0, 100.0), (60.0, 250.0), (200.0, 100.0), (200.0, 250.0)]
    p, rig_, screen = burn_crosses(module, tmp_path)
    stub_photos(p, module, monkeypatch)
    out = p._api_closeup_calib_capture(dict(stage="cross", clear=True, positions="fixed"))
    assert out["positions"] == "fixed" and out["crosses"] == fixed and out["note"] is None
    given = p._api_closeup_calib_capture(dict(stage="cross", clear=True, crosses=[[70, 110], [190, 110], [70, 240]]))
    assert given["positions"] == "given" and len(given["crosses"]) == 3
    with pytest.raises(ValueError, match="positions must be"):
        p._api_closeup_calib_capture(dict(stage="cross", clear=True, positions="anywhere"))
    # a last burn that is not crosses: the fixed places, and it says why
    p2, rig2, screen2 = burn_crosses(module, tmp_path / "two", centres=FOUR[:2])
    stub_photos(p2, module, monkeypatch)
    out = p2._api_closeup_calib_capture(dict(stage="cross", clear=True))
    assert out["positions"] == "fixed" and out["crosses"] == fixed
    assert "only 2 crosses" in out["note"] and "fixed places" in out["note"]
    with pytest.raises(ValueError, match="only 2 crosses.*burn the crosses from LightBurn first"):
        p2._api_closeup_calib_capture(dict(stage="cross", clear=True, positions="burn"))


def test_with_no_burn_recorded_the_step_is_what_it_always_was(module, tmp_path, monkeypatch):
    p, rig_, screen, clock, bridge, session = plugin_with_bridge(module, tmp_path)
    stub_photos(p, module, monkeypatch)
    out = p._api_closeup_calib_capture(dict(stage="cross", clear=True))
    assert out["positions"] == "fixed" and out["note"] is None and out["photos"] == 16
    with pytest.raises(ValueError, match="No burn sent from LightBurn has been recorded yet"):
        p._api_closeup_calib_capture(dict(stage="cross", clear=True, positions="burn"))


def test_a_recorded_cross_the_camera_cannot_reach_is_left_out_and_said(module, tmp_path, monkeypatch):
    far = [(50.0, 90.0), (150.0, 90.0), (50.0, 200.0), (300.0, 210.0)]
    p, rig_, screen = burn_crosses(module, tmp_path, centres=far)
    stub_photos(p, module, monkeypatch)
    out = p._api_closeup_calib_capture(dict(stage="cross", clear=True))
    assert out["positions"] == "burn" and len(out["crosses"]) == 3 and out["photos"] == 12
    assert "cannot reach the cross at (300, 210)" in out["note"]


def overview(p, sheet, head=(160.0, 170.0, 290.0), age=0.0, now=None):
    """An overview photo of a white sheet (LightBurn box) on the dark bed, the floor beside it light,
    taken age seconds before now (the test's burns happen on a clock of their own: test_burns.Wall)."""
    raster = np.full((700, 640), 40, np.uint8)                # the bed, 2 px/mm, LightBurn (0, 0) bottom left
    x0, y0, x1, y1 = sheet
    raster[int((350 - y1) * 2):int((350 - y0) * 2), int(x0 * 2):int(x1 * 2)] = 235
    img = co.render_photo(raster, dict(x0=0.0, y1=350.0, dpm=2.0), true_model(), head, O, 0.0, background=215)
    p._headcam_jpeg = cvio.encode(img, 95)
    p._headcam_pose = dict(x=head[0], y=head[1], z=head[2], time=(now or time.time()) - age, mesh=False)


def test_the_paper_check_says_where_the_paper_is_in_lightburn_mm_and_moves_nothing(module, tmp_path):
    p, rig_, screen, clock, bridge, session = plugin_with_bridge(module, tmp_path)
    overview(p, (30.0, 60.0, 240.0, 330.0))
    before = len(screen.requests)
    out = p._api_closeup_calib_paper({})
    assert out["found"] and not out["rough"] and len(screen.requests) == before
    assert out["bounds"] == pytest.approx([30.0, 60.0, 240.0, 330.0], abs=3.0)
    assert out["safe"] == pytest.approx([40.0, 70.0, 230.0, 320.0], abs=4.0)
    assert out["text"].startswith("Paper found: it covers LightBurn X ") and "10 mm in from its edges" in out["text"]
    assert any("Paper check: Paper found" in line for line in p._log)


def test_an_old_overview_is_not_used_unless_a_new_one_is_asked_for(module, tmp_path):
    p, rig_, screen, clock, bridge, session = plugin_with_bridge(module, tmp_path)
    with pytest.raises(ValueError, match="there is no overview photo yet.*photo: true"):
        p._api_closeup_calib_paper({})
    overview(p, (30.0, 60.0, 240.0, 330.0), age=3600.0)
    with pytest.raises(ValueError, match="60 min old"):
        p._api_closeup_calib_paper({})
    taken = []
    p._api_head_photo = lambda data: (taken.append(data), overview(p, (30.0, 60.0, 240.0, 330.0)))
    assert p._api_closeup_calib_paper(dict(photo=True))["found"] and taken == [{}]


def test_a_bed_the_paper_does_not_stand_out_from_gives_no_guess(module, tmp_path):
    p, rig_, screen, clock, bridge, session = plugin_with_bridge(module, tmp_path)
    overview(p, (0.0, 0.0, 0.0, 0.0))                         # no paper at all
    out = p._api_closeup_calib_paper({})
    assert out["found"] is False and "bounds" not in out
    assert "could not be found reliably" in out["text"] and "Nothing is guessed" in out["text"]


def test_without_a_calibration_in_use_the_paper_is_placed_roughly_and_says_so(module, tmp_path):
    p, rig_, screen, clock, bridge, session = plugin_with_bridge(module, tmp_path)
    os.remove(os.path.join(str(tmp_path), "closeup", "camera_model.json"))
    p._camera_model = None
    overview(p, (30.0, 60.0, 240.0, 330.0))
    out = p._api_closeup_calib_paper({})
    assert out["found"] and out["rough"] and out["margin"] == 25.0 and "good to about 15 mm only" in out["text"]
    assert out["bounds"] == pytest.approx([30.0, 60.0, 240.0, 330.0], abs=15.0)


def test_a_recorded_cross_off_the_paper_in_the_overview_is_warned_of(module, tmp_path):
    p, rig_, screen = burn_crosses(module, tmp_path)          # crosses at X 50 and 150
    burnt = p._last_burn["end"]
    overview(p, (30.0, 60.0, 140.0, 330.0), now=burnt, age=600.0)   # the paper ends at X 140
    burn = p._status()["closeup"]["calib"]["burn"]
    assert burn["off_paper"] == [[150.0, 90.0], [150.0, 210.0]]
    assert "The crosses at (150, 90) and (150, 210) are not wholly on the sheet" in burn["notes"][-1]
    assert p._api_closeup_calib_paper({})["off_paper"] == burn["off_paper"]
    overview(p, (30.0, 60.0, 240.0, 330.0), now=burnt + 60)   # a new overview: all four on it
    assert p._status()["closeup"]["calib"]["burn"]["off_paper"] == []
    overview(p, (30.0, 60.0, 140.0, 330.0), now=burnt, age=3 * 3600.0)   # a photo from long before the burn: not compared
    assert p._status()["closeup"]["calib"]["burn"]["off_paper"] == []
