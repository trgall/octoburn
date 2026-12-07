# coding=utf-8
"""The camera calibration in use and the one waiting, through the plugin: what the status says of
each, discarding a new one, and (below) putting it in use and going back.

The candidate is written as the solve and the tie leave it (camera_model_candidate.json and its
report), so nothing here takes photos or solves.
"""
import json
import os

import pytest

from test_calib_summary import CROSS, board
from test_closeup_plugin import ready, true_model
from test_plugin import _fake_tornado, module  # noqa: F401  (module is a fixture)


def folder(tmp_path):
    return os.path.join(str(tmp_path), "closeup")


def candidate(tmp_path, tied=True, **change):
    """A candidate fitted from Z80 to Z330, tied to the beam unless tied is False; change: its fields."""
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
        json.dump(dict(board=board(session="20261205-120000"), **(dict(cross=CROSS) if tied else {})), handle)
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
    assert module.LaserHeightProbePlugin.COMMAND_PERMISSIONS["closeup_calib_discard"] == "PROBE"
