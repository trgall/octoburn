"""Settings across versions, and a save that is refused.

OctoPrint stores only the settings that differ from the defaults. When bridge_backlash_x's
default went from 0.52 mm to 0, every install that had never set it changed behaviour without
a word. OctoPrint's settings API also swallows whatever on_settings_save raises (read in its
source, server/api/settings.py: "except Exception: logger.exception(...)", then the save is
answered as usual), so a refused save closed the dialog without a word too.
"""
import pytest

from helpers import Rig
from test_plugin import FakeSettings, make_plugin, module  # noqa: F401  (module is a fixture)


class StoredSettings(FakeSettings):
    """OctoPrint's plugin settings as far as a migration sees them: `stored` is config.yaml,
    and get(..., incl_defaults=False) answers from it alone."""

    def __init__(self, defaults, stored):
        FakeSettings.__init__(self, defaults)
        self.stored = dict(stored)
        self.values.update(stored)

    def get(self, path, incl_defaults=True):
        return self.values.get(path[0]) if incl_defaults else self.stored.get(path[0])

    def set(self, path, value):
        self.values[path[0]] = self.stored[path[0]] = value

    def global_get(self, path, merged=True):                 # what the migration reads: config.yaml alone
        return dict(self.stored) if list(path[:1]) == ["plugins"] and not merged else FakeSettings.global_get(self, path)


def started(module, tmp_path, stored, version):
    """The plugin at its first start after an update, as OctoPrint drives it."""
    p = make_plugin(module, Rig(), tmp_path)
    p._identifier = "laserheightprobe"
    p._settings = StoredSettings(p.get_settings_defaults(), stored)
    seen = []
    p._logger = type("Log", (), dict(warning=lambda self, text, *a: seen.append(text % a),
                                     info=lambda self, text, *a: None))()
    if version is None or version < p.get_settings_version():      # OctoPrint's own condition
        p.on_settings_migrate(p.get_settings_version(), version)
    return p, seen


def test_the_settings_version_was_raised_with_the_changed_default(module):
    p = module.LaserHeightProbePlugin()
    assert p.get_settings_version() == 4                      # 2: the backlash default; 3: one Module gap setting;
    #                                                           4: the Module gap is 10 mm at most (the merge with upstream)
    assert p.get_settings_defaults()["bridge_backlash_x"] == 0.0 and p.BACKLASH_X_BEFORE == 0.52


def test_an_install_that_never_set_the_backlash_keeps_the_052_it_was_burning_with(module, tmp_path):
    p, warned = started(module, tmp_path, dict(esp_url="http://probe.test"), 1)
    assert p._settings.stored["bridge_backlash_x"] == 0.52
    assert p._config()["bridge_backlash_x"] == 0.52          # what a flat mode set now would use
    assert len(warned) == 1 and "had been using 0.52 mm and keeps it" in warned[0]
    assert "Measure your own machine's backlash" in warned[0]
    assert sum("X backlash compensation kept at 0.52 mm" in line for line in p._log) == 1
    # told once: the next start is at version 2 and nothing is said or changed
    again, warned = started(module, tmp_path, p._settings.stored, 2)
    assert warned == [] and again._settings.stored["bridge_backlash_x"] == 0.52


@pytest.mark.parametrize("value", [0, 0.0, 0.3, 0.52, 1.2])
def test_a_backlash_the_owner_set_is_left_as_it_is(module, tmp_path, value):
    p, warned = started(module, tmp_path, dict(bridge_backlash_x=value), 1)
    assert p._settings.stored == dict(bridge_backlash_x=value) and warned == []


def test_an_install_that_has_already_run_with_the_new_default_is_not_given_052(module, tmp_path):
    # auto_home exists only in versions whose default is already 0: this install has been burning with 0
    for auto_home in (True, False):
        p, warned = started(module, tmp_path, dict(auto_home=auto_home, module_gap=2.0), 1)
        assert "bridge_backlash_x" not in p._settings.stored and p._config()["bridge_backlash_x"] == 0.0
        assert warned == [] and any("stays at its default, 0 mm" in line for line in p._log)


def test_a_new_install_gets_the_defaults_as_they_are_now(module, tmp_path):
    p, warned = started(module, tmp_path, {}, None)
    assert p._settings.stored == {} and p._config()["bridge_backlash_x"] == 0.0 and warned == []


# -- a save that is refused -------------------------------------------------------------------

def test_a_refused_save_changes_nothing_and_tells_the_page_why(module, tmp_path):
    p = make_plugin(module, Rig(), tmp_path)
    before = dict(p._settings.values)
    with pytest.raises(ValueError, match="z_floor"):
        p.on_settings_save(dict(z_floor=-1, probe_feed=250))
    assert p._settings.values == before                      # not even the value that was fine
    said = [m for m in p._plugin_manager.sent if m.get("type") == "refused"]
    assert len(said) == 1 and said[0]["title"] == "OctoBurn settings not saved"
    assert said[0]["message"].startswith("The OctoBurn settings were NOT saved: z_floor is -1. It must be from 0 to 400")
    assert "Nothing in OctoBurn's settings was changed" in said[0]["message"]
    assert any("settings were NOT saved" in line for line in p._log)
    assert p._status()["settings_refused"]["message"] == said[0]["message"]
    p.on_settings_save(dict(z_floor=1.0))                    # put right: saved, and the note goes
    assert p._settings.values["z_floor"] == 1.0 and p._status()["settings_refused"] is None


def test_the_page_shows_a_refusal_as_a_pop_up_and_in_the_log():
    import os
    import re
    path = os.path.join(os.path.dirname(__file__), os.pardir, "octoprint_laserheightprobe", "static", "js",
                        "laserheightprobe.js")
    with open(path) as handle:
        source = handle.read()
    block = source[source.index('if (data.type === "refused")'):]
    block = block[:block.index("return;")]
    assert "notify(data.title, data.message" in block and "self.append(stamp(data.message))" in block
    assert re.search(r"refused", source)


def test_a_migration_that_cannot_read_the_settings_does_not_stop_the_start(module, tmp_path):
    p = make_plugin(module, Rig(), tmp_path)

    class Broken(FakeSettings):
        def get(self, path, **kwargs):
            raise TypeError("get() got an unexpected keyword argument 'incl_defaults'")
    p._settings = Broken(p.get_settings_defaults())
    logged = []
    p._logger = type("Log", (), dict(exception=lambda self, text, *a: logged.append(text % a)))()
    p.on_settings_migrate(3, 1)                               # does not raise: each step fails by itself and says so
    assert len(logged) == 2 and "check bridge_backlash_x" in logged[0] and "check the Module gap" in logged[1]
