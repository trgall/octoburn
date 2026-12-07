# coding=utf-8
"""The head photo as an MJPEG stream, for LightBurn's network camera.

LightBurn stops polling a still JPEG URL (on 2026-11-20 it made no request for minutes after an
OctoPrint restart) but holds an MJPEG stream open, as it does go2rtc's bed camera. A flask
route cannot stream (OctoPrint runs flask inside tornado and buffers the whole answer), so this
is a tornado handler, added through the octoprint.server.http.routes hook. The photo only
changes on a capture, so one frame a second is plenty.

The streams need no login (LightBurn cannot send one), so the number open at once is capped:
each is a loop in the server that also streams the burn. One more than the cap is answered 503.
"""
from __future__ import absolute_import

import asyncio

import tornado.iostream
import tornado.web

from . import headcam


class HeadcamStream(tornado.web.RequestHandler):
    def initialize(self, frames, interval=headcam.STREAM_S, streams=None):
        """streams: dict(open, most) shared by the handlers of every stream route (None: no cap)."""
        self.frames, self.interval, self.streams = frames, interval, streams
        self.gone = False

    def on_connection_close(self):
        self.gone = True                          # seen by the loop even while there is no photo to send

    async def get(self):
        streams = self.streams
        if streams is not None and streams["open"] >= streams["most"]:
            self.set_status(503)
            self.set_header("Content-Type", "text/plain")
            self.write("Too many camera streams are open (%d): close one first." % streams["most"])
            return
        if streams is not None:
            streams["open"] += 1
        self.set_header("Content-Type", headcam.MJPEG_TYPE)
        self.set_header("Cache-Control", "no-store")
        try:
            while not self.gone:
                jpeg = self.frames()
                if jpeg:
                    self.write(headcam.mjpeg_part(jpeg))
                    await self.flush()
                await asyncio.sleep(self.interval)
        except tornado.iostream.StreamClosedError:
            pass                                  # LightBurn closed the camera
        finally:
            if streams is not None:
                streams["open"] -= 1
