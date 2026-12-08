# coding=utf-8
"""The bed mesh in the plugin, against the fake print head and the real bridge: reading, the
named meshes, putting one back, the guard at a print's start for each setting, the mesh for the
bed temperature, and the G-code that is never sent. OctoPrint and flask are stubs (test_plugin).
"""
import json
import logging
import threading
import time

import pytest

from fakes import FakePrintHead, MachinePrinter, recorded
from lhp_pkg import bedmesh, meshload
from lhp_pkg.gcode import GcodeBridge
import test_plugin

module = test_plugin.module              # the fixture that loads the plugin over stubs of OctoPrint and flask
FakeSettings, Messages = test_plugin.FakeSettings, test_plugin.Messages

FILE = {"source:file", "filepos:10", "fileline:1"}
MESH_COMMANDS = ("G1029", "M421", "M420", "M500")


class JobPrinter(object):
    """OctoPrint's printer as the guard uses it: commands (to the fake machine), the job hold with
    its `blocking` argument, cancel, the temperatures and the current job."""

    def __init__(self, machine):
        self.machine = machine
        self.inner = MachinePrinter(machine)
        self.holds = []                  # (value, blocking) in the order asked
        self.held = 0
        self.refuse_hold = False
        self.cancelled = 0
        self.printing = False
        self.temperatures = dict(bed=dict(actual=21.4, target=0.0), tool0=dict(actual=20.9, target=0.0))
        self.job = None

    def is_operational(self):
        return self.inner.operational

    def is_printing(self):
        return self.printing

    def is_paused(self):
        return False

    def commands(self, commands, tags=None, **kwargs):
        self.inner.commands(commands, tags=tags)

    def set_job_on_hold(self, value, blocking=True):
        self.holds.append((value, blocking))
        if value and self.refuse_hold and not blocking:
            return False
        self.held += 1 if value else -1
        return True

    def cancel_print(self):
        self.cancelled += 1
        self.printing = False

    def get_current_temperatures(self):
        return self.temperatures

    def get_current_job(self):
        return dict(file=self.job or {})


class Files(object):
    def __init__(self, folder):
        self.folder = folder

    def path_on_disk(self, origin, path):
        return str(self.folder / path)


def make(module, tmp_path, mesh="levelled", **settings):
    machine = FakePrintHead(mesh=mesh)
    p = module.LaserHeightProbePlugin()
    p._settings = FakeSettings(p.get_settings_defaults())
    p._settings.values.update(settings)
    p._printer = JobPrinter(machine)
    p._bridge = GcodeBridge(p._printer, logging.getLogger("tests"))
    p._printer.inner.bridge = p._bridge
    p._plugin_manager = Messages()
    p._logger = logging.getLogger("plugin")
    p._identifier = "laserheightprobe"
    p._file_manager = Files(tmp_path)
    p.get_plugin_data_folder = lambda: str(tmp_path)
    p._note_homed_head = lambda wait=40.0: None      # the sent hook's 40 s look at the laser after a G28
    return p, machine


def wait_for_guard(timeout=5.0):
    """The guard works on its own threads: wait until they have all finished."""
    end = time.time() + timeout
    while time.time() < end:
        if not any(t.name == "laserheightprobe-bedmesh" for t in threading.enumerate()):
            return
        time.sleep(0.005)
    raise AssertionError("the guard did not finish")


def start_print(p, lines=None, tmp_path=None):
    """What OctoPrint does at the start of a print, as far as the plugin sees it: the start script
    hook from inside the start, then the PrintStarted event."""
    if lines is not None:
        (tmp_path / "job.gcode").write_text("\n".join(lines) + "\n")
        p._printer.job = dict(path="job.gcode", origin="local", name="job.gcode")
    p._printer.printing = True
    assert p.bed_script_hook(None, "gcode", "beforePrintStarted") is None
    p.on_event("PrintStarted", dict(name="job.gcode", path="job.gcode", origin="local"))
    wait_for_guard()


def sent(machine, *codes):
    return [c for c in machine.sent if c.split()[0] in codes]


def notes(p, kind="bed_mesh"):
    return [m for m in p._plugin_manager.sent if m.get("type") == kind]


def levelled():
    return bedmesh.parse_m420(recorded("m420v_3dp_levelled_5x5.txt"))["grid"]


# -- the wiring ------------------------------------------------------------------------------------

def test_the_start_script_hook_is_registered_and_adds_nothing_to_any_script(module, tmp_path):
    module.__plugin_load__()
    assert "octoprint.comm.protocol.scripts" in module.__plugin_hooks__
    p, machine = make(module, tmp_path)
    for name in ("afterPrinterConnected", "beforePrintStarted", "afterPrintCancelled"):
        assert p.bed_script_hook(None, "gcode", name) is None
    wait_for_guard()


def test_the_new_settings_have_safe_defaults_and_are_checked(module, tmp_path):
    p, _ = make(module, tmp_path)
    d = p.get_settings_defaults()
    assert (d["mesh_guard"], d["mesh_auto"], d["mesh_temp_window"]) == ("hold", "off", 10.0)
    assert d["block_harmful_gcode"] is True and d["mesh_restore_save"] is False
    for bad in (dict(mesh_guard="maybe"), dict(mesh_auto="always"), dict(mesh_temp_window=-1),
                dict(mesh_temp_window=51), dict(mesh_temp_window="warm")):
        with pytest.raises(ValueError):
            p.on_settings_save(bad)
    p.on_settings_save(dict(mesh_guard="warn", mesh_auto="ask", mesh_temp_window=5))
    assert p._bed_modes() == ("warn", "ask")
    p._settings.values.update(mesh_guard="nonsense", mesh_auto=None)       # a damaged config.yaml
    assert p._bed_modes() == ("hold", "off")


def test_every_mesh_command_needs_a_permission_and_reading_or_writing_needs_the_machine_one(module):
    perms = module.LaserHeightProbePlugin.COMMAND_PERMISSIONS
    for command in ("mesh_read", "mesh_save", "mesh_delete", "mesh_restore", "mesh_allow"):
        assert perms[command] == "PROBE"
    assert perms["mesh_list"] == "VIEW" and perms["mesh_compare"] == "VIEW"


# -- reading ---------------------------------------------------------------------------------------

def test_reading_sends_only_report_commands_and_shows_the_mesh(module, tmp_path):
    p, machine = make(module, tmp_path)
    out = p._api_mesh_read({})
    assert set(c.split()[0] for c in machine.sent) == {"M1006", "M420", "M400", "M114", "M118"}
    assert sent(machine, "M420") == ["M420 V"]
    m = out["printing"]["machine"]
    assert m["kind"] == "real" and m["levelling"] is True and m["fade"] == 0.0 and m["head"] == "3DP"
    assert m["grid"] == levelled() and m["stats"]["tilt_x"] == pytest.approx(-0.288, abs=0.001)
    assert m["words"][0].startswith("The bed is 1.61 mm higher at the back left")
    assert out["printing"]["head_kind"] == "print"
    assert json.dumps(p._status()["printing"])


def test_the_light_status_carries_one_line_only(module, tmp_path):
    p, machine = make(module, tmp_path)
    light = p._status_light()["bed_mesh"]
    assert light == dict(summary="The printer's bed mesh has not been read.", kind=None, at=None, guard_at=None)
    before = len(machine.sent)
    p._api_mesh_read({})
    asked = len(machine.sent)
    light = p._status_light()["bed_mesh"]
    assert set(light) == {"summary", "kind", "at", "guard_at"} and light["kind"] == "real"
    assert "5 x 5 levelled mesh" in light["summary"] and "3DP fitted" in light["summary"]
    assert len(machine.sent) == asked > before                 # the status itself asks the printer nothing


def test_with_the_laser_fitted_the_erased_mesh_is_named_a_placeholder(module, tmp_path):
    p, machine = make(module, tmp_path)
    machine.fit_laser()
    m = p._api_mesh_read({})["printing"]["machine"]
    assert m["kind"] == "placeholder" and "erased the print mesh" in m["why"] and m["stats"] is None
    assert m["levelling"] is False and p._status()["printing"]["head_kind"] == "laser"


def test_reading_is_refused_while_a_job_runs_and_a_reconnect_forgets_the_reading(module, tmp_path):
    p, machine = make(module, tmp_path)
    p._api_mesh_read({})
    p._bed_event("Connected")
    assert p._bed_reading is None
    p._printer.printing = True
    with pytest.raises(ValueError, match="busy with a job"):
        p._api_mesh_read({})


# -- named meshes -----------------------------------------------------------------------------------

def test_save_keeps_the_mesh_with_temperatures_head_firmware_plate_and_notes(module, tmp_path):
    p, machine = make(module, tmp_path)
    p._printer.temperatures = dict(bed=dict(actual=59.6, target=60.0), tool0=dict(actual=24.0, target=0.0))
    out = p._api_mesh_save(dict(name=" PEI 60 ", plate="PEI", notes="soaked 10 min"))
    assert out["saved"] == "PEI 60" and sent(machine, "M1005") == ["M1005"]
    assert not sent(machine, "M421", "G1029", "M500")
    e = out["printing"]["stored"][0]
    assert e["name"] == "PEI 60" and e["grid"] == levelled() and e["n"] == [5, 5] and e["head"] == "3DP"
    assert (e["bed_actual"], e["bed_target"], e["bed_temp"]) == (59.6, 60.0, 60.0)
    assert (e["nozzle_actual"], e["nozzle_target"]) == (24.0, 0.0)
    assert e["plate"] == "PEI" and e["notes"] == "soaked 10 min" and e["firmware"] == "Marlin SM2-4.7.2"
    assert e["levelling"] is True and e["in_use"] and e["summary"]["kind"] == "real" and e["date"]
    assert out["printing"]["last_used"] == "PEI 60"
    assert p._api_mesh_list({})["stored"][0]["name"] == "PEI 60"
    assert json.load(open(str(tmp_path / "bed_meshes.json")))["meshes"][0]["name"] == "PEI 60"


def test_save_takes_the_bed_temperature_the_user_gives_and_checks_it(module, tmp_path):
    p, machine = make(module, tmp_path)
    assert p._api_mesh_save(dict(name="hot", bed_temp="70"))["printing"]["stored"][0]["bed_temp"] == 70.0
    for bad in (151, -30, "warm", float("nan"), float("inf")):
        before = len(machine.sent)
        with pytest.raises(ValueError, match="bed temperature"):
            p._api_mesh_save(dict(name="x", bed_temp=bad))
        assert len(machine.sent) == before                      # refused before anything is asked of the printer


def test_save_refuses_a_placeholder_unless_forced_and_a_name_already_used(module, tmp_path):
    p, machine = make(module, tmp_path, mesh="erased")
    with pytest.raises(ValueError, match="not a levelled bed"):
        p._api_mesh_save(dict(name="flat"))
    with pytest.raises(ValueError, match="not a levelled bed"):
        p._api_mesh_save(dict(name="flat", force="true"))        # only a real true forces
    assert p._api_mesh_list({})["stored"] == []
    p._api_mesh_save(dict(name="flat", force=True))
    with pytest.raises(ValueError, match="already a stored mesh"):
        p._api_mesh_save(dict(name="flat", force=True))
    p._api_mesh_save(dict(name="flat", force=True, overwrite=True))
    for bad in ({}, dict(name=""), dict(name=5), dict(name="x" * 61)):
        with pytest.raises(ValueError):
            p._api_mesh_save(bad)


def test_delete_and_compare(module, tmp_path):
    p, machine = make(module, tmp_path)
    p._api_mesh_save(dict(name="first"))
    p._bed_event("Connected")
    with pytest.raises(ValueError, match="has not been read"):
        p._api_mesh_compare(dict(a="first"))
    machine.mesh["z"][2][2] += 0.2
    p._api_mesh_save(dict(name="second"))
    d = p._api_mesh_compare(dict(a="second", b="first"))
    assert (d["a"], d["b"]) == ("second", "first") and d["difference"]["max"] == pytest.approx(0.2)
    assert "\"second\" is higher at column 3 from the left, row 3 from the front" in d["difference"]["words"][0]
    machine.mesh["z"][0][0] -= 0.1
    p._api_mesh_read({})
    asked = len(machine.sent)
    d = p._api_mesh_compare(dict(a="second"))
    assert d["b"] is None and d["difference"]["max"] == pytest.approx(0.1)
    assert "the printer's mesh" in d["difference"]["words"][1] and len(machine.sent) == asked
    with pytest.raises(ValueError, match="no stored mesh"):
        p._api_mesh_compare(dict(a="third"))
    p._api_mesh_delete(dict(name="first"))
    assert [m["name"] for m in p._api_mesh_list({})["stored"]] == ["second"]
    with pytest.raises(ValueError, match="no stored mesh"):
        p._api_mesh_delete(dict(name="first"))


# -- putting a stored mesh back -----------------------------------------------------------------------

def saved_then_erased(module, tmp_path, **settings):
    """A levelled mesh saved as "PEI cold"; then a laser session erased the printer's mesh, and
    the print head is back on."""
    p, machine = make(module, tmp_path, **settings)
    p._api_mesh_save(dict(name="PEI cold", plate="PEI"))
    machine.fit_laser()
    machine.fit_print_head()
    del machine.sent[:]
    return p, machine


def test_restore_writes_the_stored_mesh_reads_it_back_and_turns_levelling_on(module, tmp_path):
    p, machine = saved_then_erased(module, tmp_path)
    assert machine.mesh["z"] == [[50.0] * 5] * 5
    out = p._api_mesh_restore(dict(name="PEI cold", confirm=True))
    assert machine.mesh["z"] == levelled() and machine.levelling is True
    r = out["restored"]
    assert r["largest"] == 0.0 and r["saved"] is False and r["kept"] is None
    assert "read back: largest difference 0.000 mm, levelling ON" in r["message"]
    assert "Not saved to the printer's flash" in r["message"]
    mesh_lines = sent(machine, *MESH_COMMANDS)
    assert mesh_lines[:3] == ["M420 V", "M420 V", "G1029 P5"] and mesh_lines[3] == "M420 S0"
    assert mesh_lines[4:29] == ["M421 I%d J%d Z%.3f" % (i, j, levelled()[i][j]) for i in range(5) for j in range(5)]
    assert mesh_lines[29:] == ["M420 V", "M420 S1", "M420 V"]
    at = machine.sent.index("G1029 P5")
    assert machine.sent[at + 1] == "M420 S0"                       # nothing between the two
    assert not sent(machine, "M500", "G0", "G1", "G28", "M104", "M140") and machine.harmful == []
    assert out["printing"]["machine"]["kind"] == "real" and out["printing"]["last_used"] == "PEI cold"
    assert p._printer.holds == [(True, True), (False, True)]       # a print started meanwhile waits for the last node


def test_restore_is_not_saved_to_flash_unless_the_setting_says_so(module, tmp_path):
    p, machine = saved_then_erased(module, tmp_path)
    p._api_mesh_restore(dict(name="PEI cold", confirm=True))
    machine.power_cycle()
    assert machine.mesh["z"] == [[50.0] * 5] * 5                   # M421 is RAM only
    (tmp_path / "second").mkdir()
    p, machine = saved_then_erased(module, tmp_path / "second", mesh_restore_save=True)
    out = p._api_mesh_restore(dict(name="PEI cold", confirm=True))
    assert sent(machine, "M500") == ["M500"] and machine.sent.index("M500") > machine.sent.index("M420 S1")
    assert out["restored"]["saved"] and "Saved to the printer's flash (M500)" in out["restored"]["message"]
    machine.power_cycle()
    assert machine.mesh["z"] == levelled()


def test_restore_refuses_without_the_confirmation_the_print_head_or_an_idle_printer(module, tmp_path):
    p, machine = saved_then_erased(module, tmp_path)
    for unconfirmed in (dict(name="PEI cold"), dict(name="PEI cold", confirm="true"), dict(name="PEI cold", confirm=1)):
        with pytest.raises(ValueError, match="has to be confirmed"):
            p._api_mesh_restore(unconfirmed)
    assert machine.sent == []
    with pytest.raises(ValueError, match="no stored mesh"):
        p._api_mesh_restore(dict(name="other", confirm=True))
    p._printer.printing = True
    with pytest.raises(ValueError, match="busy with a job"):
        p._api_mesh_restore(dict(name="PEI cold", confirm=True))
    p._printer.printing = False
    machine.fit_laser()
    with pytest.raises(ValueError, match="10W LASER toolhead"):
        p._api_mesh_restore(dict(name="PEI cold", confirm=True))
    assert not sent(machine, "G1029", "M421", "M500") and machine.mesh["z"] == [[50.0] * 5] * 5
    assert p._printer.held == 0


def test_restore_refuses_a_stored_mesh_that_was_changed_on_disk(module, tmp_path):
    p, machine = saved_then_erased(module, tmp_path)
    path = str(tmp_path / "bed_meshes.json")
    for change, why in ((lambda g: g[1].__setitem__(1, 24.3), "file was changed"),
                        (lambda g: g[1].__setitem__(1, None), "not a number"),
                        (lambda g: g[1].__setitem__(1, 1e9), "not a levelled bed")):
        data = json.load(open(path))
        good = json.dumps(data)
        change(data["meshes"][0]["grid"])
        json.dump(data, open(path, "w"))
        with pytest.raises(ValueError, match=why):
            p._api_mesh_restore(dict(name="PEI cold", confirm=True))
        open(path, "w").write(good)
    assert machine.sent == [] and machine.mesh["z"] == [[50.0] * 5] * 5


def test_a_refused_node_puts_back_what_was_there_and_says_so(module, tmp_path):
    p, machine = saved_then_erased(module, tmp_path)
    machine.fail_m421_at = (2, 2)
    with pytest.raises(ValueError, match="refused a mesh value.*The mesh that was there before is back"):
        p._api_mesh_restore(dict(name="PEI cold", confirm=True))
    assert machine.mesh["z"] == [[50.0] * 5] * 5 and machine.levelling is False
    assert p._bed_reading is None and p._printer.held == 0
    assert p._status()["printing"]["last_used"] == "PEI cold"       # (it was the one saved; nothing new is "in use")


def test_a_read_back_that_differs_is_a_failure(module, tmp_path):
    p, machine = saved_then_erased(module, tmp_path)

    def spoil(m, command):                                         # the printer changes a node behind our back
        if command == "M420 S1":
            m.mesh["z"][3][3] += 0.5
    machine.hooks.append(spoil)
    with pytest.raises(ValueError, match="read back 0.500 mm different"):
        p._api_mesh_restore(dict(name="PEI cold", confirm=True))


def test_a_levelled_mesh_that_is_stored_nowhere_is_kept_before_it_is_overwritten(module, tmp_path):
    p, machine = make(module, tmp_path)
    p._api_mesh_save(dict(name="old"))
    fresh = [[z + 0.03 for z in column] for column in levelled()]
    machine.mesh["z"] = [list(c) for c in fresh]                   # levelled again at the touchscreen, not saved
    out = p._api_mesh_restore(dict(name="old", confirm=True))
    kept = out["restored"]["kept"]
    assert kept.startswith("replaced ") and "is kept as" in out["restored"]["message"]
    copy = p._bed_store().get(kept)
    assert copy["auto"] and bedmesh.same(bedmesh.entry_grid(copy), fresh, tolerance=1e-9)
    assert p._bed_store().last_used() == "old"


def test_the_print_mesh_writer_refuses_a_laser_before_writing_anything(module, tmp_path):
    p, machine = make(module, tmp_path)
    machine.fit_laser()
    with pytest.raises(meshload.MeshError, match="only written with the 3D print head"):
        meshload.write_print_mesh(p._bridge, levelled(), save=True)
    assert set(c.split()[0] for c in machine.sent) <= {"M1006", "M400", "M114", "M118"}


def test_the_laser_maps_restore_names_a_placeholder_as_one(module, tmp_path):
    p, machine = make(module, tmp_path)
    machine.fit_laser()
    p._mesh = dict(backup=dict(grid=[[50.0] * 5] * 5, levelling=False, fade=0.0, toolhead="10W LASER"), loaded_at=1.0)
    machine.mesh["z"][0][0] = 49.0                                 # the height map
    p._api_map_restore({})
    assert any("placeholder, not a levelled print mesh" in line and "50.000" in line for line in p._log)


# -- the guard at a print's start -----------------------------------------------------------------------

def test_a_print_on_a_levelled_mesh_goes_ahead_with_the_job_held_only_while_it_is_checked(module, tmp_path):
    p, machine = make(module, tmp_path)
    start_print(p)
    assert p._printer.cancelled == 0 and notes(p) == []
    assert p._printer.holds == [(True, False), (False, True)]      # taken in the hook without waiting, then released
    assert set(c.split()[0] for c in machine.sent) == {"M1006", "M420", "M400", "M114", "M118"}
    assert sent(machine, "M420") == ["M420 V"]                     # one question, nothing written
    assert p._status_light()["bed_mesh"]["guard_at"] is None


@pytest.mark.parametrize("mesh, word", [("erased", "erased the print mesh"), ("never", "not been levelled")])
def test_hold_cancels_a_print_on_a_placeholder_before_its_first_line(module, tmp_path, mesh, word):
    p, machine = make(module, tmp_path, mesh=mesh)
    p._printer.temperatures["bed"]["target"] = 60.0
    start_print(p)
    assert p._printer.cancelled == 1 and p._printer.held == 0
    assert p._printer.holds[0] == (True, False) and p._printer.holds[-1] == (False, True)
    note = notes(p)[0]
    assert note["level"] == "error" and note["title"] == "Print cancelled: the bed mesh cannot be right"
    for part in ("placeholder", word, "cancelled before its first move", "Level the bed at the touchscreen",
                 "Print anyway", "bed was set to heat (bed 60 C)", "switch them off yourself"):
        assert part in note["message"], part
    last = p._status()["printing"]["guard"]["last"]
    assert last["action"] == "held" and last["message"] == note["message"]
    assert p._status_light()["bed_mesh"]["guard_at"] == last["at"]
    assert not sent(machine, "G1029", "M421", "M500", "M104", "M140")       # the guard writes nothing


def test_warn_only_notifies_and_off_does_not_even_ask(module, tmp_path):
    p, machine = make(module, tmp_path, mesh="erased", mesh_guard="warn")
    start_print(p)
    assert p._printer.cancelled == 0 and p._printer.held == 0
    note = notes(p)[0]
    assert note["level"] == "notice" and "placeholder" in note["message"] and "The print goes on" in note["message"]
    p, machine = make(module, tmp_path, mesh="erased", mesh_guard="off")
    start_print(p)
    assert p._printer.cancelled == 0 and notes(p) == [] and machine.sent == [] and p._printer.holds == []


def test_a_fade_height_holds_the_print(module, tmp_path):
    p, machine = make(module, tmp_path)
    machine.fade = 10.0
    start_print(p)
    assert p._printer.cancelled == 1 and "fade height of 10 mm" in notes(p)[0]["message"]
    assert "M420 Z0" in notes(p)[0]["message"]


def test_with_a_laser_fitted_the_guard_does_nothing(module, tmp_path):
    p, machine = make(module, tmp_path)
    machine.fit_laser()
    start_print(p)                                                 # head not known yet: one M1006 tells
    assert p._printer.cancelled == 0 and notes(p) == [] and p._printer.held == 0
    assert p._bed_job["over"]
    p._detected = dict(at=time.time(), toolhead="10W LASER", laser=True)
    del machine.sent[:]
    del p._printer.holds[:]
    start_print(p)                                                 # head known: no hold, nothing asked
    assert machine.sent == [] and p._printer.holds == []


def test_print_anyway_lets_the_next_print_through_once_and_is_logged(module, tmp_path):
    p, machine = make(module, tmp_path, mesh="erased")
    start_print(p)
    assert p._printer.cancelled == 1
    p.on_event("PrintCancelled", {})
    out = p._api_mesh_allow({})
    assert 590 <= out["printing"]["guard"]["allowed_s"] <= 600
    assert any("\"Print anyway\" chosen" in line for line in p._log)
    start_print(p)
    assert p._printer.cancelled == 1                               # not cancelled again
    assert notes(p)[-1]["title"] == "Printing anyway" and "as you chose" in notes(p)[-1]["message"]
    assert p._status()["printing"]["guard"]["allowed_s"] == 0
    p.on_event("PrintDone", {})
    start_print(p)
    assert p._printer.cancelled == 2                               # the choice was for one print
    p._api_mesh_allow({})
    p._api_mesh_allow(dict(allow=False))
    assert p._status()["printing"]["guard"]["allowed_s"] == 0


def test_a_mesh_that_cannot_be_read_holds_the_print_and_warn_lets_it_go(module, tmp_path, monkeypatch):
    p, machine = make(module, tmp_path)

    def deaf(self, timeout=0, extra=()):
        raise RuntimeError("the printer did not reach marker 1 in 30 s")
    monkeypatch.setattr(type(p), "_bed_read", deaf)
    start_print(p)
    assert p._printer.cancelled == 1 and p._printer.held == 0
    assert notes(p)[0]["title"] == "Print cancelled: the bed mesh could not be checked"
    assert "did not reach marker" in notes(p)[0]["message"] and "Print anyway" in notes(p)[0]["message"]
    p._settings.values["mesh_guard"] = "warn"
    p.on_event("PrintCancelled", {})
    start_print(p)
    assert p._printer.cancelled == 1 and "The print goes on" in notes(p)[-1]["message"]


def test_the_event_alone_still_guards_when_the_hook_could_not_take_the_hold(module, tmp_path):
    p, machine = make(module, tmp_path, mesh="erased")
    p._printer.refuse_hold = True                                  # the hold was busy inside OctoPrint's start
    start_print(p)
    assert p._printer.holds[0] == (True, False) and (True, True) in p._printer.holds
    assert p._printer.cancelled == 1 and p._printer.held == 0
    p, machine = make(module, tmp_path, mesh="erased")
    p._printer.printing = True
    p.on_event("PrintStarted", {})                                 # no hook at all (an older OctoPrint path)
    wait_for_guard()
    assert p._printer.holds[0] == (True, True) and p._printer.cancelled == 1 and p._printer.held == 0


def test_the_hook_and_the_event_of_one_print_make_one_check(module, tmp_path):
    p, machine = make(module, tmp_path)
    start_print(p)
    assert sent(machine, "M420") == ["M420 V"] and p._printer.holds.count((True, False)) == 1


def test_the_hooks_never_wait_for_the_printer(module, tmp_path):
    """A printer that answers nothing: the script hook, the queuing hook and the sent hook all
    return at once; only the guard's own thread waits."""
    p, machine = make(module, tmp_path)
    gate = threading.Event()
    machine.hooks.append(lambda m, command: gate.wait(5.0))
    began = time.time()
    p._printer.printing = True
    assert p.bed_script_hook(None, "gcode", "beforePrintStarted") is None
    assert p.gcode_queuing(None, "queuing", "G28", None, "G28", tags=FILE) is None
    p.gcode_sent(None, "sent", "G28", None, "G28", tags=FILE)
    assert p.gcode_queuing(None, "queuing", "G1 X10 Y10", None, "G1", tags=FILE) is None
    assert time.time() - began < 1.0
    gate.set()
    wait_for_guard(10.0)


def test_levelling_off_is_judged_after_the_jobs_own_home_not_before(module, tmp_path):
    p, machine = make(module, tmp_path)
    machine.levelling = False                                      # as after a power cycle, before any home
    start_print(p)
    assert p._printer.cancelled == 0 and notes(p) == []            # off before the home says nothing
    assert p.gcode_queuing(None, "queuing", "M190 S60", None, "M190", tags=FILE) is None
    assert p.gcode_queuing(None, "queuing", "G28", None, "G28", tags=FILE) is None
    machine.execute("G28")                                         # the firmware turns levelling on
    del p._printer.holds[:]
    p.gcode_sent(None, "sent", "G28", None, "G28", tags=FILE)
    wait_for_guard()
    assert p._printer.holds == [(True, False), (False, True)] and p._printer.cancelled == 0 and notes(p) == []
    assert p.gcode_queuing(None, "queuing", "G1 X10 Y10 Z0.2", None, "G1", tags=FILE) is None


def test_levelling_still_off_after_the_home_cancels_the_print(module, tmp_path):
    p, machine = make(module, tmp_path)
    start_print(p)
    machine.levelling = False                                      # the job's start G-code switched it off
    p.gcode_sent(None, "sent", "G28 ; home", None, "G28", tags=FILE)
    wait_for_guard()
    assert p._printer.cancelled == 1 and p._printer.held == 0
    assert "bed levelling is OFF after homing" in notes(p)[0]["message"].replace("Bed", "bed")
    assert "straight after its home, before any other move" in notes(p)[0]["message"]
    p.gcode_sent(None, "sent", "G28", None, "G28", tags=FILE)      # a second home is not checked again
    wait_for_guard()
    assert p._printer.cancelled == 1


def test_a_job_that_moves_without_homing_while_levelling_is_off_is_stopped_at_that_move(module, tmp_path):
    p, machine = make(module, tmp_path)
    machine.levelling = False
    start_print(p)
    assert p.gcode_queuing(None, "queuing", "G1 Z5 F600", None, "G1", tags=FILE) is None      # a lift is not a print move
    assert p.gcode_queuing(None, "queuing", "G1 X10 Y10", None, "G1", tags={"source:api"}) is None   # the terminal
    assert p.gcode_queuing(None, "queuing", "G1 X10 Y10 F3000", None, "G1", tags=FILE) == (None,)
    wait_for_guard()
    assert p._printer.cancelled == 1
    assert notes(p)[0]["title"] == "Print cancelled: bed levelling is off" and "G1 X10 Y10 F3000" in notes(p)[0]["message"]
    assert p.gcode_queuing(None, "queuing", "G1 X20 Y10", None, "G1", tags=FILE) is None      # the job is over

    p, machine = make(module, tmp_path, mesh_guard="warn")
    machine.levelling = False
    start_print(p)
    for _ in range(3):
        assert p.gcode_queuing(None, "queuing", "G1 X10 Y10", None, "G1", tags=FILE) is None
    assert p._printer.cancelled == 0 and len(notes(p)) == 1 and "The print goes on" in notes(p)[0]["message"]


# -- the mesh for the bed temperature --------------------------------------------------------------------

def two_meshes(module, tmp_path, **settings):
    """"PEI cold" (bed 21 C) and "PEI 60" (0.05 mm higher everywhere), plate PEI; the printer holds
    the cold one, which was the last one put back."""
    p, machine = make(module, tmp_path, **settings)
    hot = [[round(z + 0.05, 3) for z in column] for column in levelled()]
    machine.mesh["z"] = [list(c) for c in hot]
    p._printer.temperatures = dict(bed=dict(actual=60.1, target=60.0), tool0=dict(actual=25.0, target=0.0))
    p._api_mesh_save(dict(name="PEI 60", plate="PEI"))
    machine.mesh["z"] = [list(c) for c in levelled()]
    p._printer.temperatures = dict(bed=dict(actual=21.0, target=0.0), tool0=dict(actual=21.0, target=0.0))
    p._api_mesh_save(dict(name="PEI cold", plate="pei"))
    del machine.sent[:]
    del p._plugin_manager.sent[:]
    return p, machine, hot


JOB_60 = ["; a slicer", "M140 S60", "M104 S150", "M190 S60", "G28", "G1 Z0.2 F600", "G1 X10 Y10 E1"]


def test_mesh_by_temperature_is_off_by_default(module, tmp_path):
    p, machine, hot = two_meshes(module, tmp_path)
    start_print(p, JOB_60, tmp_path)
    assert machine.mesh["z"] == levelled() and p._printer.cancelled == 0 and notes(p) == []


def test_load_puts_the_stored_mesh_for_the_jobs_bed_temperature_back_and_the_print_goes_on(module, tmp_path):
    p, machine, hot = two_meshes(module, tmp_path, mesh_auto="load")
    start_print(p, JOB_60, tmp_path)
    assert machine.mesh["z"] == hot and machine.levelling is True and p._printer.cancelled == 0
    assert p._printer.held == 0 and p._printer.holds[0] == (True, False)
    note = notes(p)[0]
    assert note["level"] == "info" and note["title"] == "Bed mesh put back for this print"
    assert "\"PEI 60\"" in note["message"] and "largest difference 0.000 mm" in note["message"]
    assert p._bed_store().last_used() == "PEI 60" and machine.harmful == []
    assert not sent(machine, "M500", "G0", "G1", "G28", "M140", "M104")
    assert bedmesh.same(p._status()["printing"]["machine"]["grid"], hot)


def test_load_does_nothing_when_the_printer_already_has_that_mesh_or_none_is_near(module, tmp_path):
    p, machine, hot = two_meshes(module, tmp_path, mesh_auto="load")
    start_print(p, ["M140 S25", "G28"], tmp_path)
    assert not sent(machine, "M421", "G1029") and p._printer.cancelled == 0
    assert any("\"PEI cold\"" in line and "the printer already has it" in line for line in p._log)
    p.on_event("PrintDone", {})
    start_print(p, ["M140 S40", "G28"], tmp_path)                  # 19 and 20 C away from the two
    assert not sent(machine, "M421", "G1029") and p._printer.cancelled == 0
    assert any("is within 10 C of the print's bed temperature (40 C)" in line for line in p._log)


def test_without_a_bed_temperature_in_the_job_octoprints_target_then_the_beds_own_is_used(module, tmp_path):
    p, machine, hot = two_meshes(module, tmp_path, mesh_auto="load")
    p._printer.temperatures["bed"] = dict(actual=58.0, target=60.0)          # preheated by hand
    start_print(p, ["G28", "G1 X1 Y1"], tmp_path)
    assert machine.mesh["z"] == hot
    p.on_event("PrintDone", {})
    p._printer.temperatures["bed"] = dict(actual=22.0, target=0.0)           # an unheated print
    p._printer.job = None                                                    # and no file to look in
    start_print(p)
    assert machine.mesh["z"] == levelled() and p._bed_store().last_used() == "PEI cold"


def test_ask_cancels_the_print_and_says_which_mesh_and_how_far_off(module, tmp_path):
    p, machine, hot = two_meshes(module, tmp_path, mesh_auto="ask")
    p._printer.temperatures["bed"]["target"] = 60.0
    start_print(p, JOB_60, tmp_path)
    assert p._printer.cancelled == 1 and machine.mesh["z"] == levelled() and not sent(machine, "M421", "G1029")
    note = notes(p)[0]
    assert note["title"] == "Print cancelled: another bed mesh is stored for this bed temperature"
    for part in ("\"PEI 60\" (bed 60 C) is the stored mesh nearest to 60 C for the plate \"pei\"",
                 "differs from it by up to 0.050 mm", "cancelled before its first move",
                 "Put \"PEI 60\" back", "Print anyway", "bed was set to heat (bed 60 C)"):
        assert part in note["message"], part
    assert p._status()["printing"]["guard"]["last"]["ask"] == "PEI 60"
    p.on_event("PrintCancelled", {})
    p._api_mesh_allow({})                                          # "print on the printer's mesh"
    start_print(p, JOB_60, tmp_path)
    assert p._printer.cancelled == 1 and machine.mesh["z"] == levelled()
    p.on_event("PrintDone", {})
    p._printer.printing = False
    p._api_mesh_restore(dict(name="PEI 60", confirm=True))         # or: the stored one back, then print
    start_print(p, JOB_60, tmp_path)
    assert p._printer.cancelled == 1 and machine.mesh["z"] == hot


def test_load_cancels_the_print_when_the_mesh_does_not_read_back(module, tmp_path):
    p, machine, hot = two_meshes(module, tmp_path, mesh_auto="load")
    machine.fail_m421_at = (1, 1)
    start_print(p, JOB_60, tmp_path)
    assert p._printer.cancelled == 1 and p._printer.held == 0
    note = notes(p)[0]
    assert note["title"] == "Print cancelled: the stored bed mesh could not be put back"
    assert "refused a mesh value" in note["message"] and "The mesh that was there before is back" in note["message"]
    assert machine.mesh["z"] == levelled()


def test_load_onto_an_erased_mesh_makes_the_print_possible(module, tmp_path):
    p, machine, hot = two_meshes(module, tmp_path, mesh_auto="load")
    machine.fit_laser()
    machine.fit_print_head()
    start_print(p, ["M140 S22", "G28"], tmp_path)
    assert machine.mesh["z"] == levelled() and p._printer.cancelled == 0
    assert [n["title"] for n in notes(p)] == ["Bed mesh put back for this print"]


# -- G-code that is never sent -------------------------------------------------------------------------

@pytest.mark.parametrize("tags", [FILE, {"source:api", "api:printer.command"}, set()])
def test_harmful_lines_from_a_job_or_the_terminal_are_dropped_with_the_reason(module, tmp_path, tags):
    p, machine = make(module, tmp_path)
    p._detected = dict(at=time.time(), toolhead="3DP", laser=False)
    for line, why in (("G29", "throws the levelled mesh away"), ("G27", "outside the machine's travel"),
                      ("G1029 W I0 J0", "absolute Z 13"), ("M420 C", "subtract the middle"),
                      ("M420 Z10", "fade height")):
        del p._plugin_manager.sent[:]
        assert p.gcode_queuing(None, "queuing", line, None, line.split()[0], tags=tags) == (None,)
        note = notes(p, "refused")[0]
        assert note["title"] == "G-code stopped: harmful on this firmware"
        assert why in note["message"] and line in note["message"] and "Not sent" in note["message"]
    assert p.gcode_queuing(None, "queuing", "M420 S1 Z10", None, "M420", tags=tags) == ("M420 S1",)
    assert "Sent as \"M420 S1\" instead" in notes(p, "refused")[-1]["message"]


def test_what_levelling_needs_is_not_blocked(module, tmp_path):
    p, machine = make(module, tmp_path)
    p._detected = dict(at=time.time(), toolhead="3DP", laser=False)
    for line in ("M420 S1", "M420 S0", "M420 V", "M420 Z0", "G1029 P5", "G1029 A", "G1029 S", "G1029 D0.1",
                 "G28", "G1 X1 Y1", "M421 I0 J0 Z23.0"):                # M600, M25, M76: the filament guard's (filament.py)
        assert p.gcode_queuing(None, "queuing", line, None, line.split()[0], tags=FILE) is None, line
    assert notes(p, "refused") == []


def test_the_block_is_a_setting_and_only_for_a_print_head_or_an_unknown_one(module, tmp_path):
    p, machine = make(module, tmp_path)
    assert p.gcode_queuing(None, "queuing", "G29", None, "G29", tags=FILE) == (None,)       # head not known yet
    p._detected = dict(at=time.time(), toolhead="10W LASER", laser=True)
    assert p.gcode_queuing(None, "queuing", "G29", None, "G29", tags=FILE) is None
    p._detected = dict(at=time.time(), toolhead="3DP", laser=False)
    assert p.gcode_queuing(None, "queuing", "G29", None, "G29", tags=FILE) == (None,)
    p._settings.values["block_harmful_gcode"] = False
    assert p.gcode_queuing(None, "queuing", "G29", None, "G29", tags=FILE) is None


def test_the_plugins_own_lines_are_not_screened(module, tmp_path):
    p, machine = make(module, tmp_path)
    for tags in ({module.gcode.TAG}, {module.grbl_bridge.TAG, module.grbl_bridge.TAG + "-gen:3"}, {module.AIR_TAG}):
        assert p.gcode_queuing(None, "queuing", "M420 Z10", None, "M420", tags=tags) is None


def test_nothing_the_plugin_sends_for_the_mesh_is_on_the_never_send_list(module, tmp_path):
    p, machine, hot = two_meshes(module, tmp_path, mesh_auto="load", mesh_restore_save=True)
    p._api_mesh_read({})
    start_print(p, JOB_60, tmp_path)
    p.gcode_sent(None, "sent", "G28", None, "G28", tags=FILE)
    wait_for_guard()
    p.on_event("PrintDone", {})
    p._printer.printing = False
    p._api_mesh_restore(dict(name="PEI cold", confirm=True))
    assert machine.harmful == [] and len(machine.sent) > 60
    for command in machine.sent:
        assert bedmesh.screen(command) is None, command
        assert command.split()[0] in ("M1005", "M1006", "M211", "M420", "M421", "G1029", "M500", "M400", "M114", "M118"), command


def test_the_start_hook_returns_at_once_even_when_the_guard_is_busy(module, tmp_path):
    p, machine = make(module, tmp_path)
    p._bed_lock.acquire()                                          # the event's thread is taking its hold
    try:
        began = time.time()
        assert p.bed_script_hook(None, "gcode", "beforePrintStarted") is None
        assert time.time() - began < 0.5 and p._printer.holds == [] and p._bed_job is None
    finally:
        p._bed_lock.release()
    start_print(p)                                                 # and the print is still checked
    assert sent(machine, "M420") == ["M420 V"]


# -- a mesh from pasted text -------------------------------------------------------------------------

def test_a_pasted_m420_reply_is_stored_without_sending_anything(module, tmp_path):
    p, machine = make(module, tmp_path)
    text = "\n".join(recorded("m420v_3dp_levelled_5x5.txt"))
    before = list(machine.sent)
    out = p._api_mesh_import(dict(name="PEI cold", text=text, bed_temp=19, plate="PEI", notes="levelled cold"))
    assert out["saved"] == "PEI cold" and machine.sent == before
    e = out["printing"]["stored"][0]
    assert e["bed_temp"] == 19.0 and e["plate"] == "PEI" and e["n"] == [5, 5]


def test_pasted_text_needs_a_mesh_a_temperature_and_a_levelled_bed(module, tmp_path):
    p, machine = make(module, tmp_path)
    text = "\n".join(recorded("m420v_3dp_levelled_5x5.txt"))
    with pytest.raises(ValueError, match="no bed mesh found"):
        p._api_mesh_import(dict(name="x", text="ok\nok", bed_temp=20))
    with pytest.raises(ValueError):
        p._api_mesh_import(dict(name="x", text=text))
    with pytest.raises(ValueError, match="not a levelled bed"):
        p._api_mesh_import(dict(name="x", text="\n".join(recorded("m420v_laser_placeholder_5x5.txt")), bed_temp=20))
    p._api_mesh_import(dict(name="x", text=text, bed_temp=20))
    with pytest.raises(ValueError, match="already a stored mesh"):
        p._api_mesh_import(dict(name="x", text=text, bed_temp=20))
