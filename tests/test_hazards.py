"""Safety gaps a review of the plugin found, each with the test that fails without its fix."""
import time

import pytest

from helpers import Rig
from test_plugin import make_plugin, module  # noqa: F401  (module is a fixture)


def laser(module, tmp_path):
    """A plugin that has detected the 10W on the head."""
    rig = Rig()
    p = make_plugin(module, rig, tmp_path)
    p._api_detect({})
    assert p._detected["laser"]
    return p, rig


def queued(p, line):
    return p.gcode_queuing(None, "queuing", line, None, line.split()[0][:4])


# -- heating with a laser fitted -------------------------------------------------------------------

@pytest.mark.parametrize("line", ["M109 R200", "M190 R60", "M109 R 200", "M190 S0 R60", "M104S210", "M140 S 60",
                                  "M109 T0 R185.5 ; wait"])
def test_heating_is_refused_with_a_laser_fitted_however_the_target_is_written(module, tmp_path, line):
    p, _ = laser(module, tmp_path)
    assert queued(p, line) == (None,)
    assert "refused \"%s\"" % line in " ".join(p._log)


@pytest.mark.parametrize("line", ["M104 S0", "M140 S0", "M109 R0", "M190 R0", "M109 S0 R0", "M104", "M190 ; R60",
                                  "M140 S0 ; was S60"])
def test_a_heater_off_is_always_fine_with_a_laser_fitted(module, tmp_path, line):
    p, _ = laser(module, tmp_path)
    assert queued(p, line) is None


def test_a_wait_for_temperature_with_r_cancels_the_print_it_came_from(module, tmp_path):
    p, _ = laser(module, tmp_path)
    cancelled = []
    p._printer.cancel_print = lambda: cancelled.append(True)
    p._printer.is_printing = lambda: True
    assert queued(p, "M190 R60") == (None,)
    time.sleep(0.05)
    assert cancelled and "refused \"M190 R60\", and cancelled the print" in " ".join(p._log)


def test_a_3d_print_head_with_thermalrunaway_off_refuses_an_r_target_too(module, tmp_path):
    rig = Rig()
    rig.machine.toolhead = "3DP"
    p = make_plugin(module, rig, tmp_path)
    p._api_detect({})
    p._thermal_state = lambda: "disabled"
    assert queued(p, "M109 R200") == (None,)
    p._thermal_state = lambda: "enabled"
    assert queued(p, "M109 R200") is None
