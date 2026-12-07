# Camera calibration

How to calibrate the camera in the 10W laser module, from printing a board to pressing **Use this
calibration**, and how to read what the page tells you on the way.

Everything here happens on the **Calibrate** pane of the OctoBurn tab, in the card **Close-up
camera and red dot**. Words you do not know are in the [glossary](GLOSSARY.md).

> **Safety.** Photographing the board moves the head by itself for 10 to 25 minutes, down to
> 40 mm or 80 mm above the bed. The laser stays off, and OctoBurn disarms it when the photos
> start. Shut the door and keep the bed clear of everything but the board. One step asks you to
> burn four small crosses from LightBurn: you arm the laser for that yourself, as for any burn.

![The five steps of the Close-up camera and red dot card](img/ui_calibrate_camera_steps.png)

The card numbers its own steps 1 to 5. This page splits them further, so the numbers differ:

| On the card | On this page |
|---|---|
| 1. Board | [Step 1](#step-1-print-the-board-at-true-size-and-tape-it-down) |
| 2. Photograph the board, Solve the lens | [Steps 2](#step-2-photograph-the-board) and [3](#step-3-solve-the-lens) |
| 3. The crosses | [Steps 4](#step-4-burn-the-four-crosses) and [5](#step-5-photograph-the-crosses-and-line-the-camera-up-with-the-laser) |
| 4. The red dot | After step 6: see [Use this calibration](#step-6-use-this-calibration) |
| 5. Use this calibration | [Step 6](#step-6-use-this-calibration) |

## Why calibrate

The camera sits inside the laser module, about 60 mm to the left of the beam, behind a wide lens
with rectangular pixels. A raw photo is bent and stretched. A calibration is the set of numbers
that turns a pixel in a photo into a place on the bed in millimetres. Close-ups, sheet markers
and the red dot all need it.

It has two halves:

1. **The lens.** From photos of a printed board taken from many known head positions.
2. **Where the camera is against the laser beam.** From photos of four crosses the beam burned at
   known places.

**What it buys, honestly.** These figures were measured on two Snapmaker A350s: the A4 board rows
on one, the large board rows on the other. Yours are in the result table after your own
calibration.

| What was measured | Result |
|---|---|
| A4 board. The same spot seen from 45 to 80 mm above the bed | within 0.04 mm |
| A4 board. Anywhere in one photo | within 0.16 mm |
| A4 board. Four burned crosses in a close-up made of 18 photos | within 0.25 mm of where they were burned |
| Large board. Photos kept back from the solve, head 80 mm above the bed | 0.07 mm |
| The same at 150 mm | 0.13 mm |
| The same at 330 mm, the top of the travel | 0.20 mm |
| Large board. Four burned crosses, each photographed in the middle of the picture | 0.02 to 0.06 mm off on average |
| Large board. A sheet of 12 printed markers placed from one photo from high up | 0.13 to 0.23 mm (0.34 to 0.43 mm with the calibration it replaced) |

In short: about 0.1 mm near the middle of a photo taken from low down, and about 0.2 mm from a
photo taken from high up. The page calls a calibration good when the photos kept back and the
crosses are both within 0.3 mm.

A calibration cannot be better than the things it is tied to: the bed plate must not shift on the
machine, and the X backlash setting must be right for your machine when the crosses are burned.

## Before you start

- The [Minimum level of first-time setup](FIRST_SETUP.md) works: you can burn from LightBurn, the
  bed height and the 10W's focus offset are set, and LightBurn's 0, 0 is where you want it.
- numpy and OpenCV are installed ([INSTALL.md](INSTALL.md#for-the-camera-features-numpy-and-opencv)).
- The touchscreen's address is set and **Overview** on the Camera pane gives a photo.
- The 10W is fitted and the rotary is unplugged and off the bed.
- The printer has been homed from OctoPrint since it connected, and no work origin is active.
- The room light is even. In a dark room, or with the head's shadow across the board, the board is
  found in fewer photos.

## Choosing a board

The card offers three boards. Each is a PDF the plugin serves itself: the links are in step 1 of
the card.

| Board | Paper | Head heights photographed | Photos and time | Choose it when |
|---|---|---|---|---|
| **A4 board**, 195 x 270 mm | one A4 or Letter page | 40 to 290 mm | 56, about 25 minutes | You want close-ups from low down, or have an ordinary printer. The simplest start |
| **Large board**, 260 x 340 mm | one Tabloid (11 x 17 in) or A3 page | 80 to 330 mm | 63, about 10 minutes | You can print that big, and want photos from high up to be right too |
| **Two Letter sheets side by side**, 260 x 200 mm and 260 x 120 mm | two Letter pages of card | 80 to 330 mm | 63, about 10 minutes | You cannot print big. Card lies flatter than thin paper |

Things to know before you choose:

- **The calibration covers the heights it was photographed from, and no others.** A close-up
  outside them is refused. After the large board or the two sheets, close-ups need a **Stand-off**
  of 80 mm or more (see [The Stand-off setting](#the-stand-off-setting)). Close-ups from 80 mm show
  less detail than from 50 mm.
- **The large board and the two sheets need the full Z travel of an A350.** They are photographed
  from up to 330 mm. On a machine whose travel ends lower, the page refuses with "the large board
  is photographed from up to Z330, but the machine's Z limit is Z...: use the A4 board".
- **Thin paper ripples** where the ink went on, by a few tenths of a millimetre. The large board on
  thin Tabloid paper does this. The solve can allow for it (it then takes a few seconds longer),
  but a flat board is better. Heavier paper or card helps.
- The camera could not find the large squares below 80 mm, and on one machine the A4 board was
  not found below 60 mm. A calibration then starts at the lowest height where the board was found.

## Step 1. Print the board at true size, and tape it down

1. In the card, pick the board in the **Board** list and open its PDF from the link beside it.
   For the two sheets there are two PDFs, sheet A and sheet B.
2. Print at **100 %** ("actual size"). Switch off "fit to page" and "shrink to printable area".
3. **Measure the 100 mm line** printed on every page with a ruler. If it is not 100 mm, your
   printer scaled the page: find the setting and print again.

   A print that is a little off, such as 0.4 % long one way, is fine. OctoBurn measures the print
   itself from the head's own moves and allows for it. The result table tells you what it found.
4. For the two sheets: print both on Letter card, landscape, and cut sheet B along its dashed line
   so that the pair fits the bed.
5. **Tape the board flat in the middle of the bare bed.** Tape all four edges. Nothing else on the
   bed. Lay the two sheets next to each other, long edges together, not overlapping. How exactly
   they lie to each other does not matter: each sheet is measured on its own.
6. **Its thickness.** Measure the paper or card with calipers and type it in **Its thickness**.
   Ordinary paper is 0.1 mm, thin card about 0.25 mm. It matters because a thicker board looks to
   the camera exactly like a camera that sits lower.

## Step 2. Photograph the board

**You press:** tick **The bed holds nothing but the board (or the crosses' paper)**. Then
**Photograph the board**.

**What moves:** the head starts at the top and works down. At each height it visits a grid of
positions over the board and takes one photo at each. For the large board and the two sheets that
is nine positions at each of seven heights, from 330 mm down to 80 mm. For the A4 board it is 56
photos from 290 mm down to 40 mm. The head comes back up at the end. The laser is disarmed and
LightBurn cannot move the head meanwhile.

**You should see:** the blue bar "Taking the calibration photos" with a progress bar and a
**Stop** button. When it has finished, a line under the buttons: "Photos to solve: the two Letter
sheets, given as 0.25 mm thick, 63 photos taken ...".

**If it differs:**

- It will not start with the door open, or if the printer does not say where the door is. Opening
  the door during the photos stops them.
- "tick the box to confirm the bed is clear first": the tick box clears itself after every run.
- "a calibration photo needs the head at X... Y..., outside the machine's limits: put the board
  nearer the middle".
- "the 10W's hood would come within ... mm of the bed": the bed height, the focus offset or the
  **Module gap** setting is wrong for your module.

## Step 3. Solve the lens

**You press:** **Solve the lens**. Nothing moves. It takes a few seconds.

Under the button, **How the photos are solved** has three tick boxes. They start the way your
board is normally solved, and you rarely change them:

| Box | What it does | Starts ticked for |
|---|---|---|
| The print looks uneven or stretched: work out where every printed corner really is from the photos | Does not trust the printer to have put every square in the right place | Large board, two sheets |
| The board does not lie flat: also work out how high each corner stands | Allows for ripples in thin paper. Only with the box above | Large board |
| Measure the print's real size and the bed's slope from the head's own moves | Uses the machine as the ruler, not the print. Off takes the print as exactly true size and the bed as level | All boards |

**You should see:** a box headed **New calibration, not in use yet**, with a verdict and a table.

![A new calibration after the lens is solved: the line that says what is in use, the Stand-off note, and the result table](img/ui_calibrate_camera_result.png)

## Reading the result table

Each row has a name, what was found, and a verdict word: **Good**, **Check**, **Redo** or **To
do**. In some builds a row that only states a fact has no word.

| Row | What it tells you | What to do |
|---|---|---|
| **Camera fit** | Some photos were kept back from the solve. This is how far off the solved camera is on those, on average, with the figure for the lowest and the highest photos. Good is 0.3 mm or less | **Redo**: the board was not flat, was badly lit, or moved. Tape it again and photograph again |
| **Your print** | The size of your print as the machine measured it, beside the size it should be | Nothing. It is allowed for. A difference of more than a few tenths of a percent means your printer scales |
| **Bed slope** | How much the bed under the board slopes, in mm per 100 mm, along X and along Y | **Check** (more than 0.6 mm per 100 mm): "is the board lying flat?" A real bed slopes a few tenths |
| **Board flatness** | Only when corner heights were worked out. How far the corners are from flat on average, and from the lowest to the highest | **Check** (more than 0.2 mm on average): it is allowed for, but a flatter board gives a better calibration. Use heavier paper or card, or tape it again |
| **Board thickness** | How thick the board looks to the camera, going by the calibration already in use, beside what you entered. Only shown when a calibration is in use | **Check** (more than 0.5 mm apart): measure the board again. **Redo** (more than 1 mm apart): the calibration is not accepted as it is. Correct the thickness and press **Solve the lens** again |
| **Camera to laser** | **To do** until the crosses are done. Then: how far the burned crosses are from where the camera expects them. Good is 0.3 mm or less | **Redo**: burn fresh crosses and photograph them before anything moves |

**What "Check" means.** The calibration can be used, but one thing about the board was unusual
and you should look at it before you rely on the result. It is not a failure. **Redo** is: do not
use this one.

The line above the table is the verdict for the whole calibration:

| Verdict | Meaning |
|---|---|
| "The lens is solved. Next: the crosses (step 3)." | Carry on with the crosses |
| "Good enough for close-ups and marker photos with the head from Z... to Z.... Press Use this calibration to start using it." | Both halves are within 0.3 mm |
| "The camera fit is ... mm and good is 0.3 mm or less: check the board lies flat and is well lit, then photograph it again." | Redo the board photos |
| "The crosses are ... mm from where the camera expects them and good is 0.3 mm or less: burn fresh crosses and photograph them before anything moves." | Redo the crosses |
| "Not usable as it is: the board's thickness does not match what you entered. Correct it and press Solve the lens again." | Fix the thickness |
| "Lined up with the laser, but the camera fit could not be checked: photograph the board again for a calibration you can rely on." | No photo could be kept back as a test |

Under the table, a list repeats any notes from the solve in full, and **Details (the numbers
behind this)** has every figure for a bug report. **Discard this attempt** throws the new
calibration away. The one in use and the photos stay, and **Solve the lens** makes a new one from
the same photos.

The negative thickness in the picture ("looks -0.4 mm to the camera; you entered 0.25 mm") is a
real example of a **Check**: the card's edges had curled up, and the note below it says so.

## Step 4. Burn the four crosses

The lens is now known. What is still missing is where the camera sits against the beam. You burn
four crosses at places OctoBurn knows, and it photographs them.

**You need:** fresh plain paper taped flat on the bare bed, covering the area from about X 50 to
210 and Y 90 to 260 in LightBurn's coordinates. The board is off the bed.

1. In the card press **download the crosses (SVG)** and import the file into LightBurn.
2. The file holds a **blue outline of the bed** (320 x 350 mm) and **four crosses**. Move the
   import so that the blue outline lies exactly on LightBurn's work area. Then the crosses are
   centred at (60, 100), (200, 100), (60, 250) and (200, 250). Click one cross and check its
   position before you burn.
3. **Switch the blue outline's layer off**: in LightBurn's Cuts / Layers list, turn off **Output**
   for that layer. Only the crosses must burn.
4. Use **Start From: Absolute Coords**. Set the crosses to burn as thin lines, just dark enough
   to see. Each cross is 16 mm across.
5. On the Burn pane set flat mode on the bed with a material thickness of 0.1 mm (the paper), arm,
   and start from LightBurn. Disarm afterwards.

OctoBurn never burns the crosses for you.

**Do not touch the paper after the burn.** The photos must show the crosses exactly where the beam
left them.

## Step 5. Photograph the crosses and line the camera up with the laser

**You press:** tick **The bed holds nothing but the board (or the crosses' paper)** again, then
**Photograph the crosses (about 7 min)**.

**What moves:** the head goes over each cross in turn and takes four photos of it: three from
50 mm above the bed, a little apart, and one from 60 mm. After the large board or the two sheets
the heights are 80 and 90 mm. The laser stays off.

Then press **Line the camera up with the laser**. Nothing moves.

**You should see:** "Camera lined up with the laser to within ... mm." and the **Camera to laser**
row filled in.

**If it differs:**

- "the camera can reach only ... of the burned crosses: need 2": the camera sits left of the beam,
  so it cannot be put over crosses far to the right. The crosses in the file are placed where it
  can reach on an A350.
- "need at least 3 cross photos to tie the camera to the beam" or "no cross marks in session ...":
  the crosses were not found in the photos. Burn them a little darker, on white paper, and
  photograph again.
- The crosses are more than 0.3 mm out: the paper moved, the board was photographed with one X
  backlash setting and the crosses burned with another, or the bed plate has shifted on the
  machine. Check the bed plate's clamps before you calibrate again.

## Step 6. Use this calibration

**You press:** **Use this calibration**.

A question says what the new calibration covers and where it puts the camera, and what it
replaces. It also warns you if the crosses were photographed before the board, because the camera
is then lined up with the laser as it was at that time. Answer OK.

**What changes:** from now on every close-up, red-dot reading and marker search is placed with
the new calibration. The one it replaces is kept. The last five are kept.

**You should see:** "The new calibration is in use." The card's title now reads "In use since ...
(head heights Z... to Z...)".

**Then, in this order:**

1. If an orange line says the Stand-off setting is outside what the calibration covers, press the
   button beside it. See the next section.
2. **Calibrate the red dot again** (step 4 of the card, described in
   [first-time setup](FIRST_SETUP.md#step-10-calibrate-the-red-dot)). The red dot is read through
   the camera calibration that is in use at that moment, so do it after **Use this calibration**,
   not before, whatever its number on the card.
3. Take a close-up of the crosses. In LightBurn they should lie on the crosses of the file.

### Going back

**Go back to the previous calibration** puts the newest kept calibration back in use. It asks
first, and it keeps the one it replaces, so pressing it twice ends where it started. The line
beside the button says which calibration is kept: "Kept: the calibration made on ..., replaced
...". With none kept it says "No earlier calibration is kept."

## The Stand-off setting

A close-up is taken with the head a set height above the top of the work: the **Stand-off**. It is
a setting (Head camera and close-ups), 50 mm unless you change it, and the Camera pane has a field
to override it for one close-up.

The Stand-off must be inside the heights the calibration covers. The Camera pane says what those
are: "The camera calibration covers ... to ... mm above the bare bed." When the setting is outside,
an orange line appears on the Camera pane and at the top of the calibration card:

> The Stand-off setting is 50 mm, but the camera calibration in use covers 60 to 150 mm above the
> bare bed: close-ups are refused until the setting is changed.

Press **Set Stand-off to ... mm** beside it. It sets the nearest height that works. Nothing
changes the setting without that button.

Higher is safer for tall work and covers more in one photo. Lower shows more detail.

## When to calibrate again

- After the camera or the laser module has been knocked, dropped or taken apart.
- After fitting or removing anything that changes how the module sits on the head.
- When close-ups and burns stop agreeing. First check that the bed plate has not shifted: on one
  machine every cross read 0.7 mm out because the bed plate had moved on the frame, and the camera
  was fine.
- When you want photos from heights the calibration in use does not cover.

You do not need to calibrate again after homing, after an OctoPrint restart or after an update of
OctoBurn. Homing repeats to a few hundredths of a millimetre.

If only the laser's position may have changed (you changed **X backlash** or re-seated the
module), the board photos are still good. Press **Solve the lens** first: it makes a new attempt
from the kept board photos. Then burn and photograph fresh crosses, and press **Line the camera up
with the laser**. This shorter route follows from how the card works. It has not yet been tried on
a machine.

## Messages, and what to do

Search this table for the words you see. Messages appear under the card's buttons, in the result
box, and in the Activity log.

### Before and during the photos

| Message | Cause | What to do |
|---|---|---|
| "numpy is not installed in OctoPrint's Python: the close-up camera needs it" (or "OpenCV is not installed ...") | The two libraries are missing | [INSTALL.md](INSTALL.md#for-the-camera-features-numpy-and-opencv) |
| "the head's position is not known since the printer connected: home it first (G28)" | Not homed since OctoPrint connected | Send `G28` from OctoPrint's Terminal |
| "a work offset is in force (...): home with G28 first" (later builds: "the printer has a work origin set ...") | A work origin is active, often left by the touchscreen | Home from OctoPrint, not from the touchscreen |
| "set the touchscreen's address in the settings first" | Touchscreen address is empty | Settings, Head camera and close-ups |
| "the ... has no camera: the close-up camera is the 10W laser's" | Another head is fitted | Fit the 10W |
| "the rotary is fitted: close-ups go down to about Z..., which is not safe above the rotary" | The rotary is plugged in | Unplug it and take it off the bed |
| "the bed height is not set: Probe here on the bare bed and press Use as bed" (later builds: "The bed height is not set. Type it in Settings ...") | No bed height | [First-time setup, step 3](FIRST_SETUP.md#step-3-tell-octoburn-where-the-laser-is-in-focus-on-the-bare-bed) |
| "the 10W focus offset is not set" | No focus offset for the 10W | The same step |
| "LightBurn is running a job or a jog: wait until it is idle" | LightBurn is moving the head | Wait |
| "the enclosure door is open, and the calibration photos moves the head by itself: shut the door first" | Door open | Shut it |
| "the enclosure door could not be read (M1010: ...), and the calibration photos moves the head by itself: not started" | The printer did not answer about the door | Press **Detect**, then try again |
| "the large board is photographed from up to Z330, but the machine's Z limit is Z...: use the A4 board" | Not enough Z travel | Use the A4 board |
| "the board's thickness ... mm is outside 0..10 mm" | A typing slip | Enter the thickness in millimetres |
| Activity log: "The enclosure door opened: stopping the calibration photos." | The door was opened during the photos | Shut it and photograph again |

### From Solve the lens

| Message | Cause | What to do |
|---|---|---|
| "only ... calibration photos found the board: need at least 6" | The board was not seen in most photos | Better, even light. Check that you picked the board you printed. Print darker |
| "only ... calibration photos found sheet B of the board: need at least 6" / "no photo found sheet B of the board" | One of the two sheets was not seen | Is sheet B on the bed, face up, beside sheet A? |
| "the head moved only ... mm sideways across the photos: it needs 20 mm both ways to measure the board" | Too few photos survived to measure the print | Photograph again |
| "focal length and board scale are tangled (...): the photos need sideways head moves" | The same, as a warning | Photograph again |
| "the board is taken as printed true and the bed as level: ..." | The third tick box is off, or the head's moves could not be used | Tick "Measure the print's real size ..." and solve again |
| "... is printed ... % long along its ... (taken into account)" | Your printer scales by more than 0.2 % | Nothing: it is allowed for |
| "the bed under the board slopes ... / ... mm per 100 mm in X / Y, more than 0.6: is the board lying flat?" | A steep slope | Check the board is flat on the bare bed, with nothing under it |
| "sheet B is not down on the same bed as sheet A: it stands up to ... mm above it ..." | Something under a sheet, or an edge up | Press it down or tape it again. It is allowed for |
| "the board does not lie flat: its corners stand up to ... mm apart in height ..." / "sheet A does not lie flat: ..." | Ripples or curl | Allowed for. Heavier paper, card, or taping again gives a better result |
| "the corners' heights were not fitted: the photos see them from directions too close together" | Too few photo positions | Photograph again with the whole board in view |
| "no photos found the board from the close (below Z120) heights: the camera is not checked there" (also "middle", "high") | The board was not seen at those heights | The calibration is not tested there. Better light, or accept that range as unchecked |
| "the board looks about ... mm thick to the camera (going by the calibration in use), but you entered ... mm" | The thickness you entered and the camera disagree by more than 0.5 mm | Measure the board. Correct **Its thickness** and solve again |
| "the camera looks ... mm further from the board than the calibration in use says it is, with the board entered as ... mm thick" | The same, the other way: often a board that is not down on the bed | Tape it flat, or correct the thickness |

### From Line the camera up with the laser, and Use this calibration

| Message | Cause | What to do |
|---|---|---|
| "solve a board session first (no candidate camera model)" | No new calibration to line up | **Solve the lens** first |
| "no cross marks in session ..." / "need at least 3 cross photos to tie the camera to the beam" | The crosses were not found | Darker crosses on white paper, then photograph again |
| "there is no new calibration to use: photograph the board and press Solve the lens first" | Nothing to accept | Do steps 2 and 3 |
| "the new calibration is not lined up with the laser yet, so burns and close-ups would be placed with a guess: burn the crosses, photograph them and press Line the camera up with the laser first" | The crosses are not done | Do steps 4 and 5 |
| "this calibration cannot be right and was not put in use: ... Photograph the board and solve again" | The solve gave numbers no camera could have (for example "the lens centre (...) px is outside the ... photo") | Photograph the board again in better light |
| "The board looks about ... mm thick ... Correct the thickness and press Solve the lens again. If the camera really was moved on the head, confirm that when asked" | More than 1 mm between the thickness you entered and what the camera sees | Correct the thickness. Only if the camera itself was moved inside the module, press **Use this calibration** and answer OK to the second question |
| "could not keep a copy of the calibration in use (...): nothing was changed" | The disk is full or read-only | Free space on the OctoPrint computer |
| "there is no earlier calibration to go back to" | Nothing is kept | Nothing to do |
| "the kept calibration ... cannot be used (...): nothing was changed" | The kept file is damaged | Calibrate again |

For anything else, open the Activity log at the foot of the tab. For close-ups that are refused
after a calibration, see [troubleshooting](TROUBLESHOOTING.md#a-close-up-is-refused).

The engineering background (what each number is, what limits the accuracy, what has and has not
been measured) is in [`photogrammetry/CALIBRATION_PLAN.md`](photogrammetry/CALIBRATION_PLAN.md)
and [`photogrammetry/PLAN.md`](photogrammetry/PLAN.md). They are written for developers.
