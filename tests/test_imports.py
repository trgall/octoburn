"""numpy and OpenCV are only for the close-up camera, so the plugin must load without them.

The test machine's OctoPrint Python has both (numpy 2.5, OpenCV 5), but the plugin installs with
pip --no-deps and a machine without them must still probe and run the LightBurn bridge. So no
module in the package may import them at the top: only inside the functions that need them.
"""
import ast
import os

import pytest

PACKAGE = os.path.join(os.path.dirname(__file__), os.pardir, "octoprint_laserheightprobe")
HEAVY = ("numpy", "cv2", "PIL")


def _modules():
    for name in sorted(os.listdir(PACKAGE)):
        if name.endswith(".py"):
            yield name


def _top_level_imports(path):
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), path)
    found = []
    for node in tree.body:                       # module level only, not inside functions
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.append(node.module)
        elif isinstance(node, (ast.If, ast.Try)):    # a guarded import at the top still runs
            for inner in ast.walk(node):
                if isinstance(inner, ast.Import):
                    found += [alias.name for alias in inner.names]
                elif isinstance(inner, ast.ImportFrom) and inner.module and inner.level == 0:
                    found.append(inner.module)
    return found


@pytest.mark.parametrize("name", list(_modules()))
def test_no_module_imports_numpy_or_opencv_at_the_top(name):
    heavy = [m for m in _top_level_imports(os.path.join(PACKAGE, name))
             if m.split(".")[0] in HEAVY]
    assert heavy == [], "%s imports %s at module level: import it inside the function" % (name, heavy)


def test_the_guard_sees_a_top_level_import(tmp_path):
    bad = tmp_path / "bad.py"
    bad.write_text("import numpy as np\ntry:\n    import cv2\nexcept ImportError:\n    cv2 = None\n"
                   "def f():\n    import PIL\n")
    assert _top_level_imports(str(bad)) == ["numpy", "cv2"]


# -- the modules that are not installed ----------------------------------------------------------
# tools/offline holds modules written like the package's own (the tests and the tools import them
# under the same name, see conftest.py) but left out of the installed plugin. So nothing in the
# package may import one of them, not even inside a function: on a machine it would not be there.
OFFLINE = os.path.join(os.path.dirname(__file__), os.pardir, "tools", "offline")


def _offline_names():
    return sorted(name[:-3] for name in os.listdir(OFFLINE) if name.endswith(".py"))


def _package_imports(path):
    """The package's modules a file imports, at any depth: `from . import a`, `from .a import b`,
    and the same through the package's full name."""
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), path)
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            parts = (node.module or "").split(".")
            if node.level == 0 and parts[0] != "octoprint_laserheightprobe":
                continue
            inner = parts if node.level else parts[1:]
            found.update([inner[0]] if inner and inner[0] else [alias.name for alias in node.names])
        elif isinstance(node, ast.Import):
            found.update(alias.name.split(".")[1] for alias in node.names
                         if alias.name.startswith("octoprint_laserheightprobe."))
    return found


def test_the_offline_modules_are_the_ones_expected_and_none_has_a_twin_in_the_package():
    assert _offline_names() == ["fusion", "locate", "resume", "sheet_calib", "stereo", "surface_sim", "surface_sources"]
    assert [name for name in _offline_names() if os.path.exists(os.path.join(PACKAGE, name + ".py"))] == []


@pytest.mark.parametrize("name", list(_modules()))
def test_no_module_of_the_installed_package_imports_an_offline_module(name):
    used = _package_imports(os.path.join(PACKAGE, name)) & set(_offline_names())
    assert used == set(), "%s imports %s, which is in tools/offline and not installed with the plugin" % (name, sorted(used))


def test_the_offline_guard_sees_an_import_inside_a_function(tmp_path):
    bad = tmp_path / "bad.py"
    bad.write_text("from .surface import INF\nimport os\n"
                   "def f():\n    from . import stereo, heightmap\n    from .fusion import fuse\n"
                   "    import octoprint_laserheightprobe.locate\n    from octoprint_laserheightprobe import resume\n")
    assert _package_imports(str(bad)) == {"surface", "stereo", "heightmap", "fusion", "locate", "resume"}
