# Photogrammetry plan (fork: trgall/octoburn, branch `photogrammetry`)

Status: draft, 2026-11-29. This file lives only on the fork's integration branch and is never
part of an upstream pull request.

## Goal

Give OctoBurn a camera-only way to find what is on the bed and how tall it is, so the close-up
image LightBurn sees is a true orthographic view and the focus height is known without a probe.

OctoBurn already has: the GRBL bridge, the 10W head-camera capture, a calibrated `CameraModel`
(`camera_model.py`), a compositor that orthorectifies onto a `surface(x, y)` callable
(`compositor.py`), and two height sources (BLTouch probe grid, red-dot triangulation).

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

Each milestone ends in something testable; hardware steps need Tim at the machine.

- [ ] **M0 Bring-up.** OctoPrint on Proxmox with the USB cable moved; install OctoBurn with the
      `closeup` extra; set `headcam_url` to the touchscreen and `bridge_allow` for LightBurn;
      confirm flat mode works with no probe fitted (unverified upstream); run OctoBurn's own
      ChArUco + burned-cross calibration. Nothing below means anything until this is done.
- [ ] **M1 Fixtures.** Capture and commit a small set of real photo sets with poses and ground
      truth (granite slab 9.82 mm, a stepped block, a curved piece, a low-texture piece), plus a
      synthetic renderer test using `compositor.render_photo` so stereo can be tested with an
      exact known surface. Decide fixture size limits (Git LFS or downscaled).
- [~] **M2 `stereo.py` (pure).** Built 2026-11-29 with a prerequisite, `sheet_calib.py` (camera
      self-calibration from any flat textured sheet, no ChArUco), and `tools/photogrammetry.py`
      (offline CLI). Synthetic tests pass within 0.2 mm; the granite ground-truth test still
      waits on M1. See "M2 results" below. Original scope: Plane-sweep over N photos using `CameraModel.pixel_maps`;
      outputs height grid, confidence grid, and a height-map dict compatible with
      `compositor.surface_from_map`. Tests: synthetic planes, steps and slopes within 0.2 mm;
      real granite set within 0.3 mm of the sensor; low-texture input yields low confidence.
- [ ] **M3 Height-source interface.** A small provider abstraction (probe grid, red dot, stereo)
      with one fusion rule, extracted from `_closeup_bed` / `_closeup_object`. First upstream
      PR candidate, since it is a refactor with no behaviour change.
- [ ] **M4 Capture planning + API.** Plan the overlapping stereo poses (extend `closeup_plan`),
      run them through the existing close-up job, expose one API command and a settings choice.
- [ ] **M5 `locate.py` (pure).** Segment objects from height + image, return boxes and a top
      height per object; UI button "find objects" fills the close-up box.
- [ ] **M6 Machine validation.** Burn-test: crosses placed from the ortho image land within
      0.3 mm on objects of three heights. Record results in this folder.
- [ ] **M7 Upstream.** Issue, then PRs in order M3, M2, M4, M5, each with docs.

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
- Known faults: at the rim of the photo coverage, where all photos lie on one line, the paper's
  10 mm grid matches itself at a false height with high confidence; `poses.json` written by the
  capture tool is not valid JSON after a re-run (the CLI reads it tolerantly).
- Next: require baselines in two directions before trusting a cell; a real ground-truth set
  (M1); fuse with the red dot or probe on low-texture tops (M3).
