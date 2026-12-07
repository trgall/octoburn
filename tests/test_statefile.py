"""State files are written whole or not at all, and a write that fails is said.

They used to be opened for writing in place (a power cut left a truncated height map or print
mesh copy, which then read as "nothing stored"), with every error swallowed.
"""
import json
import os
import re

import pytest

from helpers import Rig
from test_plugin import make_plugin, module  # noqa: F401  (module is a fixture)
from lhp_pkg import burns, statefile

PACKAGE = os.path.join(os.path.dirname(__file__), os.pardir, "octoprint_laserheightprobe")


def test_a_file_is_replaced_whole(tmp_path):
    path = str(tmp_path / "deep" / "er" / "map.json")
    statefile.write_json(path, dict(nodes=[1, 2, 3]))        # the folders are made
    statefile.write_json(path, dict(nodes=[4]))
    assert json.load(open(path)) == dict(nodes=[4])
    assert os.listdir(os.path.dirname(path)) == ["map.json"]   # no temporary file left


@pytest.mark.parametrize("step", ["write", "fsync", "replace"])
def test_a_write_cut_short_leaves_the_old_file_as_it_was(tmp_path, monkeypatch, step):
    path = str(tmp_path / "mesh_backup.json")
    statefile.write_json(path, dict(backup="the print mesh"))

    def cut(*args, **kwargs):
        raise OSError(28, "No space left on device")
    if step == "write":
        real = open

        class Full(object):
            def __init__(self, handle):
                self.handle = handle

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.handle.close()

            def write(self, text):
                self.handle.write(text[:10])                # part of it reached the disk
                cut()
        monkeypatch.setattr(statefile, "open", lambda p, mode: Full(real(p, mode)), raising=False)
    else:
        monkeypatch.setattr(statefile.os, step, cut)
    with pytest.raises(OSError):
        statefile.write_json(path, dict(backup="a height map", nodes=list(range(500))))
    monkeypatch.undo()
    assert json.load(open(path)) == dict(backup="the print mesh")
    assert os.listdir(str(tmp_path)) == ["mesh_backup.json"]


def test_what_cannot_be_json_touches_nothing(tmp_path):
    path = str(tmp_path / "rotary.json")
    statefile.write_json(path, dict(complete=True))
    with pytest.raises(ValueError, match="cannot be written as JSON"):
        statefile.write_json(path, dict(surface=object()))
    assert json.load(open(path)) == dict(complete=True) and os.listdir(str(tmp_path)) == ["rotary.json"]


def test_the_disk_is_waited_for_unless_told_not_to(tmp_path, monkeypatch):
    synced = []
    monkeypatch.setattr(statefile.os, "fsync", lambda fd: synced.append(fd))
    statefile.write_json(str(tmp_path / "a.json"), [1])
    assert len(synced) == 1
    statefile.write_json(str(tmp_path / "b.json"), [1], sync=False)
    assert len(synced) == 1 and json.load(open(str(tmp_path / "b.json"))) == [1]


def test_no_json_file_is_written_any_other_way():
    for name in ("__init__.py", "burns.py"):
        with open(os.path.join(PACKAGE, name)) as handle:
            source = handle.read()
        assert "json.dump(" not in source, name
        assert not re.search(r"open\([^)]*[\"']w[\"']\)", source), name
    with open(os.path.join(PACKAGE, "__init__.py")) as handle:
        source = handle.read()
    assert source.count("statefile.write_json(") == 1          # _save_json, which every other writer calls
    for writer in ("_write_json", "_keep_here", "_keep_rotary", "_keep"):
        body = source[source.index("    def %s(" % writer):]
        assert "self._save_json(" in body[:body.index("\n\n")], writer


def test_every_writer_of_the_plugin_leaves_a_whole_file(module, tmp_path):
    p = make_plugin(module, Rig(), tmp_path)
    p._here = dict(points=[dict(x=1.0, y=2.0, z=3.0)], datum=0)
    assert p._keep_here() is True and p._keep_rotary(dict(complete=True)) is True and p._keep(dict(points=[])) is True
    assert p._write_json(module.MAP_FILE, dict(nodes=[[0.0]])) is True
    assert p._save_json(os.path.join("closeup", "x", "y.json"), [1]) is True
    p._keep_json(module.ROTARY_PARTIAL_FILE, dict(part=1))
    names = sorted(n for n in os.listdir(str(tmp_path)) if n.endswith(".json"))
    assert names == ["height_map.json", "here_results.json", "last_results.json", "rotary.json", "rotary_partial.json"]
    assert not [n for _, _, files in os.walk(str(tmp_path)) for n in files if n.endswith(statefile.TEMP_SUFFIX)]
    assert p._read_json(module.HERE_FILE) == p._here


def test_a_save_that_fails_is_said_in_the_log_and_the_status_until_one_succeeds(module, tmp_path, monkeypatch):
    p = make_plugin(module, Rig(), tmp_path)
    p._here = dict(points=[dict(x=1.0, y=2.0, z=3.0, time=1.0)], datum=0)
    assert p._keep_here() is True

    def full(path, data, **kwargs):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(module.statefile, "write_json", full)
    p._here["points"].append(dict(x=5.0, y=6.0, z=7.0, time=2.0))
    assert p._keep_here() is False                           # not raised: the result in memory is still used
    assert p._keep_here() is False
    lines = [line for line in p._log if "Could not save here_results.json" in line]
    assert len(lines) == 1 and "No space left on device" in lines[0]      # said once, not on every try
    damaged = p._status()["damaged"]
    assert [d["what"] for d in damaged] == ["here_results.json"]
    assert "could not be saved" in damaged[0]["why"] and "older than what is in use" in damaged[0]["why"]
    assert len(p._read_json(module.HERE_FILE)["points"]) == 1  # the old file, whole
    with pytest.raises(ValueError, match="could not write here_results.json"):
        p._save_json(module.HERE_FILE, p._here, must=True)
    monkeypatch.undo()
    assert p._keep_here() is True and p._status()["damaged"] == []
    assert len(p._read_json(module.HERE_FILE)["points"]) == 2


def test_no_map_is_written_to_the_printer_unless_the_print_mesh_copy_is_on_disk(module, tmp_path, monkeypatch):
    rig = Rig(surface=lambda x, y: 10.0 + 0.01 * (x - 120))
    rig.machine.rotary = False
    p = make_plugin(module, rig, tmp_path)
    p._api_save_points(dict(text="120 100\n200 100\n280 100\n120 200\n200 200\n280 200"))
    p._api_start({})
    p._job.join(20)
    p._api_map_build({})
    real = module.statefile.write_json

    def no_backup(path, data, **kwargs):
        if path.endswith(module.MESH_FILE):
            raise OSError(30, "Read-only file system")
        return real(path, data, **kwargs)
    monkeypatch.setattr(module.statefile, "write_json", no_backup)
    del rig.machine.sent[:]
    before = [list(col) for col in rig.machine.mesh["z"]]
    with pytest.raises(ValueError, match="could not write mesh_backup.json"):
        p._api_map_load({})
    assert not any(c.startswith(("G1029", "M421")) for c in rig.machine.sent)
    assert rig.machine.mesh["z"] == before and p._mesh is None and p._printer.holds[-1] is False
    monkeypatch.undo()
    assert p._api_map_load({})["ok"] and p._mesh["backup"]["grid"]


def test_the_burn_history_is_written_whole_and_says_when_it_was_not(module, tmp_path, monkeypatch):
    h = burns.BurnHistory(str(tmp_path))
    e = h.add(dict(time=1.8e9, duration_s=1.0))
    assert h.save_error is None and json.load(open(h.path))[0]["id"] == e["id"]
    monkeypatch.setattr(burns.statefile, "write_json", lambda path, data, **kwargs: (_ for _ in ()).throw(OSError("full")))
    h.add(dict(time=1.8e9 + 60, duration_s=1.0))
    assert h.save_error == "full" and len(h.entries()) == 2 and len(json.load(open(h.path))) == 1
    p = make_plugin(module, Rig(), tmp_path)
    p._burn_history = h
    p._burns = lambda: h
    assert [d["what"] for d in p._status()["damaged"]] == ["burns.json"]
    monkeypatch.undo()
    h.add(dict(time=1.8e9 + 120, duration_s=1.0))
    assert h.save_error is None and p._status()["damaged"] == []
