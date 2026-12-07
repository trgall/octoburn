"""Synthetic photo sets for the photogrammetry tests: a speckled surface of known shape,
photographed through a known small camera with compositor.render_photo."""
import pytest

np = pytest.importorskip("numpy")          # skipped, not a collection error, where numpy is not installed

from lhp_pkg import camera_model as cm
from lhp_pkg import compositor as co
from lhp_pkg import cvio

RECT = (0.0, 0.0, 240.0, 240.0)          # the textured sheet, B frame
DPM = 8.0


def camera(**changes):
    """A quarter-size head camera with every term the real one has: non-square pixels, an offset
    principal point, distortion, a small tilt and yaw, skew, and the camera beside the beam."""
    values = dict(f=300.0, aspect=0.94, cx=166.0, cy=193.0, k1=-0.03, k2=0.01, rvec=(0.004, -0.003, 0.02),
                  t=(-6.0, 0.6), e=-10.0, width=320, height=400, skew=0.003)
    values.update(changes)
    return cm.CameraModel(**values)


_SPECKLE = {}


def speckle(seed=1, rect=RECT, dpm=DPM):
    """(raster, rgeom): random detail from 0.5 mm to a few mm, mid-grey, nothing clipped.
    Made once for each set of arguments (it takes 0.7 s) and handed out read-only."""
    key = (seed, tuple(rect), dpm)
    if key not in _SPECKLE:
        rng = np.random.RandomState(seed)
        w, h = int(round((rect[2] - rect[0]) * dpm)), int(round((rect[3] - rect[1]) * dpm))
        img = np.zeros((h, w), np.float32)
        for sigma_mm in (0.4, 1.0, 2.5):
            layer = cvio.blur(rng.standard_normal((h, w)).astype(np.float32), sigma_mm * dpm)
            img += layer / layer.std()
        img = np.clip(128.0 + 30.0 * img, 20, 235).astype(np.uint8)
        img.setflags(write=False)
        _SPECKLE[key] = img
    return _SPECKLE[key], dict(x0=rect[0], y1=rect[3], dpm=dpm)


def plain(grey=128, rect=RECT, dpm=DPM):
    w, h = int(round((rect[2] - rect[0]) * dpm)), int(round((rect[3] - rect[1]) * dpm))
    return np.full((h, w), grey, np.uint8), dict(x0=rect[0], y1=rect[3], dpm=dpm)


def grid_paper(period=5.0, line=0.6, rect=RECT, dpm=DPM):
    """(raster, rgeom): ruled paper, dark lines every period mm both ways and nothing else: a
    texture that matches itself again one period on."""
    w, h = int(round((rect[2] - rect[0]) * dpm)), int(round((rect[3] - rect[1]) * dpm))
    img = np.full((h, w), 200, np.uint8)
    x, y = np.arange(w) / dpm, np.arange(h) / dpm
    img[:, (x % period) < line] = 60
    img[(y % period) < line, :] = 60
    return img, dict(x0=rect[0], y1=rect[3], dpm=dpm)


def heads(z, centre=(120.0, 120.0), pitch=(30.0, 40.0), count=(3, 3)):
    xs = centre[0] + (np.arange(count[0]) - (count[0] - 1) / 2.0) * pitch[0]
    ys = centre[1] + (np.arange(count[1]) - (count[1] - 1) / 2.0) * pitch[1]
    return [(float(x), float(y), float(z)) for y in ys for x in xs]


def shoot(model, raster, rgeom, at, surface=None, h=0.0):
    """photos [{head, img (grey)}] of the raster lying on surface(x, y) (or flat at h)."""
    out = []
    for head in at:
        img = co.render_photo(raster, rgeom, model, head, (0.0, 0.0), h, surface=surface)
        out.append(dict(head=head, img=np.ascontiguousarray(img[:, :, 0])))
    return out


def block(x0, y0, x1, y1, top):
    """surface(x, y): a block of height top on a flat bed."""
    return lambda x, y: np.where((x >= x0) & (x <= x1) & (y >= y0) & (y <= y1), float(top), 0.0)
