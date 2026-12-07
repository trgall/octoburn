# coding=utf-8
"""What the tab shows of a marker search: a table of the markers and the result in plain words.

2026-12-07: the card showed one sentence ("12 markers found (0, 1, 2, ...), 0.09 mm rms from the
layout, scale 0.9996, 1.0009") and a button labelled seen.json, and always asked for 16 mm markers
on 0.1 mm paper from Z150.
"""
import json
import os

import numpy as np
import pytest

from test_calibration_ui import _card
from test_closeup_plugin import ready
from test_js import _function, _source
from test_plugin import _fake_tornado, module  # noqa: F401  (module is a fixture)
from lhp_pkg import markers as mk
from lhp_pkg import markers_job as mj

SIZE = 16.0
PLACES = {3: (60.0, 80.0), 8: (200.0, 80.0), 21: (60.0, 250.0)}


def square(centre, side=SIZE):
    h = side / 2.0
    return [[centre[0] - h, centre[1] + h], [centre[0] + h, centre[1] + h], [centre[0] + h, centre[1] - h],
            [centre[0] - h, centre[1] - h]]


def report(layout=None, grow=1.0, moved=(0.0, 0.0), **more):
    """A search's report as Finder.finish leaves it: the markers of PLACES, each grow times its
    printed size, marker 21 moved (mm) from where the layout has it."""
    seen = []
    for i, centre in sorted(PLACES.items()):
        at = (centre[0] + moved[0], centre[1] + moved[1]) if i == 21 else centre
        seen.append(dict(id=i, corners_lb=square(at, SIZE * grow), off_mm=1.0))
    out = mk.check(seen, SIZE, layout)
    for row, m in zip(out["markers"], seen):
        row.update(corners=m["corners_lb"], clamped=False)
    if out["fit"]:
        out["fit"]["residuals"] = mj._keys(out["fit"]["residuals"])
    out.update(session="20261207-101010", time=1.0, z=150.0, paper_h=0.1, size=SIZE, ids=[m["id"] for m in seen],
               skipped=[], missing=[], seen_file=out["ok"], message=None)
    out.update(more)
    return json.loads(json.dumps(out))                       # as read back from report.json


LAYOUT = dict((i, square(centre)) for i, centre in PLACES.items())


def test_each_marker_is_a_row_with_its_centre_and_its_measured_side():
    rows = mj.summary(report())["rows"]
    assert rows == [dict(id=3, x=60.0, y=80.0, side=16.0, size=16.0, miss=None),
                    dict(id=8, x=200.0, y=80.0, side=16.0, size=16.0, miss=None),
                    dict(id=21, x=60.0, y=250.0, side=16.0, size=16.0, miss=None)]
    fitted = mj.summary(report(LAYOUT, moved=(0.3, 0.0)))["rows"]
    assert [r["id"] for r in fitted] == [3, 8, 21] and all(r["miss"] is not None for r in fitted)
    assert fitted[2]["x"] == 60.3 and max(r["miss"] for r in fitted) < 0.3      # an affine fit takes up most of it


def test_a_good_search_says_so_with_the_limit_it_was_judged_by():
    plain = mj.summary(report(grow=1.01))
    assert plain["ok"] and plain["size"] == 16.0
    assert plain["quality"] == dict(tone="good", text="Good: 3 markers found, each within 1.0 % of the size you entered "
                                                      "(up to 2 % is accepted).")
    assert mk.LIMITS["side"] == 0.02 and mk.LIMITS["rms"] == 0.3
    fitted = mj.summary(report(LAYOUT))["quality"]
    assert fitted["tone"] == "good"
    assert fitted["text"] == ("Good: 3 markers found, within 0.00 mm of the layout (0.00 mm at worst; up to 0.3 mm is "
                              "accepted). The print is 0.00 % and 0.00 % off true size across and along.")
    flagged = mj.summary(report(flags=["marker 21 was seen 13 mm off the photo's centre"]))["quality"]
    assert flagged["text"].endswith("Note: marker 21 was seen 13 mm off the photo's centre.")


def test_a_refused_search_says_why_in_the_same_place():
    big = mj.summary(report(grow=1.05))                      # printed 5 % large, or the wrong size entered
    assert big["ok"] is False and big["quality"]["tone"] == "redo"
    assert big["quality"]["text"].startswith("Not usable: marker 3: a side is 16.80 mm, +5.0 % from the nominal 16.00 mm")
    assert big["quality"]["text"].endswith("(3 markers found.)")
    assert len(big["rows"]) == 3 and big["rows"][0]["side"] == 16.8          # the table still shows what was measured


def test_an_older_report_without_the_new_fields_still_shows(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    p._save_json(os.path.join("closeup", "markers", "20261203-090000", "report.json"),
                 dict(session="20261203-090000", ok=True, ids=[1], refusals=[], flags=[], fit=None))
    shown = p._status()["closeup"]["markers"]
    assert shown["rows"] == [] and shown["size"] is None and shown["quality"]["tone"] == "good"


def test_the_download_is_named_for_what_it_is(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    p._save_json(os.path.join("closeup", "markers", "20261207-101010", "seen.json"), dict(markers=[]))
    out = p.markers_seen("20261207-101010")
    assert out.headers["Content-Disposition"] == "attachment; filename=marker-positions-20261207-101010.json"
    card = _card("Sheet markers")
    card = card[:card.index("In LightBurn")]
    assert "Download marker positions (JSON)" in card and ">seen.json<" not in card.replace(" ", "")
    assert "download: markersSeenName" in card
    assert '"marker-positions-"' in _function(_source(), "markersSeenName")


def test_the_card_asks_for_the_marker_size_the_paper_and_the_height_and_sends_what_is_typed():
    card = _card("Sheet markers")
    card = card[:card.index("In LightBurn")]
    for field in ("markersSize", "markersPaper", "markersZ"):
        assert 'data-bind="value: %s, enable: !running()"' % field in card, field
    assert "foreach: markersRows" in card and "so that a cut or a burn can be lined up" in card
    source = _source()
    for name, default in (("markersSize", "16"), ("markersPaper", "0.1"), ("markersZ", "150")):
        assert "self.%s = ko.observable(%s);" % (name, default) in source       # what the button always sent before
    find = _function(source, "markersFind")
    assert "size: self.markersSize(), paper_h: self.markersPaper(), z: self.markersZ()" in find
    assert "{z: 150, paper_h: 0.1, size: 16}" not in find
    assert find.index("window.confirm") < find.index("{clear: true}")
    state = _function(source, "applyState")
    assert not any("self.%s(" % name in state for name in ("markersSize", "markersPaper", "markersZ"))


@pytest.mark.parametrize("ask, message", [
    (dict(size=0), "size must be the markers' side in mm"),
    (dict(size="big"), "size must be the markers' side in mm"),
    (dict(paper_h=25), "the paper height 25 is outside 0..10"),
    (dict(z=250), "the close height Z 250 is outside 110..200"),
])
def test_what_is_typed_is_checked_by_the_server_before_anything_moves(module, tmp_path, ask, message):
    p, rig, screen = ready(module, tmp_path)
    rig.machine.sent.clear()
    with pytest.raises(ValueError, match=message):
        p._api_markers_find(dict(ask, clear=True))
    assert not any(c.startswith(("G0", "G1")) for c in rig.machine.sent) and not p._running()
    assert np.isclose(mj.arguments(dict(size=12.5, paper_h=0.25, z=120))["size"], 12.5)
