# coding=utf-8
"""The guided setup: from a fresh install to a first safe burn, then the camera, then the fine work.

Plain Python, no OctoPrint: the plugin gathers what it knows into a dict of facts (settings, what
the printer reported, what is stored) and steps() turns it into the ordered list the Setup page
shows. Nothing here moves the machine, sets a mode or arms the laser; the page only shows where to
go. What the plugin cannot know (goggles, LightBurn's device, "arming is my action") is a manual
tick, kept in the setup_ticks setting as step id -> the date it was ticked.

Levels (docs/FIRST_SETUP.md, docs/photogrammetry/CALIBRATION_PLAN.md section 6):
- minimum: a safe first burn on flat stock (with or without the probe board), with the
  touchscreen's quick-swap kit setting matching what is fitted before any height is stored;
- medium: placing designs by the head camera, and heights from the red dot;
- fine: the wide calibration, backlash, sheet markers and an optional height map;
- printing: only shown when the "I also 3D print" tick is set.

A step's state: done, todo, attention (something is wrong and the detail says the fix), optional
(not needed, not done), not_applicable (this machine cannot have it, e.g. no camera on the module).
"""
from __future__ import absolute_import

import re

from . import checks

LEVELS = ("minimum", "medium", "fine", "printing")
LEVEL_NAMES = dict(minimum="Minimum", medium="Medium", fine="Fine", printing="3D printing")
LEVEL_WHAT = dict(minimum="a safe first burn on flat material",
                  medium="placing designs with the camera, and heights from the red dot",
                  fine="the best the camera can do across the bed, backlash and printed markers",
                  printing="the bed mesh and the filament run-out monitor")
STATES = ("done", "todo", "attention", "optional", "not_applicable")
UNFINISHED = ("todo", "attention")

# The manual ticks: what OctoBurn cannot see for itself. "printing" is not a step: it shows the 3D
# printing group. The others complete their step (alone, or where the plugin's own facts do not).
TICKS = dict(
    safety="I have goggles for this laser's light, the enclosure shut round the machine, and a fire "
           "extinguisher in reach.",
    arming="I understand that OctoBurn never arms the laser or starts a burn: I arm it on the Burn tab for "
           "each burn, and I stay with the machine while it burns.",
    lightburn="LightBurn has a device for OctoBurn (GRBL, this OctoPrint's address and the bridge's port).",
    module_gap="I have checked the module gap: the value shown is right for my laser module.",
    beam_offset="I have burned a test cross: the beam offset shown puts it where LightBurn drew it.",
    first_burn="I have done a dry run and a test burn on paper: it was sharp and where I expected it.",
    backlash="I have burned the backlash test: there is no step to make up, so 0 is right.",
    printing="I also 3D print with this machine.",
)

DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def clean_ticks(raw):
    """The stored ticks that can be used: known ids with a date (YYYY-MM-DD). Anything else (an id
    from another version, a hand-edited value) is left out, never an error: the page still shows."""
    out = {}
    if not isinstance(raw, dict):
        return out
    for key, value in raw.items():
        if key in TICKS and isinstance(value, str) and DATE.match(value):
            out[key] = value
    return out


def tick(raw, step_id, done, today):
    """The ticks after setting (done True, dated today) or clearing (done False) one. ValueError for
    an id that is not a tick or a done that is not True or False."""
    checks.choice(step_id, "the setup step to tick", TICKS)
    checks.boolean(done, "done")
    if not DATE.match(str(today)):
        raise ValueError("today must be a date (YYYY-MM-DD), not %r" % (today,))
    out = clean_ticks(raw)
    if done:
        out[step_id] = str(today)
    else:
        out.pop(step_id, None)
    return out


def _mm(value):
    return ("%.2f" % float(value)).rstrip("0").rstrip(".")


def _go_tab(tab, card, where):
    return dict(tab=tab, card=card, where=where)


def _go_settings(field, where):
    return dict(settings=field, where="Settings > OctoBurn > " + where)


def _step(facts, sid, level, title, state, why, detail, go=None, needs=(), optional=False, ticked=False,
          ready=()):
    ticks = facts.get("ticks") or {}
    item = dict(id=sid, level=level, title=title, state=state, why=why, detail=detail, go=go,
                needs=list(needs), optional=bool(optional), ready=list(ready), tick=None)
    if ticked:
        item["tick"] = dict(id=sid, label=TICKS[sid], done=sid in ticks, date=ticks.get(sid))
    return item


def _ticked(facts, sid):
    return (facts.get("ticks") or {}).get(sid)


def _manual(facts, sid, level, title, why, go=None, needs=()):
    """A step only a tick completes."""
    date = _ticked(facts, sid)
    detail = ("Ticked on %s." % date) if date else "OctoBurn cannot see this for itself: tick it when it is so."
    return _step(facts, sid, level, title, "done" if date else "todo", why, detail, go=go, needs=needs, ticked=True)


# -- minimum ------------------------------------------------------------------------------------

def _machine(f):
    d = f.get("detected")
    go = _go_tab("burn", "lhp-go-ready", "Burn tab, Ready to burn")
    ready = ("head", "door", "thermal")

    def step(state, detail):
        return _step(f, "machine", "minimum", "The laser is fitted and read", state,
                     "OctoBurn sets no mode until it knows which laser is on the head and that it will fire.",
                     detail, go=go, ready=ready)
    if not d:
        return step("todo", "What is fitted has not been read yet: press Detect at the right of the status strip.")
    if not d.get("laser"):
        return step("attention", "The printer reports %s, not a laser: fit the laser module, then press Detect."
                    % (d.get("toolhead") or "another head"))
    name = d.get("module") or "laser"
    if (d.get("security") or 0) != 0:
        return step("attention", "The %s reports that it will not fire: seat it on the head, then press Detect." % name)
    if f.get("thermal") == "enabled":
        return step("attention", "ThermalRunaway is on, and with the laser fitted it would stop the printer: press "
                                 "Set up for the laser, then restart OctoPrint.")
    door = f.get("door")
    if door is None and not f.get("no_door"):
        return step("todo", "The %s is on the head, but the enclosure door has not been read yet: press Detect." % name)
    said = "no enclosure door" if door is None else "the door read (%s now)" % door
    return step("done", "The %s is on the head and will fire; %s." % (name, said))


def _kit(f):
    """Is the quick-swap kit fitted, and does the touchscreen say the same? Done only when the
    owner has answered AND the answer agrees with the setting read from the printer (M1005): the
    setting moves the machine's Y and Z numbers by 15 mm, so it has to be right before any height
    is stored."""
    why = ("The touchscreen's Quick Swap Kit setting moves the machine's Y and Z numbers by 15 mm, so it must match "
           "what is fitted before any height or calibration is stored.")
    title = "Is the quick-swap kit fitted? The touchscreen must say the same."
    go = _go_settings("lhp-set-quick_swap_fitted", "Quick-swap kit fitted")
    kit = f.get("kit") or {}
    fitted, flag = kit.get("fitted"), kit.get("flag")
    said = {True: "on", False: "off"}.get(flag)

    def step(state, detail):
        return _step(f, "kit", "minimum", title, state, why, detail, go=go)
    if kit.get("mismatch"):
        return step("attention", kit.get("why") or "Your answer and the touchscreen's setting disagree.")
    if fitted is None:
        detail = ("Not answered: say whether the quick-swap kit is fitted in Settings > OctoBurn > The bed and the "
                  "laser module > Quick-swap kit fitted.")
        if said:
            detail += " The touchscreen's Quick Swap Kit setting is %s." % said
        if kit.get("why"):
            detail += " " + kit["why"]
        return step("todo", detail)
    answer = "fitted" if fitted == "yes" else "not fitted"
    if flag is None:
        return step("todo", "You answered that the kit is %s, but the touchscreen's setting has not been read from the "
                            "printer yet: connect the printer and press Detect at the right of the status strip."
                    % answer)
    return step("done", "The kit is %s, and the touchscreen's Quick Swap Kit setting is %s: they agree." % (answer, said))


def _home(f):
    go = dict(octoprint="control", where="OctoPrint's Control tab")
    why = "LightBurn's positions are right only after a home (G28) with no work origin left over."
    if f.get("homed"):
        detail = "Homed since the printer connected."
        if f.get("auto_home"):
            detail += " Automatic homing is on."
        return _step(f, "home", "minimum", "Home the machine", "done", why, detail, go=go, needs=("machine",),
                     ready=("mode",))
    if f.get("auto_home"):
        return _step(f, "home", "minimum", "Home the machine", "done", why,
                     "Automatic homing is on: OctoBurn homes once after the printer connects, with the door shut.",
                     go=go, needs=("machine",), ready=("mode",))
    return _step(f, "home", "minimum", "Home the machine", "todo", why,
                 "Not homed since the printer connected: home from OctoPrint's Control tab, or switch on automatic "
                 "homing in the settings (What OctoBurn does by itself).", go=go, needs=("machine",), ready=("mode",))


def _bridge(f):
    why = "LightBurn sends its jobs to OctoBurn's bridge, which checks each one before the head moves."
    go = _go_settings("lhp-set-bridge_enabled", "LightBurn bridge")
    if f.get("bridge"):
        return _step(f, "bridge", "minimum", "Switch the LightBurn link on", "done", why,
                     "On: LightBurn connects to port %s." % (f.get("bridge_port") or "2323"), go=go, ready=("bridge",))
    if f.get("bridge_setting"):
        return _step(f, "bridge", "minimum", "Switch the LightBurn link on", "attention", why,
                     "On in the settings, but not running: restart OctoPrint (System menu, Restart OctoPrint).",
                     go=go, ready=("bridge",))
    return _step(f, "bridge", "minimum", "Switch the LightBurn link on", "todo", why,
                 "Off: tick Answer as a GRBL laser for LightBurn in the settings, save, then restart OctoPrint.",
                 go=go, ready=("bridge",))


def _lightburn(f):
    why = "LightBurn needs a device of its own for OctoBurn: a GRBL laser at this OctoPrint's address and port."
    go = _go_tab("burn", "lhp-go-lightburn", "Burn tab, LightBurn")
    title = "Make the LightBurn device and connect it"
    date = _ticked(f, "lightburn")
    if f.get("lightburn_connected"):
        return _step(f, "lightburn", "minimum", title, "done", why, "LightBurn is connected now.", go=go,
                     needs=("bridge",), ticked=True, ready=("lightburn",))
    if date:
        return _step(f, "lightburn", "minimum", title, "done", why,
                     "Ticked on %s; LightBurn is not connected just now." % date, go=go, needs=("bridge",),
                     ticked=True, ready=("lightburn",))
    if not f.get("bridge"):
        detail = "Switch the LightBurn link on first, then make the device in LightBurn and connect."
    else:
        detail = "LightBurn has not connected: make the device (the install guide says how), then connect it."
    return _step(f, "lightburn", "minimum", title, "todo", why, detail, go=go, needs=("bridge",), ticked=True,
                 ready=("lightburn",))


def _bed_focus(f):
    why = "Flat mode puts the head at this height plus the material's thickness: a wrong value burns out of focus."
    title = "The bed's focus height"
    bed, offset, name = f.get("flat_bed_z"), f.get("focus_offset"), f.get("module_name") or "laser module"
    platform = f.get("platform_height") or 0.0
    fitted = (" Something %s mm tall is set as fitted on the platform: focus is measured from its top." % _mm(platform)
              if platform else " Nothing is set as fitted on the bare platform (Burn tab, Focus, "
                               "What is on the bed).")
    if bed is None:
        if f.get("probe"):
            how = ("With the probe board, Probe here on the bare bed and press Use last result as bed; without it, "
                   "type it in Settings > OctoBurn > The bed and the laser module > Bed height.")
        else:
            how = ("Type it in Settings > OctoBurn > The bed and the laser module > Bed height: the Z at which the laser is in focus on the bare bed, "
                   "less the module's focus offset.")
        return _step(f, "bed_focus", "minimum", title, "todo", why, "The bed height is not set. " + how,
                     go=_go_settings("lhp-set-flat_bed_z", "Bed height"), needs=("machine",), ready=("mode",))
    if offset is None:
        return _step(f, "bed_focus", "minimum", title, "todo", why,
                     "The bed height is Z %s, but the %s's focus offset is not set: type it in Settings > OctoBurn > "
                     "The bed and the laser module > Modules, or measure it on the Calibrate tab (Focus offset)." % (_mm(bed), name),
                     go=_go_settings("lhp-set-laser_modules", "Modules"), needs=("machine",), ready=("mode",))
    focus = float(bed) + float(offset) + float(platform)
    return _step(f, "bed_focus", "minimum", title, "done", why,
                 "Bed focus height: Z %.2f (bed Z %s + %s offset %s%s)." % (
                     focus, _mm(bed), name, _mm(offset), " + %s fitted" % _mm(platform) if platform else "") + fitted,
                 go=_go_settings("lhp-set-flat_bed_z", "Bed height"), needs=("machine",), ready=("mode",))


def _module_gap(f):
    why = ("Close-ups, the marker search and the obstacle guard keep the module's lowest point this far above "
           "the work.")
    title = "The module gap"
    go = _go_settings("lhp-set-module_gap", "Module gap")
    gap, default = f.get("module_gap"), f.get("module_gap_default")
    date = _ticked(f, "module_gap")
    if gap is not None and default is not None and float(gap) != float(default):
        return _step(f, "module_gap", "minimum", title, "done", why, "Module gap: %s mm." % _mm(gap), go=go,
                     ticked=True)
    if date:
        return _step(f, "module_gap", "minimum", title, "done", why,
                     "Module gap: %s mm, checked on %s." % (_mm(gap if gap is not None else default), date),
                     go=go, ticked=True)
    return _step(f, "module_gap", "minimum", title, "todo", why,
                 "Module gap: %s mm, the bare 10W hood's. An air-assist nozzle makes it less, and OctoBurn would then "
                 "count on room that is not there: measure from the module's lowest point down to the focus and type "
                 "it in, or tick if the value is right." % _mm(gap if gap is not None else default or 10),
                 go=go, ticked=True)


def _beam_offset(f):
    why = "The beam offset is the machine position of LightBurn's 0, 0: until it is yours, designs land a few mm off."
    title = "Where LightBurn's 0, 0 is"
    go = _go_settings("lhp-set-bridge_offset_x", "Beam offset")
    off, default = f.get("beam_offset") or (None, None), f.get("beam_offset_default") or (None, None)
    date = _ticked(f, "beam_offset")
    said = "Beam offset X %s, Y %s" % (_mm(off[0] or 0), _mm(off[1] or 0))
    if off[0] is not None and tuple(float(v) for v in off) != tuple(float(v) for v in default):
        return _step(f, "beam_offset", "minimum", title, "done", why, said + ".", go=go, needs=("first_burn",),
                     ticked=True)
    if date:
        return _step(f, "beam_offset", "minimum", title, "done", why, "%s, checked on %s." % (said, date), go=go,
                     needs=("first_burn",), ticked=True)
    return _step(f, "beam_offset", "minimum", title, "todo", why,
                 "%s, as shipped (one machine's value). Burn a small cross at LightBurn X 20, Y 20, measure where it "
                 "landed, correct the offset by the difference, then set the mode again." % said,
                 go=go, needs=("first_burn",), ticked=True)


def _first_burn(f):
    why = "A dry run traces the job without the beam; one small burn on paper then shows focus and position are right."
    title = "A dry run, then a test burn on paper"
    go = _go_tab("burn", "lhp-go-focus", "Burn tab, Focus")
    needs = ("safety", "machine", "home", "bridge", "lightburn", "bed_focus", "module_gap", "arming")
    burns, date = f.get("burns"), _ticked(f, "first_burn")
    if burns:
        return _step(f, "first_burn", "minimum", title, "done", why,
                     "%d burn%s recorded (Recent burns on the Burn tab)." % (burns, "" if burns == 1 else "s"),
                     go=go, needs=needs, ticked=True)
    if date:
        return _step(f, "first_burn", "minimum", title, "done", why, "Ticked on %s." % date, go=go, needs=needs,
                     ticked=True)
    mode = f.get("mode")
    if mode == "flat":
        now = "Flat mode is set%s: arm on the Burn tab, then run a small square on paper from LightBurn." % (
            " (focus Z %.2f)" % f["focus_z"] if f.get("focus_z") is not None else "")
    elif mode:
        now = "%s mode is set: for this test, take the rotary off and use Flat mode." % mode.capitalize()
    else:
        now = ("No mode is set: type the material's thickness on the Burn tab and press Flat mode, run a dry run, "
               "then arm and burn a small square on paper from LightBurn.")
    return _step(f, "first_burn", "minimum", title, "todo", why, now, go=go, needs=needs, ticked=True)


def _purifier(f):
    why = "Burns make smoke and fumes: the purifier draws them off and runs on after a burn while the air needs it."
    go = _go_settings("lhp-set-purifier_enabled", "Air purifier")
    p = f.get("purifier") or {}
    if p.get("enabled") and p.get("linked"):
        return _step(f, "purifier", "minimum", "Air purifier", "done", why,
                     "On, with its socket%s through Home Assistant." % (" and air sensor" if p.get("sensor") else ""),
                     go=go, optional=True)
    if p.get("enabled"):
        detail = ("On, without a Home Assistant link: the enclosure fan runs on a timer from each burn's energy. A socket "
                  "and an air sensor let it run as long as the air needs.")
    else:
        detail = "Off in the settings."
    return _step(f, "purifier", "minimum", "Air purifier", "optional", why, detail, go=go, optional=True)


# -- medium -------------------------------------------------------------------------------------

def _no_camera(f, sid, level, title, why, go, needs=(), optional=False):
    return _step(f, sid, level, title, "not_applicable", why,
                 "The %s has no camera, so this does not apply." % (f.get("module_name") or "laser module"),
                 go=go, needs=needs, optional=optional)


def _camera(f):
    why = "The 10W's camera takes the photos that show the work under your design in LightBurn."
    title = "The head camera"
    if f.get("has_camera") is False:
        return _no_camera(f, "camera", "medium", title, why, None)
    libs = f.get("camera_libs")
    if libs is False:
        return _step(f, "camera", "medium", title, "attention", why,
                     "numpy and OpenCV are not installed in OctoPrint's Python: the install guide says how to add them.",
                     go=_go_tab("camera", "lhp-go-camera", "Camera tab, Close-up camera"), needs=("machine",))
    if not f.get("touchscreen"):
        return _step(f, "camera", "medium", title, "todo", why,
                     "No touchscreen address: type it in Settings > OctoBurn > Head camera and close-ups (10W) > Touchscreen address (the camera's "
                     "photos come through the touchscreen).",
                     go=_go_settings("lhp-set-headcam_url", "Touchscreen address"), needs=("machine",))
    go = _go_tab("camera", "lhp-go-camera", "Camera tab, Close-up camera")
    if libs is None or f.get("overview") is None:
        return _step(f, "camera", "medium", title, "todo", why, "Not read yet: open the tab once more.", go=go,
                     needs=("machine",))
    if not f.get("overview"):
        return _step(f, "camera", "medium", title, "todo", why,
                     "The touchscreen address is set. Press Overview on the Camera tab: the head moves up to take a "
                     "photo of the whole bed.", go=go, needs=("machine",))
    return _step(f, "camera", "medium", title, "done", why,
                 "Touchscreen address set, numpy and OpenCV installed, an overview taken.", go=go, needs=("machine",))


def _camera_calibration(f):
    why = "The calibration says where each pixel of a photo lies on the bed: without it no close-up can be made."
    title = "A camera calibration in use"
    go = _go_tab("setup", "lhp-go-calib", "Calibrate tab, Close-up camera and red dot")
    needs = ("camera", "first_burn")
    if f.get("has_camera") is False:
        return _no_camera(f, "camera_calibration", "medium", title, why, go, needs)
    model = f.get("camera_model")
    if model is None:
        return _step(f, "camera_calibration", "medium", title, "todo", why,
                     "None in use: print the A4 board, photograph and solve it, burn and photograph the crosses, then "
                     "press Use this calibration (Calibrate tab, Close-up camera and red dot).", go=go, needs=needs)
    span = model.get("z_range") or []
    covers = " for head heights Z %s to %s" % (_mm(span[0]), _mm(span[1])) if len(span) == 2 else ""
    since = " since %s" % model["since"] if model.get("since") else ""
    standoff = f.get("standoff")
    if standoff and not standoff.get("ok"):
        value = _mm(standoff.get("value") or 0)
        if standoff.get("suggest") is not None:
            fix = ("press Set Stand-off to %s mm (Calibrate tab, Close-up camera and red dot)"
                   % _mm(standoff["suggest"]))
        else:
            fix = "no Stand-off fits it: calibrate again with the A4 board"
        return _step(f, "camera_calibration", "medium", title, "attention", why,
                     "In use%s%s, but the Stand-off (%s mm) is outside it, so close-ups are refused: %s."
                     % (since, covers, value, fix), go=go, needs=needs)
    return _step(f, "camera_calibration", "medium", title, "done", why,
                 "In use%s%s%s." % (since, covers, "; the Stand-off (%s mm) fits it" % _mm(standoff["value"])
                                    if standoff and standoff.get("value") is not None else ""), go=go, needs=needs)


def _red_dot(f):
    why = "The red dot measures heights without the probe: focus on material of unknown thickness, and height maps."
    title = "The red dot calibrated"
    go = _go_tab("setup", "lhp-go-calib", "Calibrate tab, Close-up camera and red dot")
    needs = ("camera_calibration",)
    if f.get("has_camera") is False:
        return _no_camera(f, "red_dot", "medium", title, why, go, needs)
    dot = f.get("dot_calibrated")
    if dot:
        return _step(f, "red_dot", "medium", title, "done", why, "Calibrated.", go=go, needs=needs)
    if dot is None:
        return _step(f, "red_dot", "medium", title, "todo", why, "Not read yet: open the tab once more.", go=go,
                     needs=needs)
    return _step(f, "red_dot", "medium", title, "todo", why,
                 "Not calibrated: draw a box on the Camera tab, then do step 4 of Close-up camera and red dot on the "
                 "Calibrate tab.", go=go, needs=needs)


# -- fine ---------------------------------------------------------------------------------------

def _backlash(f):
    why = ("A head that stops short moving right splits lines that should meet: the setting adds the distance back, "
           "and a wrong value makes it worse.")
    title = "X backlash checked"
    go = _go_settings("lhp-set-bridge_backlash_x", "X backlash")
    value, date = f.get("backlash_x") or 0.0, _ticked(f, "backlash")
    if value:
        return _step(f, "backlash", "fine", title, "done", why, "X backlash: %s mm." % _mm(value), go=go,
                     needs=("first_burn",), ticked=True)
    if date:
        return _step(f, "backlash", "fine", title, "done", why, "0 mm (off), checked on %s." % date, go=go,
                     needs=("first_burn",), ticked=True)
    return _step(f, "backlash", "fine", title, "todo", why,
                 "0 mm (off) until measured: burn the split-line test (First setup, Fine), then type the step you "
                 "measure, or tick if there is none.", go=go, needs=("first_burn",), ticked=True)


def _wide_calibration(f):
    why = ("A board that fills the bed, photographed from 80 mm up to the top, holds across the whole bed and "
           "measures the bed's slope and the printer's scale on the way.")
    title = "A wide calibration (large board or two sheets)"
    go = _go_tab("setup", "lhp-go-calib", "Calibrate tab, Close-up camera and red dot")
    needs = ("camera_calibration",)
    if f.get("has_camera") is False:
        return _no_camera(f, "wide_calibration", "fine", title, why, go, needs)
    model = f.get("camera_model")
    if model and model.get("bed_plane"):
        return _step(f, "wide_calibration", "fine", title, "done", why,
                     "In use: made with the bed's slope (the large board or the two sheets), its crosses burned.",
                     go=go, needs=needs)
    detail = ("The calibration in use is from the A4 board. " if model else "") + (
        "Print the large board or the two Letter sheets, take the calibration photos, burn and photograph the "
        "crosses, use it, then raise the Stand-off to 80 mm or more.")
    return _step(f, "wide_calibration", "fine", title, "todo", why, detail, go=go, needs=needs)


def _markers(f):
    why = "Markers printed with a design tell OctoBurn where the print lies, so a cut or burn lines up with it."
    title = "Sheet markers found"
    go = _go_tab("camera", "lhp-go-markers", "Camera tab, Sheet markers")
    needs = ("camera_calibration",)
    if f.get("has_camera") is False:
        return _no_camera(f, "markers", "fine", title, why, go, needs)
    m = f.get("markers")
    if m and m.get("ok"):
        n = m.get("found") or 0
        return _step(f, "markers", "fine", title, "done", why,
                     "The last search found %d marker%s%s." % (n, "" if n == 1 else "s",
                                                             ", %s mm from the layout on average" % _mm(m["rms"])
                                                             if m.get("rms") is not None else ""),
                     go=go, needs=needs)
    if m:
        return _step(f, "markers", "fine", title, "attention", why,
                     "The last search was refused%s: see Sheet markers on the Camera tab, then search again."
                     % (" (%s)" % str(m["message"]).rstrip(".") if m.get("message") else ""), go=go, needs=needs)
    return _step(f, "markers", "fine", title, "todo", why,
                 "No search yet: put a sheet printed with ArUco 4x4 markers on the bed and press Find sheet markers.",
                 go=go, needs=needs)


def _height_map(f):
    why = "On a warped or uneven surface a map makes the head follow it, so the whole burn stays in focus."
    title = "A height map (only for surfaces that are not flat)"
    go = _go_tab("surface", "lhp-go-heightmap", "Surface tab, Height map")
    if f.get("height_map"):
        return _step(f, "height_map", "fine", title, "done", why, "A height map is stored.", go=go, optional=True)
    return _step(f, "height_map", "fine", title, "optional", why, "None stored: only needed for uneven surfaces.",
                 go=go, optional=True)


# -- 3D printing --------------------------------------------------------------------------------

def _bed_mesh(f):
    why = "A stored mesh for each bed temperature puts the right levelling back after the laser has been on."
    go = _go_tab("printing", "lhp-go-bedmesh", "Printing tab, Stored meshes")
    n = f.get("meshes")
    if n:
        return _step(f, "bed_mesh", "printing", "A bed mesh stored", "done", why,
                     "%d mesh%s stored." % (n, "" if n == 1 else "es"), go=go)
    if n is None:
        return _step(f, "bed_mesh", "printing", "A bed mesh stored", "todo", why, "Not read yet: open the tab once more.",
                     go=go)
    return _step(f, "bed_mesh", "printing", "A bed mesh stored", "todo", why,
                 "None stored: with the print head on, read the printer's mesh and save it (Printing tab).", go=go)


def _filament(f):
    why = ("The run-out monitor needs three measurements: the sensor with filament loaded, how long a reading takes, "
           "and the load and unload lengths.")
    title = "Filament run-out measured"
    go = _go_tab("printing", "lhp-go-filament", "Printing tab, Filament")
    fil = f.get("filament") or {}
    missing = [what for key, what in (("polarity", "press Filament is loaded now"), ("timed", "press Time 20 readings"),
                                      ("lengths", "measure the load and unload lengths")) if not fil.get(key)]
    if not missing:
        return _step(f, "filament", "printing", title, "done", why, "All three are measured.", go=go,
                     optional=not fil.get("monitor"))
    if not fil.get("monitor"):
        return _step(f, "filament", "printing", title, "optional", why,
                     "The monitor is off: only needed if you use the filament sensor.", go=go, optional=True)
    return _step(f, "filament", "printing", title, "todo", why,
                 "Still to do: %s (Filament card)." % "; ".join(missing), go=go)


ORDER = (
    lambda f: _manual(f, "safety", "minimum", "Goggles, enclosure and extinguisher",
                      "The beam and its reflections blind, and a burn can catch fire: these stand between you and both."),
    _machine, _kit, _home, _bridge, _lightburn, _bed_focus, _module_gap,
    lambda f: _manual(f, "arming", "minimum", "Arming is your action",
                      "OctoBurn never arms the laser or starts a burn by itself: you arm it on the Burn tab for each "
                      "burn and stay with the machine.",
                      go=_go_tab("burn", "lhp-go-laser", "Burn tab, Laser"), needs=("safety",)),
    _first_burn, _beam_offset, _purifier,
    _camera, _camera_calibration, _red_dot,
    _backlash, _wide_calibration, _markers, _height_map,
    _bed_mesh, _filament,
)

STEP_IDS = ("safety", "machine", "kit", "home", "bridge", "lightburn", "bed_focus", "module_gap", "arming", "first_burn",
            "beam_offset", "purifier", "camera", "camera_calibration", "red_dot", "backlash", "wide_calibration",
            "markers", "height_map", "bed_mesh", "filament")


def steps(facts):
    """The ordered steps for these facts (a dict; anything missing counts as not known)."""
    facts = dict(facts or {})
    facts["ticks"] = clean_ticks(facts.get("ticks"))
    return [make(facts) for make in ORDER]


def counted(step):
    """Whether a step counts towards its level's progress: not optional, and possible on this machine."""
    return not step["optional"] and step["state"] != "not_applicable"


def left(all_steps, level="minimum"):
    """How many of a level's counted steps are not done."""
    return sum(1 for s in all_steps if s["level"] == level and counted(s) and s["state"] != "done")


def next_step(all_steps, levels=LEVELS):
    """The first unfinished counted step whose prerequisites are done (else the first unfinished one)."""
    done = set(s["id"] for s in all_steps if s["state"] == "done")
    open_ = [s for s in all_steps if s["level"] in levels and counted(s) and s["state"] in UNFINISHED]
    for s in open_:
        if all(n in done for n in s["needs"]):
            return s
    return open_[0] if open_ else None


def summary(facts):
    """What the Setup page shows: the steps, each level's progress, the next step and the Minimum count."""
    all_steps = steps(facts)
    printing = "printing" in clean_ticks((facts or {}).get("ticks"))
    shown = [lv for lv in LEVELS if lv != "printing" or printing]
    levels = []
    for lv in shown:
        mine = [s for s in all_steps if s["level"] == lv]
        total = [s for s in mine if counted(s)]
        levels.append(dict(id=lv, name=LEVEL_NAMES[lv], what=LEVEL_WHAT[lv], total=len(total),
                           done=sum(1 for s in total if s["state"] == "done")))
    nxt = next_step(all_steps, shown)
    ticks = clean_ticks((facts or {}).get("ticks"))
    return dict(steps=[s for s in all_steps if s["level"] in shown], levels=levels,
                next=dict(id=nxt["id"], title=nxt["title"], level=nxt["level"]) if nxt else None,
                left=left(all_steps), printing=dict(id="printing", label=TICKS["printing"], done=printing,
                                                     date=ticks.get("printing")))
