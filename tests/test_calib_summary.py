# coding=utf-8
"""A candidate camera calibration in plain words (calib_solve.summary).

2026-12-07: the tab showed the whole solve report as one grey paragraph in the card's title, and
nothing said the numbers were of a calibration that was not in use. The summary is a few rows,
each with a verdict that comes from a limit the solver already had.
"""
from lhp_pkg import calib_solve as cs


def board(**change):
    report = dict(mode="ruler", fit_rms_px=0.48, holdout_rms_mm=0.18, holdout_max_mm=0.5,
                  size_x_mm=259.84, size_y_mm=341.28, scale_x=0.99939, scale_y=1.00375,
                  tilt_x_per_100=-0.24, tilt_y_per_100=0.27, flatness=None, sheets=None, warnings=[],
                  apparent_thickness=None, thickness_stated=None, thickness_difference=None, thickness_refused=False,
                  heights=[dict(z=80.0, holdout_rms_mm=0.05), dict(z=205.0, holdout_rms_mm=None),
                           dict(z=330.0, holdout_rms_mm=0.21)])
    report.update(change)
    return report


CROSS = dict(rms_mm=0.125, max_mm=0.19, loo_max_mm=0.23, photos=16)


def row(summary, label):
    return [r for r in summary["rows"] if r["label"] == label][0]


def test_a_solved_lens_without_crosses_says_what_is_next():
    s = cs.summary(board(), None, [80.0, 330.0])
    assert s["tone"] == "todo" and s["verdict"] == "The lens is solved. Next: the markers or crosses (step 3)."
    fit = row(s, "Camera fit")
    assert fit["status"] == "Good" and fit["tone"] == "good"
    assert fit["value"] == ("held-back photos within 0.18 mm (0.05 mm with the head at Z80, 0.21 mm at Z330); "
                            "good is 0.3 mm or less")
    tie = row(s, "Camera to laser")
    assert tie["status"] == "To do" and "not lined up yet" in tie["value"]


def test_a_good_calibration_says_what_it_is_good_for_and_that_it_is_not_in_use_yet():
    s = cs.summary(board(), CROSS, [80.0, 330.0])
    assert s["tone"] == "good"
    assert s["verdict"] == ("Good enough for close-ups and marker photos with the head from Z80 to Z330. "
                            "Press Use this calibration to start using it.")
    assert row(s, "Camera to laser")["value"] == ("the burned crosses are within 0.12 mm of where the camera expects "
                                                 "them (0.23 mm at worst with each cross left out in turn); good is "
                                                 "0.3 mm or less")
    assert [r["label"] for r in s["rows"]] == ["Camera fit", "Your print", "Bed slope", "Camera to laser"]


def test_the_print_is_given_as_measured_against_its_nominal_size():
    s = cs.summary(board(), CROSS)
    assert row(s, "Your print")["value"] == "measured 259.8 x 341.3 mm (nominal 260 x 340): allowed for"
    assert row(s, "Bed slope")["value"] == "-0.24 mm per 100 mm along X, +0.27 along Y: allowed for"
    two = board(sheets=[dict(name="A", size_x_mm=260.24, size_y_mm=199.99, scale_x=1.00092, scale_y=0.99995),
                        dict(name="B", size_x_mm=260.21, size_y_mm=119.84, scale_x=1.00081, scale_y=0.99867)])
    assert row(cs.summary(two, CROSS), "Your print")["value"] == (
        "measured sheet A 260.2 x 200.0 mm (nominal 260 x 200), sheet B 260.2 x 119.8 mm (nominal 260 x 120): "
        "allowed for")
    plain = cs.summary(board(mode="classic", tilt_x_per_100=None, tilt_y_per_100=None), CROSS)
    assert row(plain, "Your print")["tone"] == "check" and "not measured" in row(plain, "Your print")["value"]
    assert "Bed slope" not in [r["label"] for r in plain["rows"]]


def test_every_row_of_the_result_has_its_verdict_word():
    # 2026-12-07: "Your print", "Bed slope" and "Board flatness" said "allowed for" with an empty verdict cell beside
    # the others' Good / Check / Redo
    words = {"good": "Good", "check": "Check", "redo": "Redo", "todo": "To do"}
    cases = [cs.summary(board(), None, [80.0, 330.0]), cs.summary(board(), CROSS),
             cs.summary(board(flatness=dict(rms_mm=0.05, peak_to_peak_mm=0.2)), CROSS),
             cs.summary(board(flatness=dict(rms_mm=cs.FLAT_WARN + 0.1, peak_to_peak_mm=1.4)), CROSS),
             cs.summary(board(tilt_x_per_100=cs.TILT_WARN * 100 + 0.01), CROSS),
             cs.summary(board(mode="classic", tilt_x_per_100=None, tilt_y_per_100=None), CROSS),
             cs.summary(board(holdout_rms_mm=None, heights=[]), dict(CROSS, rms_mm=1.2)),
             cs.summary(board(apparent_thickness=0.9, thickness_stated=0.1, thickness_difference=0.8), CROSS)]
    for s in cases:
        for r in s["rows"]:
            assert r["tone"] in words and r["status"] == words[r["tone"]], r
    s = cs.summary(board(flatness=dict(rms_mm=0.05, peak_to_peak_mm=0.2)), CROSS)
    assert [(r["label"], r["status"]) for r in s["rows"]] == [
        ("Camera fit", "Good"), ("Your print", "Good"), ("Bed slope", "Good"), ("Board flatness", "Good"),
        ("Camera to laser", "Good")]
    wavy = cs.summary(board(flatness=dict(rms_mm=cs.FLAT_WARN + 0.1, peak_to_peak_mm=1.4)), CROSS)
    assert row(wavy, "Board flatness")["value"].endswith("allowed for, but that is a lot: is the board taped down flat?")


def test_the_verdicts_are_the_solvers_own_limits():
    assert cs.GOOD_MM == 0.3
    poor = cs.summary(board(holdout_rms_mm=0.31), CROSS, [80.0, 330.0])
    assert poor["tone"] == "redo" and row(poor, "Camera fit")["status"] == "Redo"
    assert poor["verdict"].startswith("The camera fit is 0.31 mm and good is 0.3 mm or less")
    off = cs.summary(board(), dict(CROSS, rms_mm=1.2), [80.0, 330.0])
    assert off["tone"] == "redo" and row(off, "Camera to laser")["status"] == "Redo"
    assert off["verdict"].startswith("The crosses are 1.20 mm from where the camera expects them")
    steep = cs.summary(board(tilt_x_per_100=cs.TILT_WARN * 100 + 0.01), CROSS)
    assert row(steep, "Bed slope")["tone"] == "check" and steep["tone"] == "good"
    wavy = cs.summary(board(flatness=dict(rms_mm=cs.FLAT_WARN + 0.1, peak_to_peak_mm=1.4)), CROSS)
    assert row(wavy, "Board flatness")["status"] == "Check"
    assert row(wavy, "Board flatness")["value"].startswith("its corners are 0.30 mm from flat on average, 1.4 mm")
    unchecked = cs.summary(board(holdout_rms_mm=None, heights=[]), CROSS)
    assert unchecked["tone"] == "check" and "Good enough" not in unchecked["verdict"]


def test_a_thickness_that_does_not_match_is_said_first():
    near = cs.summary(board(apparent_thickness=0.4, thickness_stated=0.1, thickness_difference=0.3), CROSS)
    assert row(near, "Board thickness")["status"] == "Good"
    assert row(near, "Board thickness")["value"] == "looks 0.4 mm to the camera; you entered 0.1 mm"
    some = cs.summary(board(apparent_thickness=0.9, thickness_stated=0.1, thickness_difference=0.8), CROSS)
    assert row(some, "Board thickness")["status"] == "Check" and some["tone"] == "good"
    card = cs.summary(board(apparent_thickness=3.0, thickness_stated=0.1, thickness_difference=2.9,
                            thickness_refused=True), CROSS, [80.0, 330.0])
    assert card["tone"] == "redo" and card["verdict"].startswith("Not usable as it is: the board's thickness")
    assert row(card, "Board thickness")["status"] == "Redo"


def test_the_solves_own_warnings_come_along_as_sentences():
    s = cs.summary(board(warnings=["the board is printed 0.39 % long along its y (taken into account)",
                                   "the bed slopes: is the board lying flat?"]), None)
    assert s["notes"] == ["The board is printed 0.39 % long along its y (taken into account).",
                          "The bed slopes: is the board lying flat?"]
    assert cs.summary(None, None)["rows"][0]["label"] == "Camera fit"       # an empty report does not break the page
