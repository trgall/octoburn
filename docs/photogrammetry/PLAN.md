# Photogrammetry plan (fork: trgall/octoburn, branch `photogrammetry`)

Status: draft, 2026-11-29. This file lives only on the fork's integration branch and is never
part of an upstream pull request.

## Goal

Give OctoBurn a camera-only way to find what is on the bed and how tall it is, so the close-up
image LightBurn sees is a true orthographic view and the focus height is known without a probe.

OctoBurn already has: the GRBL bridge, the 10W head-camera capture, a calibrated `CameraModel`
(`camera_model.py`), a compositor that orthorectifies onto a `surface(x, y)` callable
(`compositor.py`), and two height sources (BLTouch probe grid, red-dot triangulation). This
machine has a third, outside OctoBurn: the touchscreen's own thickness sensor (see "Height
sources on this machine").

It lacks, and this work adds:

1. **Multi-view stereo height** from overlapping head-camera photos at known head poses
   (plane-sweep, ported from `bedphoto_3d.py`), returned in the same height-map / `surface(x, y)`
   form the compositor already takes.
2. **Object location**: segment the height map (and image) into objects and pre-fill the close-up
   box that is drawn by hand today.
3. **A selectable height source**: probe, red dot, photogrammetry, or a fusion in which the probe
   or red dot fills the low-texture areas where stereo has no confidence and anchors its absolute
   zero. That is the practical case for "both".

Not ported: the old cubic lens model, the camera-to-LightBurn offset files and the mosaic code
from the Snapmaker scripts. OctoBurn's ChArUco calibration and compositor replace them.

## Branch and pull-request protocol

- `main` mirrors `upstream/main`; never commit to it. Sync with `git fetch upstream && git merge --ff-only`.
- `photogrammetry` is the long-lived integration branch: planning docs, fixtures, everything merged.
- Each upstream PR is a short topic branch `pr/<slug>` cut from `upstream/main`, cherry-picked or
  rebuilt from `photogrammetry`, one concern each, with tests. Target under ~400 changed lines.
- New logic goes in new pure modules; touch `__init__.py` (4,800 lines, changes fast upstream)
  only to register a thin API command.
- Before the first PR: open an upstream issue describing items 1-3 and ask how the maintainer
  wants them split. The repo is a week old with no outside PR merged yet; do not build a large
  stack on an unanswered question.
- Follow upstream style as found: test names are sentences, fakes in `tests/fakes.py`, no
  hard dependencies (numpy/OpenCV stay in the `closeup` extra and are imported lazily via
  `closeup_libs`).

## Development protocol

- Python: code must run on 3.10 (the `octoprint/octoprint` image) and 3.13 (upstream CI).
  Local venv: `python3.12 -m venv --without-pip .venv`, bootstrap pip, then
  `pip install pytest numpy opencv-python-headless pillow`.
- Baseline 2026-11-29 at `4b76f9e`: 811 passed, 1 failed, 7 min 26 s.
  The failure (`test_closeup_plugin.py::test_a_close_up_of_an_uneven_bed_follows_the_height_map`)
  waits on a 30 s timer and looks load-dependent; re-check before blaming a change.
- Because the full suite is slow, run the affected test files while working and the full suite
  once before each push. Always cap runs (`timeout 600`).
- Fork-only tooling (kept off PR branches unless upstream wants it): `ruff` for lint and format on
  new modules, a CI matrix of 3.10 and 3.13, coverage reported for the new modules.
- Every new module needs: unit tests on synthetic data with a known answer, at least one test on
  recorded real photos, and no network or hardware access at import.
- Safety: this drives a Class 4 laser. Photogrammetry only ever *reports* heights. Any path that
  moves the head or changes focus goes through OctoBurn's existing interlocks, bounds checks and
  "no job running" guards, and a stereo height below a confidence threshold is refused, not guessed.

## Milestones

Each milestone ends in something testable; hardware steps need the owner at the machine.

- [ ] **M0 Bring-up.** OctoPrint on Proxmox with the USB cable moved; install OctoBurn with the
      `closeup` extra; set `headcam_url` to the touchscreen and `bridge_allow` for LightBurn;
      confirm flat mode works with no probe fitted (unverified upstream); run OctoBurn's own
      ChArUco + burned-cross calibration. Nothing below means anything until this is done.
- [ ] **M1 Fixtures.** Capture and commit a small set of real photo sets with poses and ground
      truth (granite slab 9.82 mm, a stepped block, a curved piece, a low-texture piece), plus a
      synthetic renderer test using `compositor.render_photo` so stereo can be tested with an
      exact known surface. Decide fixture size limits (Git LFS or downscaled).
- [~] **M2 `stereo.py` (pure; in `tools/offline/`, like the other modules the plugin does not
      import yet: not installed with it).** Built 2026-11-29 with a prerequisite, `sheet_calib.py` (camera
      self-calibration from any flat textured sheet, no ChArUco), and `tools/photogrammetry.py`
      (offline CLI). Synthetic tests pass within 0.2 mm; the rim aliasing is fixed (unique +
      baseline rules, pass 2); the granite ground-truth test still waits on M1. See "M2 results",
      "Pass 2 results" and "Pass 3 results" below. Original scope: Plane-sweep over N photos using `CameraModel.pixel_maps`;
      outputs height grid, confidence grid, and a height-map dict compatible with
      `compositor.surface_from_map`. Tests: synthetic planes, steps and slopes within 0.2 mm;
      real granite set within 0.3 mm of the sensor; low-texture input yields low confidence.
- [~] **M3 Height-source interface.** A small provider abstraction (probe grid, red dot, stereo)
      with one fusion rule, extracted from `_closeup_bed` / `_closeup_object`. First upstream
      PR candidate, since it is a refactor with no behaviour change. Done so far: the fusion rule
      as a pure prototype, `tools/offline/fusion.py` (anchor, both/conflict, fill inside an object - interpolated
      between sparse points since pass 3 - upper bound), tested on synthetic grids and run on the
      slate with a 15 mm sensor grid. Not done: `HeightField`, the
      providers, the `__init__.py` extraction, `safe_descent.py`.
- [ ] **M4 Capture planning + API.** Plan the overlapping stereo poses (extend `closeup_plan`),
      run them through the existing close-up job, expose one API command and a settings choice.
- [~] **M5 `locate.py` (pure; in `tools/offline/`).** Segment objects from height + image, return boxes and a top
      height per object; UI button "find objects" fills the close-up box. Done so far:
      `locate.find_objects` from the height grid alone (outline, box, rotated rectangle, top,
      coverage, bound). Not done: the image (a dark object on light paper segments far more
      sharply in the ortho photo than in the height map), the UI.
- [ ] **M6 Machine validation.** Burn-test: crosses placed from the ortho image land within
      0.3 mm on objects of three heights. Record results in this folder.
- [ ] **M7 Upstream.** Issue, then PRs in order M3, M2, M4, M5, each with docs.
- [x] **M8 Marker detection for printed sheets.** Built and run on the machine 2026-12-03:
      `markers.py` (generic: any ids, sizes and layout), `markers_job.py`, the commands
      `markers_find` / `markers_last` and a "Sheet markers" card. See "M8 results".
      Original scope: A pure module that finds ArUco markers
      (`DICT_4X4_250`) in close photos and returns each marker's corners in LightBurn mm, and one
      API command that plans a close photo over each marker (from one high photo), takes them and
      returns the corners. netcut's `register.py` does the rest. Proven offline on 2026-12-01
      with scripts outside the plugin: burned crosses within 0.12 mm of target, and two nets
      registered at 0.13 and 0.18 mm rms and cut. To settle in the design: a marker the head
      cannot centre the camera on (right-hand edge of the bed), the paper's thickness, and a
      refusal when the fit residual or the print scale is out of range.
- [ ] **M9 Resume a stopped job (after M8).** A long burn that ends in an alarm (a disarm, the
      door, a link fault) has to be re-sent whole today. The bridge sees every line, so it can
      record how far a job got and, when the same job is sent again, pass over the part already
      burned with the beam off. Wanted for engraves of several hours. Design in "M9 design";
      the first step (a disarm or an opening door in the middle of a job ends it in an alarm) is
      done.

## Open questions

- Does OctoBurn's flat mode run with no probe board at all? (M0)
- Does the touchscreen camera API keep working while OctoPrint holds the serial port? The
  upstream author's setup suggests yes; confirm on this machine. (M0)
- Stereo runtime inside the OctoPrint process on a 2-core container: acceptable, or run as a
  background thread with progress like the existing close-up job? (M2/M4)
- Bed size and other A350 constants are hard-coded upstream; out of scope unless the maintainer
  asks.

## M2 results (2026-11-29, slate on speckle paper, sets at Z 150 and Z 200, offline)

- `sheet_calib` on 72 photos: f 820.3, aspect 0.9371, principal point (521.7, 631.8), e -10.70,
  yaw 1.87 degrees, k1 -0.018, k2 0.024; two photos put the same detail 0.23 mm apart (RMS).
  The fit needed a new `CameraModel.skew` (0.0034): the machine's X and Y travel are about 0.2
  degrees off square (or the sensor is; a translating camera cannot tell). t is not observable.
- `stereo` on a 263 x 310 mm area at 0.5 mm: 15 to 20 s on an 8-thread desktop. Paper: every cell
  trusted, 0.15 mm SD about its plane, the two sets agree to 0.07 mm. Slate (dark, little detail):
  only 8 to 9 % of its top is trusted (pits, edges), median 11.0 mm (Z 200) and 11.3 mm (Z 150);
  where both sets are trusted they agree to 0.12 mm. Its top really varies, 10.3 to 12.3 mm.
- Known faults then (both fixed in pass 2): at the rim of the photo coverage, where all photos
  lie on one line, the paper's 10 mm grid matched itself at a false height with high confidence;
  `poses.json` from the capture tool was not valid JSON after a re-run (the files were rebuilt
  and the CLI now reads plain JSON).
- Next: a real ground-truth set (M1).

## Pass 2 results (2026-11-29/30: Z 110 set, thickness-sensor scans, offline)

Scene as before. New data: 64 photos at Z 110 (35 x 40 mm pitch) and two thickness-sensor scan
lines (head Y = 200 and head X = 200, 10 mm steps). All heights below are above the paper.

**Rim aliasing (stereo.py).** Two new grids decide trust together with the old confidence:
`unique` (no second cost minimum within 0.25 of the best over the whole sweep; it multiplies
confidence) and `baseline` (the smaller RMS spread of the viewing directions, worst in the
window; cameras on one line give 0; at least 0.08). Before: 2792 trusted cells above 14 mm in
the Z 110 set (up to 54.5 mm), 69 at Z 200. After: none in any set; the highest trusted cell is
13.0 mm. The price is the rim: trusted share of the whole 290 x 330 mm grid fell from 57-59 % to
41 % (Z 110), 47 % (Z 150), 50 % (Z 200); on the paper clear of the slate it is 83 / 96 / 99 %
(Z 110 loses the right-hand strip to the head shadow). The module docstring lists what is
conservative and what the rules cannot see (a surface outside the searched range; a square grid
under square pose pitches; an object's rim given to the bed).

**Z 110 with the existing camera model.** 18 s for 64 photos. Paper: SD 0.14 mm, the three sets
agree within 0.02 mm (median) and 0.07 mm (robust SD). Slate top trusted: 12.3 % at Z 110
against 7.2 % (Z 150) and 8.3 % (Z 200) under the same rules; 16 % in at least one set. Only
83 % of the slate has enough views at Z 110 (shadow band, pitch), and of that 14.9 % is trusted.
So the closer view helps by a half to a factor of two and no more: the slate's median confidence
is 0.16 at every height, because the top has no detail, not because it is too far away. Heights:
median 11.2 mm (Z 110), 11.5 (Z 150), 11.1 (Z 200); 2nd to 98th percentile 10.2 to 12.6; highest
12.97. On the 4995 cells all three sets trust: medians 11.48 / 11.44 / 11.51, mean spread per
cell 0.16 mm, 95 % within 0.36 mm. Running all 136 photos in one sweep is no better (7.9 %).

**Refitting the camera with three heights** (136 photos, 285 000 matches): f 820.39 (was 820.28),
e -10.680 (was -10.703), aspect 0.93689 (0.93706), skew 0.0031 (0.0034); on the same matches the
two-height model leaves 0.210 mm RMS and the three-height one 0.208 mm (Z 110 pairs alone: 0.165
against 0.160). Not a material change, so no new model file was written: the Z 150 / Z 200 model
extrapolates to Z 110.

**Where the red dot lands.** (Superseded by pass 3: the along-edge figure adopted here was wrong
by about 19 mm; the dot is at head + (-3, -1). Kept for the record.) The slab's long edges run at 44 degrees and both scan lines cross
only those two parallel edges, so the scans pin one component of the offset and leave the other
free: every offset on a line along (0.72, 0.70) classifies all 52 readings (30 slate, 22 paper)
correctly over the +-40 mm searched. Across the edges the offset is -1 mm within +-2 mm (four
edge crossings in 10 mm steps at different phases act as a vernier; the slate outline from the
ortho photo is good to about 1 mm). Along the edges two weaker clues agree: (a) the heights - the
RMS of red dot minus stereo over paper and slate is 0.20 mm for offsets between (-12, -12) and
(-22, -22) and 0.28 mm at (0, 0); (b) the X scan gives no reading at head X 70 and 80 and its
first paper reading at 90, and the paper's edge is at X 71.5, which puts dx between -18.5 and
-8.5. Adopted: **dot = head + (-15, -16) mm in the camera model's B frame, +-5 mm along
(0.72, 0.70), +-2 mm across.** B itself rests on the unmeasured t = (-6, 0.6), so this is the dot
relative to the stereo map, which is what fusion needs; relative to the camera's own axis it is
(-9, -16.6). The along-edge figure is favoured, not proven: one more scan line across a short
edge or a corner would settle it.

**Red dot against stereo** (at that offset, the sheet's slope taken out of both):
- paper, 22 readings: red dot - stereo = +0.24 mm median, SD 0.21. The sensor's zero is 0.24 mm
  (+-0.05) below the paper surface in this run. Its paper readings alone give the sheet's slope
  as -0.17 / +0.33 mm per 100 mm (X / Y); sheet_calib gave -0.23 / +0.33 from photos alone.
- slate, 30 readings, but only 9 have trusted stereo within 3 mm: red dot - stereo = +0.11 mm
  raw, -0.13 mm after the zero, SD 0.16 (the sensor's own scatter after a move).
- slate by the red dot alone, zero removed: median 12.15 mm, 10.96 to 13.15. Higher than stereo's
  median (11.0 to 11.5) because stereo's trusted cells are the pits and edges; where both look
  at the same spot they agree as above.

**Objects and the fused map** (`photogrammetry.py fuse`, region = the paper, X 78-325, Y 42-335):
- `locate`: one object, box X 78 to 325, Y 59.5 to 335 (cut by the region on three sides), 337 cm2,
  14 % of it seen by stereo; two 1 cm2 blind patches at the region's right edge reported as
  unknown. From the ortho photo the slab is a 310 x 112 mm rectangle at 44 degrees with corners
  (138, 60), (60, 140), (282, 356), (360, 276). Against that photo outline the height-map object
  is too big by 3 mm (median; 9 mm at the 95th percentile, 16 mm at worst, the strips hidden
  behind the slab) and nowhere too small by more than 0.7 mm: no trusted paper-height cell lies
  deeper than that inside the slab.
- `fusion`: 49 sensor points inside the region, zero 0.23 mm, 98.3 % of the region bounded.
  Highest sample on the slate 13.16 mm (a red-dot point; stereo's highest 12.97), relief 2.16 mm
  (highest minus median sample), bound **15.8 mm above the paper** = 13.16 + 3 x 0.16 + 2.16. The
  paper's bound is 0.6 mm (median; 99 % under 1.3, highest 2.0). Unbounded: a 4 mm rim where the slate leaves the region, and
  everything outside the paper.
- What that supports: with the head at machine Z >= 37.7 + 0.25 + 15.8, say **Z 54**, the head is
  no nearer to anything inside the region than it is to the bare bed when focused on it. That
  holds if no part of the slate between samples stands more than 2.2 mm above the highest
  sample, the scene has not moved, and the head stays over the region. Focusing on the slate
  itself (Z 49 to 51) brings its high parts up to 5 mm inside the focal stand-off; whether that
  clears depends on how far the hood reaches below the focal plane, which is not known here.

Pictures in `~/src/octoburn-data/results/`: `slate_fused_points.png` (stereo heights, sensor points,
outline), `slate_fused_fused.png`, `slate_fused_upper.png`, `slate_outline_ortho.png`.

## Pass 3 results (2026-11-30: 15 mm thickness-sensor grid, offline)

New data: `thickness_grid15.csv`, 304 readings on a 15 mm grid of head positions (X 95-320,
Y 70-340), 139 on the slate, 165 on the paper, none in between. No ground-truth object yet:
everything below is agreement between two independent methods.

**Dot offset, pinned in 2-D.** The grid crosses both long edges, the low-Y short edge and (just
inside the photos) the far short edge, so the slate / paper classes pin both axes. Against the
ortho-photo outline the count of wrongly classed readings is 0 of 304 for dx -3.75 to -2.25,
dy -1.0 to +0.25, at most 1 for dx -5 to -1, dy -4 to +0.5; against the ideal 310 x 112
rectangle 0 for dx -4.5 to +2, dy -4 to +2.25; against stereo's own trusted cells (179 readings
comparable) 0 at the same place. At pass 2's (-15, -16) it is 12, at (0, 0) 2. Adopted:
**a sensor reading at head (X, Y) describes the surface at map (X - 3, Y - 1), +-2 mm in each
axis** (along the slab -3, range -5.5 to +2.5; across +1, range -1 to +2.6: the short edges are
crossed by only 6 to 7 readings each). With the two line scans added, 1 of 356 is wrong (head
(200, 270), under 1 mm from the edge). The map frame is the camera model's B frame, which rests
on the unverified t = (-6, 0.6): relative to the true head XY the offset carries that unknown
too; relative to the camera's own axis it is (+3, -1.6). Heights cannot refine it: red dot minus
stereo on the slate scatters 0.3 to 0.5 mm at every offset within +-8 mm, which is also why
pass 2's height clue pointed the wrong way.

**Red dot against stereo over the grid** (offset (-3, -1), sheet slope out of both):
- paper, 162 of 165 readings with trusted stereo: red - stereo = +0.14 mm median (the sensor's
  zero in this run; 0.24 in the line-scan run), SD 0.20 (robust 0.18). A plane through the
  difference tilts -0.06 +-0.02 / -0.04 +-0.02 mm per 100 mm (X / Y): 0.1 to 0.15 mm across the
  sheet, no visible pattern (`slate_pass3_paper_diff.png`).
- The raw paper SD of 0.52 mm is mostly the sheet's slope: the red dot's own plane is
  -0.24 / +0.38 mm per 100 mm against sheet_calib's -0.23 / +0.33 from photos. About that plane
  0.25 mm is left, stereo at the same spots has 0.20, and the two correlate at 0.63: a good part
  is real paper / bed shape seen by both. The scan ran serpentine in Y, so drift would be a Y
  trend in the difference: it is -0.04 mm per 100 mm, at most 0.12 mm over the 25 minutes.
- slate, 37 of 139 readings with trusted stereo within 3 mm: red - stereo = +0.13 mm median
  after the zero, SD 0.40 (robust 0.31), -0.4 to +1.2. Looser than pass 2's 0.16 on 9 readings
  (taken 19 mm from where they were thought to be): on a riven top stereo's trusted cells are
  pits and edges, the dot reads the face beside them.

**Fusion** (`fusion.fuse` now interpolates blind cells of an object between samples: the
nearest-sample grid averaged over a disc as wide as the distance to the nearest sample, not
across height steps over 3 mm; the bound and sigma are unchanged by it). Three stereo sets,
three CSVs (356 points), offset (-3, -1), region as before:
- anchor on 237 points, zero 0.16 mm, robust SD 0.21. One zero for two sensor runs that differ
  by 0.1 mm.
- Slate inside the region (299 cm2 by the photo outline, 86 % of the full slab; the rest is off
  the paper or the photos): every cell has a fused height; 15 % measured by stereo, the rest
  interpolated, median 3.6 mm and at most 10.5 mm from a measurement.
- Top above the paper: median 11.2 mm, 2nd to 98th percentile 10.1 to 12.8, highest sample 13.1.
  A plane through it tilts 0.5 mm over the 310 mm length and 0.3 mm over the 112 mm width and
  leaves 0.73 mm SD (-2.3 to +1.7): not a wedge. The shape is a broad hump, 12.4 mm about 40 mm
  toward the low-Y end from the middle, 10.6 to 10.7 on either side, 11.5 at the far end
  (riven slate). One static scan cannot show rocking.
- Neighbouring slate readings 15 mm apart differ by 0.25 mm (median), 1.26 at most; a reading
  stands at most 0.74 mm above the mean of its four neighbours.
- Bound over the slate and highest in the region: **15.7 mm above the paper** = 13.10 (highest
  sample) + 0.48 (3 x 0.16) + 2.09 (relief: highest minus median sample). Paper: 0.66 mm (median).
  98.3 % of the region bounded; unbounded is the 4 mm rim where the slate leaves the region and
  two 1 cm2 blind patches at the right edge. The Z 54 statement of pass 2 stands, with the same
  conditions; the relief margin is now about three times the largest step seen between
  neighbouring readings.

Pictures in `~/src/octoburn-data/results/`: `slate_pass3_fused.png` (fused heights, sensor points),
`slate_pass3_upper.png`, `slate_pass3_points.png`, `slate_pass3_paper_diff.png`.

Limits and next steps:
- The dot offset is good to +-2 mm on one object in one run; a scan in 2 to 3 mm steps across
  two perpendicular edges would bring it under 1 mm. It is still relative to the map, not the head.
- A paper-height reading inside an object's (too big) outline stays a sample of that object:
  harmless for the bound, but `locate` should take such readings, and the ortho photo, to trim
  the outline.
- `fuse` anchors all CSVs with one zero; runs should be anchored one by one.
- Stereo will not map a dark smooth top at any height tried; a sparse sensor grid over the object
  (not two lines) is the practical fix, planned from `locate`'s outline.
- `--dot-offset` (-3, -1) should become a stored calibration value.
- `locate` should use the ortho photo for the outline and the height map for the top.
- `safe_descent.py` (ARCHITECTURE section 3) should take `fusion`'s `upper` and add the hood
  geometry; nothing here moves the head.
- Still no ground-truth object (granite 9.82 mm): every accuracy figure above is agreement
  between methods, not truth.

## Pass 4 results (2026-11-30: first ground-truth object, offline)

A 12 x 12 in polished, engraved granite tile, 9.8 to 10.0 mm by caliper, laid on the paper in place
of the slate. One set of 30 photos at Z 200 (same poses as pass 1) and a 30 mm thickness-sensor grid,
using the camera model fitted on 2026-11-29 unchanged.

- Stereo trusts 62 % of the map (slate: about 15 %). Median over the tile 9.95 mm above the paper
  plane, against 9.8 to 10.0 expected.
- Corrected 2026-12-01: the tilt first reported here (9.3 to 10.7 mm, -0.37 mm per 100 mm in X,
  +0.40 in Y) was read from the raw height, which is relative to the machine's XY travel and so
  still holds the bed's own tilt. Above the paper plane the tile reads 9.74 mm at front right to
  10.36 mm at back left (-0.14 mm per 100 mm in X, +0.08 in Y), a clean plane with 0.11 mm SD about
  it. The remaining 0.6 mm is not attributed: the paper reference was fitted the day before and
  the paper is not flat (0.14 to 0.25 mm SD about its own plane), and the tile's own thickness
  varies by 0.2 mm. Camera tilt, focal length, distortion and photo-tile steps were tested and
  ruled out. Lesson: take the reference surface in the same session as the object, and subtract
  the reference map, not only its plane.
- The thickness sensor failed on the polished surface: 97 of 110 points gave no reading and 9 gave
  about -75 mm. The 4 plausible readings, all in one corner, were 9.75 to 10.13 mm above the paper. A provider for this sensor must
  reject out-of-range values, and it cannot be the fallback for polished stone.

## Height sources on this machine

| Source | Where | Density | Notes |
|---|---|---|---|
| BLTouch probe grid | OctoBurn | mesh nodes | not fitted here yet |
| Red-dot triangulation | OctoBurn (`DotModel`) | a row per photo | needs OctoBurn's calibration |
| Stereo | `tools/offline/stereo.py` | 0.5 mm grid | only where there is detail; zero = the calibration sheet |
| **Touchscreen thickness sensor** | the Snapmaker's own controller | one point per call | below |

**Touchscreen thickness sensor.** The 10W module's own red-dot measurement, called through the
touchscreen's API; it does not use the head camera's photos, so it is independent of stereo.
- Input x, y are **machine head coordinates**. The dot lands at head + (-3, -1) mm in the stereo
  map's frame (+-2 mm in each axis; see pass 3).
- It measures from **machine Z 170** (the head goes there) and takes about **4.5 s per point**.
- It returns thickness relative to its calibrated bed zero: 0.24 mm below the paper in the
  2026-11-29 line scans, 0.14 mm in the 15 mm grid run. The owner's notes: repeats to 0.05 mm without moving, 0.1 to 0.16 mm after a
  move, and the zero can drift up to 0.6 mm between runs, so anchor every run on a few bed points
  (`fusion.fuse` does).
- No reading (`None`) on an edge or a step; about -75 / -97 mm when the dot falls past the bed
  onto the frame. Both must be dropped, never read as low.
- **Side effect: calling it leaves the Snapmaker's stored work origin active**, on this machine
  work = machine + (-5.4, -5.7, -37.7). Anything that moves afterwards must use machine
  coordinates (G53) or reset the offset first.

## M8 results (2026-12-03, offline on recorded photos)

- Corners: `cornerSubPix` put every corner of a printed marker inside its black square (sides 1 to
  3 % short at Z 110 to 150). `cvio.detect_aruco` now intersects straight lines fitted to the
  marker's four sides (the edge on each sampling line is the gradient-weighted mean position; no
  offset tuned to a size). On rendered photos the worst corner error fell from 0.035 to 0.003 mm.
- A true-size print (one Letter page, four 16 mm markers, the sheet lying 15 degrees askew):

  | Photos | Marker sides, mean (mm) | Fit to the layout, rms / max (mm) | Print scale x / y |
  |---|---|---|---|
  | Z 150, one per marker | 15.97 | 0.06 / 0.11 | 0.9997 / 1.0002 |
  | Z 110, same poses | 15.98 | 0.08 / 0.14 | 0.9994 / 1.0002 |
  | Z 330, two photos | 15.76 | 0.26 / 0.41 | 0.9998 / 0.9998 |

  The 2026-12-01 tetrahedron print (0.6 % short in Y): 0.11 / 0.20 mm, scales 0.9988 / 0.9938.
  High photos only locate the markers; they are never checked or reported.
- The camera sits about 60 mm to -X of the beam, so a marker beyond about LightBurn X 260 cannot
  be centred: the head is clamped at its limit and the marker is flagged with its distance from
  the photo's centre (20 mm on this sheet), not refused.
- Paper thickness is a parameter (0.1 mm by default): 0.1 mm of error moves a marker 40 mm
  off-centre by 0.03 mm at Z 150.
- Refused: a marker side or diagonal more than 2 % from nominal, a marker cut by the photo's
  edge, and with a layout a fit over 0.3 mm rms or a print scale more than 2 % from true size.
  The job also refuses to start until the caller says the bed is clear, because it crosses the
  bed at the close height.
- On the machine, from inside the plugin (two runs on the same sheet, about 85 s each): four
  markers, 0.06 mm rms to the layout both times, print scale 0.9994 / 1.0002, the two runs within
  0.024 mm at every corner. Against photos taken by hand that morning, with a home in between, a
  constant shift of (+0.08, -0.03) mm. netcut reads the result with `register.py --markers-url`.
- From Z 330 alone (one photo, registration compared with the close-up one over the sheet): cuts
  0.35 to 0.40 mm away, 0.6 mm at worst. The markers are 125 to 200 mm from the image centre, where
  the lens fit (0.95 px residual, 0.4 mm at this height) is the limit; the corners themselves
  scatter 0.06 mm. A lift of the paper moves a marker there by 0.6 times the lift. Estimated best
  with a calibration that covers the image edges at this height: 0.1 to 0.15 mm.

## Stage A with the head's moves as the ruler (2026-12-04)

What was wrong with the camera calibration in use, measured 2026-12-04 with a 13 x 17 board of
20 mm squares (260 x 340 mm) photographed from 64 head positions between Z 80 and Z 330:

- The solver took the printed board as true, with one free scale. The printer is 0.38 % long one
  way; part of that went into the camera's `aspect` (0.93869, refitted 0.9371).
- It took the bed as level under the head's XY motion. It slopes about -0.2 / +0.33 mm per 100 mm
  in X / Y (the thickness sensor's scans say -0.23 / +0.33).
- Its photos were mostly from close in. A camera fitted close is 0.3 to 0.45 mm out across the
  photo at Z 255 to 330; one fitted only from Z 150 up drifts 0.1 mm at the photo's centre by Z 80.

What changed (`calib_solve.solve_board`, `closeup_plan.calib_poses`, the `closeup_calib_*` commands):

- **The head's moves are the ruler.** When the photos' head positions spread at least 20 mm along
  both of their principal directions (`calib_solve.ruler`; both capture plans do), the fit frees
  the board's scale along x and y and its shear, the machine's skew (`CameraModel.skew`) and the
  bed's slope. Otherwise it is the old fit (one scale, level bed) and the report's warnings say so.
  `ruler: false` to `closeup_calib_solve` asks for the old fit.
- **The bed's slope is the bed's.** It is fitted as a plane that is zero at the board's middle (as
  `surface_ref` is for a height map) and kept with the camera fitted against it
  (`CameraModel.bed_plane`, `bed_surface()`; absent in older saved models, which load unchanged).
  The camera's own geometry never applies it. With no height map, close-ups, the tie to the beam
  and the marker search use it as their bed surface; with a height map they use the map as before.
  `solve_board` does not fit the slope when it is given a `surface`.
- **The board's thickness is an input** (`paper_h`, 0.1 mm by default for new sessions), so the
  camera's height is measured from the bare bed.
- **An uneven print** (`refine: true`): every corner is moved to the median of where the photos see
  it, less any shift, turn, scale or shear of the whole board, which stay the fit's own parameters.
  Without that last part the corners and the camera drift off together, further every round.
- **A board that does not lie flat** (part of `refine`; `heights: false` leaves it out). Thin paper
  ripples where the ink went on, most toward the edges, taped or not. A raised corner moves in the
  photo with the viewing angle, so the flat fit cannot follow it. With `refine` the camera, the
  board and every corner's place and height are fitted together
  (`_refine_heights`); the 3 x 3 head grid at seven heights sees each corner from 10 to 40
  directions. The corners may not take what belongs elsewhere: their mean height (the camera's
  height `e`), a slope of their heights (the bed's tilt), a shift, turn, scale or shear of their
  places (the board's pose). Each height is drawn to its neighbours along the rows and columns
  (0.7 mm) and weakly to 0 (1 mm), so a corner seen from few sides cannot run away; heights are
  not fitted when the viewing directions spread less than 0.1 (tan, rms; the large board's plan
  gives 0.25).
  The mean height is then given back to the camera: a rippled sheet rests on the bed at its
  troughs, so the plane through its waves stands above the bed and a camera height measured from
  that plane is short by as much. Heights are reported from the low corners up (the 2nd
  percentile) and `e` moves with them (`flatness.lift_mm`: 0.41 mm on 12-05, 0.24 on 12-04).
  Measured 2026-12-05 on the large board, printed on thin paper, the same print on two days:

  | | 12-05 (rippled) flat | 12-05 with heights | 12-04 flat | 12-04 with heights |
  |---|---|---|---|---|
  | corner heights, rms about their mean / lowest to highest | | 0.30 / 1.4 mm | | 0.14 / 0.9 mm |
  | fit | 0.80 px | 0.45 px | 0.62 px | 0.49 px |
  | held-out photos, rms / max | 0.23 / 0.88 mm | 0.17 / 0.48 mm | 0.17 / 0.57 mm | 0.14 / 0.47 mm |
  | board y | 340.80 mm | 340.88 mm | 341.29 mm | 341.35 mm |
  | aspect | 0.93756 | 0.93730 | 0.93709 | 0.93703 |
  | e | -10.78 | -10.45 | -10.65 | -10.30 |
  | 12 markers from one photo, Z330 ... Z150, rms | 0.17 ... 0.31 mm | 0.14 ... 0.20 mm | 0.13 ... 0.22 mm | 0.15 ... 0.23 mm |

  The last row is the independent check (the 12-marker sheet of 2026-12-04 against its close-up
  corners, the fit's bed plane applied): the rippled board's camera becomes as good as the flatter
  board's. Nearly all of that is the camera's height: with the heights but `e` left at the waves'
  mean plane the row reads 0.19 ... 0.34.
  The heights are real: two halves of the 12-05 photos (alternate head positions), each fitted
  on its own, give the same map (correlation 0.91, 0.13 mm rms apart), and one half's heights cut
  the other half's photo errors from about 0.20 to 0.15 mm. They are the sheet's, not the lens's:
  the two days' maps (the sheet taped down again in between) do not correlate (0.03), while the
  corners' sideways offsets, which belong to the print, do (0.70). The fit's own figure for each
  height is 0.05 mm in the middle and 0.08 at the edges.
  The ripples are not why the board measured 0.5 mm shorter in y on 12-05: a 0.3 mm wave
  shortens 340 mm by well under 0.05 mm, and the fit with heights still gives 340.9. The sheet
  itself was shorter that day (paper takes up and gives off moisture; not tested).
  Not done: the bed's slope is still the slope of the plane through the waves, not of the bed.
  The report's `flatness` has the rms, the lowest-to-highest span, the highest and lowest corner
  and a grid of the heights (row 0 the page's top), and the report warns above 0.2 mm rms.
  `closeup_calib_solve` turns `refine` on for the large board unless told `refine: false`; the
  solve takes about 2.5 s instead of 0.5 (one core).
- **The large board** is a second choice (`board: "large"`; the A4 board stays the default):
  `closeup_board.png?board=large` is its page for Tabloid (11 x 17 in) at 600 dpi. Its plan is a
  3 x 3 head grid at each of Z 330, 285, 240, 195, 150 (60 mm steps), 110 (30 mm) and 80 (25 mm):
  63 photos, about 10 minutes, never below Z 80 (the camera cannot find 20 mm squares lower).
  It refuses when the machine's Z travel (M211) ends below the highest photo. The crosses are then
  photographed from the lowest height the candidate camera was fitted at (Z 80 / 90, not Z 50 / 60).
- The report gives the board as printed (scale and size along x and y), the slope, the fit and the
  held-out check at each height in px and mm, and warnings: a board more than 0.2 % from true, a
  slope above 0.6 mm per 100 mm, no photos below Z 120, between Z 120 and Z 220, or above Z 220.

On the recorded photos of 2026-12-04 (48 fitted, 16 held out; the starting camera is the one in use):

| Fit | Board (mm; a ruler says 260 x 341.3) | Slope X / Y (mm per 100 mm) | Fit (px) | Held out, rms (mm) |
|---|---|---|---|---|
| old (one scale, level) | 260.43 x 340.56 | not fitted | 1.00 | 0.26 |
| ruler | 259.82 x 341.29 | -0.20 / +0.33 | 0.62 | 0.17 |
| ruler, corners freed | 259.83 x 341.28 | -0.24 / +0.26 | 0.53 | 0.15 |

Held out by height, ruler fit: 0.07 mm at Z 80, 0.09 at Z 110, 0.13 at Z 150, 0.14 at Z 195, 0.16
at Z 240, 0.17 at Z 285, 0.20 at Z 330 (old fit: 0.12 to 0.28). The printed corners sit 0.12 mm
rms (0.43 at worst) from an ideal board with the fitted scales.

Checked against things the fit never saw:

- Four burned crosses, each photographed centred from Z 150, 110 and 80, the camera tied to the
  beam on their mean: the mean miss is 0.056 mm at Z 80, 0.016 at Z 110 and 0.060 at Z 150
  (the camera in use: 0.039, 0.014, 0.040). The centre still drifts 0.12 mm between Z 80 and
  Z 150 (in use: 0.08); the board's scale and the slope do not touch that, and it is not fixed here.
- A sheet of 12 markers registered from one high photo against its close-up registration, rms over
  the sheet: 0.13 mm from Z 330, 0.15 at Z 290, 0.17 at Z 255, 0.18 at Z 220, 0.23 at Z 185,
  0.22 at Z 150 with the fitted slope as the bed (the camera in use: 0.34 to 0.43). Without the
  slope the same camera gives 0.22 to 0.41: the slope has to be applied where the photo is read.

To run it: print the large board at 100 %, tape it flat in the middle of the bare bed, home (G28).
On the tab under "Close-up camera and red dot" choose the large board, give its thickness, tick
the clear-bed box and press "Photograph the board", then "Solve the lens"; read the board's size
and the slope in the card's summary. Then the crosses and "Tie to the beam" as before, and "Use
this calibration". Through the API: `closeup_calib_capture {stage: "board", board: "large",
paper_h: 0.1, clear: true}`, `closeup_calib_solve {}` (the large board: corners and their heights freed; `{refine: false}` for the plain fit), then the cross stage.
A camera fitted with the large board is calibrated from Z 80 up, so a close-up below that
(stand-off under 80 mm) is refused until the stand-off is raised or the A4 board is used.

### A target of two sheets side by side (2026-12-06; synthetic and recorded photos only)

The large board's thin Tabloid paper ripples. Letter card lies flat but is too small for one board,
so the target can be two sheets (`board: "split"`, "Two Letter sheets" on the tab): sheet A, 13 x 10
squares of 20 mm (260 x 200 mm, marker ids 0..64) on a whole Letter page, and sheet B, 13 x 6
squares (260 x 120 mm, ids 120..158) on a page cut to 144.1 mm, laid long edge to long edge
(279.4 x 360 mm together). They are laid by hand, so **nothing is measured from one sheet to the
other**: only within each.

- **The board spec** (`calib_solve.BOARDS`) is one sheet, as before, or `dict(sheets=(sheet, ...),
  lowest_z)`; a sheet whose marker ids do not start at 0 says `first_id`. `sheets_of(board)` gives
  the list either way.
- **Detection** reads each photo once per sheet (`cvio.detect_sheets`): the marker ids do not
  overlap, so a photo of one sheet, both, or parts of both needs no guessing. `obs.json` keeps each
  corner's number on its own sheet in `ids` and, for a board of several sheets only, a parallel
  `sheet` list; a session of one board has no `sheet` and solves to the same numbers as before
  (the recorded 2026-12-05 large-board set, plain, corners freed and with heights: every figure of
  the model and the report identical). A photo is kept when it has 6 corners in all, however few
  of one sheet; a sheet must be in 6 fitted photos.
- **The fit** has one camera, one ruler (the head's moves) and one bed. Each sheet has its own
  place and turn, its own printed scale along x and y and its own shear, and with `refine` its own
  corners. The print scale is per sheet, not shared, although both come off one printer: sharing
  it gains nothing that shows (a whole photo read from Z 330, 16 synthetic sets at 0.4 px of
  corner noise: 0.020 mm rms shared, 0.021 per sheet), and if the sheets differ by 0.1 % the
  shared scale is the worse (0.024 mm; `cy` 0.10 px rms against 0.06). Each sheet's own size
  still comes out to 0.01 to 0.02 mm (sd), sheet B's 120 mm side the least well.
- **Heights.** The fitted bed is sheet A's plane. Each later sheet has its own plane over it
  (three more numbers: how far its middle stands up, its slope along X and Y), free in every ruler
  fit: stiff card with something under it, or with an edge up, is then not pushed into the bed's
  slope or the camera. The camera's height is measured from the lowest sheet (with corner heights
  on: from the lowest corners of all the sheets, as for one board), since a sheet cannot be below
  the bed. With corner heights on, each sheet's corners keep to their own sheet's plane (mean and
  slope held per sheet), so the sheet's plane and its corners do not trade. One plane for both
  sheets would be better determined when both are down (the bed's slope then comes from 320 mm
  of corners, not sheet A's 200), but a sheet 0.3 mm up would then tilt the bed by 0.14 mm per
  100 mm and show as a step of 0.08 mm between the sheets' corners (the best plane through both). The price: sheet B's step is its height over sheet A's
  plane carried 160 mm on, so it carries that plane's slope error (0.03 to 0.05 mm at 0.2 px).
  A sheet more than 0.2 mm off the bed's plane anywhere is reported in plain words.
  `closeup_calib_solve` frees the corners sideways for the two sheets (`refine`) but leaves their
  heights out unless told `heights: true`: flat card has none worth fitting, and the low-corner
  reference costs about 0.1 mm of camera height when the heights are only noise (true of the
  large board too).
- **The capture plan** is the large board's (63 photos, Z 330 to Z 80), `target` the middle of the
  pair. That middle lies on sheet A, so from close sheet B is in fewer photos: 3 of 9 at Z 80,
  6 of 9 at Z 110 and Z 150, all from Z 195 up.
- **The report** has `sheets`: for each its size as printed (for a ruler), corners, photos and
  flatness, and for sheet B where it was found from sheet A (`offset_mm` along A's x and down its
  page from top-left corner to top-left corner, `turn_deg`), and its plane (`step_mm`,
  `slope_per_100`, `step_max_mm`). The top-level size is sheet A's.
  `closeup_board.png?board=split&sheet=a` (or `b`) is each sheet's page.

How it should compare with the one large board, synthetic, 0.4 px of corner noise, flat sheets,
16 sets each (rms error; the last column is the whole photo read from Z 290 / Z 330):

| Fit | Target | f (px) | aspect | cx / cy (px) | k1 / k2 | e (mm) | Whole photo, rms (mm) | max at Z 330 |
|---|---|---|---|---|---|---|---|---|
| plain | large, 192 corners | 0.07 | 0.00003 | 0.06 / 0.04 | 0.0003 / 0.0003 | 0.007 | 0.013 / 0.015 | 0.04 |
| plain | two sheets, 108 + 60 | 0.05 | 0.00004 | 0.05 / 0.06 | 0.0002 / 0.0003 | 0.016 | 0.018 / 0.021 | 0.05 |
| corners freed sideways | large | 0.07 | 0.00003 | 0.07 / 0.07 | 0.0003 / 0.0003 | 0.008 | 0.021 / 0.024 | 0.06 |
| corners freed sideways (the two sheets' default) | two sheets | 0.05 | 0.00005 | 0.06 / 0.08 | 0.0002 / 0.0003 | 0.024 | 0.027 / 0.030 | 0.08 |
| corners and heights (the large board's default) | large | 0.07 | 0.00003 | 0.06 / 0.06 | 0.0003 / 0.0003 | 0.105 | 0.062 / 0.063 | 0.13 |
| corners and heights | two sheets | 0.05 | 0.00005 | 0.07 / 0.08 | 0.0002 / 0.0003 | 0.116 | 0.071 / 0.072 | 0.16 |

The two sheets give a whole high photo about a quarter to a third worse than the one board, at a
level (0.03 mm) that does not matter; the focal length and the lens terms are no worse, the aspect,
`cy` and the camera's height a little (sheet B is short in y, and the bed is fitted from sheet A).

Noise alone is far below what the recorded photos show (0.17 mm held out), which is the lens
pattern, the print and the paper; flat card should help the last of those. As a check on real
photos, the 2026-12-05 large-board set was read as if it were two sheets (rows 0 to 8 as sheet A,
rows 11 to 15 as sheet B, the two rows between dropped): sheet B came out 220.45 to 220.48 mm down
(220.5 expected), 0.3 to 0.6 mm along and -0.06 degrees from sheet A (the one-board fit's own
corner places, read the same way, say 0.05 to 0.3 mm and -0.05 to -0.10 degrees: mostly the
print), and on a plane sloping about +1.0 to +1.3 mm per 100 mm in Y against sheet A's, which is
what the one-board height map shows for those rows (+0.97 against the whole, -0.09 for the
others). Fit and held-out photos: 0.45 px and 0.17 mm, as for the one board.

Not tried: the two sheets on the machine, detection on card, the tab in a browser.
To run it: `closeup_calib_capture {stage: "board", board: "split", paper_h: <the card's
thickness>, clear: true}` (optionally `target: [x, y]`, LightBurn mm, the middle of the pair;
default (160, 175)), then `closeup_calib_solve {}`.

## M9 design (2026-12-03; nothing built beyond step 0)

What the bridge can know. It knows a line was sent, not that it was burned: the firmware holds
up to about 32 moves in its planner. Progress is therefore a bracket: a floor about 40 moves
behind the last line sent, moved forward only when the position read after the stop matches a
recent target.

- **The same job.** Lines are numbered from the job marker and a chained SHA-256 runs over them.
  The digest is checked at the first burn line, at the resume line and at the last line that had
  been sent. An edit beyond that last line cannot be detected, and the card says so. Any
  mismatch: alarm, nothing moved.
- **Where to resume.** A fully burned line is never burned again, vector or raster. The head
  follows the unfinished line with the beam off as far as the part known to be burned (the floor),
  then the beam comes on. The length burned twice is only the uncertainty of where it stopped.
  No overlap by default (`resume_overlap` 0).
- **The record.** `resume.json` in the plugin's data folder, written atomically by a plugin
  thread at most every 5 s and at every stop: the last seams with their digests and the reader's
  state, the sent index and the floor, the stop position, and a fingerprint (mode, module,
  offsets, backlash, focus, whether the head was homed).
- **Position.** A home is needed only when the position cannot be trusted: after a quick stop
  (M410) if that loses steps (to be measured), a restart, a power loss or released motors.
  Otherwise the position read back at the resume point, within 0.05 mm, is the check.
- **Resuming.** The owner chooses Resume in OctoPrint, arms as today and presses Start in
  LightBurn. The bridge passes the burned part through its reader only (no motion), verifies the
  digests, travels to the resume point, reads the position back, then continues through the
  unchanged arm check. A record left undecided and the same job sent again: refused at its first
  burn. No choice, no burn.
- **Not in the first version:** the rotary. The arm, door and link-guard code is not touched.

Order of work: record a complete LightBurn job, with a dithered image, as a dry run; the pure
module `resume.py` and its tests (written: `tools/offline/resume.py`, outside the installed
package until the bridge calls it); record-only hooks in the bridge; the store and a read-only
"Stopped job" card (shipped as observation only); measurements on the machine (position after
M410, planner depth, what the door does to power and motion); then the pass-over, the approach
and the position check; the Resume commands; validation on scrap.
