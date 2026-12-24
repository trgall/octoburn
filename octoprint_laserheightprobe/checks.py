# coding=utf-8
"""The check every number from the API passes before it can become a coordinate, a feed, a
power, a height or a count.

JSON carries NaN and Infinity (Flask's parser takes both), and a comparison with NaN is always
false, so "refuse when below the limit" lets NaN through and the G-code reads "Znan". number()
refuses what is not a finite number and what is outside the range it is given, and its message
says the range, so the caller of the API knows what would have been accepted.

Plain Python, no OctoPrint: the plugin class and the pure modules both use it.
"""
from __future__ import absolute_import

import math

REQUIRED = object()                      # number(default=REQUIRED): a missing value is refused


def _span(lo, hi, unit):
    return "from %g to %g%s" % (lo, hi, " " + unit if unit else "")


def number(value, what, lo, hi, default=REQUIRED, whole=False, unit=""):
    """value as a float (an int with whole) within lo..hi, or ValueError saying the range.

    None and "" are "not given": default is returned, or it is refused when there is none.
    True and False are not numbers here, and neither are NaN and the infinities."""
    if value is None or value == "":
        if default is REQUIRED:
            raise ValueError("%s is missing: give a number %s" % (what, _span(lo, hi, unit)))
        return default
    if isinstance(value, bool):
        raise ValueError("%s is %r, which is not a number: it must be %s" % (what, value, _span(lo, hi, unit)))
    try:
        found = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("%s is %r, which is not a number: it must be %s" % (what, value, _span(lo, hi, unit)))
    if not math.isfinite(found):
        raise ValueError("%s is %s, which is not a number the machine can use: it must be %s"
                         % (what, found, _span(lo, hi, unit)))
    if whole and found != int(found):
        raise ValueError("%s is %g: it must be a whole number %s" % (what, found, _span(lo, hi, unit)))
    if not lo <= found <= hi:
        raise ValueError("%s is %g: it must be %s" % (what, found, _span(lo, hi, unit)))
    return int(found) if whole else found


def numbers(values, what, lo, hi, count=None, least=1, most=None, unit=""):
    """A list of numbers, each checked like number(): exactly count of them, or least..most."""
    if isinstance(values, (str, bytes, dict)) or not hasattr(values, "__iter__"):
        raise ValueError("%s must be a list of numbers, each %s" % (what, _span(lo, hi, unit)))
    values = list(values)
    if count is not None and len(values) != count:
        raise ValueError("%s must be %d numbers, each %s" % (what, count, _span(lo, hi, unit)))
    if len(values) < least or (most is not None and len(values) > most):
        raise ValueError("%s must be %s numbers, each %s" % (
            what, "%d to %d" % (least, most) if most is not None else "at least %d" % least, _span(lo, hi, unit)))
    return [number(v, "%s (number %d)" % (what, i + 1), lo, hi, unit=unit) for i, v in enumerate(values)]


def finite(value, what):
    """value as a float, refused when it is not a finite number (no range: the caller has its own)."""
    try:
        found = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("%s is %r, which is not a number" % (what, value))
    if isinstance(value, bool) or not math.isfinite(found):
        raise ValueError("%s is %s, which is not a number the machine can use" % (what, value))
    return found


def boolean(value, what):
    """value when it is True or False, else ValueError: 1, "yes", "true" and None are not answers here, so
    a caller that sends the wrong thing is told so rather than read as yes or no."""
    if not isinstance(value, bool):
        raise ValueError("%s must be true or false, not %r" % (what, value))
    return value


def choice(value, what, allowed):
    """value when it is one of allowed (strings), else ValueError naming them."""
    if not isinstance(value, str) or value not in allowed:
        raise ValueError("%s is %r: it must be one of %s" % (what, value, ", ".join(sorted(allowed))))
    return value
