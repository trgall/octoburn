# coding=utf-8
"""The Focus ladder card on the Calibrate tab, and the two boxes on the Burn tab the owner mixed up.

The card hands out a file that fires the laser, so the guards here are about what the page does
with it: it asks the server for the table and the file and nothing else. It never uploads the
file to OctoPrint's files, never selects it and never starts it; "Use this focus" asks first and
sends back the module and the focus offset the ladder was made with.

The card's own code is run in node (skipped where node is not installed) with a small stand-in for
Knockout, so the buttons are pressed rather than read.
"""
import json
import re

from lhp_pkg import calibration as cal
from lhp_pkg import settings
from test_js import _function, _run_in_node, _source
from test_plugin import module  # noqa: F401  (module is a fixture)
from test_templates import _tags, _template
from test_wording import pane


def card():
    tab = _template("laserheightprobe_tab.jinja2")
    start = tab.index('<details class="lhp-card lhp-details laserheightprobe-ladder"')
    return tab[start:tab.index("</details>", start)]


def words(markup):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", markup))


def block():
    """The card's part of the view model: from its heading to the next section's."""
    source = _source()
    return source[source.index("// -- the focus ladder (Calibrate tab)"):source.index("// -- calibration checks: card thickness")]


# -- the card -------------------------------------------------------------------------------------

def test_the_focus_ladder_card_is_on_the_calibrate_tab_next_to_the_focus_offset():
    calibrate = pane("CALIBRATE", "PRINTING: the bed mesh")
    assert calibrate.index("Focus offset <span") < calibrate.index("laserheightprobe-ladder") < calibrate.index("laserheightprobe-calib")
    assert '<summary><i class="fas fa-grip-lines"></i> Focus ladder <span class="muted" data-bind="text: selectedOffsetText">' in card()
    # the focus offset card sends the owner here, not to LightBurn's Focus Test
    assert "the Focus ladder card below makes the file" in calibrate and "open the test file in LightBurn" not in calibrate


def test_the_card_says_the_file_fires_the_laser_outside_the_arm_and_that_octoburn_never_starts_it():
    said = words(card())
    assert "The file fires the laser, and it does not go through OctoBurn's arm:" in said
    assert "OctoBurn only makes the file. It never uploads it, selects it or starts it." in said
    assert "LightBurn's own Focus Test cannot be used through OctoBurn (it moves Z, and Flat mode takes X and Y only)" in said


def test_the_cards_steps_are_brown_card_home_download_print_yourself_read_and_use():
    steps = [words(step) for step in re.findall(r"<li>(.*?)</li>", card(), re.S)]
    assert len(steps) == 7
    assert steps[0].strip().startswith("Tape brown card") and "Not white paper" in steps[0]
    assert "Measure the card's thickness and type it above" in steps[0]
    assert "Take everything else off the bed: the head crosses it only a few millimetres above the card" in steps[0]
    assert "home the machine from OctoPrint's Control tab" in steps[1] and "Shut the door" in steps[1]
    assert "Download the G-code" in steps[2]
    assert "Upload the file to OctoPrint's file list and press its Print button yourself, with the door shut" in steps[3]
    assert "Count from the back of the machine: line 1 is the furthest from you" in steps[4]
    assert "The thinnest, sharpest line is the best focus" in steps[4]
    assert "The thinnest line is number" in steps[5] and "Use this focus" in steps[5]
    assert "It asks first, and keeps the focus it replaces" in steps[5] and "Go back to the previous focus" in steps[5]
    assert "pick the finer ladder above" in steps[6] and "do steps 3 to 6 again" in steps[6]


def test_the_card_says_which_way_round_the_light_through_the_slits_reads():
    said = words(card())
    assert "hold the card up to a small light" in said and "look at the light through each slit" in said
    assert "The widest band comes from the thinnest cut, which is the best focus." in said
    assert "It is easy to take a wider band as worse; here wider is better." in said
    assert "<strong>widest</strong> band comes from the <strong>thinnest</strong> cut" in card()
    # scorched, late-starting lines are the ones burned too high
    assert "Lines burned too high are wide, scorched along their edges, and start late." in said


def test_the_cards_number_fields_have_the_servers_limits():
    markup = card()

    def field(bound):
        return re.search(r'<input type="number"[^>]*data-bind="value: %s\b[^"]*"[^>]*>' % bound, markup).group(0)
    low, high = settings.RANGES["closeup_height"]
    assert 'min="%g" max="%g"' % (low, high) in field("ladderThickness")
    low, high = cal.BED_LADDER_RANGES["power"]
    assert 'min="%g" max="%g"' % (low, high) in field("ladderPower")
    low, high = cal.BED_LADDER_RANGES["feed"]
    assert 'min="%g" max="%g"' % (low, high) in field("ladderFeed")
    # where line 1 goes, the power and the feed are the server's (the status), not numbers written into the page
    for value in ("120", "196", "1200"):
        assert 'value="%s"' % value not in markup
    assert "self.ladderX(String(info.x));" in block() and "self.ladderPower(String(info.power));" in block()
    assert "ladderSeed(data.focus_ladder);" in _function(_source(), "refresh")


def test_the_cards_buttons_are_each_bound_once_and_changing_the_focus_waits_for_a_running_job():
    buttons = dict((text, bind) for bind, text in _tags(card()))
    assert set(buttons) == {"Show the ladder", "Download the G-code", "Use this focus", "Go back to the previous focus"}
    assert buttons["Download the G-code"] == "click: ladderDownload"
    assert buttons["Use this focus"] == "click: ladderUse, enable: canProbe() && !running() && ladderCanUse()"
    assert buttons["Go back to the previous focus"] == "click: ladderBack, enable: canProbe() && !running() && ladderInfo().previous"
    assert ('<p class="lhp-msg" role="status" aria-live="polite" data-bind="text: ladderMessage, visible: ladderMessage"></p>'
            in card())
    assert "plugin/laserheightprobe/focus_ladder" not in card()      # no bare link: the file comes through the checked button


def test_the_page_only_asks_for_the_table_and_the_file_and_never_uploads_selects_or_starts_anything():
    code = block()
    assert code.count("OctoPrint.") == 1 and 'OctoPrint.get("plugin/laserheightprobe/focus_ladder.json?" + $.param(query))' in code
    assert code.count("focus_ladder.gcode") == 1                   # the download link's address, nothing else
    for never in ("OctoPrint.files", "OctoPrint.job", "OctoPrint.control", "sendGcode", ".upload(", ".select(", ".start(",
                  "bridge_laser", "bridge_mode", "PNotify"):
        assert never not in code, never
    assert sorted(set(re.findall(r'command\("(\w+)"', code))) == ["focus_ladder_back", "focus_ladder_use"]
    whole = _source()
    assert whole.count("focus_ladder.gcode") == 1 and whole.count('command("focus_ladder_use"') == 1


def test_use_this_focus_and_going_back_both_ask_first_and_say_what_is_kept():
    use, back = _function(_source(), "ladderUse"), _function(_source(), "ladderBack")
    assert use.index("window.confirm(") < use.index('command("focus_ladder_use"')
    assert "was: t.focus_offset, x: t.x, y: t.y, followed: !!t.followed" in use and "module: t.module" in use
    assert "confirm: true}).done(" in use
    assert "The focus in use now is kept" in use and "Go back to the previous focus" in use
    assert "A mode that is set is withdrawn" in use
    assert back.index("window.confirm(") < back.index('command("focus_ladder_back", {confirm: true})')
    assert "The one in use now is kept in its turn" in back
    for body in (use, back):
        assert "fail(self.ladderMessage)" in body


# -- the card's code, run -------------------------------------------------------------------------

HARNESS = """
    var asked = [], commands = [], confirms = [], links = [], answer = %(answer)s, yes = true;
    var ko = {observable: function (v) { return function (x) { if (arguments.length) v = x; return v; }; },
              pureComputed: function (f) { return f; }};
    function put(target, value) { target(value); }
    function number(value) { %(number)s }
    function errorText(response) { return response.responseJSON.error; }
    function fail(target) { return function (response) { target(errorText(response)); }; }
    function done(value) { return {done: function (f) { f(value); return {fail: function () {}}; }}; }
    function refused(text) { return {done: function () { return {fail: function (f) { f({responseJSON: {error: text}}); }}; }}; }
    function command(name, data) { commands.push([name, data]); return done(%(result)s); }
    var $ = {param: function (q) { return Object.keys(q).map(function (k) { return k + "=" + q[k]; }).join("&"); }};
    var OctoPrint = {get: function (url) { asked.push(url); return answer.error ? refused(answer.error) : done(answer); }};
    var window = {confirm: function (text) { confirms.push(text); return yes; }, setTimeout: function () {}};
    var document = {createElement: function () { var a = {click: function () { links.push([a.href, a.download]); }, remove: function () {}}; return a; },
                    body: {appendChild: function () {}}};
    var self = {num: function (v, signed) { return (signed && v >= 0 ? "+" : "") + v.toFixed(3); }, refresh: function () {},
                running: function () { return false; }};
    %(block)s
    ladderSeed(%(info)s);
    %(script)s
"""


def run(script, answer=None, result=None, homed=True):
    info = dict(x=120.0, y=196.0, power=30.0, feed=1200.0, lead_in=5.0, floor=1.0, lengths=[16.0, 13.0, 10.0], previous=None,
                ladders=[dict(key="coarse", count=13, top=2.0, step=0.25), dict(key="fine", count=9, top=0.5, step=0.125)])
    if answer is None:
        made = cal.bed_ladder(37.7, 120.0, 196.0, offset=(5.6, 5.7), module_gap=2.0, z_max=330.0, source="bed Z31.95 + 10W focus offset 5.75")
        answer = dict((k, v) for k, v in made.items() if k != "lines")
        answer.update(module="10W", focus_offset=5.75, homed=homed, source="bed Z31.95 + 10W focus offset 5.75")
    out = _run_in_node(HARNESS % dict(answer=json.dumps(answer), number=_function(_source(), "number"), block=block(),
                                      info=json.dumps(info), script=script,
                                      result=json.dumps(result or dict(changed=True, module="10W", offset=5.25, before=5.75, line=11))))
    return json.loads(out)


def test_nothing_is_asked_for_until_the_materials_thickness_is_typed():
    out = run("""
        self.ladderPreview(); self.ladderDownload();
        var before = [asked.length, links.length, self.ladderMessage()];
        self.ladderThickness("0.45"); self.ladderDownload();
        console.log(JSON.stringify({before: before, asked: asked, links: links, message: self.ladderMessage()}));
    """)
    assert out["before"][:2] == [0, 0] and out["before"][2].startswith("Type the material's thickness first, measured")
    query = "x=120&y=196&thickness=0.45&power=30&feed=1200&top=2&step=0.25&count=13"
    assert out["asked"] == ["plugin/laserheightprobe/focus_ladder.json?" + query]
    assert out["links"] == [["plugin/laserheightprobe/focus_ladder.gcode?" + query, "octoburn-focus-ladder.gcode"]]
    assert "It fires the laser when it is printed" in out["message"] and "OctoBurn does not start it" in out["message"]


def test_the_preview_shows_a_row_for_each_line_and_what_the_ladder_was_made_from():
    out = run("""
        self.ladderThickness("0"); self.ladderPreview();
        console.log(JSON.stringify({rows: self.ladderRows(), lines: self.ladderLines(), summary: self.ladderSummary(),
                                    kinds: self.ladderKinds(), read: self.ladderReadText(), links: links}));
    """)
    assert out["links"] == []                                   # looking at it downloads nothing
    assert len(out["rows"]) == 13
    assert out["rows"][0] == dict(n=1, offsetText="+2 mm", zText="Z39.700", yText="196", lengthText="13 mm", expected=False)
    assert out["rows"][8] == dict(n=9, offsetText="the expected focus", zText="Z37.700", yText="172", lengthText="16 mm", expected=True)
    assert out["lines"][8]["label"] == "9 (the long line: the expected focus)" and out["lines"][10]["label"] == "11 (-0.5 mm)"
    assert out["summary"].startswith("For the 10W: expected focus Z37.700 (bed Z31.95 + 10W focus offset 5.75). 13 lines at 30 % and "
                                     "1200 mm/min, covering LightBurn X115 to X136, Y160 to Y196.")
    assert "has not seen a home" not in out["summary"]
    assert [kind["label"] for kind in out["kinds"]] == ["13 lines, 0.25 mm apart (+2 to -1 mm)",
                                                       "Finer: 9 lines, 0.125 mm apart (+0.5 to -0.5 mm)"]
    assert all(len(kind["label"]) <= 50 for kind in out["kinds"])          # the list is not cut off
    assert "furthest to the right (16 mm) is the expected focus" in out["read"] and "5 mm before the X above" in out["read"]


def test_before_a_home_the_table_shows_but_the_file_is_not_fetched():
    out = run("""
        self.ladderThickness("0.45"); self.ladderDownload();
        console.log(JSON.stringify({asked: asked.length, links: links, rows: self.ladderRows().length,
                                    message: self.ladderMessage(), summary: self.ladderSummary()}));
    """, homed=False)
    assert out["asked"] == 1 and out["links"] == [] and out["rows"] == 13
    assert out["message"].startswith("Home the machine first (step 2).")
    assert out["summary"].endswith("home the machine before you download the file.")
    step = [words(s) for s in re.findall(r"<li>(.*?)</li>", card(), re.S)][1]
    assert "home the machine" in step                           # step 2 is the home the message points at


def test_the_finer_ladder_is_asked_for_with_its_own_top_step_and_count():
    out = run("""
        self.ladderThickness("0.45"); self.ladderKind("fine"); self.ladderX("60"); self.ladderPower("25"); self.ladderPreview();
        console.log(JSON.stringify(asked));
    """)
    assert out == ["plugin/laserheightprobe/focus_ladder.json?x=60&y=196&thickness=0.45&power=25&feed=1200&top=0.5&step=0.125&count=9"]


def test_a_refused_ladder_shows_the_servers_reason_and_downloads_nothing():
    out = run("""
        self.ladderThickness("0.45"); self.ladderDownload();
        console.log(JSON.stringify({links: links, message: self.ladderMessage(), table: self.ladderTable(), can: self.ladderCanUse()}));
    """, answer=dict(error="The bed height is not set."))
    assert out == dict(links=[], message="The bed height is not set.", table=None, can=False)


def test_use_this_focus_confirms_and_sends_the_line_with_the_module_and_offset_the_ladder_was_made_with():
    out = run("""
        self.ladderThickness("0.45"); self.ladderPreview();
        var early = self.ladderCanUse();
        self.ladderUse();                                        // no line picked: nothing
        self.ladderLine(11);
        yes = false; self.ladderUse();                           // asked, and answered no
        var declined = commands.length;
        yes = true; self.ladderUse();
        console.log(JSON.stringify({early: early, declined: declined, confirms: confirms, commands: commands,
                                    message: self.ladderMessage(), table: self.ladderTable()}));
    """)
    assert out["early"] is False and out["declined"] == 0 and len(out["confirms"]) == 2
    asked = out["confirms"][0]
    assert asked.startswith("Use line 11 as the focus?") and "focus offset becomes +5.250 mm (it is +5.750)" in asked
    assert "focused 0.5 mm lower from now on" in asked and "\"Go back to the previous focus\" brings it back" in asked
    # with where the ladder lay and whether it was written on the bed slope: the bed slope's anchor is taken from them
    assert out["commands"] == [["focus_ladder_use", dict(line=11, top=2.0, step=0.25, count=13, module="10W", was=5.75,
                                                         x=120.0, y=196.0, followed=False, confirm=True)]]
    assert out["message"].startswith("The 10W's focus offset is +5.250 mm now (it was +5.750, which is kept).")
    assert "burn the finer ladder next" in out["message"]
    assert out["table"] is None                                 # that ladder is used up: a second press has nothing to send


def test_picking_the_long_line_says_that_nothing_changes():
    out = run("""
        self.ladderThickness("0.45"); self.ladderPreview(); self.ladderLine(9); self.ladderUse();
        console.log(JSON.stringify({confirms: confirms, message: self.ladderMessage()}));
    """, result=dict(changed=False, module="10W", offset=5.75, before=5.75, line=9))
    assert out["confirms"] == ["Line 9 is the expected focus, so the 10W's focus offset stays +5.750 mm. Nothing is changed. OK?"]
    assert out["message"] == "Line 9 is the expected focus: the 10W's focus offset stays +5.750 mm."


def test_going_back_confirms_first_and_is_offered_only_when_a_focus_is_kept():
    out = run("""
        self.ladderBack();
        var none = [confirms.length, commands.length, self.ladderPreviousText()];
        self.ladderInfo({previous: {module: "10W", offset: 5.75, replaced_by: 5.25, time: 1800000000}});
        yes = false; self.ladderBack();
        var declined = commands.length;
        yes = true; self.ladderBack();
        console.log(JSON.stringify({none: none, declined: declined, confirms: confirms, commands: commands, kept: self.ladderPreviousText()}));
    """, result=dict(module="10W", offset=5.75, before=5.25))
    assert out["none"] == [0, 0, "No earlier focus is kept."] and out["declined"] == 0
    assert out["confirms"][0].startswith("Go back to the previous focus?") and "becomes +5.750 mm again" in out["confirms"][0]
    assert out["commands"] == [["focus_ladder_back", dict(confirm=True)]]
    assert out["kept"].startswith("Kept: the 10W's focus offset +5.750 mm, replaced ")


# -- the Burn tab: which box raises what ------------------------------------------------------------

def test_the_burn_tab_says_under_each_box_what_it_raises():
    burn = pane("BURN", "CAMERA")
    group = re.search(r'<fieldset class="lhp-platform">.*?</fieldset>', burn, re.S).group(0)
    bed = words(group)
    assert ("For something that stays fitted, job after job. It raises the focus and every travel and clearance height, the "
            "camera's and the red dot's too. Not for the piece you are burning: that goes in the material box below.") in bed
    after = words(burn[burn.index('value: uiFocusHeight'):burn.index('value="here"')])
    assert ("The material is the piece you burn this time. Its thickness raises the focus only: the camera's, the red dot's "
            "and the clearance heights stay where what is on the bed puts them.") in after
    # help text only: the boxes, their order and their bindings are as they were
    assert burn.index("lhp-platform") < burn.index('value="bed"') < burn.index("lhp-choice-help") < burn.index('value="here"')
    assert burn.count('data-bind="value: uiFocusHeight') == 1 and burn.count('data-bind="value: uiPlatformHeight') == 1


# -- the documents ----------------------------------------------------------------------------------

def _doc(*parts):
    import os
    with open(os.path.join(os.path.dirname(__file__), os.pardir, *parts)) as handle:
        return re.sub(r"\s+", " ", handle.read().replace("\n> ", "\n"))


def test_the_calibration_guide_has_the_focus_ladder_procedure_with_the_card():
    guide = _doc("docs", "CALIBRATION.md")
    section = guide[guide.index("## Focus ladder: finding the focus with a burn"):guide.index("## Files a calibration needs")]
    for said in ("LightBurn's own Focus Test cannot be used through OctoBurn: it moves Z, and Flat mode accepts X and Y only",
                 "The file fires the laser, and it does **not** go through OctoBurn's arm",
                 "It never uploads it, selects it or starts it", "A piece of **brown card**", "Not white paper",
                 "showed nothing at 25 % and 3000 mm/min, and was cut through at 30 % and 1200 mm/min",
                 "home the machine from OctoPrint's Control tab", "press its Print button yourself",
                 "A line burned too high is wide, scorched along its edges, and starts late",
                 "over about 0.4 mm either side of its best focus the lines look the same by eye",
                 "**Go back to the previous focus** brings it back", "A mode that is set is withdrawn"):
        assert said in section, said
    for button in ("Show the ladder", "Download the G-code", "Use this focus", "Go back to the previous focus"):
        assert "**%s**" % button in section, button
    # the numbers the guide quotes are the generator's
    assert (cal.BED_LADDER_COUNT, cal.BED_LADDER_TOP, cal.BED_LADDER_STEP, cal.BED_LADDER_PITCH) == (13, 2.0, 0.25, 3.0)
    assert cal.BED_LADDER_LENGTHS == (16.0, 13.0, 10.0) and (cal.BED_LADDER_POWER, cal.BED_LADDER_FEED) == (30.0, 1200.0)
    for said in ("burned highest, 2 mm above the expected focus", "0.25 mm lower; the last, line 13, 1 mm below",
                 "3 mm apart", "furthest (16 mm)", "(13 mm) is a whole millimetre", "the others are 10 mm",
                 "start at 30 % and 1200 mm/min", "5 mm before the X you gave"):
        assert said in section, said


def test_the_guide_says_which_way_round_the_light_through_the_slits_reads_and_that_a_finer_ladder_is_optional():
    guide = _doc("docs", "CALIBRATION.md")
    section = guide[guide.index("## Focus ladder: finding the focus with a burn"):guide.index("## Files a calibration needs")]
    assert "Hold the card up to a small light" in section and "look at the light through each slit" in section
    assert "The **widest** band comes from the **thinnest** cut, and the thinnest cut is the best focus." in section
    assert "It is easy to take a wider band as a worse line: here it is the other way round." in section
    finer = section[section.index("### A finer ladder"):section.index("### What the ladder refuses")]
    assert "**Finer: 9 lines, 0.125 mm apart**" in finer and "It is optional." in finer
    assert "It is worth doing when you read the cuts against a light" in finer
    assert "top=2&step=0.25&count=13" in finer and "`top` must be a whole number of steps" in finer
    # what the first run was wrongly reported as (issue #89, corrected in its second comment)
    for wrong in ("one ladder is enough", "One ladder is enough", "0.5 mm below the stored", "did not help"):
        assert wrong not in guide, wrong


def test_one_table_lists_every_file_a_calibration_needs_and_where_it_is_served(module):
    guide = _doc("docs", "CALIBRATION.md")
    table = guide[guide.index("## Files a calibration needs, and where OctoBurn serves them"):]
    assert "under `/plugin/laserheightprobe/`" in table and "needs a login" in table
    served = module.LaserHeightProbePlugin.ROUTE_PERMISSIONS
    for name in ("closeup_board.pdf", "closeup_board.png", "closeup_crosses.svg", "closeup_markers.lbrn2",
                 "closeup_markers.svg", "focus_ladder.gcode", "focus_ladder.json"):
        assert "`%s" % name in table and served["/" + name] == "VIEW", name
    for address in ("closeup_board.pdf?paper=letter", "closeup_board.pdf?board=large", "closeup_board.pdf?board=split&sheet=a"):
        assert address in table, address
    assert "**Fires the laser**" in table and "OctoBurn burns none of these and prints none of them." in table
    # the card's own links are the addresses the table gives
    assert 'href="plugin/laserheightprobe/closeup_board.pdf?board=large"' in _template("laserheightprobe_tab.jinja2")


def test_the_readme_says_the_plugin_serves_the_ladder_file_and_the_owner_runs_it():
    readme = _doc("README.md")
    section = readme[readme.index("### Focus ladder: confirm the offset on material"):readme.index("### The 2W IR module")]
    assert ("LightBurn's own Focus Test cannot be used through the bridge: it moves Z, and Flat mode accepts X and Y only"
            in section)
    assert ("The plugin serves the file and the owner runs it: nothing in the plugin sends it to the printer, uploads it to "
            "OctoPrint's files, selects it or starts it.") in section
    assert "a printed file does not go through the bridge's arm" in section
    for said in ("`focus_ladder_use`", "`focus_ladder_back`", "`confirm: true`", "/plugin/laserheightprobe/focus_ladder.gcode",
                 "/plugin/laserheightprobe/focus_ladder.json", "docs/CALIBRATION.md#focus-ladder-finding-the-focus-with-a-burn"):
        assert said in section, said
    assert "and nothing in the plugin sends it:" not in section          # the old sentence, which read as "there is no file"
    glossary = _doc("docs", "GLOSSARY.md")
    assert "**Focus ladder.**" in glossary and "**Expected focus.**" in glossary and "**Use this focus**" in glossary


def test_the_documents_quote_the_bridges_new_words_for_a_burn_move_outside_a_job():
    from lhp_pkg import grbl_bridge as gb
    import inspect
    said = "a burn move arrived outside a job (no Start GCode marker)"
    assert said in re.sub(r'"\s*\n\s*"', "", inspect.getsource(gb.Bridge._head_mismatch))
    trouble, setup = _doc("docs", "TROUBLESHOOTING.md"), _doc("docs", "FIRST_SETUP.md")
    assert ('"%s. If you pressed Frame, LightBurn is framing with the laser on: set its frame (Fire) power to 0 %% or '
            'switch its Fire button off, and frame again. Otherwise send the job from the LightBurn device "..."" |'
            % said) in trouble
    assert '"%s"' % said in setup and "set its frame (Fire) power to 0 %" in setup
