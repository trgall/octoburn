#!/usr/bin/env python3
"""Read M114 through OctoPrint's push socket: work position, step counters, machine position, offset.
Read-only (sends only M114). Machine = counts / steps + zero (measured at home 2026-11-28)."""
import json, os, re, time, urllib.request
import websocket

OCTO = os.environ.get("OCTOPRINT_HOST", "localhost:5000")          # host:port
with open(os.path.expanduser(os.environ.get("OCTOPRINT_KEY_FILE", "~/.octoprint-api-key"))) as _f:
    KEY = _f.read().strip()
STEPS = (160.0, 160.0, 400.0)
ZERO = (-19.0, -10.0, 0.0)
RE = re.compile(r"X:\s*(-?[\d.]+)\s+Y:\s*(-?[\d.]+)\s+Z:\s*(-?[\d.]+).*?Count\s+X:\s*(-?\d+)\s+Y:\s*(-?\d+)\s+Z:\s*(-?\d+)")


def _post(path, body):
    req = urllib.request.Request("http://%s%s" % (OCTO, path), data=json.dumps(body).encode(),
                                 headers={"X-Api-Key": KEY, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
    return json.loads(raw) if raw.strip() else {}


def read(timeout=60.0):
    login = _post("/api/login", {"passive": True})
    ws = websocket.create_connection("ws://%s/sockjs/websocket" % OCTO, timeout=timeout)
    try:
        ws.send(json.dumps({"auth": "%s:%s" % (login["name"], login["session"])}))
        time.sleep(0.5)
        _post("/api/printer/command", {"commands": ["M400", "M114"]})
        t0 = time.time()
        while time.time() - t0 < timeout:
            msg = json.loads(ws.recv())
            for line in (msg.get("current") or {}).get("logs") or []:
                m = RE.search(line)
                if m and "Count" in line:
                    work = tuple(float(m.group(i)) for i in (1, 2, 3))
                    counts = tuple(int(m.group(i)) for i in (4, 5, 6))
                    machine = tuple(round(c / s + z, 3) for c, s, z in zip(counts, STEPS, ZERO))
                    offset = tuple(round(w - mm, 3) for w, mm in zip(work, machine))
                    return dict(work=work, counts=counts, machine=machine, offset=offset)
    finally:
        ws.close()
    raise RuntimeError("no M114 reply seen")


if __name__ == "__main__":
    print(json.dumps(read()))
