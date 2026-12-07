"""Static guards on the Filament card (the Printing pane of the tab) and its part of the view model."""
import os
import re

from lhp_pkg import filament as f

ROOT = os.path.join(os.path.dirname(__file__), os.pardir, "octoprint_laserheightprobe")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as handle:
        return handle.read()


def _card():
    source = _read("templates", "laserheightprobe_tab.jinja2")
    return source[source.index("<!-- filament card (filament.py): begin -->"):source.index("<!-- filament card: end -->")]


def _block():
    source = _read("static", "js", "laserheightprobe.js")
    return source[source.index("// -- 3D printing: filament run-out (filament.py)"):source.index("// -- end of the filament block")]


def test_the_printing_pane_is_there_with_any_head_and_marked_for_the_merge():
    template = _read("templates", "laserheightprobe_tab.jinja2")
    pane = template.index("<!-- printing pane: merge with the bed-mesh card -->")
    assert template.index("data-bind=\"visible: uiShow('printing')\"") > pane
    assert template.index("<!-- filament card (filament.py): begin -->") > pane
    assert "<!-- ko if: uiTabs().length -->" in template            # the pills show without a laser too
    js = _read("static", "js", "laserheightprobe.js")
    tabs = js[js.index("self.uiTabs = ko.pureComputed"):js.index("self.uiActive = ko.pureComputed")]
    laser_only = tabs[tabs.index("if (self.isLaser()) {"):tabs.index("}", tabs.index("uiHasCamera"))]
    assert "printing" not in laser_only and 'ids.push("printing");' in tabs
    assert 'printing: {label: "Printing"' in js


def test_every_number_on_the_card_has_the_range_the_server_checks():
    card = _card()
    fields = re.findall(r'<input type="number"([^>]*)data-bind="value: filForm\.(\w+)"', card)
    assert {key for _, key in fields} == set(f.RANGES)
    for attributes, key in fields:
        low, high = f.RANGES[key]
        found = dict(re.findall(r'(min|max|step)="([^"]+)"', attributes))
        assert set(found) == {"min", "max", "step"}, key
        assert (float(found["min"]), float(found["max"])) == (float(low), float(high)), key
        assert float(found["step"]) > 0, key
    # ... and says its unit and range in words next to it
    for unit in ("mm", "mm/min", " C ", " s ", "minutes"):
        assert unit in card
    assert set(re.findall(r'<option value="(\w+)">', card)) == set(f.WORDS)


def test_every_button_that_moves_or_heats_is_off_with_its_reason_shown():
    card = _card()
    for what, click in (("change", "filChange"), ("unload", "filUnload"), ("load", "filLoad"), ("purge", "filPurge"),
                        ("resume", "filResume")):
        assert 'data-bind="click: %s, enable: filCan(\'%s\')"' % (click, what) in card, what
        assert "text: filWhy('%s'), visible: filWhy('%s')" % (what, what) in card, what
    for help_text in ("filChangeHelp", "filUnloadHelp", "filLoadHelp", "filPurgeHelp", "filResumeHelp"):
        assert 'data-bind="text: %s"' % help_text in card           # one line on what will move or heat
    assert "enable: filCan('learn')" in card and "enable: filCan('timing')" in card
    block = _block()
    can = block[block.index("self.filCan = function"):block.index("self.filServerNote")]
    assert "self.filWhy(what) === \"\"" in can and "!self.filBusy()" in can
    why = block[block.index("self.filWhy = function"):block.index("self.filCan = function")]
    assert "self.canProbe()" in why and "fil().why" in why         # the server's reason, and the permission


def test_the_card_says_it_is_off_until_three_things_are_measured():
    card = re.sub(r"\s+", " ", _card())
    assert "It is off until you switch it on, because three things about your machine have to be measured first" in card
    for check, button in (("polarity", "Filament is loaded now"), ("polls", "Time 20 readings"), ("lengths", None)):
        assert "filCheckCss('%s')" % check in card
        if button:
            assert button in card
    assert "I have measured the load and unload lengths" in card
    assert "not yet tried on a machine" in card                     # the touchscreen's own buttons


def test_the_view_model_calls_exactly_the_filament_commands_the_server_has():
    called = set(re.findall(r'filDo\("(filament_\w+)"', _block()))
    init = _read("__init__.py")
    block = init[init.index("COMMAND_PERMISSIONS = dict(COMMAND_PERMISSIONS, filament_change"):]
    served = set(re.findall(r'(filament_\w+)="PROBE"', block[:block.index(")")]))
    assert called == served and len(served) == 9
    for name in served:
        assert "def _api_%s(self, data):" % name in init


def test_the_polled_status_never_overwrites_what_is_typed_into_the_cards_form():
    js = _read("static", "js", "laserheightprobe.js")
    state = js[js.index("function applyState(data) {"):js.index("self.refresh = function")]
    assert "put(self.filament, data.filament || null);" in state and "filForm" not in state
    block = _block()
    loader = block[block.index("self.filament.subscribe"):block.index("self.filKnown")]
    assert "filFormLoaded" in loader and "if (!f || !f.settings || filFormLoaded) return;" in loader
    # shown again only where it is declared, after a save and after learning the polarity
    assert block.count("filFormLoaded = false;") == 3


def test_a_pushed_filament_message_pops_up_and_the_status_is_read_again():
    js = _read("static", "js", "laserheightprobe.js")
    handler = js[js.index("self.onDataUpdaterPluginMessage = function"):]
    assert handler.index('data.type === "filament"') < handler.index('data.type === "started"')
    message = _block()
    message = message[message.index("self.filMessage = function"):]
    assert "new PNotify" in message and "self.refreshStatus()" in message and 'hide: data.level === "success"' in message


def test_the_filament_code_in_the_plugin_class_is_one_block_plus_marked_lines():
    init = _read("__init__.py")
    start = init.index("# -- 3D printing: filament run-out (filament.py)")
    end = init.index("# -- end of the filament block")
    outside = init[:start] + init[init.index("\n", end):]
    lines = [line for line in outside.splitlines() if "filament" in line.lower()]
    stray = [line for line in lines if "# filament:" not in line and "import filament as filament_mod" not in line
             and "paused for a filament" not in line and "change (filament.py)" not in line]   # the module's docstring
    assert stray == []
    assert len([line for line in lines if "# filament:" in line]) == 10
