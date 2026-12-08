#!/usr/bin/env python3
"""Score the two ways of burning on a surface that is not flat, offline: no printer, no OctoPrint.

  surface_compare.py --make-test-pattern OUT.gcode [--at X Y] [--parts LIST]
      Writes the comparison pattern (about 40 x 30 mm: hairlines along and across at 300, 900 and
      1500 mm/min, a half-power fill and a dithered patch at 3000 mm/min with 0.1 mm lines, a grid,
      three circles) as the plain GRBL lines LightBurn sends. --parts fill,dither,hairlines,grid,circles
      writes only some of it, each part where it lies in the whole.

  surface_compare.py --job FILE (--field FILE | --synthetic SPEC) [options]
      Plans the job on the surface with each strategy, runs each plan through the motion model and
      prints the scores side by side, then says which way the scan lines should run.

      --job FILE          LightBurn G-code (Save GCode, flat X/Y), or a recorded stream log
                          (rows "<time> RX b'...'"; --after MARK and --until MARK pick a part).
      --field FILE        a saved map: a height field's JSON, the plugin's height_map.json, or an
                          .npz from tools/photogrammetry.py (measure or fuse).
                          --field-offset DX DY: the map's X, Y of LightBurn's zero; --datum MM.
      --synthetic SPEC    plane:10deg[,dir=90] | cylinder:r40,axis=y[,w=20] | dome:h10,r85 |
                          step:5[,axis=y] | flat, any with ,noise=0.05. Laid over --rect
                          X0 Y0 X1 Y1 (default: the job's burns and 10 mm round them).
      --focus Z           machine Z at which the beam is in focus on the bed (default 40).
      --band T[,T...]     band thickness(es) in mm (default 0.3).
      --strategies LIST   flat,follow,bands (default: all three).
      --gap MM            the module's lowest point above its focus (default 10: the bare hood),
                          as a flat plate the size of the module. --nozzle R,GAP,BODY instead: a
                          nozzle of radius R at GAP, the rest of the module at BODY.
      --margin MM         clearance kept between the module and the surface (default 0.5).
      --ceiling MM|max|none   the tallest thing that may stand on ground nobody measured
                          (default max: the field's own highest point; none: unknown).
      --smooth MM         smooth the field over this radius first.
      --m4                the plans switch the beam on with M4 (power follows speed).
      --json OUT          the full results as JSON.   --markdown: the table in Markdown.

Nothing here talks to a machine, and the plans are not written out: this scores them.
"""
import argparse
import json
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if "lhp_pkg" not in sys.modules:            # the plugin's modules without its __init__ (flask, octoprint), and the
    package = types.ModuleType("lhp_pkg")    # offline ones beside them, as tests/conftest.py does
    package.__path__ = [os.path.join(ROOT, "octoprint_laserheightprobe"), os.path.join(ROOT, "tools", "offline")]
    sys.modules["lhp_pkg"] = package

from lhp_pkg import surface  # noqa: E402
from lhp_pkg import surface_plan  # noqa: E402
from lhp_pkg import surface_sim  # noqa: E402
from lhp_pkg import surface_sources  # noqa: E402
from lhp_pkg.rotary_gcode import TranslateError  # noqa: E402


def burn_box(moves):
    """(x0, y0, x1, y1) of the job's burns (their ends and their starts)."""
    xs, ys, prev = [], [], None
    for mv in moves:
        if mv["fire"]:
            for p in (prev, (mv["u"], mv["v"])):
                if p is not None:
                    xs.append(p[0])
                    ys.append(p[1])
        prev = (mv["u"], mv["v"])
    if not xs:
        raise TranslateError("nothing in the job burns")
    return min(xs), min(ys), max(xs), max(ys)


def profile_from(args):
    if args.nozzle:
        try:
            radius, gap, body = (float(v) for v in args.nozzle.split(","))
        except ValueError:
            raise TranslateError("--nozzle takes R,GAP,BODY, e.g. 5,2,10")
        return surface.ModuleProfile.nozzle(gap, radius, body)
    return surface.ModuleProfile.plate(args.gap)


def field_from(args, moves):
    if args.field:
        field = surface_sources.load(args.field, offset=tuple(args.field_offset), datum=args.datum)
    else:
        if args.rect:
            rect = tuple(args.rect)
        else:
            x0, y0, x1, y1 = burn_box(moves)
            rect = (x0 - 10.0, y0 - 10.0, x1 + 10.0, y1 + 10.0)
        field = surface_sources.synthetic(args.synthetic, rect, cell=args.cell)
    if args.smooth:
        field = field.smoothed(args.smooth)
    if args.ceiling != "none":
        field = field.with_ceiling("max" if args.ceiling == "max" else float(args.ceiling))
    return field


def run(args):
    lines = surface_sim.load_job(args.job, after=args.after, until=args.until)
    moves = surface_plan.read_job(lines)
    if not moves:
        raise TranslateError("no moves in %s" % args.job)
    field = field_from(args, moves)
    profile = profile_from(args)
    setup = surface_plan.Setup(field, args.focus, profile=profile, margin=args.margin, dynamic_power=args.m4)
    names, options = [], {}
    for name in [s.strip() for s in args.strategies.split(",") if s.strip()]:
        if name not in surface_plan.STRATEGIES:
            raise TranslateError("unknown strategy %r: flat, follow or bands" % name)
        if name != "bands":
            names.append(name)
            continue
        for t in [float(v) for v in str(args.band).split(",")]:
            names.append("bands %g" % t)
            options["bands %g" % t] = dict(thickness=t)
    results = surface_sim.compare(moves, setup, names, options)
    advice = surface_sim.advise_scan(moves, field)
    box = burn_box(moves)
    low, high = field.range()
    head = ["job: %s: %d moves, burns from X%.1f Y%.1f to X%.1f Y%.1f" % ((os.path.basename(args.job), len(moves)) + box),
            "surface: %s; measured heights %.2f to %.2f mm, %.0f %% of its grid measured; ceiling %s"
            % (field.source, low, high, 100 * field.coverage(),
               "unknown" if field.ceiling == surface.INF else "%.2f mm" % field.ceiling),
            "module: %s; %.1f mm kept clear; bed focus at machine Z%g%s"
            % (profile.name, args.margin, args.focus, "; M4 (power follows speed)" if args.m4 else "")]
    text = "\n".join(head) + "\n\n" + surface_sim.table(results, markdown=args.markdown) + "\n\nscan direction: " + advice["advice"]
    if args.json:
        with open(args.json, "w") as handle:
            json.dump(dict(job=os.path.basename(args.job), surface=field.source, results=results, advice=advice),
                      handle, indent=1)
    return text, results, advice


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--make-test-pattern", metavar="OUT")
    ap.add_argument("--at", type=float, nargs=2, default=(0.0, 0.0), metavar=("X", "Y"))
    ap.add_argument("--parts", default=",".join(surface_sim.PATTERN_PARTS))
    ap.add_argument("--job")
    ap.add_argument("--after")
    ap.add_argument("--until")
    ap.add_argument("--field")
    ap.add_argument("--field-offset", type=float, nargs=2, default=(0.0, 0.0), metavar=("DX", "DY"))
    ap.add_argument("--datum", type=float, default=None)
    ap.add_argument("--synthetic")
    ap.add_argument("--rect", type=float, nargs=4, metavar=("X0", "Y0", "X1", "Y1"))
    ap.add_argument("--cell", type=float, default=0.5)
    ap.add_argument("--focus", type=float, default=40.0)
    ap.add_argument("--band", default="0.3")
    ap.add_argument("--strategies", default="flat,follow,bands")
    ap.add_argument("--gap", type=float, default=surface.DEFAULT_GAP)
    ap.add_argument("--nozzle")
    ap.add_argument("--margin", type=float, default=0.5)
    ap.add_argument("--ceiling", default="max")
    ap.add_argument("--smooth", type=float, default=0.0)
    ap.add_argument("--m4", action="store_true")
    ap.add_argument("--json")
    ap.add_argument("--markdown", action="store_true")
    args = ap.parse_args(argv)
    try:
        if args.make_test_pattern:
            lines = surface_sim.comparison_pattern(origin=tuple(args.at),
                                                   parts=[p.strip() for p in args.parts.split(",") if p.strip()])
            with open(args.make_test_pattern, "w") as handle:
                handle.write("\n".join(lines) + "\n")
            print("wrote %s: %d lines, %g x %g mm from X%g Y%g"
                  % ((args.make_test_pattern, len(lines)) + surface_sim.PATTERN_SIZE + tuple(args.at)))
            if not args.job:
                return 0
        if not args.job or bool(args.field) == bool(args.synthetic):
            ap.error("give --job and one of --field or --synthetic (or --make-test-pattern alone)")
        text, _, _ = run(args)
    except (TranslateError, ValueError, OSError) as exception:
        print("surface_compare: %s" % exception, file=sys.stderr)
        return 2
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
