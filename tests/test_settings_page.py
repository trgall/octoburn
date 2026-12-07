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


def test_every_setting_has_a_field_on_the_settings_page_or_is_listed_as_internal():
    on_page = [key for _, _, key in controls(page())]
    assert sorted(set(on_page)) == sorted(on_page)                         # no setting has two fields
    assert set(on_page) <= set(settings.DEFAULTS)                          # and no field is for a setting that is gone
    assert not set(on_page) & set(settings.INTERNAL)
    missing = sorted(set(settings.DEFAULTS) - set(on_page) - set(settings.INTERNAL))
    assert missing == [], "no field on the settings page, and not in settings.INTERNAL: %s" % missing
    assert set(settings.INTERNAL) <= set(settings.DEFAULTS)
    assert all(where.strip() for where in settings.INTERNAL.values())      # each says where it is set instead
    # the ones the review found unreachable, and the ones added since
    for key in ("auto_mode", "auto_home", "verify_pin", "flat_bed_z", "rotary_ref_offset", "rotary_ref_slope",
                "rotary_ref_housing_z", "rotary_head_y_limit", "rotary_max_b_feed", "link_ok_s", "link_power_s",
                "emergency_power_switch", "closeup_max_height", "closeup_max_mp", "closeup_feather_mm",
                "closeup_jpeg_quality", "closeup_stream_s", "closeup_repeat_minutes", "mesh_guard", "mesh_auto",
                "mesh_temp_window", "mesh_restore_save", "block_harmful_gcode", "platform_height"):
        assert key in on_page, key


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
