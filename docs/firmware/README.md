# Patched controller firmware for the Snapmaker 2.0 (`SM2-4.7.2-ob1`)

Status: 2026-12-07. **Written, compiled and packaged. Not yet installed on any machine.**
Everything below that depends on a real machine is marked "to be confirmed".

OctoBurn works with the stock controller firmware. This optional firmware adds one thing the stock
firmware cannot do: it tells the host on the USB serial port when the filament sensor of the print
head changes. Nothing about laser or CNC work changes.

The firmware is a small patch set on Snapmaker's open-source controller firmware
(`Snapmaker/Snapmaker2-Controller`, tag `v4.7.2`, licence GPL-3.0). The patches are **not in this
repository**: OctoBurn is MIT-licensed, the firmware is GPL. They live in a separate fork of the
firmware, on branch `octoburn/4.7.2-ob1` (three commits on top of `v4.7.2`). Anyone who passes on a
built package must also offer that source, as the GPL requires.

Only the main controller is changed. The touchscreen application, the print head, the laser and the
linear modules keep their own firmware.

## Why

- A job streamed over USB (OctoPrint) leaves the controller in its "idle" state. The stock run-out
  monitor only looks at the filament sensor while a job **started from the touchscreen** is running.
  So in an OctoPrint job the stock firmware does nothing when the filament ends: no pause, no
  message, and the nozzle prints air.
- The only stock way for a host to see the sensor is to poll `M119`, a 13-line reply, every few
  seconds during a print.
- The firmware's own run-out pause must not be used for a streamed job: it throws away the moves
  already queued and relies on the touchscreen to send the file again from a saved line. A host
  stream has no equivalent. So the patched firmware **only reports**; pausing is the host's job.

## What the patched firmware adds

Three changes, each a separate commit in the fork.

1. **Filament sensor changes are announced on the serial port, in every state.**
   With a print head fitted, the controller prints one line when a filament sensor has read a new
   state for one second without interruption. The first state after power-up is printed too.
   No pause, no fault flag, nothing sent to the touchscreen.
2. **`M412` also reports the sensor state.** The stock reply only says whether run-out detection is
   enabled.
3. **A new version string and a capability line**, so the plugin can tell that these lines exist,
   and so the machine accepts the package (it skips a package whose version equals the installed one).

What does **not** change: the saved-settings layout (settings survive the install in both
directions), start-up, the link to the touchscreen, the code that receives updates, and the way a
touchscreen job pauses on run-out.

One visible difference in touchscreen jobs: the stock firmware prints a bare `Filament OUT` /
`Filament IN` on the serial port while a touchscreen job is running. The patched firmware prints the
new form instead (same words, with the extruder number, up to one second later), so there is exactly
one line per change, not two.

## Serial lines and commands the plugin can rely on

All lines end with a single line feed, as the stock firmware's do.

### Capability check

Send `M115` (OctoPrint does this at connect). The patched firmware answers with

```
FIRMWARE_NAME:Marlin SM2-4.7.2-ob1 (Github) SOURCE_CODE_URL:... 
...
Cap:FILAMENT_SENSOR_REPORT:1
```

**Use the capability line `Cap:FILAMENT_SENSOR_REPORT:1`** as the test. The version (`SM2-4.7.2-ob1`,
also the first line of `M1005` and of the start-up banner) is for display and for bug reports; later
builds will be `ob2`, `ob3`, ... and keep the capability line. Without that line, use the stock
method (poll `M119`).

### Pushed line: the sensor changed

```
Filament OUT T0
Filament IN T0
```

- `OUT`: the sensor reads "no filament". `IN`: filament present.
- `T<n>`: extruder number. `T0` for the single-extruder head; `T0` and `T1` for the dual-extruder head.
- No prefix. Exact pattern: `^Filament (OUT|IN) T(\d)$`.
- Printed when a state has held for 1 s. Shorter blips are not reported.
- Printed once after power-up for each sensor (about one second after the print head is found), so
  the lines alone always give the current state.
- Printed in every system state: idle, a streamed job, a touchscreen job, paused.
- Printed between two commands, never inside another reply. While a command blocks the controller
  (`G28`, `M109`, `M190`, a levelling run) the line waits until that command has finished. During a
  print the delay is at most one move.
- Not affected by `M412 S0` / `S1`, which only switch the firmware's own reaction in touchscreen jobs.
- With a laser or CNC head, or no head, no such line is ever printed.

### `M412`: ask for the current state

```
> M412
echo:Filament runout ON
echo:Filament IN T0
ok
```

- First line: stock, unchanged (`ON` / `OFF`).
- Then one line per sensor: `^echo:Filament (OUT|IN) T(\d)$`. None without a print head.
- The state is the same debounced state the pushed lines report, so an `M412` reply and the lines
  after it never contradict each other. (In the first second after power-up there is no debounced
  state yet; the raw value is given and the pushed line follows.)

One pattern for both: `^(echo:)?Filament (OUT|IN) T(\d)$`. To also read the stock firmware's bare
line during touchscreen jobs: `^(echo:)?Filament (OUT|IN)( T(\d))?$`.

### What the plugin should do with them

The plugin does this since the Filament card was added (README, "3D printing: filament"); like the
firmware, that code has not yet run against a real print head.

- At connect: `M115`; if the capability is there, `M412` once for the state.
- During its own print: on `Filament OUT T<active tool>`, run its own pause (retract, lift, park),
  as it would after a polled `M119`.
- Never send `M600`, `M25` or `M76` to this firmware. They are Snapmaker stubs meant for touchscreen
  jobs. `M600` in particular makes the controller *believe* the filament is out (the patched firmware
  then prints `Filament OUT T0`) until the switch next changes.

### Host job state (`M75` / `M77`): looked at, not included

A community patch makes `M75` put the controller into its "working" state so that the stock run-out
pause acts on an OctoPrint job. This patch set does not do that, and adds no "host job" flag either:

- The controller reports one status value to the touchscreen and it is the same for every running
  job; there is no "a PC job is running" value. The only existing way to make the screen show a job
  is the "working" state itself.
- That state arms everything that belongs to a touchscreen job: the run-out and door-open pauses
  that drop queued moves, a stop when the screen is unplugged, power-loss handling, and (on the 20 W
  and 40 W lasers) a shift of every X / Y target by the crosshair offset.

## Building and packaging

Needs Python 3 and about 1 GB of disk for the toolchain, which PlatformIO downloads on first use.

1. Get the firmware fork and check out the branch (it is tag `v4.7.2` plus the three commits).
2. Install PlatformIO Core 6.2.0 in a virtual environment (`pip install platformio==6.2.0`) and put
   that environment's `bin` directory first in `PATH` (the build calls `python`).
3. Build, in the firmware directory:

   ```
   pio run -e GD32F105
   ```

   The image is `.pioenvs/GD32F105/firmware.bin`.
4. Package:

   ```
   pio run -e GD32F105 -t pack
   ```

   This writes four files into `release/`. The one to install is the container
   `Snapmaker_V4.7.2-OB1_<date>.bin_<date>.bin` (the doubled date is the packer's own naming).

Measured with PlatformIO Core 6.2.0, platform `ststm32` 20.1.0, GCC 7.2.1:

| | Flash (bytes) | Static RAM (bytes) |
|---|---|---|
| `v4.7.2` unmodified | 287,176 | 72,984 |
| + sensor announcement | 287,568 | 73,000 |
| + `M412` state | 287,696 | 73,000 |
| + version and capability | 287,736 | 73,000 |
| available | 452,608 | 98,304 |

Things to know:

- **Change the version for every build that will be installed.** The version comes from
  `SHORT_BUILD_VERSION` in `Marlin/src/inc/Version.h`; the packer reads it from there. The machine
  skips a package with the installed version, and users report that the touchscreen can go on using
  an earlier package of the same name. Use `ob2`, `ob3`, ...
- Builds are not bit-for-bit repeatable: the image contains the compile date and time.
- Our build of the unmodified `v4.7.2` has the same size and entry point as Snapmaker's released
  4.7.2 image but is **not byte-identical** to it (the code is laid out slightly differently). So the
  toolchain is not proven to reproduce the official binary.
- A host-side test of the announcement logic (debounce, first state, blocked controller, two sensors,
  clock wrap) runs the fork's own source text on a PC. It does not replace a test on the machine.

## Installing

The same way as an official update:

1. Copy the container file to a USB stick. Keep the official package (below) on the same stick.
2. Plug the stick into the controller. On the touchscreen: **Files > USB**, choose the file, confirm
   the update.
3. Wait. The controller restarts by itself. **Do not switch the machine off during the update.**

To be confirmed on the first install: that the touchscreen offers a controller-only package with
this file name, and how it shows the version `V4.7.2-ob1`. Users report that a community
controller-only package with a suffixed version installs this way.

## Going back to stock

Install Snapmaker's official package the same way. Its controller version string differs from the
patched one, so it is accepted.

- Controller 4.7.2 is in the official Snapmaker 2.0 packages **V1.20.2, V1.20.3 and V1.21.0**
  (about 78 MB each). The controller part is the same file in V1.20.3 and V1.21.0.
- Download from the links in Snapmaker's forum thread "Snapmaker 2.0 Firmware Updates and Downloads"
  (the files are named `Snapmaker2_V<version>.bin`), and compare the MD5 given in the post.
- Choose the release the machine already runs (shown on the touchscreen's About page), so that only
  the controller is rewritten.
- Saved settings (steps, offsets, the bed mesh) are kept in both directions.

**Going back needs a patched firmware that still starts.** See the next section.

## Risks and the recovery path

What is known, and how:

| | Status |
|---|---|
| The update is received by the controller's **application**, not by its boot loader. The touchscreen sends the image, the application stores it and restarts; something below the application copies it into place. | Read in the firmware source. |
| The application switches the touchscreen's power on at start-up. A firmware that does not start leaves the screen dark, and then the USB-stick route is gone. | Read in the source; matches a user's report. |
| The patch set does not touch start-up, the touchscreen link or the update receiver, and with a laser head fitted its new code does nothing but return. | By construction and review. Not run. |
| The image boots. | **Not established** until the first install. |
| A way to load firmware without a working application. A community tool from 2020 talks to the boot loader over the USB serial port right after power-on. | Reported; **not confirmed on a current machine, not tried.** |
| Snapmaker support has a controller update tool for dead controllers. | Reported by users. Not public. The official advice for a dead controller is to contact support. |
| Debug port (SWD) on the controller board. | Reported to exist (unpopulated contacts; one user pressed a plug in). Location and pin order not found. |
| The chip is read-protected: a debugger cannot read it, and removing the protection **erases everything, including the boot loader**. No copy of the boot loader is public. | Reported by the user who did it. |

Consequences:

- If a custom firmware does not start, there is **no confirmed way back** short of Snapmaker support,
  an unconfirmed community tool, or a new controller. SWD is not a fallback unless a copy of the boot
  loader has been saved first.
- This is why the patch set is small, stays out of the start-up path, and why the first install is
  done with the laser head fitted (the new code is then idle) and includes a trip back to stock.
- Power loss during an update is the other way to lose a controller, with any firmware.

## Checklist for the first install

The owner is present for all of it. Stop at the first step that does not match.

**Before**

- [ ] The official package for the installed release is on the stick and its MD5 matches.
- [ ] Decide what to do if the controller does not come back (support contact; the community
      boot-loader tool downloaded and read). Proceed only if that risk is accepted.
- [ ] Record the current state: touchscreen About page (all versions), and from the terminal `M1005`,
      `M1006`, `M115`, `M503`, `M420 V`, `M412`, `M119`. Save the OctoPrint serial log.
- [ ] Back up OctoBurn's settings and calibration files.
- [ ] Laser head fitted, bed empty, door closed, no job running, nothing else changed that day.
- [ ] Checksum of the package on the stick matches the one recorded at build time.

**Install, laser head fitted**

- [ ] Install from the touchscreen. Do not switch off. Note what the screen shows.
- [ ] The touchscreen comes back to its home page and shows the laser head.
- [ ] About page: controller version shows the new version.
- [ ] `M1005`: first line `Marlin SM2-4.7.2-ob1`; the `PACKAGE:` line ends in `V4.7.2-ob1`.
- [ ] `M115`: contains `Cap:FILAMENT_SENSOR_REPORT:1`.
- [ ] `M412`: the stock line only (no print head, so no state line), then `ok`.
- [ ] `M503` and `M420 V` equal the recorded ones.
- [ ] No line starting with `Filament` appears on the terminal at any time.
- [ ] Home, jog, door open / close, lights, camera, OctoBurn's mode and status: as before.
- [ ] One short attended laser job that was run before (for example the calibration crosses) lands
      where it did.

**Prove the way back, same session**

- [ ] Install the official package. `M1005` shows `SM2-4.7.2` again; settings unchanged.
- [ ] Install the patched package again. Repeat the three version checks.

**Later, print head fitted** (needs a power cycle to change heads)

- [ ] About one second after start-up: one line, `Filament IN T0` or `Filament OUT T0`, matching
      what is in the head.
- [ ] `M412` gives the same state. Compare with `M119` and write down which `M119` word means
      "present".
- [ ] Pull the filament out: `Filament OUT T0` within about two seconds. Push it in: `Filament IN T0`.
- [ ] Flick the filament past the switch for less than a second: no line.
- [ ] During `G28`: pull the filament; the line appears when homing ends.
- [ ] Touchscreen job: let the filament end. The machine pauses and the screen asks for filament
      exactly as before; the terminal shows one `Filament OUT T0`. Resume from the screen works.
- [ ] OctoPrint job, small test print: pull the filament. The line appears, the firmware does **not**
      pause, the print goes on until the host stops it. No stutter in the motion.
- [ ] OctoPrint's terminal shows no parsing errors around the new lines and the temperature graph is
      unaffected.
