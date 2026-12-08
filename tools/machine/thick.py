#!/usr/bin/env python3
"""Snapmaker touchscreen red-dot material-thickness readings at head positions (machine X, Y).

The touchscreen moves the head itself and switches its red measuring light on; the laser does
not fire. X, Y are the HEAD position, not where the dot lands. Refuses if a work offset is
active, records the head position before/after every reading, and stops if the head is ever
found below Z_STOP afterwards.
Usage: thick.py OUT.csv x,y [x,y ...]
"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cam

Z_STOP = 60.0
# Y_MAX: a machine with the touchscreen's Quick Swap Kit setting on ends at Y332 (Y347 with it off),
# so 330 is inside both. Read M211 for the real limits.
X_MIN, X_MAX, Y_MIN, Y_MAX = 0.0, 320.0, 10.0, 330.0
OFFSET_TOLERANCE = 0.02       # mm: more work - machine than this is a work origin


def refuse_work_offset():
    """The touchscreen takes the points in work coordinates and the limits above are the
    machine's, so the two frames must be the same one. Reads the position (sends only M400 and
    M114) and stops, before anything is asked of the touchscreen, when a work origin is active."""
    cam.position()                                 # refreshes cam.OFFSET (work - machine)
    if max(abs(v) for v in cam.OFFSET) > OFFSET_TOLERANCE:
        raise SystemExit("ABORT: a work offset is active (work - machine = X%+.2f Y%+.2f Z%+.2f): home with G28 "
                         "from OctoPrint first (nothing moved)" % tuple(cam.OFFSET))


def main(argv=None):
    argv = sys.argv if argv is None else argv
    out = argv[1]
    pts = [tuple(round(float(v), 1) for v in a.split(",")) for a in argv[2:]]
    for x, y in pts:
        if not (X_MIN <= x <= X_MAX and Y_MIN <= y <= Y_MAX):
            raise SystemExit("ABORT: point %s outside limits (nothing moved)" % ((x, y),))
    cam.check_idle()
    refuse_work_offset()
    new = not os.path.exists(out)
    with open(out, "a") as f:
        if new:
            f.write("req_x,req_y,thickness_mm,before_z,after_x,after_y,after_z,off_x,off_y,off_z,seconds,raw\n")
        for x, y in pts:
            bx, by, bz = cam.position()            # machine coordinates
            t0 = time.time()
            raw = cam.get(cam.TOUCH + "/api/request_Laser_Material_Thickness?x=%.1f&y=%.1f&feedRate=3000" % (x, y), 120)
            dt = time.time() - t0
            ax, ay, az = cam.position()
            try:
                th = json.loads(raw).get("thickness")
            except Exception:
                th = None
            f.write("%.1f,%.1f,%s,%.2f,%.2f,%.2f,%.2f,%.2f,%.2f,%.2f,%.1f,%s\n" % (
                x, y, th, bz, ax, ay, az, cam.OFFSET[0], cam.OFFSET[1], cam.OFFSET[2], dt, raw.decode("ascii", "replace").replace(",", ";").replace("\n", " ").strip()))
            f.flush()
            print(x, y, th, "machine after", (ax, ay, az), "offset", cam.OFFSET, "%.1fs" % dt, flush=True)
            if az < Z_STOP:
                raise SystemExit("STOP: head left at Z %.1f (< %.0f) after a reading" % (az, Z_STOP))


if __name__ == "__main__":
    main()
