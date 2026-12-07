# coding=utf-8
"""Static guards on the camera calibration and sheet marker cards (the page has no test harness
of its own: test_js.py and test_templates.py say why the guards are what they are).
"""
from test_js import _function, _source


# -- the form after a reload (2026-12-07) --------------------------------------------------------
# Solve the lens sent the page's own board, thickness and box every time. After a reload those
# were A4, 0.1 mm and unticked, whatever the photos had been taken with.
def test_solve_the_lens_sends_only_what_the_user_changed():
    solve = _function(_source(), "closeupCalibSolve")
    assert 'command("closeup_calib_solve", ask)' in solve
    assert "paper !== p.paper_h" in solve and "!!box() !== !!defaults[name]" in solve


def test_the_calibration_form_is_filled_from_the_newest_photos_once_per_set_of_photos():
    source = _source()
    seed = _function(source, "calibSeed")
    assert "p.session === calibSeeded" in seed                 # never again over what the user typed since
    assert "self.closeupCalibBoard(p.board)" in seed and "self.closeupCalibPaper(" in seed
    assert "calibSeed(" in _function(source, "refresh")
    assert "calibSeed" not in _function(source, "applyState")  # the poll touches no field the user types in
    assert "closeupCalibBoard.subscribe" not in source         # picking a board no longer ticks boxes for other photos
