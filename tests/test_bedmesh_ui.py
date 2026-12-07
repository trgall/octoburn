# coding=utf-8
"""Static guards on the Printing pane (the bed mesh): the template, the view model and the styles.
The bindings' names are checked with every other binding in test_templates.py; the pane was also
rendered in a browser against the real view model when it was written (2026-12-07)."""
import os
import re

ROOT = os.path.join(os.path.dirname(__file__), os.pardir, "octoprint_laserheightprobe")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as handle:
        return handle.read()


def _pane():
    source = _read("templates", "laserheightprobe_tab.jinja2")
    start = source.index('<div class="lhp-pane lhp-bed"')
    return source[start:source.index("<!-- the log drawer -->")]


def _function(source, name):
    match = re.search(r"(?:function\s+%s\s*\([^)]*\)|self\.%s\s*=\s*(?:ko\.pureComputed\()?function\s*\([^)]*\))\s*\{"
                      % (name, name), source)
    assert match, name
    depth, i = 1, match.end()
    while depth:
        depth += {"{": 1, "}": -1}.get(source[i], 0)
        i += 1
    return source[match.end():i - 1]


def _buttons(source):
    found = re.findall(r'<button\b[^>]*?data-bind="([^"]*)"[^>]*>(.*?)</button>', source, re.S)
    return dict((re.sub(r"<[^>]+>|\s+", " ", text).strip(), bind) for bind, text in found)


JS = _read("static", "js", "laserheightprobe.js")


def test_the_pane_is_a_page_of_its_own_with_a_laser_and_shows_by_itself_with_the_print_head():
    assert 'data-bind="visible: bedShow"' in _pane()[:120]
    shown = re.sub(r"\s+", " ", _function(JS, "bedShow"))
    assert '!self.isLaser() || self.uiActive() === "printing"' in shown
    tabs = _function(JS, "uiTabs")
    assert tabs.count('"printing"') == 2                         # with and without the rotary
    assert 'printing: {label: "Printing"' in JS


def test_the_machine_buttons_are_disabled_with_the_reason_shown_and_viewing_never_is():
    buttons = _buttons(_pane())
    assert "click: bedRead, enable: bedCanRead" in buttons["Read the mesh"]
    assert "click: bedSaveStart" in buttons["Save as..."] and "bedCanRead()" in buttons["Save as..."]
    assert "enable: $parent.bedCanRestore" in buttons["Put back"]
    assert "enable: $parent.canProbe" in buttons["Delete"]
    for always in ("Show", "Compare"):                           # stored meshes can be looked at with any head
        assert "enable" not in buttons[always] and "visible" not in buttons[always], always
    assert 'data-bind="text: bedWhyNot, visible: bedWhyNot"' in _pane()
    why = _function(JS, "bedWhyNot")
    for reason in ("do not have permission", "not connected, or is printing", "A routine is running",
                   "Put back needs the 3D print head", "the printer reports"):
        assert reason in why, reason
    assert "self.bedPrintHead()" in _function(JS, "bedCanRestore")


def test_put_back_asks_first_and_the_question_says_what_will_be_written():
    body = _function(JS, "bedRestore")
    asked, sent = body.index("window.confirm("), body.index('"mesh_restore"')
    assert asked < sent and "return;" in body[asked:sent]         # a No sends nothing
    assert "confirm: true" in body[sent:]
    question = body[asked:sent]
    for part in ("replaces the printer's bed mesh", "are written (M421), read back and checked",
                 "levelling is switched on", "Nothing moves", "m.range[0]", "m.bed_temp", "m.plate", "bedSaved(m)",
                 "check the first layer", "saved to the printer's flash (M500)",
                 "after a power cycle the printer has its old mesh again"):
        assert part in question, part
    assert JS.count('"mesh_restore"') == 1                        # the one way to it


def test_delete_and_print_anyway_ask_first_too():
    for name, command in (("bedDelete", '"mesh_delete"'), ("bedAllow", '"mesh_allow"')):
        body = _function(JS, name)
        assert body.index("window.confirm(") < body.index(command), name
    assert "prints far from the bed" in _function(JS, "bedAllow")


def test_every_command_the_pane_sends_is_one_the_server_has_with_a_permission():
    server = _read("__init__.py")
    block = server[server.index("COMMAND_PERMISSIONS = {"):server.index("def _allowed")]
    known = set(re.findall(r'"(mesh_\w+)":', block))
    used = set(re.findall(r'"(mesh_\w+)"', JS))
    assert used and used <= known
    assert known - used == {"mesh_list"}                         # the list comes with the status


def test_the_heat_map_prints_every_value_and_names_the_bed_s_sides():
    pane = _pane()
    svg = pane[pane.index("<svg"):pane.index("</svg>")]
    assert 'role="img"' in svg and "'aria-label': bedShownTitle" in svg and "viewBox: bedViewBox" in svg
    assert 'data-bind="foreach: bedCells"' in svg
    assert '<title data-bind="text: title"></title>' in svg       # the full value on hover
    assert re.search(r'<text [^>]*data-bind="text: text"', svg)   # and a number in every cell
    assert "attr: {fill: colour}" in svg
    for side in ("back", "front", "left", "right"):
        assert ">%s</text>" % side in svg, side
    assert "<script" not in pane and "http" not in svg.replace("http://www.w3.org/2000/svg", "")   # no library
    cells = _function(JS, "bedCells")
    assert "from the left, row" in cells and "from the front" in cells and "toFixed(3)" in cells
    assert "f.ny - 1 - c.j" in cells                              # the back row is drawn at the top


def test_as_measured_and_tilt_removed_are_a_toggle_and_the_legend_is_in_mm():
    pane = _pane()
    assert re.search(r'value="measured" data-bind="checked: bedView"> as measured', pane)
    assert re.search(r'value="flat" data-bind="checked: bedView"> with the tilt removed', pane)
    for binding in ("bedLegend().low", "bedLegend().high", "bedLegend().note"):
        assert binding in pane, binding
    legend = _function(JS, "bedLegend")
    assert "mm (lower)" in legend and "mm (higher)" in legend     # the ends are named, not only coloured
    assert "the fitted plane (the tilt removed)" in legend and "the mesh's mean height" in legend
    field = _function(JS, "bedField")
    assert 'self.bedView() === "flat" && s.flat' in field and "d = v - mean" in field and "d = flat[i][j]" in field
    assert "top = Math.max(top, Math.abs(d))" in field            # one scale, the same size on both sides of 0


def _luminance(rgb):
    def lin(c):
        c /= 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(rgb[0]) + 0.7152 * lin(rgb[1]) + 0.0722 * lin(rgb[2])


def _arm(name):
    text = re.search(r"var %s = (\[\[.*?\]\]);" % name, JS).group(1)
    return [tuple(int(v) for v in triple.split(",")) for triple in re.findall(r"\[(\d+, \d+, \d+)\]", text)]


def test_the_colour_scale_has_two_ends_a_neutral_middle_and_reads_without_colour():
    low, high = _arm("BED_LOW"), _arm("BED_HIGH")
    assert len(low) == len(high) == 5 and low[0] == high[0]       # equal steps, one shared midpoint
    assert len(set(low[0])) == 1                                  # ... which is a grey, not a hue
    for arm in (low, high):
        steps = [_luminance(c) for c in arm]
        assert steps == sorted(steps, reverse=True) and len(set(steps)) == 5   # darker = further from 0
    assert low[-1][2] > low[-1][0] and high[-1][0] > high[-1][2]  # blue below, red above: no red against green
    for a, b in zip(low[1:], high[1:]):                           # the two arms keep step with each other
        assert abs(_luminance(a) - _luminance(b)) < 0.06
    css = _read("static", "css", "laserheightprobe.css")
    bar = re.search(r"\.lhp-bed-legend-bar \{.*?linear-gradient\(to right, ([^)]*)\)", css, re.S).group(1)
    stops = ["#%02x%02x%02x" % c for c in low[::-1] + high[1:]]
    assert [s.strip() for s in bar.split(",")] == stops           # the legend shows the scale the cells use
    assert "lhp-bed-ink-light" in _function(JS, "bedCells") and ".lhp-bed-ink-light text { fill: #ffffff; }" in css


def test_a_placeholder_is_named_instead_of_drawn():
    assert 'data-bind="text: bedNotDrawn, visible: bedNotDrawn"' in _pane()
    assert 'data-bind="visible: !bedNotDrawn()"' in _pane()
    named = _function(JS, "bedNotDrawn")
    assert 's.kind === "placeholder"' in named and "not a measured bed" in named
    advice = _function(JS, "bedStateAdvice")
    for part in ("Fitting a laser or CNC head makes the firmware erase the print mesh", "Level the bed at the touchscreen",
                 "put a stored mesh back", "M420 Z0", "Levelling is off now"):
        assert part in advice, part


def test_the_words_the_numbers_and_the_stored_meshes_temperature_plate_and_date_are_shown():
    pane = _pane()
    assert 'data-bind="foreach: bedWords"' in pane and 'data-bind="text: bedNumbers' in pane
    head = re.search(r"<thead>(.*?)</thead>", pane, re.S).group(1)
    assert re.findall(r"<th>(.*?)</th>", head) == ["Name", "Bed", "Plate", "Saved", "Mesh", ""]
    rows = _function(JS, "bedStoredRows")
    for field in ("m.bed_temp", "m.plate", "bedSaved(m)", "m.notes", "m.firmware", "m.in_use", "m.auto"):
        assert field in rows, field
    assert "Save one for each plate and bed temperature" in pane and "erases the printer's own mesh" in pane


def test_a_held_print_shows_why_with_print_anyway_and_the_page_fetches_it_when_it_happens():
    pane = _pane()
    alert = pane[pane.index('data-bind="visible: bedHeld"'):pane.index('data-bind="visible: bedAllowedText"')]
    assert 'role="alert"' in pane[:pane.index("bedHeld") + 10]
    assert "text: bedGuardTitle" in alert and "text: bedGuardMessage" in alert
    buttons = _buttons(alert)
    assert "click: bedAllow" in buttons["Print anyway (the next print only)"]
    assert any("click: bedRestoreAsked, visible: bedGuardAsk" in bind for bind in buttons.values())
    message = _function(JS, "onDataUpdaterPluginMessage")
    block = message[message.index('data.type === "bed_mesh"'):]
    block = block[:block.index("return;")]
    assert "notify(data.title, data.message" in block and "self.refresh()" in block and 'data.level === "info");' in block
    light = _function(JS, "bedApplyLight")
    assert "had.guard_at !== now.guard_at" in light and "self.refresh()" in light
    assert "bedApplyLight(data);" in _function(JS, "applyState")
    assert "put(self.bedInfo, data.printing || {})" in _function(JS, "refresh")


def test_the_settings_page_has_a_control_for_each_new_setting_and_says_what_it_does():
    page = _read("templates", "laserheightprobe_settings.jinja2")
    section = page[page.index("<h4>3D printing: the bed mesh</h4>"):]
    for key in ("mesh_guard", "mesh_auto", "mesh_temp_window", "mesh_restore_save", "block_harmful_gcode"):
        assert "settings.plugins.laserheightprobe.%s\"" % key in section, key
    assert re.findall(r'<option value="(\w+)"', section) == ["hold", "warn", "off", "off", "ask", "load"]
    for part in ("erases the print mesh to 50.0", "Print anyway", "Off by default", "without asking",
                 "M500 also saves every other setting", "<code>G27</code>", "<code>G1029 W</code>"):
        assert part in section, part


def test_the_documents_warn_that_the_laser_erases_the_print_mesh_and_list_what_is_never_sent():
    root = os.path.join(ROOT, os.pardir)
    with open(os.path.join(root, "README.md")) as handle:
        readme = handle.read()
    with open(os.path.join(root, "docs", "USER_GUIDE.md")) as handle:
        guide = handle.read()
    for text in (readme, guide):
        assert "**Fitting the laser erases the print bed's levelling.**" in text
        assert "Print anyway" in text and "Save as..." in text and "Put back" in text
    section = readme[readme.index("## 3D printing: the bed mesh"):readme.index("## Calibrate the focus offset")]
    for line in ("`M420 Z<h>`", "`M420 C`", "`G29` without `W`", "`G1029 W`", "`G27`"):
        assert "| %s" % line in section, line
    for setting in ("mesh_guard", "mesh_auto", "mesh_temp_window", "mesh_restore_save", "block_harmful_gcode"):
        assert "| `%s` |" % setting in readme, setting
    assert "module_base.cpp:311-330" in readme
    assert "brings the print mesh back from flash" not in readme
    header = _read("meshload.py").split('"""')[1]
    assert "module_base.cpp:311-330" in header and "50.0" in header and "placeholder" in header


# -- found on the live page, 2026-12-07 ----------------------------------------------------------------

def test_saved_is_shown_in_the_readers_own_time_from_the_moment_itself():
    # the text kept with a mesh is the server's clock (UTC in a container): hours off for the person reading it
    saved = _function(JS, "bedSaved")
    assert "new Date(m.saved * 1000)" in saved and "toLocaleDateString(" in saved and "toLocaleTimeString(" in saved
    assert 'if (!m.saved) return m.date || "";' in saved            # an entry with no moment keeps its text
    assert "when: bedSaved(m)," in _function(JS, "bedStoredRows") and "when: m.date" not in JS
    from lhp_pkg import bedmesh
    import inspect
    assert "saved=now" in inspect.getsource(bedmesh)                # the moment is stored with every mesh


def test_the_stored_meshes_table_fits_its_card_and_scrolls_inside_it_if_it_must():
    # its four buttons were kept on one line, which pushed Compare, Put back and Delete past the card's right edge
    pane, css = _pane(), _read("static", "css", "laserheightprobe.css")
    wrap = pane[pane.index('<div class="lhp-table-wrap" data-bind="visible: bedStoredRows().length">'):]
    assert '<table class="table table-condensed lhp-bed-stored">' in wrap[:200]
    assert re.search(r"\.lhp-table-wrap, \.lhp-mesh-wrap \{[^}]*overflow-x: auto;[^}]*max-width: 100%;", css)
    buttons = re.search(r"\.lhp-bed-buttons \{([^}]*)\}", css).group(1)
    assert "white-space: normal" in buttons and "nowrap" not in buttons
    assert re.search(r"\.lhp-bed-stored \{[^}]*width: 100%", css)
    assert re.search(r"\.lhp-bed-stored td, \.lhp-bed-stored th \{[^}]*overflow-wrap: anywhere", css)
    cell = re.search(r'<td class="lhp-bed-buttons">(.*?)</td>', pane, re.S).group(1)
    assert [re.sub(r"<[^>]+>", "", b).strip() for b in re.findall(r"<button\b.*?</button>", cell, re.S)] == [
        "Show", "Compare", "Put back", "Delete"]
