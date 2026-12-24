<p align="center"><img src="../octoprint_laserheightprobe/static/img/octoburn-256.png" alt="OctoBurn" width="140"></p>

# OctoBurn user guide

How to use OctoBurn day to day on the Snapmaker 2.0 A350, with the 10W laser or the 2W infrared
laser: flat burns, the rotary, the camera, height maps and head swaps. The [README](../README.md) has
every setting, the maths and the history. This guide covers how to do things.

The screenshots are of the plugin's real interface, fed with a saved status. The rotary ones,
the sheet markers and the camera calibration result are from a live machine. OctoBurn is an unofficial OctoPrint plugin. It is not affiliated with or
endorsed by Snapmaker or OctoPrint. The logo is adapted from the OctoPrint logo. See
[NOTICE](../NOTICE).

## Contents

1. [The idea](#1-the-idea)
2. [The tab at a glance](#2-the-tab-at-a-glance)
3. [A flat burn, start to finish](#3-a-flat-burn-start-to-finish)
4. [Seeing the work: overview and close-up](#4-seeing-the-work-overview-and-close-up)
5. [Uneven surfaces: height maps and the red dot](#5-uneven-surfaces-height-maps-and-the-red-dot)
6. [The rotary](#6-the-rotary)
7. [Swapping heads](#7-swapping-heads)
8. [What keeps you safe](#8-what-keeps-you-safe)
9. [LightBurn setup and keeping it in sync](#9-lightburn-setup-and-keeping-it-in-sync)
10. [When something goes wrong](#10-when-something-goes-wrong)
11. [3D printing: filament](#11-3d-printing-filament)

Pages of their own:

- [Installing OctoBurn](INSTALL.md): what you need, installing this fork, updating, uninstalling,
  what a restart does, where the data is kept, connecting LightBurn.
- [First-time setup](FIRST_SETUP.md): from a fresh install to a first safe burn, in three levels.
  It includes setting the focus height without the probe.
- [Camera calibration](CALIBRATION.md): the boards, the burned markers (or crosses), reading the result, going back.
- [3D printing](PRINTING.md): the bed mesh and filament run-out, with what has and has not been
  tried on a machine.
- [Troubleshooting](TROUBLESHOOTING.md): messages, their causes and what to do.
- [Why does it do that?](WHY_IT_DOES_THAT.md): what OctoBurn does by itself (hops, close-ups, disarms, cancelled prints), why, and what can be changed.
- [Glossary](GLOSSARY.md): every word the tab and these pages use.

## 1. The idea

OctoBurn is for **attended** burns. It does not make it safe to leave a laser running, and it
does not try to. Its interlocks catch mistakes while you are standing next to the machine. What
it improves is the designer's loop of measure, see, draw, frame, burn and check, so you never
type a focus height, guess a diameter or line a design up by eye.

LightBurn is where you design and press Start. OctoBurn sits between LightBurn and the printer
and handles what LightBurn cannot see. It works with both Snapmaker lasers: the 10W blue
diode and the 2W infrared (1064 nm). The camera and the red dot are on the 10W. The 2W infrared
has a crosshair pointer instead, and its focus comes from a probe touch and a focus ladder.

- **Focus.** Where the beam should be in Z, from the bed, a probe touch, the red dot or a height map.
- **Shape.** A height map the printer follows, so a warped board or a curved lid stays in focus.
- **Round things.** The rotary: it measures the object in the chuck and drives LightBurn's
  rotary jobs around the real axis.
- **Camera.** A close-up camera that LightBurn can use as an overlay, and a photo after
  every flat burn.
- **Mechanics.** X backlash compensation (off until you measure your machine; 0.52 mm on the one pictured) and travel hops. Lines burnt in both
  directions now meet to within 0.05 mm.

  ![Backlash test pattern](img/photo_backlash.jpg)
- **Safety.** The laser fires only when the module is seated, the door is shut and you have armed
  it. These guard an attended burn. They are not a reason to walk away from one.

LightBurn talks to OctoBurn as if it were a GRBL laser on the network (port 2323 unless you change the TCP port setting; the Burn pane shows it). OctoPrint
keeps the USB link to the printer, so you can still jog, watch and stop from OctoPrint.

## 2. The tab at a glance

Open the **OctoBurn** tab in OctoPrint.

![The Burn pane with the rotary fitted, everything ready](img/ui_burn_rotary.png)

From the top down:

- **Status strip.** One chip each for: ready or not, the head fitted, the laser (the mode and
  "not armed", or armed with the time left), LightBurn, the door, the surface the printer follows
  ("Flat" when no height map is loaded), the rotary, and the air purifier. Green is good, red needs you, grey is off.
- **Safety bar.** Appears only when it matters: the laser is armed (with **Disarm**), a job is
  running (with **Stop**), LightBurn's job ended in an alarm, or something failed. The armed
  and running bars stay in view while you scroll.

The strip and the bar refresh by themselves every few seconds, and the armed time counts down. If
OctoPrint stops answering for more than 10 seconds they say **Status unknown** instead of showing
the last answer: until it answers again, treat the laser as armed.

The laser's state is also shown outside the tab, because OctoPrint often puts the OctoBurn tab
in the overflow menu at the right of the tab bar: the **OctoBurn** entry in OctoPrint's sidebar
and the OctoBurn panel in the **Control** tab both say "LASER ARMED" with the time left and a
**Disarm** button, or "Laser safe", with the door's state and any alarm.
- **Panes.** **Burn** is the one you use every day. The others depend on what is fitted:
  - flat bed: **Camera**, **Surface**, **Probe**, **Calibrate**;
  - rotary plugged in: **Rotary** and **Calibrate**;
  - LightBurn bridge on: **Job**, a long job cut into bands and burned one after another. See the
    [README](https://github.com/chrisns/octoburn#the-job-queue-a-long-job-in-bands).
  - with any head, the 3D printing head too: **Printing** ([section 11](#11-3d-printing-filament)).
- **Activity log.** The drawer at the bottom lists every move, measurement and refusal, with times.

The **Ready to burn** card at the top of Burn is a checklist. Each line says what is fine, or what
stops a burn and what to do about it. When every line is green, you can burn.

The **Setup** pane is the guided setup, in three levels: **Minimum** (a safe first burn on flat
material), **Medium** (placing designs with the camera, and the red dot) and **Fine** (the wide
calibration, backlash and sheet markers), plus the 3D printing steps if you tick "I also 3D print".
Each step says whether it is done, what OctoBurn knows now and why it matters, and has a **Go there**
button that opens the right pane or setting. What OctoBurn cannot see for itself (goggles, the
LightBurn device, that arming is yours) you tick. The pane is first while a first burn still needs a
step, and a line under the status strip says how many are left. It only shows where to go: it never
moves the head, sets a mode or arms the laser. [FIRST_SETUP.md](FIRST_SETUP.md) walks through the
same steps in prose.

## 3. A flat burn, start to finish

![The Burn pane on the flat bed](img/ui_burn_flat.png)

1. **Put the work on the bed, and look at what else is there.** The 10W module is big. It reaches
   74 mm to the left of the beam, 40 mm to the right and 37 mm front and back. OctoBurn refuses a
   burn whose module outline would come down over a known obstacle, but it only knows the obstacles
   you mapped or marked. See [section 5](#5-uneven-surfaces-height-maps-and-the-red-dot).
2. **Check the mode.** You do not pick it. OctoBurn sets it from what is plugged in:
   - no rotary: **flat mode**, focused on the bed plus the material thickness you used last;
   - rotary plugged in: **rotary mode** (see [section 6](#6-the-rotary)).

   The Mode step says "set automatically" and why. Pressing **Off** stops LightBurn moving the
   head and pauses the automatic choice until you pick a mode again. Off is kept: after OctoPrint
   restarts, nothing sets a mode (or homes) by itself until you press a mode button.
3. **Say what is on the bed** (the top of step 1 on the Burn pane). OctoBurn knows the height of
   the bare laser platform, and takes the bed to be bare unless you say otherwise. If the
   3D-printing bed, a spoil board or a jig stays on the platform, pick **Something _n_ mm tall
   fitted**, type its height and press **Save what is on the bed**. The focus, and every height
   the camera and the red dot work at, is then counted from its top. Leave it on **The bare laser
   platform** otherwise.

   > **This matters.** At focus the laser module is only a few millimetres above the work. With
   > something fitted and this left on "bare", flat mode would focus on the platform underneath,
   > and the module would be driven into what is fitted. The status strip's Laser chip shows
   > "bed +_n_ mm" whenever a height is set. Making the height lower asks you to confirm first.

   After a change the mode is withdrawn (and the laser disarmed), and set again from the new
   height. The red dot only measures with the same thing on the bed as when it was calibrated:
   calibrate it again after a change. "Use last result as bed" is for the bare platform only.

   Do not put the piece you are burning here. **What is on the bed** is for something that stays
   fitted, job after job, and it raises the focus and every travel and clearance height. The
   piece you burn this time goes in the material box of the next step, which raises the focus
   only.
4. **Set the focus** (step 1 on the Burn pane). Choose one:
   - **On the bed, or on material _n_ mm thick.** The everyday choice. Type the thickness, then
     **Apply this focus**.
   - **From the last Probe here.** You touched the top with the probe from the Control tab panel.
   - **At the last Frame from LightBurn.** Press Frame in LightBurn first. The red dot measures
     the height at the middle of the frame.
   - **From the red dot, at the box drawn on the Camera tab.**
   - **Focus automatically after each Frame** does the Frame option for you every time.

   The line under the options shows the focus Z and where it came from.
5. **Frame in LightBurn.** OctoBurn checks the frame's outline against obstacles and keeps it as
   "the last frame" for the focus option above.
6. **Arm the laser** (step 3). It takes two clicks: the first shows what you are about to do, the
   second arms. If it cannot arm, the button says why: no mode, door open, laser not seated or
   printer busy.

   ![Armed: the red safety bar with Disarm](img/ui_burn_armed.png)

   Arming lasts 30 minutes at most (the Arm time setting; the pane shows what it is set to). Opening the door disarms it at once, and so does LightBurn
   disconnecting: if LightBurn drops its connection or you switch its device, arm again.
7. **Press Start in LightBurn.** Watch it in LightBurn or OctoPrint. Disarm when you are done,
   or let it time out.

   **Disarming in the middle of a job, or opening the door, ends the job.** The beam stops at
   once: OctoBurn drops the queued lines, sends a quick stop (M410) and turns the laser off (M5).
   It then holds an **alarm**, so the rest of the job is refused in LightBurn instead of being
   traced with the beam off. A red **Alarm** bar on the tab gives the reason. To carry on:

   1. Put right what stopped it (shut the door).
   2. Clear the alarm: press **Stop** in LightBurn. Reconnecting LightBurn, or setting the mode
      again on the Burn pane, also clears it. Arming does not.
   3. Arm again and start the job from the beginning. A stopped job cannot be resumed.

   Shutting OctoPrint down or restarting it also stops the beam (quick stop, laser off) before it
   closes. A crash or a power cut of the computer OctoPrint runs on cannot, so do not restart
   OctoPrint during a burn.
8. **Look at Recent burns.** After a flat burn with the door shut, OctoBurn takes a close-up
   photo of the burnt area and lists it with the time, duration, energy and power. Click a
   thumbnail for the full photo.

> **Not yet proven on the machine.** The two Frame focus options and the automatic close-up after
> a flat burn pass their tests but have not yet run on a real burn. Check them on scrap first.
> Flat mode itself has run real burns on one machine.

**Dry run**, next to the mode button, runs the whole job with the laser held at zero power. Use it
to watch the moves, the hops and the focus before you burn something precious.

![Dry run: every burn at S0](img/ui_burn_dry.png)

**The head goes up on long moves.** While it burns, the laser module is only a few millimetres
above the work, and it is wide. So before every move of 30 mm or more with the beam off (from one
shape to a distant one, and LightBurn's last move back to its start), the head goes up 80 mm,
across, and down again. That way it clears a clamp, a weight or a tape roll standing beside the
work. Each lift takes about 12 seconds.

If the job has many long moves and there is nothing on the bed to hit, you can switch the lift
off: untick **Lift the head on long moves (80 mm up, across, down)** under **Arm the laser** on
the Burn pane, and answer the question. It can be changed whenever LightBurn is not running a
job; the mode and the arm stay as they are.

> **With the lift off, keep the bed clear.** The head stays at burning height for every move, a
> few millimetres above the work. Anything on the bed taller than the work (clamps, weights, a
> tape roll, the edge of a fixture) will be hit. While it is off the tab keeps a warning up
> beside the box, in the red armed bar and in the sidebar: "No lift on long moves: keep the bed
> clear of anything taller than the work". OctoBurn still lifts the head over an obstacle you
> marked on the Camera pane, and the first move after a mode change or a Stop still goes up
> first. The setting is kept until you tick the box again.

**A large job on a bed that is not level.** Flat mode keeps one height, and few beds are level
with the head's travel: a quarter of a millimetre per 100 mm is usual. The laser is in focus over
less than half a millimetre, so a job 250 mm across is out of focus at one edge. The **Bed slope**
card on the Calibrate pane measures the slope with the red dot (no laser, about 2 minutes) and
stores it. Tick **Follow the bed slope in Flat mode** there and the head's height follows it, by
tenths of a millimetre, during every flat job. The Burn pane says so beside the mode. Prove the
slope first with the focus ladder at three places:
[the bed slope](CALIBRATION.md#bed-slope-keeping-a-large-job-in-focus).

**Jobs from the touchscreen or from Luban.** They use the touchscreen's own focus height and
camera calibration, not OctoBurn's. The **Touchscreen** card on the Calibrate pane reads them and
says where the two differ, and can copy OctoBurn's camera calibration to the touchscreen for
Luban's camera capture: [the touchscreen](CALIBRATION.md#the-touchscreen-what-it-keeps-for-itself).

## 4. Seeing the work: overview and close-up

The 10W has a camera in it. The 2W IR does not, so the camera options hide when it is fitted.

![The Camera pane](img/ui_camera.png)

- **Overview.** A photo of the whole bed from high up. Quick, about 2.8 pixels per mm.

  ![An overview from the head camera](img/photo_overview.jpg)

- **Close-up.** Drag a box on the overview, type the height of the tallest thing under the dashed
  area, 0 when flat, then **Take close-up**. The head drops to about 50 mm above the work, takes
  overlapping photos, corrects the lens and stitches them into one image in LightBurn's
  coordinates. That is about 15 pixels per mm.

  ![A stitched close-up: burnt crosses read to within 0.2 mm](img/photo_closeup.jpg)

- **In LightBurn.** The camera called **10W close-up** shows that image as LightBurn's overlay.
  Press **Update Overlay**. What you draw on it is where the beam lands: test crosses burnt on
  21 November read back at 0.12 and 0.20 mm. The LightBurn macro **Close-up again** repeats the
  last box. **Head photo** takes a fresh overview.

On the photo, yellow is your box, dashed red is where the module will go and red boxes are
obstacles. Close-ups cannot reach the strip about 60 mm wide down the right of the bed, because the camera
sits to the left of the beam.

A close-up is taken with the head at a set Z, the **Stand-off**: the head's Z for a close-up of the
bare bed, raised by the object's height over an object. It is a head height, not the distance from
the camera to the work. It must be a
height the camera calibration covers. The pane shows that range beside the Stand-off field, and
when the setting is outside it the pane says so and offers a button that sets it to the nearest
height that works.

**Sheet markers** finds printed registration markers on a flat sheet, so that a cut or a burn can
be lined up with a print. Enter the markers' size and the paper's thickness, press **Find sheet
markers**, and read the table: each marker's centre in LightBurn millimetres and its measured
side, with the result in words above it. **Download marker positions (JSON)** is the file a
print-and-cut tool reads. [First-time setup, step 13](FIRST_SETUP.md#step-13-line-a-cut-or-a-burn-up-with-a-print-sheet-markers)
has the steps and what the numbers mean.

![The Sheet markers card after a search](img/ui_camera_markers.png)

## 5. Uneven surfaces: height maps and the red dot

![The Surface pane](img/ui_surface.png)

The printer can follow a height map, so the focus stays right over a warped board or a curved
object. OctoBurn loads the map into the printer's own bed mesh, so every move, LightBurn's
included, follows it.

- **Load into the printer** puts the laser map in. **Restore print mesh** puts back what the
  printer held before it. With a laser fitted that is the firmware's flat placeholder, not a
  levelled print bed (see [Swapping heads](#7-swapping-heads)). **Back to the bed map** swaps an
  object map for the plain bed map.
- **Make a map with the red dot.** The 10W's red dot works as a triangulation gauge. The camera
  sees where the dot lands, and the position gives the height to about 0.3 to 0.6 mm. Draw a box
  on the Camera tab, set the spacing and go. No probe swap needed.

  ![The red dot on paper and on 2.7 mm basswood](img/photo_reddot_wood.jpg)

- **Make a map from the probe results** for the most accurate maps. The probe is good to a few
  hundredths of a mm.

A red-dot map of an object also records the object as an **obstacle**, so flat burns keep the
module off it. On the Camera tab you can mark a drawn box as an obstacle by hand, with its height.
Press **Clear obstacles** when things come off the bed.

![An object map loaded, with the object as an obstacle](img/ui_surface_object.png)

## 6. The rotary

![A tube in the rotary, seen by the head camera](img/photo_rotary_tube.jpg)

Plug the rotary in and OctoBurn switches to rotary mode by itself, but only once the object in
the chuck has been measured. Until then the checklist says the measurement is missing or stale
and links to the **Rotary** pane.

![The Rotary pane](img/ui_rotary.png)

### Measuring an object

The probe measures the object. The 10W burns it. **X homes about 12 mm differently with the probe
fitted than with the 10W**, so measure and burn after the same home. The simplest order:

1. With the **10W seated**, home (OctoPrint, plain home). The Rotary pane then says
   "X was homed with the 10W seated".
2. Lower the head if you need room, and **swap to the probe without homing again**.
3. Press **Measure again** for the same object. It starts from the last measurement and follows
   the housing if the rotary moved. For a new object, use Probe here on its top, then
   **Measure a new object**. Either one touches the rotary's housing, then the object at four turns
   near each end, fits the axis and finds where the body starts and stops. It takes about 20 minutes.
4. **Verify against the object** is optional and takes about 10 minutes. It makes fresh touches
   round the top and from the sides. On the test tube: 0.13 mm rms, sideways within 0.36 mm.
5. Swap back to the 10W **without homing**. If you do home, the measurement goes stale: fit the probe
   and press **Has the rotary moved?**, which clears it when the housing is where it was.

![A stale measurement: OctoBurn says why and what to do](img/ui_rotary_stale.png)

**Has the rotary moved?** touches only the housing, in about a minute, and tells you whether
the measurement still stands. With the 10W on, **Check the height** reads the top with the red
dot at six points, with no probe swap.

### Burning on the rotary

1. In LightBurn, use the **Snapmaker 10W rotary via OctoPrint** device. Its rotary diameter and
   the `dia=` in its start script must match the measurement (within 0.5 mm), or OctoBurn refuses
   the job and tells you the number. The sync tool sets both ([section 9](#9-lightburn-setup-and-keeping-it-in-sync)).
2. Design with **X along the object** and **Y around it**. X 0 is the free end.
3. Arm and Start as for flat work, and stay with it. OctoBurn follows the measured axis and the
   runout, so the focus stays on the surface as it turns.

**Objects that are not perfectly round, or not perfectly in the chuck.** Real flasks and tumblers
are a little oval or tapered, and nobody clamps one dead centre. OctoBurn does not assume they
are perfect:

- It touches the top at four turns (0, 90, 180 and 270 degrees) near each end, so it knows how far
  the surface rises and falls as the object turns: the runout.
- During the burn, Z follows the measured top plus the runout at that angle, and X follows the
  off-centre axis, so the beam stays on the real top of the object instead of the ideal one.
- It fits the axis along the length too, so an object clamped slightly askew is followed end to
  end, and it warns about a taper of more than 1 mm.
- It copes with a swing of up to 3 mm per turn. More than that and it warns you to reseat the
  object before burning.

Slight wobbles that used to show as patchy or soft lines are now far less noticeable. It corrects
the smooth wobble of an off-centre or slightly oval object. It does not map small dents or bumps.

![Rotary test crosses: crisp lines, right place along the tube](img/photo_rotary_cross.jpg)

Good to know:

- **Turning to look at a mark.** OctoBurn turns the rotary the opposite way to LightBurn's Y. A
  mark at LightBurn's Y angle A comes to the top at B equal to minus A.
- **Blue painter's tape barely marks** with the blue 10W at low power, because the tape reflects the
  laser's colour. Burn tests on white paper or wood.
- Close-ups are for flat work only, so rotary burns show a rotary icon in Recent burns.

## 7. Swapping heads

The tab knows which head is fitted and changes with it.

- **Laser fitted.** ThermalRunaway must be off. With the laser on, the bed sensor reads about
  -14 C, which would stop the printer. If ThermalRunaway is on, a bar offers **Set up for the laser**.
- **3D printing head fitted.** The laser tools hide; the **Printing** pane stays
  ([section 11](#11-3d-printing-filament)). If the laser height map is still loaded or
  ThermalRunaway is off, a red card says **Not ready to 3D print** and **Get ready to 3D print**
  fixes both. Heating is refused until it is done.

  ![Not ready to 3D print](img/ui_head_3dp.png)

- **The probe.** It replaces the 10W in the module bay.

  ![The OctoBurn probe head, rendered from its CAD](img/render_probe.jpg)

  It is one printed part on a genuine Quick Swap plate profile. A BLTouch-style probe sits on
  the shelf, with its pin on the 10W's beam axis, so a probe XY is a laser XY. An ESP32 with a
  small OLED sits in the box on the front. It reads the probe and talks to OctoBurn over Wi-Fi. The CAD
  and wiring are in [`hardware/`](../hardware/).

  The probe works from the **Probe** pane and from the **Probe here** panel in OctoPrint's
  Control tab, which touches straight down from where you jogged it and comes back up.

  ![Probe here, in the Control tab](img/ui_control_panel.png)

  The **Probe** pane runs a list or grid of points on its own and holds the probe's own tools:
  deploy, stow, reset alarm and test the wiring. While a job runs, the safety bar shows its
  progress with **Stop**.

  ![A probe job running](img/ui_job_running.png)

- **Calibrate.** The laser module's focus offset and probe XY offset, and the close-up camera and
  red dot calibrations. You rarely need it. Redo the focus offset after a module or head change.
  The camera card's title says which calibration is in use. Its steps give you the board to print
  (a true-size PDF with a 100 mm line to check) and the markers to burn from LightBurn (a
  LightBurn project with its layer set to Fill, or an SVG; crosses still work too).
  The markers may be burned anywhere on paper or card, at any size from 8 to 30 mm, as long as
  they are not rotated: OctoBurn finds them in the last burn LightBurn sent, and **Find the
  paper** says where a light sheet is before you burn. The project's power and speed are
  untested starting values: try them on scrap first.
  A new calibration is shown as a short table with a verdict and is not used until you press
  **Use this calibration**, which asks first and keeps the one it replaces. **Go back to the
  previous calibration** undoes it. [CALIBRATION.md](CALIBRATION.md) walks through all of it.

  The **Focus ladder** card checks the focus height with a burn. It makes a G-code file of short
  lines at different heights; you print the file from OctoPrint's file list yourself (it fires
  the laser, and not through OctoBurn's arm), pick the thinnest line and press **Use this focus**.
  LightBurn's own Focus Test cannot be used through OctoBurn. The procedure is in
  [CALIBRATION.md](CALIBRATION.md#focus-ladder-finding-the-focus-with-a-burn).

  ![The Calibrate pane](img/ui_calibrate.png)

  ![A new calibration, not in use yet: the result table](img/ui_calibrate_camera_result.png)

Remember the rotary rule: home once, then measure and burn without homing in between.

### 3D printing: the bed mesh

**Fitting the laser erases the print bed's levelling.** The printer keeps one bed mesh. When it
starts with a laser or CNC head fitted, the firmware overwrites every height in it with 50.0 and
saves that. Back on the print head, the touchscreen asks you to level again. A print started from
OctoPrint is not asked anything and would print in the air, far above the bed.

The **Printing** page looks after that. It is one of the tab's pages while a laser is fitted, and
it shows by itself when the print head is on. Nothing in its bed mesh cards moves the head or
heats anything. (The Filament card on the same page does both, during a print:
[section 11](#11-3d-printing-filament).) [PRINTING.md](PRINTING.md) has every step, and says which
parts have been tried on a machine.

1. **Before you swap to the laser:** with the bed levelled, press **Save as...**. Give the mesh a
   name, the plate it belongs to and the bed temperature it was levelled at. It is kept in
   OctoPrint, outside the printer. Save one for each plate and bed temperature you print at.
2. **Back on the print head:** press **Read the mesh**. The page says what the printer holds. A
   levelled mesh is drawn as a map of the bed, back row at the top, blue where the bed is low and
   red where it is high, with every height printed in its cell. Switch between "as measured" and
   "with the tilt removed". Under it the page says in words which corner is high and how flat the
   bed is. The erased mesh is named a placeholder and not drawn.
3. Level at the touchscreen as usual, or press **Put back** on a stored mesh. Put back asks first
   and says what it will write. It reads the mesh back afterwards and tells you the largest
   difference. A head that was taken off and refitted may sit a little higher or lower than
   before, so watch the first layer after a Put back.
4. **Compare** shows how two stored meshes differ, or a stored one and the printer's.

**When a print starts,** OctoBurn looks at the mesh before the first line of the job is sent. If
the mesh is a placeholder, cannot be right, or a fade height is set, the print is cancelled and a
red box says why and what to do. It also says if a heater was on, so you can check it went off.
If you want the print all the same, press **Print anyway** and start it again within ten minutes.
The Settings page can turn this into a warning only, or off.

OctoBurn can also pick the stored mesh for the print's bed temperature by itself (Settings, "Mesh
for the bed temperature"). That is off until you turn it on.

A few commands found in start G-code written for other printers are harmful on a Snapmaker:
`M420` with a fade height or `C`, `G29`, `G1029 W` and `G27`. With the print head fitted OctoBurn
does not send them and tells you which line it stopped. The README says why for each.

## 8. What keeps you safe

Stay with every burn. Wear goggles rated for your module's wavelength (450 nm for the 10W,
1064 nm for the 2W infrared), and keep an extinguisher within reach. The checks below catch
mistakes. They do not replace you.

- The laser fires only when you have **armed** it. Arming by hand takes two clicks and lasts 30 minutes at most
  (the Arm time setting). The job queue (the Job tab) arms each band itself after one click on Start.
- **Door open: no firing.** Opening the door disarms an armed laser and stops the purifier. A
  LightBurn job in progress is stopped and ends in an alarm, as it does when you press Disarm
  ([section 3](#3-a-flat-burn-start-to-finish), step 6).
- **Door open: the head does not move by itself.** The head photo, close-ups, calibration
  photos, the marker search, the red dot's routines and the automatic home ask the printer for
  the door before they start and refuse while it is open, or when the printer does not answer.
  Opening the door while one of them, or a probe routine, is moving the head stops it (the tap
  test, which moves nothing, carries on). A printer that reports no enclosure door is not held
  back. Jogging by hand and LightBurn's own moves are not stopped by the door.
- **The armed state shows everywhere.** The tab's red bar, OctoPrint's sidebar and the Control
  tab's panel all show it, with **Disarm**, and keep themselves up to date.
- **Laser not seated: no firing.** The module reports whether it is clipped on.
- **Obstacles.** Flat burns refuse any move at focus height whose module outline would pass over
  a known obstacle taller than the module clears.
- **Travel hops.** Flat travels of 30 mm or more go up 80 mm above focus first, so the module
  clears a tape roll or a lid beside the work. You can switch this off with **Lift the head on
  long moves** on the Burn pane ([section 3](#3-a-flat-burn-start-to-finish)); the tab then warns
  that the bed must be clear for as long as it is off.
- **Rotary heights.** Nothing goes below the object's top anywhere on the bed, because the whole X beam
  drops with Z.
- **A printer that stops answering.** If the printer stops acknowledging burn lines mid-job,
  the link guard first covers one lost reply, then stops the burn and turns the laser off. If
  you have set an emergency power switch in Home Assistant, it cuts the printer's power when the
  printer still does not answer, and keeps trying if the switch cannot be reached. If the printer goes completely silent for 8 s
  mid-job (the Total hang setting), the switch goes off at once. The job queue then burns nothing until you
  confirm the rotary's angle.
- **Module size on the rotary.** On an object with a shoulder or neck, OctoBurn refuses a burn where the
  module's body would touch a higher part beside the beam.
- **Rotary speed.** Rotary moves never turn faster than 1500 deg/min by default. Faster burn
  moves are slowed with their power scaled down to match, so the burn depth stays the same.
- **Air purifier.** It does not start with the burn. It starts once a job has burned 300 joules
  of laser energy (10 W at full power for 30 seconds), or at once when the air sensor reads much
  more fine dust than before the job (PM2.5 up by 300 micrograms per cubic metre). Its gear
  follows the recent laser power while burning (gear 2 above 4 W, gear 3 above 8 W) and the
  smoke afterwards. After the last burn it runs on until two readings in a row are "bearable",
  which is not clean: PM2.5 within 150 of what it was before the job. It runs on for at least
  60 seconds (180 after a heavy burn) and stops after 20 minutes at the latest, even if the air
  is still bad. With no air sensor it runs on a timer worked out from the energy burned. The
  numbers are settings (Air purifier). More:
  [why does it do that](WHY_IT_DOES_THAT.md#the-air-purifier).
- **The network.** The LightBurn link (GRBL over TCP) has no password. Let only the LightBurn
  computer reach port 2323 through the OctoPrint host's firewall.

![The door is open: the checklist says so](img/ui_door_open.png)

## 9. LightBurn setup and keeping it in sync

You make the LightBurn devices yourself, once: [INSTALL.md, Connect LightBurn](INSTALL.md#connect-lightburn)
says how. The reference setup has four, all GRBL over TCP to OctoPrint's PC on port 2323:

| Device | For |
|---|---|
| Snapmaker 10W flat via OctoPrint | flat burns with the 10W, with the 10W close-up camera |
| Snapmaker 10W rotary via OctoPrint | rotary burns with the 10W |
| Snapmaker 2W IR flat via OctoPrint | flat burns with the 2W IR |
| Snapmaker 2W IR rotary via OctoPrint | rotary burns with the 2W IR |

Each device's start script carries a marker such as `(lhp head=10W mode=rotary dia=78.36)`.
OctoBurn reads it and refuses a job for the wrong head, mode or diameter.

After a new rotary measurement, run the sync tool from the plugin folder. It is a dry run unless
you add `--apply`. `--apply` needs LightBurn closed and backs up `prefs.ini` first:

```
.venv/bin/python tools/octoburn_lightburn_sync.py --api-key-file <your OctoPrint key file>
.venv/bin/python tools/octoburn_lightburn_sync.py --api-key-file <your OctoPrint key file> --apply
```

## 10. When something goes wrong

The short list. [TROUBLESHOOTING.md](TROUBLESHOOTING.md) has every message, grouped, with its
cause.

| What you see | What to do |
|---|---|
| Checklist: "The mode cannot be set: the rotary is plugged in but its measurement is stale" | Press **Has the rotary moved?** on the Rotary pane, or measure again. |
| LightBurn job refused: diameter mismatch | Run the sync tool with LightBurn closed, or set the rotary diameter and `dia=` by hand. |
| "X is not known to be homed" | Home, then measure. |
| "... underside height above focus ... are not known" | Measure the module and add it to Module bodies in the settings. |
| "The probe stays in alarm after two resets and a stow" | On the Probe pane press Stow, then Reset alarm, then Test the wiring. Look at the probe's LED and pin. |
| "The touchscreen did not answer" (photos) | Try again: the touchscreen is sometimes slow. |
| The burn did not mark | Check the material (blue tape barely marks), the focus line on the Burn pane, and that you armed it. |
| A red **Alarm** bar, and LightBurn refuses everything ("alarm: ...") | The job was stopped: by Disarm, by the door opening, or by a line OctoBurn refused. The bar gives the reason. Put that right, press **Stop** in LightBurn to clear the alarm (or reconnect LightBurn, or set the mode again), arm again and start the job from the beginning. Arming alone does not clear it. |
| "Status unknown" | OctoPrint has not answered the page for more than 10 seconds. Check that OctoPrint is running and reachable; the page keeps asking. Until it answers, treat the laser as armed. |
| Burn landed off on the rotary | Has the rotary moved? Then Measure again. |
| LightBurn cannot connect | Is the LightBurn computer's IP still the one in the firewall rule and `bridge_allow`? Only one LightBurn can be connected at a time. |
| Anything else | Open the Activity log at the bottom of the tab. It says what happened and why. |

![A failed job says where and why](img/ui_failed.png)

## 11. 3D printing: filament

Not yet tried on a machine: written and tested against a simulated printer, with the laser fitted.
It is off until you switch it on.

**What it is for.** The printer pauses on a filament run-out only for jobs started at its
touchscreen. A print sent from OctoPrint carries on with no filament. On the **Printing** pane,
the **Filament** card can watch the print head's sensor during an OctoPrint print and, when the
filament ends, pause the print, retract, lift, park the head and wait for you.

### Before you switch it on

With the 3D printing head fitted, measure three things. The card lists them and ticks each off.

1. **Which word means "empty".** Load filament, then press **Filament is loaded now**. The monitor
   cannot be switched on before this. **Read the sensor now** shows what the sensor says at any
   time: pull the filament out and press it again to see the word change.
2. **What a reading costs.** Press **Time 20 readings** while nothing prints. Then run a short test
   print with the monitor on and watch and listen for stutter. If there is any, raise "Read the
   sensor every" under Settings.
3. **How long the filament path is.** Measure from the sensor to the drive gear and from the drive
   gear to the nozzle (marked filament or a ruler). Type the load and unload lengths under
   Settings, tick "I have measured" and save. Load and Unload stay off until then.

Also jog the head to the park position (Settings, X0 Y0 to start with) once by hand, door shut,
and see that nothing is in the way. Then press **Switch the monitor on**.

If OctoPrint's own GCODE scripts "After print job is paused" or "Before print job is resumed" are
not empty, the card says so. Empty them while you use the monitor: they would run as well.

### When the filament runs out

1. A red notice says the print is paused. The card shows why, where the head is parked, the nozzle
   temperature and the time until the nozzle goes to its standby temperature (150 C after
   5 minutes). The bed stays hot so the part stays stuck.
2. **Unload** pulls the old filament out. After a run-out there is often only a short piece below
   the drive gear and nothing to pull: then push the new filament in behind it and use Load.
3. **Load** pushes the new filament to the nozzle. **Purge** pushes 10 mm through; press it again
   until the colour is clean. Each button reheats the nozzle to the print's own temperature first
   and waits, so nothing is pushed through a cold nozzle. Wipe the nozzle.
4. Press **Resume** on the card, not OctoPrint's own. It checks that the sensor reads "loaded" and
   that the head is where it was parked, reheats, takes the head back up, across and down to where
   the print stopped, and lets the print go on.

**Change filament** on the card does the same pause at any time during a print, for a colour
change. An `M600` in the G-code does too: with the print head fitted OctoBurn does not send `M600`
to the printer, because this firmware's `M600` is not a filament change.

If you press OctoPrint's own Resume instead, the head still goes back the safe way before the
print continues, but the sensor and the position are not checked first. If the sensor still reads
"empty", the print pauses again a few seconds later.

If you cancel during the pause, the heaters go off and the head stays parked. If the print ends in
the moment the pause is asked for, before the head has moved (your own Cancel, or the bed mesh
guard stopping the print after its home), nothing is moved: the heaters go off, the log has a line
about it, and the only message is the one that says why the print ended.

The bed mesh guard (section 7) and the filament monitor run in the same print. The guard holds
the job twice for a moment, before its first line and straight after its `G28`; the sensor is
polled through both. A pause for filament and the way back are not a new print for the guard.

### The touchscreen during the pause

You can probably also load and unload at the touchscreen while the print waits (this has not been
tried yet). Press Resume on the card afterwards. Do not home or jog from the touchscreen during the
pause.

### What can go wrong

- **A blob or a weak layer where the print waited.** The shorter the wait, the better.
- **A hot nozzle left standing** oozes and can clog. That is what the standby temperature is for.
  Purge before you resume.
- **The filament ends before the pause.** If readings are too far apart for a fast print, the end
  of the filament passes the nozzle and the print has a gap. Shorten the interval, if your printer
  does not stutter.
- **Resume refuses: "the sensor reads empty".** Load filament. If filament is loaded and the
  sensor is wrong, tick "Resume although the sensor reads empty".
- **Resume refuses: "the head is not where it was parked".** If you jogged it by hand, tick "The
  head was moved by hand". If the machine was homed or its origin changed, cancel the print.
- **Two sets of hands.** The touchscreen shows "idle" during an OctoPrint print and lets anyone
  jog, home or heat. OctoBurn cannot stop that.

The [README](../README.md#3d-printing-filament) has the exact G-code, every setting and its range.
