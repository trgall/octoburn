#!/usr/bin/env python3
"""Offline photogrammetry on recorded photo sets: no printer, no OctoPrint.

A set is a folder of head-camera JPEGs with a poses.json list of {file, x, y, z} (machine mm), or,
without one, JPEGs named ..._x<X>_y<Y>_z<Z>.jpg.

  photogrammetry.py calibrate SET [SET ...] --out camera_model.json [--region X0 Y0 X1 Y1]
      Fits the camera from photos of a flat textured sheet (sheet_calib). Use sets at two or
      more head heights. --region keeps only matches on the sheet (B frame, starting model).

  photogrammetry.py measure SET --model camera_model.json --out PREFIX [--rect X0 Y0 X1 Y1]
      Plane-sweep stereo (stereo.py). Writes PREFIX_height.png (colour height map with a scale),
      PREFIX_mosaic.png (orthographic photo, every point placed at its own height) and
      PREFIX.npz (x, y, height, above, trusted, confidence, views, baseline, unique). Heights
      "above" are above the calibration sheet's plane when the model file has one.

  photogrammetry.py fuse NPZ [NPZ ...] --out PREFIX [--points CSV ...] [--dot-offset DX DY]
                         [--model camera_model.json] [--region X0 Y0 X1 Y1] [--ceiling MM]
      Merges measure's results (a cell is the mean of the sets that trust it; sets more than 1 mm
      apart are not trusted), finds the objects (locate.py) and fuses point heights (fusion.py)
      from the touchscreen thickness sensor's CSVs (req_x, req_y = head position, thickness_mm):
      the dot lands at head + DX, DY; "None" and readings below -3 mm (off the bed) are dropped;
      with --model the sheet's slope is taken out of them. Writes PREFIX.npz, PREFIX.json (objects,
      the sensor's zero, the upper bound), PREFIX_points.png (stereo heights, the points and the
      outlines), PREFIX_fused.png and PREFIX_upper.png. Heights are above the sheet.
"""
import argparse
import csv
import json
import os
import re
import sys
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if "lhp_pkg" not in sys.modules:            # the plugin's modules without its __init__ (flask, octoprint), and the
    package = types.ModuleType("lhp_pkg")    # offline ones beside them, as tests/conftest.py does
    package.__path__ = [os.path.join(ROOT, "octoprint_laserheightprobe"), os.path.join(ROOT, "tools", "offline")]
    sys.modules["lhp_pkg"] = package

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from lhp_pkg import camera_model as cm  # noqa: E402
from lhp_pkg import fusion  # noqa: E402
from lhp_pkg import locate  # noqa: E402
from lhp_pkg import sheet_calib  # noqa: E402
from lhp_pkg import stereo  # noqa: E402

# One A350 with the quick-change kit, measured 2026-11-28: D = Z - 10.8, 9.37 x 8.82 px/mm at D 86.9, the
# fixed pixel (528, 641) looks at about head + (-6, 0.6), image rotated 1.9 degrees
PRIOR = dict(f=814.0, aspect=8.82 / 9.37, cx=528.0, cy=641.0, e=-10.8, t=(-6.0, 0.6), rvec=(0.0, 0.0, 0.0332))
NAME = re.compile(r"x(-?\d+(?:\.\d+)?)_y(-?\d+(?:\.\d+)?)_z(-?\d+(?:\.\d+)?)\.jpe?g$", re.I)


def load_set(folder):
    """[(path, (x, y, z))] from poses.json, or from the file names when there is none."""
    listing = os.path.join(folder, "poses.json")
    if os.path.exists(listing):
        with open(listing) as handle:
            out = [(os.path.join(folder, row["file"]), (float(row["x"]), float(row["y"]), float(row["z"])))
                   for row in json.load(handle)]
    else:
        out = [(os.path.join(folder, name), tuple(float(v) for v in NAME.search(name).groups()))
               for name in sorted(os.listdir(folder)) if NAME.search(name)]
    if not out:
        raise SystemExit("no photos with a head position in %s" % folder)
    return out


def photos_of(folders, colour=False):
    return [dict(head=head, img=cv2.imread(path, cv2.IMREAD_COLOR if colour else cv2.IMREAD_GRAYSCALE), path=path)
            for folder in folders for path, head in load_set(folder)]


def calibrate(args):
    start = cm.CameraModel(**PRIOR)
    if args.start:
        with open(args.start) as handle:
            start = cm.CameraModel.from_dict(json.load(handle)["model"])
    photos = photos_of(args.sets)
    began = time.time()
    matches = sheet_calib.collect(photos, start, region=args.region)
    print("%d photos, %d matches in %d pairs (%.0f s)" % (len(photos), len(matches["px_a"]),
                                                         matches["pair"].max() + 1, time.time() - began))
    began = time.time()
    model, sheet, report = sheet_calib.solve(matches, start)
    report.pop("kept")
    print("fit: %.0f s, %d of %d matches used" % (time.time() - began, report["used"], report["matches"]))
    print("  two photos put the same detail %.3f mm apart on the sheet (RMS; median %.3f, 95%% %.3f; %.2f px)"
          % (report["rms_mm"], report["median_mm"], report["p95_mm"], report["rms_px"]))
    for name in ("f", "aspect", "cx", "cy", "k1", "k2", "e", "skew"):
        print("  %-7s %12.5f   (start %10.5f)" % (name, getattr(model, name), getattr(start, name)))
    print("  rvec    %s   (yaw %.3f deg)" % (np.round(model.rvec, 5), np.degrees(model.rvec[2])))
    print("  sheet   slope %.3f mm/100 mm in X, %.3f in Y about (%.0f, %.0f)"
          % (sheet["gx"] * 100, sheet["gy"] * 100, sheet["x0"], sheet["y0"]))
    for warning in report["warnings"]:
        print("  WARNING: " + warning)
    note = ("Fitted by sheet_calib from %s. t (camera to beam) is NOT measured: it is the starting value and needs "
            "burned crosses. h = 0 is the sheet's surface at (x0, y0); the sheet is h = gx (X - x0) + gy (Y - y0)."
            % ", ".join(os.path.basename(os.path.normpath(s)) for s in args.sets))
    with open(args.out, "w") as handle:
        json.dump(dict(model=model.to_dict(), sheet=sheet, report=report, note=note), handle, indent=1)
    print("wrote " + args.out)


def _legend(colour, lo, hi, rect, scale, title):
    """The colour map (rows top = high Y) on white with mm axes and a colour bar."""
    h, w = colour.shape[:2]
    left, bottom, right, top = 70, 55, 170, 45
    canvas = np.full((h + top + bottom, w + left + right, 3), 255, np.uint8)
    canvas[top:top + h, left:left + w] = colour
    font, black = cv2.FONT_HERSHEY_SIMPLEX, (0, 0, 0)
    for x in range(int(np.ceil(rect[0] / 50.0)) * 50, int(rect[2]) + 1, 50):
        px = left + int((x - rect[0]) * scale)
        cv2.line(canvas, (px, top + h), (px, top + h + 6), black, 1)
        cv2.putText(canvas, str(x), (px - 14, top + h + 24), font, 0.5, black, 1, cv2.LINE_AA)
    for y in range(int(np.ceil(rect[1] / 50.0)) * 50, int(rect[3]) + 1, 50):
        py = top + h - int((y - rect[1]) * scale)
        cv2.line(canvas, (left - 6, py), (left, py), black, 1)
        cv2.putText(canvas, str(y), (left - 48, py + 5), font, 0.5, black, 1, cv2.LINE_AA)
    cv2.putText(canvas, title, (left, 28), font, 0.6, black, 1, cv2.LINE_AA)
    cv2.putText(canvas, "X mm (camera model frame)", (left + w // 2 - 110, top + h + 46), font, 0.5, black, 1, cv2.LINE_AA)
    x0 = left + w + 35
    ramp = (np.linspace(1, 0, h)[:, None] * 255).astype(np.uint8).repeat(26, 1)
    canvas[top:top + h, x0:x0 + 26] = cv2.applyColorMap(ramp, cv2.COLORMAP_TURBO)
    for k in range(9):
        py = top + h - 1 - int(k / 8.0 * (h - 1))
        cv2.putText(canvas, "%.1f mm" % (lo + k / 8.0 * (hi - lo)), (x0 + 33, py + 5), font, 0.5, black, 1, cv2.LINE_AA)
    return canvas


def mosaic(photos, model, rect, surface, res=0.25):
    """An orthographic photo of rect at res mm/px: each point is read, at its own height, from
    the photo whose camera is most nearly above it and where it is not burnt out."""
    nx, ny = int(round((rect[2] - rect[0]) / res)), int(round((rect[3] - rect[1]) / res))
    xs = rect[0] + (np.arange(nx) + 0.5) * res
    ys = rect[3] - (np.arange(ny) + 0.5) * res              # row 0 is the back of the bed
    gx, gy = np.meshgrid(xs, ys)
    hs = surface(gx, gy)
    out = np.zeros((ny, nx, 3), np.uint8)
    best = np.full((ny, nx), np.inf, np.float32)
    for photo in photos:
        img = photo["img"]
        u, v = model.pixel_maps(photo["head"], hs, gx, gy)
        inside = (u > 8) & (u < model.width - 9) & (v > 8) & (v < model.height - 9)
        cx, cy = model.nadir(photo["head"], 0.0)
        far = np.hypot(gx - cx, gy - cy).astype(np.float32)
        burnt = cv2.dilate((img.max(-1) >= 250).astype(np.uint8), np.ones((9, 9), np.uint8))
        far += 1000.0 * cv2.remap(burnt, u, v, cv2.INTER_NEAREST).astype(np.float32)
        take = inside & (far < best)
        out[take] = cv2.remap(img, u, v, cv2.INTER_LINEAR)[take]
        best[take] = far[take]
    return out


def measure(args):
    with open(args.model) as handle:
        saved = json.load(handle)
    model, sheet = cm.CameraModel.from_dict(saved["model"]), saved.get("sheet")
    photos = photos_of([args.set], colour=True)
    began = time.time()
    result = stereo.measure(photos, model, args.rect, step=args.step, h_range=args.heights)
    took = time.time() - began
    gx, gy = np.meshgrid(result["x"], result["y"])
    plane = sheet["gx"] * (gx - sheet["x0"]) + sheet["gy"] * (gy - sheet["y0"]) if sheet else 0.0
    above = result["height"] - plane
    ok = stereo.trusted(result)
    print("%d photos, grid %d x %d at %.2f mm, heights %.0f to %.0f mm: %.1f s"
          % (len(photos), len(result["x"]), len(result["y"]), args.step, args.heights[0], args.heights[1], took))
    print("trusted cells: %.1f %%" % (100.0 * ok.mean()))
    counts, edges = np.histogram(above[ok], bins=np.arange(np.floor(args.heights[0]), args.heights[1] + 1, 1.0))
    for count, edge in zip(counts, edges):
        if count > 0.002 * ok.sum():
            print("  %5.1f to %5.1f mm  %7d cells" % (edge, edge + 1, count))
    np.savez_compressed(args.out + ".npz", above=above, trusted=ok, **result)
    lo, hi = args.colours
    scale = 3                                               # px per mm in the height picture
    shade = np.clip((np.nan_to_num(above, nan=lo) - lo) / (hi - lo), 0, 1)
    colour = cv2.applyColorMap((shade * 255).astype(np.uint8), cv2.COLORMAP_TURBO)
    colour[~ok] = (70, 70, 70)
    size = (int(round((args.rect[2] - args.rect[0]) * scale)), int(round((args.rect[3] - args.rect[1]) * scale)))
    colour = cv2.resize(colour[::-1], size, interpolation=cv2.INTER_NEAREST)
    title = "Height above the sheet, mm (grey: not measured). %s" % os.path.basename(os.path.normpath(args.set))
    cv2.imwrite(args.out + "_height.png", _legend(colour, lo, hi, args.rect, scale, title))
    cv2.imwrite(args.out + "_mosaic.png", mosaic(photos, model, args.rect, stereo.surface(result)))
    print("wrote %s_height.png, %s_mosaic.png, %s.npz" % (args.out, args.out, args.out))


def _picture(grid, known, lo, hi, scale):
    """BGR picture of a (ny, nx) grid, row 0 at the back of the bed, unknown cells grey."""
    shade = np.clip((np.nan_to_num(grid, nan=lo, posinf=hi) - lo) / (hi - lo), 0, 1)
    colour = cv2.applyColorMap((shade * 255).astype(np.uint8), cv2.COLORMAP_TURBO)
    colour[~known] = (70, 70, 70)
    return cv2.resize(colour[::-1], None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)


def read_points(paths, offset, sheet=None, sigma=0.16):
    """Rows (x, y, height, sigma) from thickness CSVs: the dot lands at the head position + offset.
    0.16 mm is the sensor's scatter after a move (the owner's notes)."""
    rows = []
    for path in paths:
        with open(path) as handle:
            for row in csv.DictReader(handle):
                if row["thickness_mm"] in ("None", ""):
                    continue
                x, y, h = float(row["req_x"]) + offset[0], float(row["req_y"]) + offset[1], float(row["thickness_mm"])
                if h < -3.0:
                    continue                                # the dot fell off the bed
                if sheet:
                    h -= sheet["gx"] * (x - sheet["x0"]) + sheet["gy"] * (y - sheet["y0"])
                rows.append((x, y, h, sigma))
    return rows


def fuse(args):
    sheet = None
    if args.model:
        with open(args.model) as handle:
            sheet = json.load(handle).get("sheet")
    sets = [np.load(path) for path in args.results]
    xs, ys = sets[0]["x"], sets[0]["y"]
    step = float(xs[1] - xs[0])
    stack = np.array([np.where(one["trusted"], one["above"], np.nan) for one in sets])
    count = np.isfinite(stack).sum(0)
    filled = np.where(np.isfinite(stack), stack, 0.0)
    mean = filled.sum(0) / np.maximum(count, 1)
    apart = np.where(np.isfinite(stack), stack, -np.inf).max(0) - np.where(np.isfinite(stack), stack, np.inf).min(0)
    trusted = (count > 0) & ~(apart > 1.0)
    above = np.where(trusted, mean, np.nan)
    print("%d sets merged: %.1f %% of the cells trusted (%d dropped: sets more than 1 mm apart)"
          % (len(sets), 100.0 * trusted.mean(), ((count > 0) & (apart > 1.0)).sum()))
    objects, labels = locate.find_objects(xs, ys, above, trusted, region=args.region, with_labels=True)
    points = read_points(args.points, args.dot_offset, sheet)
    fused = fusion.fuse(xs, ys, above, trusted, points, labels=labels, ceiling=args.ceiling, anchor=bool(points))
    zero = fused["anchor"]["offset"]                        # the sensor's zero below the sheet; heights go back to the sheet's
    height, upper = fused["height"] - zero, fused["upper"] - zero
    objects = locate.find_objects(xs, ys, above, trusted, region=args.region, upper=upper)
    inside = np.ones(above.shape, bool)
    if args.region:
        inside = (((xs >= args.region[0]) & (xs <= args.region[2]))[None, :] &
                  ((ys >= args.region[1]) & (ys <= args.region[3]))[:, None])
    bounded = inside & (upper < args.ceiling - zero - 1e-6)
    for one in objects:                                     # how much of each object the bound covers, and the bound there
        mine = (labels == one["label"]) & bounded
        one["bounded_share"] = float(mine.sum()) / float((labels == one["label"]).sum())
        one["upper_bound_where_bounded"] = float(upper[mine].max()) if mine.any() else None
    summary = dict(sets=[os.path.basename(p) for p in args.results], region=args.region, dot_offset=args.dot_offset,
                   points=fused["points_used"], sensor_zero_below_sheet=zero, anchor=fused["anchor"],
                   trusted_share=float(trusted[inside].mean()), bounded_share=float(bounded.sum() / inside.sum()),
                   highest_upper_bound=float(upper[bounded].max()) if bounded.any() else None,
                   ceiling=args.ceiling, objects=objects,
                   fusion_objects=dict((str(k), v) for k, v in fused["objects"].items()),
                   sources=dict((name, int((fused["source"][inside] == code).sum()))
                                for code, name in enumerate(fusion.SOURCES)))
    with open(args.out + ".json", "w") as handle:
        json.dump(summary, handle, indent=1)
    np.savez_compressed(args.out + ".npz", x=xs, y=ys, stereo=above, trusted=trusted, height=height, upper=upper,
                        sigma=fused["sigma"], source=fused["source"], labels=labels, points=np.array(points).reshape(-1, 4))
    print("sensor zero %.2f mm below the sheet (%d points, robust sd %s)"
          % (zero, fused["anchor"]["samples"], fused["anchor"]["sd"]))
    for one in objects:
        print("  %s %d: box %s, %.0f cm2, %.0f %% seen by stereo, top %s, highest %s; %.0f %% of it bounded, there no "
              "higher than %s mm%s"
              % (one["kind"], one["label"], [round(v, 1) for v in one["bbox"]], one["area"] / 100.0,
                 100 * one["coverage"], one["top_height"] and round(one["top_height"], 2),
                 one["max_height"] and round(one["max_height"], 2), 100 * one["bounded_share"],
                 one["upper_bound_where_bounded"] and round(one["upper_bound_where_bounded"], 1),
                 " (cut by the region)" if one["touches_border"] else ""))
    print("upper bound: %.1f %% of the region bounded, highest %.1f mm" % (100 * summary["bounded_share"],
                                                                         summary["highest_upper_bound"] or float("nan")))
    lo, hi = args.colours
    scale = 3
    rect = (xs[0] - step / 2, ys[0] - step / 2, xs[-1] + step / 2, ys[-1] + step / 2)
    px = lambda x, y: (int(round((x - rect[0]) * scale)), int(round((rect[3] - y) * scale)))

    def outlines(img):
        for one in objects:
            pts = np.array([px(x, y) for x, y in one["polygon"]], np.int32)
            cv2.polylines(img, [pts], True, (255, 255, 255) if one["kind"] == "object" else (160, 160, 160), 2, cv2.LINE_AA)
        if args.region:
            cv2.rectangle(img, px(args.region[0], args.region[3]), px(args.region[2], args.region[1]), (200, 200, 200), 1)
        return img

    def save(name, grid, known, title, dots=False):
        img = cv2.resize(_picture(grid, known, lo, hi, 1), None, fx=scale * step, fy=scale * step,
                         interpolation=cv2.INTER_NEAREST)
        outlines(img)
        if dots:
            for x, y, h, _ in points:
                shade = int(np.clip((h - zero - lo) / (hi - lo), 0, 1) * 255)
                colour = cv2.applyColorMap(np.array([[shade]], np.uint8), cv2.COLORMAP_TURBO)[0, 0]
                cv2.circle(img, px(x, y), 7, (0, 0, 0), -1, cv2.LINE_AA)
                cv2.circle(img, px(x, y), 5, tuple(int(v) for v in colour), -1, cv2.LINE_AA)
        cv2.imwrite(args.out + name, _legend(img, lo, hi, rect, scale, title))

    save("_points.png", above, trusted, "Stereo height above the sheet, mm (grey: not trusted); dots: thickness sensor", dots=True)
    save("_fused.png", height, np.isfinite(height), "Fused height above the sheet, mm (grey: unknown)", dots=True)
    save("_upper.png", upper, bounded, "No higher than this, mm above the sheet (grey: not bounded, or outside the region)")
    print("wrote %s.json, .npz, _points.png, _fused.png, _upper.png" % args.out)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    cal = sub.add_parser("calibrate")
    cal.add_argument("sets", nargs="+")
    cal.add_argument("--out", required=True)
    cal.add_argument("--region", type=float, nargs=4, default=None)
    cal.add_argument("--start", help="a model file to start from instead of the built-in prior")
    cal.set_defaults(run=calibrate)
    mea = sub.add_parser("measure")
    mea.add_argument("set")
    mea.add_argument("--model", required=True)
    mea.add_argument("--out", required=True)
    mea.add_argument("--rect", type=float, nargs=4, default=[60.0, 20.0, 350.0, 350.0])
    mea.add_argument("--step", type=float, default=stereo.STEP)
    mea.add_argument("--heights", type=float, nargs=2, default=[-3.0, 55.0])
    mea.add_argument("--colours", type=float, nargs=2, default=[-1.0, 14.0], help="the colour scale's ends, mm")
    mea.set_defaults(run=measure)
    fus = sub.add_parser("fuse")
    fus.add_argument("results", nargs="+", help="measure's PREFIX.npz files, on one grid")
    fus.add_argument("--out", required=True)
    fus.add_argument("--points", nargs="*", default=[], help="thickness CSVs")
    fus.add_argument("--dot-offset", type=float, nargs=2, default=[0.0, 0.0], help="where the dot lands minus the head position")
    fus.add_argument("--model", help="the camera model file, for the sheet's slope")
    fus.add_argument("--region", type=float, nargs=4, default=None)
    fus.add_argument("--ceiling", type=float, default=55.0, help="how tall an unmeasured thing could be, mm")
    fus.add_argument("--colours", type=float, nargs=2, default=[-1.0, 18.0])
    fus.set_defaults(run=fuse)
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
