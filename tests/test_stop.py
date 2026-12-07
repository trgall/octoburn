"""Stop, and what the page is told, for the routines that move the head inside their own request.

The red dot's routines and the head photo are not jobs: they send their moves from the request
that asked for them. Stop only knew about jobs, so it did nothing to them, and the red-dot map
left the page on "Working" because its progress messages were never followed by an ending.
"""
import pytest

np = pytest.importorskip("numpy")

from test_closeup_plugin import ready
from test_door import measuring, moves
from test_plugin import module  # noqa: F401  (module is a fixture)


def at_the_first_move(rig, act):
    done = []

    def hook(machine, command):
        if command.startswith("G0 X") and not done:
            done.append(command)
            act()
    rig.machine.hooks.append(hook)
    return done


@pytest.mark.parametrize("how, why", [("stop", "stopped by the user"), ("disconnect", "the printer disconnected"),
                                      ("shutdown", "OctoPrint is shutting down")])
def test_stop_a_disconnect_and_a_shutdown_end_a_red_dot_measurement_before_its_next_move(module, tmp_path, how, why):
    p, rig, lights = measuring(module, tmp_path)
    acts = dict(stop=lambda: p._api_abort({}), disconnect=lambda: p.on_event("Disconnected", {}),
                shutdown=lambda: p._stop_job("OctoPrint is shutting down"))
    at_the_first_move(rig, acts[how])
    with pytest.raises(ValueError, match="the red-dot measurement was stopped: %s" % why):
        p._api_dot_measure(dict(x=150.0, y=150.0))
    assert len([c for c in rig.machine.sent if c.startswith("G0 X")]) == 1 and lights == []
    assert p._moving is None and p._dot_last is None


def test_the_status_says_a_routine_is_moving_the_head_so_the_page_shows_stop(module, tmp_path):
    p, rig, lights = measuring(module, tmp_path)
    seen = []
    at_the_first_move(rig, lambda: seen.append(p._status_light()))
    assert p._status_light()["running"] is False
    p._api_dot_measure(dict(x=150.0, y=150.0))
    during = seen[0]
    assert during["running"] is True and during["mode"] == "dot" and during["phase"] == "moving"
    assert during["progress"]["message"] == "The red-dot measurement is moving the head."
    after = p._status_light()
    assert after["running"] is False and after["mode"] is None and after["progress"] is None


def test_the_head_photo_shows_as_running_and_stop_ends_it(module, tmp_path):
    p, rig, screen = ready(module, tmp_path)
    seen = []

    def stop():
        seen.append(p._status_light())
        p._api_abort({})
    at_the_first_move(rig, stop)
    with pytest.raises(ValueError, match="the head photo was stopped: stopped by the user"):
        p._api_head_photo({})
    assert seen[0]["running"] is True and seen[0]["mode"] == "photo"
    assert screen.requests == [] and p._headcam_bytes() is None


def test_nothing_else_starts_and_nothing_sets_a_mode_or_homes_while_a_routine_moves_the_head(module, tmp_path):
    from lhp_pkg import grbl_bridge
    from test_plugin import BridgeSender
    p, rig, lights = measuring(module, tmp_path)
    p._grbl = grbl_bridge.Bridge(BridgeSender())
    p._settings.values.update(auto_home=True)
    p._homed, p._homed_at = True, 0.0
    p._detected = dict(laser=True, rotary=False, at=0.0)
    seen = {}

    def others():
        seen["auto_mode"] = p._auto_mode_step()
        seen["auto_home"] = p._auto_home_wait()
        for name, call in (("closeup", lambda: p._api_closeup(dict(box=[115.0, 125.0, 205.0, 225.0], height=0))),
                           ("head_photo", lambda: p._api_head_photo({})),
                           ("dot_map", lambda: p._api_dot_map(dict(x0=60, y0=80, x1=260, y1=240, step=40))),
                           ("probe", lambda: p._start([dict(x=1.0, y=1.0)], "job", p._checked_loose()))):
            with pytest.raises(ValueError) as refused:
                call()
            seen[name] = str(refused.value)
    at_the_first_move(rig, others)
    p._api_dot_measure(dict(x=150.0, y=150.0))
    assert seen["auto_mode"] is None and p._grbl.context is None
    assert seen["auto_home"] == "a routine is running"
    for name in ("closeup", "dot_map", "probe"):
        assert "the red-dot measurement is still moving the head" in seen[name], name
    assert "LightBurn is running a job or a jog" in seen["head_photo"]      # the bridge is locked out for the routine
    assert not p._running()


def test_a_print_started_while_a_routine_moves_the_head_stops_it(module, tmp_path):
    p, rig, lights = measuring(module, tmp_path)
    at_the_first_move(rig, lambda: p.on_event("PrintStarted", {}))
    with pytest.raises(ValueError, match="was stopped: a print was started"):
        p._api_dot_measure(dict(x=150.0, y=150.0))


# -- the red-dot map tells the page when it has ended ---------------------------------------------

def said(p):
    return [(m["type"], m.get("mode")) for m in p._plugin_manager.sent if m.get("mode") == "dot_map"]


def test_a_red_dot_map_ends_with_a_message_so_the_page_leaves_working(module, tmp_path):
    p, rig, lights = measuring(module, tmp_path)
    out = p._api_dot_map(dict(x0=100, y0=100, x1=180, y1=180, step=40))        # 3 x 3 points
    messages = said(p)
    assert messages[:-1] == [("progress", "dot_map")] * out["points"] and messages[-1] == ("done", "dot_map")
    assert p._plugin_manager.sent[-1]["message"] == "Red-dot map: %d points." % out["points"]


def test_a_stopped_red_dot_map_says_stopped_and_a_failed_one_says_why(module, tmp_path):
    p, rig, lights = measuring(module, tmp_path)

    def stop_at_the_third(machine, command):
        if command.startswith("G0 X") and len([c for c in machine.sent if c.startswith("G0 X")]) == 3:
            p._api_abort({})
    rig.machine.hooks.append(stop_at_the_third)
    with pytest.raises(ValueError, match="the red-dot map was stopped: stopped by the user"):
        p._api_dot_map(dict(x0=60, y0=80, x1=260, y1=240, step=40))
    assert said(p)[-1] == ("aborted", "dot_map") and said(p).count(("progress", "dot_map")) == 3
    rig.machine.hooks.remove(stop_at_the_third)
    del p._plugin_manager.sent[:]
    lights_out = iter(range(100))

    def mostly_dark(config, ctx, model, dm, target, z, h_guess, real=p._dot_read):
        if next(lights_out) >= 2:
            raise ValueError("no red dot in the photo")
        return real(config, ctx, model, dm, target, z, h_guess)
    p._dot_read = mostly_dark
    with pytest.raises(ValueError, match="only 2 of .* red-dot readings worked"):
        p._api_dot_map(dict(x0=60, y0=80, x1=260, y1=240, step=40))
    assert said(p)[-1] == ("failed", "dot_map")
    assert "only 2 of" in p._plugin_manager.sent[-1]["message"]


def test_a_red_dot_map_refused_before_it_starts_sends_the_page_nothing(module, tmp_path):
    p, rig, lights = measuring(module, tmp_path)
    rig.machine.door = "open"
    with pytest.raises(ValueError, match="door is open"):
        p._api_dot_map(dict(x0=60, y0=80, x1=260, y1=240, step=40))
    assert said(p) == [] and moves(rig) == []


def test_the_run_bar_names_what_a_routine_is_doing():
    import os
    path = os.path.join(os.path.dirname(__file__), os.pardir, "octoprint_laserheightprobe", "static", "js",
                        "laserheightprobe.js")
    with open(path) as handle:
        source = handle.read()
    names = source[source.index("self.uiRunTitle"):]
    names = names[:names.index("});")]
    assert 'dot: "Red dot"' in names and 'photo: "Taking a photo"' in names
