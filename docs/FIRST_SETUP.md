# First-time setup: from a fresh install to a first safe burn

This page takes you from a freshly installed OctoBurn to a burn, in three levels. Do them in
order and stop where you have what you need.

| Level | What you get | What it takes |
|---|---|---|
| [Minimum](#minimum-a-burn-on-flat-material-at-a-known-focus) | Burns from LightBurn on flat material, in focus, with OctoBurn's safety checks | A card, a ruler, some scrap |
| [Medium](#medium-the-camera-and-the-red-dot) | A sharp photo of the work under your design in LightBurn, and heights measured with the red dot (10W only) | A printed A4 or Letter page, four small burns, mostly waiting |
| [Fine](#fine-a-wider-calibration-backlash-and-printed-markers) | A camera calibration that also holds from high up, backlash, and cuts lined up with a print | A large print or two Letter sheets of card, more test burns |

Before you start: OctoBurn is installed, the LightBurn link is switched on, and LightBurn has a
device that connects. All of that is in [INSTALL.md](INSTALL.md). Words you do not know are in the
[glossary](GLOSSARY.md). When a message stops you, look it up in
[troubleshooting](TROUBLESHOOTING.md). The foot of the OctoBurn tab shows which build you have
("OctoBurn fork build ...").

**Before any calibration, set the touchscreen's "Quick Swap Kit" setting to match what is
fitted**, and answer **Quick-swap kit fitted** in OctoBurn's settings the same way. The setting
moves every machine Y and Z by 15 mm, so changing it later means setting the heights of this
page again: see
[the quick-swap kit setting](TROUBLESHOOTING.md#the-quick-swap-kit-setting-moves-the-machines-coordinates).

> **Safety, every time.** The Snapmaker lasers are Class 4: the beam and its reflections can blind
> and start fires.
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
2. OctoBurn knows the height at which the laser is in focus on the bare bed, and anything that
   stays on the bed.
3. OctoBurn knows how far the module's lowest point is above the work at focus (the module gap).
4. LightBurn's 0, 0 is where you expect it on the bed (the beam offset).
5. A dry run traces the job where you expect, and then a small burn lands sharp.

### Step 1. Let OctoBurn look at the machine

**You need:** the laser module clipped on and plugged in, the printer on and connected in
OctoPrint, the enclosure door shut.

**You press:** the **OctoBurn** tab, then **Detect** at the right of the status strip (the row of
small labels at the top).

**What moves:** nothing. OctoBurn asks the printer which head is fitted, whether the rotary is
plugged in, and whether the laser reports that it is clipped on.

**You should see** in the status strip:

- **Head** `10W` (or your module's name), in green.
- **Door** `Closed`. On a printer without an enclosure the Burn pane's **Ready to burn** list says
  "The printer reports no enclosure door."
- **Laser** `No mode, not armed` (or `Flat mode, not armed` once a mode is set).
- **LightBurn** `Connected`, if LightBurn's device is connected.

**If it differs:**

- **Head** says `10W, not clipped on` or `10W, will not fire`: the module is not seated, or reports
  a fault. Clip it on, then press **Detect** again.
- A yellow bar says "ThermalRunaway is on. With the laser fitted the bed reads about -14 C, and it
  would stop the printer." Press **Set up for the laser**, then restart OctoPrint when the blue
  line asks you to. (ThermalRunaway is a separate OctoPrint plugin. The bar only shows if you
  have it.)
- The tab shows "No laser fitted": the printer reports another head. The laser tools stay hidden
  until a laser is fitted and detected.
- **No probe?** The probe is a home-made add-on; most owners do not have one (see the README's
  [Without the probe](../README.md#without-the-probe)). OctoPrint's Control tab panel then says
  "Probe board not answering". Clear **Probe board address** (OctoPrint **Settings**,
  **OctoBurn**, **Probe board**) and the panel says "No probe board set up" instead.

### Step 2. Home the machine from OctoPrint

**You need:** a clear path. The head goes straight up from where it is, then sideways to its home
corner, and the bed slides to its own.

**You press:** OctoPrint's **Terminal** tab, type `G28`, press Send. Use the plain `G28`: it raises
Z before it moves X and Y.

**What moves:** the head goes up to the top of its travel. Then the head moves sideways and the
bed moves in Y to their home positions.

**You should see** in the Burn pane's **Ready to burn** list: "Flat mode is set automatically once
the printer has been homed (G28) since it connected." changes to "Setting flat mode automatically
(no rotary)." and then "Flat mode, focus Z...". That needs the bed height of step 3. Until then
the list says "The mode cannot be set: ..." with the reason. ("Set the mode by itself" is a
setting, on by default. It never arms the laser.)

**If it differs:**

- "The mode cannot be set: the printer has a work origin set (...): home the machine from
  OctoPrint (G28) to clear it". The touchscreen leaves a work origin after its own Home and after
  a thickness measurement. Home from OctoPrint, not from the touchscreen.
- "Off was pressed: pick a mode (press Flat mode) before LightBurn can move the head." After
  **Off** on the Burn pane nothing sets a mode by itself, also after OctoPrint restarts, until you
  press **Flat mode**.
- The setting **Home by itself after connecting, and to clear a work origin** is off by default.
  With it on, the head homes by itself whenever OctoPrint connects. Leave it off unless nothing is
  ever left in the head's way.

### Step 3. Tell OctoBurn where the laser is in focus on the bare bed

OctoBurn keeps this as two numbers and adds them: the **Bed height** (a setting) and the laser
module's **focus offset** (Calibrate pane). Flat mode focuses at their sum, plus what is on the bed
(3e), plus the material thickness you type.

**If you have the OctoBurn probe:** touch the bare bed with **Probe here** (Control tab), press
**Use last result as bed**, and measure the focus offset as the README describes under
[Calibrate the focus offset](../README.md#calibrate-the-focus-offset). Then do 3d and 3e.

**If you do not have the probe**, only the sum matters. You set the focus offset to 0 and store
the focus height itself as the bed height. You find it in two passes: by touch with a card, then
by burning.

#### 3a. Find the touch height with a card

**You need:** the bare bed, a card whose thickness you have measured (a business card is about
0.3 mm), the laser **not armed**.

**You press:** OctoPrint's Control tab jog buttons. Jog the head over the middle of the bed. Then
jog Z down, 1 mm steps at first and 0.1 mm for the last few millimetres, sliding the card under
the lowest point of the module (the 10W's hood, or your air-assist nozzle).

**What moves:** only what you jog. **You drive the module close to the bed by hand here. Go
slowly. Nothing in OctoBurn stops a jog.** Stop when the card just drags.

**Read the height:** in the Terminal tab send `M114` and read the number after `Z:`. Or on the
OctoBurn tab's **Calibrate** pane open **Focus offset** and press the **Use current Z** button on
the line "Or the card method, a card under the hood just drags at Z": it fills that box and saves
nothing.

Touch height = that Z minus the card's thickness. Jog Z up again before anything else.

#### 3b. First guess of the focus height

The focus is above the touch height by the **module gap**: how far the module's lowest point is
above the work when the laser is in focus.

- Bare 10W hood: 10 mm.
- With an air-assist nozzle or anything else hanging below the hood: less, often a few
  millimetres. Use the maker's figure as a first guess. 3d measures it.
- 2W infrared: its focus is set with its lever or by eye, so there is no fixed gap. Focus it over
  the bed and read Z instead.

First guess of the focus height = touch height + gap.

#### 3c. Type the numbers

1. **Focus offset 0.** **Calibrate** pane, **Focus offset**, line "Or type it": enter `0` and press
   **Save offset**.
2. **Bed height = your focus height.** OctoPrint **Settings**, **OctoBurn**, group **The bed and
   the laser module**: type it in **Bed height** and save.
3. **Module gap**, same group: the gap from 3b (0 to 30 mm, default 10). If you are not sure,
   enter the smaller figure. A gap that is too big lets OctoBurn bring the module closer to things
   than it really can: close-ups, the marker search and the obstacle guard all keep clear by it.

**You should see** on the Burn pane, under the focus choices, a line like
"Focus Z 37.70 = bed Z37.70 + 10W offset 0.00". The numbers are an example: yours depend on the
machine, and on the touchscreen's "Quick Swap Kit" setting, which moves every machine Z by
15 mm. The offset is the fitted module's: each module
keeps its own (Calibrate pane, **Focus offset**, with that module fitted), and with no offset for
the fitted module the Burn pane says so instead of borrowing another module's.

#### 3d. Check the focus by burning (after step 5, the first time)

A card and a gap give a focus right to a few tenths of a millimetre at best. A burn gives the real
answer. Come back here after your first burn works:

1. Tape a flat piece of scrap to the bed. Measure its thickness, say 3.0 mm.
2. Burn five short lines side by side, one at a time. Before each, type a different thickness on
   the Burn pane and press **Apply this focus**: 2.0, 2.5, 3.0, 3.5 and 4.0 mm. Same power and
   speed for all, low enough that the lines are fine.
3. The thinnest, sharpest line is in focus. If that was the "3.5" line, the true focus is 0.5 mm
   higher than you entered: add 0.5 to **Bed height**. If it was "2.5", take 0.5 off.
4. To measure your module gap: gap = the corrected focus height minus the touch height from 3a.
   Put it in **Module gap**.

A thickness smaller than the real one brings the module that much closer to the work. With a
nozzle 2 mm above the work at focus, a line "1 mm low" leaves 1 mm. Do not go lower than you have
room for.

#### 3e. Say what is on the bed

The bed height is the bare laser platform's. If the 3D-printing bed, a spoil board or a jig stays
on the platform under your work, OctoBurn must know how tall it is.

**You press:** Burn pane, card **1 Focus**, box **What is on the bed**. Pick **The bare laser
platform**, or **Something [ ] mm tall fitted (print bed, spoil board, jig)** and type its height
(0 to 150 mm). Press **Save what is on the bed**. Lowering the number asks you to confirm first.

**What changes:** the focus and every working height (close-ups, the marker search, the red dot)
are raised by that much. Saving withdraws the mode and with it any arm: press **Flat mode** again
(the automatic mode does it by itself). It is not used with the rotary plugged in.

**You should see:** "Saved: something ... mm tall is fitted." under the box, and on the status
strip the Laser label ends with "bed +... mm".

### Step 4. Check where LightBurn's 0, 0 is

**Beam offset** (Settings, OctoBurn, **LightBurn bridge**) is added to LightBurn's X and Y so that
LightBurn's 0, 0 is where the beam lands. It ships as X 2, Y 0, one machine's value; on another
A350 it was X 5.6, Y 5.7. Until you set yours, designs land a few millimetres from where LightBurn
shows them. For work placed by framing that may not matter. For anything placed by coordinates,
set it.

One small burn checks it (so do it after step 5):

1. Tape paper over the front-left corner of the bed. Mark the bed's corner on it.
2. In LightBurn, with **Start From: Absolute Coords**, draw a small cross centred at X 20, Y 20 and
   burn it.
3. Measure where the cross is from the bed's front-left corner. Say 23 mm from the left edge and
   18 mm from the front.
4. It should be 20 and 20. Change the offset by the difference, the other way: X is 3 mm too far
   right, so take 3 off Beam offset X; Y is 2 mm too near the front, so add 2 to Beam offset Y.
5. Save. **Then set the mode again**: Burn pane, **Off**, then **Flat mode**. The offset is read
   when the mode is set, not for each job.
6. Burn the cross again on fresh paper and check.

The Burn pane says what it uses: "LightBurn's X 0, Y 0 is the machine's X ..., Y ..., and
LightBurn can reach X ... to ... and Y ... to ... mm."

Set the beam offset before the camera calibration of the Medium level: its crosses are burned at
LightBurn positions.

### Step 5. A dry run, then the first burn

**You need:** flat scrap taped to the bed, its thickness measured. A small design in LightBurn,
for example a 20 mm square, on the device you made in [INSTALL.md](INSTALL.md#in-lightburn), with
**Start From: Absolute Coords**. Goggles on.

1. **Set the focus.** Burn pane, **1 Focus**: choose **On the bed, or on material** and type the
   thickness in the box before "mm thick".
2. **Set the mode.** Under **2 Flat mode** press **Flat mode**. When flat mode is already set, the
   same button reads **Apply this focus**: press it.

   *What moves:* nothing. OctoBurn checks the printer and that no work origin is active.

   *You should see:* a line that starts "Flat mode: the laser is in focus with the head at Z...".
   In Ready to burn: "Flat mode, focus Z...".
3. **Frame in LightBurn.** Press **Frame**.

   *What moves:* the head goes round the job's outline with the laser off.

   *You should see* in Ready to burn: "The framed job (X...-... Y...-...) keeps clear of
   obstacles."
4. **Dry run.** Press **Dry run** on the Burn pane, then **Start** in LightBurn.

   *What moves:* the whole job, at focus height, with every burn sent at power 0. A dry run does
   not need the laser armed.

   *You should see:* the head trace the design and nothing burn. Ready to burn says "Flat mode, a
   dry run (nothing burns)."
5. **Back to a real mode.** Press **Apply this focus**. A dry run stays a dry run until you do.
6. **Arm.** Shut the door. Under **3 Laser** press **Arm the laser**. It changes to **Click again
   to arm**: click within five seconds.

   *You should see:* a red bar, "Laser armed: Flat mode, 30:00 left", counting down, with a
   **Disarm** button. OctoPrint's sidebar and the Control tab show "LASER ARMED" too.

   If the button is greyed out, the line under it says why, for example "Pick a mode first.",
   "The enclosure door is open.", "The laser will not fire: ..." or "The printer is not connected,
   or busy."
7. **Start in LightBurn.** Watch the burn.
8. **Disarm** when it has finished. If you forget, the arm runs out by itself (**Arm time**, 30
   minutes by default), and it is withdrawn when the door opens or LightBurn disconnects.

**If it differs:**

- LightBurn stops at the first burn line with "the laser is not armed: arm it in OctoPrint ...":
  arm, then start again.
- "a burn move arrived outside a job (no Start GCode marker)": if you pressed **Frame**,
  LightBurn is framing with the laser on: set its frame (Fire) power to 0 % in the Move window,
  or switch its **Fire** button off if yours shows one, and frame again. If you pressed **Start**, the LightBurn device has no job marker in its Start GCode. See
  [INSTALL.md](INSTALL.md#in-lightburn).
- You opened the door or pressed Disarm during the job: the job is stopped and a red **Alarm** bar
  appears. Press **Stop** in LightBurn to clear it (arming does not), arm again, and start the job
  from the beginning. A stopped job cannot be resumed.
- The line is wide or faint: the focus is off. Do step 3d.
- The burn is in the wrong place: do step 4.
- After a flat burn the head moves by itself and takes a photo: the close-up of the burned area
  (10W, camera set up), shown under **Recent burns**. It takes the mode away and disarms the laser. Not after a job
  you stopped. Switch it off in the settings: **Take a close-up of the burned area after each LightBurn burn**.

**You now have the Minimum level.** For everyday use, read the user guide's
[A flat burn, start to finish](USER_GUIDE.md#3-a-flat-burn-start-to-finish) and
[What keeps you safe](USER_GUIDE.md#8-what-keeps-you-safe).

**Air purifier.** "Run the purifier for laser jobs" (Settings, OctoBurn, Air purifier) is on by
default, for Snapmaker's air purifier. Without one, untick it.

---

## Medium: the camera and the red dot

This level is for the 10W, which has a camera in it. At the end, LightBurn shows a sharp photo of
the work under your design, and OctoBurn can measure a height with the module's red light.

**You need first:** the Minimum level working, and numpy and OpenCV from
[INSTALL.md](INSTALL.md#for-the-camera-features-numpy-and-opencv).

### Step 6. Give OctoBurn the touchscreen's address, and take an overview

The 10W's camera is reached only through the Snapmaker touchscreen, over your network.

**You press:** OctoPrint **Settings**, **OctoBurn**, **Head camera and close-ups (10W)**,
**Touchscreen address**. Enter it as `http://<the touchscreen's address>:8080` (the touchscreen
shows its address in its Wi-Fi settings). Save. Then open the **Camera** pane and press
**Overview**.

**What moves:** the head moves to the overview height (Z 290 unless you changed **Overview photo
from**), then across to X 232, Y 178, and the camera takes one photo of the whole bed. The laser
stays off. LightBurn cannot move the head meanwhile.

**You should see:** a photo of the bed on the pane.

**If it differs:**

- "set the touchscreen's address in the settings first": the field is empty.
- "... did not answer" or "no new photo from the touchscreen after ... s": try again; it is
  sometimes slow. Check the address, and that the touchscreen is awake and on the network.
- "the enclosure door is open, and the head photo moves the head by itself: shut the door first".

### Step 7. Calibrate the camera with the A4 board

A photo is only a picture until OctoBurn knows how a pixel maps to a place on the bed. You teach
it once, with a printed board and four small markers the laser burns. The whole procedure, and what each number
means, is in [CALIBRATION.md](CALIBRATION.md). In short:

1. **Calibrate** pane, open **Close-up camera and red dot**, pick the **A4 board**.
2. Print it at 100 %, check its 100 mm line with a ruler, tape it flat in the middle of the bare
   bed, type its thickness.
3. Tick the box that says the bed holds nothing but the board. Press **Photograph the board**:
   56 photos, the card estimates about 25 minutes, and the head comes down to Z40 (with a small
   module gap the lowest photos are taken higher, and the message under the buttons says from where).
4. Press **Solve the lens**.
5. Take the board off, tape plain paper or pale card down, and burn the markers from LightBurn:
   download the LightBurn project from the card, drag its four markers anywhere on the sheet
   without rotating them, and try its layer's settings on scrap first (they are untested starting
   values). [Step 4 of the calibration guide](CALIBRATION.md#step-4-burn-the-markers) has the
   details, and the older way with crosses. Tick the box again, press **Photograph the markers or
   crosses (about 7 min)**, then **Line the camera up with the laser**.
6. Read the result table. If the verdict is good, press **Use this calibration**.

With an air-assist nozzle (a small **Module gap**) the A4 board's lowest photos can come too close
and the photos are refused with "the 10W's hood would come within ... mm of the bed". Use the
large board or the two Letter sheets (step 12) instead: their photos stop at Z80.

### Step 8. Put the Stand-off inside the calibrated range

A close-up is taken with the head at a set Z: the **Stand-off** (a setting, 50 by default; the
Camera pane has a field to override it once). It is the head's Z for a close-up of the bare bed;
over an object the head goes up by the object's height. A calibration covers only the head
heights its photos were taken from, and a close-up outside them is refused. On one machine the
A4 board was not found below Z60, so its calibration started at 60 and every close-up at 50 was
refused.

**You should see** on the Camera pane, beside the Stand-off field: "The camera calibration covers
a Stand-off of ... to ... mm."

**If it differs:** an orange line says "The Stand-off setting is 50 mm, but the camera calibration
in use covers a Stand-off of ... to ... mm: close-ups are refused until the setting is changed.",
with a button **Set Stand-off to ... mm**. Press it. Nothing changes the setting without that
button.

![The Close-up camera card: the Stand-off is outside the calibrated range, and the button that sets it](img/ui_camera_closeup_standoff.png)

### Step 9. A first close-up, and the camera in LightBurn

1. Put something flat on the bed. On the **Camera** pane press **Overview**.
2. Drag a box round the work on the photo. Yellow is your box; dashed red is where the laser
   module will go.
3. Type the **Height of the tallest thing under the dashed area**, 0 for flat work.
4. Press **Plan** to see the photos it would take, without moving. Then press **Take close-up at
   height 0.0 mm (flat)** (the label follows the height you typed).

   *What moves:* the head takes a fresh overview from high up (a setting, on by default), then
   comes down to the Stand-off over the work and takes one photo for each green tile. The laser
   is disarmed if it was armed.
5. In LightBurn, add a camera with the address in the pane's **In LightBurn** card (**Copy**
   copies it), and press **Update Overlay**. That address is the one your browser used to reach
   OctoPrint. If LightBurn's computer reaches OctoPrint another way, use that address.

How good it is: see [CALIBRATION.md](CALIBRATION.md#why-calibrate). Your own figures are in the
calibration's result table.

### Step 10. Calibrate the red dot

The 10W has a small red light aimed at an angle. From where its dot lands in a photo, OctoBurn
works out the height of a surface. It needs one short calibration, after the camera calibration
is in use.

**You need:** flat paper on the bed, with nothing tall within about 135 mm to its right (the light
comes in from the right).

1. **Camera** pane: press **Overview**, and drag a box on the flat paper.
2. **Calibrate** pane, **Close-up camera and red dot**: tick the box at step 2 of the card (the
   bed holds nothing but the paper), then at step 4 press **Calibrate the red dot there (about 3
   min)**.

   *What moves:* the head goes over the box and photographs the dot from five head heights, Z180
   down to Z100.
3. **Check it.** Put a flat piece of known thickness on the bed, draw a box on it on the Camera
   pane, and press **Height from the red dot** (about a minute, laser off). The pane says "Last:
   ... mm ..., good to about 0.4 mm" (0.6 mm where no probed bed map covers the spot).

**If it differs:** "the red dot moved ... mm across the heights ...: something taller is catching
the light on its way in from the +X side": move the paper, or what stands to its right. "the two
red-dot readings disagree ...: something shiny, dark or uneven under the dot?": the dot does not
show well on polished or very dark surfaces. Put masking tape or paper on the spot.

With the red dot calibrated, the focus choices **At the last Frame from LightBurn** and **From the
red dot, at the box drawn on the Camera tab** work, and the Surface pane can make a height map with
the red dot. The user guide covers those.

**You now have the Medium level.**

---

## Fine: a wider calibration, backlash, and printed markers

Do these when you need them. Each stands alone.

### Step 11. Measure X backlash

**X backlash** (Settings, OctoBurn, LightBurn bridge; 0 to 2 mm) is how far short the head stops
when it arrives moving +X (to the right). Flat jobs add it back. The default 0 is no correction.
It differs from machine to machine: 0.52 mm on one A350, below 0.1 mm on another. A wrong value
makes things worse: lines that should meet are split by the error.

OctoBurn has no test pattern for this. The idea is to burn short lines at the same X, some reached
moving +X and some moving -X, each burned with the head at rest, and measure the step between the
two groups (with a loupe or from a close-up). LightBurn may reorder moves, so check the order it
burns in. This has **not been tried on a machine in this form**. Enter the step as **X backlash**,
save, set the mode again (**Off**, then **Flat mode**), and burn the test again: the step should be
gone. If it grew, the value is too big. Unsure: leave 0.

### Step 12. Calibrate with the large board or the two Letter sheets

A calibration from the A4 board is best near the middle of a photo and at low heights. A board
that fills the bed, photographed from Z80 up to the top of the travel, also holds for photos taken
from high up, and measures your printer's scale error and the bed's slope on the way.

Choose in [CALIBRATION.md](CALIBRATION.md#choosing-a-board):

- **Large board** if you can print Tabloid or A3.
- **Two Letter sheets side by side**, on card, if you cannot.

Either takes 63 photos in about 10 minutes, and the head comes down to Z80. Then burn and
photograph the crosses again. Afterwards close-ups need a **Stand-off** of 80 or more: the page
offers the button (step 8).

### Step 13. Line a cut or a burn up with a print: sheet markers

If you print something and then want to cut or engrave it in the right place, print small
registration markers on the sheet with it. OctoBurn finds them and tells you where each one is in
LightBurn millimetres.

**You need:** a camera calibration in use. A flat printed sheet on the bed with ArUco 4x4 markers
(small black squares with a coded pattern, the kind called DICT_4X4_250), all of one known size.

**You press:** **Camera** pane, card **Sheet markers**. Enter the **Marker size** (the side of the
black square, 16 mm by default) and the **Paper thickness** (0.1 mm for ordinary paper). Press
**Find sheet markers**. A question says what will move and how tall things on the bed may be.
Answer OK only if that is true.

**What moves:** the head takes one photo from high up to find the markers, then crosses the bed
at Z150 ("Advanced: photo height Z") and takes one photo over each marker. The laser stays off.
About a minute and a half for four markers, longer for more.

**You should see:** a line that starts "Good: 4 markers found, ...", and a table with each
marker's centre and its side as measured.

![The Sheet markers card after a search of a sheet with 12 markers](img/ui_camera_markers.png)

- **Side as measured (mm)** should be the size you entered. A marker more than 2 % off is refused:
  the print is not at true size, or the size you entered is wrong.
- **Off its place in the layout (mm)** is shown when the program that asked sent the design's
  marker positions. More than 0.3 mm is refused.
- **Download marker positions (JSON)** is the file a print-and-cut program reads: every marker's
  four corners. OctoBurn does not move your design itself.

Measured on one A350, a Letter sheet with four 16 mm markers: 0.06 mm from the layout on average,
and two searches of the same sheet within 0.024 mm of each other at every corner.

**If it differs:** "no marker was found in the overview photo: is the sheet on the bed, face up,
and are its markers DICT_4X4_250?" Check the sheet, the room light, and the marker kind. A marker
near the right-hand edge of the bed cannot be centred under the camera, which sits about 60 mm
left of the beam: it is reported with a note, not refused.

### Step 14. Check the whole chain

After a new calibration, check it against things it never saw:

1. Burn the four markers (or crosses) again on fresh paper and take a close-up of them. In
   LightBurn the ones in the photo should lie on the ones in the file.
2. If you use markers, search a marker sheet twice without touching it. The two results should
   agree within a few hundredths of a millimetre.
3. Run the focus check of step 3d again if anything about the module changed.

---

## What works without what

| You have | You can use |
|---|---|
| A laser and LightBurn | Flat mode at a typed thickness, dry run, arming, the door and seating checks, the alarm bar |
| Also the 10W, the touchscreen on your network, numpy and OpenCV | Overview, close-ups, the camera in LightBurn, the photo after each burn, obstacles marked on the photo, the red dot, red-dot height maps, sheet markers |
| Also the probe | Probe here, the point-by-point job, probed height maps, the focus offset measured by touch, measuring an object in the rotary |
| The 3D print head | The [Printing pane](PRINTING.md): bed mesh and filament |
