# coding=utf-8
"""Static guards on the camera calibration and sheet marker cards (the page has no test harness
of its own: test_js.py and test_templates.py say why the guards are what they are).
"""
import re

from test_js import _function, _source
from test_templates import _tags, _template


def _card(marker):
    """The tab's markup from marker (a class or a heading) to the end of that card."""
    tab = _template("laserheightprobe_tab.jinja2")
    return tab[tab.index(marker):]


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


# -- the result, readable (2026-12-07) -----------------------------------------------------------
# The whole solve report was bound into the card's title: ten lines of small grey text about a
# calibration that was not in use, with nothing saying so.
def test_the_cards_title_says_what_is_in_use_and_the_long_report_is_under_details():
    card = _card("laserheightprobe-calib")
    title = re.search(r"<summary>.*?</summary>", card, re.S).group(0)
    assert "closeupCalibState" in title and "closeupCalibText" not in title
    details = re.search(r'<details class="lhp-small">.*?</details>', card, re.S).group(0)
    assert "closeupCalibText" in details and card.count("closeupCalibText") == 1
    assert "New calibration, not in use yet." in card and "closeupCalibSummary().verdict" in card
    assert "foreach: closeupCalibSummary().rows" in card and "closeupCalibDiscard" in card


def test_the_title_line_names_the_calibration_in_use_and_a_waiting_one():
    source = _source()
    state = _function(source, "closeupCalibState")
    assert "In use since" in state and "Not calibrated yet" in state and "not in use yet" in state
    assert "summary" in _function(source, "closeupCalibSummary")       # the words come from the server
    assert "window.confirm" in _function(source, "closeupCalibDiscard")


# -- Use this calibration (2026-12-07) -----------------------------------------------------------
# One click replaced the calibration in use: no question, and no way back.
def test_use_this_calibration_asks_first_and_says_what_it_replaces():
    accept = _function(_source(), "closeupCalibAccept")
    assert accept.index("window.confirm(text)") < accept.index('command("closeup_calib_accept"')
    assert "It replaces the one in use since" in accept and "Go back to the previous calibration" in accept
    assert "c.crosses_older" in accept and "old offset" in accept      # lined up with the laser as it was before


def test_the_tab_offers_to_change_the_stand_off_and_never_changes_it_by_itself():
    source = _source()
    assert 'command("closeup_standoff", {value: to})' in _function(source, "closeupStandoffFix")
    assert source.count('command("closeup_standoff"') == 1       # only the button's own function
    tab = _template("laserheightprobe_tab.jinja2")
    assert tab.count("click: closeupStandoffFix") == 2             # on the Camera pane and on the calibration card
    assert "closeupStandoffHint" in tab and "closeupStandoffWarning" in _card("laserheightprobe-calib")
    assert "Z45 is the lowest calibrated" not in _template("laserheightprobe_settings.jinja2")


def test_going_back_to_the_previous_calibration_is_a_button_that_asks_first():
    restore = _function(_source(), "closeupCalibRestore")
    assert restore.index("window.confirm") < restore.index('command("closeup_calib_restore"')
    buttons = dict((text, bind) for bind, text in _tags(_card("laserheightprobe-calib")))
    assert "click: closeupCalibRestore" in buttons["Go back to the previous calibration"]
    assert "closeupCalibInfo().previous" in buttons["Go back to the previous calibration"]


# -- options and files that had no control (2026-12-07) -------------------------------------------
# The corners' heights and the ruler fit could only be asked for through the API; the board links
# were PNG pages ("or their two PDFs", which did not exist), and there was no file of the crosses.
def test_every_way_of_solving_has_a_box_and_all_of_them_are_sent_the_same_way():
    source = _source()
    assert ("var calibOptions = {refine: self.closeupCalibRefine, heights: self.closeupCalibHeights, "
            "ruler: self.closeupCalibRuler};") in source
    card = _card("laserheightprobe-calib")
    for box, words in (("closeupCalibRefine", "uneven or stretched"), ("closeupCalibHeights", "does not lie flat"),
                       ("closeupCalibRuler", "the head's own moves")):
        label = re.search(r'<label class="checkbox"><input type="checkbox" data-bind="checked: %s,[^>]*>(.*?)</label>'
                          % box, card, re.S)
        assert label and words in label.group(1), box


def test_the_boards_and_the_crosses_are_files_to_download():
    card = _card("laserheightprobe-calib")
    links = re.findall(r'href="plugin/laserheightprobe/([^"]+)"', card)
    assert links == ["closeup_board.pdf", "closeup_board.pdf?paper=letter", "closeup_board.pdf?board=large",
                     "closeup_board.pdf?board=large&amp;paper=a3", "closeup_board.pdf?board=split&amp;sheet=a",
                     "closeup_board.pdf?board=split&amp;sheet=b", "closeup_crosses.svg"]
    assert "or their two PDFs" not in card and "600 dpi" not in card
    assert "OctoBurn never burns them for you" in card               # the crosses are burned from LightBurn
