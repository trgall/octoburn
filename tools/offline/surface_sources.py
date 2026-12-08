# coding=utf-8
"""Height fields the plugin itself does not make: for the offline tools and the tests. Pure: numpy
only (from closeup_libs, inside the functions). Not part of the installed plugin (see
tests/conftest.py for how this directory is imported).

surface.HeightField (in the plugin) is one object for every height source, and the plugin makes
it from its stored height map alone. Here are the other sources:

- from_stereo (stereo.measure's result) and from_fusion (fusion.fuse's);
- load: a saved map, whichever kind of file it is;
- the synthetic ones the tests and tools/surface_compare.py use: plane, cylinder, dome, step_up,
  noisy, from_function, and synthetic, which reads one of them from text.
"""
from __future__ import absolute_import, division

import json
import math

from . import fusion, stereo
from .closeup_libs import np as _np
from .surface import HeightField, SurfaceError


# -- measured surfaces --------------------------------------------------------------------------
def from_stereo(result, trusted=None, offset=(0.0, 0.0), datum=0.0, **kw):
    """stereo.measure's result. Only the cells stereo.trusted() passes are measured (pass
    trusted to give the mask yourself). offset: the camera frame's X, Y of LightBurn's zero."""
    if trusted is None:
        trusted = stereo.trusted(result)
    kw.setdefault("source", "stereo")
    return HeightField.from_grid(result["x"], result["y"], result["height"], valid=trusted, offset=offset,
                                 datum=datum, **kw)


def from_fusion(fused, fill=False, offset=(0.0, 0.0), datum=0.0, **kw):
    """fusion.fuse's result: its heights, sigma and upper bound. Cells it measured (stereo,
    point, both) are measured here; a "conflict" cell is a height for a descent and not one to
    focus on, and a "fill" cell is a guess between samples, so both are unknown unless fill."""
    np = _np()
    source = np.asarray(fused["source"])
    ok = (source == fusion.STEREO) | (source == fusion.POINT) | (source == fusion.BOTH)
    if fill:
        ok |= source == fusion.FILL
    kw.setdefault("source", "fusion")
    return HeightField.from_grid(fused["x"], fused["y"], fused["height"], valid=ok, upper=fused.get("upper"),
                                 sigma=fused.get("sigma"), offset=offset, datum=datum, **kw)


def load(path, offset=(0.0, 0.0), datum=None, **kw):
    """A saved map as a HeightField: the field's own JSON (HeightField.save()), the plugin's
    height_map.json, or an .npz written by tools/photogrammetry.py (measure or fuse)."""
    np = _np()
    if str(path).lower().endswith(".npz"):
        data = np.load(path)
        names = set(data.files)
        if "source" in names:
            return from_fusion(dict((k, data[k]) for k in ("x", "y", "height", "upper", "sigma", "source") if k in names),
                               offset=offset, datum=datum or 0.0, **kw)
        if "trusted" not in names:
            raise SurfaceError("%s has no 'trusted' grid: not a result of photogrammetry.py measure or fuse" % path)
        height = data["above"] if "above" in names else data["height"]
        return from_stereo(dict(x=data["x"], y=data["y"], height=height), trusted=data["trusted"],
                           offset=offset, datum=datum or 0.0, **kw)
    with open(path) as handle:
        data = json.load(handle)
    if "nodes" in data:
        return HeightField.from_height_map(data, offset=offset, datum=datum, **kw)
    if data.get("kind") != "octoburn height field":
        raise SurfaceError("%s is not a height field, a height map or a photogrammetry result" % path)
    field = HeightField.from_dict(data)
    if offset != (0.0, 0.0) or datum:
        field = HeightField.from_grid(field.x, field.y, field.h, upper=field.upper if field.has_upper else None,
                                      offset=offset, datum=datum or 0.0, ceiling=field.ceiling, source=field.source)
    return field


# -- synthetic surfaces -------------------------------------------------------------------------
def from_function(fn, rect, cell=0.5, **kw):
    """fn(x, y) -> height (arrays; NaN = not measured) sampled over rect (x0, y0, x1, y1)."""
    np = _np()
    x0, y0, x1, y1 = rect
    x = x0 + cell * np.arange(int(round((x1 - x0) / cell)) + 1)
    y = y0 + cell * np.arange(int(round((y1 - y0) / cell)) + 1)
    gx, gy = np.meshgrid(x, y)
    kw.setdefault("source", "synthetic")
    return HeightField(x, y, fn(gx, gy), **kw)


def plane(rect, tilt_deg, direction_deg=0.0, low=0.0, cell=0.5, **kw):
    """A plane rising at tilt_deg towards direction_deg (0 = +X, 90 = +Y); its lowest corner at low."""
    np = _np()
    t = math.tan(math.radians(tilt_deg))
    ux, uy = math.cos(math.radians(direction_deg)), math.sin(math.radians(direction_deg))
    x0, y0, x1, y1 = rect
    base = min(ux * cx + uy * cy for cx in (x0, x1) for cy in (y0, y1))
    kw.setdefault("source", "plane %g deg towards %g deg" % (tilt_deg, direction_deg))
    return from_function(lambda x, y: low + t * (ux * x + uy * y - base) + 0.0 * np.asarray(x), rect, cell, **kw)


def cylinder(rect, radius, axis="y", centre=None, half_width=None, low=0.0, cell=0.5, **kw):
    """The top of a cylinder lying on its side, its axis along X or Y through centre (default the
    rect's middle). Measured out to half_width either side of the crest (default 0.9 radius, or
    the rect); the lowest measured point is at low."""
    np = _np()
    x0, y0, x1, y1 = rect
    mid = (0.5 * (x0 + x1), 0.5 * (y0 + y1)) if centre is None else centre
    across = 0 if axis.lower() == "y" else 1
    c = mid[across]
    reach = max(abs(rect[across] - c), abs(rect[across + 2] - c))
    half = min(0.9 * radius if half_width is None else float(half_width), reach)
    if half >= radius:
        raise SurfaceError("the cylinder's measured half width must be less than its radius")
    sag = radius - math.sqrt(radius * radius - half * half)

    def fn(x, y):
        d = np.abs((x if across == 0 else y) - c)
        return np.where(d <= half + 1e-9, low + sag - (radius - np.sqrt(np.maximum(radius * radius - d * d, 0.0))), np.nan)
    kw.setdefault("source", "cylinder radius %g, axis along %s" % (radius, axis.upper()))
    return from_function(fn, rect, cell, **kw)


def dome(rect, height, base_radius, centre=None, low=0.0, cell=0.5, **kw):
    """A spherical cap this high over a base of this radius (10 mm over 40: a sphere of radius
    85), its rim at low. Not measured beyond the rim."""
    np = _np()
    x0, y0, x1, y1 = rect
    cx, cy = (0.5 * (x0 + x1), 0.5 * (y0 + y1)) if centre is None else centre
    radius = (base_radius * base_radius + height * height) / (2.0 * height)

    def fn(x, y):
        r2 = (x - cx) ** 2 + (y - cy) ** 2
        return np.where(r2 <= base_radius ** 2 + 1e-9,
                        low + height - (radius - np.sqrt(np.maximum(radius * radius - r2, 0.0))), np.nan)
    kw.setdefault("source", "dome %g mm high, sphere radius %g" % (height, radius))
    return from_function(fn, rect, cell, **kw)


def step_up(rect, rise, at=None, axis="x", low=0.0, cell=0.5, **kw):
    """Flat at low, then rise mm higher from `at` on along X or Y (default the rect's middle)."""
    np = _np()
    x0, y0, x1, y1 = rect
    k = 0 if axis.lower() == "x" else 1
    edge = 0.5 * (rect[k] + rect[k + 2]) if at is None else float(at)
    kw.setdefault("source", "step of %g mm" % rise)
    return from_function(lambda x, y: low + np.where((x if k == 0 else y) >= edge, float(rise), 0.0), rect, cell, **kw)


def noisy(field, sd, seed=0):
    """The field with Gaussian noise of this standard deviation on every measured cell."""
    np = _np()
    noise = np.random.RandomState(seed).normal(0.0, sd, field.h.shape)
    return HeightField(field.x, field.y, field.h + noise, field.valid, field.upper if field.has_upper else None,
                       field.sigma, ceiling=field.ceiling, source=field.source + ", noise %g mm" % sd)


def synthetic(spec, rect, cell=0.5, **kw):
    """A synthetic field from text: "plane:10deg" (",dir=90" for a rise towards +Y),
    "cylinder:r40,axis=y" (",w=20": measured half width), "dome:h10,r85" (r: the sphere's
    radius), "step:5" (",axis=y"), "flat"; any of them with ",noise=0.05"."""
    name, _, rest = spec.partition(":")
    args, named = [], {}
    for part in [p.strip() for p in rest.split(",") if p.strip()]:
        if "=" in part:
            k, v = part.split("=", 1)
            named[k.strip().lower()] = v.strip()
        else:
            args.append(part)

    def number(text):
        try:
            return float(text.lower().replace("deg", "").replace("mm", ""))
        except ValueError:
            raise SurfaceError("%r in %r is not a number" % (text, spec))

    def lettered(letter, default=None):
        for a in args:
            if a.lower().startswith(letter) and a[1:2] in "0123456789.-":
                return number(a[1:])
        if letter in named:
            return number(named[letter])
        if default is None:
            raise SurfaceError("%r needs %s<number>" % (spec, letter))
        return default
    name = name.strip().lower()
    if name == "flat":
        field = plane(rect, 0.0, cell=cell, **kw)
    elif name == "plane":
        if not args:
            raise SurfaceError("a plane needs its tilt: plane:10deg")
        field = plane(rect, number(args[0]), number(named.get("dir", "0")), cell=cell, **kw)
    elif name == "cylinder":
        field = cylinder(rect, lettered("r"), axis=named.get("axis", "y"),
                         half_width=number(named["w"]) if "w" in named else None, cell=cell, **kw)
    elif name == "dome":
        h, r = lettered("h"), lettered("r")
        if r < h:
            raise SurfaceError("a dome's sphere radius must be at least its height")
        field = dome(rect, h, math.sqrt(2.0 * r * h - h * h), cell=cell, **kw)
    elif name == "step":
        if not args:
            raise SurfaceError("a step needs its rise: step:5")
        field = step_up(rect, number(args[0]), axis=named.get("axis", "x"), cell=cell, **kw)
    else:
        raise SurfaceError("unknown synthetic surface %r: plane, cylinder, dome, step or flat" % name)
    if "noise" in named:
        field = noisy(field, number(named["noise"]), seed=int(number(named.get("seed", "0"))))
    return field


__all__ = ["from_stereo", "from_fusion", "load", "synthetic", "plane", "cylinder", "dome", "step_up", "noisy",
           "from_function"]
