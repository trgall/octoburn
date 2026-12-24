"""What the page says, and where it says it (the usability review of 2026-12-07).

Static checks on the templates and the view model: the status strip's words mean what the code
means, a message appears once and beside the button that caused it, and nothing shown to the owner
is a setting's key or an API argument.
"""
import os
import re

from helpers import Rig
from test_plugin import make_plugin, module  # noqa: F401  (module is a fixture)
from test_js import _function

ROOT = os.path.join(os.path.dirname(__file__), os.pardir, "octoprint_laserheightprobe")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as handle:
        return handle.read()


def tab():
    return _read("templates", "laserheightprobe_tab.jinja2")


def js():
    return _read("static", "js", "laserheightprobe.js")


def pane(name, upto):
    source = tab()
    return source[source.index(name + " -->"):source.index(upto + " -->")]


# -- the status strip (#28) ----------------------------------------------------------------------

def test_the_laser_chip_says_not_armed_never_safe():
    chips = _function(js(), "uiChips")
    assert '" mode, " + (self.uiDryRun() ? "dry run, " : "") + "not armed"' in chips
    assert '"No mode, not armed"' in chips and '", safe"' not in chips and 'value: "Safe"' not in chips
    assert "LightBurn can fire the laser now." in tab() and "LightBurn's burns fire" not in tab() + js()


def test_the_surface_chip_says_flat_when_no_height_map_is_loaded():
    # "Print mesh" read as if the printer were following its print mesh: with a laser fitted it follows none
    chips = _function(js(), "uiChips")
    assert '"Flat (no height map)"' in chips and "Print mesh" not in chips
    assert '"Follows the object map" : "Follows the bed map"' in chips
    assert "the head keeps one focus height over the whole bed" in chips


def test_the_ready_chip_agrees_with_the_ready_card():
    chips = _function(js(), "uiChips")
    assert '"Yes, " + toCheck + " to check"' in chips and 'level: self.uiReadyBad() ? "bad" : (toCheck ? "warn" : "ok")' in chips
    assert '"ready, " + warn + " to check"' in _function(js(), "uiReadySummary")


def test_the_lightburn_chip_does_not_show_the_other_computers_address():
    chips = _function(js(), "uiChips")
    assert '"From " + b.client' not in js() and 'b.client ? "LightBurn is connected"' in chips


def test_an_idle_purifier_does_not_show_why_it_last_stopped_as_if_it_were_now():
    chips = _function(js(), "uiChips")
    assert '"The air purifier is idle. It starts by itself during a burn."' in chips
    assert '"Idle" + (p.reason ? ". It last stopped because: " + p.reason : "")' in _function(js(), "purifierText")


def test_a_laser_that_will_not_fire_is_said_in_words_with_the_code_kept_for_a_bug_report(module, tmp_path):
    source = js()
    words = _function(source, "securityWords")
    assert '4: "it is not clipped onto the head"' in words and '"(code 0x"' in words.replace(" + ", "").replace('" (', '"(')
    assert "safety 0x" not in source and "(safety 0)" not in source
    p = make_plugin(module, Rig(), tmp_path)                 # the fake 10W lies in the bay: 0x4, tilted
    p._api_detect({})
    head = [c for c in p._ready_checks() if c["key"] == "head"][0]
    # (the sentence is the detection's own since the merge with upstream: it says how the module lies; the code is kept)
    assert head["text"] == ("The 10W is plugged in but not on the head: it is lying on its side (roll -86, pitch 2). "
                            "Fit it to the head (code 0x4), then press Detect.")


# -- the Probe pane (#22) --------------------------------------------------------------------------

def test_the_probe_pane_names_the_heights_by_their_labels_and_says_where_they_are():
    source = js()
    assert "Set Safe Z and Z floor first (Heights, further down this page)." in _function(source, "readyText")
    heights = _function(source, "heightsText")
    assert '{safe_z: "Safe Z", z_floor: "Z floor"}' in heights and "Not set yet: " not in source
    probe = pane("PROBE", "CALIBRATE")
    assert probe.index("Measure points") < probe.index("<h5>Heights</h5>")      # the card really is further down
    assert "the height of the step at which the probe touched" in source and "commanded Z of the step that tripped" not in source


# -- a message appears once, beside its button (#30) --------------------------------------------------

def test_each_message_shows_once_and_on_the_pane_whose_button_caused_it():
    source = tab()
    for name in ("dotMessage", "focusMessage", "mapMessage", "obstacleMessage", "uiRotaryCheck", "uiRotaryMeasure",
                 "uiRotaryDot", "closeupCalibMessage", "closeupMessage", "markersMessage", "purifierMessage", "laserMessage"):
        assert len(re.findall(r'data-bind="text: %s, visible: %s"' % (name, name), source)) == 1, name
    assert "text: focusMessage" in pane("BURN", "CAMERA") and "text: dotMessage" in pane("CAMERA", "SURFACE")
    assert "text: obstacleMessage" in pane("CAMERA", "SURFACE") and "text: mapMessage" in pane("SURFACE", "ROTARY")
    rotary = pane("ROTARY", "PROBE")
    for message, button in (("uiRotaryCheck", "uiRotaryVerify"), ("uiRotaryMeasure", "measureRotary"), ("uiRotaryDot", "uiRotaryDotCheck")):
        card = [c for c in rotary.split('<div class="lhp-card">') if "click: %s" % button in c]
        assert len(card) == 1 and "text: %s," % message in card[0], message
    view = js()
    for function, message in (("dotFocus", "focusMessage"), ("uiFlatStart", "focusMessage"), ("dotMap", "mapMessage"),
                              ("mapBed", "mapMessage"), ("dotCalibrate", "closeupCalibMessage"), ("dotMeasure", "dotMessage"),
                              ("obstacleMark", "obstacleMessage"), ("obstacleClear", "obstacleMessage"),
                              ("measureRotary", "uiRotaryMeasure"), ("uiRotaryDotCheck", "uiRotaryDot")):
        body = _function(view, function)
        assert "fail(self.%s)" % message in body, (function, message)
    assert "headSwapMessage" not in _function(view, "obstacleClear") + _function(view, "obstacleMark")
    assert "laserMessage" not in _function(view, "measureRotary") + _function(view, "detect")


def test_a_failed_detect_shows_under_the_strip_and_in_the_control_panel():
    detect = _function(js(), "detect")
    assert 'var text = "Detect failed: " + errorText(response);' in detect
    assert "self.error(text);" in detect and "self.panelError(text);" in detect


def test_the_camera_calibrations_message_stays_in_view_from_every_step():
    source = tab()
    assert ('<p class="lhp-msg lhp-msg-stay" role="status" aria-live="polite" data-bind="text: closeupCalibMessage, '
            'visible: closeupCalibMessage"></p>') in source
    css = _read("static", "css", "laserheightprobe.css")
    rule = re.search(r"\.lhp \.lhp-msg-stay \{([^}]*)\}", css).group(1)
    assert "position: sticky" in rule and "bottom: 0" in rule


# -- the camera in LightBurn (#34) ---------------------------------------------------------------------

def test_the_lightburn_camera_card_does_not_claim_a_camera_is_already_set_up():
    camera = re.sub(r"\s+", " ", pane("CAMERA", "SURFACE"))
    assert "already set up" not in camera
    assert 'If you ran the sync tool from the README\'s "Keep LightBurn in sync", a camera called "10W close-up" is already in LightBurn' in camera
    assert "the address your browser used to reach OctoPrint" in camera and "use the address that works from there" in camera


# -- the worst strings ---------------------------------------------------------------------------------

def test_nothing_the_owner_reads_is_a_settings_key_or_an_api_argument(module, tmp_path):
    from lhp_pkg import grbl_bridge
    source = tab() + _read("templates", "laserheightprobe_control.jinja2")
    words = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", source))
    for jargon in ("pin minus beam", "in printer coordinates", "A Z lost in the swap", "never a button here", "Check the sign once",
                   "M2002 S1"):
        assert jargon not in words, jargon
    for said in ("One point per line: X and Y where the laser should measure, as OctoPrint's Control tab shows them.",
                 "Check the direction once. A positive number here means that spot is higher than your focus point.",
                 "The ladder burns, so OctoBurn never starts it for you: you upload the file to OctoPrint and press Print yourself.",
                 "Where the probe's pin is, measured from this module's beam:",
                 "If the head lost its height during the swap, it shows here:"):
        assert said in words, said
    p = make_plugin(module, Rig(), tmp_path)
    try:
        p._api_bridge_mode(dict(mode="flat", height=0))
    except ValueError as exception:
        assert "bridge_enabled" not in str(exception) and "Answer as a GRBL laser for LightBurn" in str(exception)
    p._grbl = grbl_bridge.Bridge(None)
    armed = [c for c in p._ready_checks() if c["key"] == "armed"]
    assert armed == []                                        # nothing armed here; the words are checked in the source
    assert "The laser is armed: LightBurn can fire the laser now." in _read("__init__.py")


def test_a_work_origin_is_named_with_what_clears_it(module):
    text = module._work_origin((1.0, 2.0, -3.0))
    assert text == ("the printer has a work origin set (a work offset of X+1.00 Y+2.00 Z-3.00; the touchscreen often leaves "
                    "one): home the machine from OctoPrint (G28) to clear it, then try again")
    source = _read("__init__.py")
    # two routines that move the head, and the focus ladder file (which is refused when an origin is known)
    assert source.count("raise ValueError(_work_origin(shift))") == 3 and "WorkOffsetError(_work_origin(shift), shift)" in source and "a work offset is in force (X%+.2f Y%+.2f Z%+.2f): home with G28" not in source


# -- one name per button (#23) ---------------------------------------------------------------------------
# What a message or the documentation called it, against what the button says. The button's label won.
#
#   "Use as bed"                                   -> Use last result as bed        (Control tab panel)
#   "Load map", "Load height map", "Load into printer" -> Load into the printer     (Surface)
#   "Test probe wiring"                            -> Test the wiring               (Probe, Probe hardware)
#   "Set probe to open-drain"                      -> Set the probe to open-drain   (Probe, Probe hardware)
#   "Take overview"                                -> Overview                      (Camera)
#   "Calibrate the close-up camera" (a section)    -> the Calibrate pane's card "Close-up camera and red dot"
#   "press Measure", "run the rotary routine"      -> Measure a new object / Measure again  (Rotary)
#   "the setup box on the Probe tab"               -> the "Ready to measure" tick box       (Probe)
#   "the tab's calibration section"                -> Calibrate, Focus offset, step 3
OLD_NAMES = ("Use as bed", "Load map", "Load height map", "Load into printer**", "Test probe wiring", "Set probe to open-drain",
             "Take overview", "Calibrate the close-up camera", "press Measure\"", "press Measure ", "the rotary routine again",
             "the rotary routine first", "setup box", "the tab's calibration section")
BUTTONS = ("Use last result as bed", "Load into the printer", "Test the wiring", "Set the probe to open-drain", "Overview",
           "Measure a new object", "Measure again", "Has the rotary moved?", "Restore print mesh", "Back to the bed map",
           "Solve the lens", "Use this calibration", "Line the camera up with the laser", "Find sheet markers")


def test_every_button_has_one_name_in_the_page_the_messages_and_the_documents():
    templates = "".join(_read("templates", name) for name in sorted(os.listdir(os.path.join(ROOT, "templates"))))
    labels = set(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip()
                 for text in re.findall(r"<button\b[^>]*>(.*?)</button>", templates, re.S))
    for button in BUTTONS:
        assert button in labels, button
    assert "<strong>Ready to measure:</strong>" in templates and 'Tick "Ready to measure" on the Probe tab first' in templates
    assert "<summary><i class=\"fas fa-camera\"></i> Close-up camera and red dot" in templates
    spoken = [templates, js()]
    spoken += [_read(name) for name in sorted(os.listdir(ROOT)) if name.endswith(".py")]
    for name in ("README.md", os.path.join("docs", "USER_GUIDE.md")):
        with open(os.path.join(ROOT, os.pardir, name)) as handle:
            spoken.append(handle.read())
    everything = "\n".join(spoken)
    for old in OLD_NAMES:
        assert old not in everything, old
    # the messages that send the owner to a button name it as the button does
    source = _read("__init__.py")
    assert source.count('Rotary tab, \\"Measure a new object\\"') == 3 and source.count('Rotary tab, \\"Measure again\\"') == 2
    assert 'press \\"Measure a new object\\" (Rotary tab)' in source
    assert source.count("Load into the printer") >= 2 and "Calibrate tab, Close-up camera and red dot, step 4" in source


def test_every_pointer_to_a_settings_group_names_a_group_the_settings_page_has():
    page = _read("templates", "laserheightprobe_settings.jinja2")
    groups = [re.sub(r"\s*\(.*\)$", "", g).strip() for g in re.findall(r"<h4>(.*?)</h4>", page)]
    assert "The bed and the laser module" in groups and "Probe board" in groups
    spoken = [_read("templates", name) for name in sorted(os.listdir(os.path.join(ROOT, "templates")))] + [js()]
    spoken += [_read(name) for name in sorted(os.listdir(ROOT)) if name.endswith(".py")]
    for name in ("README.md", os.path.join("docs", "USER_GUIDE.md"), os.path.join("docs", "TROUBLESHOOTING.md"),
                 os.path.join("docs", "CALIBRATION.md"), os.path.join("docs", "FIRST_SETUP.md")):
        with open(os.path.join(ROOT, os.pardir, name)) as handle:
            spoken.append(handle.read())
    # one line of text however it is split: Python's adjacent strings, HTML entities, line breaks
    text = re.sub(r"\s+", " ", re.sub(r"\"\s*\n\s*\"", "", "\n".join(spoken)).replace("&gt;", ">"))
    pointers = re.findall(r"Settings > OctoBurn > ([^.,;)\"]+)", text)
    assert len(pointers) >= 8
    for pointer in pointers:
        assert any(pointer.startswith(group) for group in groups), pointer


def test_a_refusal_names_the_box_or_the_question_the_owner_answers_never_an_api_argument(module, tmp_path):
    source = _read("__init__.py")
    messages = re.findall(r'raise ValueError\((.*?)\)\n', source, re.S)
    for message in messages:
        assert not re.search(r"\(\w+: (true|false)\)", message), message
    # the box the calibration refusals name is the box on the page
    label = re.search(r'checked: closeupCalibClear">(.*?)</label>', tab(), re.S).group(1)
    assert re.sub(r"\s+", " ", label).strip().startswith(module.CALIB_CLEAR_BOX + ":")
    p, _, _ = __import__("test_closeup_plugin").ready(module, tmp_path)
    for refused in (lambda: p._api_closeup_calib_capture(dict(stage="board")), lambda: p._api_dot_calibrate(dict(x=1, y=1))):
        try:
            refused()
        except ValueError as exception:
            assert 'tick "%s"' % module.CALIB_CLEAR_BOX in str(exception) and "clear:" not in str(exception)
        else:
            raise AssertionError("not refused")
