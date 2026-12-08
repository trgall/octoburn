# Calibration plan

Status: draft, 2026-12-01. Fork-only planning document; nothing here is implemented yet and no
code was changed to write it. Machine: Snapmaker 2.0 A350, 10W laser module with head camera,
touchscreen, quick-change kit, no touch probe.

Every statement is tagged where it matters:

- **[M]** measured on this machine (results in `PLAN.md` or the burn checks of 2026-11-30 / 12-01);
- **[U]** measured on the upstream author's machine (README, code comments), not here;
- **[I]** inferred by reasoning from the model or the code;
- **[A]** assumed, or a manufacturer or textbook figure; an estimate until measured.

## 1. Summary

1. Almost everything the owner wants is a **closed-loop** quantity: the camera and the beam ride on
   the same carriage, the camera's millimetres are defined by head moves, and the burn is made by
   head moves. Errors that are common to both (axis scale, XY squareness, a leaning Z axis, where
   the bed plate sits) cancel when a burn is placed from a photo. They only matter for **absolute**
   size and shape in true millimetres, and only a physical standard (a ruler) can measure those.
2. The **mandatory minimum** for "photo background + one height measurement, burn within 2 mm on
   paper and in focus" is seven things: homed with no work origin; bed focus Z; the module's
   lowest-point gap (safety, not accuracy); a fitted camera model (scale, aspect, yaw, principal
   point, camera height); the camera-to-beam offset; a height reading that is anchored to the bed;
   and the height being inside the camera model's calibrated range. Backlash, lens distortion,
   squareness, bed shape, spot size and all printed-sheet errors can stay at neutral defaults for
   this tier.
3. **Normal tier, about 0.5 mm**: add lens distortion and skew (already fitted [M]), a resolved
   backlash figure, the bed plane, photos from Z 150 or lower, and a height good to 0.3 mm.
4. **Best achievable**: about 0.2 mm absolute placement (95 % within about 0.4 mm) on paper;
   camera repeatability about 0.05 mm; local placement near a marker about 0.1 to 0.15 mm.
   **0.1 mm absolute is not realistic**; 0.1 mm repeatability of a camera reading is.
5. Calibration is done by **test burns photographed by the head camera**. Manual measurement is
   needed in exactly two places: the lowest-point gap (a card under the nozzle; a safety value no
   photo can give) and absolute scale (a steel ruler laid on the bed and photographed; the camera
   reads it, nobody reads a caliper).
6. **Backlash is unresolved** on this machine. Three burn checks gave an X split of 0.37, 0.54 and
   about 0.4 mm between two groups of crosses, the last with the compensation setting at 0 [M].
   Step 3 of the procedure is a burn pattern built to isolate it.
7. After a tool-head or bed quick-change the camera-to-beam relation mostly survives [I]; a
   10-minute check (one small burn, two photos) decides whether anything must be redone.

## 2. Terms

- **Head position (H)**: machine X, Y, Z as the firmware reports them (`M114`), homed, with no work
  origin active.
- **Beam frame (B)**: for a point on the bed, the head X, Y that puts the beam on it
  (`camera_model.py`). LightBurn millimetres are B minus the bridge offset `o`.
- **Bed focus Z**: the head Z at which the beam is in focus on the bare bed. 37.7 on this machine [M].
- **Lowest-point gap**: the distance from the lowest part of the module (the air-assist nozzle) to
  the focal plane. The code assumes 10 mm; on this machine it is only a few millimetres [M, not yet
  a number].
- **Camera model**: `f` (focal length, px), `aspect` (pixels are not square), `cx, cy` (principal
  point: where the lens axis meets the sensor), `k1, k2` (radial lens distortion), `rvec` (mounting
  tilt and yaw), `skew` (shear), `e` (camera height relative to head Z), `t` (camera position
  relative to the beam, in X and Y).
- **Backlash (lost motion)**: when an axis reverses, the first part of the move takes up slack and
  the head does not move. The head then sits short of the commanded position by a fixed amount.
- **Squareness**: the angle between two axes minus 90 degrees.
- **Kerf**: the width of material a burned line removes or marks. It depends on the spot size,
  power, speed, focus and the material.
- **Confounded**: two parameters are confounded when the available observations cannot tell a
  change in one from a change in the other. A confounding is broken by adding an observation in
  which they act differently.
- **RMS / SD**: root-mean-square error and standard deviation. Budgets below add independent
  errors as root-sum-of-squares (RSS); "95 %" is taken as twice the RSS.

## 3. The chain from input to burn

There are three inputs and one output.

```
(a) pixel in a photo ──camera model + head pose at the photo + assumed surface height──▶ B-frame mm
(b) point on a printed sheet (paper mm) ──affine fitted to the sheet's markers, seen by (a)──▶ B-frame mm
(c) LightBurn mm ──+ bridge offset o──▶ B-frame mm
B-frame mm ──bridge: head X, Y (+ backlash term), head Z = bed focus Z + bed shape + material height──▶
        where the beam lands (head + true beam offset - lost motion + beam tilt x defocus)
        and whether it is in focus (true surface height against commanded Z)
```

Three properties of this chain decide what needs calibrating.

**Closed loop [I].** The camera model's scale is fitted from head moves (`calib_solve.py`,
`sheet_calib.py`: the printed target's scale is a free parameter), so a camera millimetre *is* a
machine millimetre, whatever the machine's true scale. A burn positioned from a photo is made in
the same machine millimetres. Axis scale error and XY non-squareness therefore cancel for
placement, and remain only as errors of absolute size and shape.

**A leaning Z axis cancels too [I].** If Z travel leans by a small angle `a`, the camera fit over
several heights absorbs it into the principal point, and the camera then reads a point at height
`h` as displaced by `-a*h`. Burning at height `h` raises the head by `h`, which displaces the beam
by `+a*h`. The two cancel. So XZ and YZ squareness need no parameter for photo-placed burns; they
are checked, not modelled (step 9). This is algebra on the model, not yet a measurement.

**Height enters XY through parallax.** A point seen at horizontal distance `r` from the spot under
the camera, from a camera `Hc` above it, moves by `dh * r / Hc` in the photo when its assumed
height is wrong by `dh`. On this machine `Hc = Z - 10.7 - h` [M: fitted `e` = -10.70]. A photo
covers about `1.25 Hc` by `1.66 Hc`, so `r / Hc` is 0 under the camera, about 0.5 at mid-field and
up to 1.0 in the corners. **One millimetre of height error is up to one millimetre of XY error at
the edge of a photo.** This is why the height measurement matters for XY as well as for focus.

Pixel scale on this machine [M, from the fitted f 820.3, aspect 0.937]:

| Head Z | Camera above bed | mm per px (X / Y) | Photo covers |
|---|---|---|---|
| 330 | 319 | 0.39 / 0.42 | 398 x 531 mm |
| 200 | 189 | 0.23 / 0.25 | 236 x 315 mm |
| 150 | 139 | 0.17 / 0.18 | 174 x 232 mm |
| 110 | 99 | 0.12 / 0.13 | 124 x 165 mm |
| 60 | 49 | 0.060 / 0.064 | 62 x 82 mm |

## 4. Error model

"Where today" names the setting, file or constant that holds the value now; "none" means the
value does not exist in the code. Status is for this machine.

### 4.1 Motion (machine)

| # | Error | Parameter, unit | Enters the chain | Where today | Status |
|---|---|---|---|---|---|
| A1 | Axis scale (steps/mm wrong, screw pitch error) | `sx, sy, sz`, ratio true/commanded | Absolute size only (closed loop). `sz` also scales every height difference: 0.1 % of a 50 mm object is 0.05 mm | Firmware `M92`; the plugin only reads it | Not measured. [A] lead-screw pitch error is typically under 0.1 % |
| A2 | Backlash | `bx, by`, mm, plus a reference arrival direction | A point reached from the "wrong" side lands short by `b`. Affects burns directly, photos only if the approach varies | `bridge_backlash_x` (X only; default 0.52 [U]); photos always arrive moving +X, +Y (`closeup_approach_mm`) | **Unresolved**, see 4.6 |
| A3 | Z backlash | `bz`, mm | Focus only | none | Not measured; [A] small because gravity preloads the Z screws; avoid by always arriving at focus moving down |
| A4 | XY squareness | `gxy`, mm/mm (radians) | Absolute shape only. To the translating camera it is identical to sensor shear | `CameraModel.skew` | Sum of machine and sensor shear fitted: 0.0031 to 0.0034 (about 0.2 degrees) [M]. Split unknown |
| A5 | XZ, YZ squareness | `gxz, gyz`, mm/mm | Cancels for photo-placed burns [I]. Shifts LightBurn-absolute positions on tall objects by `g*h` | none (absorbed into `cx, cy`, `rvec`) | Not separately measurable with a translating camera; checked in step 9 |
| A6 | Straightness, sag, twist of the gantry | height and XY error as a function of X, Y | Height part is indistinguishable from bed shape and is absorbed by B2. XY part is ignored | none | Not worth a parameter. The residual pattern of the camera fit over the whole bed is the check |
| A7 | Homing repeatability | mm per axis | Shifts everything stored in machine coordinates between homes; cancels within one homing | `_homed` guard: no mode until a `G28` since connecting | 0.04 mm in XY [U]; not measured here |
| A8 | Bed plate position on its carriage | mm in X, Y | Only things remembered across a re-clamp: fixtures, stored LightBurn positions, the fixed USB camera | none | 0.7 mm shift seen once [U] |
| A9 | Work origin left active | mm, all axes | Shifts every non-`G53` move, including Z | `_work_offset()`; modes refused while one is active; bridge burns in `G53` | Handled. The touchscreen re-applies its saved origin after its own Home and after a thickness measurement [M] |

### 4.2 Bed and height

| # | Error | Parameter, unit | Enters the chain | Where today | Status |
|---|---|---|---|---|---|
| B1 | Bed focus height | `bed_focus_z`, mm (head Z) | Focus, directly | `flat_bed_z` + module `focus_offset` (a probe trigger height plus an offset) | 37.7 [M]. Stored as 31.95 + 5.75 because there is no probe here; the split is fictitious |
| B2 | Bed tilt and shape | plane `gx, gy` (mm/mm) at tier 2; height map at tier 3 | Focus across the bed; XY by parallax | `sheet_calib` fits `gx, gy` and discards them after the fit; `height_map.json` (probe or red dot); firmware mesh | Paper slope -0.24 / +0.38 mm per 100 mm by the thickness sensor, -0.23 / +0.33 by photos [M]: about 1 mm across the bed. 0.25 mm SD left about the plane [M] |
| B3 | Lowest-point gap | `focus_gap`, mm, per module | **Safety**: how far anything may stand above the focal plane before the module hits it | Constant `calibration.FOCAL_10W = 10.0`, used by `hood_touch_z()` and `_active_obstacles()`. A setting `map_focus_gap` existed but only fed the height-map warning (since merged into the `module_gap` setting, which `hood_touch_z()`, `_active_obstacles()` and the warning all read) | **Wrong on this machine in the unsafe direction** [M]: assumed 10 mm, really a few mm |
| B4 | Material height | `h`, mm, per job | Focus directly; XY by parallax | `flat_focus_height`, API `height`, Probe here, red dot, stereo | Per-job measurement, see B5 to B7 |
| B5 | Touchscreen thickness sensor: zero | offset, mm, per run | Adds to `h` | none (`fusion.fuse` anchors it offline) | 0.14 and 0.24 mm in two runs; drifts up to 0.6 mm between runs; 0.05 mm repeat in place, 0.1 to 0.16 after a move [M] |
| B6 | Thickness sensor: where the dot lands | offset `(dx, dy)` at bed level plus a slope per mm of height (the ray leaves about 30 degrees off vertical, so the landing point moves about 0.58 mm per mm of height [I]) | The reading belongs to a different spot than assumed: matters at edges and on slopes | none (`--dot-offset` in the offline tool) | head + (-3, -1) +-2 mm, found on an 11 mm object [M]; the slope is not measured |
| B7 | Thickness sensor: failures | none (reject rule) | A bad reading used as a height | none for this sensor | No reading on edges and polished stone; about -75 mm past the bed [M]. Must be rejected, never read as low |
| B8 | Octoburn's own red-dot gauge | `DotModel` a, b, c, row line, ray | Adds to `h` | `closeup/dot_model.json` (`redot.py`) | Not calibrated here. 0.3 to 0.6 mm [U] |
| B9 | Stereo height | height grid, zero = the calibration sheet's plane | Adds to `h`; tilt of the reference plane becomes a tilt of every map | `tools/offline/stereo.py` (offline) | 0.15 mm SD on paper; granite 9.89 mm against 9.8 to 10.0, with an unexplained 1.4 mm tilt across the tile [M] |
| B10 | Material not flat (curl, lifted paper) | none (clamp it, or map it) | Focus and parallax, locally | none | [A] loose paper lifts 0.5 to 1 mm |

### 4.3 Camera

| # | Error | Parameter | Enters the chain | Where today | Status |
|---|---|---|---|---|---|
| C1 | Scale and camera height | `f` (px), `e` (mm) | mm per px = `(Z + e - h) / f` | `camera_model.json`; nominal default f 814, e 5 [U] | f 820.3, e -10.70 [M]. The nominal `e` is wrong here by 15.7 mm: 11 % scale error at Z 150 |
| C2 | Non-square pixels | `aspect` | Y scale of the photo | same; class default 1.0 | 0.937 [M] |
| C3 | Principal point | `cx, cy`, px | Parallax centre; absorbs Z lean | same | (521.7, 631.8) [M] |
| C4 | Lens distortion | `k1, k2` | Up to about 0.3 mm at the photo's edge from Z 150 if ignored [I] | same; default 0 | -0.018, 0.024 [M] |
| C5 | Mounting yaw | `rvec[2]`, rad | Rotates the photo: 1.87 degrees is 3.3 mm at 100 mm from centre | same; default 0 | 1.87 degrees [M] |
| C6 | Mounting tilt | `rvec[0..1]`, rad | Keystone; nearly identical to a principal-point shift | same, with a 1 degree prior (`TILT_PRIOR`) | Fitted [M]; confounded with C3 by design |
| C7 | Shear | `skew` | See A4 | same (fork addition) | 0.0031 to 0.0034 [M] |
| C8 | Camera to beam | `t = (tx, ty)`, mm | Shifts every photo-placed burn | same; set by `calib_solve.solve_tie`, which also sets `o_burn` | About (-59.1 to -59.3, -1.3) [M]; repeatable to 0.05 mm between photo heights; X uncertain by the backlash question (4.6) |
| C9 | Valid height range | `z_range` | Outside it the model extrapolates | same | Fitted from Z 110 to 200 [M]; used at Z 330 with 0.47 mm RMS on markers [M] |
| C10 | Bed reference of the model | `bed_ref`, `surface_ref` | `d_bed` shifts the camera height when the bed height setting changes | same | Tied to B1 |
| C11 | Detection noise | none (a floor) | Every feature read from a photo | n/a | ArUco page fits 0.12 to 0.15 mm RMS from Z 150, 0.47 from Z 330 [M]; includes print and paper error |

### 4.4 Beam

| # | Error | Parameter, unit | Enters the chain | Where today | Status |
|---|---|---|---|---|---|
| D1 | LightBurn origin to head | `o`, mm | Absolute LightBurn positions only (not photo-placed burns) | `bridge_offset_x/y` + module `dx, dy` | (5.6, 5.7) [M] |
| D2 | Focal distance below the head | part of B1 | Focus | B1 | In B1 |
| D3 | Depth of focus | window, mm | How much focus error is tolerable | none | "About +-1 mm", "2 to 3 mm useful" [U]; not measured here |
| D4 | Spot size | `spot_x, spot_y`, mm | Line width differs between lines along X and along Y (the 10W spot is rectangular) | none | [A] manufacturer's figure about 0.05 x 0.2 mm; which side lies along X is not measured |
| D5 | Kerf | `kerf_x, kerf_y`, mm, per material and setting | Cut parts come out small by the kerf; a line's edge is half a kerf from its centre | LightBurn's own kerf offset (one number per layer) | Not measured |
| D6 | Beam tilt | `(bx', by')`, mm/mm | XY shift = tilt x defocus only. In focus it is part of `t` | none | Not measured; 1 degree x 1 mm defocus = 0.02 mm, negligible unless burning deliberately out of focus |
| D7 | On/off timing lag | mm per (mm/s), per direction | Line ends shift with speed and direction; looks like backlash that grows with speed | LightBurn's scanning-offset table | Not measured; separated from backlash in step 3 |

### 4.5 Printed sheets, and time

| # | Error | Parameter | Enters the chain | Where today | Status |
|---|---|---|---|---|---|
| P1 | Printer uniform scale | `p` | Paper mm to machine mm | netcut `register.py` report (`scale_x`, `scale_y`); `calib_solve` board scale `s` | Page read as 0.9986 to 0.9992 by the camera [M]: that is printer scale divided by machine scale |
| P2 | Per-axis stretch | `px, py` | same | netcut `printer_profile.json` (pre-scales the PDF); affine fit absorbs the rest | One axis 0.65 % long by hand measurement [M]; partly corrected in the PDF |
| P3 | Shear (paper feeds skewed) | `pg`, mm/mm | same | netcut affine fit (`shear` in `decompose`) | Not measured |
| P4 | Non-linear print error (feed banding, varying along the page) | none | Residual of the affine fit | netcut `rms_residual_mm` | Bounded by the 0.12 mm RMS marker fits [M] |
| P5 | Paper not flat | see B10 | Parallax and focus | none | [A] |
| P6 | Humidity and heat | scale change over hours | Paper mm drift after printing and after photographing | none | [A] paper moves about 0.1 % for a large humidity swing, more across the grain: 0.2 mm over 200 mm. The 0.06 % spread in P1 is consistent with this or with noise |
| T1 | Thermal growth of the machine | scale drift | Absolute scale | none | [I] aluminium, 23 ppm/K: 0.03 mm over 300 mm for 5 K. Ignore |
| T2 | Drift during a session | mm | Whatever was measured early | none | Thickness sensor: at most 0.12 mm over 25 min [M]. Module warm-up focus shift: unknown |

### 4.6 What is confounded with what, and what breaks it

| Confounded pair | Why | Observation that breaks it | Manual? |
|---|---|---|---|
| Camera-to-beam `t` and backlash | `t` is tied with burns; every burn carries the lost motion of its own arrival direction. If all crosses arrive the same way, backlash hides entirely inside `t` | The same X burned after arriving from -X and from +X (step 3). Then tie `t` with one fixed arrival direction | No: burn + photo |
| Backlash and on/off timing lag | Both split lines burned in opposite directions | Ticks burned with the axis under test **at rest** show backlash only; moving lines at two speeds show the lag (it scales with speed) | No |
| Backlash and burn order or drift | Two groups burned at different times | Interleave the two arrival directions (A B B A) across the pattern | No |
| Printer scale and machine axis scale | The camera reports their ratio | A steel ruler in the photo gives machine scale alone; then the printer's follows | **Yes: lay a ruler on the bed.** Nothing else breaks it |
| Printer stretch (X against Y) and machine stretch | Same ratio problem per axis | The same sheet photographed at 0 and 90 degrees: paper errors turn with the sheet, machine errors do not | No (turn the sheet) |
| Printer shear and machine + camera shear | Same | Sheet at 0 and 90 degrees: the paper's shear changes sign, the machine's does not | No |
| Machine XY squareness and camera sensor shear | A camera that only translates sees both as one `skew` | Burn a large square, turn the burned sheet 90 degrees, photograph again: the burned shear changes sign, the sensor's does not. A ruler across both diagonals also works (0.2 degrees on a 200 mm square makes them differ by about 1 mm) | No |
| Machine X scale against Y scale | The camera's `aspect` is fitted from head moves in both axes, so it hides the ratio | The same burned square turned 90 degrees: its X side is now read along Y | No |
| Focal length `f` and camera height `e` | Flat target seen straight on | Photos at two or more heights at least 20 mm apart (`MIN_Z_SPREAD`), better 3 heights over the range in use | No |
| `f` and the target's print scale | Same | Sideways head moves between photos (already required; `TANGLED` warning) | No |
| Principal point and mounting tilt | Nearly the same image shift | Not broken; held by a 1 degree prior. Harmless as long as the model is used inside its fitted height range | n/a |
| Z-axis lean and principal point | A translating camera cannot tell | Not broken and need not be: it cancels (section 3). Verified by a burn on a tall object (step 9) | No |
| `e` and the bed height setting | `d_bed` moves the camera with the setting | Refit or re-tie after changing B1; keep `bed_ref` | No |
| Bed tilt and stereo or sheet reference plane | Stereo's zero is the calibration sheet | Thickness-sensor points on the bare bed (3 or more), or re-photograph the bare sheet | No |
| Thickness-sensor zero and real paper thickness | One reading | 3 or more readings on the bed surface in the same run | No |
| Thickness-sensor landing offset and object position | One edge crossing fixes one component | Scan across two perpendicular edges, at two object heights | No |
| Camera-measured line width and camera blur | The blur adds to the width | Compare widths between X and Y lines (the blur is common); absolute kerf from a cut slot's fit, or from a close-up under 0.07 mm/px | No |

### 4.7 The backlash question as it stands

Facts [M]: after correcting `t`, five burned crosses averaged 0.0 mm error with Y SD 0.13 mm, but
in X they formed two groups: 0.37 mm apart (first check), 0.54 mm (second), and about 0.4 mm
(third: three crosses at +0.42, two at +0.03) with `bridge_backlash_x` set to 0. The upstream
default 0.52 mm and the upstream photo-approach figure 0.42 mm were measured on another machine [U].

Hypotheses still open:

1. Real X backlash of about 0.4 mm. The compensation convention (moving +X stops short, moving -X
   lands) may or may not match this machine.
2. The compensation was still applied in the third burn. `bridge_backlash_x` is read when a
   bridge mode is set (`_api_bridge_mode` builds the `FlatContext` with it), so a mode set before
   the setting changed keeps the old value. Verified in code; whether it happened is not known.
3. The split follows how each cross is drawn (which arm first, which way each arm is burned),
   that is, lost motion or timing lag inside the cross, not between crosses.
4. Burn order or drift.

Nothing more should be read into the existing crosses. Step 3 separates all four.

## 5. Defaults and the "unmeasured" state

### 5.1 How settings work today (verified in `settings.py` and `__init__.py`)

- `None` already means "not set". `safe_z` and `z_floor` (`HEIGHTS`) have no default and every
  probe job refuses without them (`routine_config(require_heights=True)`). `OPTIONAL` lists
  values that may stay `None` (`flat_bed_z`, ...). Module fields left blank in
  `laser_modules` parse to `None`, and `_beam_offset()` refuses a module whose `dx, dy` are `None`.
- Every number has a range in `RANGES`, checked on save and before every job.
- Camera and red-dot calibrations are JSON files in the plugin's `closeup/` folder. A missing
  file is refused ("calibrate the close-up camera first"). The camera model carries `created`,
  `z_range` and `residuals`.
- Not covered today: a camera model whose `t` was never tied to the beam is not distinguishable
  from a tied one except by `o_burn` being `None`; the 10 mm lowest-point gap is a constant;
  `bridge_backlash_x` defaults to another machine's value; nothing records which tool head or
  homing a calibration was made under.

### 5.2 Proposal

Keep `None` (JSON `null`) as the one representation of "unmeasured". No magic numbers. Three
classes of parameter:

- **Neutral default.** 0, 1 or identity is safe and only costs accuracy. The plugin uses it and
  reports that the value is a default.
- **Unmeasured, blocking.** No value is safe to assume; operations that need it are refused with a
  message that names the calibration step.
- **Unmeasured, conservative.** A safety value where blocking everything would be useless; while
  unmeasured the plugin uses the most cautious bound instead.

Add a third state for measured values: **check due**, set when something that could have moved
the value has happened (section 8). Check due warns and offers the quick check; it does not block.

| Parameter | Class | Default | While unmeasured |
|---|---|---|---|
| A1 axis scale | neutral | 1 | Absolute size is unverified; say so |
| A2 backlash `bx, by` | neutral | **0** (change the 0.52 default) | Tier 1 only; no compensation is applied |
| A4 squareness, C7 skew | neutral | 0 | Tier 1 only |
| A9 work origin | (state, not a value) | n/a | Already refused |
| B1 bed focus Z | blocking | `None` | No flat mode from a height above the bed (already so) |
| B2 bed plane | neutral | flat, 0 | Tier 1 only |
| B2 bed height map | neutral | none | Tier 2 at most |
| **B3 lowest-point gap** | **conservative** | `None` | Treated as **0**: every obstacle taller than the burn surface blocks moves at focus height; close-ups over a stated object height are refused below a stand-off that keeps the whole module above it; no descent below bed focus Z |
| B5 sensor zero | blocking per run | `None` | A sensor height is not used for focus unless the same run read the bed in at least 3 places |
| B6 sensor landing offset | neutral with a guard band | (0, 0), +-5 mm | Readings within 5 mm of an edge are dropped (2 mm once measured) |
| C1, C2, C3, C5 camera scale, aspect, principal point, yaw | blocking | no model | No photo-placed positions (already so: no model file) |
| C4 distortion | neutral | 0 | Tier 1 only |
| **C8 camera to beam `t`** | **blocking** | `None` until tied | The photo may be shown, but is marked "not aligned to the beam" and LightBurn's camera image is not served as an alignment image. Today stage A copies a guess into `t`; the guess is wrong by 53 mm on this machine [M] |
| C9 `z_range` | blocking outside, with a margin | from the fit | Outside the range plus 20 %: refuse photo-placed positions, allow overview pictures |
| D1 LightBurn origin `o` | blocking | module `dx, dy` blank | Already refused |
| D4 spot, D5 kerf | neutral | 0 | No kerf compensation; LightBurn's job anyway |
| D7 timing lag | neutral | 0 | LightBurn's job |
| P1 to P3 printed sheet | neutral, fitted per sheet | identity | A sheet whose fitted scale is outside 1 +- 1.5 % or whose residual is over 0.5 mm is refused (wrong page, wrong print size) |

Enforcement, in the existing style: one pure function beside `heights_missing()`, for example
`missing_for(config, models, operation) -> [names]`, with a table mapping each operation to the
parameters it needs. Operations: `flat_burn`, `photo_placed_burn`, `focus_from_sensor`,
`move_near_object`, `closeup_over_object`, `sheet_registered_burn`. Each API command calls it
before anything moves, as `_closeup_context` and `_api_bridge_mode` already do piecemeal. The tab
shows, per operation, what is missing and which tier the present calibration supports.

Safety-critical values, in order of consequence:

1. **Lowest-point gap (B3).** `hood_touch_z()` returns bed focus Z minus 10; `_active_obstacles()`
   lets an object stand `10 - 2 = 8` mm above the burn surface before it guards it. With a real
   gap of a few millimetres both are wrong towards a crash [M + verified in code]. Until this is
   a measured per-module value, no routine should run near an object.
2. **Bed focus Z (B1)** and any height added to it: an under-read height lowers the head. A height
   from a sensor must pass the reject rules (B7) and the anchor rule (B5); stereo heights must
   pass the existing confidence rules.
3. **Work origin (A9)** and **homing (A7)**: already guarded.
4. `safe_z` and `z_floor` are for the touch probe, which this machine lacks. They should not be
   reused as laser-mode limits; the laser-mode limit is derived: lowest allowed head Z = bed
   focus Z + highest known surface under the module's outline - gap + clearance.

## 6. Tiers

### 6.1 Tier 1: mandatory minimum (2 mm on paper, in focus enough to mark)

Task: take a photo background, take one height measurement, draw in LightBurn on the photo, burn.

Needed: (1) homed, no work origin; (2) bed focus Z; (3) lowest-point gap, or the conservative
rule; (4) a fitted camera model: `f`, `e`, `aspect`, `cx, cy`, yaw; (5) `t` tied to the beam;
(6) a height that passed the reject and anchor rules; (7) the photo taken inside `z_range`.

Not needed: backlash, `k1, k2`, skew, bed plane, spot size, kerf, any absolute scale, any
printed-sheet parameter. In practice the fit in step 4 delivers distortion and skew for free, so
the budget below uses the fitted model but none of the other refinements.

XY budget, photo from Z 150 to 330:

| Source | 1 SD, mm | Basis |
|---|---|---|
| Camera model residual | 0.25 | 0.21 to 0.23 mm RMS between photos [M] |
| Reading the feature in the photo | 0.45 | marker fit from Z 330, 0.47 mm RMS [M]; 0.15 from Z 150 |
| Camera-to-beam `t` | 0.3 | includes the open 0.4 mm split |
| Backlash not modelled | 0.3 | split 0.4 to 0.54 mm seen [M]: +-0.27 about the mean |
| Height error 1 mm, mid-field parallax | 0.5 | `dh * r / Hc`, r / Hc = 0.5 [I] |
| Bed tilt not modelled, parallax | 0.3 | 0.6 mm at the bed's edge [M] x 0.5 |
| Machine repeatability, homing | 0.15 | Y SD 0.13 [M], homing 0.04 [U] |
| Spot and kerf | 0.1 | [A] |
| **RSS** | **0.9** | **95 % within about 1.8 mm** |

It adds up, with little to spare. The two largest terms (reading from Z 330, and height parallax)
both shrink if the photo is taken at Z 150 with the target near the middle: RSS falls to about
0.55 mm.

Focus budget:

| Source | 1 SD, mm | Basis |
|---|---|---|
| Bed focus Z | 0.3 | ladder step 0.25 mm |
| Bed tilt not modelled | 0.5 | about +-0.6 mm across the bed [M] |
| Height reading, anchored | 0.25 | sensor 0.1 to 0.16 after a move, zero 0.05 after anchoring [M] |
| Paper not flat | 0.5 | [A] |
| **RSS** | **0.8** | against a window of about +-1 mm [U] |

Marginal at the corners of the bed, comfortable in the middle. An un-anchored sensor reading (zero
drift up to 0.6 mm [M]) would break this budget, which is why the anchor rule is mandatory.

### 6.2 Tier 2: normal (about 0.5 mm)

Add: backlash resolved and either compensated or avoided by a fixed arrival direction; `t` tied
with that direction; distortion and skew (in the model already); bed plane `gx, gy`; photo from
Z 150 or lower; height good to 0.3 mm; material held flat; the same arrival direction for every
photo (already so).

| Source | 1 SD, mm | Basis |
|---|---|---|
| Camera model residual | 0.15 | 0.16 mm RMS on Z 110 pairs [M] |
| Reading the feature, Z 150 | 0.13 | 0.12 to 0.15 mm [M] |
| `t` | 0.1 | 0.05 between heights [M], plus the tie's own noise |
| Backlash residual | 0.1 | goal of step 3 |
| Height error 0.3 mm, parallax | 0.15 | [I] |
| Machine repeatability | 0.13 | Y SD [M] |
| Spot, kerf, line-centre reading | 0.1 | [A] |
| **RSS** | **0.33** | **95 % within about 0.65 mm** |

So "about 0.5 mm" holds as a typical worst case, not as a guarantee. Focus: about 0.4 mm RSS with
the bed plane and an anchored height, well inside the window.

### 6.3 Tier 3: best achievable

Floors, quantity by quantity:

| Quantity | Floor | Reasoning |
|---|---|---|
| Camera reading the same feature again, nothing moved | 0.02 to 0.05 mm | 0.04 mm from Z 45 to 80 [U]; a marker corner is found to 0.1 to 0.2 px, 0.06 mm/px at 50 mm [A + M scale] |
| Camera reading across a whole close-up photo | 0.1 to 0.16 mm | 0.16 mm anywhere in a photo [U]; model residual 0.16 mm [M] |
| Camera reading from Z 150 | 0.12 to 0.15 mm | [M] |
| Machine returning to a point, same direction | 0.05 to 0.13 mm | Y SD 0.13 mm over 5 crosses includes reading noise [M]; homing 0.04 [U] |
| Camera-to-beam offset | 0.05 mm | [M] between photo heights |
| Centre of a burned line or cross | 0.03 to 0.05 mm | spot about 0.05 x 0.2 mm [A]; the centre of a symmetric line is found better than its width |
| Line width and kerf | 0.1 to 0.3 mm wide, known to about 0.05 | [A] until step 8 |
| Paper stability between print, photo and burn | 0.05 to 0.2 mm over 200 mm | [A] humidity; 0.06 % spread in the page scale [M] |
| Height: stereo on textured paper | 0.15 mm | [M] |
| Height: thickness sensor, anchored | 0.1 to 0.2 mm | [M] |
| Height on a real object against calipers | 0.1 mm median, plus an unexplained tilt | granite [M] |

Combined:

- **Absolute placement of a burn on a photographed target, whole sheet**: model 0.1, reading 0.1,
  `t` 0.05, machine 0.1, burn centre 0.05, paper 0.1 gives about **0.2 mm RSS, 95 % within 0.4 mm**.
- **Placement near a registration mark** (within 20 to 30 mm of a marker read in a close-up, so
  model and paper errors are nearly common): about **0.1 to 0.15 mm**.
- **Repeatability of a camera measurement**: about **0.05 mm**.
- **0.1 mm absolute placement is not realistic** on this hardware: machine repeatability and paper
  alone use the whole budget. 0.1 mm *repeatability* of a camera reading is realistic; so is
  detecting a 0.1 mm shift of the tool head or bed.
- **Absolute size** of a burned shape, with a ruler-derived scale: a good steel ruler is right to
  about a line width (0.1 to 0.2 mm) over 300 mm, so scale is known to about 0.05 %: 0.1 mm over
  200 mm.

## 7. Calibration procedure

Principles: burns photographed by the head camera wherever possible; few burns (four small ones
for tier 2); manual measurement only in steps 1 and 7; every step ends with a check that can
fail. Each burn is attended and armed by the operator, as always.

The machine's own standards are the anchors: its homing defines the coordinate frame; the
touchscreen's bed levelling and red-dot (thickness) calibration define the thickness sensor's
zero; the touchscreen's camera calibration is left alone (Octoburn does not use it) but is a
useful cross-check of `t`.

| Step | Solves | Needs | Operator does | Automatic | Time | Tier |
|---|---|---|---|---|---|---|
| 0 Baseline | frame, A9, sensor zero reference | nothing | Home; run the touchscreen's bed levelling and red-dot calibration; confirm no work origin | work-origin and homed checks | 10 min | 1 |
| 1 Lowest-point gap | B3 | a card of known thickness | **manual** (see below) | stores the value per module | 5 min | 1 |
| 2 Focus ladder | B1 | paper taped flat, 1 burn | arm and start | burn, close-up photo, pick the line | 10 min | 1 |
| 3 Backlash pattern | A2, D7 | same paper, 1 burn | arm and start | burn, photo, solve | 15 min | 2 |
| 4 Camera model | C1 to C7, B2 plane | a flat textured sheet (any print) | tape the sheet down | photos at 3 heights, fit | 25 min | 1 |
| 5 Tie to the beam | C8 | plain paper, 1 burn of 5 crosses | arm and start | burn with a fixed arrival, photos at 2 heights, solve | 10 min | 1 |
| 6 Placement check | pass or fail for the tier | a printed marker sheet, 1 burn | lay the sheet anywhere | photo, place crosses from markers, burn, photo, score | 10 min | 1 |
| 7 Absolute scale and squareness | A1, A4, P1 to P3 | a steel ruler, 1 burn of a square | **lay the ruler down**; turn two sheets 90 degrees | photos, solve | 20 min | 3 (or when sizes matter) |
| 8 Spot and kerf | D4, D5 | 1 burn on the real material | arm and start | close-up, measure widths | 10 min | 3 |
| 9 Height and sensor | B2 map, B5, B6, A5 check | a flat block of known height | place the block | sensor grid, stereo, 1 burn on the block | 30 min | 2 (plane), 3 (rest) |

Tier 1 is steps 0, 1, 2, 4, 5, 6: about 70 minutes, three burns. Tier 2 adds step 3 and the bed
plane from step 4 or 9: about 90 minutes, four burns. Tier 3 adds 7, 8, 9: about 2.5 hours.

**Step 0, baseline.** Home with a plain `G28`. Run the touchscreen's own bed levelling and red-dot
calibration so the thickness sensor's zero is fresh. Check that no work origin is active (the
touchscreen re-applies its saved one after its own Home and after each thickness measurement
[M]). Verified by: `_work_offset()` returns zero; head position after `G28` matches the stored
home.

**Step 1, lowest-point gap. Manual, and it must be.** No photo sees under the nozzle. With the
beam off and the head over the bare bed: jog down in 0.05 mm steps until a card of known thickness
just drags under the lowest part of the module (the README's card method, applied to the nozzle).
Gap = bed focus Z - (drag Z - card thickness). Do it before step 2 with the conservative rule in
force, then enter it once bed focus Z is known. Verified by: the value is between 1 and 10 mm and
the plugin's "module touches the bed at Z" figure matches the drag Z within 0.2 mm.

**Step 2, focus ladder.** `calibration.focus_ladder()` already generates 13 short lines at
0.25 mm Z steps, highest first. Burn it on paper taped flat near the middle of the bed. New: take
a close-up of the ladder, measure each line's width and darkness, fit a parabola to width against
Z, and take the minimum as bed focus Z (minus the paper's thickness). The camera at close-up
height resolves 0.06 mm/px [M], enough to rank lines 0.1 to 0.3 mm wide though not to give their
true width. Verified by: the parabola has a clear minimum inside the ladder, and the result agrees
with the touchscreen's own focus on the same spot within 0.3 mm.

**Step 3, backlash pattern.** Run with compensation off, and confirm it is off by setting the
bridge mode again after changing the setting. The pattern is generated as G-code (like the focus
ladder: a pure generator, sent only by the operator), because LightBurn reorders moves. For each
of 6 X positions across the bed, at one Y:

- tick A: move to `x - 5`, then to `x` (arriving moving +X), stop, burn a 3 mm line **in Y only**;
- tick B: move to `x + 5`, then to `x` (arriving moving -X), stop, burn a 3 mm line in Y, placed
  4 mm further along Y so the two ticks do not overlap;
- order across the positions: A B B A A B B A ..., so burn order and drift average out;
- repeat one position with approach distances of 0.5, 2 and 10 mm (backlash should not depend on
  the distance once it exceeds the slack);
- the same block turned 90 degrees for Y (ticks burned in X only);
- one pair of 20 mm lines burned moving +X and moving -X at 5 and at 50 mm/s, with their ends at
  the same commanded X, for the timing lag.

Because each tick is burned with the tested axis at rest, its position shows lost motion only.
One photo from Z 110 reads all ticks (0.12 mm/px; a line centre is found to about 0.03 mm).
Result: `bx = mean(x_A - x_B)`, likewise `by`, each with an SD from 6 pairs; the lag from the line
ends. Outcomes: (a) `bx` under 0.1 mm: backlash is 0, and the earlier split came from how the
crosses were drawn or from stale compensation; (b) `bx` about 0.4 mm and constant: real backlash,
set the compensation and repeat the pattern with it on, expecting under 0.1 mm; (c) it varies
along X: a mechanical fault (loose coupling or nut) to fix, not to model. Verified by: the repeat
with compensation on.

**Step 4, camera model.** Tape a flat sheet with random detail (a speckle print; its scale does
not matter) to the bed. Photograph it in overlapping grids at three heights spanning the heights
that will be used (for example Z 110, 150, 200; add Z 330 if overviews from there are to be
trusted for placement). `sheet_calib` fits `f, aspect, cx, cy, k1, k2, rvec, e, skew` and the
sheet's slope `gx, gy`. No burn. Verified by: the same detail in two photos lands within 0.25 mm
RMS [M: 0.21 to 0.23]; fitting with one height left out and predicting it; `gx, gy` agreeing with
the thickness sensor's plane within 0.1 mm per 100 mm [M: they did]. Upstream's ChArUco stage A is
an equal alternative; it needs the printed board.

**Step 5, tie to the beam.** Burn 5 small crosses on plain paper (four near the corners of the
camera's reach, one in the middle). Every cross is drawn the same way and every arm starts after
arriving moving +X and +Y, the same direction the photos use, so whatever backlash exists is
common to burn and photo. Photograph from two heights. `calib_solve.solve_tie` fits `t`. Verified
by: residual under 0.15 mm RMS; leave-one-out under 0.3 mm; `t` from the two heights agreeing
within 0.1 mm [M: 0.05].

**Step 6, placement check.** This is the acceptance test and also the quick check of section 8.
Lay a printed sheet with four ArUco markers (`DICT_4X4_250`, 16 mm, as netcut prints) anywhere on
the bed. Photograph, find the markers, place 5 crosses at stated paper positions, burn, photograph
again, and report each cross's error against the markers. Pass: tier 1 all within 2 mm; tier 2
all within 0.6 mm and mean within 0.2 mm; tier 3 all within 0.4 mm. The checks of 2026-11-30 and
12-01 were this procedure done by hand [M]. The check sheet uses only distances between markers
and crosses that are close together, so the print's scale error contributes under 0.05 mm.

**Step 7, absolute scale and squareness.** Only needed when true sizes matter (parts that must
fit something not made on this machine) or to characterise the printer.

- *Ruler.* Lay a steel ruler along X near the middle of the bed and photograph it; then along Y.
  The camera reads the graduations over 250 mm or more: `sx`, `sy` to about 0.05 %. **This is the
  one place where a physical standard is unavoidable**: camera, burns and prints are all in
  machine or printer millimetres, and no arrangement of them yields true millimetres.
- *Burned square.* Burn the corner ticks of a 200 mm square on a sheet. Photograph it, turn the
  sheet 90 degrees, photograph again. Errors that belong to the burn (machine scale ratio
  `sx / sy`, machine squareness) turn with the sheet; errors that belong to the camera stay. This
  splits `skew` into machine and sensor parts and gives `sx / sy` without the ruler.
- *Printed sheet.* Photograph a printed marker sheet at 0 and 90 degrees (and 180 if feed
  direction is suspected). Paper-fixed errors (P1 to P3) turn with it. The camera then reports the
  printer's stretch and shear separately from the machine's. Combined with the ruler this gives
  the printer's true scale, which netcut's `printer_profile.json` wants.
- Self-check of a printed target without the machine: fold it corner to corner (a square print's
  diagonals must match), or lay two copies face to face at 90 degrees against a window.

Verified by: the ruler's reading is linear along its length within 0.1 mm (if not, A6 or lens
residuals are showing); the three methods agree on `sx / sy`.

**Step 8, spot and kerf.** On the real material at focus: 5 lines along X and 5 along Y at the
job's power and speed, plus one small square cut out if cutting. Close-up photo; measure the
widths. The X-line and Y-line widths give the spot's two dimensions as they act on that material.
Enter the kerf in LightBurn's layer settings. Verified by: the cut square's outside size against
the drawn size is one kerf small.

**Step 9, heights, sensor offset and the Z-lean check.** Bed plane: thickness-sensor readings on a
3 x 3 grid of the bare bed (about 1 minute at 4.5 s a point [M]) give `gx, gy` and anchor the zero;
a 30 mm grid or a stereo pass over textured paper gives the bed's shape if tier 3 focus across the
whole bed is wanted. Sensor landing offset: scan in 2 to 3 mm steps across two perpendicular
edges of a flat, matt block of known height, and again on a second block of a different height:
gives the offset at bed level and its slope with height. Z-lean check: burn one cross on top of
the block, placed from a photo; it must land as well as on the bed. If it does not, by an amount
that grows with the block's height, the cancellation argument of section 3 has failed and
`gxz, gyz` need parameters. This is milestone M6 of `PLAN.md`. Verified by: block height by sensor
and by stereo within 0.2 mm of its true height; the granite tilt [M] explained or gone after the
bare-sheet reference is refitted.

## 8. Recalibration after changes

The quick check is step 6: one marker sheet, one burn of 5 crosses, two photos, about 10 minutes.
The focus check is a 5-line ladder (step 2, shortened) on the same sheet, in the same burn.

| Event | What can move | Expected size | Do | Redo if the check fails |
|---|---|---|---|---|
| Re-home (`G28`) | frame origin | 0.04 mm [U] | nothing | n/a |
| Power cycle or reconnect | position lost; touchscreen re-applies its work origin | whole frame until homed | home; work-origin check (both already enforced) | n/a |
| **Tool head off and on (quick-change)** | Camera and beam move **together** [I], so `t` survives a pure shift. A changed seat angle does not cancel: yaw moves `t` by 59 mm x angle (0.1 degree = 0.1 mm); tilt shifts the camera's view by `Hc` x angle (0.24 mm at Z 150 for 0.1 degree) but the beam much less. Focus height moves by the seat's height error. D1 (LightBurn origin) moves by the full shift | fractions of a mm [A]; not measured here | quick check + focus check. Mark C8, B1, D1 "check due" | step 5 (tie) if the mean error exceeds 0.2 mm; step 2 if focus moved more than 0.3 mm; step 4 only if the error pattern is a rotation or grows towards the photo's edge |
| A different laser module fitted | everything per module | whole values | per-module values: B1, B3, C (if it has a camera), D | steps 1, 2, 5 for that module |
| **Bed or platform swapped (quick-change)** | bed focus Z (plate thickness, seating), bed plane and shape, plate position A8 | fractions of a mm in Z [A]; up to 0.7 mm in XY [U] | focus check; 3 x 3 sensor grid for the plane (1 min). XY position does not matter for photo-placed burns | step 2 if focus moved more than 0.3 mm; a new height map if tier 3. Per-platform B1 and B2 would avoid the redo (open question) |
| Firmware update (controller or touchscreen) | steps/mm, home offsets, soft limits, stored mesh, sensor zero and behaviour | unknown | compare `M92`, `M206`, `M211` against values recorded at calibration; step 0; quick check + focus check | whatever the comparison or check shows |
| Machine moved or frame knocked | frame twist: bed plane, squareness; possibly the module's seat | fractions of a mm | step 0, quick check, focus check, 3 x 3 sensor grid | steps 4 and 5 if the quick check fails; step 7 if sizes matter |
| Camera or module knocked | C3, C5, C6, C8 | any | quick check | steps 4 and 5 |
| New batch of printed sheets, same paper | P1 to P3 | 0.1 % | nothing: the 4-marker affine measures every sheet; the plugin checks the fitted scale and residual against limits | n/a |
| New paper type or printer setting | P1 to P3, larger | up to 1 % | the 0 / 90 degree photo of one sheet (step 7, third bullet), no burn | update the print pre-scale |
| Different material | D5 kerf, D3 focus tolerance | material | step 8 | n/a |
| Long session, temperature change | sensor zero (0.6 mm between runs [M]) | 0.1 to 0.6 mm | anchor each sensor run on the bed (automatic) | n/a |
| Routine | anything | n/a | quick check monthly, or before a job that needs tier 3 | as found |

To make "check due" possible the plugin records, with every calibration value: when, by which
step, its residual, the tool head reported by `M1006`, and a count of tool-head and bed changes.
The controller reports the tool head; a head removed and refitted while powered, and any bed
swap, are invisible to it, so the count needs a button ("I swapped the head / the bed") or the
check must simply be habitual. This is an open question.

## 9. Mapping to the code

| Parameter | Held today | Missing |
|---|---|---|
| B1 bed focus Z | `flat_bed_z` + `laser_modules` focus offset; `_dot_bed_focus()` | a direct per-module bed focus for probe-less machines; a UI field (`flat_bed_z` has none) |
| B3 lowest-point gap | `calibration.FOCAL_10W`; `map_focus_gap` (height-map warning only; now one setting, `module_gap`) | a per-module measured value used by `hood_touch_z()` and `_active_obstacles()`; the conservative rule |
| A2 backlash | `bridge_backlash_x`; `FlatEmitter` (`rotary_gcode.py`, the `bx` logic); `closeup_approach_mm` | default 0; `bridge_backlash_y`; the step 3 generator and solver |
| C1 to C7, C9, C10 | `camera_model.py`, `closeup/camera_model.json`, `calib_solve.solve_board`, `tools/offline/sheet_calib.py` | `sheet_calib` not wired into the plugin; `z_range` not enforced |
| C8 `t` | `CameraModel.t`, `o_burn`, `calib_solve.solve_tie` | an explicit "tied" state; fixed-arrival crosses |
| B2 | `height_map.json`, `heightmap.py`, firmware mesh; `sheet_calib` `gx, gy` (discarded); the plane stage A fits with the head's moves as the ruler (`CameraModel.bed_plane`, PLAN.md) | a sensor-grid source |
| B5 to B7 | offline only (`tools/offline/fusion.py`, `tools/`) | a provider for the touchscreen sensor with reject and anchor rules; stored landing offset |
| B8 | `redot.py`, `closeup/dot_model.json` | nothing; not yet calibrated on this machine |
| B9 | `stereo.py`, `locate.py`, `fusion.py` (offline: in `tools/offline/`) | wiring (PLAN M3, M4) |
| D4, D5, D7 | LightBurn | a measured record; nothing in the plugin |
| P1 to P3 | netcut `register.py` | marker detection in the plugin returning corners in LightBurn mm; scale and residual limits |
| Provenance, tiers, "check due" | `created`, `residuals`, `z_range` in the camera model only | everywhere else |

Suggested order of small changes, each a `pr/<slug>` branch off `upstream/main` under the protocol
in `PLAN.md` (pure module plus tests, thin API command):

1. `bridge_backlash_x` default 0, with the README saying it is a per-machine measurement. Tiny.
2. Lowest-point gap as a per-module measured value replacing the constant, with the conservative
   rule when unset. Safety fix; stands alone.
3. `missing_for()` and the operation table in `settings.py`; the tab lists what is missing. No
   behaviour change beyond clearer refusals.
4. Camera model "tied" state and `z_range` enforcement.
5. Backlash pattern: pure G-code generator and solver (model: `calibration.focus_ladder`), plus
   `bridge_backlash_y`.
6. Focus ladder read by the camera (pure width-against-Z fit).
7. ArUco marker detection returning LightBurn mm, and the placement check built on it (also what
   netcut needs).
8. `sheet_calib` wired as an alternative stage A, keeping `gx, gy`.
9. Thickness-sensor provider with reject and anchor rules (part of PLAN M3).
10. Provenance and "check due". Fork-only until upstream shows interest: the ruler and rotation
    solvers of step 7, and this document.

## 10. Open questions

For the owner to decide:

1. Is tier 2 (about 0.5 mm) the everyday target, with tier 3 steps run only for jobs that need
   them? The procedure is costed on that basis.
2. Should an unmeasured lowest-point gap block work near objects outright, or apply the
   conservative rule (section 5.2)? The plan proposes the conservative rule.
3. Per-platform and per-module calibration sets (so a bed or head swap selects stored values and
   needs only the quick check), or one set and a redo?
4. How should the plugin learn of a head or bed swap: a button, or a habitual quick check?
5. Is the step 3 pattern acceptable as generated G-code sent through OctoPrint, not LightBurn?
6. Does true size matter for current projects, or only fit to the photo and to the printed sheet?
   If only the latter, step 7 can wait.

Needing a measurement at the machine:

7. Backlash: outcome (a), (b) or (c) of step 3, for X and Y.
8. The lowest-point gap in millimetres, and which part of the module is lowest.
9. Depth of focus on paper: how far from focus the 10W still marks (the +-1 mm figure is
   upstream's).
10. Spot dimensions and which way the long side lies; kerf on the materials in use.
11. How much a head re-seat and a bed swap really move things (five swaps, quick check after each).
12. Homing repeatability on this machine (five homes, one photo of a fixed marker after each).
13. The cause of the 1.4 mm tilt in the granite map (re-photograph the bare sheet).
14. The thickness sensor's landing offset at two object heights, to under 1 mm.
15. Whether the camera model holds at Z 330 or needs photos there in the fit.
16. Whether the cancellation of Z lean (section 3) holds in practice (step 9).
17. Whether the touchscreen's own stored calibrations (camera, red dot, levelling) can be read
    through its API, to use as cross-checks.

Not verified while writing this plan:

- The manufacturer's spot size (about 0.05 x 0.2 mm) is quoted from memory.
- What exactly the touchscreen's bed levelling and red-dot calibration do in laser mode, and
  whether they change the sensor's zero, was not checked.
- The lead-screw pitch accuracy, paper humidity coefficient and Z-backlash statements are
  textbook estimates.
- That a head re-seat moves camera and beam together is reasoning from the module being one rigid
  part; it has not been tested.
- Whether the third burn check ran with the compensation really at 0 (hypothesis 2 of 4.7).
