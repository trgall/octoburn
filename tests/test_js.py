# coding=utf-8
"""Static guards on the view model JS, which has no test harness of its own.

2026-11-16: `self.tapTest` was first a ko.observable (the tap-test setting) and then
reassigned to the button's function. Loading the settings called `self.tapTest(value)`, which
STARTED a tap test on every status refresh, so an unreachable ESP produced a stream of failed
runs. A name may be an observable or a function, never both.
"""
import os
import re

JS = os.path.join(os.path.dirname(__file__), os.pardir, "octoprint_laserheightprobe", "static",
                  "js", "laserheightprobe.js")


def _source():
    with open(JS) as handle:
        return handle.read()


def test_no_name_is_both_an_observable_and_a_function():
    source = _source()
    observables = set(re.findall(r"self\.(\w+)\s*=\s*ko\.(?:observable|observableArray|pureComputed|computed)\b",
                                 source))
    functions = set(re.findall(r"self\.(\w+)\s*=\s*function\b", source))
    assert observables & functions == set()


def test_no_view_model_member_is_assigned_twice_at_construction():
    # Members created with ko.* or function must be created once; plain values may change.
    source = _source()
    names = re.findall(r"self\.(\w+)\s*=\s*(?:ko\.\w+|function)\b", source)
    duplicates = sorted(set(n for n in names if names.count(n) > 1))
    assert duplicates == []


# -- the status keeps itself up to date (2026-12-07) ---------------------------------------------------
# The page used to read the status on load and after its own buttons only: a laser armed from
# another browser, an arm that ran out or a door that opened did not show until the next click.

def _function(source, name):
    """The body of `function name(...) {` or `self.name = function (...) {`, by matching braces."""
    match = re.search(r"(?:function\s+%s\s*\([^)]*\)|self\.%s\s*=\s*(?:ko\.pureComputed\()?function\s*\([^)]*\))\s*\{"
                      % (name, name), source)
    assert match, name
    depth, i = 1, match.end()
    while depth:
        depth += {"{": 1, "}": -1}.get(source[i], 0)
        i += 1
    return source[match.end():i - 1]


def test_the_status_is_asked_for_every_few_seconds_while_it_can_be_seen():
    source = _source()
    period = int(re.search(r"STATUS_POLL_MS\s*=\s*(\d+)", source).group(1))
    assert 2000 <= period <= 3000
    assert "window.setInterval(statusPoll, STATUS_POLL_MS)" in _function(source, "onAllBound")
    assert re.sub(r"\s+", " ", _function(source, "statusPoll")).strip() == "if (statusShown()) self.refreshStatus();"
    shown = _function(source, "statusShown")
    assert "document.hidden" in shown                          # a hidden browser tab asks nothing
    for place in ("#laserheightprobe_tab", "#laserheightprobe_control", "#laserheightprobe_state"):
        assert place in shown, place                           # the tab, the Control tab's panel, the sidebar
    assert ":visible" in shown


def test_a_status_request_still_out_is_waited_for_and_never_stacked():
    body = _function(_source(), "refreshStatus")
    guard, ask, release = body.index("if (statusBusy) return;"), body.index("simpleApiGet"), body.index("statusBusy = false")
    assert guard < body.index("statusBusy = true") < ask < release
    assert ".always(function () { statusBusy = false; })" in body     # released on a failure too
    assert "timeout: STATUS_TIMEOUT_MS" in body                # an answer that never comes ends, and the next is asked


def test_an_older_answer_never_replaces_a_newer_one():
    """A poll sent just before Arm and answered just after the refresh that followed it would flick
    "armed" back to "safe" until the next poll."""
    source = _source()
    assert "if (seq < statusApplied) return false;" in _function(source, "statusNewer")
    for name in ("refresh", "refreshStatus"):
        body = _function(source, name)
        assert body.index("var seq = ++statusSeq;") < body.index("simpleApiGet") < body.index("statusNewer(seq)"), name
        assert body.index("statusNewer(seq)") < body.index("applyState(data)"), name


def test_the_poll_asks_for_the_light_status_and_copies_in_nothing_the_user_types():
    source = _source()
    poll = _function(source, "refreshStatus")
    assert "simpleApiGet(PLUGIN, {data: {light: 1}" in poll and "applyState(data)" in poll
    state = _function(source, "applyState")
    typed = ("pointsText", "safeZInput", "zFloorInput", "calibX", "calibY", "selectedModule", "datumText", "dxInput",
             "dyInput", "laserFocusZ", "touchZ", "typedOffset", "closeupHeight", "closeupStandoff", "hereHeight",
             "closeupCalibPaper", "closeupCalibBoard")
    for name in typed + ("log", "error", "panelError", "laserMessage"):
        assert not re.search(r"self\.%s\(" % name, state), name
    assert "applyState(data)" in _function(source, "refresh")  # the full refresh shows the same state


def test_lists_are_redrawn_only_when_the_polled_status_changed():
    """A checklist drawn again every 2.5 s under the mouse loses the click on its Detect button."""
    source = _source()
    state = _function(source, "applyState")
    for name in ("uiReady", "bridge", "detected", "doorInfo", "purifierInfo", "heightMap", "rotary"):
        assert "put(self.%s," % name in state, name
    assert "JSON.stringify(target()) !== JSON.stringify(value)" in _function(source, "put")
    assert "self.uiChips.equalityComparer" in source


def test_the_arm_time_counts_down_in_the_browser_between_answers():
    source = _source()
    assert "window.setInterval(statusClock, 1000)" in _function(source, "onAllBound")
    assert "self.uiNow(now)" in _function(source, "statusClock")
    left = _function(source, "uiArmLeft")
    assert "self.uiNow()" in left and "self.uiArmUntil()" in left
    assert "self.uiArmLeft()" in _function(source, "uiArmClock")
    assert "self.uiArmClock()" in _function(source, "uiArmedText") and "self.uiArmClock()" in _function(source, "uiArmedChip")
    assert "laser_seconds_left" not in _function(source, "uiArmedText")      # not the number as last received
    assert "self.refreshStatus()" in _function(source, "statusClock")      # at once when the time has run out


def test_ten_seconds_without_an_answer_shows_status_unknown_not_the_last_known_safe():
    source = _source()
    assert int(re.search(r"STATUS_UNKNOWN_MS\s*=\s*(\d+)", source).group(1)) == 10000
    assert "self.uiStatusUnknown(now - statusFresh > STATUS_UNKNOWN_MS)" in _function(source, "statusClock")
    assert "self.uiStatusUnknown(false)" in _function(source, "statusAnswered")
    chips = _function(source, "uiChips")
    assert chips.index("self.uiStatusUnknown()") < chips.index('"No mode, not armed"') and "Unknown" in chips
    assert '"Safe"' not in chips and '", safe"' not in chips        # "safe" beside a laser invites misreading: it says "not armed"


def test_the_status_is_read_again_when_the_server_reports_a_door_or_a_detection():
    body = _function(_source(), "onDataUpdaterPluginMessage")
    for kind in ("detected", "refused"):
        block = body[body.index('data.type === "%s"' % kind):]
        assert "self.refreshStatus()" in block[:block.index("return;")], kind


def test_refusals_pop_up_under_the_title_the_server_sends():
    source = _source()
    assert 'title: "Laser fitted"' not in source
    assert 'notify(data.title, data.message, "error", false)' in _function(source, "onDataUpdaterPluginMessage")
    assert 'title || "OctoBurn"' in _function(source, "notify")


def test_a_stop_that_does_not_get_through_says_so():
    stop = _function(_source(), "abort")
    assert ".fail(" in stop and "Stop did not get through" in stop and "notify(" in stop


def test_the_run_bar_has_a_name_for_every_job_the_server_starts():
    root = os.path.join(os.path.dirname(JS), os.pardir, os.pardir)
    with open(os.path.join(root, "__init__.py")) as handle:
        server = handle.read()
    modes = set(re.findall(r'self\._start\([^\n]*?,\s*"(\w+)"', server))
    modes |= set(re.findall(r'type="started",\s*mode="(\w+)"', server))
    assert {"job", "here", "tap", "calibrate", "rotary", "closeup", "closeup_calib", "markers"} <= modes
    names = set(re.findall(r"(\w+):\s*\"", _function(_source(), "uiRunTitle")))
    assert modes - names == set()                              # none falls back to "Working"


def test_the_bridges_alarm_is_read_from_the_status():
    source = _source()
    alarm = _function(source, "uiAlarm")
    assert 'b.state !== "Alarm"' in alarm and "b.alarm" in alarm
    assert "self.uiAlarm()" in _function(source, "uiChips")


def test_the_one_line_state_never_says_safe_while_the_status_is_unknown():
    state = _function(_source(), "uiState")
    assert state.index("self.uiStatusUnknown()") < state.index("Laser safe") and "status unknown" in state


def test_a_disarm_that_does_not_get_through_says_so_wherever_it_was_pressed():
    disarm = _function(_source(), "uiDisarm")
    assert ".fail(" in disarm and "NOT disarmed" in disarm and "notify(" in disarm


# -- pop-ups never show a message as markup (2026-12-07) -----------------------------------------------
# PNotify renders its title and text as HTML. A refusal quotes the refused G-code line in full, and a
# failure message can carry text from the printer or a file name.

ATTACK = 'refused "M104 S200 <img src=x onerror=alert(1)>" & <script>alert(2)</script>'


def test_every_pop_up_goes_through_the_one_function_that_escapes_it():
    source = _source()
    assert source.count("new PNotify(") == 1
    body = _function(source, "notify")
    assert "new PNotify(" in body
    assert "title: escapeHtml(" in body and "text: escapeHtml(text)" in body


def test_nothing_in_the_page_writes_text_as_html():
    source = _source()
    for sink in ("innerHTML", "outerHTML", ".html(", "insertAdjacentHTML", "document.write", "$('<", '$("<'):
        assert sink not in source, sink
    templates = os.path.join(os.path.dirname(JS), os.pardir, os.pardir, "templates")
    for name in sorted(os.listdir(templates)):
        with open(os.path.join(templates, name)) as handle:
            text = handle.read()
        assert not re.search(r"\bhtml\s*:", text), name       # Knockout's html binding
        assert "|safe" not in text.replace(" ", ""), name


def _run_in_node(script):
    import shutil
    import subprocess
    node = shutil.which("node") or shutil.which("nodejs")
    if node is None:
        import pytest
        pytest.skip("node is not installed: the page's own code cannot be run here")
    done = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_a_message_with_markup_reaches_the_pop_up_escaped():
    """The page's own message handler, run in node with a recording PNotify: a refusal, a failure
    and a stop that did not get through, each carrying an <img onerror> and a <script>."""
    import json
    source = _source()
    script = """
        var notes = [];
        function PNotify(options) { notes.push(options); }
        var PLUGIN = "laserheightprobe";
        function escapeHtml(text) { %(escape)s }
        function notify(title, text, type, hide) { %(notify)s }
        function stamp(text) { return text; }
        function errorText(response) { return response.responseJSON.error; }
        var self = new Proxy({}, {get: function (target, key) { return key in target ? target[key] : function () {}; }});
        function command() { return {fail: function (f) { f({responseJSON: {error: ATTACK}}); }}; }
        var ATTACK = %(attack)s;
        self.onDataUpdaterPluginMessage = function (plugin, data) { %(handler)s };
        self.abort = function () { %(abort)s };
        self.onDataUpdaterPluginMessage(PLUGIN, {type: "refused", title: ATTACK, message: ATTACK});
        self.onDataUpdaterPluginMessage(PLUGIN, {type: "failed", mode: "job", message: ATTACK});
        self.onDataUpdaterPluginMessage(PLUGIN, {type: "aborted", mode: "job", message: ATTACK});
        self.abort();
        console.log(JSON.stringify(notes));
    """ % dict(escape=_function(source, "escapeHtml"), notify=_function(source, "notify"), attack=json.dumps(ATTACK),
               handler=_function(source, "onDataUpdaterPluginMessage"), abort=_function(source, "abort"))
    notes = json.loads(_run_in_node(script))
    assert len(notes) == 4
    for note in notes:
        for part in (note["title"], note["text"]):
            assert "<" not in part and ">" not in part, part
        assert "&lt;img src=x onerror=alert(1)&gt;" in note["text"] and "&amp; &lt;script&gt;" in note["text"]
        assert "&quot;M104 S200" in note["text"]
    assert notes[0]["title"].startswith("refused &quot;M104")   # the server's title is escaped too
    assert notes[1]["title"] == "OctoBurn"
