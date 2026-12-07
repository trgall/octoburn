# coding=utf-8
"""The camera calibration in use and the one waiting, through the plugin: what the status says of
each, discarding a new one, and (below) putting it in use and going back.

The candidate is written as the solve and the tie leave it (camera_model_candidate.json and its
report), so nothing here takes photos or solves.
"""
import json
import os
import re

import pytest

from test_calib_summary import CROSS, board
from test_closeup_plugin import ready, true_model
from test_plugin import _fake_tornado, module  # noqa: F401  (module is a fixture)


def folder(tmp_path):
    return os.path.join(str(tmp_path), "closeup")


def candidate(tmp_path, tied=True, crosses="20261205-130000", **change):
    """A candidate fitted from Z80 to Z330, tied to the beam unless tied is False (crosses: the
    session its crosses were photographed in; the board's is 20261205-120000); change: its fields."""
    model = true_model()
    model.z_range, model.t = (80.0, 330.0), (-56.5, 6.1)
    model.residuals = dict(stage_a=dict(holdout_rms_mm=0.18, paper_h=0.1))
    if tied:
        model.residuals["stage_b"] = dict(rms_mm=0.125, max_mm=0.19, loo_max_mm=0.23, photos=16)
    data = dict(model.to_dict(), **change)
    os.makedirs(folder(tmp_path), exist_ok=True)
    with open(os.path.join(folder(tmp_path), "camera_model_candidate.json"), "w") as handle:
        json.dump(data, handle)
    with open(os.path.join(folder(tmp_path), "camera_model_candidate_report.json"), "w") as handle:
        json.dump(dict(board=board(session="20261205-120000"),
                       **(dict(cross=dict(CROSS, session=crosses)) if tied else {})), handle)
    return data


def test_the_status_says_what_is_in_use_and_what_a_waiting_calibration_is_good_for(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    shown = p._status()["closeup"]
    assert shown["calib"]["candidate"] is None
    assert shown["model"]["z_range"] == [40.0, 290.0]
    assert shown["model"]["since"] == pytest.approx(os.path.getmtime(os.path.join(folder(tmp_path), "camera_model.json")))
    candidate(tmp_path)
    waiting = p._status()["closeup"]["calib"]["candidate"]
    assert waiting["z_range"] == [80.0, 330.0] and waiting["t"] == [-56.5, 6.1]
    assert waiting["summary"]["tone"] == "good" and "head from Z80 to Z330" in waiting["summary"]["verdict"]
    assert [r["label"] for r in waiting["summary"]["rows"]] == ["Camera fit", "Your print", "Bed slope", "Camera to laser"]
    candidate(tmp_path, tied=False)
    assert p._status()["closeup"]["calib"]["candidate"]["summary"]["tone"] == "todo"


def test_a_waiting_calibration_can_be_discarded_and_the_one_in_use_stays(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    candidate(tmp_path)
    assert p._api_closeup_calib_discard({}) == dict(ok=True, discarded=True)
    assert sorted(os.listdir(folder(tmp_path))) == ["camera_model.json"]
    assert p._status()["closeup"]["calib"]["candidate"] is None
    assert p._closeup_model().t == true_model().t
    assert p._api_closeup_calib_discard({}) == dict(ok=True, discarded=False)
    # a candidate that cannot be read as a camera can still be thrown away, and does not break the status
    candidate(tmp_path, f="not a number", z_range=[80.0])
    assert p._status()["closeup"]["calib"]["candidate"]["summary"] is None
    assert p._api_closeup_calib_discard({}) == dict(ok=True, discarded=True)
    assert module.LaserHeightProbePlugin.COMMAND_PERMISSIONS["closeup_calib_discard"] == "PROBE"


# -- putting a calibration in use, and going back (2026-12-07) ------------------------------------
# One click wrote the candidate over camera_model.json and deleted the candidate: no question, no
# copy of what was replaced, and "ok" even when the write had failed.
def in_use(tmp_path):
    with open(os.path.join(folder(tmp_path), "camera_model.json")) as handle:
        return json.load(handle)


def kept(tmp_path):
    return sorted(n for n in os.listdir(folder(tmp_path)) if "replaced" in n)


def test_use_this_calibration_keeps_the_one_it_replaces_and_going_back_restores_it(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    old = in_use(tmp_path)
    candidate(tmp_path)
    out = p._api_closeup_calib_accept({})
    assert out["ok"] and kept(tmp_path) == [out["kept"]]
    assert re.match(r"^camera_model\.replaced-\d{8}-\d{6}\.json$", out["kept"])
    with open(os.path.join(folder(tmp_path), out["kept"])) as handle:
        assert json.load(handle) == old
    assert p._closeup_model().t == (-56.5, 6.1) and in_use(tmp_path)["t"] == [-56.5, 6.1]
    previous = p._status()["closeup"]["calib"]["previous"]
    assert previous["name"] == out["kept"] and previous["t"] == old["t"] and previous["z_range"] == [40.0, 290.0]
    assert previous["created"] == old["created"] and previous["kept"] == 1
    back = p._api_closeup_calib_restore({})
    assert back["restored"] == out["kept"] and p._closeup_model().t == tuple(old["t"]) and in_use(tmp_path) == old
    # what going back replaced is kept in its turn, so going back again undoes it
    assert kept(tmp_path) == [back["kept"]] and p._status()["closeup"]["calib"]["previous"]["t"] == [-56.5, 6.1]
    p._api_closeup_calib_restore({})
    assert p._closeup_model().t == (-56.5, 6.1) and len(kept(tmp_path)) == 1
    assert module.LaserHeightProbePlugin.COMMAND_PERMISSIONS["closeup_calib_restore"] == "PROBE"


def test_the_last_five_replaced_calibrations_are_kept(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    for n in range(7):
        candidate(tmp_path, f=800.0 + n)
        p._api_closeup_calib_accept({})
    assert in_use(tmp_path)["f"] == 806.0
    focal = []
    for name in kept(tmp_path):
        with open(os.path.join(folder(tmp_path), name)) as handle:
            focal.append(json.load(handle)["f"])
    assert focal == [801.0, 802.0, 803.0, 804.0, 805.0]           # oldest first: the names are in order of time


def test_a_first_calibration_has_nothing_to_keep_or_to_go_back_to(module, tmp_path):
    p, rig, screen = ready(module, tmp_path, model=False)
    assert p._status()["closeup"]["calib"]["previous"] is None
    candidate(tmp_path)
    assert p._api_closeup_calib_accept({})["kept"] is None and kept(tmp_path) == []
    with pytest.raises(ValueError, match="no earlier calibration to go back to"):
        p._api_closeup_calib_restore({})
    assert in_use(tmp_path)["t"] == [-56.5, 6.1]


@pytest.mark.parametrize("change, message", [
    (dict(f=float("nan")), "f is not a number"),
    (dict(t=[float("inf"), 6.1]), r"t\[0\] is not a number"),
    (dict(f=90000.0), "the focal length is 90000 px, outside 384 to 3840 px for a 1024 x 1280 photo"),
    (dict(f=12.0), "the focal length is 12 px"),
    (dict(cx=-50.0), r"the lens centre \(-50, 629\) px is outside the 1024 x 1280 photo"),
    (dict(aspect=0.2), "the pixels' shape 0.20 is outside 0.5 to 2"),
    (dict(z_range=None), "does not say which head heights it covers"),
])
def test_a_calibration_no_camera_could_have_is_refused_and_nothing_changes(module, tmp_path, change, message):
    p, rig, screen = ready(module, tmp_path)
    old = in_use(tmp_path)
    candidate(tmp_path, **change)
    with pytest.raises(ValueError, match="cannot be right and was not put in use: .*" + message):
        p._api_closeup_calib_accept({})
    assert in_use(tmp_path) == old and kept(tmp_path) == [] and p._closeup_model().t == tuple(old["t"])
    assert p._status()["closeup"]["calib"]["candidate"] is not None


def test_a_calibration_not_lined_up_with_the_laser_is_not_put_in_use(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    old = in_use(tmp_path)
    candidate(tmp_path, tied=False)
    with pytest.raises(ValueError, match="not lined up with the laser yet.*burn the crosses"):
        p._api_closeup_calib_accept({})
    assert in_use(tmp_path) == old and kept(tmp_path) == []
    p._api_closeup_calib_discard({})
    with pytest.raises(ValueError, match="no new calibration to use"):
        p._api_closeup_calib_accept({})


def test_the_new_calibration_stays_a_candidate_when_it_cannot_be_written(module, tmp_path, monkeypatch):
    p, rig, screen = ready(module, tmp_path)
    old = in_use(tmp_path)
    candidate(tmp_path)
    real = os.replace

    def replace(source, target):
        if target.endswith("camera_model.json"):
            raise OSError("disk full")
        return real(source, target)

    monkeypatch.setattr(module.os, "replace", replace)
    with pytest.raises(ValueError, match="could not write camera_model.json .disk full."):
        p._api_closeup_calib_accept({})
    monkeypatch.undo()
    assert in_use(tmp_path) == old and p._closeup_model().t == tuple(old["t"])
    assert p._status()["closeup"]["calib"]["candidate"] is not None       # still there to try again
    assert p._api_closeup_calib_accept({})["ok"]


def test_a_kept_calibration_that_is_damaged_is_not_brought_back(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    candidate(tmp_path)
    name = p._api_closeup_calib_accept({})["kept"]
    with open(os.path.join(folder(tmp_path), name), "w") as handle:
        json.dump(dict(true_model().to_dict(), f=float("nan")), handle)
    with pytest.raises(ValueError, match="cannot be used .f is not a number.: nothing was changed"):
        p._api_closeup_calib_restore({})
    assert in_use(tmp_path)["t"] == [-56.5, 6.1] and kept(tmp_path) == [name]


def test_crosses_photographed_before_the_board_are_pointed_out(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    candidate(tmp_path)
    fresh = p._status()["closeup"]["calib"]["candidate"]
    assert fresh["crosses_older"] is False and fresh["summary"]["notes"] == []
    candidate(tmp_path, crosses="20261201-090000")
    stale = p._status()["closeup"]["calib"]["candidate"]
    assert stale["crosses_older"] is True
    assert stale["summary"]["notes"][-1].startswith("The crosses were photographed before the board.")
