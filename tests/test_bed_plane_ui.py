# coding=utf-8
"""The Bed slope card on the Calibrate tab, the line beside the mode on the Burn tab, and the documents.

The card measures the bed's slope with the red dot (no laser), shows the result as a candidate,
and holds the box that makes Flat mode follow the stored slope. The server decides everything
that matters (what may be switched, what a measurement may store); the page shows the status'
bed_plane and sends what was typed. Its code is run in node, with the server's answers stubbed.
"""
import json
import os
import re

from test_js import _function, _run_in_node, _source
from test_templates import _tags, _template
from test_wording import pane

ROOT = os.path.join(os.path.dirname(__file__), os.pardir)
STORED = dict(x=-0.25, y=0.25, text="-0.25 / +0.25 mm per 100 mm", anchor=[160.0, 170.0], anchor_source="the middle of the readings",
              across=1.68, n=9, n_read=9, rms=0.04, worst=0.09, span=[200.0, 240.0], source="red dot", time=1796700000.0,
              platform=0.0, readings=[], left_out=[], failed=[], stale=None)
LIMITS = dict(slope=0.5, rms=0.3, reject=0.5, readings=6, span=100.0, grid=[2, 5], grid_default=3, z=100.0, gap_margin=0.5,
              drop=1.3)


def card():
    tab = _template("laserheightprobe_tab.jinja2")
    start = tab.index('<details class="lhp-card lhp-details laserheightprobe-slope"')
    return tab[start:tab.index("</details>", start)]


def words(markup):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", markup))


def block():
    source = _source()
    return source[source.index("// -- the bed slope (Calibrate tab)"):source.index("// -- the focus ladder (Calibrate tab)")]


def _doc(*parts):
    with open(os.path.join(ROOT, *parts)) as handle:
        return re.sub(r"\s+", " ", handle.read())


# -- the card ----------------------------------------------------------------------------------------

def test_the_bed_slope_card_is_on_the_calibrate_tab_next_to_the_focus_ladder():
    calibrate = pane("CALIBRATE", "PRINTING: the bed mesh")
    assert calibrate.index("laserheightprobe-ladder") < calibrate.index("laserheightprobe-slope") < calibrate.index("laserheightprobe-calib")
    assert '<summary><i class="fas fa-ruler-combined"></i> Bed slope <span class="muted" data-bind="text: slopeState">' in card()


def test_the_card_says_what_to_lay_on_the_bed_and_that_no_laser_is_used():
    said = words(card())
    steps = [words(step) for step in re.findall(r"<li>(.*?)</li>", card(), re.S)]
    assert len(steps) == 5
    assert steps[0].startswith("Lay a flat sheet of even thickness on the bed: card, plywood, a board. It must be matt.")
    assert "the bare slatted platform is a poor target" in steps[0] and "Take everything else off the bed." in steps[0]
    assert "in LightBurn's coordinates" in steps[1] and "At least 100 mm each way" in steps[1]
    assert "Shut the door." in steps[2] and "A flat sheet covers the area and nothing else is on the bed" in steps[2]
    assert "Nothing follows a slope until you press Use this slope." in steps[3]
    assert "Burn the focus ladder (the card above) at three places far apart" in steps[4]
    assert "now the same line should be the thinnest at all three" in steps[4]
    assert "Measure the slope (10W only: it uses the red dot. No laser.)" in said
    assert ("Only the slope comes from the measurement. The focus height stays the one you have set, and it is taken as right "
            "at one place on the bed.") in said
    assert "Give the place where you set or proved the focus" in said and "Near the middle of the bed is best." in said
    # plain words: the owner is never told of a "plane", and no dash stands in for punctuation
    assert "plane" not in said.lower() and " - " not in said and "—" not in card() and "–" not in card()


def test_the_cards_buttons_and_boxes_are_each_bound_once_and_wait_for_a_running_job():
    buttons = dict((text, bind) for bind, text in _tags(card()))
    assert set(buttons) == {"Measure the bed slope", "Use this slope", "Discard", "Set this place"}
    assert buttons["Set this place"] == "click: slopeSetPlace, enable: canProbe() && !running()"
    # the place the focus is right at: one line that says it, and two fields that change it
    assert '<p class="lhp-small" data-bind="text: slopePlaceText"></p>' in card()
    assert 'data-bind="value: slopeAtX"' in card() and 'data-bind="value: slopeAtY"' in card()
    assert buttons["Measure the bed slope"] == "click: slopeMeasure, enable: canProbe() && printerReady() && !running() && !dotBusy()"
    assert buttons["Use this slope"] == "click: slopeUse, enable: canProbe() && !running()"
    assert buttons["Discard"] == "click: slopeDiscard, enable: canProbe() && !running()"
    # the box shows what the server says, never the click itself
    assert ('<input type="checkbox" data-bind="checked: slopeFollow(), click: slopeSetFollow, enable: canProbe() && !running()">'
            in card())
    assert "Follow the bed slope in Flat mode" in words(card())
    assert ('<p class="lhp-msg" role="status" aria-live="polite" data-bind="text: slopeMessage, visible: slopeMessage"></p>'
            in card())


def test_the_burn_tab_says_beside_the_mode_when_the_slope_is_followed():
    burn = pane("BURN", "CAMERA")
    line = '<p class="lhp-small" role="status" aria-live="polite" data-bind="visible: uiSlope, text: uiSlopeText"></p>'
    assert burn.count(line) == 1 and burn.index("text: bridgeDescribeText") < burn.index(line)
    chips = _function(_source(), "uiChips")
    assert 'surface.value = "Follows the bed slope";' in chips and "if (!m.loaded && self.uiSlope())" in chips


def test_the_page_sends_only_the_bed_slopes_own_commands_and_never_a_laser_one():
    code = block()
    assert sorted(set(re.findall(r'command\("(\w+)"', code))) == ["bed_plane_anchor", "bed_plane_discard", "bed_plane_follow",
                                                                  "bed_plane_measure", "bed_plane_use"]
    place = _function(_source(), "slopeSetPlace")
    assert place.index("window.confirm(") < place.index('command("bed_plane_anchor", {x: x, y: y, confirm: true})')
    for never in ("bridge_laser", "bridge_mode", "OctoPrint.", "sendGcode", "PNotify"):
        assert never not in code, never
    follow, use = _function(_source(), "slopeSetFollow"), _function(_source(), "slopeUse")
    assert follow.index("window.confirm(") < follow.index('command("bed_plane_follow"')
    assert use.index("window.confirm(") < use.index('command("bed_plane_use", {confirm: true})')


# -- the card's code, run ----------------------------------------------------------------------------

HARNESS = """
    var commands = [], confirms = [], yes = true, refuse = null, result = %(result)s;
    var ko = {observable: function (v) { return function (x) { if (arguments.length) v = x; return v; }; },
              pureComputed: function (f) { return f; }};
    function put(target, value) { target(value); }
    function number(value) { %(number)s }
    function mm(value) { %(mm)s }
    function signedMm(value) { %(signed)s }
    function errorText(response) { return response.responseJSON.error; }
    function fail(target) { return function (response) { target(errorText(response)); }; }
    function answer(name) {
        var chain = {done: function (f) { if (!refuse) f(result[name] || {}); return chain; },
                     fail: function (f) { if (refuse) f({responseJSON: {error: refuse}}); return chain; },
                     always: function (f) { f(); return chain; }};
        return chain;
    }
    function command(name, data) { commands.push([name, data]); return answer(name); }
    var $ = {extend: function (a, b) { Object.keys(b).forEach(function (k) { a[k] = b[k]; }); return a; }};
    var window = {confirm: function (text) { confirms.push(text); return yes; }};
    var busy = [];
    var self = {refresh: function () {}, running: function () { return false; }, bridge: ko.observable(%(bridge)s),
                dotBusy: function (v) { busy.push(v); }};
    %(block)s
    self.slopeInfo(%(info)s);
    %(script)s
"""


def run(script, info=None, result=None, bridge=None):
    source = _source()
    out = _run_in_node(HARNESS % dict(number=_function(source, "number"), mm=_function(source, "mm"),
                                      signed=_function(source, "signedMm"), block=block(),
                                      info=json.dumps(info if info is not None else dict(follow=False, usable=False, stored=None,
                                                                                         candidate=None, limits=LIMITS,
                                                                                         bounds=[-2.0, 0.0, 318.0, 350.0])),
                                      result=json.dumps(result or {}), bridge=json.dumps(bridge or {}), script=script))
    return json.loads(out)


def test_with_nothing_stored_the_card_says_so_and_the_box_is_not_ticked():
    out = run("""console.log(JSON.stringify({state: self.slopeState(), stored: self.slopeStoredText(), why: self.slopeWhy(),
                                           follow: self.slopeFollow(), candidate: self.slopeCandidate(), anchor: self.slopePlaceText(),
                                           drop: self.slopeDropText(),
                                           reach: self.slopeReachText(), move: self.slopeMoveText()}));""")
    assert out["state"] == "(not measured)" and out["follow"] is False and out["candidate"] is None and out["why"] == ""
    assert out["stored"] == "No bed slope is stored. Flat mode keeps one focus height over the whole bed."
    assert out["anchor"] == ("No place is on record yet. A measured slope is followed from the middle of its readings, unless "
                             "you give the place here or burn a focus ladder.")
    assert out["drop"] == ("From that place the head may go at most 1.3 mm lower anywhere on the bed (the Module gap less 0.5 "
                           "mm): then the laser module stays clear of the work even if the slope were wrong.")
    assert out["reach"].startswith("The laser reaches LightBurn X-2 to X318, Y0 to Y350.")
    assert out["move"].startswith("The head goes to each point in turn and reads the red dot from Z100")
    assert "It goes no lower." in out["move"] and "Stop ends it." in out["move"]


def test_measuring_needs_the_area_and_the_tick_and_shows_the_result_as_not_used_yet():
    candidate = dict(STORED, n=8, left_out=[dict(lb=[140.0, 180.0], miss=1.4)],
                     readings=[dict(lb=[40.0, 60.0], h=0.31, miss=0.012, used=True), dict(lb=[140.0, 180.0], h=1.9, miss=1.4, used=False)])
    info = dict(follow=False, usable=False, stored=None, candidate=candidate, limits=LIMITS, bounds=None)
    out = run("""
        self.slopeMeasure();
        var first = self.slopeMessage();
        self.slopeX0("40"); self.slopeX1("240"); self.slopeY0("60"); self.slopeY1("300");
        self.slopeMeasure();
        var second = self.slopeMessage(), early = commands.length;
        self.slopeClear(true); self.slopeGrid(4); self.slopeMeasure();
        console.log(JSON.stringify({first: first, second: second, early: early, commands: commands, busy: busy,
                                    message: self.slopeMessage(), text: self.slopeCandidateText(), rows: self.slopeRows(),
                                    state: self.slopeState(), clear: self.slopeClear(), confirms: confirms}));
    """, result=dict(bed_plane_measure=dict(candidate=candidate, bed_plane=info)))
    assert out["first"].startswith("Type the sheet's area first") and out["early"] == 0
    assert out["second"].startswith('Tick "A flat sheet covers the area and nothing else is on the bed" first')
    assert out["commands"] == [["bed_plane_measure", dict(x0=40, y0=60, x1=240, y1=300, nx=4, ny=4, clear=True)]]
    assert out["busy"] == [True, False] and out["clear"] is False and out["confirms"] == []
    assert out["message"] == ("Measured: -0.25 / +0.25 mm per 100 mm. It is not used yet: check the numbers in step 4, then "
                              "press Use this slope.")
    assert out["state"] == "(measured, not used yet)"
    assert out["text"].startswith("Measured, not used yet: -0.25 / +0.25 mm per 100 mm (X, then Y), measured ")
    assert "from 8 of 9 readings, which miss it by 0.04 mm on average and 0.09 mm at the worst." in out["text"]
    assert "Left out, more than 0.5 mm off the others: X140 Y180 (+1.4 mm)." in out["text"]
    assert out["text"].endswith("The focus would be taken as right at LightBurn X160, Y170 (the middle of the readings).")
    assert out["rows"] == [dict(xText="40", yText="60", missText="+0.012 mm", used=True, usedText="yes"),
                           dict(xText="140", yText="180", missText="+1.4 mm", used=False, usedText="no, left out")]


def test_a_refused_measurement_shows_the_servers_reason():
    out = run("""
        self.slopeX0("40"); self.slopeX1("240"); self.slopeY0("60"); self.slopeY1("300"); self.slopeClear(true);
        refuse = "The enclosure door is open."; self.slopeMeasure();
        console.log(JSON.stringify({message: self.slopeMessage(), busy: busy, candidate: self.slopeCandidate()}));
    """)
    assert out == dict(message="The enclosure door is open.", busy=[True, False], candidate=None)


def test_using_and_following_both_ask_first_and_say_that_the_mode_is_withdrawn():
    stored = dict(follow=False, usable=True, stored=STORED, candidate=None, limits=LIMITS, bounds=None)
    out = run("""
        yes = false; self.slopeUse(); self.slopeSetFollow();
        var declined = commands.length;
        yes = true; self.slopeUse();
        var used = self.slopeMessage();
        self.slopeSetFollow();
        console.log(JSON.stringify({declined: declined, confirms: confirms, commands: commands, used: used,
                                    message: self.slopeMessage(), follow: self.slopeFollow(), state: self.slopeState(),
                                    stored: self.slopeStoredText(), anchor: self.slopePlaceText()}));
    """, info=dict(stored, stored=None, usable=False, candidate=STORED),
        result=dict(bed_plane_use=dict(withdrawn=False, bed_plane=stored),
                    bed_plane_follow=dict(follow=True, withdrawn=True, bed_plane=dict(stored, follow=True))))
    assert out["declined"] == 0 and len(out["confirms"]) == 4
    assert out["confirms"][0].startswith("Use this bed slope?") and 'Flat mode does not follow it until you tick "Follow the bed slope".' in out["confirms"][0]
    ask = out["confirms"][3]
    assert ask.startswith("Follow the bed slope in Flat mode?")
    assert "The stored slope is -0.25 / +0.25 mm per 100 mm (X, then Y), 1.68 mm across the work area." in ask
    assert "the head's height changes by tenths of a millimetre during every Flat job" in ask
    assert "prove it first with the focus ladder at three places" in ask and "A Flat mode that is set now is withdrawn" in ask
    assert out["commands"] == [["bed_plane_use", dict(confirm=True)], ["bed_plane_follow", dict(on=True, confirm=True)]]
    assert out["used"] == "The bed slope is stored."
    assert out["message"] == ("Flat mode follows the bed slope from the next time the mode is set. Flat mode was withdrawn: press "
                              "Flat mode on the Burn tab (the automatic mode does it by itself).")
    assert out["follow"] is True and out["state"] == "(-0.25 / +0.25 mm per 100 mm, followed)"
    assert out["stored"].startswith("Stored: -0.25 / +0.25 mm per 100 mm (X, then Y), measured ")
    assert "That is 1.68 mm from the lowest corner of the work area to the highest. Flat mode follows it." in out["stored"]
    assert out["anchor"] == "The focus is right at X 160, Y 170 (the middle of the readings). Away from there the head follows the slope."


def test_unticking_asks_nothing_and_a_refusal_leaves_the_box_as_the_server_has_it():
    following = dict(follow=True, usable=True, stored=STORED, candidate=None, limits=LIMITS, bounds=None)
    out = run("""
        refuse = "The laser is armed: disarm it first, then switch \\"Follow the bed slope\\".";
        self.slopeSetFollow();
        console.log(JSON.stringify({confirms: confirms, commands: commands, message: self.slopeMessage(), follow: self.slopeFollow()}));
    """, info=following)
    assert out["confirms"] == [] and out["commands"] == [["bed_plane_follow", dict(on=False, confirm=False)]]
    assert out["follow"] is True and out["message"].startswith("The laser is armed: disarm it first")


def test_the_place_the_focus_is_right_at_is_shown_and_changed_from_the_card_behind_a_question():
    given = dict(STORED, anchor=[127.0, 178.0], anchor_source="given by you")
    info = dict(follow=True, usable=True, stored=STORED, candidate=None, limits=LIMITS, bounds=None,
                anchor=dict(at=[120.0, 196.0], source="focus ladder, line 9"))
    out = run("""
        var before = self.slopePlaceText();
        self.slopeSetPlace();
        var empty = [self.slopeMessage(), commands.length, confirms.length];
        self.slopeAtX("127"); self.slopeAtY("178");
        yes = false; self.slopeSetPlace();
        var declined = commands.length;
        yes = true; self.slopeSetPlace();
        console.log(JSON.stringify({before: before, empty: empty, declined: declined, confirms: confirms, commands: commands,
                                    message: self.slopeMessage(), after: self.slopePlaceText()}));
    """, info=info, result=dict(bed_plane_anchor=dict(withdrawn=True, bed_plane=dict(info, stored=given))))
    assert out["before"] == "The focus is right at X 160, Y 170 (the middle of the readings). Away from there the head follows the slope."
    assert out["empty"] == ["Type the place first: X and Y in LightBurn's coordinates, where you set or proved the focus.", 0, 0]
    assert out["declined"] == 0 and len(out["confirms"]) == 2
    assert out["confirms"][0].startswith("Set the place where the focus is right?\n\nX 127, Y 178 in LightBurn's coordinates.")
    assert "A wrong place puts every Flat job that follows the slope a little out of focus." in out["confirms"][0]
    assert out["commands"] == [["bed_plane_anchor", dict(x=127, y=178, confirm=True)]]
    assert out["message"].startswith("The focus is taken as right at X 127, Y 178. Flat mode was withdrawn")
    assert out["after"] == "The focus is right at X 127, Y 178 (given by you). Away from there the head follows the slope."
    # with no slope stored, the place on record is still said
    alone = run("console.log(JSON.stringify({text: self.slopePlaceText()}));",
                info=dict(follow=False, usable=False, stored=None, candidate=None, limits=LIMITS, bounds=None,
                          anchor=dict(at=[120.0, 196.0], source="focus ladder, line 9")))
    assert alone["text"] == ("The focus is taken as right at X 120, Y 196 (focus ladder, line 9). A slope that is stored next "
                             "is followed from there.")


def test_a_slope_that_cannot_be_followed_is_said_on_the_card():
    stale = "The bed slope was measured when the machine's travel ended at Y365 Z345. Measure the bed slope again (Calibrate tab, Bed slope)."
    out = run("console.log(JSON.stringify({why: self.slopeWhy()}));",
              info=dict(follow=True, usable=False, why=stale, stored=dict(STORED, stale=stale), candidate=None, limits=LIMITS, bounds=None))
    assert out["why"] == stale
    out = run("console.log(JSON.stringify({why: self.slopeWhy()}));",
              info=dict(follow=True, usable=False, why="No bed slope is stored: measure the bed slope first (Calibrate tab, Bed slope).",
                        stored=None, candidate=None, limits=LIMITS, bounds=None))
    assert out["why"] == ('"Follow the bed slope" is ticked, but it cannot be followed. No bed slope is stored: measure the bed '
                          'slope first (Calibrate tab, Bed slope). Flat mode is refused until this is put right or the box is unticked.')


def test_the_burn_tabs_line_quotes_the_mode_that_is_set():
    out = run("console.log(JSON.stringify({on: !!self.uiSlope(), text: self.uiSlopeText()}));",
              bridge=dict(mode="flat", slope=dict(text="-0.25 / +0.25 mm per 100 mm, 1.7 mm across the work area", low=21.38, high=23.06)))
    assert out == dict(on=True, text="Following the bed slope: -0.25 / +0.25 mm per 100 mm, 1.7 mm across the work area. The head's "
                                     "height changes between Z21.38 and Z23.06 over the work area. To change it: Calibrate tab, Bed slope.")
    for bridge in (dict(mode="flat", slope=None), dict(mode="rotary"), {}):
        assert run("console.log(JSON.stringify({on: !!self.uiSlope(), text: self.uiSlopeText()}));", bridge=bridge) == dict(on=False, text="")


def test_the_page_takes_the_modes_description_apart_with_the_slope_in_it():
    line = ("flat: focus Z22.200 (bed Z13.60 + 10W offset 8.60), beam offset X+2.0 Y+0.0, LightBurn X-2..318 Y0..350, following "
            "the bed slope: -0.25 / +0.25 mm per 100 mm, 1.7 mm across the work area (Z21.38 to Z23.05), focus right at LightBurn "
            "X160.0 Y170.0 (the middle of the readings), 1 obstacle guarded")
    pattern = re.search(r"var FLAT_LINE = /(.*)/;", _source()).group(1)
    found = re.match(pattern, line)
    assert found.group(2) == "bed Z13.60 + 10W offset 8.60" and found.group(8) == "350"
    assert found.group(9).startswith(", following the bed slope: -0.25 / +0.25 mm per 100 mm") and found.group(9).endswith("1 obstacle guarded")


# -- the documents ------------------------------------------------------------------------------------

def test_the_calibration_guide_says_how_to_measure_the_slope_and_how_to_prove_it():
    guide = _doc("docs", "CALIBRATION.md")
    section = guide[guide.index("## Bed slope: keeping a large job in focus"):guide.index("## Files a calibration needs")]
    for said in ("Lay a flat sheet of even thickness on the bed", "the bare slatted platform is a poor target",
                 "**Measure the bed slope**", "**Use this slope**", "**Follow the bed slope in Flat mode**",
                 "### Proving it: the focus ladder at three places", "the same line should be the thinnest at all three",
                 "### What the measurement refuses", "fewer than 6 good readings", "less than 100 mm",
                 "0.5 mm per 100 mm", "0.3 mm", "more than 0.5 mm off", "### Where the focus is taken as right",
                 "**Set this place**", "**Module gap** less 0.5 mm", "Near the middle of the bed is best", "the head has not moved",
                 "**Load into the printer** (Height map card) is refused", "`bed_plane_anchor`",
                 "The red dot gives the material's thickness where it read",
                 "Measure the bed slope again", "`bed_plane_measure`", "No laser"):
        assert said in section, said
    assert "plane" not in section.replace("bed_plane", "").lower()


def test_the_readme_lists_the_setting_the_commands_and_the_status():
    readme = _doc("README.md")
    section = readme[readme.index("### Bed slope: Flat mode follows it"):readme.index("### LightBurn rotary jobs")]
    for said in ("`bed_plane_measure`", "`bed_plane_use`", "`bed_plane_discard`", "`bed_plane_follow`", "`bed_plane_set`",
                 "`bed_plane_anchor`", "the Module gap less 0.5 mm lower than at the anchor", "0.5 mm per 100 mm", "(`map_load`) is refused",
                 "`confirm: true`", "`clear: true`", "`bed_plane.json`", "`bed_plane`", "docs/CALIBRATION.md#bed-slope-keeping-a-large-job-in-focus",
                 "never set flat in silence"):
        assert said in section, said
    assert "| Follow the bed slope (`bed_plane_follow`) | off |" in readme
    glossary = _doc("docs", "GLOSSARY.md")
    assert "**Bed slope.**" in glossary and "**Follow the bed slope**" in glossary
    why = _doc("docs", "WHY_IT_DOES_THAT.md")
    assert "The head's height changes by tenths of a millimetre during a Flat job" in why
    guide = _doc("docs", "USER_GUIDE.md")
    assert "Follow the bed slope" in guide and "CALIBRATION.md#bed-slope-keeping-a-large-job-in-focus" in guide
