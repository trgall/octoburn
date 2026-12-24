<p align="center"><img src="octoprint_laserheightprobe/static/img/octoburn-256.png" alt="OctoBurn" width="160"></p>

# OctoBurn

**New here? Start with the [user guide](docs/USER_GUIDE.md)**, the everyday workflows with
screenshots. This README is the reference.

| If you want to | Read |
|---|---|
| Install this fork, update it, connect LightBurn | [docs/INSTALL.md](docs/INSTALL.md) |
| Get from a fresh install to a first safe burn | [docs/FIRST_SETUP.md](docs/FIRST_SETUP.md) |
| Calibrate the camera | [docs/CALIBRATION.md](docs/CALIBRATION.md) |
| 3D print with OctoBurn installed: bed mesh and filament | [docs/PRINTING.md](docs/PRINTING.md) |
| Look up a message | [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) |
| Find out why it did something by itself (a Z hop, a close-up, a disarm, a cancelled print) | [docs/WHY_IT_DOES_THAT.md](docs/WHY_IT_DOES_THAT.md) |
| Look up a word | [docs/GLOSSARY.md](docs/GLOSSARY.md) |

OctoBurn is an OctoPrint plugin for the Snapmaker 2.0 A350's lasers, the 10W and the 2W
infrared. LightBurn drives the machine through it, and OctoBurn handles what LightBurn cannot see.
It finds the focus with the probe, the red dot or a height map the printer follows. It
measures objects on the rotary, gives LightBurn a sharp close-up camera, corrects backlash, keeps
the laser module off objects beside the work and runs the air purifier. It refuses to fire with
the door open or the laser unseated.

OctoBurn works with OctoPrint and is not affiliated with or endorsed by OctoPrint, Gina
Häußge or Snapmaker. OctoPrint is a registered trademark (see https://octoprint.org/trademark/),
and Snapmaker is a trademark of its owner. The logo is adapted from the OctoPrint logo and is not
covered by this project's MIT licence; see [NOTICE](NOTICE). The plugin's internal identifier is
`laserheightprobe`.

Website: **https://octoburn.cns.me**. Films on YouTube: [the 30 s trailer](https://youtu.be/r6Z2eJupoSw) and [how it works](https://youtu.be/d7_Ms80WSM8).

<p align="center"><img src="docs/img/rotary-burn.gif" alt="The laser module over a steel bottle in the rotary chuck; the bottle slides back and forth under a small white beam spot as each line burns" width="640"></p>
<p align="center"><strong>Don't you wish your laser did Z like mine? Don't you?</strong></p>
<p align="center"><em>A rotary job: LightBurn sends a dithered photo through OctoBurn to the 2W infrared, onto a
79 mm steel bottle. Each line runs along the bottle and the chuck turns 0.22° between lines. The
white spot is the beam, which the camera can see and you can't. Side camera, double speed.</em></p>

> **For attended burns.** OctoBurn is for safe, attended burns and a faster design workflow. It is
> not for leaving the machine to get on with it. Its interlocks catch mistakes while you are there;
> they do not make unattended burning safe. Both lasers blind instantly and start fires. This is
> hobby software, tested on one machine. Wear goggles rated for your module's wavelength, keep the
> enclosure shut, stay with every burn and keep an extinguisher within reach.

It began as a height probe for delicate objects on the laser bed, so you can set exact laser
focus heights in LightBurn. A BLTouch-style probe sits in the laser's Quick Swap bay, and a small ESPHome board on the probe head reports its touches over Wi-Fi.

Everyday use is three steps in OctoPrint's Control tab:

1. **Jog** the head with OctoPrint's normal controls until the probe pin is a few mm above the
   spot you want to measure.
2. Press **Probe here**. The plugin lowers the head in small steps until the pin touches, then
   takes the head back up to where you left it. It never moves X or Y.
3. **Read the numbers**: trigger Z, focus Z for your laser module, and the Z offset to type
   into LightBurn, relative to the first spot you probed (the datum).

The plugin's own tab has an automatic job that probes a list or grid of points.

## The tab at a glance

- **Status strip** (top, every pane): what is fitted, the mode and whether the laser is armed (with
  the time left), LightBurn's connection, the enclosure door, whether the printer follows a height map
  ("Flat" when none is loaded), the rotary measurement and the air purifier. It refreshes by itself every few seconds while it can be seen,
  the armed time counts down, and it says "Status unknown" once OctoPrint has not answered for 10 s.
- **Safety bar**: appears only while the laser is armed (with Disarm), a job or a routine that
  moves the head runs (with Stop: it also ends a red-dot measurement, map, calibration or check
  and the head photo before their next move), a tap is needed, LightBurn's job ended in an alarm (with the reason and how to clear it), or
  something failed. The armed and running bars stay in view while you scroll.
- **Sidebar and Control tab**: the OctoBurn entry in OctoPrint's sidebar and the panel in the
  Control tab show the same state on every OctoPrint tab: "LASER ARMED" with the time left and a
  Disarm button, or "Laser safe", the door, and any alarm.
- **Burn**: say what is on the bed (the bare laser platform, or something of a given height fitted
  on it: the print bed, a spoil board, a jig; the focus and every clearance are then counted from
  its top), then pick the focus, on the bed or on material of a given thickness, from Probe here, the
  last LightBurn Frame or the red dot. The mode sets itself (setting `auto_mode`): flat with no
  rotary, rotary when the rotary is plugged in and its measurement is current. Pressing
  **Off** pauses this until a mode is picked, and stays so across an OctoPrint restart. With `auto_home` on (off by default) the head also homes by
  itself (G28: Z up, then X and Y) after OctoPrint connects, and once more to clear a work origin that stops the mode
  being set: only with the door read since the printer connected and not open (a printer with no enclosure reports none and is not held back), the rotary unplugged and nothing running. A dry run is one click. Then arm the laser. Arm is a two-step click, and when it
  cannot arm the button says why: no mode, door open, laser not seated or printer busy.
- **Camera**: the close-up camera, drawing a box, measuring it with the red dot and marking it as an
  obstacle; obstacles show in red on the photo.
- **Surface**: the height map, loading it, back to the bed map, and making a map with the red dot.
- **Job** (with the LightBurn bridge on): a long job as a list of LightBurn files, each checked against its plan.
- **Rotary** (with the rotary fitted): the measurement, measuring with the probe, the red-dot height
  check and turning the rotary.
- **Probe**: the multi-point job, points, results, heights and the probe hardware tools.
- **Calibrate**: the laser module, the focus offset, and the close-up camera and red dot calibration.
- **Printing** (with any head fitted): the Filament card for 3D prints sent from OctoPrint: the
  filament sensor, the run-out monitor, and Change filament, Unload, Load, Purge and Resume
  ([3D printing: filament](#3d-printing-filament)).
- **Activity log**: the drawer at the bottom.

The everyday single-spot probe stays in the Control tab panel, which links to this tab.

## Why a probe, and why steps

A laser focuses at one height. On a flat sheet of plywood one manual focus is enough. On a
carved box lid, a model, or anything with steps in it, each area needs its own focus height,
and the object may be too delicate to touch with a feeler gauge or the laser's own focus
stick.

A BLTouch pin touches with a few grams of force. The plugin does not use a probing move
(`G30`): the firmware is in laser mode with no probe configured, and a probing move that
missed its trigger would carry on into the object. Instead it lowers the head one small step
at a time, and after every step it waits for the move to finish (`M400`) and asks the probe
board whether the pin has tripped. So the head never goes more than one step past the touch.
The steps are `G0` moves at the probe feed: in laser mode `G0` never fires the beam.

The probe gives only a short pulse when it trips, and then stows its own pin. The ESP32 on the
probe head catches that pulse in an interrupt and holds it in a latch until the plugin clears
it, so a pulse cannot fall between two reads.

Nothing moves down unless it is probing. Probe here only goes down from where you left the
head and comes back up to it. The automatic job travels at the current height or at safe Z,
whichever is higher. Every Z move that is not a probing step is checked to go up before it is
sent.

## What you need

- A Snapmaker 2.0, written for the A350, with the Quick Swap kit, and OctoPrint connected to
  it over USB. Set the touchscreen's "Quick Swap Kit" setting to match what is fitted before you
  calibrate anything: it moves every machine Y and Z by 15 mm (see
  [The machine's travel and the quick-swap kit setting](#the-machines-travel-and-the-quick-swap-kit-setting)).
- Optional, for measuring heights by touch: the probe head (see [Without the probe](#without-the-probe)
  for what works without it). It is a BLTouch or clone on a printed Quick Swap plate, with an ESP32-C3
  SuperMini running [`hardware/firmware/laserprobe.yaml`](hardware/firmware/). The latch is in
  `laserprobe_latch.h`. The printed part, wiring and build notes are in
  [`hardware/probe/`](hardware/probe/). The
  probe's white signal wire goes straight to GPIO3, with no diode or pull-up, so it must never
  carry 5 V. If a meter shows 5 V on it, press **Set the probe to open-drain** (Probe pane, Probe hardware) once. That
  sets the probe's output to open drain and stores it in the probe.
- The ESP on the same network as OctoPrint. The default address is ESPHome's mDNS name,
  `http://laserprobe.local`. Change it in the settings (**Probe board address**).

### Without the probe

The probe head is a home-made part. Without it the LightBurn bridge, flat mode, the close-up
camera, sheet markers, the 10W's red dot and the air purifier all work. Probe here, the
multi-point job, probed height maps and measuring a rotary object need it.

1. Clear **Probe board address** (Settings > OctoBurn > Probe board). The probe's buttons then
   say that they need the probe board, instead of "not answering".
2. Tell the plugin where the laser is in focus on the bare laser platform. It keeps this as two
   numbers, the **Bed height** and the laser module's **focus offset**, and focuses at their sum.
   Without the probe only the sum matters: set the focus offset to 0 (Calibrate pane, Focus
   offset, "Or type it") and type the focus Z as the Bed height (Settings > OctoBurn > The bed and the laser module).
3. To find that Z: home from OctoPrint (G28), and with the laser off jog Z down over the bare
   platform, slowly, until a card of known thickness just drags under the module's lowest point.
   The focus Z is the Z OctoPrint's Control tab shows then, minus the card's thickness, plus the
   **Module gap** (how far the module's lowest point is above the work at focus: 10 mm for the
   bare 10W hood, a few mm with an air-assist nozzle, so measure yours and set it in the settings).
4. Check it with a burn: the **Focus ladder** card on the Calibrate pane makes a G-code file of
   short lines, each burned at a slightly different height around that focus. You print it from
   OctoPrint's file list, pick the thinnest line, and press **Use this focus**, which corrects the
   focus offset by the difference. See the
   [focus ladder](#focus-ladder-confirm-the-offset-on-material).
5. If the print bed, a spoil board or a jig stays on the platform, say so under **What is on the
   bed** on the Burn pane: the Bed height is the bare platform's.

## Install

**[docs/INSTALL.md](docs/INSTALL.md) has the full instructions**: requirements, Docker, updating,
uninstalling, what a restart does, where the data is kept, and connecting LightBurn. In short:

This plugin is not on the OctoPrint plugin repository. In OctoPrint, open Settings, Plugin
Manager, Get More, and paste this fork's address into "... from URL":

```
https://github.com/trgall/octoburn/archive/refs/heads/photogrammetry.zip
```

Do not install the original project's `octoprint_laserheightprobe-0.1.0-py3-none-any.whl` when
you want what this README describes: it is a different, older build with the same version number.

Or install from a checkout of this fork's `photogrammetry` branch into the Python that runs
OctoPrint:

```bash
git clone --branch photogrammetry https://github.com/trgall/octoburn.git
~/oprint/bin/pip install ./octoburn
sudo service octoprint restart
```

The close-up camera, camera calibration, sheet markers and the red dot also need `numpy` and
`opencv-python-headless` in OctoPrint's Python (`pip install "./octoburn[closeup]"`, or
`pip install numpy opencv-python-headless`). Everything else runs without them.

A build of this fork says which one it is: the foot of the OctoBurn tab reads, for example, "OctoBurn fork build
2026.12.07.2" (the day the build was cut and a counter within that day), the status
(`GET /api/plugin/laserheightprobe`) carries the same string as `build`, and OctoPrint's plugin
list shows the version as `0.1.0+fork.20261207.2`. The original project's builds are a plain
`0.1.0` and have no such line.

## The setup

**WARNING: The laser stays plugged in. Never fire it while the probe is in the bay.**

The probe head takes the laser's place in the Quick Swap bay, but the laser module's cable
stays plugged in. That keeps the firmware in laser mode, and means you can swap back to the
laser without a power cycle. So:

1. Unclip the laser from the bay and leave it plugged in. Park it **off the work platform**,
   because the A350's platform moves in Y. Park it **beam-down on something non-flammable**,
   such as a ceramic tile or a metal tray, within reach of its cable.
2. Clip the probe head into the bay.
3. Put the object on the bed.

**The probe routines** (Probe here, the automatic job, the reference touch, the rotary
measurement) send only `G0`, `G28`, `G90`, `M211 S1`, a bare `M92`, and the `M400`, `M114`
and `M118` that confirm each step. `G91` appears only in a blind 5 mm raise, if the position
cannot be read at the end of a job. Their one laser command is a bare `M5`, laser off, sent first
in every Probe here, job and calibration. They never send `M3` or `M4`, a fan command or a heater
command. A test runs Probe here, whole jobs, a calibration and aborts, and fails if any other
command appears.

That is true of the probe routines only. Other parts of the plugin do send laser, fan and heater
commands, each only in the case named here:

- **Laser power, from LightBurn.** The LightBurn bridge passes LightBurn's burns on (`M3 S0` once,
  then the power on each `G1`) while a mode is set, the laser is armed, the module reports it is
  on the head and the door is shut. See [LightBurn bridge](#lightburn-bridge-live-jog-frame-start-from-lightburn).
- **The pointer.** With the pointer switched on, the 10W's own beam at low power (`M3 S10` of 255
  by default, or LightBurn's Fire button and framing capped at that), or the 2W IR's crosshair
  (`M2002 T3 P1`). It needs the laser on the head, and goes off by itself after a few minutes.
- **The red dot.** The 10W's red light is switched on for a reading and off again (`M2002 L1`,
  `L0`). It is not the laser beam.
- **Fans.** The air purifier's fan (`M1011`) and, with it, the enclosure fan (`M1010 S4`), when the
  purifier runs for a laser job.
- **The nozzle heater, for a 3D print paused for filament.** While a print waits on the Filament
  card the nozzle is cooled to a standby temperature and reheated (`M104`, `M109`), never above
  what the job itself had set; cancelling during the pause switches the heaters off. See
  [3D printing: filament](#3d-printing-filament).

Nothing here arms the laser or starts a burn by itself.

## Probe here (the everyday workflow)

The **OctoBurn probe** panel sits in OctoPrint's Control tab, under the jog controls. If
OctoPrint's layout ever moves the jog panel, the panel appears in the sidebar instead.

1. **Tap test, once per session.** Press **Tap test**. The pin deploys and the panel asks you to
   tap it with a finger within 60 s. That proves on the day that a touch reaches the ESP,
   through the wire, the interrupt, Wi-Fi and the REST API. Probe here refuses until it is done,
   and again whenever the probe board restarts, which shows as its uptime or trigger count going
   backwards.
2. The laser module is detected (below). Only a laser M1006 cannot name shows a picker.
3. **Jog** the pin over the spot, a few mm above it, with OctoPrint's normal jog controls.
4. Press **Probe here**. The plugin:
   1. sends `M5` and reads the position (M114), so the start Z is wherever you left the head;
   2. resets the probe and proves the pin with touch mode: up (output HIGH) after the reset,
      down (output LOW) after the deploy ("Check the pin before the first touch of every point"
      under Advanced in the settings, on by default). Then it
      checks the pin came out clear. If the pin touched something on the way out, or cannot
      deploy, it resets the probe and says "raise Z a little and retry";
   3. steps down: 0.5 mm steps, then 0.1, then 0.02, re-arming the pin between stages, at most
      10 mm below the start (the "Probe here window" setting, under Advanced) and never below the Z floor if
      you set one. After each re-arm a stage first steps at the coarser size, down to just
      above where the coarser stage last did not trip, and only then takes its own steps;
   4. repeats the fine stage until two touches agree within 0.05 mm;
   5. goes back **up to the start Z** and stows the pin.
5. Read the result: trigger Z, focus Z for the selected module, and the LightBurn offset
   against the datum. Each result joins the small table under it, with its X and Y.

The first result is the datum (LightBurn offset 0). **Set as datum** makes another row the
datum. **Copy as text** gives a plain table to paste or print. **Clear** empties the table.
The results survive an OctoPrint restart.

Probe here never moves X or Y, needs no safe Z, and holds any print that someone starts while
it is lowering the head. It is refused while a print is running or paused.

**Patterns.** Besides one point and Repeat, the panel probes a **square** (n x n), a
**diamond** (the same grid turned 45 degrees, corners out along X and Y), an **X line** or a
**Y line** (n points along that axis only), over a size of 0.5 to 50 mm. These move X and Y at
the start height with the pin up, report the highest point and the range, and go back to where
they started.

## What is fitted

On every printer connect, before a bridge mode is picked, and with **Detect**, the plugin asks:
- **M1006**: the toolhead. "10W LASER" is the 10W and "2W RED LASER" is the firmware's name for
  the 2W IR. The module is selected from that, so there is nothing to pick. Only
  a laser M1006 cannot name falls back to the picker.
- **M114**: "B:" appears only while the rotary module is online.
- **M2002 S1**, for a laser: its safety state, temperature and attitude. Bits (Snapmaker2-Modules
  laser_head_10w.h): 0x01 IMU, 0x02 over temperature (55 C), 0x04 tilt (roll or pitch past 20
  degrees), 0x08 PWM pin check, 0x10 fan. The 10W lying in the bay reads 0x4, roll -86.

The page follows what is fitted. With no laser fitted the laser tools hide. With the rotary on, a
Rotary section appears and the flat-bed sections (grid job, results, height map) hide.

**No 3D printing with a laser fitted.** While M1006 reports a laser, any heater command (M104,
M109, M140, M190 above 0) is dropped and a running print is cancelled, with a message. Laser
jobs never heat, so they are unaffected.

**Nothing fires unless the laser is on the head.** Arming, a bridge mode with the laser armed,
and the pointer all ask M2002 S1 first and refuse unless the state is 0. Going by the public module
source, the firmware's inline `G1 S` path may not check the state on the 10W, so the plugin does.

**Nothing moves by itself with the door open.** The routines that move the head by themselves (the
head photo, close-ups, calibration photos, the marker search, the red dot's routines, the bed
camera's photo and the automatic home) ask the printer for the enclosure door (`M1010`) before
they start. They refuse while it is open, and also when the printer does not answer. Opening the
door while one of them, or a probe routine, is moving the head stops it before its next move (the
tap test, which moves nothing, carries on). An armed laser is disarmed, and a LightBurn job in
progress ends in an alarm. A printer that reports no enclosure door is not held back. Jogging by
hand and LightBurn's own moves are not stopped by the door.

**Deploy**, **Stow** and **Reset** drive the pin by hand. The status line shows whether the ESP
answers, whether the latch is set, and the pin as last commanded. The ESP cannot report the pin
itself.

## The automatic grid job

The plugin's own tab can probe a list or grid of points by itself. It travels over each
point, probes it and fills a results table. It needs safe Z and a Z floor, captured from your
machine, because it moves X and Y.

### Set the heights first

Safe Z and the Z floor have **no defaults**. The laser-mode Z frame differs from the 3D
printing one, and the plugin will not guess it. No job runs until both are set:

1. **Safe Z.** Jog the head to a height where it clears the whole object with the pin
   deployed, and press **Use current Z** next to Safe Z on the tab.
2. **Z floor.** Press **Deploy**, jog the pin tip down to just above the bed or the fixture,
   and press **Use current Z** next to Z floor. Then **Stow**.

You can also type either value. Safe Z must be above the Z floor. No probing step ever goes
below the floor.

The pin has to be pushed up a little to trip, so a floor captured with the tip just above the
bare bed means a point on the bare bed always ends in "no trigger". To measure the bed itself
(a `ref` point on the bed), capture the floor lower, or put the reference on the fixture or
on a flat spot of the object.

### Measure

1. Open the Laser Height tab and press **Read**. The probe board should answer: latched "no",
   output "LOW".
2. Enter the points, one laser position per line as `X Y`. These are printer coordinates,
   the same as M114 and the touchscreen show. You can also:
   - jog the head until the pin is over a spot and press **Add current position**;
   - fill a grid from two corners and a count along each side.
   Add `ref` after the point that is the bed or base of the object, and `datum` after the point
   LightBurn's offsets count from. Without a `datum`, the first point is the datum.
3. Pick the laser module you will use.
4. Tick the box to confirm the setup, and press **Measure the points**.
5. **Tap test.** The plugin homes, so Z goes up, deploys the pin and asks you to tap it with a
   finger. Push the pin up gently within 60 s. Without the tap the job does not run. This
   proves on the day that a touch reaches the ESP, through the wire, the interrupt, Wi-Fi and
   the REST API. The probe's own wiring test cannot do that on a clone with no touch mode. You
   can turn the tap test off in the settings, behind a warning. Leave it on.

For each point the plugin:

1. Goes up to safe Z if it is below it. If it is above, it stays where it is. Then it travels
   over the point with the pin stowed. After homing the head is at the top, so the first point
   probes its way down from there, which takes a while.
2. Deploys the pin, waits 1 s, clears the latch, and checks that the probe output is LOW and
   nothing has latched. If not, it resets the probe and stops: the pin did not come out, or it
   is touching something.
3. Steps down 0.5 mm at a time until the probe trips. Then it rises 1.5 mm above that trigger,
   deploys again, and comes down to a trigger in 0.1 mm steps. Then it rises 1.0 mm above that
   one and comes down in 0.02 mm steps. (These are the **Stages** setting, under Advanced, as
   delivered: `0.5; 0.1, 1.5; 0.02, 1.0`.) After each rise a stage first steps at the coarser stage's size,
   down to just above where that stage last did not trip, and only then takes its own steps.
4. Repeats the fine stage until two measurements agree within 0.05 mm (up to four tries). A
   stray touch is outvoted and reported as rejected. If two different pairs agree equally, it
   takes another measurement.
5. Goes back up to safe Z, or stays higher if it measured above it, and stows the pin.

The result is the commanded Z of the fine step that tripped. The true trip lies in the 0.02 mm
above it. That small bias is the same everywhere, so it cancels from every number you use.

A point that fails stops the job, and the points before it are kept. Abort stops at once. In
every case the head rises to safe Z and the pin is stowed before the tab says "done", "failed"
or "stopped". If a print starts during a job, OctoPrint holds it until the head is up.

### The limits

- No step goes below the Z floor. Soft endstops are on, and they would
  clamp a move below Z 0 without telling anyone.
- No point goes more than 80 mm below safe Z.
- If the probe touches at or above safe Z, safe Z does not clear the object. The point fails,
  and the head goes back up the column it just probed, never across the object at that height.
- After every move the plugin reads the position back from M114. If the printer is not where
  it was sent, for example because a soft endstop clamped the move, the job stops.
- A pin deployed straight onto the surface trips and stows itself, and the latch clear after
  the deploy would hide that. So the plugin reads `trigger_count` before the deploy and again
  after it: if it went up, the pin touched something on the way out, and the point stops with
  "pin touched while deploying: raise Z and retry".
- A pin that never came out, or a probe that ignores deploy while keeping its output LOW,
  passes the checks above. So the first arm of every point resets the probe and reads the pin
  in touch mode, up before the deploy and down after it, and refuses to step down otherwise. The
  pin-up reading is only trustworthy straight after a reset. A slow reset gets a second,
  longer one before the point is refused. Added 2026-11-19, after twelve descents in a row got
  no trigger; their cause was not pinned down.
- Nothing here can tell a deployed pin that touches **without tripping**: the head then keeps
  stepping until the probe body sits on the work. The tap test is the only check of the trip
  itself, which is why it is on by default. Never skip it after a knock or an odd result.
- A finer stage may go at most one coarser step below the coarser trigger, so a pin that goes
  silent mid-measurement ends in "no trigger" a fraction of a millimetre later, not at the
  floor.
- If the probe board cannot be read, the job stops. A dropped request is retried three times,
  0.5, 1 and 2 s apart, so a slow Wi-Fi spell does not stop a job.
  Display updates to the board's screen are best effort and never stop a job.
- If the probe board restarts during a job, the job stops. A restart clears the latch and
  could lose a touch. The plugin reads `trigger_count` after every step, and the uptime sensor
  (`/sensor/uptime`, or `/sensor/Uptime` on newer ESPHome) every few seconds and at every arm. If either
  goes backwards, the job stops. After the tap test `trigger_count` is at least 1, so a
  restart always shows.

## Height map: let the printer follow the object

For an object that is not flat, such as a gentle incline or a warped board, the plugin can load the
measured heights into the Snapmaker's own bed-levelling mesh. With levelling on, the firmware
adds the height under the head to the Z of every move, so a job run straight from LightBurn
follows the surface without LightBurn knowing.

1. Make a grid of points over the object (Points, "Replace the list") and run the automatic
   job. The job also records the shift between G-code X, Y and machine X, Y, because the mesh
   is fixed to the machine and LightBurn's start G-code moves the G-code origin.
2. Press **Make height map from these results**. Nothing moves. The map is zero at the
   **lowest** point; focus LightBurn there. The plugin shows the fit: the printer's mesh is
   11 x 11 points over a fixed area (machine X 52 to 322, Y 43 to 313: the firmware is told
   28 mm between points and lays them 27 mm apart), so a
   plane fits exactly and tight curves less well. It warns when the worst miss is over the
   tolerance, when the mesh dips below the lowest point just outside the probed area, and when
   the height range is bigger than the Module gap (the setting: how far the laser module's lowest point is above its focus). A lost mesh would then leave the head
   at the low focus height over the tall parts. A map is **refused**, when it is made and again when it is
   loaded, if the dip outside the probed area would leave less than 0.5 mm of that gap: the head runs that much
   lower there and the module could touch. Probe a wider area and make the map again.
3. Press **Load into the printer** with the laser fitted. The plugin checks the toolhead (M1006)
   is a laser, keeps a copy of the current mesh, writes the map (G1029, M421),
   reads it back, then turns fade off and levelling on (M420 Z0 S1). Nothing moves.
4. Run the job from LightBurn.
5. Press **Restore print mesh**. The copy is written back, with levelling and fade as they were.
   Nothing here ever saves to flash (no M500).

What that copy is: on firmware 4.7.2 the controller overwrites the 3D printing mesh with 50.0 at
every node, and saves that, as soon as it finds a laser or CNC head
(`snapmaker/src/module/module_base.cpp:311-330` in the firmware's source). So with a laser fitted
the copy is that placeholder, not a levelled bed, and a power cycle brings the placeholder back, not
a print mesh. (Earlier versions of this page said a power cycle brings the print mesh back. It does
not.) The log says so when Restore writes a placeholder. To keep a levelled mesh across a laser
session, save it first: see [3D printing: the bed mesh](#3d-printing-the-bed-mesh).

Guards: while a map is marked loaded, a print that starts on a 3D printing head is cancelled,
and after a reconnect the plugin clears the mark if the printer has the copied mesh again.

**On the machine** (2026-11-18 to 21), flat burns through the LightBurn bridge ran with the map
loaded. The bridge sends plain G0/G1 in the plugin's frame, never `G53`/`G54`/`G92`. The firmware
does lift the head by the map in laser mode: modelling that lift brought the close-up camera's fit
to the burned crosses from 0.21 to 0.15 mm. The lift was not measured directly, and the
firmware's and the plugin's map differ by up to about 0.16 mm.
In laser mode `G28` leaves levelling **off** (M420 V, seen again 2026-11-21). So while a map is
loaded the plugin re-sends `M420 S1` straight after any home: its own, a job's or
LightBurn's Home button. It also checks levelling and the fade height before a close-up and when
the bridge is armed. Off the map's grid the printer and the plugin extrapolate the map differently,
up to about 0.4 mm, so the work offset check is made over the bed.

## 3D printing: the bed mesh

**Fitting the laser erases the print bed's levelling.** The Snapmaker 2.0 keeps one bed mesh. When
the controller starts with a laser or CNC head fitted, it overwrites every node with 50.0 and saves
that. With the print head back on, the touchscreen asks for a new levelling, but a print started
from OctoPrint runs anyway, because the first `G28` switches levelling on with that flat mesh: on
an A350 with the quick-swap kit, whose bed is at about 23 mm with the touchscreen's kit setting
off and about 8 mm with it on, the nozzle would work about 27 mm or 42 mm above the bed (worked
out from the numbers, not tried). A machine never levelled since a settings reset has 9.0
everywhere.

The **Printing** page of the tab (a page of its own with a laser fitted, shown by itself with the
print head) deals with that. Nothing in its bed mesh cards moves the head or heats anything (the
Filament card on the same page does both, during a print: see [3D printing: filament](#3d-printing-filament)).
[docs/PRINTING.md](docs/PRINTING.md) is the step-by-step version of this section and of the
filament one, and says which parts have been tried on a machine.

- **Read the mesh** asks the printer for its mesh and what is fitted (`M420 V`, `M1006`). It is
  drawn as a heat map, back row at the top, each cell with its value, either as measured or with
  the tilt removed. The scale runs from blue (low) through grey to red (high). Below it, in words:
  which corner is high and by how much, how flat the bed is once that tilt is removed, and how
  much of the rest is a twist or a bow. A mesh that is one number everywhere is named a
  placeholder and not drawn.
- **Save as...** reads the printer's mesh and keeps it in OctoPrint under a name, with the bed and
  nozzle temperatures of that moment, a plate label, the head, the firmware version and notes.
  "Levelled at" is the bed temperature the mesh belongs to. A placeholder is refused.
- **Compare** shows one stored mesh minus another, or minus the printer's: the largest difference,
  how much of it is the whole bed shifted or tilted (a head refitted at a slightly different
  height, a plate re-seated), and how much is the bed's shape. Grids of different sizes are compared
  after reading one off at the other's nodes.
- **Put back** writes a stored mesh into the printer: `G1029 P<n>` and `M420 S0` together, one
  `M421` per node, `M420 V` to read it back (every node must match), `M420 S1`. Only with the
  print head fitted, with no job running, and after a question that says what will be written. If
  a step fails, the mesh that was there before is written back and the message says whether that
  worked. A levelled mesh in the printer that is stored nowhere is kept automatically first.
  `M421` writes memory only: after a power cycle the printer has its old mesh again, unless the
  setting "Save to the printer's flash (M500)" is on (off by default: `M500` saves every setting
  the printer holds in memory, and that has not been tried on enough machines).

**When a print starts** with the print head fitted, the plugin holds the job before its first line
is sent, reads the mesh, and lets the job go if the mesh is a levelled one. If it is a
placeholder, absurd (a node outside 0 to 60 mm, or more than 3 mm between nodes) or a fade height
is set, the print is cancelled before its first move and a message says what to do: level at the
touchscreen, or put a stored mesh back. Levelling being off is judged after the job's own `G28`,
which switches it on; a job that moves across the bed without homing while levelling is off is
stopped at that move. The message also says whether a heater was on, because OctoPrint's cancel
script is what switches heaters off. **Print anyway** lets the next print started within ten
minutes through, once, and is logged. The setting is `mesh_guard`: hold (default), warn, or off.
With a laser fitted the guard does nothing.

**The mesh for the bed temperature** (`mesh_auto`, off by default). A bed changes shape as it
heats, so a mesh levelled cold is not the bed at 60 C. With `ask` or `load`, at a print's start
the plugin finds the job's bed temperature (the first `M140` or `M190` in the file, else
OctoPrint's bed target, else the bed's temperature now), and looks among the stored meshes with
the same plate label as the one last saved or put back for the one nearest in bed temperature,
within `mesh_temp_window` (10 C). If the printer's mesh is not that one, `ask` cancels the print
and names the mesh and the difference; `load` puts it back by itself, reads it back and lets the
print go on, or cancels the print if the read-back differs. It is off by default because a stored
mesh on a head that was taken off and refitted has not yet been checked against a first layer.

**G-code that is never sent** with the print head fitted (setting `block_harmful_gcode`, on by
default), from a job or the terminal, each with a message saying why:

| Line | Why |
|---|---|
| `M420 Z<h>` with h above 0 | A fade height. Mesh values here are absolute heights (about 23 mm on a kit bed with the touchscreen's kit setting off, about 8 mm with it on), so fading them moves the first layers (at Z 0.2 with a 10 mm fade by an estimated 0.46 mm for a bed at 23 mm, 0.16 mm for one at 8 mm). `M420 Z0` is allowed. The `Z` word is cut out and the rest of the line (`M420 S1`) is sent. |
| `M420 C` | Subtracts the middle node, about the bed's whole height, from every node. |
| `G29` without `W` | Stock Marlin probing. It re-grids with other limits and throws the Snapmaker's grid away. |
| `G1029 W` | Moves the nozzle to absolute Z 13, which can be below the bed's surface (a bed on the quick-swap kit reads about 23 with the kit setting off). |
| `G27` | Parks at a position outside the travel, without clamping. |

`M420 S`, `M420 V` and `G1029 P`, `A`, `S`, `D` are not touched.

Not built yet: running a levelling from OctoPrint. Level at the touchscreen, then **Save as...**.

## Calibrate the focus offset

The probe trips at one height; the laser focuses at another. The focus offset is the
difference (focus Z = trigger Z + offset), measured once for each laser module. Work in plain
homed coordinates: G28 X Y Z and no G92, so the probe and laser Z values compare directly.

1. **Reference touch.** With the probe head in the bay, Probe here over a flat, firm reference
   spot and press **Use the last Probe here result** on the tab. Or enter the spot and press
   **Probe the reference spot** to let the automatic job do it. The plugin stores the probe's
   trigger Z there.
2. **Laser height.** Swap the laser into the bay. It stayed plugged in, so there is no power
   cycle. Jog it over the same X, Y with the beam off, then either:
   - **Best focus Z directly**: focus it your usual way, press **Use current Z**, then
     **Save offset**.
   - **The card method**, the Snapmaker way: hood on the work, then up by the focal distance.
     Lower in 0.05 mm jogs until a card under the hood just drags, press **Use current Z**,
     enter the card's caliper thickness, or 0 if the hood touches the bare surface, and the
     focal distance (10 for the 10W), then **Save offset**. The card lifts the
     hood by its own thickness, so it is taken off the Z: offset = (drag Z - card) + 10 -
     trigger Z. Leaving it out makes the offset one card thickness too high, about 0.3 mm with
     a business card.
3. **Re-touch.** Swap the probe back in and Probe here over the same spot. The tab compares it
   with the reference. Within 0.05 mm is fine. More means the head seats differently after a
   swap or the surface moved, and the offset is no better than that. More than 0.5 mm means Z
   steps were lost to a stall, so re-home with G28 X Y Z and start again. On 2026-11-17 one stall
   lost 27.67 mm and only a re-home found it. If G-code Z and machine Z moved by different
   amounts, the work origin changed between the touches.
4. Or type the offset directly if you know it.

Then focus Z = trigger Z + offset, for every point the probe measures.

**What to expect for the 10W.** From the CAD the offset is +5.75 plus the pin's pre-travel:
the pin tip is 24.00 below the QS plate's bottom edge, the 10W hood 19.75, and the focus 10.0
below the hood, so focus is 5.75 above where the tip meets the surface, and the probe only
trips after the surface has pushed the pin up by its pre-travel. The tab shows the pre-travel
a measured offset implies and warns outside -0.5 to +2.5 mm, or on a negative offset. Focus is
always ABOVE the trigger, and a negative offset would put the hood in the work. It warns rather
than refuses, because the CAD is only good to about 1 to 1.5 mm, given plate seating and a
hood-height difference between the STEP and the drawing. Confirm with a focus ladder.

### The probe XY offset, for each module

The pin was designed onto the 10W module's beam axis, but the printed plate puts it a few mm
off, and the 2W IR's beam sits somewhere else again. Both need a measured dx, dy (pin minus
beam): the bridge refuses a module without one. The head then goes dx, dy further so the beam
lands where the pin measured. Measured on this machine (2026-11-18): 10W `+2.0, -2.5`, 2W IR
`+1.0, +3.6`.

Measure it on a marked dot with the pointer, nothing burnt (Control panel, Pointer and beam
offset). A scribed cross on the bed works; on a grid, put a bit of tape by the crossing you mean,
because the next crossing over is an easy, 10 mm wrong answer.

1. Probe on the head over the dot. Deploy the pin with the ESP button or Deploy, jog down until
   the tip is on the dot and centred, press **Pin on dot** (head at H1). The record is kept on disk,
   so an OctoPrint restart during the swap does not lose it.
2. Lift Z straight up, swap the laser in, power cycling if its cable changed, and home with
   plain `G28`, never `G28 X Y`. Y homes towards the rotary, and only plain `G28` raises Z first.
   Go to that module's focus height over the dot. **Pointer on**: the 10W's beam at
   `pointer_s_max`, S10 of 255 by default, or the 2W IR's crosshair. Jog X and Y
   until the light is on the dot, press **Light on dot** (head at H2).
3. dx, dy = H2 - H1, plus the crosshair's offset (M2002 T8, crosshair minus beam) for a
   crosshair. **Save** stores it on that module's line.

Prove it before trusting it. For the 10W, swap the probe back, go to the light position minus
dx, dy and lower: the pin should land on the dot. The 2W IR's beam is invisible and its number
trusts Snapmaker's crosshair calibration, so burn a small + at H1 + (dx, dy) on tape over the dot
and check that it is centred. The 1064 nm beam needs 100%, 300 mm/min on masking tape; 30% leaves
nothing. The pointer goes off by itself after `pointer_minutes`, on a disconnect, and when
OctoPrint shuts down or restarts.

The plugin also records machine Z (from the M114 step counter) at both touches. If the work
origin changed between the probe touch and the laser focus, the two disagree and the tab warns
you.

## Calibration checks

### Repeatability, and across head swaps

Two numbers bound how good any height can be: how well the probe repeats over one spot, and how
well the head reseats after a swap.

- **Touch repeatability.** In the Control tab panel choose **Repeat**, N touches (3 to 10), and
  press **Probe N times** over one firm spot. It takes N fine touches and keeps them all, and
  the panel shows their SD, range and trend. A steady trend means drift from a warming machine or
  a pin that sticks. Expect a few hundredths: the fine step is 0.02 mm.
- **Swap repeatability.** Probe here over the reference spot, swap the probe head out and back
  in with the lever fully open and fully closed each time, and Probe here again. Repeat mode is
  best. Repeat 3 to 5 times. The tab's re-touch line shows the last change, and its calibration
  section splits the spread over every result at the reference spot into "between results" and
  "within a result". It counts every result there, swapped or not, so swap between every one
  for an honest swap figure. The 0.05 and 0.5 mm re-touch thresholds are first guesses until
  there is swap data. Between much bigger than
  within means the QS plate seats differently each time, so tighten the lobe fit before trusting
  absolute focus Z. LightBurn offsets are differences inside one seating, so they are not
  affected.

**Pin pre-travel** needs no separate number: it is the same at every touch, so a physically
measured offset already contains it. It matters only when comparing with the CAD (above). To see
it directly, lay a sheet of paper of thickness t, measured with calipers, under the deployed pin, jog down
in 0.02 mm steps until the paper is pinched (Z1), raise 2 mm and Probe here (trigger Z2).
Pre-travel = Z1 - t - Z2.

**Step quantisation.** The probe steps down and reports the first commanded Z that latched, so
the true trip is up to one step higher: reported Z reads low by half a step on average (0.01 mm
at the 0.02 mm fine step, 0.05 at the rotary "fast" 0.1). The offset and later points share the
bias when they use the same fine step; mixing presets shifts focus by the difference of the
half-steps, far inside the 10W's focus depth.

**The error budget for focus.** Focus Z = trigger + offset, so its error is the offset's error
(card method: about 0.05 to 0.1 mm of feel, plus the card thickness measurement) plus swap
repeatability plus touch repeatability. The 10W's useful focus window is about 2 to 3 mm and the
2W IR's +-1.5 mm, so a few tenths of a millimetre in total is fine; the CAD offset alone (+-1 to
1.5 mm) is not, which is why it must be measured.

### Focus ladder: confirm the offset on material

The card method trusts the 10.0 mm focal distance. A ladder burns the answer instead: short
lines, each at a different Z around the expected focus, and the thinnest, sharpest line is
focus.

LightBurn's own Focus Test cannot be used through the bridge: it moves Z, and Flat mode accepts X
and Y only. So a ladder is a G-code **file**. The plugin serves the file and the owner runs it:
nothing in the plugin sends it to the printer, uploads it to OctoPrint's files, selects it or
starts it. It fires the laser when it is printed, and a printed file does not go through the
bridge's arm (no door check, no module check, no arm timer), which its header says in capitals.

**From the page: the Focus ladder card (Calibrate pane).** It needs no probe. The expected focus
is the Bed height + what is on the bed + the material's thickness + the fitted module's focus
offset; the card asks for the thickness, where line 1 goes (LightBurn X, Y), the power and the
speed, shows the ladder as a table, and downloads the file. The procedure, how to read the lines
(by eye, and against a light when they cut through) and every refusal are in
[docs/CALIBRATION.md](docs/CALIBRATION.md#focus-ladder-finding-the-focus-with-a-burn). In short:

- 13 lines, the first 2.0 mm above the expected focus, each next one 0.25 mm lower and 3 mm
  nearer the front, the last 1.0 mm below; a finer ladder (9 lines, 0.125 mm apart, 0.5 mm either
  side) is offered for a second pass. The line at the expected focus is 16 mm long, the lines a
  whole millimetre from it 13 mm, the others 10 mm. Every line starts 5 mm early with the beam on
  (a lead-in outside the counted length: white paper loses the first millimetres of a line).
- The file is `G53`, `G90`, `G21`, `M211 S1`, a rise to 5 mm above the top line, then for each
  line `M5`, `G0 X Y`, `G0 Z`, `M3 S0`, `G1 X Y S F`, `M5`: the beam is off for every Z change,
  the highest line is burned first so Z only goes down, and it ends with `M5` and a rise.
- It is refused, with the reason, when the Bed height or the module's focus offset is not set,
  when a work origin is known to be set, when no home has been seen since the printer connected
  (the file only: the table is still shown), when the machine's travel has not been read on this
  connection or is not the one the heights were set in, with a height map loaded into the
  printer, when a line would be more than 1 mm under the expected focus (or would bring the
  module's lowest point within 0.5 mm of the material: Module gap minus 0.5 mm), when the ladder
  would leave what the laser can reach or the Z travel, and for a power outside 1 to 100 % or a
  feed outside 100 to 6000 mm/min.
- Addresses (login needed; a GET sends nothing to the printer):
  `/plugin/laserheightprobe/focus_ladder.gcode` and `/plugin/laserheightprobe/focus_ladder.json`
  (the table), both with `x`, `y`, `thickness`, `power`, `feed`, `top`, `step`, `count`.
- **Use this focus** is the API command `focus_ladder_use` with `line` (the thinnest line's
  number), `top`, `step` and `count` (which ladder it was), `module` and `was` (the module and
  the focus offset the ladder was made with, as the table gives them) and `confirm: true`. It
  sets that module's focus offset to the old one plus the line's offset, keeps the old one (the
  last five, in `focus_offset_kept.json` in the plugin's data folder), and withdraws a mode that is
  set, so the next mode uses the new focus. It is refused while the laser is armed, while a job
  runs or a file prints, and when the stored offset is not `was` any more. **Go back to the
  previous focus** is `focus_ladder_back` with `confirm: true`.

### The 2W IR module

The 2W IR's focus is set with the focus lever or by eye, so there is no fixed hood-to-focus
distance and the card method has no constant to add. Use the ladder as the primary method. Probe here over the
spot, swap in the 2W IR, focus it by its lever and press **Use current Z**: offset guess = that
Z - trigger Z. Save it, then burn the Focus ladder card's ladder (above), which is built around the
saved offset, and correct the offset with **Use this focus**. Its focus depth is about +-1.5 mm.
The ladder keeps the module's lowest point above the material by the Module gap setting, so check
that setting for the 2W IR before burning. Measure its XY
offset as above as well: its beam is not on the pin's axis.

## Use the numbers in LightBurn

The table has, for each point: X, Y, trigger Z with the spread and the number of samples,
height above the `ref` point, focus Z for the chosen module, and the **LightBurn Z offset**.
**Copy as text** gives a plain table to paste anywhere.

The LightBurn Z offset is focus Z at the point minus focus Z at the datum. The module's offset
cancels out of that, so this column works before you calibrate.

With **Enable Z** and **Relative Z moves only** on in LightBurn's device settings:

1. Jog the laser to the datum's focus Z (the Focus Z column), or focus it there by hand.
2. Give each area of the design its own layer, and type the point's LightBurn Z offset into
   that layer's **Z Offset** cut setting.
3. Start the job from there. LightBurn moves Z relative to where the head started.

**The sign convention.** Offset = focus at the point minus focus at the datum. Positive means
that point's focus is higher than the datum's, so the head must go up there.

[LightBurn's docs](https://docs.lightburnsoftware.com/1.7/Reference/CutSettingsEditor/LineMode/)
say "Positive values move the Z Axis inward", towards the material, and its
[Reverse Z](https://docs.lightburnsoftware.com/1.7/Reference/DeviceSettings/BasicSettings/)
device setting swaps that. So the sign your machine needs depends on that setting.

**Check it once before you trust the numbers.** Give a test layer a +1 mm Z offset, run it
with the beam off, and watch which way Z moves. If the head goes up, type the table's numbers
as they are. If it goes down, tick "Flip the sign of the LightBurn Z offset column" in the
plugin settings.

## Rotary: measure a round object in the chuck

**Home once, then measure and burn without homing in between.** X homes about 12 mm differently
with the probe fitted, though nothing touches (seen 22 Nov 2026). Either head may be on for the home:
a measurement belongs to the home it was made in, and homing X again marks it stale. The housing check
clears that when it finds the housing where it was; it looks up to 24 mm either side. Rotary jobs do not
home by themselves. Measuring is refused until the printer has been homed, or the housing check has run, since it connected. If the probe will not leave its
alarm state, a job tries two resets and then a stow followed by a reset before it gives up.

`POST /api/plugin/laserheightprobe {"command": "rotary", "params": {...}}` runs
`rotary_job.Rotary`. It needs the tap test, one hand-probed top for `axis_x` and `crown`, the
`stations` (Y values on the body) and `y_chuck_limit`, the Y the probe must not pass towards
the jaws. When the probe was proven with its BOOT button, `{"command": "tap_test", "assume": true}`
stands in for the tap test. The diameter is measured (see below); `diameter` is only needed when the housing
reference is not set up, and is otherwise checked against the measured one. Order:

0. **Reference**: the top of the rotary's motor housing (below).
1. **Runout first**: the top at each runout Y for B 0, 90, 180, 270. B turns only with the head
   at travel height and the pin stowed, and goes back to 0.
2. **Axis**: a 5-point chord (+/-15 mm, under 35 degrees of slope) at each station. The known
   diameter gives the axis X and Z; a free fit is reported too. X always comes from the probe,
   never from where the plate sits.
3. **Free end**: walk down Y until the top drops 0.5 mm or the pin misses, then halve to 1 mm.
4. **Shoulder**: walk up Y until the top drops, halve, then profile until it has dropped 8 mm
   or reaches `y_chuck_limit`.

**Presets** (`"preset"` in params). `fast` is the default: one touch per point at 0.1 mm, a
4-point chord, 20 mm end steps halved to 2 mm, shoulder steps of 10 mm. Without repeat touches,
a bad touch shows as a fit residual: a station or runout fit worse than `max_rms` (0.3 mm)
stops the run. `precise` keeps the 0.02 mm stage with repeats, the 5-point chord and 1 mm ends.
On the 78 mm flask (2026-11-17) fast took 13.4 min against 43, with the top within 0.006 mm,
the axis X within 0.06 mm and the body ends within 0.7 mm. That is far inside the focus range:
Snapmaker gives +/-1.5 mm for the 2W IR, and the 10W's community window is 2 to 3 mm.

The routine refuses to start while a G92 or work origin is in force (M114 against the step
counters, X, Y and Z). LightBurn's flat 10W start G-code leaves one (G92 Z0 at its laser height,
G92 X0 Y0 at its offset) until the axes are homed, and the result is used in machine
coordinates, so probing in a shifted frame would put the hood off by the shift. Home with
`G28 X Y Z` to clear it.

**Travel.** A touch goes up to its travel height (the crown plus 4 mm), moves across, then drops
to it in one move with the pin stowed. That avoids stepping down from wherever the head was
parked, which took 2.5 minutes a touch from Z313. That drop is the one unprobed downward move,
and it is allowed only over the housing or over an object whose top a touch in the same run has
confirmed: the first touch on the object always steps down. A touch that trips within 1 mm of
its travel height stops the run, because then the crown given is too low. `"max_diameter"`, the
most the object could measure, bounds it the other way: from the housing touch and the
calibration constants, the axis plus the max radius plus 4 mm is clear air, so the head crosses
there and the first touch drops to it; a crown above what that diameter allows is refused.

Every probe has its own floor, so the probe body (10.4 mm above the deployed tip, 13.2 x 14 mm)
and the plate's bottom edge (24 mm above the tip, 55 mm to -X and 22 mm to +X of the pin) never
reach the object. A failed run keeps what it measured; `"resume": true, "steps": [...]` reruns
only the steps named. The result is `rotary.json` in the plugin's data folder. The axis is the
centre **at B 0**, not the spin axis: the runout says how far the object sits off it.

The free-fit diameter reads about 4 mm large on a 78 mm flask, because the pin's round tip
touches uphill of its centre on the slopes. The axis X and the top Z do not depend on it.

**Measured diameter.** The motor housing does not turn, is part of the rotary, and the probe can
reach it whatever is in the chuck. Its top only flattens out past the soft Y limit, so the
reference step turns soft endstops off, touches at Y322.5 (`ref_y`), turns them back on and homes
Y again. The Y endstop itself is at about Y322.97, and `ref_y` may not pass 322.8. Y is homed
before the touches too. The reachable strip of housing is only 3 mm deep, with its front edge at
about Y319.5, and its top has a raised lip near the edge and falls away towards the endstop, so
a fresh Y frame keeps the touches on the same spot. Across X the top has two humps (about X161.5
and X169) with the dip between them (X165), so it touches `ref_half` (5.5 mm) either side of
`ref_x` (X164.8), on the outer flank of each hump, twice each, and stops if they disagree by
more than 0.3 mm. A pair that disagrees means the housing has moved sideways, which it can do by a few
mm when the rotary is refitted. The difference over the flank slope gives the shift, and the
pair is repeated that far over. The result includes `centre_x`.

The head crosses the chuck at Z160 (`ref_travel`, or the crown plus 15 mm if higher). The first
housing touch steps down from there and confirms the housing; the others start 4 mm above it,
on the same step grid. It leaves the housing as high as it arrived, unless `max_diameter` is
given (above). The housing is looked for within `ref_window` (6 mm) of `rotary_ref_housing_z`,
the housing height the last calibration saw, or 133.55 if never calibrated. A run whose housing
reads more than 1 mm from it warns that the probe sits differently on the head: the diameter
holds, because it uses that run's own housing touch, but focus heights calibrated before do
not. Then, at each runout Y:

    spin axis = housing - rotary_ref_offset + rotary_ref_slope x (Y - 322.5)
    diameter  = 2 x (mean top over the four B angles - spin axis)

Both are top touches with the same pin, so its pre-travel cancels, and the B average takes out
the runout. The stations then fit the measured diameter, it goes into the result's summary, and
a typed `diameter` more than 0.5 mm off it, or diameters along Y more than 1 mm apart (a taper),
are warnings. The settings `rotary_ref_offset` and `rotary_ref_slope` (28.678, 0.002321) came
from the 78 mm flask on 2026-11-18. A run with `"known_diameter": 78` measures them again, and the
slope too if the runout Ys are 100 mm apart or more, and saves them. Checked on a second object
calipered at 73.4 mm: measured 73.64 and 73.58 at two Ys, 0.2 mm (0.3 %) large.

**LightBurn template.** With a rotary measurement stored, **Download LightBurn template** (API
`rotary_template`) gives a `.lbrn2` in LightBurn's own format: the rotary setup at the measured
diameter, the device name, which LightBurn offers to switch to, and two tool layers that never
burn. T1 "Measured outline" is the usable body (free end to shoulder by the circumference), a
line at Y 0 (the top at B 0) and an arrow on the chuck side; T2 "Probe touches" marks every
touch round the surface. The canvas is the bridge's: X 0 is the free end of the body. The notes
show on load with the diameter to put in `dia=`.

### LightBurn bridge (live: jog, Frame, Start from LightBurn)

OctoPrint answers as a GRBL 1.1 laser on TCP (`bridge_enabled`, `bridge_port` 2323,
`bridge_allow`). LightBurn, on any computer, uses a "GRBL, Ethernet/TCP" device, so jog, Frame,
Start, Pause and Stop work from LightBurn while OctoPrint keeps the serial port. Point
LightBurn's device at the OctoPrint host's address, port 2323, and allow only the LightBurn
computer through the host's firewall. From elsewhere, use SSH:
`ssh -N -L 2323:127.0.0.1:2323 <octoprint-host>` and point the device at 127.0.0.1.

#### Access and authentication

The GRBL link has **no authentication and no encryption**. LightBurn's "GRBL, Ethernet/TCP"
device opens a plain TCP socket and streams G-code; GRBL has no login step and LightBurn has no
setting to send credentials. What protects it:

- **`bridge_allow`**: the plugin accepts connections only from the listed IPv4 addresses
  (for example `127.0.0.1, 192.168.1.50`, the LightBurn computer) and logs the rest as refused.
  It takes one client at a time: while one is connected, a connection from another address is
  refused. A new connection from the same address is LightBurn connecting again, so it takes
  over, after the old connection has been closed with its stop and laser off.
- **The host's firewall**: allow TCP 2323 only from the LightBurn computer and block it from
  every other address. On Windows a block rule wins over any broader allow rule added later.
  If the LightBurn computer's address changes, update the rule and `bridge_allow`.
- **Arming**: nothing moves until a mode is picked in OctoPrint, and nothing burns until the
  laser is armed there (for `bridge_arm_minutes`), the module reports it is on the head and the
  enclosure door is shut. The arm ends when LightBurn's connection ends: after a disconnect or a
  reconnect, arm again.

The port listens on every network interface of the OctoPrint host, whatever `bridge_allow`
holds; the allow-list and the firewall are what restrict it. When OctoPrint runs in a container
whose port is published through a user-space proxy, every connection arrives with the gateway's
address, so `bridge_allow` can then only admit everyone or no one: restrict the port with the
host's firewall instead.

This does not stop anything that can send from an allowed address, or spoof one on the LAN,
from moving the head while a mode is picked, and anyone on the LAN can read the stream. For
access from outside the LAN, tunnel it with the SSH command above. Do not open port 2323.

A shared secret is possible but has limits, so it is not built. LightBurn's device Start GCode
goes at the top of every job, and the plugin already reads its marker
(`(lhp head=10W mode=flat)`); a `key=...` in that marker could refuse unkeyed jobs. But jogging,
Frame and console commands arrive without the start script, so a key gates jobs only, unless all
motion is locked until a keyed job has arrived. That would refuse Frame before the first job.
The key would also travel in plain text. Encryption needs a tunnel (stunnel or SSH) between the
two computers.

The camera images LightBurn reads (`/plugin/laserheightprobe/closeup.mjpg`, `headcam.mjpg`,
`closeup.jpg`, `headcam.jpg`) are served **without an API key**, because LightBurn's network
camera cannot send OctoPrint's key header: anyone on the LAN can view them. At most 8 of the
streams are open at once. The plugin's other files (the tab's preview of the close-up, the
calibration board and photos, the marker positions, the burn close-ups) need a login or an API
key with the View permission. The plugin's commands
(`/api/plugin/laserheightprobe`) do need OctoPrint's API key or a logged-in session plus the
plugin permissions below. Every number a command takes is checked before anything moves: one
that is not a finite number (JSON's `NaN` and `Infinity` included) or is outside its range is
refused with a message that says the range. LightBurn's own UDP control port, 19840, which loads and starts files
from scripts, has no authentication and listens on every address of the computer running LightBurn: let only
the OctoPrint host reach it (the job queue does), and only that computer reach UDP 19841 on the OctoPrint host.

1. Pick the mode in OctoPrint: `{"command": "bridge_mode", "mode": "rotary" | "flat" | "surface" | "off",
   "laser": false, "dry_run": false}`. Rotary binds the stored rotary measurement and the
   module's focus offset. Surface (new, not yet tried on a machine, off until
   `surface_mode_enabled` is on) follows the stored height map: the bridge writes the head's Z on
   every move, with the printer's levelling off; see
   [Surface mode](docs/SURFACE_FOLLOWING.md#surface-mode). Flat binds one focus height and the M211 soft limits less the beam
   offset. The focus comes from one of three places: `height` (mm above the bare bed, added to the
   bed height plus the fitted module's focus offset: this is what the Burn pane's "On the bed, or on material"
   and the automatic mode send), `focus_z` (the focus height itself, as the red-dot choices send),
   or, with neither, the last Probe here plus the offset, which must be under an hour old. The
   work-offset guard (step counters - M114 + M206)
   must be zero. A new probe job, a printer disconnect or another mode drops it. A
   `focus_z` is refused when it is more than 1 mm under the bare bed's own focus (the bed
   height plus the module's focus offset, or the loaded height map's base focus) or above the
   printer's Z limit; with no bed height set it must be at least `module_gap`.
2. Arm the laser for `bridge_arm_minutes`: `{"command": "bridge_laser", "laser": true}`. Unarmed,
   only S0 motion runs (Frame, jog); a burn is refused. `dry_run` sends every burn at S0. A
   LightBurn disconnect disarms it (the mode stays).
3. Use LightBurn as normal, from the device for the laser that is fitted.

One LightBurn device per laser module and mode. Each is a copy of the same GRBL TCP device: Z
off, $J on, S max 255, and rotary saved per device, on for rotary and off for flat. Its Start
GCode is only a job marker:

| LightBurn device | Start GCode |
|---|---|
| Snapmaker 10W flat via OctoPrint | `(lhp head=10W mode=flat)` |
| Snapmaker 10W rotary via OctoPrint | `(lhp head=10W mode=rotary dia=78)` |
| Snapmaker 2W IR flat via OctoPrint | `(lhp head=2W IR mode=flat)` |
| Snapmaker 2W IR rotary via OctoPrint | `(lhp head=2W IR mode=rotary dia=78)` |

`dia=` is LightBurn's rotary diameter for the object in the chuck: change it with the diameter in
LightBurn's rotary setup, to the diameter the rotary measurement reports.

Nothing else goes in Start or End GCode: no G28, G54, G92 or Z. The bridge does focus, origin and
the preamble. LightBurn drops `;` comments from Start GCode but sends `( )` ones, and only on
Start, not Frame or jog. The name after `head=` must match a line in `laser_modules`. Spaces and
case do not matter.

The checks, in order:
- Picking a mode needs the selected module's beam offset (dx, dy) and its focus offset, and M1006
  must agree: the 10W must report "10W LASER", and a module whose M1006 name is not yet known
  must not report a known one. Only one laser is plugged in at a time, and changing it means a
  power cycle, which drops the connection and with it the mode. The laser stays plugged in while
  the probe sits in the bay, so M1006 cannot tell which of the two is on the head.
- M114 must agree with the mode: the firmware adds "B:" only while the rotary module is online.
  Rotary needs it; flat refuses it, so the rotary must come off the bed first. "B unusable"
  refuses both.
- A job whose marker names another module, or the other mode, latches Alarm before anything
  moves.
- A burn (not Frame, jog or a dry run) needs a marker with both fields, so a device without one
  cannot fire.
- Rotary: `dia=` more than 0.5 mm off the measured diameter latches Alarm, and a burn needs it.
  LightBurn turns millimetres round the object into degrees with its own diameter and the bridge
  passes the degrees straight to B, so a wrong diameter would scale the art round the object.
- The marker lasts until the job's M2, a Stop or a disconnect.

**Pointer** (`bridge_pointer`, or the tab's Pointer button): for positioning and framing without
arming. The 10W has no crosshair, so its pointer is its own beam: while it is on, LightBurn's
Fire button and laser-on framing go out capped at `pointer_s_max`, S10 of 255, which is what Luban
frames at. Anything asked above that is cut to it. The 2W IR, like the 20W/40W, has a crosshair
(`M2002 T3 P1` / `P0`): the beam stays off, the crosshair comes on, and the head shifts by its
stored offset (M2002 T8) so the cross lands where the beam would. The firmware only applies
that offset itself in a touchscreen job, never over serial. The pointer needs the laser on the
head (safety state 0), and goes off on Stop, a mode change, a disconnect and after
`pointer_minutes`. LightBurn devices: Fire button on, laser on when framing, fire power under
the cap (3.5 % of 255 is S9).

The module's dx, dy (probe pin minus beam) moves the head so the beam lands where the probe
measured: added to X and Y in rotary, and to `bridge_offset_x/y` in flat. That offset is for a
beam on the pin.

The bridge shares one Reader and emitter with the file translator; tests prove the stream
matches translate() move for move on the four real exports. A G53 preamble goes at each start.
The head goes up before across, never down outside the body. After the plugin has moved the head
itself (a head photo, a close-up, a red-dot reading) the bridge reads the position again before
it lets LightBurn back in, and LightBurn's next move starts the same way: M5, up, across, then
down. Moves are split to `bridge_seg_mm` so
Stop waits behind little. Z follows the measured top and runout, and X follows
the eccentric centre (ROT_SIGN), so the beam stays on the true top. Safety: a refused stream line
latches Alarm, which stops, sends M5 and refuses until LightBurn's Stop, a reconnect or a new mode
(arming does not clear it). The arm is checked at a job's first burn and held for that job against
the arm time running out, never against a disarm: Disarm in OctoPrint, or the door opening, in the
middle of a job ends it in the same latched Alarm (queue dropped, M410, M5), so LightBurn's
remaining lines are refused instead of run with the beam off, and a job started after a disarm is
refused at its first burn. The status carries the alarm and its reason (`bridge.state`,
`bridge.alarm`); the tab, the sidebar entry and the Control tab's panel show it with the ways to
clear it. Stop (0x18) or a disconnect drops the queue, OctoPrint's
sending hook drops older lines still queued, then M410 and M5. Pause stops feeding and always sends M5,
because the firmware leaves the PWM on when its queue runs dry; Resume sends "M3 S0" first, so the lines
that were waiting burn. A pause of any length keeps the job's arm: whoever presses Resume is taken to be
there. The limit of every stop: the firmware reads M410 in turn, so once an M5 is in its hands the moves
planned before it (16, and the few lines already handed over) finish burning. If LightBurn goes quiet after a
burn the bridge sends M5 itself. When OctoPrint shuts down or restarts with a mode set, the
bridge does the same as for Stop (queue dropped, M410, M5), refuses whatever LightBurn still
sends, and waits up to 4 s for the printer to take those lines before OctoPrint goes on closing.
That covers a normal stop or restart of OctoPrint only: if its process is killed, crashes or
loses power in the middle of a burn, nothing is left to send M5, and the firmware finishes the
moves it holds and leaves the beam at the last power. Stay with the machine, and do not restart
OctoPrint during a burn.

A LightBurn computer that sleeps, crashes or drops off the network does not close its connection.
The bridge finds out through TCP keepalive (a probe after 10 s without traffic, then every 5 s,
dead after three unanswered: about 25 s) and treats it as a disconnect: queue dropped, M410, M5.
Meanwhile the starvation guard has already sent M5 when the queued moves ran out. Silence alone
never ends a connection, because LightBurn does not poll all the time (the recording has 24 s
without a byte during a paused job). When LightBurn comes back before the old connection has
been found dead, its new connection replaces the old one as described under Access.

Proven 2026-11-17 on the A350, laser off: Frame traced the outline at focus height, and the 40 mm
fill ran at S0 in 11:14 against LightBurn's 11:19 estimate, so the stream keeps up. LightBurn
2.1.04 facts (recorded): "?\n" needs an ok for the blank line; jogs are "$J=G91G21 X10 Y0
F800" (A for the rotate buttons, Y still sent in rotary: mm round); Frame starts at the corner
nearest the head; the end of a job sends "G0 X0Y0" then "M2"; streams carry no ";" comments; Pause
is "!", Resume "~", Stop 0x18 then M5; an error halts the job.

#### Long moves in flat mode

At focus height the laser module is only a few millimetres above the work, and it is wide: it
drags across anything taller that stands beside the work (on 2026-11-22 LightBurn's finish move
crossed a 50 mm tape roll). So in flat mode every move of 30 mm or more with the beam off goes up
80 mm above focus (never past the Z limit), across, and down again. Shorter moves and burns stay
at focus height. The lift costs about 12 s a move.

**Lift the head on long moves**, the box beside **Arm the laser** on the Burn pane (the setting
`flat_hop`, on by default), switches it off. It asks first. With it off:

- every move stays at focus height, a long one as a single `G0`, so anything on the bed taller
  than the work (clamps, weights, a tape roll, the edge of a fixture) will be hit: keep the bed
  clear;
- a long move that would take the module across a marked obstacle is still lifted over it, and
  a move that would come down onto one is still refused;
- the first move after a connect, a mode change, a Stop or one of OctoBurn's own routines still
  goes up before it goes across;
- the tab says so for as long as it is off: beside the box, in the armed bar, in the sidebar, in
  Ready to burn, and in the mode's description ("no lift on long moves") and the Activity log.

The change takes effect with LightBurn's next move. The mode, its focus and the arm stay as they
are, and nothing moves. It is refused while LightBurn runs a job or a jog, while the bridge holds
an alarm and while one of OctoBurn's own jobs runs, so no job is travelled two ways. Surface mode
plans its own travel and does not use this setting, and neither does rotary mode. The API command
is `flat_hop` with `on` (true or false), and `confirm: true` to switch it off; the status carries
`flat_hop`.

#### Link guard: a lost `ok`

On 23 Nov 2026 the Snapmaker stopped answering a burn line three times during dense rotary
burns. It stayed alive: its temperature reports kept arriving every 2 s, so OctoPrint never timed
out. OctoPrint waited for the `ok` for ever and sent nothing more. The firmware finished its
queued moves and left the laser on at the last line's power, on one spot, for 28 minutes the
first time.

The link guard watches every line sent and received:

1. A burn line (a G1 with S above 0) that has waited `link_ok_s` for its `ok` while the printer
   still reports has lost its `ok`. The guard fakes it and the job carries on. The firmware holds
   `ok`s back while slow moves are queued (a 148° turn at the B ceiling takes 6 s), so the wait
   starts when the queued motion should have finished. The guard estimates that from the last 32
   moves sent, which is as many as the firmware holds.
2. A second loss before any real `ok`, or a printer that has gone silent, stops the burn: the
   queue is dropped, then M410 (quick stop) and M5. The LightBurn bridge raises an alarm, so
   LightBurn's job ends. LightBurn's Stop clears it.
   An `M5` or `M400` gets longer, 15 s past the end of the motion, because its `ok` comes only when
   the head has arrived; after that its `ok` is faked too, or nothing would ever be sent again. A quick stop's own lost `ok` is
   faked after `link_ok_s`, so the M5 behind it always goes out.
3. If no real `ok` follows within `link_power_s`, the guard turns off `emergency_power_switch`,
   when one is set. The stop does not wait for the printer (it used to wait up to 15 s for a
   position report first), so the power cut comes `link_power_s` after the stop. If the switch
   cannot be reached the guard tries again every 5 s, and after six tries every minute, until it
   works or the printer answers.

The tests replay the real stalls from the serial log (`tests/data/serial/`), and the slow queues
that once made the guard stop a healthy burn.

### Air assist

LightBurn's per-layer air assist reaches the printer: `M8` turns the pump on and `M9` turns it off (the
20W and 40W modules have one; the firmware ignores both on the others). The firmware holds an `M8` or
`M9` until its queued moves are done and leaves the beam at the last power meanwhile, so the bridge puts
an `M5` in front. Every stop, disarm and disconnect turns the pump off after the beam. Leave LightBurn's
air assist on `M8`: `M7` is refused and ends the job.

### A shaped object: shoulder, neck, thread

`{"command": "rotary_profile", "profile": [[y, r], ...]}` adds the measured radius along the object to the
stored measurement: at least two points past the cylinder's end, from 3 mm to 1.2 times its radius. The
burnable body then ends at the last point. The focus follows the shape, LightBurn's X is the length along the surface, and
burns are timed on the true surface, so a narrow neck is not over-burned.

The module's body beside the beam can hit a part that stands higher than the burn. The bridge knows how
low each module hangs at focus and how far it reaches, and refuses any point where it would come within
1 mm. Picking rotary mode says which part of the object the module clears. The 10W and the 2W IR are built in, and
`module_gap` counts for the 10W. For any other module, measure it and add it to `module_bodies`: until then
its rotary jobs are refused, on a plain cylinder too. A line for the 10W or the 2W IR replaces the built-in size.

### Bed slope: Flat mode follows it

Flat mode burns at one machine Z. A bed that is not parallel to the head's travel (one A350
measures -0.25 mm per 100 mm in X and +0.25 in Y, 1.7 mm corner to corner) leaves the 10W's focus,
good over about 0.4 mm either side, some 150 mm from where the focus was set. With one stored bed
slope and **Follow the bed slope in Flat mode** ticked (the Bed slope card on the Calibrate pane;
the setting `bed_plane_follow`, off by default), every Z the bridge writes at focus height is the
focus plus the slope's rise from one place to the point the move ends at. A slope is linear, so the
printer's own straight line between the two ends of a move follows it: nothing more is cut up, and
the head's height changes by tenths of a millimetre over a job. How to measure the slope and prove
it with a burn: [docs/CALIBRATION.md](docs/CALIBRATION.md#bed-slope-keeping-a-large-job-in-focus).

- **Only the slope comes from the measurement.** The red dot's absolute reading is good to about
  0.2 mm, its differences across one sheet are better. So the focus height stays the proven one
  (bed height + what is on the bed + thickness + focus offset), taken as right at one place (the
  anchor): where a focus ladder last proved it, or where the owner says (**Set this place** on the
  card), else the middle of the readings. A Probe here focus is anchored where the pin touched.
  A red-dot focus is not anchored at the dot: with the slope followed, the reading is turned into
  the material's thickness above the bed at the dot's place (above the mapped bed when a probed
  map is on disk, else above what the slope says the bed is there), clipped at 0, and the mode is
  set as for a typed thickness. With the box unticked a red-dot focus is what it always was.
- **The record** is one file, `bed_plane.json`, in the plugin's data folder: the stored slope
  (slopes, the middle of the readings, the readings themselves, how many were used, what the fit
  left over, the source, the date, and the machine travel it was made in), a measured candidate
  that is not yet used, and the anchor. After the machine's travel changes (the quick-swap kit
  setting) the slope is refused until it is measured again.
- **Measuring** uses the red dot from one head height (Z100 plus what is on the bed) over a grid on
  a flat sheet. No laser. It shares the red-dot map's motion: the door must be shut, LightBurn is
  locked out, Stop and the door opening end it before its next move, and the height is checked
  against the Module gap and the Tallest object first. A reading more than 0.5 mm off the others
  is left out. Nothing is stored with fewer than 6 good readings, readings that span less than
  100 mm either way, a slope beyond 0.5 mm per 100 mm (the sheet is probably resting on
  something), or more than 0.3 mm rms left over. A refusal says whether the head has moved.
- **What ties the lowest focus to the bed.** The anchor must lie inside the work area: checked
  when it is stored and every time it is read, so a hand-edited file is refused too. No slope
  beyond 0.5 mm per 100 mm is stored or read. And nowhere in the work area may the focus be more
  than the Module gap less 0.5 mm lower than at the anchor: then the module's lowest point would
  still be 0.5 mm above the work even if the stored slope were entirely wrong and the bed flat.
  With a gap of 1.8 mm, slopes of 0.25 per 100 mm pass from mid-bed (0.9 mm down) and are refused
  from a corner (1.7 mm down).
- **When the mode is set** the focus is worked out for the four corners of the work area, after
  the two checks above. The highest must stay under the Z limit; the lowest must keep the
  module's lowest point (the Module gap under the focus) above Z0; the focus, carried along the
  slope to where the bed's own focus is known, must not be more than 1 mm under it. Obstacles are
  judged from the lowest. The refusal gives the numbers. The focus ladder gets the same checks
  when it is written on the slope.
- **A height map and the slope are never both applied.** With the box ticked, Load into the
  printer (`map_load`) is refused; with a map loaded, the box cannot be ticked and a flat mode
  that would follow the slope is refused.
- **With the box ticked and no usable slope** (none stored, or one from before the travel
  changed, or a height map loaded into the printer) Flat mode is refused and the message names
  the fix. It is never set flat in silence, and that holds for the automatic mode too.
- **A job keeps its slope.** The slope is fixed when the mode is set. Ticking or unticking the
  box, and storing a slope while it is ticked, are refused while the laser is armed, while
  LightBurn runs a job or a jog and while the bridge holds an alarm; otherwise they withdraw a
  Flat mode that is set, and the next one is built with the new state.
- **The focus ladder** is written on the slope while the box is ticked (each line's Z runs along
  it), and **Use this focus** refuses a ladder made the other way. A ladder burned with the box
  unticked moves the anchor to the line that was picked.

Surface mode and rotary mode do not use it, and neither does a height map loaded into the printer.
Twist and bow are not followed.

API commands (all need the permission that moves the head):

| Command | Arguments | What it does |
|---|---|---|
| `bed_plane_measure` | `x0`, `y0`, `x1`, `y1` (LightBurn mm, at least 100 mm each way), `clear: true`; optional `nx`, `ny` (2 to 5, default 3; at least 6 readings), `z` (the reading height, never below Z90), `anchor` `[x, y]` | Moves the head and reads the red dot. Keeps the slope as a candidate |
| `bed_plane_use` | `confirm: true` | The candidate becomes the stored slope |
| `bed_plane_discard` | none | Drops the candidate |
| `bed_plane_follow` | `on` (true or false); `confirm: true` to switch it on | The box. Needs a stored slope that can be used |
| `bed_plane_set` | `ax`, `ay` (mm per 100 mm, each from -0.5 to 0.5), `confirm: true`; `anchor` `[x, y]` (LightBurn mm, inside the work area) unless a place is already on record | Stores a slope known from elsewhere. Refused until the machine's travel has been read |
| `bed_plane_anchor` | `x`, `y` (LightBurn mm, inside the work area), `confirm: true` | Says where the focus is right (**Set this place**). Works with no slope stored: the place is kept for the next one |

`bridge_mode` takes `anchor` `[x, y]` with `focus_z`: the place where that focus is right, inside
the work area. `dot_focus` returns `thickness` and `bed_there` while the slope is followed.
`focus_ladder_use` takes `x`, `y` (where line 1 started) and `followed` (the ladder table's
`followed`), and the ladder's routes add `followed`, `slope` and each row's `z_from`, `z_to` and
`slope` while the slope is followed. The status carries `bed_plane` (`follow`, `usable`, `why`,
`stored` and `candidate` with the slopes per 100 mm as `x` and `y`, the anchor in LightBurn mm,
`n`, `rms`, `worst`, the readings, the date and `stale`; `anchor`, the place on record with its
source; `limits`, with `drop`, the Module gap less 0.5 mm), and `bridge.slope` while a flat mode
follows one. `usable` is false, with the reason in `why`, also when a mode set now would refuse
the slope for its place or for the drop.

### The touchscreen link: what the touchscreen keeps for itself

The Snapmaker touchscreen keeps its own laser focus height, work origin and camera calibration,
and a job started from the touchscreen or from Luban uses those, not OctoBurn's. The
**Touchscreen** card on the Calibrate pane reads them over the touchscreen's own HTTP server (the
**Touchscreen address** setting) and shows them beside OctoBurn's as a table: value, touchscreen,
OctoBurn, verdict. The first read must be accepted on the touchscreen. It can also write
OctoBurn's camera calibration to the touchscreen for Luban's camera capture: only when you press
the button, after saving what the touchscreen held, and with a read-back. Reading and writing move
nothing and send the printer nothing; the requests OctoBurn may make are a fixed list
(`screenlink.ALLOWED`) with no request in it that moves the head or switches the laser.
[How to use it](docs/CALIBRATION.md#the-touchscreen-what-it-keeps-for-itself).

Commands: `screen_read`, `screen_calib_preview`, `screen_calib_push` and `screen_calib_restore`
(the last two with `confirm: true`).

### LightBurn rotary jobs

The reference setup has a LightBurn device **"Snapmaker 10W Rotary (translate first)"**: GRBL-M3, rotary
on (chuck, A axis, 360 per turn, diameter 78), Z off, S max 255, and an M112 guard line first,
so a raw file halts the machine if it is ever sent untranslated. Never send LightBurn rotary
output to the Snapmaker untranslated, and never press Start or Send in LightBurn for it.

A template such as `flask78_template.lbrn2` has the usable body as a T1 (tool,
never burned) outline: X 0 to 191.25 along the flask from the free end, Y 0 to 245.044 around
it. Keep the art inside it. Use Start From: Absolute Coords.

1. Save GCode from LightBurn and upload it to OctoPrint.
2. `POST {"command": "rotary_translate", "path": "<uploaded file>"}` (optional `y_origin`,
   default the measured body start; `y_sign`, `b_sign`; `module`; `output`). It writes
   `<name>.snapmaker.gcode` beside it and returns a report (Y and B range, burn length, the
   fastest B rate). Nothing translates on upload.

What the translator (`rotary_gcode.translate`) does, from real LightBurn 2.1.04 exports
(`tests/data/lightburn`):

- LightBurn X goes to machine Y (`y_origin + y_sign * X`, the free end at X 0), A degrees go to
  B (`b_sign * A`), machine X follows the measured axis, and Z is the measured top plus the
  runout at that B plus the focus offset.
- Line mode is absolute; Fill and image modes are G91 relative after an absolute G0, with G1 S0
  overscan and line-step moves. Relative moves are rebuilt to absolute; S0 moves stay G1 at S0
  (beam off, at speed) so overscan still works; G0 stays G0.
- Feed: LightBurn uses GRBL's convention (F over the X distance alone, or degrees/min for a
  pure rotation), and works it out from X steps slightly different from the ones it prints, so
  near-pure rotations can be 15% out. Burns are timed from the layer's own speed comment
  ("; Cut @ 1200 mm/min") and their surface length instead, then re-written for the firmware,
  which counts B degrees as mm in a move's length. A test checks that all four exports burn at
  1200 mm/min once translated.
- No arcs: LightBurn writes circles as G1 segments in rotary mode; G2/G3 are refused anyway.
- It runs in G53 with inline S after one M3 S0, and refuses anything it does not understand, a
  missing or negative focus offset, and a burn outside the measured body. The 10W's offset is
  about +5.75 with this head.
- B has a ceiling, `rotary_max_b_feed`, 1500 deg/min by default. The firmware allows 2700 and
  slows a faster move with the power unchanged, which over-burns. Worse, on 23 Nov 2026 it
  stopped answering five times, every time on B-dominant moves at 2000-2400 deg/min and never
  slower. OctoBurn slows a burn move that would turn B faster than the ceiling and scales its
  power by the same factor, so the energy per mm stays what LightBurn asked for. Turn-heavy
  travels are slowed to the ceiling too. On 78 mm, 1500 deg/min is about 1020 mm/min of surface.
  LightBurn's feed on near-pure rotations, such as offset-fill contours, often runs over it.
- Burn moves shorter than 0.1 mm of surface are merged into the next one. LightBurn writes tiny
  reversing loops on some fills, and a run of them hung the firmware. A short burn that carries
  straight on from the move before it is kept: that is a raster dot, and a dithered photo is made
  of them.

## The job queue: a long job in bands

The queue is off until **Use the job queue** is ticked in the settings (`job_queue_enabled`), because after one
Start it arms the laser and starts each file in LightBurn by itself.

A wrap round a mug is hours of burning. Cut into bands of about five minutes, one LightBurn file
each, it can stop between bands and carry on later. The **Job** tab burns such a list by itself.
Two mugs were done this way in November 2026 with shell scripts watching every step (236 bands,
17 hours of beam); the queue is those scripts as tested code inside the plugin.

**Stay with it.** One press of Start, or a Start at time, arms the laser for every band in turn with no second
click. That is a convenience, not a reason to leave the machine.

**What it does for every band**

1. **Before.** The printer answers. The laser is on the head (a laser lying beside the machine
   with its cable in is "plugged in", not fitted). The door is shut. The rotary measurement is the
   one the job began on. LightBurn answers and is idle.
2. **Arm.** The laser is armed for that band only: its time and a half, plus eight minutes.
3. **Load and start.** LightBurn is told to load the file and must confirm it before Start is
   sent. If LightBurn takes the Start and nothing reaches the bridge, Start is sent once more, and
   only while LightBurn says it is idle.
4. **After.** The burn the bridge recorded is compared with the plan: its length, where it sat
   round the object (to a fraction of a line) and where along it. A band that burned short, or
   in another band's place, holds the queue and is **not** marked done.
5. **Disarm.** The laser is switched off after every band, and on every way out.

If the door is opened during a band, the band is stopped at once and marked part burned, even if
the door is shut again. (The bridge holds its arm through a job and the firmware only caps the beam
while the door is open: every move would still run, and the length and place would still match.)
The same goes for a laser disarmed by hand, a mode switched, or the laser reporting a fault mid-band.

**Controls**

| Control | What happens |
|---|---|
| Start, Resume | Burns the bands still to do, in order |
| Start at | Waits until that time. Nothing moves before it |
| Hold at | No band is started that would end after that time |
| Hold after this band | The band burning now finishes, the laser goes off, the queue waits |
| Stop now | Beam off at once. That band is marked part burned |
| Rehearse, beam off | Every band runs at power 0 and what it would have burned is checked against the plan the same way. Nothing is marked done: the bands are all still to burn afterwards |

The banner says one of **Burning**, **Held**, **Waiting**, **Needs you** or **Finished**, and
beside it whether it is safe to open the door. A band is burned once: the ledger (`job.json` in the
plugin's data folder, written so that a crash cannot damage it) keeps which bands are done and
what each really burned. After an OctoPrint restart the queue comes back **held**; a start time
does not survive a restart, and a band that was burning is marked interrupted for you to decide.
If the measurement changes while a job is loaded (a new measurement, a different record, the
rotary's angle frame), the queue stops and asks. A plan built on another measurement of the object
(a like mug, clamped afresh) is not burned at all: its bands are built again on the one in force.
A ledger loaded back in keeps its part-burned, failed and interrupted bands as they were; they do
not turn into bands to burn.

**Plans.** A plan is a JSON file: the folder its files are in on LightBurn's computer, and for
each band the file name, its time, its burn length and where it burns.
`tools/octoburn_wrap_bands.py` writes one from a wrap image:

```bash
python tools/octoburn_wrap_bands.py --record rotary.json --black wrap_black.png --tone wrap_tone.png \
    --art-from 112 --art-to 275.5 --seam 97.5 --turn 185 --speed 1000 --power 100 \
    --out ~/laser/mug/job --name mug
```

It cuts the object into rings wherever the art has a blank ring all the way round, so no line
sweeps bare surface; burns the tone image as a 50% chequer; refuses a line too busy for the stream
(95 moves a second); re-opens every file it wrote; and checks that every line of the art is in
exactly one band. Give it the Job tab's **Ledger** download as `--skip-burned` and a rebuilt job
leaves out what is already burned. It refuses a ledger with a part-burned band (nobody knows which
of its lines burned) or one from another measurement of the object.

**LightBurn's side.** LightBurn stays open on its computer with the bridge device connected. The
queue drives it over LightBurn's own UDP remote (port 19840, replies on 19841), at the address the
bridge connection came from. A box open on LightBurn's screen blocks it: the queue then stops with
"LightBurn is busy or has a box open on its screen".

The builder needs numpy and OpenCV. Give it `--folder` when LightBurn runs on another computer.

**Limits.** The queue has run against the logs of the real jobs and against fakes, not yet on the
printer, and LightBurn has not yet opened a file the band builder wrote. Rehearse the first band of
a new job with the beam off: the rehearsal is checked against the plan like a burn.

### Rotary records: keep, name, bring back

The **Saved objects** part of the Rotary tab, and these commands, replace editing `rotary.json` by
hand and restarting OctoPrint:

| Command | What it does |
|---|---|
| `rotary_export` | The stored measurement as JSON |
| `rotary_import` | Put a record in force. It is checked against the bridge's surface model first, the one it replaces is kept in `rotary_backups/`, and it comes in **stale** unless `trusted` (built from this clamping's own touches) |
| `rotary_runout` | Set the measured wobble: `stations` `[[y, e, phase_deg], ...]`, or `samples` `{y: [[b_deg, top_z], ...]}` to have each station fitted |
| `rotary_trust` | Clear a stale flag by decision, with a written `reason` (it goes in the log and the record). For a like object or an imported record, only this or a new measurement clears it |
| `rotary_save`, `rotary_load`, `rotary_forget`, `rotary_library` | Named copies. A like object clamped afresh comes back stale (it never sits where the last one did); `same_clamping` is for an object that has not left the chuck |

### When the printer stops answering

The [link guard](#link-guard-a-lost-ok) handles a lost `ok`. A dead firmware is its other rule, for every
LightBurn job. Nothing at all from the printer for 8 s while a job is being sent (its reports come every 2 s) is a
hung firmware: the beam is wherever it was, no command can reach it, and the guard cuts the printer's power through
the Home Assistant switch named in the settings. A printer that never sends reports by itself is not judged by this rule.

Either rule's power cut loses the rotary's angle, so the guard keeps the last B it sent. Every move of a raster line
has the same B, and then the angle is known. If the rotary was turning, the guard gives the range it was in. To carry on:

1. Switch the printer on and home it (`G28`) with the same head on as before.
2. Send `G92 B<that angle>`.
3. The home marked the measurement stale. Clear that: **Use it as it is** with a reason, or the housing check.
4. Press **The angle is restored** (`job_hang_ack`). Until then the job queue burns nothing, even after an OctoPrint
   restart. The plugin's own correction for a power cycle keeps out of it, so the `G92` is needed.

 Over the 33.7 hours of streaming in the logs of 25 to 30 November
2026 the printer was never silent for more than 2.1 s, so 8 s leaves a wide margin.

## Close-up camera (10W head camera, for LightBurn)

The 10W's camera normally only takes Luban's whole-bed photo. OctoBurn makes it a precise camera
for LightBurn. Draw a box round an object in the **Close-up camera** section of the tab, and the head
photographs it from 40 to 60 mm above its top. The plugin places every photo on the bed in
LightBurn coordinates, distortion-free, over a fresh overview, and serves one whole-bed image
(15 px/mm) at `/plugin/laserheightprobe/closeup.mjpg`. LightBurn shows it as a camera
("10W close-up"), so what you draw on the crisp object is where the beam lands.

**Use.** Press **Overview**, or let the close-up take its own. Drag the box and set the height of the
tallest thing under the dashed area, 0 for flat. Plan shows tiles, time and clearance without
moving. Press **Take close-up**, then Update Overlay in LightBurn. LightBurn's macros: **Head photo** (M240)
takes a new overview and rebuilds the close-up image on it. **Close-up again** (M240 P1) repeats
the last box, only within 30 minutes and only before a new overview.

**Measured** (2026-11-21, against crosses burned on paper earlier; the tests themselves fired no laser): positions repeat within
0.04 mm from Z45 to Z80 and within 0.16 mm anywhere in a photo; an 18-tile close-up put four
crosses within 0.25 mm; neighbouring photos agree within about 0.1 mm. Without the approach from
-X/-Y, X is 0.5 mm out (backlash); Y backlash is 0.04 mm. A one-tile close-up takes about 95 s:
a fresh overview, the photo, the moves and the compose on the OctoPrint host.

**How it stays right:**
- The camera model: pinhole with non-square pixels (vertical scale 0.938), radial distortion, a
  small tilt, and its offset from the beam (about 59.7 mm to the -X side), calibrated from a
  printed ChArUco board photographed from known head positions (stage A) and ArUco markers (or
  crosses) burned by the beam (stage B). Stage B uses the ones on the left, because the camera
  cannot reach LightBurn X beyond about 260.
- Every photo is reached from the same side (-X, -Y), so that any backlash is taken up the same way each time.
- The bed is about 1.8 mm uneven: with the height map, the image follows its surface and adds the
  firmware's lift under the head.
- In room light the head shades the right of every close-up photo, more of it the further left
  the head is (photo column 660 at head X144, 846 at X242): each column of tiles is planned so a
  lit neighbour covers its band, each photo's own band is found from the photo, and the tiles are
  levelled against the overview. Only that band can be taken for shadow, so a dark object is
  never levelled away.
- The tab says how old the close-up photos are and warns when the overview is newer. After
  LightBurn's Head photo macro the old photos sit on the new overview.

**Calibrate** once, or after the camera or the module is knocked. Open the **Calibrate** pane and
its card **Close-up camera and red dot**. Print the board from its PDF at 100 % (actual size, no "fit to
page"): the card links the A4 board for A4 or Letter paper, the large board for Tabloid or A3,
and the two Letter sheets one page each (`closeup_board.pdf`, for a logged-in user). Every page
carries a line that must measure 100 mm with a ruler. Tape the board flat in the middle of the
bare bed, tick that the bed holds nothing else, **Photograph the board** (56 photos, about
25 min), **Solve the lens**. Under the button, **How the photos are solved** has three boxes
(place every printed corner from the photos; also work out each corner's height, for a board that
does not lie flat; measure the print's size and the bed's slope from the head's moves): they
start the way that board is normally solved. Take the board off and burn three or more ArUco markers (four are better) from
LightBurn, anywhere on paper or card taped to the bed (pale material shows a burn best; set its
thickness for flat mode as usual). The card has four 16 mm markers as a LightBurn project whose
layer is already set to Fill (`closeup_markers.lbrn2`; its 20 % power, 3000 mm/min and 0.1 mm
line interval are starting values not tested on any material: try them on scrap first), and
the same markers as an SVG (`closeup_markers.svg`). The bridge keeps the laser-on lines of the
last flat burn (`last_burn.json`, up to 20,000 lines), and the step finds the markers among them:
filled squares 8 to 30 mm across, square to X and Y, read against DICT_4X4_250 whichever way the
fill's lines run, with nothing else burned within a quarter of their side; spread out, not on one
line. So they may be dragged and resized, but not rotated. Their four corners each are the points
the camera is tied to, and the number each photo shows must be the one burned there. Crosses
still work (two lines 8 to 30 mm long, along X and Y, crossing in their middles, nothing else
burned within 12 mm; `closeup_crosses.svg` has four, at (60, 100), (200, 100), (60, 250),
(200, 250) when its blue bed outline lies on the work area; switch that layer's output off): the
photos go to the last burn's markers, else to its crosses, else to those four fixed places, as
before. **Find the paper** reads the overview photo and says where a light sheet is in
LightBurn's coordinates, or that it cannot tell (a small piece, or card no lighter than the bed):
that check is advice only. OctoBurn never burns any of them itself. **Photograph the markers or
crosses** (about 7 min), **Line the camera up with the laser**. The card's title says which calibration is in use
and whether a new one is waiting. The new one is shown as a short table (camera fit, your print's
measured size, bed slope, camera to laser) with a verdict for each row and one for the whole;
good is 0.3 mm or less for the held-back photos and for the markers or crosses (with markers, a row compares their size as burned with what the camera reads), and the full numbers are
under **Details**. If the verdict is good, **Use this calibration**; **Discard this attempt**
throws the new one away. Nothing changes until **Use this calibration**, which asks first, says
what it replaces, and keeps the calibration it replaces (the last five, as
`camera_model.replaced-<date>-<time>.json` beside `camera_model.json` in the plugin's data
folder). **Go back to the previous calibration** puts the newest kept one back in use and keeps
the one it replaces, so pressing it twice ends where it started. A calibration that is not lined
up with the laser, or whose numbers no camera could have (a focal length or lens centre far
outside the photo, or not a number), is refused.

The 56 photos and 25 minutes are the A4 board's. The large board and the two Letter sheets take
63 photos in about 10 minutes, from Z80 up. [docs/CALIBRATION.md](docs/CALIBRATION.md) walks
through the whole calibration for a user: choosing a board, each row of the result table, every
message the solve can give, and when to calibrate again.

A calibration covers the head heights its board was photographed from, and a close-up outside
them is refused. The **Stand-off** setting (the head's Z for a close-up of the bare bed, raised by
the object's height over an object; default 50 mm) must therefore be inside that range: a calibration from the large board or the two
Letter sheets starts at Z80. The Camera pane shows the range beside its Stand-off field; when the
setting is outside it, the pane and the calibration card say so and offer a button that sets it to
the nearest height that works (nothing changes it without that button), and the refusal itself
says what to set. The same steps are API commands:
`closeup_calib_capture` with `clear: true` (for `stage: "cross"`, `positions: "burn"` or
`"fixed"` picks the last burn's crosses or the file's places; left out, the last burn's when it
was a set of crosses), `closeup_calib_paper` (with `photo: true` to take a fresh overview when
the last is older than 15 min), `closeup_calib_solve`, `closeup_calib_tie` (with no new calibration waiting it fits the one in use;
`heights`: `"free"`, the default, gives each marker or cross its own height above the bed,
`"centred"` uses centred photos only, `"bed"` takes everything as lying on the bed; `direction`: `"auto"`, the
default, also fits which way the camera looks when the centred photos span 100 mm of height, as the burned
markers' do, and the report's `direction` has the change in mrad and the centred misses by height before and
after; `"keep"` never does; `remark: true` reads the photos again, which also happens by itself when the marks
were made by another build),
`closeup_calib_accept`, `closeup_calib_discard`, `closeup_calib_restore`, and `closeup_standoff`
with `value` for the Stand-off button.
The photos keep which board they are of and the thickness you gave for it: **Solve the lens**
uses those, also after the page is reloaded, unless you change the thickness or a box first.

**The bed must not move** relative to the crosses the camera was tied to: on 2026-11-21 every
cross read about 0.7 mm out in Y although each repeated within 0.04 mm and a G28 within
0.04 mm; overview photos showed the bed plate, and the paper on it, had moved against the frame.
If close-ups and burns disagree, check the bed plate's clamps before recalibrating.

**The module's outline** (the dashed area) is from Snapmaker's CAD: it reaches 74 mm to the
camera side (-X) of the beam, 40 mm to +X, 37 mm front and back, plus a margin
(`closeup_hood_radius`, default 5 mm).

**Safety:** refused with the rotary fitted, while printing or while LightBurn is busy, until a G28
since the printer connected, with a work offset, without the bed height and the 10W's focus
offset, and when the hood would come within 10 mm of the stated height. LightBurn is locked out
while the head moves; the head always ends at the travel height.

### Sheet markers: lining a cut or a burn up with a print

The **Sheet markers** card on the Camera pane finds printed registration markers (ArUco 4x4
squares) on a flat sheet. Enter the markers' printed size and the paper's thickness (16 mm and
0.1 mm unless you change them; the photo height, Z150, is the advanced field) and press **Find
sheet markers**. It asks first and says how tall things on the bed may be: the head takes one
photo from high up, then one over each marker, with the laser off (about a minute and a half for
four markers). The card then shows each marker's centre in LightBurn millimetres and its measured
side, and says in words whether the result is usable: a marker more than 2 % from the size you
entered, or a sheet more than 0.3 mm from the layout it was compared with, is refused. **Download
marker positions (JSON)** is the file a print-and-cut tool reads: every marker's four corners.
The API commands are `markers_find` and `markers_last`.

### Recent burns: a close-up after every burn

When a flat LightBurn job through the bridge has moved with the beam on at a power above 0, and
the bridge has then been idle for 10 s, the 10W photographs the burned area
by itself: the job's burned bounds plus 5 mm round them (clipped to the bed), at the burned
surface's height above the bed (the job's focus Z less the bare bed's focus, never below 0). It
is an ordinary close-up, with all its checks, and like any close-up it takes the mode away as
well as disarming the laser: LightBurn can move nothing until a mode is set again (with **Set the
mode by itself** on, the mode comes back by itself, not armed).
A dry run, LightBurn's Frame and the pointer burn nothing, so they never trigger it.

The **Recent burns** card at the bottom of the Burn tab lists the last 8 jobs: a thumbnail of the
close-up over the burned area, which opens the full crop in a new tab when clicked, the time, how long it
took, the laser dose and the close-up's status. When no close-up was taken the card says why:
the setting is off, the job ended in an alarm, a rotary job, a module with no camera (the 2W IR),
or the close-up's own refusal (the rotary fitted, the camera not calibrated, the area out of the
camera's reach, an obstacle from the obstacle list taller than the burned surface under the
close-up's path, and so on). Nothing fails loudly.

The history keeps the last 50 jobs in `burns.json` in the plugin's data folder, each with its
time, duration, mode, burned bounds (LightBurn mm), dose in joules, maximum power, focus Z and
close-up status; the crops are `burns/<id>.jpg`, served at
`/plugin/laserheightprobe/burns/<id>.jpg`. They need the View permission (a login or an API
key), and only ids in the history are served.
**Clear the list** (API command `burns_clear`, PROBE permission) wipes the history and its photos.
Turn the automatic close-up off with **Take a close-up of the burned area after each LightBurn
burn** (`burn_closeup_after`, on by default) in the settings, under Head camera and close-ups;
the history is kept either way.

### Base from the USB bed camera (optional)

Setting **Close-up base** (`closeup_base`): `headcam` (the default, everything above) or `usb`.
With `usb` the whole-bed picture under the tiles comes from the fixed USB bed camera
(`bedcam_url`, a JPEG snapshot such as go2rtc's `frame.jpeg`) instead of the 10W's overview;
the tiles, the compose and the LightBurn stream are unchanged. The overview (the **Overview** button, the
Head photo macro, and the fresh overview at the start of a close-up) then parks the head instead
of flying to X232 Y178 Z290. With the beam off and LightBurn locked out, the head goes up to Z200
or higher before any XY move, then to `bedcam_park_x/y/z` (default X0 Y300 Z200, Y reached
from -Y). The plugin checks M114, takes the snapshot and moves the head back over where it was,
at that height. The bed moves in Y under the camera, so its picture only lines up with LightBurn
coordinates with the bed at the Y it was calibrated at; a photo or a park Y that does not match the calibration is refused. Refused with the rotary fitted,
which sits at Y300, until a G28, with a work offset, while printing or while LightBurn is busy.
The bed camera's photo is kept as `closeup/bedcam.jpg`; `headcam.jpg` (LightBurn's "10W head
cam") is left alone.

**Calibrate** with the `bedcam_calibrate` API command (PROBE permission). Each step is a candidate
in `closeup/bedcam_candidate.json` until accepted, and the calibration is
`closeup/bedcam.json`:

1. `{"prefs": "<the text of LightBurn's prefs.ini>"}` (or `{"lightburn": <one Cameras[] entry>}`)
   reads LightBurn's "Bed cam - fixed" lens and alignment, which was made with the bed at Y300.
   Moves nothing. Unverified: on 2026-11-21 it read the 140 mm between two burned crosses as
   about 132 mm.
2. With the burned crosses on the bed (LightBurn (60, 100), (200, 100), (60, 250), (200, 250),
   (80, 120), (180, 230), 16 mm) and nothing on top of them, `{"crosses": true}` parks, takes a
   photo, finds each cross near where the current calibration (else the candidate) puts it,
   reports predicted against found (`before`), then fits the homography to the crosses it found,
   keeping LightBurn's lens unless `"lens": false` is given, and reports the new residuals
   (`after`: per cross, the largest and RMS, mm). Six crosses leave four spare equations.
   Options: `crosses_lb` (other crosses), `px` (a rough photo pixel for each, instead of a
   calibration), `search_mm` (default 15).
3. `{"accept": true}` makes the candidate the calibration.

At about 2 px/mm the bed camera finds a cross to about 1 px (0.5 mm) between frames, so expect
residuals of a few tenths of a millimetre at best. The base is a guide, and the tiles carry the
detail.

## Keep LightBurn in sync

`tools/octoburn_lightburn_sync.py` runs on the computer that runs LightBurn and copies what
OctoBurn measured into LightBurn's settings, so no number is typed by hand. Python 3, standard
library only. It loads `lightburn_camera.py` from this checkout to build a missing camera.

It reads OctoBurn's status (`GET /api/plugin/laserheightprobe`) and LightBurn's `prefs.ini`, on
a Mac `~/Library/Preferences/LightBurn/prefs.ini`, on Windows `%LOCALAPPDATA%\\LightBurn\\prefs.ini` (`--prefs` names another). The whole file is JSON, with the devices in
`DeviceList`. For the selected module, say 10W, it checks:

- **"Snapmaker 10W rotary via OctoPrint"**: rotary diameter and object diameter
  (`rotaryDiameter`, `rotaryObjDiameter`) and the marker in its Start GCode,
  `(lhp head=10W mode=rotary dia=78.28)`, all equal to the measured diameter. The marker line is
  rewritten in place, or added first if there is none.
- **"Snapmaker 10W flat via OctoPrint"**: the marker `(lhp head=10W mode=flat)`, and the camera
  "10W close-up" present and pointing at `<octoprint>/plugin/laserheightprobe/closeup.mjpg`. On an
  existing camera only the URL is fixed; a missing one is added.

Device names match loosely ("Snapmaker <head> <rotary|flat>", any case, "via OctoPrint"
optional). Devices for other modules are listed and left alone; run with `--module "2W IR"` for
those. A diameter is only taken from a complete measurement that is not stale.

```
# dry run: prints what would change, writes nothing
OCTOPRINT_API_KEY=... python3 tools/octoburn_lightburn_sync.py
# or with a key file, or a saved status
python3 tools/octoburn_lightburn_sync.py --api-key-file ~/.octoprint_key
python3 tools/octoburn_lightburn_sync.py --status-json status.json
# write it: quit LightBurn first
python3 tools/octoburn_lightburn_sync.py --apply --api-key-file ~/.octoprint_key
```

Options: `--prefs PATH`, `--octoprint URL` (default `http://octopi.local`, also the base of
the camera URL), `--module NAME`, `--skip-rotary` (sync the markers and the camera while the
measurement is stale), `--backup-dir DIR`.

`--apply` refuses while LightBurn runs (`pgrep -x LightBurn`; `tasklist` on Windows, untested there), because LightBurn rewrites
`prefs.ini` while it is open. It first copies `prefs.ini` into
`backup/octoburn-sync/<YYYYMMDD_HHMMSS>/` in LightBurn's folder (or `--backup-dir`), never a
`.bak` beside it, then writes a temporary file and renames it over `prefs.ini`. Only the changed
values are spliced into the text, so every other byte stays as LightBurn wrote it, and the result
must parse to exactly the planned settings or nothing is written.

Exit codes: 0 nothing to do or applied, 1 changes pending (dry run), 2 refused (LightBurn running
on `--apply`, stale or incomplete measurement, device not found, status unreadable).

## 3D printing: filament

Status: written and tested against a simulated printer. **Not yet tried on a machine**: the print
head has not been fitted since. Everything here is off until you switch it on.

### The problem

The Snapmaker 2.0 firmware (4.7.2) looks at the print head's filament sensor only for jobs started
at the touchscreen. A print streamed from OctoPrint gets no pause and no message when the spool
ends: the nozzle prints air. The sensor can still be read. `M119` prints
`filament_extruder0: open` or `TRIGGERED`, and the optional
[patched firmware](docs/firmware/README.md) announces changes by itself (`Filament OUT T0`).

### What OctoBurn does

On the tab's **Printing** pane, the **Filament** card. With the print head fitted (`M1006` says
`3DP`), a job printing and the monitor switched on:

1. **It reads the sensor.** One `M119` every 5 s (a setting), sent by itself with no `M400`, and
   never a second one while the first is unanswered. With the patched firmware nothing is polled:
   the pushed lines are used. Nothing is sent when no job is printing, when another head is fitted
   or when the monitor is off.
2. **Run-out** is two "empty" readings in a row (a setting). One "empty" between two "loaded" is a
   blip and counts for nothing. A pushed `Filament OUT` counts at once, because the firmware has
   already waited a second. A sensor that reads "empty" from the first reading of a job gives a
   warning, not a pause: the head may have no working sensor, or the polarity setting is wrong.
3. **Pause.** OctoBurn asks OctoPrint to pause (so OctoPrint's `PrintPaused` event fires, and
   OctoBurn also fires `FilamentChange` for notification plugins), waits until the buffered moves
   have finished, reads the position (`M114`) and the soft limits (`M211`), then sends:

   ```
   G90
   M83
   G1 E-4 F1800        ; retract (only with the nozzle at 170 C or more)
   G1 Z<z + 10> F600   ; lift, kept 1 mm below the top of the Z travel
   G1 X0 Y0 F6000      ; the park position, refused if it is outside the soft limits
   ```

   The lift is an absolute move to a height worked out from `M114`, not `G91 / G1 Z10 / G90`: the
   number can then be checked against the limit, and a line sent twice cannot lift twice.
4. **While it waits.** The bed keeps its temperature (a cooling bed lets go of the part). After
   5 minutes the nozzle goes to a standby temperature (150 C; 0 switches it off). The standby is
   never above the job's own nozzle temperature, and nothing here ever raises a heater above what
   the job had set.
5. **Unload, Load, Purge.** Each first reheats the nozzle to the job's temperature and waits
   (`M109`), reads it back, and refuses below 170 C (the firmware's own cold-extrusion limit). The
   moves are relative extruder moves; the head does not move. Purge can be pressed again and again.
6. **Resume**, on the card. It reads the sensor and refuses while it reads "empty" (a tick box
   overrides that, and then quiets the monitor until the sensor has read "loaded" again). It reads
   the position and refuses if the head is not where it was parked (a second tick box, for a head
   that was jogged by hand). It reheats the nozzle. Then the way back runs, all in absolute moves:

   ```
   G90
   M83
   G1 E-4 F1800        ; only after a purge: the filament is retracted for the trip
   G1 Z<parked z> F600
   G1 X<x0> Y<y0> F6000
   G1 Z<z0> F600
   G1 E4 F1800         ; un-retract
   G92 E<e0>           ; the extruder value the job expects
   G1 F<the job's feed rate>
   G90 or G91          ; as the job had it
   M82 or M83          ; as the job had it, last
   ```

   The job's modes, feed rate and extruder value come from the lines that were sent to the printer;
   `M114` is the authority for the position.

**OctoPrint's own Resume button.** OctoPrint has no way for a plugin to refuse a resume. It does
ask every plugin for lines to add to its "before print resumed" script, and that script is queued
in front of the job's next line. OctoBurn hands the way back over there, for every resume, whoever
pressed it. So OctoPrint's own Resume also takes the head back up, across and down, reheats first
if the nozzle was in standby, and restores the job's modes: the head cannot go from the park
position straight into the print. What it skips is the two checks. If the sensor still reads
"empty", the monitor pauses the print again a few readings later. Use the card's Resume.

**Cancel while paused.** OctoPrint's cancel script switches the heaters off; OctoBurn sends
`M104 S0` and `M140 S0` as well, in case that script was emptied. The head is not moved: it stays
parked, and nothing travels over the part.

**`M600`, `M25`, `M76` in a job file.** On this firmware they are stubs for touchscreen jobs
(`M600` only makes the firmware believe the filament is out). With the print head fitted they are
never sent: `M600` starts the filament change described above, `M25` pauses the job in OctoPrint
(when it is one of OctoPrint's "pausing commands", as it is by default), `M76` is dropped. Each
gives one notice per job. Lines you type in the terminal are not touched. A setting switches this
off. `M125`, `M701` and `M702` are not compiled into the firmware (it answers "unknown command"),
so they are left alone. OctoBurn itself never sends `G27`, `M600`, `M25` or `M76`.

**OctoPrint's own pause and resume GCODE scripts.** If "After print job is paused" or "Before
print job is resumed" is not empty, it runs as well as the moves above. OctoBurn does not edit
your scripts: the card and a notice tell you, and the way back runs after your resume script, so
the job's modes are restored last.

### Before you switch it on: three things to measure

With the print head fitted. The card lists them and marks each as done.

1. **Which word means "empty".** From the firmware's source `TRIGGERED` should mean "no filament",
   but that has not been seen on a real print head. Load filament, then press **Filament is loaded
   now**: the word `M119` gives at that moment is saved as "loaded". The monitor cannot be switched
   on before this (the patched firmware says OUT and IN itself and does not need it).
   **Read the sensor now** shows the word at any time: pull the filament out and press it again.
2. **What a reading costs.** An `M119` reply is 13 lines, and one user reports that polling made
   prints stutter. **Time 20 readings** measures the answer time while nothing prints. During a
   print the card shows how long each reading took and how long it waited in OctoPrint's queue.
   Whether your prints stutter has to be watched and heard on a test print; raise the interval if
   they do.
3. **The filament path lengths.** Measure with marked filament or a ruler: from the sensor to the
   drive gear, and from the drive gear to the nozzle. Type the load and unload lengths under
   Settings on the card and tick "I have measured". Load and Unload stay off until then; Purge does
   not need them. The first length also tells you how much filament is left when the sensor opens:
   at 10 mm³/s (4.2 mm/s of 1.75 mm filament) two readings 5 s apart use up to 42 mm.

Also jog the head to the park position by hand once, door shut, to see that it is clear.

### The touchscreen during a pause

The firmware tells the touchscreen "idle" during an OctoPrint job and runs the touchscreen's
extruder moves in any state. So the touchscreen's own Load and Unload can probably be used while
the print waits here. **This has not been tried on a machine.** If you use them, press Resume on
the card afterwards: it puts the extruder value back and checks where the head is. Do not home or
jog from the touchscreen during the pause; if the machine was homed or its origin changed, cancel
the print.

### Risks

- **A hot nozzle standing still** oozes, can clog and cooks the material. The standby temperature
  and a purge before resuming reduce it.
- **A blob and a weak layer at the pause point.** The head stops wherever the buffered moves end,
  possibly in the middle of a wall. The retract and lift reduce the blob. The shorter the wait,
  the better the layer bonds.
- **Too late.** If the readings are too far apart for the flow rate, the end of the filament
  passes the nozzle and the print has a gap.
- **Two owners.** The touchscreen shows "idle" during an OctoPrint job and accepts jog, home, heat
  and filament actions at any time. OctoBurn checks the position before the card's Resume, but it
  cannot stop anyone pressing things, and it cannot tell a jogged head from a changed origin.
- **Position after the pause.** Nothing is homed and the motors stay powered, so X, Y and Z come
  back exactly unless the head was pushed hard enough to lose steps. That cannot be detected.
- **The nozzle temperature of new filament.** Resume goes back to the job's own target. A
  different material needs its temperature set by hand after the resume.
- **OctoPrint restarts during the pause.** The nozzle is sent to standby as OctoPrint stops; the
  pause itself is forgotten, and the print has to be cancelled.
- Dual extruder heads are not handled: only extruder 0's sensor is used.

### Settings

All on the card, under Settings; each is checked when saved and again before it is used.

| Setting | Default | Range | Meaning |
|---|---|---|---|
| `filament_monitor` | off | | The run-out monitor. Cannot be switched on before the polarity is learned |
| `filament_poll_s` | 5 | 1 to 60 s | Time between `M119` readings during a print |
| `filament_confirm` | 2 | 1 to 10 | "Empty" readings in a row that mean run-out |
| `filament_empty_word` | `TRIGGERED` | `TRIGGERED`, `open` | The `M119` word that means "empty"; set by "Filament is loaded now" |
| `filament_retract_mm`, `filament_retract_feed` | 4, 1800 | 0 to 20 mm, 60 to 6000 mm/min | Retract at the pause, un-retract at the resume |
| `filament_lift_mm`, `filament_z_feed` | 10, 600 | 0 to 50 mm, 60 to 3000 mm/min | Lift, kept 1 mm below the Z soft limit |
| `filament_park_x`, `filament_park_y`, `filament_travel_feed` | 0, 0, 6000 | inside the soft limits (`M211`), 300 to 12000 mm/min | Park position |
| `filament_standby_temp`, `filament_standby_min` | 150, 5 | 0 to 200 C, 0.5 to 120 min | Nozzle standby while waiting; never above the job's temperature |
| `filament_unload_mm`, `filament_unload_feed` | 80, 1500 | 0 to 300 mm, 30 to 3000 mm/min | Unload (after 5 mm pushed out to soften the tip) |
| `filament_load_mm`, `filament_load_feed` | 60, 300 | 0 to 300 mm, 30 to 1200 mm/min | Load |
| `filament_purge_mm`, `filament_purge_feed` | 10, 150 | 1 to 50 mm, 30 to 600 mm/min | Purge |
| `filament_min_temp` | 170 | 170 to 280 C | No filament move below this |
| `filament_guard_codes` | on | | Never send a job's `M600`, `M25`, `M76` with the print head fitted |

The lengths and the park position are starting values, not measurements of any machine.

API commands, all needing the `PROBE` permission: `filament_change`, `filament_unload`,
`filament_load`, `filament_purge`, `filament_resume` (`override_empty`, `moved_ok`),
`filament_learn`, `filament_time_polls` (`count`), `filament_read`, `filament_settings` (`values`,
`lengths_measured`). The status (`GET`) has a `filament` entry: the sensor state and when and how
it was read, the monitor, the readings' timing, the pause in progress (why, since when, where the
head is, the nozzle and its standby countdown) and, for each button, why it cannot be pressed.

## Probe buttons

- **Deploy**, **Stow** and **Reset alarm** drive the pin by hand. Reset clears a probe alarm,
  shown by the probe blinking.
- **Test the wiring** runs the probe board's check: with the pin up, the probe's touch mode should
  make the output read HIGH. Some clones have no touch mode, so a failure on a clone is not
  proof of a wiring fault. Deploy, push the pin up with a finger, and press Read: latched
  should say "yes".
- **Set the probe to open-drain** is a one-off. Use it only if the white wire measures 5 V.

The buttons are refused while a job runs.

## Permissions

| Permission | Default | What it allows |
|---|---|---|
| `PLUGIN_LASERHEIGHTPROBE_VIEW` | users and admins | Reading progress, results, the probe state and the job queue's state and ledger, exporting a rotary record, and stopping a probe job (not the job queue) |
| `PLUGIN_LASERHEIGHTPROBE_PROBE` | admins | Probe here, the tap test, measuring, the calibration, the probe buttons, saving points, offsets and the datum, the bridge mode and arming, the job queue, and changing rotary records |

## Settings

Every setting has a field on the settings page (Settings > OctoBurn), under a heading, with its
unit and its allowed range in the line below it; rarely changed ones are folded under
"Advanced" at the end of their group (click it to open it; it says how many of its values differ
from the defaults). A value outside its range is refused when you save. A few values are kept with the
settings but set elsewhere: the points list (Probe pane), the picked laser module and the focus
calibration's reference touch (Calibrate pane), and the last material thickness and Off (Burn
pane). The table lists the ones most often asked about, by their label on the page (the bed
mesh ones by their key: their labels are "When a print starts", "Mesh for the bed temperature"
with its "within" box, "Save to the printer's flash" and "Stop G-code that is harmful on this
firmware").

A save with a value that is not safe to use is refused as a whole: nothing in OctoBurn's
settings changes, and a pop-up and the activity log say which value and why ("The OctoBurn
settings were NOT saved: ..."). OctoPrint's own dialog closes as if the save had worked, so
look for that message.

**Updating from a version whose X backlash default was 0.52 mm.** `bridge_backlash_x` (X
backlash, under LightBurn bridge) used to default to 0.52 mm, the value measured on the machine
the bridge was written on. The default is now 0: no correction until you have measured your
own machine. An install that never set the value has been burning with 0.52 mm, so on its
first start with this version the plugin writes 0.52 into its settings and says so once in
OctoPrint's log and in the activity log. Nothing changes until you change it: measure your
machine's backlash with split-line burns, set the value (0 if it has none), and set the bridge
mode again. An install that already holds a value, or already uses a setting that only exists
since the default changed (`auto_home`), is left as it is.

| Setting | Default | Meaning |
|---|---|---|
| Probe board address (`esp_url`) | `http://laserprobe.local` | The probe board's ESPHome web server. Empty: no probe board, and the probe's buttons say so |
| Bed height (`flat_bed_z`) | none | The bare laser platform's Z. Set by "Use last result as bed" after a Probe here on it, or typed (see [Without the probe](#without-the-probe)). Flat mode, close-ups, sheet markers and the red dot need it |
| Quick-swap kit fitted (`quick_swap_fitted`) | not answered | Not answered, yes or no. Compared with the touchscreen's "Quick Swap Kit" setting: see [The machine's travel and the quick-swap kit setting](#the-machines-travel-and-the-quick-swap-kit-setting) |
| Machine travel when the heights were set (`frame_y_max`, `frame_z_max`) | none: recorded the first time the travel is read | Read-only. The machine's Y max and Z max (`M211`) that the stored heights belong to. Changed only by **Confirm the machine's new travel** |
| Probe board timeout (`http_timeout`, Advanced) | 2 s | For each request to the probe board |
| Wait after deploying the pin (`arm_wait_s`, Advanced) | 1.0 s | After deploying, before the latch is cleared and checked |
| Safe Z | none: capture it (automatic job only) | Travel at this height or higher. Must clear the object with the pin out |
| Z floor | none: capture it (required by the automatic job, used by Probe here if set) | No step goes lower |
| Max descent (Advanced) | 80 mm | Automatic job: an extra bound below safe Z |
| Probe here window (Advanced) | 10 mm | Probe here goes at most this far below where you left the head |
| Stages (Advanced) | `0.5; 0.1, 1.5; 0.02, 1.0` | `step, start_above` for each stage, coarse first. A stage approaches at the coarser step and only takes its own steps over the last bracket |
| Check the pin before the first touch of every point (`verify_pin`, Advanced) | on | The first arm of every point resets the probe and checks the pin position in touch mode |
| Set the mode by itself (`auto_mode`) | on | Flat mode with no rotary, rotary mode with the rotary plugged in, once the printer is homed. Never arms. Off on the Burn pane pauses it |
| Home by itself (`auto_home`) | off | G28 after a connect and to clear a work origin: the head moves unasked |
| Samples (Advanced) | 2 | Fine measurements that must agree, the first included |
| Tolerance (Advanced) | 0.05 mm | How closely they must agree |
| Max samples (Advanced) | 4 | Then the point fails |
| Probe feed (Advanced) | 300 mm/min | Each probing step |
| Z travel feed (Advanced) | 600 mm/min | Rises and moves between stages |
| XY travel feed (Advanced) | 3000 mm/min | Travel at safe Z |
| Home (G28) before each automatic job (`home_first`) | on | `G28` before each job |
| Tap test | on | A finger tap before every automatic job and calibration. Off only behind a warning. Probe here always needs one per session |
| Laser modules | `10W = , 0, 0` and `2W IR =` | `name = focus offset, dx, dy`, blank until measured |
| Flip the sign of the LightBurn Z offset column (`lightburn_invert`) | off | See above |
| Module gap (`module_gap`) | 10 mm | How far the laser module's lowest point is above the work at focus (10: the bare 10W hood; a few mm with an air-assist nozzle; 0-10, the 10W's only). Close-ups, the marker search, the obstacle guard and the height map's warning all use it. It replaces the separate "Laser focus gap" |
| Surface mode (`surface_mode_enabled`) | off | The LightBurn bridge's surface mode: the head's Z follows the height map. New and not yet tried on a machine; refused while off. See [Surface mode](docs/SURFACE_FOLLOWING.md#surface-mode) |
| What is on the bed (`platform_height`) | 0 mm | How tall the thing fitted on the bare laser platform is (print bed, spoil board, jig; 0-150). Added to flat mode's focus and to the heights the close-ups, the marker search and the red dot work at. Also on the Burn pane. Not used with the rotary plugged in |
| Lift the head on long moves (`flat_hop`) | on | Flat mode: a move of 30 mm or more with the beam off goes up 80 mm above focus, across and down, so that the laser module clears what stands beside the work. About 12 s a move. Off: every move stays at focus height, so the bed must hold nothing taller than the work (a marked obstacle is still lifted over, and the first move after a mode change or a Stop still goes up first). Not on the settings page: it is the box beside **Arm the laser** on the Burn pane, which asks before it is switched off. See [Long moves in flat mode](#long-moves-in-flat-mode) |
| Follow the bed slope (`bed_plane_follow`) | off | Flat mode: the head's height follows the stored bed slope, so a large job stays in focus on a bed that is not level with the head's travel. The head's Z changes by tenths of a millimetre during a job. Off: one focus height over the whole bed. Not on the settings page: it is the box on the Bed slope card (Calibrate pane), which asks first and needs a stored slope. See [Bed slope](#bed-slope-flat-mode-follows-it) |
| Fastest rotary turn (`rotary_max_b_feed`, Advanced) | 1500 deg/min | Rotary B ceiling for burns and travels (300-2400). See [LightBurn rotary jobs](#lightburn-rotary-jobs) |
| Module bodies (`module_bodies`) | empty | Rotary: `name = gap, -X, -Y, +X, +Y` per line, the size of a module other than the 10W and the 2W IR. See [a shaped object](#a-shaped-object-shoulder-neck-thread) |
| Wait for an answer (`link_ok_s`) | 2.0 s | Link guard: how long a burn line waits for its `ok`, after the queued motion should have ended, before the guard acts |
| Then cut the power after (`link_power_s`) | 3.0 s | Link guard: after a stop, how long to wait for a real `ok` before cutting the power |
| Total hang: cut the power after (`link_hang_s`) | 8 s | Link guard: nothing at all from the printer for this long mid-job cuts the power. 0: off, otherwise 5 to 120. After a restart |
| Printer power switch (`emergency_power_switch`) | empty | Link guard: a Home Assistant switch on the printer's mains, like `switch.laser_printer`. Uses the purifier's Home Assistant URL and token. Empty: no power cut |
| Use the job queue (`job_queue_enabled`) | off | The Job tab. After one Start it arms the laser and starts each file in LightBurn by itself, so it is refused and hidden until switched on |
| LightBurn's computer (`lightburn_host`) | empty | Where the job queue reaches LightBurn's UDP remote. Empty: where its bridge connection comes from |
| Tell me (`job_notify_service`) | empty | A Home Assistant notify service told when the queue finishes or needs someone |
| `mesh_guard` | hold | A print starting with the print head on a bed mesh that cannot be right: `hold` cancels it before its first move, `warn` only says so, `off` does not look. See [3D printing: the bed mesh](#3d-printing-the-bed-mesh) |
| `mesh_auto` | off | The stored mesh for the print's bed temperature: `ask` cancels the print and names it, `load` puts it back by itself |
| `mesh_temp_window` | 10 C | How far a stored mesh's bed temperature may be from the print's (0-50) |
| `mesh_restore_save` | off | `M500` after a stored mesh is put back, so it survives a power cycle |
| `block_harmful_gcode` | on | With the print head fitted, do not send `M420 Z`/`C`, plain `G29`, `G1029 W` or `G27` |

The last results are saved as `last_results.json` in the plugin's data folder. Every file the
plugin keeps there (results, the height map, the print mesh copy, the rotary measurement, the
calibrations) is written whole or not at all: to a temporary file, flushed to the disk, then
renamed over the old one, so a power cut leaves the old file. A file that cannot be written or
read is named in a red line at the top of the tab ("Something stored could not be read or saved") and
in the activity log. A height map is not loaded into the printer unless the copy of the print
mesh is on disk first.

### The machine's travel and the quick-swap kit setting

The touchscreen's "Quick Swap Kit" setting takes 15 mm off the machine's Y max and Z max: an A350
with a laser answers `M211` with `Max: X326 Y347 Z334` when it is off and `Y332 Z319` when it is
on. Home is at those ends, so switching the setting renumbers every point by 15 mm in machine Y
and Z (X stays). Every machine Y or Z that OctoBurn stores is then 15 mm off: the bed height, the
beam offset Y, the overview photo's pose, the camera and red-dot calibrations, stored bed meshes
and height maps. If the setting was switched off after they were set, the head would go 15 mm
too low. Set it to match what is fitted before you calibrate anything.

**The travel is watched.** OctoBurn records the travel (Y max and Z max from `M211`) the first
time it reads it. When the machine later reports a travel more than 0.5 mm different, every
routine that uses a stored height is refused (flat mode, surface mode, close-ups, the marker
search, the red-dot routines, the calibration photos, the overview photo, putting a stored mesh
back), a set mode is withdrawn, and the tab says "The machine's travel now ends at Y... Z...; the
bed height and calibrations were set when it ended at Y... Z... ...". OctoBurn changes no height
itself. Set the typed heights again (the bed height, the beam offset Y, where the overview photo
is taken from), then press **Confirm the machine's new travel** on the settings page (group "The
bed and the laser module"), then calibrate the camera and the red dot again and level the bed
again. The API command is `frame_accept` with `confirm: true`; it is refused while a job or a
routine runs or the laser is armed. A camera calibration, a red-dot calibration, a stored mesh
and a height map each carry the travel they were made in, and each is refused on its own when
that differs from the machine's (a stored mesh from another travel is not put back and not
picked by itself). One from before OctoBurn kept that is taken as made in the recorded travel,
and the confirmation marks it with the old travel, so it stays refused until it is made again.

**The kit question.** OctoBurn reads the touchscreen's setting from `M1005` (a line
`kits: quick_change_kit` when it is on) and compares it with **Quick-swap kit fitted**. When the
two disagree the tab warns and the Setup pane's step needs attention. Burning is not refused for
that, but a calibration that stores absolute heights (the camera's board photos, the red-dot
calibration, saving a named mesh, setting the bed height from a probe result) is, unless the API
request carries `kit_mismatch_ok: true`.

The status carries both: `frame` is `{recorded: [y, z] or null, machine: [y, z] or null,
changed: bool, message}` and `kit` is `{flag: true/false/null, fitted: "yes"/"no"/null,
mismatch: bool, why: text}`. What to set again, and in what order, is in
[troubleshooting](docs/TROUBLESHOOTING.md#the-quick-swap-kit-setting-moves-the-machines-coordinates).

## Development

```bash
cd octoburn
uv venv .venv
uv pip install --python .venv/bin/python pytest
.venv/bin/python -m pytest -q
```

The tests need no OctoPrint, no printer and no probe. `tests/fakes.py` simulates the printer
(moves, soft endstops, M114 in the printer's own format) and the probe board (a surface,
a latch, a pin that stows itself after a trip, and an alarm when the pin cannot deploy). The
tests drive the real G-code bridge and the real HTTP client through them.

## Licence

The code, docs and probe hardware are MIT. See [LICENSE](LICENSE). The logo, the films and the
Snapmaker product photography in them are not: see [NOTICE](NOTICE).
