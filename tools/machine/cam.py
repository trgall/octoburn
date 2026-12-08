#!/usr/bin/env python3
"""Camera-only capture for the Snapmaker 10W head camera through OctoPrint + the touchscreen.

Safety: sends only G90 / G0 moves (never any laser, G92 or homing command) and the reports M400,
M114 and M211; refuses any pose outside the limits below, which are lowered to the machine's own
travel (M211) before anything moves; refuses to run if a work offset is active or a job is running.
Usage: cam.py OUTDIR  x,y,z [x,y,z ...]      (machine coordinates, mm)
"""
import json, os, re, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

OCTO = "http://" + os.environ.get("OCTOPRINT_HOST", "localhost:5000")
TOUCH = os.environ.get("SNAPMAKER_TOUCHSCREEN", "http://snapmaker.local:8080")
with open(os.path.expanduser(os.environ.get("OCTOPRINT_KEY_FILE", "~/.octoprint-api-key"))) as _f:
    KEY = _f.read().strip()
Z_MIN, Z_MAX = 100.0, 332.0          # machine Z; the owner: the air shield may hit the slate below ~50
X_MIN, X_MAX = -15.0, 320.0
Y_MIN, Y_MAX = 5.0, 345.0
# Y_MAX and Z_MAX above are caps, right for a machine whose travel ends at Y347 Z334. The touchscreen's
# Quick Swap Kit setting takes 15 mm off both ends (Y332 Z319), so main() lowers them to END_MARGIN
# under what the machine itself reports (M211), or to the UNREAD values when it does not answer.
END_MARGIN = 2.0
Y_MAX_UNREAD, Z_MAX_UNREAD = 330.0, 315.0
M211_MAX = re.compile(r"Max:\s*X\s*(-?[\d.]+)\s*Y\s*(-?[\d.]+)\s*Z\s*(-?[\d.]+)")
QUALITY = 8


def octo(path, body=None, timeout=90):
    req = urllib.request.Request(OCTO + path, headers={"X-Api-Key": KEY, "Content-Type": "application/json"},
                                 data=None if body is None else json.dumps(body).encode())
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return json.loads(raw) if raw.strip() else {}


OFFSET = (0.0, 0.0, 0.0)      # work - machine, refreshed by every position()


def position():
    """Waits for motion to finish (M400), reads M114, returns the MACHINE position (from the step
    counters, so a G92 / work origin cannot fool it) and remembers the work offset."""
    global OFFSET
    import m114
    p = m114.read()
    OFFSET = p["offset"]
    return p["machine"]


def to_work(x, y, z):
    return x + OFFSET[0], y + OFFSET[1], z + OFFSET[2]


def machine_max(timeout=20.0):
    """The ends of the machine's travel, (x, y, z) from M211's "Max:" (a report: nothing moves and
    nothing changes), or None when no such reply is seen. Read like m114.read(): through the socket."""
    import m114, websocket
    try:
        login = m114._post("/api/login", {"passive": True})
        ws = websocket.create_connection("ws://%s/sockjs/websocket" % m114.OCTO, timeout=timeout)
    except Exception:
        return None
    try:
        ws.send(json.dumps({"auth": "%s:%s" % (login["name"], login["session"])}))
        time.sleep(0.5)
        m114._post("/api/printer/command", {"commands": ["M211"]})
        t0 = time.time()
        while time.time() - t0 < timeout:
            msg = json.loads(ws.recv())
            for line in (msg.get("current") or {}).get("logs") or []:
                m = M211_MAX.search(line)
                if m:
                    return tuple(float(v) for v in m.groups())
    except Exception:
        return None
    finally:
        ws.close()
    return None


FITTED = False                # True once fit_limits() has run: move() runs it before the first move


def fit_limits():
    """Lowers Y_MAX and Z_MAX to the machine's own travel. They are never raised above the caps."""
    global Y_MAX, Z_MAX, FITTED
    FITTED = True
    top = machine_max()
    if top is None:
        Y_MAX, Z_MAX = min(Y_MAX, Y_MAX_UNREAD), min(Z_MAX, Z_MAX_UNREAD)
        print("M211 not read: limits lowered to Y %.0f Z %.0f (right for a travel that ends at Y332 Z319)"
              % (Y_MAX, Z_MAX), flush=True)
    else:
        Y_MAX, Z_MAX = min(Y_MAX, top[1] - END_MARGIN), min(Z_MAX, top[2] - END_MARGIN)


def check_idle():
    st = octo("/api/plugin/laserheightprobe")
    if st.get("running"):
        raise SystemExit("ABORT: an OctoBurn job is running")
    flags = octo("/api/printer")["state"]["flags"]
    if flags.get("printing") or flags.get("paused") or not flags.get("operational"):
        raise SystemExit("ABORT: printer not idle/operational: %s" % flags)


def gcode(*lines):
    for line in lines:
        word = line.split()[0]
        if word not in ("G90", "G0", "M400"):
            raise SystemExit("ABORT: refusing to send %r" % line)
    octo("/api/printer/command", {"commands": list(lines)})


def move(x, y, z):
    if not FITTED:                         # a script that imports this module and calls move() itself
        fit_limits()
    if not (X_MIN <= x <= X_MAX and Y_MIN <= y <= Y_MAX and Z_MIN <= z <= Z_MAX):
        raise SystemExit("ABORT: pose %s outside limits" % ((x, y, z),))
    cx, cy, cz = position()
    wx, wy, wz = to_work(x, y, z)          # G0 takes work coordinates
    if z >= cz:   # rising: Z first
        gcode("G90", "G0 Z%.2f F1500" % wz, "G0 X%.2f Y%.2f F4000" % (wx, wy))
    else:         # descending: XY first, then Z
        gcode("G90", "G0 X%.2f Y%.2f F4000" % (wx, wy), "G0 Z%.2f F1500" % wz)
    time.sleep(0.5)
    px, py, pz = position()
    if max(abs(px - x), abs(py - y), abs(pz - z)) > 0.15:
        raise SystemExit("ABORT: arrived at %s, wanted %s" % ((px, py, pz), (x, y, z)))
    return px, py, pz


def get(url, timeout=20):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read()


def photo(x, y, z):
    """x, y, z = machine position the head is at; the touchscreen is given the same point in
    work coordinates (what it uses), so it has nothing to move."""
    x, y, z = to_work(x, y, z)
    before = get(TOUCH + "/api/get_camera_image?index=0")
    r = get(TOUCH + "/api/request_capture_photo?index=0&x=%.1f&y=%.1f&z=%.1f&feedRate=3000&photoQuality=%d"
            % (x, y, z, QUALITY), 60)
    if b"true" not in r:
        raise SystemExit("ABORT: touchscreen refused: %r" % r[:200])
    t0 = time.time()
    while time.time() - t0 < 40:
        img = get(TOUCH + "/api/get_camera_image?index=0")
        if img[:2] == b"\xff\xd8" and img != before:
            return img
        time.sleep(0.5)
    raise SystemExit("ABORT: no new photo after 40 s")


def main():
    out = sys.argv[1]
    poses = [tuple(round(float(v), 1) for v in a.split(",")) for a in sys.argv[2:]]
    for p in poses:
        if not (X_MIN <= p[0] <= X_MAX and Y_MIN <= p[1] <= Y_MAX and Z_MIN <= p[2] <= Z_MAX):
            raise SystemExit("ABORT: pose %s outside limits (nothing moved)" % (p,))
    check_idle()
    fit_limits()
    for p in poses:
        if not (Y_MIN <= p[1] <= Y_MAX and Z_MIN <= p[2] <= Z_MAX):
            raise SystemExit("ABORT: pose %s outside this machine's travel (Y up to %.1f, Z up to %.1f; nothing moved)"
                             % (p, Y_MAX, Z_MAX))
    os.makedirs(out, exist_ok=True)
    meta_path = os.path.join(out, "poses.json")
    meta = []
    if os.path.exists(meta_path):
        with open(meta_path) as f:
            meta = json.load(f)
    for i, (x, y, z) in enumerate(poses, start=len(meta)):
        at = move(x, y, z)
        img = photo(*at)
        after = position()
        if max(abs(a - b) for a, b in zip(at, after)) > 0.15:
            raise SystemExit("ABORT: head moved during the photo: %s -> %s" % (at, after))
        name = "%03d_x%.1f_y%.1f_z%.1f.jpg" % (i, x, y, z)
        with open(os.path.join(out, name), "wb") as f:
            f.write(img)
        meta.append(dict(file=name, x=at[0], y=at[1], z=at[2], quality=QUALITY, time=time.time(), frame="machine"))
        with open(meta_path + ".tmp", "w") as f:      # explicit close: under PyPy an unclosed handle flushes late
            json.dump(meta, f, indent=1)
        os.replace(meta_path + ".tmp", meta_path)
        print(name, len(img), flush=True)


if __name__ == "__main__":
    main()
