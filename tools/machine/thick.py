#!/usr/bin/env python3
"""Snapmaker touchscreen red-dot material-thickness readings at head positions (machine X, Y).

The touchscreen moves the head itself and switches its red measuring light on; the laser does
not fire. X, Y are the HEAD position, not where the dot lands. Refuses if a work offset is
active, records the head position before/after every reading, and stops if the head is ever
found below Z_STOP afterwards.
Usage: thick.py OUT.csv x,y [x,y ...]
"""
import json, os, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cam

Z_STOP = 60.0
X_MIN, X_MAX, Y_MIN, Y_MAX = 0.0, 320.0, 10.0, 340.0


def main():
    out = sys.argv[1]
    pts = [tuple(round(float(v), 1) for v in a.split(",")) for a in sys.argv[2:]]
    for x, y in pts:
        if not (X_MIN <= x <= X_MAX and Y_MIN <= y <= Y_MAX):
            raise SystemExit("ABORT: point %s outside limits (nothing moved)" % ((x, y),))
    cam.check_idle()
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
