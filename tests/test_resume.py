# coding=utf-8
"""resume.py: the record of a stopped job and the plan to go on with it. Pure; the job lines are
read by the bridge's own Reader, so the State mapping is the real one."""
import hashlib
import json
import os
import time

import pytest

from lhp_pkg import resume
from lhp_pkg import rotary_gcode as rg
from lhp_pkg.resume import CONTINUE, EDITED, NOT_THIS_JOB, PASS_OVER, RESUME

HEAD = ["(lhp head=10W mode=flat)", "G00 G17 G40 G21 G54", "G90", "M4 S0"]
TAIL = ["M5", "G0 X0Y0", "M2"]


def vector_job(steps=30):
    """Open stair-shaped paths, absolute: no two targets coincide."""
    lines = list(HEAD)
    for k in range(steps):
        x, y = 10 + 7 * k, 20 + 3 * k
        lines += ["G0 X%dY%d" % (x, y), "G1 X%dS100F1200" % (x + 5), "G1 Y%d" % (y + 5),
                  "G1 X%d" % (x + 10), "G1 Y%d" % (y + 10)]
    return lines + TAIL


def raster_job(rows=40, cols=100):
    """As LightBurn sends an image: relative 0.1 mm moves with S on each, alternate rows reversed."""
    lines = HEAD + ["G0 X50Y60", "G91"]
    for r in range(rows):
        for c in range(cols):
            lines.append("G1 X%s0.1S%d%s" % ("-" if r % 2 else "", (r * 31 + c * 17) % 5 * 20,
                                             "F6000" if not (r or c) else ""))
        lines.append("G0 Y0.1")
    return lines + ["G90"] + TAIL


def reader():
    return rg.Reader(axes=("X", "Y"), s_max=1000.0)


def send(lines, allowance=8):
    """Feed lines to a Tracker the way the bridge will: Reader first, then the state it is left in."""
    rd, tracker = reader(), resume.Tracker(allowance=allowance)
    for line in lines:
        mv = rd.feed_line(line)
        tracker.feed(line, resume.State.of(rd), mv is not None, bool(mv and mv["fire"]))
    return tracker


def burns(lines):
    """{index: True if the line burns} for every motion line, by the Reader."""
    rd, chain, out = reader(), resume.Chain(), {}
    for line in lines:
        n, mv = chain.add(line), rd.feed_line(line)
        if mv is not None:
            out[n] = bool(mv["fire"])
    return out


def resend(record, lines, overlap=0):
    """Send the job again through a Verifier: (verdicts by line, the verifier, reader state at N)."""
    verifier, rd, verdicts, at_n = resume.Verifier(record, overlap), reader(), [], None
    for line in lines:
        verdict = verifier.feed(line)
        verdicts.append(verdict)
        if verdict in (EDITED, NOT_THIS_JOB):
            break
        if verdict == RESUME:
            at_n = resume.State.of(rd)
        rd.feed_line(line)
    return verdicts, verifier, at_n


def stopped(lines, count, allowance=8, **kw):
    return send(lines[:count], allowance).record(reason="test", **kw)


# ---- identity ----

def test_lines_are_numbered_from_the_job_marker():
    chain = resume.Chain()
    assert [chain.add(line) for line in HEAD] == [0, 1, 2, 3]
    assert chain.n == 4


def test_the_digest_is_a_sha256_chained_over_the_lines():
    chain, digest = resume.Chain(), b"\0" * 32
    for line in HEAD:
        chain.add(line)
        digest = hashlib.sha256(digest + line.encode()).digest()
    assert chain.digest == digest.hex()


def test_line_ends_and_outer_spaces_do_not_change_the_digest():
    a, b = resume.Chain(), resume.Chain()
    for line in HEAD:
        a.add(line)
        b.add("  " + line + " \r\n")
    assert a.digest == b.digest


def test_a_blank_line_from_the_status_poll_is_not_counted():
    a, b = resume.Chain(), resume.Chain()
    for line in HEAD:
        a.add(line)
        assert b.add("\n") is None
        b.add(line)
    assert (a.n, a.digest) == (b.n, b.digest)


@pytest.mark.parametrize("other", ["g90", "G90 ", "G 90", "G90 ; x", "G91"])
def test_anything_else_changed_in_a_line_changes_the_digest(other):
    a, b = resume.Chain(), resume.Chain()
    a.add("G90")
    b.add(other)
    assert (a.digest == b.digest) == (other.strip() == "G90")


def test_the_same_lines_in_another_order_have_another_digest():
    a, b = resume.Chain(), resume.Chain()
    for x, y in (("G1 X1", "G1 X2"), ("G1 X2", "G1 X1")):
        a.add(x)
        b.add(y)
    assert a.digest != b.digest


def test_a_long_chain_is_fast_enough_for_a_job_of_millions_of_lines(capsys):
    lines = raster_job(rows=500, cols=400)                   # 200 000 lines
    chain, t0 = resume.Chain(), time.perf_counter()
    for line in lines:
        chain.add(line)
    rate = len(lines) / (time.perf_counter() - t0)
    with capsys.disabled():
        print("\nresume.Chain: %.0f lines/s" % rate)
    assert rate > 50000                                      # an hour of raster is sent at about 1000 lines/s


# ---- the tracker ----

def test_the_state_is_filled_from_the_bridges_reader():
    rd = reader()
    for line in HEAD + ["G0 X50Y60", "G91", "G1 X0.5S40F6000"]:
        rd.feed_line(line)
    assert resume.State.of(rd) == resume.State(True, True, 40.0, 6000.0, 1, 50.5, 60.0)
    assert resume.State.of(reader()) == resume.START


def test_the_floor_trails_the_last_line_sent_by_the_planner_allowance():
    lines = vector_job()
    tracker = send(lines[:80], allowance=8)
    moving = sorted(burns(lines[:80]))
    assert tracker.sent == 79
    assert tracker.floor == moving[-9]                       # 8 motion lines may still be unexecuted
    assert resume.Tracker().allowance == 40


def test_until_the_allowance_is_passed_no_motion_is_certain():
    lines = vector_job()
    tracker = send(lines[:10], allowance=8)                  # 6 motion lines sent
    assert tracker.floor == 3                                # the line before the first move
    assert resume.plan(tracker.record()).index == 4


def test_lines_that_do_not_move_are_not_counted_against_the_allowance():
    lines = HEAD + ["G0 X1Y1"] + ["G1 X%dS50F600" % k for k in range(2, 6)] + ["M5", "G90", "M4 S0"] * 5
    tracker = send(lines, allowance=2)
    assert tracker.sent == len(lines) - 1
    assert tracker.floor == 6                                # two motion lines behind the last, index 8


def test_the_trail_is_bounded_and_deeper_than_the_bracket():
    tracker = send(raster_job(), allowance=8)
    assert tracker.moves > 4000
    assert len(tracker.trail) == tracker.trail.maxlen == 18
    assert tracker.trail[0].index < tracker.floor
    assert len(json.dumps(resume.to_dict(tracker.record()))) < 8000


def test_the_first_line_that_burns_is_remembered_with_its_digest():
    lines = vector_job()
    tracker = send(lines)
    chain = resume.Chain()
    for line in lines[:6]:
        chain.add(line)
    assert tracker.first_burn == (5, chain.digest)


def test_a_negative_allowance_is_refused():
    with pytest.raises(ValueError):
        resume.Tracker(allowance=-1)


# ---- after a stop ----

def seams_of(lines, count, allowance=8):
    tracker = send(lines[:count], allowance)
    return tracker, list(tracker.trail)


def test_a_stop_at_a_line_end_moves_the_floor_to_that_line():
    tracker, seams = seams_of(vector_job(), 80)
    done = seams[-3]
    found = resume.settle(tracker.trail, tracker.floor, (done.u, done.v + 0.03))
    assert (found.floor, found.fraction, found.matched) == (done.index, 0.0, "end")


def test_a_stop_part_way_along_a_line_reports_the_line_the_fraction_and_the_uncertainty():
    tracker, seams = seams_of(vector_job(), 80)
    line = seams[-3]                                         # a 5 mm line
    a, b = (line.before.u, line.before.v), (line.u, line.v)
    p = (a[0] + 0.4 * (b[0] - a[0]), a[1] + 0.4 * (b[1] - a[1]))
    found = resume.settle(tracker.trail, tracker.floor, p, tol=0.05)
    assert (found.floor, found.line, found.matched) == (seams[-4].index, line.index, "part")
    assert found.uncertainty == pytest.approx(0.01)
    assert found.fraction == pytest.approx(0.39)             # known burned: measured less the uncertainty


def test_a_stop_at_the_floor_itself_leaves_the_floor():
    tracker, seams = seams_of(vector_job(), 80)
    at = next(s for s in seams if s.index == tracker.floor)
    found = resume.settle(tracker.trail, tracker.floor, (at.u, at.v))
    assert (found.floor, found.fraction, found.matched) == (tracker.floor, 0.0, "start")


def test_a_position_off_the_path_leaves_the_floor_and_says_so():
    tracker, seams = seams_of(vector_job(), 80)
    found = resume.settle(tracker.trail, tracker.floor, (seams[-1].u + 30.0, seams[-1].v + 30.0))
    assert found == resume.Settled(tracker.floor, 0.0, 0.0, None, None)
    record = tracker.record(position=(300.0, 300.0))
    assert record.matched is None and record.floor == tracker.floor


def test_a_position_before_the_floor_is_not_matched_backwards():
    tracker, seams = seams_of(vector_job(), 80)
    old = seams[0]
    assert old.index < tracker.floor
    assert resume.settle(tracker.trail, tracker.floor, (old.u, old.v)).matched is None


def test_a_spot_that_two_passes_share_is_taken_as_the_earliest():
    passes = ["G0 X10Y10", "G1 X20S100F600", "G1 Y20", "G0 X10Y10", "G1 X20", "G1 Y20", "G0 X0Y0"]
    tracker = send(HEAD + passes, allowance=8)
    found = resume.settle(tracker.trail, tracker.floor, (20.0, 20.0))    # really the end of the second pass
    assert found.floor == 6                                  # the first pass's "G1 Y20"
    plan = resume.plan(tracker.record(position=(20.0, 20.0)))
    assert plan.index == 7                                   # the second pass is burned again, nothing skipped


def test_a_closed_shape_stopped_at_its_end_is_taken_as_only_reached():
    """The last line of a closed shape ends where the travel to it ended: by position alone the two
    cannot be told apart, so the shape is burned again (the bracket), not skipped."""
    shape = ["G0 X10Y10", "G1 X20S100F600", "G1 Y20", "G1 X10", "G1 Y10"]
    record = send(HEAD + shape, allowance=8).record(position=(10.0, 10.0))
    assert record.floor == 4 and resume.plan(record).index == 5


def test_a_stop_during_a_travel_move_resumes_on_that_travel():
    lines = vector_job()
    record = stopped(lines, 80, position=(109.5, 65.5))      # on "G0 X108Y62", the line at index 74
    plan = resume.plan(record)
    assert lines[74] == "G0 X108Y62"
    assert (plan.index, plan.burning, plan.target) == (74, False, (108.0, 62.0))
    assert record.matched == "part"


def test_a_stop_in_the_first_burn_line_resumes_inside_it():
    lines = vector_job()
    record = stopped(lines, 9, position=(12.0, 20.0))        # 2 mm along "G1 X15S100F1200"
    plan = resume.plan(record)
    assert (plan.index, plan.first_burn, plan.burning) == (5, 5, True)
    assert plan.beam_on == pytest.approx((11.95, 20.0))
    assert plan.state == resume.State(False, True, 0.0, None, 0, 10.0, 20.0)
    verdicts, verifier, at_n = resend(record, lines)
    assert verdicts[:6] == [PASS_OVER] * 5 + [RESUME] and verifier.failed is None


def test_a_stop_before_any_burn_has_no_first_burn_line():
    lines = vector_job()
    record = stopped(lines, 5)                               # the head, and the first travel
    plan = resume.plan(record)
    assert record.first_burn is None and plan.first_burn is None
    assert (plan.index, plan.burning, plan.beam_on) == (4, False, None)
    assert resend(record, lines)[0][:6] == [PASS_OVER] * 4 + [RESUME, CONTINUE]
    assert resend(record, raster_job())[0][-1] == NOT_THIS_JOB


def test_a_stop_before_any_motion_resumes_at_the_next_line():
    record = stopped(vector_job(), 3)
    assert (record.floor, record.sent, resume.plan(record).index) == (2, 2, 3)


def test_a_stop_after_everything_sent_was_done_resumes_at_the_line_after_the_last():
    lines = vector_job()
    tracker = send(lines[:80])
    last = tracker.trail[-1]
    record = tracker.record(position=(last.u, last.v))
    plan = resume.plan(record)
    assert record.floor == last.index == 79
    assert (plan.index, plan.target, plan.fraction, plan.state) == (80, None, 0.0, tracker.state)
    verdicts, verifier, at_n = resend(record, lines)
    assert verdicts[:81] == [PASS_OVER] * 80 + [RESUME] and at_n == plan.state


def test_a_whole_job_sent_and_done_has_nothing_left_to_resume():
    lines = vector_job()
    record = send(lines).record(position=(0.0, 0.0))
    assert resume.plan(record).index == len(lines)
    assert set(resend(record, lines)[0]) == {PASS_OVER}


# ---- the plan ----

def test_with_no_position_the_plan_starts_at_the_line_after_the_floor():
    lines = vector_job()
    tracker = send(lines[:80])
    plan = resume.plan(tracker.record())
    after = [s for s in tracker.trail if s.index > tracker.floor]
    assert (plan.index, plan.fraction, plan.sent) == (after[0].index, 0.0, 79)
    assert plan.beam_on == (after[0].before.u, after[0].before.v)
    assert sorted(plan.checks) == sorted(set([5] + [s.index for s in after] + [79]))


def test_the_beam_comes_on_where_the_unfinished_line_is_known_burned():
    lines = vector_job()
    tracker = send(lines[:80])
    line = tracker.trail[-5]
    assert (line.before.u, line.before.v, line.u, line.v) == (108.0, 62.0, 113.0, 62.0)
    plan = resume.plan(tracker.record(position=(111.0, 62.0)))
    assert (plan.index, plan.burning) == (line.index, True)
    assert plan.fraction == pytest.approx(0.59) and plan.beam_on == pytest.approx((110.95, 62.0))
    assert plan.state == line.before and plan.target == (113.0, 62.0)


def test_an_overlap_goes_back_whole_lines_and_starts_them_from_their_beginning():
    lines = vector_job()
    tracker = send(lines[:80])
    record = tracker.record(position=(111.0, 62.0))
    seams = list(tracker.trail)
    plan = resume.plan(record, overlap=2)
    assert plan.index == seams[-7].index and plan.fraction == 0.0
    assert resume.plan(record, overlap=1000).index == seams[0].index      # no further than the trail
    assert resend(record, lines, overlap=2)[0].index(RESUME) == seams[-7].index


JOBS = [("vector", vector_job(), [9, 12, 31, 80, 150]),
        ("raster", raster_job(rows=6, cols=30), [10, 40, 68, 130, 185]),
        ("raster-long", raster_job(), [2500])]


@pytest.mark.parametrize("name,lines,counts", JOBS, ids=[j[0] for j in JOBS])
def test_whatever_the_firmware_had_executed_no_line_is_skipped_and_no_finished_line_burned_again(name, lines, counts):
    """The firmware may have executed any number of motion lines from the floor to the last sent."""
    burning, tol, allowance = burns(lines), 0.02, 8
    for count in counts:
        tracker = send(lines[:count], allowance)
        seams = list(tracker.trail)
        unsure = [k for k, s in enumerate(seams) if s.index > tracker.floor]
        for done in [unsure[0] - 1] + unsure if unsure else []:      # done: the last seam executed
            nxt = seams[done + 1].index if done + 1 < len(seams) else tracker.sent + 1
            executed = set(s.index for s in seams[:done + 1])
            # no position: nothing skipped, and at most the allowance burned twice
            plan = resume.plan(tracker.record())
            verdicts = resend(tracker.record(), lines)[0]
            again = [n for n, v in enumerate(verdicts) if v in (RESUME, CONTINUE) and burning.get(n)]
            assert plan.index <= nxt
            assert len(executed.intersection(again)) <= allowance
            assert all(n in again for n in burning if burning[n] and n >= nxt)
            if done < 0:
                continue                                             # nothing in the trail executed: no position on it
            # stopped at the end of line `done`: that line and all before it are left alone
            record = tracker.record(position=(seams[done].u, seams[done].v), tol=tol)
            verdicts, verifier, at_n = resend(record, lines)
            again = [n for n, v in enumerate(verdicts) if v in (RESUME, CONTINUE) and burning.get(n)]
            assert verifier.failed is None and verifier.plan.index == nxt and verifier.plan.fraction == 0.0
            assert not executed.intersection(again)
            assert all(n in again for n in burning if burning[n] and n >= nxt)
            assert nxt >= len(lines) or at_n == verifier.plan.state  # the reader arrives in the recorded state
            # stopped 60 % along the next line: resume inside it, beam on at or before the stop
            if done + 1 < len(seams):
                line = seams[done + 1]
                a, b = (line.before.u, line.before.v), (line.u, line.v)
                p = (a[0] + 0.6 * (b[0] - a[0]), a[1] + 0.6 * (b[1] - a[1]))
                plan = resume.plan(tracker.record(position=p, tol=tol))
                assert plan.index == line.index
                assert 0.6 - 2.01 * tol / resume._dist(a, b) <= plan.fraction <= 0.6


# ---- the same job? ----

def edited(lines, index, text="G1 X33.3"):
    out = list(lines)
    out[index] = text
    return out


def vector_stop():
    lines = vector_job()
    record = stopped(lines, 80)
    return lines, record, resume.plan(record)


def test_the_same_job_is_passed_over_resumed_and_continued():
    lines, record, plan = vector_stop()
    verdicts, verifier, at_n = resend(record, lines)
    n = plan.index
    assert verdicts == [PASS_OVER] * n + [RESUME] + [CONTINUE] * (len(lines) - n - 1)
    assert verifier.passed == len(plan.checks) and at_n == plan.state


def test_blank_lines_in_the_job_sent_again_shift_nothing():
    lines, record, plan = vector_stop()
    spaced = [x for line in lines for x in (line, "")]
    verdicts = resend(record, spaced)[0]
    assert verdicts.index(RESUME) == 2 * plan.index
    assert verdicts[2 * plan.index - 1] == PASS_OVER and verdicts[2 * plan.index + 1] == CONTINUE


def test_a_job_edited_before_its_first_burn_cannot_be_told_from_another_job():
    lines, record, plan = vector_stop()
    verdicts, verifier, _ = resend(record, edited(lines, 1, "G00 G17 G40 G21"))
    assert verdicts == [PASS_OVER] * 5 + [NOT_THIS_JOB]      # refused at the first burn line, nothing moved
    assert "not the job" in verifier.why


def test_a_job_edited_before_the_resume_line_is_refused():
    lines, record, plan = vector_stop()
    verdicts, verifier, _ = resend(record, edited(lines, 30))
    assert verdicts == [PASS_OVER] * plan.index + [EDITED]   # only passed over until then: nothing moved
    assert str(plan.index) in verifier.why


def test_a_job_edited_at_the_resume_line_is_refused():
    lines, record, plan = vector_stop()
    assert resend(record, edited(lines, plan.index))[0] == [PASS_OVER] * plan.index + [EDITED]


def test_a_job_edited_between_the_resume_line_and_the_last_line_sent_is_refused_at_that_line():
    lines, record, plan = vector_stop()
    at = plan.index + 3
    assert at < record.sent and at in plan.checks
    verdicts = resend(record, edited(lines, at))[0]
    assert verdicts == [PASS_OVER] * plan.index + [RESUME, CONTINUE, CONTINUE, EDITED]


def test_an_edited_line_that_does_not_move_is_caught_at_the_next_line_that_does():
    lines = HEAD + ["G0 X1Y1"] + ["G1 X%dS50F600" % k for k in range(2, 8)] + ["M5", "M4 S0", "G1 X9S50", "G1 X10"]
    record = stopped(lines, len(lines) - 1, allowance=3)
    plan = resume.plan(record)
    assert plan.index < 11 < 13 and 11 not in plan.checks
    verdicts = resend(record, edited(lines, 11, "M4 S5"))[0]
    assert verdicts[-1] == EDITED and len(verdicts) == 14    # at "G1 X9S50", before it moves


def test_an_edit_after_the_last_line_sent_is_not_detected():
    lines, record, plan = vector_stop()
    verdicts, verifier, _ = resend(record, edited(lines, record.sent + 1))
    assert verifier.failed is None and set(verdicts[plan.index + 1:]) == {CONTINUE}


def test_a_different_job_is_not_this_job():
    lines, record, plan = vector_stop()
    verdicts, verifier, _ = resend(record, raster_job())
    assert verdicts[-1] == NOT_THIS_JOB and RESUME not in verdicts and CONTINUE not in verdicts
    assert verifier.plan.first_burn == 5


def test_a_refusal_stays_for_every_later_line():
    lines, record, plan = vector_stop()
    verifier = resume.Verifier(record)
    assert [verifier.feed(line) for line in edited(lines, 30)][plan.index:] == [EDITED] * (len(lines) - plan.index)


# ---- the record ----

FINGERPRINT = dict(mode="flat", module="10W", offset_x=5.6, offset_y=5.7, backlash_x=0.0, focus_z=37.7, homed=True)


def full_record():
    tracker = send(raster_job()[:2500])
    at = tracker.trail[-3]
    return tracker.record(reason="disarmed", position=(at.u, at.v), fingerprint=FINGERPRINT,
                          started=1000.5, stopped=1234.25)


def test_a_record_survives_json_unchanged():
    record = full_record()
    assert record.matched is not None and record.reason == "disarmed"
    again = resume.from_dict(json.loads(json.dumps(resume.to_dict(record))))
    assert again == record
    assert resume.plan(again) == resume.plan(record)
    assert resume.to_dict(record)["version"] == resume.FORMAT


def test_a_record_is_saved_and_loaded(tmp_path):
    path = str(tmp_path / "resume.json")
    record = full_record()
    resume.save(path, record)
    assert resume.load(path) == record
    assert os.listdir(str(tmp_path)) == ["resume.json"]


def test_a_missing_or_corrupt_file_loads_as_no_record(tmp_path):
    path = tmp_path / "resume.json"
    assert resume.load(str(path)) is None
    text = json.dumps(resume.to_dict(full_record()))
    for bad in ["", text[:len(text) // 2], "[1, 2]", "null", "\xff\xfe", '{"version": 1}']:
        path.write_text(bad, encoding="latin-1")
        assert resume.load(str(path)) is None


def test_another_format_version_loads_as_no_record(tmp_path):
    path = tmp_path / "resume.json"
    data = resume.to_dict(full_record())
    for version in (0, 2, "1", None):
        path.write_text(json.dumps(dict(data, version=version)))
        assert resume.load(str(path)) is None
    with pytest.raises(ValueError):
        resume.from_dict(dict(data, version=2))


@pytest.mark.parametrize("change", [dict(floor=99999), dict(floor=-2), dict(fraction=1.0), dict(sent_digest="abc"),
                                    dict(sent="12"), dict(seams=[[1, 2]]), dict(state=[1, 2]),
                                    dict(first_burn=[5]), dict(position=[1.0])])
def test_a_record_that_does_not_hold_together_is_no_record(tmp_path, change):
    path = tmp_path / "resume.json"
    path.write_text(json.dumps(dict(resume.to_dict(full_record()), **change)))
    assert resume.load(str(path)) is None


def test_a_save_that_fails_leaves_the_old_record_and_no_partial_file(tmp_path, monkeypatch):
    path = str(tmp_path / "resume.json")
    record = full_record()
    resume.save(path, record)
    with pytest.raises(TypeError):
        resume.save(path, record._replace(fingerprint=dict(mode=set())))     # cannot be written as JSON
    monkeypatch.setattr(resume.os, "replace", lambda a, b: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        resume.save(path, record._replace(reason="later"))
    assert os.listdir(str(tmp_path)) == ["resume.json"]
    assert resume.load(path) == record


def test_fingerprint_differences_are_listed_in_words():
    assert resume.fingerprint_differences(FINGERPRINT, dict(FINGERPRINT)) == []
    now = dict(FINGERPRINT, mode="rotary", focus_z=40.0, extra=1)
    del now["homed"]
    assert resume.fingerprint_differences(FINGERPRINT, now) == [
        "extra was not recorded and is now 1", "focus_z was 37.7 and is now 40.0",
        "homed was True and is not known now", "mode was 'flat' and is now 'rotary'"]
    assert resume.fingerprint_differences(None, {}) == []
