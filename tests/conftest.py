"""Mount the plugin package without running its __init__.

`octoprint_laserheightprobe/__init__.py` imports flask and octoprint, which are not here.
Every other module in the package is plain Python, so the tests mount the directory under a
second name whose __init__ is empty. Relative imports inside the package still work.

The same name also finds the modules in tools/offline: stereo, fusion, locate, sheet_calib,
surface_sim, surface_sources and resume. They are written as modules of the package (they import
its modules relatively) and tested like them, but the plugin itself never imports them, so they
are kept out of the installed package: only octoprint_laserheightprobe is packaged (see
pyproject.toml). The package's own directory comes first, so a name in both would be the plugin's.
"""
import os
import pathlib
import sys
import types

# numpy's OpenBLAS on one thread, set before numpy is first imported (a value already in the environment
# wins). The fits solve small systems, where the threads only wait on each other: the solver tests used a
# quarter of the CPU without them, and did not crawl when something else was running on the machine.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

ROOT = pathlib.Path(__file__).resolve().parents[1]
PACKAGE_DIR = ROOT / "octoprint_laserheightprobe"
OFFLINE_DIR = ROOT / "tools" / "offline"

if "lhp_pkg" not in sys.modules:
    package = types.ModuleType("lhp_pkg")
    package.__path__ = [str(PACKAGE_DIR), str(OFFLINE_DIR)]
    sys.modules["lhp_pkg"] = package

sys.path.insert(0, str(ROOT / "tests"))

# The bridge keeps what follows a long beam-off travel back until the travel is nearly over, by its
# clock (grbl_bridge.Bridge._held). Most rigs here stop the clock and let a pretend printer take
# every line at once, where that wait would never end: off for them. The tests that run the bridge
# against a printer that takes its time (test_bridge_fill.py) ask for it by name (hold_travel=True).
from lhp_pkg import grbl_bridge as _grbl_bridge  # noqa: E402

_grbl_bridge.Bridge.HOLD_TRAVEL = False
