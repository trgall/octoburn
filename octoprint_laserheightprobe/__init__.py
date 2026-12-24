# coding=utf-8
"""OctoBurn, the OctoPrint plugin for the Snapmaker 2.0's lasers (its internal name is still
laserheightprobe, from the touch probe it began with).

This module is the plugin class: the settings, the two permissions, the API commands and routes
behind the tab and the Control tab's Probe here panel, the status, and OctoPrint's G-code hooks.
It is the only file that imports OctoPrint. Every other module in the package is plain Python,
so the tests run whole jobs against a simulated printer and probe.

What it sends to the printer, or lets through to it, apart from reading the printer's state:

- Head moves and a home (G28): the probe's jobs (routine.py, probe.py), the red dot, the head
  camera's photos and close-ups, the marker search, the camera calibrations and the rotary
  measurement.
- The laser. LightBurn's jobs come in through the bridge (grbl_bridge.py) and burn only while
  the laser is armed from OctoBurn's page, which is refused with the door open or the module
  not seated. The pointer is the 10W's own beam capped at pointer_s_max (M3 S) or the 2W IR's
  crosshair, and the red dot is switched with M2002 L. A focus ladder fires the laser too, but
  it is a file handed to the user: nothing here sends it.
- The air purifier's fan (M1011 F, air.py), following a laser job or for its test.
- The bed mesh (M420, M421, G1029): the laser's height map (meshload.py), and for 3D printing
  a stored mesh put back (bedmesh.py).
- Heaters: with a laser fitted a line that heats is refused and the print cancelled
  (gcode_queuing). With the print head fitted, a print that is paused for a filament
  change (filament.py) has its nozzle target lowered and put back, never above what the job had set.
"""
from __future__ import absolute_import

import collections
import contextlib
import functools
import json
import math
import os
import socket
import re
import threading
import time

import flask
import octoprint.plugin
from flask_babel import gettext
from octoprint.access import ADMIN_GROUP, USER_GROUP
from octoprint.access.permissions import Permissions
from octoprint.events import Events

from . import checks, jobio, linkguard, records
from . import calibration, gcode, grbl_bridge, headcam, heightmap, meshload, results, settings as config_module
from . import bedcam, camera_model, closeup_plan, statefile
from . import bedmesh
from . import bedplane
from . import screenlink
from . import air as air_mod, purifier as purifier_mod, redot
from . import filament as filament_mod
from . import setup_guide
from . import frame as machine_frame
from ._build import BUILD
from .closeup_job import CloseupJob
from .closeup_libs import CloseupError, versions as closeup_versions
from .esp import EspError, EspProbe
from .gcode import GcodeBridge
from .routine import Job, TapSession
from .settings import DEFAULTS, SettingsError, routine_config

__plugin_name__ = "OctoBurn"
__plugin_pythoncompat__ = ">=3.9,<4"

LAST_FILE = "last_results.json"
HERE_FILE = "here_results.json"
# The rotary's angle frame across power cycles (head swaps): object angle = firmware B + shift.
B_FRAME_FILE = "b_frame.json"
HANG_FILE = "hang.json"         # the link guard cut the power after a firmware hang: kept until acknowledged
MESH_Z_TOLERANCE = 0.1          # mm: the work offset check's Z slack while a height map is loaded (the A350 model matches to 0.002)
_COUNT_B_RE = re.compile(r"Count .*\bB:\s*(-?\d+)")
# The head height for turning the rotary by hand from the UI: above the chuck jaws and every object
# measured so far (the XY-near-the-chuck rule, 2026-11-19). The Turn button raises the head to this
# (or 10 mm above the highest measured crown, if that is higher) before B moves, and never lowers
# it. A machine Z, fixed: not raised by what is fitted on the bed.
ROTARY_TURN_Z = 160.0
ROTARY_FILE = "rotary.json"
# A rotary housing check that finds the housing within this (mm, in X) of a measurement made with
# X homed by the 10W shows X is still in the 10W's frame: a home made with the probe on the head
# puts X about 12 mm off (2026-11-22), so 3 mm tells the two apart. The "homed with the 10W" note
# is then restored by itself (it is lost when OctoPrint restarts).
FRAME_FROM_HOUSING_MM = 3.0
ROTARY_PARTIAL_FILE = "rotary_partial.json"     # a run that stopped part way, kept to resume from
PIN_FILE = "beam_offset_pin.json"     # the pin-on-the-dot record, kept across a restart
MAP_FILE = "height_map.json"
# Present only while a height map may be in the printer's RAM: the print mesh copy to put back.
MESH_FILE = "mesh_backup.json"
LOG_LINES = 400
# The ESP's probe_check holds three pulses (680 + 100 + 680 ms) and a 50 ms read.
CHECK_WAIT_S = 2.0
# The close-up camera's files, in the plugin data folder's closeup/ folder.
CLOSEUP_DIR = "closeup"
CAMERA_MODEL_FILE = "camera_model.json"
CLOSEUP_FILE = "closeup.jpg"
HEADCAM_POSE_FILE = "headcam.json"     # where the overview photo was taken (the close-up's base)
# The fixed USB bed camera as the close-up base (closeup_base = "usb", bedcam.py), in closeup/.
BEDCAM_MODEL_FILE = "bedcam.json"            # its calibration
BEDCAM_CANDIDATE_FILE = "bedcam_candidate.json"  # a calibration not yet accepted
BEDCAM_PHOTO_FILE = "bedcam.jpg"             # its last overview photo (never headcam.jpg: LightBurn's
BEDCAM_POSE_FILE = "bedcam_pose.json"        # "10W head cam" reads that) and where the head was
BEDCAM_CALIB_PHOTO_FILE = "bedcam_calib.jpg"  # the photo the last crosses calibration used
BEDCAM_SETTLE_S = 1.0                        # after the park move, before the snapshot (the stream lags)
BEDCAM_Y_TOLERANCE = 0.05                    # mm: the bed must be where the calibration was made
PREVIEW_WIDTH = 1200                   # the tab's copy of the close-up image
HEADCAM_STREAMS_MAX = 8                # camera streams open at once (they need no login): more are refused
AIR_TAG = "laserheightprobe-air"        # purifier lines: kept out of the bridge's count
AIR_STEP_S = 2.0
AIR_STATS_FILE = "purifier_stats.json"   # the purifier fan's running time, kept across restarts
AIR_FILTER_EVERY_S = 600.0              # how often the filter's life is read (only while idle)
CALIB_PAPER_H = 0.1          # mm: a calibration board printed on paper
CALIB_PAPER_MAX = 10.0       # card or foam board; nothing thicker lies flat enough
MARKS_BY = "marks_by.json"   # beside a cross session's marks.json: the build and detector that made the marks
CALIB_BED_STEP = 1.0         # mm between the bed surface under a board and under its crosses: more is another setup
# The camera calibrations that were in use before, kept beside the one in use under the time each
# was replaced (camera_model.replaced-20261207-153012.json), the newest few.
CAMERA_MODEL_KEPT = re.compile(r"^camera_model\.replaced-(\d{8}-\d{6})\.json$")
CAMERA_MODELS_KEPT = 5
DOT_MODEL_FILE = "dot_model.json"       # the red autofocus dot's calibration (redot.py)
BED_PLANE_FILE = "bed_plane.json"       # the bed's slope that Flat mode may follow (bedplane.py)
# A calibration or marker session's folder name, as the plugin makes them (20261207-153012): digits,
# "-" and "_" only, the whole name (fullmatch: "$" would also take a trailing new line), so a name
# from a request can never leave its folder.
SESSION_NAME = re.compile(r"[0-9][0-9_-]{0,31}")
# The tick box on the Calibrate tab's camera card that the calibration photos and the red dot need.
CALIB_CLEAR_BOX = "The bed holds nothing but the board (or the markers' or crosses' sheet)"
# The paper check before the crosses are burned reads the overview photo: one this old or newer is
# used as it is, an older one is taken again first (only when asked: photo true).
PAPER_PHOTO_S = 15 * 60.0
# A recorded cross is checked against the paper in the overview photo when that photo was taken no
# longer than this before the burn (or any time after it): an older photo may show another sheet.
PAPER_BEFORE_S = 2 * 3600.0
# flat mode's lift on long moves (the setting flat_hop): its box beside Arm the laser, and the warning while it is off
LIFT_BOX = "Lift the head on long moves"
NO_LIFT = "No lift on long moves: keep the bed clear of anything taller than the work"
# The red dot's reading heights below are MACHINE Z (plus what is fitted on the bed), not heights
# above the work. What clears under the module with the head at Z is Z - the bed's focus Z +
# module_gap, so "60 mm objects", "~35 mm" and _dot_read's "~89 mm at Z100" hold for the machine
# they were measured on and change with a machine's bed focus Z and its module gap (a nozzle that
# leaves 2 mm takes 8 mm off each). The heights are not changed for a machine; each red-dot
# routine works its own clearance out before it moves and refuses when it is too little
# (_dot_clearance: against closeup_max_height and closeup_min_clearance).
DOT_Z_HIGH = 170.0                      # the first red-dot reading: high enough for 60 mm objects
DOT_STANDOFF = 100.0                    # the second: this far above the first reading's surface
DOT_AGREE_MM = 0.5                      # the two readings must agree this well
DOT_CALIB_Z = (100.0, 120.0, 140.0, 160.0, 180.0)
# The enclosure door, where it gates a head that moves by itself: a "closed" older than this is
# read again first (M1010). The firmware reports the door when it changes, but only while a laser
# is fitted, and a report can be lost; an "open" is believed whatever its age.
DOOR_FRESH_S = 60.0
DOT_Z_MIN = 90.0                        # no red-dot reading from below this head height (the calibration's floor)
DOT_ROTARY_CLEAR = 80.0      # mm the head stays above the rotary object's highest top for a red-dot check
DOT_ROTARY_TRAVEL = 290.0    # head Z for moves across the rotary
DOT_CALIB_SPREAD = 8.0       # mm the dot may wander over flat paper across the calibration heights: the
                             # default ray is one module's, and 3 degrees of difference is 5 mm over 80 mm
DOT_CALIB_SPREAD_AIMED = 2.0 # ... and once it is aimed with the module's own ray
DOT_CALIB_HEIGHT = 1.5       # mm the paper may seem to stand above the bed (redot.surface_above_bed)
DOT_CALIB_BEND = 0.5         # mm the dot may leave a straight line against the head's height
DOT_Z_FEED = 1500                       # Z travel between readings (the close-up settle uses the same)
DOT_MAP_Z = 100.0                       # a red-dot map reads every point from here (surfaces up to ~35 mm)
DOT_MAP_MAX_POINTS = 120
SURFACE_LIFT_MAX = 50.0                 # mm a surface-mode dry run may be raised by (#87)
MAP_PREVIOUS_FILE = "height_map_previous.json"   # the map a red-dot map replaced
OBSTACLES_FILE = "obstacles.json"               # tall objects on the bed, LightBurn boxes + top height
FLAT_BELOW_BED_MM = 3.0                         # mm: a flat focus this far under the bare bed's is refused (the bed is ~1.8 mm uneven)
# An obstacle counts (flat burns refuse to pass the module over it) when its top is above the burn
# surface + module_gap - a margin (_obstacle_margin): this, but never more than half the gap. With
# the 10 mm gap of a bare hood the threshold is 8 mm above the work; with a 2 mm gap (an
# air-assist nozzle) it is 1 mm, not 0: at 0 the red dot's own noise on flat paper made every
# mapped sheet an obstacle (_dot_map), and anything on the list counted in every burn.
OBSTACLE_CLEARANCE_MARGIN = 2.0                 # mm: an object this close to the module's underside counts
BED_MAP_FILE = "height_map_bed.json"             # the last probed (whole-bed) map, kept for "Back to the bed map"
# the light's ray before any calibration (measured 2026-11-21): where it is level with the head,
# and its direction, head-relative in the bed frame. One module's (31.4 degrees off vertical;
# another 10W measured 28.7): it only aims the calibration's first photos, and the red-dot
# calibration replaces it, refusing a module further off than DOT_CALIB_SPREAD allows.
DOT_RAY = ((19.4, -0.4, 0.0), (-0.5209, 0.0141, -0.8535))
AIR_TEST_MAX_S = 10.0                  # the Test button: a few seconds of fan, no more (the filter)
# 3D printing: the bed mesh (bedmesh.py)
BED_ALLOW_S = 600.0                    # "Print anyway" covers the next print started within this time
BED_SAME_START_S = 30.0                # the start script hook and the PrintStarted event of one print
BED_READ_S = 30.0                      # M1006 and M420 V answer at once
BED_HOME_S = 240.0                     # ... but after the job's G28 only once the home has finished
BED_JOB_LINES = 20000                  # how far into a job's file its bed temperature is looked for


# A loose box for positions (mm) and heights (mm) that arrive through the API, where the real
# check comes later and is finer (the soft limits read from the printer, the bed's size, the M114
# read-back): the settings' own box for points, and the top of their Z range.
XY_BOX = config_module.XY_LIMIT
Z_BOX = config_module.RANGES["safe_z"][1]


def _float(data, key, required=True):
    """A number from the API whose range the caller checks itself: never NaN or an infinity."""
    value = (data or {}).get(key)
    if value is None or value == "":
        if required:
            raise ValueError("%s is missing" % key)
        return None
    return checks.finite(value, key)


def _finite(key, value):
    """value as a number, or ValueError. Never NaN or infinity (JSON lets both through): a NaN
    passes every "is it too high" check and would end up in a G-code line. For a number with no
    range of its own; one that has a range goes through _number."""
    return checks.finite(value, key)


def _number(data, key, lo, hi, default=checks.REQUIRED, whole=False, unit="mm", what=None):
    """One number from an API request, checked (checks.number): finite and within lo..hi, or a
    ValueError that says the range. Every number that becomes a coordinate, a feed, a power, a
    height or a count goes through here (or through settings.number, for the ones that are also
    settings)."""
    return checks.number((data or {}).get(key), what or key, lo, hi, default=default, whole=whole, unit=unit)


def _box(data, key="box"):
    """[x0, y0, x1, y1] in LightBurn mm from an API request: four finite numbers."""
    box = (data or {}).get(key)
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        raise ValueError("%s must be [x0, y0, x1, y1] in LightBurn mm" % key)
    return checks.numbers(box, key, -XY_BOX, XY_BOX, count=4, unit="mm")



_HEAT_TARGET_RE = re.compile(r"([SR])\s*(-?(?:\d+\.?\d*|\.\d+))", re.I)


def _heats(cmd):
    """True when a heater line (M104, M109, M140, M190) sets a target above 0: by S, or by R
    (M109 R200 and M190 R60 wait for the temperature like S, heating up or cooling down to it).
    The comment is left out, and a word written against the code ("M104S200") or with a space
    before its number counts, as the firmware reads it."""
    text = (cmd or "").split(";", 1)[0]
    return any(float(value) > 0 for _, value in _HEAT_TARGET_RE.findall(text))


def _obstacle_margin(module_gap):
    """How far under the module's lowest point an object already counts as an obstacle (mm):
    OBSTACLE_CLEARANCE_MARGIN, or half the module gap when that is less, so that the threshold
    (the gap less this) stays above the burn surface for any gap above 0."""
    return min(OBSTACLE_CLEARANCE_MARGIN, max(0.0, float(module_gap)) / 2.0)


_G28_RE = re.compile(r"^\s*G28(?![\d.])(.*)$", re.I)


def _g28_axes(cmd):
    """The axes a G28 line names, as a set of "X", "Y", "Z" (empty for a bare G28, which homes all
    three), or None when the line is not a G28. The comment is left out."""
    found = _G28_RE.match((cmd or "").split(";", 1)[0])
    if found is None:
        return None
    return {letter for letter in found.group(1).upper() if letter in "XYZ"}


def _g28_homes_x(cmd):
    """True when this G28 homes X: a bare G28 (all axes) or one that names X."""
    axes = _g28_axes(cmd)
    return axes is not None and (not axes or "X" in axes)


def _g28_homes_all(cmd):
    """True when this G28 homes X, Y and Z: a bare G28, or one that names all three. What "homed
    since the printer connected" means: a "G28 Z" or a "G28 X Y" leaves an axis where a power
    cycle or a stall put it."""
    axes = _g28_axes(cmd)
    return axes is not None and (not axes or axes == {"X", "Y", "Z"})


def _laser_seated(detected):
    """Is the laser on the head (so there is no probe pin to stow)? Told by its tilt sensor: about
    level when seated, on its side (roll near -90) when parked off the platform for a probe swap.
    Not by the security state: an open enclosure door sets a bit in it too, and the rotate buttons
    are used with the door open (2026-11-23: they tried to stow an unplugged probe and timed out)."""
    d = detected or {}
    if not d.get("laser"):
        return False
    sec = d.get("security") or {}
    roll, pitch = sec.get("roll"), sec.get("pitch")
    if isinstance(roll, (int, float)) and isinstance(pitch, (int, float)):
        return abs(roll) < 30 and abs(pitch) < 30
    return sec.get("state", 1) == 0

class _OctoSender(object):
    """The bridge's way to the printer: OctoPrint's queue, tagged so the sent hook can count."""

    def __init__(self, plugin):
        self.p = plugin

    def send(self, lines, counted, gen=None):
        if counted:
            tags = {grbl_bridge.TAG, "%s-gen:%d" % (grbl_bridge.TAG, gen or 0)}
        else:
            tags = {grbl_bridge.TAG + "-direct"}
        self.p._printer.commands(list(lines), tags=tags)

    def urgent(self, lines):
        # M410 is one of OctoPrint's emergency commands (serial.emergencyCommands): it goes out
        # ahead of OctoPrint's own queue. The firmware still parses it behind what it holds.
        self.p._printer.commands(list(lines), tags={grbl_bridge.TAG + "-direct"}, force=True)

    def position(self):
        lines = self.p._bridge.run([], 15.0)
        found = gcode.position(lines)
        if found is None:
            return None
        b = gcode.b_position(lines)
        return (found[0], found[1], found[2], b or 0.0)


def rotary_mismatch(mode, lines):
    """None when M114 agrees with the mode, else why not. The firmware adds "B:" to M114 only
    while the rotary module is online, and prints "B unusable" when it is attached but cannot
    be used (Snapmaker2-Controller report_current_position)."""
    if mode not in ("rotary", "flat", "surface"):
        return None
    if gcode.position(lines) is None:
        return "the printer did not report its position (M114), so the rotary cannot be checked"
    attached = gcode.b_position(lines) is not None
    if any("B unusable" in line for line in lines):
        return "the printer says the rotary module is unusable (M114): reseat it and power-cycle"
    if mode == "rotary" and not attached:
        return ("the printer does not report the rotary module (no B in M114): plug it in and "
                "power-cycle, or pick flat")
    if mode in ("flat", "surface") and attached:
        return ("the rotary module is attached (M114 reports B): take it off the bed for a %s "
                "job, or pick rotary" % mode)
    return None


def _bytes_file(name, body):
    """A file object for the file manager: OctoPrint's StreamWrapper, or the same interface."""
    import io
    try:
        from octoprint.filemanager.util import StreamWrapper
        return StreamWrapper(name, io.BytesIO(body))
    except ImportError:
        class _Bytes(object):
            filename = name

            def save(self, path):
                with open(path, "wb") as f:
                    f.write(body)

            def stream(self):
                return io.BytesIO(body)
        return _Bytes()


def _work_origin(shift):
    """Why a mode or a camera routine is refused with a work origin (a G92 or a touchscreen origin) in
    force, with what clears it. The automatic home reads the numbers from WorkOffsetError.shift."""
    return ("the printer has a work origin set (a work offset of X%+.2f Y%+.2f Z%+.2f; the touchscreen often leaves "
            "one): home the machine from OctoPrint (G28) to clear it, then try again" % tuple(shift))


class Stopped(Exception):
    """A routine that moves the head inside its own request was told to stop (the door opened,
    Stop, a disconnect). Not a ValueError on purpose: the routines that skip a point on a
    ValueError must not skip this."""


class WorkOffsetError(ValueError):
    """The mode check's refusal of a work offset (dx, dy, dz in .shift): the automatic home tells it
    from the other refusals by its type, not its words."""

    def __init__(self, message, shift):
        ValueError.__init__(self, message)
        self.shift = shift


class LaserHeightProbePlugin(
    octoprint.plugin.SettingsPlugin,
    octoprint.plugin.TemplatePlugin,
    octoprint.plugin.AssetPlugin,
    octoprint.plugin.SimpleApiPlugin,
    octoprint.plugin.StartupPlugin,
    octoprint.plugin.ShutdownPlugin,
    octoprint.plugin.EventHandlerPlugin,
    octoprint.plugin.BlueprintPlugin,
):

    def __init__(self):
        self._bridge = None
        self._air = None                          # air_mod.AirController once started
        self._dot_last = None                     # the last red-dot height
        self._job = None
        self._queue = None                        # the job queue (jobrunner.JobRunner) once started
        self._lock = threading.RLock()
        self._log = collections.deque(maxlen=LOG_LINES)
        self._progress = None
        self._last = None
        self._last_error = None
        self._held = False
        self._clock = time                    # the tests put a fake clock here
        self._session = TapSession()          # the once-per-session tap test
        self._headcam_get = headcam.http_get  # the tests put a fake touchscreen here
        self._here = dict(points=[], datum=None)
        self._grbl = None              # the LightBurn bridge (grbl_bridge.Bridge)
        self._grbl_server = None
        self._grbl_client = None
        self._grbl_session = None      # the one connection being served: dict(who, conn, stop, thread)
        self._grbl_lock = threading.Lock()
        self._grbl_stop = threading.Event()
        self._rotary = None
        self._b_frame = dict(last_b=0.0, shift=0.0, check=False)
        self._b_frame_saved = 0.0
        self._detected = None                 # what the printer says is fitted (_detect)
        self._security_seen = None            # (time, dict) of the last laser safety report
        self._door = None                     # (time, "open" | "closed") from M1010 or the firmware's events
        self._door_none = None                # when M1010 last answered with no door at all (no enclosure), this connection
        self._moving = None                   # dict(what, stop, why) while a routine moves the head inside its request
        self._damaged = {}                    # what could not be read or shown -> why (a damaged stored file), for the status
        self._setup_seen = {}                 # the Setup page's facts read from files, kept from the last full status
        self._screen_photo = None             # the last photo fetched from the touchscreen, whoever asked for it
        # one bridge mode is worked out at a time: the automatic mode's step ran alongside a mode being
        # set by hand and overwrote it a second later (2026-11-30 15:30: Z89.15 for the 2W IR became Z22.21)
        self._mode_lock = threading.RLock()
        self._door_opens = 0                  # how often "open" was reported, so arming can tell it changed
        self._pin = "up"                      # as last commanded by hand; the ESP cannot say
        self._map = None                      # the last heightmap.build() result
        self._mesh = None                     # dict(backup=..., loaded_at=...) while loaded
        self._mesh_warning = None
        self._camera_model = None             # the close-up camera model (camera_model.json)
        self._closeup_jpeg = None             # the last close-up image, served to LightBurn
        self._closeup_preview = None          # a light copy for the OctoPrint tab
        self._closeup_photos_time = None      # when the last close-up's tiles were taken
        self._closeup_disk_read = False       # the last close-up read back from disk (after a restart)
        self._closeup_last = None             # what it was: tiles, height, seam, time
        self._closeup_request = None          # the last box, height and stand-off (M240 P1)
        self._closeup_tiles = []              # [(jpeg, (x, y, z))] of the last close-up
        self._closeup_base = None             # (key, canvas) of the overview resampled
        self._headcam_pose = None             # where the overview photo was taken
        self._homed = False                   # a G28 of all three axes sent since the printer connected
        self._closeup_h = 0.0                 # the height the last close-up's tiles were placed at
        # the fixed USB bed camera (closeup_base = "usb"); the tests put a fake camera here
        self._bedcam_get = functools.partial(headcam.http_get, what="the bed camera")
        self._bedcam_settle_s = BEDCAM_SETTLE_S
        self._bedcam_cache = None             # its calibration (closeup/bedcam.json)
        self._bedcam_jpeg = None              # its last overview photo
        self._bedcam_pose_cache = None        # where the head was parked for it
        # 3D printing: the bed mesh (bedmesh.py)
        self._bed_reading = None              # the printer's mesh as last read (bedmesh.parse_m420, head, at, line)
        self._bed_job = None                  # the print job the guard is looking after
        self._bed_last = None                 # what the guard last did, for the page
        self._bed_allow_until = 0.0           # "Print anyway": the next print start before this is not held
        self._bed_lock = threading.Lock()
        self._bed_begin_lock = threading.Lock()   # the guard failing to start is said once per print
        self._bed_begin_failed_at = 0.0
        self._bed_store_cache = None
        # the machine's frame (frame.py): the travel's ends as last read from M211, and the kit setting from M1005
        self._frame_machine = None            # (y max, z max), None until read on this connection
        self._limits_seen = None              # the last M211 reading on this connection: (min x, y), (max x, y), max z
        self._frame_told = None               # the (machine, recorded) pair the change was last announced for
        self._frame_lock = threading.Lock()   # one announcement per change, whichever thread reads it first
        self._kit_flag = None                 # the touchscreen's Quick Swap Kit setting: True, False, None (not read)
        self._screen_wait = None              # the touchscreen link's request waiting to be accepted on its screen
        self._screen_lock = threading.Lock()

    # -- permissions ------------------------------------------------------

    def get_additional_permissions(self):
        """Two permissions, split by what the action can do to the machine.

        VIEW reads (the status, the results, the photos, the files the plugin hands out) and
        may stop what is running. PROBE is everything that moves the head, changes a setting or
        a stored result, or arms the laser, so it is kept to administrators by default. Which
        command and which route needs which: COMMAND_PERMISSIONS and ROUTE_PERMISSIONS.
        """
        return [
            {
                "key": "VIEW",
                "name": "View OctoBurn",
                "description": gettext(
                    "Allows reading the status, the results and the photos, downloading the files "
                    "OctoBurn makes, and stopping what is running."
                ),
                "default_groups": [USER_GROUP, ADMIN_GROUP],
                "roles": ["view"],
            },
            {
                "key": "PROBE",
                "name": "Run OctoBurn (probe, camera, laser)",
                "description": gettext(
                    "Allows everything that moves the head or changes something: probing, photos "
                    "and calibrations, the bed mesh, OctoBurn's settings and stored results, and "
                    "arming the laser for LightBurn."
                ),
                "default_groups": [ADMIN_GROUP],
                "roles": ["probe"],
            },
        ]

    # Which permission each API command needs. A command missing from here is refused, so a
    # new command cannot be added without deciding who may run it. Anyone who can watch a job
    # can stop it.
    COMMAND_PERMISSIONS = {
        "here": "PROBE",
        "detect": "PROBE",
        "rotary_template": "VIEW",
        "closeup_plan": "PROBE",
        "closeup": "PROBE",
        "closeup_clear": "PROBE",
        "burns_clear": "PROBE",
        "closeup_calib_capture": "PROBE",
        "closeup_calib_paper": "PROBE",                      # may take the overview photo (the head moves)
        "closeup_calib_solve": "PROBE",
        "closeup_calib_tie": "PROBE",
        "closeup_calib_accept": "PROBE",
        "closeup_calib_discard": "PROBE",
        "closeup_calib_restore": "PROBE",
        "closeup_standoff": "PROBE",
        "markers_find": "PROBE",
        "markers_last": "VIEW",
        "bedcam_calibrate": "PROBE",
        "rotary": "PROBE",
        "rotary_check": "PROBE",
        "rotary_verify": "PROBE",
        "rotary_translate": "PROBE",
        "rotary_turn": "PROBE",
        "bridge_mode": "PROBE",
        "job_load": "PROBE",
        "job_start": "PROBE",
        "job_hold": "PROBE",
        "job_stop": "PROBE",
        "job_clear": "PROBE",
        "job_band": "PROBE",
        "job_rebind": "PROBE",
        "job_report": "VIEW",
        "job_hang_ack": "PROBE",
        "rotary_profile": "PROBE",
        "rotary_export": "VIEW",
        "rotary_import": "PROBE",
        "rotary_runout": "PROBE",
        "rotary_trust": "PROBE",
        "rotary_save": "PROBE",
        "rotary_load": "PROBE",
        "rotary_forget": "PROBE",
        "rotary_library": "VIEW",
        "bridge_laser": "PROBE",
        "bridge_pointer": "PROBE",
        "pointer": "PROBE",
        "beam_offset": "PROBE",
        "tap_test": "PROBE",
        "here_datum": "PROBE",
        "here_clear": "PROBE",
        "here_as_reference": "PROBE",
        "here_as_bed": "PROBE",
        "head_photo": "PROBE",
        "start": "PROBE",
        "calibrate_probe": "PROBE",
        "abort": "VIEW",
        "purifier_stop": "VIEW",
        "ready_to_print": "PROBE",
        "map_bed": "PROBE",
        "focus_frame": "PROBE",
        "set_option": "PROBE",
        "set_platform": "PROBE",
        "flat_hop": "PROBE",
        # the focus ladder's answer: both change the selected module's focus offset (a setting)
        "focus_ladder_use": "PROBE",
        "focus_ladder_back": "PROBE",
        # the bed's slope for Flat mode: measured with the red dot (moves the head, no laser), kept
        # as a candidate until it is used; following it is a switch that asks first
        "bed_plane_measure": "PROBE",
        "bed_plane_use": "PROBE",
        "bed_plane_discard": "PROBE",
        "bed_plane_follow": "PROBE",
        "bed_plane_set": "PROBE",
        "bed_plane_anchor": "PROBE",
        # the touchscreen link (screenlink.py): reading asks the touchscreen for a session, which shows on
        # its screen; the push and the restore write its camera calibration. None moves the head
        "screen_read": "PROBE",
        "screen_calib_preview": "PROBE",
        "screen_calib_push": "PROBE",
        "screen_calib_restore": "PROBE",
        "frame_accept": "PROBE",
        "obstacle_add": "PROBE",
        "dot_rotary_check": "PROBE",
        "obstacle_clear": "PROBE",
        "ready_for_laser": "PROBE",
        "dot_calibrate": "PROBE",
        "dot_measure": "PROBE",
        "dot_focus": "PROBE",
        "dot_map": "PROBE",
        "purifier_test": "PROBE",
        "position": "PROBE",
        "set_height": "PROBE",
        "set_xy_offset": "PROBE",
        "save_points": "PROBE",
        "grid": "VIEW",
        "select_module": "PROBE",
        "set_offset": "PROBE",
        "table": "VIEW",
        "probe_status": "VIEW",
        "deploy": "PROBE",
        "stow": "PROBE",
        "reset": "PROBE",
        "check": "PROBE",
        "set_od_mode": "PROBE",
        "map_build": "PROBE",
        "map_load": "PROBE",
        "map_restore": "PROBE",
        # 3D printing: the bed mesh. Reading sends G-code, so it needs the same permission as writing.
        "mesh_read": "PROBE",
        "mesh_save": "PROBE",
        "mesh_import": "PROBE",
        "mesh_compare": "VIEW",
        "mesh_delete": "PROBE",
        "mesh_restore": "PROBE",
        "mesh_allow": "PROBE",
        # the Setup page's manual ticks: a setting, saved like the tab's other switches
        "setup_tick": "PROBE",
    }

    @staticmethod
    def _allowed(key):
        return getattr(Permissions, "PLUGIN_LASERHEIGHTPROBE_" + key).can()

    # -- settings ---------------------------------------------------------

    def get_settings_defaults(self):
        return dict(DEFAULTS)

    # 2: bridge_backlash_x's default went from 0.52 mm (the value measured on the machine the
    #    bridge was written on) to 0 (off until measured). See on_settings_migrate.
    # 3: map_focus_gap ("Laser focus gap") merged into module_gap ("Module gap").
    SETTINGS_VERSION = 4
    BACKLASH_X_BEFORE = 0.52                  # the default of settings version 1

    def get_settings_version(self):
        return self.SETTINGS_VERSION

    def on_settings_migrate(self, target, current):
        """OctoPrint stores only the settings that differ from the defaults, so a changed default
        changes every install that never set that value. Called once, at the first start with a
        newer settings version (current: the stored one, or None when none was stored).

        None is a new install, which has nothing to keep and gets the defaults as they are now, or
        one from before any version was stored: OctoPrint does not tell the two apart, but only
        an old one has settings or files (_used_before), and that one is taken through every step.

        From 1: an install that never set bridge_backlash_x has been burning with 0.52 mm of X
        backlash compensation. It keeps that (written into its settings now) and is told once,
        in the log. Left alone: a value that is stored, and an install that already holds a
        setting which only exists since the default became 0 (auto_home): that one has been
        running with 0, and 0.52 would be a change.

        From 2: "Laser focus gap" (map_focus_gap, the height map's warning) and "Module gap"
        (module_gap, close-ups and the obstacle guard) were the same distance asked for twice, and
        an owner who measured the nozzle put it in one and not the other. They are one setting
        now, module_gap: the smaller of the two that were set (settings.merged_gap).

        From 3: the Module gap is at most the bare hood's 10 mm (a larger one would let the guards
        pass taller objects). A stored one above that is out of range now, and the bridge would not
        start: it becomes 10. Every other stored value stays as it is."""
        if current is None:
            try:
                used = self._used_before()
            except Exception:                                # noqa: BLE001 - a start-up must not fail on this
                self._logger.exception("could not tell whether this install has settings from before the settings had "
                                       "a version: check bridge_backlash_x in the settings (its default changed from "
                                       "%.2f mm to 0)" % self.BACKLASH_X_BEFORE)
                return
            if not used:
                return
            current = 1
        if current < 2:
            try:
                self._migrate_backlash()
            except Exception:                                # noqa: BLE001 - a start-up must not fail on this
                self._logger.exception("could not carry the X backlash setting over: check bridge_backlash_x in the "
                                       "settings (its default changed from %.2f mm to 0)" % self.BACKLASH_X_BEFORE)
        if current < 4:
            try:
                self._migrate_gap()
            except Exception:                                # noqa: BLE001 - a start-up must not fail on this
                self._logger.exception("could not merge the Laser focus gap (map_focus_gap) into the Module gap "
                                       "(module_gap): check the Module gap in the settings")

    def _stored_settings(self):
        """What is stored for this plugin (config.yaml), without the defaults."""
        stored = dict(self._settings.global_get(["plugins", self._identifier], merged=False) or {})
        stored.pop("_config_version", None)
        return stored

    def _used_before(self):
        """Has this install been used? It has stored settings, or files in its data folder."""
        if self._stored_settings():
            return True
        folder = self.get_plugin_data_folder()
        return os.path.isdir(folder) and any(n.endswith(".json") for n in os.listdir(folder))

    def _migrate_backlash(self):
        stored = self._stored_settings()
        if stored.get("bridge_backlash_x") is not None:
            return
        if stored.get("auto_home") is not None:
            self._log_line("Settings updated: X backlash compensation (bridge_backlash_x) is not set and stays at "
                           "its default, 0 mm.")
            return
        self._settings.set(["bridge_backlash_x"], self.BACKLASH_X_BEFORE)
        self._logger.warning(
            "Settings updated: the default X backlash compensation changed from %.2f mm to 0 (it was one machine's "
            "measured value). This install had been using %.2f mm and keeps it: bridge_backlash_x is now set to "
            "%.2f in the settings. Measure your own machine's backlash and set it there (0 if it has none), then "
            "set the bridge mode again.", self.BACKLASH_X_BEFORE, self.BACKLASH_X_BEFORE, self.BACKLASH_X_BEFORE)
        self._log.append("%s  Settings updated: X backlash compensation kept at %.2f mm, the old default this "
                         "install had been using. It was one machine's measured value: measure yours and set "
                         "bridge_backlash_x (0 if it has none)." % (time.strftime("%H:%M:%S"), self.BACKLASH_X_BEFORE))

    def _migrate_gap(self):
        stored = self._stored_settings()
        old = stored.get("map_focus_gap")
        if old not in (None, ""):
            had = self._settings.get(["module_gap"])
            gap = config_module.merged_gap(had, old)
            self._settings.set(["module_gap"], gap)
            self._settings.set(["map_focus_gap"], None)       # it has no default any more: this removes it
            stored["module_gap"] = gap
            self._logger.info("Settings updated: the Laser focus gap (%s mm) and the Module gap (%s mm) are one "
                              "setting now, the Module gap: %g mm", old, had, gap)
            self._log.append("%s  Settings updated: the Laser focus gap and the Module gap are one setting now, the "
                             "Module gap: %g mm (the smaller of the two that were set)." % (time.strftime("%H:%M:%S"), gap))
        top = config_module.RANGES["module_gap"][1]
        try:
            gap = float(stored.get("module_gap"))             # (the settings page may have stored it as text)
        except (TypeError, ValueError):
            gap = 0.0
        if gap > top:
            self._settings.set(["module_gap"], top)           # out of range now, and the bridge would not start
            self._logger.info("Settings updated: the Module gap was %g mm and is now %g mm, the most it can be (the "
                              "bare hood's)", gap, top)
            self._log.append("%s  Settings updated: the Module gap was %g mm and is now %g mm, the most it can be "
                             "(the bare 10W hood's). Measure it with what is fitted under the module."
                             % (time.strftime("%H:%M:%S"), gap, top))

    def on_settings_save(self, data):
        """Check the settings before they are saved, not after. A save that is refused changes
        nothing of the plugin's settings, and says so in the page: OctoPrint itself only logs the
        exception and answers the save as if it had worked (its settings API catches whatever a
        plugin's on_settings_save raises), so the dialog would close without a word."""
        # the Setup page's ticks are set by its own tick boxes only: a settings dialog opened before a tick
        # would otherwise save its older copy over it
        # likewise the recorded machine travel: set by the first reading and by frame_accept only
        # and flat mode's lift on long moves: set by its box on the Burn pane only (flat_hop), which asks
        # before it is switched off, refuses during a job and tells the mode that is set
        data = dict((k, v) for k, v in (data or {}).items()
                    if k not in ("setup_ticks", "frame_y_max", "frame_z_max", "flat_hop",
                                 "bed_plane_follow"))            # its box on the Calibrate tab only (bed_plane_follow)
        merged = self._config()
        merged.update(dict((k, v) for k, v in data.items() if k in DEFAULTS))
        try:
            # safe_z and z_floor may still be unset here; every job requires them.
            routine_config(merged, require_heights=False)
            if any(k in (data or {}) for k in config_module.LINK_KEYS):      # (not for an old bad value elsewhere)
                config_module.link_config(merged)
            if any(k in (data or {}) for k in ("lightburn_host", "job_notify_service")):
                config_module.job_config(merged)
            self._fil().check_settings(merged)             # filament: ranges, park position, polarity
        except (SettingsError, filament_mod.FilamentError) as exception:   # filament: its refusals too
            self._logger.warning("refused a settings save: %s", exception)
            message = ("The OctoBurn settings were NOT saved: %s. Nothing in OctoBurn's settings was changed: "
                       "open the settings again, correct that value and save." % str(exception).rstrip("."))
            self._settings_refused = dict(time=time.time(), message=message)
            self._log_line(message)
            try:
                self._plugin_manager.send_plugin_message(self._identifier, dict(
                    type="refused", title="OctoBurn settings not saved", message=message))
            except Exception:                                # noqa: BLE001 - the refusal itself must still be raised
                self._logger.exception("could not tell the page that the settings were not saved")
            raise ValueError(str(exception))
        platform = self._settings.get(["platform_height"])
        octoprint.plugin.SettingsPlugin.on_settings_save(self, data)
        self._platform_changed(platform, self._settings.get(["platform_height"]))
        self._settings_refused = None
        self._air_reconfigure()
        self._link_reconfigure()

    def get_settings_restricted_paths(self):
        # the Home Assistant token: admins only, never in a page for other users
        return dict(admin=[["purifier_ha_token"]])

    def _config(self):
        return dict((key, self._settings.get([key])) for key in DEFAULTS)

    def _store(self, values):
        """Write settings from code, and tell open pages to reload them."""
        for key, value in values.items():
            self._settings.set([key], value)
        self._settings.save(trigger_event=True)

    def _checked(self):
        try:
            return routine_config(self._config())
        except SettingsError as exception:
            raise ValueError("the settings are not safe to use: %s" % exception)

    def _checked_loose(self):
        """The settings, allowing safe_z and z_floor to be unset (for actions that do not move)."""
        try:
            return routine_config(self._config(), require_heights=False)
        except SettingsError as exception:
            raise ValueError("the settings are not valid: %s" % exception)

    def _esp(self, config=None):
        config = config or self._checked_loose()
        if not config["esp_url"]:
            raise ValueError(config_module.NO_PROBE)         # an owner without the home-made probe: said plainly
        return EspProbe(config["esp_url"], config["http_timeout"], logger=self._logger)

    # -- templates and assets ---------------------------------------------

    def is_template_autoescaped(self):
        return True

    def get_template_vars(self):
        """For the templates, as plugin_laserheightprobe_<name>: which build of the fork this is
        (_build.py), shown at the bottom of the tab."""
        return dict(build=BUILD)

    def get_template_configs(self):
        return [
            dict(type="tab", name="OctoBurn", template="laserheightprobe_tab.jinja2",
                 custom_bindings=True),
            # OctoPrint has no "control" template type. The panel renders as a generic template
            # and the view model moves it into the Control tab after binding (after
            # #control-jog-general, as in OctoPrint 1.11). The empty sidebar slot is the
            # fallback if that place is not found, and is hidden otherwise.
            dict(type="generic", template="laserheightprobe_control.jinja2", custom_bindings=True),
            dict(type="sidebar", name="OctoBurn", template="laserheightprobe_sidebar.jinja2",
                 custom_bindings=True, icon="fas fa-ruler-vertical"),
            # False on purpose, as in NozzleTouch: the pane binds straight through OctoPrint's
            # own settings view model, so settings.plugins.laserheightprobe.<key> resolves.
            dict(type="settings", name="OctoBurn",
                 template="laserheightprobe_settings.jinja2", custom_bindings=False),
        ]

    def get_assets(self):
        return dict(js=["js/laserheightprobe.js"], css=["css/laserheightprobe.css"])

    # -- lifecycle --------------------------------------------------------

    def on_after_startup(self):
        self._bridge = GcodeBridge(self._printer, self._logger)
        self._last = self._read_json(LAST_FILE)
        self._here = self._read_json(HERE_FILE) or dict(points=[], datum=None)
        self._rotary = self._read_json(ROTARY_FILE)
        self._rotary_partial = self._read_json(ROTARY_PARTIAL_FILE)
        self._b_frame = dict(self._b_frame, **(self._read_json(B_FRAME_FILE) or {}))
        self._b_frame["check"] = False
        self._map = self._read_json(MAP_FILE)
        if self._read_json(BED_MAP_FILE) is None:
            # first start with this version: the bed map is the stored map, or the one a red-dot
            # map replaced
            for name in (MAP_FILE, MAP_PREVIOUS_FILE):
                m = self._read_json(name)
                if m and m.get("source") != "red dot":
                    self._write_json(BED_MAP_FILE, m)
                    break
        self._mesh = self._read_json(MESH_FILE)
        self._bridge_start()
        self._queue_start()
        self._air_start()
        self._frame_watching = True
        threading.Thread(target=self._frame_watch, name="laserheightprobe-frame", daemon=True).start()
        self._link_start()
        self._filament_start()                             # filament: the run-out monitor's clock
        self._logger.info("laser height probe ready")

    SHUTDOWN_FLUSH_S = 4.0                    # how long a shutdown waits for the printer to take the beam-off lines

    def on_shutdown(self):
        """OctoPrint is stopping or restarting. The guards that turn the beam off (the bridge's
        starvation guard, the link guard, the pointer's timer) die with the process, and the
        firmware leaves the PWM at the last block's power, so the beam is switched off here,
        first, and the printer is given a moment to take the lines. Never raises: every step
        runs whatever the one before it did. A hard kill, a crash or a power cut of the OctoPrint
        host cannot be covered from here."""
        self._frame_watching = False
        self._queue_watching = False
        sent = self._shutdown_step("the beam", self._shutdown_beam_off)
        sent = self._shutdown_step("the filament pause", lambda: self._fil().shutdown()) or sent   # filament: nozzle to standby
        self._shutdown_step("the probe job", lambda: self._stop_job("OctoPrint is shutting down"))
        if sent:
            self._shutdown_step("waiting for the printer", self._shutdown_flush)
        self._shutdown_step("the LightBurn bridge", self._bridge_stop)
        self._shutdown_step("the air purifier", lambda: self._air_stop("OctoPrint is shutting down"))

    def _shutdown_step(self, what, step):
        try:
            return step()
        except Exception:                                    # noqa: BLE001 - a shutdown never raises
            self._logger.exception("shutting down: %s", what)
            return None

    def _shutdown_beam_off(self):
        """Bridge job or jog: queue dropped, M410, M5, and an alarm so that nothing LightBurn still
        sends is accepted. Hand pointer: M5 (and the crosshair off). True if anything was sent."""
        sent = False
        bridge = self._grbl
        if bridge is not None and bridge.context is not None:
            sent = True
            try:
                bridge.context.laser_until = None
                bridge.fault("OctoPrint is shutting down: stopped, laser off", resync=False)
                self._logger.info("shutting down: LightBurn bridge stopped (M410, M5)")
            except Exception:                                # noqa: BLE001
                self._logger.exception("shutting down: the LightBurn bridge")
        if getattr(self, "_pointer_kind", None) or getattr(self, "_pointer_timer", None) is not None:
            sent = True
            try:
                self._pointer_light(False)
                self._logger.info("shutting down: pointer off (M5)")
            except Exception:                                # noqa: BLE001
                self._logger.exception("shutting down: the pointer")
        return sent

    def _shutdown_flush(self):
        """Wait (bounded) until the printer has run what was just sent: OctoPrint's send queue is
        emptied by a thread that ends with the process."""
        def flush():
            try:
                self._bridge.run([], self.SHUTDOWN_FLUSH_S)
            except Exception as exception:                   # noqa: BLE001
                self._logger.warning("shutting down: the printer did not confirm the beam-off lines (%s)", exception)
        if self._bridge is None:
            return
        waiter = threading.Thread(target=flush, name="laserheightprobe-shutdown", daemon=True)
        waiter.start()
        waiter.join(self.SHUTDOWN_FLUSH_S + 0.5)             # the bridge's own lock may be held by a routine

    def on_event(self, event, payload):
        self._filament_quietly("on_event", event, payload)   # filament: job start, resume, cancel, disconnect
        if event in (getattr(Events, "CONNECTED", "Connected"), getattr(Events, "DISCONNECTED", "Disconnected"),
                     getattr(Events, "ERROR", "Error")):
            self._homed = False                   # a reconnect may follow a power cycle: position unknown
            self._door = self._door_none = None   # and so is the door: a reading from before says nothing now
            self._frame_machine = self._kit_flag = None   # and the travel's ends and the kit setting: read again (_detect)
            self._limits_seen = None
        if event == getattr(Events, "CONNECTED", "Connected"):
            self._b_frame_reconnected()
            self._detected = None
            self._auto_home_tried = self._auto_home_cleared = False   # one automatic home of each kind per connect
            self._auto_offset = None
            threading.Thread(target=self._detect_quietly, name="laserheightprobe-detect",
                             daemon=True).start()
        if event == getattr(Events, "CONNECTED", "Connected") and self._mesh:
            threading.Thread(target=self._check_mesh_after_connect, name="laserheightprobe-mesh",
                             daemon=True).start()
        if event == Events.PRINT_STARTED and self._mesh:
            threading.Thread(target=self._check_mesh_before_print, name="laserheightprobe-mesh",
                             daemon=True).start()
        self._bed_event(event)
        if event in (Events.DISCONNECTED, Events.ERROR) and self._air is not None:
            self._air.off("the printer disconnected", stop_policy=True)
        if event in (Events.DISCONNECTED, Events.ERROR):
            self._b_frame_save(force=True)
            self._detected = None
            self._stop_job("the printer disconnected")
            self._bridge_disarm("the printer disconnected")
        elif event == Events.PRINT_STARTED and (self._running() or self._moving is not None):
            # The job is on hold, so no line of it has been sent. Stop the probing, and let
            # the job go once the head is up and the pin stowed.
            self._stop_job("a print was started")

    @staticmethod
    def _bridge_gen(tags):
        for tag in tags:
            if tag.startswith(grbl_bridge.TAG + "-gen:"):
                return int(tag.rsplit(":", 1)[1])
        return None

    def gcode_sending(self, comm_instance, phase, cmd, cmd_type, gcode_, *args, **kwargs):
        """Drop a bridge line still in OctoPrint's queue from before a stop: it must not run."""
        tags = kwargs.get("tags") or set()
        if self._grbl is not None and grbl_bridge.TAG in tags and \
                self._grbl.stale(self._bridge_gen(tags)):
            return None,
        return None

    def gcode_sent(self, comm_instance, phase, cmd, cmd_type, gcode_, *args, **kwargs):
        self._filament_quietly("on_sent", cmd)             # filament: the job's modes, feed rate and targets
        link = getattr(self, "_link", None)
        if link is not None and cmd:
            link.sent(cmd)
        tags = kwargs.get("tags") or set()
        self._bed_sent(cmd, tags)
        if AIR_TAG in tags:
            return                                # a purifier line: not the bridge's, not a burn
        if self._air is not None:
            self._air.on_sent(cmd)
        if _g28_axes(cmd) is not None:
            # counted when the line is sent, not when the home has finished. Only a home of all
            # three axes (a bare G28: ours and the automatic one; "G28 X Y Z": LightBurn's Home
            # button) makes the machine "homed": the routines that need a home and the automatic
            # mode go by this, and a "G28 Z" or "G28 X Y" leaves an axis unhomed.
            if _g28_homes_all(cmd):
                self._homed = True                # a whole home (ours, a job's, LightBurn's)
            # any G28 moves where an axis counts from (a height map made before it is stale), and
            # the automatic mode waits for it to finish
            self._homed_at = time.time()
            self._auto_offset = None              # the work offset the automatic mode met: the mode check looks again
            if _g28_homes_x(cmd):
                # X homes ~12 mm differently with the probe on than with the 10W seated (2026-11-22):
                # note which head this home was made with, once it has finished. A G28 Y or Z (the
                # rotary routine's, back from the housing touch) leaves X, and that note, alone.
                # With no probe board set there is no probe to home with, and nothing reads the
                # note (the rotary measurement needs the probe): no questions 40 s after each home.
                self._homed_head = None
                if str(self._settings.get(["esp_url"]) or "").strip():
                    threading.Thread(target=self._note_homed_head, name="laserheightprobe-homed-head",
                                     daemon=True).start()
                r = self._rotary
                if r is not None and r.get("frame") == "home" and not r.get("stale"):
                    # measured in the previous home's X frame: a new X home may put X elsewhere
                    # (a home with the probe on lands ~9-12 mm off one with a laser seated)
                    threading.Thread(target=self._rotary_mark_stale,
                                     args=("X homed again since the measurement (it is in that home's X frame; "
                                           "a housing check that finds the housing where it was clears this)",),
                                     daemon=True).start()
            if self._mesh_loaded():
                # in laser mode G28 leaves levelling OFF (seen 2026-11-21): put the map back on at
                # once, queued straight after the home, before any burn can follow it
                threading.Thread(target=self._printer.commands, args=(["M420 S1"],),
                                 name="laserheightprobe-relevel", daemon=True).start()
        tags = kwargs.get("tags") or set()
        if self._grbl is not None and grbl_bridge.TAG in tags:
            self._grbl.on_sent(cmd, self._bridge_gen(tags))

    # -- LightBurn bridge -------------------------------------------------

    # -- the red autofocus dot (redot.py) ------------------------------------

    def _bed_map(self):
        """The probed bed map (kept apart from a red-dot object map), or None."""
        bed = self._read_json(BED_MAP_FILE)
        if bed and bed.get("nodes") and bed.get("base"):
            return bed
        hm = self._map
        if hm and hm.get("nodes") and hm.get("base") and hm.get("source") != "red dot":
            return hm
        return None

    @staticmethod
    def _raw_of(hm):
        from . import compositor
        b = hm["base"]
        return compositor.surface_from_map(hm["nodes"], hm["start"], hm["spacing"],
                                           (b["machine_x"] - b["x"], b["machine_y"] - b["y"]))

    def _dot_model(self):
        """The red-dot model. If the bed map was remade since the calibration, the calibration's
        own photos are refitted against the new map (the bed's height under the dot is the only
        term the map gives it), so a re-probe never leaves the red dot reading off. No motion."""
        path = os.path.join(CLOSEUP_DIR, DOT_MODEL_FILE)
        data = self._read_json(path)
        self._dot_known = bool(data)
        if not data:
            return None
        try:
            stored = redot.DotModel.from_dict(data)
            stored.check()
        except Exception as exception:                       # noqa: BLE001 - a wrong-shaped or half-written file
            self._damage(path, "the red dot's calibration cannot be read (%s): calibrate the red dot again" % exception)
            self._dot_known = False
            return None
        self._damaged.pop(path, None)
        samples = data.get("samples") or []
        bed = self._bed_map()
        if (bed is not None and samples and all("dot_b" in q and "at_head" in q for q in samples)
                and data.get("bed_created") != bed.get("created")):
            try:
                raw = self._raw_of(bed)
                again = [dict(q, lift=float(q["at_head"]) - float(raw(q["dot_b"][0], q["dot_b"][1])))
                         for q in samples]
                dm = redot.fit(again)
                dm.time = data.get("time")
                new = dict(dm.to_dict(), samples=again, bed_created=bed.get("created"),
                           refitted=time.time(), lb=data.get("lb"), platform=data.get("platform"),
                           frame=data.get("frame"))
                self._save_json(path, new)
                self._log_line("Red dot refitted to the new bed map from its calibration photos (c %+.3f "
                               "mm, residual %.2f px)." % (dm.c - _finite("c", data["c"]), dm.residual_px or 0.0))
                return dm
            except Exception as exception:                   # noqa: BLE001 - keep the old fit
                self._logger.warning("could not refit the red dot to the new bed map: %s", exception)
        return stored

    def _dot_platform_check(self, platform):
        """The red dot measures from the surface it was calibrated on, so it is only used with the
        same thing on the bed as then. A calibration from before the plugin kept that is good for
        the bare platform only. Nor is it used in another frame than the one it was calibrated in
        (its heights are machine Z). Raises ValueError saying what to do."""
        data = self._read_json(os.path.join(CLOSEUP_DIR, DOT_MODEL_FILE)) or {}
        self._frame_file_guard(data.get("frame"), "the red dot was calibrated",
                               "Calibrate the red dot again (Calibrate tab, Close-up camera and red dot, step 4)")
        was = data.get("platform")
        if (was is None and not platform) or (was is not None and abs(float(was) - platform) < 0.05):
            return

        def words(v):
            return "the bare laser platform" if not v else "something %g mm tall on the bed" % v
        raise ValueError("the red dot was calibrated %s, and now there is %s: calibrate the red dot again on what is "
                         "on the bed now (Calibrate tab, Close-up camera and red dot, step 4)" % (
                             "before OctoBurn kept what was on the bed" if was is None else "with " + words(float(was)),
                             words(platform)))

    def _dot_calibrated(self):
        if getattr(self, "_dot_known", None) is None:
            self._dot_model()
        return self._dot_known

    def _dot_ray_offset(self, dm, z, h):
        """Where the dot lands relative to the head, from the model or the measured default ray."""
        if dm is not None:
            return dm.offset(z, h)
        (px, py, pz), (dx, dy, dz) = DOT_RAY
        t = (h - z - pz) / dz
        return px + t * dx, py + t * dy

    DOT_MAP_MARGIN = 15.0                  # mm past the probed points where the map is still trusted

    def _dot_lift(self, head, dot_b):
        """(lift, mapped): the firmware's lift at the head (map loaded) less the bed's height under
        the dot, and whether the dot lies where the map was probed. The head's lift is real
        wherever the printer's grid reaches (it applies the same nodes); the bed under the dot is
        only known where it was probed. Outside, the map's guess was 0.5 mm out at the front edge
        (2026-11-21: the 2.7 mm wood read 3.21), so the reading is reported as rougher there."""
        loaded_raw = self._map_raw()               # what the printer applies (the stored map)
        hm = self._bed_map() or {}                # the bed under the dot: never an object map
        raw = self._raw_of(hm) if hm else None
        pts = [(p["x"], p["y"]) for p in (hm.get("samples") or []) if "x" in p and "y" in p]
        if raw is None or not pts:
            at_head = float(loaded_raw(head[0], head[1])) if (loaded_raw is not None and self._mesh_loaded()) else 0.0
            return at_head, False
        m = self.DOT_MAP_MARGIN
        x0, x1 = min(p[0] for p in pts) - m, max(p[0] for p in pts) + m
        y0, y1 = min(p[1] for p in pts) - m, max(p[1] for p in pts) + m
        inside = bool(x0 <= float(dot_b[0]) <= x1 and y0 <= float(dot_b[1]) <= y1)
        at_head = float(loaded_raw(head[0], head[1])) if (loaded_raw is not None and self._mesh_loaded()) else 0.0
        return at_head - float(raw(dot_b[0], dot_b[1])), inside

    def _screen_capture(self, url, x, y, z, quality, sleep=None, known=False):
        """Every photo the plugin asks the touchscreen for goes through here, so the last one
        fetched is always known. known=True (the red dot's pairs: many photos, a second or two
        saved on each) hands that photo to headcam.capture as the one the touchscreen still
        holds, instead of reading it again. It used to be kept by the red dot's pairs alone: after
        a head photo or a close-up it was no longer what the touchscreen held, and the first
        poll could take that other photo for the new one."""
        kwargs = dict(quality=quality)
        if sleep is not None:
            kwargs["sleep"] = sleep
        if known and self._screen_photo is not None:
            kwargs["before"] = self._screen_photo
        try:
            jpeg = headcam.capture(self._headcam_get, url, x, y, z, **kwargs)
        except Exception:
            self._screen_photo = None                        # what it holds now is not known: read it next time
            raise
        self._screen_photo = jpeg
        return jpeg

    def _dot_pair(self, config, x, y, z):
        """Light-on and light-off photos from the head's spot (it is already there)."""
        from . import cvio
        url = config["headcam_url"]
        t = [time.time()]
        self._moving_check()
        self._bridge.run(["M2002 L1"], 30.0)
        t.append(time.time())
        try:
            time.sleep(0.5)
            on = self._screen_capture(url, x, y, z, config["headcam_quality"], known=True)
            t.append(time.time())
        finally:
            self._bridge.run(["M2002 L0"], 30.0)
        t.append(time.time())
        time.sleep(0.3)
        off = self._screen_capture(url, x, y, z, config["headcam_quality"], known=True)
        t.append(time.time())
        self._dot_pair_seconds = [round(b - a, 1) for a, b in zip(t, t[1:])]   # light on, photo, light off, photo
        return cvio.decode(on), cvio.decode(off)

    def _dot_go(self, config, ctx, head, travel):
        """Up to the travel height first, across, then to the reading's height. Beam off."""
        lo, hi = ctx["limits"]
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in tuple(head) + (travel,)):
            raise ValueError("the red dot's reading spot X%s Y%s Z%s is not a position: nothing was moved" % tuple(head))
        if not (lo[0] <= head[0] <= hi[0] and lo[1] <= head[1] <= hi[1]):
            raise ValueError("the head would have to go to X%.1f Y%.1f, past its limits: the red dot "
                             "lands 40 to 90 mm to -X of the head, so pick a point further left"
                             % (head[0], head[1]))
        if head[2] < DOT_Z_MIN - 1e-6:
            raise ValueError("a red-dot reading from Z%.1f is refused: the head reads from Z%.0f or higher"
                             % (head[2], DOT_Z_MIN))
        self._moving_check()
        where = ctx["current"]
        moves = ["M5", "G90"]
        if where[2] < travel - 1e-6:
            moves.append("G0 Z%.1f F%d" % (travel, DOT_Z_FEED))
        moves.append("G0 X%.1f Y%.1f F%d" % (head[0], head[1], config["xy_feed"]))
        moves.append("G0 Z%.1f F%d" % (head[2], DOT_Z_FEED))
        t0 = time.time()
        ctx["moved"] = True                                  # from here on the head is not where the routine found it
        self._bridge.run(moves, 120.0)
        t1 = time.time()
        where = gcode.position(self._bridge.run([], 15.0))
        ctx["go_seconds"] = (round(t1 - t0, 1), round(time.time() - t1, 1))
        if where is None or abs(where[0] - head[0]) > 0.05 or abs(where[1] - head[1]) > 0.05 \
                or abs(where[2] - head[2]) > 0.05:
            raise ValueError("the head is not where it was sent (M114 %s)" % (where,))
        ctx["current"] = where

    def _dot_read(self, config, ctx, model, dm, target_b, z, h_guess):
        """One reading with the dot aimed at target_b (bed frame): dict(h, px, head, dot)."""
        t0 = time.time()
        dx, dy = self._dot_ray_offset(dm, z, h_guess)
        head = (round(target_b[0] - dx, 1), round(target_b[1] - dy, 1), z)
        # at Z100 and up the hood clears the work by ~89 mm (60 mm objects at most): move across at
        # that height instead of climbing to the close-up's travel floor every point (20 s a point)
        high = z >= DOT_STANDOFF + ctx.get("platform", 0.0)   # with something fitted on the bed, that much higher
        travel = max(z, ctx["current"][2]) if high else max(z, ctx["current"][2], closeup_plan.TRAVEL_FLOOR)
        travel = max(travel, ctx.get("travel_floor", 0.0))
        self._dot_go(config, ctx, head, travel)
        t_moved = time.time()
        try:
            on, off = self._dot_pair(config, head[0], head[1], z)
            found = redot.find_dot(on, off)
        except (CloseupError, headcam.HeadcamError) as exception:   # a glint, an exposure change, Wi-Fi: once more
            self._logger.info("red dot at Z%.1f, retrying: %s", z, exception)
            on, off = self._dot_pair(config, head[0], head[1], z)
            found = redot.find_dot(on, off)
        if dm is not None and dm.off_line(found["x"], found["y"]) > redot.LINE_TOL_PX:
            raise ValueError("the bright spot at px (%.0f, %.0f) is off the red dot's line: not the dot"
                             % (found["x"], found["y"]))
        # on the working surface: with something fitted on the bed that is nearer the camera
        dot_b = model.to_plane(head, [[found["x"], found["y"]]], 0.0,
                               0.0 if ctx.get("rotary") else ctx.get("d_bed", 0.0))[0]
        out = dict(head=list(head), px=[found["x"], found["y"]], dot_b=[float(dot_b[0]), float(dot_b[1])],
                   rise=found["rise"], unique=found["unique"], area=found["area"],
                   seconds=dict(move=round(t_moved - t0, 1), photos=round(time.time() - t_moved, 1),
                                go=ctx.get("go_seconds"), pair=getattr(self, "_dot_pair_seconds", None)))
        if dm is not None:
            if ctx.get("rotary"):
                lift, mapped = 0.0, False           # the dot is on the object, not the bed; no mesh with the rotary
            else:
                lift, mapped = self._dot_lift(head, (float(dot_b[0]), float(dot_b[1])))
            out["h"] = dm.height(z, found["x"], lift)
            out["lift"] = lift
            out["mapped"] = mapped
            out["mm_per_px"] = dm.mm_per_px(z, out["h"])
        return out

    def _dot_clearance(self, ctx, lowest, what, flat=False):
        """Before a red-dot routine moves: is its lowest head Z (machine Z) high enough here?
        The reading heights are fixed machine heights, so what clears under the module depends
        on this machine's bed and module gap: with the head at Z the module's lowest point is
        Z - (the surface's focus Z - module_gap) above the working surface (ctx["hood_touch_z"]
        is the head Z at which it would touch). It must pass at least closeup_min_clearance above
        the tallest thing that may stand there: the "Tallest object" setting (closeup_max_height),
        or nothing at all when the routine is for flat paper only (flat: the calibration, whose
        tick box says so). Returns the clearance (mm). Raises ValueError naming the numbers."""
        tall = 0.0 if flat else float(ctx["max_height"])
        least = float(ctx["min_clearance"])
        above = lowest - ctx["hood_touch_z"]              # the module's lowest point above the surface
        clearance = above - tall
        if clearance >= least - 1e-6:
            return clearance
        over = "what is on the bed" if ctx.get("platform") else "the bed"
        if above < least - 1e-6:
            raise ValueError("%s is refused: it goes down to Z%.0f, where the laser module's lowest point would be "
                             "%.1f mm above %s (it meets the surface at Z%.1f: the focus height less the Module gap). "
                             "The least allowed is %g mm (Hood clearance). The red dot's reading heights are fixed "
                             "machine heights, and they do not fit this machine's bed height"
                             % (what, lowest, above, over, ctx["hood_touch_z"], least))
        fits = int(math.floor(above - least + 1e-9))
        raise ValueError("%s is refused: it goes down to Z%.0f, where the laser module's lowest point would be %.1f mm "
                         "above %s. That is %.1f mm %s an object %g mm tall (Tallest object), and the least allowed "
                         "is %g mm (Hood clearance). If nothing taller than %d mm is on the bed, set Tallest object to "
                         "%d mm or less (Settings, OctoBurn, Head camera and close-ups) and try again"
                         % (what, lowest, above, over, abs(clearance), "above" if clearance >= 0 else "BELOW the top of",
                            tall, least, fits, fits))

    def _dot_z(self, data, ctx, default):
        """The head height a red-dot routine reads from (z in the request): never below DOT_Z_MIN,
        the floor the calibration uses, nor above the Z soft limit."""
        return _number(data, "z", DOT_Z_MIN, self._z_top(ctx.get("z_max")), default=default,
                       what="the reading height z")

    def _api_dot_measure(self, data):
        """The height of the surface at LightBurn (x, y) from the 10W's red dot: a reading from
        Z170, then a finer one from 100 mm above what it found; they must agree. Moves the head
        (beam off, LightBurn locked out). Nothing else uses the answer by itself: the page shows
        it in the close-up's Height field."""
        config, model, ctx = self._closeup_setup()
        dm = self._dot_model()
        if dm is None:
            raise ValueError("calibrate the red dot first: Calibrate tab, Close-up camera and red dot, step 4")
        platform = ctx.get("platform", 0.0)                 # what is fitted on the bed: both readings from that much higher
        self._dot_platform_check(platform)
        lb = (_number(data, "x", -XY_BOX, XY_BOX), _number(data, "y", -XY_BOX, XY_BOX))
        z1 = self._dot_z(data, ctx, DOT_Z_HIGH + platform)
        # the second reading is from DOT_STANDOFF above the surface the first one finds (the bed
        # at the lowest), and is only taken when that is more than 15 mm below the first
        lowest = DOT_STANDOFF + platform if DOT_STANDOFF + platform < z1 - 15.0 else z1
        self._dot_clearance(ctx, lowest, "The red-dot measurement")
        o = ctx["o"]
        target = (lb[0] + o[0], lb[1] + o[1])
        self._door_shut("the red-dot measurement")
        self._closeup_settle(config, ctx)
        if self._grbl is not None:
            self._grbl.lock_out("measuring a height with the red dot")
        try:
            with self._moving_head("the red-dot measurement"):
                first = self._dot_read(config, ctx, model, dm, target, z1, 0.0)
                readings = [first]
                z2 = round(max(first["h"] + DOT_STANDOFF, DOT_STANDOFF) + platform, 1)
                if z2 < z1 - 15.0:
                    second = self._dot_read(config, ctx, model, dm, target, z2, first["h"])
                    readings.append(second)
                    if abs(second["h"] - first["h"]) > DOT_AGREE_MM + 0.02 * abs(first["h"]):
                        raise ValueError("the two red-dot readings disagree (%.2f mm from Z%.0f, %.2f mm from "
                                         "Z%.0f): something shiny, dark or uneven under the dot?"
                                         % (first["h"], z1, second["h"], z2))
        finally:
            if self._grbl is not None:
                self._grbl.lock_release()
        best = readings[-1]
        dot_lb = (best["dot_b"][0] - o[0], best["dot_b"][1] - o[1])
        # 2026-11-21: paper (true 0) at 8 spots on the probed map read -0.09..+0.38 (6 of them
        # -0.09..+0.20; without the map term -0.36..+0.08); the 2.7 mm wood, in front of the map,
        # read 3.21
        accuracy = 0.4 if best.get("mapped") else 0.6
        result = dict(ok=True, height=round(best["h"], 2), lb=[round(dot_lb[0], 1), round(dot_lb[1], 1)],
                      resolution=round(best["mm_per_px"], 3), accuracy=accuracy, mapped=best.get("mapped"),
                      readings=readings, time=time.time())
        self._dot_last = result
        self._log_line("Red dot: %.2f mm above the bed at LightBurn X%.1f Y%.1f (%s)."
                       % (best["h"], dot_lb[0], dot_lb[1],
                          ", ".join("%.2f from Z%.0f" % (r["h"], r["head"][2]) for r in readings)))
        return result

    def _api_dot_rotary_check(self, data):
        """The rotary object's top from the red dot at points along it, against the stored rotary
        measurement (at the object's present angle, runout included). No laser, no probe. The head
        travels at Z290 and reads from at least DOT_ROTARY_CLEAR above the object's highest top."""
        config, model, ctx = self._closeup_setup(allow_rotary=True)
        if not ctx["rotary"]:
            raise ValueError("the rotary is not fitted (no B in M114)")
        if not self._rotary or not self._rotary.get("complete"):
            raise ValueError("there is no complete rotary measurement to check against")
        dm = self._dot_model()
        if dm is None:
            raise ValueError("calibrate the red dot first, with the rotary off: Calibrate tab, Close-up camera and red "
                             "dot, step 4")
        self._dot_platform_check(0.0)              # the rotary sits on the bare platform
        from . import rotary_gcode
        module = ctx["module"]
        surface = rotary_gcode.Surface(self._rotary, module.get("focus_offset"))
        b_now = gcode.b_position(self._bridge.run(["M114"], 30.0)) or 0.0
        angle = b_now + float(self._b_frame.get("shift") or 0.0)     # the object's angle, as measured
        bed = config["flat_bed_z"]                 # the bare platform: nothing else is fitted under the rotary
        across = data.get("across")
        if across:
            # across the top at one Y: where the crest really is, sideways, in the beam's frame
            y_at = _number(data, "y", surface.y_lo, surface.y_hi, default=(surface.y_lo + surface.y_hi) / 2.0,
                           what="y (along the measured body)")
            offsets = checks.numbers(across, "across", -surface.r, surface.r, most=12, unit="mm (the object's radius)")
            ys = [y_at] * len(offsets)
        elif data.get("ys"):
            # chosen points along the object (a profile: shoulder, neck, thread), within its body
            offsets = None
            ys = [round(float(y), 1) for y in data.get("ys")][:12]
            for y in ys:
                if not surface.y_lo <= y <= surface.y_hi:
                    raise ValueError("Y%.1f is outside the measured body (Y%.1f to Y%.1f)"
                                     % (y, surface.y_lo, surface.y_hi))
        else:
            offsets = None
            n = _number(data, "points", 2, 12, default=6, whole=True, unit="")
            y0, y1 = surface.y_lo + 15.0, surface.y_hi - 20.0
            ys = [round(y0 + (y1 - y0) * i / float(n - 1), 1) for i in range(n)]
        highest = max(surface.top(y, b) for y in (surface.y_lo, surface.y_hi) for b in range(0, 360, 15))
        tops = [surface.top(y, angle) for y in ys]
        radius = surface.r
        if offsets:
            tops = [t - (radius - math.sqrt(max(0.0, radius * radius - o * o))) for t, o in zip(tops, offsets)]
        z = round(max(max(tops) - bed + DOT_STANDOFF, highest + DOT_ROTARY_CLEAR), 1)
        if z > self._z_top(ctx.get("z_max")) - 5.0:          # the machine's own limit (M211), or the recorded travel
            raise ValueError("the reading height Z%.0f is too near the top of Z" % z)
        ctx["travel_floor"] = max(DOT_ROTARY_TRAVEL, ctx["current"][2])
        self._door_shut("the red-dot check of the rotary object")
        if self._grbl is not None:
            self._grbl.lock_out("checking the rotary object with the red dot")
        points = []
        try:
            with self._moving_head("the red-dot check of the rotary object"):
                self._bridge.run(["M5", "G90", "G0 Z%.1f F%d" % (ctx["travel_floor"], DOT_Z_FEED)], 120.0)
                ctx["current"] = gcode.position(self._bridge.run([], 15.0)) or ctx["current"]
                for k, (y, top) in enumerate(zip(ys, tops)):
                    off = offsets[k] if offsets else 0.0
                    target = (surface.axis_x(y, angle) + off + module["dx"], y + module["dy"])
                    pred = top - bed
                    try:
                        r = self._dot_read(config, ctx, model, dm, target, z, pred)
                        points.append(dict(y=y, offset=off, predicted=round(pred, 2), measured=round(r["h"], 2),
                                           diff=round(r["h"] - pred, 2), head=r["head"]))
                    except (ValueError, CloseupError, headcam.HeadcamError) as exception:
                        points.append(dict(y=y, predicted=round(pred, 2), error=str(exception)))
        finally:
            try:
                self._bridge.run(["M5", "G90", "G0 Z%.1f F%d" % (ctx["travel_floor"], DOT_Z_FEED)], 120.0)
            finally:
                if self._grbl is not None:
                    self._grbl.lock_release()
        good = [p_["diff"] for p_ in points if "diff" in p_]
        if not good:
            raise ValueError("no red-dot reading worked on the object: %s" % points[0].get("error"))
        mean = sum(good) / len(good)
        crest = None
        if offsets:
            # fit h(o) = c - (r - sqrt(r^2 - (o - e)^2)): e is how far the real crest sits from the measured one
            pts = [(p_["offset"], p_["measured"]) for p_ in points if "measured" in p_]
            best = None
            for i in range(-400, 401):
                e = i * 0.025
                drops = [radius - math.sqrt(max(0.0, radius * radius - (o - e) ** 2)) for o, _ in pts]
                c = sum(h + dr for (o, h), dr in zip(pts, drops)) / len(pts)
                err = sum((c - dr - h) ** 2 for (o, h), dr in zip(pts, drops))
                if best is None or err < best[0]:
                    best = (err, e, c)
            if best is not None and len(pts) >= 3:
                crest = dict(dx=round(best[1], 2), top=round(best[2], 2), rms=round(math.sqrt(best[0] / len(pts)), 3))
                self._log_line("Red dot across the top at Y%.1f: the crest is %+.2f mm sideways of the measurement's (fit "
                               "rms %.3f mm)." % (ys[0], crest["dx"], crest["rms"]))
        self._log_line("Rotary check with the red dot at B%.1f: %d of %d points, measured minus stored %+.2f mm "
                       "on average (%+.2f..%+.2f), from Z%.0f." % (b_now, len(good), len(points), mean,
                                                                    min(good), max(good), z))
        return dict(ok=True, points=points, mean_diff=round(mean, 2), spread=round(max(good) - min(good), 2),
                    z=z, b=b_now, crest=crest)

    FRAME_FRESH_S = 1800        # a frame older than this is not the job about to run

    def _ready_checks(self):
        """Ready to burn? Each check: dict(key, level ok|warn|bad|info, text, fix). Built only from
        state the plugin already holds (the page polls it every few seconds: no serial traffic)."""
        from . import rotary_gcode
        checks = []

        def add(key, level, text, fix=None):
            checks.append(dict(key=key, level=level, text=text, fix=fix))
        d = self._detected or {}
        b = self._grbl
        ctx = getattr(b, "context", None) if b is not None else None
        mode = getattr(ctx, "mode", None)
        if not d.get("laser"):
            add("head", "bad", "No laser is fitted (or not detected yet).", "detect")
            return checks
        sec = d.get("security") or {}
        if d.get("problem"):
            add("head", "bad", d["problem"][0].upper() + d["problem"][1:] + (
                " (code 0x%x), then press Detect." % sec["state"] if sec.get("state") else "."), "detect")
        elif sec.get("state", 0) != 0:
            add("head", "bad", "The %s %s (code 0x%x): it will not fire. Seat it, then press Detect."
                % (d.get("module") or "laser", {4: "is not clipped onto the head", 2: "is too hot"}.get(
                    sec["state"], "reports a fault"), sec["state"]), "detect")
        else:
            add("head", "ok", "The %s is on the head." % (d.get("module") or "laser"))
        door = self._door
        if not door and self._door_none is not None:
            add("door", "info", "The printer reports no enclosure door.")
        elif not door:
            add("door", "warn", "The enclosure door has not been read yet.", "detect")
        elif door[1] == "open":
            add("door", "bad", "The enclosure door is open.")
        else:
            add("door", "ok", "The door is shut.")
        if self._thermal_state() == "enabled":
            add("thermal", "bad", "ThermalRunaway is on: it will stop the printer with the laser fitted.", "ready_for_laser")
        if not self._printer.is_operational() or self._printer.is_printing() or self._printer.is_paused():
            add("printer", "bad", "The printer is not connected, or busy.")
        platform = self._platform_now()
        if platform:
            add("platform", "info", "Something %g mm tall is set as fitted on the bed: focus and clearances are "
                                    "measured from its top." % platform)
        if b is None:
            if self._settings.get_boolean(["bridge_enabled"]):
                add("bridge", "bad", "The LightBurn bridge is switched on in the settings but starts only when "
                                     "OctoPrint restarts: restart OctoPrint.")
            else:
                add("bridge", "bad", "The LightBurn bridge is off in the settings.")
            return checks
        add("lightburn", "ok" if self._grbl_client else "warn",
            "LightBurn is connected." if self._grbl_client else "LightBurn is not connected.")
        if getattr(b, "error", None):
            add("alarm", "bad", "LightBurn's job was stopped and the bridge holds an alarm: %s. Press Stop in "
                                "LightBurn, reconnect it, or set the mode again to clear it (arming does not)."
                % str(b.error).rstrip("."))
        cfg = getattr(self, "_link_cfg", None) or {}
        if cfg.get("switch") and cfg.get("ha_url") and cfg.get("ha_token"):
            add("guard", "ok", "If the printer stops answering mid-burn, its power is cut (%s%s)." % (
                cfg["switch"], "; a total hang after %g s" % cfg["hang_s"] if cfg.get("hang_s") else ""))
        else:
            add("guard", "info", "No emergency power switch is set: if the printer hangs mid-burn the beam stays where "
                                 "it was until someone switches it off.")
        home_note = None if mode else self._auto_home_note()   # auto_home on and a home is due
        if not mode and self._queue_busy():
            add("mode", "info", "The job queue arms each band itself (Job tab).", "tab:job")
        elif not mode:
            if not self._settings.get_boolean(["auto_mode"]):
                add("mode", "bad", "No mode set: press %s mode." % ("Rotary" if d.get("rotary") else "Flat"))
            elif getattr(self, "_auto_paused", False):
                add("mode", "bad", "Off was pressed: pick a mode (press %s mode) before LightBurn can move the head. "
                                   "Nothing sets it by itself until then, also after OctoPrint restarts."
                    % ("Rotary" if d.get("rotary") else "Flat"))
            elif home_note and self._homed:
                add("mode", "info", home_note)               # a work origin, about to be cleared
            elif getattr(self, "_auto_why", None):
                add("mode", "bad", "The mode cannot be set: %s." % self._auto_why.rstrip("."),
                    "tab:rotary" if d.get("rotary") else None)
            elif home_note:
                add("mode", "info", home_note)
            elif not self._homed:
                add("mode", "info", "%s mode is set automatically once the printer has been homed (G28) since it connected."
                    % ("Rotary" if d.get("rotary") else "Flat"))
            else:
                add("mode", "info", "Setting %s mode automatically (%s)." % (
                    "rotary" if d.get("rotary") else "flat", "the rotary is plugged in" if d.get("rotary") else "no rotary"))
        elif mode == "flat":
            add("mode", "warn" if getattr(ctx, "dry_run", False) else "ok",
                "Flat mode, %s." % ("a dry run (nothing burns)" if getattr(ctx, "dry_run", False) else "focus Z%.2f" % ctx.focus_z))
            if not getattr(ctx, "hop", True):
                add("lift", "warn", "%s. Marked obstacles are still lifted over." % NO_LIFT)
            if getattr(ctx, "slope", None):
                add("slope", "info", "Following the bed slope: %s. The head's height changes a little during the job."
                    % ctx.slope["text"])
            hm = self._map or {}
            if self._mesh_loaded() and hm.get("source") == "red dot":
                add("surface", "info", "An object map is loaded: the head follows the object's shape.", "map_bed")
        elif mode == "surface":
            stale = ctx.stale() if getattr(ctx, "stale", None) else None
            if stale:
                add("mode", "bad", "Surface mode: %s." % stale.rstrip("."), "tab:surface")
            else:
                add("mode", "warn", "%s (new: a dry run first, high above the object)."
                    % (str(ctx.describe).split(", focus Z")[0] + (", a dry run (nothing burns)" if getattr(ctx, "dry_run", False) else "")))
        else:
            r = self._rotary or {}
            if not r.get("complete"):
                add("rotary", "bad", "The rotary measurement is %s: measure the object again."
                    % ("stale (%s)" % r["stale"]["reason"] if r.get("stale") else "missing"), "tab:rotary")
            else:
                chk, ver = r.get("last_check") or {}, r.get("last_verify") or {}
                newest = max(chk.get("time") or 0, ver.get("time") or 0, r.get("finished") or 0)
                if time.time() - newest > 4 * 3600:
                    add("rotary", "warn", "The rotary measurement was last confirmed %d h ago: press Has the rotary "
                        "moved? (probe on)" % ((time.time() - newest) // 3600), "tab:rotary")
                else:
                    add("rotary", "ok", "The rotary measurement is current (%.2f mm)." % (r.get("summary") or {}).get("diameter", 0))
        frame = self._fresh_frame()
        if mode == "flat":
            if frame is None:
                add("frame", "info", "Press Frame in LightBurn: OctoBurn checks the job's outline against obstacles.")
            else:
                try:
                    guarded = self._active_obstacles(self._checked_loose(), (getattr(ctx, "slope", None) or {}).get(
                        "low", ctx.focus_z), getattr(ctx, "module", None))
                except Exception:                            # noqa: BLE001
                    guarded = []
                fb = frame["bounds"]
                rx0, ry0, rx1, ry1 = rotary_gcode.MODULE_REACH
                m = rotary_gcode.OBSTACLE_MARGIN
                sweep = (fb[0] - rx0 - m, fb[1] - ry0 - m, fb[2] + rx1 + m, fb[3] + ry1 + m)
                hits = [o for o in guarded if sweep[0] < o["box"][2] and o["box"][0] < sweep[2]
                        and sweep[1] < o["box"][3] and o["box"][1] < sweep[3]]
                if hits:
                    add("frame", "bad", "The framed job brings the laser module over %s: move the design."
                        % ", ".join(o.get("name") or "an obstacle" for o in hits))
                else:
                    add("frame", "ok", "The framed job (X%.0f-%.0f Y%.0f-%.0f) keeps clear of obstacles."
                        % (fb[0], fb[2], fb[1], fb[3]))
        p = (self._air.status() if self._air is not None and hasattr(self._air, "status") else {}) or {}
        if p.get("enabled") is False:
            add("air", "info", "The air purifier is off in the settings.")
        elif p.get("pm25") is None:
            add("air", "warn", "No air reading from the sensor: the purifier will run on its timer.")
        else:
            add("air", "ok", "The air purifier is ready.")
        if ctx is not None and ctx.laser_until is not None:
            add("armed", "info", "The laser is armed: LightBurn can fire the laser now.")
        return checks

    def _fresh_frame(self):
        b = self._grbl
        frame = b.frame() if b is not None and hasattr(b, "frame") else None
        if not frame or time.time() - frame["time"] > self.FRAME_FRESH_S:
            return None
        return frame

    def _api_focus_frame(self, data):
        """Focus at the last LightBurn Frame: the red dot measures the surface at the frame's centre,
        then flat mode is set with focus there (laser not armed)."""
        if not config_module.has_camera((self._detected or {}).get("toolhead")):
            raise ValueError("focusing from the Frame uses the red dot, which only the 10W has")
        frame = self._fresh_frame()
        if frame is None:
            raise ValueError("no Frame from LightBurn in the last 30 minutes: press Frame in LightBurn first")
        b = frame["bounds"]
        out = self._api_dot_focus(dict(x=(b[0] + b[2]) / 2.0, y=(b[1] + b[3]) / 2.0))
        self._focused_frame = frame["time"]
        return dict(out, frame=frame)

    UI_OPTIONS = ("focus_after_frame", "auto_mode")
    AUTO_MODE_RETRY_S = 60.0         # a refused automatic mode is tried again this often (the Ready list says why meanwhile)

    @property
    def _auto_paused(self):
        """Off was pressed: nothing sets a mode (or homes) by itself until the user picks a mode.
        Kept in the settings (auto_mode_paused), which OctoPrint writes to disk in one step, so it
        is still so after OctoPrint restarts. Off must stay off: the automatic mode never arms,
        but it does put the head under LightBurn's control at a focus height."""
        try:
            return bool(self._settings.get_boolean(["auto_mode_paused"]))
        except Exception:                                    # noqa: BLE001 - before the settings exist
            return False

    @_auto_paused.setter
    def _auto_paused(self, value):
        if bool(value) == self._auto_paused:
            return
        self._settings.set(["auto_mode_paused"], bool(value))
        self._settings.save()

    def _auto_mode_step(self):
        """No mode, nothing running: set the mode from what is fitted. Rotary plugged in: rotary
        mode on the stored measurement (if it is current). No rotary: flat, focused on the bed
        plus the last material thickness. Never arms the laser. Off pauses it until a mode is picked."""
        if not self._mode_lock.acquire(False):
            return None                                      # a mode is being set right now: it wins
        try:
            return self._auto_mode_locked()
        finally:
            self._mode_lock.release()

    def _auto_mode_locked(self):
        if (not self._settings.get_boolean(["auto_mode"]) or getattr(self, "_auto_paused", False)
                or self._grbl is None or self._grbl.context is not None or self._running()
                or self._moving is not None                  # its own queries would land between a routine's moves
                or self._queue_busy()):                      # the job queue arms each band itself: no mode set under it
            return None
        d = self._detected or {}
        if not d.get("laser") or not self._printer.is_operational() or self._printer.is_printing() \
                or self._printer.is_paused() or not self._homed:
            return None
        if time.time() < getattr(self, "_auto_retry_at", 0.0):
            return None
        if time.time() - getattr(self, "_homed_at", 0.0) < 45.0:
            return None                                      # still homing: its serial replies queue behind G28
        if d.get("rotary"):
            r = self._rotary or {}
            if not r.get("complete"):
                self._auto_why = ("the rotary is plugged in but its measurement is %s: measure the object on the "
                                  "Rotary tab" % ("stale" if r.get("stale") else "missing"))
                self._auto_retry_at = time.time() + self.AUTO_MODE_RETRY_S
                return None
            data = dict(mode="rotary", auto=True)
        else:
            data = dict(mode="flat", height=float(self._settings.get(["flat_focus_height"]) or 0.0), auto=True)
        try:
            out = self._api_bridge_mode(data)
        except Exception as exception:                       # noqa: BLE001
            self._auto_why = str(exception)
            self._auto_offset = exception.shift if isinstance(exception, WorkOffsetError) else None
            if self._auto_offset is not None and getattr(self, "_auto_home_cleared", False) \
                    and self._settings.get_boolean(["auto_home"]):
                self._auto_why = ("a work origin survived an automatic home (X%+.2f Y%+.2f Z%+.2f): clear it at "
                                  "the touchscreen" % self._auto_offset)
            self._auto_retry_at = time.time() + self.AUTO_MODE_RETRY_S
            return None
        self._auto_why = None
        how = "the rotary is plugged in" if d.get("rotary") else (
            "no rotary; the material thickness last used, %g mm, is used again: check it before you burn" % data["height"])
        self._log_line("Mode set automatically (%s): %s" % (how, out.get("describe")))
        return out

    AUTO_HOME_WAIT_S = 8.0           # after the detection: its replies must not queue behind the home

    def _auto_home_want(self):
        """Why the automatic home would home now: "connect" (not homed since the printer connected),
        "offset" (the automatic mode was refused for a work offset), or None. Each once per connect;
        the clearing home is allowed again once a mode has been set."""
        if not self._settings.get_boolean(["auto_home"]):
            return None
        if not self._homed:
            return None if getattr(self, "_auto_home_tried", False) else "connect"
        if getattr(self, "_auto_offset", None) is not None and not getattr(self, "_auto_home_cleared", False):
            return "offset"
        return None

    def _auto_home_wait(self):
        """What stops the head homing by itself just now, in words for the status, or None."""
        b = self._grbl
        if getattr(self, "_auto_paused", False):
            return "Off was pressed (pick a mode first)"
        if b is None:
            return "the LightBurn bridge is off"
        if b.context is not None:
            return "a mode is set"                           # and only a mode can be armed
        if not self._printer.is_operational() or self._printer.is_printing() or self._printer.is_paused():
            return "the printer is not connected, or busy"
        if self._running() or self._moving is not None:
            return "a routine is running"
        if b.state() != "Idle":
            return "the LightBurn bridge is not idle"
        d = self._detected
        if d is None:
            return "what is fitted is not detected yet"
        if not d.get("laser"):
            return "no laser is fitted"
        if d.get("rotary"):
            return "the rotary is plugged in, so the head does not home by itself: home it (G28) yourself"
        if self._door and self._door[1] == "open":
            return "the enclosure door is open"
        if self._door is None and self._door_none is None:
            # not "no enclosure": that is known only once the printer has been asked (the
            # detection asks) and has answered with no door
            return "the enclosure door has not been read since the printer connected"
        if time.time() - (d.get("at") or 0.0) < self.AUTO_HOME_WAIT_S:
            return "the printer has only just connected"
        return None

    def _auto_home_note(self):
        """The status line while an automatic home is due: what it does or what it waits for."""
        want = self._auto_home_want()
        if want is None:
            return None
        what = "after connecting" if want == "connect" else "to clear a work origin"
        why = self._auto_home_wait()
        return "Homing automatically %s%s." % (what, " once it can: %s" % why if why else "")

    def _auto_home_step(self):
        """auto_home on: home (one G28) after a connect, and once more when the automatic mode is
        refused for a work offset (a G28 from OctoPrint clears the touchscreen's origin). The head
        moves by itself, so only with nothing running, no mode, no rotary and the door not open.
        Sends nothing but the home: no mode, no arming."""
        want = self._auto_home_want()
        if want is None or self._auto_home_wait() is not None:
            return None
        if self._door_now() not in ("closed", "none"):       # an old "shut" is asked for again before the head moves
            return None
        if want == "connect":
            self._auto_home_tried = True
            self._log_line("Homed automatically after connecting.")
        else:
            self._log_line("Homed automatically to clear a work origin (X%+.2f Y%+.2f Z%+.2f)." % self._auto_offset)
            self._auto_home_cleared = True
            self._auto_offset = self._auto_why = None
            self._auto_retry_at = 0.0                        # the mode is tried again once this home is done
        self._printer.commands(["G28"])
        return want

    def _api_set_option(self, data):
        """A tab switch saved as a setting (only the ones listed in UI_OPTIONS)."""
        key = data.get("key")
        if key not in self.UI_OPTIONS:
            raise ValueError("not a tab option: %r" % key)
        self._settings.set_boolean([key], bool(data.get("value")))
        self._settings.save()
        return dict(ok=True, key=key, value=bool(data.get("value")))

    # -- rotary records: keep, name, bring back (records.py) --------------------------------------

    def _records(self):
        lib = getattr(self, "_record_library", None)
        if lib is None:
            lib = self._record_library = records.Library(self.get_plugin_data_folder())
        return lib

    def _rotary_focus_offset(self):
        try:
            config = self._checked_loose()
            module = config_module.find_module(config["laser_modules"], config["selected_module"])
            return float(module["focus_offset"]) if module and module.get("focus_offset") is not None else 0.0
        except Exception:                                    # noqa: BLE001
            return 0.0

    def _rotary_replace_guard(self):
        """What must hold before the stored measurement is replaced or changed by hand."""
        if self._running():
            raise ValueError("a probe job is running")
        if self._queue is not None and self._queue.working:
            raise ValueError("the job queue is burning: hold it first")
        b = self._grbl
        if b is not None and b.state() not in ("Idle", "Alarm"):
            raise ValueError("the bridge is busy: wait for it to stop")

    def _rotary_install(self, record, why, trusted):
        """Put record in force: the old one backed up, the bridge's rotary mode dropped, the angle
        frame taken as today's. Not trusted: stale until a check on this clamping clears it."""
        kept = self._records().backup(self._rotary, why)
        record = dict(record)
        record.pop("library", None)
        record.pop("backup", None)
        if not record.get("finished"):
            record["finished"] = time.time()
        if trusted:
            record["complete"] = True
            record.pop("stale", None)
            if isinstance(record.get("summary"), dict):
                record["summary"]["stale"] = None
        else:
            record["complete"] = False
            record["stale"] = dict(time=time.time(), was_complete=False, reason=(
                "%s, and its place in the chuck has not been checked on this clamping: look at it on "
                "this clamping, then press Use it as it is with a reason, or measure again" % why))
        record["installed"] = dict(at=time.time(), why=why, trusted=bool(trusted), replaced=kept)
        self._rotary = record
        self._keep_rotary(record)
        self._b_frame_new_measurement()
        if self._grbl is not None and getattr(self._grbl.context, "mode", None) == "rotary":
            self._bridge_disarm("the rotary measurement was replaced")
        return kept

    def _api_rotary_export(self, data):
        """The stored rotary measurement, whole, for keeping or changing outside."""
        if not self._rotary:
            raise ValueError("there is no rotary measurement")
        s = self._rotary.get("summary") or {}
        name = "rotary-%.1fmm-%s.json" % (s.get("diameter") or 0.0, time.strftime(
            "%Y%m%d-%H%M", time.localtime(self._rotary.get("finished") or time.time())))
        return dict(filename=name, record=self._rotary)

    def _api_rotary_import(self, data):
        """Put a record in force without a restart. record: the JSON. trusted: true when it
        describes the object as it sits in the chuck now (built from this clamping's own touches);
        otherwise it comes in stale and a check on this clamping must clear it."""
        self._rotary_replace_guard()
        record = data.get("record")
        if isinstance(record, str):
            record = json.loads(record)
        info = records.check(record, self._rotary_focus_offset())
        note = str(data.get("note") or "brought in by hand")
        kept = self._rotary_install(record, note, bool(data.get("trusted")))
        self._log_line("Rotary record brought in (%s): diameter %.2f mm, body Y%.1f to Y%.1f, runout up to %.2f mm, "
                       "%d profile points; %s. The one before is kept as %s."
                       % (note, info["diameter"], info["body_from_y"], info["body_to_y"], info["runout_max"],
                          info["profile_points"], "trusted as it sits" if data.get("trusted") else
                          "STALE until it is checked on this clamping", kept or "nothing (there was none)"))
        return dict(ok=True, summary=info, backup=kept, complete=bool(self._rotary.get("complete")))

    def _api_rotary_runout(self, data):
        """Set the measured wobble on the stored measurement: stations [[y, e, phase_deg], ...]
        (e: half the swing in mm; phase_deg: the B at which that section's top is highest), or
        samples {y: [[b_deg, top_z], ...]} to have each station fitted. The bridge follows it."""
        self._rotary_replace_guard()
        r = self._rotary
        if not r:
            raise ValueError("there is no rotary measurement to add a runout to")
        stations = list(data.get("stations") or [])
        fits = {}
        for y, samples in sorted((float(k), v) for k, v in (data.get("samples") or {}).items()):
            fit = records.fit_runout(samples)
            fits["%g" % y] = fit
            stations.append([y, fit["e"], fit["phase_deg"]])
        if not stations:
            raise ValueError("give stations [[y, e, phase_deg], ...] or samples {y: [[b_deg, top_z], ...]}")
        new = records.with_runout(r, stations, note=data.get("note"))
        info = records.check(new, self._rotary_focus_offset())
        kept = self._records().backup(r, "before a runout was set by hand")
        self._rotary = new
        self._keep_rotary(new)
        if self._grbl is not None and getattr(self._grbl.context, "mode", None) == "rotary":
            self._bridge_disarm("the rotary measurement's runout was changed")
        self._log_line("Rotary runout set: %d stations, up to %.2f mm (swing %.2f); the one before is kept as %s."
                       % (info["runout_stations"], info["runout_max"], 2 * info["runout_max"], kept))
        return dict(ok=True, summary=info, fits=fits, backup=kept)

    def _api_rotary_trust(self, data):
        """Clear the stale flag by decision: nothing has moved, and the reason says why that is
        known. (2026-11-25: after a home with the laser seated the flag was cleared by editing
        rotary.json on the printer's computer; this is that, written down.)"""
        self._rotary_replace_guard()
        r = self._rotary
        if not r or not r.get("stale"):
            raise ValueError("the rotary measurement is not stale")
        reason = str(data.get("reason") or "").strip()
        if len(reason) < 8:
            raise ValueError("say why it can be trusted (a sentence): it goes in the log and the record")
        records.check(r, self._rotary_focus_offset())
        was = r["stale"].get("reason")
        r.pop("stale", None)
        r["complete"] = True
        if isinstance(r.get("summary"), dict):
            r["summary"]["stale"] = None
        r.setdefault("trusted", []).append(dict(time=time.time(), reason=reason, was=was))
        self._keep_rotary(r)
        self._log_line("Rotary measurement trusted by hand (it was stale: %s). Reason given: %s" % (was, reason))
        return dict(ok=True)

    def _api_rotary_save(self, data):
        """Keep the stored measurement under a name (objects/<name>.json)."""
        if not self._rotary:
            raise ValueError("there is no rotary measurement to save")
        name = self._records().save(str(data.get("name") or ""), self._rotary, note=data.get("note"))
        self._log_line("Rotary measurement saved as \"%s\"." % name)
        return dict(ok=True, name=name, library=self._records().names())

    def _api_rotary_load(self, data):
        """Bring a saved measurement back. same_clamping: true only when the object has not left
        the chuck since it was measured; otherwise it comes back stale (a like object clamped afresh
        sits elsewhere: 2026-11-29, a second mug wobbled 1.8 mm where the first wobbled 0.6)."""
        self._rotary_replace_guard()
        name = str(data.get("name") or "")
        record = self._records().load(name)
        info = records.check(record, self._rotary_focus_offset())
        same = bool(data.get("same_clamping"))
        kept = self._rotary_install(record, "loaded from the saved object \"%s\"" % name.strip(), same)
        self._log_line("Rotary measurement \"%s\" loaded: diameter %.2f mm, body Y%.1f to Y%.1f; %s. The one before "
                       "is kept as %s." % (name.strip(), info["diameter"], info["body_from_y"], info["body_to_y"],
                                           "the same clamping, so in force" if same else
                                           "STALE until it is checked on this clamping", kept or "nothing"))
        return dict(ok=True, summary=info, backup=kept, complete=bool(self._rotary.get("complete")))

    def _api_rotary_forget(self, data):
        self._records().forget(str(data.get("name") or ""))
        return dict(ok=True, library=self._records().names())

    def _api_rotary_library(self, data):
        return dict(ok=True, library=self._records().names())

    # -- the job queue (jobrunner.py, jobio.py) ------------------------------------------------
    #
    # A list of LightBurn files (bands) burned one after another, each checked before and after.
    # The ledger lives in job.json in the data folder; after a restart the queue comes back held.

    def _queue_start(self):
        saved, problem = jobio.load_ledger(self.get_plugin_data_folder())
        if problem:
            self._log_line("Job queue: %s" % problem)
        self._queue = jobio.new_runner(self, saved=saved)
        self._hang = self._read_json(HANG_FILE)
        if self._hang:
            self._log_line("The printer's power was cut after a firmware hang (%s). Nothing burns from the queue until "
                           "the rotary's angle is restored and acknowledged." % time.strftime(
                               "%d %b %H:%M", time.localtime(self._hang.get("wall") or 0)))
        if saved and self._queue.bands:
            self._log_line("Job queue: %d bands from before the restart (%d done). %s"
                           % (len(self._queue.bands), self._queue.report()["done"],
                              self._queue.reason or "Nothing starts by itself."))
        self._queue_watching = True
        threading.Thread(target=self._queue_loop, name="laserheightprobe-queue-clock", daemon=True).start()

    def _queue_loop(self):
        """Start a waiting queue when its time comes."""
        while getattr(self, "_queue_watching", False):
            time.sleep(1.0)
            try:
                if self._queue is not None and self._queue_enabled() and self._queue.due():
                    self._queue_go()
            except Exception:                                # noqa: BLE001
                self._logger.exception("job queue clock")

    def _queue_go(self):
        threading.Thread(target=self._queue.work, name="laserheightprobe-queue", daemon=True).start()

    def _queue_busy(self):
        q = self._queue
        return q is not None and (q.working or q.state in ("running", "waiting"))

    def _queue_status(self):
        q = self._queue
        if q is None:
            return None
        st = q.status()
        b = self._grbl
        armed = bool(b is not None and b.context is not None and getattr(b.context, "laser_until", None))
        # safe to open the door and look: no beam can fire and nothing is moving by the queue's hand
        st["safe_to_open"] = (not armed) and (b is None or b.state() == "Idle") and not q.working
        st["hang"] = getattr(self, "_hang", None)
        st["lightburn"] = jobio.JobIO(self).host()
        st["enabled"] = self._queue_enabled()
        return st

    def _queue_enabled(self):
        """The job queue arms the laser and starts LightBurn by itself, band after band: it does
        nothing unless the owner has switched it on (job_queue_enabled, off by default)."""
        return bool(self._settings.get_boolean(["job_queue_enabled"]))

    def _queue_enabled_or_raise(self):
        if not self._queue_enabled():
            raise ValueError("the job queue is switched off. It arms the laser and starts each file in LightBurn "
                             "by itself: switch it on in the settings (Job queue) if you want that")

    def _queue_or_raise(self):
        if self._queue is None:
            raise ValueError("the job queue is still starting up")
        return self._queue

    def _api_job_load(self, data):
        """Add a plan (or plans) to the queue. plan: the plan file's contents; folder: where its
        files are on LightBurn's computer (when the plan does not say); replace: clear the queue first."""
        self._queue_enabled_or_raise()
        q = self._queue_or_raise()
        plans = data.get("plans") or ([data["plan"]] if data.get("plan") else [])
        if not plans:
            raise ValueError("give a plan (the contents of a plan file)")
        if data.get("replace"):
            q.clear()
        added = []
        for plan in plans:
            if isinstance(plan, str):
                plan = json.loads(plan)
            added.append(q.add_plan(plan, folder=data.get("folder") or None)["name"])
        return dict(ok=True, added=added, job=self._queue_status())

    def _api_job_start(self, data):
        """Start or resume. hold_at: "23:00" (no band is started that would end after it; empty: run
        to the end). start_at: "06:05" (wait until then). dry_run: rehearse with the beam off."""
        self._queue_enabled_or_raise()
        q = self._queue_or_raise()
        if self._grbl is None:
            raise ValueError("the LightBurn bridge is off: set bridge_enabled and restart OctoPrint")
        q.schedule(hold_at=data.get("hold_at") or None, start_at=data.get("start_at") or None,
                   dry_run=bool(data["dry_run"]) if "dry_run" in data else None)
        state = q.ready_to_work()
        if state == "running":
            self._queue_go()
        return dict(ok=True, state=state, job=self._queue_status())

    def _api_job_hold(self, data):
        """Hold at the next band's start (the band burning now finishes first, laser off after it).
        at: "23:00" sets or changes the hold time instead; clear: true removes it."""
        q = self._queue_or_raise()
        if data.get("clear"):
            q.schedule(hold_at=None)
        elif data.get("at"):
            q.schedule(hold_at=data["at"])
        else:
            q.hold()
        return dict(ok=True, job=self._queue_status())

    def _api_job_stop(self, data):
        """Stop now: beam off at once. The band in progress is marked part burned."""
        self._queue_or_raise().stop()
        return dict(ok=True, job=self._queue_status())

    def _api_job_clear(self, data):
        n = self._queue_or_raise().clear()
        return dict(ok=True, cleared=n, job=self._queue_status())

    def _api_job_band(self, data):
        """One band by hand: action accept (count it as done), retry (burn it again) or skip."""
        q = self._queue_or_raise()
        action = str(data.get("action") or "")
        if action == "retry":
            self._queue_enabled_or_raise()
        if action not in ("accept", "retry", "skip"):
            raise ValueError("action must be accept, retry or skip")
        q.set_band(str(data.get("id") or ""), action)
        return dict(ok=True, job=self._queue_status())

    def _api_job_rebind(self, data):
        """The object has not moved: tie the bands left to the measurement now in force."""
        self._queue_or_raise().rebind()
        return dict(ok=True, job=self._queue_status())

    def _api_job_report(self, data):
        """The whole ledger (every band, what it burned): to keep, and for the band builder's
        --skip-burned (plans: each plan as it was loaded, its bands marked with their state now)."""
        q = self._queue_or_raise()
        return dict(ok=True, octoburn_ledger=1, saved=time.time(), report=q.report(), plans=q.plan_files(),
                    ledger=q.export())

    # -- the serial link guard (linkguard.py) ----------------------------------------------
    def _link_read(self):
        """The guard's settings; a bad one costs the times, or at worst the power cut, and is logged."""
        try:
            cfg = config_module.link_config(self._config())
        except SettingsError as exception:
            # a bad time must not take the power cut with it
            raw = dict(self._config(), link_ok_s=None, link_power_s=None, link_hang_s=None)
            raw = dict((k, v) for k, v in raw.items() if v is not None)
            try:
                cfg = config_module.link_config(raw)
                self._log_line("Link guard: bad settings (%s): using the default times." % exception)
            except SettingsError:
                cfg = dict(ok_s=2.0, power_s=3.0, hang_s=8.0, switch="", ha_url="", ha_token="")
                self._log_line("Link guard: bad settings (%s): using the defaults, NO POWER CUT." % exception)
        return cfg

    def _link_reconfigure(self):
        """Settings saved: the running guard gets them at once, not at the next start of OctoPrint."""
        if getattr(self, "_link", None) is None:
            return
        cfg = self._link_read()
        self._link_cfg = cfg
        self._link.ok_s, self._link.power_s = float(cfg["ok_s"]), float(cfg["power_s"])
        self._link.hang_s = float(cfg.get("hang_s") or 0.0)

    def _link_start(self):
        cfg = self._link_cfg = self._link_read()
        self._link = linkguard.LinkGuard(fake_ack=self._printer.fake_ack, stop=self._link_stop,
                                         power_off=self._link_power_off, log=self._log_line,
                                         ok_s=cfg["ok_s"], power_s=cfg["power_s"],
                                         hang_s=cfg.get("hang_s", 0.0), running=self._link_burning)
        self._link_running = True
        threading.Thread(target=self._link_loop, name="laserheightprobe-link", daemon=True).start()

    def _link_burning(self):
        """Is a bridge job being sent to a connected printer? (the hang rule's question)"""
        b = self._grbl
        # a paused job counts while a line waits for its ok: the M5 of the Pause may be that line
        busy = b is not None and (b.state() == "Run" or (b.paused and self._link.waiting is not None))
        return (busy and b.context is not None and not b.locked and self._printer.is_operational())

    def _link_loop(self):
        while getattr(self, "_link_running", False):
            time.sleep(0.2)
            try:
                self._link.step()
                self._link_hang_keep()
            except Exception:                                # noqa: BLE001 - never kill the guard
                self._logger.exception("link guard")

    def _link_hang_keep(self):
        """The guard cut the power, or asked for it: keep what it knew on disk (hang.json), so that after the
        power cycle, and an OctoPrint restart with it, nothing is burned until the rotary's angle is put
        back. A newer cut replaces an older one. Nothing to keep when the rotary has not been turned."""
        h = self._link.hang
        if h and h.get("last_b") is not None and h is not getattr(self, "_hang_kept", None):
            self._hang_kept = h
            self._hang = dict(wall=time.time(), last_b=h.get("last_b"), b_from=h.get("b_from"), b_to=h.get("b_to"),
                              b_sure=h.get("b_sure", True), angle=linkguard.angle_text(h), last_line=h.get("last_line"),
                              silent_s=h.get("silent_s"))
            self._write_json(HANG_FILE, self._hang)
            if self._queue is not None:
                self._queue_changed_quietly()

    def _queue_changed_quietly(self):
        try:
            self._plugin_manager.send_plugin_message(self._identifier, dict(type="job"))
        except Exception:                                    # noqa: BLE001
            pass

    def _api_job_hang_ack(self, data):
        """After a hang power cut: the printer is on again, homed with a plain G28, and the rotary's
        angle has been put back (G92 B<the angle the guard logged>). angle_restored: true says so."""
        hang = getattr(self, "_hang", None)
        if not hang:
            raise ValueError("no hang is waiting to be acknowledged")
        if not data.get("angle_restored"):
            raise ValueError("say angle_restored: true once it is done: %s" % linkguard.angle_text(hang))
        self._hang = None
        self._keep_json(HANG_FILE, None)
        link = getattr(self, "_link", None)
        if link is not None:
            link.forget_hang()
        self._log_line("Hang acknowledged: the rotary's angle is said to be restored. The link guard is watching again.")
        return dict(ok=True, job=self._queue_status())

    def _link_stop(self):
        """A burn whose oks have stopped: beam off, drop the bridge's queue, quickstop, then unstick
        OctoPrint's queue so those lines go out. Runs on the guard's own thread and must return at
        once: the guard's power-cut timer cannot run while this waits, and the printer it would wait
        for is the one that has stopped answering. Each step runs whatever the one before did."""
        try:
            self._printer.commands(["M5"])                   # first, and whatever the bridge's stop does
        except Exception:                                    # noqa: BLE001
            self._logger.exception("link guard: M5")
        try:
            if self._grbl is not None:
                if self._grbl.context is not None:
                    self._grbl.context.laser_until = None
                # an alarm, not a quiet reset: LightBurn's next line is refused and its job ends instead of
                # waiting for ever; LightBurn's Stop clears it. wait=False: no position read
                # on this thread (it took up to 15 s before the power cut could even be considered)
                self._grbl.fault("the printer stopped answering mid-burn: the link guard stopped it, beam off. "
                                 "Press Stop in LightBurn to clear", wait=False)
        except Exception:                                    # noqa: BLE001
            self._logger.exception("link guard: stopping the LightBurn bridge")
        try:
            # last: the bridge's lines still in OctoPrint's queue are stale by now and are dropped
            # unsent, so the next lines out are M410 and M5, not one more burn line
            self._printer.fake_ack()
        except Exception:                                    # noqa: BLE001
            self._logger.exception("link guard: fake_ack")

    def _link_power_off(self):
        cfg = getattr(self, "_link_cfg", None) or {}
        if not cfg.get("switch") or not cfg.get("ha_url") or not cfg.get("ha_token"):
            self._log_line("Link guard: no emergency_power_switch (with the Home Assistant URL and token) "
                           "set: cannot cut the power. SWITCH THE PRINTER OFF BY HAND.")
            self._plugin_manager.send_plugin_message(self._identifier, dict(
                type="refused", message="The printer has stopped answering mid-burn and no power switch is set: "
                                        "SWITCH THE PRINTER OFF BY HAND NOW."))
            return
        from .air import HomeAssistant
        HomeAssistant(cfg["ha_url"], cfg["ha_token"]).switch(cfg["switch"], False)
        self._log_line("Link guard: the printer's power (%s) is switched off." % cfg["switch"])

    def _frame_watch(self):
        """With focus_after_frame on: after each new LightBurn Frame in flat mode (laser not armed,
        nothing running), measure there with the red dot and set the focus."""
        while getattr(self, "_frame_watching", False):
            time.sleep(2.0)
            try:
                self._auto_home_step()
            except Exception:                                # noqa: BLE001 - never kill the watcher
                self._logger.exception("automatic home")
            try:
                self._auto_mode_step()
            except Exception:                                # noqa: BLE001 - never kill the watcher
                self._logger.exception("automatic mode")
            try:
                if not self._settings.get_boolean(["focus_after_frame"]):
                    continue
                frame = self._fresh_frame()
                b = self._grbl
                if not config_module.has_camera((self._detected or {}).get("toolhead")):
                    continue                                 # the red dot and the camera are the 10W's
                if (frame is None or frame["time"] == getattr(self, "_focused_frame", None) or b is None
                        or getattr(b.context, "mode", None) != "flat" or b.state() != "Idle"
                        or (b.context.laser_until is not None) or self._running()
                        or not self._dot_calibrated()):
                    continue
                self._focused_frame = frame["time"]
                self._log_line("A Frame from LightBurn: focusing at its centre with the red dot.")
                self._api_focus_frame({})
            except Exception as exception:                   # noqa: BLE001 - never kill the watcher
                self._log_line("Focus after the Frame failed: %s" % exception)

    @staticmethod
    def _platform(config, rotary=False):
        """What is fitted on the bare laser platform, in mm (platform_height: the 3D-printing bed, a
        spoil board, a jig; 0 for the bare platform). With the rotary plugged in it is 0: the rotary
        bolts onto the bare platform. Never negative, so it only ever raises a height."""
        return 0.0 if rotary else max(0.0, float(config.get("platform_height") or 0.0))

    def _platform_now(self):
        """The saved height for the status and the messages; 0 if it cannot be read (every routine
        takes it from the checked settings instead, which refuse a value that is not a height)."""
        try:
            return self._platform(dict(platform_height=self._settings.get(["platform_height"])))
        except (TypeError, ValueError):
            return 0.0

    @classmethod
    def _bed_z(cls, config, rotary=False):
        """The Z of the surface the work lies on: the bare platform's height (flat_bed_z) plus what
        is fitted on it. None while the bed height is not set."""
        if config.get("flat_bed_z") is None:
            return None
        return config["flat_bed_z"] + cls._platform(config, rotary)

    @staticmethod
    def _d_bed(bed, platform, model):
        """How far the working surface is above the bed the camera was calibrated on. A calibration
        that does not say where its bed was is taken as made on the bare platform, so what is
        fitted now lifts the head by its whole height."""
        if model is None or model.bed_ref is None:
            return platform
        return bed - model.bed_ref

    def _platform_changed(self, before, after):
        """What is on the bed was changed: a mode set for the old height must not stay (its focus
        and its obstacle guard were worked out from it), so the mode is withdrawn and with it the
        arm. The automatic mode, if on, sets it again from the new height."""
        try:
            before, after = float(before or 0.0), float(after or 0.0)
        except (TypeError, ValueError):
            return
        if abs(before - after) < 1e-9:
            return
        self._log_line("What is on the bed: %s (it was %s)." % tuple(
            "the bare laser platform" if not v else "something %g mm tall" % v for v in (after, before)))
        self._bridge_disarm("what is on the bed changed, so the focus is worked out again")

    def _api_set_platform(self, data):
        """What is on the bed, from the Burn pane: height, in mm above the bare laser platform (0:
        nothing fitted). Saved as the platform_height setting. Moves nothing; a mode that is set is
        withdrawn (and the laser disarmed), because its focus was worked out from the old height."""
        low, high = config_module.RANGES["platform_height"]
        height = checks.number((data or {}).get("height"), "the height of what is on the bed", low, high, unit="mm")
        if self._running():
            raise ValueError("a job is running: change what is on the bed when it has finished")
        if self._grbl is not None and self._grbl.state() != "Idle":
            raise ValueError("LightBurn is running a job or a jog: change what is on the bed when it is idle")
        before = self._settings.get(["platform_height"])
        self._store(dict(platform_height=height))
        self._platform_changed(before, height)
        return dict(ok=True, platform_height=height, flat_focus=self._flat_focus_status())

    def _flat_hop_now(self):
        """Does flat mode lift the head on long moves? What the flat mode that is set does; with no
        flat mode set, what the setting says the next one will do."""
        ctx = getattr(self._grbl, "context", None) if self._grbl is not None else None
        if getattr(ctx, "mode", None) == "flat":
            return bool(getattr(ctx, "hop", True))
        return bool(self._settings.get_boolean(["flat_hop"]))

    def _api_flat_hop(self, data):
        """Flat mode's lift on long moves, from its box on the Burn pane. on: true (the default: a
        beam-off travel of 30 mm or more goes up 80 mm, across and down) or false (the head stays
        at focus height for every travel; it still lifts over a marked obstacle, and the first move
        after a mode change or a stop still goes up first). Switching it off needs confirm: true.
        Saved as the flat_hop setting and handed to the flat mode that is set, in place: the mode,
        its focus and the arm stay as they are, and nothing moves. Refused while a job or a jog is
        running or the bridge holds an alarm, so that no job is travelled two ways."""
        on = checks.boolean((data or {}).get("on"), "the lift on long moves")
        if not on and (data or {}).get("confirm") is not True:
            raise ValueError("not switched off: without the lift the head stays at burning height for every move, a "
                             "few millimetres above the work, and hits anything on the bed that is taller than the "
                             "work, so it has to be confirmed: untick \"%s\" on the Burn tab and answer OK" % LIFT_BOX)
        if self._running():
            raise ValueError("a job is running: change the lift on long moves when it has finished")
        if self._grbl is not None:
            try:
                self._grbl.set_hop(on)
            except grbl_bridge.BridgeError as exception:
                raise ValueError(exception.message)
        before = bool(self._settings.get_boolean(["flat_hop"]))
        self._store(dict(flat_hop=on))
        if before != on:
            self._log_line("Flat mode lifts the head on long moves again (80 mm up, across, down)." if on else
                           "Flat mode: %s. Marked obstacles are still lifted over." % NO_LIFT)
        return dict(ok=True, flat_hop=self._flat_hop_now(), describe=self._bridge_status().get("describe"))

    def _flat_bed_focus(self, config, module=None):
        """(focus Z, where it came from) for the bare bed with the given laser module (its settings
        entry or its name; the selected one by default), for flat mode's "height above the bed".
        Refused while a red-dot object map is loaded: its base is the object, not the bed, and the
        firmware is lifting the head by the object's shape.

        The focus is the MODULE's: bed height plus that module's focus offset (_bed_focus). Until
        2026-11-30 it was always the 10W's (Z22.21), which with the 2W IR fitted (offset 73.95, bed
        focus Z87.56) is 65 mm too low: the automatic flat mode would have driven the IR module
        into the bed."""
        hm = self._map or {}
        if self._mesh_loaded() and hm.get("source") == "red dot":
            raise ValueError("a red-dot map of an object is loaded, so the bed's focus is not known here: "
                             "press Back to the bed map, or focus from Probe here or the red dot")
        return self._bed_focus(config, module.get("name") if isinstance(module, dict) else module)

    def _flat_focus_status(self):
        try:
            z, source = self._flat_bed_focus(self._checked_loose())
            return dict(bed_z=round(z, 3), source=source)
        except Exception as exception:                       # noqa: BLE001
            return dict(error=str(exception))

    def _dot_bed_focus(self, config):
        """The bare, mapped bed's focus for the red dot, which only the 10W has."""
        return self._bed_focus(config, "10W")

    def _bed_focus(self, config, module_name=None):
        """The focus Z (G-code) for the bare, mapped bed: the map's base focus while the map is
        loaded (the firmware adds the bed's shape), else the bed height plus the focus offset of
        module_name (default: the selected module, which the modes check against M1006). A module
        the settings do not know is refused: another module's offset would focus wrongly."""
        hm = self._map or {}
        base = hm.get("base") or {}
        platform = self._platform(config)
        name = module_name or config.get("selected_module")
        module = next((m for m in config["laser_modules"] if m["name"] == name), None)   # no fallback to the first
        if self._mesh_loaded() and base.get("focus") is not None:
            # the map was probed on what was on the bed then (a map that does not say: the bare
            # platform), so only what has been added since lifts its focus; never lowered
            added = max(0.0, platform - float(hm.get("platform") or 0.0))
            ten = config_module.find_module(config["laser_modules"], "10W") if config.get("laser_modules") else None
            if (module is not None and ten is not None and module["name"] != ten["name"]
                    and base.get("machine_z") is not None and module.get("focus_offset") is not None):
                # the map's base focus is the 10W's (the red dot's): another module focuses from the
                # base's own Z with its own offset (the 2W IR's is 65 mm more)
                f = float(base["machine_z"]) + module["focus_offset"] + added
                return f, "the height map's base Z%.2f + %s offset %.2f%s" % (
                    float(base["machine_z"]), module["name"], module["focus_offset"],
                    " + platform %g" % added if added else "")
            return float(base["focus"]) + added, "the height map's base focus Z%.2f%s" % (
                float(base["focus"]), " + platform %g" % added if added else "")
        if module is None:
            raise ValueError("the bed's focus is not known: OctoBurn does not know which laser module is fitted%s. "
                             "Pick it under Laser module (Calibrate tab)" % (" (%s)" % name if name else ""))
        if config.get("flat_bed_z") is not None and module.get("focus_offset") is not None:
            f = config["flat_bed_z"] + module["focus_offset"] + platform
            return f, "bed Z%.2f + %s offset %.2f%s" % (config["flat_bed_z"], module["name"], module["focus_offset"],
                                                        " + platform %g" % platform if platform else "")
        raise ValueError("the bed's focus is not known yet: set the Bed height (Settings > OctoBurn > The bed and the "
                         "laser module) and the %s's focus offset (Calibrate tab, Focus offset), or load a height map"
                         % module["name"])

    def _dot_bed_mapped(self):
        """Whether a red-dot reading is a height above the MAPPED bed: _dot_lift takes the probed
        bed map's height under the dot out of it (the same condition as there). Without such a
        map the reading is in the machine's own frame, with its zero where the dot was calibrated."""
        hm = self._bed_map() or {}
        return bool(hm) and any("x" in q and "y" in q for q in (hm.get("samples") or []))

    def _dot_focus_bed(self, config):
        """With "Follow the bed slope" on: a function of the dot's LightBurn (x, y) giving the
        bed's own height there in the reading's terms, so that the reading less it is the
        material's THICKNESS at that place. Above a probed bed map the reading is that already
        (0). Otherwise the stored slope says how far the bed there is above or below the bed at
        the stored anchor, where the bed's focus is right. None with the switch off. Raises, like
        the mode would, when the switch is on and the slope cannot be used: before the head moves."""
        if not config.get("bed_plane_follow"):
            return None
        try:
            record, at, _ = self._bed_plane_usable()
        except ValueError as exception:
            raise ValueError("\"%s\" is switched on, but %s, or untick \"%s\" (Calibrate tab, Bed slope)"
                             % (self.BED_PLANE_BOX, str(exception).rstrip("."), self.BED_PLANE_BOX))
        if self._dot_bed_mapped():
            return lambda lb: 0.0
        ox, oy = self._beam_offset(config, config_module.find_module(config["laser_modules"], "10W"))
        return lambda lb: record["ax"] * (lb[0] + ox - at[0]) + record["ay"] * (lb[1] + oy - at[1])

    def _api_dot_focus(self, data):
        """Focus from the red dot: measure the surface at LightBurn (x, y), then put the bridge in
        flat mode with focus = the bed's focus + that height. The laser is NOT armed: arm it as
        usual. Refuses heights it cannot vouch for (a disagreement or no dot).

        With "Follow the bed slope" on, the reading is turned into the material's thickness above
        the bed AT THE DOT'S PLACE (_dot_focus_bed: on the low side of a sloping bed a reading is
        below the calibration's zero with material on it), clipped at 0, and the mode is set as
        for a typed thickness: the bed's focus plus that thickness, right at the stored anchor,
        the slope carrying it everywhere else."""
        config = self._checked_loose()
        bed, why = self._dot_bed_focus(config)
        local = self._dot_focus_bed(config)
        measured = self._api_dot_measure(data)
        h = measured["height"]
        under = 0.0 if local is None else float(local(measured["lb"]))
        thickness = h - under
        if thickness < -1.0:
            raise ValueError("the red dot read %.2f mm, below the bed: not trusted for focus" % h if local is None else
                             "the red dot read %.2f mm, and the bed slope puts the bed there at %+.2f mm: %.2f mm below "
                             "the bed, not trusted for focus" % (h, under, -thickness))
        focus = round(bed + max(thickness, 0.0), 2)
        mode = self._api_bridge_mode(dict(mode="flat", focus_z=focus))
        if local is None:
            self._log_line("Focus from the red dot: %.2f mm high at LightBurn X%.1f Y%.1f, focus Z%.2f (%s + %.2f)."
                           % (h, measured["lb"][0], measured["lb"][1], focus, why, max(h, 0.0)))
        else:
            self._log_line("Focus from the red dot: it read %.2f mm at LightBurn X%.1f Y%.1f, where the bed is at %+.2f mm "
                           "(%s), so the material is %.2f mm thick: focus Z%.2f (%s + %.2f) where the focus was set, and "
                           "the bed slope from there."
                           % (h, measured["lb"][0], measured["lb"][1], under,
                              "the mapped bed" if self._dot_bed_mapped() else "the bed slope", max(thickness, 0.0), focus,
                              why, max(thickness, 0.0)))
        return dict(ok=True, height=h, focus_z=focus, bed_focus=bed, measured=measured, bridge=mode,
                    **({} if local is None else dict(thickness=round(max(thickness, 0.0), 3), bed_there=round(under, 3))))

    def _api_dot_map(self, data):
        """The red-dot map (_dot_map), and its last word to the page: the map sends a progress
        message per point, and the page shows "Working" from the first one until a message says
        the routine has ended. It never came, so the bar stayed until the page was reloaded."""
        self._dot_map_said = False
        try:
            out = self._dot_map(data)
        except Exception as exception:
            if self._dot_map_said:
                stopped = "was stopped" in str(exception)
                self._plugin_manager.send_plugin_message(self._identifier, dict(
                    type="aborted" if stopped else "failed", mode="dot_map",
                    message="Red-dot map %s: %s" % ("stopped" if stopped else "failed", exception)))
            raise
        self._plugin_manager.send_plugin_message(self._identifier, dict(
            type="done", mode="dot_map", message="Red-dot map: %d points." % out["points"]))
        return out

    def _dot_map(self, data):
        """A height map from the red dot instead of the probe: one reading from Z100 per point of
        a grid over the LightBurn box (x0, y0, x1, y1) every `step` mm, fitted to the printer's
        mesh like a probed map. Replaces the stored map (the old one is kept in
        height_map_previous.json) and, if a map is loaded in the printer, loads this one in its place
        (the two must match). Heights are taken in the current map's
        frame (the dot is calibrated on it). Moves the head (beam off, LightBurn locked out)."""
        config, model, ctx = self._closeup_setup()
        dm = self._dot_model()
        if dm is None:
            raise ValueError("calibrate the red dot first: Calibrate tab, Close-up camera and red dot, step 4")
        self._dot_platform_check(ctx.get("platform", 0.0))
        old = self._map or {}
        base = old.get("base") or {}
        if not base or base.get("machine_x") is None:
            raise ValueError("the red-dot map is built in the frame of a probed map: make one first")
        shift = (base["machine_x"] - base["x"], base["machine_y"] - base["y"])
        x0, y0, x1, y1 = (_number(data, k, -XY_BOX, XY_BOX) for k in ("x0", "y0", "x1", "y1"))
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        step = _number(data, "step", 10.0, 100.0, default=40.0)
        nx, ny = int((x1 - x0) // step) + 1, int((y1 - y0) // step) + 1
        if nx * ny > DOT_MAP_MAX_POINTS:
            raise ValueError("%d points: at most %d (a bigger step)" % (nx * ny, DOT_MAP_MAX_POINTS))
        if nx * ny < 4:
            raise ValueError("a map needs a box at least one step across both ways")
        z = self._dot_z(data, ctx, DOT_MAP_Z + ctx.get("platform", 0.0))
        self._dot_clearance(ctx, z, "The red-dot map")      # every point is read, and the bed crossed, at this height
        o = ctx["o"]
        raw = self._map_raw()
        # points in the probed map's own terms: the surface's Z (G-code and machine) and its focus,
        # each the base point's plus the height above it (heightmap._base derives machine focus)
        z0, mz0, focus0 = base.get("z", 0.0), base.get("machine_z"), base.get("focus")
        targets = []
        for j in range(ny):                          # serpentine, near rows first
            row = [(x0 + i * step, y0 + j * step) for i in range(nx)]
            targets += row if j % 2 == 0 else row[::-1]
        readings, failed = self._dot_grid(config, ctx, model, dm, targets, z, "the red-dot map",
                                          "mapping the bed with the red dot", "dot_map", "Red-dot map: point")
        points = []
        for r in readings:
            bx, by = r["dot_b"]
            height = r["h"] + (float(raw(bx, by)) if raw is not None else 0.0)   # in the map's frame
            points.append(dict(x=round(bx, 2), y=round(by, 2), z=round(z0 + height, 4),
                               focus=None if focus0 is None else round(focus0 + height, 4),
                               machine_z=None if mz0 is None else round(mz0 + height, 4),
                               height=round(height, 4), px=r["px"], head=r["head"], seconds=r.get("seconds")))
        if len(points) < max(4, len(targets) // 2):
            raise ValueError("only %d of %d red-dot readings worked: no map made (%s)"
                             % (len(points), len(targets), failed[0]["why"] if failed else ""))
        # A map of one object: the mesh holds its edge heights flat beyond the scan (heightmap
        # build plateau). Merging the old map's bed points made the fit swing -33..+37 mm at the
        # object's edge (2026-11-21), and the object alone carried its slope across the bed.
        dot_pts = list(points)
        kept = 0
        try:
            # on the printer's own grid (the old map was refitted to it), so loading needs no refit
            built = heightmap.build(points, shift, start=old.get("start"), spacing=old.get("spacing"),
                                    tolerance=config["map_tolerance"], focus_gap=self._map_gap(config),
                                    plateau=True)
        except heightmap.MapError as exception:
            raise ValueError(str(exception))
        # how the new map compares with the old one at each reading (the probe check)
        compare = []
        if raw is not None:
            for p in dot_pts:
                compare.append(round(p["height"] - float(raw(p["x"], p["y"])), 3))
        built.update(created=time.time(), module="10W", points=len(points), complete=not failed,
                     source="red dot", step=step, z=z, failed=failed, dot_points=len(dot_pts),
                     kept_from_map=kept, platform=old.get("platform") or 0.0,   # in the old map's frame
                     frame=ctx.get("frame"))                 # where the machine's travel ended (frame.py)
        # the measured height above the bed where the map is zero: the map holds heights relative
        # to its lowest point, so a close-up needs this to place the object's top
        zb = built.get("base") or {}
        near = min(dot_pts, key=lambda q: (q["x"] - zb.get("x", 0.0)) ** 2 + (q["y"] - zb.get("y", 0.0)) ** 2)
        built["footprint"] = [min(q["x"] for q in dot_pts), min(q["y"] for q in dot_pts),
                              max(q["x"] for q in dot_pts), max(q["y"] for q in dot_pts)]
        tallest = max(q["height"] for q in dot_pts)
        built["zero_h"] = round(float(near["height"]) - float(heightmap.evaluate(
            built["nodes"], built["start"], built["spacing"], near["x"] + shift[0], near["y"] + shift[1],
            extrapolate=True)), 4)
        if failed:
            built["warnings"].append("%d red-dot reading%s failed and %s left out."
                                     % (len(failed), "" if len(failed) == 1 else "s",
                                        "was" if len(failed) == 1 else "were"))
        if old:
            self._write_json(MAP_PREVIOUS_FILE, old)
            if old.get("source") != "red dot":
                self._write_json(BED_MAP_FILE, old)
        if tallest > config["module_gap"] - _obstacle_margin(config["module_gap"]):
            # an object the module cannot clear at bed focus: keep it off it in flat burns (the
            # scan's footprint, in LightBurn mm, grown by a margin: the object may reach past it)
            fp, grow = built["footprint"], 10.0
            self._add_obstacle([fp[0] - o[0] - grow, fp[1] - o[1] - grow, fp[2] - o[0] + grow, fp[3] - o[1] + grow],
                               tallest, "the red-dot mapped object", "red dot", map_created=built.get("created"))
            self._log_line("The red-dot map added that obstacle by itself: the mapped object is %.1f mm tall, more than "
                           "the laser module clears at the bed's focus (Module gap %g mm). When the object is off the "
                           "bed, press Clear obstacles (Camera tab)." % (tallest, config["module_gap"]))
        self._map = built
        self._write_json(MAP_FILE, built)
        if self._mesh_loaded():
            # the printer holds the old map: the stored map and the loaded one must match (the
            # work-offset check subtracts the stored one), so load the new one now, or go back
            try:
                self._api_map_load({})
            except ValueError as exception:
                self._map = old
                self._write_json(MAP_FILE, old)
                raise ValueError("the red-dot map could not be loaded (%s): the old map is back" % exception)
        self._log_line("Red-dot height map: %d points, range %.3f mm, fit within %.3f mm (rms %.3f)%s%s." % (
                           len(points), built["range"], abs(built["worst"]["miss"]), built["rms"],
                           ("; against the old map %+.2f..%+.2f mm" % (min(compare), max(compare))) if compare else "",
                           ", loaded into the printer" if self._mesh_loaded() else "; press Load into the printer (Surface tab) to use it"))
        return dict(ok=True, height_map=self._map_summary(), failed=failed, compare=compare,
                    points=len(dot_pts), kept_from_map=kept, seconds=[p.get("seconds") for p in dot_pts])

    def _dot_grid(self, config, ctx, model, dm, targets, z, what, busy, mode, label):
        """One red-dot reading per target (LightBurn x, y), all from head height z: the motion and
        the safety steps that the red-dot map and the bed slope measurement share. The door must
        be shut (asked now), the head is settled over the bed, LightBurn is locked out while the
        head moves (busy says why), Stop and the door opening end it before its next move, a
        target that cannot be read is left out and named, and the page is sent a progress message
        per reading (mode, label). The caller has checked the clearance at z (_dot_clearance): the
        head never goes lower. Beam off (M5 before every move). Returns (readings, failed): each
        reading is _dot_read's dict plus lb, its target."""
        o = ctx["o"]
        self._door_shut(what)
        self._closeup_settle(config, ctx)
        if self._grbl is not None:
            self._grbl.lock_out(busy)
        readings, failed = [], []
        h_guess = 0.0
        try:
            with self._moving_head(what):
                for n, (lx, ly) in enumerate(targets, 1):
                    try:
                        r = self._dot_read(config, ctx, model, dm, (lx + o[0], ly + o[1]), z, h_guess)
                    except (ValueError, CloseupError) as exception:
                        failed.append(dict(lb=[lx, ly], why=str(exception)))
                        continue
                    h_guess = r["h"]
                    readings.append(dict(r, lb=[lx, ly]))
                    self._plugin_manager.send_plugin_message(self._identifier, dict(
                        type="progress", mode=mode, done=n, total=len(targets),
                        message="%s %d of %d." % (label, n, len(targets))))
                    self._dot_map_said = True                # a last word must follow (done, failed or aborted)
        finally:
            if self._grbl is not None:
                self._grbl.lock_release()
        return readings, failed
    def _dot_calib_sample(self, config, ctx, model, dm, target, z):
        r = self._dot_read(config, ctx, model, dm, target, z, 0.0)
        rel = (r["dot_b"][0] - r["head"][0], r["dot_b"][1] - r["head"][1], -z)
        lift, mapped = self._dot_lift(r["head"], r["dot_b"])
        if self._map_raw() is not None and not mapped:
            raise ValueError("calibrate the red dot where the bed map was probed (the dot and the "
                             "head both inside it): outside it the bed's height is a guess")
        bed = self._bed_map()
        bed_here = float(self._raw_of(bed)(r["dot_b"][0], r["dot_b"][1])) if bed else 0.0
        return dict(z=z, x=r["px"][0], y=r["px"][1], lift=lift, rel=rel,
                    dot_b=[round(float(v), 3) for v in r["dot_b"]], at_head=round(lift + bed_here, 4))

    @staticmethod
    def _dot_calib_check(samples, allowed, z_top):
        """On flat paper the dot lands on one spot at every height. If it wanders, the light was
        caught by something taller on its way in (it comes from +X at ~36 degrees: 2026-11-22 a
        box beside the spot gave dot X 109..118 for a target at 99, and a model 20 mm out)."""
        import numpy
        xs = [q["dot_b"][0] for q in samples]
        ys = [q["dot_b"][1] for q in samples]
        spread = max(max(xs) - min(xs), max(ys) - min(ys))
        # ... and whatever its angle, from flat paper the light's path is straight: the dot's place
        # relative to the head is a line in Z (measured 2026-12-01: 0.09 mm off one over 100 mm)
        zz = numpy.array([q["z"] for q in samples])
        bend = max(float(numpy.abs(r - numpy.polyval(numpy.polyfit(zz, r, 1), zz)).max())
                   for r in (numpy.array([q["rel"][0] for q in samples]), numpy.array([q["rel"][1] for q in samples]))) \
            if len(samples) >= 3 else 0.0
        if spread > allowed:
            what = "moved %.1f mm across the heights (X%.1f..%.1f)" % (spread, min(xs), max(xs))
        elif bend > DOT_CALIB_BEND:
            what = "has a path that bends by %.1f mm across the heights" % bend
        else:
            return
        raise ValueError("the red dot %s: something taller is catching the light on its way in from the +X "
                         "side. Calibrate where nothing stands within about %.0f mm to the right of the spot"
                         % (what, z_top * 0.75))

    def _api_dot_calibrate(self, data):
        """Calibrate the red dot over flat paper at LightBurn (x, y): photos at five head heights,
        twice, a pinhole fit, and the light's ray from the camera model. clear: true confirms nothing
        but the flat sheet is under the dot and the module (the head goes down to Z100)."""
        if not data.get("clear"):
            raise ValueError("the spot must be flat paper with nothing taller nearby: tick \"%s\" (Calibrate tab, "
                             "Close-up camera and red dot) first" % CALIB_CLEAR_BOX)
        self._kit_guard(data, "the red-dot calibration")    # its heights would move with the touchscreen's kit setting
        config, model, ctx = self._closeup_setup()
        lb = (_number(data, "x", -XY_BOX, XY_BOX), _number(data, "y", -XY_BOX, XY_BOX))
        o = ctx["o"]
        target = (lb[0] + o[0], lb[1] + o[1])
        platform = ctx.get("platform", 0.0)                 # what is fitted on the bed: every height that much higher
        zs = checks.numbers(data.get("z") or [z + platform for z in DOT_CALIB_Z],
                            "z (the head heights the red dot calibrates from)",
                            DOT_Z_MIN + platform, self._z_top(ctx.get("z_max")), least=4, most=12, unit="mm")
        # the tick box says the bed holds nothing but flat paper: the clearance is over that
        self._dot_clearance(ctx, min(zs), "The red-dot calibration", flat=True)
        self._door_shut("the red-dot calibration")
        self._closeup_settle(config, ctx)
        if self._grbl is not None:
            self._grbl.lock_out("calibrating the red dot")
        samples = []
        try:
            # The light's angle differs from module to module, and a dot aimed with another's lands
            # millimetres off from height to height, as it does when something taller catches it. So
            # twice: the first pass finds this module's ray, and aimed with that the dot must hold still.
            with self._moving_head("the red-dot calibration"):
                dm = None
                for allowed in (DOT_CALIB_SPREAD, DOT_CALIB_SPREAD_AIMED):
                    seen = [self._dot_calib_sample(config, ctx, model, dm, target, z)
                            for z in sorted(zs, reverse=True)]          # from the top down
                    self._dot_calib_check(seen, allowed, max(zs))
                    samples += seen
                    dm = redot.fit(samples)
        finally:
            if self._grbl is not None:
                self._grbl.lock_release()
        # A flat top under the dot at every height passes both checks above (6 to 14 mm of it did), and
        # then focus would go that far into the work: ask the camera how high the surface really was.
        above = redot.surface_above_bed(dm, model, ctx.get("d_bed", 0.0))
        if abs(above) > DOT_CALIB_HEIGHT:
            raise ValueError("the surface under the red dot seems to be %.1f mm %s the bed. Calibrate over flat "
                             "paper on the bare bed, with nothing within about %.0f mm to the right of the spot. If "
                             "it was, the bed height or the close-up camera's calibration is out of date"
                             % (abs(above), "above" if above > 0 else "below", max(zs) * 0.75))
        dm.time = time.time()
        bed = self._bed_map()
        self._save_json(os.path.join(CLOSEUP_DIR, DOT_MODEL_FILE),
                        dict(dm.to_dict(), samples=samples, lb=list(lb), platform=platform,
                             bed_created=bed.get("created") if bed else None,
                             frame=ctx.get("frame")))            # where the machine's travel ended (frame.py)
        self._log_line("Red dot calibrated at LightBurn X%.1f Y%.1f: residual %.2f px, %.3f mm per px at Z100, "
                       "surface %+.1f mm from the bed." % (lb[0], lb[1], dm.residual_px, dm.mm_per_px(100.0), above))
        return dict(ok=True, model=dm.to_dict(), samples=samples, mm_per_px_z100=dm.mm_per_px(100.0))

    # -- air purifier -----------------------------------------------------

    def _air_config(self):
        try:
            config = config_module.purifier_config(self._config())
        except SettingsError as exception:
            self._logger.warning("air purifier off: %s", exception)
            config = dict(enabled=False)
        config["on_learned"] = self._air_learned
        return config

    def _air_send(self, lines):
        if self._printer.is_operational():
            self._printer.commands(list(lines), tags={AIR_TAG})

    def _air_watts(self):
        detected = self._detected or {}
        return purifier_mod.module_watts(detected.get("toolhead")) if detected.get("laser") else 0.0

    def _air_start(self):
        self._air = air_mod.AirController(self._air_config(), self._air_send, self._air_watts,
                                          logger=self._logger, log_line=self._log_line)
        saved = self._read_json(AIR_STATS_FILE)
        if saved:
            self._air.stats.update(saved)
        self._air_running = True
        # a restart may have left it running: off first (the socket; the fan if the printer is up)
        threading.Thread(target=self._air.off, args=("OctoPrint started",),
                         name="laserheightprobe-air-off", daemon=True).start()
        threading.Thread(target=self._air_loop, name="laserheightprobe-air", daemon=True).start()

    def _air_loop(self):
        saved_s, next_filter = None, time.time() + 30.0
        while getattr(self, "_air_running", False):
            time.sleep(AIR_STEP_S)
            if self._air is None:
                continue
            self._air.step()
            run_s = round(self._air.stats.get("run_s", 0.0))
            if run_s != saved_s and (saved_s is None or run_s - saved_s >= 60 or not self._air.gear):
                self._save_json(AIR_STATS_FILE, self._air.stats)
                saved_s = run_s
            if time.time() >= next_filter:
                next_filter = time.time() + AIR_FILTER_EVERY_S
                try:
                    self._air_filter_check()
                except Exception:                    # noqa: BLE001 - best effort, never in a job
                    self._logger.debug("purifier filter check skipped", exc_info=True)

    def _air_idle(self):
        """Nothing that a bare M1011 (a status read in the firmware) could get in the way of."""
        return (self._printer.is_operational() and not self._printer.is_printing()
                and not self._printer.is_paused() and not self._running()
                and (self._grbl is None or self._grbl.state() == "Idle")
                and self._air.policy.session is None)

    def _air_filter_check(self):
        if not self._air.config.get("enabled") or not self._air_idle():
            return
        info = gcode.purifier_info(self._bridge.run(["M1011"], 15.0))
        before = (self._air.filter or {}).get("lifetime")
        self._air.filter = dict(info, time=time.time()) if info else None
        now = (info or {}).get("lifetime")
        if now and now != before and now != "normal":
            self._log_line("Air purifier: the filter's life reads %s%s." % (now, ": replace it soon" if now == "low" else ""))

    def _air_stop(self, reason):
        self._air_running = False
        if self._air is not None:
            self._air.off(reason, stop_policy=True)
            self._save_json(AIR_STATS_FILE, self._air.stats)

    def _air_reconfigure(self):
        if self._air is None:
            return
        old = self._air
        config = self._air_config()
        with old.lock:
            old.config = config
            old.policy.c.update(config.get("policy") or {})
            old.policy.tau_s = config.get("tau_s")
            old.ha = air_mod.HomeAssistant(config.get("ha_url"), config.get("ha_token"))

    def _air_learned(self, tau):
        # keep a smoothed decay time: half the old, half the new. Only a plausible one: a stored
        # value outside its range would fail the settings check that every job runs.
        lo, hi = config_module.RANGES["purifier_tau_s"]
        if not lo <= tau <= min(hi, 3600.0):
            self._log_line("Air purifier: ignored a decay time of %.0f s (not plausible)." % tau)
            return
        old = self._settings.get(["purifier_tau_s"])
        new = tau if not old else 0.5 * float(old) + 0.5 * tau
        threading.Thread(target=self._store, args=(dict(purifier_tau_s=round(new, 1)),),
                         name="laserheightprobe-air-learn", daemon=True).start()

    def _api_purifier_stop(self, data):
        self._air.off("Stop pressed in OctoPrint", stop_policy=True)
        return dict(ok=True, purifier=self._air.status())

    def _api_purifier_test(self, data):
        """Power, fan at gear 1 for a few seconds, the firmware's report, off. For checking the
        wiring; the filter is precious, so it is capped."""
        seconds = _number(data, "seconds", 0.0, AIR_TEST_MAX_S, default=5.0, unit="s")
        if not self._printer.is_operational():
            raise ValueError("the printer is not connected")
        if self._air.policy.session is not None:
            raise ValueError("the purifier is following a job: Stop it first")
        ha = self._air.ha
        lines = []
        try:
            if ha.ready:
                ha.switch(self._air.config["switch"], True)
            time.sleep(2.0)
            self._printer.commands(["M1011 F1"], tags={AIR_TAG})
            time.sleep(max(0.0, seconds - 2.0))
            lines = self._bridge.run(["M1011"], 15.0)
        finally:
            self._air.off("test finished")
        report = [l for l in lines if "Purifier" in l]
        return dict(ok=True, report=report, socket=ha.ready)

    def _bridge_start(self):
        try:
            config = self._checked_loose()
        except ValueError as exception:
            self._logger.warning("LightBurn bridge not started: %s", exception)
            return
        if not config["bridge_enabled"]:
            return
        self._grbl = grbl_bridge.Bridge(_OctoSender(self), logger=self._logger,
                                        pointer_switch=self._macro_pointer,
                                        camera_trigger=self._macro_camera)
        self._grbl_stop.clear()
        try:
            server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            server.bind(("0.0.0.0", config["bridge_port"]))
            server.listen(1)
            server.settimeout(1.0)
        except (OSError, socket.error) as exception:
            self._logger.error("LightBurn bridge: cannot listen on port %s: %s", config["bridge_port"],
                               exception)
            self._grbl = None
            return
        self._grbl_server = server
        threading.Thread(target=self._bridge_accept, args=(server, config["bridge_allow"]),
                         name="laserheightprobe-grbl", daemon=True).start()
        threading.Thread(target=self._bridge_pump, name="laserheightprobe-grbl-pump",
                         daemon=True).start()
        self._burns_start()
        self._logger.info("LightBurn bridge listening on port %s for %s", config["bridge_port"],
                          ", ".join(config["bridge_allow"]))

    def _bridge_stop(self):
        self._grbl_stop.set()
        if self._grbl_server is not None:
            try:
                self._grbl_server.close()
            except (OSError, socket.error):
                pass
            self._grbl_server = None

    def _bridge_pump(self):
        while not self._grbl_stop.is_set():
            bridge = self._grbl
            if bridge is not None and self._printer.is_operational():
                try:
                    bridge.pump()
                except Exception:                              # noqa: BLE001
                    self._logger.exception("LightBurn bridge pump")
            self._grbl_stop.wait(0.02)

    # TCP keepalive on LightBurn's connection: first probe after this many seconds without traffic,
    # then one every `interval`, and the connection is dead after `count` unanswered (25 s in all).
    # The operating system answers the probes, so a LightBurn that is merely quiet is never dropped.
    # There is deliberately no "no bytes for N seconds" limit: LightBurn does not poll all the time
    # (tests/data/lightburn/stream_capture_2_1_04.log has 24 s of silence in a paused job, then Stop
    # on the same connection), and dropping a live connection stops the job.
    BRIDGE_KEEPALIVE = (10, 5, 3)
    BRIDGE_REPLACE_WAIT_S = 20.0   # how long a new connection waits for the old one's stop to finish

    def _bridge_keepalive(self, conn):
        """So a LightBurn computer that slept, crashed or dropped off the network without closing
        the connection is noticed: the read then fails and the session ends (stop, laser off)."""
        idle, interval, count = self.BRIDGE_KEEPALIVE
        options = [(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)]
        for name, value in (("TCP_KEEPIDLE", idle), ("TCP_KEEPALIVE", idle), ("TCP_KEEPINTVL", interval),
                            ("TCP_KEEPCNT", count)):
            if hasattr(socket, name):                          # TCP_KEEPIDLE is TCP_KEEPALIVE on macOS
                options.append((socket.IPPROTO_TCP, getattr(socket, name), value))
        for level, option, value in options:
            try:
                conn.setsockopt(level, option, value)
            except (OSError, socket.error, AttributeError) as exception:
                self._logger.info("LightBurn bridge: keepalive option not set: %s", exception)

    def _bridge_accept(self, server, allow):
        while not self._grbl_stop.is_set():
            try:
                conn, addr = server.accept()
            except socket.timeout:
                continue
            except (OSError, socket.error):
                return
            try:
                self._bridge_admit(conn, addr[0], allow)
            except Exception:                                  # noqa: BLE001 - never kill the listener
                self._logger.exception("LightBurn bridge: accepting %s", addr[0])
                self._bridge_close(conn)

    @staticmethod
    def _bridge_close(conn):
        try:
            conn.close()
        except (OSError, socket.error):
            pass

    def _bridge_admit(self, conn, who, allow):
        """One client at a time, decided here on the listener's thread (the client's own thread used
        to note it, so two connections arriving together were both served). A second connection
        from another address is refused. One from the same address is LightBurn connecting again:
        its old connection may be dead without the bridge knowing (the computer slept), so the old
        session is closed first, with its stop and laser off, and only then is the new one served.
        That is so in the middle of a job too: whatever connects from LightBurn's computer ends the
        burn, which is the careful side (the other way, a live job keeps the place and the newcomer
        is refused, leaves a LightBurn that gave its connection up without closing it locked out
        while its job burns on). Returns whether the connection is being served."""
        if who not in allow:
            self._logger.warning("LightBurn bridge: refused %s (not in bridge_allow)", who)
            self._bridge_close(conn)
            return False
        entry = dict(who=who, conn=conn, stop=threading.Event(), thread=None)
        with self._grbl_lock:
            old = self._grbl_session
            if old is None:
                self._grbl_session, self._grbl_client = entry, who
        if old is not None:
            if old["who"] != who:
                self._logger.warning("LightBurn bridge: refused %s (%s is connected)", who, old["who"])
                self._bridge_close(conn)
                return False
            self._log_line("LightBurn connected again from %s: its old connection is closed first "
                           "(stopped, laser off)." % who)
            old["stop"].set()
            try:
                old["conn"].shutdown(socket.SHUT_RDWR)         # wakes its read at once
            except (OSError, socket.error):
                pass
            if old["thread"] is not None:
                old["thread"].join(self.BRIDGE_REPLACE_WAIT_S)
            with self._grbl_lock:
                if self._grbl_session is not None:
                    self._logger.warning("LightBurn bridge: refused %s (its old connection has not closed yet)", who)
                    self._bridge_close(conn)
                    return False
                self._grbl_session, self._grbl_client = entry, who
        self._bridge_keepalive(conn)
        entry["thread"] = threading.Thread(target=self._bridge_serve, args=(conn, who),
                                           name="laserheightprobe-grbl-client", daemon=True)
        entry["thread"].start()
        return True

    def _bridge_serve(self, conn, who):
        with self._grbl_lock:
            entry = self._grbl_session
            if entry is None or entry["conn"] is not conn:     # called directly, not through _bridge_admit
                entry = dict(who=who, conn=conn, stop=threading.Event(), thread=None)
                if self._grbl_session is None:
                    self._grbl_session, self._grbl_client = entry, who
        self._log_line("LightBurn connected from %s." % who)
        lock = threading.Lock()

        def write(text):
            with lock:
                conn.sendall(text.encode("ascii", "replace"))
        session = grbl_bridge.GrblSession(self._grbl, write, logger=self._logger)
        try:
            session.start()
            conn.settimeout(1.0)
            while not self._grbl_stop.is_set() and not entry["stop"].is_set() and session.alive:
                try:
                    data = conn.recv(4096)
                except socket.timeout as exception:
                    if getattr(exception, "errno", None):      # the system's "timed out" (keepalive: the peer
                        raise                                  # is dead), not this read's own 1 s timeout
                    continue
                if not data:
                    break
                session.receive(data)
        except (OSError, socket.error) as exception:           # a reset, or keepalive found the peer dead
            self._logger.info("LightBurn bridge connection: %s", exception)
        finally:
            disarmed = False
            try:
                disarmed = session.close()                     # stop, laser off, and the arm withdrawn
            except Exception:                                  # noqa: BLE001
                self._logger.exception("LightBurn bridge: closing the session of %s", who)
            self._bridge_close(conn)
            with self._grbl_lock:
                if self._grbl_session is entry:
                    self._grbl_session = self._grbl_client = None
            if session.refused:
                self._log_line("That was a web request, not LightBurn (%s): refused." % who)
            else:
                self._log_line("LightBurn disconnected (%s): stopped, laser off%s." % (
                    who, ", and the laser disarmed: arm it again when LightBurn is back" if disarmed else ""))

    def _bridge_disarm(self, why):
        # More than the arm: the MODE is withdrawn (set_context(None): pointer off, anything moving
        # stopped, M5), so LightBurn can move nothing until a mode is set again. With the automatic
        # mode on that happens by itself, never armed. Called when the plugin is about to move the
        # head itself, away from the mode's last point (a close-up, calibration photos, a marker
        # search, a probe job), and when what the mode was built on has gone (the printer
        # disconnected, Off, a change of what is on the bed or of the machine's travel).
        # An alarm with no mode set is cleared the same way (Off clears any alarm).
        if self._grbl is not None and (self._grbl.context is not None or self._grbl.error):
            self._grbl.set_context(None)
            self._log_line("LightBurn bridge disarmed and the mode withdrawn: %s." % why)

    def _work_offset(self):
        """(dx, dy, dz) of any G92 / work origin beyond the home offsets (M206), or raise."""
        lines = self._bridge.run(["M503"], 30.0)
        shift = gcode.work_offset(lines)
        if shift is None:
            raise ValueError("cannot read the step counters and home offsets (M114, M503), so a work "
                             "offset cannot be ruled out")
        # With the height map loaded the step count holds the levelling at the head too; that is
        # the map, not a work offset.
        if self._mesh and self._mesh.get("loaded_at") and self._map:
            steps_xy = gcode.xy_steps_per_mm(lines)
            mxy = gcode.machine_xy(lines, steps_xy) if steps_xy else None
            if mxy is None:
                raise ValueError("cannot read the head's machine X, Y, so the height map's levelling "
                                 "cannot be told from a work offset")
            dz = heightmap.evaluate(self._map["nodes"], self._map["start"], self._map["spacing"], mxy[0], mxy[1],
                                    extrapolate=True)
            shift = (shift[0], shift[1], round(shift[2] - dz, 3))
        return shift

    def _api_bridge_mode(self, data):
        """Pick what LightBurn drives: rotary (the stored rotary measurement), flat (one focus Z
        from the last Probe here, or focus_z), or off. laser: true arms the laser for
        bridge_arm_minutes. The mode is bound to that measurement: a new one disarms it.
        One call at a time: the automatic mode's step waits for it (it un-pauses the automatic
        mode well before its own mode is in place)."""
        with self._mode_lock:
            return self._bridge_mode_locked(data)

    @staticmethod
    def _module_envelope(config, module):
        from . import rotary_gcode
        return rotary_gcode.module_envelope(module["name"] if module else None, config.get("module_bodies"),
                                            config.get("module_gap"))

    def _bridge_mode_locked(self, data):
        from . import rotary_gcode
        if self._grbl is None:
            raise ValueError("the LightBurn link is switched off: turn on \"Answer as a GRBL laser for LightBurn\" in "
                             "OctoBurn's settings (LightBurn bridge) and restart OctoPrint")
        mode = str(data.get("mode") or "")
        if mode == "off":
            self._bridge_disarm("turned off")
            if not data.get("auto"):
                self._auto_paused = True                     # Off means off: no automatic mode until one is picked
            return dict(ok=True, mode=None)
        if self._running():
            raise ValueError("a probe job is running")
        if not data.get("auto"):
            self._auto_paused = False
        if self._printer.is_printing() or self._printer.is_paused():
            raise ValueError("the printer is busy with a job")
        self._detect()                                     # picks the module M1006 names; reads the travel's ends
        self._frame_guard()                                # every mode's heights are stored ones (the rotary's too)
        config = self._checked_loose()
        self._mesh_guard()                                 # a home since the map was loaded can fade it out
        shift = self._work_offset()
        # With the height map loaded the step count holds the firmware's lift at the head, which
        # _work_offset subtracts as heightmap.evaluate models it. On 2026-11-20 the two differed
        # by up to ~0.16 mm, because the model was plain bilinear and the A350 lays its grid
        # slightly elsewhere (27 mm a point, not 28); since the firmware's own interpolation is
        # modelled (2026-11-21, the note in heightmap.py) they match to 0.002 mm. So MESH_Z_TOLERANCE (0.1) is slack over
        # that match, not room for the old 0.16, which it would refuse. A real Z work offset
        # (LightBurn's G92 Z0) is millimetres.
        z_tolerance = MESH_Z_TOLERANCE if (self._mesh and self._mesh.get("loaded_at")) else 0.02
        if max(abs(shift[0]), abs(shift[1])) > 0.02 or abs(shift[2]) > z_tolerance:
            raise WorkOffsetError(_work_origin(shift), shift)
        module = config_module.find_module(config["laser_modules"], config["selected_module"])
        if module is None:
            raise ValueError("pick the laser module in the OctoBurn settings first")
        offset = module["focus_offset"]
        if module["dx"] is None:
            raise ValueError("the %s beam offset (dx, dy) is not measured: the bridge cannot put its "
                             "beam where the probe measured" % module["name"])
        why = config_module.toolhead_mismatch(module["name"],
                                              gcode.toolhead(self._bridge.run(["M1006"], 30.0)))
        if why:
            raise ValueError(why)
        why = rotary_mismatch(mode, self._bridge.run(["M114"], 30.0))
        if why:
            raise ValueError(why)
        opens = self._door_opens
        if data.get("laser"):
            self._door_check()
            self._laser_on_head()
        arm_minutes = config["bridge_arm_minutes"]
        if data.get("arm_minutes") is not None:
            # the job queue arms each band for its own length (a 30 min arm ran out mid-job on 2026-11-23)
            arm_minutes = _float(data, "arm_minutes")
            lo, hi = config_module.RANGES["bridge_arm_minutes"]
            if not lo <= arm_minutes <= hi:
                raise ValueError("arm_minutes must be %g to %g" % (lo, hi))
        laser_until = (time.monotonic() + 60.0 * arm_minutes) if data.get("laser") else None
        seg = config["bridge_seg_mm"]
        if mode == "rotary":
            if not self._rotary or not self._rotary.get("complete"):
                stale = (self._rotary or {}).get("stale")
                raise ValueError("the rotary measurement is stale (%s): measure the object again (Rotary tab, \"Measure again\")" % stale["reason"] if stale else
                                 "there is no complete rotary measurement: measure the object first (Rotary tab, \"Measure a new object\")")
            surface = rotary_gcode.Surface(self._rotary, offset)
            rotary_gcode.check_offset(offset)
            envelope = self._module_envelope(config, module)            # refuses a module not measured
            summary = self._rotary["summary"]
            y_origin = _number(data, "y_origin", -XY_BOX, XY_BOX, default=summary["body_from_y"])
            describe = ("rotary: diameter %.2f mm (LightBurn's rotary diameter and dia= must match), "
                        "body Y%.1f to Y%.1f, top Z%.3f, %s focus %+.2f, LightBurn X0 = Y%.2f" % (
                            2 * surface.r, summary["body_from_y"], summary["body_to_y"], summary["top_z"],
                            module["name"], offset, y_origin))
            clear_note = rotary_gcode.Clearance(surface, envelope).describe(y_origin)
            if clear_note:
                describe += "; " + clear_note               # a shaped object: part of it is out of reach
            b_shift = float(self._b_frame.get("shift") or 0.0)
            if abs(b_shift) > 1e-6:
                describe += (", B shifted %+.2f deg since the measurement (a power cycle reset the "
                             "rotary's count)" % b_shift)
            context = grbl_bridge.RotaryContext(surface, y_origin, rotary_gcode.Y_SIGN, rotary_gcode.B_SIGN,
                                                seg_max=seg, beam_dx=module["dx"], beam_dy=module["dy"],
                                                laser_until=laser_until, describe=describe,
                                                module=module["name"], b_shift=b_shift,
                                                max_b_feed=config.get("rotary_max_b_feed"),
                                                envelope=envelope)
        elif mode == "flat":
            lo, hi, z_max = self._soft_limits(with_z=True)
            if self._mesh_loaded():
                self._map_frame_guard()                      # the loaded map's base focus is a machine Z
            given_at = touched = at = at_words = None        # where this focus was measured, when the source says
            if data.get("focus_z") not in (None, ""):
                low, high, why = self._focus_range(config, module, z_max)
                try:
                    focus_z = _number(data, "focus_z", low, high, what="the focus Z")
                except ValueError as exception:
                    raise ValueError("%s (%s; the top is the Z limit)" % (exception, why))
                source = "focus Z given"
                given_at = data.get("anchor")                # LightBurn [x, y]: checked below, once the work area is known
            elif data.get("height") is not None:
                # the bed's focus plus the work's height above the bed (0: on the bed)
                height = config_module.number("closeup_height", data.get("height"))
                bed_z, bed_source = self._flat_bed_focus(config, module)
                if not data.get("auto"):
                    self._store(dict(flat_focus_height=height))   # the automatic mode uses it next time
                focus_z = bed_z + height
                source = "%s + %.1f mm above the bed" % (bed_source, height) if height else bed_source
            else:
                points = self._here.get("points") or []
                if not points:
                    raise ValueError("no Probe here result: probe the top of the work first")
                p = points[-1]
                age = time.time() - p["time"] if p.get("time") else None
                # fixed: a touch older than an hour is not taken to be this job's work
                if age is None or age > 3600:
                    raise ValueError("the last Probe here is %s: probe the top of the work again"
                                     % ("too old" if age else "from before the bridge"))
                if offset is None:
                    raise ValueError("the %s focus offset is not set" % (module["name"] if module else "module"))
                machine_z = p.get("machine_z", p.get("z"))
                focus_z = machine_z + offset
                source = "Probe here X%.1f Y%.1f trigger Z%.3f + %+.2f" % (p["x"], p["y"], machine_z, offset)
                touched = (p["x"], p["y"])                    # the head's X, Y when the pin touched
            # whatever it came from: a number, above Z0 and within the Z travel
            if not (isinstance(focus_z, (int, float)) and math.isfinite(focus_z) and 0.0 < focus_z <= self._z_top(z_max)):
                raise ValueError("the focus would be Z%s (%s), outside the Z travel (above Z0, up to Z%g): not set"
                                 % (focus_z, source, self._z_top(z_max)))
            try:
                bare, _ = self._flat_bed_focus(config, module)
            except ValueError:
                bare = None                                # no bed height, or an object's own map: nothing to compare with
            if bare is not None and focus_z < bare - FLAT_BELOW_BED_MM:
                raise ValueError("focus Z%.2f is %.1f mm below the bare bed's focus for the %s (Z%.2f): the module "
                                 "would be driven into the bed. Check which laser is fitted and its focus offset"
                                 % (focus_z, bare - focus_z, module["name"], bare))
            ox, oy = self._beam_offset(config, module)
            bounds = (lo[0] - ox, lo[1] - oy, hi[0] - ox, hi[1] - oy)
            describe = "flat: focus Z%.3f (%s), beam offset X%+.1f Y%+.1f, LightBurn X%g..%g Y%g..%g" % (
                focus_z, source, ox, oy, bounds[0], bounds[2], bounds[1], bounds[3])
            if given_at is not None:
                at = self._bed_plane_place(given_at, "anchor (where the focus Z given is right)", (ox, oy), bounds)
                at_words = "where the focus Z given was measured"
            elif touched is not None:
                # the head position that puts the beam where the pin touched (the pin is dx, dy from the beam)
                at, at_words = (touched[0] + module["dx"], touched[1] + module["dy"]), "the Probe here point"
            # "Follow the bed slope": the focus over the whole work area, checked, or None (one focus Z)
            slope = self._flat_plane(config, module, focus_z, at, at_words, (ox, oy), bounds, z_max)
            if slope:
                describe += ", " + slope["text"]
            # obstacles are compared with the module's height at the LOWEST focus, which guards the most
            guarded = self._active_obstacles(config, slope["low"] if slope else focus_z, module["name"])
            if guarded:
                describe += ", %d obstacle%s guarded" % (len(guarded), "" if len(guarded) == 1 else "s")
            context = grbl_bridge.FlatContext(focus_z, ox, oy, bounds=bounds, seg_max=seg, z_max=z_max,
                                              backlash_x=config["bridge_backlash_x"], obstacles=guarded,
                                              laser_until=laser_until, describe=describe,
                                              module=module["name"], hop=config["flat_hop"],
                                              plane=slope["plane"] if slope else None)
            # for the status and the Ready list: what is followed, and the lowest focus (the obstacle guard's)
            context.slope = None if not slope else dict(text=slope["short"], low=round(slope["low"], 3),
                                                        high=round(slope["high"], 3))
            describe = context.describe                      # with its note when the lift on long moves is off
        elif mode == "surface":
            context = self._surface_context(config, module, laser_until, seg, data)
            describe = context.describe
        else:
            raise ValueError("mode must be rotary, flat, surface or off")
        context.mode_name = mode
        if data.get("dry_run"):
            context.dry_run = True
            context.describe += " (DRY RUN: every burn at S0)"
            describe = context.describe
        if laser_until and not self._grbl.job_armed and self._grbl.state().split(":")[0] in ("Run", "Hold"):
            # as in _api_bridge_laser: a stream sent unarmed must not start burning half-way
            raise ValueError("LightBurn's job is still running: arm the laser once it is idle")
        if laser_until:
            # as in _api_bridge_laser: not with Fire held, nor with the hand pointer's timer running, whose
            # M5 would land in the middle of a burn
            self._grbl.set_pointer(None)
            if getattr(self, "_pointer_kind", None):
                self._pointer_light(False)
        self._grbl.set_context(context)
        if laser_until:
            self._armed_with_the_door_shut(context, opens)
        self._auto_home_cleared = False                    # a mode is set: a later work origin may be cleared again
        self._auto_offset = None
        self._log_line("LightBurn bridge: %s%s." % (describe, ", LASER ARMED for %d min"
                                                    % round(arm_minutes) if laser_until else ""))
        return dict(ok=True, mode=mode, describe=describe, laser=bool(laser_until))

    @staticmethod
    def _beam_offset(config, module):
        """(ox, oy): head = LightBurn + o for the beam to land there. bridge_offset is
        LightBurn's origin for a beam on the probe pin; each module's beam sits dx, dy away from
        the pin. The flat bridge and the close-up camera both use it, so a close-up is in the
        coordinates LightBurn burns in."""
        if module is None or module.get("dx") is None or module.get("dy") is None:
            raise ValueError("the %s beam offset (dx, dy) is not measured"
                             % (module["name"] if module else "laser module"))
        return config["bridge_offset_x"] + module["dx"], config["bridge_offset_y"] + module["dy"]

    def _soft_limits(self, with_z=False):
        """((min x, min y), (max x, max y)) from M211, or raise: a flat job must stay inside them
        (the firmware would clamp a move silently and distort the burn). with_z: the top of the Z
        travel as a third item, None when the firmware does not say. This is also where the
        machine's frame is checked (_frame_guard): every routine that uses a stored height reads
        the limits first, so a machine whose travel ends somewhere else than when the heights
        were set is refused here, before anything moves."""
        lo, hi, top = self._limits_read()
        self._frame_guard()
        return (lo, hi, top) if with_z else (lo, hi)

    # -- the machine's frame (frame.py): where the Y and Z travel end ------------------------------

    def _limits_read(self):
        """M211 as ((min x, min y), (max x, max y), max z or None), or raise. The frame it shows is
        noted (_frame_note): recorded when none is yet, compared otherwise. Refuses nothing itself."""
        found = machine_frame.limits(self._bridge.run(["M211"], 15.0))
        if found is None:
            raise ValueError("cannot read the soft endstop limits (M211)")
        self._limits_seen = found
        self._frame_note(found[1][1], found[2])
        return found

    def _frame_recorded(self):
        """(y max, z max) of the travel when the heights were set, or None before the first reading."""
        return machine_frame.clean((self._settings.get(["frame_y_max"]), self._settings.get(["frame_z_max"])))

    def _frame_note(self, y_max, z_max):
        """The machine's frame was just read. None recorded yet: this one is recorded (an install
        from before the record is taken as consistent with its own heights). Recorded and not the
        same: a mode that is set is withdrawn, with the arm, and the page is told, once per change."""
        machine = machine_frame.of(y_max, z_max)
        if machine is None:
            return                                           # a firmware that does not say its Z max: nothing to compare
        self._frame_machine = machine
        recorded = self._frame_recorded()
        if recorded is None:
            self._store(dict(frame_y_max=machine[0], frame_z_max=machine[1]))
            self._log_line("Machine travel recorded: it ends at %s. The bed height and the calibrations are taken as "
                           "set with this travel; OctoBurn refuses to use them if the machine reports another one "
                           "(the touchscreen's Quick Swap Kit setting moves it by %g mm)."
                           % (machine_frame.text(machine), machine_frame.KIT_SHIFT))
            return
        with self._frame_lock:
            if not machine_frame.differs(machine, recorded):
                self._frame_told = None
                return
            if self._frame_told == (machine, recorded):
                return
            self._frame_told = (machine, recorded)
        message = machine_frame.sentence(machine_frame.changed_message(machine, recorded))
        self._log_line(message)
        self._bridge_disarm("the machine's travel changed, so every stored height is in doubt")
        try:
            self._plugin_manager.send_plugin_message(self._identifier, dict(
                type="refused", title="The machine's coordinates have moved", message=message))
        except Exception:                                    # noqa: BLE001 - the refusal itself still stands
            self._logger.exception("could not tell the page that the machine's travel changed")

    def _frame_heard(self, line):
        """A soft-limits line passing by in the printer's replies, whoever asked: every LightBurn
        job's preamble sends M211 S1, and its answer carries the travel's ends. The touchscreen's
        kit setting takes effect at once, with no reconnect, so a mode can be set and LightBurn
        connected when the machine's numbers move; this is where that is caught, at the job's first
        lines and before it comes down to its focus height. Called on the serial reader's thread:
        nothing is done here but a comparison, and a change is handled on a thread of its own (the
        mode is withdrawn, which stops what is being sent). Nothing is recorded from here."""
        found = machine_frame.limits([line])
        machine = None if found is None else machine_frame.of(found[1][1], found[2])
        recorded = self._frame_recorded()
        if machine is None or not machine_frame.differs(machine, recorded):
            return
        if self._frame_told == (machine, recorded):
            return
        threading.Thread(target=self._frame_note, args=machine, name="laserheightprobe-frame", daemon=True).start()

    def _frame_changed(self):
        """The refusal while the machine's frame, as last read, is not the recorded one; else None."""
        machine, recorded = self._frame_machine, self._frame_recorded()
        if machine_frame.differs(machine, recorded):
            return machine_frame.changed_message(machine, recorded)
        return None

    def _frame_guard(self):
        why = self._frame_changed()
        if why:
            raise ValueError(why)

    def _frame_file_guard(self, made, what, redo):
        """Refuse a stored file made in another frame than the machine's (as last read). One that
        does not say is taken as made in the recorded frame, which _frame_guard has compared."""
        if machine_frame.differs(made, self._frame_machine):
            raise ValueError(machine_frame.file_message(what, made, self._frame_machine, redo))

    def _frame_status(self):
        """For the status: what is recorded, what the machine last said, and whether they differ. No
        serial line: the machine's frame is the one last read (at a connect, or by a routine)."""
        machine, recorded = self._frame_machine, self._frame_recorded()
        why = self._frame_changed()
        return dict(recorded=machine_frame.as_list(recorded), machine=machine_frame.as_list(machine),
                    changed=bool(why), message=machine_frame.sentence(why) if why else None)

    def _frame_probe(self):
        """The reading with every detection (_detect: at a connect, the Detect button, a mode being
        set): the travel's ends (M211), and the touchscreen's kit setting (M1005) when it is not
        known on this connection or the travel has changed since the last reading (the setting is
        what moves it). Reports only; moves nothing. A printer that answers neither leaves both
        unknown."""
        before = self._frame_machine
        found = machine_frame.limits(self._bridge.run(["M211"], 15.0))
        if found is not None:
            self._limits_seen = found
            self._frame_note(found[1][1], found[2])
        if self._kit_flag is None or machine_frame.differs(self._frame_machine, before):
            flag = machine_frame.kit_flag(self._bridge.run(["M1005"], 30.0))
            if flag is not None:
                self._kit_flag = flag

    def _api_frame_accept(self, data):
        """Confirm the machine's new travel: the recorded frame becomes the one the machine reports
        now (M211). For after the typed heights (the bed height, the beam offset's Y, the overview
        pose) have been set again in the new numbers; it changes no height itself. What was made
        with the old travel and does not say so (the camera and red-dot calibrations, stored
        meshes, height maps) is marked with the old travel first (_frame_stamp), so each stays
        refused until it is made again. confirm: true is required. Refused while anything runs or
        the laser is armed."""
        if (data or {}).get("confirm") is not True:
            raise ValueError("not changed: confirming the machine's new travel tells OctoBurn that the bed height, the "
                             "beam offset and the overview pose have been set again in the machine's new numbers, "
                             "so it has to be confirmed: press Confirm the machine's new travel and answer OK")
        if self._running():
            raise ValueError("a job is running: confirm the travel when it has finished")
        self._refuse_while_moving()
        if not self._printer.is_operational():
            raise ValueError("the printer is not connected")
        if self._printer.is_printing() or self._printer.is_paused():
            raise ValueError("the printer is busy with a job")
        b = self._grbl
        if b is not None and b.context is not None and b.context.laser_until is not None:
            raise ValueError("the laser is armed: disarm it first")
        if b is not None and b.state() != "Idle":
            raise ValueError("LightBurn is running a job or a jog: confirm the travel when it is idle")
        # read here and now, not taken from the last reading; and read plainly (not through _limits_read), so
        # that the change being confirmed is not announced as news
        found = machine_frame.limits(self._bridge.run(["M211"], 15.0))
        if found is None:
            raise ValueError("cannot read the soft endstop limits (M211)")
        machine = machine_frame.of(found[1][1], found[2])
        if machine is None:
            raise ValueError("the printer does not report the top of its Z travel (M211), so there is no travel to confirm")
        self._frame_machine = machine
        before = self._frame_recorded()
        stamped = self._frame_stamp(before) if machine_frame.differs(machine, before) else []
        self._store(dict(frame_y_max=machine[0], frame_z_max=machine[1]))
        self._frame_told = None
        if machine_frame.differs(machine, before):
            self._log_line("Machine travel confirmed: it ends at %s now (it was %s). No height was changed: the bed "
                           "height, the beam offset and the overview pose are used as they are stored.%s"
                           % (machine_frame.text(machine), machine_frame.text(before),
                              "" if not stamped else " Made with the old travel, and refused until made again: %s."
                              % ", ".join(stamped)))
        else:
            self._log_line("Machine travel confirmed: it ends at %s, as recorded." % machine_frame.text(machine))
        return dict(ok=True, frame=self._frame_status())

    def _frame_stamp(self, before):
        """Before the recorded frame changes: every stored file that does not say which frame it
        was made in (it is taken as made in the recorded one) is marked with the frame recorded
        until now, so that it stays refused on its own until it is made again. No height in any of
        them is changed. Returns what was marked, in words; a file that cannot be written stops the
        confirmation (ValueError)."""
        before = machine_frame.as_list(before)
        if before is None:
            return []
        marked = []
        for name, what in ((os.path.join(CLOSEUP_DIR, CAMERA_MODEL_FILE), "the camera calibration"),
                           (os.path.join(CLOSEUP_DIR, "camera_model_candidate.json"), "the new camera calibration"),
                           (os.path.join(CLOSEUP_DIR, DOT_MODEL_FILE), "the red-dot calibration"),
                           (MAP_FILE, "the height map"), (BED_MAP_FILE, "the bed's height map"),
                           (MAP_PREVIOUS_FILE, "the height map before it")):
            data = self._read_json(name)
            if not isinstance(data, dict) or not data or machine_frame.clean(data.get("frame")) is not None:
                continue
            path = os.path.join(self.get_plugin_data_folder(), name)
            try:
                times = os.stat(path)
            except OSError:
                times = None
            self._save_json(name, dict(data, frame=list(before)), must=True)
            if times is not None:
                try:
                    os.utime(path, (times.st_atime, times.st_mtime))   # "in use since" is the file's time: kept
                except OSError:
                    pass
            marked.append(what)
        self._camera_model = None                            # read again, with its frame
        if self._bed_plane_stamp(before):
            marked.append("the bed slope")
        if self._map and machine_frame.clean(self._map.get("frame")) is None:
            self._map = dict(self._map, frame=list(before))
        try:
            n = self._bed_store().stamp(before)
        except Exception as exception:                       # noqa: BLE001
            raise ValueError("could not mark the stored bed meshes with the travel they were read in (%s): the travel "
                             "was not confirmed" % exception)
        if n:
            marked.append("%d stored bed mesh%s" % (n, "" if n == 1 else "es"))
        return marked

    # -- the quick-swap kit: the touchscreen's setting against what is fitted ----------------------

    def _kit_status(self):
        """dict(flag, fitted, mismatch, why): the touchscreen's kit setting as last read (M1005), the
        owner's answer (quick_swap_fitted), and the warning when they disagree. While the question
        is unanswered, a levelled print mesh that reads like a kit bed is given as a hint."""
        reading = self._bed_reading or {}
        hint = None
        if reading.get("kind") == "real":
            hint = machine_frame.mesh_hint(machine_frame.mesh_mean(reading.get("grid")), self._kit_flag)
        return machine_frame.kit_status(self._kit_flag, self._settings.get(["quick_swap_fitted"]), hint)

    def _kit_guard(self, data, what):
        """Before a calibration that stores absolute heights: refused while the owner's answer and
        the touchscreen's kit setting disagree (switching the setting later would move every height
        it stored by 15 mm), unless the request says kit_mismatch_ok: true."""
        if (data or {}).get("kit_mismatch_ok") is True:
            return
        why = machine_frame.kit_refusal(self._kit_status(), what)
        if why:
            raise ValueError(why)

    def _z_top(self, z_max):
        """The highest head Z an API request may ask for: the printer's Z soft limit as just read
        (z_max). When that reading names no Z: the limit read earlier on this connection, else the
        travel the frame guard recorded (frame_z_max). Refused when none of them is known: the top
        of the settings' Z range (Z_BOX, 400) is above any Snapmaker 2.0's travel (an A350's is
        334), so it is never taken for the machine's."""
        if z_max is not None:
            return z_max
        seen = getattr(self, "_limits_seen", None)
        if seen is not None and seen[2] is not None:
            return seen[2]
        recorded = self._frame_recorded()
        if recorded is not None:
            return recorded[1]
        raise ValueError("the top of the machine's Z travel is not known: the printer's answer to M211 names no Z "
                         "limit, and OctoBurn has none on record (it records the travel the first time the printer "
                         "reports it). A height cannot be checked against the travel, so this is refused")

    def _focus_range(self, config, module, z_max):
        """(lowest, highest, why) a focus Z given through the API may be. Lowest: 1 mm under the
        bed's own focus (the loaded map's base focus, else the bed height plus the module's focus
        offset) when that is known: nothing is burned below the bed. With something fitted on the
        bed (platform_height) the bed is its top, so the floor is that much higher; a map is
        lifted by what was fitted after it was probed, as in _bed_focus. When the bed is not
        known, the module's lowest point (module_gap under the focus) must stay above Z0, the
        bottom of the travel. Highest: the Z soft limit."""
        base = (self._map or {}).get("base") or {}
        platform = self._platform(config)
        if self._mesh_loaded() and base.get("focus") is not None:
            bed = float(base["focus"]) + max(0.0, platform - float((self._map or {}).get("platform") or 0.0))
            low, why = bed - 1.0, "1 mm under the height map's base focus Z%.2f" % bed
        elif config.get("flat_bed_z") is not None and (module or {}).get("focus_offset") is not None:
            bed = config["flat_bed_z"] + module["focus_offset"] + platform
            low, why = bed - 1.0, ("1 mm under the bare bed's focus Z%.2f" % bed if not platform else
                                   "1 mm under the focus Z%.2f on top of the %g mm that is on the bed" % (bed, platform))
        else:
            low, why = float(config["module_gap"]), ("the bed height is not set, so only this is known: the module's "
                                                    "lowest point, %g mm under the focus, must stay above Z0"
                                                    % config["module_gap"])
        return low, self._z_top(z_max), why

    # -- surface mode: the head's Z follows the height map (#87) -----------------------------------

    def _surface_context(self, config, module, laser_until, seg, data):
        """Surface mode's context: the stored height map as a field, a Follower focused with the
        fitted module's offset, the obstacle list, and a check before every move that the map
        still holds. Refused while the setting is off, with no map, with the map loaded into the
        printer's mesh, before a home, with a map made before the last home or with something
        else on the bed. Then the printer's bed levelling is switched off (M420 S0): the bridge
        writes every Z itself, so the firmware must not add its mesh as well. Leaving the mode
        leaves it off, which is what flat mode without a loaded map expects; Load into the printer
        turns it on again for the path where the printer follows the map. data: "lift" (0 to 50
        mm, a dry run only) writes every Z that much higher, for a first rehearsal above the object."""
        from . import surface, surface_bridge, surface_plan
        if not config.get("surface_mode_enabled"):
            raise ValueError("surface mode is switched off. It is new and not yet tried on a machine: turn it on in "
                             "OctoBurn's settings (Probe: heights, Surface mode), then start with a dry run, high "
                             "above the object")
        lift = _number(data, "lift", 0.0, SURFACE_LIFT_MAX, default=0.0, what="the dry run's lift")
        if lift and not data.get("dry_run"):
            raise ValueError("a lift is for a dry run only: a burn is always at focus")
        hm = self._map
        if not hm or not hm.get("samples"):
            raise ValueError("there is no height map to follow: make one on the Surface tab (with the red dot, or "
                             "from the probe results)")
        if self._mesh_loaded():
            raise ValueError("the height map is loaded into the printer's bed mesh, which would lift the head a second "
                             "time: press Restore print mesh (Surface tab) first. Surface mode writes every Z itself")
        if not self._homed:
            raise ValueError("the printer has not been homed since it connected: home it (G28), then make the height "
                             "map again")
        created = hm.get("created")
        homed_at = getattr(self, "_homed_at", None)
        if created is None or (homed_at is not None and created < homed_at):
            raise ValueError("the height map was made before the last home (%s): make it again (Surface tab), so it "
                             "is measured where the head now counts from"
                             % (time.strftime("%H:%M", time.localtime(homed_at)) if homed_at else "time unknown"))
        platform, was = self._platform(config), max(0.0, float(hm.get("platform") or 0.0))
        if abs(platform - was) > 1e-6:
            raise ValueError("the height map was made with %s on the bed, and %s is set now: make the map again" % tuple(
                "the bare laser platform" if not v else "something %g mm tall" % v for v in (was, platform)))
        focus_z, source = self._surface_focus(module, hm)
        lo, hi, z_max = self._soft_limits(with_z=True)
        self._map_frame_guard()
        top = self._z_top(z_max)
        ox, oy = self._beam_offset(config, module)
        try:
            field = surface_bridge.field_from_map(hm, self._surface_map_offset(config, hm, module))
            low, high = field.range()
            profile = self._surface_profile(config)
        except surface.SurfaceError as exception:
            raise ValueError("the height map cannot be followed: %s" % exception)
        if not (math.isfinite(focus_z) and 0.0 < focus_z and focus_z + high <= top):
            raise ValueError("the focus would be Z%.2f to Z%.2f over the map (%s), outside the Z travel (above Z0, up "
                             "to Z%g): not set" % (focus_z, focus_z + high, source, top))
        bounds = (lo[0] - ox, lo[1] - oy, hi[0] - ox, hi[1] - oy)
        setup = surface_plan.Setup(field, focus_z, profile=profile, offset=(ox, oy), bounds=bounds, z_max=top)
        # the obstacle a red-dot map recorded for its own object is the surface being followed
        obstacles = [ob for ob in self._obstacles() if ob.get("map_created") is None or ob.get("map_created") != created]
        self._surface_levelling_off()
        describe = ("Surface mode: following the height map (%s, built %s), focus Z%.3f on its lowest point (%s), "
                    "heights 0 to %.2f mm, module %s, beam offset X%+.1f Y%+.1f, LightBurn X%g..%g Y%g..%g" % (
                        surface_bridge.points_text(hm), time.strftime("%H:%M", time.localtime(created)), focus_z,
                        source, high, profile.name, ox, oy, bounds[0], bounds[2], bounds[1], bounds[3]))
        if obstacles:
            describe += ", %d obstacle%s guarded" % (len(obstacles), "" if len(obstacles) == 1 else "s")
        if lift:
            describe += ", every Z raised %g mm" % lift
        return grbl_bridge.SurfaceContext(setup, ox, oy, bounds=bounds, seg_max=seg, obstacles=obstacles,
                                          stale=lambda: self._surface_stale(created), laser_until=laser_until,
                                          describe=describe, module=module["name"], lift=lift,
                                          dry_run=bool(data.get("dry_run")))

    @staticmethod
    def _surface_focus(module, hm):
        """(focus Z on the map's lowest point, where it came from): that point's Z plus the fitted
        module's focus offset (focus Z - surface Z), so a module fitted after the map was made
        focuses with its own offset. The map's Z is the machine's own (probe or red dot), so the
        platform under it is already in it."""
        offset = module.get("focus_offset")
        if offset is None:
            raise ValueError("the %s focus offset is not set: Calibrate tab, Focus offset" % module["name"])
        base = hm.get("base") or {}
        if base.get("z") is None:
            raise ValueError("the height map does not say the Z of its lowest point: make it again")
        return (float(base["z"]) + float(offset),
                "lowest point Z%.3f + %s offset %.2f" % (float(base["z"]), module["name"], float(offset)))

    def _surface_map_offset(self, config, hm, module):
        """Machine minus LightBurn for the map's points: they are where the beam of the module the
        map was made with stood (the 10W, for a red-dot map). That module's offset if it is known,
        else the fitted one's."""
        made = config_module.find_module(config["laser_modules"], hm.get("module") or module["name"])
        try:
            return self._beam_offset(config, made or module)
        except ValueError:
            return self._beam_offset(config, module)

    @staticmethod
    def _surface_profile(config):
        """The laser module's underside for the clearance check. Until it is measured: a flat plate
        the size of the module's outline at Module gap (module_gap) under the whole of it."""
        from . import surface
        return surface.ModuleProfile.plate(float(config["module_gap"]))

    def _surface_stale(self, created):
        """Why the height map surface mode follows no longer holds, or None. Asked before every
        move LightBurn sends, so it only reads what the plugin already knows."""
        hm = self._map or {}
        if hm.get("created") != created:
            return "the height map was replaced after surface mode was set: set surface mode again (Surface tab)"
        if not self._homed:
            return "the printer reconnected after surface mode was set: home it, make the height map again and set the mode"
        homed_at = getattr(self, "_homed_at", None)
        if homed_at is not None and created is not None and homed_at > created:
            return "the machine was homed after the height map was made: make the map again, then set surface mode"
        if self._mesh_loaded():
            return ("the height map was loaded into the printer's bed mesh, which lifts the head as well: press Restore "
                    "print mesh (Surface tab), then set surface mode again")
        return None

    def _surface_levelling_off(self):
        """The printer's bed levelling off (M420 S0), checked: in surface mode the bridge writes every
        Z from the height map, and a mesh the firmware adds as well would put the head off by it."""
        try:
            before = meshload.read_state(self._bridge)["levelling"]
            self._bridge.run(["M420 S0"], 30.0)
            after = meshload.read_state(self._bridge)["levelling"]
        except meshload.MeshError as exception:
            raise ValueError("%s: surface mode needs bed levelling off and cannot check it" % exception)
        if after:
            raise ValueError("the printer kept bed levelling on (M420 S0 did not take): surface mode is not set")
        if before:
            self._log_line("Bed levelling switched off (M420 S0) for surface mode: the bridge writes every Z from the "
                           "height map itself.")

    def _door_seen(self, state):
        """The enclosure door changed (or was reported). Open while the purifier runs: stop it
        (the smoke leaves by the door; the filter is the cost). Open while the laser is armed: disarm
        now. The firmware also drops the laser to a safe limit and pauses its own jobs, but a
        LightBurn job streams on through the bridge."""
        before = self._door[1] if self._door else None
        self._door = (time.time(), state)
        if state == "open" and before != "open":
            self._door_opened_at = time.time()               # the job queue asks whether it opened mid-band
        if state == "open":
            self._door_opens += 1                      # before the disarm below: see _armed_with_the_door_shut
        if state == "open" and before != "open" and self._air is not None:
            st = self._air.status()
            if st.get("power") or st.get("fan_gear"):
                # an open door lets the smoke out anyway: the filter is the cost, so stop
                threading.Thread(target=self._air.off, args=("the enclosure door opened",),
                                 kwargs=dict(stop_policy=True), name="laserheightprobe-air-door",
                                 daemon=True).start()
        if state in ("open", "closed"):
            self._door_none = None
        if state == "open" and before != "open":
            # whatever the plugin is moving the head for, by itself: stopped (the firmware pauses
            # only its own jobs). The tap test moves nothing and needs a hand on the pin.
            job = self._job
            if self._running() and getattr(job, "mode", None) != "tap":
                self._log_line("The enclosure door opened: stopping %s." % self.JOB_NAMES.get(
                    getattr(job, "mode", None), "the routine in progress"))
                self._stop_job("the enclosure door opened")
            self._stop_moving("the enclosure door opened")
        if state == "open" and self._grbl is not None:
            # the arm goes on every report, not only the change: one that came while the laser was
            # being armed must not leave it armed
            newly = before != "open"
            ctx = self._grbl.context
            armed = ctx is not None and bool(getattr(ctx, "laser_until", None))
            if armed:
                ctx.laser_until = None
            # a LightBurn job in progress ends in an alarm, as on a Disarm: withdrawing the arm alone
            # left the head running the job (and nothing at all if LightBurn had sent its last line).
            # This is the serial reader's thread, so the position is read back on another one.
            ended = (newly or armed) and ctx is not None and self._grbl.disarmed(
                "the enclosure door opened in the middle of the job: it was stopped, beam off. Shut the door, "
                "arm again and start the job from the beginning", wait=False)
            if armed or ended:
                self._log_line("Enclosure door opened: %s." % (
                    "the job in progress was ended in an alarm, beam off" if ended else "laser disarmed"))
                self._plugin_manager.send_plugin_message(self._identifier, dict(
                    type="refused", title="Enclosure door opened",
                    message="The enclosure door opened: %s. Shut it and arm again." % (
                        "the job was stopped and the laser is disarmed" if ended else "the laser is disarmed")))
            if hasattr(self._grbl, "door_opened"):
                # not here: this is the serial thread, and the stop reads the position back over it
                threading.Thread(target=self._door_stop, name="laserheightprobe-door-stop", daemon=True).start()

    def _door_stop(self):
        """The door opened on a burn, whether or not the laser was still armed (the wider rule, for an
        armed laser or a door that has just opened, is in _door_seen: Bridge.disarmed, which has then
        already ended it): drop the queue, quickstop, beam off, and an alarm for LightBurn."""
        bridge = self._grbl
        if bridge is not None and bridge.door_opened(
                "the enclosure door opened mid-burn: stopped, beam off. Shut the door, press Stop in LightBurn "
                "and arm again"):
            self._log_line("Enclosure door opened mid-burn: the burn was stopped.")
            bridge.resync()

    def _armed_with_the_door_shut(self, context, opens):
        """After arming: the door may have opened since _door_check asked (opens: the count before it
        did). Disarm again and refuse."""
        if self._door_opens != opens:
            context.laser_until = None
            raise ValueError("the enclosure door opened while the laser was being armed: shut it and arm again")

    JOB_NAMES = dict(job="the probe job", here="Probe here", calibrate="the reference touch", rotary="the rotary routine",
                     closeup="the close-up", closeup_calib="the calibration photos", markers="the marker search")

    def _door_read(self):
        """Ask the printer for the enclosure door now (M1010) and keep the answer: "open",
        "closed", or "none" when the printer answers with no door at all (no enclosure fitted, so
        nothing is held back for it). Raises when the printer does not answer."""
        state = gcode.enclosure_door(self._bridge.run(["M1010"], 30.0))
        now = time.time()
        if state is None and self._door is not None:
            # this printer has a door (it was reported on this connection) and the answer did not
            # say where it is: a lost line, not "no enclosure". The old reading stays, and ages.
            raise ValueError("the printer did not say whether the enclosure door is open (M1010)")
        if state is None:
            self._door_none = now
            return "none"
        self._door, self._door_none = (now, state), None
        return state

    def _door_known(self):
        """The door from what the plugin already holds (no serial traffic): "open", "closed",
        "none" (no enclosure, asked on this connection), or None: never read since the printer
        connected, or shut when last heard of more than DOOR_FRESH_S ago."""
        if self._door is not None:
            if self._door[1] == "open":
                return "open"
            return "closed" if time.time() - self._door[0] <= DOOR_FRESH_S else None
        return "none" if self._door_none is not None else None

    def _door_now(self):
        """_door_known, with the printer asked (M1010) when that says nothing: for the threads
        that start a move by themselves. None when the printer does not answer either."""
        known = self._door_known()
        if known is not None:
            return known
        try:
            return self._door_read()
        except Exception as exception:                       # noqa: BLE001
            self._logger.info("the enclosure door could not be read (M1010): %s", exception)
            return None

    def _door_check(self):
        """Refuse while the enclosure door is open (M1010). No enclosure, or no word of the door
        in the answer: allowed, as before (the firmware itself caps the beam while the door is open)."""
        try:
            state = self._door_read()
        except ValueError:
            return None
        if state == "open":
            raise ValueError("the enclosure door is open: shut it before the laser is armed")
        return None if state == "none" else state

    def _door_shut(self, what):
        """Before a routine moves the head by itself: the door is asked for now (never taken from
        an old reading) and must not be open. A printer that reports no door has no enclosure and
        is not held back; one that does not answer is, because then nothing is known."""
        try:
            state = self._door_read()
        except Exception as exception:                       # noqa: BLE001
            raise ValueError("the enclosure door could not be read (M1010: %s), and %s moves the head by itself: "
                             "not started" % (exception, what))
        if state == "open":
            raise ValueError("the enclosure door is open, and %s moves the head by itself: shut the door first" % what)
        return state

    # -- routines that move the head inside their own request ----------------------------------

    @contextlib.contextmanager
    def _moving_head(self, what, mode="dot"):
        """Around the moves of a routine that is not a job (the red dot's, the head photo, the bed
        camera's park): one at a time, and it can be told to stop (_stop_moving: the door opening,
        Stop, a disconnect). It then ends before its next move with a ValueError that says why.
        While it runs the status says so (running, with this mode), so the page shows Stop."""
        with self._lock:
            if self._running():
                raise ValueError("a job is running: wait for it to finish or stop it first")
            if self._moving is not None:
                raise ValueError("%s is still moving the head: wait for it, or press Stop" % self._moving["what"])
            mine = self._moving = dict(what=what, mode=mode, stop=threading.Event(), why=None)
        try:
            yield mine
        except Stopped:
            raise ValueError("%s was stopped: %s" % (what, mine["why"]))
        except RuntimeError:
            if mine["stop"].is_set():                        # woken out of a wait for the printer
                raise ValueError("%s was stopped: %s" % (what, mine["why"]))
            raise
        finally:
            self._moving = None

    def _moving_check(self):
        """Before each batch of moves and each photo of such a routine: stop here if told to."""
        mine = self._moving
        if mine is not None and mine["stop"].is_set():
            raise Stopped(mine["why"])

    def _stop_moving(self, why):
        """Tell the routine that is moving the head inside its request (if any) to stop: no further
        move is sent, and a wait for the printer is woken. True if there was one."""
        mine = self._moving
        if mine is None or mine["stop"].is_set():
            return False
        mine["why"] = why
        mine["stop"].set()
        if self._bridge is not None:
            self._bridge.interrupt()
        self._log_line("%s stopped: %s." % (mine["what"][:1].upper() + mine["what"][1:], why))
        return True

    def _laser_on_head(self):
        """Ask the laser where it is (M2002 S1) and refuse unless it can fire safely: its safety
        state must be 0. The 10W reports 0x4 (tilt) lying in the bay, and the firmware's inline
        G1 S path may not check the state, so the plugin does. Arming also needs the door shut
        (_door_check); the pointer does not (the firmware caps the beam while the door is open)."""
        d = self._detect()
        if not d["laser"]:
            raise ValueError("no laser is fitted (M1006 says \"%s\")" % d["toolhead"])
        sec = d["security"]
        if sec is not None and sec.get("state") != 0:
            why = {4: "it is not clipped onto the head (it is tilted: roll %s, pitch %s). Seat it, then press Detect"
                      % (sec.get("roll"), sec.get("pitch")),
                   2: "it is too hot (%s C). Let it cool, then press Detect" % sec.get("temp")}.get(
                       sec["state"], "it reports a fault. Seat it and press Detect")
            raise ValueError("the laser module will not fire: %s (code 0x%x)" % (why, sec["state"]))
        return d

    def _api_bridge_pointer(self, data):
        """The pointer on or off: the 10W's own beam capped at pointer_s_max, or the crosshair
        (2W IR) with the head shifted by its offset, for LightBurn's Fire button and framing."""
        if self._grbl is None or self._grbl.context is None:
            raise ValueError("pick a bridge mode first")
        if not data.get("on"):
            self._grbl.set_pointer(None)
            self._log_line("LightBurn bridge: pointer off.")
            return dict(ok=True, pointer=None)
        if self._grbl.context.laser_armed()[0] or self._grbl.job_armed:
            raise ValueError("the laser is armed: disarm it before using the pointer")
        config = self._checked_loose()
        d = self._laser_on_head()
        if data.get("cross_only") and d["toolhead"] not in config_module.CROSSHAIR:
            raise ValueError("the %s has no crosshair: its pointer is its own beam, switched on in "
                             "OctoPrint (OctoBurn tab, Burn)" % d["toolhead"])
        until = time.monotonic() + 60.0 * config["pointer_minutes"]
        if d["toolhead"] in config_module.CROSSHAIR:
            offset = gcode.crosshair_offset(self._bridge.run(["M2002 T8"], 30.0))
            if offset is None:
                raise ValueError("the %s did not report its crosshair offset (M2002 T8)" % d["toolhead"])
            pointer = dict(kind="cross", dx=offset[0], dy=offset[1], until=until)
            text = "crosshair on, head shifted by X%+.2f Y%+.2f" % (-offset[0], -offset[1])
        else:
            pointer = dict(kind="spot", s_max=config["pointer_s_max"], until=until)
            text = "beam pointer, capped at S%d of 255" % config["pointer_s_max"]
        self._grbl.set_pointer(pointer)
        self._log_line("LightBurn bridge: pointer on (%s) for %d min." % (text, config["pointer_minutes"]))
        return dict(ok=True, pointer=dict(pointer, until=None))

    def _macro_pointer(self, on):
        """LightBurn's crosshair macro (M2002 T3 P1 / P0 through the bridge): the crosshair pointer
        on or off. Crosshair heads only: the 10W's pointer is its beam and stays an OctoPrint switch."""
        if not on and (self._grbl is None or self._grbl.context is None):
            return
        self._api_bridge_pointer(dict(on=on, cross_only=True))

    # -- the 10W head camera --------------------------------------------------

    HEADCAM_FILE = "headcam.jpg"

    def _headcam_path(self):
        return os.path.join(self.get_plugin_data_folder(), self.HEADCAM_FILE)

    def _macro_camera(self, variant=0):
        """LightBurn's camera macros through the bridge: M240 takes the overview photo, M240 P1
        does the last close-up again (in the background: the macro returns at once)."""
        if variant == 1:
            # only a fresh request, never one from before a restart or a new overview: its height
            # was stated for the bed as it was then
            req = self._closeup_request
            if not req:
                raise ValueError("no close-up to repeat: draw a box on the Close-up camera section in OctoPrint")
            minutes = self._checked_loose()["closeup_repeat_minutes"]
            if time.time() - req.get("time", 0) > 60 * minutes:
                raise ValueError("the last close-up request is older than %d min: draw the box again in OctoPrint"
                                 % minutes)
            self._api_closeup(dict((k, req[k]) for k in ("box", "height", "standoff")))
            return
        self._api_head_photo({})
        # the close-up image's base is the overview: rebuild it on the new one (in the
        # background; the macro returns at once)
        if self._closeup_tiles or os.path.exists(os.path.join(self.get_plugin_data_folder(), CLOSEUP_DIR, "last",
                                                              "tiles.json")):
            threading.Thread(target=self._recompose_quietly, name="laserheightprobe-recompose", daemon=True).start()

    def _api_head_photo(self, data):
        """The 10W's camera photo: up to headcam_z first (above anything on the bed or the
        rotary), then over to the photo spot, then the touchscreen takes it (headcam.py). The
        JPEG is kept for LightBurn's network camera (GET /plugin/laserheightprobe/headcam.jpg).
        Never G53/G54: the plugin's coordinates are the ones the touchscreen moves in, and G54
        holds an old Luban work origin. With closeup_base = "usb" the overview is the fixed bed
        camera's photo instead (_bedcam_overview)."""
        if self._checked_loose()["closeup_base"] == "usb":
            return self._bedcam_overview()
        if self._running():
            raise ValueError("a probe job is running")
        if self._printer.is_printing() or self._printer.is_paused():
            raise ValueError("the printer is busy with a job")
        if self._grbl is not None and self._grbl.state() != "Idle":
            raise ValueError("LightBurn is running a job or a jog: take the photo when it is idle")
        self._require_homed()
        self._soft_limits()                               # the photo spot is a stored machine Y and Z: the travel must be as recorded
        raw = self._config()
        url = str(raw.get("headcam_url") or "").strip().rstrip("/")
        if not url:
            raise ValueError("set the touchscreen's address in the settings first (headcam_url, "
                             "for example http://192.168.1.60:8080)")
        config = self._checked_loose()
        head = gcode.toolhead(self._bridge.run(["M1006"], 30.0))
        if not config_module.has_camera(head):
            raise ValueError("the %s has no camera: the head camera is on the 10W laser"
                             % (head or "fitted head"))
        x, y, z = config["headcam_x"], config["headcam_y"], config["headcam_z"]
        a = config["closeup_approach_mm"]                 # from -X, -Y: the X axis has backlash
        self._door_shut("the head photo")
        if self._grbl is not None:
            self._grbl.lock_out("taking the head photo")  # released with the position read again
        try:
            with self._moving_head("the head photo", mode="photo"):
                lines = self._bridge.run(["G90", "G0 Z%.1f F1500" % z, "G0 X%.1f Y%.1f F4000" % (x - a, y - a),
                                          "G0 X%.1f Y%.1f F4000" % (x, y)], 120.0)
                where = gcode.position(lines)
                if where is None or max(abs(where[0] - x), abs(where[1] - y), abs(where[2] - z)) > 0.5:
                    raise ValueError("the head did not reach the photo spot X%.1f Y%.1f Z%.1f (M114: %s)"
                                     % (x, y, z, where))
                self._moving_check()
                jpeg = self._screen_capture(url, x, y, z, config["headcam_quality"])
                after = gcode.position(self._bridge.run([], 15.0))
                if after is not None and max(abs(after[0] - x), abs(after[1] - y)) > 0.5:
                    self._log_line("Head photo: the touchscreen moved the head to X%.1f Y%.1f." % after[:2])
        finally:
            if self._grbl is not None:
                self._grbl.lock_release()
        self._headcam_jpeg = jpeg
        self._headcam = dict(bytes=len(jpeg), time=time.time())
        self._headcam_save(jpeg)
        self._headcam_pose = dict(x=where[0], y=where[1], z=where[2], quality=config["headcam_quality"],
                                  time=self._headcam["time"], mesh=self._mesh_loaded())
        self._closeup_request = None              # the bed may have changed: M240 P1 must not repeat
        self._save_json(HEADCAM_POSE_FILE, self._headcam_pose)
        self._log_line("Head photo taken at X%.1f Y%.1f Z%.1f (%d kB)." % (x, y, z, len(jpeg) // 1024))
        return dict(ok=True, bytes=len(jpeg), time=self._headcam["time"])

    def _headcam_save(self, jpeg):
        """Keep a disk copy for after a restart. LightBurn is served from memory, because on
        Windows a file that is still being read cannot be replaced (WinError 5); a copy that
        cannot be written only costs the photo after a restart, so it never fails the photo."""
        path = self._headcam_path()
        try:
            with open(path + ".part", "wb") as handle:
                handle.write(jpeg)
            os.replace(path + ".part", path)
        except OSError as exception:
            self._logger.warning("laserheightprobe: head photo not saved to %s: %s", path, exception)
            try:
                os.remove(path + ".part")
            except OSError:
                pass

    def _headcam_bytes(self):
        jpeg = getattr(self, "_headcam_jpeg", None)
        if jpeg is None:
            try:
                with open(self._headcam_path(), "rb") as handle:
                    jpeg = handle.read()
            except (OSError, TypeError, AttributeError):
                return None
            self._headcam_jpeg = jpeg
        return jpeg

    def _headcam_status(self):
        cached = getattr(self, "_headcam", None)
        if cached:
            return cached
        try:
            st = os.stat(self._headcam_path())
        except (OSError, TypeError, AttributeError):
            return None
        return dict(bytes=st.st_size, time=st.st_mtime)

    # -- the fixed USB bed camera (closeup_base = "usb") ------------------------

    def _bedcam_model(self):
        if self._bedcam_cache is None:
            data = self._read_json(os.path.join(CLOSEUP_DIR, BEDCAM_MODEL_FILE))
            name = os.path.join(CLOSEUP_DIR, BEDCAM_MODEL_FILE)
            if data:
                try:
                    self._bedcam_cache = bedcam.BedcamModel.from_dict(data)
                    self._damaged.pop(name, None)
                except Exception as exception:               # noqa: BLE001
                    self._damage(name, "the bed camera's calibration cannot be read (%s): calibrate it again"
                                 % exception)
        return self._bedcam_cache

    def _bedcam_candidate(self):
        data = self._read_json(os.path.join(CLOSEUP_DIR, BEDCAM_CANDIDATE_FILE))
        return bedcam.BedcamModel.from_dict(data) if data else None

    def _bedcam_pose(self):
        if self._bedcam_pose_cache is None:
            self._bedcam_pose_cache = self._read_json(os.path.join(CLOSEUP_DIR, BEDCAM_POSE_FILE))
        return self._bedcam_pose_cache

    def _bedcam_bytes(self):
        if self._bedcam_jpeg is None:
            try:
                with open(os.path.join(self.get_plugin_data_folder(), CLOSEUP_DIR, BEDCAM_PHOTO_FILE), "rb") as handle:
                    self._bedcam_jpeg = handle.read()
            except (OSError, TypeError, AttributeError):
                return None
        return self._bedcam_jpeg

    def _bedcam_fetch(self, config, sleep=None):
        """One snapshot from the bed camera (go2rtc's frame.jpeg), a moment after the move: the
        camera's stream lags the machine."""
        (sleep or time.sleep)(self._bedcam_settle_s)
        url = config["bedcam_url"]
        status, body = self._bedcam_get(url, 15.0)
        if status != 200 or not body.startswith(headcam.JPEG):
            raise headcam.HeadcamError("the bed camera at %s gave no photo (HTTP %s)" % (url, status))
        return body

    def _bedcam_refusals(self, config, need_model=True):
        """What must hold before the head parks for the bed camera, checked before anything
        moves. Returns the calibration (None if there is none and need_model is False)."""
        if not config["bedcam_url"]:
            raise ValueError("set the bed camera's address in the settings first (bedcam_url, for example "
                             "http://octopi.local:1984/api/frame.jpeg?src=bed_cam)")
        x, y = config["bedcam_park_x"], config["bedcam_park_y"]
        online, _ = gcode.rotary_online(self._bridge.run(["M114"], 30.0))
        if online:
            raise ValueError("the rotary is fitted: the bed camera's park pose (X%.0f Y%.0f) is over it" % (x, y))
        model = self._bedcam_model()
        if model is None and need_model:
            raise ValueError("calibrate the bed camera first (bedcam_calibrate: there is no closeup/%s yet)"
                             % BEDCAM_MODEL_FILE)
        if model is not None and abs(model.bed_y - y) > BEDCAM_Y_TOLERANCE:
            raise ValueError("the bed camera was calibrated with the bed at Y%.1f, but bedcam_park_y is %.1f: "
                             "set it back or calibrate again" % (model.bed_y, y))
        lo, hi = self._soft_limits()
        if not (lo[0] <= x <= hi[0] and lo[1] <= y <= hi[1]):
            raise ValueError("the bed camera's park pose X%.1f Y%.1f is outside the soft limits (X%.0f to %.0f, "
                             "Y%.0f to %.0f)" % (x, y, lo[0], hi[0], lo[1], hi[1]))
        shift = self._work_offset()
        z_tolerance = MESH_Z_TOLERANCE if self._mesh_loaded() else 0.02
        if max(abs(shift[0]), abs(shift[1])) > 0.02 or abs(shift[2]) > z_tolerance:
            raise ValueError(_work_origin(shift))
        return model

    def _require_homed(self):
        """Every routine that moves the head to a set place needs a home since the printer
        connected: after a power cycle the firmware takes wherever the head stopped as home."""
        if not self._homed:
            raise ValueError("the head's position is not known since the printer connected: home it first (G28)")

    def _bedcam_guard(self, config, need_model=True):
        """Everything a bed camera photo on its own needs (the overview, a calibration), in order."""
        if self._running():
            raise ValueError("a job is running")
        if not self._printer.is_operational():
            raise ValueError("the printer is not connected")
        if self._printer.is_printing() or self._printer.is_paused():
            raise ValueError("the printer is busy with a job")
        if self._grbl is not None and self._grbl.state() != "Idle":
            raise ValueError("LightBurn is running a job or a jog: take the photo when it is idle")
        self._require_homed()
        return self._bedcam_refusals(config, need_model)

    def _bedcam_park_photo(self, config):
        """Park for the bed camera and take its photo: beam off and LightBurn locked out, up to
        the travel height before any XY move, the park Y reached from -Y (backlash), the position
        checked (M114) before and after the photo, then back over where the head was, staying at
        the travel height. Returns (jpeg, (x, y, z) where it was taken)."""
        x, y, z = config["bedcam_park_x"], config["bedcam_park_y"], config["bedcam_park_z"]
        a = config["closeup_approach_mm"]
        lo, _ = self._soft_limits()
        start = gcode.position(self._bridge.run([], 15.0))
        if start is None:
            raise ValueError("cannot read the head position (M114)")
        travel = max(z, start[2], closeup_plan.TRAVEL_FLOOR)
        self._door_shut("the bed camera's photo")
        if self._grbl is not None:
            self._grbl.lock_out("parking for the bed camera photo")
        try:
            with self._moving_head("the bed camera's photo", mode="photo"):
                moves = ["M5", "G90", "G0 Z%.1f F1500" % travel]
                if a > 0 and y - a >= lo[1]:
                    moves.append("G0 X%.1f Y%.1f F4000" % (x, y - a))
                moves.append("G0 X%.1f Y%.1f F4000" % (x, y))
                if z < travel:
                    moves.append("G0 Z%.1f F1500" % z)
                where = gcode.position(self._bridge.run(moves, 120.0))
                if where is None or max(abs(where[0] - x), abs(where[1] - y)) > BEDCAM_Y_TOLERANCE or abs(where[2] - z) > 0.5:
                    raise ValueError("the head did not reach the bed camera's park pose X%.1f Y%.1f Z%.1f (M114: %s)"
                                     % (x, y, z, where))
                self._moving_check()
                jpeg = self._bedcam_fetch(config)
                after = gcode.position(self._bridge.run([], 15.0))
                if after is None or abs(after[1] - where[1]) > BEDCAM_Y_TOLERANCE:
                    raise ValueError("the bed moved during the bed camera photo (M114: %s)" % (after,))
                self._moving_check()                         # stopped: the head stays where it is
                self._bridge.run(["G0 X%.1f Y%.1f F4000" % (start[0], start[1])], 120.0)
        finally:
            if self._grbl is not None:
                self._grbl.lock_release()
                try:
                    self._grbl.resync()
                except Exception:                            # noqa: BLE001
                    self._logger.warning("could not read the head position after the bed camera photo")
        return jpeg, tuple(where)

    def _keep_bedcam(self, jpeg, pose, model):
        """A new bed camera overview: the close-up base while closeup_base is "usb"."""
        self._bedcam_jpeg = jpeg
        self._write_bytes(os.path.join(CLOSEUP_DIR, BEDCAM_PHOTO_FILE), jpeg)
        self._bedcam_pose_cache = dict(x=pose[0], y=pose[1], z=pose[2], time=time.time(), source="usb",
                                       bed_y=model.bed_y if model else None,
                                       calibration=model.created if model else None)
        self._save_json(os.path.join(CLOSEUP_DIR, BEDCAM_POSE_FILE), self._bedcam_pose_cache)

    def _bedcam_overview(self):
        """The overview from the fixed bed camera (head_photo, LightBurn's M240 with
        closeup_base = "usb"): park, photograph, back."""
        config = self._checked_loose()
        model = self._bedcam_guard(config)
        jpeg, where = self._bedcam_park_photo(config)
        self._keep_bedcam(jpeg, where, model)
        self._closeup_request = None              # the bed may have changed: M240 P1 must not repeat
        self._log_line("Bed camera photo taken with the head parked at X%.1f Y%.1f Z%.1f (%d kB)."
                       % (where[0], where[1], where[2], len(jpeg) // 1024))
        return dict(ok=True, bytes=len(jpeg), time=self._bedcam_pose_cache["time"], source="usb")

    @staticmethod
    def _points(pairs, what, limit, unit="mm"):
        """[(x, y), ...] from an API request: pairs of finite numbers within +/- limit."""
        if isinstance(pairs, (str, bytes, dict)) or not hasattr(pairs, "__iter__"):
            raise ValueError("%s must be a list of [x, y] pairs" % what)
        return [tuple(checks.numbers(pair, what, -limit, limit, count=2, unit=unit)) for pair in pairs]

    @staticmethod
    def _bedcam_summary(model):
        if model is None:
            return None
        return dict(source=model.source, created=model.created, bed_y=model.bed_y, residuals=model.residuals,
                    size=[model.width, model.height], lens=model.K is not None, name=model.name)

    def _api_bedcam_calibrate(self, data):
        """The bed camera's calibration (bedcam.py). Every result is a candidate
        (closeup/bedcam_candidate.json) until accepted.
        - lightburn: one of LightBurn's Cameras[] entries, or prefs: the text (or JSON) of LightBurn's
          prefs.ini with camera: its name ("Bed cam - fixed" by default). Moves nothing. Unverified:
          check it with crosses.
        - crosses: true. Parks, photographs the burned crosses and finds them near where the
          calibration (else the candidate, else px: a rough photo pixel for each) puts them;
          reports predicted against found, then fits the homography to them (keeping that
          calibration's lens unless lens is false). crosses_lb: other crosses ([[x, y], ...] mm).
        - accept: true. The candidate becomes the calibration."""
        data = data or {}
        config = self._checked_loose()
        if data.get("accept"):
            cand = self._read_json(os.path.join(CLOSEUP_DIR, BEDCAM_CANDIDATE_FILE))
            if not cand:
                raise ValueError("no bed camera calibration to accept: run bedcam_calibrate first")
            model = bedcam.BedcamModel.from_dict(cand)
            if abs(model.bed_y - config["bedcam_park_y"]) > BEDCAM_Y_TOLERANCE:
                raise ValueError("the candidate was made with the bed at Y%.1f, but bedcam_park_y is %.1f"
                                 % (model.bed_y, config["bedcam_park_y"]))
            self._save_json(os.path.join(CLOSEUP_DIR, BEDCAM_MODEL_FILE), cand)
            self._bedcam_cache = None
            self._closeup_base = None
            self._log_line("Bed camera calibration accepted (%s)." % model.source)
            return dict(ok=True, calibration=self._bedcam_summary(self._bedcam_model()))
        if data.get("lightburn") or data.get("prefs"):
            camera = data.get("lightburn")
            if not camera:
                prefs = data["prefs"]
                if isinstance(prefs, str):
                    try:
                        prefs = json.loads(prefs)
                    except ValueError as exception:
                        raise ValueError("prefs is not LightBurn's prefs.ini (JSON): %s" % exception)
                camera = bedcam.find_lightburn_camera(prefs, data.get("camera") or "Bed cam - fixed")
            bed_y = config_module.number("bedcam_park_y", data.get("bed_y", config["bedcam_park_y"]))
            model = bedcam.from_lightburn(camera, bed_y)
            self._save_json(os.path.join(CLOSEUP_DIR, BEDCAM_CANDIDATE_FILE), model.to_dict())
            self._log_line("Bed camera: LightBurn's calibration read as a candidate (%s)." % model.name)
            return dict(ok=True, candidate=self._bedcam_summary(model))
        if not data.get("crosses"):
            raise ValueError("bedcam_calibrate needs lightburn, prefs, crosses or accept")
        from . import cvio
        crosses = self._points(data.get("crosses_lb") or bedcam.CROSSES_LB, "crosses_lb", XY_BOX)
        guess = self._bedcam_model() or self._bedcam_candidate()
        px = data.get("px")
        if px is not None and len(px) != len(crosses):
            raise ValueError("px needs one rough photo pixel for each of the %d crosses" % len(crosses))
        if guess is None and px is None:
            raise ValueError("nothing to find the crosses with: read LightBurn's calibration first "
                             "(lightburn or prefs), or give px")
        if guess is not None and abs(guess.bed_y - config["bedcam_park_y"]) > BEDCAM_Y_TOLERANCE:
            raise ValueError("the calibration to start from was made with the bed at Y%.1f, but bedcam_park_y "
                             "is %.1f" % (guess.bed_y, config["bedcam_park_y"]))
        search = _number(data, "search_mm", 1.0, 100.0, default=15.0)
        self._bedcam_guard(config, need_model=False)
        jpeg, where = self._bedcam_park_photo(config)
        self._write_bytes(os.path.join(CLOSEUP_DIR, BEDCAM_CALIB_PHOTO_FILE), jpeg)
        img = cvio.decode(jpeg)
        height, width = img.shape[:2]
        if guess is not None and (width, height) != (guess.width, guess.height):
            raise ValueError("the bed camera photo is %d x %d, but the calibration is for %d x %d"
                             % (width, height, guess.width, guess.height))
        if px is None:
            u, v, ok = guess.lb_to_px([c[0] for c in crosses], [c[1] for c in crosses])
            rough = [(float(a), float(b)) if k else None for a, b, k in zip(u, v, ok)]
        else:
            rough = [self._points([p], "px", 1e5, unit="px")[0] if p else None for p in px]
        found = []
        for uv in rough:
            hit = cvio.find_cross(img, uv, bedcam.PX_PER_MM, search) if uv is not None else None
            found.append(hit if hit is not None and 0 <= hit[0] < width and 0 <= hit[1] < height else None)
        out = dict(pose=list(where), rough_px=[None if r is None else [round(r[0], 1), round(r[1], 1)] for r in rough],
                   scores=[None if f is None else round(f[2], 2) for f in found])
        if guess is not None:
            out["before"] = bedcam.check(guess, crosses, found)
        lens = None
        if guess is not None and guess.K is not None and data.get("lens", True) is not False:
            lens = (guess.K, guess.dist)
        model, report = bedcam.fit(crosses, found, width, height, where[1], lens)
        self._save_json(os.path.join(CLOSEUP_DIR, BEDCAM_CANDIDATE_FILE), model.to_dict())
        out.update(after=report, candidate=self._bedcam_summary(model))
        self._log_line("Bed camera: %d crosses found; the fitted candidate is within %.2f mm of them (RMS %.2f, "
                       "%d spare equations)%s." % (report["n"], report["max_mm"], report["rms_mm"], report["spare"],
                                                   "" if guess is None else "; the calibration it started from was "
                                                   "%.2f mm out" % (out["before"]["max_mm"] or 0.0)))
        return out

    @octoprint.plugin.BlueprintPlugin.route("/headcam.jpg", methods=["GET"])
    def headcam_image(self):
        """The last head photo, for LightBurn's network camera. It never moves the head: LightBurn
        polls this many times a second. Open without a login (LightBurn cannot send one), like the
        bed camera's stream: it only serves the last photo; taking one needs the PROBE permission
        (the head_photo command or LightBurn's M240 macro through the bridge)."""
        jpeg = self._headcam_bytes()
        if jpeg is None:
            return flask.abort(404)
        return flask.Response(jpeg, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})

    @octoprint.plugin.BlueprintPlugin.route("/closeup.jpg", methods=["GET"])
    def closeup_image(self):
        """/plugin/laserheightprobe/closeup.jpg: the last close-up image (whole bed, LightBurn
        coordinates). Open like headcam.jpg."""
        jpeg = self._closeup_bytes()
        if jpeg is None:
            return flask.abort(404)
        return flask.Response(jpeg, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})

    @octoprint.plugin.BlueprintPlugin.route("/closeup_preview.jpg", methods=["GET"])
    def closeup_preview(self):
        """A light copy of the close-up image (1200 px wide) for the OctoPrint tab. Before the first
        overview there is none: an empty answer (204), not an error in the browser's console (the tab
        does not ask until the status says closeup_image). Needs the VIEW permission: the tab is
        its only reader (LightBurn reads closeup.jpg and closeup.mjpg)."""
        if not self._allowed("VIEW"):
            return flask.abort(403)
        jpeg = self._closeup_preview
        if jpeg is None:
            full = self._closeup_bytes()                    # after a restart: from the saved image
            if full is None:
                return flask.make_response("", 204)
            try:
                from . import cvio
                jpeg = self._closeup_preview = cvio.encode(cvio.shrink_to(cvio.decode(full), PREVIEW_WIDTH), 85)
            except Exception:                                # noqa: BLE001 (no numpy/OpenCV)
                jpeg = full
        return flask.Response(jpeg, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})

    def route_hook(self, server_routes, *args, **kwargs):
        """/plugin/laserheightprobe/headcam.mjpg and closeup.mjpg: the head photo and the close-up
        image as MJPEG streams, the URLs to give LightBurn (headcam_stream.py). Open like
        headcam.jpg: they only show the last image."""
        from .headcam_stream import HeadcamStream
        try:
            interval = float(self._settings.get(["closeup_stream_s"]))
        except Exception:                                    # noqa: BLE001
            interval = DEFAULTS["closeup_stream_s"]
        # one count for both: LightBurn holds one of each open
        streams = dict(open=0, most=HEADCAM_STREAMS_MAX)
        return [(r"/headcam.mjpg", HeadcamStream, dict(frames=self._headcam_bytes, streams=streams)),
                (r"/closeup.mjpg", HeadcamStream, dict(frames=self._closeup_bytes, interval=interval, streams=streams))]

    # -- close-up camera ------------------------------------------------------

    def _save_json(self, name, data, must=False, sync=True):
        """Every JSON state file the plugin writes goes through here: a file in the data folder
        (folders made as needed), written whole or not at all (statefile.write_json: a temporary
        file, flushed to the disk, renamed over the old one). True when it was written.

        A file that could not be written is never passed over in silence: it is logged, said in
        the activity log, and named in the status' "damaged" list (the tab shows it) until a
        later write of it succeeds. With must it is also a ValueError, for the callers whose next
        step is only safe once the file is on disk."""
        path = os.path.join(self.get_plugin_data_folder(), name)
        try:
            statefile.write_json(path, data, sync=sync)
        except Exception as exception:                       # noqa: BLE001
            self._logger.exception("could not write %s", path)
            why = ("it could not be saved (%s): what is on disk is older than what is in use, and a restart of "
                   "OctoPrint would bring that back" % exception)
            if self._damaged.get(name) != why:
                self._damaged[name] = why
                self._log_line("Could not save %s: %s." % (name, exception))
            if must:
                raise ValueError("could not write %s (%s)" % (os.path.basename(path), exception))
            return False
        if str(self._damaged.get(name, "")).startswith("it could not be saved"):
            del self._damaged[name]
        return True

    def _write_bytes(self, name, data):
        """A file in the data folder, best effort: a reader holding it open on Windows makes the
        replace fail (WinError 5), and the image is served from memory anyway."""
        path = os.path.join(self.get_plugin_data_folder(), name)
        try:
            folder = os.path.dirname(path)
            if not os.path.isdir(folder):
                os.makedirs(folder)
            with open(path + ".part", "wb") as handle:
                handle.write(data)
            os.replace(path + ".part", path)
        except OSError as exception:
            self._logger.warning("could not write %s: %s", path, exception)
            try:
                os.remove(path + ".part")
            except OSError:
                pass

    def _closeup_model(self):
        """The close-up camera's calibration in use, or None: there is none, or its file is
        damaged (wrong-shaped, half-written, numbers that are not numbers). A damaged one is
        reported (the status' "damaged") and never used; it does not stop the status answering."""
        if self._camera_model is None:
            name = os.path.join(CLOSEUP_DIR, CAMERA_MODEL_FILE)
            data = self._read_json(name)
            if data:
                try:
                    model = camera_model.CameraModel.from_dict(data)
                    wrong = model.not_numbers()
                    if wrong:
                        raise ValueError(wrong)
                    self._camera_model = model
                    self._damaged.pop(name, None)
                except Exception as exception:               # noqa: BLE001
                    self._damage(name, "the close-up camera's calibration cannot be read (%s): bring back the one "
                                       "before (Calibrate tab) or calibrate again" % exception)
        return self._camera_model

    def _damage(self, what, why):
        """Note something stored that cannot be used, for the status and (once) the log."""
        if self._damaged.get(what) != why:
            self._damaged[what] = why
            self._logger.error("damaged: %s: %s", what, why)

    def _part(self, name, make, default=None):
        """One part of the status. A part that cannot be made (a stored file that is damaged, or
        from another version) is left out and named in the status' "damaged"; the rest still
        answers, so the armed state and the door are never lost to one bad file."""
        key = "status: " + name
        try:
            value = make()
        except Exception as exception:                       # noqa: BLE001
            why = "this part of the status could not be made (%s: %s)" % (type(exception).__name__, exception)
            if self._damaged.get(key) != why:
                self._damaged[key] = why
                self._logger.exception("the status' %s could not be made", name)
            return default
        self._damaged.pop(key, None)
        return value

    def _closeup_model_since(self):
        """When the calibration in use was put in use: its file's time (None if that cannot be read)."""
        try:
            return os.path.getmtime(os.path.join(self.get_plugin_data_folder(), CLOSEUP_DIR, CAMERA_MODEL_FILE))
        except OSError:
            return None

    def _overview_pose(self):
        if self._headcam_pose is None:
            self._headcam_pose = self._read_json(HEADCAM_POSE_FILE)
        return self._headcam_pose

    def _base_pose(self):
        """Where the close-up base's photo was taken: the 10W's overview, or the bed camera's."""
        if str(self._config().get("closeup_base") or "").strip().lower() == "usb":
            return self._bedcam_pose()
        return self._overview_pose()

    def _closeup_bytes(self):
        if self._closeup_jpeg is None:
            path = os.path.join(self.get_plugin_data_folder(), CLOSEUP_DIR, CLOSEUP_FILE)
            try:
                with open(path, "rb") as handle:
                    self._closeup_jpeg = handle.read()
            except OSError:
                return None
        return self._closeup_jpeg

    def _closeup_exists(self):
        """Whether there is a close-up image to show: the tab asks before it requests the preview."""
        if self._closeup_preview is not None or self._closeup_jpeg is not None:
            return True
        # polled every few seconds: look on disk once, then rely on the copies kept in memory
        if getattr(self, "_closeup_on_disk", None) is None:
            self._closeup_on_disk = os.path.exists(os.path.join(self.get_plugin_data_folder(), CLOSEUP_DIR, CLOSEUP_FILE))
        return self._closeup_on_disk

    def _closeup_status(self):
        if self._closeup_last is None and not self._closeup_disk_read:
            self._closeup_disk_read = True                  # once: the last close-up from disk
            try:
                self._closeup_load_last()
            except Exception as exception:                   # noqa: BLE001
                self._logger.info("last close-up not read: %s", exception)
        libs = closeup_versions()
        model = self._closeup_model()
        try:
            dpm = float(self._settings.get(["closeup_dpm"]))
        except Exception:                                    # noqa: BLE001
            dpm = DEFAULTS["closeup_dpm"]
        return dict(
            available=bool(libs.get("numpy") and libs.get("cv2")), versions=libs, dpm=dpm,
            model=None if model is None else dict(created=model.created, z_range=list(model.z_range or []),
                                                  residuals=model.residuals, t=list(model.t),
                                                  since=self._closeup_model_since()),
            last=self._closeup_last, request=self._closeup_request, calib=self._calib_status(),
            standoff=self._standoff_status(model),
            markers=self._markers_status(),
            base=str(self._config().get("closeup_base") or "headcam"),
            bedcam=self._bedcam_summary(self._bedcam_model()))

    def _standoff_status(self, model):
        """The Stand-off setting against the calibration in use, for flat work
        (closeup_plan.standoff_check): what the tab shows beside the field, and what it offers
        to change the setting to. None with no calibration, or a setting that is not a number."""
        if model is None:
            return None
        try:
            value = float(self._settings.get(["closeup_standoff"]))
            bed = self._settings.get(["flat_bed_z"])
            platform = max(0.0, float(self._settings.get(["platform_height"]) or 0.0))
            d_bed = self._d_bed(float(bed) + platform, platform, model) if bed is not None else 0.0
        except (TypeError, ValueError):
            return None
        return closeup_plan.standoff_check(value, model.z_range, d_bed, config_module.RANGES["closeup_standoff"])

    def _api_closeup_standoff(self, data):
        """Save the Stand-off setting from the tab (value, mm): the button the tab offers when the
        setting is outside what the calibration in use covers. Nothing moves."""
        value = config_module.number("closeup_standoff", (data or {}).get("value"))
        self._store(dict(closeup_standoff=value))
        self._log_line("Close-up Stand-off set to %g mm." % value)
        return dict(ok=True, value=value, standoff=self._standoff_status(self._closeup_model()))

    def _refuse_while_moving(self):
        if self._moving is not None:
            raise ValueError("%s is still moving the head: wait for it, or press Stop" % self._moving["what"])

    def _closeup_setup(self, need_model=True, own_lock=False, allow_rotary=False):
        """Everything a close-up needs, checked in order. Moves nothing: a job calls
        _closeup_settle once its own checks (the plan's) have passed too."""
        if self._running():
            raise ValueError("a job is running")
        self._refuse_while_moving()
        if not self._printer.is_operational():
            raise ValueError("the printer is not connected")
        if self._printer.is_printing() or self._printer.is_paused():
            raise ValueError("the printer is busy with a job")
        if self._grbl is not None and self._grbl.state() != "Idle" and not own_lock:
            raise ValueError("LightBurn is running a job or a jog: wait until it is idle")
        self._require_homed()
        config = self._checked_loose()
        if not config["headcam_url"]:
            raise ValueError("set the touchscreen's address in the settings first (headcam_url, "
                             "for example http://192.168.1.60:8080)")
        head = gcode.toolhead(self._bridge.run(["M1006"], 30.0))
        if not config_module.has_camera(head):
            raise ValueError("the %s has no camera: the close-up camera is the 10W laser's"
                             % (head or "fitted head"))
        online, _ = gcode.rotary_online(self._bridge.run(["M114"], 30.0))
        if online and not allow_rotary:
            raise ValueError("the rotary is fitted: close-ups go down to about Z%.0f, which is not safe "
                             "above the rotary" % config["closeup_standoff"])
        self._mesh_guard()
        module = config_module.find_module(config["laser_modules"], "10W")
        o = self._beam_offset(config, module)
        if config["flat_bed_z"] is None:
            raise ValueError(config_module.NO_BED_HEIGHT)
        if module.get("focus_offset") is None:
            raise ValueError("the 10W focus offset is not set")
        model = self._closeup_model()
        if model is None and need_model:
            broken = self._damaged.get(os.path.join(CLOSEUP_DIR, CAMERA_MODEL_FILE))
            raise ValueError(broken or "calibrate the close-up camera first (no camera model yet)")
        lo, hi, z_max = self._soft_limits(with_z=True)
        if model is not None and need_model:
            # a calibration that says which travel it was made in is only used in that one
            self._frame_file_guard(model.frame, "the close-up camera was calibrated",
                                   "Calibrate the camera again (Calibrate tab, Close-up camera and red dot), or bring "
                                   "back a calibration made with the travel as it is now")
        where = gcode.position(self._bridge.run([], 15.0))
        if where is None:
            raise ValueError("cannot read the head position (M114)")
        # the surface the work lies on: the bare platform plus what is fitted on it (nothing, with the rotary)
        platform, bed = self._platform(config, bool(online)), self._bed_z(config, bool(online))
        d_bed = self._d_bed(bed, platform, model)
        hood = calibration.hood_touch_z(bed, module["focus_offset"], config["module_gap"])
        if platform and closeup_plan.TRAVEL_FLOOR - (hood + config["closeup_max_height"]) < config["closeup_min_clearance"]:
            # the camera routines cross the bed at a fixed height: it is not raised, so this is refused
            raise ValueError("what is on the bed (%g mm) is too tall for the camera routines: they cross the bed at Z%.0f, "
                             "which would not clear an object %g mm tall on it by %g mm"
                             % (platform, closeup_plan.TRAVEL_FLOOR, config["closeup_max_height"],
                                config["closeup_min_clearance"]))
        ctx = dict(o=o, limits=(lo, hi), z_max=z_max, current=where, d_bed=d_bed, rotary=bool(online), module=module,
                   platform=platform, bed_z=bed, frame=machine_frame.as_list(machine_frame.of(hi[1], z_max)),
                   hood_touch_z=hood,
                   overlap=config["closeup_overlap"], min_clearance=config["closeup_min_clearance"],
                   max_height=config["closeup_max_height"], hood_radius=config["closeup_hood_radius"],
                   max_tiles=config["closeup_max_tiles"], capture_s=config["closeup_capture_s"],
                   # the head shades a band on the photo's right: plan so a lit part covers it
                   margin_px=(40, 40, 40 + int(config["closeup_shadow_frac"] * camera_model.WIDTH), 40),
                   shadow=True,                    # and more where the head's shadow is wider
                   extra_s=config["closeup_capture_s"] if config["closeup_fresh_overview"] else 0.0,
                   standoff_range=config_module.RANGES["closeup_standoff"])
        return config, model, ctx

    def _closeup_settle(self, config, ctx):
        """The last step before a close-up or calibration job, once every refusal has passed:
        off the map's grid (after a home) the printer and the plugin extrapolate the map
        differently, so the head goes up and over the bed first (beam off, LightBurn locked
        out); then the work offset is checked. True if the head moved (re-plan from there)."""
        moved = False
        if self._mesh_loaded() and not self._head_over_map():
            where = ctx["current"]
            x, y, z = config["headcam_x"], config["headcam_y"], config["headcam_z"]
            up = max(z, where[2], closeup_plan.TRAVEL_FLOOR)
            self._log_line("A height map is loaded in the printer and the head (X%.1f Y%.1f) is outside its area: "
                           "moving the head up to Z%.1f and over the bed to X%.1f Y%.1f first."
                           % (where[0], where[1], up, x, y))
            if self._grbl is not None:
                self._grbl.lock_out("moving the head over the bed")
            try:
                self._bridge.run(["M5", "G90", "G0 Z%.1f F1500" % up,
                                  "G0 X%.1f Y%.1f F4000" % (x, y)], 120.0)
            finally:
                if self._grbl is not None:
                    self._grbl.lock_release()
            where = gcode.position(self._bridge.run([], 15.0))
            if where is None:
                raise ValueError("cannot read the head position (M114)")
            ctx["current"] = where
            moved = True
        shift = self._work_offset()
        z_tolerance = MESH_Z_TOLERANCE if (self._mesh and self._mesh.get("loaded_at")) else 0.02
        if max(abs(shift[0]), abs(shift[1])) > 0.02 or abs(shift[2]) > z_tolerance:
            raise ValueError(_work_origin(shift))
        return moved

    def _closeup_args(self, data, config):
        box = _box(data)
        h = (data or {}).get("height")
        h = config_module.number("closeup_height", h) if h not in (None, "") else None
        standoff = config_module.number("closeup_standoff", (data or {}).get("standoff", config["closeup_standoff"]))
        return box, h, standoff

    def _closeup_object_check(self, model, box, h, o):
        """With a mapped object: the stated height must reach its mapped top under the box (the
        stated height is what keeps the head clear; the map only places the photos)."""
        obj = self._closeup_object(model)
        if obj is None:
            return
        top = max(float(obj(box[0] + (box[2] - box[0]) * u / 8.0 + o[0], box[1] + (box[3] - box[1]) * v / 8.0 + o[1]))
                  for u in range(9) for v in range(9))
        if top < 1.0:
            return                                     # the box is away from the mapped object
        if h is None or float(h) < top - 0.5:
            raise ValueError("the red-dot map puts the object's top at up to %.1f mm under this box: state a "
                             "height of at least that (the tallest thing under the dashed area)" % top)

    def _api_closeup_plan(self, data):
        """The tile plan for a box, with no motion: tiles, the module sweep, the time."""
        config, model, ctx = self._closeup_setup()
        box, h, standoff = self._closeup_args(data, config)
        self._closeup_object_check(model, box, h, ctx["o"])
        return closeup_plan.plan(box, h, standoff, ctx, model)

    def _api_closeup(self, data):
        """Take a close-up of a box (in the background): the head goes up, across, down to
        stand-off above the object's top, photographs each tile, and comes back up."""
        config, model, ctx = self._closeup_setup()
        box, h, standoff = self._closeup_args(data, config)
        self._closeup_object_check(model, box, h, ctx["o"])
        plan = closeup_plan.plan(box, h, standoff, ctx, model)
        usb = config["closeup_base"] == "usb"
        bed_model = None
        if usb:                                    # the bed camera's park: refused before anything moves
            bed_model = self._bedcam_refusals(config) if config["closeup_fresh_overview"] else self._bedcam_model()
            if bed_model is None:
                raise ValueError("calibrate the bed camera first (bedcam_calibrate), or set closeup_base to headcam")
        self._door_shut("the close-up")
        if self._closeup_settle(config, ctx):
            plan = closeup_plan.plan(box, h, standoff, ctx, model)
        url = config["headcam_url"]
        tiles = []
        # the object's top: its stated height above the bed where it stands (the height map's
        # bed height under the box, relative to where the camera was calibrated)
        surface, _ = self._closeup_bed(model)
        obj = self._closeup_object(model)
        o = ctx["o"]
        if obj is not None:
            # a mapped object: the tiles follow its top; h stays the safety height (the tallest
            # thing under the sweep). The plane used for weights and the levelling is its top at
            # the box's centre.
            cx, cy = (box[0] + box[2]) / 2.0 + o[0], (box[1] + box[3]) / 2.0 + o[1]
            h_plane = float(obj(cx, cy))
        elif h and surface is not None:
            cx, cy = (box[0] + box[2]) / 2.0 + o[0], (box[1] + box[3]) / 2.0 + o[1]
            h_plane = float(h) + float(surface(cx, cy))
        else:
            h_plane = float(h or 0.0)
        job_tiles = list(plan["tiles"])
        if config["closeup_fresh_overview"] and usb:
            # the bed camera's photo first, with the head parked out of its view and the bed at
            # the Y it was calibrated at; Y from -Y (backlash), X straight (the park is at X0)
            px, py, pz = config["bedcam_park_x"], config["bedcam_park_y"], config["bedcam_park_z"]
            a = config["closeup_approach_mm"]
            job_tiles.insert(0, dict(i=-1, x=px, y=py, z=pz,
                                     approach=(0.0, a if py - a >= ctx["limits"][0][1] else 0.0),
                                     capture=lambda sleep: self._bedcam_fetch(config, sleep)))
        elif config["closeup_fresh_overview"]:
            # a fresh overview first (from Z290, before going down): the base and the levelling
            # must show the bed as it is now, not before the object was put there
            job_tiles.insert(0, dict(i=-1, x=config["headcam_x"], y=config["headcam_y"], z=config["headcam_z"]))
        overview_z = config["bedcam_park_z"] if usb else config["headcam_z"]
        run_plan = dict(plan, tiles=job_tiles, travel_z=max(plan["travel_z"], overview_z))

        def capture(x, y, z, sleep):
            return self._screen_capture(url, x, y, z, config["headcam_quality"], sleep=sleep)

        order = []

        def store(i, jpeg, pose):
            if i == -1 and usb:
                self._keep_bedcam(jpeg, pose, bed_model)
                return
            if i == -1:
                self._keep_overview(jpeg, pose, config)
                return
            tiles.append((jpeg, pose))
            order.append(i)
            self._write_bytes(os.path.join(CLOSEUP_DIR, "last", "tile_%02d.jpg" % i), jpeg)

        def compose():
            self._closeup_tiles = list(tiles)
            self._closeup_h = h_plane
            self._closeup_photos_time = time.time()
            self._save_json(os.path.join(CLOSEUP_DIR, "last", "tiles.json"),
                             dict(plan=dict((k, plan[k]) for k in ("box_lb", "h", "standoff", "head_z", "o")),
                                  h_plane=h_plane, poses=[list(pose) for _, pose in tiles],
                                  files=["tile_%02d.jpg" % i for i in order], d_bed=ctx["d_bed"],
                                  time=self._closeup_photos_time))
            return self._closeup_make(model, o, h_plane, config, ctx["d_bed"])

        with self._lock:
            if self._running():
                raise ValueError("a job is already running")
            self._bridge_disarm("a close-up started")
            self._progress = None
            self._last_error = None
            self._closeup_request = dict(box=box, height=h, standoff=standoff, time=time.time())
            n = len(plan["tiles"])
            self._on_message(dict(type="started", mode="closeup", message="Close-up: %d tile%s at Z%.1f, about %.0f s."
                                  % (n, "" if n == 1 else "s", plan["head_z"], plan["seconds"])))
            self._hold(True)
            if self._grbl is not None:
                self._grbl.lock_out("taking close-up photos")
            try:
                self._job = _CloseupThread(self, self._bridge, capture, self._on_message, run_plan, store, compose,
                                           dict(z_feed=config["z_feed"], xy_feed=config["xy_feed"], approach_mm=config["closeup_approach_mm"]),
                                           logger=self._logger)
                self._job.start()
            except Exception:
                self._closeup_finished()
                raise
        return dict(started=True, tiles=n, seconds=plan["seconds"], head_z=plan["head_z"])

    def _closeup_finished(self):
        """Called by the close-up thread after its safe end."""
        self._hold(False)
        if self._grbl is not None:
            self._grbl.lock_release()
            try:
                self._grbl.resync()
            except Exception:                                # noqa: BLE001
                self._logger.warning("could not read the head position after the close-up")

    def _keep_overview(self, jpeg, pose, config):
        """A new overview photo: served to LightBurn's head camera and used as the close-up base."""
        self._headcam_jpeg = jpeg
        self._headcam = dict(bytes=len(jpeg), time=time.time())
        self._headcam_save(jpeg)
        self._headcam_pose = dict(x=pose[0], y=pose[1], z=pose[2], quality=config["headcam_quality"],
                                  time=self._headcam["time"], mesh=self._mesh_loaded())
        self._save_json(HEADCAM_POSE_FILE, self._headcam_pose)

    def _mesh_guard(self):
        """While the height map is meant to be loaded: levelling on and no fade height, as
        map_load left it. In laser mode a G28 leaves levelling OFF (seen 2026-11-21: none of the
        map's correction at Z290 after a home); gcode_sent re-enables it, and this checks."""
        if not self._mesh_loaded():
            return
        state = meshload.read_state(self._bridge)
        if state["levelling"] and not state["fade"]:
            return
        self._log_line("Height map: the printer had levelling %s and a fade height of %s mm (after a home?): "
                       "set back to levelling on, no fade." % ("ON" if state["levelling"] else "OFF", state["fade"]))
        self._bridge.run(["M420 Z0", "M420 S1"], 30.0)
        state = meshload.read_state(self._bridge)
        if not state["levelling"] or state["fade"]:
            raise ValueError("the printer would not keep the height map on with no fade (M420 S1 Z0): "
                             "press Load into the printer again (Surface tab)")

    def _head_over_map(self):
        """Whether the head is over the height map's grid (machine X, Y)."""
        hm = self._map
        if not hm or not hm.get("nodes") or not hm.get("base"):
            return True
        where = gcode.position(self._bridge.run([], 15.0))
        if where is None:
            return False
        b = hm["base"]
        mx, my = where[0] + b["machine_x"] - b["x"], where[1] + b["machine_y"] - b["y"]
        n = len(hm["nodes"])
        x1, y1 = hm["start"][0] + hm["spacing"][0] * (n - 1), hm["start"][1] + hm["spacing"][1] * (len(hm["nodes"][0]) - 1)
        return hm["start"][0] <= mx <= x1 and hm["start"][1] <= my <= y1

    def _mesh_loaded(self):
        return bool(self._mesh and self._mesh.get("loaded_at"))

    def _closeup_bed(self, model):
        """(surface, head_dz) from the height map. surface(x, y) is the bed's height (B frame)
        relative to where the camera was calibrated; head_dz(x, y) is how far the firmware lifts
        the head there while the map is loaded (0 when it is not). The bed is about 1.8 mm out
        across its width, which moved overview points by up to 0.9 mm (seen 2026-11-21)."""
        from . import compositor
        hm = self._map
        if not hm or not hm.get("nodes") or not hm.get("base"):
            # no map: the bed's slope as the camera's calibration measured it (None before 2026-12)
            return model.bed_surface(), lambda x, y: 0.0
        base = hm["base"]
        offset = (base["machine_x"] - base["x"], base["machine_y"] - base["y"])
        raw = compositor.surface_from_map(hm["nodes"], hm["start"], hm["spacing"], offset, 0.0)
        ref = model.surface_ref if model.surface_ref is not None else 0.0
        surface = compositor.surface_from_map(hm["nodes"], hm["start"], hm["spacing"], offset, ref)
        loaded = self._mesh_loaded()
        return surface, (lambda x, y: float(raw(x, y))) if loaded else (lambda x, y: 0.0)

    def _closeup_object(self, model):
        """With a red-dot map of an object stored: surface(x, y), B frame, of the object's top
        relative to where the camera was calibrated (the object map plus its measured zero, on
        the probed bed map), so close-up tiles follow a sloped or curved top. None otherwise."""
        from . import compositor
        hm = self._map
        if not hm or hm.get("source") != "red dot" or hm.get("zero_h") is None or not hm.get("base"):
            return None
        base = hm["base"]
        offset = (base["machine_x"] - base["x"], base["machine_y"] - base["y"])
        obj = compositor.surface_from_map(hm["nodes"], hm["start"], hm["spacing"], offset, 0.0)
        zero = float(hm["zero_h"])
        bed = self._read_json(BED_MAP_FILE)
        ref = model.surface_ref if model.surface_ref is not None else 0.0
        if bed and bed.get("nodes") and bed.get("base"):
            bb = bed["base"]
            bed_s = compositor.surface_from_map(bed["nodes"], bed["start"], bed["spacing"],
                                                (bb["machine_x"] - bb["x"], bb["machine_y"] - bb["y"]), ref)
        else:
            bed_s = lambda x, y: 0.0
        fp = hm.get("footprint")
        if not fp:
            return lambda x, y: obj(x, y) + zero + bed_s(x, y)
        from .closeup_libs import np as _np
        np = _np()
        m = self.OBJECT_MARGIN
        x0, y0, x1, y1 = fp[0] - m, fp[1] - m, fp[2] + m, fp[3] + m

        def surface(x, y):
            # the object only where it was scanned; elsewhere the bed (the map's plateau beyond
            # the scan is there to keep the head high, not to describe the bed)
            x, y = np.asarray(x, float), np.asarray(y, float)
            inside = (x >= x0) & (x <= x1) & (y >= y0) & (y <= y1)
            return np.where(inside, obj(x, y) + zero + bed_s(x, y), bed_s(x, y))
        return surface

    OBJECT_MARGIN = 5.0                    # mm past the red-dot points still taken as the object

    def _closeup_make(self, model, o, h, config, d_bed, tiles=None):
        """The close-up image: the overview resampled, with the tiles blended in."""
        from . import compositor, cvio
        from .closeup_libs import np as _np
        np = _np()
        geom = compositor.canvas_geometry(config["closeup_dpm"], max_mp=config["closeup_max_mp"])
        usb = config["closeup_base"] == "usb"
        surface, head_dz = self._closeup_bed(model)
        if usb:
            # the fixed bed camera's photo, placed through its own calibration (never the 10W's
            # model: that photo was not taken by the head)
            pose, overview, bed_model = self._bedcam_pose(), self._bedcam_bytes(), self._bedcam_model()
            key = ("usb", pose and pose.get("time"), geom["dpm"], bed_model and bed_model.created)
        else:
            pose, overview, bed_model = self._overview_pose(), self._headcam_bytes(), None
            key = ("headcam", pose and pose.get("time"), geom["dpm"], model.created, tuple(o), round(d_bed, 3),
                   (self._map or {}).get("created"))
        if self._closeup_base is not None and self._closeup_base[0] == key:
            base = self._closeup_base[1]
        elif usb and overview and pose and bed_model is not None:
            if abs(float(pose["y"]) - bed_model.bed_y) > BEDCAM_Y_TOLERANCE:
                raise CloseupError("the bed camera photo was taken with the bed at Y%.2f, not Y%.1f where the "
                                   "camera was calibrated: take the overview again" % (pose["y"], bed_model.bed_y))
            base = compositor.bedcam_canvas(cvio.decode(overview), bed_model, geom)
            self._closeup_base = (key, base)
        elif not usb and overview and pose:
            dz = head_dz(pose["x"], pose["y"]) if pose.get("mesh") else 0.0
            base = compositor.base_canvas(cvio.decode(overview), (pose["x"], pose["y"], pose["z"] + dz), model, o,
                                          geom, 0.0, d_bed, surface)
            self._closeup_base = (key, base)
        else:
            base = np.full((geom["H"], geom["W"], 3), 96, np.uint8)
        use = self._closeup_tiles if tiles is None else tiles
        decoded = [dict(img=cvio.decode(j), head=(p[0], p[1], p[2] + head_dz(p[0], p[1]))) for j, p in use]
        over = None
        if not usb and overview and pose and decoded:
            dz = head_dz(pose["x"], pose["y"]) if pose.get("mesh") else 0.0
            over = dict(img=cvio.decode(overview), head=(pose["x"], pose["y"], pose["z"] + dz))
        # the bed's own unevenness only matters when the object is the bed (height 0); with a
        # red-dot map of the object stored, the tiles follow the object's mapped top instead
        obj = self._closeup_object(model)
        tile_surface = obj if obj is not None else (surface if not h else None)
        canvas, qa = compositor.compose(base, decoded, model, o, h, geom, config["closeup_feather_mm"], d_bed,
                                        tile_surface, config["closeup_shadow_frac"], over)
        jpeg = cvio.encode(canvas, config["closeup_jpeg_quality"])
        self._closeup_jpeg = jpeg
        small = cvio.shrink_to(canvas, PREVIEW_WIDTH)
        self._closeup_preview = cvio.encode(small, 85)
        self._write_bytes(os.path.join(CLOSEUP_DIR, CLOSEUP_FILE), jpeg)
        self._closeup_on_disk = True
        self._closeup_last = dict(time=time.time(), tiles=len(decoded), height=h, seam_mm=qa.get("seam_mm"),
                                  photos_time=self._closeup_photos_time if decoded else None,
                                  overview_time=(pose or {}).get("time"),
                                  canvas=[geom["W"], geom["H"]], dpm=geom["dpm"], bytes=len(jpeg))
        return dict(qa=dict(seam_mm=qa.get("seam_mm"), tiles=len(decoded)), bytes=len(jpeg),
                    canvas=[geom["W"], geom["H"]])

    def _closeup_load_last(self):
        """The last close-up's tiles and request from disk (after an OctoPrint restart)."""
        info = self._read_json(os.path.join(CLOSEUP_DIR, "last", "tiles.json"))
        if not info:
            return
        tiles = []
        for name, pose in zip(info.get("files") or [], info.get("poses") or []):
            try:
                with open(os.path.join(self.get_plugin_data_folder(), CLOSEUP_DIR, "last", name), "rb") as handle:
                    tiles.append((handle.read(), tuple(pose)))
            except OSError:
                return
        plan = info.get("plan") or {}
        self._closeup_tiles = tiles
        self._closeup_h = float(info.get("h_plane", plan.get("h")) or 0.0)
        self._closeup_photos_time = info.get("time")
        if self._closeup_last is None and tiles:            # the tab's status line after a restart
            self._closeup_last = dict(time=info.get("time"), tiles=len(tiles), height=plan.get("h", 0.0),
                                      seam_mm=None, photos_time=info.get("time"),
                                      overview_time=(self._base_pose() or {}).get("time"))

    def _closeup_recompose(self, tiles, own_lock=False):
        config, model, ctx = self._closeup_setup(own_lock=own_lock)          # photos only: nothing moves
        h = self._closeup_h if tiles else 0.0
        return self._closeup_make(model, ctx["o"], h, config, ctx["d_bed"], tiles=tiles)

    def _recompose_quietly(self):
        """After LightBurn's Head photo: the close-up image again on the new overview. LightBurn
        is locked out meanwhile (about 80 s on the test machine): the compose loads the CPU, and a burn
        streamed through the bridge must not stall."""
        locked, how = False, "is rebuilt"
        try:
            if self._grbl is not None:
                if self._grbl.state() != "Idle":
                    return
                self._grbl.lock_out("rebuilding the close-up image on the new overview")
                locked = True
                self._log_line("LightBurn's camera macro took a new overview: the close-up image is being rebuilt on "
                               "it, and LightBurn's moves are refused until that is done (about a minute and a half).")
            if not self._closeup_tiles:
                self._closeup_load_last()
            self._closeup_recompose(self._closeup_tiles, own_lock=locked)
        except Exception as exception:                       # noqa: BLE001
            self._logger.info("close-up image not rebuilt after the overview: %s", exception)
            how = "was not rebuilt (%s)" % exception
        finally:
            if locked:
                self._grbl.lock_release()
                self._log_line("The close-up image %s: LightBurn's moves are accepted again." % how)

    def _api_closeup_clear(self, data):
        """Back to the overview alone."""
        self._closeup_tiles = []
        return self._closeup_recompose([])

    # -- close-up camera calibration -------------------------------------------

    # The calibration crosses (burned 2026-11-20, 16 mm arms): where the camera can reach them.
    # It looks 57 mm to the -X side of the beam, so nothing right of about LB X260 is reachable.
    CROSSES_LB = ((60.0, 100.0), (200.0, 100.0), (60.0, 250.0), (200.0, 250.0))

    @octoprint.plugin.BlueprintPlugin.route("/closeup_board.png", methods=["GET"])
    def closeup_board(self):
        """The ChArUco board to print at 100 % for the close-up camera calibration: the A4 one,
        or ?board=large (260 x 340 mm on Tabloid / 11 x 17 in), or one sheet of the two of
        ?board=split with &sheet=a or b (Letter card, landscape; sheet B's page is 144.1 mm
        high: cut it there, so the pair fits the bed). Needs the VIEW permission, like the PDF:
        each one is drawn when asked for, a third of a second of the processor that also streams
        the burn."""
        from . import calib_solve, cvio
        if not self._allowed("VIEW"):
            return flask.abort(403)
        name = flask.request.args.get("board") or "a4"
        if name not in calib_solve.BOARDS:
            return flask.abort(404)
        sheets = calib_solve.sheets_of(calib_solve.BOARDS[name])
        if len(sheets) == 1:
            return flask.Response(cvio.board_page(sheets[0]), mimetype="image/png")
        names = [calib_solve.sheet_name(k).lower() for k in range(len(sheets))]
        which = (flask.request.args.get("sheet") or "").lower()
        if which not in names:
            return flask.make_response("This board is %d sheets, each printed on its own page: ask for sheet=%s."
                                       % (len(sheets), " or sheet=".join(names)), 400)
        return flask.Response(cvio.board_page(sheets[names.index(which)], name="Sheet %s. " % which.upper()),
                              mimetype="image/png")

    # The paper a one-sheet board's PDF can be asked for on (portrait, mm): ?paper=letter
    BOARD_PAPERS = dict(a4=(210.0, 297.0), letter=(215.9, 279.4), tabloid=(279.4, 431.8), a3=(297.0, 420.0))

    @octoprint.plugin.BlueprintPlugin.route("/closeup_board.pdf", methods=["GET"])
    def closeup_board_pdf(self):
        """The calibration board as a true-size page to print (cvio.board_pdf): ?board=a4 (the
        default), large or split, with &sheet=a or b for split (sheet B's page is cut to
        144.1 mm after printing: its dashed line), and for a one-sheet board &paper=a4, letter,
        tabloid or a3 instead of its own paper. Needs the VIEW permission."""
        from . import calib_solve, cvio
        if not self._allowed("VIEW"):
            return flask.abort(403)
        name = (flask.request.args.get("board") or "a4").lower()
        if name not in calib_solve.BOARDS:
            return flask.abort(404)
        sheets = calib_solve.sheets_of(calib_solve.BOARDS[name])
        spec, label, page, keep = sheets[0], "", None, None
        if len(sheets) > 1:
            names = [calib_solve.sheet_name(k).lower() for k in range(len(sheets))]
            which = (flask.request.args.get("sheet") or "").lower()
            if which not in names:
                return flask.make_response("This board is %d sheets, each printed on its own page: ask for sheet=%s."
                                           % (len(sheets), " or sheet=".join(names)), 400)
            spec, label, page = sheets[names.index(which)], "Sheet %s" % which.upper(), sheets[0]["page"]
            keep = spec["page"][1] if spec["page"][1] < page[1] - 0.05 else None    # printed whole, then cut
            name = "%s-%s" % (name, which)
        elif flask.request.args.get("paper"):
            paper = flask.request.args.get("paper").lower()
            if paper not in self.BOARD_PAPERS:
                return flask.make_response("paper must be one of: %s." % ", ".join(sorted(self.BOARD_PAPERS)), 400)
            page, name = self.BOARD_PAPERS[paper], "%s-on-%s" % (name, paper)
        try:
            pdf = cvio.board_pdf(spec, name=label, page_mm=page, keep_mm=keep)
        except CloseupError as exception:                    # it does not fit that paper, or no OpenCV here
            text = str(exception)
            return flask.make_response(text[:1].upper() + text[1:] + ".", 400)
        return flask.Response(pdf, mimetype="application/pdf",
                              headers={"Content-Disposition": "inline; filename=octoburn-board-%s.pdf" % name})

    @octoprint.plugin.BlueprintPlugin.route("/closeup_crosses.svg", methods=["GET"])
    def closeup_crosses(self):
        """The four alignment crosses, where the cross photos expect them (CROSSES_LB), as a file
        to import into LightBurn and burn from there (closeup_plan.crosses_svg). The plugin never
        burns them. Needs the VIEW permission."""
        if not self._allowed("VIEW"):
            return flask.abort(403)
        return flask.Response(closeup_plan.crosses_svg(self.CROSSES_LB), mimetype="image/svg+xml",
                              headers={"Content-Disposition": "attachment; filename=octoburn-crosses.svg"})

    @octoprint.plugin.BlueprintPlugin.route("/closeup_markers.lbrn2", methods=["GET"])
    def closeup_markers_project(self):
        """The calibration markers as a LightBurn project to open and burn from there
        (burnmarkers.lbrn2): four markers on a layer already set to Fill, with starting values
        that are not tested on any material. The plugin never burns them. Needs the VIEW
        permission."""
        from . import burnmarkers
        if not self._allowed("VIEW"):
            return flask.abort(403)
        return flask.Response(burnmarkers.lbrn2(), mimetype="application/xml",
                              headers={"Content-Disposition": "attachment; filename=octoburn-markers.lbrn2"})

    @octoprint.plugin.BlueprintPlugin.route("/closeup_markers.svg", methods=["GET"])
    def closeup_markers_svg(self):
        """The same markers as an SVG at true size (burnmarkers.svg), for importing into a
        LightBurn project of the user's own: its layer must be set to Fill by hand. Needs the
        VIEW permission."""
        from . import burnmarkers
        if not self._allowed("VIEW"):
            return flask.abort(403)
        return flask.Response(burnmarkers.svg(), mimetype="image/svg+xml",
                              headers={"Content-Disposition": "attachment; filename=octoburn-markers.svg"})

    # -- the focus ladder on the bed (calibration.bed_ladder) ----------------------------------
    #
    # LightBurn's own Focus Test moves Z, and the bridge's Flat mode takes X and Y only, so the
    # ladder is a G-code FILE the owner uploads to OctoPrint's files and prints: it fires the
    # laser without going through the bridge's arm. The plugin writes the file and nothing more:
    # no route or command here sends a line to the printer, uploads, selects or starts anything.

    FOCUS_LADDER_AT = (120.0, 196.0)             # LightBurn x, y of line 1 unless the request says
    FOCUS_LADDER_FILE = "focus_offset_kept.json"  # the focus offsets "Use this focus" replaced, newest first
    FOCUS_LADDERS_KEPT = 5

    def _focus_ladder_module(self, config):
        """The module the settings have selected (the one read from the printer when it says), with
        no fallback to another: a ladder made with another module's focus offset would be wrong."""
        name = config.get("selected_module")
        module = next((m for m in config["laser_modules"] if m["name"] == name), None)
        if module is None:
            raise ValueError("OctoBurn does not know which laser module is fitted%s: pick it under Laser module "
                             "(Calibrate tab)" % (" (%s)" % name if name else ""))
        return module

    def _focus_ladder(self, args):
        """The ladder (calibration.bed_ladder's dict, plus what it was made from) for a request's
        arguments: x, y (LightBurn, where line 1 starts), thickness (the material, mm), power (%),
        feed (mm/min), top, step, count. The expected focus is the bare bed's height + what is on
        the bed + the material + the selected module's focus offset. Only what the plugin already
        knows is used: nothing is asked of the printer, so the travel's ends are the ones read at
        the last detection, and a ladder is refused when they have not been read on this connection.
        "homed" in the result: a home (G28) has gone through OctoPrint since the printer connected.
        Without one the head's height cannot be trusted and a work origin cannot be ruled out, so
        the file is not handed out (focus_ladder_gcode); the table still is, for the preview."""
        args = args or {}
        ranges = calibration.BED_LADDER_RANGES
        x = checks.number(args.get("x"), "x (where line 1 starts, LightBurn)", -XY_BOX, XY_BOX,
                          default=self.FOCUS_LADDER_AT[0], unit="mm")
        y = checks.number(args.get("y"), "y (where line 1 starts, LightBurn)", -XY_BOX, XY_BOX,
                          default=self.FOCUS_LADDER_AT[1], unit="mm")
        low, high = config_module.RANGES["closeup_height"]
        thickness = checks.number(args.get("thickness"), "the material's thickness", low, high, default=0.0, unit="mm")
        power = checks.number(args.get("power"), "the power", ranges["power"][0], ranges["power"][1],
                              default=calibration.BED_LADDER_POWER, unit="%")
        feed = checks.number(args.get("feed"), "the feed", ranges["feed"][0], ranges["feed"][1],
                             default=calibration.BED_LADDER_FEED, unit="mm/min")
        top = checks.number(args.get("top"), "top (how far above the expected focus line 1 is)", ranges["top"][0],
                            ranges["top"][1], default=calibration.BED_LADDER_TOP, unit="mm")
        step = checks.number(args.get("step"), "step (the height between two lines)", ranges["step"][0],
                             ranges["step"][1], default=calibration.BED_LADDER_STEP, unit="mm")
        count = checks.number(args.get("count"), "count (the number of lines)", ranges["count"][0], ranges["count"][1],
                              default=calibration.BED_LADDER_COUNT, whole=True, unit="lines")
        why = self._frame_changed()
        if why:
            raise ValueError(why)
        config = self._checked_loose()
        detected = self._detected or {}
        if detected.get("toolhead") and not detected.get("laser"):
            raise ValueError("no laser is fitted (the printer reports \"%s\"): fit the laser module first"
                             % detected["toolhead"])
        if detected.get("rotary"):
            raise ValueError("the rotary is plugged in: a focus ladder is burned on material lying flat on the bed")
        if self._mesh_loaded():
            raise ValueError("a height map is loaded into the printer, so the printer adds the map's shape to every "
                             "height and the ladder's lines would not be where the file says: press Restore print "
                             "mesh first (Height map card)")
        shift = getattr(self, "_auto_offset", None)
        if shift is not None:
            raise ValueError(_work_origin(shift))
        module = self._focus_ladder_module(config)
        if config.get("flat_bed_z") is None:
            text = config_module.NO_BED_HEIGHT
            raise ValueError(text[:1].lower() + text[1:])
        if module.get("focus_offset") is None:
            raise ValueError("the %s's focus offset is not set: set it first (Calibrate tab, Focus offset; without the "
                             "probe board type 0 there and make the Bed height the Z at which the laser is in focus)"
                             % module["name"])
        ox, oy = self._beam_offset(config, module)
        limits = getattr(self, "_limits_seen", None)
        if limits is None:
            raise ValueError("the machine's travel has not been read yet, so the ladder cannot be checked against it: "
                             "connect the printer (OctoBurn reads the travel when it connects, and with Detect)")
        lo, hi, z_max = limits
        bounds = (lo[0] - ox, lo[1] - oy, hi[0] - ox, hi[1] - oy)
        platform = self._platform(config)
        bed = float(config["flat_bed_z"])
        focus = bed + platform + thickness + float(module["focus_offset"])
        source = "bed Z%g%s%s + %s focus offset %g" % (
            bed, " + %g mm on the bed" % platform if platform else "",
            " + %g mm of material" % thickness if thickness else "", module["name"], module["focus_offset"])
        notes = ["Made %s by OctoBurn (build %s) for the %s." % (time.strftime("%Y-%m-%d %H:%M"), BUILD, module["name"]),
                 "Checked against the machine's travel as last read: LightBurn X%g to X%g, Y%g to Y%g, Z up to %s."
                 % (bounds[0], bounds[2], bounds[1], bounds[3], "Z%g" % z_max if z_max is not None else "an unknown limit"),
                 "Upload this file to OctoPrint's files and press Print yourself. OctoBurn never uploads, selects or "
                 "starts it."]
        # "Follow the bed slope": the ladder's lines are written on the slope, as Flat mode's burns are
        plane = slope = None
        if config.get("bed_plane_follow"):
            try:
                record, at, words = self._bed_plane_usable()
            except ValueError as exception:
                raise ValueError("\"%s\" is switched on, but %s, or untick the box (Calibrate tab, Bed slope)"
                                 % (self.BED_PLANE_BOX, str(exception).rstrip(".")))
            # the anchor inside the work area and the fail-safe bound, as for the mode that follows the slope
            self._bed_plane_range(config, module, record, at, at, focus, (ox, oy), bounds, z_max)
            plane = (record["ax"], record["ay"], at[0], at[1])
            slope = bedplane.slope_text(record["ax"], record["ay"])
            source += ", following the bed slope %s from LightBurn X%.1f Y%.1f (%s)" % (slope, at[0] - ox, at[1] - oy, words)
        try:
            ladder = calibration.bed_ladder(focus, x, y, offset=(ox, oy), count=count, top=top, step=step, power=power,
                                            feed=feed, module_gap=config["module_gap"], z_max=z_max, bounds=bounds,
                                            source=source, notes=notes, plane=plane)
        except calibration.CalibrationError as exception:
            raise ValueError(str(exception))
        ladder.update(module=module["name"], focus_offset=module["focus_offset"], thickness=thickness,
                      platform=platform, bed_z=bed, source=source, homed=bool(self._homed),
                      bounds=[round(v, 3) for v in bounds], z_max=z_max,
                      # how it was made, which "Use this focus" must be told: on the slope, or at one height
                      followed=plane is not None, slope=slope)
        return ladder

    @octoprint.plugin.BlueprintPlugin.route("/focus_ladder.gcode", methods=["GET"])
    def focus_ladder_gcode(self):
        """The focus ladder as a G-code file to download (_focus_ladder says the arguments). The
        owner uploads it to OctoPrint's files and prints it: it fires the laser and does not go
        through the bridge's arm, which its header says in capitals. Asking for it sends nothing
        to the printer and starts nothing. A ladder that is refused is a 400 with the reason as
        plain text, and so is any ladder before a home has been seen on this connection: the file
        takes the head to within the module gap of the material, on heights that are right only
        after a home. Needs the VIEW permission."""
        if not self._allowed("VIEW"):
            return flask.abort(403)
        try:
            ladder = self._focus_ladder(flask.request.args)
            if not ladder["homed"]:
                raise ValueError("OctoBurn has not seen a home since the printer connected, so the head's height "
                                 "cannot be trusted and a work origin cannot be ruled out: home the machine from "
                                 "OctoPrint (G28) with the door shut, then download the ladder")
        except ValueError as exception:
            return flask.make_response(machine_frame.sentence(exception), 400)
        return flask.Response("\n".join(ladder["lines"]) + "\n", mimetype="text/plain",
                              headers={"Content-Disposition": "attachment; filename=octoburn-focus-ladder.gcode"})

    @octoprint.plugin.BlueprintPlugin.route("/focus_ladder.json", methods=["GET"])
    def focus_ladder_table(self):
        """The same ladder as a table for the Calibrate tab's preview: one row per line (number,
        offset from the expected focus, Z, LightBurn Y, length), the expected focus and what it
        was worked out from, and the module and focus offset "Use this focus" must be given back.
        A ladder that is refused is a 400 with {"error": the reason}. Sends nothing to the
        printer. Needs the VIEW permission."""
        if not self._allowed("VIEW"):
            return flask.abort(403)
        try:
            ladder = self._focus_ladder(flask.request.args)
        except ValueError as exception:
            return flask.make_response(flask.jsonify(error=machine_frame.sentence(exception)), 400)
        return flask.jsonify(dict((key, value) for key, value in ladder.items() if key != "lines"))

    def _focus_ladder_kept(self):
        """The focus offsets "Use this focus" replaced, newest first: [dict(module, offset,
        replaced_by, time, ...)]. A file that is not such a list reads as none kept."""
        kept = self._read_json(self.FOCUS_LADDER_FILE)
        if not isinstance(kept, list):
            return []
        return [k for k in kept if isinstance(k, dict) and isinstance(k.get("module"), str)
                and isinstance(k.get("offset"), (int, float)) and not isinstance(k.get("offset"), bool)
                and math.isfinite(k["offset"]) and abs(k["offset"]) <= config_module.OFFSET_LIMIT]

    def _focus_ladder_status(self):
        """For the Calibrate tab's card: where line 1 goes and the power and feed it starts from,
        the two ladders it offers, the limits of its fields, and the focus offset that can be gone
        back to for the selected module (None when there is none)."""
        name = self._settings.get(["selected_module"])
        previous = next((k for k in self._focus_ladder_kept() if k["module"] == name), None)
        ranges = calibration.BED_LADDER_RANGES
        low, high = config_module.RANGES["closeup_height"]
        return dict(x=self.FOCUS_LADDER_AT[0], y=self.FOCUS_LADDER_AT[1], power=calibration.BED_LADDER_POWER,
                    feed=calibration.BED_LADDER_FEED, lead_in=calibration.BED_LADDER_LEAD_IN,
                    floor=calibration.BED_LADDER_FLOOR, lengths=list(calibration.BED_LADDER_LENGTHS),
                    ladders=[dict(key="coarse", count=calibration.BED_LADDER_COUNT, top=calibration.BED_LADDER_TOP,
                                  step=calibration.BED_LADDER_STEP),
                             dict(key="fine", count=9, top=0.5, step=0.125)],
                    ranges=dict(power=list(ranges["power"]), feed=list(ranges["feed"]), thickness=[low, high]),
                    previous=previous)

    def _focus_ladder_idle(self):
        """Refuse a change of the focus offset while anything could be using the old one."""
        if self._running():
            raise ValueError("a job is running: change the focus when it has finished")
        self._refuse_while_moving()
        if self._printer.is_printing() or self._printer.is_paused():
            raise ValueError("the printer is busy with a job: change the focus when it has finished")
        b = self._grbl
        if b is not None and b.context is not None and b.context.laser_until is not None:
            raise ValueError("the laser is armed: disarm it first")
        if b is not None and b.state() != "Idle":
            raise ValueError("LightBurn is running a job or a jog: change the focus when it is idle")

    def _focus_ladder_store(self, module, offset, kept, why, then=None):
        """Save a module's focus offset with the list of the ones it replaced (written first: with
        no copy of the old value on disk nothing is changed), and withdraw a mode that is set, with
        the arm: its focus was worked out from the old offset, like a change of what is on the bed.
        then: what else must be on disk before the offset changes (the bed slope's anchor); if it
        cannot be written the list is put back and nothing is changed."""
        was = self._read_json(self.FOCUS_LADDER_FILE)
        self._save_json(self.FOCUS_LADDER_FILE, kept[:self.FOCUS_LADDERS_KEPT], must=True)
        if then is not None:
            try:
                then()
            except ValueError:
                if was is not None:
                    self._save_json(self.FOCUS_LADDER_FILE, was)
                raise
        text = config_module.set_module_offset(self._settings.get(["laser_modules"]), module, offset)
        self._store(dict(laser_modules=text))
        self._log_line(why)
        self._bridge_disarm("the focus offset changed, so the focus is worked out again")

    def _api_focus_ladder_use(self, data):
        """The focus ladder's answer: line number `line` was the thinnest, so the selected module's
        focus offset becomes the old one + that line's offset from the expected focus. top, step
        and count say which ladder it was (the defaults: 13 lines from +2.0 mm, 0.25 mm apart);
        module and was are the module and the focus offset the ladder was made with (the table
        gives both), and a ladder made with another offset than the one stored now is refused:
        pressing the button twice would otherwise move the focus twice. confirm: true is required.
        The old offset is kept (focus_ladder_back brings it back). A mode that is set is withdrawn,
        and the arm with it, so the next mode uses the new focus. Refused while the laser is armed
        or anything runs. Sends nothing to the printer.

        x, y: where line 1 started (LightBurn; the table gives both; the card's default when not
        given), and followed: whether the ladder was written on the bed slope (the table's
        "followed"). A ladder burned at one height proves the focus where it lies: the middle of
        the chosen line becomes the bed slope's anchor (the old one is kept with the old offset).
        One written on the slope proves it everywhere alike, so the anchor stays. A ladder made
        the other way than "Follow the bed slope" is set now is refused."""
        data = data or {}
        ranges = calibration.BED_LADDER_RANGES
        top = checks.number(data.get("top"), "top (how far above the expected focus line 1 was)", ranges["top"][0],
                            ranges["top"][1], default=calibration.BED_LADDER_TOP, unit="mm")
        step = checks.number(data.get("step"), "step (the height between two lines)", ranges["step"][0],
                             ranges["step"][1], default=calibration.BED_LADDER_STEP, unit="mm")
        count = checks.number(data.get("count"), "count (the number of lines)", ranges["count"][0], ranges["count"][1],
                              default=calibration.BED_LADDER_COUNT, whole=True, unit="lines")
        line = checks.number(data.get("line"), "the thinnest line's number", 1, count, whole=True)
        was = checks.number(data.get("was"), "was (the focus offset the ladder was made with)",
                            -config_module.OFFSET_LIMIT, config_module.OFFSET_LIMIT, unit="mm")
        x = checks.number(data.get("x"), "x (where line 1 started, LightBurn)", -XY_BOX, XY_BOX,
                          default=self.FOCUS_LADDER_AT[0], unit="mm")
        y = checks.number(data.get("y"), "y (where line 1 started, LightBurn)", -XY_BOX, XY_BOX,
                          default=self.FOCUS_LADDER_AT[1], unit="mm")
        followed = False if data.get("followed") is None else checks.boolean(
            data.get("followed"), "followed (whether the ladder was written on the bed slope)")
        try:
            shift = calibration.bed_ladder_line_offset(line, count, top, step)
            place = calibration.bed_ladder_line_middle(line, x, y, count, top, step)
        except calibration.CalibrationError as exception:
            raise ValueError(str(exception))
        config = self._checked_loose()
        module = self._focus_ladder_module(config)
        name, old = module["name"], module.get("focus_offset")
        follow = bool(config.get("bed_plane_follow"))
        if followed != follow:
            raise ValueError("the ladder was made %s and \"%s\" is %s now, so its lines are not where a ladder made "
                             "now would put them: nothing was changed. Download and burn a new ladder"
                             % ("on the bed slope" if followed else "at one height for each line",
                                self.BED_PLANE_BOX, "on" if follow else "off"))
        if data.get("module") != name:
            raise ValueError("the ladder was made for %s and the %s is selected now: nothing was changed. Download and "
                             "burn a ladder with the module that is fitted"
                             % ("the %s" % data["module"] if isinstance(data.get("module"), str) and data["module"]
                                else "a module the request does not name", name))
        if old is None:
            raise ValueError("the %s's focus offset is not set, so there is nothing to correct: set it first "
                             "(Calibrate tab, Focus offset)" % name)
        if abs(was - old) > 0.0005:
            raise ValueError("the %s's focus offset is %+.3f mm now and the ladder was made with %+.3f mm, so its lines "
                             "are not where the file put them: nothing was changed. Download and burn a new ladder"
                             % (name, old, was))
        new = round(old + shift, 4)
        low = calibration.bed_ladder_floor(config["module_gap"])
        if shift < -low - 1e-9:
            raise ValueError("line %d was %g mm under the expected focus, lower than a ladder may go (%g mm): nothing "
                             "was changed" % (line, -shift, low))
        if abs(new) > config_module.OFFSET_LIMIT:
            raise ValueError("the focus offset would be %+.3f mm, beyond +/-%g mm: nothing was changed"
                             % (new, config_module.OFFSET_LIMIT))
        if data.get("confirm") is not True:
            raise ValueError("not changed: this moves the %s's focus by %+.3f mm (its focus offset from %+.3f to %+.3f "
                             "mm) for every burn from now on, so it has to be confirmed: press Use this focus and "
                             "answer OK" % (name, shift, old, new))
        self._focus_ladder_idle()
        proven, anchor = {}, None
        if not follow:
            # burned at one height: the focus is proven where the chosen line lies (the bed slope's anchor);
            # the anchor it replaces is kept with the old offset, so that going back puts both back
            ox, oy = self._beam_offset(config, module)
            limits = getattr(self, "_limits_seen", None)
            if limits is not None:
                # a line that was burned lies in the work area. With the travel not read yet the place is
                # kept unchecked: it is checked every time a mode or a ladder is made from it
                outside = self._bed_plane_outside((place[0] + ox, place[1] + oy), (ox, oy),
                                                  (limits[0][0] - ox, limits[0][1] - oy, limits[1][0] - ox,
                                                   limits[1][1] - oy), "line %d of that ladder" % line)
                if outside:
                    raise ValueError("%s. Nothing was changed: say where line 1 started" % outside.split(": measure")[0])
            before = self._bed_plane_raw().get("anchor")
            proven = dict(anchor=before if isinstance(before, dict) else None)
            anchor = functools.partial(self._bed_plane_proven, (place[0] + ox, place[1] + oy),
                                       "focus ladder, line %d" % line)
        if abs(shift) < 1e-9:
            if anchor is not None:
                anchor()
            self._log_line("Focus ladder: line %d is the expected focus, so the %s's focus offset stays %+.3f mm."
                           % (line, name, old))
            return dict(ok=True, changed=False, module=name, offset=old, before=old, shift=0.0, line=line,
                        focus_ladder=self._focus_ladder_status())
        kept = [dict(module=name, offset=old, replaced_by=new, line=line, shift=shift, time=time.time(), **proven)]
        self._focus_ladder_store(name, new, kept + self._focus_ladder_kept(),
                                 "Focus ladder: line %d (%+.3f mm) was the thinnest, so the %s's focus offset is %+.3f "
                                 "mm (it was %+.3f, which is kept)." % (line, shift, name, new, old), then=anchor)
        return dict(ok=True, changed=True, module=name, offset=new, before=old, shift=shift, line=line,
                    flat_focus=self._flat_focus_status(), focus_ladder=self._focus_ladder_status())

    def _api_focus_ladder_back(self, data):
        """Go back to the focus offset "Use this focus" last replaced for the selected module. The
        one it replaces is kept in its turn, so doing this twice ends where it started. confirm:
        true is required; refused while the laser is armed or anything runs; a mode that is set
        is withdrawn. Sends nothing to the printer."""
        data = data or {}
        config = self._checked_loose()
        module = self._focus_ladder_module(config)
        name, now = module["name"], module.get("focus_offset")
        kept = self._focus_ladder_kept()
        back = next((k for k in kept if k["module"] == name), None)
        if back is None:
            raise ValueError("there is no earlier focus offset to go back to for the %s" % name)
        if data.get("confirm") is not True:
            raise ValueError("not changed: this puts the %s's focus offset back to %+.3f mm%s for every burn from now "
                             "on, so it has to be confirmed: press Go back to the previous focus and answer OK"
                             % (name, back["offset"], "" if now is None else " (it is %+.3f)" % now))
        self._focus_ladder_idle()
        rest = [k for k in kept if k is not back]
        swapped, anchor = {}, None
        if "anchor" in back:
            # that ladder moved the place where the focus is proven (the bed slope's anchor): it goes back too
            before = self._bed_plane_raw().get("anchor")
            swapped = dict(anchor=before if isinstance(before, dict) else None)
            anchor = functools.partial(self._bed_plane_anchor_back,
                                       back["anchor"] if isinstance(back["anchor"], dict) else None)
        if now is not None:
            rest.insert(0, dict(module=name, offset=now, replaced_by=back["offset"], time=time.time(), **swapped))
        self._focus_ladder_store(name, back["offset"], rest,
                                 "Focus ladder: the %s's focus offset is back to %+.3f mm%s."
                                 % (name, back["offset"], "" if now is None else " (it was %+.3f, which is kept)" % now),
                                 then=anchor)
        return dict(ok=True, module=name, offset=back["offset"], before=now,
                    flat_focus=self._flat_focus_status(), focus_ladder=self._focus_ladder_status())

    # -- the bed's slope (bedplane.py): Flat mode follows it when the owner switches it on ----------
    #
    # One stored slope: two numbers, and the place where the focus is known to be right (the
    # anchor). It is measured with the red dot on a flat sheet (no laser), kept as a candidate
    # until the owner uses it, and followed only while the setting bed_plane_follow is on. The
    # slope a mode follows is fixed when the mode is set: every change here is refused during a
    # job and withdraws a flat mode that is set, so no job is ever burned on two slopes.

    BED_PLANE_BOX = "Follow the bed slope"
    BED_PLANE_CLEAR_BOX = "A flat sheet covers the area and nothing else is on the bed"

    def _bed_plane_raw(self):
        data = self._read_json(BED_PLANE_FILE)
        return dict(data) if isinstance(data, dict) else {}

    def _bed_plane_data(self):
        """The bed slope's file as dict(stored, candidate, anchor), each None when it is not there
        or not usable (bedplane.clean). anchor: dict(at [machine x, y], source, time, frame), the
        place where the focus was last proven or given."""
        raw = self._bed_plane_raw()
        anchor = raw.get("anchor")
        if not isinstance(anchor, dict) or bedplane.point(anchor.get("at")) is None:
            anchor = None
        return dict(stored=bedplane.clean(raw.get("stored")), candidate=bedplane.clean(raw.get("candidate")),
                    anchor=anchor)

    def _bed_plane_frame(self):
        """The frame a slope or an anchor stored now is stamped with (frame.py): the machine's, as
        last read, else the recorded one, else None (taken as the recorded one later)."""
        return machine_frame.as_list(self._frame_machine) or machine_frame.as_list(self._frame_recorded())

    def _bed_plane_stale(self, record):
        """Why a stored slope is not used, or None: it was made when the machine's travel ended
        somewhere else (its anchor is a machine position)."""
        if machine_frame.differs(record.get("frame"), self._frame_machine):
            return machine_frame.file_message(
                "the bed slope was %s" % ("typed in" if record.get("source") == "typed" else "measured"),
                record.get("frame"), self._frame_machine, "Measure the bed slope again (Calibrate tab, Bed slope)")
        return None

    @staticmethod
    def _bed_plane_anchor(data):
        """((machine x, y), in words) where the focus is taken as right with the stored slope: the
        place it was last proven or given, else the middle of the readings; (None, None) when the
        record names neither."""
        record, anchor = data["stored"], data["anchor"]
        if anchor is not None and not machine_frame.differs(anchor.get("frame"), record.get("frame")):
            return bedplane.point(anchor["at"]), str(anchor.get("source") or "given")
        centre = bedplane.point(record.get("centre"))
        return (centre, "the middle of the readings") if centre is not None else (None, None)

    def _bed_plane_usable(self, data=None):
        """(record, (machine x, y) of the anchor, the anchor in words) for the stored slope when it
        can be followed now. Raises ValueError naming the fix: nothing stored, or stored when the
        machine's travel ended somewhere else."""
        data = data or self._bed_plane_data()
        record = data["stored"]
        if record is None:
            raise ValueError("no bed slope is stored: measure the bed slope first (Calibrate tab, Bed slope)")
        why = self._bed_plane_stale(record)
        if why:
            raise ValueError(why)
        at, words = self._bed_plane_anchor(data)
        if at is None:
            raise ValueError("the stored bed slope does not say where the focus is right: measure the bed slope again "
                             "(Calibrate tab, Bed slope)")
        return record, at, words

    @staticmethod
    def _bed_plane_outside(place, offset, bounds, what="the place the focus was set at"):
        """Why a place (machine x, y) cannot anchor the slope, or None: it must lie inside the work
        area (bounds, LightBurn). A slope carried from a place far outside it puts the whole bed
        above or below the focus that was proven, however small the slope."""
        x, y = place[0] - offset[0], place[1] - offset[1]
        if bounds[0] - 1e-3 <= x <= bounds[2] + 1e-3 and bounds[1] - 1e-3 <= y <= bounds[3] + 1e-3:
            return None
        return ("%s (LightBurn X%.1f Y%.1f) is outside the work area (X%g to X%g, Y%g to Y%g): measure the bed slope "
                "again, or give the place (Calibrate tab, Bed slope)" % (what, x, y, bounds[0], bounds[2], bounds[1],
                                                                         bounds[3]))

    def _bed_plane_drop(self, config, record, at, offset, bounds, what="the place the focus was set at"):
        """The two checks on a slope and its anchor that need no focus height: the anchor (machine
        x, y) inside the work area, and the fail-safe bound: nowhere in the work area may the
        focus be more than Module gap - 0.5 mm LOWER than at the anchor. Then, even if the stored
        slope were entirely wrong and the bed flat, the laser module's lowest point (the Module
        gap under the focus) would still be 0.5 mm above the work. Returns (drop, allowed, the
        machine x, y of the lowest corner); raises ValueError with the numbers and the two ways out."""
        why = self._bed_plane_outside(at, offset, bounds, what)
        if why:
            raise ValueError(why)
        ox, oy = offset
        plane = (float(record["ax"]), float(record["ay"]), float(at[0]), float(at[1]))
        corners = [(u + ox, v + oy) for u in (bounds[0], bounds[2]) for v in (bounds[1], bounds[3])]
        low, _, low_at, _ = bedplane.focus_range(0.0, plane, corners)
        gap = float(config["module_gap"])
        allowed = max(0.0, gap - bedplane.GAP_MARGIN)
        if -low > allowed + 1e-9:
            raise ValueError("following the bed slope (%s) from LightBurn X%.1f Y%.1f, the focus would be %.2f mm lower at "
                             "LightBurn X%.0f Y%.0f than where it was set. At most %.2f mm lower is allowed anywhere in "
                             "the work area: the Module gap (%g mm) less %g mm, so that the laser module's lowest point "
                             "would still be %g mm above the work even if the stored slope were wrong and the bed "
                             "flat. Set the focus nearer the middle of the bed, so that the drop is shared (Calibrate tab, "
                             "Bed slope: the place the focus is right at), or measure the bed slope again"
                             % (bedplane.slope_text(plane[0], plane[1]), at[0] - ox, at[1] - oy, -low, low_at[0] - ox,
                                low_at[1] - oy, allowed, gap, bedplane.GAP_MARGIN, bedplane.GAP_MARGIN))
        return -low, allowed, low_at

    def _bed_plane_range(self, config, module, record, at, known_at, focus_z, offset, bounds, z_max,
                         what="the place the focus was set at"):
        """The checks on a focus that follows the bed slope, over the whole work area (the four
        corners of the bounds, LightBurn). at: the machine X, Y at which focus_z is the focus;
        known_at: where the bed's own focus (the bed height + the focus offset) is right, the
        stored anchor. Returns dict(plane, low, high, across). Refused, with the numbers:
        - an anchor outside the work area, or a focus that drops more than Module gap - 0.5 mm
          from the anchor to the lowest corner (_bed_plane_drop: what ties the lowest focus to
          the bed, whatever the stored slope says);
        - the highest corner above the Z limit;
        - the lowest corner at or under the module gap: the module's lowest point, that far under
          the focus, would be at or below Z0;
        - the focus, carried along the slope to where the bed's own focus is known, more than
          1 mm under it (flat mode's floor for a focus Z given, _focus_range: the bed slopes too,
          so the floor is taken where the bed's focus is known, not at the lowest corner)."""
        ox, oy = offset
        why = self._bed_plane_outside(known_at, offset, bounds)
        if why:
            raise ValueError(why)
        self._bed_plane_drop(config, record, at, offset, bounds, what)
        plane = (float(record["ax"]), float(record["ay"]), float(at[0]), float(at[1]))
        corners = [(u + ox, v + oy) for u in (bounds[0], bounds[2]) for v in (bounds[1], bounds[3])]
        low, high, low_at, high_at = bedplane.focus_range(focus_z, plane, corners)
        said = "following the bed slope (%s, focus Z%.3f at LightBurn X%.1f Y%.1f)" % (
            bedplane.slope_text(plane[0], plane[1]), focus_z, at[0] - ox, at[1] - oy)
        fix = ("Measure the bed slope again, or untick \"%s\" (Calibrate tab, Bed slope)" % self.BED_PLANE_BOX)
        top = self._z_top(z_max)
        if high > top + 1e-9:
            raise ValueError("%s, the focus would be Z%.3f at LightBurn X%.0f Y%.0f, above the Z limit (Z%g): not set. %s"
                             % (said, high, high_at[0] - ox, high_at[1] - oy, top, fix))
        gap = float(config["module_gap"])
        if not low > gap:
            raise ValueError("%s, the focus would be Z%.3f at LightBurn X%.0f Y%.0f, the lowest corner of the work area: "
                             "the module's lowest point, %g mm under the focus (the Module gap), would be at or below "
                             "Z0. Not set. %s" % (said, low, low_at[0] - ox, low_at[1] - oy, gap, fix))
        if config.get("flat_bed_z") is not None and (module or {}).get("focus_offset") is not None:
            floor, _, why = self._focus_range(config, module, z_max)
            carried = focus_z + plane[0] * (known_at[0] - at[0]) + plane[1] * (known_at[1] - at[1])
            if carried < floor - 1e-9:
                raise ValueError("%s, this focus comes to Z%.3f at LightBurn X%.1f Y%.1f, where the bed's own focus is "
                                 "known. That is lower than a focus may be there (Z%.3f: %s). Not set. %s"
                                 % (said, carried, known_at[0] - ox, known_at[1] - oy, floor, why, fix))
        return dict(plane=plane, low=low, high=high, across=high - low)

    def _flat_plane(self, config, module, focus_z, at, at_words, offset, bounds, z_max):
        """The bed slope a flat mode being set follows: None with "Follow the bed slope" off, else
        dict(plane (ax, ay, x0, y0) for the emitter, low, high, across, text for the description).
        at: the machine X, Y where this mode's focus was measured (a red-dot reading, a Probe
        here), or None: the stored anchor. With the switch on and no slope that can be used, the
        mode is refused and the message names the fix: it is never set flat in silence."""
        if not config.get("bed_plane_follow"):
            return None
        off = "or untick \"%s\" (Calibrate tab, Bed slope)" % self.BED_PLANE_BOX
        if self._mesh_loaded():
            raise ValueError("\"%s\" is switched on and a height map is loaded into the printer, which already lifts "
                             "the head by the bed's shape: the slope would be counted twice. Press Restore print mesh "
                             "(Height map card), %s" % (self.BED_PLANE_BOX, off))
        try:
            record, known_at, known_words = self._bed_plane_usable()
        except ValueError as exception:
            raise ValueError("\"%s\" is switched on, but %s, %s" % (self.BED_PLANE_BOX, str(exception).rstrip("."), off))
        what = "the place the focus was set at"
        if at is None:
            at, at_words = known_at, known_words
        else:
            what = "the place this focus was measured at"
        ox, oy = offset
        out = self._bed_plane_range(config, module, record, at, known_at, focus_z, offset, bounds, z_max, what)
        out["short"] = "%s, %.1f mm across the work area" % (bedplane.slope_text(record["ax"], record["ay"]),
                                                             out["across"])
        out["text"] = ("following the bed slope: %s (Z%.2f to Z%.2f), focus right at LightBurn X%.1f Y%.1f (%s)"
                       % (out["short"], out["low"], out["high"], at[0] - ox, at[1] - oy, at_words))
        return out

    def _bed_plane_preview(self, config, record, at, known_at):
        """Before a slope is used or followed: the same checks as when the mode is set
        (_bed_plane_range), on the bed's own focus with the material thickness last used, as far
        as that can be worked out without asking the printer (the module, the bed height and the
        travel must be known). The anchor and the fail-safe bound (_bed_plane_drop) need no focus
        and are checked whenever the work area is known. Returns the range (dict(across) alone
        without a bed focus), or None when the work area is not known: the mode checks it all
        again when it is set."""
        module = config_module.find_module(config["laser_modules"], config.get("selected_module"))
        limits = getattr(self, "_limits_seen", None)
        if module is None or limits is None or module.get("dx") is None or module.get("dy") is None:
            return None
        lo, hi, z_max = limits
        ox, oy = self._beam_offset(config, module)
        bounds = (lo[0] - ox, lo[1] - oy, hi[0] - ox, hi[1] - oy)
        self._bed_plane_drop(config, record, at, (ox, oy), bounds)
        try:
            focus, _ = self._flat_bed_focus(config)
        except ValueError:
            corners = [(u + ox, v + oy) for u in (bounds[0], bounds[2]) for v in (bounds[1], bounds[3])]
            low, high, _, _ = bedplane.focus_range(0.0, (record["ax"], record["ay"], at[0], at[1]), corners)
            return dict(across=high - low)
        focus += max(0.0, float(config.get("flat_focus_height") or 0.0))
        return self._bed_plane_range(config, module, record, at, known_at, focus, (ox, oy), bounds, z_max)

    def _bed_plane_area(self, config=None, must=True):
        """((ox, oy), bounds): the selected module's beam offset and the work area in LightBurn mm,
        as a flat mode set now would have them, from the travel as last read. Not known (no travel
        read on this connection, or no module with a beam offset): ValueError with must, else
        (offset or None, None)."""
        offset = self._bed_plane_offset(config)
        limits = getattr(self, "_limits_seen", None)
        if offset is None or limits is None:
            if not must:
                return offset, None
            raise ValueError("the work area is not known yet, so the place cannot be checked against it: connect the "
                             "printer and pick the laser module (OctoBurn reads the machine's travel when the printer "
                             "connects, and with Detect)")
        return offset, (limits[0][0] - offset[0], limits[0][1] - offset[1],
                        limits[1][0] - offset[0], limits[1][1] - offset[1])

    def _bed_plane_idle(self, what):
        """Refuse a change of the bed slope while anything could be using the old one."""
        if self._running():
            raise ValueError("a job is running: %s when it has finished" % what)
        self._refuse_while_moving()
        if self._printer.is_printing() or self._printer.is_paused():
            raise ValueError("the printer is busy with a job: %s when it has finished" % what)
        b = self._grbl
        if b is None:
            return
        if b.context is not None and b.context.laser_until is not None:
            raise ValueError("the laser is armed: disarm it first, then %s" % what)
        if getattr(b, "error", None):
            raise ValueError("the bridge holds an alarm: clear it first (Stop in LightBurn, a reconnect, or set the mode "
                             "again), then %s" % what)
        if getattr(b, "job", None) is not None or b.state() != "Idle":
            raise ValueError("LightBurn is running a job or a jog: %s when it is idle" % what)

    def _bed_plane_changed(self, why):
        """The slope Flat mode follows has changed: a flat mode that is set was built on the old
        one, so it is withdrawn, with the arm. With the automatic mode on it is set again by itself."""
        ctx = getattr(self._grbl, "context", None) if self._grbl is not None else None
        if getattr(ctx, "mode", None) == "flat":
            self._bridge_disarm(why)
            return True
        return False

    def _bed_plane_offset(self, config=None):
        """(ox, oy): machine = LightBurn + this, for the selected module; None when it is not known."""
        try:
            config = config or self._checked_loose()
            return self._beam_offset(config, config_module.find_module(config["laser_modules"],
                                                                       config.get("selected_module")))
        except (ValueError, KeyError, TypeError):
            return None

    @staticmethod
    def _bed_plane_summary(record, at, words, offset, bounds):
        """One slope for the page: per 100 mm, the anchor in LightBurn mm, what the fit left over."""
        def lb(point):
            point = bedplane.point(point)
            return None if point is None or offset is None else [round(point[0] - offset[0], 1),
                                                                 round(point[1] - offset[1], 1)]
        across = None
        if bounds is not None and offset is not None:
            corners = [(u + offset[0], v + offset[1]) for u in (bounds[0], bounds[2]) for v in (bounds[1], bounds[3])]
            low, high, _, _ = bedplane.focus_range(0.0, (record["ax"], record["ay"], 0.0, 0.0), corners)
            across = round(high - low, 2)
        readings = [r for r in (record.get("readings") or []) if isinstance(r, dict)]
        return dict(x=round(bedplane.per_100(record["ax"]), 3), y=round(bedplane.per_100(record["ay"]), 3),
                    text=bedplane.slope_text(record["ax"], record["ay"]), anchor=lb(at), anchor_source=words,
                    across=across, n=record.get("n"), n_read=record.get("n_read"), rms=record.get("rms"),
                    worst=record.get("worst"), span=record.get("span"), source=record.get("source"),
                    time=record.get("time"), platform=record.get("platform"), box=record.get("box"),
                    readings=[dict(lb=r.get("lb"), h=r.get("h"), miss=r.get("miss"), used=bool(r.get("used")))
                              for r in readings],
                    left_out=[dict(lb=r.get("lb"), miss=r.get("miss")) for r in readings if not r.get("used")],
                    failed=record.get("failed") or [], stale=None)

    def _bed_plane_status(self):
        """For the Calibrate tab's Bed slope card and the API: follow (the switch), usable (the
        stored slope can be followed now), why (the reason when it cannot), stored and candidate
        (slopes per 100 mm, the anchor in LightBurn mm, the residuals, the date), and the limits
        the card quotes. Reads one small file; asks the printer nothing."""
        data = self._bed_plane_data()
        offset = self._bed_plane_offset()
        limits = getattr(self, "_limits_seen", None)
        bounds = None
        if limits is not None and offset is not None:
            bounds = (limits[0][0] - offset[0], limits[0][1] - offset[1],
                      limits[1][0] - offset[0], limits[1][1] - offset[1])
        stored = candidate = why = None
        if data["stored"] is not None:
            at, words = self._bed_plane_anchor(data)
            stored = self._bed_plane_summary(data["stored"], at, words, offset, bounds)
            stale = self._bed_plane_stale(data["stored"])
            stored["stale"] = machine_frame.sentence(stale) if stale else None
        if data["candidate"] is not None:
            c = data["candidate"]
            given = bedplane.point(c.get("anchor"))
            kept = self._bed_plane_anchor(dict(stored=c, anchor=data["anchor"]))
            at, words = (given, "given with the measurement") if given is not None else kept
            candidate = self._bed_plane_summary(c, at, words, offset, bounds)
        try:
            record, at, _ = self._bed_plane_usable(data)
            # and what a mode set now would refuse it for: a place outside the work area, a drop past the bound
            self._bed_plane_preview(self._checked_loose(), record, at, at)
            usable = True
        except ValueError as exception:
            usable, why = False, machine_frame.sentence(exception)
        # the place on record where the focus is right (with or without a stored slope), in LightBurn mm
        anchor = None
        if data["anchor"] is not None and offset is not None:
            place = bedplane.point(data["anchor"]["at"])
            anchor = dict(at=[round(place[0] - offset[0], 1), round(place[1] - offset[1], 1)],
                          source=str(data["anchor"].get("source") or "given"), time=data["anchor"].get("time"))
        return dict(follow=bool(self._settings.get_boolean(["bed_plane_follow"])), usable=usable, why=why,
                    stored=stored, candidate=candidate, anchor=anchor,
                    bounds=None if bounds is None else [round(v, 1) for v in bounds],
                    limits=dict(slope=bedplane.SLOPE_LIMIT, rms=bedplane.RMS_LIMIT, reject=bedplane.REJECT_MM,
                                readings=bedplane.MIN_READINGS, span=bedplane.MIN_SPAN,
                                grid=list(bedplane.GRID_RANGE), grid_default=bedplane.GRID_DEFAULT, z=DOT_MAP_Z,
                                gap_margin=bedplane.GAP_MARGIN, drop=self._bed_plane_drop_allowed()))

    def _bed_plane_drop_allowed(self):
        """How far the focus may drop from the anchor anywhere in the work area (Module gap - 0.5 mm), for
        the card; None when the Module gap cannot be read as a number."""
        gap = self._setting_number("module_gap")
        return None if gap is None else round(max(0.0, gap - bedplane.GAP_MARGIN), 3)

    def _bed_plane_stamp(self, before):
        """Mark a slope, a candidate and an anchor that do not say which frame they were made in
        with the frame recorded until now (_frame_stamp). True when anything was marked."""
        raw = self._bed_plane_raw()
        marked = False
        for key in ("stored", "candidate", "anchor"):
            part = raw.get(key)
            if isinstance(part, dict) and machine_frame.clean(part.get("frame")) is None:
                raw[key] = dict(part, frame=list(before))
                marked = True
        if marked:
            self._save_json(BED_PLANE_FILE, raw, must=True)
        return marked

    @staticmethod
    def _bed_plane_place(value, what, offset, bounds=None):
        """An anchor from a request, [x, y] in LightBurn mm, as machine [x, y]: two numbers, inside
        the work area when it is known."""
        x, y = checks.numbers(value, what, -XY_BOX, XY_BOX, count=2, unit="mm")
        if bounds is not None and not (bounds[0] <= x <= bounds[2] and bounds[1] <= y <= bounds[3]):
            raise ValueError("%s is LightBurn X%g Y%g, outside the work area (X%g to X%g, Y%g to Y%g)"
                             % (what, x, y, bounds[0], bounds[2], bounds[1], bounds[3]))
        return [round(x + offset[0], 3), round(y + offset[1], 3)]

    def _api_bed_plane_measure(self, data):
        """Measure the bed's slope with the red dot (_bed_plane_measure), and its last word to the
        page, like the red-dot map's: the page shows "Working" from the first progress message."""
        self._dot_map_said = False
        try:
            out = self._bed_plane_measure(data or {})
        except Exception as exception:
            if self._dot_map_said:
                stopped = "was stopped" in str(exception)
                self._plugin_manager.send_plugin_message(self._identifier, dict(
                    type="aborted" if stopped else "failed", mode="bed_plane",
                    message="Bed slope %s: %s" % ("stopped" if stopped else "not measured", exception)))
            raise
        self._plugin_manager.send_plugin_message(self._identifier, dict(
            type="done", mode="bed_plane", message="Bed slope measured: %s. Not used yet." % out["candidate"]["text"]))
        return out

    def _bed_plane_measure(self, data):
        """The bed's slope from red-dot readings on a flat sheet of even thickness: nx by ny
        readings (3 by 3 unless given, up to 5 by 5) over the LightBurn box x0, y0, x1, y1, all
        from one head height (z: Z100 plus what is on the bed unless given, never lower), then a
        plane through them (bedplane.fit: a reading more than 0.5 mm off the others is left out
        and named). clear: true says the sheet covers the area and nothing else is on the bed.
        anchor: [x, y] in LightBurn mm, where the focus is known to be right (optional; else the
        place a focus ladder last proved, else the middle of the readings).

        No laser: M5 before every move, and the red dot is a pointer. The head never goes below z,
        which is checked against the module gap and the Tallest object before anything moves
        (_dot_clearance), as is every place the head must stand. The result is a CANDIDATE:
        nothing follows it until bed_plane_use. Refused, with the reason and nothing stored: fewer
        than 6 good readings, readings that span less than 100 mm either way, a slope beyond
        1 mm per 100 mm, more than 0.3 mm rms left over."""
        if data.get("clear") is not True:
            raise ValueError("lay a flat, matt sheet of even thickness on the bed (card, plywood, a board: the bare "
                             "slatted platform is a poor target for the red dot), take everything else off the bed, "
                             "then tick \"%s\" (Calibrate tab, Bed slope)" % self.BED_PLANE_CLEAR_BOX)
        config, model, ctx = self._closeup_setup()
        dm = self._dot_model()
        if dm is None:
            raise ValueError("calibrate the red dot first: Calibrate tab, Close-up camera and red dot, step 4")
        platform = ctx.get("platform", 0.0)
        self._dot_platform_check(platform)
        if self._mesh_loaded():
            raise ValueError("a height map is loaded into the printer, so the head already follows it and the readings "
                             "would not show the bed's own slope: press Restore print mesh first (Height map card)")
        x0, y0, x1, y1 = (_number(data, k, -XY_BOX, XY_BOX) for k in ("x0", "y0", "x1", "y1"))
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        low, high = bedplane.GRID_RANGE
        nx = _number(data, "nx", low, high, default=bedplane.GRID_DEFAULT, whole=True, unit="readings")
        ny = _number(data, "ny", low, high, default=bedplane.GRID_DEFAULT, whole=True, unit="readings")
        z = self._dot_z(data, ctx, DOT_MAP_Z + platform)
        targets = bedplane.grid(x0, y0, x1, y1, nx, ny)
        o = ctx["o"]
        lo, hi = ctx["limits"]
        bounds = (lo[0] - o[0], lo[1] - o[1], hi[0] - o[0], hi[1] - o[1])
        if x0 < bounds[0] or x1 > bounds[2] or y0 < bounds[1] or y1 > bounds[3]:
            raise ValueError("the area LightBurn X%g to X%g, Y%g to Y%g is outside the work area (X%g to X%g, Y%g to Y%g)"
                             % (x0, x1, y0, y1, bounds[0], bounds[2], bounds[1], bounds[3]))
        # where the head must stand for each reading (the dot lands to one side of it): checked before anything moves
        dx, dy = self._dot_ray_offset(dm, z, 0.0)
        for lx, ly in targets:
            hx, hy = lx + o[0] - dx, ly + o[1] - dy
            if not (lo[0] <= hx <= hi[0] and lo[1] <= hy <= hi[1]):
                raise ValueError("the reading at LightBurn X%g Y%g needs the head at X%.1f Y%.1f, past its travel (X%g "
                                 "to X%g, Y%g to Y%g): from Z%g the red dot lands %.0f mm to the left of the head, so "
                                 "keep the area inside LightBurn X%.0f to X%.0f, Y%.0f to Y%.0f"
                                 % (lx, ly, hx, hy, lo[0], hi[0], lo[1], hi[1], z, -dx, lo[0] + dx - o[0],
                                    hi[0] + dx - o[0], lo[1] + dy - o[1], hi[1] + dy - o[1]))
        anchor = None
        if data.get("anchor") is not None:
            anchor = self._bed_plane_place(data.get("anchor"), "anchor (where the focus is right)", o, bounds)
        self._dot_clearance(ctx, z, "The bed slope measurement")   # every reading is taken, and the bed crossed, at this height
        self._log_line("Bed slope: %d red-dot readings over LightBurn X%g to X%g, Y%g to Y%g. The head reads from Z%g "
                       "and goes no lower. No laser." % (len(targets), x0, x1, y0, y1, z))
        try:
            readings, failed = self._dot_grid(config, ctx, model, dm, targets, z, "the bed slope measurement",
                                              "measuring the bed slope with the red dot", "bed_plane",
                                              "Bed slope: reading")
            if len(readings) < bedplane.MIN_READINGS:
                raise ValueError("only %d of %d red-dot readings worked (%s): a slope needs at least %d"
                                 % (len(readings), len(targets), failed[0]["why"] if failed else "", bedplane.MIN_READINGS))
            # the surface's height in the machine's own frame: without the bed map's term, which holds a slope already
            rows = [dict(x=round(float(r["dot_b"][0]), 3), y=round(float(r["dot_b"][1]), 3),
                         h=round(float(r["h"]) - float(r.get("lift") or 0.0), 4), lb=r["lb"],
                         seconds=r.get("seconds")) for r in readings]
            found = bedplane.fit(rows)
            bedplane.check(found)
        except ValueError as exception:
            # where the head is: only said to have moved when a move was sent (_dot_go). A refusal before
            # that (the door, a work origin) leaves it where it was, which may be at focus height
            raise ValueError("%s. No bed slope was stored. %s" % (
                str(exception).rstrip("."),
                "The laser stayed off, and the head is where it stopped, no lower than Z%g" % z if ctx.get("moved") else
                "The laser stayed off and the head has not moved"))
        candidate = dict(ax=found["ax"], ay=found["ay"], centre=found["centre"], anchor=anchor, n=found["n"],
                         n_read=len(targets), rms=found["rms"], worst=found["worst"], span=found["span"],
                         source="red dot", time=time.time(), readings=found["readings"], failed=failed,
                         frame=ctx.get("frame"), platform=platform, offset=[o[0], o[1]], z=z,
                         box=[x0, y0, x1, y1], grid=[nx, ny])
        raw = self._bed_plane_raw()
        raw["candidate"] = candidate
        self._save_json(BED_PLANE_FILE, raw, must=True)
        left_out = [r for r in found["readings"] if not r["used"]]
        self._log_line("Bed slope measured: %s from %d of %d readings, which are %.2f mm off it on average (%.2f at the worst)%s. "
                       "It is a candidate: press Use this slope (Calibrate tab, Bed slope) to store it."
                       % (bedplane.slope_text(found["ax"], found["ay"]), found["n"], len(targets), found["rms"],
                          found["worst"], "" if not left_out else "; left out: " + ", ".join(
                              "LightBurn X%g Y%g (%+.2f mm)" % (r["lb"][0], r["lb"][1], r["miss"]) for r in left_out)))
        status = self._bed_plane_status()
        return dict(ok=True, candidate=status["candidate"], bed_plane=status, failed=failed, z=z,
                    seconds=[r.get("seconds") for r in rows])

    def _bed_plane_after(self, raw, record):
        """(machine x, y) of the anchor that `record` would have once it is the stored slope of the
        file contents `raw`, or None."""
        anchor = raw.get("anchor") if isinstance(raw.get("anchor"), dict) else None
        if anchor is not None and bedplane.point(anchor.get("at")) is None:
            anchor = None
        return self._bed_plane_anchor(dict(stored=record, anchor=anchor))[0]

    def _api_bed_plane_use(self, data):
        """The measured candidate becomes the stored bed slope. confirm: true is required. With
        "Follow the bed slope" on, the slope is checked over the work area first, as when the mode
        is set, and a flat mode that is set is withdrawn (with the arm) so that the next one is
        built on the new slope. Refused while the laser is armed or anything runs. Moves nothing."""
        data = data or {}
        candidate = self._bed_plane_data()["candidate"]
        if candidate is None:
            raise ValueError("there is no measured bed slope to use: measure it first (Calibrate tab, Bed slope)")
        why = self._bed_plane_stale(candidate)
        if why:
            raise ValueError(why)
        if data.get("confirm") is not True:
            raise ValueError("not stored: this makes %s the bed slope that Flat mode follows when \"%s\" is on, so it "
                             "has to be confirmed: press Use this slope and answer OK"
                             % (bedplane.slope_text(candidate["ax"], candidate["ay"]), self.BED_PLANE_BOX))
        self._bed_plane_idle("use the new bed slope")
        config = self._checked_loose()
        offset, bounds = self._bed_plane_area(config)
        raw = self._bed_plane_raw()
        raw["stored"], raw["candidate"] = candidate, None
        if bedplane.point(candidate.get("anchor")) is not None:
            raw["anchor"] = dict(at=list(candidate["anchor"]), source="given with the measurement",
                                 time=time.time(), frame=candidate.get("frame"))
        at = self._bed_plane_after(raw, candidate)
        why = self._bed_plane_outside(at, offset, bounds)
        if why:
            raise ValueError("not stored: %s" % why)
        follow = bool(self._settings.get_boolean(["bed_plane_follow"]))
        if follow:
            self._bed_plane_preview(config, candidate, at, at)
        self._save_json(BED_PLANE_FILE, raw, must=True)
        self._log_line("Bed slope stored: %s (%s)." % (bedplane.slope_text(candidate["ax"], candidate["ay"]),
                                                      "Flat mode follows it" if follow else
                                                      "not followed: \"%s\" is off" % self.BED_PLANE_BOX))
        withdrawn = follow and self._bed_plane_changed("the bed slope changed, so the focus is worked out again")
        return dict(ok=True, withdrawn=bool(withdrawn), bed_plane=self._bed_plane_status())

    def _api_bed_plane_discard(self, data):
        """Drop the measured candidate. The stored slope, if any, stays as it is. Moves nothing."""
        raw = self._bed_plane_raw()
        had = raw.get("candidate") is not None
        raw["candidate"] = None
        if had:
            self._save_json(BED_PLANE_FILE, raw, must=True)
            self._log_line("Bed slope: the measured candidate was discarded.")
        return dict(ok=True, discarded=had, bed_plane=self._bed_plane_status())

    def _api_bed_plane_follow(self, data):
        """"Follow the bed slope" in Flat mode, from its box on the Calibrate tab. on: true needs a
        stored slope that can be used now (not one from before the machine's travel changed) and
        confirm: true, and is checked over the work area as when the mode is set. Saved as the
        setting bed_plane_follow. A flat mode that is set is withdrawn, with the arm: the slope a
        mode follows is fixed when it is set, so the next one is built with (or without) it.
        Refused while the laser is armed or anything runs. Moves nothing."""
        data = data or {}
        on = checks.boolean(data.get("on"), "\"%s\"" % self.BED_PLANE_BOX)
        before = bool(self._settings.get_boolean(["bed_plane_follow"]))
        if on:
            if self._mesh_loaded():
                raise ValueError("not switched on: a height map is loaded into the printer, which already lifts the head "
                                 "by the bed's shape, so the bed's slope would be counted twice. Press Restore print "
                                 "mesh first (Height map card)")
            try:
                record, at, _ = self._bed_plane_usable()
                found = self._bed_plane_preview(self._checked_loose(), record, at, at)
            except ValueError as exception:
                raise ValueError("not switched on: %s" % exception)
            if data.get("confirm") is not True:
                raise ValueError("not switched on: with it on, the head's height changes during every Flat job (%s%s), "
                                 "so it has to be confirmed: tick \"%s\" and answer OK"
                                 % (bedplane.slope_text(record["ax"], record["ay"]),
                                    "" if found is None else ", %.1f mm across the work area" % found["across"],
                                    self.BED_PLANE_BOX))
        self._bed_plane_idle("switch \"%s\"" % self.BED_PLANE_BOX)
        self._store(dict(bed_plane_follow=on))
        withdrawn = False
        if before != on:
            self._log_line("Flat mode follows the bed slope from the next time the mode is set." if on else
                           "Flat mode no longer follows the bed slope: one focus height over the whole bed.")
            withdrawn = self._bed_plane_changed("\"%s\" was switched %s, so the focus is worked out again"
                                                % (self.BED_PLANE_BOX, "on" if on else "off"))
        return dict(ok=True, follow=on, withdrawn=bool(withdrawn), bed_plane=self._bed_plane_status())

    def _api_bed_plane_set(self, data):
        """Store a bed slope known from elsewhere: ax, ay in mm per 100 mm (each within +/-0.5), and
        anchor, [x, y] in LightBurn mm, where the focus is right (needed unless a place is already
        on record: a focus ladder's, or an earlier anchor). The place, given or on record, must lie
        inside the work area, so this is refused until the machine's travel has been read on this
        connection. confirm: true is required. It becomes the stored slope at once, with no
        candidate; the rest is as bed_plane_use."""
        data = data or {}
        limit = bedplane.SLOPE_LIMIT
        ax = _number(data, "ax", -limit, limit, unit="mm per 100 mm", what="ax (the slope in X)") / 100.0
        ay = _number(data, "ay", -limit, limit, unit="mm per 100 mm", what="ay (the slope in Y)") / 100.0
        config = self._checked_loose()
        offset, bounds = self._bed_plane_area(config)       # refused until the travel is read: the place must be checked
        frame = self._bed_plane_frame()
        raw = self._bed_plane_raw()
        record = dict(ax=ax, ay=ay, centre=None, anchor=None, n=0, n_read=0, rms=None, worst=None, span=None,
                      source="typed", time=time.time(), readings=[], frame=frame, platform=self._platform(config))
        if data.get("anchor") is not None:
            raw["anchor"] = dict(at=self._bed_plane_place(data.get("anchor"), "anchor (where the focus is right)",
                                                          offset, bounds),
                                 source="given with the slope", time=time.time(), frame=frame)
        at = self._bed_plane_after(raw, record)
        if at is None:
            raise ValueError("say where the focus is right: anchor, [x, y] in LightBurn mm (the place the focus was set "
                             "or proven, for example a focus ladder's)")
        why = self._bed_plane_outside(at, offset, bounds)
        if why:
            raise ValueError("not stored: %s" % why)
        if data.get("confirm") is not True:
            raise ValueError("not stored: this makes %s the bed slope that Flat mode follows when \"%s\" is on, so it "
                             "has to be confirmed: send it again with confirm set to true"
                             % (bedplane.slope_text(ax, ay), self.BED_PLANE_BOX))
        self._bed_plane_idle("store the bed slope")
        follow = bool(self._settings.get_boolean(["bed_plane_follow"]))
        if follow:
            self._bed_plane_preview(config, record, at, at)
        raw["stored"] = record
        self._save_json(BED_PLANE_FILE, raw, must=True)
        self._log_line("Bed slope stored as typed: %s." % bedplane.slope_text(ax, ay))
        withdrawn = follow and self._bed_plane_changed("the bed slope changed, so the focus is worked out again")
        return dict(ok=True, withdrawn=bool(withdrawn), bed_plane=self._bed_plane_status())

    def _api_bed_plane_anchor(self, data):
        """Say where the focus is right: x, y in LightBurn mm, inside the work area (so it is
        refused until the machine's travel has been read on this connection). The stored slope is
        followed from there; with no slope stored the place is kept for the next one. For a focus
        that was set before OctoBurn kept its place, or by other means than the focus ladder.
        confirm: true is required. With "Follow the bed slope" on it is checked like a mode being
        set (the fail-safe bound depends on the place), and a flat mode that is set is withdrawn.
        Refused while the laser is armed or anything runs. Moves nothing."""
        data = data or {}
        config = self._checked_loose()
        offset, bounds = self._bed_plane_area(config)
        x = _number(data, "x", bounds[0], bounds[2], what="x (where the focus is right, LightBurn; inside the work area)")
        y = _number(data, "y", bounds[1], bounds[3], what="y (where the focus is right, LightBurn; inside the work area)")
        at = [round(x + offset[0], 3), round(y + offset[1], 3)]
        files = self._bed_plane_data()
        record = files["stored"]
        follow = bool(self._settings.get_boolean(["bed_plane_follow"]))
        if follow and record is not None and self._bed_plane_stale(record) is None:
            self._bed_plane_preview(config, record, at, at)
        if data.get("confirm") is not True:
            raise ValueError("not changed: this tells OctoBurn that the focus you set is right at LightBurn X%g Y%g, and "
                             "the bed slope is followed from there, so it has to be confirmed: press Set this place and "
                             "answer OK" % (x, y))
        self._bed_plane_idle("change the place the focus is right at")
        raw = self._bed_plane_raw()
        raw["anchor"] = dict(at=at, source="given by you", time=time.time(), frame=self._bed_plane_frame())
        self._save_json(BED_PLANE_FILE, raw, must=True)
        self._log_line("Bed slope: the focus is taken as right at LightBurn X%g Y%g (given by you)." % (x, y))
        withdrawn = follow and self._bed_plane_changed("the place the focus is right at changed, so the focus is worked "
                                                       "out again")
        return dict(ok=True, withdrawn=bool(withdrawn), bed_plane=self._bed_plane_status())

    # -- the touchscreen link (screenlink.py) --------------------------------------------------------
    #
    # The touchscreen keeps its own focus height, work origin and camera calibration. These read
    # them, lay them beside OctoBurn's, and can write OctoBurn's camera calibration to the
    # touchscreen. Nothing here moves the head, switches the laser or sends a line to the printer:
    # the requests go to the touchscreen's HTTP server only, and only the ones screenlink.ALLOWED
    # lists. Nothing is asked of the touchscreen until the owner presses a button.

    SCREEN_ACCEPT_S = screenlink.ACCEPT_S
    SCREEN_POLL_S = screenlink.POLL_S

    def _screen_client(self):
        return screenlink.ScreenClient(self._settings.get(["headcam_url"]))

    def _screen_store(self):
        return screenlink.TokenStore(os.path.join(self.get_plugin_data_folder(), screenlink.TOKEN_FILE))

    def _screen_folder(self):
        return os.path.join(self.get_plugin_data_folder(), screenlink.BACKUP_DIR)

    def _screen_idle(self, what):
        """A session shows on the touchscreen (it leaves the page it was on), and a write changes
        what Luban will use: neither while anything runs."""
        if self._running():
            raise ValueError("a job is running: %s when it has finished" % what)
        if self._printer.is_printing() or self._printer.is_paused():
            raise ValueError("the printer is busy with a job: %s when it has finished" % what)
        b = self._grbl
        if b is not None and (getattr(b, "job", None) is not None or b.state() != "Idle"):
            raise ValueError("LightBurn is running a job or a jog: %s when it is idle" % what)

    def _screen_own(self):
        """OctoBurn's side of the comparison, from what it already holds: no serial line."""
        own = dict(homed=bool(self._homed), door=self._door_known(), focus=None, module=None,
                   dot=bool(self._read_json(os.path.join(CLOSEUP_DIR, DOT_MODEL_FILE))))
        try:
            config = self._checked_loose()
        except ValueError as exception:
            own["focus_why"] = str(exception)
            return own
        name = config.get("selected_module")
        module = next((m for m in config["laser_modules"] if m["name"] == name), None)
        own["module"] = name or None
        if module is None:
            own["focus_why"] = "no laser module is picked (Calibrate tab, Laser module)"
        elif config.get("flat_bed_z") is None:
            own["focus_why"] = "the Bed height is not set (Settings > OctoBurn)"
        elif module.get("focus_offset") is None:
            own["focus_why"] = "the %s's focus offset is not set (Calibrate tab, Focus offset)" % name
        else:
            own["focus"] = float(config["flat_bed_z"]) + float(module["focus_offset"])
            own["focus_from"] = "bed height %g + %s focus offset %g" % (config["flat_bed_z"], name, module["focus_offset"])
        return own

    def _screen_preview(self, screen):
        """OctoBurn's camera calibration as the touchscreen stores one, beside what the touchscreen
        holds (screen: screenlink.read_calibration's answer). Never raises for what is missing on
        OctoBurn's side: the answer then holds "error", a sentence, and no points."""
        out = dict(screen=screenlink.as_lists(screen), octoburn=None, differences=None, worst_px=None, worst_mm=None,
                   note=None, error=None, machine=None, pose=None, tolerance_mm=screenlink.CAMERA_TOLERANCE,
                   screen_text="stored" if screen is not None else "none stored", octoburn_text="no calibration in use",
                   backups=[dict(name=b["name"], time=b["time"], why=b["why"], restorable=b["calibration"] is not None)
                            for b in screenlink.backups(self._screen_folder())])
        try:
            model = self._closeup_model()
            if model is None:
                broken = self._damaged.get(os.path.join(CLOSEUP_DIR, CAMERA_MODEL_FILE))
                raise ValueError(broken or "OctoBurn has no camera calibration in use: calibrate the close-up camera "
                                           "first (Calibrate tab, Close-up camera and red dot)")
            out["octoburn_text"] = "in use since %s" % time.strftime("%Y-%m-%d", time.localtime(
                self._closeup_model_since() or model.created))
            self._frame_guard()
            self._frame_file_guard(model.frame, "the close-up camera was calibrated",
                                   "Calibrate the camera again (Calibrate tab, Close-up camera and red dot)")
            bed = self._settings.get(["flat_bed_z"])
            if bed is None or bed == "":
                raise ValueError("the Bed height is not set (Settings > OctoBurn), so the camera's height above the "
                                 "bed is not known")
            machine = screenlink.machine_model(self._screen_store().load().get("series"))
            if machine is None:
                raise ValueError("which Snapmaker this is has not been read from the touchscreen yet: press Read the "
                                 "touchscreen and accept the request on its screen")
            pose = screenlink.PHOTO_POSE[machine]
            d_bed = self._d_bed(float(bed), 0.0, model)          # the bare bed: what the touchscreen calibrates on
            out.update(machine=machine, pose=list(pose))
            out["note"] = screenlink.height_note(model, pose, d_bed)
            corners, own = (screen or {}).get("corners"), None
            if corners:
                try:
                    own = dict(points=screenlink.own_points(model, pose, corners, d_bed), corners=corners)
                except ValueError:
                    out["note"] = " ".join(filter(None, [
                        "The touchscreen's corners are not all in its photo, so its calibration cannot be right; "
                        "OctoBurn's is worked out for a square under the camera instead.", out["note"]]))
            if own is None:
                corners = screenlink.default_corners(pose, model, screenlink.SQUARE[machine])
                own = dict(points=screenlink.own_points(model, pose, corners, d_bed), corners=corners)
            elif screen is not None:
                diffs = screenlink.differences(model, pose, screen, own, d_bed)
                out.update(differences=diffs, worst_px=max(d["px_off"] for d in diffs),
                           worst_mm=max(d["mm_off"] for d in diffs))
            out["octoburn"] = screenlink.as_lists(own)
        except ValueError as exception:
            out["error"] = str(exception)
        return out

    def _screen_wait_run(self, link, record):
        try:
            state, status = link.wait(self.SCREEN_ACCEPT_S, self.SCREEN_POLL_S, stop=lambda: record.get("stop"))
            if state == "granted":
                link.close()
            record.update(state=state, status=status, time=time.time())
        except Exception as exception:                       # noqa: BLE001
            if not isinstance(exception, screenlink.ScreenError):
                self._logger.exception("the touchscreen link's wait failed")
            record.update(state="error", message=str(exception), time=time.time())

    def _screen_session(self):
        """(state, status, message). state: "linked" with the touchscreen's status; "waiting" while
        a request is on the touchscreen for someone to accept; "refused" once after one was not
        accepted. A request that waits is polled by a thread, because the touchscreen drops one
        it has not heard from for 5 s."""
        with self._screen_lock:
            record = self._screen_wait
            if record is not None and record["thread"].is_alive():
                left = max(0.0, record["until"] - time.time())
                return "waiting", None, ("Accept the request on the touchscreen now: it shows a prompt. Waiting %d s "
                                         "more." % round(left))
            self._screen_wait = None
            if record is not None and time.time() - record.get("time", 0.0) < 30.0:
                if record["state"] == "granted":
                    self._log_line("Touchscreen link: the request was accepted on the touchscreen.")
                    return "linked", record["status"], None
                if record["state"] == "error":
                    raise ValueError(record["message"])
                return "refused", None, ("The request was not accepted on the touchscreen (refused there, or not "
                                         "answered in %d s). Press Read the touchscreen to ask again."
                                         % round(self.SCREEN_ACCEPT_S))
            link = screenlink.Link(self._screen_client(), self._screen_store())
            state, status = link.open()
            if state == "gone":                                  # dropped between the two requests: ask once more
                state, status = link.open()
            if state == "granted":
                link.close()
                return "linked", status, None
            if state != "pending":
                raise ValueError("the touchscreen dropped the request at once: try again")
            record = dict(state="waiting", until=time.time() + self.SCREEN_ACCEPT_S)
            record["thread"] = threading.Thread(target=self._screen_wait_run, args=(link, record),
                                                name="laserheightprobe-screenlink", daemon=True)
            self._screen_wait = record
            record["thread"].start()
            self._log_line("Touchscreen link: asked the touchscreen for a session; it must be accepted on its screen.")
            return "waiting", None, ("Accept the request on the touchscreen now: it shows a prompt. Waiting up to "
                                     "%d s." % round(self.SCREEN_ACCEPT_S))

    def _api_screen_read(self, data):
        """Read what the touchscreen keeps and compare it with OctoBurn's own: rows of value,
        touchscreen, OctoBurn, verdict. The first time (and whenever the touchscreen has forgotten
        the token) the answer is state "waiting": someone must accept the request on the
        touchscreen, and the page asks again until it is "linked". Moves nothing."""
        self._screen_idle("read the touchscreen")
        client = self._screen_client()
        screen = screenlink.read_calibration(client)             # needs no session: also proves the address
        state, status, message = self._screen_session()
        preview = self._screen_preview(screen)
        return dict(ok=True, state=state, message=message, time=time.time(),
                    rows=screenlink.compare(status, preview, self._screen_own()), preview=preview)

    def _api_screen_calib_preview(self, data):
        """The touchscreen's camera calibration, OctoBurn's worked out the same way, and how far
        apart they are per corner (pixels, and millimetres at the bed). Reads only."""
        return dict(ok=True, preview=self._screen_preview(screenlink.read_calibration(self._screen_client())))

    def _api_screen_calib_push(self, data):
        """Write OctoBurn's camera calibration to the touchscreen, for Luban's camera capture. The
        touchscreen's own is saved first (the data folder, under the time), then OctoBurn's is
        written, read back and compared. Only with confirm: true; never by itself."""
        if data.get("confirm") is not True:
            raise ValueError("this replaces the camera calibration the touchscreen holds: send confirm: true")
        self._screen_idle("push the camera calibration")
        client = self._screen_client()
        screen = screenlink.read_calibration(client)
        preview = self._screen_preview(screen)
        if preview["error"]:
            raise ValueError(preview["error"])
        try:
            backup = screenlink.save_backup(self._screen_folder(), screen, "before a push")
        except Exception as exception:                       # noqa: BLE001
            raise ValueError("the touchscreen's own calibration could not be saved first (%s): nothing was sent"
                             % exception)
        own = screenlink.clean_calibration(preview["octoburn"])
        now = screenlink.write_calibration(client, own)
        self._log_line("Touchscreen link: OctoBurn's camera calibration was written to the touchscreen and read back. "
                       "What it held before is saved as %s." % backup)
        return dict(ok=True, backup=backup, restorable=screen is not None, preview=self._screen_preview(now))

    def _api_screen_calib_restore(self, data):
        """Write a saved calibration back to the touchscreen: the named one (name), else the
        newest. What the touchscreen holds now is saved first, so a restore can itself be undone.
        Only with confirm: true."""
        if data.get("confirm") is not True:
            raise ValueError("this replaces the camera calibration the touchscreen holds: send confirm: true")
        self._screen_idle("restore the touchscreen's camera calibration")
        name = data.get("name")
        if name is not None and not isinstance(name, str):
            raise ValueError("name must be the name of a saved calibration")
        folder = self._screen_folder()
        name, saved = screenlink.load_backup(folder, name)
        client = self._screen_client()
        screen = screenlink.read_calibration(client)
        if screen is not None and screenlink.same_calibration(screen, saved):
            return dict(ok=True, restored=name, changed=False, backup=None, preview=self._screen_preview(screen))
        try:
            backup = screenlink.save_backup(folder, screen, "before a restore")
        except Exception as exception:                       # noqa: BLE001
            raise ValueError("what the touchscreen holds now could not be saved first (%s): nothing was sent" % exception)
        now = screenlink.write_calibration(client, saved)
        self._log_line("Touchscreen link: the saved camera calibration %s was written back to the touchscreen and read "
                       "back. What it held before is saved as %s." % (name, backup))
        return dict(ok=True, restored=name, changed=True, backup=backup, preview=self._screen_preview(now))

    def _bed_plane_proven(self, at, source):
        """The focus was just proven at machine (x, y) with the slope not followed (a focus
        ladder's thinnest line): that place is the anchor from now on."""
        raw = self._bed_plane_raw()
        raw["anchor"] = dict(at=[round(at[0], 3), round(at[1], 3)], source=source, time=time.time(),
                             frame=self._bed_plane_frame())
        self._save_json(BED_PLANE_FILE, raw, must=True)

    def _bed_plane_anchor_back(self, anchor):
        """Put back the anchor a focus ladder replaced (None: there was none)."""
        raw = self._bed_plane_raw()
        if anchor is None:
            raw.pop("anchor", None)
        else:
            raw["anchor"] = anchor
        self._save_json(BED_PLANE_FILE, raw, must=True)

    @octoprint.plugin.BlueprintPlugin.route("/closeup_calib/<session>/<int:n>.jpg", methods=["GET"])
    def closeup_calib_photo(self, session, n):
        """One photo of a calibration session. Needs the VIEW permission. A name that is not a
        session's, or a photo that is not there, is a 404."""
        if not self._allowed("VIEW"):
            return flask.abort(403)
        try:
            n = int(n)
            if not 0 <= n <= 999:
                raise ValueError("no such photo")
            path = self._calib_path(session, "%03d.jpg" % n)
            with open(path, "rb") as handle:
                jpeg = handle.read()
        except (ValueError, TypeError, OSError):
            return flask.abort(404)
        return flask.Response(jpeg, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})

    @staticmethod
    def _session_name(session, what):
        """session, if it is a session's name and nothing else (checked before any path is built)."""
        if not isinstance(session, str) or not SESSION_NAME.fullmatch(session):
            raise ValueError("%r is not a %s session" % (session, what))
        return session

    def _calib_path(self, session, name=""):
        self._session_name(session, "calibration")
        return os.path.join(self.get_plugin_data_folder(), CLOSEUP_DIR, "calib", session, name)

    def _calib_session(self, data, stage):
        """The session named in data (checked), else the newest one of that stage."""
        session = str((data or {}).get("session") or "")
        if session:
            self._calib_path(session)                        # refuses anything but a session name
            return session
        newest = self._calib_sessions().get(stage)
        if not newest:
            raise ValueError("no %s photos yet: take them first" % ("board" if stage == "board" else "cross"))
        return newest

    def _calib_sessions(self):
        """The newest board and cross sessions on disk."""
        root = os.path.join(self.get_plugin_data_folder(), CLOSEUP_DIR, "calib")
        found = {}
        try:
            names = sorted(os.listdir(root), reverse=True)
        except OSError:
            return found
        for name in names:
            if not SESSION_NAME.fullmatch(name):
                continue
            info = self._read_json(os.path.join(CLOSEUP_DIR, "calib", name, "poses.json"))
            stage = (info or {}).get("stage")
            if stage in ("board", "cross") and stage not in found:
                found[stage] = name
            if len(found) == 2:
                break
        return found

    def _calib_photos(self, session):
        """What the tab shows of the newest board photos, and fills its form from after a reload:
        which board they are of, the thickness given for it, when they were taken, and how that
        board is solved unless asked otherwise. None with no board photos."""
        from . import calib_solve
        info = self._read_json(os.path.join(CLOSEUP_DIR, "calib", session, "poses.json")) if session else None
        if not info:
            return None
        board = info.get("board") or "a4"
        try:
            taken = time.mktime(time.strptime(session, "%Y%m%d-%H%M%S"))
        except ValueError:
            taken = None
        return dict(session=session, board=board, paper_h=info.get("paper_h", 0.0), time=taken,
                    photos=len(info.get("poses") or []), defaults=calib_solve.solve_defaults(board))

    def _calib_candidate(self):
        """The candidate for the tab: the kept reports of its steps, where it puts the camera,
        the head heights it covers, and what all that comes to in plain words (summary)."""
        from . import calib_solve
        candidate = self._read_json(os.path.join(CLOSEUP_DIR, "camera_model_candidate.json"))
        if not candidate:
            return None
        reports = self._read_json(os.path.join(CLOSEUP_DIR, "camera_model_candidate_report.json")) or {}
        z_range = candidate.get("z_range")
        try:
            summary = calib_solve.summary(reports.get("board"), reports.get("cross"), z_range)
        except Exception:                                    # noqa: BLE001 - a report from another version: the
            self._logger.exception("the candidate calibration's report could not be put in words")   # status still answers
            summary = None
        # crosses photographed before the board: lined up with the laser as it was then
        sessions = [(reports.get(stage) or {}).get("session") for stage in ("board", "cross")]
        older = bool(sessions[0] and sessions[1] and sessions[1] < sessions[0])
        if older and summary:
            summary["notes"].append("The crosses were photographed before the board. If the camera or the laser "
                                    "module was moved in between, photograph fresh crosses and line the camera up "
                                    "again.")
        return dict(reports, t=candidate.get("t"), z_range=z_range, summary=summary, crosses_older=older)

    def _calib_status(self):
        found = self._calib_sessions()
        return dict(board=found.get("board"), cross=found.get("cross"), photos=self._calib_photos(found.get("board")),
                    candidate=self._calib_candidate(), previous=self._model_previous(),
                    burn=self._part("the markers or crosses in the last burn", self._calib_burn_status))

    # -- the crosses, wherever LightBurn burned them (crosses.py) ---------------------------------
    def _last_burn_record(self):
        """The last burn's record (burns.last_record: when, how it ended, a flat job's burned
        lines), from memory or last_burn.json; None before any burn through the bridge."""
        record = getattr(self, "_last_burn", None)
        if record is None:
            from . import burns
            record = self._last_burn = burns.unpack(self._read_json(burns.LAST_FILE))
        return record if isinstance(record, dict) else None

    def _calib_burn(self):
        """What the last burn gives the camera-to-laser step, worked out once for each burn:
        crosses.usable's dict (crosses, why, notes, other), time, and markers:
        burnmarkers.usable's dict for the burned markers."""
        from . import burnmarkers, crosses
        record = self._last_burn_record()
        key = (record.get("time"), record.get("end")) if record else None
        cached = getattr(self, "_calib_burn_cache", None)
        if cached is None or cached[0] != key:
            cached = self._calib_burn_cache = (key, dict(crosses.usable(record), time=(record or {}).get("time"),
                                                         markers=burnmarkers.usable(record)))
        return cached[1]

    @staticmethod
    def _calib_burn_why(found):
        """Why the last burn is neither a set of markers nor of crosses, in one clause: about
        the markers when it had any (or anything like one) in it, else about the crosses."""
        return found["markers"]["why"] if found["markers"]["attempt"] else found["why"]

    def _calib_burn_status(self):
        """For the card: whether the last burn was a set of markers or of crosses, where they
        are and when they were burned, and any that are off the sheet seen in the overview
        photo. None before any burn through the bridge."""
        from . import burnmarkers, crosses
        found = self._calib_burn()
        if found["time"] is None:
            return None
        markers = found["markers"]["markers"]
        marks = [] if markers else found["crosses"]
        if markers:
            sides = sorted(m["side"] for m in markers)
            text = "%d markers found in the last burn: ids %s, at LightBurn %s, %s mm across." % (
                len(markers), burnmarkers.ids_text(markers), crosses.places(markers),
                "%.1f" % sides[0] if sides[-1] - sides[0] < 0.25 else "%.1f to %.1f" % (sides[0], sides[-1]))
            notes = [n + "." for n in found["markers"]["notes"]]
        elif marks:
            text = "%d crosses found in the last burn, at LightBurn %s." % (len(marks), crosses.places(marks))
            notes = [n + "." for n in found["notes"]]
        else:
            text = ("The last burn cannot be used for the markers or the crosses: %s. Until either is burned, the photos "
                    "are taken at the fixed places %s, where the crosses' file puts its crosses."
                    % (self._calib_burn_why(found), crosses.places([dict(x=x, y=y) for x, y in self.CROSSES_LB])))
            notes = []
        off = self._calib_off_paper(found) if (markers or marks) else []
        if off:
            kind = "marker" if markers else "cross"
            notes.append("The %s%s at %s %s not wholly on the sheet seen in the overview photo: check the sheet "
                         "before photographing." % (kind, "" if len(off) == 1 else ("s" if markers else "es"),
                                                    crosses.places(off), "is" if len(off) == 1 else "are"))
        return dict(time=found["time"], usable=bool(markers or marks), kind="markers" if markers else ("crosses" if marks else None),
                    crosses=[[c["x"], c["y"]] for c in marks], sizes=[c["size"] for c in marks],
                    markers=[dict(id=m["id"], x=m["x"], y=m["y"], side=m["side"]) for m in markers],
                    text=text, notes=notes, off_paper=[[c["x"], c["y"]] for c in off])

    def _calib_off_paper(self, found):
        """The recorded markers (or, with none, crosses) that are not on the sheet in the overview
        photo, when there is a photo from about the time of the burn and the sheet can be found
        in it; else []. Advice only: a sheet that cannot be found (a small piece, card no
        lighter than the bed) never holds the photos back."""
        from . import burnmarkers, crosses
        pose = self._overview_pose()
        if (not pose or not pose.get("time") or pose["time"] < found["time"] - PAPER_BEFORE_S
                or str(self._config().get("closeup_base") or "").strip().lower() == "usb"):
            return []
        try:
            paper = self._paper()
        except Exception:                                    # noqa: BLE001 - a warning only: never the status' business
            return []
        if not paper.get("found"):
            return []
        if found["markers"]["markers"]:
            return burnmarkers.off_paper(paper["polygon"], found["markers"]["markers"])
        return crosses.off_paper(paper["polygon"], found["crosses"])

    def _paper(self):
        """The sheet of paper in the overview photo, in LightBurn mm (cvio.find_paper through the
        camera's calibration), worked out once for each photo: dict(found, text, time, rough and,
        when found, polygon, bounds, safe, margin, clipped). With no calibration in use the
        candidate or the nominal camera places it, to about 15 mm (rough). Moves nothing."""
        from . import compositor, crosses, cvio
        pose, jpeg = self._overview_pose(), self._headcam_bytes()
        if not pose or not jpeg:
            raise ValueError("there is no overview photo yet")
        model, rough = self._closeup_model(), False
        if model is None:
            model, rough = self._read_candidate() or self._calib_guess(), True
        key = (pose.get("time"), model.created, rough)
        cached = getattr(self, "_paper_cache", None)
        if cached is not None and cached[0] == key:
            return cached[1]
        config = self._checked_loose()
        o = self._beam_offset(config, config_module.find_module(config["laser_modules"], "10W"))
        platform, bed = self._platform(config), self._bed_z(config)
        if bed is None:
            raise ValueError(config_module.NO_BED_HEIGHT)
        out = dict(found=False, time=pose.get("time"), rough=rough)
        dz = self._closeup_bed(model)[1](pose["x"], pose["y"]) if pose.get("mesh") else 0.0
        head, d_bed = (pose["x"], pose["y"], pose["z"] + dz), self._d_bed(bed, platform, model)
        # only the work area is looked at: the enclosure's floor beside the bed is often as light as paper
        w, h, steps = compositor.BED_W, compositor.BED_H, [i / 8.0 for i in range(8)]
        area = ([(w * a, 0.0) for a in steps] + [(w, h * a) for a in steps]
                + [(w * (1 - a), h) for a in steps] + [(0.0, h * (1 - a)) for a in steps])
        try:
            keep = model.project(head, [[x + o[0], y + o[1], 0.0] for x, y in area], d_bed)
            seen = cvio.find_paper(cvio.decode(jpeg), keep)
        except CloseupError as exception:
            out["text"] = ("The sheet could not be found reliably: %s. Nothing is guessed: check by eye that the paper or "
                           "card covers where the markers (or crosses) will be burned. The check needs a sheet that is "
                           "clearly lighter than the bed and covers at least %.0f %% of the work area in the photo (about "
                           "60 x 60 mm); a smaller piece, or brown card on a bed no darker than it, is not found, and "
                           "the photos can be taken all the same." % (exception, 100 * cvio.PAPER_SHARE[0]))
        else:
            plane = model.to_plane(head, seen["polygon"], 0.0, d_bed)
            polygon = [[round(float(x - o[0]), 1), round(float(y - o[1]), 1)] for x, y in plane]
            margin = crosses.PAPER_MARGIN_ROUGH if rough else crosses.PAPER_MARGIN
            box, safe = crosses.bounds(polygon), crosses.safe_box(polygon, margin)
            text = "Paper found: it covers LightBurn X %.0f to %.0f, Y %.0f to %.0f. " % (box[0], box[2], box[1], box[3])
            if safe is None:
                text += "It is too small to keep the markers' (or crosses') centres %g mm inside its edges." % margin
            else:
                safe = [round(v, 1) for v in safe]
                text += ("Keep the centres of the markers (or crosses) inside X %.0f to %.0f, Y %.0f to %.0f (%g mm in "
                         "from its edges)."
                         % (math.ceil(safe[0]), math.floor(safe[2]), math.ceil(safe[1]), math.floor(safe[3]), margin))
            if seen["edges"]:
                text += " The paper runs off the edge of the photo, so on that side it reaches farther than the photo shows."
            if rough:
                text += (" No camera calibration is in use yet, so these places are good to about 15 mm only: stay well "
                         "inside.")
            out.update(found=True, polygon=polygon, bounds=box, safe=safe, margin=margin, clipped=bool(seen["edges"]),
                       text=text)
        self._paper_cache = (key, out)
        return out

    def _api_closeup_calib_paper(self, data):
        """Where the paper or card is, before the markers (or crosses) are burned: the light sheet
        on the darker bed in the overview photo, in LightBurn mm, so they can be dragged onto it. An overview
        no older than PAPER_PHOTO_S is used as it is and nothing moves; an older one (or none) is
        refused unless photo is true, which takes the ordinary overview photo first (head_photo:
        the same move, the same refusals). found false, with the reason in text, when the paper
        cannot be told from the bed: never a guess."""
        from . import burnmarkers, crosses
        if str(self._config().get("closeup_base") or "").strip().lower() == "usb":
            raise ValueError("the paper check reads the 10W's own overview photo, and the overview is set to come from "
                             "the bed camera (closeup_base): check the paper by eye")
        pose = self._overview_pose()
        age = time.time() - pose["time"] if pose and pose.get("time") and self._headcam_bytes() else None
        if age is None or age > PAPER_PHOTO_S:
            if (data or {}).get("photo") is not True:
                raise ValueError("%s: take the overview photo again first (Camera tab), or send photo: true to have it "
                                 "taken now" % ("there is no overview photo yet" if age is None else
                                                "the overview photo is %d min old, and the bed may have changed since"
                                                % (age // 60)))
            self._api_head_photo({})
        out = dict(self._paper(), ok=True)
        found = self._calib_burn()
        if out["found"] and found["markers"]["markers"]:
            out["off_paper"] = [[m["x"], m["y"]] for m in burnmarkers.off_paper(out["polygon"], found["markers"]["markers"])]
        elif out["found"] and found["crosses"]:
            out["off_paper"] = [[c["x"], c["y"]] for c in crosses.off_paper(out["polygon"], found["crosses"])]
        self._log_line("Paper check: %s" % out["text"])
        return out

    # -- the calibrations that were in use before ------------------------------------------------
    def _models_kept(self):
        """The kept earlier calibrations' file names, newest first."""
        try:
            names = os.listdir(os.path.join(self.get_plugin_data_folder(), CLOSEUP_DIR))
        except OSError:
            return []
        return sorted((n for n in names if CAMERA_MODEL_KEPT.match(n)), reverse=True)

    def _model_previous(self):
        """The calibration "Go back to the previous calibration" would bring back, for the tab:
        when it was made and replaced, the head heights it covers, where it puts the camera.
        None when none is kept."""
        kept = self._models_kept()
        data = self._read_json(os.path.join(CLOSEUP_DIR, kept[0])) if kept else None
        if not isinstance(data, dict):
            return None
        replaced = time.mktime(time.strptime(CAMERA_MODEL_KEPT.match(kept[0]).group(1), "%Y%m%d-%H%M%S"))
        return dict(name=kept[0], replaced=replaced, created=data.get("created"), z_range=data.get("z_range"),
                    t=data.get("t"), kept=len(kept))

    def _model_keep(self):
        """Keep a copy of the calibration in use before it is replaced, and only the newest
        CAMERA_MODELS_KEPT copies. Returns the copy's name, None with no calibration in use.
        ValueError if the copy cannot be written: the caller then replaces nothing."""
        folder = os.path.join(self.get_plugin_data_folder(), CLOSEUP_DIR)
        current = os.path.join(folder, CAMERA_MODEL_FILE)
        if not os.path.exists(current):
            return None
        when, kept = time.time(), self._models_kept()
        if kept:                                             # two in one second: the names stay in order
            newest = time.mktime(time.strptime(CAMERA_MODEL_KEPT.match(kept[0]).group(1), "%Y%m%d-%H%M%S"))
            when = max(when, newest + 1.0)
        name = "camera_model.replaced-%s.json" % time.strftime("%Y%m%d-%H%M%S", time.localtime(when))
        try:
            with open(current, "rb") as handle:
                content = handle.read()
            with open(os.path.join(folder, name + ".part"), "wb") as handle:
                handle.write(content)
            os.replace(os.path.join(folder, name + ".part"), os.path.join(folder, name))
        except OSError as exception:
            raise ValueError("could not keep a copy of the calibration in use (%s): nothing was changed" % exception)
        for old in self._models_kept()[CAMERA_MODELS_KEPT:]:
            try:
                os.remove(os.path.join(folder, old))
            except OSError:
                pass
        return name

    def _api_closeup_calib_restore(self, data):
        """Go back to the calibration that was in use before: the newest kept copy becomes the
        one in use, and the one it replaces is kept in its turn (so doing this twice ends where
        it started). A waiting candidate is left alone."""
        kept = self._models_kept()
        if not kept:
            raise ValueError("there is no earlier calibration to go back to")
        back = self._read_json(os.path.join(CLOSEUP_DIR, kept[0]))
        try:
            model = camera_model.CameraModel.from_dict(back)
            wrong = model.problems()
        except Exception as exception:                       # noqa: BLE001 - whatever is wrong with the file
            wrong = [str(exception)]
        if wrong:
            raise ValueError("the kept calibration %s cannot be used (%s): nothing was changed" % (kept[0], "; ".join(wrong)))
        replaced = self._model_keep()
        self._save_json(os.path.join(CLOSEUP_DIR, CAMERA_MODEL_FILE), back, must=True)
        try:
            os.remove(os.path.join(self.get_plugin_data_folder(), CLOSEUP_DIR, kept[0]))
        except OSError:
            pass
        self._camera_model = model
        self._closeup_base = None
        self._log_line("Close-up camera: back to the calibration made %s (the one it replaces is kept%s)."
                       % (time.strftime("%Y-%m-%d %H:%M", time.localtime(model.created)),
                          " as %s" % replaced if replaced else ""))
        return dict(ok=True, model=model.to_dict(), restored=kept[0], kept=replaced)

    def _calib_report(self, stage, report):
        name = os.path.join(CLOSEUP_DIR, "camera_model_candidate_report.json")
        reports = {} if stage == "board" else (self._read_json(name) or {})
        keep = dict((k, v) for k, v in report.items() if isinstance(v, (int, float, str, type(None))))
        if report.get("sheets"):
            keep["sheets"] = report["sheets"]                # each sheet's size and place
        if report.get("options"):
            keep["options"] = report["options"]              # how it was solved, for the tab's boxes
        if stage == "board":
            keep["heights"] = report.get("heights")          # how well it holds at each head height
            keep["warnings"] = report.get("warnings")
        if report.get("markers"):
            keep["markers"] = report["markers"]              # each burned marker's size, burned and as the camera reads it
        # the tie: where the camera is, each target's height, which way the camera looks
        for part in ("t", "t_sd", "moved", "lifts", "notes", "direction"):
            if stage == "cross" and report.get(part) is not None:
                keep[part] = report[part]
        if report.get("flatness"):
            keep["flatness"] = report["flatness"]            # the corners' heights, for the tab to show
        elif stage == "board" and "flatness" in report:
            keep["flatness"] = None
        reports[stage] = keep
        self._save_json(name, reports)

    def _calib_guess(self):
        """The camera to aim calibration photos with: the current model, else the nominal one
        (Tests B1-B5: f about 814, e about 5, the camera 57 mm to the -X side of the beam)."""
        return self._closeup_model() or camera_model.CameraModel(f=814.0, e=5.0, t=(-57.0, 6.0))

    def _api_closeup_calib_capture(self, data):
        """Calibration photos (in the background). stage "board": the printed ChArUco board taped
        flat near target (LightBurn mm, default the bed's middle), 56 photos from Z40 to Z290;
        with board "large" (13 x 17 squares of 20 mm, which fills the bed) 63 photos, a 3x3 head
        grid at each height from the top of the travel (Z330, or 4 mm under the machine's Z limit
        when that is lower) down to Z80 and never lower; board "split" (two Letter sheets side
        by side, 13 x 10 and 13 x 6 squares of 20 mm, laid by hand: target is the middle of the
        pair) is photographed the same way. paper_h: the board's thickness (0.1,
        paper), kept for the solve. stage "cross": the burned alignment marks, four photos of
        each at Z50/60 (higher when the candidate camera was fitted from higher up); burned
        markers are also photographed centred from Z100, Z150, Z200 and the top of the heights
        the calibration covers (closeup_plan.marker_heights: four more photos of each, about
        a minute a marker: 225 mm down at 600 mm/min, back up, and the photos), so that the tie can tell which way the camera looks. What and
        where they are: crosses ([[x, y], ...], LightBurn mm) when given; else positions
        "markers" (the ArUco markers found in the last burn sent from LightBurn, refused when it
        had no usable set), "burn" (the crosses found in the last burn, refused likewise),
        "fixed" (CROSSES_LB, the crosses file's), or by default the last burn's markers, else
        its crosses, else the fixed places."""
        from . import calib_solve
        from .crosses import places as crosses_places
        stage = str((data or {}).get("stage") or "")
        name = str((data or {}).get("board") or "a4")
        if name not in calib_solve.BOARDS:
            raise ValueError("board must be one of: %s" % ", ".join(sorted(calib_solve.BOARDS)))
        large = stage == "board" and name != "a4"
        if (data or {}).get("clear") is not True:
            raise ValueError("tick \"%s\" first (Calibrate tab, Close-up camera and red dot): the head goes down "
                             "to Z%g" % (CALIB_CLEAR_BOX, (calib_solve.BOARDS[name]["lowest_z"] if large else 40.0)
                                         + self._platform_now()))
        paper_h = self._calib_paper((data or {}).get("paper_h", CALIB_PAPER_H))
        if stage == "board":
            self._kit_guard(data, "the camera calibration")  # its heights would move with the touchscreen's kit setting
        config, model, ctx = self._closeup_setup(need_model=False)
        guess = self._calib_guess()
        o = ctx["o"]
        platform, bed = ctx.get("platform", 0.0), ctx.get("bed_z", config["flat_bed_z"])         # the board lies on what is fitted on the bed

        def raised(poses):
            """Every photo that much higher: the same heights above the board as on the bare platform."""
            for p in poses:
                p["z"] = closeup_plan._r(p["z"] + platform)
            return poses
        # the module's lowest point stays min_clearance above the board (or the markers' or crosses' sheet)
        floor = ctx["hood_touch_z"] + paper_h + ctx["min_clearance"]
        note = None
        if stage == "board":
            target = self._points([(data or {}).get("target") or (160.0, 175.0)], "target", XY_BOX)[0]
            low = None if large else floor - platform            # in the bare platform's heights, as the plan's
            z_max, cap = ctx["z_max"], None
            if large and z_max is not None:
                # the highest photos follow the machine: a little under its Z limit, less what is on the bed
                cap = z_max - closeup_plan.LARGE_TOP_MARGIN - platform
                levels = closeup_plan.large_levels(cap)
                if len(levels) < closeup_plan.LARGE_MIN_LEVELS:
                    raise ValueError("the large board needs photos from at least %d heights, and only %d fit between "
                                     "Z%g and the machine's Z limit (Z%.0f)%s: use the A4 board" % (
                                         closeup_plan.LARGE_MIN_LEVELS, len(levels),
                                         closeup_plan.BOARD_LARGE_LEVELS[0][0] + platform, z_max,
                                         " with %g mm on the bed" % platform if platform else ""))
            poses = raised(closeup_plan.calib_poses("board", (target[0] + o[0], target[1] + o[1]), guess, name,
                                                    floor=low, top=cap))
            below = sorted(set(z for z, _ in closeup_plan.BOARD_LEVELS if low is not None and z < closeup_plan.board_floor(low)))
            if below:
                note = ("The board's photos from %s are taken from Z%g instead: with a module gap of %g mm the module "
                        "would come closer than %g mm to the board." % (
                            " and ".join("Z%g" % (z + platform) for z in below),
                            closeup_plan.board_floor(low) + platform, config["module_gap"], ctx["min_clearance"]))
            poses.sort(key=lambda p: -p["z"])                 # from high to low
            top = max(p["z"] for p in poses)
            if large and (z_max is None or top > z_max + 1e-6):
                # the firmware would stop short without a word, and the photo's height would be wrong
                raise ValueError("the large board is photographed from up to Z%.0f, but the machine's Z limit "
                                 "%s: use the A4 board" % (top, "is Z%.0f" % z_max if z_max is not None else
                                                           "cannot be read (M211)"))
            if platform and z_max is not None and top > z_max + 1e-6:
                raise ValueError("with %g mm on the bed the board would be photographed from up to Z%.0f, above the "
                                 "machine's Z limit (Z%.0f): calibrate on the bare laser platform" % (platform, top, z_max))
        elif stage == "cross":
            crosses, positions, note, burned = self._calib_crosses(data or {})
            # a candidate fitted from Z80 up (the large board) is tied from there up, not from below it
            candidate = self._read_candidate()
            if candidate is not None:
                self._frame_file_guard(candidate.frame, "the board was photographed",
                                       "Photograph the board again, then burn and photograph the crosses")
            if candidate is not None and candidate.bed_ref is not None and abs(bed - candidate.bed_ref) > CALIB_BED_STEP:
                raise ValueError("the board was photographed with the bed surface at Z%.2f and it is at Z%.2f now (what "
                                 "is on the bed was changed): photograph the board again, put the bed back as it was, "
                                 "or press Discard this attempt to line up the calibration in use"
                                 % (candidate.bed_ref, bed))
            # with no new attempt the photos are for the calibration in use (closeup_calib_tie): the heights
            # it covers, which are those over the bed it was calibrated on
            tied, over = candidate, 0.0
            if tied is None:
                tied = self._closeup_model()
                over = self._d_bed(bed, platform, tied)
            lift = max(0.0, math.ceil(tied.z_range[0] + over - platform - 1e-6) - closeup_plan.CROSS_Z0) if (
                tied is not None and tied.z_range) else 0.0
            # burned markers: more centred photos of each, up to the top of what the calibration covers and
            # no higher than the machine reaches with the step down onto the first of them
            series = ()
            if burned and tied is not None and tied.z_range:
                # (a Z limit that cannot be read: no higher than the travel height, which every routine goes to)
                ceiling = (ctx["z_max"] if ctx["z_max"] is not None else closeup_plan.TRAVEL_FLOOR) - closeup_plan.Z_FROM_ABOVE
                series = closeup_plan.marker_heights(max(z for z, _, _ in closeup_plan.CROSS_POSES) + lift,
                                                     min(tied.z_range[1] + over, ceiling) - platform)
            poses = raised(closeup_plan.calib_poses("cross", [(x + o[0], y + o[1]) for x, y in crosses], guess, lift=lift,
                                                    series=series))
            for p in poses:
                p["lb"] = list(crosses[p["cross"]])
            if series:
                note = "%s Each marker is also photographed from %s, to tell which way the camera looks." % (
                    note, ", ".join("Z%g" % (z + platform) for z in series))
        else:
            raise ValueError("stage must be board or cross")
        mark = "marker" if stage == "cross" and positions == "markers" else "cross"
        (minx, miny), (maxx, maxy) = ctx["limits"]
        if stage == "cross":
            # the camera looks 57 mm to the -X side of the beam, so the crosses near the right
            # edge may be out of its reach: tie with the ones it can photograph (two or more)
            reach = [p for p in poses if minx <= p["x"] <= maxx and miny <= p["y"] <= maxy]
            whole = set(p["cross"] for p in reach
                        if sum(1 for q in reach if q["cross"] == p["cross"])
                        == sum(1 for q in poses if q["cross"] == p["cross"]))
            poses = [p for p in reach if p["cross"] in whole]
            if len(whole) < 2:
                raise ValueError("the camera can reach only %d of the burned %s: need 2"
                                 % (len(whole), "markers" if mark == "marker" else "crosses"))
            if positions in ("burn", "markers") and len(whole) < len(crosses):
                # the fixed places have always been tied with whichever the camera reaches, without a word
                gone = [dict(x=c[0], y=c[1]) for n, c in enumerate(crosses) if n not in whole]
                note = "%s The camera cannot reach the %s%s at %s (it looks from the left of the beam): left out." % (
                    note, mark, "" if len(gone) == 1 else ("s" if mark == "marker" else "es"), crosses_places(gone))
        for p in poses:
            if not (minx <= p["x"] <= maxx and miny <= p["y"] <= maxy):
                raise ValueError("a calibration photo needs the head at X%.1f Y%.1f, outside the machine's "
                                 "limits: put the board nearer the middle" % (p["x"], p["y"]))
        lowest = min(p["z"] for p in poses)
        if lowest < floor - 1e-6:
            gap = lowest - ctx["hood_touch_z"] - paper_h
            raise ValueError("the module's lowest point would come %s the %s (it must stay %g mm above it, with a module "
                             "gap of %g mm): photos from Z%.1f or higher are needed" % (
                                 "within %.1f mm of" % gap if gap > 0 else "down into",
                                 "board" if stage == "board" else "paper",
                                 ctx["min_clearance"], config["module_gap"], floor))
        self._door_shut("the calibration photos")
        self._closeup_settle(config, ctx)
        session = time.strftime("%Y%m%d-%H%M%S")
        url = config["headcam_url"]
        tiles = [dict(p, i=i) for i, p in enumerate(poses)]
        # flat_bed_z here is the surface the board lies on (it becomes the camera's bed reference);
        # the solve starts from the camera as it sits over that surface
        aim = guess.to_dict()
        aim["e"] = guess.e - self._d_bed(bed, platform, guess)
        self._save_json(os.path.join(CLOSEUP_DIR, "calib", session, "poses.json"),
                         dict(stage=stage, o=list(o), flat_bed_z=bed, platform_height=platform, poses=tiles,
                              guess=aim, mesh=self._mesh_loaded(), board=name, paper_h=paper_h,
                              frame=ctx.get("frame"),              # where the machine's travel ended for these photos
                              positions=positions if stage == "cross" else None,
                              # the burned markers, in the order of the poses' "cross" numbers
                              markers=burned if stage == "cross" else None))
        shots = []

        def capture(x, y, z, sleep):
            return self._screen_capture(url, x, y, z, config["headcam_quality"], sleep=sleep)

        def store(i, jpeg, pose):
            shots.append((i, pose))
            self._write_bytes(os.path.join(CLOSEUP_DIR, "calib", session, "%03d.jpg" % i), jpeg)

        def finish():
            return self._calib_detect(session)

        plan = dict(tiles=tiles, head_z=lowest, travel_z=max(float(ctx["current"][2]), closeup_plan.TRAVEL_FLOOR))
        with self._lock:
            if self._running():
                raise ValueError("a job is already running")
            self._bridge_disarm("a close-up calibration started")
            self._progress = None
            self._last_error = None
            self._on_message(dict(type="started", mode="closeup_calib",
                                  message="Close-up calibration (%s): %d photos, session %s.%s" % (
                                      stage, len(tiles), session, " " + note if note else "")))
            self._hold(True)
            if self._grbl is not None:
                self._grbl.lock_out("taking calibration photos")
            try:
                self._job = _CloseupThread(self, self._bridge, capture, self._on_message, plan, store, finish,
                                           dict(z_feed=config["z_feed"], xy_feed=config["xy_feed"], approach_mm=config["closeup_approach_mm"]),
                                           mode="closeup_calib", logger=self._logger)
                self._job.start()
            except Exception:
                self._closeup_finished()
                raise
        if note:
            self._log_line(note)
        out = dict(started=True, session=session, photos=len(tiles), lowest_z=lowest,
                   highest_z=max(p["z"] for p in poses), note=note)
        if stage == "cross":
            out.update(positions=positions, crosses=sorted(set(tuple(p["lb"]) for p in poses)))
            if burned:
                out["markers"] = sorted(set(burned[p["cross"]]["id"] for p in poses))
        return out

    def _calib_crosses(self, data):
        """What the photos of the camera-to-laser step are taken of: (places [[x, y], ...] in
        LightBurn mm, "given", "markers", "burn" or "fixed", a note for the user or None, the
        burned markers (burnmarkers.find's dicts, one for each place) or None for crosses).
        See closeup_calib_capture."""
        from . import crosses as crosses_mod, burnmarkers
        positions = str(data.get("positions") or "auto").strip().lower()
        if positions not in ("auto", "markers", "burn", "fixed"):
            raise ValueError("positions must be markers (the markers found in the last burn), burn (the crosses found in "
                             "the last burn), fixed (the crosses file's places) or left out")
        if data.get("crosses"):
            return self._points(data["crosses"], "crosses", XY_BOX), "given", None, None
        fixed = [list(c) for c in self.CROSSES_LB]
        if positions == "fixed":
            return fixed, "fixed", None, None
        found = self._calib_burn()
        markers = found["markers"]
        if markers["markers"] and positions in ("auto", "markers"):
            burned = markers["markers"]
            places = self._points([[m["x"], m["y"]] for m in burned], "markers", XY_BOX)
            note = "Photographing the %d markers found in the last burn (ids %s), at LightBurn %s.%s" % (
                len(burned), burnmarkers.ids_text(burned), crosses_mod.places(burned),
                "".join(" %s." % n for n in markers["notes"]))
            return places, "markers", note, burned
        if positions == "markers":
            raise ValueError("%s%s: burn the markers from LightBurn first, or send positions: burn for crosses or "
                             "fixed for the crosses file's places" % (markers["why"][:1].upper(), markers["why"][1:]))
        if found["crosses"]:
            marks = self._points([[c["x"], c["y"]] for c in found["crosses"]], "crosses", XY_BOX)
            note = "Photographing the %d crosses found in the last burn, at LightBurn %s.%s" % (
                len(marks), crosses_mod.places(found["crosses"]), "".join(" %s." % n for n in found["notes"]))
            return marks, "burn", note, None
        if positions == "burn":
            raise ValueError("%s%s: burn the crosses from LightBurn first, or send positions: fixed for the file's places"
                             % (found["why"][:1].upper(), found["why"][1:]))
        note = None
        if found["time"] is not None:
            note = ("The last burn is not a set of %s (%s), so the photos are taken at the fixed places %s."
                    % ("markers" if markers["attempt"] else "crosses", self._calib_burn_why(found),
                       crosses_mod.places([dict(x=x, y=y) for x, y in fixed])))
        return fixed, "fixed", note, None

    def _calib_paper(self, value):
        """The calibration board's thickness in mm, checked."""
        try:
            paper_h = float(value)
        except (TypeError, ValueError):
            raise ValueError("the board's thickness must be a number of mm")
        if not 0.0 <= paper_h <= CALIB_PAPER_MAX:
            raise ValueError("the board's thickness %.2f mm is outside 0..%.0f mm" % (paper_h, CALIB_PAPER_MAX))
        return paper_h

    def _calib_detect(self, session):
        """After a calibration capture: find the board corners, or the crosses (aimed with the
        board-stage model when there is one)."""
        from . import cvio
        info = self._read_json(os.path.join(CLOSEUP_DIR, "calib", session, "poses.json"))
        out = dict(session=session, stage=info["stage"])
        if info["stage"] == "board":
            from . import calib_solve
            lift = self._calib_lift(info)
            sheets = calib_solve.sheets_of(calib_solve.board_spec(info.get("board")))
            obs = []
            for p in info["poses"]:
                path = self._calib_path(session, "%03d.jpg" % p["i"])
                if not os.path.exists(path):
                    continue
                with open(path, "rb") as handle:
                    ids, px, sheet = cvio.detect_sheets(cvio.decode(handle.read()), sheets)
                if len(ids) >= 6:
                    obs.append(dict(head=[p["x"], p["y"], p["z"] + lift(p["x"], p["y"])], ids=ids, px=px.tolist(),
                                    holdout=p["holdout"]))
                    if len(sheets) > 1:                      # which sheet each corner is on; ids count on that sheet
                        obs[-1]["sheet"] = sheet
            self._save_json(os.path.join(CLOSEUP_DIR, "calib", session, "obs.json"), obs)
            out.update(photos=len(info["poses"]), found=len(obs), corners=sum(len(o["ids"]) for o in obs))
        else:
            out.update(self._calib_mark_all(session))
        self._log_line("Close-up calibration %s: %s." % (session, ", ".join(
            "%s %s" % (k, v) for k, v in sorted(out.items()) if k not in ("session", "stage"))))
        return out

    def _calib_mark_all(self, session):
        """The marks of a cross session's photos (marks.json): a cross's centre in each photo,
        or, for burned markers, the four corners of the marker each photo was taken of."""
        from . import cvio
        info = self._read_json(os.path.join(CLOSEUP_DIR, "calib", session, "poses.json"))
        model = self._read_candidate() or self._calib_guess()
        o = info["o"]
        burned = info.get("markers") if info.get("positions") == "markers" else None
        marks, missed = [], []
        for p in info["poses"]:
            path = self._calib_path(session, "%03d.jpg" % p["i"])
            if not os.path.exists(path):
                continue
            lb = p.get("lb") or self.CROSSES_LB[p["cross"]]
            head = (p["x"], p["y"], p["z"])
            guess = model.project(head, [[lb[0] + o[0], lb[1] + o[1], 0.0]])[0]
            with open(path, "rb") as handle:
                img = cvio.decode(handle.read())
            px_mm = model.f / (p["z"] + model.e)
            if burned is None:
                u, v = cvio.refine_cross(img, guess, px_mm)
                marks.append(dict(photo=p["i"], head=list(head), px=[u, v], lb=list(lb), auto=True))
                continue
            marker = burned[p["cross"]]
            corners, why = self._calib_marker_seen(img, marker, guess, px_mm)
            if corners is None:
                missed.append(dict(photo=p["i"], id=marker["id"], lb=list(lb), why=why))
                continue
            for k in range(4):
                # one tie point for each corner; key groups a marker's points, as a cross's lb does
                marks.append(dict(photo=p["i"], head=list(head), px=[float(corners[k][0]), float(corners[k][1])],
                                  lb=list(marker["corners"][k]), key=list(lb), marker=marker["id"], corner=k,
                                  side=marker["side"], auto=True))
        self._save_json(os.path.join(CLOSEUP_DIR, "calib", session, "marks.json"), marks)
        self._save_json(os.path.join(CLOSEUP_DIR, "calib", session, MARKS_BY), self._calib_marks_by())
        out = dict(photos=len(info["poses"]), marked=len(marks))
        if burned is not None:
            self._save_json(os.path.join(CLOSEUP_DIR, "calib", session, "missed.json"), missed)
            out.update(marked=len(marks) // 4, missed=len(missed), markers=len(set(m["marker"] for m in marks)))
            for miss in missed[:4]:
                self._log_line("Calibration photo %d: marker %d was not read (%s)." % (miss["photo"], miss["id"], miss["why"]))
        return out

    @staticmethod
    def _calib_marks_by():
        """What makes a cross session's marks now: this build and its detector (MARKS_BY)."""
        from . import cvio
        return dict(build=BUILD, detector=cvio.DETECTOR)

    def _calib_marks(self, session, again=False):
        """A cross session's marks (marks.json), read from its photos again first when asked
        to, and when they were made by another build or another detector than this one (or do
        not say what made them): on 2026-12-22 a tie used the marks of the build before, 12 of
        16 photos, after the detector had been mended to read all 16. Marks whose photos are
        gone are kept as they are."""
        folder = os.path.join(CLOSEUP_DIR, "calib", session)
        stale = self._read_json(os.path.join(folder, MARKS_BY)) != self._calib_marks_by()
        info = self._read_json(os.path.join(folder, "poses.json")) or {}
        there = any(os.path.exists(self._calib_path(session, "%03d.jpg" % p["i"])) for p in info.get("poses") or [])
        if again or (stale and there):
            if stale and not again:
                self._log_line("Calibration photos of %s: read again (their marks were made by another build)." % session)
            self._calib_mark_all(session)
        return self._read_json(os.path.join(folder, "marks.json"))

    def _calib_marker_seen(self, img, marker, guess, px_mm):
        """The burned marker's four corners in a photo taken over it, in the marker's own order
        (cvio.detect_aruco: lines fitted to its sides), or (None, why). The id read from the
        photo must be the one the burn has at that place; a second look, for a pale or striped
        burn, is taken when the first finds nothing of that id (cvio.FAINT_MM); in it a square
        OpenCV found and could not read is read again, exactly (cvio._read_square)."""
        from . import cvio
        seen = []
        for smooth in (0.0, cvio.FAINT_MM * px_mm):
            ids, px = cvio.detect_aruco(img, smooth=smooth)
            mine = [c for i, c in zip(ids, px) if i == marker["id"]]
            if mine:
                # the camera is aimed to about 15 mm before this step: the sighting nearest where it should be
                best = min(mine, key=lambda c: math.hypot(c[:, 0].mean() - guess[0], c[:, 1].mean() - guess[1]))
                h, w = img.shape[:2]
                if best.min() < 8.0 or best[:, 0].max() > w - 9.0 or best[:, 1].max() > h - 9.0:
                    return None, "it is cut by the photo's edge"
                return best, None
            seen = sorted(set(seen) | set(ids))
        if seen:
            return None, "the photo shows marker%s %s there, not the %d that was burned at that place" % (
                "" if len(seen) == 1 else "s", ", ".join(str(i) for i in seen), marker["id"])
        return None, "no marker was found in the photo: is it burned dark enough to see against the material?"

    def _map_raw(self):
        """The height map's bed height at B-frame points, or None (no map)."""
        from . import compositor
        hm = self._map
        if not hm or not hm.get("nodes") or not hm.get("base"):
            return None
        b = hm["base"]
        return compositor.surface_from_map(hm["nodes"], hm["start"], hm["spacing"],
                                           (b["machine_x"] - b["x"], b["machine_y"] - b["y"]))

    # -- printed markers on the bed (markers.py, markers_job.py) ---------------------------------
    def _markers_path(self, session, name=""):
        self._session_name(session, "marker")
        return os.path.join(CLOSEUP_DIR, "markers", session, name)

    def _markers_newest(self):
        """The newest marker search's report (report.json), or None."""
        try:
            names = sorted(os.listdir(os.path.join(self.get_plugin_data_folder(), CLOSEUP_DIR, "markers")), reverse=True)
        except OSError:
            return None
        for name in names:
            report = self._read_json(self._markers_path(name, "report.json")) if SESSION_NAME.fullmatch(name) else None
            if report:
                return report
        return None

    def _markers_status(self):
        from . import markers_job
        return markers_job.summary(self._markers_newest())

    def _api_markers_last(self, data):
        """The newest marker search: its report, and seen (netcut's file) when it was not refused."""
        report = self._markers_newest()
        if report is None:
            raise ValueError("no marker search has been done yet")
        return dict(report=report, seen=self._read_json(self._markers_path(report["session"], "seen.json")))

    @octoprint.plugin.BlueprintPlugin.route("/markers/<session>/seen.json", methods=["GET"])
    def markers_seen(self, session):
        """A marker search's corners in netcut's format, as a download. Needs the VIEW permission."""
        if not self._allowed("VIEW"):
            return flask.abort(403)
        try:
            seen = self._read_json(self._markers_path(session, "seen.json"))
        except ValueError:
            seen = None
        if seen is None:
            return flask.abort(404)
        return flask.Response(json.dumps(seen), mimetype="application/json",
                              headers={"Content-Disposition": "attachment; filename=marker-positions-%s.json" % session})

    def _api_markers_find(self, data):
        """Find the printed ArUco markers on the bed (in the background): a high photo to locate
        them, a close one over each, then their corners in LightBurn mm, checked (markers_job.py).
        The head crosses the bed at the close height, so the caller must say the bed is clear
        (clear: true) of anything taller than clear_height; dry: true only returns that height
        and moves nothing."""
        from . import markers_job
        args = markers_job.arguments(data)
        config, model, ctx = self._closeup_setup()
        overview = (config["headcam_x"], config["headcam_y"], config["headcam_z"])
        if ctx.get("platform", 0.0):
            # the sheet lies on what is fitted on the bed: the close photos are taken that much higher
            args = dict(args, z=closeup_plan._r(args["z"] + ctx.get("platform", 0.0)))
            z_max = ctx.get("z_max")
            if z_max is not None and args["z"] > z_max + 1e-6:
                raise ValueError("with %g mm on the bed the photo height would be Z%.0f, above the machine's Z limit "
                                 "(Z%.0f): use a lower photo height" % (ctx.get("platform", 0.0), args["z"], z_max))
        clear_height = markers_job.clear_height(args["z"], ctx["hood_touch_z"], ctx["min_clearance"])
        if (data or {}).get("dry") is True:
            return dict(started=False, clear_height=clear_height, z=args["z"], overview=list(overview))
        if (data or {}).get("clear") is not True:
            raise ValueError("the head crosses the bed at Z%.0f: press Find sheet markers and answer OK when it asks "
                             "whether the bed is clear, with nothing on it more than %d mm high" % (args["z"], clear_height))
        self._door_shut("the marker search")
        self._closeup_settle(config, ctx)
        session = time.strftime("%Y%m%d-%H%M%S")
        url, mesh = config["headcam_url"], self._mesh_loaded()

        def save(name, content):
            keep = self._write_bytes if isinstance(content, bytes) else self._save_json
            keep(self._markers_path(session, name), content)

        def capture(x, y, z, sleep):
            return self._screen_capture(url, x, y, z, config["headcam_quality"], sleep=sleep)

        finder = markers_job.Finder(model, args, ctx["o"], ctx["limits"], ctx["d_bed"], overview, save, session,
                                    lift=self._calib_lift(dict(mesh=mesh)), approach=config["closeup_approach_mm"],
                                    info=dict(flat_bed_z=ctx.get("bed_z", config["flat_bed_z"]), platform_height=ctx.get("platform", 0.0), mesh=mesh),
                                    surface=model.bed_surface())
        plan = dict(tiles=finder.tiles, head_z=args["z"],
                    travel_z=max(float(ctx["current"][2]), closeup_plan.TRAVEL_FLOOR, overview[2]))
        with self._lock:
            if self._running():
                raise ValueError("a job is already running")
            self._bridge_disarm("a marker search started")
            self._progress = None
            self._last_error = None
            self._on_message(dict(type="started", mode="markers",
                                  message="Markers: looking from Z%.0f, then close photos at Z%.0f, session %s."
                                  % (overview[2], args["z"], session)))
            self._hold(True)
            if self._grbl is not None:
                self._grbl.lock_out("photographing the markers")
            try:
                self._job = _CloseupThread(self, self._bridge, capture, finder.relay(self._on_message), plan,
                                           finder.store, finder.finish,
                                           dict(z_feed=config["z_feed"], xy_feed=config["xy_feed"], approach_mm=config["closeup_approach_mm"]),
                                           mode="markers", logger=self._logger)
                self._job.start()
            except Exception:
                self._closeup_finished()
                raise
        return dict(started=True, session=session, z=args["z"], clear_height=clear_height)

    def _calib_lift(self, info):
        """How far the firmware lifted the head at each photo: the map's value there while it was
        loaded during the capture, else 0."""
        raw = self._map_raw()
        if raw is None or not info.get("mesh"):
            return lambda x, y: 0.0
        return lambda x, y: float(raw(x, y))

    def _read_candidate(self):
        data = self._read_json(os.path.join(CLOSEUP_DIR, "camera_model_candidate.json"))
        return camera_model.CameraModel.from_dict(data) if data else None

    def _api_closeup_calib_solve(self, data):
        """Stage A: fit the camera to a board session's photos. The result is a candidate
        (accept it with closeup_calib_accept). When the photos have sideways head moves (every
        capture plan here does) the moves are the ruler: the board's printed x / y size and the
        bed's slope are fitted and reported. paper_h: the board's thickness (default: the
        capture's, 0.1). refine: also free every printed corner, sideways (an uneven print) and
        in height (paper that does not lie flat: the report's "flatness" has the heights);
        default true for the large board, whose thin sheet ripples, and for the two sheets,
        false for the A4 one. heights: false keeps the corners on the board's plane; that is the
        default for the two sheets (card lies flat, and each sheet's own height and slope over
        the bed are fitted anyway), true for the others. ruler: false keeps the older fit (the
        board taken as true, the bed as level). The two sheets are each measured on their own:
        the report's "sheets" has each one's size, and where sheet B was found from sheet A."""
        from . import calib_solve
        session = self._calib_session(data, "board")
        obs = self._read_json(os.path.join(CLOSEUP_DIR, "calib", session, "obs.json"))
        info = self._read_json(os.path.join(CLOSEUP_DIR, "calib", session, "poses.json"))
        if not obs or not info:
            raise ValueError("no board photos in session %r" % session)
        guess = camera_model.CameraModel.from_dict(info["guess"])
        board = info.get("board") or "a4"
        # what the request leaves out is the session's own: the thickness given when its photos
        # were taken, and that board's way of solving (a page that was reloaded knows neither)
        paper_h = (data or {}).get("paper_h")
        paper_h = self._calib_paper(info.get("paper_h", 0.0) if paper_h in (None, "") else paper_h)
        options = calib_solve.solve_defaults(board)
        for key in options:
            if isinstance((data or {}).get(key), bool):
                options[key] = data[key]
        model, pose, report = calib_solve.solve_board(
            obs, guess, board=board, paper_h=paper_h, refine=options["refine"], heights=options["heights"],
            ruler_fit=None if options["ruler"] else False)
        report["options"] = options
        tilt = report["bed"]["tilt"]             # kept in the model (bed_plane) by the solve
        model.bed_ref = info["flat_bed_z"]
        # ... and the machine's frame the photos were taken in (None: a session from before it was kept),
        # never the frame of the calibration the solve started from
        model.frame = machine_frame.clean(info.get("frame"))
        # the camera has not moved on the head since the calibration in use: its height says how
        # thick this board really is (nothing to say with no calibration in use)
        thick = calib_solve.apparent_thickness(model, self._closeup_model(), paper_h)
        report.update(apparent_thickness=thick and thick["apparent"], thickness_stated=thick and thick["stated"],
                      thickness_difference=thick and thick["difference"],
                      thickness_refused=bool(thick and thick["refuse"]))
        if thick:
            model.residuals["thickness"] = thick             # closeup_calib_accept looks here
            if thick["warn"]:
                report["warnings"].append(thick["text"] + (
                    ": measure the board, correct its thickness and press Solve the lens again (this calibration is "
                    "not accepted as it is)" if thick["refuse"] else ""))
        report["warning"] = "; ".join(report["warnings"]) or None
        report["session"], report["board_name"] = session, board
        raw = self._map_raw()
        ref = None
        if raw is not None:
            # the map's bed height under the board's middle: what the camera's distances are
            # measured from (surface heights are map - surface_ref). Stage A itself stays flat:
            # solving it against the map's surface fitted the board photos better but put the
            # crosses of an independent 18-tile close-up further out (0.32 vs 0.20 mm RMS,
            # 2026-11-21), so the map does not describe the board that well. Stage B does use it.
            t_hint = tuple(self._calib_guess().t)
            mid = calib_solve.board_middle(board, pose)
            ref = float(raw(mid[0] + t_hint[0], mid[1] + t_hint[1]))
        model.t = tuple(self._calib_guess().t)                  # until the crosses tie it (stage B)
        model.surface_ref = ref
        self._save_json(os.path.join(CLOSEUP_DIR, "camera_model_candidate.json"), model.to_dict())
        self._log_line("Close-up calibration stage A: f %.1f, e %.2f, fit %.2f px, held-out %.3f mm RMS (%.3f max)."
                       % (model.f, model.e, report["fit_rms_px"], report["holdout_rms_mm"] or -1,
                          report["holdout_max_mm"] or -1))
        if report["mode"] == "ruler":
            self._log_line("Board %.2f x %.2f mm as printed (%+.3f %% / %+.3f %% from true); bed slope %s mm per 100 mm."
                           % (report["size_x_mm"], report["size_y_mm"], (report["scale_x"] - 1) * 100,
                              (report["scale_y"] - 1) * 100,
                              "not fitted" if tilt is None else "%+.2f X, %+.2f Y" % (tilt[0] * 100, tilt[1] * 100)))
        for part in report["sheets"] or ():
            self._log_line("Sheet %s: %.2f x %.2f mm as printed (%+.3f %% / %+.3f %% from true), %d corners in %d photos%s."
                           % (part["name"], part["size_x_mm"], part["size_y_mm"], (part["scale_x"] - 1) * 100,
                              (part["scale_y"] - 1) * 100, part["corners"], part["photos"],
                              "" if "offset_mm" not in part else
                              "; found %.1f mm along and %.1f mm down from sheet A's top-left corner, turned %+.2f deg%s"
                              % (part["offset_mm"][0], part["offset_mm"][1], part["turn_deg"],
                                 "" if part.get("step_mm") is None else ", %+.2f mm above its bed" % part["step_mm"])))
        flat = report.get("flatness")
        if flat:
            self._log_line("Board corners in height: %.2f mm rms about their mean, %.1f mm from lowest to highest (each to "
                           "about %.2f mm)." % (flat["rms_mm"], flat["peak_to_peak_mm"], flat["sd_mm"]))
        for line in report["warnings"]:
            self._log_line("Calibration: %s." % line)
        self._calib_report("board", report)
        return dict(report=report, model=model.to_dict(), summary=(self._calib_candidate() or {}).get("summary"))

    def _calib_tie_model(self, info):
        """What a cross session is tied to: (camera model, "candidate" or "in_use", d_bed). The
        new attempt (a board session solved and not yet in use) when there is one, else the
        calibration in use: lining the camera up with the laser again after something moved
        needs no new board photos. d_bed: how far the surface the photos were taken over
        (the session's flat_bed_z) is above the one the model was calibrated on (its bed_ref).

        Never a lens from one set of machine coordinates with photos from another: refused when
        the two frames are known and differ, and when the bed surface was more than
        CALIB_BED_STEP from the model's and that cannot be put down to something fitted on the
        bed (a new attempt is always made on the surface it is tied on; photos that do not say
        where the machine's travel ended may be from before it changed: on 2026-12-07 it moved
        every height by 15 mm)."""
        model, which = self._read_candidate(), "candidate"
        if model is not None and "tied_again" in (model.residuals or {}):
            model = None                                     # the calibration in use, tied before: tied afresh
        if model is None:
            model, which = self._closeup_model(), "in_use"
        if model is None:
            raise ValueError("there is no camera calibration to line up: photograph the board and press Solve the "
                             "lens first")
        made = model.frame
        if which == "in_use" and made is None:
            made = self._frame_machine                       # as _frame_file_guard takes one that does not say
        if machine_frame.differs(made, info.get("frame")):
            if which == "candidate":
                raise ValueError(machine_frame.file_message(
                    "the board was photographed", model.frame, info.get("frame"),
                    "The crosses were photographed after the change: photograph the board again and solve it, then "
                    "line the camera up with these crosses"))
            raise ValueError(machine_frame.file_message(
                "these markers or crosses were photographed", info.get("frame"), made,
                "Photograph them again, then line the camera up with the laser"))
        bed = info.get("flat_bed_z")
        d_bed = 0.0 if bed is None or model.bed_ref is None else float(bed) - model.bed_ref
        if abs(d_bed) > CALIB_BED_STEP:
            if which == "candidate":
                raise ValueError("the board was photographed with the bed surface at Z%.2f and the %s with it at Z%.2f, "
                                 "so the two do not belong together: photograph the board again and solve it, or "
                                 "press Discard this attempt to line up the calibration in use"
                                 % (model.bed_ref, "markers" if info.get("positions") == "markers" else "crosses", bed))
            if machine_frame.clean(info.get("frame")) is None:
                raise ValueError("these photos were taken with the bed surface at Z%.2f and the calibration in use was "
                                 "made with it at Z%.2f, and the photos do not say where the machine's travel ended "
                                 "then, so they may be from before its coordinates changed: photograph the markers "
                                 "or crosses again" % (bed, model.bed_ref))
        return model, which, d_bed

    def _api_closeup_calib_tie(self, data):
        """Stage B: tie a camera model to the beam with a cross session's marks. The model is the
        new attempt when there is one, else the calibration in use (_calib_tie_model); either
        way the result is the new attempt, in use only once accepted. heights: "free" (the
        default: each marker or cross at its own fitted height above the bed), "centred" or
        "bed" (calib_solve.solve_tie). direction: "auto" (the default: which way the camera
        looks is fitted too when the centred photos span enough height, as the markers' do) or
        "keep". remark: true reads the photos again first; that is also done without asking
        when the marks were made by another build or detector (_calib_marks)."""
        from . import calib_solve
        session = self._calib_session(data, "cross")
        heights = str((data or {}).get("heights") or "free").strip().lower()
        if heights not in calib_solve.TIE_HEIGHTS:
            raise ValueError("heights must be free (each marker or cross at its own height above the bed), centred "
                             "(centred photos only) or bed (all of them lying on the bed)")
        info = self._read_json(os.path.join(CLOSEUP_DIR, "calib", session, "poses.json"))
        if not info:
            raise ValueError("no cross marks in session %r" % session)
        model, which, d_bed = self._calib_tie_model(info)
        direction = str((data or {}).get("direction") or "auto").strip().lower()
        if direction not in calib_solve.TIE_DIRECTIONS:
            raise ValueError("direction must be auto (which way the camera looks is fitted when the photos span enough "
                             "height) or keep (never)")
        # the automatic marks again when asked (remark), and when another build or detector made them
        marks = self._calib_marks(session, again=bool((data or {}).get("remark")))
        by_marker = info.get("positions") == "markers"
        if by_marker:
            missed = self._read_json(os.path.join(CLOSEUP_DIR, "calib", session, "missed.json")) or []
            read = set(m["marker"] for m in marks or [])
            if len(read) < 2:
                raise ValueError("the burned markers were read in the photos of only %d of the %d markers, and 2 are "
                                 "needed%s. Burn them darker (or on paler material), or burn crosses instead" % (
                                     len(read), len(info.get("markers") or []),
                                     ": " + missed[0]["why"] if missed else ""))
        if not marks:
            raise ValueError("no cross marks in session %r" % session)
        lift = self._calib_lift(info)
        raw = self._map_raw()
        surface = None
        if raw is not None and model.surface_ref is not None:
            ref = model.surface_ref
            surface = lambda x, y: raw(x, y) - ref
        elif raw is None:
            surface = model.bed_surface()                    # no map: the slope stage A fitted, if any
        try:
            # the camera's height over the surface the photos were taken on: Z + e - d_bed
            fit, report = calib_solve.solve_tie(
                model, [dict(head=(m["head"][0], m["head"][1], m["head"][2] + lift(m["head"][0], m["head"][1]) - d_bed),
                             px=m["px"], lb=tuple(m["lb"]),
                             **dict((k, m[k]) for k in ("key", "marker", "corner", "side", "photo") if k in m))
                        for m in marks], tuple(info["o"]), surface=surface, heights=heights, direction=direction)
        except CloseupError as exception:
            raise ValueError(str(exception))
        if which == "in_use":
            # the calibration in use with the camera's place fitted again: a new attempt of its own
            fit.created = time.time()
            # (its board's thickness check was answered when it was put in use: not asked again)
            fit.residuals = dict(((k, v) for k, v in fit.residuals.items() if k != "thickness"),
                                 tied_again=dict(lens_from=model.created, session=session))
            self._calib_forget()                             # no board report of some earlier attempt beside it
        self._save_json(os.path.join(CLOSEUP_DIR, "camera_model_candidate.json"), fit.to_dict())
        was = self._closeup_model()
        moved = None if was is None else [fit.t[0] - was.t[0], fit.t[1] - was.t[1]]
        self._log_line("Close-up calibration stage B (%s): camera at X%+.2f Y%+.2f from the beam%s, %s %.3f mm RMS, "
                       "leave-one-out %.3f mm max."
                       % ("the calibration in use, lined up again" if which == "in_use" else "the new lens",
                          fit.t[0], fit.t[1],
                          "" if moved is None else " (%+.2f, %+.2f mm from the calibration in use)" % tuple(moved),
                          "marker corners" if by_marker else "crosses", report["rms_mm"], report["loo_max_mm"] or -1))
        aim = report["direction"]
        if aim["fitted"]:
            self._log_line("Camera's direction: changed by %+.1f mrad along X and %+.1f along Y (give or take %.1f); "
                           "before, a marker straight under the camera read up to %.2f mm out (from Z%.0f), by %+.2f and "
                           "%+.2f mm more for each 100 mm of height; now by %+.2f and %+.2f."
                           % (aim["lean_mrad"][0], aim["lean_mrad"][1], max(aim["lean_sd_mrad"]), aim["off_before_mm"],
                              aim["off_before_z"], aim["drift_before"][0], aim["drift_before"][1],
                              aim["drift_after"][0], aim["drift_after"][1]))
        else:
            self._log_line("Camera's direction: kept as it was (%s)." % aim["why"])
        for row in report.get("markers") or []:
            self._log_line("Marker %d: %s; burned %.2f mm across, the camera reads %.2f mm (%+.1f %%)."
                           % (row["id"], self._calib_lift_text(row), row["side_burned"], row["side_seen"],
                              100.0 * (row["side_seen"] / row["side_burned"] - 1.0)))
        if not by_marker:
            for row in report["crosses"]:
                self._log_line("Cross at X%g Y%g: %s." % (row["lb"][0], row["lb"][1], self._calib_lift_text(row)))
        for line in report["notes"]:
            self._log_line("Calibration: %s." % line)
        report.update(session=session, tied_to=which, moved=moved,
                      lifts=[dict(lb=row["lb"], lift_mm=row["lift_mm"], lift_sd_mm=row["lift_sd_mm"],
                                  lift_from=row["lift_from"]) for row in report["crosses"]])
        self._calib_report("cross", report)
        return dict(report=report, model=fit.to_dict(), summary=(self._calib_candidate() or {}).get("summary"))

    @staticmethod
    def _calib_lift_text(row):
        """"1.8 mm above the bed (give or take 0.2)", for a tie report's row."""
        if row["lift_from"] == "fitted":
            return "%.1f mm %s the bed (give or take %.1f), from how it moves between the photos" % (
                abs(row["lift_mm"]), "below" if row["lift_mm"] < 0 else "above", row["lift_sd_mm"] or 0.0)
        if row["lift_from"] == "centred":
            return "taken as lying on the bed, from its centred photos only"
        return "taken as lying on the bed"

    def _api_closeup_calib_discard(self, data):
        """Throw the candidate away (the calibration in use, and the photos, stay as they are)."""
        had = os.path.exists(os.path.join(self.get_plugin_data_folder(), CLOSEUP_DIR, "camera_model_candidate.json"))
        self._calib_forget()                                 # whatever is in it: a damaged one can be thrown away too
        if had:
            self._log_line("Close-up calibration: the new attempt was discarded.")
        return dict(ok=True, discarded=had)

    def _calib_forget(self):
        for name in ("camera_model_candidate.json", "camera_model_candidate_report.json"):
            try:
                os.remove(os.path.join(self.get_plugin_data_folder(), CLOSEUP_DIR, name))
            except OSError:
                pass

    def _api_closeup_calib_accept(self, data):
        """Use the candidate camera model for close-ups. thickness_ok: true accepts one whose
        board looked much thicker or thinner than its stated thickness (the camera was moved on
        the head, so the calibration in use no longer says where it is). Refused for a candidate
        that is not tied to the beam, or whose numbers no camera could have
        (CameraModel.problems). The calibration it replaces is kept (_model_keep);
        closeup_calib_restore brings it back."""
        model = self._read_candidate()
        if model is None:
            raise ValueError("there is no new calibration to use: photograph the board and press Solve the lens first")
        if not model.residuals or "stage_b" not in model.residuals:
            raise ValueError("the new calibration is not lined up with the laser yet, so burns and close-ups would be "
                             "placed with a guess: burn the markers (or crosses), photograph them and press Line the camera up "
                             "with the laser first")
        wrong = model.problems()
        if wrong:
            raise ValueError("this calibration cannot be right and was not put in use: %s. Photograph the board and "
                             "solve again" % "; ".join(wrong))
        self._frame_file_guard(model.frame, "the new calibration's photos were taken",
                               "Photograph the board and the crosses again with the travel as it is now")
        thick = model.residuals.get("thickness") or {}
        if thick.get("refuse") and (data or {}).get("thickness_ok") is not True:
            raise ValueError("%s. Correct the thickness and press Solve the lens again. If the camera really was "
                             "moved on the head, press Use this calibration and answer OK when it asks whether the camera was moved"
                             % (thick["text"][:1].upper() + thick["text"][1:]))
        # the one in use is kept first, and the new one must be on disk before the candidate goes
        kept = self._model_keep()
        self._save_json(os.path.join(CLOSEUP_DIR, CAMERA_MODEL_FILE), model.to_dict(), must=True)
        self._camera_model = model
        self._closeup_base = None
        self._calib_forget()
        self._log_line("Close-up camera: the new calibration is in use%s."
                       % (" (the one before is kept as %s)" % kept if kept else ""))
        # the stand-off setting may now be outside what the camera covers: said, never changed here
        return dict(ok=True, model=model.to_dict(), kept=kept, standoff=self._standoff_status(model))

    # Every route the plugin serves and what it asks for. OctoPrint's own login check is off for
    # the blueprint (is_blueprint_protected) because LightBurn's network camera cannot log in or
    # send an API key, so each route that is not LightBurn's checks the VIEW permission itself.
    # None: open, by design (SECURITY.md lists them). A route missing from here fails a test.
    ROUTE_PERMISSIONS = {
        "/headcam.jpg": None,                                # LightBurn's camera: the last overview photo
        "/closeup.jpg": None,                                # LightBurn's camera: the last close-up image
        "/headcam.mjpg": None,                               # the same two as streams (route_hook)
        "/closeup.mjpg": None,
        "/closeup_preview.jpg": "VIEW",
        "/closeup_board.png": "VIEW",
        "/closeup_board.pdf": "VIEW",
        "/closeup_crosses.svg": "VIEW",
        "/closeup_markers.lbrn2": "VIEW",
        "/closeup_markers.svg": "VIEW",
        "/focus_ladder.gcode": "VIEW",                       # a file to download: asking for it sends nothing
        "/focus_ladder.json": "VIEW",
        "/closeup_calib/<session>/<int:n>.jpg": "VIEW",
        "/markers/<session>/seen.json": "VIEW",
        "/burns/<burn_id>.jpg": "VIEW",
    }

    def is_blueprint_protected(self):
        return False                      # LightBurn's camera routes are open; the rest check VIEW (ROUTE_PERMISSIONS)

    def is_blueprint_csrf_protected(self):
        return True

    def _pointer_light(self, on, config=None):
        """The pointer for jogging by hand (outside LightBurn): the 10W's beam at pointer_s_max
        (M3 S, static), or the crosshair. Goes off by itself after pointer_minutes."""
        timer = getattr(self, "_pointer_timer", None)
        if timer is not None:
            timer.cancel()
            self._pointer_timer = None
        if not on:
            kind = getattr(self, "_pointer_kind", None)
            self._bridge.send(["M5"] + (["M2002 T3 P0"] if kind == "cross" else []))
            self._pointer_kind = None
            return None
        config = config or self._checked_loose()
        d = self._laser_on_head()
        if d["toolhead"] in config_module.CROSSHAIR:
            self._bridge.send(["M5", "M2002 T3 P1"])
            self._pointer_kind = "cross"
        else:
            self._bridge.send(["M3 S%d" % config["pointer_s_max"]])
            self._pointer_kind = "spot"
        self._pointer_timer = threading.Timer(60.0 * config["pointer_minutes"], self._pointer_off_quietly)
        self._pointer_timer.daemon = True
        self._pointer_timer.start()
        self._log_line("Pointer on (%s) for %d min." % (
            "crosshair" if self._pointer_kind == "cross" else "beam at S%d of 255" % config["pointer_s_max"],
            config["pointer_minutes"]))
        return self._pointer_kind

    def _pointer_off_quietly(self):
        try:
            self._pointer_light(False)
            self._log_line("Pointer off (timed out).")
        except Exception:                                  # noqa: BLE001
            self._logger.exception("laserheightprobe: could not switch the pointer off")

    def _api_pointer(self, data):
        if data.get("on") and (self._running() or self._printer.is_printing()):
            raise ValueError("the printer is busy")
        b = self._grbl
        if data.get("on") and b is not None and b.context is not None \
                and (b.context.laser_armed()[0] or b.job_armed or b.state() not in ("Idle", "Alarm")):
            raise ValueError("LightBurn's laser is armed or its job is running: the pointer's M3 and M5 would "
                             "land in the middle of it")
        return dict(ok=True, pointer=self._pointer_light(bool(data.get("on"))))

    def _api_beam_offset(self, data):
        """Measure a module's beam offset from two jogs onto one dot (offsets.py).
        step "pin": the probe is on the head and its pin is on the dot. step "beam": the laser
        is on the head and its pointer is on the dot. Returns dx, dy to save (set_xy_offset)."""
        from . import offsets
        step = data.get("step")
        x, y, _z = gcode.position(self._bridge.run([], 15.0)) or (None, None, None)
        if x is None:
            raise ValueError("the printer did not report its position (M114)")
        if step == "pin":
            self._offset_pin = dict(x=x, y=y, time=time.time())
            self._write_json(PIN_FILE, self._offset_pin)
            self._log_line("Beam offset: pin on the dot at X%.3f Y%.3f. Now swap the laser in, power "
                           "cycle, home X Y Z, and put its pointer on the same dot." % (x, y))
            return dict(ok=True, pin=self._offset_pin)
        if step != "beam":
            raise ValueError("step must be pin or beam")
        pin = getattr(self, "_offset_pin", None) or self._read_json(PIN_FILE)
        if not pin:
            raise ValueError("record the pin on the dot first")
        d = self._detected or self._detect()
        if not d.get("laser"):
            raise ValueError("no laser is fitted")
        cross = None
        if d["toolhead"] in config_module.CROSSHAIR:
            cross = gcode.crosshair_offset(self._bridge.run(["M2002 T8"], 30.0))
            if cross is None:
                raise ValueError("the %s did not report its crosshair offset (M2002 T8)" % d["toolhead"])
        dx, dy = offsets.beam_offset((pin["x"], pin["y"]), (x, y), cross)
        module = d.get("module") or self._settings.get(["selected_module"])
        self._log_line("Beam offset for %s: dx %+.3f, dy %+.3f mm (pin X%.3f Y%.3f, %s X%.3f Y%.3f%s). Save it "
                       "to use it." % (module, dx, dy, pin["x"], pin["y"], "crosshair" if cross else "beam", x, y,
                                       ", crosshair offset %+.2f %+.2f" % cross if cross else ""))
        return dict(ok=True, module=module, dx=dx, dy=dy, pin=pin, beam=dict(x=x, y=y), crosshair=cross)

    def _api_bridge_laser(self, data):
        """Arm (laser: true) or disarm the laser for the current bridge mode."""
        if self._grbl is None or self._grbl.context is None:
            raise ValueError("pick a bridge mode first")
        config = self._checked_loose()
        if data.get("laser"):
            if self._grbl.state() not in ("Idle", "Alarm") and not self._grbl.job_armed:
                # a stream sent unarmed (a frame, a preview with the pointer) would start burning half-way
                raise ValueError("the head is still moving: arm the laser once LightBurn is idle")
            opens = self._door_opens
            self._door_check()
            self._laser_on_head()
            # the mode's heights are stored ones, and the touchscreen's kit setting can move the machine's
            # numbers under a mode that is set: the travel is read again before every arm (a change
            # withdraws the mode, and this is refused)
            self._soft_limits()
            # A burn must not start with the crosshair's shift on the head, nor with Fire held, nor meet
            # the M5 of the hand pointer's timer half-way.
            self._grbl.set_pointer(None)
            if getattr(self, "_pointer_kind", None):
                self._pointer_light(False)
            context = self._grbl.context
            if context is None:
                raise ValueError("the bridge mode was turned off while the laser was being armed: pick it again")
            with self._grbl.cond:
                if self._grbl.state() not in ("Idle", "Alarm") and not self._grbl.job_armed:
                    raise ValueError("LightBurn started sending while the laser was being armed: "
                                     "arm it once LightBurn is idle")
                context.laser_until = time.monotonic() + 60.0 * config["bridge_arm_minutes"]
            self._armed_with_the_door_shut(context, opens)
            self._log_line("LightBurn bridge: LASER ARMED for %d min." % config["bridge_arm_minutes"])
        else:
            self._grbl.context.laser_until = None
            # a job in progress ends in an alarm, as on a fault: LightBurn's remaining lines are refused
            # (after a quiet reset they were accepted and the head ran the rest of the job, beam off,
            # its relative moves read as absolute)
            ended = self._grbl.disarmed("the laser was disarmed in OctoPrint in the middle of the job: it was "
                                        "stopped, beam off. Arm again and start the job from the beginning")
            state = self._grbl.state()
            busy = ended or state not in ("Idle", "Alarm")       # an alarm stays: LightBurn's Stop clears it
            if busy and not ended:
                # queued lines, and the firmware's last power, would keep the beam on: stop now. A jog
                # is one line and is stopped quietly; anything else is stopped as an alarm too
                if state == "Jog":
                    self._grbl.reset()
                else:
                    self._grbl.fault("the laser was disarmed in OctoPrint mid-job: stopped, beam off. Press Stop "
                                     "in LightBurn")
            elif not busy:
                self._grbl.set_pointer(None)
            self._log_line("LightBurn bridge: laser disarmed%s." % (
                ": the job in progress was ended in an alarm, beam off" if ended
                else ": the running job was stopped, beam off" if busy else ""))
        return dict(ok=True, laser=bool(data.get("laser")))

    def _keep_json(self, name, value):
        path = os.path.join(self.get_plugin_data_folder(), name)
        try:
            if value is None:
                if os.path.exists(path):
                    os.remove(path)
            else:
                self._write_json(name, value)
        except Exception:                                    # noqa: BLE001
            self._logger.exception("could not keep %s", name)

    def _rotary_mark_stale(self, reason):
        """The stored rotary measurement no longer describes the object (the housing moved since
        it was taken): mark it stale. Rotary mode and translation refuse it until the rotary
        routine runs again, and a rotary bridge mode is dropped at once. Nothing without a
        measurement."""
        if self._rotary:
            self._api_rotary_stale(dict(reason=reason))

    def _api_rotary_profile(self, data):
        """Attach a measured crest profile (shoulder, neck, thread) to the stored measurement:
        profile [[y, r], ...] past the measured body, r the crest radius at Y. The cylinder's own
        body (body_from_y to body_to_y at the measured radius) is kept in front of it, and the
        burnable body is extended to the profile's last Y. The bridge then follows it."""
        r = self._rotary
        if not r or not r.get("complete"):
            raise ValueError("there is no complete rotary measurement to add a profile to")
        if r.get("stale"):
            raise ValueError("the rotary measurement is stale (%s): measure again first" % r["stale"]["reason"])
        s = r["summary"]
        R = (s.get("diameter") or r["params"]["diameter"]) / 2.0
        y_body = s.get("body_to_y_cylinder", s["body_to_y"])
        pts = sorted((float(y), float(rr)) for y, rr in (data.get("profile") or []))
        pts = [(y, rr) for y, rr in pts if y > y_body]
        if len(pts) < 2:
            raise ValueError("give at least two profile points past the body's end (Y%.1f)" % y_body)
        for y, rr in pts:
            if not 3.0 <= rr <= R * 1.2:
                raise ValueError("a profile radius of %.2f mm at Y%.1f is not plausible for a %.1f mm body"
                                 % (rr, y, 2 * R))
        prof = [[s["body_from_y"], R], [y_body, R]] + [[y, rr] for y, rr in pts]
        r["profile"] = prof
        r["profile_note"] = data.get("note") or "crest profile added %s" % time.strftime("%Y-%m-%d %H:%M")
        s["body_to_y_cylinder"] = y_body
        s["body_to_y"] = prof[-1][0]
        self._keep_rotary(r)
        self._log_line("Rotary profile added: %d points, Y%.1f to Y%.1f, radius %.2f down to %.2f mm; the burnable "
                       "body now ends at Y%.1f." % (len(pts), pts[0][0], pts[-1][0], max(p[1] for p in pts),
                                                    min(p[1] for p in pts), prof[-1][0]))
        return dict(ok=True, profile=prof, body_to_y=prof[-1][0])

    def _api_rotary_stale(self, data):
        """The object moved in the chuck (reseated, knocked, fell out): the stored rotary
        measurement no longer describes it. Mark it stale; rotary mode and translation refuse it
        until the rotary routine runs again. Drops a rotary bridge mode at once. Not an API command
        any more: _rotary_mark_stale calls it (was_complete is kept for the housing check that clears it)."""
        if not self._rotary:
            raise ValueError("there is no rotary measurement")
        reason = str(data.get("reason") or "the object moved in the chuck")
        was = (self._rotary.get("stale") or {}).get("was_complete", self._rotary.get("complete"))
        self._rotary["complete"] = False
        self._rotary["stale"] = dict(reason=reason, time=time.time(), was_complete=bool(was))
        self._keep_rotary(self._rotary)
        if self._grbl is not None and getattr(self._grbl.context, "mode", None) == "rotary":
            self._bridge_disarm("the rotary measurement is stale")
        self._log_line("Rotary measurement marked stale: %s. Measure the object again (Rotary tab, \"Measure again\")." % reason)

    def _calibration_report(self, raw):
        """Repeatability and the re-touch check over the Probe here results (calibration.report)."""
        if raw.get("calib_z_ref") is None:
            reference = None
        else:
            reference = dict(x=raw.get("calib_x"), y=raw.get("calib_y"), z=raw.get("calib_z_ref"),
                             machine_z=raw.get("calib_machine_z"), time=raw.get("calib_time"))
        try:
            return calibration.report(self._here.get("points"), reference)
        except calibration.CalibrationError:
            return None

    def _setting_number(self, key):
        """A number setting for the page to quote in a sentence: as saved if it is a number, else the default."""
        try:
            return config_module.number(key, self._settings.get([key]))
        except (SettingsError, TypeError):
            return DEFAULTS[key]

    def _bridge_status(self):
        b = self._grbl
        # the settings the page's sentences quote (the port LightBurn connects to, how long an arm lasts)
        said = dict(port=self._setting_number("bridge_port"), arm_minutes=self._setting_number("bridge_arm_minutes"))
        if b is None:
            return dict(said, enabled=False)
        c = b.context
        left = None
        if c is not None and c.laser_until is not None:
            left = max(0, int(c.laser_until - time.monotonic()))
        pointer = b.pointer_state()
        frame = b.frame() if hasattr(b, "frame") else None
        # alarm: why the bridge latched its alarm (state "Alarm"), or None. LightBurn's Stop, a
        # reconnect or setting the mode clears it; arming does not.
        return dict(said, enabled=True, client=self._grbl_client, state=b.state(), alarm=getattr(b, "error", None) or None,
                    mode=getattr(c, "mode", None), describe=getattr(c, "describe", None),
                    focus_z=getattr(c, "focus_z", None), dry_run=bool(getattr(c, "dry_run", False)),
                    slope=getattr(c, "slope", None),         # the bed slope this flat mode follows, or None
                    frame=dict(frame, age_s=int(time.time() - frame["time"])) if frame else None,
                    laser_seconds_left=left,
                    pointer=dict(pointer, until=None, seconds_left=max(0, int(pointer["until"] - time.monotonic()))
                                 if pointer.get("until") else None) if pointer else None)

    def gcode_received(self, comm_instance, line, *args, **kwargs):
        self._filament_quietly("on_received", line)        # filament: sensor lines (M119, or pushed by the firmware)
        door = gcode.door_event(line) if line else None
        if door is not None:
            self._door_seen(door)
        if line and "Laser security state" in line or line and "roll:" in line:
            seen = (self._security_seen or (0, {}))[1]
            report = gcode.laser_security([line])
            if report is None:                             # the attitude line, after the state
                report = gcode.laser_security(["Laser security state: 0x%x" % seen.get("state", 0), line]) \
                    if "state" in seen else None
            if report:
                self._security_seen = (time.time(), dict(seen, **report))
        if line and "Count" in line:
            try:
                self._b_frame_note(line)
            except Exception:                                # noqa: BLE001
                self._logger.exception("could not follow the rotary's angle")
        if line and "Soft endstops" in line and "Max:" in line:
            try:
                self._frame_heard(line)                      # the travel's ends, in the answer to any M211
            except Exception:                                # noqa: BLE001
                self._logger.exception("could not compare the machine's travel")
        fixed = gcode.unglue_ok(line)
        if fixed != line:
            self._logger.info("Repaired an ok glued into the laser report: %r" % line)
            line = fixed
        link = getattr(self, "_link", None)
        if link is not None:
            link.received(line)
        if self._bridge is None:
            return line
        return self._bridge.on_gcode_received(comm_instance, line, *args, **kwargs)

    # -- the rotary's angle frame across power cycles -------------------------

    def _b_frame_note(self, line):
        """Every M114 reply: remember B, and on the first one after a connect, spot a reset.
        A power cycle makes the firmware call wherever B was "B0" (B 0, step count 0); the old
        reading becomes part of the shift, so jobs keep the measured object's angles."""
        b = gcode.b_position([line])
        if b is None:
            return
        match = _COUNT_B_RE.search(line)
        count = int(match.group(1)) if match else None
        f = self._b_frame
        if f.get("check"):
            f["check"] = False
            last = float(f.get("last_b") or 0.0)
            hang = getattr(self, "_hang", None) or {}
            reset = abs(b) < 1e-6 and count == 0
            if reset and hang.get("last_b") is not None and not hang.get("reset_seen"):
                # After the guard's power cut the angle is put back by hand (G92 B, the hang's own note):
                # a shift here as well would turn the next band by the same angle twice. This once only.
                hang["reset_seen"] = True
                self._write_json(HANG_FILE, hang)
                f["last_b"] = b
                self._b_frame_save(force=True)
                self._log_line("Reconnected after the guard cut the power: the rotary's angle waits for your G92 B.")
                return
            if reset and abs(last) > 1e-6:
                if hang.get("last_b") is not None:
                    # another power cycle after the G92: carried over below, so it must not be sent again
                    hang["angle"] = ("the angle you put back was carried over the last power cycle: do not send G92 again. "
                                     "Home (G28) if you have not")
                    self._write_json(HANG_FILE, hang)
                f["shift"] = float(f.get("shift") or 0.0) + last
                f["last_b"] = 0.0
                self._b_frame_save(force=True)
                self._log_line("The rotary's angle count was reset (a power cycle) with B at %.2f: "
                               "jobs keep the measured object's angles (B shift now %+.2f)." % (last, f["shift"]))
                return
        if f.get("last_b") != b:
            f["last_b"] = b
            self._b_frame_save()

    def _b_frame_reconnected(self):
        self._b_frame["check"] = True

    def _b_frame_new_measurement(self):
        """A rotary measurement fixes the object's angles in today's firmware frame."""
        self._b_frame["shift"] = 0.0
        self._b_frame_save(force=True)

    def _b_frame_save(self, force=False):
        now = time.time()
        if not force and now - self._b_frame_saved < 2.0:
            return
        self._b_frame_saved = now
        # every two seconds of a rotary burn, on the serial reader's thread: no wait for the disk
        # (sync) there; the forced saves (a disconnect, a new measurement) do wait
        self._save_json(B_FRAME_FILE, dict(last_b=self._b_frame.get("last_b", 0.0),
                                           shift=self._b_frame.get("shift", 0.0), at=now), sync=force)

    HEATERS = ("M104", "M109", "M140", "M190")

    def gcode_queuing(self, comm_instance, phase, cmd, cmd_type, gcode_, *args, **kwargs):
        """With a laser fitted, refuse to heat (the start of any 3D print) and cancel the print:
        laser jobs never heat, and a 3D print would drive the laser head round the bed.
        Also where a waiting purifier gear change goes: straight after a laser-off line, tagged
        so the sent hook keeps it out of the bridge's count.
        First of all: G-code that is harmful on this firmware, and a print that would move with
        the bed mesh switched off (_bed_queuing)."""
        screened = self._bed_queuing(cmd, kwargs.get("tags") or set())
        if screened is not None:
            return screened
        held = self._filament_quietly("on_queuing", cmd, gcode_, kwargs.get("tags"))   # filament: a job's M600 / M25 / M76
        if held is not None:
            return held
        if self._air is not None and gcode_ not in self.HEATERS:
            extra = self._air.queuing(cmd)
            if extra:
                return [(cmd, cmd_type)] + [(line, None, {AIR_TAG}) for line in extra[1:]]
        if gcode_ not in self.HEATERS:
            return None
        if not _heats(cmd):
            return None                                    # a heater off is always fine
        detected = self._detected or {}
        if not detected.get("laser"):
            # a 3D print head, or nothing detected yet (just connected): a laser never heats, so
            # refusing here costs a laser nothing
            if self._thermal_state() == "disabled":
                return self._refuse_heat(cmd, "ThermalRunaway is off (it was turned off for the laser, "
                                              "whose missing bed reads as -14 C). Press \"Get ready to 3D "
                                              "print\" on the OctoBurn tab first")
            return None
        printing = self._printer.is_printing() or self._printer.is_paused()
        why = ("the %s is fitted (M1006 \"%s\"): refused \"%s\"%s. Fit the 3D print head and power "
               "cycle first" % (self._detected.get("module") or "laser", self._detected.get("toolhead"),
                                cmd.strip(), ", and cancelled the print" if printing else ""))
        self._log_line("Laser fitted: " + why + ".")
        self._plugin_manager.send_plugin_message(self._identifier, dict(
            type="refused", title="Heating refused: a laser is fitted", message=why))
        if printing:
            threading.Thread(target=self._printer.cancel_print, name="laserheightprobe-cancel",
                             daemon=True).start()
        return (None,)

    def _refuse_heat(self, cmd, why):
        printing = self._printer.is_printing() or self._printer.is_paused()
        why = "refused \"%s\"%s: %s" % (cmd.strip(), " and cancelled the print" if printing else "", why)
        self._log_line("3D print head: " + why + ".")
        self._plugin_manager.send_plugin_message(self._identifier, dict(
            type="refused", title="Heating refused: ThermalRunaway is off", message=why))
        if printing:
            threading.Thread(target=self._printer.cancel_print, name="laserheightprobe-cancel",
                             daemon=True).start()
        return (None,)

    THERMAL_PLUGIN = "ThermalRunaway"

    def _thermal_state(self):
        """"enabled", "disabled" or "missing": the ThermalRunaway plugin, which must be on for 3D
        printing and off with a laser fitted (no bed thermistor: -14 C, and it sends M112)."""
        try:
            info = self._plugin_manager.get_plugin_info(self.THERMAL_PLUGIN, require_enabled=False)
        except Exception:                                    # noqa: BLE001
            return "missing"
        if info is None:
            return "missing"
        return "enabled" if getattr(info, "enabled", False) else "disabled"

    def _thermal_saved(self):
        """ThermalRunaway's state after the next restart: "enabled" or "disabled" (OctoPrint keeps
        disabled plugins in config.yaml, plugins._disabled)."""
        disabled = self._settings.global_get(["plugins", "_disabled"]) or []
        return "disabled" if self.THERMAL_PLUGIN in disabled else "enabled"

    def _set_thermal(self, on):
        """Enable or disable ThermalRunaway the way OctoPrint's Plugin Manager does: the
        plugins._disabled list in config.yaml, saved; a restart applies it."""
        disabled = list(self._settings.global_get(["plugins", "_disabled"]) or [])
        if on and self.THERMAL_PLUGIN in disabled:
            disabled.remove(self.THERMAL_PLUGIN)
        elif not on and self.THERMAL_PLUGIN not in disabled:
            disabled.append(self.THERMAL_PLUGIN)
        self._settings.global_set(["plugins", "_disabled"], disabled)
        self._settings.save(force=True)
        if self._thermal_saved() != ("enabled" if on else "disabled"):
            raise ValueError("could not save ThermalRunaway's state in OctoPrint's settings")
        self._thermal_restart = self._thermal_state() != self._thermal_saved()

    def _swap_status(self):
        thermal = self._thermal_state()
        try:
            saved = self._thermal_saved() if thermal != "missing" else "missing"
        except Exception:                                    # noqa: BLE001
            saved = thermal
        return dict(thermal=thermal, thermal_saved=saved, mesh_loaded=self._mesh_loaded(),
                    restart=thermal != saved and thermal != "missing")

    def _api_ready_to_print(self, data):
        """With the 3D print head back on: the print mesh back (if the laser map is loaded) and
        ThermalRunaway on. Refused with a laser fitted."""
        d = self._detect()
        if d.get("laser"):
            raise ValueError("a laser is fitted (M1006 \"%s\"): fit the 3D print head and power cycle first"
                             % d.get("toolhead"))
        done = []
        if self._mesh_loaded():
            self._api_map_restore({})
            done.append("the print mesh is back")
        if self._thermal_state() == "disabled" or self._thermal_saved() == "disabled":
            self._set_thermal(True)
            done.append("ThermalRunaway is saved as enabled (restart OctoPrint to apply)")
        self._log_line("Ready to 3D print: %s." % ("; ".join(done) if done else "nothing to change"))
        return dict(ok=True, done=done, restart=self._swap_status()["restart"], swap=self._swap_status())

    def _api_ready_for_laser(self, data):
        """With a laser fitted: ThermalRunaway off (it would send M112 on the laser's -14 C bed)."""
        d = self._detect()
        if not d.get("laser"):
            raise ValueError("no laser is fitted (M1006 \"%s\")" % d.get("toolhead"))
        done = []
        if self._thermal_state() == "enabled" or self._thermal_saved() == "enabled":
            self._set_thermal(False)
            done.append("ThermalRunaway is saved as disabled (restart OctoPrint to apply)")
        self._log_line("Ready for the laser: %s." % ("; ".join(done) if done else "nothing to change"))
        return dict(ok=True, done=done, restart=self._swap_status()["restart"], swap=self._swap_status())

    # -- what is fitted ---------------------------------------------------

    def _detect(self):
        """Ask the printer what is fitted: M1006 (toolhead), M114 (B only while the rotary is
        online) and, for a laser, M2002 S1 (its safety state and attitude). Picks the module
        when M1006 names it. Returns the detected dict, also kept for the status."""
        head = gcode.toolhead(self._bridge.run(["M1006"], 30.0))
        online, unusable = gcode.rotary_online(self._bridge.run([], 15.0))
        security = None
        laser = config_module.is_laser(head)
        if laser:
            asked = time.time()
            # The report comes from the laser a moment after the ok; the dwell waits for it.
            security = gcode.laser_security(self._bridge.run(["M2002 S1"], 30.0))
            # The report comes from the laser about a second after the ok (seen on the A350):
            # the receive hook keeps it, so wait for one newer than the question.
            deadline = time.time() + 3.0
            while security is None and time.time() < deadline:
                seen = self._security_seen
                if seen and seen[0] >= asked and "roll" in seen[1]:
                    security = seen[1]
                    break
                time.sleep(0.1)
        if laser:
            try:
                self._door_read()                          # the door, or that there is none (no enclosure)
            except ValueError as exception:
                self._logger.info("%s", exception)
        try:
            self._frame_probe()                            # where the travel ends, and the touchscreen's kit setting
        except Exception as exception:                     # noqa: BLE001 - what is fitted is still worth knowing
            self._logger.info("could not read the machine's travel or its kit setting: %s", exception)
        modules = config_module.parse_modules(self._settings.get(["laser_modules"]))
        module = config_module.module_for_toolhead(modules, head)
        if module and module != self._settings.get(["selected_module"]):
            self._store(dict(selected_module=module))
            self._log_line("Detected the %s (M1006 \"%s\"): selected it." % (module, head))
        self._detected = dict(at=time.time(), toolhead=head, laser=laser, module=module,
                              module_known=bool(module) or not laser, rotary=online,
                              rotary_unusable=unusable, security=security,
                              will_fire=None if security is None else security.get("state") == 0)
        # "module" only says whose cable is in. on_head and problem say whether it can burn from where
        # it is (2026-11-27: the 2W IR was reported as fitted while it lay beside the machine).
        self._detected["on_head"] = _laser_seated(self._detected) if laser and security else (None if laser else False)
        self._detected["problem"] = jobio.seated_problem(self._detected) if laser else None
        self._plugin_manager.send_plugin_message(self._identifier, dict(type="detected",
                                                                       detected=self._detected))
        return self._detected

    def _note_homed_head(self, wait=40.0):
        """After a home: was the 10W seated (safety state 0) or another head, typically the probe?"""
        # 40 s from when the G28 was sent (fixed, not tied to the home's end): the detection's
        # questions would queue behind the home. Until it has run the note is empty, and the
        # rotary measurement refuses as if X had not been homed with the 10W.
        time.sleep(wait)
        try:
            d = self._detect() if not self._running() else (self._detected or {})
        except Exception:                                    # noqa: BLE001
            d = self._detected or {}
        sec = (d or {}).get("security")
        if sec is None:
            return
        self._homed_head = "laser" if sec.get("state", 1) == 0 else "probe"
        self._log_line("Homed with the %s on the head." % ("10W seated" if self._homed_head == "laser" else "probe (the laser not seated)"))

    def _detect_quietly(self, delay=2.0):
        """_detect after a connect, unless something else is using the printer."""
        time.sleep(delay)
        for _ in range(60):                       # at startup the printer can connect first
            if self._bridge is not None:
                break
            time.sleep(0.5)
        try:
            if self._bridge is None or not self._printer.is_operational():
                return
            if self._running() or self._printer.is_printing() or self._printer.is_paused():
                return
            self._detect()
        except Exception:                                  # noqa: BLE001
            self._logger.exception("laserheightprobe: could not detect what is fitted")

    def _api_rotary_template(self, data):
        """A LightBurn project (.lbrn2) of the stored rotary measurement: tool layers only (the
        measured body, the seam, the chuck side and the probe touches), with LightBurn's rotary
        diameter set to the measured one. Returned as text for the page to save."""
        from . import lbrn
        if not self._rotary:
            raise ValueError("there is no rotary measurement: measure the object first (Rotary tab, \"Measure a new object\")")
        y_origin = _number(data, "y_origin", -XY_BOX, XY_BOX, default=None)
        module = self._settings.get(["selected_module"])
        text, summary = lbrn.rotary_template(self._rotary, y_origin=y_origin, module=module)
        name = "rotary-%.1fmm-%s.lbrn2" % (summary["diameter"],
                                          time.strftime("%Y%m%d-%H%M", time.localtime(
                                              self._rotary.get("finished") or time.time())))
        return dict(filename=name, content=text, summary=summary)

    def _api_detect(self, data):
        if self._running():
            raise ValueError("a probe job is running")
        if self._printer.is_printing() or self._printer.is_paused():
            raise ValueError("the printer is busy with a job")
        return dict(detected=self._detect())

    # -- recent burns -----------------------------------------------------
    #
    # A burn through the LightBurn bridge (beam on, power above 0) is tracked by burns.BurnTracker
    # through the bridge's burn_watch. Once the bridge has been idle burns.IDLE_S after it, the
    # job goes into burns.json and, with burn_closeup_after on, the 10W photographs the burned
    # area (a normal close-up, which disarms the bridge). A refusal is kept in the entry. A job
    # that was stopped or ended in an alarm gets its entry and no close-up.

    def _burns(self):
        """The burn history (burns.json in the data folder), read on first use."""
        history = getattr(self, "_burn_history", None)
        if history is None:
            from . import burns
            history = self._burn_history = burns.BurnHistory(self.get_plugin_data_folder(), logger=self._logger)
        return history

    def _burns_tracker(self):
        tracker = getattr(self, "_burn_tracker", None)
        if tracker is None:
            from . import burns
            tracker = self._burn_tracker = burns.BurnTracker()
        return tracker

    def _burns_start(self):
        """Watch the LightBurn bridge's burns (called once the bridge is listening)."""
        if self._grbl is None:
            return
        for entry in self._burns().entries():
            if (entry.get("closeup") or {}).get("status") in ("running", "starting"):
                # OctoPrint restarted during its close-up
                self._burns().update(entry["id"], closeup=dict(entry["closeup"], status="stopped",
                                                               message="Interrupted: OctoPrint restarted during the close-up."))
        self._grbl.burn_watch = self._burns_tracker().move
        self._grbl.stop_watch = self._burns_tracker().stopped
        self._grbl.rehearse_watch = self._rehearsal_tracker().move
        threading.Thread(target=self._burns_loop, name="laserheightprobe-burns", daemon=True).start()

    def _burns_loop(self):
        while not self._grbl_stop.is_set():
            try:
                self._burns_step()
            except Exception:                                # noqa: BLE001
                self._logger.exception("burn history")
            self._grbl_stop.wait(1.0)

    def _burns_step(self):
        """One look: a burn close-up that has finished, then a burn that has finished (its new
        history entry is returned)."""
        pending = getattr(self, "_burn_pending", None)
        if pending is not None and (pending["job"] is None or not pending["job"].is_alive()):
            self._burn_pending = None
            self._burns_closeup_done(pending)
        if self._grbl is None:
            return None
        state = self._grbl.state()
        rehearsal = self._rehearsal_tracker().step(state)
        if rehearsal is not None:
            self._rehearsal_record(rehearsal)
        job = self._burns_tracker().step(state)
        return self._burns_record(job) if job is not None else None

    def _rehearsal_tracker(self):
        """What a dry run WOULD have burned (the same tracker as for burns, fed with the moves before
        their power is zeroed). Never in the burn history: nothing burned."""
        tracker = getattr(self, "_rehearse_tracker", None)
        if tracker is None:
            from . import burns
            tracker = self._rehearse_tracker = burns.BurnTracker()
        return tracker

    def _rehearsal_record(self, job):
        from . import burns
        entry = dict(burns.entry_for(job, None), dry_run=True, id="rehearsal-%d" % int(time.time()))
        self._log_line("Rehearsal finished (beam off): it would burn %.0f mm, LightBurn X%.1f..%.1f Y%.1f..%.1f."
                       % (entry["burn_mm"], entry["bounds"][0], entry["bounds"][2], entry["bounds"][1], entry["bounds"][3]))
        if self._queue is not None:
            self._queue.burn_finished(entry)
        return entry

    def _burns_watts(self, job):
        watts = self._air_watts()
        if not watts and job.get("module"):
            watts = purifier_mod.module_watts(config_module.TOOLHEADS.get(job["module"]))
        return watts or None

    def _burns_record(self, job):
        """A finished burn: into the history, then its close-up, or why there is none."""
        from . import burns
        # kept whole (a flat job's burned lines too), for the markers or crosses of the camera calibration
        self._last_burn = burns.last_record(job)
        self._save_json(burns.LAST_FILE, burns.pack(self._last_burn))
        entry = burns.entry_for(job, self._burns_watts(job))
        if not self._settings.get_boolean(["burn_closeup_after"]):
            closeup = dict(status="off", message="Close-up after a burn is off in the settings.")
        elif job.get("alarm"):
            closeup = dict(status="skipped", message="The job ended in an alarm, so no close-up.")
        elif job.get("stopped"):
            # Stop in LightBurn, a disconnect, a disarm or an alarm since cleared: whoever stopped it
            # is at the machine, and the head must not set off by itself ten seconds later (a
            # close-up also withdraws the mode and the arm)
            closeup = dict(status="skipped", message="The job was stopped before it finished, so no close-up.")
        elif job.get("mode") != "flat" or not job.get("box"):
            closeup = dict(status="skipped", message="%s job: close-ups are for flat work only."
                           % ("Surface" if job.get("mode") == "surface" else "Rotary"))
        elif self._queue_busy():
            closeup = dict(status="skipped", message="The job queue is running, so no close-up between its bands.")
        elif self._burns_no_camera(job):
            closeup = dict(status="skipped", message="No camera on the %s, so no close-up." % self._burns_no_camera(job))
        elif self._door_now() != "closed":
            # the head moves by itself: never while the door may be open for someone reaching in
            # (nor on an old reading: asked again, nor with no enclosure to say it is shut)
            closeup = dict(status="skipped", message="The enclosure door is %s, so no automatic close-up (the head would "
                                                     "move by itself)." % ("open" if self._door_known() == "open"
                                                                           else "not known to be shut"))
        else:
            closeup = None
        entry = self._burns().add(dict(entry, closeup=closeup or dict(status="starting", message="Starting the close-up."),
                                       image=False))
        if closeup is None:
            closeup = self._burns_closeup_start(entry["id"], job)
            entry = self._burns().update(entry["id"], closeup=closeup) or entry
        self._burns_changed()
        energy = entry.get("energy_j")
        self._log_line("Burn finished: %.0f s%s, LightBurn X%.1f..%.1f Y%.1f..%.1f. %s"
                       % (entry["duration_s"], ", %.0f J" % energy if energy else "",
                          entry["bounds"][0], entry["bounds"][2], entry["bounds"][1], entry["bounds"][3],
                          closeup["message"]))
        if self._queue is not None:
            self._queue.burn_finished(entry)             # the job queue checks it against the band's plan
        return entry

    def _burns_no_camera(self, job):
        """The name of the fitted (or the job's) laser module if it has no camera, else None.
        Only the 10W has one; with an unknown module the close-up's own checks decide."""
        detected = self._detected or {}
        toolhead = detected.get("toolhead")
        if toolhead and not config_module.has_camera(toolhead):
            return detected.get("module") or toolhead
        module = job.get("module")
        if module and not config_module.has_camera(config_module.TOOLHEADS.get(module, module)):
            return module
        return None

    def _burns_target(self, job):
        """(box, height) for a burn's close-up: the burned bounds padded and clipped to the
        work area, and the burned surface's height above the bed (the job's focus less the
        bed's). Raises ValueError with the reason it cannot be worked out."""
        from . import burns
        if job.get("focus_z") is None:
            raise ValueError("the job's focus height is not known")
        config = self._checked_loose()
        bed, _ = self._bed_focus(config, job.get("module"))
        h = burns.surface_height(job["focus_z"], bed)
        hi = config_module.RANGES["closeup_height"][1]
        if h > hi:
            raise ValueError("the burned surface is %.1f mm above the bed, more than a close-up allows (%g mm)" % (h, hi))
        return burns.closeup_box(job["box"], job.get("area")), h

    def _burns_closeup_start(self, burn_id, job):
        """Start the close-up of a finished burn; the entry's close-up status either way."""
        try:
            box, h = self._burns_target(job)
            self._burns_obstacle_check(box, h)
            out = self._api_closeup(dict(box=box, height=h))
        except Exception as exception:                       # noqa: BLE001 - kept in the entry instead
            return dict(status="refused", message="No close-up: %s." % str(exception).rstrip("."))
        self._burn_pending = dict(id=burn_id, job=self._job, box=box, height=h)
        n = out.get("tiles") or 0
        return dict(status="running", box=box, height=h,
                    message="Close-up: %d tile%s at height %.1f mm, about %.0f s."
                            % (n, "" if n == 1 else "s", h, out.get("seconds") or 0.0))

    def _burns_closeup_done(self, pending):
        """A burn's close-up has finished: keep its crop over the burned area, or why not."""
        from . import burns
        job, burn_id, history = pending["job"], pending["id"], self._burns()
        if history.get(burn_id) is None:
            return                                           # cleared meanwhile
        base = dict(box=pending["box"], height=pending["height"])
        if getattr(job, "result", None) is None:
            if getattr(job, "aborted", False):
                history.update(burn_id, closeup=dict(base, status="stopped", message="The close-up was stopped."))
            else:
                history.update(burn_id, closeup=dict(base, status="failed", message="Close-up failed: %s"
                                                     % (getattr(job, "error", None) or "unknown error")))
            self._burns_changed()
            return
        try:
            jpeg, dpm = self._closeup_bytes(), (self._closeup_last or {}).get("dpm")
            if jpeg is None or not dpm:
                raise ValueError("no close-up image")
            history.save_image(burn_id, burns.crop_closeup(jpeg, dpm, pending["box"]))
        except Exception as exception:                       # noqa: BLE001
            history.update(burn_id, closeup=dict(base, status="done", message="Close-up taken, but the crop "
                                                 "was not saved: %s" % exception))
            self._burns_changed()
            return
        history.update(burn_id, image=True, closeup=dict(base, status="done", message="Close-up taken."))
        self._burns_changed()

    def _burns_changed(self):
        """Tell open tabs the history changed (a skipped or refused close-up sends nothing else)."""
        try:
            self._plugin_manager.send_plugin_message(self._identifier, dict(type="burns"))
        except Exception:                                    # noqa: BLE001
            self._logger.debug("burns message not sent", exc_info=True)

    def _burns_obstacle_check(self, box, h):
        """The close-up's h is the tallest thing under its module sweep. A stored obstacle taller
        than the burned surface under that sweep would break that, and nobody is watching an
        automatic close-up: refuse (ValueError). Plans only when such an obstacle exists."""
        taller = [ob for ob in self._obstacles() if float(ob.get("top", 0.0)) > h + 0.5]
        if not taller:
            return
        sweep = self._api_closeup_plan(dict(box=box, height=h))["sweep_lb"]
        for ob in taller:
            x0, y0, x1, y1 = ob["box"]
            if sweep[0] < x1 and x0 < sweep[2] and sweep[1] < y1 and y0 < sweep[3]:
                raise ValueError("%s (%.0f mm tall) is under the close-up's path: take the close-up by hand "
                                 "with its height, or take it away and clear it from the obstacle list"
                                 % (ob.get("name") or "an obstacle", float(ob.get("top", 0.0))))

    def _burns_status(self):
        from . import burns
        entries = self._burns().entries()
        unsaved = self._burns().save_error
        if unsaved:
            self._damage("burns.json", "it could not be saved (%s): the list of burns on disk is older than this one"
                         % unsaved)
        elif str(self._damaged.get("burns.json", "")).startswith("it could not be saved"):
            del self._damaged["burns.json"]
        shown = entries[-burns.SHOW:][::-1]
        for e in shown:
            e["image_url"] = "plugin/laserheightprobe/burns/%s.jpg" % e["id"] if e.get("image") else None
        return dict(enabled=bool(self._settings.get_boolean(["burn_closeup_after"])), entries=shown, total=len(entries))

    def _api_burns_clear(self, data):
        """Wipe the burn history and its photos."""
        n = self._burns().clear()
        self._log_line("Recent burns cleared (%d)." % n)
        self._burns_changed()
        return dict(ok=True, cleared=n)

    @octoprint.plugin.BlueprintPlugin.route("/burns/<burn_id>.jpg", methods=["GET"])
    def burn_image(self, burn_id):
        """/plugin/laserheightprobe/burns/<id>.jpg: a burn's close-up crop (Recent burns). Needs
        the VIEW permission (the tab is its only reader); only ids in the history are served."""
        if not self._allowed("VIEW"):
            return flask.abort(403)
        path = self._burns().image_path(burn_id)
        if path is None:
            return flask.abort(404)
        try:
            with open(path, "rb") as handle:
                jpeg = handle.read()
        except OSError:
            return flask.abort(404)
        return flask.Response(jpeg, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})

    # =====================================================================================
    # -- 3D printing: filament run-out (filament.py) ---------------------------------------
    #
    # Everything for the filament feature in this file is in this block, except the import and ten
    # marked lines ("filament:"): two in on_settings_save, one each in on_after_startup, on_shutdown,
    # on_event, the received / queuing / sent hooks, _status_light and __plugin_load__.
    #
    # Off by default (filament_monitor). With the print head fitted (M1006 "3DP") and a job
    # printing, the sensor is read (M119 every filament_poll_s, or the patched firmware's pushed
    # lines). A run-out, an M600 in the job or the card's Change filament pauses the print through
    # OctoPrint, then retracts, lifts and parks. OctoPrint asks every plugin for lines to add to its
    # "beforePrintResumed" script (the octoprint.comm.protocol.scripts hook, gcode_script below):
    # that is where the way back is handed over, so it runs before the job's next line whichever
    # Resume was pressed. The card's Resume checks the sensor and the head's position first.

    # Added to the table here, not where it is first written, so that the feature stays in this block.
    COMMAND_PERMISSIONS = dict(COMMAND_PERMISSIONS, filament_change="PROBE", filament_unload="PROBE",
                               filament_load="PROBE", filament_purge="PROBE", filament_resume="PROBE",
                               filament_learn="PROBE", filament_time_polls="PROBE", filament_read="PROBE",
                               filament_settings="PROBE")

    _filament_guard = threading.Lock()

    def _fil(self):
        """The filament controller (filament.Controller), made on first use: once, whichever
        thread asks first (a serial hook can run before on_after_startup)."""
        controller = getattr(self, "_filament", None)
        if controller is None:
            with self._filament_guard:
                controller = getattr(self, "_filament", None)
                if controller is None:
                    controller = self._filament = filament_mod.Controller(self)
        return controller

    def _filament_quietly(self, what, *args):
        """A hook's call into the filament controller: a fault there never reaches the serial threads."""
        try:
            return getattr(self._fil(), what)(*args)
        except Exception:                                    # noqa: BLE001
            self._logger.exception("filament: %s", what)
            return None

    def _filament_start(self):
        self._fil()
        threading.Thread(target=self._filament_loop, name="laserheightprobe-filament", daemon=True).start()

    def _filament_loop(self):
        """Once a second, in a thread of its own: is an M119 due, has a poll gone unanswered, is it
        time for the nozzle's standby. Sends nothing unless a job is printing with the print head
        fitted and the monitor on, or a print waits here for a filament change."""
        while getattr(self, "_frame_watching", True):
            time.sleep(1.0)
            try:
                if self._printer.is_operational():
                    self._fil().tick()
            except Exception:                                # noqa: BLE001
                self._logger.exception("filament: the monitor's clock")

    def gcode_script(self, comm_instance, script_type, script_name, *args, **kwargs):
        """octoprint.comm.protocol.scripts: (prefix, postfix) for OctoPrint's GCODE scripts. Only
        "beforePrintResumed" while a print is held for a filament change gets anything: the way back,
        as the postfix, so it also follows whatever the user's own resume script does."""
        self.bed_script_hook(comm_instance, script_type, script_name)     # the bed-mesh guard takes its hold at a print's start
        return self._filament_quietly("on_script", script_type, script_name)

    def _api_filament_change(self, data):
        return self._fil().change()

    def _api_filament_unload(self, data):
        return self._fil().move_filament("unload")

    def _api_filament_load(self, data):
        return self._fil().move_filament("load")

    def _api_filament_purge(self, data):
        return self._fil().move_filament("purge")

    def _api_filament_resume(self, data):
        return self._fil().resume(override_empty=data.get("override_empty") is True,
                                  moved_ok=data.get("moved_ok") is True)

    def _api_filament_learn(self, data):
        return self._fil().learn()

    def _api_filament_time_polls(self, data):
        return self._fil().time_polls(data.get("count", filament_mod.TIMING_POLLS))

    def _api_filament_read(self, data):
        return self._fil().read()

    def _api_filament_settings(self, data):
        values = data.get("values")
        if not isinstance(values, dict):
            raise ValueError("values is missing")
        return self._fil().save_settings(dict(values, lengths_measured=data.get("lengths_measured") is True))

    # -- end of the filament block -----------------------------------------------------------

    # -- the API ----------------------------------------------------------

    def is_api_protected(self):
        return True

    def get_api_commands(self):
        return dict((name, []) for name in self.COMMAND_PERMISSIONS)

    def on_api_command(self, command, data):
        needed = self.COMMAND_PERMISSIONS.get(command)
        if needed is None:
            return flask.abort(400, "unknown command")
        if not self._allowed(needed):
            return flask.abort(403, "you do not have permission to do that")
        handler = getattr(self, "_api_" + command, None)
        if handler is None:
            return flask.abort(400, "unknown command")
        if self._bridge is None:
            return flask.make_response(flask.jsonify(error="still starting up"), 503)
        try:
            result = handler(data or {})
        except (ValueError, EspError) as exception:
            return flask.make_response(flask.jsonify(error=str(exception)), 400)
        except Exception as exception:                       # noqa: BLE001
            self._logger.exception("api command %s failed", command)
            return flask.make_response(flask.jsonify(error=str(exception)), 500)
        return flask.jsonify(result or dict(ok=True))

    def on_api_get(self, request):
        if not self._allowed("VIEW"):
            return flask.abort(403)
        if (getattr(request, "args", None) or {}).get("light"):
            return flask.jsonify(self._status_light())
        return flask.jsonify(self._status())

    def _status_light(self):
        """What the safety display shows (the status strip, the armed and alarm bars, the sidebar):
        the part of the status the page asks for every few seconds (GET ...?light=1). Only state the
        plugin already holds: no serial traffic, nothing written, and no file read except the short
        obstacle list while a framed flat job is being checked. _status() is this plus the rest."""
        job = self._job
        running = self._running()
        moving = None if running else self._moving           # a routine that is not a job: Stop reaches it too
        return dict(
            running=running or moving is not None,
            mode=job.mode if running else (moving["mode"] if moving else None),
            phase=job.phase if running else ("moving" if moving else None),
            progress=self._progress if running else (
                dict(type="progress", mode=moving["mode"], message="%s is moving the head."
                     % (moving["what"][:1].upper() + moving["what"][1:])) if moving else None),
            purifier=self._air.status() if self._air is not None else None,
            door=dict(state=self._door[1], time=self._door[0],
                      age_s=int(max(0.0, time.time() - self._door[0]))) if self._door else None,
            swap=self._part("swap", self._swap_status),
            homed_head=getattr(self, "_homed_head", None),
            flat_focus=self._flat_focus_status(),
            platform_height=self._platform_now(),
            # where the machine's travel ends against where it ended when the heights were set, and the
            # touchscreen's kit setting against what the owner says is fitted (frame.py)
            frame=self._part("frame", self._frame_status,
                             default=dict(recorded=None, machine=None, changed=False, message=None)),
            kit=self._part("kit", self._kit_status, default=dict(flag=None, fitted=None, mismatch=False, why=None)),
            ready=self._part("ready", self._ready_checks, default=[dict(
                key="status", level="bad", text="The checklist could not be made: a stored file is damaged (see the "
                                                "message at the top of the tab).", fix=None)]),
            focus_after_frame=bool(self._settings.get_boolean(["focus_after_frame"])),
            flat_hop=self._flat_hop_now(),                   # false: no lift on long moves (the page warns while it is)
            auto_mode=dict(enabled=bool(self._settings.get_boolean(["auto_mode"])),
                           paused=bool(getattr(self, "_auto_paused", False)), why=getattr(self, "_auto_why", None),
                           flat_height=float(self._settings.get(["flat_focus_height"]) or 0.0)),
            rotary=self._part("rotary", self._rotary_status),
            closeup_image=self._closeup_exists(),
            bridge=self._bridge_status(),
            job=self._part("job", self._queue_status),      # the job queue (jobrunner.py): held in memory
            detected=self._detected,
            height_map=self._part("height_map", self._map_summary),
            mesh=self._part("mesh", lambda: dict(
                loaded=bool(self._mesh), at=(self._mesh or {}).get("loaded_at"),
                toolhead=((self._mesh or {}).get("backup") or {}).get("toolhead"),
                warning=self._mesh_warning), default=dict(loaded=bool(self._mesh), warning=self._mesh_warning)),
            # the Setup page's Minimum steps not done (setup_guide.py): before "damaged", which then names a failure
            setup_left=self._part("setup_left", lambda: setup_guide.left(setup_guide.steps(self._setup_facts()))),
            damaged=[dict(what=what, why=why) for what, why in sorted(self._damaged.items())],
            bed_mesh=self._bed_status_light(),
            filament=self._filament_quietly("status"),       # filament: the Filament card
            build=BUILD,                                     # which build of the fork answers (_build.py)
        )

    def _rotary_status(self):
        r = self._rotary
        if not r:
            return None
        return dict(r.get("summary") or {}, complete=r.get("complete"), finished=r.get("finished"),
                    stale=r.get("stale"), last_check=r.get("last_check"),
                    last_verify=dict((r.get("last_verify") or {}), points=None) or None,
                    partial=bool(getattr(self, "_rotary_partial", None)))

    def _status(self):
        raw = self._config()
        missing = config_module.heights_missing(raw)
        try:
            config = routine_config(raw, require_heights=False)
            settings_error = None
        except SettingsError as exception:
            config, settings_error = None, str(exception)
        modules = config["laser_modules"] if config else []
        selected = config_module.find_module(modules, raw.get("selected_module"))
        part = self._part
        # the parts made from stored files first: what they find damaged is in the light status' list
        parts = dict(
            calibration_report=part("calibration_report", lambda: self._calibration_report(raw)),
            obstacles=part("obstacles", self._obstacles, default=[]),
            dot=part("dot", lambda: dict(last=self._dot_last, calibrated=self._dot_calibrated()),
                     default=dict(last=None, calibrated=False)),
            table=part("table", lambda: self._table(selected, None) if self._last else None),
            here=part("here", lambda: self._here_table(selected)),
            headcam=part("headcam", self._headcam_status),
            closeup=part("closeup", self._closeup_status),
            burns=part("burns", self._burns_status),
            # the Calibrate tab's Focus ladder card: its defaults and the focus offset that can be gone back to
            focus_ladder=part("focus_ladder", self._focus_ladder_status),
            # the Calibrate tab's Bed slope card: the stored slope, a measured candidate, the switch
            bed_plane=part("bed_plane", self._bed_plane_status),
        )
        printing = part("printing", self._bed_status)
        # last: it reads what the parts above found (and keeps it for the polled status' setup_left)
        parts["setup"] = part("setup", lambda: self._setup_status(parts, printing))
        return dict(
            self._status_light(),
            log=list(self._log),
            error=self._last_error,
            settings_error=settings_error,
            settings_refused=getattr(self, "_settings_refused", None),     # the last save, if it was refused
            heights=dict(safe_z=raw.get("safe_z"), z_floor=raw.get("z_floor"), missing=missing),
            tap_test=bool(raw.get("tap_test")),
            points=raw.get("points") or "",
            modules=modules,
            selected_module=selected["name"] if selected else None,
            calibration_report=parts["calibration_report"],
            calibration=dict(x=raw.get("calib_x"), y=raw.get("calib_y"), z_ref=raw.get("calib_z_ref"),
                             machine_z=raw.get("calib_machine_z"), time=raw.get("calib_time")),
            last=self._last,
            obstacles=parts["obstacles"],
            dot=parts["dot"],
            table=parts["table"],
            here=parts["here"],
            session=dict(ok=self._session.ok, at=self._session.at, reason=self._session.reason),
            pin=self._pin,
            here_max_descent=raw.get("here_max_descent"),
            flat_bed_z=raw.get("flat_bed_z"),
            headcam=parts["headcam"],
            closeup=parts["closeup"],
            burns=parts["burns"],
            focus_ladder=parts["focus_ladder"],
            bed_plane=parts["bed_plane"],
            printing=printing,
            setup=parts["setup"],
            here_square_size=raw.get("here_square_size"),
            here_square_n=raw.get("here_square_n"),
            esp_url=raw.get("esp_url"),
            # settings and fixed sizes the page's sentences quote, so the page never states a number of its own
            quoted=self._quoted(),
        )

    # -- the Setup page (setup_guide.py) ---------------------------------------------------

    def _setup_facts(self):
        """What the guided setup is worked out from: settings and what the plugin holds in memory, plus
        the facts read from files (the camera calibration, the red dot, burns, markers, stored meshes),
        kept from the last full status in _setup_seen. No file, no serial line: the polled status uses it."""
        s = self._settings
        d = self._detected
        b = self._grbl
        ctx = getattr(b, "context", None) if b is not None else None
        try:
            modules = config_module.parse_modules(s.get(["laser_modules"]))
        except (SettingsError, ValueError, TypeError):
            modules = []
        name = (d or {}).get("module") or s.get(["selected_module"])
        module = config_module.find_module(modules, name) if modules else None

        def number(key):
            try:
                value = s.get([key])
                return None if value is None or value == "" else float(value)
            except (TypeError, ValueError):
                return None
        door = self._door[1] if self._door else None
        seen = self._setup_seen or {}
        return dict(
            ticks=s.get(["setup_ticks"]),
            detected=None if d is None else dict(laser=bool(d.get("laser")), module=d.get("module"),
                                                 toolhead=d.get("toolhead"),
                                                 security=(d.get("security") or {}).get("state", 0)),
            door=None if door is None else ("open" if door == "open" else "shut"),
            no_door=self._door_none is not None,
            thermal=self._thermal_state(),
            homed=bool(self._homed),
            auto_home=bool(s.get_boolean(["auto_home"])),
            bridge=b is not None,
            bridge_setting=bool(s.get_boolean(["bridge_enabled"])),
            bridge_port=self._setting_number("bridge_port"),
            lightburn_connected=bool(self._grbl_client) if b is not None else False,
            mode=getattr(ctx, "mode", None),
            focus_z=getattr(ctx, "focus_z", None),
            flat_bed_z=number("flat_bed_z"),
            focus_offset=(module or {}).get("focus_offset"),
            module_name=(module or {}).get("name") or name,
            probe=bool(str(s.get(["esp_url"]) or "").strip()),
            platform_height=self._platform_now(),
            kit=self._kit_status(),                          # the touchscreen's kit setting against the owner's answer
            module_gap=number("module_gap"),
            module_gap_default=DEFAULTS["module_gap"],
            beam_offset=(number("bridge_offset_x"), number("bridge_offset_y")),
            beam_offset_default=(DEFAULTS["bridge_offset_x"], DEFAULTS["bridge_offset_y"]),
            backlash_x=number("bridge_backlash_x"),
            purifier=dict(enabled=bool(s.get_boolean(["purifier_enabled"])),
                          linked=bool(str(s.get(["purifier_ha_url"]) or "").strip()
                                      and str(s.get(["purifier_switch"]) or "").strip()),
                          sensor=bool(str(s.get(["purifier_pm25"]) or "").strip())),
            has_camera=None if not (d and d.get("laser") and d.get("toolhead")) else bool(
                config_module.has_camera(d.get("toolhead"))),
            touchscreen=bool(str(s.get(["headcam_url"]) or "").strip()),
            height_map=bool(self._map),
            filament=dict((key, bool(s.get(["filament_" + name]))) for key, name in (  # filament: the Setup page's run-out step
                ("monitor", "monitor"), ("lengths", "lengths_set"), ("polarity", "polarity_learned"), ("timed", "poll_timed"))),
            # from files: as the last full status found them (None: not read yet)
            camera_libs=seen.get("camera_libs"), overview=seen.get("overview"), camera_model=seen.get("camera_model"),
            standoff=seen.get("standoff"), dot_calibrated=seen.get("dot_calibrated"), burns=seen.get("burns"),
            markers=seen.get("markers"), meshes=seen.get("meshes"),
        )

    def _setup_status(self, parts, printing):
        """The Setup page, for the full status: the facts the status' parts read from files are kept
        (a part that could not be made leaves its facts unknown), then the steps are worked out."""
        def made(name):                                      # None from a part that failed is not "none"
            return parts.get(name) is not None or "status: " + name not in self._damaged
        closeup = parts.get("closeup")
        seen = {}
        if closeup is not None:
            model = closeup.get("model")
            seen.update(camera_libs=bool(closeup.get("available")), standoff=closeup.get("standoff"))
            if model is not None:
                kept = self._camera_model                    # what the status' part just read
                since = model.get("since")
                seen["camera_model"] = dict(
                    z_range=model.get("z_range"), bed_plane=getattr(kept, "bed_plane", None) is not None,
                    since=time.strftime("%Y-%m-%d", time.localtime(since)) if since else None)
            else:
                seen["camera_model"] = None
            m = closeup.get("markers")
            seen["markers"] = None if not m else dict(ok=bool(m.get("ok")), found=len(m.get("ids") or []),
                                                      rms=m.get("rms"), message=m.get("message"))
        if parts.get("dot") is not None:
            seen["dot_calibrated"] = bool(parts["dot"].get("calibrated"))
        if parts.get("burns") is not None:
            seen["burns"] = int(parts["burns"].get("total") or 0)
        if made("headcam"):
            seen["overview"] = parts.get("headcam") is not None
        if printing is not None:
            seen["meshes"] = len(printing.get("stored") or [])
        self._setup_seen = seen
        return setup_guide.summary(self._setup_facts())

    def _api_setup_tick(self, data):
        """A manual tick on the Setup page (id, done true/false), dated today. Saved as a setting; nothing moves."""
        data = data or {}
        ticks = setup_guide.tick(self._settings.get(["setup_ticks"]), data.get("id"), data.get("done"),
                                 time.strftime("%Y-%m-%d"))
        self._store(dict(setup_ticks=ticks))
        return dict(ok=True, id=data.get("id"), done=data.get("done"), setup=setup_guide.summary(self._setup_facts()))

    def _quoted(self):
        from . import rotary_gcode
        left, front, right, back = rotary_gcode.MODULE_REACH
        return dict(overview=[self._setting_number(k) for k in ("headcam_x", "headcam_y", "headcam_z")],
                    rotary_head_y_limit=self._setting_number("rotary_head_y_limit"),
                    module_reach=dict(left=left, right=right, front=front, back=back, margin=rotary_gcode.OBSTACLE_MARGIN))

    def _map_summary(self):
        m = self._map
        if not m:
            return None
        keep = ("created", "module", "points", "range", "worst", "rms", "slope_deg", "warnings", "base",
                "start", "spacing", "grid", "nodes", "tolerance", "focus_gap", "free_nodes", "source")
        return dict((k, m.get(k)) for k in keep)

    def _table(self, module, datum):
        last = self._last or {}
        points = last.get("points") or []
        if not points:
            return None
        invert = bool(self._settings.get_boolean(["lightburn_invert"]))
        offset = module["focus_offset"] if module else None
        rows = results.table(points, offset, last.get("reference"),
                             last.get("datum") if datum is None else datum, invert)
        return dict(rows=rows, text=results.as_text(rows, module["name"] if module else None),
                    module=module["name"] if module else None, offset=offset, invert=invert)

    def _here_table(self, module):
        points = self._here.get("points") or []
        invert = bool(self._settings.get_boolean(["lightburn_invert"]))
        offset = module["focus_offset"] if module else None
        rows = results.table(points, offset, None, self._here.get("datum"), invert)
        return dict(rows=rows, text=results.as_text(rows, module["name"] if module else None) if rows else "",
                    module=module["name"] if module else None, offset=offset, invert=invert,
                    last=rows[-1] if rows else None)

    # -- jobs ---------------------------------------------------------------

    def _start(self, points, mode, config):
        with self._lock:
            if self._running():
                raise ValueError("a job is already running")
            if mode != "tap":
                self._refuse_while_moving()
            if not self._printer.is_operational():
                raise ValueError("the printer is not connected")
            if self._printer.is_printing() or self._printer.is_paused():
                raise ValueError("the printer is busy with a job")
            if self._grbl is not None and self._grbl_client is not None and self._grbl.state() != "Idle":
                raise ValueError("LightBurn is running a job through the bridge")
            if mode != "tap":
                self._bridge_disarm("a probe job started")
            if mode in ("job", "calibrate") and not points:
                raise ValueError("there are no points to measure")
            if self._mesh and mode != "tap":
                # Levelling on would flatten what the probe measures (and a map made from that
                # would cancel the compensation), and the job's G28 can turn levelling off.
                raise ValueError("a height map is loaded in the printer. Press Restore print mesh "
                                 "before probing")
            module = config_module.find_module(config["laser_modules"], config["selected_module"])
            if mode in ("job", "calibrate"):
                self._log.clear()
            self._progress = None
            self._last_error = None
            started = {"here": "Probing here.", "tap": "Tap test: the pin deploys, then tap it."}.get(
                mode, "Started: %d point%s." % (len(points), "" if len(points) == 1 else "s"))
            self._on_message(dict(type="started", mode=mode, message=started))
            # The tap test moves nothing, so it holds nothing. Everything else holds a print
            # until the head is back up.
            if mode != "tap":
                self._hold(True)
            try:
                self._job = _Job(self, self._bridge, self._esp(config), self._on_message, config, points,
                                 mode=mode, module=module, clock=self._clock, logger=self._logger,
                                 session=self._session)
                self._job.start()
            except Exception:
                self._finished()
                raise
        return dict(started=True)

    def _api_here(self, data):
        """Probe here: lower the head from where the user jogged it, and come back up."""
        config = self._checked_loose()
        if not config["esp_url"]:
            raise ValueError(config_module.NO_PROBE)         # before "do the tap test", which needs it too
        if not self._session.ok:
            raise ValueError("do the tap test first (%s)" % self._session.reason)
        self._pin = "up"
        if data.get("square"):
            # From the panel, so it can differ from the saved defaults; same ranges.
            try:
                size = config_module.number("here_square_size", data.get("size", config["here_square_size"]))
                n = config_module.number("here_square_n", data.get("n", config["here_square_n"]))
            except SettingsError as exception:
                raise ValueError(str(exception))
            shape = str(data.get("shape") or "square")
            from .probe import SHAPES
            if shape not in SHAPES:
                raise ValueError("the pattern must be one of %s" % ", ".join(sorted(SHAPES)))
            config = dict(config, here_square=dict(size=size, n=n, shape=shape))
        if data.get("height") not in (None, "") or data.get("top") not in (None, ""):
            from .routine import HERE_FROM_CLEAR, HERE_FROM_WINDOW
            if data.get("top") not in (None, ""):
                # the head drops to 6 mm above this without probing, the pin stowed: it must be a
                # height the plugin can vouch for, at or above the bed (or the probe's own floor)
                # (the bed: the top of what is fitted on it, if anything is)
                low = self._bed_z(config) - 1.0 if config.get("flat_bed_z") is not None else config.get("z_floor")
                if low is None:
                    raise ValueError("top cannot be checked: neither the bed height nor z_floor is set. Touch the "
                                     "bare bed and press \"Use last result as bed\" (then height, above the bed, works too)")
                top = _number(data, "top", low, Z_BOX - HERE_FROM_CLEAR,
                              what="top (the object's top, a probe trigger Z)")
            else:
                if config.get("flat_bed_z") is None:
                    raise ValueError("%s: the height is measured from the bed" % config_module.NO_BED_HEIGHT.rstrip("."))
                height = _number(data, "height", 0.0, 300.0, what="the height above the bed")
                top = self._bed_z(config) + height        # above what is fitted on the bed
            config = dict(config, here_from=dict(top=round(top, 3), z=round(top + HERE_FROM_CLEAR, 3),
                                                 window=HERE_FROM_WINDOW))
        if data.get("repeat"):
            if data.get("square"):
                raise ValueError("a repeat run is over one spot, not a square")
            try:
                config = dict(config, **calibration.forced_samples(data.get("repeat")))
            except calibration.CalibrationError as exception:
                raise ValueError(str(exception))
        return self._start([], "here", config)

    def _api_rotary_translate(self, data):
        """Translate an uploaded LightBurn rotary file (data.path, an OctoPrint local file) into
        a Snapmaker B-axis file next to it, from the stored rotary result and the selected
        module's focus offset. Explicit only: nothing translates on upload."""
        import re
        from . import rotary_gcode
        if not self._rotary or not self._rotary.get("complete"):
            raise ValueError("there is no complete rotary measurement: measure the object first (Rotary tab, \"Measure a new object\")")
        path = str(data.get("path") or "")
        if not path:
            raise ValueError("give the path of the uploaded LightBurn file")
        config = self._checked_loose()
        module = config_module.find_module(config["laser_modules"],
                                           data.get("module") or config["selected_module"])
        surface = rotary_gcode.Surface(self._rotary, module["focus_offset"] if module else None)
        summary = self._rotary["summary"]
        y_origin = _number(data, "y_origin", -XY_BOX, XY_BOX, default=summary["body_from_y"])
        y_sign = _number(data, "y_sign", -1, 1, default=rotary_gcode.Y_SIGN, whole=True, unit="")
        b_sign = _number(data, "b_sign", -1, 1, default=rotary_gcode.B_SIGN, whole=True, unit="")
        if y_sign not in (1, -1) or b_sign not in (1, -1):
            raise ValueError("y_sign and b_sign must be 1 or -1")
        source = self._file_manager.path_on_disk("local", path)
        with open(source, "r") as f:
            lines = f.read().splitlines()
        out, report = rotary_gcode.translate(lines, surface, y_origin, y_sign=y_sign, b_sign=b_sign,
                                             b_shift=float(self._b_frame.get("shift") or 0.0),
                                             envelope=self._module_envelope(config, module))
        target = str(data.get("output") or (re.sub(r"\.[^./]*$", "", path) + ".snapmaker.gcode"))
        if target == path:
            raise ValueError("the output must not overwrite the LightBurn file")
        body = ("\n".join(out) + "\n").encode("utf-8")
        self._file_manager.add_file("local", target, _bytes_file(target, body), allow_overwrite=True)
        self._log_line("Rotary: translated %s to %s (%d burn moves, Y%.1f to Y%.1f, B%.1f to B%.1f)."
                       % (path, target, report["burn_moves"], report["y_from"], report["y_to"],
                          report["b_from"], report["b_to"]))
        return dict(ok=True, output=target, report=report, module=module["name"] if module else None,
                    y_origin=y_origin, y_sign=y_sign, b_sign=b_sign)

    def _api_rotary(self, data):
        """The rotary routine: runout, axis, ends. data: the rotary parameters (rotary_job)."""
        from . import rotary_job
        config = self._checked_loose()
        if not config["esp_url"]:
            raise ValueError(config_module.NO_PROBE)         # before "do the tap test", which needs it too
        if not self._session.ok:
            raise ValueError("do the tap test first (%s)" % self._session.reason)
        # Any head may be on for the home: the measurement is tagged with this home's X frame and a
        # later X home marks it stale (2026-11-24: the housing check now finds the housing however X
        # was homed). Refused only when X is not known to be homed: not since the printer connected
        # and no housing check since OctoPrint started.
        if not (getattr(self, "_homed", False) or getattr(self, "_frame_checked", False)) and not data.get("check"):
            # (with the head unknown, after a restart, the housing check may run: it reads the
            # frame and restores the note when it matches a 10W-frame measurement)
            # the burns happen in the laser's frame; X homes ~12 mm differently with the probe on
            raise ValueError("X is not known to be homed: home (G28), or run the housing check, first")
        raw = dict(data.get("params") or {})
        # The housing reference constants come from the settings unless the job gives its own.
        for key, setting in (("ref_offset", "rotary_ref_offset"), ("ref_slope", "rotary_ref_slope"),
                             ("ref_housing_z", "rotary_ref_housing_z")):
            if raw.get(key) is None:
                raw[key] = config.get(setting)
        if raw.get("head_y_limit") is None:
            raw["head_y_limit"] = config.get("rotary_head_y_limit")
        if raw.pop("seed", None) == "last" or data.get("check") or data.get("seed_params"):
            self._rotary_seed(raw)
        if data.get("check"):
            raw.update(steps=["reference"], check_only=True)
        if raw.get("resume") is True:
            earlier = getattr(self, "_rotary_partial", None) or self._rotary
            if not earlier:
                raise ValueError("there is no earlier rotary result to resume from")
            raw["resume"] = earlier
        try:
            p = rotary_job.params(raw)
        except rotary_job.RotaryError as exception:
            raise ValueError(str(exception))
        return self._start([], "rotary", dict(rotary_job.probe_config(config, p), rotary=p))

    def _rotary_seed(self, raw):
        """Start from the last measurement instead of a Probe here: its axis, top and ends, its
        housing as the reference to compare with (the routine shifts the start by however far
        the housing has moved), and its limits. What the caller gave wins."""
        last = self._rotary or {}
        s = last.get("summary") or {}
        ref = last.get("reference") or {}
        if s.get("axis_x") is None or s.get("top_z") is None or ref.get("centre_x") is None:
            raise ValueError("there is no earlier complete measurement to start from: Probe here on the top of "
                             "the object and press \"Measure a new object\" (Rotary tab)")
        before = last.get("params") or {}
        seed = dict(axis_x=s["axis_x"], crown=s["top_z"], free_end_guess=s.get("body_from_y"),
                    chuck_end_guess=s.get("body_to_y"), ref_x=ref["centre_x"],
                    seed_ref=dict(centre_x=ref["centre_x"], z=ref["z"]),
                    y_chuck_limit=before.get("y_chuck_limit"), max_diameter=before.get("max_diameter"))
        for key, value in seed.items():
            if raw.get(key) is None and value is not None:
                raw[key] = value

    def _api_rotary_verify(self, data):
        """Touch the object where the stored measurement says its top is, at 4 positions along it
        and 4 angles: how far rotary mode's focus would be off (about 10 minutes, probe on)."""
        if not self._rotary or not self._rotary.get("complete"):
            raise ValueError("there is no complete rotary measurement to verify")
        s = self._rotary.get("summary") or {}
        lo, hi = s.get("body_from_y"), s.get("body_to_y")
        if lo is None or hi is None:
            raise ValueError("the measurement has no body ends to spread the touches over")
        n = _number(data, "positions", 2, 8, default=4, whole=True, unit="")
        inset = min(20.0, (hi - lo) / 4.0)
        ys = [round(lo + inset + (hi - lo - 2 * inset) * i / float(n - 1), 1) for i in range(n)]
        angles = checks.numbers(data.get("angles") or [0.0, 90.0, 180.0, 270.0], "angles", -720.0, 720.0,
                                most=16, unit="degrees")
        params = dict(steps=["verify"], verify_against=self._rotary, verify_ys=ys, verify_angles=angles,
                      verify_b_shift=float(self._b_frame.get("shift") or 0.0),
                      diameter=s.get("diameter"))
        return self._api_rotary(dict(params=params, seed_params=True))

    def _api_rotary_check(self, data):
        """Has the rotary moved? Two touches on the housing, compared with the last measurement's
        (about a minute, probe on). Moved sideways: the measurement is marked stale."""
        return self._api_rotary(dict(data, check=True))

    def _api_rotary_turn(self, data):
        """Turn the rotary by `by` degrees (default 90) or to `to`, for levelling the object with a
        spirit level a quarter turn at a time. The pin is stowed and the head goes up (never down)
        to ROTARY_TURN_Z, or 10 mm over the highest crown measured, before B moves."""
        self._refuse_while_running()
        ctx = getattr(self._grbl, "context", None) if self._grbl is not None else None
        if ctx is not None and (ctx.laser_until is not None or self._grbl.state() != "Idle"):
            raise ValueError("the laser is armed or LightBurn is busy: disarm (or wait) before turning the rotary")
        lines = self._bridge.run([], 30.0)
        found, b = gcode.position(lines), gcode.b_position(lines)
        if found is None:
            raise ValueError("M114 did not report the position")
        if b is None or any("B unusable" in line for line in lines):
            raise ValueError("the printer does not report a usable rotary (no B in M114)")
        if data.get("to") is not None:
            target = _number(data, "to", -720.0, 720.0, unit="degrees")
        else:
            target = b + _number(data, "by", -720.0, 720.0, default=90.0, unit="degrees")
        if not -720.0 <= target <= 720.0:
            raise ValueError("B%.1f is outside -720 to 720 degrees" % target)
        crowns = [((self._rotary or {}).get("params") or {}).get("crown")]
        crowns += [s.get("crown") for s in (self._rotary or {}).get("stations") or []]
        crowns = [c for c in crowns if isinstance(c, (int, float))]
        lift = max([ROTARY_TURN_Z] + [c + 10.0 for c in crowns])
        d = self._detected or {}
        laser_seated = _laser_seated(d)
        if not laser_seated:
            self._esp().stow()          # the probe is (or may be) on the head: its pin must be up
            self._pin = "up"
        commands = ["G90"]
        if found[2] < lift - 1e-6:
            commands.append("G0 Z%.3f F%d" % (lift, int(self._config().get("z_feed") or 600)))
        commands.append("G0 B%.3f F1200" % target)
        after = gcode.b_position(self._bridge.run(commands, 120.0))
        if after is None or abs(after - target) > 0.05:
            raise ValueError("B is at %s, not %.2f" % (after, target))
        if ctx is not None:
            self._grbl.set_context(ctx)  # the bridge re-reads the position: B moved under it
        self._log_line("Rotary turned to B%.1f (head at Z%.1f or above%s)."
                       % (after, max(found[2], lift), "" if laser_seated else ", pin stowed"))
        return dict(ok=True, b=after, z=max(found[2], lift))

    def _api_tap_test(self, data):
        config = self._checked_loose()
        if data.get("assume"):
            config = dict(config, tap_assumed=True)
        return self._start([], "tap", config)

    def _api_here_datum(self, data):
        index = int(data.get("index", -1))
        if not 0 <= index < len(self._here["points"]):
            raise ValueError("there is no result %d" % (index + 1))
        self._here["datum"] = index
        self._keep_here()
        return dict(ok=True)

    def _api_here_clear(self, data):
        self._refuse_while_running()
        self._here = dict(points=[], datum=None)
        self._keep_here()
        return dict(ok=True)

    def _api_here_as_bed(self, data):
        """Use a Probe here result on the bare bed as the flat bed's height, so a later Probe
        here can start from an object's height above it."""
        points = self._here["points"]
        index = int(data.get("index", len(points) - 1))
        if not 0 <= index < len(points):
            raise ValueError("there is no Probe here result to use: touch the bare bed first")
        platform = self._platform_now()
        if platform:
            # the bed height is the BARE platform's: a touch on what is fitted would be counted twice
            raise ValueError("the bed height is the bare laser platform's, and \"What is on the bed\" says something "
                             "%g mm tall is fitted: take it off and set that to the bare platform first, or type the "
                             "bed height in the settings" % platform)
        self._kit_guard(data, "setting the bed height")      # it would move with the touchscreen's kit setting
        z = points[index]["z"]
        self._store(dict(flat_bed_z=z))
        self._log_line("Flat bed: Probe here result %d, trigger Z%.3f, is the bed now." % (index + 1, z))
        return dict(ok=True, bed_z=z)

    def _api_here_as_reference(self, data):
        """Use a Probe here result as the calibration's reference touch (step 1)."""
        points = self._here["points"]
        index = int(data.get("index", len(points) - 1))
        if not 0 <= index < len(points):
            raise ValueError("there is no Probe here result to use")
        p = points[index]
        self._store(dict(calib_x=p["x"], calib_y=p["y"], calib_z_ref=p["z"],
                         calib_machine_z=p.get("machine_z"), calib_time=time.time()))
        self._log_line("Reference for the focus calibration: Probe here result %d, trigger Z%.3f."
                       % (index + 1, p["z"]))
        return dict(ok=True, z_ref=p["z"])

    def _api_start(self, data):
        if "points" in data:
            self._api_save_points(data)
        config = self._checked()
        return self._start(config["points"], "job", config)

    def _api_calibrate_probe(self, data):
        config = self._checked()
        x, y = _number(data, "x", -XY_BOX, XY_BOX), _number(data, "y", -XY_BOX, XY_BOX)
        point = config_module.parse_points("%.4f %.4f" % (x, y))[0]
        return self._start([point], "calibrate", config)

    def _api_abort(self, data):
        self._stop_job("stopped by the user")
        return dict(ok=True)

    def _refuse_while_running(self):
        if self._running():
            raise ValueError("a job is running: wait for it to finish or stop it first")

    def _read_position(self):
        self._refuse_while_running()
        lines = self._bridge.run([], 30.0)
        found = gcode.position(lines)
        if found is None:
            raise ValueError("M114 did not report the position")
        steps = gcode.z_steps_per_mm(self._bridge.run(["M92"], 30.0))
        return found, gcode.count_z(lines, steps)

    def _api_position(self, data):
        """The head position from M114, and where the pin is in the selected module's frame
        (head + that module's pin offset; 0, 0 while it is unmeasured)."""
        try:
            config = routine_config(self._config(), require_heights=False)
        except SettingsError as exception:
            raise ValueError("the settings are not valid: %s" % exception)
        (x, y, z), machine_z = self._read_position()
        module = config_module.find_module(config["laser_modules"], config["selected_module"]) or {}
        dx, dy = module.get("dx"), module.get("dy")
        return dict(x=x, y=y, z=z, machine_z=machine_z,
                    pin_x=round(x + (dx or 0.0), 3), pin_y=round(y + (dy or 0.0), 3),
                    xy_calibrated=dx is not None and dy is not None)

    def _api_set_height(self, data):
        """Set safe_z or z_floor: typed, or captured from the head's current Z (M114)."""
        which = data.get("which")
        if which not in config_module.HEIGHTS:
            raise ValueError("which must be safe_z or z_floor")
        value = _float(data, "value", required=False)
        if value is None:
            (_, _, value), _ = self._read_position()
        merged = self._config()
        merged[which] = value
        try:
            routine_config(merged, require_heights=False)
        except SettingsError as exception:
            raise ValueError(str(exception))
        self._store({which: value})
        self._log_line("%s set to Z%.3f." % (which, value))
        return dict(ok=True, which=which, value=value)

    def _api_set_xy_offset(self, data):
        """Save a module's probe pin offset (pin minus beam), or clear it."""
        config = self._checked_loose()
        name = str(data.get("module") or "")
        if not any(m["name"] == name for m in config["laser_modules"]):
            raise ValueError("there is no laser module called %r" % name)
        if data.get("clear"):
            dx = dy = None
        else:
            limit = config_module.XY_OFFSET_LIMIT
            dx, dy = _number(data, "dx", -limit, limit), _number(data, "dy", -limit, limit)
        text = config_module.set_module_fields(self._settings.get(["laser_modules"]), name, dx=dx, dy=dy)
        self._store(dict(laser_modules=text))
        self._log_line("Probe XY offset for %s: %s." % (name, "cleared" if dx is None else "%+.3f, %+.3f mm" % (dx, dy)))
        return dict(ok=True, module=name, dx=dx, dy=dy)

    def _api_save_points(self, data):
        text = str(data.get("text", data.get("points", "")) or "")
        points = config_module.parse_points(text)
        self._store(dict(points=text))
        return dict(ok=True, count=len(points))

    def _api_grid(self, data):
        points = config_module.grid(data.get("x0"), data.get("y0"), data.get("x1"), data.get("y1"),
                                    data.get("nx"), data.get("ny"))
        return dict(text=config_module.format_points(points), count=len(points))

    def _api_select_module(self, data):
        config = self._checked_loose()
        name = str(data.get("name") or "")
        if not any(m["name"] == name for m in config["laser_modules"]):
            raise ValueError("there is no laser module called %r" % name)
        self._store(dict(selected_module=name))
        return dict(ok=True)

    def _api_set_offset(self, data):
        """Save a module's focus offset: typed, from a laser focus Z, or from touch + focal."""
        config = self._checked_loose()
        name = str(data.get("module") or "")
        if not any(m["name"] == name for m in config["laser_modules"]):
            raise ValueError("there is no laser module called %r" % name)
        warning = None
        if data.get("clear"):
            offset = None
        elif _float(data, "offset", required=False) is not None:
            offset = _float(data, "offset")
        else:
            z_ref = self._settings.get(["calib_z_ref"])
            if z_ref is None:
                raise ValueError("probe the reference spot first (calibration step 1)")
            if _float(data, "laser_focus_z", required=False) is not None:
                focus = _float(data, "laser_focus_z")
            else:
                focus = results.laser_focus_from_touch(_float(data, "touch_z"),
                                                       _float(data, "focal_distance"))
            offset = results.focus_offset(focus, z_ref)
            warning = results.machine_offset_check(z_ref, self._settings.get(["calib_machine_z"]),
                                                   focus, _float(data, "laser_machine_z", required=False))
        text = config_module.set_module_offset(self._settings.get(["laser_modules"]), name, offset)
        self._store(dict(laser_modules=text, selected_module=name))
        self._log_line("Focus offset for %s: %s." % (name, "cleared" if offset is None else "%+.3f mm" % offset))
        return dict(ok=True, module=name, offset=offset, warning=warning)

    def _api_table(self, data):
        config = self._checked_loose()
        name = data.get("module") or config["selected_module"]
        module = config_module.find_module(config["laser_modules"], name)
        datum = data.get("datum")
        datum = int(datum) if datum not in (None, "") else None
        return self._table(module, datum) or dict(rows=[], text="")

    # -- the height map -------------------------------------------------------

    @staticmethod
    def _map_gap(config):
        """The laser module's gap (its lowest point to its focus) a height map is checked against:
        the Module gap setting, the same one the close-ups and the obstacle guard use (until
        settings version 3 the height map had its own, map_focus_gap: see on_settings_migrate)."""
        return config.get("module_gap")

    def _api_map_build(self, data):
        """Fit the last job's points to the firmware mesh. Moves nothing."""
        config = self._checked_loose()
        last = self._last or {}
        if not last.get("points"):
            raise ValueError("run the automatic job over the object first: its points make the map")
        try:
            built = heightmap.build(last["points"], last.get("machine_shift"),
                                    tolerance=config["map_tolerance"], focus_gap=self._map_gap(config))
        except heightmap.MapError as exception:
            raise ValueError(str(exception))
        built.update(created=time.time(), module=last.get("module"), points=len(last["points"]),
                     complete=last.get("complete"), platform=self._platform(config),   # probed on what is fitted now
                     frame=machine_frame.as_list(self._frame_machine))   # where the machine's travel ends, if read
        if last.get("complete") is False:
            built["warnings"].append("The job did not finish: the map is made from the %d points it "
                                     "measured." % len(last["points"]))
        if last.get("xy_calibrated") is False:
            built["warnings"].append("%s has no measured probe XY offset, so the map sits off the "
                                     "beam by that offset." % (last.get("module") or "This module"))
        self._map = built
        self._write_json(MAP_FILE, built)
        self._write_json(BED_MAP_FILE, built)
        self._log_line("Height map from %d points: range %.3f mm, worst miss %+.3f mm, lowest point "
                       "X%.2f Y%.2f (focus LightBurn there)." % (
                           built["points"], built["range"], built["worst"]["miss"],
                           built["base"]["x"], built["base"]["y"]))
        for warning in built["warnings"]:
            self._log_line("Height map: " + warning)
        return dict(ok=True, height_map=self._map_summary())

    # -- obstacles ----------------------------------------------------------

    def _obstacles(self):
        return list(self._read_json(OBSTACLES_FILE) or [])

    def _active_obstacles(self, config, focus_z, module=None):
        """The obstacles the module cannot clear at this focus: taller than the burn surface plus
        the module's height above it at focus (module_gap for the 10W; nothing for a module
        whose underside has not been measured, such as the 2W IR), less a margin. An object whose
        own red-dot map is loaded is skipped: the printer's mesh already lifts the head over it.
        The surface is the job's focus less the bare bed's focus FOR THAT MODULE (it was the 10W's
        for every module, which put the 2W IR's work 65 mm up and so guarded nothing). module: its
        settings entry or its name; the selected one when it is not given."""
        name = (module.get("name") if isinstance(module, dict) else module) or config.get("selected_module")
        try:
            bed_focus = self._bed_focus(config, name)[0]
            surface = focus_z - bed_focus
        except ValueError:
            surface = 0.0                              # unknown: assume burning on the bed
        modules = config.get("laser_modules") or []
        ten = config_module.find_module(modules, "10W") if modules else None
        if not name or (ten is not None and name == ten["name"]):
            limit = surface + config["module_gap"] - _obstacle_margin(config["module_gap"])
        else:
            limit = surface - OBSTACLE_CLEARANCE_MARGIN    # an underside nobody measured: no gap is counted on
        loaded = (self._map or {}).get("created") if self._mesh_loaded() else None
        out = []
        for ob in self._obstacles():
            if ob.get("top", 0.0) <= limit:
                continue
            if loaded is not None and ob.get("map_created") == loaded:
                continue
            out.append(ob)
        return out

    def _add_obstacle(self, box, top, name, source, map_created=None):
        obs = [ob for ob in self._obstacles()
               if not (source == "red dot" and ob.get("source") == "red dot"
                       and ob["box"][0] < box[2] and box[0] < ob["box"][2]
                       and ob["box"][1] < box[3] and box[1] < ob["box"][3])]   # a re-scan replaces
        ob = dict(box=[round(float(v), 1) for v in box], top=round(float(top), 1), name=name, source=source,
                  created=time.time(), map_created=map_created)
        obs.append(ob)
        self._write_json(OBSTACLES_FILE, obs)
        self._log_line("Obstacle: %s, LightBurn X%.0f..%.0f Y%.0f..%.0f, %.1f mm tall: flat burns keep the "
                       "laser module off it." % (name, box[0], box[2], box[1], box[3], top))
        return ob

    def _api_obstacle_add(self, data):
        """Mark a box (LightBurn mm) as an object of this height: flat burns keep the module off it."""
        box = _box(data)
        box = [min(box[0], box[2]), min(box[1], box[3]), max(box[0], box[2]), max(box[1], box[3])]
        top = config_module.number("closeup_height", data.get("height"))
        if top <= 0:
            raise ValueError("give the object's height in mm (above the bed)")
        ob = self._add_obstacle(box, top, data.get("name") or "a marked object", "marked")
        return dict(ok=True, obstacle=ob, obstacles=self._obstacles())

    def _api_obstacle_clear(self, data):
        """Forget the obstacles (all, or the one at index)."""
        obs = self._obstacles()
        if data.get("index") is not None:
            i = int(data["index"])
            if not 0 <= i < len(obs):
                raise ValueError("no obstacle %d" % i)
            gone = [obs.pop(i)]
        else:
            gone, obs = obs, []
        self._write_json(OBSTACLES_FILE, obs)
        self._log_line("Obstacles cleared: %s." % (", ".join(o.get("name") or "?" for o in gone) or "none"))
        return dict(ok=True, obstacles=obs)

    def _api_map_bed(self, data):
        """Back to the last probed (bed) map after a red-dot map of an object; loaded into the
        printer at once if a map is loaded there, so the stored and loaded maps never differ."""
        bed = self._read_json(BED_MAP_FILE)
        if not bed:
            raise ValueError("no probed bed map is stored: run the automatic probe job and make a map")
        if self._mesh_loaded():
            self._mesh_busy()
        old = self._map
        self._map = bed
        self._write_json(MAP_FILE, bed)
        if self._mesh_loaded():
            try:
                self._api_map_load({})
            except ValueError as exception:
                self._map = old
                self._write_json(MAP_FILE, old)
                raise ValueError("the bed map could not be loaded (%s): the object map is still in use" % exception)
        self._log_line("Back to the bed map (%s points)%s." % (
            bed.get("points"), ", loaded into the printer" if self._mesh_loaded() else ""))
        return dict(ok=True, height_map=self._map_summary())

    def _mesh_busy(self):
        self._refuse_while_running()
        if not self._printer.is_operational():
            raise ValueError("the printer is not connected")
        if self._printer.is_printing() or self._printer.is_paused():
            raise ValueError("the printer is busy with a job")

    def _map_frame_guard(self):
        """A height map that says which frame it was made in is only used in that one: its base
        heights are machine Z."""
        self._frame_file_guard((self._map or {}).get("frame"), "the height map was made",
                               "Make the height map again (Surface tab)")

    def _api_map_load(self, data):
        """Write the height map into the printer's bed mesh and turn levelling on. Refused while
        "Follow the bed slope" is on: the printer would lift the head by the map's shape and flat
        mode by the slope as well, so the bed's slope would be counted twice."""
        self._mesh_busy()
        if self._settings.get_boolean(["bed_plane_follow"]):
            raise ValueError("the height map was not loaded: \"%s\" is ticked (Calibrate tab, Bed slope), and a map loaded "
                             "into the printer lifts the head by the bed's shape as well, so the bed's slope would be "
                             "counted twice. Untick the box first, then load the map" % self.BED_PLANE_BOX)
        if not self._map:
            raise ValueError("make the height map first")
        self._frame_guard()
        self._map_frame_guard()
        gap = self._map_gap(self._checked_loose())
        try:
            # a map stored before this was checked, or made for another module's gap
            heightmap.check_dip(self._map.get("dip"), gap)
        except heightmap.MapError as exception:
            raise ValueError("the height map was not loaded: %s" % exception)
        if self._map.get("focus_gap") != gap:
            self._map = dict(self._map, focus_gap=gap)       # a refit on the way in is checked against it too
        if self._map.get("model") != heightmap.MODEL and self._map.get("samples"):
            # fitted before the plugin modelled the A350's own interpolation (Catmull-Rom, Y laid
            # over 27 mm a point): refit from the same samples so the printer applies them
            before = self._map.get("rms")
            try:
                self._map = heightmap.refit(self._map, self._map["start"], self._map["spacing"])
            except heightmap.MapError as exception:
                raise ValueError(str(exception))
            self._write_json(MAP_FILE, self._map)
            self._log_line("Height map refitted for the printer's own interpolation (rms %.3f, was %s)."
                           % (self._map["rms"], before))
        def keep(copy):
            # On disk before the first write, so a failure half way still leaves the guards on.
            if not self._mesh:
                mesh = dict(backup=copy, loaded_at=None)
                # must: the copy is the only way back to the print mesh, so nothing is written to
                # the printer until it is on disk
                self._write_json(MESH_FILE, mesh, must=True)
                self._mesh = mesh

        self._hold(True)
        try:
            # A second load keeps the first copy, which is the print mesh, not the earlier map.
            backup, loaded = meshload.load(self._bridge, self._map,
                                           backup=(self._mesh or {}).get("backup"), on_backup=keep)
        except meshload.MeshError as exception:
            if exception.restored and self._mesh and not self._mesh.get("loaded_at"):
                self._clear_mesh("Height map not loaded; the printer has its old mesh.")
            elif exception.restored is False:
                self._mesh_warning = str(exception)
            raise ValueError(str(exception))
        finally:
            self._hold(False)
        if loaded is not self._map:
            self._log_line("The printer's grid is at X%g Y%g: the map was refitted to it (worst miss "
                           "%+.3f mm)." % (loaded["start"][0], loaded["start"][1], loaded["worst"]["miss"]))
            self._map = loaded
            self._write_json(MAP_FILE, loaded)
        self._mesh["loaded_at"] = time.time()
        self._mesh["map_nodes"] = loaded["nodes"]
        self._mesh_warning = None
        self._write_json(MESH_FILE, self._mesh)
        self._log_line("Height map loaded into the printer (%s), levelling ON. Focus LightBurn on the "
                       "lowest point, X%.2f Y%.2f. Press Restore print mesh when the laser work is done."
                       % (backup.get("toolhead"), self._map["base"]["x"], self._map["base"]["y"]))
        return dict(ok=True)

    def _api_map_restore(self, data):
        """Put the copied mesh, levelling state and fade height back."""
        self._mesh_busy()
        if not self._mesh:
            raise ValueError("no height map was loaded, so there is nothing to put back")
        self._hold(True)
        try:
            backup = self._mesh["backup"]
            if meshload.matches(self._bridge, backup):
                self._clear_mesh("The printer already has its print mesh: nothing to put back.")
                return dict(ok=True)
            meshload.restore(self._bridge, backup, check_toolhead=True)
        except meshload.MeshError as exception:
            raise ValueError("%s. Power-cycle the printer: that reloads the print mesh from flash"
                             % exception)
        finally:
            self._hold(False)
        kind, why = bedmesh.classify(backup.get("grid"))
        self._clear_mesh("The mesh that was in the printer before the height map is back. It is the firmware's "
                         "placeholder, not a levelled print mesh (%s)." % why if kind == "placeholder"
                         else "Print mesh restored.")
        return dict(ok=True)

    def _clear_mesh(self, text):
        self._mesh = None
        self._mesh_warning = None
        try:
            os.remove(os.path.join(self.get_plugin_data_folder(), MESH_FILE))
        except OSError:
            pass
        self._log_line(text)

    def _check_mesh_after_connect(self):
        """After a reconnect: a power cycle brings the print mesh back from flash."""
        try:
            time.sleep(2.0)
            if not self._mesh:
                return
            grid = meshload.read_state(self._bridge)["grid"]
            if heightmap.same(grid, self._mesh["backup"]["grid"]):
                self._clear_mesh("The printer has its print mesh again (power cycle): height map "
                                 "unloaded.")
            elif not heightmap.same(grid, self._mesh.get("map_nodes")):
                self._mesh_warning = ("After reconnecting, the printer's mesh is neither the height "
                                      "map nor the print mesh copy. Check it before printing.")
                self._log_line(self._mesh_warning)
        except Exception as exception:                       # noqa: BLE001
            self._mesh_warning = ("Could not read the printer's mesh after connecting (%s), so the "
                                  "height map is still marked loaded." % exception)
            self._logger.warning("%s", self._mesh_warning)

    def _check_mesh_before_print(self):
        """A height map is still marked loaded. That is fine for a laser job, never for a print:
        a 3D print over a height map instead of the print mesh drives the nozzle into the plate.
        So the print goes on only when the printer has said a laser is fitted, or its mesh has
        been read and is the print mesh again. Whatever cannot be read or checked cancels it."""
        self._hold(True)
        try:
            try:
                head = meshload.read_toolhead(self._bridge)
            except Exception as exception:                   # noqa: BLE001
                self._mesh_print_cancel("Print cancelled: a laser height map is still loaded in the printer, and "
                                        "which head is fitted could not be read (%s). With the print head on, the "
                                        "nozzle would follow the laser's map into the plate. If this is a 3D print, "
                                        "power-cycle the printer (it reloads the print mesh from flash) and reconnect; "
                                        "for a laser job, check the connection and start it again." % exception)
                return
            if head.upper() in meshload.LASER_HEADS:
                return                                       # a laser job through OctoPrint
            try:
                back = meshload.matches(self._bridge, self._mesh["backup"])
            except Exception as exception:                   # noqa: BLE001
                self._mesh_print_cancel("Print cancelled: the toolhead is %s and a laser height map is still marked as "
                                        "loaded, and the printer's mesh could not be read to see whether it is the "
                                        "print mesh again (%s). Power-cycle the printer (it reloads the print mesh "
                                        "from flash), reconnect and start the print again." % (head, exception))
                return
            if back:
                self._clear_mesh("Print start: the printer has its print mesh, height map "
                                 "unloaded.")
                return
            self._mesh_print_cancel("Print cancelled: the toolhead is %s but the printer's mesh is "
                                    "not the print mesh the plugin copied. Power-cycle the printer "
                                    "(it reloads the print mesh from flash) and reconnect; if the "
                                    "mesh still differs, recalibrate it with NozzleTouch." % head)
        finally:
            self._hold(False)

    def _mesh_print_cancel(self, message):
        """Cancel a print that started with a laser height map loaded, and say why: the warning on
        the tab, the Activity log and a pop-up."""
        try:
            self._printer.cancel_print()
        except Exception as exception:                       # noqa: BLE001
            self._logger.exception("could not cancel the print")
            message += " CANCELLING FAILED (%s): stop the print yourself." % exception
        self._mesh_warning = message
        self._log_line(message)
        self._plugin_manager.send_plugin_message(
            self._identifier, dict(type="failed", mode="mesh", message=message))

    # -- 3D printing: the bed mesh (bedmesh.py) ----------------------------------
    #
    # Reading it (M1006, M420 V), named meshes kept in the data folder, the guard at a print's
    # start, and the G-code that must never reach this firmware. The only lines written to the
    # printer are meshload.write_print_mesh's (G1029 P, M420 S, M421, and M500 when
    # mesh_restore_save is on): with the print head fitted, and after an explicit confirmation or
    # under the mesh_auto "load" setting. Nothing here moves the head or heats anything.
    #
    # The guard: OctoPrint calls bed_script_hook inside its start of a print, before the first
    # line goes out. The hook takes the job hold without waiting and returns; a thread then reads
    # the mesh and either lets the job go or cancels it. Cancelling, not pausing: nothing of the
    # job has run, OctoPrint's cancel script switches the heaters off, and a pause script may move
    # the head on the very mesh that is in doubt. Levelling being off only counts after the job's
    # own G28 (the firmware turns it on there), so the mesh is read once more when that G28 has
    # been sent, again with the job held. No hook ever waits for a reply.

    def _bed_store(self):
        if self._bed_store_cache is None:
            self._bed_store_cache = bedmesh.MeshStore(self.get_plugin_data_folder())
        return self._bed_store_cache

    def _bed_modes(self):
        """(mesh_guard, mesh_auto). A value that is not one of the choices counts as the careful
        one for the guard (hold) and as off for the automatic mesh."""
        guard = str(self._settings.get(["mesh_guard"]) or "").strip().lower()
        auto = str(self._settings.get(["mesh_auto"]) or "").strip().lower()
        return (guard if guard in bedmesh.GUARD_MODES else "hold", auto if auto in bedmesh.AUTO_MODES else "off")

    def _bed_temperatures(self):
        """Bed and nozzle temperatures as OctoPrint has them (no G-code is sent); None where unknown."""
        try:
            now = self._printer.get_current_temperatures() or {}
        except Exception:                                    # noqa: BLE001
            now = {}
        bed, tool = now.get("bed") or {}, now.get("tool0") or {}
        return dict(bed_actual=bed.get("actual"), bed_target=bed.get("target"),
                    nozzle_actual=tool.get("actual"), nozzle_target=tool.get("target"))

    def _bed_head(self):
        """The fitted head's M1006 name as last heard, from Detect or from a mesh reading; or None."""
        detected, reading = self._detected or {}, self._bed_reading or {}
        seen = [(source.get("at") or 0, name) for source, name in ((detected, detected.get("toolhead")),
                                                                   (reading, reading.get("head"))) if name]
        return max(seen)[1] if seen else None

    def _bed_read(self, timeout=BED_READ_S, extra=()):
        """M1006 and M420 V: what is fitted and the mesh, kept for the status. No motion, no writes."""
        lines = self._bridge.run(["M1006", "M420 V"] + list(extra), timeout)
        reading = bedmesh.parse_m420(lines)
        head = gcode.toolhead(lines)
        reading.update(head=head, at=time.time(), kind=bedmesh.classify(reading["grid"])[0],
                       line=bedmesh.one_line(reading, head), firmware=bedmesh.firmware_version(lines))
        self._bed_reading = reading
        # with M211 or M1005 among the extra lines: where the travel ends, and the touchscreen's kit setting
        found = machine_frame.limits(lines) if "M211" in extra else None
        if found is not None:
            self._frame_note(found[1][1], found[2])
        flag = machine_frame.kit_flag(lines) if "M1005" in extra else None
        if flag is not None:
            self._kit_flag = flag
        return reading

    def _bed_status_light(self):
        reading, last = self._bed_reading, self._bed_last
        return dict(summary=reading["line"] if reading else bedmesh.one_line(None),
                    kind=reading["kind"] if reading else None, at=reading["at"] if reading else None,
                    guard_at=last["at"] if last else None)

    def _bed_status(self):
        reading = self._bed_reading
        try:
            store = self._bed_store()
            entries, last_used = store.list(), store.last_used()
        except Exception:                                    # noqa: BLE001
            self._logger.exception("could not read the stored bed meshes")
            entries, last_used = [], None
        machine = None
        if reading:
            machine = dict(bedmesh.summary(reading["grid"]), levelling=reading["levelling"], fade=reading["fade"],
                           invalid=reading["invalid"], head=reading["head"], at=reading["at"], line=reading["line"])
            # what the mesh's height says about the quick-swap kit: a hint for the card, never a decision
            machine["kit_hint"] = None if reading["kind"] != "real" else machine_frame.mesh_hint(
                machine_frame.mesh_mean(reading["grid"]), self._kit_flag)
        head = self._bed_head()
        guard, auto = self._bed_modes()
        return dict(machine=machine, head=head, head_kind=bedmesh.head_kind(head),
                    stored=bedmesh.listing(entries, last_used), last_used=last_used,
                    guard=dict(mode=guard, auto=auto, window=self._settings.get(["mesh_temp_window"]),
                               save=bool(self._settings.get_boolean(["mesh_restore_save"])),
                               block=bool(self._settings.get_boolean(["block_harmful_gcode"])),
                               last=self._bed_last, allowed_s=max(0, int(self._bed_allow_until - time.time()))),
                    temperatures=self._bed_temperatures())

    def _api_mesh_read(self, data):
        """Ask the printer for its bed mesh and what is fitted. Works with any head."""
        self._mesh_busy()
        reading = self._bed_read()
        self._log_line("Bed mesh read. %s" % reading["line"])
        return dict(ok=True, printing=self._bed_status())

    def _api_mesh_save(self, data):
        """Read the printer's mesh and keep it under a name, with the temperatures of this moment.
        A placeholder or an absurd mesh is only kept with force: true."""
        self._mesh_busy()
        name = bedmesh.clean_name(data.get("name"))
        plate = bedmesh.clean_text(data.get("plate"), bedmesh.NAME_MAX)
        notes = bedmesh.clean_text(data.get("notes"))
        bed_temp = bedmesh.checked_number(data.get("bed_temp"), "the bed temperature", -20.0, 150.0)
        overwrite = data.get("overwrite") is True
        store = self._bed_store()
        if not overwrite and any(m["name"] == name for m in store.list()):
            raise ValueError("there is already a stored mesh called \"%s\": pick another name, or delete that one "
                             "first" % name)
        reading = self._bed_read(extra=["M1005", "M211"])   # with the firmware's version, the kit setting and the travel's ends
        kind, why = bedmesh.classify(reading["grid"])
        if kind == "none":
            raise ValueError("not saved: the printer reported no bed mesh")
        if kind != "real" and data.get("force") is not True:
            raise ValueError("not saved: this is not a levelled bed (%s)" % why)
        self._kit_guard(data, "saving the mesh")             # its heights would move with the touchscreen's kit setting
        entry = bedmesh.make_entry(name, reading, reading["head"], self._bed_temperatures(), plate=plate, notes=notes,
                                   firmware=reading["firmware"], bed_temp=bed_temp, frame=self._frame_machine)
        store.save(entry, overwrite=overwrite)
        self._log_line("Bed mesh saved as \"%s\" (%d x %d, bed %s C, plate \"%s\")."
                       % (name, entry["n"][0], entry["n"][1],
                          "?" if entry["bed_temp"] is None else "%g" % entry["bed_temp"], plate))
        return dict(ok=True, saved=name, printing=self._bed_status())

    def _api_mesh_import(self, data):
        """Keep a mesh from the printer's own text (a pasted `M420 V` or `M503` reply), for a mesh that was
        written down before the firmware erased it. Nothing is sent to the printer. The bed temperature
        it was measured at must be given: there is no reading of that moment."""
        name = bedmesh.clean_name(data.get("name"))
        plate = bedmesh.clean_text(data.get("plate"), bedmesh.NAME_MAX)
        notes = bedmesh.clean_text(data.get("notes"))
        bed_temp = bedmesh.checked_number(data.get("bed_temp"), "the bed temperature", -20.0, 150.0, required=True)
        text = data.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("paste the printer's reply to M420 V (or M503)")
        if len(text) > 20000:
            raise ValueError("that is too much text for a bed mesh")
        lines = text.splitlines()
        reading = bedmesh.parse_m420(lines)
        if not reading["grid"]:
            reading = bedmesh.parse_m503(lines)
        if not reading.get("grid"):
            raise ValueError("no bed mesh found in that text: it needs the lines of an M420 V reply "
                             "(\"Bilinear Leveling Grid\" and its rows) or the G29 W lines of M503")
        kind, why = bedmesh.classify(reading["grid"])
        if kind != "real" and data.get("force") is not True:
            raise ValueError("not saved: this is not a levelled bed (%s)" % why)
        overwrite = data.get("overwrite") is True
        store = self._bed_store()
        if not overwrite and any(m["name"] == name for m in store.list()):
            raise ValueError("there is already a stored mesh called \"%s\": pick another name, or delete that one "
                             "first" % name)
        entry = bedmesh.make_entry(name, reading, "from text", None, plate=plate, notes=notes,
                                   firmware=bedmesh.firmware_version(lines), bed_temp=bed_temp)
        store.save(entry, overwrite=overwrite)
        self._log_line("Bed mesh \"%s\" stored from pasted text (%d x %d, bed %g C, plate \"%s\")."
                       % (name, entry["n"][0], entry["n"][1], entry["bed_temp"], plate))
        return dict(ok=True, saved=name, printing=self._bed_status())

    def _api_mesh_delete(self, data):
        name = bedmesh.clean_name(data.get("name"))
        self._bed_store().delete(name)
        self._log_line("Stored bed mesh \"%s\" deleted." % name)
        return dict(ok=True, printing=self._bed_status())

    def _api_mesh_compare(self, data):
        """a minus b. a: a stored mesh's name. b: another stored mesh's name, or left out for the
        printer's mesh as last read (nothing is sent here: press Read first)."""
        store = self._bed_store()
        first = bedmesh.clean_name(data.get("a"))
        grid_a = bedmesh.entry_grid(store.get(first))
        if data.get("b") in (None, ""):
            reading = self._bed_reading
            if not reading or not reading.get("grid"):
                raise ValueError("the printer's bed mesh has not been read: press Read first")
            second, grid_b, label = None, reading["grid"], "the printer's mesh"
        else:
            second = bedmesh.clean_name(data.get("b"))
            grid_b, label = bedmesh.entry_grid(store.get(second)), "\"%s\"" % second
        difference = bedmesh.difference(grid_a, grid_b)
        difference["words"] = bedmesh.describe_difference(difference, "\"%s\"" % first, label)
        return dict(a=first, b=second, difference=difference)

    def _api_mesh_restore(self, data):
        """Write a stored mesh into the printer: print head fitted, no job, and confirm: true."""
        self._mesh_busy()
        name = bedmesh.clean_name(data.get("name"))
        if data.get("confirm") is not True:
            raise ValueError("not written: putting a stored mesh back replaces the printer's bed mesh, so it has "
                             "to be confirmed: press Put back and answer OK")
        self._hold(True)
        try:
            result = self._bed_restore(name)
        finally:
            self._hold(False)
        return dict(ok=True, restored=result, printing=self._bed_status())

    def _api_mesh_allow(self, data):
        """"Print anyway": the next print started within ten minutes is not held for its bed mesh
        (allow: false takes that back). Logged."""
        if data.get("allow") is False:
            self._bed_allow_until = 0.0
            self._log_line("\"Print anyway\" taken back: the next print's bed mesh is checked as usual.")
        else:
            self._bed_allow_until = time.time() + BED_ALLOW_S
            last = self._bed_last or {}
            self._log_line("\"Print anyway\" chosen: the next print started within %d minutes is not held for its "
                           "bed mesh%s." % (BED_ALLOW_S / 60, " (%s)" % last["title"] if last.get("title") else ""))
        return dict(ok=True, printing=self._bed_status())

    def _bed_restore(self, name):
        """Put the stored mesh `name` into the printer and note it as the one in use. Returns
        dict(name, largest, saved, kept, message). Raises ValueError with the reason."""
        store = self._bed_store()
        entry = store.get(name)
        grid = bedmesh.check_restorable(entry)
        if self._mesh:
            raise ValueError("a laser height map is still marked as loaded: press \"Get ready to 3D print\" first")
        reading = self._bed_read(extra=["M211"])            # with where the travel ends: the mesh's nodes are machine Z
        head = reading.get("head")
        if not bedmesh.is_print_head(head):
            raise ValueError("the printer reports a %s toolhead: a stored mesh is only put back with the 3D print "
                             "head fitted" % (head or "unknown"))
        wrong = bedmesh.other_frame(entry, self._frame_machine, self._frame_recorded())
        if wrong:
            self._log_line("Stored bed mesh \"%s\" NOT put back: %s." % (name, wrong.rstrip(".")))
            raise ValueError(wrong)
        kept = None
        if reading["kind"] == "real" and not any(bedmesh.same(reading["grid"], bedmesh.entry_grid(m))
                                                 for m in store.list()):
            # a levelled mesh that is stored nowhere: keep it before it is overwritten
            kept = "replaced %s" % time.strftime("%Y-%m-%d %H:%M:%S")
            store.save(bedmesh.make_entry(kept, reading, head, self._bed_temperatures(), auto=True,
                                          notes="The printer's mesh before \"%s\" was put back." % name,
                                          frame=self._frame_machine),
                       overwrite=True)
        save = bool(self._settings.get_boolean(["mesh_restore_save"]))
        try:
            result = meshload.write_print_mesh(self._bridge, grid, save=save)
        except meshload.MeshError as exception:
            self._bed_reading = None                      # whatever is there now has not been read
            self._log_line("Stored bed mesh \"%s\" NOT put back: %s." % (name, exception))
            raise ValueError(str(exception))
        store.use(name)
        after = bedmesh.parse_m420([])
        after.update(result["after"], head=head, at=time.time(), firmware=None, invalid=False)
        after.update(nx=len(after["grid"]), ny=len(after["grid"][0]), kind=bedmesh.classify(after["grid"])[0],
                     line=bedmesh.one_line(after, head))
        self._bed_reading = after
        message = ("Stored bed mesh \"%s\" (%d x %d%s%s) written to the printer and read back: largest difference "
                   "%.3f mm, levelling ON. %s%s"
                   % (name, len(grid), len(grid[0]),
                      "" if entry.get("bed_temp") is None else ", bed %g C" % entry["bed_temp"],
                      ", plate \"%s\"" % entry["plate"] if entry.get("plate") else "", result["largest"],
                      "Saved to the printer's flash (M500)." if result["saved"]
                      else "Not saved to the printer's flash: after a power cycle the printer has its old mesh again.",
                      " The mesh it replaced is kept as \"%s\"." % kept if kept else ""))
        self._log_line(message)
        return dict(name=name, largest=result["largest"], saved=result["saved"], kept=kept, message=message)

    # the guard at a print's start

    def _bed_event(self, event):
        if event == Events.PRINT_STARTED:
            try:
                self._bed_print_begin(sync=False)         # in case the start script hook was not called
            except Exception as exception:                # noqa: BLE001
                self._bed_begin_failed(exception)
        elif event in ("PrintDone", "PrintFailed", "PrintCancelled"):
            self._bed_job = None
            self._bed_begin_failed_at = 0.0               # the next print's guard speaks for itself
        elif event in (getattr(Events, "CONNECTED", "Connected"), Events.DISCONNECTED, Events.ERROR):
            self._bed_job = None
            self._bed_begin_failed_at = 0.0
            self._bed_reading = None                      # a power cycle or a head swap may lie in between

    def bed_script_hook(self, comm_instance, script_type, script_name, *args, **kwargs):
        """octoprint.comm.protocol.scripts. OctoPrint asks for additions to its "beforePrintStarted"
        script from inside its start of a print, before a single line is sent: the place to take
        the job hold. Returns None (nothing is added to the script) and never waits."""
        try:
            if script_type == "gcode" and script_name == "beforePrintStarted":
                self._bed_print_begin(sync=True)
        except Exception as exception:                       # noqa: BLE001
            self._bed_begin_failed(exception)
        return None

    def _bed_take_hold(self, blocking):
        """One job hold of our own (OctoPrint counts them). True when taken."""
        try:
            return self._printer.set_job_on_hold(True, blocking=blocking) is not False
        except Exception as exception:                       # noqa: BLE001
            self._logger.warning("could not hold the print job: %s", exception)
            return False

    def _bed_release_hold(self):
        try:
            self._printer.set_job_on_hold(False)
        except Exception as exception:                       # noqa: BLE001
            self._logger.warning("could not release the print job: %s", exception)

    def _bed_print_begin(self, sync):
        """A print is starting. sync: called from OctoPrint's own start (the script hook), where
        the hold must be taken at once and without waiting; otherwise from the PrintStarted event."""
        guard, auto = self._bed_modes()
        if (guard == "off" and auto == "off") or self._bridge is None:
            return
        if bedmesh.head_kind((self._detected or {}).get("toolhead")) in ("laser", "cnc"):
            return                                        # a laser job through OctoPrint: not a print
        if not self._bed_lock.acquire(blocking=not sync):
            return                                        # the event's thread is at it already: the hook never waits
        try:
            job, now = self._bed_job, time.time()
            # the hook and the event of one print are moments apart; the end of a print forgets the job
            fresh = job is None or now - job["began"] > BED_SAME_START_S
            if fresh:
                job = self._bed_job = dict(began=now, over=False, hold=False, checked=False, homed=False,
                                           print_head=None, levelling_off=False, warned=False,
                                           allowed=now < self._bed_allow_until)
                self._bed_allow_until = 0.0               # "Print anyway" is for one print
            if sync and not job["hold"] and not job["checked"]:
                job["hold"] = self._bed_take_hold(blocking=False)
        finally:
            self._bed_lock.release()
        if fresh:
            threading.Thread(target=self._bed_check_start, args=(job,), name="laserheightprobe-bedmesh",
                             daemon=True).start()

    def _bed_check_start(self, job):
        """Before the job's first line: read the mesh, pick the stored one for the bed temperature
        if that is asked for, and let the job go or cancel it."""
        temperatures = self._bed_temperatures()
        guard, auto = self._bed_modes()
        try:
            with self._bed_lock:
                if not job["hold"]:
                    job["hold"] = self._bed_take_hold(blocking=True)
            try:
                # choosing a stored mesh needs where the travel ends: a mesh read in another frame is not offered
                reading = self._bed_read(extra=["M211"] if auto != "off" else ())
            except Exception as exception:                   # noqa: BLE001
                self._bed_unreadable(job, guard, exception, temperatures, bedmesh.BEFORE_FIRST_MOVE)
                return
            job["print_head"] = bedmesh.is_print_head(reading.get("head"))
            if not job["print_head"]:
                job["over"] = True                        # a laser or CNC head: nothing to guard
                return
            if auto != "off":
                reading = self._bed_auto(job, auto, reading, temperatures)
                if reading is None:
                    return
            job["levelling_off"] = reading.get("levelling") is False
            self._bed_judge(job, guard, reading, temperatures, after_home=False)
        except Exception as exception:                       # noqa: BLE001
            self._logger.exception("the bed mesh guard failed at the start of a print")
            self._bed_failed(job, guard, exception, temperatures, bedmesh.BEFORE_FIRST_MOVE)
        finally:
            with self._bed_lock:
                job["checked"] = True
                held, job["hold"] = job["hold"], False
            if held:
                self._bed_release_hold()

    def _bed_check_home(self, job, held):
        """After the job's own G28 has been sent: levelling must be on now, and the mesh still a bed."""
        temperatures = self._bed_temperatures()
        guard, _ = self._bed_modes()
        try:
            if not held:
                held = self._bed_take_hold(blocking=True)
            try:
                reading = self._bed_read(timeout=BED_HOME_S)      # answered once the home has finished
            except Exception as exception:                   # noqa: BLE001
                self._bed_unreadable(job, guard, exception, temperatures, bedmesh.AFTER_HOME)
                return
            job["print_head"] = bedmesh.is_print_head(reading.get("head"))
            if job["over"] or not job["print_head"]:
                return
            job["levelling_off"] = reading.get("levelling") is False
            self._bed_judge(job, guard, reading, temperatures, after_home=True)
        except Exception as exception:                       # noqa: BLE001
            self._logger.exception("the bed mesh guard failed after the print's home")
            self._bed_failed(job, guard, exception, temperatures, bedmesh.AFTER_HOME)
        finally:
            if held:
                self._bed_release_hold()

    def _bed_judge(self, job, guard, reading, temperatures, after_home):
        problems = bedmesh.guard_problems(reading, after_home=after_home)
        action = bedmesh.guard_action(guard, problems, allowed=job["allowed"])
        if action == "pass":
            return
        message = bedmesh.guard_message(problems, action, temperatures, stored=len(self._bed_store().list()),
                                        when=bedmesh.AFTER_HOME if after_home else bedmesh.BEFORE_FIRST_MOVE)
        if action == "hold":
            self._bed_stop(job, "Print cancelled: the bed mesh cannot be right", message)
        elif action == "warn":
            self._bed_note(job, "warn", "notice", "Bed mesh warning", message)
        else:
            self._bed_note(job, "allowed", "notice", "Printing anyway", message)

    def _bed_unreadable(self, job, guard, exception, temperatures, when):
        what = "The bed mesh could not be read at the start of the print (%s)" % exception
        if guard == "hold" and not job["allowed"]:
            self._bed_stop(job, "Print cancelled: the bed mesh could not be checked",
                           bedmesh.stop_message(what, temperatures, when,
                                                "Start it again, or press \"Print anyway\" on the OctoBurn tab's "
                                                "Printing page first."))
        elif guard == "warn":
            self._bed_note(job, "warn", "notice", "Bed mesh warning", what + ". The print goes on.")

    def _bed_failed(self, job, guard, exception, temperatures, when):
        """The guard's own code failed (a fault in the plugin, not an answer from the printer), so
        the mesh was not checked. Hold: the print is cancelled, as for a mesh that could not be
        read, unless "Print anyway" was pressed for it. Otherwise the user is warned and the print
        goes on. Nothing more for a job that is already over (cancelled, or not a print)."""
        if job["over"]:
            return
        what = ("The bed mesh guard failed before it could check the mesh (%s: %s)"
                % (type(exception).__name__, exception))
        if guard == "hold" and not job["allowed"]:
            self._bed_stop(job, "Print cancelled: the bed mesh could not be checked",
                           bedmesh.stop_message(what, temperatures, when,
                                                "Start it again, or press \"Print anyway\" on the OctoBurn tab's "
                                                "Printing page first. If it happens again, octoprint.log has the "
                                                "details to report."))
        else:
            self._bed_note(job, "warn", "notice", "Bed mesh warning",
                           what + ". The mesh was not checked and the print goes on.")

    def _bed_begin_failed(self, exception):
        """The guard could not even start (the start script hook, or the PrintStarted event). The
        hook must not wait, so the cancelling is left to a thread. Not for a job on a laser or CNC
        head, which is not a print. A guard mode that cannot be read counts as hold."""
        self._logger.exception("the bed mesh guard could not start")
        try:
            if bedmesh.head_kind((self._detected or {}).get("toolhead")) in ("laser", "cnc"):
                return
            guard, auto = self._bed_modes()
            if guard == "off" and auto == "off":
                return
        except Exception:                                    # noqa: BLE001
            guard = "hold"
        with self._bed_begin_lock:
            now = time.time()
            if now - self._bed_begin_failed_at < BED_SAME_START_S:
                return                                       # the hook and the event of one print: said once
            self._bed_begin_failed_at = now
        allowed = now < self._bed_allow_until or bool((self._bed_job or {}).get("allowed"))   # "Print anyway"
        job = dict(over=False, allowed=allowed)
        threading.Thread(target=self._bed_failed, name="laserheightprobe-bedmesh", daemon=True, args=(
            job, guard, exception, self._bed_temperatures(), bedmesh.BEFORE_FIRST_MOVE)).start()

    def _bed_job_target(self, temperatures):
        """The bed temperature of the print that is starting: the first one its file sets, else
        OctoPrint's bed target, else (bed not heated) the bed's temperature now."""
        lines = []
        try:
            info = (self._printer.get_current_job() or {}).get("file") or {}
            if info.get("path") and info.get("origin") in (None, "local"):
                with open(self._file_manager.path_on_disk("local", info["path"]), "r", errors="replace") as handle:
                    for line in handle:
                        lines.append(line)
                        if len(lines) >= BED_JOB_LINES:
                            break
        except Exception as exception:                       # noqa: BLE001
            self._logger.info("could not read the start of the job's file: %s", exception)
        target = bedmesh.bed_target_in(lines)
        if target is None:
            target = temperatures.get("bed_target") or temperatures.get("bed_actual")
        return target

    def _bed_auto(self, job, auto, reading, temperatures):
        """mesh_auto at a print's start. Returns the reading to judge (a new one after a load), or
        None when the print was cancelled."""
        store = self._bed_store()
        target = self._bed_job_target(temperatures)
        window = float(self._settings.get(["mesh_temp_window"]) or 0.0)
        plan = bedmesh.auto_plan(auto, reading.get("grid"), store.list(), store.last_used(), target, window,
                                 machine=self._frame_machine, recorded=self._frame_recorded())
        if plan["action"] in ("none", "same"):
            self._log_line("Mesh by bed temperature: %s." % plan["why"])
            return reading
        name = plan["entry"]["name"]
        found = "%s. %s" % (plan["why"][:1].upper() + plan["why"][1:], bedmesh.differs_text(plan))
        if plan["action"] == "ask":
            if job["allowed"]:
                self._log_line("Mesh by bed temperature: %s. Printing on the printer's mesh, as you chose." % found)
                return reading
            self._bed_stop(job, "Print cancelled: another bed mesh is stored for this bed temperature",
                           bedmesh.stop_message(found, temperatures, bedmesh.BEFORE_FIRST_MOVE,
                                                "Put \"%s\" back on the OctoBurn tab's Printing page and start the "
                                                "print again, or press \"Print anyway\" there to print on the "
                                                "printer's mesh." % name), ask=name)
            return None
        try:
            result = self._bed_restore(name)
        except ValueError as exception:
            self._bed_stop(job, "Print cancelled: the stored bed mesh could not be put back",
                           bedmesh.stop_message("%s, but writing it failed: %s" % (found, exception), temperatures,
                                                bedmesh.BEFORE_FIRST_MOVE,
                                                "Read the mesh on the OctoBurn tab's Printing page before printing."))
            return None
        self._bed_note(job, "loaded", "info", "Bed mesh put back for this print", result["message"])
        return self._bed_reading

    def _bed_stop(self, job, title, message, ask=None):
        """Cancel the print (nothing of it has run, or only its home) and say why."""
        job["over"] = True
        try:
            self._printer.cancel_print()
        except Exception as exception:                       # noqa: BLE001
            self._logger.exception("could not cancel the print")
            message += " CANCELLING FAILED (%s): stop the print yourself." % exception
        self._bed_last = dict(at=time.time(), action="held", title=title, message=message, ask=ask)
        self._log_line("%s. %s" % (title, message))
        self._plugin_manager.send_plugin_message(self._identifier, dict(type="bed_mesh", level="error", title=title,
                                                                       message=message))

    def _bed_note(self, job, action, level, title, message):
        self._bed_last = dict(at=time.time(), action=action, title=title, message=message, ask=None)
        self._log_line("%s. %s" % (title, message))
        self._plugin_manager.send_plugin_message(self._identifier, dict(type="bed_mesh", level=level, title=title,
                                                                       message=message))

    def _bed_own_line(self, tags):
        return bool(tags) and (gcode.TAG in tags or AIR_TAG in tags
                               or any(tag.startswith(grbl_bridge.TAG) for tag in tags))

    def _bed_queuing(self, cmd, tags):
        """The queuing hook's part: None to leave the line alone, else what the hook returns.
        Decides from what is already known; never asks the printer anything."""
        if not cmd or self._bed_own_line(tags):
            return None
        if self._settings.get_boolean(["block_harmful_gcode"]) and \
                bedmesh.head_kind(self._bed_head()) in ("print", None):
            found = bedmesh.screen(cmd)
            if found is not None:
                what = "Not sent" if found["send"] is None else "Sent as \"%s\" instead" % found["send"]
                self._log_line("Harmful G-code stopped. %s. %s." % (found["why"], what))
                self._plugin_manager.send_plugin_message(self._identifier, dict(
                    type="refused", title="G-code stopped: harmful on this firmware",
                    message="%s. %s." % (found["why"], what)))
                return (found["send"],)
        job = self._bed_job
        if job is None or job["over"] or not job["print_head"] or not job["levelling_off"] or job["homed"] \
                or "source:file" not in tags or not bedmesh.moves_xy(cmd):
            return None
        # the job moves across the bed without having homed, and levelling is off: it would print
        # without the mesh, tens of millimetres from where the bed is
        guard, _ = self._bed_modes()
        what = ("Bed levelling is OFF and the job moves (%s) without homing first, so nothing turns it on: the "
                "print would ignore the bed mesh" % cmd.strip())
        if guard == "hold" and not job["allowed"]:
            temperatures = self._bed_temperatures()
            threading.Thread(target=self._bed_stop, name="laserheightprobe-bedmesh", daemon=True, args=(
                job, "Print cancelled: bed levelling is off",
                bedmesh.stop_message(what, temperatures, bedmesh.BEFORE_FIRST_MOVE,
                                     "Add G28 to the start of the job, or send M420 S1 after homing."))).start()
            job["over"] = True
            return (None,)
        if guard == "warn" and not job["warned"]:
            job["warned"] = True
            self._bed_note(job, "warn", "notice", "Bed mesh warning", what + ". The print goes on.")
        return None

    def _bed_sent(self, cmd, tags):
        """The sent hook's part: the job's own G28 has gone out, so hold the job (without waiting)
        and look at levelling once the home has finished."""
        job = self._bed_job
        if job is None or job["over"] or job["homed"] or not cmd or not bedmesh.is_home(cmd) \
                or self._bed_own_line(tags):
            return
        job["homed"] = True
        if self._bed_modes()[0] == "off" or job["print_head"] is False:
            return
        held = self._bed_take_hold(blocking=False)
        threading.Thread(target=self._bed_check_home, args=(job, held), name="laserheightprobe-bedmesh",
                         daemon=True).start()

    def _write_json(self, name, value, must=False):
        return self._save_json(name, value, must=must)

    # -- the probe by hand ---------------------------------------------------

    def _api_probe_status(self, data):
        """The probe as the panel shows it. The ESP does not report whether the pin is out, so
        "deployed" is the last hand command, cleared by a trigger (the pin stows itself)."""
        if not self._checked_loose()["esp_url"]:
            # no probe board set up: an answer the panel can show, not an error every few seconds
            return dict(configured=False, reachable=None, deployed=False,
                        session=dict(ok=self._session.ok, reason=self._session.reason))
        status = self._esp().status()
        status["configured"] = True
        status["reachable"] = "error" not in status
        status["deployed"] = self._pin == "down" and status.get("latched") is False
        status["session"] = dict(ok=self._session.ok, reason=self._session.reason)
        return status

    def _api_deploy(self, data):
        self._refuse_while_running()
        esp = self._esp()
        esp.release_held_trigger(time.sleep)   # if still HIGH, the status shows the alarm
        esp.arm()
        self._pin = "down"
        return dict(ok=True)

    def _api_stow(self, data):
        self._refuse_while_running()
        self._esp().stow()
        self._pin = "up"
        return dict(ok=True)

    def _api_reset(self, data):
        self._refuse_while_running()
        self._esp().reset()
        self._pin = "up"
        return dict(ok=True)

    def _api_set_od_mode(self, data):
        """One-off: probe output to open drain, stored in the probe's EEPROM."""
        self._refuse_while_running()
        self._esp().set_od_mode()
        self._log_line("Sent probe_set_od_mode: the probe output is now open drain (stored in "
                       "the probe).")
        return dict(ok=True)

    def _api_check(self, data):
        """The wiring test: touch mode with the pin up must read HIGH. Takes about 2 s."""
        self._refuse_while_running()
        esp = self._esp()
        esp.check()
        time.sleep(CHECK_WAIT_S)
        ok = esp.check_ok()
        self._log_line("Wiring test: %s." % ("passed" if ok else "FAILED (or this probe has no touch mode)"))
        return dict(ok=ok)

    # -- helpers ----------------------------------------------------------

    def _running(self):
        return self._job is not None and self._job.is_alive()

    def _stop_job(self, reason):
        """Stop the job as fast as possible: the abort flag, and wake the bridge too."""
        with self._lock:
            if self._running():
                self._logger.info("stopping the probe job: %s", reason)
                self._job.abort()
                if self._bridge is not None:
                    self._bridge.interrupt()
        # ... and the routine moving the head inside its own request, if there is one (the red
        # dot's, the head photo): Stop used to do nothing to those
        self._stop_moving(reason)

    def _hold(self, value):
        """Hold any print job while probing, and release it after (as NozzleTouch does).

        OctoPrint lets a job start while the printer looks idle. With the job on hold, not one
        line of it reaches the printer until the head is up and the pin stowed.
        """
        if value == self._held:
            return
        try:
            self._printer.set_job_on_hold(value)
            self._held = value
        except Exception as exception:                       # noqa: BLE001
            self._logger.warning("could not %s the job hold: %s",
                                 "take" if value else "release", exception)
            if not value:
                self._held = False

    def _finished(self):
        """Called by the job thread after its safe end."""
        self._hold(False)

    def _log_line(self, text):
        self._log.append("%s  %s" % (time.strftime("%H:%M:%S"), text))
        self._logger.info("%s", text)

    def _on_message(self, payload):
        kind = payload.get("type")
        if kind == "progress":
            self._progress = payload
        text = payload.get("message")
        result = payload.get("result")
        # Only a job's points make the results table; the calibration touch must not replace it.
        if kind in ("done", "failed", "aborted") and result and payload.get("mode") == "job":
            self._last = result
            self._keep(result)
        if kind == "done" and payload.get("mode") == "here" and result and result.get("points"):
            p = result["points"][0]
            p["time"] = time.time()
            self._here["points"].append(p)
            if self._here.get("datum") is None:
                self._here["datum"] = 0                  # the first result is the datum
            self._keep_here()
            module = config_module.find_module(
                config_module.parse_modules(self._settings.get(["laser_modules"])),
                self._settings.get(["selected_module"]))
            row = self._here_table(module)["last"]
            text = "Probe here X%.2f Y%.2f: trigger Z%.3f, focus Z %s, LightBurn %s." % (
                p["x"], p["y"], p["z"],
                "-" if row["focus"] is None else "%.3f" % row["focus"],
                "-" if row["lightburn"] is None else "%+.3f" % row["lightburn"])
            sq = p.get("square")
            if sq:
                from .probe import SHAPES
                shape = sq.get("shape") or "square"
                total = sq["n"] if shape in ("x", "y") else sq["n"] * sq["n"]
                text = ("%s %.1f mm: highest of %d of %d points at X%.2f Y%.2f, trigger Z%.3f "
                        "(range %.3f mm), focus Z %s, LightBurn %s." % (
                            SHAPES.get(shape, shape).capitalize(), sq["size"], len(sq["points"]), total,
                            p["x"], p["y"], p["z"],
                            sq["range"], "-" if row["focus"] is None else "%.3f" % row["focus"],
                            "-" if row["lightburn"] is None else "%+.3f" % row["lightburn"]))
            payload = dict(payload, here=self._here_table(module))
        elif kind == "done" and payload.get("mode") == "rotary" and result and result.get("verify_only"):
            v = result["verify"]
            text = ("Rotary verify: %d touches where the measurement puts the top, rms %.3f mm, worst %+.3f mm at "
                    "Y%.1f angle %.0f%s." % (len(v["points"]), v["rms"], v["worst"]["miss"], v["worst"]["y"], v["worst"]["b"],
                                             "; the crest is up to %+.2f mm sideways" % v["sideways_worst"]
                                             if v.get("sideways_worst") is not None else ""))
            if self._rotary is not None:
                self._rotary["last_verify"] = dict(time=time.time(), rms=v["rms"], worst=v["worst"], points=v["points"],
                                                   sideways=v.get("sideways"), sideways_worst=v.get("sideways_worst"))
                self._keep_rotary(self._rotary)
        elif kind == "done" and payload.get("mode") == "rotary" and result and result.get("check_only"):
            shift = result.get("housing_shift") or {}
            if shift.get("moved"):
                text = ("The rotary has moved: the housing is X%+.2f Z%+.2f mm from the last measurement. "
                        "The measurement is marked stale: measure the object again." % (shift["dx"], shift["dz"]))
                self._rotary_mark_stale("the housing moved X%+.2f mm since the measurement" % shift["dx"])
            else:
                text = ("The rotary has not moved: the housing is X%+.2f Z%+.2f mm from the last measurement%s."
                        % (shift.get("dx", 0.0), shift.get("dz", 0.0),
                           " (Z differs: the probe may sit differently on the head)" if shift.get("z_differs") else ""))
            if (self._rotary is not None and self._rotary.get("homed_head") == "laser"
                    and getattr(self, "_homed_head", None) != "laser" and shift.get("dx") is not None
                    and abs(shift["dx"]) <= FRAME_FROM_HOUSING_MM):
                # The housing sits where a measurement made in the 10W's frame put it: X is in the
                # 10W's frame (a probe-on home would put it ~12 mm off). Restores the note after a restart.
                self._homed_head = "laser"
                text += (" The housing agrees with the last measurement (made with X homed with the 10W) to "
                         "%.2f mm: X is still in the 10W's frame." % abs(shift["dx"]))
            self._frame_checked = True
            r = self._rotary
            if (r is not None and not shift.get("moved") and r.get("frame") == "home"
                    and str((r.get("stale") or {}).get("reason", "")).startswith("X homed again")):
                # (marked by a version that did not write was_complete: is every part of it there?)
                whole = all(r.get(k) is not None for k in ("runout", "stations", "free_end", "shoulder"))
                r["complete"] = bool(r.pop("stale").get("was_complete", whole))
                if isinstance(r.get("summary"), dict):
                    r["summary"]["stale"] = None
                text += " The housing is where the measurement found it: X is in the same frame, the measurement holds."
            if self._rotary is not None:
                self._rotary["last_check"] = dict(time=time.time(), **shift)
                self._keep_rotary(self._rotary)
        elif kind in ("done", "failed", "aborted") and payload.get("mode") == "rotary":
            if kind == "done" and result:
                result["homed_head"] = getattr(self, "_homed_head", None)
                result["frame"] = "home"           # in this X home's frame: the next X home makes it stale
                self._rotary_partial = None
                self._keep_json(ROTARY_PARTIAL_FILE, None)
                self._rotary = result
                self._keep_rotary(result)
                self._b_frame_new_measurement()
                s = result["summary"]
                fmt = lambda v, f: "-" if v is None else f % v            # noqa: E731
                if s.get("calibration_only"):
                    text = "Calibration run: diameter %s mm, runout spread %s mm." % (
                        fmt(s.get("diameter"), "%.2f"), fmt(s.get("runout_max_spread"), "%.3f"))
                else:
                    text = ("Rotary: diameter %s mm%s, axis X%.3f Z%.3f at Y%.1f, top Z%.3f, body Y%s to Y%s "
                            "(%s mm), runout swing %s mm per turn%s." % (
                                fmt(s.get("diameter"), "%.2f"),
                                " (measured)" if s.get("diameter_measured") else " (typed in)",
                                s["axis_x"], s["axis_z"], s["at_y"], s["top_z"], fmt(s["body_from_y"], "%.1f"),
                                fmt(s["body_to_y"], "%.1f"), fmt(s["body_length"], "%.1f"),
                                fmt(s.get("runout_swing"), "%.2f"),
                                "" if s.get("runout_within") is None else " (%s the %.1f mm tolerance)" % (
                                    "within" if s["runout_within"] else "over", s.get("runout_tolerance") or 3.0)))
                for warning in s.get("warnings") or []:
                    text += " Warning: %s." % warning
                cal = (result.get("reference") or {}).get("calibration")
                if cal:
                    self._store(dict(rotary_ref_offset=cal["offset"], rotary_ref_slope=cal["slope"],
                                     rotary_ref_housing_z=result["reference"]["z"]))
                    text += (" Saved the housing reference: offset %.3f mm, slope %.5f per mm."
                             % (cal["offset"], cal["slope"]))
            elif kind == "failed":
                self._last_error = payload.get("message")
                text = "Failed: %s" % payload.get("message")
            if kind != "done" and result:
                # Keep what was measured, apart, to resume from; the last complete measurement stays
                # in use (a failed re-measure used to replace it and turn rotary mode off), unless
                # this run found the rotary moved.
                self._rotary_partial = result
                self._keep_json(ROTARY_PARTIAL_FILE, result)
                shift = result.get("housing_shift") or {}
                if shift.get("moved") and self._rotary and self._rotary.get("complete"):
                    self._rotary_mark_stale("the housing moved X%+.2f mm since the measurement" % shift["dx"])
                    text = (text or "Stopped.") + (" The housing moved X%+.2f mm, so the last measurement is "
                                                   "marked stale." % shift["dx"])
        elif kind == "done" and payload.get("mode") == "tap":
            text = "Tap seen: Probe here is ready for this session."
        elif kind == "done" and payload.get("mode") == "calibrate" and result and result.get("points"):
            p = result["points"][0]
            self._store(dict(calib_x=p["x"], calib_y=p["y"], calib_z_ref=p["z"],
                             calib_machine_z=p.get("machine_z"), calib_time=time.time()))
            text = "Reference spot X%.2f Y%.2f: probe trigger Z%.3f. Now swap the laser in." % (
                p["x"], p["y"], p["z"])
        elif payload.get("mode") in ("closeup", "closeup_calib") and kind in ("done", "failed", "aborted"):
            if kind == "failed":
                self._last_error = payload.get("message")
                text = "Close-up failed: %s" % payload.get("message")
            elif kind == "done" and result:
                seam = (result.get("qa") or {}).get("seam_mm")
                text = "%s%s" % (payload.get("message"),
                                 " Tiles agree within %.2f mm." % seam if seam is not None else "")
        elif payload.get("mode") == "markers" and kind in ("done", "failed"):
            if kind == "failed":
                self._last_error = payload.get("message")
                text = "Markers failed: %s" % payload.get("message")
        elif kind == "done":
            text = "Done: %d points measured." % len((result or {}).get("points") or [])
        elif kind == "failed":
            self._last_error = payload.get("message")
            text = "Failed: %s" % payload.get("message")
        if text:
            self._log_line(text)
        self._plugin_manager.send_plugin_message(self._identifier, payload)

    def _keep_here(self):
        return self._save_json(HERE_FILE, self._here)

    def _keep_rotary(self, result):
        return self._save_json(ROTARY_FILE, result)

    def _keep(self, result):
        return self._save_json(LAST_FILE, result)

    def _read_json(self, name):
        path = os.path.join(self.get_plugin_data_folder(), name)
        if not os.path.exists(path):
            return None
        try:
            with open(path, "r") as handle:
                data = json.load(handle)
        except Exception as exception:                       # noqa: BLE001
            self._damage(name, "the file cannot be read (%s)" % exception)
            return None
        if self._damaged.get(name, "").startswith("the file cannot be read"):
            del self._damaged[name]
        return data


class _CloseupThread(CloseupJob):
    """The close-up job, which tells the plugin when it has finished."""

    def __init__(self, plugin, *args, **kwargs):
        CloseupJob.__init__(self, *args, **kwargs)
        self._plugin = plugin

    def run(self):
        try:
            CloseupJob.run(self)
        finally:
            self._plugin._closeup_finished()


class _Job(Job):
    """The job, which tells the plugin when it has finished."""

    def __init__(self, plugin, *args, **kwargs):
        Job.__init__(self, *args, **kwargs)
        self._plugin = plugin

    def run(self):
        try:
            Job.run(self)
        finally:
            self._plugin._finished()


def __plugin_load__():
    global __plugin_implementation__
    global __plugin_hooks__
    __plugin_implementation__ = LaserHeightProbePlugin()
    __plugin_hooks__ = {
        "octoprint.comm.protocol.gcode.received":
            __plugin_implementation__.gcode_received,
        "octoprint.comm.protocol.gcode.queuing":
            __plugin_implementation__.gcode_queuing,
        "octoprint.comm.protocol.gcode.sending":
            __plugin_implementation__.gcode_sending,
        "octoprint.comm.protocol.gcode.sent":
            __plugin_implementation__.gcode_sent,
        "octoprint.comm.protocol.scripts":                  # filament: the way back, before a resumed job's next line
            __plugin_implementation__.gcode_script,
        "octoprint.access.permissions":
            __plugin_implementation__.get_additional_permissions,
        "octoprint.server.http.routes":
            __plugin_implementation__.route_hook,
    }
