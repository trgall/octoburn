"""The Setup page in the tab: every place a step sends the owner exists, and the page only navigates.

Fork issue #24. The steps come from the server (setup_guide.py); the page draws them, and its "Go there"
switches the sub-tab and shows a card, or opens the settings at a field.
"""
import os
import re

from lhp_pkg import setup_guide as g
from test_setup_guide import ALL_TICKS, TODAY, done_facts

ROOT = os.path.join(os.path.dirname(__file__), os.pardir, "octoprint_laserheightprobe")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as handle:
        return handle.read()


TAB, SETTINGS, JS = (_read("templates", "laserheightprobe_tab.jinja2"),
                     _read("templates", "laserheightprobe_settings.jinja2"), _read("static", "js", "laserheightprobe.js"))
GUIDE_JS = JS[JS.index("// -- the Setup page (setup_guide.py on the server)"):JS.index("function uiClock(")]
PANE = TAB[TAB.index("SETUP (the guided setup) -->"):TAB.index("BURN -->")]

FACT_SETS = ({}, done_facts(), done_facts(ticks=dict(ALL_TICKS, printing=TODAY)), done_facts(has_camera=False),
             done_facts(camera_libs=False, touchscreen=False, flat_bed_z=None, focus_offset=None, markers=dict(ok=False)),
             done_facts(flat_bed_z=None, probe=True, touchscreen=False))


def all_steps():
    for facts in FACT_SETS:
        for step in g.steps(facts):
            yield step


def test_every_place_a_step_sends_the_owner_exists_in_the_page_or_the_settings():
    tabs = set(re.findall(r"^\s+(\w+): \{label: \"", JS[JS.index("var UI_TABS = {"):JS.index("self.uiTabs =")], re.M))
    seen = set()
    for step in all_steps():
        go = step["go"]
        if go is None:
            continue
        if "tab" in go:
            assert go["tab"] in tabs, (step["id"], go)
            assert len(re.findall(r'\bid="%s"' % re.escape(go["card"]), TAB)) == 1, (step["id"], go)
            seen.add(go["card"])
        elif "settings" in go:
            assert len(re.findall(r'\bid="%s"' % re.escape(go["settings"]), SETTINGS)) == 1, (step["id"], go)
            assert go["where"].startswith("Settings > OctoBurn > ")
            label = go["where"][len("Settings > OctoBurn > "):]
            assert label in re.sub(r"<[^>]+>", "", SETTINGS), (step["id"], label)       # named as the page names it
            seen.add(go["settings"])
        else:
            assert go["octoprint"] == "control" and "$(\"#tabs a[href='#control']\").tab(\"show\")" in GUIDE_JS
    assert {"lhp-go-ready", "lhp-go-calib", "lhp-go-markers", "lhp-set-flat_bed_z", "lhp-set-module_gap"} <= seen


def test_the_page_knows_every_state_and_tick_the_server_sends_and_no_step_of_its_own():
    states = re.search(r"var GUIDE_STATES = \{(.*?)\n        \};", GUIDE_JS, re.S).group(1)
    assert set(re.findall(r"^\s+(\w+): \{word: \"", states, re.M)) == set(g.STATES)
    for word in ("Done", "To do", "Needs attention", "Optional", "Does not apply"):         # a word, not colour alone
        assert '"%s"' % word in states, word
    for tick in re.findall(r'guideSendTick\("(\w+)"', GUIDE_JS):
        assert tick in g.TICKS, tick
    named = set(re.findall(r'"(\w+)"', GUIDE_JS)) & (set(g.STEP_IDS) - {"printing"})
    assert named == set(), named                                # the steps come from the server only


def test_the_ready_lines_a_step_answers_are_lines_the_ready_list_has():
    init = _read("__init__.py")
    ready = init[init.index("    def _ready_checks(self):"):init.index("    def _fresh_frame(self):")]
    keys = set(re.findall(r'add\("(\w+)"', ready))
    named = set()
    for step in all_steps():
        assert set(step["ready"]) <= keys, (step["id"], step["ready"])
        named.update(step["ready"])
    assert {"head", "bridge", "lightburn", "mode"} <= named
    card = TAB[TAB.index('id="lhp-go-ready"'):TAB.index('id="lhp-go-lightburn"')]
    assert "visible: $parent.guideReadyStep(key)" in card and "$parent.guideOpenStep($parent.guideReadyStep(key))" in card


def test_the_setup_page_only_navigates_and_saves_its_ticks():
    commands = re.findall(r'command\("(\w+)"', GUIDE_JS)
    assert commands == ["setup_tick"]                           # no mode, no arming, no motion
    for word in ("G28", "bridge_mode", "bridge_laser", "printer.commands", "notify(", "new PNotify"):
        assert word not in GUIDE_JS, word
    assert "refreshStatus" in GUIDE_JS and "uiSelect(" in GUIDE_JS
    assert "never moves the machine, sets a mode or arms the laser" in re.sub(r"\s+", " ", PANE)


def test_the_setup_tab_comes_first_while_a_first_burn_needs_a_step_and_last_after():
    tabs = JS[JS.index("self.uiTabs = ko.pureComputed"):JS.index("self.uiActive = ko.pureComputed")]
    assert 'if (self.guideLeft() > 0) ids.unshift("guide"); else ids.push("guide");' in tabs
    assert 'guide: {label: "Setup"' in JS
    assert "self.guideLeft(data.setup_left === undefined ? null : data.setup_left);" in JS[JS.index("function applyState"):]
    assert "put(self.guideInfo, data.setup || null);" in JS


def test_each_step_shows_an_icon_a_state_word_why_what_is_known_a_go_there_and_its_tick():
    steps = PANE[PANE.index("<!-- ko foreach: guideLevels -->"):]
    for binding in ("css: icon", "text: word", "text: why", "text: detail", "text: needsText", "click: $root.guideGo",
                    "'aria-label': 'Go there: ' + where", "text: tickLabel", "text: tickDate", "text: progress"):
        assert binding in steps, binding
    tick = re.search(r'<label class="checkbox[^"]*lhp-guide-tick" data-bind="visible: tickId">\s*<input type="checkbox"'
                     r' data-bind="([^"]*)">', steps)
    assert tick and "click: $root.guideTick" in tick.group(1) and "enable: $root.canProbe()" in tick.group(1)
    assert "text: guideNextText" in PANE and "click: guideGoNext" in PANE


def test_one_quiet_line_under_the_status_strip_leads_to_the_setup_page():
    line = re.search(r'<p class="lhp-guide-line" data-bind="visible: guideLineText">(.*?)</p>', TAB, re.S)
    assert line and 'data-bind="click: guideOpen, text: guideLineText"' in line.group(1)
    assert TAB.index('class="lhp-guide-line"') < TAB.index("<!-- the safety bar")
    text = GUIDE_JS[GUIDE_JS.index("self.guideLineText"):GUIDE_JS.index("self.guideOpen =")]
    assert '"Setup: " + n + " step" + (n === 1 ? "" : "s") + " left for a first burn"' in text


def test_go_there_shows_the_card_without_motion_for_someone_who_asked_for_less():
    show = GUIDE_JS[GUIDE_JS.index("function guideShowCard"):GUIDE_JS.index("function guideOpenSettings")]
    assert 'el.tagName === "DETAILS"' in show and "smooth" not in show and "lhp-go-here" in show
    css = _read("static", "css", "laserheightprobe.css")
    rule = re.search(r"\.lhp-go-here \{([^}]*)\}", css).group(1)
    assert "outline" in rule and "animation" not in rule and "transition" not in rule
