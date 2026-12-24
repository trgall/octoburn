# coding=utf-8
"""Static guards on the Knockout templates.

2026-11-17: the Probe here panel had `<!-- ko if -->` comments directly inside a <table>
around its <tr> rows. The browser's parser wraps the rows in an implied <tbody>, the closing
comment lands inside it and the opening one does not, and Knockout throws "Cannot find closing
comment tag" the moment a result appears. Rows inside an explicit <tbody> keep both comments
together.
"""
import glob
import os
import re

TEMPLATES = os.path.join(os.path.dirname(__file__), os.pardir, "octoprint_laserheightprobe", "templates")


def test_no_knockout_comment_sits_directly_in_a_table():
    bad = []
    for path in glob.glob(os.path.join(TEMPLATES, "*.jinja2")):
        with open(path) as handle:
            source = handle.read()
        for table in re.findall(r"<table\b.*?</table>", source, re.S):
            outside = re.sub(r"<(thead|tbody|tfoot)\b.*?</\1>", "", table, flags=re.S)
            if "<!-- ko" in outside or "<!-- /ko" in outside:
                bad.append(os.path.basename(path))
    assert bad == []


def test_knockout_comments_balance():
    for path in glob.glob(os.path.join(TEMPLATES, "*.jinja2")):
        with open(path) as handle:
            source = handle.read()
        assert len(re.findall(r"<!--\s*ko\b", source)) == len(re.findall(r"<!--\s*/ko\s*-->", source)), path


def test_every_name_a_binding_uses_exists():
    """A mistyped name in a data-bind stops Knockout binding the rest of the tab (nothing in the
    browser after it works). Every identifier must be a view model member, or a field of the item
    a foreach/with block binds (listed here), or JavaScript."""
    import os
    import re
    root = os.path.join(os.path.dirname(__file__), "..", "octoprint_laserheightprobe")
    js = open(os.path.join(root, "static", "js", "laserheightprobe.js")).read()
    members = set(re.findall(r"self\.([A-Za-z_][A-Za-z0-9_]*)\s*=", js))
    item_fields = {
        # foreach: rows / hereRows (results.table rows)
        "index", "x", "y", "z", "failed", "is_datum", "is_reference", "spread", "n", "taken", "height",
        "focus", "lightburn",
        # with: heightMap
        "points", "module", "source", "base", "range", "slope_deg", "worst", "rms", "tolerance", "warnings",
        # foreach: meshRows cells; uiChips; uiTabs; plan tiles; obstacles
        "text", "colour", "title", "label", "icon", "level", "value", "id", "view_lb", "box", "tone", "fix", "key",
        # foreach: burnRows (Recent burns)
        "src", "when", "detail", "status",
        # foreach: guideLevels and their steps (the Setup page)
        "name", "what", "progress", "steps", "state", "word", "why", "hasGo", "where", "needsText", "tickId",
        "tickLabel", "tickDone", "tickDate",
        # foreach: ladderRows (the focus ladder's table)
        "offsetText", "zText", "yText", "lengthText", "expected",
        # foreach: slopeRows (the bed slope's readings)
        "xText", "missText", "used", "usedText",
        # foreach: screenRows and screenPoints (the Touchscreen card)
        "screen", "octoburn", "verdict", "corner", "theirs", "ours", "px", "mm",
        # foreach: jobStrip and its bands; jobOpen; jobPlans; objLibrary (the Job pane, saved objects)
        "bands", "done", "total", "css", "note", "change",                  # (and name and state, listed above)
    }
    javascript = {"function", "return", "true", "false", "null", "undefined", "typeof", "new", "this", "var",
                  "Math", "String", "Number", "parseFloat", "parseInt", "window", "document", "event"}
    bad = []
    for name in ("laserheightprobe_tab.jinja2", "laserheightprobe_control.jinja2", "laserheightprobe_sidebar.jinja2"):
        source = open(os.path.join(root, "templates", name)).read()
        bindings = re.findall(r'data-bind="([^"]*)"', source) + re.findall(r"<!--\s*ko\s+(.*?)-->", source)
        for binding in bindings:
            code = re.sub(r"'(?:\\.|[^'])*'", "''", binding)          # drop string literals
            for match in re.finditer(r"(?<![\w.$])([A-Za-z_][A-Za-z0-9_]*)(\s*:)?", code):
                word, colon = match.group(1), match.group(2)
                if colon and not code[match.end():].startswith(":"):
                    continue                                         # a binding name or object key
                if word in members or word in item_fields or word in javascript:
                    continue
                bad.append("%s: %s in %r" % (name, word, binding[:80]))
    assert bad == []


def _template(name):
    with open(os.path.join(TEMPLATES, name)) as handle:
        return handle.read()


def _tags(source, tag="button"):
    """(the tag's data-bind, its text) for every <tag ...>...</tag> that has a data-bind."""
    found = re.findall(r'<%s\b[^>]*?data-bind="([^"]*)"[^>]*>(.*?)</%s>' % (tag, tag), source, re.S)
    return [(bind, re.sub(r"<[^>]+>|\s+", " ", text).strip()) for bind, text in found]


def test_disarm_and_stop_are_never_greyed_out():
    """Whatever the page believes is running: its belief may be out of date."""
    seen = 0
    for name in ("laserheightprobe_tab.jinja2", "laserheightprobe_control.jinja2", "laserheightprobe_sidebar.jinja2"):
        for bind, text in _tags(_template(name)):
            if re.search(r"click:\s*(uiDisarm|abort)\b", bind):
                seen += 1
                assert "enable" not in bind and "disable" not in bind and "visible" not in bind, (name, text, bind)
    assert seen >= 6          # Disarm: the bar, the Laser card, the sidebar, the panel; Stop: two bars and the panel


def test_the_sidebar_and_the_control_tab_panel_show_the_laser_state_with_a_disarm_button():
    """The OctoBurn tab sits in OctoPrint's overflow menu: "is the laser armed?" must be answered
    on every tab, in words and an icon, not by colour alone."""
    for name in ("laserheightprobe_sidebar.jinja2", "laserheightprobe_control.jinja2"):
        source = _template(name)
        block = source[source.index('class="lhp-state"'):]
        block = block[:block.index("laserheightprobe_sidebar_slot" if "sidebar" in name else "laserheightprobe-status")]
        armed = re.search(r'<div class="lhp-state-armed"[^>]*data-bind="visible: uiArmed">(.*?)</div>', block, re.S).group(1)
        assert "LASER ARMED" in armed and "fa-exclamation-triangle" in armed and "text: uiArmClock" in armed, name
        assert ("click: uiDisarm", "Disarm") in [(b.split(",")[0], t) for b, t in _tags(armed)], name
        assert "fa-power-off" in armed, name
        for binding in ("visible: !uiArmed()", "text: uiState().text", "text: uiDoorText", "visible: uiAlarm",
                        "text: uiAlarm", "uiStatusUnknown()"):
            assert binding in block, (name, binding)
    assert 'id="laserheightprobe_state"' in _template("laserheightprobe_sidebar.jinja2")
    assert "visible: !uiPanelInSidebar()" in _template("laserheightprobe_control.jinja2")      # never twice in the sidebar


def test_the_tab_shows_the_alarm_with_its_reason_and_the_ways_to_clear_it():
    source = _template("laserheightprobe_tab.jinja2")
    bar = re.search(r'<div class="lhp-bar lhp-bar-alarm"[^>]*data-bind="visible: uiAlarm">(.*?)</div>', source, re.S).group(1)
    text = re.sub(r"\s+", " ", bar)
    assert 'data-bind="text: uiAlarm"' in text
    for way in ("Stop in LightBurn", "reconnect LightBurn", "set the mode again", "Arming the laser does not clear it"):
        assert way in text, way
    unknown = re.search(r'<div class="lhp-bar lhp-bar-unknown"[^>]*data-bind="visible: uiStatusUnknown">(.*?)</div>',
                        source, re.S).group(1)
    assert "Status unknown" in unknown and "may be armed" in unknown


def test_the_camera_pane_asks_for_no_image_before_there_is_one():
    """Before the first overview the preview does not exist: no <img> (so no request), no drawing
    area stretched over nothing, and a line saying what to press."""
    source = _template("laserheightprobe_tab.jinja2")
    image = source.index("attr: {src: closeupSrc}")
    opened = source.rindex("<!-- ko if: closeupImage -->", 0, image)
    closed = source.index("<!-- /ko -->", source.index("</svg>", image))
    inside = source[opened:closed]
    assert "<svg" in inside and "closeupDragStart" in inside            # the drawing area comes with the photo
    assert inside.count("<!-- ko") == inside.count("<!-- /ko") + 1      # ... and that is the block it closes
    assert source.count("closeupSrc") == 1 and "closeup_preview" not in source
    empty = source[source.index("<!-- ko if: closeupImage() === false -->"):opened]
    assert "No overview yet" in empty and "Overview" in empty and "<img" not in empty
    assert 'alt="Photo of the bed from above"' in inside


def test_controls_that_would_disturb_a_running_job_wait_for_it():
    """What each does while a routine runs: Pointer on and the purifier test send their own lines
    through the printer; Read asks the probe board the job is using; a new focus offset changes the
    numbers the job's results are shown with; the board and its thickness are what Solve sends."""
    source = _template("laserheightprobe_tab.jinja2")
    buttons = _tags(source)

    def binds(text, click):
        found = [b for b, t in buttons if t == text and ("click: " + click) in b]
        assert found, (text, click)
        return found
    for text, click in (("Pointer on", "function () { bridgePointer(true); }"), ("Test (5 s)", "purifierTest"),
                        ("Clear the list", "burnClear"), ("Read", "readProbe"), ("Save offset", "saveFromFocus"),
                        ("Save offset", "saveFromTouch"), ("Save offset", "saveTyped"), ("Clear", "clearOffset")):
        for bind in binds(text, click):
            assert "!running()" in bind, (text, bind)
    for field in ("value: closeupCalibBoard", "value: closeupCalibPaper", "checked: closeupCalibRefine"):
        assert re.search(r'data-bind="%s, enable: !running\(\)"' % re.escape(field), source), field
    # switching things off is never held back by a job
    for text, click in (("Pointer off", "function () { bridgePointer(false); }"), ("Stop the purifier", "purifierStop"),
                        ("Off", "function () { bridgeMode('off'); }")):
        for bind in binds(text, click):
            assert "running" not in bind, (text, bind)
