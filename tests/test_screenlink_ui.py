# coding=utf-8
"""The Touchscreen card on the Calibrate tab, its code, and the documents.

The card reads what the Snapmaker touchscreen keeps for itself and shows it beside OctoBurn's own
as a table: value, touchscreen, OctoBurn, verdict. The server asks the touchscreen and decides
every verdict (screenlink.py); the page shows the rows and sends the buttons. The two buttons that
write to the touchscreen ask first. The card's code is run in node, with the server's answers stubbed.
"""
import json
import os
import re

from test_js import _function, _run_in_node, _source
from test_templates import _tags, _template
from test_wording import pane

ROOT = os.path.join(os.path.dirname(__file__), os.pardir)
ROWS = [dict(key="focus", label="Laser focus on the bare bed", screen="Z37", octoburn="Z22.55 (bed height 16.95 + 10W focus offset 5.6)",
             verdict="They differ by 14.4 mm.", tone="check"),
        dict(key="origin", label="Work origin", screen="none set", octoburn="OctoBurn uses none", verdict="Nothing in the way.", tone="good"),
        dict(key="thickness", label="Thickness measurement (the red dot)", screen="not readable from the touchscreen",
             octoburn="calibrated", verdict="", tone="none")]
CORNERS = [[122.0, 228.0], [222.0, 228.0], [222.0, 128.0], [122.0, 128.0]]
PREVIEW = dict(error=None, machine="A350", pose=[232.0, 178.0, 290.0], tolerance_mm=1.5, note="The touchscreen's photo is taken from Z290.",
               screen=dict(points=[[382.0, 496.0], [676.0, 504.0], [670.72, 782.08], [373.76, 769.28]], corners=CORNERS),
               octoburn=dict(points=[[390.47, 503.78], [668.36, 511.75], [660.68, 772.91], [381.79, 764.4]], corners=CORNERS),
               differences=[dict(px=[-8.47, -7.78], px_off=11.5, mm=[-3.2, 3.3], mm_off=4.6)] * 4, worst_px=11.5, worst_mm=4.6,
               backups=[])
SAVED = dict(name="screen_camera_calibration-20261211-101500.json", time=1797000000.0, why="before a push", restorable=True)


def card():
    tab = _template("laserheightprobe_tab.jinja2")
    start = tab.index('<details class="lhp-card lhp-details laserheightprobe-screen"')
    return tab[start:tab.index("</details>", start)]


def words(markup):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", markup))


def block():
    source = _source()
    return source[source.index("// -- the touchscreen link (Calibrate tab)"):source.index("// -- state from the server")]


def _doc(*parts):
    with open(os.path.join(ROOT, *parts)) as handle:
        return re.sub(r"\s+", " ", handle.read())


# -- the card ----------------------------------------------------------------------------------------

def test_the_touchscreen_card_is_on_the_calibrate_tab_after_the_bed_slope():
    calibrate = pane("CALIBRATE", "PRINTING: the bed mesh")
    assert calibrate.index("laserheightprobe-slope") < calibrate.index("laserheightprobe-screen") < calibrate.index("laserheightprobe-calib")
    assert '<summary><i class="fas fa-tablet-alt"></i> Touchscreen <span class="muted" data-bind="text: screenState">' in card()


def test_the_card_says_what_it_reads_and_that_reading_changes_nothing():
    said = words(card())
    assert "The Snapmaker touchscreen keeps calibrations of its own, apart from OctoBurn's" in said
    assert "A job started from the touchscreen or from Luban uses those, not OctoBurn's." in said
    assert "Reading moves nothing and changes nothing." in said
    assert "The first time, the touchscreen shows a request to connect: accept it there." in said
    assert " - " not in said and "—" not in card() and "–" not in card()


def test_the_table_is_value_touchscreen_octoburn_verdict():
    heads = re.findall(r'<th scope="col">(.*?)</th>', card())
    assert heads[:4] == ["Value", "Touchscreen", "OctoBurn", "Verdict"]
    assert heads[4:] == ["Corner (machine X, Y)", "Touchscreen's point", "OctoBurn's point", "Apart in the photo", "Apart at the bed"]
    assert '<tbody data-bind="foreach: screenRows">' in card() and '<th scope="row" data-bind="text: label"></th>' in card()
    for cell in ("text: screen", "text: octoburn", "text: verdict, css: {'text-success': tone === 'good', 'text-warning': tone === 'check' || tone === 'todo', 'muted': tone === 'none'}"):
        assert '<td data-bind="%s"></td>' % cell in card()


def test_the_buttons_are_each_bound_once_and_the_writing_ones_carry_a_plain_warning():
    buttons = dict((text, bind) for bind, text in _tags(card()))
    assert set(buttons) == {"Read the touchscreen", "Push OctoBurn's camera calibration to the touchscreen",
                            "Restore what the touchscreen held before"}
    assert buttons["Read the touchscreen"] == "click: screenRead, enable: canProbe() && !running() && !screenBusy()"
    assert buttons["Push OctoBurn's camera calibration to the touchscreen"] == (
        "click: screenPush, enable: canProbe() && !running() && !screenBusy() && screenCanPush()")
    assert buttons["Restore what the touchscreen held before"] == (
        "click: screenRestore, enable: canProbe() && !running() && !screenBusy() && screenCanRestore()")
    said = words(card())
    assert ("Pushing replaces the camera calibration the touchscreen holds with the one worked out from OctoBurn's camera "
            "calibration.") in said
    assert "and nothing else: not the focus, not OctoBurn." in said
    assert "What the touchscreen held is saved first, and Restore puts it back. OctoBurn never pushes by itself." in said
    assert card().index("Pushing replaces") < card().index("click: screenPush")
    assert ('<p class="lhp-msg" role="status" aria-live="polite" data-bind="text: screenMessage, visible: screenMessage"></p>'
            in card())


def test_the_page_sends_only_the_links_own_commands_and_asks_before_it_writes():
    code = block()
    assert sorted(set(re.findall(r'command\("(\w+)"', code))) == ["screen_calib_push", "screen_calib_restore", "screen_read"]
    for never in ("bridge_laser", "bridge_mode", "OctoPrint.", "sendGcode", "PNotify", "head_photo", "$.ajax", "fetch("):
        assert never not in code, never
    push, restore = _function(_source(), "screenPush"), _function(_source(), "screenRestore")
    assert push.index("window.confirm(") < push.index('command("screen_calib_push", {confirm: true})')
    assert restore.index("window.confirm(") < restore.index('command("screen_calib_restore", {name: b.name, confirm: true})')
    # nothing is asked of the touchscreen when the page loads or the status comes in: only screenRead and its timer
    source = _source()
    assert source.count("screenAsk()") == 2 and source.count("screenAsk,") == 1
    assert "screenRead()" not in source.replace("self.screenRead = function ()", "")


# -- the card's code, run ----------------------------------------------------------------------------

HARNESS = """
    var commands = [], confirms = [], yes = %(yes)s, refuse = %(refuse)s, results = %(results)s, timers = [];
    var ko = {observable: function (v) { return function (x) { if (arguments.length) v = x; return v; }; },
              pureComputed: function (f) { return f; }};
    function put(target, value) { target(value); }
    function errorText(response) { return response.responseJSON.error; }
    function fail(target) { return function (response) { target(errorText(response)); }; }
    function command(name, data) {
        commands.push([name, data]);
        var queue = results[name] || [], out = queue.length > 1 ? queue.shift() : (queue[0] || {});
        var chain = {done: function (f) { if (!refuse) f(out); return chain; },
                     fail: function (f) { if (refuse) f({responseJSON: {error: refuse}}); return chain; },
                     always: function (f) { f(); return chain; }};
        return chain;
    }
    var window = {confirm: function (text) { confirms.push(text); return yes; },
                  setTimeout: function (f, ms) { timers.push([f, ms]); return timers.length; }, clearTimeout: function () {}};
    var self = {};
    %(block)s
    self.screenInfo(%(info)s);
    %(script)s
"""


def run(script, info=None, results=None, refuse=None, yes=True):
    out = _run_in_node(HARNESS % dict(block=block(), info=json.dumps(info or {}), results=json.dumps(results or {}),
                                      refuse=json.dumps(refuse), yes=json.dumps(yes), script=script))
    return json.loads(out)


def test_before_anything_is_read_the_card_is_empty_and_the_writing_buttons_are_off():
    out = run("""console.log(JSON.stringify({state: self.screenState(), rows: self.screenRows(), preview: self.screenPreview(),
                                           push: self.screenCanPush(), restore: self.screenCanRestore(), commands: commands}));""")
    assert out == dict(state="(not read)", rows=[], preview=None, push=False, restore=False, commands=[])


def test_a_read_shows_the_rows_and_counts_what_needs_a_look():
    out = run("""
        self.screenRead();
        console.log(JSON.stringify({commands: commands, state: self.screenState(), rows: self.screenRows(), busy: self.screenBusy(),
                                    text: self.screenPreviewText(), points: self.screenPoints(), note: self.screenNote(),
                                    push: self.screenCanPush(), restore: self.screenCanRestore(), saved: self.screenBackupText(),
                                    message: self.screenMessage(), timers: timers.length}));
    """, results=dict(screen_read=[dict(state="linked", message=None, rows=ROWS, preview=PREVIEW)]))
    assert out["commands"] == [["screen_read", {}]] and out["busy"] is False and out["timers"] == 0 and out["message"] == ""
    assert out["state"] == "(1 to look at)" and out["rows"] == ROWS
    assert out["text"] == ("From the A350's photo position (X232 Y178 Z290), in pixels of the 1024 x 1280 photo. At the worst "
                           "corner the two are 11.5 pixels apart, which is 4.6 mm at the bed.")
    assert out["points"][0] == dict(corner="X122 Y228", theirs="(382.0, 496.0)", ours="(390.5, 503.8)", px="11.5 px", mm="4.6 mm")
    assert len(out["points"]) == 4 and out["note"] == "The touchscreen's photo is taken from Z290."
    assert out["push"] is True and out["restore"] is False and out["saved"] == "Nothing has been saved from the touchscreen yet."


def test_while_the_request_waits_on_the_touchscreen_the_page_asks_again_every_two_seconds():
    waiting = dict(state="waiting", message="Accept the request on the touchscreen now: it shows a prompt. Waiting up to 90 s.",
                   rows=ROWS[2:], preview=PREVIEW)
    out = run("""
        self.screenRead();
        var first = {state: self.screenState(), message: self.screenMessage(), busy: self.screenBusy(), timers: timers.length, ms: timers[0][1]};
        timers.shift()[0]();                       // two seconds later: still waiting
        timers.shift()[0]();                       // and then it was accepted
        console.log(JSON.stringify({first: first, commands: commands.length, state: self.screenState(), busy: self.screenBusy(),
                                    timers: timers.length, message: self.screenMessage()}));
    """, results=dict(screen_read=[waiting, waiting, dict(state="linked", message=None, rows=ROWS, preview=PREVIEW)]))
    assert out["first"] == dict(state="(waiting for you at the touchscreen)", message=waiting["message"], busy=True, timers=1, ms=2000)
    assert out["commands"] == 3 and out["state"] == "(1 to look at)" and out["busy"] is False and out["timers"] == 0


def test_a_touchscreen_that_does_not_answer_shows_the_servers_sentence():
    out = run("""
        self.screenRead();
        console.log(JSON.stringify({message: self.screenMessage(), busy: self.screenBusy(), rows: self.screenRows()}));
    """, refuse="the touchscreen at http://touchscreen.example:8080 did not answer (timed out).")
    assert out == dict(message="the touchscreen at http://touchscreen.example:8080 did not answer (timed out).", busy=False, rows=[])


def test_a_push_asks_first_and_says_where_the_old_one_was_saved():
    info = dict(state="linked", rows=ROWS, preview=PREVIEW)
    after = dict(PREVIEW, worst_px=0.0, worst_mm=0.0, backups=[SAVED])
    result = dict(screen_calib_push=[dict(ok=True, backup=SAVED["name"], restorable=True, preview=after)])
    no = run("""self.screenPush(); console.log(JSON.stringify({commands: commands, confirms: confirms}));""", info=info, yes=False)
    assert no["commands"] == [] and len(no["confirms"]) == 1
    asked = no["confirms"][0]
    assert asked.startswith("Push OctoBurn's camera calibration to the touchscreen?")
    assert "The touchscreen's own camera calibration is replaced (the two are up to 4.6 mm apart at the bed)." in asked
    assert "What the touchscreen holds now is saved first, and Restore puts it back." in asked
    assert asked.endswith("The touchscreen's photo is taken from Z290.")
    out = run("""
        self.screenPush();
        console.log(JSON.stringify({commands: commands, message: self.screenMessage(), text: self.screenPreviewText(),
                                    restore: self.screenCanRestore(), saved: self.screenBackupText(), rows: self.screenRows().length,
                                    busy: self.screenBusy()}));
    """, info=info, results=result)
    assert out["commands"] == [["screen_calib_push", dict(confirm=True)]] and out["busy"] is False
    assert out["message"] == ("Written to the touchscreen and read back: it holds OctoBurn's camera calibration now. What it held "
                              "before is saved as screen_camera_calibration-20261211-101500.json. Press Read the touchscreen to see "
                              "the table again.")
    assert out["text"].endswith("the two are 0.0 pixels apart, which is 0.0 mm at the bed: they agree.")
    assert out["restore"] is True and out["rows"] == 3 and "(before a push): screen_camera_calibration-20261211-101500.json." in out["saved"]


def test_a_push_onto_a_touchscreen_with_no_calibration_says_there_is_nothing_to_restore():
    info = dict(state="linked", rows=ROWS, preview=dict(PREVIEW, screen=None, differences=None, worst_px=None, worst_mm=None, note=None))
    out = run("""self.screenPush(); console.log(JSON.stringify({confirms: confirms, text: self.screenPreviewText(), points: self.screenPoints()}));""",
              info=info, yes=False)
    assert "The touchscreen holds none now, so there will be nothing to restore." in out["confirms"][0]
    assert out["text"].endswith("The touchscreen has no camera calibration stored.")
    assert out["points"][0] == dict(corner="X122 Y228", theirs="none", ours="(390.5, 503.8)", px="", mm="")


def test_a_restore_asks_first_and_names_the_saved_one():
    info = dict(state="linked", rows=ROWS, preview=dict(PREVIEW, backups=[dict(SAVED, name="newer-without-one.json", restorable=False), SAVED]))
    result = dict(screen_calib_restore=[dict(ok=True, restored=SAVED["name"], changed=True, backup="b.json", preview=PREVIEW)])
    out = run("""
        self.screenRestore();
        console.log(JSON.stringify({commands: commands, confirms: confirms, message: self.screenMessage()}));
    """, info=info, results=result)
    assert out["commands"] == [["screen_calib_restore", dict(name=SAVED["name"], confirm=True)]]
    assert out["confirms"][0].startswith("Restore the touchscreen's camera calibration?")
    assert "What the touchscreen holds now is saved first." in out["confirms"][0]
    assert out["message"] == ("Written back to the touchscreen and read back: it holds the saved camera calibration "
                              "(screen_camera_calibration-20261211-101500.json) again.")
    no = run("""self.screenRestore(); console.log(JSON.stringify({commands: commands}));""", info=info, yes=False)
    assert no["commands"] == []


def test_what_octoburn_cannot_work_out_is_said_and_the_push_is_off():
    info = dict(state="linked", rows=ROWS, preview=dict(PREVIEW, error="OctoBurn has no camera calibration in use.", octoburn=None,
                                                         differences=None, worst_px=None, worst_mm=None))
    out = run("""self.screenPush(); console.log(JSON.stringify({push: self.screenCanPush(), text: self.screenPreviewText(),
                                                                points: self.screenPoints(), commands: commands, confirms: confirms}));""",
              info=info)
    assert out == dict(push=False, text="OctoBurn's side cannot be worked out: OctoBurn has no camera calibration in use.",
                       points=[], commands=[], confirms=[])


# -- the documents -----------------------------------------------------------------------------------

def test_the_guide_explains_the_card_the_push_and_the_restore():
    guide = _doc("docs", "CALIBRATION.md")
    start = guide.index("## The touchscreen: what it keeps for itself")
    section = guide[start:guide.index("## Files a calibration needs")]
    for said in ("Press **Read the touchscreen**. The first time, the touchscreen shows a request to connect: accept it there within 90 seconds.",
                 "Reading moves nothing, fires nothing and changes nothing.",
                 "They agree within 1.0 mm.", "run **Touch Platform** on it", "\"not readable from the touchscreen\"",
                 "Up to 1.5 mm they agree", "is about 5 mm off afterwards, because the same photo position is 15 mm higher above the bed",
                 "If that fails, nothing is sent.", "They are read back and compared.", "OctoBurn never pushes by itself.",
                 "So a second Restore undoes the first.", "`screen_read`", "`screen_calib_preview`", "`screen_calib_push`",
                 "`screen_calib_restore`", "`confirm: true`", "is in no answer, setting or log"):
        assert said in section, said
    assert "[touchscreen](#the-touchscreen-what-it-keeps-for-itself)" in guide
    assert "CALIBRATION.md#the-touchscreen-what-it-keeps-for-itself" in _doc("docs", "USER_GUIDE.md")


def test_the_why_page_says_why_the_touchscreen_changes_page_and_asks_to_connect():
    why = _doc("docs", "WHY_IT_DOES_THAT.md")
    assert "- [The touchscreen](#the-touchscreen)" in why
    section = why[why.index("## The touchscreen | What you see"):why.index("## The rotary")]
    for said in ("someone must accept it there within 90 seconds", "leaves the page it was on for a few seconds at each read",
                 "The touchscreen keeps its focus height in whole millimetres", "the same numbers are a place 15 mm higher",
                 "Pressing **Restore** twice brings the pushed calibration back", "OctoBurn never changes the touchscreen's focus height"):
        assert said in section, said
    assert "WHY_IT_DOES_THAT.md#the-touchscreen" in _doc("docs", "CALIBRATION.md")


def test_no_address_name_or_home_path_is_in_what_was_written_for_the_link():
    paths = [("octoprint_laserheightprobe", "screenlink.py"), ("tests", "screen_fake.py"), ("tests", "test_screenlink.py"),
             ("tests", "test_screenlink_plugin.py")]
    for parts in paths:
        with open(os.path.join(ROOT, *parts)) as handle:
            text = handle.read()
        assert not re.search(r"\b(?:192\.168|10\.\d+\.\d+|172\.(?:1[6-9]|2\d|3[01]))\.\d+", text), parts
        assert "/" + "home/" not in text and "Users" + "\\" not in text, parts
