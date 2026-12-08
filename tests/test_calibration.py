# coding=utf-8
"""calibration.py: the 10W geometry, the re-touch check and repeatability (the focus ladder file: test_focus_ladder.py)."""
import pytest

from lhp_pkg import calibration as cal


# -- the 10W geometry ---------------------------------------------------------------------

def test_cad_offset_is_5_75_and_hood_ends_10_above_the_surface():
    assert cal.CAD_OFFSET_10W == 5.75
    # with no pre-travel, at focus Z the hood is offset + 4.25 above the surface: must be 10
    assert cal.CAD_OFFSET_10W + cal.HOOD_ABOVE_TIP == pytest.approx(cal.FOCAL_10W)


# -- the re-touch ---------------------------------------------------------------------------

REF = dict(x=160.0, y=160.0, z=100.0, machine_z=100.0)


def test_retouch_ok():
    out = cal.retouch_check(REF, dict(x=160.1, y=159.9, z=100.02, machine_z=100.02))
    assert out["level"] == "ok" and out["delta"] == pytest.approx(0.02)


def test_retouch_warns_on_seating_shift():
    assert cal.retouch_check(REF, dict(x=160, y=160, z=100.12, machine_z=100.12))["level"] == "warn"


def test_retouch_lost_steps_says_rehome():
    # the 27.67 mm loss of 2026-11-17: the head was higher than reported, so a surface
    # read lower; G-code and machine Z both come from the same counter, so they agree
    out = cal.retouch_check(REF, dict(x=160, y=160, z=72.33, machine_z=72.33))
    assert out["level"] == "rehome" and "G28" in out["message"]


def test_retouch_origin_change():
    out = cal.retouch_check(REF, dict(x=160, y=160, z=100.0, machine_z=111.0))
    assert out["level"] == "origin"


def test_retouch_elsewhere_is_not_compared():
    out = cal.retouch_check(REF, dict(x=170, y=160, z=100.0))
    assert out["level"] == "moved"


def test_retouch_without_machine_z_or_xy_still_checks_z():
    assert cal.retouch_check(dict(z=100.0), dict(z=100.3))["level"] == "warn"


# -- repeatability ------------------------------------------------------------------------

def test_forced_samples_overrides():
    assert cal.forced_samples(5) == dict(samples=5, max_samples=5, tolerance=1.0)
    for bad in (2, 11, "x"):
        with pytest.raises(cal.CalibrationError):
            cal.forced_samples(bad)


def test_forced_samples_make_agreeing_keep_every_touch():
    from lhp_pkg.probe import agreeing
    over = cal.forced_samples(5)
    samples = [100.00, 100.04, 99.98, 100.10, 100.02]
    # after 4 touches the group of 5 is not there yet, so the probe keeps going
    assert len(agreeing(samples[:4], over["tolerance"], need=over["samples"])[0]) < over["samples"]
    group, ambiguous = agreeing(samples, over["tolerance"], need=over["samples"])
    assert len(group) == 5 and not ambiguous


def test_stats():
    s = cal.stats([1.0, 2.0, 3.0, 4.0])
    assert s["n"] == 4 and s["mean"] == 2.5 and s["range"] == 3.0
    assert s["sd"] == pytest.approx(1.291, abs=1e-3) and s["two_sd"] == pytest.approx(2.582, abs=1e-3)
    assert s["slope"] == pytest.approx(1.0)
    one = cal.stats([5.0])
    assert one["sd"] is None and one["slope"] is None
    with pytest.raises(cal.CalibrationError):
        cal.stats([])


def test_swap_repeatability_separates_seating_from_noise():
    # three seatings, touches within each agree to 0.01, but the seatings sit 0.1 apart
    pts = [dict(x=0, y=0, z=0, samples=[100.00, 100.01, 100.00]),
           dict(x=0, y=0, z=0, samples=[100.10, 100.11, 100.10]),
           dict(x=0, y=0, z=0, samples=[100.20, 100.20, 100.21])]
    out = cal.swap_repeatability(pts)
    assert out["seatings"] == 3 and out["touches"] == 9
    assert out["within_sd"] < 0.01
    assert out["between_sd"] == pytest.approx(0.1, abs=1e-3)
    assert out["between_range"] == pytest.approx(0.2, abs=1e-3)


def test_swap_repeatability_needs_two():
    with pytest.raises(cal.CalibrationError):
        cal.swap_repeatability([dict(z=1.0)])


def test_point_heights_falls_back_to_z():
    assert cal.point_heights(dict(z=3.0)) == [3.0]
    assert cal.point_heights(dict(z=3.0, samples=[2.9, 3.1])) == [2.9, 3.1]


def test_report_uses_points_near_the_reference_only():
    ref = dict(x=160.0, y=160.0, z=100.0, machine_z=100.0)
    pts = [dict(x=160.0, y=160.0, z=100.0, machine_z=100.0, samples=[100.0, 100.02]),
           dict(x=50.0, y=50.0, z=80.0, samples=[80.0]),
           dict(x=160.2, y=160.0, z=100.03, machine_z=100.03, samples=[100.02, 100.04])]
    out = cal.report(pts, ref)
    assert out["swaps"]["seatings"] == 2
    assert out["retouch"]["level"] == "ok"
    assert out["last"]["n"] == 2
    assert cal.report([], None) == dict(last=None, swaps=None, retouch=None)


def test_report_never_compares_the_reference_with_itself():
    ref = dict(x=160.0, y=160.0, z=100.0, machine_z=100.0, time=1000.0)
    same = dict(x=160.0, y=160.0, z=100.0, machine_z=100.0, time=999.0, samples=[100.0, 100.0])
    assert cal.report([same], ref)["retouch"] is None
    later = dict(x=160.0, y=160.0, z=100.6, machine_z=100.6, time=1200.0, samples=[100.6, 100.6])
    out = cal.report([same, later], ref)
    assert out["retouch"]["level"] == "rehome"
    assert out["swaps"]["seatings"] == 2


def test_the_10w_hood_meets_the_bed_ten_millimetres_below_focus():
    # focus Z = trigger Z + focus offset, and the hood is FOCAL_10W (10 mm) above the surface
    # at focus, so it meets the bare bed at trigger + offset - 10.
    assert cal.hood_touch_z(13.61, 8.6) == pytest.approx(12.21)
    assert cal.hood_touch_z(13.61, 8.6) + cal.FOCAL_10W == pytest.approx(13.61 + 8.6)
    assert cal.hood_touch_z(31.95, 5.75, 2.0) == pytest.approx(35.7)      # a nozzle 2 mm above focus
