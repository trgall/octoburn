# coding=utf-8
"""Finding printed markers on the bed: what the head photographs, and what comes of it.

The moves and photos are closeup_job.CloseupJob's (travel height, approach, M114 before and
after each photo, the head back up whatever happens). A Finder is that job's plan: its tiles
list grows while the job runs, because where the close photos go is only known from the high one.

1. Locate: one photo from the overview pose. A second, 70 mm along X, if the first shows fewer
   than three markers (or not every marker asked for). High photos only say where to go: at
   that height a marker is a few dozen pixels and its corners are not good enough to report.
2. Close: one photo over each marker from the close height, the camera's centre on the marker
   where the head can get there; where it cannot (the camera sits beside the beam), from as
   near as the limits allow, and the marker is flagged. A marker the camera cannot see even
   from the limit is skipped. A close photo without its marker is taken once more.
3. Report: markers.check on the close sightings, kept as report.json beside the photos and
   poses.json; seen.json (netcut's format) only when the report is ok.

Nothing here moves the head or goes below the close height: the tiles are at the overview
height or the close height, nothing else. The head crosses the bed at the close height between
markers, so the plugin starts a search only once the caller has said nothing on the bed is
taller than clear_height().
"""
from __future__ import absolute_import

import time

from . import cvio, markers
from .closeup_libs import CloseupError

Z_RANGE = (110.0, 200.0)                 # the close height: the camera model is good there
PAPER_RANGE = (0.0, 10.0)
ENOUGH = 3                               # markers in the first high photo, when none are asked for
SHIFT = 70.0                             # the second high photo, along X


def _number(data, name, default, lo, hi, what):
    value = data.get(name)
    try:
        value = float(default if value in (None, "") else value)
    except (TypeError, ValueError):
        raise ValueError("%s must be a number" % what)
    if not lo <= value <= hi:
        raise ValueError("%s %g is outside %g..%g" % (what, value, lo, hi))
    return value


def arguments(data):
    """The request, checked: z, paper_h, size, dictionary, layout, fit, ids. ValueError says
    what is wrong, before anything is asked of the machine."""
    data = data or {}
    out = dict(z=_number(data, "z", 150.0, Z_RANGE[0], Z_RANGE[1], "the close height Z"),
               paper_h=_number(data, "paper_h", 0.1, PAPER_RANGE[0], PAPER_RANGE[1], "the paper height"),
               dictionary=str(data.get("dictionary") or markers.DICTIONARY), fit=str(data.get("fit") or "affine"),
               layout=None, ids=None)
    cvio.aruco_dictionary(out["dictionary"])
    if out["fit"] not in markers.NEEDS:
        raise ValueError("fit must be affine or similarity")
    size = data.get("size")
    try:
        if isinstance(size, dict):
            out["size"] = dict((int(i), float(v)) for i, v in size.items())
        else:
            out["size"] = float(16.0 if size in (None, "") else size)
        sizes = list(out["size"].values()) if isinstance(size, dict) else [out["size"]]
        if not sizes or not all(0.0 < v <= 200.0 for v in sizes):
            raise ValueError()
    except (TypeError, ValueError):
        raise ValueError("size must be the markers' side in mm (0..200): a number, or one per id")
    if data.get("layout"):
        try:
            out["layout"] = dict((int(i), [[float(x), float(y)] for x, y in c]) for i, c in data["layout"].items())
            if not all(len(c) == 4 for c in out["layout"].values()):
                raise ValueError()
        except (TypeError, ValueError, AttributeError):
            raise ValueError("layout must give four corners [x, y] in design mm for each marker id")
    if data.get("ids"):
        try:
            out["ids"] = sorted(set(int(i) for i in data["ids"]))
        except (TypeError, ValueError):
            raise ValueError("ids must be a list of marker ids")
    return out


def clear_height(z, hood_touch_z, min_clearance):
    """The tallest thing (whole mm, rounded down) that may stand on the bed while the head
    crosses it at z: the module's lowest point stays min_clearance above it. ValueError if the
    head would not even clear the bare bed by that much."""
    import math
    room = z - hood_touch_z - min_clearance
    if room < 0:
        raise ValueError("at Z%.0f the 10W's hood would be %.1f mm above the bed (minimum clearance %.0f mm)"
                         % (z, z - hood_touch_z, min_clearance))
    return int(math.floor(room + 1e-9))


class Finder(object):
    """One search. tiles, store and finish are CloseupJob's plan["tiles"], store and compose.

    model: the camera. args: arguments(). o, limits, d_bed: as _closeup_setup's ctx. overview:
    the high pose (x, y, z). save(name, data): keeps a photo (bytes) or a JSON file (anything
    else) in the session's folder. lift(x, y): how far the firmware's bed levelling raises the
    head there. approach: closeup_approach_mm. info: more for poses.json. surface(x, y): the
    bed's height under the sheet (the calibration's fitted plane), None for a level bed."""

    def __init__(self, model, args, o, limits, d_bed, overview, save, session, lift=None, approach=0.0, info=None,
                 surface=None):
        self.model, self.args, self.session = model, args, session
        self.o, self.limits, self.d_bed = tuple(o), limits, d_bed
        self._save, self._lift, self._approach = save, lift or (lambda x, y: 0.0), float(approach or 0.0)
        self._info = dict(info or {})
        self._surface = surface
        self.wanted = args["ids"] or (sorted(args["layout"]) if args["layout"] else None)
        self.tiles, self.shots = [], []
        self.high, self.close = [], []
        self.skipped, self.missing, self.poses = [], [], {}
        self._tile("high", overview[0], overview[1], overview[2])

    # -- the plan --------------------------------------------------------------------------
    def _tile(self, stage, x, y, z, **more):
        (minx, miny), _ = self.limits
        a = self._approach                      # arrive from -X, -Y, unless that is off the travel
        tile = dict(i=len(self.tiles), stage=stage, x=x, y=y, z=z,
                    approach=(a if x - a >= minx else 0.0, a if y - a >= miny else 0.0))
        tile.update(more)
        self.tiles.append(tile)
        return tile

    def _second_high(self):
        """The overview pose moved SHIFT along X, to the side with more room; None if neither fits."""
        (minx, _), (maxx, _) = self.limits
        first = self.tiles[0]
        for x in sorted((first["x"] - SHIFT, first["x"] + SHIFT), key=lambda v: -min(v - minx, maxx - v)):
            if minx <= x <= maxx:
                return x
        return None

    def _plan_close(self):
        seen = markers.best(self.high)
        if not seen:
            raise CloseupError("no marker was found in the overview photo%s: is the sheet on the bed, face up, "
                               "and are its markers %s?" % ("s" if len(self.shots) > 1 else "", self.args["dictionary"]))
        a = self.args
        for pose in markers.close_poses(seen, self.model, self.limits, a["z"], self.o, a["paper_h"], self.d_bed):
            self.poses[pose["id"]] = pose
            if pose["clamped"] and not pose["in_view"]:
                self.skipped.append(pose["id"])
            else:
                self._tile("close", pose["x"], pose["y"], pose["z"], id=pose["id"])

    # -- CloseupJob's callbacks --------------------------------------------------------------
    def store(self, i, jpeg, pose):
        tile = self.tiles[i]
        n = sum(1 for s in self.shots if s["stage"] == tile["stage"])
        name = ("high_%02d.jpg" if tile["stage"] == "high" else "%03d.jpg") % n
        self._save(name, jpeg)
        head = (pose[0], pose[1], pose[2] + self._lift(pose[0], pose[1]))
        a = self.args
        found = markers.observe(self.model, head, cvio.decode(jpeg), a["paper_h"], self.o, self.d_bed, a["dictionary"],
                                surface=self._surface)
        self.shots.append(dict(file=name, stage=tile["stage"], x=pose[0], y=pose[1], z=pose[2], head=list(head),
                               id=tile.get("id"), found=sorted(m["id"] for m in found)))
        if tile["stage"] == "high":
            self.high += [m for m in found if self.wanted is None or m["id"] in self.wanted]
            got = set(m["id"] for m in self.high)
            enough = set(self.wanted) <= got if self.wanted else len(got) >= ENOUGH
            x = self._second_high() if (not enough and len(self.shots) == 1) else None
            if x is not None:
                self._tile("high", x, tile["y"], tile["z"])
            else:
                self._plan_close()
        else:
            hit = [m for m in found if m["id"] == tile["id"]]
            if hit:
                self.close.append(hit[0])
            elif not tile.get("again"):
                self._tile("close", tile["x"], tile["y"], tile["z"], id=tile["id"], again=True)
            else:
                self.missing.append(tile["id"])
        self._save("poses.json", self.record())

    def record(self):
        out = dict(stage="markers", session=self.session, o=list(self.o), d_bed=self.d_bed, shots=self.shots,
                   model=self.model.to_dict(), wanted=self.wanted,
                   args=dict(self.args, size=_keys(self.args["size"]), layout=_keys(self.args["layout"])))
        out.update(self._info)
        return out

    def finish(self):
        """The report (module docstring), saved; seen.json with it when the report is ok."""
        a = self.args
        seen = markers.best(self.close)
        report = markers.check(seen, a["size"], a["layout"], a["fit"])
        for row, m in zip(report["markers"], seen):
            row.update(corners=[[round(float(x), 4), round(float(y), 4)] for x, y in m["corners_lb"]],
                       clamped=bool(self.poses[m["id"]]["clamped"]))
        located = set(m["id"] for m in self.high)
        unseen = [i for i in (self.wanted or []) if i not in located]
        for i in unseen:
            report["flags"].append("marker %d was not seen in the overview photo%s"
                                   % (i, "s" if len([s for s in self.shots if s["stage"] == "high"]) > 1 else ""))
        for i in self.skipped:
            report["flags"].append("marker %d is %.0f mm beyond what the camera can reach: not photographed"
                                   % (i, self.poses[i]["off_mm"]))
        for i in self.missing:
            report["flags"].append("marker %d was not found in its close photo" % i)
        report.update(session=self.session, time=time.time(), z=a["z"], paper_h=a["paper_h"], size=_keys(a["size"]),
                      dictionary=a["dictionary"], ids=[m["id"] for m in seen], skipped=sorted(self.skipped),
                      missing=sorted(unseen + self.missing), photos=len(self.shots), seen_file=report["ok"])
        if report["fit"]:
            report["fit"]["residuals"] = _keys(report["fit"]["residuals"])
        report["message"] = sentence(report)
        self._save("report.json", report)
        if report["ok"]:
            self._save("seen.json", markers.netcut_json(seen))
        return report

    def relay(self, say):
        """say for the job, with the job's own words in place of the close-up's."""
        def markers_say(payload):
            payload = dict(payload)
            if payload.get("type") == "progress":
                payload["message"] = "Markers: photo %d of %d." % (payload.get("tile", 0), len(self.tiles))
            elif payload.get("type") == "done" and payload.get("result"):
                payload["message"] = payload["result"]["message"]
            elif payload.get("type") == "aborted":
                payload["message"] = "Marker search stopped."
            say(payload)
        return markers_say


def _keys(mapping):
    """A dict with int keys as JSON keeps it (strings); anything else unchanged."""
    return dict((str(k), v) for k, v in mapping.items()) if isinstance(mapping, dict) else mapping


def sentence(report):
    """One line for the log and the tab."""
    n = len(report["ids"])
    found = "%d marker%s found (%s)" % (n, "" if n == 1 else "s", ", ".join(str(i) for i in report["ids"]) or "none")
    if not report["ok"]:
        return "Markers refused: %s. %s." % ("; ".join(report["refusals"]), found)
    fit = report.get("fit")
    text = "Markers: %s" % found
    if fit:
        text += ", %.2f mm rms from the layout, scale %.4f, %.4f" % (fit["rms"], fit["scale_x"], abs(fit["scale_y"]))
    return text + "." + (" %s." % "; ".join(report["flags"]) if report["flags"] else "")


def rows(report):
    """One row per marker for the tab's table: id, its centre x, y in LightBurn mm, side (the
    mean of its four sides as measured, mm), size (what it was said to be printed at), and miss
    (how far it lies from the layout it was fitted to, mm; None without a layout)."""
    residuals = (report.get("fit") or {}).get("residuals") or {}
    out = []
    for m in report.get("markers") or []:
        corners = m.get("corners") or []
        if len(corners) != 4:
            continue
        out.append(dict(id=m["id"], x=round(sum(c[0] for c in corners) / 4.0, 2), y=round(sum(c[1] for c in corners) / 4.0, 2),
                        side=round(sum(m["sides"]) / 4.0, 2), size=m.get("size"),
                        miss=None if residuals.get(str(m["id"])) is None else round(residuals[str(m["id"])], 2)))
    return out


def quality(report):
    """The result in plain words, judged by markers.LIMITS (what check() refuses by) and nothing
    else: dict(tone, text), tone "good" or "redo"."""
    n = len(report.get("ids") or [])
    found = "%d marker%s found" % (n, "" if n == 1 else "s")
    if not report.get("ok"):
        why = "; ".join(report.get("refusals") or []) or "the search did not finish"
        return dict(tone="redo", text="Not usable: %s. (%s.)" % (why, found))
    fit, limits = report.get("fit"), markers.LIMITS
    if fit:
        text = ("Good: %s, within %.2f mm of the layout (%.2f mm at worst; up to %g mm is accepted). The print is "
                "%.2f %% and %.2f %% off true size across and along."
                % (found, fit["rms"], fit["max"], limits["rms"], abs(fit["scale_x"] - 1.0) * 100.0,
                   abs(abs(fit["scale_y"]) - 1.0) * 100.0))
    else:
        worst = max([abs(m["side_error"]) for m in report.get("markers") or []] or [0.0])
        text = ("Good: %s, each within %.1f %% of the size you entered (up to %g %% is accepted)."
                % (found, worst * 100.0, limits["side"] * 100.0))
    notes = report.get("flags") or []
    return dict(tone="good", text=text + (" Note: %s." % "; ".join(notes) if notes else ""))


def summary(report):
    """What the status keeps of a report: the tab's result line (quality), its table (rows), and
    what the search was asked for."""
    if not report:
        return None
    fit = report.get("fit") or {}
    return dict(session=report.get("session"), time=report.get("time"), ok=bool(report.get("ok")),
                ids=report.get("ids") or [], refusals=report.get("refusals") or [], flags=report.get("flags") or [],
                missing=report.get("missing") or [], skipped=report.get("skipped") or [],
                rms=fit.get("rms"), max=fit.get("max"), scale_x=fit.get("scale_x"), scale_y=fit.get("scale_y"),
                rotation_deg=fit.get("rotation_deg"), message=report.get("message"), seen=bool(report.get("seen_file")),
                z=report.get("z"), paper_h=report.get("paper_h"), size=report.get("size"),
                rows=rows(report), quality=quality(report))
