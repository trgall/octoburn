# coding=utf-8
"""A simulator that scores a planned surface job: focus, dose, time, Z motion, clearance. Pure.

simulate(plan) runs a surface_plan.Plan (or the lines an emitter wrote, through steps_from_lines)
through a model of the Snapmaker's motion planner and reports, as a dict that goes straight into
JSON:

- focus error per millimetre burned: Z of the focal point minus the surface's height, sampled
  every 0.25 mm of every burn: rms, mean, worst, and the share within 0.1, 0.2, 0.3 and 0.5 mm;
- dose: where the head is slower than the line asked while the power stays as written, the
  surface gets more energy. The share of the burned length more than 10 % and 25 % over, and the
  mean (burn time over the time the lines asked for);
- how much of the burned length the planner itself slowed with the power scaled to match;
- Z travel, Z travel with the beam on, and how often Z reverses;
- time, split into burning, hops (moves of Z alone) and the rest (travel, run-ins, overscan);
- lines, and the most lines started in any one second;
- the lowest clearance of the module over the surface and where (and whether the module was
  ever over unmeasured ground that has no ceiling, where no clearance can be stated); the burns
  refused.

compare() plans one job with each strategy and table() prints them side by side.
advise_scan() says whether the job, turned 90 degrees, would need less Z motion.

The motion model, and what it leaves out
----------------------------------------
From the firmware's planner as read in the Snapmaker2-Controller source, v4.7.2 (Marlin 2.0 with
junction deviation; not yet checked against a timed run on the machine):

- Positions are rounded to motor steps (160, 160, 400 per mm). A move of fewer than 6 steps on
  every axis is dropped and its distance goes into the next move, as the firmware does.
- A block's speed is F along its 3D length, lowered until no axis exceeds its maximum; its
  acceleration is the planner's 1000 mm/s2 lowered until no axis exceeds its own.
- Between two blocks the speed is limited by junction deviation (0.02 mm), with the
  acceleration at the junction capped by the axes the direction change uses; a block shorter
  than 1 mm that carries nearly straight on is further held to v2 <= length / 0.18 x that
  acceleration. A reversal, and an M3, M4 or M5 (they wait for the planner), are full stops.
- Speeds are then the fastest trapezoids that meet those limits, and no block enters faster
  than the head can stop within the 16 blocks the firmware holds.

Left out: S-curve or jerk effects (the firmware has none configured); the float rounding in the
firmware's direction vectors (two blocks count as "the same direction" here when their step
ratios match exactly; the firmware may see a difference and apply the short-block cap with the
Z axis's acceleration more often than this model does, or less); the stretch the firmware gives
a block shorter than 20 ms when its queue is under half full (the model assumes the queue is
kept full; the report counts such blocks); serial and OctoPrint delays; the recorded stalls on
dense short moves; heat, smoke and the beam's shape. With M4 the firmware scales power with
speed: the model then counts no dose error at all, which ignores that mode's power floor.
The time before the first move is not counted (the head starts where the first line puts it,
or at the setup's start_z).
"""
from __future__ import absolute_import, division

import ast
import math

from .rotary_gcode import TranslateError, words
from .surface import INF, SurfaceError
from .surface_plan import STRATEGIES, Limits, Plan, Setup, Step, plan as make_plan

WITHIN = (0.1, 0.2, 0.3, 0.5)
DOSE = (0.10, 0.25)
SAMPLE = 0.25                    # mm between focus samples along a burn
SHORT_S = 0.02                   # s: the firmware's minimum segment time


# -- lines back into steps ------------------------------------------------------------------------
def steps_from_lines(lines):
    """The lines an emitter wrote (the vocabulary of surface_plan.Step.line) as Steps, so its own
    output can be simulated. Positions are modal, as in G-code."""
    out, pos = [], [None, None, None]
    for raw in lines:
        code = raw.split(";", 1)[0].strip()
        w = dict(words(code))
        if "G" not in w or int(w["G"]) not in (0, 1) or not any(k in w for k in "XYZ"):
            if code:
                out.append(Step("cmd", text=raw))
            continue
        moved_xy = "X" in w or "Y" in w
        for k, axis in enumerate("XYZ"):
            if axis in w:
                pos[k] = w[axis]
        s, f = int(round(w.get("S", 0))), w.get("F")
        if int(w["G"]) == 0:
            out.append(Step("travel" if moved_xy else "z", pos[0], pos[1], pos[2], f=f))
        else:
            out.append(Step("burn" if s > 0 else "feed", pos[0], pos[1], pos[2], s=s, f=f))
    return out


def load_job(path, after=None, until=None):
    """LightBurn's lines from a saved G-code file, or from a recorded stream (a log whose rows
    read "<time> RX b'...'", as tests/data/lightburn/stream_capture_2_1_04.log; after and until
    pick the part between two of its "MARK" rows). Status queries, jogs and real-time bytes are
    left out."""
    with open(path) as handle:
        rows = handle.read().splitlines()
    if not any(" RX b" in row for row in rows[:200]):
        return rows
    text, on = [], after is None
    for row in rows:
        if "MARK" in row:
            if after and after in row:
                on = True
            elif until and until in row and on:
                break
            continue
        if on and " RX " in row:
            text.append(ast.literal_eval(row.split(" RX ", 1)[1].strip()).decode("latin-1"))
    lines = []
    for line in "".join(text).replace("\x18", "\n").replace("!", "").replace("~", "").split("\n"):
        line = line.strip()
        if line and not line.startswith(("?", "$")):
            lines.append(line)
    return lines


# -- the motion model -----------------------------------------------------------------------------
class _Block(object):
    __slots__ = ("kind", "a", "b", "d", "length", "flat", "f", "s", "v_nom", "acc", "meta", "stop_before",
                 "v_in2", "v0", "v1", "peak", "t", "start")


def _blocks(steps, limits, start=None):
    """Steps -> blocks in step-rounded machine mm. start: (x, y, z) of the head, any of them None."""
    per = limits.steps
    pos = [None, None, None] if start is None else list(start)
    out, stop, dropped = [], True, 0
    v_max = (limits.v_xy, limits.v_xy, limits.v_z)
    a_max = (limits.a_xy, limits.a_xy, limits.a_z)
    for step in steps:
        if step.kind == "cmd":
            if step.text.split(";", 1)[0].strip().upper().startswith(("M3", "M4", "M5")):
                stop = True                               # these wait for the planner: a full stop
            continue
        target = [None if v is None else round(v * per[k]) / per[k] for k, v in enumerate((step.x, step.y, step.z))]
        for k in range(3):
            if target[k] is None:
                target[k] = pos[k]
            elif pos[k] is None:
                pos[k] = target[k]                        # the first place on this axis: no motion to it
        delta = [0.0 if target[k] is None else target[k] - pos[k] for k in range(3)]
        most = max(abs(delta[k]) * per[k] for k in range(3))
        if most < limits.min_steps - 1e-6:
            if most > 0.5:
                dropped += 1                              # too few steps: the firmware adds it to the next move
            continue
        length = math.sqrt(sum(v * v for v in delta))
        blk = _Block()
        blk.kind, blk.a, blk.b, blk.length = step.kind, tuple(pos), tuple(target), length
        blk.flat = math.hypot(delta[0], delta[1])
        blk.d = tuple(v / length for v in delta)
        blk.f = (step.f or 3000.0) / 60.0
        blk.s, blk.meta, blk.stop_before = step.s or 0, step.meta, stop
        v, acc = blk.f, limits.a_xy
        for k in range(3):
            if abs(blk.d[k]) > 1e-12:
                v = min(v, v_max[k] / abs(blk.d[k]))
                acc = min(acc, a_max[k] / abs(blk.d[k]))
        blk.v_nom, blk.acc = v, acc
        out.append(blk)
        stop = False
        pos = target
    return out, dropped


def _junction2(prev, cur, limits):
    """The square of the fastest speed through the joint between two blocks."""
    cos_t = -sum(p * c for p, c in zip(prev.d, cur.d))
    if cos_t > 0.999999:
        return 0.0
    cos_t = max(cos_t, -0.999999)
    turn = [c - p for p, c in zip(prev.d, cur.d)]
    norm = math.sqrt(sum(v * v for v in turn))
    acc = cur.acc
    if norm > 1e-6:
        a_max = (limits.a_xy, limits.a_xy, limits.a_z)
        for k in range(3):
            if abs(turn[k]) > 1e-9 * norm:
                acc = min(acc, a_max[k] * norm / abs(turn[k]))
    half = math.sqrt(0.5 * (1.0 - cos_t))
    v2 = acc * limits.junction_deviation * half / (1.0 - half)
    if cur.length < 1.0:
        theta = (math.radians(-40) * cos_t * cos_t - math.radians(50)) * cos_t + math.radians(90) - 0.18
        if theta > math.radians(135):
            v2 = min(v2, cur.length / (math.pi - theta) * acc)
    return min(v2, cur.v_nom ** 2, prev.v_nom ** 2)


def _speeds(blocks, limits):
    """Entry and exit speeds, peak and time of every block (in place)."""
    n = len(blocks)
    if not n:
        return
    v2 = [0.0] * (n + 1)                                  # v2[i]: the speed squared entering block i
    for i in range(1, n):
        v2[i] = 0.0 if blocks[i].stop_before else _junction2(blocks[i - 1], blocks[i], limits)
    # the head must be able to stop inside the blocks the firmware holds
    room = [2.0 * b.acc * b.length for b in blocks]
    window, total = limits.lookahead, 0.0
    for i in range(n - 1, -1, -1):
        total += room[i]
        if i + window < n:
            total -= room[i + window]
        v2[i] = min(v2[i], total)
    for i in range(n - 1, -1, -1):                        # backward: each can brake to the next one's entry
        v2[i] = min(v2[i], v2[i + 1] + room[i])
    for i in range(n):                                    # forward: each can only gain what its length allows
        v2[i + 1] = min(v2[i + 1], v2[i] + room[i])
    clock = 0.0
    for i, b in enumerate(blocks):
        b.v0, b.v1 = math.sqrt(v2[i]), math.sqrt(v2[i + 1])
        b.v0, b.v1 = min(b.v0, b.v_nom), min(b.v1, b.v_nom)
        up, down = (b.v_nom ** 2 - b.v0 ** 2) / (2.0 * b.acc), (b.v_nom ** 2 - b.v1 ** 2) / (2.0 * b.acc)
        if up + down <= b.length:
            b.peak = b.v_nom
            b.t = (b.v_nom - b.v0) / b.acc + (b.v_nom - b.v1) / b.acc + (b.length - up - down) / b.v_nom
        else:
            b.peak = math.sqrt(max(b.acc * b.length + 0.5 * (b.v0 ** 2 + b.v1 ** 2), 0.0))
            b.t = (2.0 * b.peak - b.v0 - b.v1) / b.acc
        b.start = clock
        clock += b.t


def _slower_than(b, vt):
    """The length of block b over which the head is slower than vt."""
    if b.peak <= vt:
        return b.length
    out = 0.0
    if b.v0 < vt:
        out += (vt * vt - b.v0 ** 2) / (2.0 * b.acc)
    if b.v1 < vt:
        out += (vt * vt - b.v1 ** 2) / (2.0 * b.acc)
    return min(out, b.length)


# -- the score ------------------------------------------------------------------------------------
def simulate(plan, limits=None, sample=SAMPLE):
    """Score a Plan. See the module's text. Returns a dict of plain numbers."""
    setup = plan.setup
    limits = setup.limits if limits is None else limits
    field, (ox, oy), fz = setup.field, setup.offset, setup.focus_z
    start = None if setup.start_z is None else (None, None, setup.start_z)
    blocks, dropped = _blocks(plan.steps, limits, start)
    _speeds(blocks, limits)
    need = field.need(setup.profile, False)
    dynamic = setup.dynamic_power
    burn_mm = unmeasured = 0.0
    sq = total_err = worst = 0.0
    worst_at = None
    inside = [0.0] * len(WITHIN)
    over = [0.0] * len(DOSE)
    intended = slowed_mm = 0.0
    k_min = 1.0
    times = dict(burn=0.0, hops=0.0, travel=0.0)
    z_travel = z_burning = 0.0
    reversals, z_dir = 0, 0
    lowest, lowest_at, unknown = INF, None, False
    short = under_1mm = 0
    for b in blocks:
        dz = b.b[2] - b.a[2]
        z_travel += abs(dz)
        if abs(dz) > 1e-9:
            sign = 1 if dz > 0 else -1
            if z_dir and sign != z_dir:
                reversals += 1
            z_dir = sign
        times["burn" if b.kind == "burn" else "hops" if b.kind == "z" else "travel"] += b.t
        if b.length / b.v_nom < SHORT_S:
            short += 1
        if b.length < 1.0 and b.kind in ("burn", "feed"):
            under_1mm += 1
        # clearance at both ends and wherever the move crosses a line of the field's grid
        placed = b.a[0] is not None and b.a[1] is not None
        for t in need.stops((b.a[0] - ox, b.a[1] - oy), (b.b[0] - ox, b.b[1] - oy)) if placed else ():
            u, v = b.a[0] + (b.b[0] - b.a[0]) * t - ox, b.a[1] + (b.b[1] - b.a[1]) * t - oy
            at = need.at(u, v)
            if at == INF:
                unknown = True                            # over ground nobody measured, and no ceiling for it
            elif b.a[2] + dz * t - fz - at < lowest:
                lowest, lowest_at = b.a[2] + dz * t - fz - at, [round(u, 2), round(v, 2)]
        if b.kind != "burn":
            continue
        z_burning += abs(dz)
        burn_mm += b.flat
        intended += b.length / b.f
        if b.meta and b.meta.get("k", 1.0) < 1.0 - 1e-9:
            slowed_mm += b.flat
            k_min = min(k_min, b.meta["k"])
        if not dynamic:
            for i, extra in enumerate(DOSE):
                over[i] += _slower_than(b, b.f / (1.0 + extra)) * (b.flat / b.length)
        n = max(1, int(math.ceil(b.flat / sample)))
        part = b.flat / n
        for k in range(n):
            t = (k + 0.5) / n
            u, v = b.a[0] + (b.b[0] - b.a[0]) * t - ox, b.a[1] + (b.b[1] - b.a[1]) * t - oy
            h = field.height(u, v)
            if h is None:
                unmeasured += part
                continue
            err = b.a[2] + dz * t - fz - h
            sq += err * err * part
            total_err += err * part
            for i, limit in enumerate(WITHIN):
                if abs(err) <= limit + 1e-9:
                    inside[i] += part
            if abs(err) > abs(worst):
                worst, worst_at = err, [round(u, 2), round(v, 2)]
    scored = burn_mm - unmeasured
    burn_time = times["burn"]
    starts = [b.start for b in blocks]
    peak, j = 0, 0
    for i in range(len(starts)):
        while starts[i] - starts[j] >= 1.0:
            j += 1
        peak = max(peak, i - j + 1)
    total = sum(times.values())
    return dict(
        strategy=plan.strategy,
        options=dict((k, v) for k, v in plan.info.items() if k in ("thickness", "order", "z", "bands", "pieces")),
        burn_mm=round(burn_mm, 2), burn_lines=sum(1 for b in blocks if b.kind == "burn"),
        focus=dict(rms=round(math.sqrt(sq / scored), 4) if scored > 0 else None,
                   mean=round(total_err / scored, 4) if scored > 0 else None,
                   worst=round(worst, 4) if scored > 0 else None, worst_at=worst_at,
                   within=dict(("%g" % lim, round(inside[i] / scored, 4) if scored > 0 else None)
                               for i, lim in enumerate(WITHIN)),
                   unmeasured_mm=round(unmeasured, 2)),
        dose=dict(over=dict(("%d" % round(100 * extra), round(over[i] / burn_mm, 4) if burn_mm else 0.0)
                            for i, extra in enumerate(DOSE)),
                  mean=round(1.0 if dynamic or not intended else burn_time / intended, 4),
                  slow_time=round(burn_time / intended, 4) if intended else 1.0,
                  dynamic_power=dynamic),
        slowed=dict(share=round(slowed_mm / burn_mm, 4) if burn_mm else 0.0, least=round(k_min, 4)),
        z=dict(travel_mm=round(z_travel, 2), burning_mm=round(z_burning, 2), reversals=reversals),
        time=dict(total_s=round(total, 2), burn_s=round(times["burn"], 2), travel_s=round(times["travel"], 2),
                  hops_s=round(times["hops"], 2)),
        lines=dict(count=len(plan.steps), moves=len(blocks), dropped=dropped, peak_per_s=peak,
                   under_20ms=short, under_1mm=under_1mm),
        clearance=dict(lowest=None if lowest == INF else round(lowest, 3), at=lowest_at,
                       over_unknown=unknown, profile=setup.profile.name, margin=setup.margin),
        refused=dict(count=len(plan.refused), mm=round(sum(r["mm"] for r in plan.refused), 2),
                     first=plan.refused[0]["why"] if plan.refused else None),
    )


def simulate_lines(lines, setup, strategy="lines", limits=None):
    """Score lines an emitter wrote (machine coordinates), with the setup they were written for."""
    return simulate(Plan(strategy, steps_from_lines(lines), setup), limits)


def simulate_job(lines, setup, strategy="follow", **options):
    """Plan LightBurn's lines (a saved file's, or load_job()'s) with one strategy and score the plan."""
    from .surface_plan import read_job
    return simulate(make_plan(read_job(lines), setup, strategy, **options))


# -- both strategies, side by side ------------------------------------------------------------------
def compare(moves, setup, strategies=STRATEGIES, options=None):
    """{name: simulate() result} for the same job and field with each strategy. options:
    {strategy: {its planner's options}}. A burn that cannot be done is left out and counted, so
    every strategy gets a score; a strategy that fails altogether gets {"error": message}.
    The head starts 10 mm above everything known unless the setup says where it is."""
    options = options or {}
    if setup.start_z is None:
        top = setup.field.top()
        if top == INF:
            top = setup.field.range()[1]
        setup = setup.copy(start_z=min(setup.z_max, setup.focus_z + top + 10.0))
    out = {}
    for name in strategies:
        kind = name.split()[0]
        try:
            out[name] = simulate(make_plan(moves, setup.copy(refuse="skip"), kind, **options.get(name, {})))
        except (TranslateError, SurfaceError) as exception:
            out[name] = dict(strategy=kind, error=str(exception))
    return out


def _pct(v):
    return "-" if v is None else "%.0f" % (100.0 * v)


def _rows(r):
    if "error" in r:
        return [("could not be planned", r["error"][:60])]
    f, d, z, t, n, c = r["focus"], r["dose"], r["z"], r["time"], r["lines"], r["clearance"]
    num = lambda v, fmt="%.3f": "-" if v is None else fmt % v
    rows = [
        ("burned, mm", "%.0f" % r["burn_mm"]),
        ("focus error rms, mm", num(f["rms"])),
        ("focus error worst, mm", num(f["worst"], "%+.3f")),
        ("within 0.1/0.2/0.3/0.5 mm, %", "/".join(_pct(f["within"][k]) for k in ("0.1", "0.2", "0.3", "0.5"))),
        ("dose over +10 % / +25 %, % of length", "%s / %s" % (_pct(d["over"]["10"]), _pct(d["over"]["25"]))),
        ("burn time / time asked", "%.2f" % d["slow_time"]),
        ("slowed with power scaled, % of length", "%s (to %s %%)" % (_pct(r["slowed"]["share"]), _pct(r["slowed"]["least"]))
         if r["slowed"]["share"] else "0"),
        ("Z travel, mm (beam on)", "%.0f (%.0f)" % (z["travel_mm"], z["burning_mm"])),
        ("Z reversals", "%d" % z["reversals"]),
        ("time, s", "%.0f" % t["total_s"]),
        ("  burn / travel / hops, s", "%.0f / %.0f / %.0f" % (t["burn_s"], t["travel_s"], t["hops_s"])),
        ("lines (most in one second)", "%d (%d)" % (n["count"], n["peak_per_s"])),
        ("moves under 1 mm / under 20 ms", "%d / %d" % (n["under_1mm"], n["under_20ms"])),
        ("lowest clearance, mm", ("-" if c["lowest"] is None else "%.2f at X%g Y%g" % (c["lowest"], c["at"][0], c["at"][1]))
         + (" (and over ground with no ceiling)" if c["over_unknown"] else "")),
        ("burns refused, mm", "%.1f" % r["refused"]["mm"]),
    ]
    if r["options"].get("bands"):
        rows.append(("bands / pieces", "%d / %d" % (r["options"]["bands"], r["options"]["pieces"])))
    return rows


def table(results, markdown=False):
    """The results of compare() side by side, as text (or a Markdown table)."""
    names = list(results)
    cols = [dict(_rows(results[name])) for name in names]
    labels = []
    for name in names:
        for label, _ in _rows(results[name]):
            if label not in labels:
                labels.append(label)
    grid = [[""] + names] + [[label] + [col.get(label, "") for col in cols] for label in labels]
    if markdown:
        out = ["| " + " | ".join(grid[0]) + " |", "|" + "---|" * len(grid[0])]
        return "\n".join(out + ["| " + " | ".join(row) + " |" for row in grid[1:]])
    widths = [max(len(row[k]) for row in grid) for k in range(len(grid[0]))]
    return "\n".join("  ".join(cell.ljust(widths[k]) if k == 0 else cell.rjust(widths[k])
                               for k, cell in enumerate(row)).rstrip() for row in grid)


def report(result):
    """One strategy's result as text."""
    return "\n".join("%-40s %s" % row for row in [("strategy", result.get("strategy", ""))] + _rows(result))


# -- which way to scan ------------------------------------------------------------------------------
def _z_motion(moves, field, every):
    travel = burning = unknown = along_x = along_y = 0.0
    prev = None
    for mv in moves:
        here = (mv["u"], mv["v"])
        if prev is not None and mv["g"] == 1:
            length = math.hypot(here[0] - prev[0], here[1] - prev[1])
            if length > 1e-9:
                n = max(1, int(math.ceil(length / every)))
                last = field.height(prev[0], prev[1])
                for k in range(1, n + 1):
                    h = field.height(prev[0] + (here[0] - prev[0]) * k / n, prev[1] + (here[1] - prev[1]) * k / n)
                    if h is None or last is None:
                        if mv["fire"]:
                            unknown += length / n
                    else:
                        travel += abs(h - last)
                        if mv["fire"]:
                            burning += abs(h - last)
                    last = h
                if mv["fire"]:
                    along_x += abs(here[0] - prev[0])
                    along_y += abs(here[1] - prev[1])
        prev = here
    return dict(z_travel_mm=round(travel, 2), z_burning_mm=round(burning, 2), unmeasured_mm=round(unknown, 2),
                burn_along_x_mm=round(along_x, 1), burn_along_y_mm=round(along_y, 1))


def advise_scan(moves, field, every=0.5):
    """Would the job need less Z motion turned 90 degrees? The Z travel of a perfect follow (every
    G1, beam on or off) for the job as given and for the same job turned a quarter turn about the
    middle of its burns: for a raster, its scan lines running the other way over the same
    ground. Returns dict(as_given, turned, scan (the axis most of the burning runs along),
    better ("as given", "turned 90" or "no difference"), ratio, advice)."""
    burns = [(mv["u"], mv["v"]) for mv in moves if mv["fire"]]
    if not burns:
        raise SurfaceError("nothing in the job burns")
    cx = 0.5 * (min(p[0] for p in burns) + max(p[0] for p in burns))
    cy = 0.5 * (min(p[1] for p in burns) + max(p[1] for p in burns))
    turned = [dict(mv, u=cx - (mv["v"] - cy), v=cy + (mv["u"] - cx)) for mv in moves]
    a, b = _z_motion(moves, field, every), _z_motion(turned, field, every)
    scan = "X" if a["burn_along_x_mm"] >= a["burn_along_y_mm"] else "Y"
    other = "Y" if scan == "X" else "X"
    za, zb = a["z_burning_mm"], b["z_burning_mm"]
    if b["unmeasured_mm"] > a["unmeasured_mm"] + 1.0:
        better, advice = "as given", ("turned 90 degrees the job leaves the measured ground (%.0f mm of burn): "
                                      "not compared" % b["unmeasured_mm"])
    elif abs(za - zb) <= 0.1 * max(za, zb, 1.0):
        better, advice = "no difference", "the scan direction makes no real difference to the Z motion"
    elif zb < za:
        better = "turned 90"
        advice = ("most of the burning runs along %s and needs %.0f mm of Z motion with the beam on; along %s it "
                  "would need %.0f mm: turn the scan angle (or the object) by 90 degrees" % (scan, za, other, zb))
    else:
        better = "as given"
        advice = ("most of the burning runs along %s and needs %.0f mm of Z motion with the beam on; along %s it "
                  "would need %.0f mm: keep it as it is" % (scan, za, other, zb))
    return dict(as_given=a, turned=b, scan=scan, better=better,
                ratio=round(max(za, 1e-9) / max(zb, 1e-9), 2) if max(za, zb) > 1e-6 else 1.0, advice=advice)


# -- the comparison pattern ---------------------------------------------------------------------------
PATTERN_SIZE = (40.0, 30.0)


def _n(v):
    text = ("%.3f" % v).rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


PATTERN_PARTS = ("fill", "dither", "hairlines", "grid", "circles")


def comparison_pattern(origin=(0.0, 0.0), power=128, line_power=64, seed=1, line_step=0.1, raster_speed=3000.0,
                       parts=PATTERN_PARTS):
    """The comparison pattern (about 40 x 30 mm from origin, LightBurn mm) as the plain GRBL lines
    LightBurn streams: absolute G0 and G1 for vectors, and for the two rasters an absolute G0, then
    G91 relative G1 runs with S0 overscan (2.5 % of the speed in mm/s) and line steps, then G90.

    - hairlines along X at Y 24, 26, 28 and along Y at X 36, 38, 40, at 300, 900 and 1500 mm/min;
    - a fill at half power, X 2..12, Y 12..20, two-way, 0.1 mm line step, 3000 mm/min;
    - a dithered patch (half the 0.1 mm dots on, from a seeded generator), X 14..24, Y 12..20;
    - a grid of lines 2 mm apart, X 26..34, Y 12..22, at 1500 mm/min;
    - three circles (radius 4.5, 3.5 and 2.5) along the bottom, at 1500 mm/min.

    parts: which of PATTERN_PARTS to write (each stays where it is in the whole pattern).
    """
    import random
    unknown = [name for name in parts if name not in PATTERN_PARTS]
    if unknown:
        raise SurfaceError("the pattern has no part %r: %s" % (unknown[0], ", ".join(PATTERN_PARTS)))
    ox, oy = origin
    out = ["G00 G17 G40 G21 G54", "G90", "M4", "M8"]
    over = 0.025 * raster_speed / 60.0
    rng = random.Random(seed)
    rows = int(round(8.0 / line_step))
    for x0, dithered in ((2.0, False), (14.0, True)):
        width, dots = 10.0, int(round(10.0 / line_step))
        if ("dither" if dithered else "fill") not in parts:
            continue
        out += ["G0 X%sY%s" % (_n(ox + x0 - over), _n(oy + 12.0)), "G91"]
        first = True
        for row in range(rows):
            sign = 1 if row % 2 == 0 else -1
            if row:
                out.append("G1 Y%s" % _n(line_step))
            out.append("G1 X%s%s" % (_n(sign * over), "F%sS0" % _n(raster_speed) if first else ""))
            first = False
            if dithered:
                bits = [rng.random() < 0.5 for _ in range(dots)]
                if sign < 0:
                    bits.reverse()
                k = 0
                while k < dots:
                    j = k
                    while j < dots and bits[j] == bits[k]:
                        j += 1
                    out.append("G1 X%sS%d" % (_n(sign * (j - k) * line_step), power if bits[k] else 0))
                    k = j
            else:
                out.append("G1 X%sS%d" % (_n(sign * width), power))
            out.append("G1 X%sS0" % _n(sign * over))
        out.append("G90")

    def path(points, speed):
        out.append("G0 X%sY%s" % (_n(ox + points[0][0]), _n(oy + points[0][1])))
        for k, (x, y) in enumerate(points[1:]):
            out.append("G1 X%sY%s%s" % (_n(ox + x), _n(oy + y), "S%dF%s" % (line_power, _n(speed)) if k == 0 else ""))
    for k, speed in enumerate((300.0, 900.0, 1500.0) if "hairlines" in parts else ()):
        path([(0.0, 24.0 + 2 * k), (34.0, 24.0 + 2 * k)], speed)
    for k, speed in enumerate((300.0, 900.0, 1500.0) if "hairlines" in parts else ()):
        path([(36.0 + 2 * k, 0.0), (36.0 + 2 * k, 30.0)], speed)
    for k in range(5 if "grid" in parts else 0):
        path([(26.0 + 2 * k, 12.0), (26.0 + 2 * k, 22.0)] if k % 2 == 0 else [(26.0 + 2 * k, 22.0), (26.0 + 2 * k, 12.0)], 1500.0)
    for k in range(6 if "grid" in parts else 0):
        path([(26.0, 12.0 + 2 * k), (34.0, 12.0 + 2 * k)] if k % 2 == 0 else [(34.0, 12.0 + 2 * k), (26.0, 12.0 + 2 * k)], 1500.0)
    for cx, cy, r in ((5.0, 5.0, 4.5), (15.0, 4.0, 3.5), (23.0, 3.0, 2.5)) if "circles" in parts else ():
        n = max(24, int(math.ceil(math.pi / math.acos(1.0 - 0.01 / r))))
        path([(cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n)) for k in range(n + 1)], 1500.0)
    out += ["M9", "G1 S0", "M5", "G90", "M2"]
    return out


__all__ = ["Limits", "Setup", "simulate", "simulate_lines", "simulate_job", "steps_from_lines", "load_job", "compare", "table",
           "report", "advise_scan", "comparison_pattern", "PATTERN_SIZE", "PATTERN_PARTS"]
