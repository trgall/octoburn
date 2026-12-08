# Laser work on surfaces that are not flat

Status: an offline foundation, and the follow strategy wired into the LightBurn bridge as
[surface mode](#surface-mode), which is off by default and has not yet been tried on a machine.
Nothing here has been burned. The numbers below come from a model of the machine, not from the
machine.

Today the plugin follows an uneven surface by loading a height map into the printer's own
bed-levelling mesh. That mesh has at most 11 x 11 points over the whole bed, about 28 mm apart,
so it suits a warped board and cannot follow a bottle or a dome. This work prepares the
replacement: the plugin itself writes Z on every move, from a height map at full resolution.

There are two ways to do that, and this document compares them.

## The two strategies

**Follow (continuous Z).** The head follows the surface while it burns. Along every straight
run of moves the planner places knots, 1 to 2.5 mm apart, where it reads the surface's height;
between two knots Z moves in a straight line. The knots are close enough that the surface is
never more than 0.02 mm from that line. A dithered image arrives as dots much shorter than
that: each dot is placed on the line between two knots, so Z does not change direction at every
dot. The feed rate is written for the move's length in three dimensions, so the beam still
crosses the artwork at the speed LightBurn asked for. Where that would ask the Z axis for more
speed or more acceleration than it has, the planner slows that stretch itself and lowers its
power by the same factor, so the energy per millimetre stays what LightBurn meant. If a
stretch would have to go slower than a tenth of its speed, the ground there is a cliff or a
crease rather than a surface to follow, and the burn is refused instead. This strategy works on
a live stream from LightBurn, one move at a time.

**Bands.** The surface is cut into height bands, 0.3 or 0.5 mm thick. Each band is burned
with Z fixed at its middle, so nothing in it is more than half a band out of focus. A scan
line or a path that crosses several bands is cut into pieces, one per band, and each piece is
burned in its band's pass. Every piece gets its own beam-off run-in and run-out so the head is
at speed when the beam comes on. The bands are burned from the highest down. This needs the
whole job before it starts, so it cannot run on a live stream: it needs a saved file and
something to play the plan.

**Flat** is the baseline in the tables: the same job at one height, halfway between the lowest
and the highest ground under the burns.

Both strategies share these rules:

- A burn over ground that was not measured is refused, with the place named. Height maps are
  never extended beyond what was measured.
- The laser module must stay clear of the surface. On a slope the ground beside the beam is
  higher than the ground under it, and the module is wide. A burn that would bring the module
  within a margin (0.5 mm) of the surface is refused.
- A travel move goes straight only if the module clears everything on the way. Otherwise the
  head rises first, crosses, and comes down. Over unmeasured ground the head never comes down.
- A burn keeps at least power 1 when it is slowed: it is burned or refused, never turned off by
  rounding. And no move of Z alone is written smaller than the firmware will make (6 motor
  steps, 0.015 mm): Marlin would fold it into the next move, so a smaller lift is made that
  big and a smaller drop is left out. The head is never lower than the plan says.

### Why highest band first

Bands could be burned from the bottom up or from the top down. Top down was chosen because
then Z only ever steps down between bands, with gravity. If the map is wrong, or the Z axis has
lost steps, the error shows first as a focus error on the high ground, while the module is
still well clear of everything. The closest pass, with the head low beside higher ground, comes
last. Bottom up would start with the closest pass. `order="up"` exists for a comparison.

## The parts

| File | What it is |
|---|---|
| `octoprint_laserheightprobe/surface.py` | The height field: one object for every height source (stereo, fused stereo and points, probe or red-dot points, the stored height map), with a mask of what was measured, an upper bound where the source gives one, slope and curvature and optional smoothing. Also the laser module's underside as a profile, and `clearance(field, x, y, z)`. |
| `octoprint_laserheightprobe/surface_plan.py` | The two planners. `Follower` takes one move at a time and has the same methods as the bridge's existing emitters, so the bridge's surface mode uses it directly. `plan_bands` takes a whole job. |
| `octoprint_laserheightprobe/surface_bridge.py` | Surface mode's emitter for the LightBurn bridge: the `Follower` with a check that the map still holds and the obstacle guard, and the stored height map as a field. See [Surface mode](#surface-mode). |
| `tools/offline/surface_sim.py` | The simulator and its report, the side-by-side comparison, the scan-direction advisor and the comparison pattern. |
| `tools/offline/surface_sources.py` | The height fields the plugin does not make itself: from a stereo or fusion result, loaded from a file, and the synthetic surfaces (`--synthetic`) for the tests and the tool. |
| `tools/surface_compare.py` | The command-line tool. |

The plugin imports the first three. The files in `tools/offline` are written like the package's
modules and tested with them, but the plugin never imports them, so they are not installed
with it; the tools and the tests find them under the same name (see `tests/conftest.py`).

The module profile is the important unknown. The plugin knows one number today, `module_gap`:
how far the module's lowest point is above its focus. The default profile here is therefore a
flat plate the size of the whole module at that gap: it assumes the lowest point is everywhere
under the module. That is safe and pessimistic. The real underside (a small nozzle low down,
the body higher up) has to be measured before the profile can be made realistic; the profile
is a list of rectangles with a gap each, ready to become a setting.

### Using the tool

```
python tools/surface_compare.py --make-test-pattern pattern.gcode --at 100 100
python tools/surface_compare.py --job pattern.gcode --synthetic cylinder:r40,axis=y --band 0.3,0.5
python tools/surface_compare.py --job saved_from_lightburn.gcode --field height_field.json --gap 2
```

`--job` takes G-code saved from LightBurn or a recorded stream. `--field` takes a saved height
field, the plugin's `height_map.json`, or an `.npz` from `tools/photogrammetry.py`.
`--synthetic` makes a test surface: `plane:10deg`, `cylinder:r40,axis=y`, `dome:h10,r85`,
`step:5`. The tool prints one column per strategy and then says which way the scan lines
should run.

## What the simulator models

The simulator runs a plan through a model of the Snapmaker's motion planner, as read from the
controller's source code (Marlin 2.0 with junction deviation). The machine limits are those of
an A350 with a laser fitted: X and Y 100 mm/s and 1000 mm/s2, Z 40 mm/s and 100 mm/s2, 160,
160 and 400 steps per mm, junction deviation 0.02 mm.

Modelled:

- Positions are rounded to motor steps. A move of fewer than 6 steps is dropped into the next.
- A move's speed is its feed rate along its 3D length, lowered until no axis exceeds its
  maximum. Its acceleration is 1000 mm/s2, lowered until no axis exceeds its own. So a move
  that climbs a slope accelerates more slowly than a flat one, because Z has a tenth of the
  acceleration of X.
- The speed through the joint between two moves follows the junction-deviation rule, with the
  acceleration at the joint capped by the axes the change of direction uses.
- A move shorter than 1 mm that carries nearly straight on is held to a lower speed still
  (v2 <= length / 0.18 x acceleration). For 0.1 mm dots on flat work that is about 24 mm/s.
- A reversal is a full stop. So is the command that switches the beam on or off.
- The head never enters a move faster than it can stop within the 16 moves the firmware holds.

From these it reports the focus error along every burned millimetre, the time, the Z travel
and reversals, the clearance, and the dose error: where the head is slower than the line asked
while the power stays as written, the surface gets more energy. The clearance is looked at on every move,
burning or not, at both ends and wherever the move crosses a line of the height map's grid,
at the step-rounded positions. Beside a cliff in the map, half a motor step can move the module's
need by a few hundredths of a millimetre, so the lowest clearance reported can be that much under
the margin the planner kept on its own path.

Not modelled, and it matters:

- **None of it has been checked against the machine.** The short-move rule in particular is
  read from the source, not observed. A timed dry run (no laser) would confirm or refute it.
- The firmware compares directions in single-precision arithmetic. Two moves count as "the same
  direction" in the model when their step counts are in exactly the same ratio. The firmware
  may see a difference where the model sees none, and then it applies the short-move rule with
  the Z axis's low acceleration more often than the model does.
- The firmware stretches a move shorter than 20 ms when its queue is less than half full. The
  model assumes the queue stays full. The report counts such moves.
- Delays in the serial link and in OctoPrint, and the stalls this firmware has shown on dense
  short moves.
- The beam: its depth of focus, its shape, heat, smoke. The simulator says how far out of
  focus a burn is, not what that does to the mark.
- With `M4` the firmware scales power with speed. The model then counts no dose error at all,
  which ignores that mode's power floor.

## Results

The job is the comparison pattern (described under "A burned comparison" below): 1555 mm of
burning in about 40 x 30 mm. The surfaces are synthetic and exact. Assumptions: the default
module profile at the plugin's default gap (a flat plate 114 x 74 mm, 10 mm above focus), a
0.5 mm clearance margin, nothing taller than the object standing beside it.

Each table is the tool's own output. "Burn time / time asked" is how long the beam was on
compared with what the feed rates asked for: 1.13 means the head was slower than asked and the
surface got 13 % more energy overall. "Dose over +10 % / +25 %" is the share of the burned
length that got at least that much more.

### Ramp, 10 degrees, rising along X

`--synthetic plane:10deg`: heights 0.00 to 10.58 mm, 100 % of its grid measured.

|  | flat | follow | bands 0.3 | bands 0.5 |
|---|---|---|---|---|
| burned, mm | 1555 | 1555 | 1555 | 1555 |
| focus error rms, mm | 2.018 | 0.001 | 0.096 | 0.148 |
| focus error worst, mm | -3.526 | -0.007 | +0.224 | -0.326 |
| within 0.1/0.2/0.3/0.5 mm, % | 3/7/10/16 | 100/100/100/100 | 69/100/100/100 | 43/83/100/100 |
| dose over +10 % / +25 %, % of length | 26 / 25 | 32 / 28 | 25 / 23 | 25 / 23 |
| burn time / time asked | 1.13 | 1.36 | 1.11 | 1.11 |
| slowed with power scaled, % of length | 0 | 0 | 0 | 0 |
| Z travel, mm (beam on) | 15 (0) | 434 (245) | 20 (0) | 21 (0) |
| Z reversals | 0 | 179 | 12 | 16 |
| time, s | 95 | 124 | 221 | 172 |
|   burn / travel / hops, s | 57 / 37 / 2 | 68 / 54 / 2 | 56 / 164 / 1 | 56 / 116 / 1 |
| lines (most in one second) | 5538 (144) | 5538 (94) | 7773 (76) | 6572 (96) |
| moves under 1 mm / under 20 ms | 4662 / 4566 | 4662 / 4575 | 4172 / 4780 | 4157 / 4526 |
| lowest clearance, mm | 4.71 at X100.75 Y112 | 1.18 at X100 Y124 | 1.37 at X101.96 Y108.34 | 1.17 at X99.5 Y124 |
| burns refused, mm | 0.0 | 0.0 | 0.0 | 0.0 |
| bands / pieces |  |  | 23 / 1077 | 15 / 720 |

Scan direction: most of the burning runs along X and needs 245 mm of Z motion with the beam on; along Y it would need 32 mm: turn the scan angle (or the object) by 90 degrees.

### Ramp, 10 degrees, rising along Y

`--synthetic plane:10deg,dir=90`: heights 0.00 to 8.82 mm, 100 % of its grid measured.

|  | flat | follow | bands 0.3 | bands 0.5 |
|---|---|---|---|---|
| burned, mm | 1555 | 1555 | 1555 | 1555 |
| focus error rms, mm | 0.854 | 0.001 | 0.091 | 0.149 |
| focus error worst, mm | -2.623 | +0.005 | +0.219 | +0.315 |
| within 0.1/0.2/0.3/0.5 mm, % | 11/24/36/59 | 100/100/100/100 | 62/100/100/100 | 39/79/100/100 |
| dose over +10 % / +25 %, % of length | 26 / 25 | 26 / 25 | 25 / 24 | 25 / 24 |
| burn time / time asked | 1.13 | 1.14 | 1.11 | 1.11 |
| slowed with power scaled, % of length | 0 | 0 | 0 | 0 |
| Z travel, mm (beam on) | 14 (0) | 78 (32) | 17 (0) | 18 (0) |
| Z reversals | 0 | 29 | 13 | 14 |
| time, s | 95 | 96 | 125 | 114 |
|   burn / travel / hops, s | 57 / 37 / 2 | 57 / 38 / 2 | 56 / 68 / 1 | 56 / 57 / 1 |
| lines (most in one second) | 5538 (144) | 5538 (142) | 5217 (137) | 5077 (137) |
| moves under 1 mm / under 20 ms | 4662 / 4566 | 4662 / 4566 | 4329 / 4190 | 4255 / 4185 |
| lowest clearance, mm | 5.59 at X100.75 Y112 | 2.95 at X136 Y100 | 3.13 at X101.66 Y101.96 | 2.93 at X136 Y99.5 |
| burns refused, mm | 0.0 | 0.0 | 0.0 | 0.0 |
| bands / pieces |  |  | 17 / 271 | 11 / 236 |

Scan direction: most of the burning runs along X and needs 32 mm of Z motion with the beam on; along Y it would need 245 mm: keep it as it is.

### Cylinder, radius 40 mm, axis along Y

`--synthetic cylinder:r40,axis=y`: heights 0.00 to 13.54 mm, 100 % of its grid measured.

|  | flat | follow | bands 0.3 | bands 0.5 |
|---|---|---|---|---|
| burned, mm | 1555 | 1555 | 1555 | 1555 |
| focus error rms, mm | 1.741 | 0.015 | 0.160 | 0.177 |
| focus error worst, mm | -2.680 | -0.052 | -0.443 | -0.449 |
| within 0.1/0.2/0.3/0.5 mm, % | 3/8/10/16 | 100/100/100/100 | 38/80/97/100 | 36/68/97/100 |
| dose over +10 % / +25 %, % of length | 26 / 25 | 56 / 48 | 25 / 24 | 25 / 24 |
| burn time / time asked | 1.13 | 1.46 | 1.11 | 1.11 |
| slowed with power scaled, % of length | 0 | 0 | 0 | 0 |
| Z travel, mm (beam on) | 13 (0) | 520 (350) | 71 (0) | 31 (0) |
| Z reversals | 0 | 268 | 412 | 166 |
| time, s | 95 | 130 | 216 | 176 |
|   burn / travel / hops, s | 57 / 37 / 1 | 73 / 55 / 2 | 56 / 159 / 1 | 56 / 120 / 1 |
| lines (most in one second) | 5538 (144) | 5626 (102) | 6832 (133) | 6822 (137) |
| moves under 1 mm / under 20 ms | 4662 / 4566 | 4776 / 4692 | 4320 / 4405 | 4291 / 4558 |
| lowest clearance, mm | 7.32 at X100.75 Y112 | 4.64 at X100 Y124 | 4.71 at X140 Y99.5 | 4.71 at X140 Y99.5 |
| burns refused, mm | 0.0 | 0.0 | 0.0 | 0.0 |
| bands / pieces |  |  | 19 / 706 | 12 / 691 |

Scan direction: most of the burning runs along X and needs 350 mm of Z motion with the beam on; along Y it would need 33 mm: turn the scan angle (or the object) by 90 degrees.

### Cylinder, radius 40 mm, axis along X

`--synthetic cylinder:r40,axis=x`: heights 0.00 to 8.78 mm, 100 % of its grid measured.

|  | flat | follow | bands 0.3 | bands 0.5 |
|---|---|---|---|---|
| burned, mm | 1555 | 1555 | 1555 | 1555 |
| focus error rms, mm | 1.296 | 0.028 | 0.103 | 0.102 |
| focus error worst, mm | -1.460 | -0.051 | -0.288 | -0.315 |
| within 0.1/0.2/0.3/0.5 mm, % | 3/3/4/7 | 100/100/100/100 | 58/99/100/100 | 73/90/100/100 |
| dose over +10 % / +25 %, % of length | 26 / 25 | 27 / 26 | 25 / 24 | 25 / 24 |
| burn time / time asked | 1.13 | 1.14 | 1.11 | 1.11 |
| slowed with power scaled, % of length | 0 | 0 | 0 | 0 |
| Z travel, mm (beam on) | 11 (0) | 52 (33) | 14 (0) | 13 (0) |
| Z reversals | 0 | 45 | 11 | 5 |
| time, s | 95 | 95 | 124 | 113 |
|   burn / travel / hops, s | 57 / 37 / 1 | 57 / 37 / 1 | 56 / 68 / 1 | 56 / 56 / 1 |
| lines (most in one second) | 5538 (144) | 5543 (144) | 5197 (137) | 5080 (137) |
| moves under 1 mm / under 20 ms | 4662 / 4566 | 4662 / 4568 | 4329 / 4222 | 4259 / 4203 |
| lowest clearance, mm | 8.54 at X100.75 Y112 | 7.06 at X136 Y130 | 7.28 at X136 Y128.49 | 7.38 at X136 Y127.94 |
| burns refused, mm | 0.0 | 0.0 | 0.0 | 0.0 |
| bands / pieces |  |  | 10 / 266 | 6 / 234 |

Scan direction: most of the burning runs along X and needs 33 mm of Z motion with the beam on; along Y it would need 350 mm: keep it as it is.

### Dome, 10 mm high on an 80 mm base (sphere radius 85 mm)

`--synthetic dome:h10,r85`: heights 0.50 to 10.00 mm, 100 % of its grid measured.

|  | flat | follow | bands 0.3 | bands 0.5 |
|---|---|---|---|---|
| burned, mm | 1555 | 1555 | 1555 | 1555 |
| focus error rms, mm | 1.205 | 0.014 | 0.103 | 0.161 |
| focus error worst, mm | -1.880 | -0.046 | -0.231 | -0.309 |
| within 0.1/0.2/0.3/0.5 mm, % | 5/9/13/21 | 100/100/100/100 | 63/100/100/100 | 33/74/100/100 |
| dose over +10 % / +25 %, % of length | 26 / 25 | 31 / 28 | 25 / 24 | 25 / 24 |
| burn time / time asked | 1.13 | 1.27 | 1.11 | 1.11 |
| slowed with power scaled, % of length | 0 | 0 | 0 | 0 |
| Z travel, mm (beam on) | 12 (0) | 250 (167) | 21 (0) | 20 (0) |
| Z reversals | 0 | 279 | 144 | 96 |
| time, s | 95 | 111 | 186 | 144 |
|   burn / travel / hops, s | 57 / 37 / 1 | 64 / 46 / 1 | 56 / 129 / 1 | 56 / 87 / 1 |
| lines (most in one second) | 5538 (144) | 5538 (114) | 6587 (135) | 5761 (137) |
| moves under 1 mm / under 20 ms | 4662 / 4566 | 4662 / 4570 | 4307 / 4472 | 4252 / 4316 |
| lowest clearance, mm | 8.12 at X100.75 Y112 | 6.24 at X140 Y100 | 6.39 at X140 Y127.71 | 6.25 at X140 Y99.5 |
| burns refused, mm | 0.0 | 0.0 | 0.0 | 0.0 |
| bands / pieces |  |  | 13 / 658 | 8 / 427 |

Scan direction: the scan direction makes no real difference to the Z motion.

### By part of the pattern

Time for each part alone, with (burn time / time asked; rms focus error in mm).

**Ramp, 10 degrees, rising along X**

| part | burned, mm | flat | follow | bands 0.3 | bands 0.5 |
|---|---|---|---|---|---|
| fill | 800 | 26 s (1.00; 0.509) | 28 s (1.03; 0.001) | 76 s (1.00; 0.096) | 56 s (1.00; 0.143) |
| dither | 399 | 39 s (1.80; 0.506) | 64 s (3.15; 0.001) | 88 s (1.67; 0.099) | 68 s (1.68; 0.154) |
| hairlines | 192 | 25 s (1.00; 2.550) | 25 s (1.01; 0.001) | 37 s (1.00; 0.098) | 33 s (1.00; 0.152) |
| grid | 98 | 7 s (1.04; 0.456) | 7 s (1.07; 0.001) | 11 s (1.00; 0.085) | 10 s (1.00; 0.143) |
| circles | 66 | 5 s (1.02; 1.362) | 5 s (1.02; 0.002) | 9 s (1.00; 0.095) | 8 s (1.00; 0.156) |

**Ramp, 10 degrees, rising along Y**

| part | burned, mm | flat | follow | bands 0.3 | bands 0.5 |
|---|---|---|---|---|---|
| fill | 800 | 25 s (1.00; 0.407) | 26 s (1.00; 0.001) | 27 s (1.00; 0.087) | 27 s (1.00; 0.147) |
| dither | 399 | 39 s (1.80; 0.407) | 39 s (1.80; 0.001) | 39 s (1.69; 0.087) | 38 s (1.69; 0.146) |
| hairlines | 192 | 25 s (1.00; 1.771) | 25 s (1.01; 0.000) | 35 s (1.00; 0.104) | 31 s (1.00; 0.154) |
| grid | 98 | 7 s (1.04; 0.557) | 7 s (1.06; 0.001) | 11 s (1.00; 0.092) | 9 s (1.00; 0.150) |
| circles | 66 | 5 s (1.02; 0.511) | 5 s (1.04; 0.001) | 9 s (1.00; 0.109) | 8 s (1.00; 0.159) |

**Cylinder, radius 40 mm, axis along Y**

| part | burned, mm | flat | follow | bands 0.3 | bands 0.5 |
|---|---|---|---|---|---|
| fill | 800 | 25 s (1.00; 1.034) | 40 s (1.45; 0.014) | 107 s (1.00; 0.176) | 87 s (1.00; 0.170) |
| dither | 399 | 38 s (1.80; 0.162) | 58 s (2.91; 0.014) | 47 s (1.69; 0.146) | 37 s (1.69; 0.212) |
| hairlines | 192 | 24 s (1.00; 1.875) | 25 s (1.01; 0.012) | 40 s (1.00; 0.133) | 38 s (1.00; 0.139) |
| grid | 98 | 6 s (1.04; 0.688) | 7 s (1.09; 0.009) | 11 s (1.00; 0.129) | 10 s (1.00; 0.145) |
| circles | 66 | 4 s (1.02; 1.944) | 5 s (1.11; 0.029) | 9 s (1.00; 0.140) | 8 s (1.00; 0.174) |

**Cylinder, radius 40 mm, axis along X**

| part | burned, mm | flat | follow | bands 0.3 | bands 0.5 |
|---|---|---|---|---|---|
| fill | 800 | 25 s (1.00; 0.108) | 25 s (1.00; 0.030) | 27 s (1.00; 0.099) | 26 s (1.00; 0.094) |
| dither | 399 | 38 s (1.80; 0.109) | 38 s (1.80; 0.031) | 38 s (1.69; 0.099) | 37 s (1.69; 0.096) |
| hairlines | 192 | 24 s (1.00; 0.770) | 24 s (1.01; 0.009) | 38 s (1.00; 0.122) | 34 s (1.00; 0.117) |
| grid | 98 | 6 s (1.04; 0.235) | 6 s (1.05; 0.016) | 9 s (1.00; 0.105) | 7 s (1.00; 0.105) |
| circles | 66 | 4 s (1.02; 0.759) | 5 s (1.11; 0.028) | 12 s (1.00; 0.109) | 9 s (1.00; 0.154) |

**Dome, 10 mm high on an 80 mm base (sphere radius 85 mm)**

| part | burned, mm | flat | follow | bands 0.3 | bands 0.5 |
|---|---|---|---|---|---|
| fill | 800 | 25 s (1.00; 0.471) | 27 s (1.03; 0.007) | 67 s (1.00; 0.100) | 55 s (1.00; 0.157) |
| dither | 399 | 38 s (1.80; 0.109) | 52 s (2.61; 0.021) | 54 s (1.69; 0.111) | 37 s (1.69; 0.172) |
| hairlines | 192 | 24 s (1.00; 0.843) | 25 s (1.01; 0.013) | 47 s (1.00; 0.100) | 38 s (1.00; 0.163) |
| grid | 98 | 6 s (1.04; 0.343) | 6 s (1.05; 0.008) | 10 s (1.00; 0.098) | 9 s (1.00; 0.144) |
| circles | 66 | 4 s (1.02; 0.819) | 4 s (1.03; 0.028) | 9 s (1.00; 0.095) | 7 s (1.00; 0.157) |

On the ramp rising along Y and on the cylinder with its axis along X the scan lines run along
the contours. Follow then costs the same time as flat for every part, and bands cost about the
same as flat for the two rasters.

### A fast fill along the slope

The fill alone at 6000 mm/min, where the Z axis's limits are reached. The module profile here
is a small pad, so that the 30 degree ramp can be scored at all.

**Ramp, 10 degrees, rising along X**

|  | flat | follow | bands 0.3 | bands 0.5 |
|---|---|---|---|---|
| focus error rms, mm | 0.509 | 0.001 | 0.096 | 0.143 |
| focus error worst, mm | -0.860 | -0.001 | +0.180 | -0.280 |
| dose over +10 % / +25 %, % of length | 32 / 14 | 95 / 63 | 0 / 0 | 0 / 0 |
| burn time / time asked | 1.09 | 1.38 | 1.00 | 1.00 |
| slowed with power scaled, % of length | 0 | 0 | 0 | 0 |
| Z reversals | 0 | 80 | 0 | 0 |
| time, s | 22 | 27 | 120 | 83 |
| moves under 1 mm / under 20 ms | 79 / 79 | 79 / 79 | 0 / 954 | 0 / 396 |
| bands / pieces |  |  | 6 / 480 | 4 / 320 |

**Ramp, 30 degrees, rising along X**

|  | flat | follow | bands 0.3 | bands 0.5 |
|---|---|---|---|---|
| focus error rms, mm | 1.666 | 0.001 | 0.224 | 0.331 |
| focus error worst, mm | +2.815 | +0.001 | +0.544 | +0.693 |
| dose over +10 % / +25 %, % of length | 32 / 14 | 100 / 100 | 0 / 0 | 0 / 0 |
| burn time / time asked | 1.09 | 1.73 | 1.03 | 1.02 |
| slowed with power scaled, % of length | 0 | 100 (to 69 %) | 0 | 0 |
| Z reversals | 0 | 80 | 942 | 643 |
| time, s | 23 | 50 | 344 | 253 |
| moves under 1 mm / under 20 ms | 79 / 79 | 79 / 79 | 0 / 924 | 0 / 512 |
| bands / pieces |  |  | 14 / 628 | 10 / 440 |

**Cylinder, radius 40 mm, axis along Y**

|  | flat | follow | bands 0.3 | bands 0.5 |
|---|---|---|---|---|
| focus error rms, mm | 1.034 | 0.013 | 0.176 | 0.170 |
| focus error worst, mm | -1.708 | -0.019 | -0.443 | -0.340 |
| dose over +10 % / +25 %, % of length | 32 / 14 | 55 / 37 | 0 / 0 | 0 / 0 |
| burn time / time asked | 1.09 | 1.28 | 1.00 | 1.00 |
| slowed with power scaled, % of length | 0 | 100 (to 50 %) | 0 | 0 |
| Z reversals | 0 | 80 | 318 | 156 |
| time, s | 21 | 41 | 183 | 143 |
| moves under 1 mm / under 20 ms | 79 / 79 | 159 / 239 | 0 / 676 | 0 / 914 |
| bands / pieces |  |  | 8 / 480 | 7 / 520 |

### Clearance

Millimetres of burn refused, of 1555, for follow / bands 0.3, by module profile:

| surface | plate, 10 mm (the default) | nozzle of radius 5 mm at 2 mm, body at 10 mm | plate, 2 mm |
|---|---|---|---|
| Ramp, 10 degrees, rising along X | 0 / 0 | 0 / 0 | 1555 / 1555 |
| Ramp, 10 degrees, rising along Y | 0 / 0 | 0 / 0 | 1555 / 1555 |
| Cylinder, radius 40 mm, axis along Y | 0 / 0 | 625 / 607 | 848 / 792 |
| Cylinder, radius 40 mm, axis along X | 0 / 0 | 36 / 37 | 100 / 95 |
| Dome, 10 mm high on an 80 mm base (sphere radius 85 mm) | 0 / 0 | 36 / 43 | 452 / 274 |

The nozzle profile is an assumption for illustration (a 5 mm radius at 2 mm, the rest of the
module at 10 mm), not a measurement.

## What the numbers say

**Focus.** Follow keeps every burn within about 0.05 mm of focus on all five surfaces (its
bound is 0.02 mm of chord error plus the 0.05 mm dead band). Bands at 0.3 mm give an rms error
of 0.09 to 0.16 mm and a worst case of 0.2 to 0.45 mm; at 0.5 mm, 0.10 to 0.18 mm rms and 0.3
to 0.45 mm worst. The worst cases are on steep ground. Where a 0.3 mm band is narrower than the
shortest piece allowed (1 mm; that is any slope above 17 degrees), pieces have to span more
than one band, and thinner bands stop helping: on the cylinder's flanks 0.3 mm bands are no
better than 0.5 mm ones. The flat baseline is 0.9 to 2 mm out (rms) and 1.5 to 3.5 mm at worst.

**Time.** Follow takes 0 to 37 % longer than flat on this pattern. Bands take 30 to 130 %
longer at 0.3 mm and 20 to 85 % longer at 0.5 mm. For a fill at 6000 mm/min along the slope the
gap is much wider: bands take 4 to 15 times as long as flat, follow 1.2 to 2.2 times.

**Line rate.** The busiest second holds about 140 lines in every strategy, flat included:
that is the dithered patch, at about half of what the serial link can carry. Follow's knots add
almost nothing to it. Bands at 6000 mm/min make hundreds of moves shorter than 20 ms (pieces a
millimetre or two long at 100 mm/s), which is the kind of stream this firmware has stalled on.

**Vector work.** Follow wins plainly. It costs almost no time, is in focus to a few
hundredths, and burns each path in one go. Bands cost 30 to 100 % more time for the hairlines
and the grid and two to three times as much for the small circles, and they cut every path
where it crosses a band edge.

**Rasters whose lines run along the contours.** The two are nearly the same job: Z only moves
between lines. Follow is in focus and costs nothing. The advisor in the tool reports this case,
and turning the scan angle (or the object) to reach it is worth more than either strategy.

**Rasters whose lines run up and down the slope.** Here the model finds a cost in follow that
bands do not have, and it is the main thing to measure before choosing.

- *Line ends.* A move that climbs accelerates more slowly, because Z's acceleration limits it.
  LightBurn's overscan is sized for flat work. On the 10 degree ramp about half a millimetre at
  each end of each 10 mm fill line is burned below speed (11 % of the fill's length gets over
  10 % more energy); on the cylinder's flanks, at 25 to 35 degrees, it is more than half the
  length. Bands do not show this, because each piece gets a run-in long enough for its own
  speed.
- *Dithered dots.* If the firmware holds short moves back as its source reads, 0.1 mm dots at
  3000 mm/min already run at about half speed on flat work (burn time 1.8 times what was
  asked). Followed up a 10 degree slope they take 3.15 times what was asked, because Z shares
  every move and Z's acceleration is a tenth of X's; on the cylinder 2.9 times, on the dome
  2.6. In a band they run as on flat work.
- At 6000 mm/min on a slope the lines of this pattern (10 mm) never reach speed at all when
  followed.

The planner's own slowing (with power scaled) does what it should: it was needed only in the
6000 mm/min fill, on the cylinder (to 50 %, the curvature limit) and on the 30 degree ramp (to
69 %, the Z speed limit). It cannot fix the three effects above, because they happen while the
head is accelerating inside a move.

Two things would fix them for follow, and neither is proven: `M4`, where the firmware scales
power with speed (the model then shows no dose error, and the lost time remains); and more
overscan set in LightBurn for the line ends.

**Clearance decides what can be engraved at all, for both strategies alike.** With the
whole module assumed to be 2 mm above focus (a plate), neither strategy can burn anything on a
10 degree ramp. With a small nozzle at 2 mm instead, the ramps are fine, the dome and the
cylinder lying along X lose 2 to 3 % of the pattern at their steepest, and the cylinder lying
along Y loses 40 %: its flanks beyond about 17 degrees cannot be reached. The real shape of the
module's underside is the number that matters most, and it is not measured.

**So:** on these numbers follow is the better default: it is far closer to focus, faster, the
only one that works from LightBurn's Start button, and for vector work and contour-wise rasters
it has no drawback the model can find. The case for bands is narrower than "no Z motion while
burning": it is rasters along a slope, where follow's dose error at line ends and on dithered
dots is real in the model and bands avoid it at the price of time and of focus on steep ground.

What this does not settle:

- The laser's depth of focus is not known. If 0.5 mm out of focus makes no visible difference,
  bands of 1 mm would be few and quick, and the focus columns above would matter much less. If
  0.2 mm is visible, 0.3 mm bands are not good enough on steep ground.
- How the Z axis behaves through hundreds or thousands of reversals in a job (follow reverses
  Z once or twice per scan line) is not known: lost steps, wear, sideways shake of the head.
- The dose results rest on a reading of the firmware that has not been timed on the machine.
- Seams where two pieces of one line meet, burned minutes apart, are not modelled at all. They
  count against bands.

## A burned comparison

The simulator can be checked, and the open questions answered, in this order. The first two
steps need no burn on a slope.

1. **A focus ladder** on flat card: lines burned from 2 mm below focus to 2 mm above in 0.25 mm
   steps, photographed close up. This gives the depth of focus, and with it the band thickness
   worth comparing.
2. **Timed dry runs** (beam off) of the pattern's parts, flat and on a synthetic ramp: the
   simulator's times against the machine's. This tests the short-move rule and the slope
   acceleration that the dose results depend on.
3. **The burns.**

Objects:

- A ramp: a flat board propped at 10 degrees with card taped on, burned once with the slope
  along X and once along Y.
- A cylinder: a tube about 80 mm across lying on the bed with card wrapped round it, its axis
  along Y (the hard direction: X scan lines run up and down it).
- A flat piece of the same card beside each, as the reference.

Pattern (`tools/surface_compare.py --make-test-pattern`, about 40 x 30 mm, placed to span the
slope):

- hairlines along X and along Y at 300, 900 and 1500 mm/min;
- a fill at half power and a dithered patch, both 10 x 8 mm at 3000 mm/min with 0.1 mm line
  spacing, with their line ends on the slope;
- a grid of lines 2 mm apart, which crosses every band edge;
- three circles.

Burns, with the same file, power and card: the flat reference; follow; follow with `M4`; bands
at 0.5 mm; bands at the thickness the focus ladder suggests. Neither strategy gets its power
raised for the slope.

To measure:

- Time: the simulator's figure against the clock.
- Line width along each hairline, from close-up photos.
- Darkness of the fill and of the dithered patch along the slope, and at the edges where the
  lines start and end (the acceleration zone).
- Seams: offset and darkness where the grid and the fill cross band edges; any stripe at the
  knot spacing in the followed burns.
- Z before and after each job, on a fixed mark, to catch lost steps.

Before any of it: measure the module's underside, and run each job dry first.

## Surface mode

The follow strategy, live: a LightBurn job from the flat device burns on the measured surface,
the bridge writing the head's Z on every move from the height map. **New and not yet tried on a
machine.** It is refused until "Surface mode" is switched on in the settings (Probe: heights,
`surface_mode_enabled`).

### How to use it

1. Measure the object: a height map from the red dot or from the probe results (Surface tab,
   Make a map), after the last home and with what is on the bed set as it is now.
2. If that map is loaded into the printer (Load into the printer), press Restore print mesh:
   surface mode writes Z itself, and the firmware's mesh must not lift the head as well.
3. Surface tab: **Dry run** (surface mode with every burn at power 0, raised by the lift given:
   every Z that many mm higher, 0 to 50) or **Follow this map (surface mode)**. The API is
   `{"command": "bridge_mode", "mode": "surface", "dry_run": true, "lift": 20}`; a lift without a
   dry run is refused.
4. In LightBurn use the flat device (`(lhp head=10W mode=flat)`), or a copy whose marker says
   `mode=surface`. Frame, then Start. Arm the laser as for flat mode, only after a dry run.

The Burn pane and the status strip say "Surface mode: following the height map (n x m points,
built hh:mm)", with the focus on the map's lowest point and where it came from.

### What it does

- The field is the map's own points (probe or red dot), flat triangles between them, in
  LightBurn mm: heights above the map's lowest point. The focus there is that point's Z plus the
  fitted module's focus offset, so a module fitted after the map was made focuses with its own
  offset. The map's Z is the machine's own, so what is on the bed is already in it.
- The `Follower` plans every move: Z at knots 1 to 2.5 mm apart along each straight run, the feed
  for the 3D length, feed and power lowered together where Z cannot keep up, travel that goes up
  over what it cannot clear and never comes down over unmeasured ground.
- The module is the flat plate at Module gap (`module_gap`) under its whole outline until its
  underside is measured. Unmeasured ground is taken as no taller than the tallest measured point;
  anything taller beside the work belongs on the obstacle list.
- The obstacle list (Camera tab) still applies, with the module's real height on each line: a
  travel that would pass over an obstacle too low goes up over it, a burn or a beam-off feed that
  would is refused. The obstacle a red-dot map recorded for its own object is the surface itself
  and is not counted.
- Entering the mode switches the printer's bed levelling off (`M420 S0`) and checks it. Leaving
  the mode leaves it off, which is what flat mode without a loaded map expects; Load into the
  printer turns it on again for the path where the printer follows the map.
- Stop, Disarm, the door and the link guard end a surface job exactly as a flat one; after any
  stop, or after the plugin has moved the head (a red-dot reading, a photo), the next move starts
  with the preamble and goes up before it goes across. Dry run checks, refuses and times every
  burn as a burn and writes it at power 0.

### What is refused

When the mode is set: the setting off; no height map; the map loaded into the printer's mesh; no
home since the printer connected; a map made before the last home; a map made with something
else on the bed (`platform_height` changed since); the rotary plugged in; a focus outside the Z
travel; the usual flat-mode checks (work origin, module, beam offset, toolhead).

During a job, each ends the job in the bridge's alarm (stop, beam off, LightBurn told why, Stop
in LightBurn clears it): a burn over ground the map does not cover (the place is named); a burn
where the module would come within 0.5 mm of the surface beside it; a burn too steep or too
sharply bent to follow at a tenth of its speed; a move outside the work area; a move over an
obstacle; and any move once the map no longer holds: replaced by a new map, the machine homed
since it was made, the printer reconnected, or the map loaded into the printer's mesh.

### First trial on the machine

Attended, door shut, laser NOT armed. Motion only: the laser stays off throughout, and every
pass is a dry run (power 0 on every line). Start high and come down in steps.

1. Put the object on the bed, home (G28), then make the height map with the red dot (Surface
   tab). Mark two or three spots on the object and read each with the red dot (Camera tab, Height
   from the red dot); write the heights down.
2. Set Module gap to the real gap if a nozzle is fitted (about 2 mm with an air-assist nozzle). Mark
   anything taller than the object near it as an obstacle. If the map is loaded into the printer,
   press Restore print mesh.
3. Switch Surface mode on in the settings.
4. Surface tab: Dry run, raised 20 mm. In LightBurn (flat device) Frame, then Start a small job
   over the object: a few lines across its slope. The head must go up first, across, and come
   down only over the object; along the lines it must rise and fall with the surface, 20 mm
   above where it will burn. Keep a hand on Stop.
5. The same dry run raised 5 mm, then raised 0 (Dry run with the lift at 0). At 0 the module's
   underside passes Module gap above the surface: watch that gap all the way, and press Stop at
   once if it closes.
6. Read the marked spots with the red dot again: each should agree with step 1 within the red
   dot's accuracy (about 0.3 to 0.6 mm). A difference means the object moved or Z lost steps:
   make the map again and repeat from step 4.
7. Only after that, a burn: on card, with the pattern of [A burned comparison](#a-burned-comparison),
   with its own dry run at 0 first.

### For the code

`surface_plan.Follower(Setup(field, focus_z, profile, offset, bounds))` has `preamble()`,
`emit(move)`, `end()`, `laser_off()`, `forget()`, `shift()`, `prev`, `armed` and `start_z`, as
the flat and rotary emitters have, and `dry_run`. `surface_bridge.SurfaceEmitter` adds the
map check and the obstacle guard; `grbl_bridge.SurfaceContext` is flat mode's context with that
emitter; `_surface_context` in the plugin builds it. A refusal is a `TranslateError`, which the
bridge turns into its alarm. `surface_sim.simulate_lines()` scores the lines an emitter wrote, so
the live mode's own output can be checked by the same simulator before it is ever sent.
