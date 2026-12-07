"""The settings page against settings.py: one source of truth for what can be set and its limits.

2026-12-07 (the usability review): 26 settings had no field on the page (among them the automatic
mode, the link guard's power switch and the bed height), all 48 number fields had no min or max and
mostly step="any", and 60 of 69 inputs had no label a screen reader could tie to them. The page is
plain HTML, so these tests are what keeps it and settings.py together: a new setting without a
field (or a line in settings.INTERNAL saying where it is set instead) fails here, and so does a
limit changed in one place only.
"""
import os
import re

from lhp_pkg import settings

PAGE = os.path.join(os.path.dirname(__file__), os.pardir, "octoprint_laserheightprobe", "templates",
                    "laserheightprobe_settings.jinja2")
BIND = r"settings\.plugins\.laserheightprobe\.(\w+)"


def page():
    with open(PAGE) as handle:
        return handle.read()


def controls(source):
    """(tag, attributes text, setting key) for every input, select and textarea bound to a setting."""
    found = []
    for tag, attrs in re.findall(r"<(input|select|textarea)\b([^>]*)>", source):
        key = re.search(r'data-bind="(?:value|checked): %s"' % BIND, attrs)
        assert key, "an unbound control on the settings page: <%s%s>" % (tag, attrs)
        found.append((tag, attrs, key.group(1)))
    return found


def attr(attrs, name):
    match = re.search(r'\b%s="([^"]*)"' % name, attrs)
    return match.group(1) if match else None


def groups(source):
    """The page cut into its control groups, keyed by every setting bound inside each."""
    out = {}
    for group in source.split('<div class="control-group">')[1:]:
        for key in re.findall(BIND, group):
            out[key] = group
    return out


# The filament run-out settings are edited on the Printing pane, in the Filament card (they are measured and
# tried there, with the print head on): each has an input in that card's form, or is kept by one of its buttons.
PRINTING_PANE = ("filament_retract_mm", "filament_retract_feed", "filament_lift_mm", "filament_z_feed", "filament_park_x",
                 "filament_park_y", "filament_travel_feed", "filament_standby_temp", "filament_standby_min",
                 "filament_unload_mm", "filament_unload_feed", "filament_load_mm", "filament_load_feed",
                 "filament_purge_mm", "filament_purge_feed", "filament_min_temp", "filament_poll_s", "filament_confirm",
                 "filament_empty_word", "filament_guard_codes")
PRINTING_PANE_BUTTONS = dict(                 # the setting: what on the Filament card sets it
    filament_monitor='click: filToggle',                          # Switch the monitor on / off
    filament_lengths_set='checked: filLengthsMeasured',           # "I have measured the load and unload lengths"
    filament_polarity_learned='click: filLearn',                  # Filament is loaded now
    filament_poll_ms='click: filTime',                            # Time 20 readings
    filament_poll_timed='click: filTime',
)


# The Setup page's manual ticks: set by its tick boxes (and the API command setup_tick), never on the settings page.
SETUP_PANE_BUTTONS = dict(setup_ticks="click: $root.guideTick")


def setup_pane():
    tab = open(os.path.join(os.path.dirname(PAGE), "laserheightprobe_tab.jinja2")).read()
    start = tab.index("SETUP (the guided setup) -->")
    return tab[start:tab.index("BURN -->", start)]


def filament_card():
    tab = open(os.path.join(os.path.dirname(PAGE), "laserheightprobe_tab.jinja2")).read()
    start = tab.index('<div class="lhp-card lhp-fil"')
    return tab[start:tab.index("<!-- the log drawer -->", start)]           # the last card of the Printing pane


def test_every_setting_has_a_field_on_the_settings_page_or_is_listed_as_internal():
    on_page = [key for _, _, key in controls(page())]
    assert sorted(set(on_page)) == sorted(on_page)                         # no setting has two fields
    assert set(on_page) <= set(settings.DEFAULTS)                          # and no field is for a setting that is gone
    assert not set(on_page) & set(settings.INTERNAL)
    elsewhere = set(PRINTING_PANE) | set(PRINTING_PANE_BUTTONS) | set(SETUP_PANE_BUTTONS)
    assert not elsewhere & (set(on_page) | set(settings.INTERNAL))
    missing = sorted(set(settings.DEFAULTS) - set(on_page) - set(settings.INTERNAL) - elsewhere)
    assert missing == [], ("no field on the settings page, not in settings.INTERNAL and not on the Printing pane: %s"
                           % missing)
    assert set(settings.INTERNAL) <= set(settings.DEFAULTS)
    assert all(where.strip() for where in settings.INTERNAL.values())      # each says where it is set instead
    # the ones the review found unreachable, and the ones added since
    for key in ("auto_mode", "auto_home", "verify_pin", "flat_bed_z", "rotary_ref_offset", "rotary_ref_slope",
                "rotary_ref_housing_z", "rotary_head_y_limit", "rotary_max_b_feed", "link_ok_s", "link_power_s",
                "emergency_power_switch", "closeup_max_height", "closeup_max_mp", "closeup_feather_mm",
                "closeup_jpeg_quality", "closeup_stream_s", "closeup_repeat_minutes", "mesh_guard", "mesh_auto",
                "mesh_temp_window", "mesh_restore_save", "block_harmful_gcode", "platform_height"):
        assert key in on_page, key


def test_the_filament_settings_are_edited_on_the_printing_pane_each_with_an_input_there():
    from lhp_pkg import filament
    assert set(PRINTING_PANE) | set(PRINTING_PANE_BUTTONS) == set(filament.DEFAULTS)       # all of them, and no other
    assert all(key.startswith("filament_") for key in filament.DEFAULTS)
    card = filament_card()
    for key in PRINTING_PANE:
        fields = re.findall(r"<(?:input|select)\b[^>]*data-bind=\"(?:value|checked): filForm\.%s\"[^>]*>" % key, card)
        assert len(fields) == 1, key
        if key in filament.RANGES:                           # and the limits shown are the server's
            low, high = filament.RANGES[key]
            assert 'min="%g"' % low in fields[0] and 'max="%g"' % high in fields[0], key
    for key, binding in PRINTING_PANE_BUTTONS.items():
        assert binding in card, key
    assert "filament_" not in page().replace("Filament card", "")           # none on the settings page: one place to edit them
    assert "Filament card on the tab's Printing pane, which also holds its settings" in re.sub(r"\s+", " ", page())


def test_the_bed_mesh_settings_have_their_fields_on_the_settings_page():
    by_key, on_page = groups(page()), dict((key, (tag, attrs)) for tag, attrs, key in controls(page()))
    assert on_page["mesh_guard"][0] == "select" and on_page["mesh_auto"][0] == "select"
    for key, choices in (("mesh_guard", settings.MESH_GUARDS), ("mesh_auto", settings.MESH_AUTOS)):
        assert sorted(re.findall(r'<option value="(\w+)">', by_key[key].split("</select>")[0])) == sorted(choices), key
    low, high = settings.RANGES["mesh_temp_window"]
    assert attr(on_page["mesh_temp_window"][1], "type") == "number"
    assert (attr(on_page["mesh_temp_window"][1], "min"), attr(on_page["mesh_temp_window"][1], "max")) == ("%g" % low, "%g" % high)
    for key in ("mesh_restore_save", "block_harmful_gcode"):
        assert attr(on_page[key][1], "type") == "checkbox" and key in settings.BOOLEANS, key
    section = page()[page().index("<h4>3D printing: the bed mesh</h4>"):]
    for key in ("mesh_guard", "mesh_auto", "mesh_temp_window", "mesh_restore_save", "block_harmful_gcode"):
        assert "laserheightprobe.%s\"" % key in section and '<span class="help-block">' in by_key[key], key


def test_every_number_field_takes_its_limits_from_the_servers_own():
    numbers = [(attrs, key) for tag, attrs, key in controls(page()) if attr(attrs, "type") == "number"]
    assert len(numbers) >= 60
    for attrs, key in numbers:
        low, high = settings.RANGES[key]
        assert (attr(attrs, "min"), attr(attrs, "max")) == ("%g" % low, "%g" % high), key
        assert attr(attrs, "step") == ("1" if key in settings.INTEGERS else "any"), key
    # and every setting the server checks against a range is a number field (or is not on the page at all)
    on_page = dict((key, attrs) for _, attrs, key in controls(page()))
    for key in settings.RANGES:
        if key in on_page:
            assert attr(on_page[key], "type") == "number", key


def test_every_number_field_says_its_range_and_unit_in_words():
    by_key = groups(page())
    for tag, attrs, key in controls(page()):
        if attr(attrs, "type") != "number":
            continue
        low, high = settings.RANGES[key]
        words = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", by_key[key]))
        assert "%g to %g" % (low, high) in words, key
        assert "Allowed" in words, key
        if key in settings.OPTIONAL or key in settings.HEIGHTS:
            assert "Empty: not set" in words or "Leave empty" in words, key
    # no empty unit boxes (two fields had one)
    assert not re.search(r'<span class="add-on">\s*</span>', page())


def test_every_field_has_a_label_a_screen_reader_can_tie_to_it_and_one_line_of_explanation():
    source = page()
    ids = []
    for tag, attrs, key in controls(source):
        ident = attr(attrs, "id")
        assert ident == "lhp-set-" + key, key
        ids.append(ident)
        labelled = ('<label class="control-label" for="%s">' % ident in source or attr(attrs, "aria-label")
                    or attr(attrs, "type") == "checkbox")
        assert labelled, key
    assert len(ids) == len(set(ids))
    for target in re.findall(r'<label class="control-label" for="([^"]+)">', source):
        assert target in ids, target                           # no label points at nothing
    assert '<label class="control-label">' not in source      # none without a field
    # a checkbox sits inside its own label
    for box in re.findall(r'<label class="checkbox">\s*<input type="checkbox"[^>]*>\s*([^<]*)', source):
        assert box.strip(), "a checkbox with no words"
    for key, group in groups(source).items():
        assert '<span class="help-block">' in group, key


def test_rarely_changed_fields_are_folded_under_advanced_and_the_everyday_ones_are_not():
    source = page()
    folded = set()
    for block in re.findall(r'<details class="lhp-settings-advanced">(.*?)</details>', source, re.S):
        assert re.search(r"<summary>Advanced: [^<]+</summary>", block)
        folded |= set(re.findall(BIND, block))
    assert {"stages", "verify_pin", "http_timeout", "bridge_seg_mm", "rotary_ref_offset", "closeup_feather_mm",
            "closeup_jpeg_quality", "closeup_stream_s", "closeup_max_mp"} <= folded
    for everyday in ("flat_bed_z", "platform_height", "module_gap", "auto_mode", "auto_home", "bridge_enabled",
                     "bridge_arm_minutes", "emergency_power_switch", "headcam_url", "closeup_standoff", "tap_test",
                     "mesh_guard", "esp_url"):
        assert everyday not in folded, everyday
    headings = re.findall(r"<h4>([^<]+)</h4>", source)
    assert len(headings) >= 9 and len(set(headings)) == len(headings)
    for heading in ("The bed and the laser module", "What OctoBurn does by itself", "LightBurn bridge", "Rotary",
                    "Probe board", "Air purifier"):
        assert heading in headings, heading


def test_the_settings_page_says_what_the_plugin_never_does_without_claiming_too_much():
    words = re.sub(r"\s+", " ", page())
    assert "It never sends laser, fan or heater commands" not in words     # it runs the purifier's fan and fires through the bridge
    assert "The probe routines never switch the laser on." in words
    assert "Burns come only from LightBurn, through the bridge, while the laser is armed." in words



def test_the_setup_ticks_are_set_by_the_setup_pages_tick_boxes_and_have_no_field_here():
    for key, binding in SETUP_PANE_BUTTONS.items():
        assert binding in setup_pane(), key
        assert key not in page(), key
