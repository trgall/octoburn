# coding=utf-8
"""The machine's frame: where its Y and Z travel end, and the quick-swap kit setting that moves it.

A Snapmaker 2.0 homes to the END of its Y and Z travel, and numbers every other point back from
there. The touchscreen's "Quick Swap Kit" setting (M2000 S11 I<kits>) lowers the firmware's Y max
and Z max by 15 mm (Marlin/Configuration.h, INSTALL_QUICK_CHANGE_ADAPTER_LENGTH_CHANGE_Y / _Z), so
switching it on or off renumbers every physical point by 15 mm in machine Y and Z. It takes
effect at once, with no restart (snapmaker/src/hmi/event_handler.cpp: the machine's position is
recomputed and every axis marked unhomed), so the numbers can move under a connected OctoPrint. Everything
stored as an absolute machine Y or Z (the bed height, the beam offset's Y, the overview pose, the
camera and red-dot calibrations, stored bed meshes, height maps) is then 15 mm out, silently. When
the numbers moved UP after the values were set (the setting switched off), the head goes 15 mm
too LOW: the module's lowest point is a few millimetres above the work at focus.

The "frame" here is the pair (Y max, Z max) from M211. The plugin records it the first time it
reads it, refuses the routines that use stored heights when the machine reports another one, and
changes the record only when the owner confirms it (frame_accept). A file made from now on carries
the frame it was made in; one without is taken as made in the recorded frame.

The kit setting itself is read from M1005, which prints "kits: quick_change_kit" when it is on and
no "kits:" line when it is off (snapmaker/src/gcode/M1005_1007.cpp). Whether the kit is physically
fitted cannot be sensed: it is a question the owner answers once (the quick_swap_fitted setting).

Plain Python: no OctoPrint, nothing sent anywhere.
"""
from __future__ import absolute_import, division

import math
import re

TOLERANCE = 0.5                            # mm: frames this close are the same (M211 prints two decimals)
KIT_SHIFT = 15.0                           # mm the kit setting moves Y max and Z max by
FITTED = ("yes", "no")                     # the answers to "is the quick-swap kit fitted?"
# A levelled print mesh holds the machine Z at which the nozzle touches the bed: 9 is the firmware's
# default for a bed without the kit; with the kit fitted and the touchscreen's setting OFF the bed
# reads about 23 (22.6 to 24.2 seen on an A350), with it ON about 8.
MESH_DEFAULT_Z = 9.0
MESH_KIT_MARGIN = 6.0

_MIN_RE = re.compile(r"Min:\s*X\s*(-?[\d.]+)\s*Y\s*(-?[\d.]+)")
_MAX_RE = re.compile(r"Max:\s*X\s*(-?[\d.]+)\s*Y\s*(-?[\d.]+)")
_MAX_Z_RE = re.compile(r"Max:.*?Z\s*(-?[\d.]+)")
_KITS_RE = re.compile(r"^(?:echo:)?\s*kits:(.*)$", re.IGNORECASE)
_M1005_END_RE = re.compile(r"^(?:echo:)?\s*Machine Size:", re.IGNORECASE)


def limits(lines):
    """((min x, min y), (max x, max y), max z) from an M211 reply; max z is None when the firmware
    does not say. None when the reply holds no limits."""
    text = " ".join(lines or [])
    lo, hi = _MIN_RE.search(text), _MAX_RE.search(text)
    if not lo or not hi:
        return None
    top = _MAX_Z_RE.search(text)
    return ((float(lo.group(1)), float(lo.group(2))), (float(hi.group(1)), float(hi.group(2))),
            float(top.group(1)) if top else None)


def clean(value):
    """(y max, z max) as two finite floats from a stored pair, or None: not stored, or not a pair
    of numbers (a hand-edited file)."""
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    try:
        y, z = float(value[0]), float(value[1])
    except (TypeError, ValueError):
        return None
    if isinstance(value[0], bool) or isinstance(value[1], bool) or not (math.isfinite(y) and math.isfinite(z)):
        return None
    return y, z


def of(y_max, z_max):
    """The frame for an M211 reading, or None when either end is not known."""
    if y_max is None or z_max is None:
        return None
    return clean((y_max, z_max))


def differs(a, b):
    """Two known frames that are not the same. An unknown one (None) never differs: nothing can be
    said about it."""
    a, b = clean(a), clean(b)
    if a is None or b is None:
        return False
    return abs(a[0] - b[0]) > TOLERANCE or abs(a[1] - b[1]) > TOLERANCE


def text(value):
    """"Y347 Z334"."""
    y, z = clean(value)
    return "Y%g Z%g" % (y, z)


def as_list(value):
    value = clean(value)
    return None if value is None else [value[0], value[1]]


def _off(machine, made):
    """"Heights ... are 15.0 mm off": which numbers moved, and by how much."""
    dy, dz = abs(machine[0] - made[0]), abs(machine[1] - made[1])
    if dz > TOLERANCE:
        return "heights", dz
    return "Y positions", dy


def changed_message(machine, recorded):
    """Why everything that uses a stored height is refused: the machine's frame is not the
    recorded one. Starts in lower case and ends without a full stop, like the plugin's other
    refusals; sentence() makes the status line of it."""
    machine, recorded = clean(machine), clean(recorded)
    what, by = _off(machine, recorded)
    return ("the machine's travel now ends at %s; the bed height and calibrations were set when it ended at %s (was "
            "the quick-swap kit setting changed on the touchscreen?). %s stored before the change are %.1f mm off. "
            "Re-set them, then confirm the new travel in OctoBurn's settings (The bed and the laser module, Confirm "
            "the machine's new travel)" % (text(machine), text(recorded), what.capitalize(), by))


def file_message(what, made, machine, redo):
    """Why one stored file is not used: it was made in another frame. what: "the close-up camera
    was calibrated"; redo: what to do about it."""
    made, machine = clean(made), clean(machine)
    kind, by = _off(machine, made)
    return ("%s when the machine's travel ended at %s, and it now ends at %s (was the quick-swap kit setting changed "
            "on the touchscreen?): its %s are %.1f mm off. %s" % (what, text(made), text(machine), kind, by, redo))


def sentence(message):
    """A refusal as a line for the page: a capital first, a full stop last."""
    message = str(message or "").strip()
    if not message:
        return ""
    return message[:1].upper() + message[1:].rstrip(".") + "."


# -- the quick-swap kit: the touchscreen's setting and what is fitted ----------------------------

def kit_flag(lines):
    """The touchscreen's Quick Swap Kit setting from an M1005 reply: True (a "kits:" line naming
    quick_change_kit), False (the whole reply, without one) or None (no M1005 reply in these
    lines, or only part of one: nothing can be said)."""
    whole, flag = False, False
    for line in lines or []:
        line = str(line).strip()
        match = _KITS_RE.match(line)
        if match is not None and "quick_change_kit" in match.group(1).lower():
            flag = True
        if _M1005_END_RE.match(line):
            whole = True                                     # printed after the kits line: the reply got that far
    if flag:
        return True
    return False if whole else None


def fitted_answer(value):
    """"yes", "no" or None (not answered, or anything else) for the quick_swap_fitted setting."""
    value = str(value or "").strip().lower()
    return value if value in FITTED else None


def mesh_mean(grid):
    """The mean of a levelled mesh's nodes, or None for no grid or one with a node that is not a number."""
    values = [z for column in (grid or []) for z in column]
    if not values or not all(isinstance(z, (int, float)) and math.isfinite(z) for z in values):
        return None
    return sum(values) / len(values)


def mesh_hint(mean, flag):
    """What a levelled print mesh says about the kit, as a hint and never a decision: a bed that
    reads far above the firmware's default with the touchscreen's setting off looks like a kit bed.
    None when it says nothing (no levelled mesh, the setting on or not read)."""
    if mean is None or flag is not False or mean <= MESH_DEFAULT_Z + MESH_KIT_MARGIN:
        return None
    return ("The kit looks fitted but the touchscreen setting is off: the levelled print mesh reads Z%.1f on average, "
            "far above the %g a bed without the kit reads" % (mean, MESH_DEFAULT_Z))


WHAT_TO_DO = ("The machine's Y and Z numbers move by %g mm when you do, so heights set before must be set again"
              % KIT_SHIFT)


def kit_status(flag, fitted, hint=None):
    """dict(flag, fitted, mismatch, why) for the status and the Setup page. flag: the touchscreen's
    setting as read (True, False, None); fitted: the owner's answer ("yes", "no", None). A mismatch
    is an answer that disagrees with the setting. why: the warning for a mismatch, else the mesh's
    hint while the question is unanswered, else None."""
    fitted = fitted_answer(fitted)
    why, mismatch = None, False
    if fitted == "yes" and flag is False:
        mismatch = True
        why = ("The quick-swap kit is fitted (your answer in OctoBurn's settings), but the touchscreen's Quick Swap "
               "Kit setting is off: switch 'Quick Swap Kit' on at the touchscreen BEFORE calibrating anything. "
               + WHAT_TO_DO + ".")
    elif fitted == "no" and flag is True:
        mismatch = True
        why = ("The quick-swap kit is not fitted (your answer in OctoBurn's settings), but the touchscreen's Quick "
               "Swap Kit setting is on: switch 'Quick Swap Kit' off at the touchscreen BEFORE calibrating anything "
               "(or correct the answer if the kit is fitted). " + WHAT_TO_DO + ".")
    elif fitted is None and hint:
        why = hint + ". Answer \"Quick-swap kit fitted\" in OctoBurn's settings (The bed and the laser module)."
    return dict(flag=flag, fitted=fitted, mismatch=mismatch, why=why)


def kit_refusal(status, what):
    """Why a calibration that stores absolute heights is not started on a mismatch (None: go on)."""
    if not (status or {}).get("mismatch"):
        return None
    return ("%s is not started: %s To go on anyway, send kit_mismatch_ok: true (the heights it stores are in the "
            "machine's numbers as they are now)" % (what, status["why"]))
