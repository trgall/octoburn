"""A touchscreen that is not there: a small HTTP server on this machine that answers as the
Snapmaker touchscreen does for the touchscreen link's requests, and counts everything it is asked.

- POST /api/v1/connect           a token; one it has accepted before is taken back without a tap
- GET  /api/v1/status?token=     204 until accept() is called, 200 after, 401 for any other token
- POST /api/v1/disconnect        ends the session, keeps the acceptance
- GET  /api/request_10w_laser_camera_calibration, POST /api/set_10w_laser_camera_calibration_matrix
Every other path is answered 200 and noted in `forbidden`: a test asserts that list is empty.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, unquote_plus, urlsplit

STORED = dict(points=[dict(x=382, y=496), dict(x=676, y=504), dict(x=670.72, y=782.08), dict(x=373.76, y=769.28)],
              corners=[dict(x=122, y=228), dict(x=222, y=228), dict(x=222, y=128), dict(x=122, y=128)])
STATUS = dict(status="IDLE", x=-19.0, y=332.0, z=319.0, homed=True, offsetX=0.0, offsetY=0.0, offsetZ=0.0,
              toolHead="TOOLHEAD_LASER_2", laserFocalLength=22, laserPower=0, laserCamera=True,
              moduleList=dict(enclosure=True, rotaryModule=False), isEnclosureDoorOpen=False)
KNOWN = {("POST", "/api/v1/connect"), ("POST", "/api/v1/disconnect"), ("GET", "/api/v1/status"),
         ("GET", "/api/request_10w_laser_camera_calibration"), ("POST", "/api/set_10w_laser_camera_calibration_matrix")}


class FakeScreen(object):
    def __init__(self, calibration=STORED, status=None, series="Snapmaker 2.0 A350"):
        self.calibration = None if calibration is None else json.dumps(calibration)
        self.status = dict(STATUS, **(status or {}))
        self.series = series
        self.requests = []            # (method, path, query dict, form dict)
        self.forbidden = []           # requests no test should ever see
        self.accepted = set()         # tokens accepted on the "screen"
        self.current = None           # the session's token, as the touchscreen holds one at a time
        self.auto_accept = False      # accept every request at once
        self.busy = False             # another program holds the session: 403
        self.drop_writes = False      # answer the write 200 and keep the old calibration
        self.refuse_writes = False    # answer the write 500
        self.issued = 0
        screen = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _answer(self, code, body=b"", kind="application/json"):
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _handle(self, method):
                parts = urlsplit(self.path)
                query = dict((k, v[0]) for k, v in parse_qs(parts.query, keep_blank_values=True).items())
                length = int(self.headers.get("Content-Length") or 0)
                form = dict((k, v[0]) for k, v in parse_qs(self.rfile.read(length).decode("ascii")).items()) if length else {}
                screen.requests.append((method, parts.path, query, form))
                if (method, parts.path) not in KNOWN:
                    screen.forbidden.append((method, parts.path))
                    return self._answer(200, b"{}")
                code, body = screen.answer(method, parts.path, query, form)
                self._answer(code, body)

            def do_GET(self):
                self._handle("GET")

            def do_POST(self):
                self._handle("POST")

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs=dict(poll_interval=0.02), daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5.0)

    def accept(self):
        """A tap on Accept on the touchscreen."""
        if self.current:
            self.accepted.add(self.current)

    def refuse(self):
        """A tap on Refuse, or 5 s with no request: the session is gone."""
        self.current = None

    def paths(self):
        return [(m, p) for m, p, _, _ in self.requests]

    def answer(self, method, path, query, form):
        if path == "/api/v1/connect":
            if self.busy:
                return 403, b"Failed to connect."
            token = form.get("token") or query.get("token")
            if token not in self.accepted:
                self.issued += 1
                token = "token-%d-0123456789abcdef" % self.issued
                if self.auto_accept:
                    self.accepted.add(token)
            self.current = token
            return 200, json.dumps(dict(token=token, readonly=False, series=self.series, headType=4,
                                        hasEnclosure=True)).encode("ascii")
        if path == "/api/v1/status":
            token = query.get("token")
            if token is None:
                return 400, b""
            if token != self.current:
                return 401, b"Machine is not connected yet."
            if token not in self.accepted:
                return 204, b""
            return 200, json.dumps(self.status).encode("ascii")
        if path == "/api/v1/disconnect":
            if (form.get("token") or query.get("token")) == self.current:
                self.current = None
                return 200, b""
            return 404, b""
        if path == "/api/request_10w_laser_camera_calibration":
            return (204, b"") if self.calibration is None else (200, self.calibration.encode("ascii"))
        if path == "/api/set_10w_laser_camera_calibration_matrix":
            if self.refuse_writes:
                return 500, b""
            matrix = query.get("matrix") or form.get("matrix")
            if matrix is None:
                return 400, b""
            if not self.drop_writes:
                self.calibration = unquote_plus(matrix)  # the touchscreen URL-decodes what it was given once more
            return 200, b""
        raise AssertionError(path)
