"""The cheap half of accessibility (the usability review of 2026-12-07, U-19).

Every input can be named by a screen reader, keyboard focus can be seen, the laser's state and
the messages are announced when they change, every image has alt text, and the grey instruction
text has enough contrast (WCAG AA, 4.5 to 1) on OctoPrint's white page. Drawing the box on the
photo by keyboard is not part of this.
"""
import os
import re

ROOT = os.path.join(os.path.dirname(__file__), os.pardir, "octoprint_laserheightprobe")
PAGES = ("laserheightprobe_tab.jinja2", "laserheightprobe_control.jinja2", "laserheightprobe_sidebar.jinja2",
         "laserheightprobe_settings.jinja2")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as handle:
        return handle.read()


def css():
    return _read("static", "css", "laserheightprobe.css")


def test_every_input_has_a_label_a_screen_reader_can_read():
    bare = []
    for name in PAGES:
        source = _read("templates", name)
        targets = set(re.findall(r'<label\b[^>]*\bfor="([^"]+)"', source))
        inside = [(m.start(), m.end()) for m in re.finditer(r"<label\b.*?</label>", source, re.S)]
        for match in re.finditer(r"<(input|select|textarea)\b([^>]*)>", source):
            attrs = match.group(2)
            if 'type="hidden"' in attrs:
                continue
            ident = re.search(r'\bid="([^"]+)"', attrs)
            wrapped = any(a <= match.start() < b for a, b in inside)
            named = "aria-label" in attrs                 # the attribute, or Knockout's attr: {'aria-label': ...}
            if not (wrapped or named or (ident and ident.group(1) in targets)):
                bare.append("%s: <%s%s>" % (name, match.group(1), attrs[:110]))
    assert bare == [], "\n".join(bare)


def test_every_image_has_alt_text_and_the_drawings_say_what_they_are():
    for name in PAGES:
        source = _read("templates", name)
        for image in re.findall(r"<img\b[^>]*>", source):
            assert re.search(r'\balt="', image), (name, image)
        for drawing in re.findall(r"<svg\b[^>]*>", source):
            assert 'role="img"' in drawing and "aria-label" in drawing, (name, drawing[:120])
        for video in re.findall(r"<video\b[^>]*>", source):
            assert "aria-label=" in video, (name, video[:120])
    tab = _read("templates", "laserheightprobe_tab.jinja2")
    assert 'alt="Photo of the bed from above"' in tab and 'alt="OctoBurn"' in tab


def test_keyboard_focus_can_be_seen_everywhere():
    sheet = css()
    assert "outline: none" not in sheet and "outline:none" not in sheet and "outline: 0" not in sheet
    rule = re.search(r"([^{}]*):focus-visible[^{}]*\{([^}]*)\}", sheet)
    assert rule and re.search(r"outline:\s*2px solid", rule.group(2)) and "outline-offset" in rule.group(2)
    selectors = re.search(r"((?:[^{}]*:focus-visible[^{}]*))\{", sheet).group(1)
    for element in ("a", "button", "summary", "input", "select", "textarea"):
        assert re.search(r"\.lhp %s:focus-visible" % element, selectors), element
    for where in (".lhp-panel", ".lhp-state", ".lhp-settings"):          # the Control tab's panel, the sidebar, the settings page
        assert where + " " in selectors, where


def test_the_sub_tabs_are_tabs_to_a_screen_reader():
    tab = _read("templates", "laserheightprobe_tab.jinja2")
    nav = re.search(r'<ul class="nav nav-pills lhp-nav"[^>]*>.*?</ul>', tab, re.S).group(0)
    assert 'role="tablist"' in nav and 'role="tab"' in nav and "'aria-selected': $parent.uiActive() === id ? 'true' : 'false'" in nav


def test_the_lasers_state_and_the_messages_are_announced_when_they_change():
    tab, js = _read("templates", "laserheightprobe_tab.jinja2"), _read("static", "js", "laserheightprobe.js")
    # the strip's safety state: one hidden line that changes only when the state does (the armed clock ticks every
    # second, so the chips themselves are not a live region)
    assert '<span class="lhp-sr" role="status" aria-live="polite" data-bind="text: uiSafetySpoken"></span>' in tab
    spoken = js[js.index("self.uiSafetySpoken = ko.pureComputed"):]
    spoken = spoken[:spoken.index("});")]
    assert "uiArmClock" not in spoken and "uiArmLeft" not in spoken and '"The laser is armed' in spoken
    assert "self.uiStatusUnknown()" in spoken and "self.uiAlarm()" in spoken
    assert 'class="lhp-chips" data-bind="foreach: uiChips"' in tab and 'aria-live' not in re.search(r'<div class="lhp-chips"[^>]*>', tab).group(0)
    hidden = re.search(r"\.lhp-sr \{([^}]*)\}", css()).group(1)
    assert "position: absolute" in hidden and "clip" in hidden               # read, not seen; never display: none
    # every message line, on every pane
    for name in PAGES[:3]:
        source = _read("templates", name)
        for line in re.findall(r"<p\b[^>]*class=\"[^\"]*\blhp-msg\b[^\"]*\"[^>]*>", source):
            assert 'aria-live="polite"' in line, line
    assert len(re.findall(r'class="lhp-msg[^"]*" role="status" aria-live="polite"', tab)) >= 12
    # what stops the owner: said at once
    for block in ("lhp-bar lhp-bar-unknown", "lhp-bar lhp-bar-alarm", "lhp-bar lhp-bar-tap", "alert alert-error lhp-alert"):
        for line in re.findall(r'<div class="%s"[^>]*>' % re.escape(block), tab):
            assert 'role="alert"' in line, line
    control = _read("templates", "laserheightprobe_control.jinja2")
    assert '<p class="text-error" role="alert" data-bind="text: panelError, visible: panelError"></p>' in control


def _luminance(rgb):
    def channel(value):
        value /= 255.0
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(text, page=(255, 255, 255)):
    a, b = sorted((_luminance(text), _luminance(page)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def _mixed(share, text=(51, 51, 51), page=(255, 255, 255)):
    """OctoPrint's body text (#333) let through by `share`, over its white page."""
    return tuple(share * t + (1 - share) * p for t, p in zip(text, page))


def test_the_grey_instruction_text_has_enough_contrast_on_the_page():
    sheet = css()
    assert round(contrast((153, 153, 153)), 2) == 2.85                   # Bootstrap's .muted, #999: what it was
    rule = re.search(r"\.lhp \.muted,[^{}]*\{([^}]*)\}", sheet)
    selectors, body = rule.group(0).split("{")[0], rule.group(1)
    for where in (".lhp .muted", ".lhp-panel .muted", ".lhp-state .muted"):
        assert where in selectors, where
    fallback = re.search(r"color:\s*#([0-9a-fA-F]{6});", body).group(1)
    assert contrast(tuple(int(fallback[i:i + 2], 16) for i in (0, 2, 4))) >= 4.5
    share = int(re.search(r"color:\s*color-mix\(in srgb, currentColor (\d+)%, transparent\)", body).group(1)) / 100.0
    assert contrast(_mixed(share)) >= 4.5
    # text dimmed with opacity instead (it follows a dark theme too): every one still reads at 4.5 to 1
    for selector in (r"\.lhp-chip-label", r"\.lhp-auto-note", r"\.lhp-brand-tag", r"\.lhp-log-toggle",
                     r"\.lhp-bed-map \.lhp-bed-side", r"\.lhp-ready h5 \.lhp-ready-sum", r"\.lhp-describe"):
        found = re.search(r"%s \{[^}]*opacity:\s*([\d.]+)" % selector, sheet)
        assert found, selector
        assert contrast(_mixed(float(found.group(1)))) >= 4.5, selector
    # an "off" chip is dimmed as a whole, its label once more inside it
    off = float(re.search(r"\.lhp-chip-off \{[^}]*opacity:\s*([\d.]+)", sheet).group(1))
    label = float(re.search(r"\.lhp-chip-label \{[^}]*opacity:\s*([\d.]+)", sheet).group(1))
    assert contrast(_mixed(off * label)) >= 4.5
    for colour in re.findall(r"\.laserheightprobe-(?:last|map-summary) th \{[^}]*?color:\s*#([0-9a-fA-F]{3,6});", sheet):
        full = colour if len(colour) == 6 else "".join(c * 2 for c in colour)
        assert contrast(tuple(int(full[i:i + 2], 16) for i in (0, 2, 4))) >= 4.5, colour


def test_nothing_pulses_for_someone_who_asked_for_less_motion():
    block = re.search(r"@media \(prefers-reduced-motion: reduce\) \{(.*?)\n\}", css(), re.S).group(1)
    assert ".lhp-chip-bad" in block and ".lhp-arm-pending" in block and "animation: none" in block
