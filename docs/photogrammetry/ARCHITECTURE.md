# OctoBurn photogrammetry: architecture and software selection

Draft, 2026-11-29. Fork-only document. Code references are to `octoprint_laserheightprobe/` at `984fda8`.
Licences, versions and wheel sizes were read from PyPI and GitHub on 2026-11-29; anything not checked is listed in section 7.

## 1. Component architecture

Rule: new logic lives in pure modules (numbers in, numbers out, numpy/cv2 imported lazily through `closeup_libs`). `__init__.py` only gains thin API commands.

| Module | Kind | Responsibility |
|---|---|---|
| `stereo_plan.py` (new) | pure | Poses for one stereo pass (box, Z, overlap), in the tile format `CloseupJob` already runs. Reuses `CameraModel.footprint`, `closeup_plan` limits and shadow columns. |
| `safe_descent.py` (new) | pure | The single rule turning a `HeightField` into the lowest head Z allowed (section 3). |
| `photoset.py` (new) | pure I/O | One folder = JPEGs + `set.json` (poses, model dict, `d_bed`, `o`, map id). A superset of today's `closeup/last/tiles.json` (`__init__.py:2444`). Shared by the worker, fixtures and offline export. |
| `sheet_calib.py` (in progress) | pure | Intrinsics refinement from a flat textured sheet; returns a `CameraModel` dict plus residuals. |
| `stereo.py` (in progress) | pure | Plane sweep over N photos via `CameraModel.pixel_maps` → height grid + sigma grid. |
| `height_source.py` (new) | pure | `HeightField`, the providers, fusion. |
| `locate.py` (new) | pure | Objects (box, top height, upper bound) from a `HeightField` and the ortho image. |
| `stereo_worker.py` (new) | process entry | `python -m …stereo_worker <photoset>`: reads a set, runs calibration check / stereo / locate, writes a result. |
| `headcam.py`, `closeup_job.py`, `__init__.py` | hardware | Unchanged capture and motion; new commands only. |

Since 2026-12-08 the modules of this table that exist but that the plugin does not import yet
(`sheet_calib.py`, `stereo.py`, `locate.py`, and the fusion rule, `fusion.py`) are in `tools/offline/`,
outside the installed package. The tests and `tools/photogrammetry.py` import them under the
package's name as before (`tests/conftest.py`). Wiring one into the plugin means moving it back
into `octoprint_laserheightprobe/`: `tests/test_imports.py` fails if the package imports a
module that is not installed with it.

Data flow:

```
stereo_plan ─tiles─▶ CloseupJob (moves, M114 check, headcam.capture) ─▶ photoset on disk
photoset ─▶ [worker] sheet_calib check ─▶ stereo ─▶ HeightField("stereo")
probe map / red-dot map (height_map.json) ─▶ HeightField("probe" | "red dot")
fuse(...) ─▶ HeightField ─┬▶ .surface() ─▶ compositor.compose / base_canvas (ortho for LightBurn)
                          ├▶ locate ─▶ close-up box + object top (focus height)
                          ├▶ safe_descent ─▶ next pass Z / closeup_plan `h`
                          └▶ .to_points() ─▶ heightmap.build (firmware mesh, optional)
```

### `HeightSource` interface

```python
class HeightField(object):           # immutable; B frame, mm
    x0, y0, step                     # grid origin and pitch
    h                                # float32 [ny, nx], height above datum; NaN = invalid
    sigma                            # float32 [ny, nx], 1-sigma; inf = invalid
    datum                            # dict: zero ("camera-calibration bed", i.e. surface_ref), d_bed
    source                           # "probe" | "red dot" | "stereo" | "fusion"
    provenance                       # created, input ids (photo-set hash, model.created, map created), params, lib versions
    def surface(self): ...           # callable(x, y), same contract as compositor.surface_from_map
    def valid(self, max_sigma): ...  # the validity region as a mask
    def upper(self, k=3.0): ...      # h + k*sigma; invalid cells = +inf  (the only thing safety code reads)
    def to_points(self): ...         # samples for heightmap.build

class HeightSource(object):
    name = ""
    def available(self, state): ...  # (bool, reason) without moving anything
    def field(self, state): ...      # HeightField, or raises CloseupError
```

- **ProbeSource**: wraps the stored map exactly as `_closeup_bed` does (`__init__.py:2530`); sigma = the map's reported worst miss; valid inside the probed footprint.
- **RedDotSource**: `_closeup_object` (`:2547`) including its footprint + `OBJECT_MARGIN` mask; sigma = `DotModel.mm_per_px` × calibration residual.
- **StereoSource**: loads the worker's result; sigma from the cost-curve sharpness and view count.
- **FusedSource** (one rule):
  1. *Anchor*: `b = median(h_anchor − h_stereo)` over anchor samples where stereo is valid. Needs ≥ 3 samples and MAD ≤ 0.3 mm, otherwise fusion is refused and both are shown (no averaging of disagreeing data). Stereo becomes `h_stereo + b`.
  2. *Per cell*: both valid and within 3·√(σ₁²+σ₂²) → inverse-variance mean. Only one valid → that one (probe/red dot fill the low-texture holes). Both valid but disagreeing → take the **higher**, set sigma = |difference|, flag `conflict`.
  3. `upper()` of a fusion is never below the larger of its inputs' uppers.

### Refactor of `__init__.py`

- `_closeup_bed` / `_closeup_object` become ~10-line calls into `height_source.py`; add `_height_field(config, model)` choosing by a new setting `height_source` (an enumeration next to `CLOSEUP_BASES`, `settings.py:262`).
- `_closeup_make` (`:2625-2628`) takes `tile_surface` from `field.surface()`; `_closeup_object_check` (`:2357`) and `_api_closeup`'s `h_plane` (`:2397-2410`) read `field.upper()`.
- `COMMAND_PERMISSIONS` (`:284`) gains `stereo_plan`, `stereo`, `objects` (all `PROBE`). The stereo capture is a `CloseupJob` whose `compose` callback starts the worker, so `_running()`, `_hold`, `lock_out` and `abort` apply unchanged.

## 2. Where compute runs

| Option | For | Against |
|---|---|---|
| Thread in OctoPrint | simplest; matches `_closeup_make` today | Python-level numpy loops hold the GIL for a minute or more: the Tornado loop, GRBL bridge pump, link guard, door/air loops share it. A cv2 crash or OOM kills OctoPrint. Cancel only at checkpoints. |
| **Subprocess (same interpreter)** | isolation, second core, kill-to-cancel, memory cap; zero new dependencies | ~100 lines of runner; arrays exchanged as `.npy` files |
| Sidecar container | could host heavy tools | a second deployment unit; unacceptable upstream; nothing here needs it |

**Recommendation: a subprocess** started with `sys.executable -m octoprint_laserheightprobe.stereo_worker`, `os.nice(10)`, `OMP_NUM_THREADS=OPENBLAS_NUM_THREADS=1`, `cv2.setNumThreads(1)`, `RLIMIT_AS` ≈ 1.5 GB. One core stays free for OctoPrint's serial and safety loops, which is the deciding reason on a 2-core box driving a laser. The pure functions take `progress(done, total)` and `should_stop()` callbacks, so tests call them in-process.

Progress and cancel: the worker prints JSON lines on stdout; a small reader thread forwards them through the existing `_on_message(dict(type="progress", mode="stereo", done, total, message))`. `abort` (already `VIEW` permission) terminates the process. A non-zero exit or missing result file is an error message, never a partial height field.

## 3. Capture strategy

Geometry: camera height above a surface at height h is `H = Z − 10.8 − h`; ground sample `GSD = H / f`; fy = f × 0.9385, so a photo covers 1.258·H across X and 1.675·H along Y.

Triangulation error for two views with baseline B and matching error σ_d (px):

```
σ_h = H² / (f · B) · σ_d  =  GSD · σ_d / (B / H)
```

Worked numbers at h = 0, 60 % overlap in X (B/H = 0.50):

| Z | H mm | GSD mm/px | footprint mm | B mm | σ_h at 0.25 px | σ_h at 0.5 px |
|---|---|---|---|---|---|---|
| 330 | 319.2 | 0.392 | 402 × 535 | 161 | 0.20 | 0.39 |
| 200 | 189.2 | 0.232 | 238 × 317 | 95 | 0.12 | 0.23 |
| 150 | 139.2 | 0.171 | 175 × 233 | 70 | 0.09 | 0.17 |
| 100 | 89.2 | 0.110 | 112 × 149 | 45 | 0.05 | 0.11 |

Consequences:

- Overlap, not Z, sets B/H. 60 % gives 0.50 in X (0.67 in Y); 75 % halves that and doubles σ_h. Use **60 % with a 3 × 3 block** so every point has ≥ 3 views and both baseline directions; the head-shadow columns (`closeup_shadow_frac`) are masked, which is why 50 % is too thin.
- Pose error δB gives a depth error `H · δB / B`: 0.1 mm → 0.2 mm at B/H = 0.5, at every Z. It is common to bed and object in the same views, so *relative* height errs only by `h · δB / B` (0.01 mm for a 20 mm object at Z330). Absolute height therefore needs an anchor (bed plane seen in the same photos, or probe/red dot). Keep the existing one-direction approach (`closeup_approach_mm`).
- Even the Z330 overview resolves heights to ~0.4 mm worst case: enough to gate descent, not to focus.

Coarse-to-fine:

1. **Pass 0**, Z ≥ 290 (existing overview height, above `TRAVEL_FLOOR`): 3–5 photos spanning the bed, 5–8 mm plane steps over 0…`closeup_max_height`. Output: coarse field, objects.
2. **Pass 1**, per object, at the Z allowed by the rule below (typically 150–200): 3 × 3 block, plane range narrowed to pass 0 ± 3σ.
3. **Pass 2** (optional), Z ≈ top + stand-off: the normal close-up tiles double as the finest stereo set.

Safety rule (in `safe_descent.py`, exhaustively tested):

```
U     = max over the hood sweep footprint (+ closeup_hood_radius) of field.upper(k=3)
        invalid cell → h_ceiling (closeup_max_height until a pass has measured it)
Z_min = hood_touch_z + U + closeup_min_clearance
Z_next = max(Z_min, 10.8 + U + (Z_prev − 10.8 − U) / 2)    # never more than halve the camera-to-top distance per pass
```

Stereo may always *raise* the user's stated height (refuse the plan); it may *replace or lower* it only when ≥ 95 % of the footprint is valid at σ ≤ 1 mm. No confidence means no descent: the head stays at the last proven Z and the UI asks for a probe or red-dot reading.

## 4. Software evaluation

Sizes are the Linux x86-64 wheel for CPython 3.10. The container is `python:3.10-slim-bullseye` (glibc 2.31), so manylinux_2_28 wheels install.

| Software | Licence | (a) ship as dep of MIT plugin | (b) personal offline | Weight on 3.10 | Use here | Verdict |
|---|---|---|---|---|---|---|
| numpy | BSD-3 | yes | yes | 2.2.6 is the last 3.10 release, 17 MB | everything | **runtime (existing `closeup` extra)** |
| opencv-python-headless | Apache-2.0 | yes | yes | 5.1.0.95 abi3, 58 MB | remap, calibration, ChArUco, morphology, components | **runtime (existing extra)** |
| Pillow | MIT-CMU | yes | yes | 12.3.0 last for 3.10, 7 MB | already in upstream CI; cv2 covers imaging | not needed for new code |
| scipy | BSD-3 | yes | yes | 1.15.3 last for 3.10, 38 MB | `least_squares`, `ndimage` | dev/validation only; runtime uses a small numpy Gauss-Newton |
| scikit-image | BSD-3 | yes | yes | 0.25.2 last for 3.10, 15 MB + scipy | segmentation extras | not needed |
| numba (+ llvmlite) | BSD-2 / Apache-2.0 w. LLVM exc. | yes | yes | 4 + 60 MB, JIT warm-up, version-pinned to numpy | speeding the sweep | not needed; revisit only if profiling demands |
| COLMAP / pycolmap | BSD-3 (dependencies licensed separately) | legally yes, practically no | yes | pycolmap 4.2.1 cp310 CPU wheel 38 MB | independent check: triangulation and bundle adjustment with our known poses; dense needs CUDA | **dev/validation only, the chosen offline tool** |
| OpenMVS | AGPL-3.0 | **no** | yes | C++ build, CUDA optional | CPU dense cloud from a COLMAP model | validation only, only if no NVIDIA GPU; never imported or shipped |
| OpenMVG | MPL-2.0 | no (C++ toolchain) | yes | source build; last release v2.1, Dec 2023 | SfM | not needed |
| Meshroom / AliceVision | MPL-2.0 | no | yes | multi-GB app | full pipeline | not needed |
| Open3D | MIT | legally yes | yes | 0.20.0 cp310 wheel **401 MB** | viewing, cloud-to-cloud comparison | dev only, optional |
| Playwright | Apache-2.0 | n/a | yes | 54 MB + Chromium | UI smoke test | dev only |
| MobileSAM / SAM | Apache-2.0 | no (torch, >500 MB) | yes | weights tens of MB + torch | ML segmentation | not needed |
| U²-Net (`u2netp.onnx`) | Apache-2.0 | possible via `cv2.dnn`, no new package | yes | 4.6 MB model (full `u2net` 176 MB) | flat objects with no height signal | fork-only fallback, unproven |
| rembg / onnxruntime | MIT | no: rembg needs ≥ 3.11; onnxruntime's last 3.10 wheel is 1.23.2 | yes | 17 MB+ | wrapper for the above | not needed |
| Ultralytics YOLO | AGPL-3.0 | **no** | yes | torch | detection | rejected |

OpenCV notes:

- **SIFT** is in the main module and the PyPI wheels since 4.3.0 / 3.4.10 after the patent expired; SURF stays non-free and absent. Not needed anyway: with known poses there is no feature matching.
- **ArUco / ChArUco** are in main `objdetect` in 5.x and `cv2.aruco` exists in the headless 5.1.0 wheel (`CharucoDetector`, `ArucoDetector`). In the 4.x line `aruco` is still listed under contrib while upstream OctoBurn already uses it from the plain wheel at ≥ 4.8.
- **`sfm`** is contrib-only and needs Ceres, glog and gflags at build time; it is absent from the plain wheel. Do not depend on it.
- 5.x reorganised `calib3d`/`features2d` into `calib`, `stereo`, `geometry`, `features`; `cv2.calibrateCamera`, `solvePnP`, `remap`, `StereoSGBM_create` still resolve in 5.1.0, but `cv2.AKAZE_create` does not. `>=4.8` now resolves to 5.x on a fresh install, so test both.

**Decisions.** Runtime set = **numpy + opencv-python-headless, unchanged `closeup` extra, nothing added**. Object location is classical: height above the fitted bed plane > max(1 mm, 3σ) → morphology → `connectedComponentsWithStats`; for sub-millimetre objects, difference against an empty-bed overview. Offline ground-truth check = **COLMAP on the development workstation** (not the LXC), fed by a fork-only `tools/export_colmap.py` that writes `cameras.txt` / `images.txt` from a photoset with poses held fixed. Physical truth (granite slab 9.82 mm, BLTouch) outranks any software comparison.

## 5. Testing and tooling

- **Synthetic**: `compositor.render_photo` already renders a textured raster on an arbitrary `surface(x, y)` with occlusion. Tests: plane, step, slope, dome within 0.2 mm; blank raster → invalid; perturbed pose 0.1 mm → error within the section 3 prediction; fusion and `safe_descent` as table-driven tests.
- **Recorded fixtures**: `tests/data/stereo/<set>/`, at most 3 sets and 5 MB total in the repo. Crop each photo to the region of interest and shift `cx, cy` in the stored model, which is exact and keeps a 9-photo set under 1 MB. Full-size sets live in `~/octoburn-data/sets` (outside git); tests that need them skip unless `OCTOBURN_DATA` is set.
- **Hardware fakes**: extend `tests/fakes.py` with a `FakeHeadcam` that renders the photo for the pose `FakeSnapmaker` is at, so the whole capture → worker → field path runs with the real `CloseupJob`.
- **UI smoke** (fork-only, nightly): OctoPrint 2.0.2 with its virtual printer, Playwright Chromium, assert the tab binds with no console errors and the new buttons post the right commands. Upstream keeps its static guards (`test_js.py`, `test_templates.py`).
- **CI matrix** (fork): 3.10 with the floor pins (numpy 1.24-era / opencv 4.8) and with latest-for-3.10 (numpy 2.2.6, opencv 5.1); 3.13 with latest. Upstream stays single 3.13.
- **Lint/format/types**: `ruff check` + `ruff format --check` on new modules only (per-file include); `mypy` advisory on the pure modules. `requires-python` is `>=3.10`, the oldest version the tests run on; the code keeps to what 3.9 can parse (ruff's target), so no `match` or `X | Y` annotations.
- **Slow suite** (811 tests, 7.5 min): work with the affected files; mark new tests over 2 s `slow`; `--durations=25` in CI; render synthetic photos once per session at reduced size (scaled model); try `pytest-xdist` on the fork before proposing it. Always `timeout 600`.

## 6. Upstream PR sequence

0. **Issue**: goals 1–3, this split, ask for the maintainer's preference.
1. **`height_source.py` extraction**, no behaviour change, existing tests untouched plus unit tests. Accepted because it shrinks `__init__.py`.
2. **`stereo.py` + synthetic tests**, not wired. Pure, optional, no new dependency.
3. **`stereo_plan.py` + `safe_descent.py`**, pure, table-driven tests. Safety logic reviewable in isolation.
4. **Wiring**: `photoset.py`, worker, `stereo` commands, `height_source` setting, README section. Feature off unless selected.
5. **`locate.py` + "find objects"** button filling the close-up box.
6. **Fusion** provider and setting value.
7. **`sheet_calib.py`** as an optional calibration check, only if wanted (upstream already has ChArUco + burned crosses).

Fork-only: PLAN and this file, ruff/mypy config, CI matrix, Playwright job, large fixtures, COLMAP/OpenMVS tooling, any ML segmentation.

## 7. Open risks and unknowns

| Risk | Resolution |
|---|---|
| Camera constants disagree (`camera_model.py` says e ≈ 5; this brief uses Z − 10.8) | `sheet_calib` on this machine; record in the model, never hard-code |
| Camera model valid only inside its calibrated `z_range`; `headcam_z` is limited to 200–310 | calibrate over the full range before trusting Z330 stereo, or cap pass 0 at 310 |
| Stereo fails on low texture, specular or dark material | explicit invalid cells; fusion; optional sacrificial textured paper |
| Head shadow and room light change between photos | mask shadow columns; normalised (ZNCC) cost; measure on fixtures |
| Runtime on 2 cores unknown | benchmark the worker on the LXC at M2; budget 60 s for pass 0, else halve resolution |
| OpenCV 4.8 vs 5.x API drift | CI matrix above |
| Occlusion at tall edges inflates object boxes | take the edge from the highest-Z pass; `locate` reports upper bounds |
| Maintainer may decline or restructure | issue first; every PR stands alone |
| Not verified here | SIFT patent date (taken from opencv-python README; opencv.org returned 403); whether the *contrib* PyPI wheel contains `sfm`; that Meshroom's depth maps require an NVIDIA GPU; that `u2netp.onnx` loads in `cv2.dnn`; whether the workstation has a CUDA GPU for COLMAP dense; all runtime and accuracy figures (computed, not measured) |

## 8. The touchscreen link (`screenlink.py`)

The touchscreen keeps its own calibrations. The link reads them, compares, and can write the
camera calibration. It is meant to grow: a touchscreen app that accepts a focus height or a
thickness would get one more entry in `ALLOWED` and one more push; the comparison's rows are
already there.

**Requests** (only these; `ScreenClient.request` refuses any other before sending):

| Request | Token | Answer |
|---|---|---|
| `POST /api/v1/connect`, form `token=` (the kept one, or nothing) | | 200 `{"token", "series", ...}`. A token accepted before is taken back without a tap. 403 while another session is held or waits |
| `GET /api/v1/status?token=` | yes | 200 JSON (`laserFocalLength`, `offsetX/Y/Z`, `homed`, `toolHead`, `isEnclosureDoorOpen`, `moduleList`, ...). 204 until accepted on the screen. 401 when the session is gone |
| `POST /api/v1/disconnect`, form `token=` | yes | Ends the session. The acceptance stays |
| `GET /api/request_10w_laser_camera_calibration` | no | 200 `{"points": [{x, y} x 4], "corners": [{x, y} x 4]}`, 204 with none |
| `POST /api/set_10w_laser_camera_calibration_matrix?matrix=<that JSON>` | no | 200. The text is stored as it is |

The touchscreen drops a session it has not heard from for 5 s, also one that waits to be
accepted, so a waiting request is polled every second by a thread (90 s at most). It URL-decodes
the `matrix` once more than HTTP asks for, so the text is written with no `%` and no `+`.

**What the camera calibration means.** Worked out from the touchscreen's calibration routine
and from Luban's use of the result, then checked against the head camera's model:

- `corners`: machine X, Y of the beam at the four corners of a square (100 mm on the A350 and
  A250, 80 mm on the A150) around the middle of the machine's travel, burned at the bare bed's
  focus. Order: back left, back right, front right, front left.
- `points`: those corners in the photo taken from one head position (A350 X232 Y178 Z290, A250
  X186 Y130 Z230, A150 X155 Y82 Z150), in pixels of the upright 1024 x 1280 photo (the camera's
  picture turned 90 degrees, the same one `headcam.py` fetches), x right and y down. The
  touchscreen finds them as the crossings of four fitted lines and keeps whole pixels; Luban's
  manual calibration writes fractions.
- Luban takes its photo from the same position, raised by the material's thickness, and maps it
  to the bed with the perspective transform through the four pairs, treating `corners` as
  millimetres from the machine's zero.

So OctoBurn's points are `CameraModel.project(pose, corners at height 0, d_bed)`: the lens terms,
`t`, `e` and `bed_ref` all enter. Check (`tests/test_screenlink.py`): the calibration this
machine's touchscreen held, made before the kit setting, against the camera model of the same
frame: 2.9 px at the worst corner (1.0 mm at the bed; two of its corners were set by hand in
Luban), 2.3 px rms. Swapped corner order or the camera's place instead of the beam's is more than
30 px off.

**The kit setting.** The photo position and the corners are machine coordinates as numbers. With
the touchscreen's Quick Swap Kit setting on, machine Y and Z are 15 lower for the same place, so
the same numbers put the head 15 mm further back and 15 mm higher, and the square the touchscreen
would burn is centred at Y171, not Y178. The camera's XY relation to a bed point with the same
numbers is unchanged; only the height is, so an old calibration is about 5 % out in scale (13 px,
4.8 mm at the corners). A push is right in either frame as long as OctoBurn's camera model is in
the machine's present frame, which `_frame_file_guard` checks. Z290 is then 15 mm above the
heights the model was calibrated at (`z_range`): the points are an extrapolation, said in the
preview, refused beyond 50 mm.

**Not done.** Four points give Luban a perspective transform with no lens terms: away from the
square its photo is still off by the lens's distortion. The points could be chosen to spread
that error. The touchscreen's `headerOnlineSyncId` (it notices a changed laser module after its
own calibration) is not touched by a write.

## Sources

- COLMAP licence and GPU/known-pose notes: https://github.com/colmap/colmap/blob/main/LICENSE , https://colmap.github.io/faq.html , https://pypi.org/project/pycolmap/
- OpenMVS: https://github.com/cdcseacave/openMVS (AGPL-3.0; CUDA optional in BUILD.md)
- OpenMVG: https://github.com/openMVG/openMVG · AliceVision/Meshroom: https://github.com/alicevision/AliceVision/blob/develop/COPYING.md , https://github.com/alicevision/Meshroom
- Open3D: https://github.com/isl-org/Open3D/blob/main/LICENSE , https://pypi.org/project/open3d/
- OpenCV: https://github.com/opencv/opencv/tree/5.x/modules , https://github.com/opencv/opencv_contrib/tree/4.x/modules/sfm , https://github.com/opencv/opencv-python#frequently-asked-questions , https://pypi.org/project/opencv-python-headless/
- PyPI: https://pypi.org/project/numpy/2.2.6/ , https://pypi.org/project/scipy/1.15.3/ , https://pypi.org/project/scikit-image/0.25.2/ , https://pypi.org/project/numba/ , https://pypi.org/project/llvmlite/ , https://pypi.org/project/pillow/12.3.0/ , https://pypi.org/project/onnxruntime/1.23.2/ , https://pypi.org/project/rembg/ , https://pypi.org/project/ultralytics/ , https://pypi.org/project/playwright/
- Segmentation models: https://github.com/ChaoningZhang/MobileSAM , https://github.com/xuebinqin/U-2-Net , https://github.com/danielgatis/rembg
- OctoPrint image base: https://github.com/OctoPrint/octoprint-docker/blob/master/Dockerfile
