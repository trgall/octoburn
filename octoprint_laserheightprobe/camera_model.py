# coding=utf-8
"""The 10W head camera's geometry: where a bed point lands in the photo, and back.

Frames:
- H, the head: machine X, Y, Z from M114.
- B, the beam frame: for a bed point, the head XY that puts the beam on it. LightBurn's
  coordinates are B - o, where o is the bridge's offset (bridge_offset + the module's dx, dy).
  The model is kept camera-to-beam because it is tied to crosses the beam burned.
- h, height above the bare bed.

The camera only translates with the head. Its centre is C = (Hx + tx, Hy + ty, Z + e - d_bed),
where d_bed is how far the bed reference (flat_bed_z) has moved since calibration. It looks down
with a fixed orientation R = Rodrigues(rvec) . diag(1, -1, -1): image right is +X and image up is
+Y (the back of the bed). The lens is a pinhole with focal length f across and f * aspect down
(the photos' pixels are not square: aspect 0.9385, measured 2026-11-20), a principal point
(cx, cy) and radial distortion k1, k2. skew shears the photo's x by its y (u = f (x + skew y) + cx):
a machine whose X and Y travel are not quite square looks exactly like that to a camera that only
translates (sheet_calib.py measures it; 0 unless fitted).

Measured on the A350 (2026-11-20):
- px/mm is about 814 / (Z + 5), so f is about 814 and e about 5.
- The view drifts about 7 mm in Y between Z200 and Z40, mostly from the principal point.
- The camera looks about 57 mm to the -X side of the beam.
"""
from __future__ import absolute_import

import copy
import time

from .closeup_libs import CloseupError, np as _np

WIDTH, HEIGHT = 1024, 1280
FIELDS = ("width", "height", "f", "aspect", "cx", "cy", "k1", "k2", "rvec", "t", "e", "bed_ref", "o_burn",
          "z_range", "residuals", "created", "surface_ref", "skew", "bed_plane", "frame")
# What no camera can be (problems()): a focal length that would make the photo's longer side less
# than about 19 degrees or more than about 118 degrees wide (this one: 820 px on 1280, 76 degrees),
# and pixels more than twice as tall as wide or the other way round (this one: 0.94).
F_RANGE = (0.3, 3.0)                       # times the photo's longer side, px
ASPECT_RANGE = (0.5, 2.0)


def rodrigues(rvec):
    np = _np()
    r = np.asarray(rvec, float)
    theta = float(np.linalg.norm(r))
    if theta < 1e-15:
        return np.eye(3)
    k = r / theta
    kx = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + np.sin(theta) * kx + (1 - np.cos(theta)) * kx.dot(kx)


def rvec_of(rot):
    """The rotation vector of a rotation matrix (rodrigues() the other way), for turns well
    short of half a turn: this camera's is a few degrees."""
    np = _np()
    r = np.asarray(rot, float)
    axis = np.array([r[2, 1] - r[1, 2], r[0, 2] - r[2, 0], r[1, 0] - r[0, 1]]) / 2.0
    s = float(np.linalg.norm(axis))
    if s < 1e-15:
        return (0.0, 0.0, 0.0)
    theta = float(np.arctan2(s, (np.trace(r) - 1.0) / 2.0))
    return tuple(float(v) for v in axis * (theta / s))


class CameraModel(object):
    def __init__(self, f=814.0, aspect=1.0, cx=WIDTH / 2.0, cy=HEIGHT / 2.0, k1=0.0, k2=0.0, rvec=(0.0, 0.0, 0.0),
                 t=(0.0, 0.0), e=5.0, width=WIDTH, height=HEIGHT, bed_ref=None, o_burn=None,
                 z_range=None, residuals=None, created=None, surface_ref=None, skew=0.0, bed_plane=None,
                 frame=None):
        self.f, self.cx, self.cy, self.k1, self.k2 = float(f), float(cx), float(cy), float(k1), float(k2)
        self.aspect = float(aspect)              # fy / fx: the photos' pixels are not square
        self.skew = float(skew)
        self.rvec = tuple(float(v) for v in rvec)
        self.t = tuple(float(v) for v in t)
        self.e = float(e)
        self.width, self.height = int(width), int(height)
        self.bed_ref = None if bed_ref is None else float(bed_ref)
        self.o_burn = None if o_burn is None else tuple(float(v) for v in o_burn)
        self.z_range = None if z_range is None else tuple(float(v) for v in z_range)
        self.residuals = residuals
        self.created = created if created is not None else time.time()
        # the height map's value where the calibration board lay (calibrated with no map loaded):
        # surface heights for this camera are map - surface_ref
        self.surface_ref = None if surface_ref is None else float(surface_ref)
        # the bed's slope against the head's XY motion where the board lay, as the calibration
        # measured it: (mm per mm along X, along Y, and the camera-centred point where it is 0).
        # It is the bed's, kept here like bed_ref and surface_ref because the camera was fitted
        # against it; project() and to_plane() never apply it themselves (bed_surface() does).
        self.bed_plane = None if bed_plane is None else tuple(float(v) for v in bed_plane)
        # the machine's frame the calibration photos were taken in: where its Y and Z travel ended
        # (M211's Max Y and Z; frame.py). e, bed_ref and z_range are machine heights, so they hold
        # only in that frame. None: a calibration from before this was kept.
        self.frame = None if frame is None else tuple(float(v) for v in frame)

    def problems(self):
        """Why these numbers cannot be a camera at all: sentences, none when they can. Not a
        judgement of how good the calibration is (calib_solve.summary says that): only numbers
        that are not numbers, and a lens no photo of this size could have come through."""
        bad = self.not_numbers()
        if bad:
            return [bad]
        out, side = [], float(max(self.width, self.height))
        if not F_RANGE[0] * side <= self.f <= F_RANGE[1] * side:
            out.append("the focal length is %.0f px, outside %.0f to %.0f px for a %d x %d photo"
                       % (self.f, F_RANGE[0] * side, F_RANGE[1] * side, self.width, self.height))
        if not (0.0 <= self.cx <= self.width and 0.0 <= self.cy <= self.height):
            out.append("the lens centre (%.0f, %.0f) px is outside the %d x %d photo"
                       % (self.cx, self.cy, self.width, self.height))
        if not ASPECT_RANGE[0] <= self.aspect <= ASPECT_RANGE[1]:
            out.append("the pixels' shape %.2f is outside %g to %g" % ((self.aspect,) + ASPECT_RANGE))
        if not self.z_range or not self.z_range[0] < self.z_range[1]:
            out.append("it does not say which head heights it covers")
        return out

    def not_numbers(self):
        """"f, cx are not a number" when any of the camera's numbers is NaN or an infinity (a
        file can hold them, and every comparison with NaN is false), else None."""
        import math
        values = dict(f=self.f, aspect=self.aspect, cx=self.cx, cy=self.cy, k1=self.k1, k2=self.k2, e=self.e,
                      skew=self.skew)
        for name in ("rvec", "t", "z_range", "bed_plane", "o_burn", "frame"):
            values.update(("%s[%d]" % (name, i), v) for i, v in enumerate(getattr(self, name) or ()))
        for name in ("bed_ref", "surface_ref"):
            if getattr(self, name) is not None:
                values[name] = getattr(self, name)
        bad = sorted(name for name, v in values.items() if not math.isfinite(v))
        return "%s %s not a number" % (", ".join(bad), "is" if len(bad) == 1 else "are") if bad else None

    # -- geometry ------------------------------------------------------------------------------
    def rotation(self):
        np = _np()
        return rodrigues(self.rvec).dot(np.diag([1.0, -1.0, -1.0]))

    def leaned(self, lean, turn=0.0):
        """A copy looking in another direction: every ray of the camera, as it leaves the lens
        towards the bed, turned as one body. lean = (along X, along Y), radians: the ray that
        went straight down now meets a plane H below the camera H * lean further along +X and
        +Y (1 mrad: 0.1 mm for each 100 mm of height). turn: radians about the vertical, the
        view turned anticlockwise seen from above. The lens (f, aspect, cx, cy, k1, k2, skew)
        and the camera's place (t, e) are not touched: this is the camera tilted on the head,
        as when the head itself was tilted, not the lens moved over the sensor."""
        np = _np()
        m = copy.deepcopy(self)
        # a ray's direction on the bed's axes is rotation().T . (its direction in the camera);
        # turned by Rodrigues(a) with a = (lean_y, -lean_x, turn): a x (0, 0, -1) = (lean_x, lean_y, 0).
        # rotation() = Rodrigues(rvec) . D, D = diag(1, -1, -1), and D . Rodrigues(a).T . D = Rodrigues(-D a)
        m.rvec = rvec_of(rodrigues(self.rvec).dot(rodrigues(np.array([-lean[1], -lean[0], turn]))))
        return m

    def down_lean(self):
        """(along X, along Y), radians: how far the camera's own axis (the ray through the lens
        centre cx, cy) leans from straight down. Only differences of it mean anything: a lean
        and a lens centre moved over the sensor look nearly alike in the photos."""
        axis = self.rotation()[2]                  # the camera's z axis on the bed's axes: it points down
        return float(-axis[0] / axis[2]), float(-axis[1] / axis[2])

    def centre(self, head, d_bed=0.0):
        np = _np()
        return np.array([head[0] + self.t[0], head[1] + self.t[1], head[2] + self.e - d_bed])

    def project(self, head, pts, d_bed=0.0):
        """Pixels (N, 2) of B-frame points (N, 3) = (X, Y, h) seen from head (Hx, Hy, Z)."""
        np = _np()
        p = np.atleast_2d(np.asarray(pts, float))
        return self.project_many(np.broadcast_to(np.asarray(head, float), (len(p), 3)), p, d_bed)

    def project_many(self, heads, pts, d_bed=0.0):
        """project() with a head position per point (N, 3): a whole calibration set at once."""
        np = _np()
        p = np.atleast_2d(np.asarray(pts, float))
        hd = np.asarray(heads, float)
        c = np.column_stack([hd[:, 0] + self.t[0], hd[:, 1] + self.t[1], hd[:, 2] + self.e - d_bed])
        xc = (p - c).dot(self.rotation().T)
        if (xc[:, 2] <= 0).any():
            raise CloseupError("a point is level with or above the camera")
        x, y = xc[:, 0] / xc[:, 2], xc[:, 1] / xc[:, 2]
        r2 = x * x + y * y
        s = 1.0 + self.k1 * r2 + self.k2 * r2 * r2
        return np.column_stack([self.f * s * (x + self.skew * y) + self.cx, self.f * self.aspect * s * y + self.cy])

    def to_plane(self, head, px, h, d_bed=0.0):
        """B-frame X, Y (N, 2) on the plane at height h of pixels px (N, 2)."""
        np = _np()
        q = np.atleast_2d(np.asarray(px, float))
        xd, yd = (q[:, 0] - self.cx) / self.f, (q[:, 1] - self.cy) / (self.f * self.aspect)
        xd = xd - self.skew * yd
        x, y = xd.copy(), yd.copy()
        for _ in range(30):                      # fixed point: converges fast for a mild lens
            r2 = x * x + y * y
            s = 1.0 + self.k1 * r2 + self.k2 * r2 * r2
            nx, ny = xd / s, yd / s
            done = np.abs(nx - x).max() < 1e-13 and np.abs(ny - y).max() < 1e-13
            x, y = nx, ny
            if done:
                break
        rays = np.column_stack([x, y, np.ones_like(x)]).dot(self.rotation())    # R^T applied per row
        c = self.centre(head, d_bed)
        h = np.asarray(h, float)
        if (c[2] - h <= 0).any():
            raise CloseupError("the plane at height %.1f is level with or above the camera" % float(np.max(h)))
        lam = (h - c[2]) / rays[:, 2]
        return c[:2] + rays[:, :2] * lam[:, None]

    def bed_surface(self):
        """surface(x, y), B frame: the bed's height from the calibration's fitted plane, 0 at the
        board's middle; None when no slope was fitted (an older model, or a height map was used)."""
        if self.bed_plane is None:
            return None
        np = _np()
        ax, ay, x0, y0 = self.bed_plane
        x0, y0 = x0 + self.t[0], y0 + self.t[1]
        return lambda x, y: ax * (np.asarray(x, float) - x0) + ay * (np.asarray(y, float) - y0)

    def nadir(self, head, h, d_bed=0.0):
        """Where the principal ray meets the plane at height h."""
        p = self.to_plane(head, [[self.cx, self.cy]], h, d_bed)[0]
        return float(p[0]), float(p[1])

    def footprint(self, z, h, margin=0, d_bed=0.0):
        """(x0, y0, x1, y1): the biggest axis-aligned rectangle on the plane at height h, relative
        to the head XY, that the photo from head height z sees with every point at least margin
        pixels inside its edges (one number, or (left, top, right, bottom): the head's shadow
        takes a band on the photo's right)."""
        np = _np()
        head = (0.0, 0.0, z)
        ml, mt, mr, mb = (margin, margin, margin, margin) if np.ndim(margin) == 0 else margin
        n = 257
        us, vs = np.linspace(ml, self.width - mr, n), np.linspace(mt, self.height - mb, n)
        left = self.to_plane(head, np.column_stack([np.full(n, ml), vs]), h, d_bed)
        right = self.to_plane(head, np.column_stack([np.full(n, self.width - mr), vs]), h, d_bed)
        top = self.to_plane(head, np.column_stack([us, np.full(n, mt)]), h, d_bed)
        bottom = self.to_plane(head, np.column_stack([us, np.full(n, self.height - mb)]), h, d_bed)
        x0, x1 = left[:, 0].max(), right[:, 0].min()
        y0, y1 = bottom[:, 1].max(), top[:, 1].min()
        for _ in range(8):                       # only the parts of each edge beside the rectangle count
            x0 = _edge_extreme(left, 1, 0, y0, y1, max)
            x1 = _edge_extreme(right, 1, 0, y0, y1, min)
            y0 = _edge_extreme(bottom, 0, 1, x0, x1, max)
            y1 = _edge_extreme(top, 0, 1, x0, x1, min)
        eps = 1e-6
        return float(x0 + eps), float(y0 + eps), float(x1 - eps), float(y1 - eps)

    def centre_offset(self, z, h, margin=0, d_bed=0.0):
        """The middle of the footprint, relative to the head XY: head = target - this."""
        x0, y0, x1, y1 = self.footprint(z, h, margin, d_bed)
        return (x0 + x1) / 2.0, (y0 + y1) / 2.0

    def pixel_maps(self, head, h, xs, ys, d_bed=0.0):
        """float32 maps (u, v) of the B-frame grid xs, ys (same shape), for cv2.remap. h is one
        height or one per grid point (an uneven bed)."""
        np = _np()
        xs, ys = np.asarray(xs, float), np.asarray(ys, float)
        hs = np.broadcast_to(np.asarray(h, float), xs.shape).ravel()
        px = self.project(head, np.column_stack([xs.ravel(), ys.ravel(), hs]), d_bed)
        return px[:, 0].reshape(xs.shape).astype(np.float32), px[:, 1].reshape(xs.shape).astype(np.float32)

    # -- storage -------------------------------------------------------------------------------
    def to_dict(self):
        out = {}
        for name in FIELDS:
            value = getattr(self, name)
            out[name] = list(value) if isinstance(value, tuple) else value
        return out

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            raise ValueError("a camera model is a set of named numbers, not a %s" % type(data).__name__)
        return cls(**dict((name, data.get(name)) for name in FIELDS if data.get(name) is not None))


def _edge_extreme(edge, along, across, lo, hi, pick):
    """pick (max or min) of edge[:, across] over the points with edge[:, along] in [lo, hi],
    including the edge's values interpolated exactly at lo and hi."""
    np = _np()
    a, c = edge[:, along], edge[:, across]
    order = np.argsort(a)
    a, c = a[order], c[order]
    inside = c[(a >= lo) & (a <= hi)]
    ends = np.interp([lo, hi], a, c)
    return pick(list(inside) + list(ends))
