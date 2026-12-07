# First-time setup: from a fresh install to a first safe burn

This page takes you from a freshly installed OctoBurn to a burn, in three levels. Do them in
order and stop where you have what you need.

| Level | What you get | What it takes |
|---|---|---|
| [Minimum](#minimum-a-burn-on-flat-material-at-a-known-focus) | Burns from LightBurn on flat material, in focus, with OctoBurn's safety checks | A card, a ruler, some scrap. About an hour |
| [Medium](#medium-the-camera-and-the-red-dot) | A sharp photo of the work under your design in LightBurn, and heights measured with the red dot (10W only) | A printed A4 or Letter page, four small burns. About an hour and a half, most of it waiting |
| [Fine](#fine-a-wider-calibration-backlash-and-printed-markers) | The best the camera can do across the whole bed, backlash measured, and cuts lined up with a print | A large print or two Letter sheets of card, more test burns |

Before you start: OctoBurn is installed, the LightBurn link is switched on, and LightBurn has a
device that connects. All of that is in [INSTALL.md](INSTALL.md). Words you do not know are in the
[glossary](GLOSSARY.md). When a message stops you, look it up in
[troubleshooting](TROUBLESHOOTING.md).

> **Safety, every time.**
> - Stay with the machine. OctoBurn's checks catch mistakes while you are there. They do not make
>   it safe to walk away.
> - Goggles for your laser's wavelength (450 nm for the 10W, 1064 nm for the 2W infrared), the
>   enclosure shut, an extinguisher in reach.
> - OctoBurn never arms the laser and never starts a burn by itself. You do both.
> - Each step below says what moves. Before a step that moves the head, look at the bed: nothing
>   should stand where the head will go.

This page is written from the plugin's code and from one A350 with the 10W laser. Steps that have
not been run on a machine in exactly this form say so.

---

## Minimum: a burn on flat material at a known focus

At the end of this level you can put flat material on the bed, type its thickness, and burn from
LightBurn. You do not need the camera, the probe or the rotary.

What must be right, in the order you set it:

1. OctoBurn knows what is fitted, and the machine is homed.
2. OctoBurn knows the height at which the laser is in focus on the bare bed.
3. OctoBurn knows how close the module's lowest point is to the work (the module gap).
4. LightBurn's 0, 0 is where you expect it on the bed (the beam offset).
5. A dry run traces the job where you expect, and then a small burn lands sharp.

### Step 1. Let OctoBurn look at the machine

**You need:** the laser module clipped on and plugged in, the printer on and connected in
OctoPrint, the enclosure door shut.

**You press:** the **OctoBurn** tab, then **Detect** at the right of the status strip.

**What moves:** nothing. OctoBurn asks the printer which head is fitted, whether the rotary is
plugged in, and whether the laser reports that it is clipped on.

**You should see** in the status strip (the row of small labels at the top):

- **Head** `10W` (or your module's name), in green.
- **Door** `Closed`. A printer with no enclosure has no door to report, and that is accepted.
- **LightBurn** `Connected`, if LightBurn's device is connected.

**If it differs:**

- **Head** says "will not fire" (later builds: "not clipped on"): the module is not seated on the
  head or is lying on its side. Clip it on, then press **Detect** again.
- A yellow bar says "ThermalRunaway is on. With the laser fitted the bed reads about -14 C, and it
  would stop the printer." Press **Set up for the laser**, then restart OctoPrint when the blue
  line asks you to. (ThermalRunaway is a separate OctoPrint plugin. This bar only shows if you
  have it.)
- The tab shows "No laser fitted": the printer reports another head. The laser tools stay hidden
  until a laser is fitted and detected.
- The Control tab's OctoBurn panel says the probe board ("ESP") is not reachable: that is the
  home-made probe, which you may not have. Ignore it. In builds whose settings page has a
  **Probe board address** field, clear that field and the panel says "No probe board set up"
  instead.

### Step 2. Home the machine from OctoPrint

**You need:** a clear path. The head goes straight up from where it is, then sideways to its home
position, and the bed slides to its own.

**You press:** OctoPrint's **Terminal** tab, type `G28`, press Send. Use the plain `G28`. The
home buttons on OctoPrint's Control tab home X and Y, or Z, separately, and only the plain `G28`
raises Z before it moves X and Y.

**What moves:** the head goes up to the top of its travel. Then X and Y go to their home
positions: the head moves sideways and the bed moves in Y.

**You should see:** the head stop at the top. If "Set the mode by itself" is on (it is
by default), the Burn pane's checklist then changes from "Flat mode is set automatically once the
printer has been homed (G28) since it connected." to "Flat mode, focus Z..." within a minute or so.
It cannot do that yet if the bed height is not set: that is step 3.

**If it differs:**

- The checklist says the mode cannot be set because "a work offset is in force" (later builds:
  "the printer has a work origin set"). The touchscreen has left a work origin. A `G28` sent from
  OctoPrint clears it. If it comes back, it is the touchscreen putting its saved origin back
  after its own Home: home from OctoPrint, not from the touchscreen.
- There is a setting **Home by itself after connecting, and to clear a work origin**. With it on,
  the head homes by itself when OctoPrint connects. Leave it off until you are sure nothing is
  ever left in the head's way.

### Step 3. Tell OctoBurn where the laser is in focus on the bare bed

OctoBurn keeps this as two numbers and adds them: the **bed height** and the laser module's
**focus offset**. Flat mode focuses at their sum, plus the material thickness you type.

**If you have the OctoBurn probe:** touch the bare bed with **Probe here** (Control tab), press
**Use last result as bed**, and measure the focus offset once as the README describes under
[Calibrate the focus offset](../README.md#calibrate-the-focus-offset). Then go to step 4.

**If you do not have the probe**, only the sum matters. You set the focus offset to 0 and store
the focus height itself as the bed height. You find that height in two passes: first by touch, with
a card, then by burning.

#### 3a. Find the touch height with a card

**You need:** the bare bed, a card whose thickness you have measured (a business card is about
0.3 mm), the laser **not armed**.

**You press:** OctoPrint's Control tab jog buttons. Jog the head over the middle of the bed. Then
jog Z down, in 1 mm steps at first and 0.1 mm steps for the last few millimetres, sliding the
card under the lowest point of the module (the 10W's hood, or your air-assist nozzle).

**What moves:** only what you jog. **This is the one step where you drive the module close to the
bed by hand. Go slowly. Nothing in OctoBurn stops a jog.**

**Stop** when the card just drags.

**Read the height:** in the Terminal tab send `M114` and read the number after `Z:`. Or open the
OctoBurn tab's **Calibrate** pane, open **Focus offset**, and press the **Use current Z** button
beside "Or the card method": it fills the box with the same number and saves nothing.

Touch height = that Z minus the card's thickness.

Jog Z up again before you do anything else.

#### 3b. First guess of the focus height

The focus is above the touch height by the **module gap**: the distance from the module's lowest
point down to the focus.

- Bare 10W, hood as delivered: the gap is 10 mm.
- With an air-assist nozzle or anything else hanging below the hood: the gap is smaller, often
  only a few millimetres. Use the maker's figure as a first guess. Step 3d measures it.
- 2W infrared: there is no fixed gap, because its focus is set with a lever. Focus it by its lever
  over the bed and read Z instead.

First guess of the focus height = touch height + gap.

#### 3c. Type the two numbers

1. **Focus offset 0.** OctoBurn tab, **Calibrate** pane, open **Focus offset**. At "Or type it"
   enter `0` and press **Save offset**.
2. **Bed height = your focus height.** OctoPrint **Settings**, **OctoBurn**, under **The bed and
   the laser module**: type it in **Bed height** and save.

   Builds from before the settings page was reworked have no Bed height field: the value could
   only be set by the probe's "Use last result as bed". If your settings page has no such field,
   [update OctoBurn](INSTALL.md#upgrading).

3. **Module gap.** Same settings group (older builds: under LightBurn bridge), **Module gap**:
   the gap from 3b. If you are not sure, enter the smaller figure. A gap that is too big lets
   OctoBurn bring the module closer to things than it really can.

**You should see** on the Burn pane, under the Focus choices, a line like
"Focus Z 37.70 = bed Z37.70 + 10W offset 0.00".

#### 3d. Check the focus by burning (after step 5, the first time)

A card and a gap give a focus that is right to a few tenths of a millimetre at best. A burn gives
the real answer. Come back here after your first burn works:

1. Tape a flat piece of scrap to the bed. Measure its thickness, say 3.0 mm.
2. Burn five short lines side by side, one at a time. Before each, type a different thickness on
   the Burn pane and press **Apply this focus**: 2.0, 2.5, 3.0, 3.5 and 4.0 mm. Use the same power
   and speed for all, low enough that the lines are fine.
3. The thinnest, sharpest line is in focus. If that was the "3.5" line, the true focus is 0.5 mm
   higher than you entered: add 0.5 to **Bed height**. If it was "2.5", take 0.5 off.
4. If you measured your module gap this way too: gap = the corrected focus height minus the touch
   height from 3a. Put it in **Module gap**.

Typing a thickness smaller than the real one brings the module that much closer to the work. With
a nozzle that sits 2 mm above the work at focus, a line "1 mm low" leaves 1 mm. Do not go lower
than you have room for.

The README describes a generated version of this test under
[Focus ladder](../README.md#focus-ladder-confirm-the-offset-on-material). It needs the probe.

### Step 4. Check where LightBurn's 0, 0 is

**Beam offset** (Settings, OctoBurn, LightBurn bridge) is the machine position of LightBurn's
0, 0. It ships as X 2, Y 0, which is one machine's value. On another A350 it was X 5.6, Y 5.7.
Until you set yours, designs land a few millimetres from where LightBurn shows them. For work you
place by framing that may not matter. For anything placed by coordinates, set it.

The simplest way uses one small burn (so do it after step 5):

1. Tape paper over the front-left corner of the bed. Mark the bed's corner on it, or use an edge
   of the bed's own grid.
2. In LightBurn, with **Start From: Absolute Coords**, draw a small cross centred at X 20, Y 20
   and burn it.
3. Measure with a ruler where the cross is from the bed's front-left corner. Say it is 23 mm from
   the left edge and 18 mm from the front.
4. It should be 20 and 20. Change the beam offset by the difference, the other way: X is 3 mm too
   far right, so take 3 off Beam offset X. Y is 2 mm too near the front, so add 2 to Beam offset Y.
5. Save. **Then set the mode again**: on the Burn pane press **Off**, then **Flat mode**. The
   offset is read when the mode is set, not for each job.
6. Burn the cross again on fresh paper and check.

The Burn pane says what it is using: "LightBurn's X 0, Y 0 is the machine's X ..., Y ..., and
LightBurn can reach X ... to ... and Y ... to ... mm."

The Medium level's camera calibration finds the camera's position against the beam, not this
offset. Set the beam offset first.

### Step 5. A dry run, then the first burn

**You need:** flat scrap taped to the bed, its thickness measured. A small design in LightBurn,
for example a 20 mm square, on the device you made in [INSTALL.md](INSTALL.md#in-lightburn), with
**Start From: Absolute Coords**. Goggles on.

1. **Set the focus.** Burn pane, **1 Focus**: choose **On the bed, or on material**, type the
   thickness in the box before "mm thick".
2. **Set the mode.** Press **Flat mode**. If flat mode is already set (the status strip's Laser
   label shows "Flat"), the same button reads **Apply this focus**: press it.

   *What moves:* nothing yet. OctoBurn asks the printer a few questions and checks that no work
   origin is active.

   *You should see:* a line that starts "Flat mode: the laser is in focus with the head at Z...".
   In the checklist: "Flat mode, focus Z...".
3. **Frame in LightBurn.** Press **Frame**.

   *What moves:* the head goes up, across to the job, down to the focus height, and round the
   job's outline with the laser off.

   *You should see* in the checklist: "The framed job (X...-... Y...-...) keeps clear of
   obstacles."
4. **Dry run.** Press **Dry run** on the Burn pane, then **Start** in LightBurn.

   *What moves:* the whole job, at focus height, with every burn sent at power 0. A dry run does
   not need the laser armed.

   *You should see:* the head trace the design over the scrap, and nothing burn. The checklist
   says "Flat mode, a dry run (nothing burns)."
5. **Back to a real mode.** Press **Flat mode** (or **Apply this focus**) again. A dry run stays a
   dry run until you do.
6. **Arm.** Shut the door. Under **3 Laser** press **Arm the laser**. The button changes to
   **Click again to arm**: click it within five seconds.

   *You should see:* a red bar, "Laser armed: Flat mode, 30:00 left", counting down, with a
   **Disarm** button. The same is shown in OctoPrint's sidebar and in the Control tab on every
   page.

   If the button is grey, the line under it says why: "Pick a mode first.", "The enclosure door is
   open.", "The laser is not seated on the head", "The printer is not connected, or busy."
7. **Start in LightBurn.** Watch the burn.
8. **Disarm** when it has finished. If you forget, the arm runs out by itself (30 minutes unless
   you changed **Arm time**), and it is withdrawn when the door opens or LightBurn disconnects.

**If it differs:**

- LightBurn shows an error and stops at the first burn line, with "the laser is not armed: arm it
  in OctoPrint": you started without arming. Arm, then start again.
- "this job does not say which laser and mode it is for": the LightBurn device has no job marker
  in its Start GCode. See [INSTALL.md](INSTALL.md#in-lightburn).
- You opened the door or pressed Disarm during the job: the job is stopped and a red **Alarm** bar
  appears. Press **Stop** in LightBurn to clear it, arm again, and start the job from the
  beginning. A stopped job cannot be resumed.
- The line is wide or faint: the focus is off. Do step 3d.
- The burn is in the wrong place: do step 4.
- After a flat burn the head moves by itself and takes a photo: that is the automatic close-up of
  the burned area (10W, with the camera set up). Until the camera is calibrated, Recent burns just
  says why there is no photo. You can switch it off in the settings: **Take a close-up of the
  burned area after each LightBurn burn**.

**You now have the Minimum level.** For everyday use, read the user guide's
[A flat burn, start to finish](USER_GUIDE.md#3-a-flat-burn-start-to-finish) and
[What keeps you safe](USER_GUIDE.md#8-what-keeps-you-safe).

Two more settings to look at once:

- **Air purifier.** "Run the purifier for laser jobs" is on by default, for Snapmaker's air
  purifier. Without one, untick it.
- **What is on the bed** (builds that have this box on the Burn pane). If the 3D print bed, a spoil
  board or a jig stays on the laser platform under your work, say how tall it is there. The bed
  height you set in step 3 is the bare platform's.

---

## Medium: the camera and the red dot

This level is for the 10W, which has a camera in it. At the end, LightBurn shows a sharp photo of
the work under your design, and OctoBurn can measure a height with the module's red light.

**You need first:** the Minimum level working, and the two libraries from
[INSTALL.md](INSTALL.md#for-the-camera-features-numpy-and-opencv). If they are missing, the
Camera pane says "numpy and OpenCV are not installed in OctoPrint's Python."

### Step 6. Give OctoBurn the touchscreen's address, and take an overview

The 10W's camera is reached only through the Snapmaker touchscreen, over your network.

**You press:** OctoPrint **Settings**, **OctoBurn**, **Head camera and close-ups (10W)**,
**Touchscreen address**. Enter the touchscreen's address with port 8080, in the form
`http://<address of the touchscreen>:8080`. The touchscreen shows its address in its Wi-Fi
settings. Save.

Then open the **Camera** pane and press **Overview**.

**What moves:** the head goes up, then across to the overview position (X 232, Y 178, Z 290
unless you changed "Overview photo from"), and the camera takes one photo of the whole bed. About
20 seconds. The laser stays off. LightBurn cannot move the head meanwhile.

**You should see:** a photo of the bed on the pane.

**If it differs:**

- "set the touchscreen's address in the settings first": the field is empty.
- "the touchscreen at ... did not answer" or "no new photo from the touchscreen after ... s": try
  again. It is sometimes slow. Check the address, and that the touchscreen is awake and on the
  network.
- "the head's position is not known since the printer connected: home it first (G28)": do step 2.
- "the enclosure door is open, and the head photo moves the head by itself: shut the door first".

### Step 7. Calibrate the camera with the A4 board

A photo is only a picture until OctoBurn knows how a pixel maps to a place on the bed. You teach
it once, with a printed board and four burned crosses.

The whole procedure, with what each number means, is in [CALIBRATION.md](CALIBRATION.md). For this
level choose the **A4 board**: any printer can print it, and it covers the low heights that
close-ups use. In short:

1. **Calibrate** pane, open **Close-up camera and red dot**.
2. Print the A4 board at 100 %, check its 100 mm line with a ruler, tape it flat in the middle of
   the bare bed.
3. Tick the box that says the bed holds nothing but the board. Press **Photograph the board**.
   The head takes 56 photos over about 25 minutes and comes down to 40 mm above the bed.
4. Press **Solve the lens**.
5. Take the board off, tape plain paper down, burn the four crosses from LightBurn, press
   **Photograph the crosses** (about 7 minutes), then **Line the camera up with the laser**.
6. Read the result table. If the verdict is good, press **Use this calibration**.

### Step 8. Put the Stand-off inside the calibrated range

A close-up is taken with the head a set height above the work: the **Stand-off**, 50 mm unless
you change it. The calibration only covers the heights its photos were taken from. On one machine
the A4 board was not found in the photos below 60 mm, so the calibration started at 60 and every
close-up at the default 50 was refused.

**You should see** on the Camera pane, beside the Stand-off field: "The camera calibration covers
... to ... mm above the bare bed."

**If it differs:** when the setting is outside that range, an orange line says so, with a button
**Set Stand-off to ... mm**. Press it. Nothing changes the setting without that button.

![The Close-up camera card: the Stand-off is outside the calibrated range, and the button that sets it](img/ui_camera_closeup_standoff.png)

### Step 9. A first close-up, and the camera in LightBurn

1. Put something flat on the bed. On the **Camera** pane press **Overview**.
2. Drag a box round the work on the photo. Yellow is your box. Dashed red is the area the laser
   module will pass over.
3. Type the height of the tallest thing under the dashed area, 0 for flat work.
4. Press **Plan** to see the photos it would take, without moving. Then press **Take close-up at
   height ... mm**.

   *What moves:* the head takes a fresh overview from high up, then comes down to the Stand-off
   above the height you typed and takes one photo for each green tile. A one-tile close-up takes
   about a minute and a half. The laser is disarmed if it was armed.
5. In LightBurn, add a camera with the address shown in the pane's **In LightBurn** card, and
   press **Update Overlay**. That address is the one your browser used to reach OctoPrint. If
   LightBurn's computer reaches OctoPrint by another address, use that one.

**How good it is.** Measured on one A350 with a calibration from the A4 board: positions repeat
within 0.04 mm from 45 to 80 mm above the bed and within 0.16 mm anywhere in a photo, and four
burned crosses in an 18-tile close-up read within 0.25 mm of where they were burned. Your figures
are in the calibration's own result table.

### Step 10. Calibrate the red dot

The 10W has a small red light aimed at an angle. From where its dot lands in a photo, OctoBurn
works out the height of a surface. It needs one short calibration.

**You need:** flat paper on the bed, with nothing tall within about 135 mm to its right (the light
comes in from the right). A camera calibration in use.

1. **Camera** pane: press **Overview**, and drag a box on the flat paper.
2. **Calibrate** pane, **Close-up camera and red dot**: tick the box at step 2 of the card (the
   bed holds nothing but the paper), then press **Calibrate the red dot there (about 3 min)**.

   *What moves:* the head goes over the box and takes a photo of the dot from five heights, 180 mm
   down to 100 mm above the bed.
3. **Check it.** Put a flat piece of known thickness on the bed, draw a box on it on the Camera
   pane, and press **Height from the red dot** (about a minute). It should read the thickness to
   within about half a millimetre. OctoBurn states 0.4 to 0.6 mm for one reading.

**If it differs:** "the red dot moved ... mm across the heights ... something taller is catching
the light on its way in from the +X side": move the paper, or what stands to its right. "the two
red-dot readings disagree ...: something shiny, dark or uneven under the dot?": the dot does not
show well on polished or very dark surfaces. Put masking tape or paper on the spot.

With the red dot calibrated, the Burn pane's focus choices **At the last Frame from LightBurn**
and **From the red dot, at the box drawn on the Camera tab** work, and the Surface pane can make a
height map **With the red dot**. The user guide covers those.

**You now have the Medium level.**

---

## Fine: a wider calibration, backlash, and printed markers

Do these when you need them. Each stands alone.

### Step 11. Measure X backlash

**X backlash** (Settings, OctoBurn, LightBurn bridge) is how far short the head stops when it
arrives moving to the right. Flat jobs add that distance back. It is 0 unless you set it, and it
differs from machine to machine: 0.52 mm on one A350, below 0.1 mm on another. A wrong value
makes things worse: lines that should meet are split by the error.

OctoBurn does not ship a test file for this. A way to measure it, which has **not yet been tried
on a machine in this form**:

1. In LightBurn draw two short vertical lines at the same X, one directly above the other, and
   one small dot far to the left and one far to the right of them.
2. Order the cuts so that the head burns: the left dot, the lower line, the right dot, the upper
   line. The lower line is then reached moving right, and the upper line moving left.
3. Burn on paper. With no backlash the two lines form one straight line. With backlash the lower
   line sits to the left of the upper one. Measure the step with a loupe or from a close-up.
4. Enter that step as **X backlash**, save, set the mode again (**Off**, then **Flat mode**), and
   burn the test again. The step should be gone. If it grew, the value is too big.

### Step 12. Calibrate with the large board or the two Letter sheets

The A4 board is small, so a calibration from it is best near the middle of a photo and at low
heights. A board that fills the bed, photographed from 80 mm up to the top of the travel, gives a
calibration that also holds for photos taken from high up, and measures your printer's scale error
and the bed's slope on the way.

Choose in [CALIBRATION.md](CALIBRATION.md#choosing-a-board):

- **Large board** if you can print Tabloid or A3.
- **Two Letter sheets side by side**, on card, if you cannot.

Either takes 63 photos in about 10 minutes, and the head comes down to 80 mm above the bed. After
it you burn and photograph the crosses again, and you must raise the **Stand-off** to 80 mm or
more: the page offers the button.

What it buys, measured on one A350 with the large board: held-back photos within 0.07 mm at 80 mm
above the bed, 0.13 mm at 150 mm and 0.20 mm at 330 mm. A sheet of 12 markers read from a single
photo from high up was placed within 0.13 to 0.23 mm, against 0.34 to 0.43 mm with the earlier
calibration.

### Step 13. Line a cut or a burn up with a print: sheet markers

If you print something and then want to cut or engrave it in the right place, print small
registration markers on the sheet with it. OctoBurn finds them and tells you where each one is in
LightBurn millimetres.

**You need:** a camera calibration in use. A flat printed sheet on the bed carrying markers of the
kind called ArUco 4x4 (small black squares with a coded pattern), all of one known size. Nothing on
the bed taller than the height the page states when you start.

**You press:** **Camera** pane, **Sheet markers**. Enter the **Marker size** as designed (the side
of the black square, 16 mm unless you change it) and the **Paper thickness** (0.1 mm for ordinary
paper). Press **Find sheet markers**. A question says what will move and how tall things on the
bed may be. Answer OK only if that is true.

**What moves:** the head takes one photo from high up to find the markers, then crosses the bed
at Z 150 (the "Advanced: photo height Z" field) and takes one photo over each marker. The laser
stays off. About a minute and a half for four markers.

**You should see:** a line that starts "Good: 4 markers found, ...", and a table with each
marker's centre and the side as measured.

![The Sheet markers card after a search of a sheet with 12 markers](img/ui_camera_markers.png)

- **Side as measured** should be the size you entered. A marker more than 2 % off is refused: the
  print is not at true size, or the size you entered is wrong.
- **Off its place in the layout** is shown when the program that asked sent the design's marker
  positions. More than 0.3 mm on average is refused.
- **Download marker positions (JSON)** is the file a print-and-cut program reads: every marker's
  four corners. OctoBurn does not move your design itself. A separate program does that from this
  file.

Measured on one A350, a Letter sheet with four 16 mm markers: 0.06 mm from the layout on average,
and two searches of the same sheet within 0.024 mm of each other at every corner.

**If it differs:** "no marker was found in the overview photo: is the sheet on the bed, face up,
and are its markers DICT_4X4_250?" Check the sheet, the room light, and that the markers are of
that kind. A marker near the right-hand edge of the bed cannot be centred under the camera, which
sits about 60 mm left of the beam: it is reported with a note, not refused.

### Step 14. Check the whole chain

After a new calibration, check it against things it never saw:

1. Burn the four crosses again on fresh paper and take a close-up of them. In LightBurn the
   crosses in the photo should lie on the crosses in the file.
2. If you use markers, search a marker sheet twice without touching it. The two results should
   agree within a few hundredths of a millimetre.
3. Run the focus check of step 3d once more if anything about the module changed.

---

## What works without what

| You have | You can use |
|---|---|
| A laser and LightBurn | Flat mode at a typed thickness, dry run, arming, the door and seating checks, the alarm bar |
| Also the 10W, the touchscreen on your network, numpy and OpenCV | Overview, close-ups, the camera in LightBurn, the photo after each burn, obstacles marked on the photo, the red dot, red-dot height maps, sheet markers |
| Also the rotary and the probe | Rotary mode. Measuring the object in the chuck needs the probe |
| Also the probe | Probe here, the point-by-point job, probed height maps, the focus offset measured by touch |
| The 3D print head | The [Printing pane](PRINTING.md): bed mesh and filament |
