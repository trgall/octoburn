# Camera calibration

How to calibrate the camera in the 10W laser module, from printing a board to pressing **Use this
calibration**, and how to read what the page tells you on the way.

Everything here happens on the **Calibrate** pane of the OctoBurn tab, in the card **Close-up
camera and red dot**. Words you do not know are in the [glossary](GLOSSARY.md).

Four sections at the end are not about calibrating the camera: the
[focus ladder](#focus-ladder-finding-the-focus-with-a-burn), which checks the laser's focus height
with a burn, the [bed slope](#bed-slope-keeping-a-large-job-in-focus), which keeps a large flat job
in focus on a bed that is not level with the head's travel, the
[touchscreen](#the-touchscreen-what-it-keeps-for-itself), which compares what the Snapmaker
touchscreen keeps with what OctoBurn keeps, and a list of
[every file a calibration needs](#files-a-calibration-needs-and-where-octoburn-serves-them).

> **Safety.** Photographing the board moves the head by itself for about 10 to 25 minutes, down to
> head height Z40 (A4 board; higher with a small module gap) or Z80 (the other boards). The laser stays off, and OctoBurn disarms
> it when the photos start. Shut the door (the photos stop if it opens) and keep the bed clear of
> everything but the board. One step asks you to burn four small markers from LightBurn: you arm
> the laser for that yourself, as for any burn, with goggles on.

![The numbered steps of the Close-up camera and red dot card, with the two Letter sheets picked](img/ui_calibrate_camera_steps.png)

The card numbers its own steps 1 to 5. This page splits them further:

| On the card | On this page |
|---|---|
| 1. Board, and its thickness | [Step 1](#step-1-print-the-board-at-true-size-and-tape-it-down) |
| 2. The tick box, Photograph the board, Solve the lens | [Steps 2](#step-2-photograph-the-board) and [3](#step-3-solve-the-lens) |
| 3. The markers (or crosses) | [Steps 4](#step-4-burn-the-markers) and [5](#step-5-photograph-the-markers-and-line-the-camera-up-with-the-laser) |
| 4. The red dot | After step 6: see [Use this calibration](#step-6-use-this-calibration) |
| 5. Use this calibration, Go back to the previous calibration | [Step 6](#step-6-use-this-calibration) |

## Why calibrate

The camera sits inside the laser module, about 60 mm to the left of the beam, behind a wide lens
with pixels that are not square. A raw photo is bent and stretched. A calibration is the set of
numbers that turns a pixel in a photo into a place on the bed in millimetres. Close-ups, sheet
markers and the red dot all need it.

It has two halves:

1. **The lens.** From photos of a printed board taken from many known head positions.
2. **Where the camera is against the laser beam.** From photos of small square markers (or
   crosses) the beam burned at places OctoBurn knows from the burn itself.

**What it buys.** Each figure below was measured on one Snapmaker A350. Yours are in the result
table after your own calibration.

| What was measured | Result |
|---|---|
| A4 board (on the machine the plugin was first written on). The same spot read again with the head from Z45 to Z80 | within 0.04 mm |
| The same. Anywhere in one photo | within 0.16 mm |
| Large board (another A350, worked out from recorded photos). Photos kept back from the solve, head at Z80 / Z150 / Z330 | 0.07 / 0.13 / 0.20 mm |
| The same. Four burned crosses, each photographed in the middle of the picture | 0.02 to 0.06 mm off on average |
| The same. A sheet of 12 printed markers placed from one photo from high up | 0.13 to 0.23 mm (0.34 to 0.43 mm with the A4 calibration then in use) |

In short: about 0.1 mm near the middle of a photo taken from low down, and about 0.2 mm from a
photo taken from high up. Placing a burn on the bed to 0.1 mm is not realistic on this hardware;
about 0.5 mm, everything included, is a fair worst case. The card calls a calibration good when
the photos kept back and the burned markers (or crosses) are both within 0.3 mm.

A calibration cannot be better than what it is tied to: the bed plate must not shift on the
machine, and the X backlash setting must be the same when the markers are burned as later.

## Before you start

- The [Minimum level of first-time setup](FIRST_SETUP.md) works: you can burn from LightBurn, the
  bed height and the 10W's focus offset are set, and LightBurn's 0, 0 is where you want it.
- numpy and OpenCV are installed ([INSTALL.md](INSTALL.md#for-the-camera-features-numpy-and-opencv)).
- The touchscreen's address is set and **Overview** on the Camera pane gives a photo.
- The 10W is fitted, and the rotary is unplugged and off the bed.
- The printer has been homed from OctoPrint since it connected, and no work origin is active.
- The touchscreen's "Quick Swap Kit" setting matches what is fitted, and **Quick-swap kit fitted**
  in OctoBurn's settings says the same. The setting moves every machine Y and Z by 15 mm, so a
  calibration made before it is changed cannot be used afterwards
  ([why](TROUBLESHOOTING.md#the-quick-swap-kit-setting-moves-the-machines-coordinates)).
- **What is on the bed** (Burn pane) says what really is there. Best calibrate on the bare
  platform; with something fitted, every photo is raised by its height.
- The room light is even. In a dark room, or with the head's shadow across the board, the board is
  found in fewer photos.

## Choosing a board

Pick the board in the card's **Board** list. Each has a PDF the plugin serves; the links are next
to the list.

| Board | Paper | Head heights | Photos and time (the card's estimate) | Choose it when |
|---|---|---|---|---|
| **A4 board, 195 x 270 mm** | one A4 or Letter page | Z40 to Z290 | 56, about 25 minutes | You want close-ups from low down, or have an ordinary printer. The simplest start |
| **Large board, 260 x 340 mm** | one Tabloid (11 x 17 in) or A3 page | Z80 to the top of the travel (Z330, or 4 mm under the machine's Z limit when that is lower) | 63, about 10 minutes | You can print that big, and want photos from high up to be right too |
| **Two Letter sheets side by side** | two Letter pages of card (260 x 200 and 260 x 120 mm of squares) | Z80 to the top of the travel, as for the large board | 63, about 10 minutes | You cannot print big. Card lies flatter than thin paper |

Things to know before you choose:

- **The calibration covers the head heights it was photographed from, and no others.** A close-up
  outside them is refused. After the large board or the two sheets, close-ups need a
  **Stand-off** of 80 or more (see [The Stand-off setting](#the-stand-off-setting)), which shows
  less detail than 50.
- **The camera may not find the board in the lowest photos.** The large squares are not found
  below Z80. On one machine the A4 board was not found below Z60, so that calibration started
  at Z60.
- **The large board and the two sheets are photographed up to the top of the Z travel.** On a
  machine whose Z limit is Z334 the highest photos are taken from Z330. With a lower limit they
  are taken 4 mm under it (Z315 for a limit of Z319, which is an A350 with the touchscreen's
  "Quick Swap Kit" setting on), and a height closer than 10 mm to another is left out. Only when
  fewer than five heights fit is the board refused: "the large board needs photos from at least 5
  heights, and only ... fit between Z80 and the machine's Z limit (Z...): use the A4 board".
- **With an air-assist nozzle** (a small **Module gap**), the A4 board's lowest photos can come too
  close and are refused ("the 10W's hood would come within ... mm of the bed"). Use the large
  board or the two sheets.
- **Thin paper ripples** where the ink went on, by a few tenths of a millimetre. The solve allows
  for it (see step 3), but a flat board is better. Heavier paper or card helps.

## Step 1. Print the board at true size, and tape it down

1. Pick the board in the **Board** list and open its PDF from the link beside it: A4 or Letter
   paper for the A4 board, Tabloid or A3 for the large board, **sheet A** and **sheet B** for the
   two sheets.
2. Print at **100 %** ("actual size"). Switch off "fit to page".
3. **Measure the line on the page that must be 100 mm** with a ruler. If it is not, your printer
   scaled the page: find the setting and print again.

   A print a little off true size is fine: the head's own moves measure it, and the result table
   says what was found.
4. For the two sheets: print both on Letter card, landscape, and cut sheet B along its dashed line
   so that the pair fits the bed.
5. **Tape the board flat in the middle of the bare bed.** Nothing else on the bed. Lay the two
   sheets next to each other, long edges together, not overlapping, the pair in the middle. How
   exactly they lie to each other does not matter: each sheet is measured on its own.
6. **Its thickness.** Measure the paper or card and type it in **Its thickness** (0 to 10 mm;
   paper is 0.1). It matters because a thicker board looks to the camera exactly like a camera
   that sits lower.

## Step 2. Photograph the board

**You press:** tick **The bed holds nothing but the board (or the markers' or crosses' sheet): the head goes
down to Z...**. Then **Photograph the board (about 25 min)**, or for the other boards
**Photograph the board (63 photos, about 10 min)**.

**What moves:** the head starts high and works down. At each height it visits a grid of positions
over the board and takes one photo at each. For the large board and the two sheets that is nine
positions at each of seven heights, from the top of the travel (Z330, or 4 mm under the machine's
Z limit when that is lower) down to Z80; a lower limit can leave out a height, and its nine
photos. For the A4 board, nine positions at each of
five low heights (Z80 down to Z40) plus 11 photos from Z120 to Z290. With a small module gap
(an air-assist nozzle) the lowest heights would bring the module closer than **Hood clearance**
to the board, so they are taken from the lowest height that keeps it, and the message under the
buttons says so, for example "The board's photos from Z40 and Z45 are taken from Z46 instead:
with a module gap of 2 mm the module would come closer than 10 mm to the board." The head comes
back up at the end. The laser is disarmed, and LightBurn cannot move the head meanwhile.

**You should see:** a blue bar with a progress bar and a **Stop** button, and under the buttons
"... photos started; the head comes back up at the end." When it has finished: "Photos to solve:
the A4 board, given as 0.1 mm thick, 56 photos taken ...". The tick box clears itself after each
start.

**If it differs:** see [Before and during the photos](#before-and-during-the-photos).

## Step 3. Solve the lens

**You press:** **Solve the lens**. Nothing moves. It takes a few seconds.

Under the buttons, **How the photos are solved** has three tick boxes. They start the way your
board is normally solved, and you rarely change them:

| Box | What it does | Starts ticked for |
|---|---|---|
| The print looks uneven or stretched: work out where every printed corner really is from the photos | Does not trust the printer to have put every square in the right place | Large board, two sheets |
| The board does not lie flat: also work out how high each corner stands | Allows for ripples in thin paper. Only with the box above | Large board |
| Measure the print's real size and the bed's slope from the head's own moves | Uses the machine as the ruler, not the print. Off takes the print as exactly true size and the bed as level | All boards |

**You should see:** a box headed **New calibration, not in use yet**, with a verdict and a table.
Nothing uses it until **Use this calibration**.

![The top of the card after Solve the lens: the calibration in use, the Stand-off warning, and the new calibration's table](img/ui_calibrate_camera_result.png)

## Reading the result table

Each row has a name, what was found, and a word: **Good**, **Check**, **Redo** or **To do**.

| Row | What it tells you | When it is not Good |
|---|---|---|
| **Camera fit** | Some photos were kept back from the solve. How far off the solved camera is on those, on average, and the figure for the lowest and highest head height. Good is 0.3 mm or less | **Redo**: the board was not flat, badly lit, or moved. Tape it again and photograph again. **Check**: no photo could be kept back, so the fit is untested |
| **Your print** | The print's size as the machine measured it, beside its nominal size ("allowed for") | **Check** when the third box was off: the print was taken as true size, not measured |
| **Bed slope** | How much the bed under the board slopes, in mm per 100 mm, along X and along Y | **Check** above 0.6 mm per 100 mm: "steep, is the board lying flat?" |
| **Board flatness** | Only when corner heights were worked out. How far the corners are from flat on average, and lowest to highest | **Check** above 0.2 mm on average. It is allowed for, but tape the board again or use card |
| **Board thickness** | Only when a calibration is already in use. How thick the board looks to the camera, going by that calibration, beside what you entered | **Check** more than 0.5 mm apart: measure again. **Redo** more than 1 mm apart: correct **Its thickness** and press **Solve the lens** again |
| **Camera to laser** | **To do** until the markers (or crosses) are done. Then how far the burned markers' corners (or the crosses) are from where the camera expects them, and the worst case with each marker or cross left out in turn. Good is 0.3 mm or less | **Redo**: burn fresh ones and photograph them before anything moves |
| **Lens** | Only when the calibration in use was lined up again with no new board photos: says that its lens is kept as it is | |
| **Camera's place** | How far the camera's place from the beam moved from where the calibration in use has it, along X and Y. When the camera's direction was fitted too, the place is where the lens itself sits, 54 mm and more above the work, so it can move by 0.2 mm while a close-up reads the same as before: the row then also says how far what is straight under the camera from the lowest photos moved | |
| **Camera's direction** | With burned markers: by how much the way the camera looks differs from what the calibration had, in mrad along X and along Y (1 mrad is 0.1 mm for each 100 mm of head height), with how far out a marker straight under the camera read before, and reads now, over the heights photographed | **Check** "not checked, kept as the calibration has it": the photos were all from nearly one height (crosses, or markers whose high photos were not read), so positions read from high photos rest on the calibration's own direction. **Check** with a change above 10 mrad, or more than 0.3 mm still left at some height: the module was knocked or refitted, or the photos are not of this setup; photograph the board again |
| **Material height** | How far above the bed each marker (or cross) lies, worked out from how it moves between its photos. It is allowed for | **Check** below -0.5 mm or above 5 mm: the material is not lying on the bed, or the bed height is not what the calibration expects |
| **Centred photos only** | A marker whose height could not be worked out (its off-centre photos were not read) was lined up from its centred photos alone | |
| **Marker size** | Only with markers. Their side as burned, beside what the camera reads. A burned edge reads a little wide, so 0.1 to 0.2 mm more is usual | **Check** more than 0.5 mm apart: the camera's scale is in doubt. Is the material's thickness set right? |

**Check** means the calibration can be used, but something about the board was unusual: look at it
before you rely on the result. **Redo** means do not use this one.

The line beside **New calibration, not in use yet** is the verdict for the whole:

| Verdict | Meaning |
|---|---|
| "The lens is solved. Next: the markers or crosses (step 3)." | Carry on with the markers |
| "Good enough for close-ups and marker photos with the head from Z... to Z.... Press Use this calibration to start using it." | Both halves are within 0.3 mm |
| "The camera fit is ... mm and good is 0.3 mm or less: check the board lies flat and is well lit, then photograph it again." | Redo the board photos |
| "The markers' corners are ... mm from where the camera expects them and good is 0.3 mm or less: burn fresh ones and photograph them before anything moves." (or "The crosses are ...") | Redo the markers or crosses |
| "Not usable as it is: the board's thickness does not match what you entered. Correct it and press Solve the lens again." | Fix the thickness |
| "Lined up with the laser, but the camera fit could not be checked: photograph the board again for a calibration you can rely on." | No photo could be kept back as a test |

Under the table, notes from the solve are listed in full, and **Details (the numbers behind this)**
has every figure, for a bug report. **Discard this attempt** throws the new calibration away; the
one in use and the photos stay, and **Solve the lens** makes a new one from the same photos.

## Step 4. Burn the markers

The lens is now known. What is still missing is where the camera sits against the beam. You burn
four small square markers from LightBurn, anywhere on a sheet of paper or card, and OctoBurn
photographs them. It knows where they are, and how large, because the burn goes through its
LightBurn bridge: every line LightBurn burns in flat mode is noted, and the markers are found
among the lines of the last burn. Each marker is a pattern of black and white cells (an ArUco
marker, as LightBurn's own camera alignment uses) with a number the camera can read, so a photo
cannot be matched to the wrong one, and each gives four corners to measure from. Crosses, the
older way, still work: see [Crosses instead of markers](#crosses-instead-of-markers).

**You need:** fresh plain paper or card taped flat on the bare bed. The board is off the bed. Any
piece big enough to spread the markers will do (about 100 x 100 mm and up). **Pale material is
best**: the camera sees a brown burn on white far more clearly than a dark burn on brown card.
Brown card works when the burn is clearly darker than the card.

1. Press **Find the paper (overview photo)**. If the overview photo is older than 15 minutes the
   head goes to the photo spot and takes a new one first; otherwise nothing moves. The card then
   says where the sheet is, for example "Paper found: it covers LightBurn X 13 to 229, Y 32 to
   311. Keep the centres of the markers (or crosses) inside X 23 to 219, Y 42 to 301". The check
   looks for a light sheet on a darker bed. A piece smaller than about 60 x 60 mm, brown card on
   a bed no darker than it, glare, or other light things on the bed are not found: the card says
   so and guesses nothing. Place the markers by eye then. Nothing later depends on this check.
2. In the card press **download the markers (LightBurn project)** and open the file in LightBurn
   (`octoburn-markers.lbrn2`). It holds four markers, each 16 mm across and 60 mm from the next,
   on one layer that is already set to **Fill**. Each marker is a group: drag the group, not
   its parts.
3. Drag the markers onto the sheet. You may move them apart, and resize them (8 to 30 mm across).
   Do not rotate them, other than by quarter turns, and do not mirror them.
4. Look at the layer's settings before you burn. The file sets **20 % power, 3000 mm/min, lines
   0.1 mm apart, bidirectional**. These are starting values only: **they have not been tested on
   any material**. A fill puts more heat into the work than a line at the same power and speed.
   What is wanted is a light engraving that browns the surface without cutting it. Try the
   settings on a scrap of the same material first, and change them until the marker is clearly
   darker than the material and the material is not cut through.
5. Use **Start From: Absolute Coords**. On the Burn pane set flat mode on the bed with the
   material's thickness, as for any burn (card is often 0.5 mm; measure it), arm, and start from
   LightBurn. Disarm afterwards.

To put the markers into a project of your own instead, press **download the markers (SVG)** and
import that file. Its markers are the same, at true size, but you must set their layer to
**Fill** yourself.

What counts as a marker: a filled square 8 to 30 mm across, lying square to X and Y, that reads
as a marker of the file's kind (ArUco 4x4; the file uses the numbers 240 to 243), with nothing
else burned within a quarter of its side (4 mm for a 16 mm marker). Burn at least three, each
once, and four are better; spread them like the corners of a box (at least 40 mm between the
centres of the two farthest apart, and not all on one line), with their centres 10 mm or more
inside the sheet's edges. The fill's lines may run along X, along Y, both ways (cross-hatch) or
at an angle, up to 0.3 mm apart, with or without an outline pass; lines 0.1 mm apart or closer
give the camera the most even marker. Other marks elsewhere on the sheet do not matter. The
camera looks from the left of the beam, so a marker within about 60 mm of the work area's right
edge may be out of its reach; it is then left out, and the card says so.

About ten seconds after the burn the card says what it found, for example "Last burn (...): 4
markers found in the last burn: ids 240, 241, 242 and 243, at LightBurn (68, 108), (138, 108),
(68, 178) and (138, 178), 16.0 mm across." If the last burn cannot be used it says why, for
example "the filled square at (138, 178) is turned by about 10 degrees: a marker must lie square
to X and Y" or "was burned as an outline, not filled: put the markers' layer in Fill mode". If a
marker lies off the sheet seen in the overview photo, or the burn was stopped, it says that too.

OctoBurn never burns the markers for you, and never arms the laser. **Do not touch the sheet
after the burn**: the photos must show the markers exactly where the beam left them. Burn nothing
else through LightBurn before the photos: only the last burn is kept (it survives a restart of
OctoPrint). A burn of more than 20,000 lines is not kept at all; four markers are about 1,200.

**What limits this.** The burned edge of a marker lies about half a beam's width outside the
drawn edge, on all four sides alike: the marker's centre is not moved, and its side reads 0.1 to
0.2 mm large in the photo (the **Marker size** row of the result shows it). Scanning in one
direction only, with a laser that switches on or off late, would shift every edge the same way
along the scan lines and so shift the result along that axis: keep the fill **bidirectional**, as
the file sets it. Neither effect is measured or corrected by OctoBurn.

### Crosses instead of markers

Three or more burned crosses do the same job with one point each. Use them if the markers will
not burn cleanly on your material. Tape the sheet down and find it as in 1 above, then:

2. In the card press **download the crosses (SVG)** and import the file into LightBurn. It holds a
   **blue outline of the bed** (320 x 350 mm) and **four crosses**, each 16 mm across. With the
   outline exactly on LightBurn's work area the crosses are centred at (60, 100), (200, 100),
   (60, 250) and (200, 250). Drag them to wherever the paper is, or draw your own.
3. **Switch the blue outline's layer off**: in LightBurn's Cuts / Layers list, turn off **Output**
   for that layer. Only the crosses must burn.
4. Use **Start From: Absolute Coords**. Burn the crosses as thin lines (Line mode, not Fill), just
   dark enough to see.
5. On the Burn pane set flat mode on the bed with the paper's thickness, arm, and start from
   LightBurn. Disarm afterwards.

What counts as a cross: two lines 8 to 30 mm long, one along X and one along Y (not turned),
crossing in their middles, with nothing else burned within 12 mm. Burn at least three, and four
are better; spread them like the corners of a box (at least 40 mm between the two farthest apart,
and not all on one line), 10 mm or more inside the paper's edges. Other marks elsewhere on the
paper do not matter. The camera looks from the left of the beam, so a cross within about 60 mm of
the work area's right edge may be out of its reach; it is then left out, and the card says so.

When the last burn holds a usable set of markers, the photos are taken of the markers. Otherwise
they are taken of its crosses, and when it has neither, at the four fixed places of the crosses'
file, as they always were. The card's line about the last burn says which.

## Step 5. Photograph the markers and line the camera up with the laser

**You press:** tick the box of step 2 again, then **Photograph the markers or crosses (about 7
min)**.

**What moves:** the head goes over each marker (or cross) of the last burn in turn and takes four
photos of it: three at Z50, a little apart, and one at Z60. After the large board or the two
sheets they are taken at Z80 and Z90. The laser stays off.

Burned markers get four more photos each, from straight above: from the top of the heights the
calibration covers (Z275 with the A4 board; never higher than 2 mm under the machine's Z limit),
then Z200, Z150 and Z100. They are what tells which way the camera looks (below). The head goes
up over a marker once, arrives from the left and the front as for every photo and from 2 mm
higher, and then only comes straight down, photo by photo, to Z50; the two off-centre photos
follow. So no two photos of a marker differ by the slack of an axis taken up the other way.
Four markers are 32 photos and take 5 to 6 minutes (16 photos and about 2 minutes without the
series; the series adds about a minute a marker, most of it the head coming down 225 mm at the
slow speed used for every move towards the work; not yet timed on a machine). Crosses keep their four photos: a cross's line is under a pixel wide from
high up.

In each photo the marker's number is read and must be the one the burn has at that place; a
photo where it is not, or where no marker can be read, is left out and named in the activity
log. A pale burn gets a second, more careful look by itself: a soft-edged square that OpenCV
finds but cannot read is read again from the middles of its cells, and taken only when every
cell matches a marker exactly.

Then press **Line the camera up with the laser**. Nothing moves. The line under the button says
which calibration it fits: the new one from **Solve the lens** when there is one, otherwise the
calibration in use (see [Lining up again without the board](#lining-up-again-without-the-board)).

**You should see:** "Camera lined up with the laser to within ... mm on the corners of 4 burned
markers." with the verdict, and the **Camera to laser**, **Camera's direction**, **Material
height** and **Marker size** rows filled in.

**Which way the camera looks.** A camera that leans 3 mrad more than its calibration says reads
what is straight under it 0.16 mm to one side from Z50 and 0.84 mm from Z275. Lining up at Z50
and Z60 alone takes that up at those heights and leaves it everywhere else: close-ups are right,
and whatever is read from high photos (finding the paper, the marker search's first look, the
touchscreen's camera view) is out by most of a millimetre. It happened here: the gantry beam was
levelled on 2026-12-12 and 13, which tilted the head by about 3 mrad, and on 2026-12-22 markers
read right from Z50 and 0.2, 0.4, 0.6 and 0.9 mm out from Z100, Z150, Z200 and Z275.

So with the markers' photos from several heights the camera's direction is fitted together with
its place and the markers' heights: two numbers, how far it leans along X and along Y. On those
photos the result was -3.5 mrad along X and -1.5 along Y (give or take 0.4), after which a marker
straight under the camera read within 0.07 mm from every height up to Z200 and 0.17 mm from Z275.
The row **Camera's direction** and the activity log say what was fitted:

    Camera's direction: changed by -3.5 mrad along X and -1.5 along Y (give or take 0.4); before, a
    marker straight under the camera read up to 0.91 mm out (from Z275), by +0.33 and +0.21 mm more
    for each 100 mm of height; now by -0.01 and +0.07.

The lens itself (its focal length, centre and distortion) is not fitted here, and neither is the
camera's turn about the vertical: the board gives those. The direction is fitted only when the
centred photos span 100 mm of height or more and give it to 1 mrad or better; otherwise it is
kept, and the row says "not checked, kept as the calibration has it" with the reason. Photos
from Z50 and Z60 alone would give it to 8 mrad, which is worse than leaving it.

**The material need not lie perfectly flat.** Paper that is crumpled or curled stands off the
bed, and a marker lifted 1 mm, photographed from 15 mm to one side with the camera 54 mm up,
reads 0.28 mm from where it is. Both off-centre photos are taken from the same side, so this does
not average out. Each marker's (or cross's) height above the bed is therefore worked out with the
camera's place, from how the marker moves between the centred and the off-centre photos. How big
a marker looks is not used for its height: its width and height are fitted apart, because a
burned edge, the camera's scale and the lift all change the size. The activity log gives each
height and how well it is known ("Marker 243: 1.8 mm above the bed (give or take 0.2)"), measured
on brown bag paper on 2026-12-22, where the four markers stood 0.3 to 1.8 mm off the bed and then
all read the same size to 0.03 mm.

If only a marker's centred photos were read, its height cannot be told. It is then taken as
lying on the bed and lined up from those centred photos alone, where a wrong height hardly moves
it, and the result says so. A marker with neither is left out.

**What limits this.** A marker straight under the camera is not moved by its height, and
"straight under the camera" is where the calibration says it is. If that is 1 mm out, each
millimetre of lift still moves the result by 0.02 mm. The heights are good to about 0.2 mm with
four photos of each marker. The direction is one straight line through the heights: on the test
machine a marker read from Z275 still sits 0.17 mm along Y from where the line puts it (the same
on a second set of photos, of another sheet, eight days earlier), so the top of the Z travel is
good to about 0.2 mm, not 0.05. Only a marker in the middle of the photo is used; 60 mm from
the middle, from Z150 and higher, the same markers read 0.1 to 0.4 mm out in a pattern that does
not change with height, which is the lens and the machine's X and Y not being square, and is the
board's to fit. Material that stands off the bed was also burned out of focus:
flatten it for a burn that matters.

**If it differs:** see [From Line the camera up with the laser, and Use this
calibration](#from-line-the-camera-up-with-the-laser-and-use-this-calibration). Markers more than
0.3 mm out mean the sheet moved, the X backlash setting changed between the board and the burn,
or the bed plate has shifted on the machine: check the bed plate's clamps before you calibrate
again.

## Step 6. Use this calibration

**You press:** **Use this calibration** (step 5 of the card). It is greyed out until both the lens
and the markers (or crosses) are done.

A question shows the new calibration's head heights and where it puts the camera, and the one it
replaces. It also warns if the verdict is not good, and if the markers were photographed before the
board. Answer OK.

**What changes:** every close-up, red-dot reading and marker search is placed with the new
calibration. The one it replaces is kept; the last five are kept.

**You should see:** "The new calibration is in use." The card's title reads "In use since ... (head
heights Z... to Z...)", and the line under it says where the calibration puts the camera from the
beam.

**Then, in this order:**

1. If an orange line says the Stand-off setting is outside what the calibration covers, press the
   button beside it (see the next section).
2. **Calibrate the red dot again** (step 4 of the card, described in
   [first-time setup](FIRST_SETUP.md#step-10-calibrate-the-red-dot)). The red dot is read through
   the calibration in use, so do it after **Use this calibration**, whatever its number on the card.
3. Take a close-up of the markers (or crosses). In LightBurn they should lie on the ones in the file.

### Going back

**Go back to the previous calibration** puts the newest kept calibration back in use. It asks
first and keeps the one it replaces, so pressing it twice ends where it started. The line beside
it says what is kept: "Kept: the calibration made on ..., replaced ... (...)", or "No earlier
calibration is kept."

## The Stand-off setting

A close-up is taken with the head at a set Z: the **Stand-off**, the head's Z (as OctoPrint shows
it) for a close-up of the bare bed. Over an object, or with something fitted on the bed, the head
goes up by that height. It is a head height, not the distance from the camera to the work. It is
a setting (Settings, OctoBurn, Head camera and close-ups; 35 to 150, default 50), and the Camera
pane has a field to override it for one close-up.

The Stand-off must be inside the head heights the calibration covers. The Camera pane says what
those allow: "The camera calibration covers a Stand-off of ... to ... mm." When the setting is
outside, an orange line appears on the Camera pane and at the top of the calibration card, for
example:

> The Stand-off setting is 50 mm, but the camera calibration in use covers a Stand-off of 60 to
> 150 mm: close-ups are refused until the setting is changed.

Press **Set Stand-off to ... mm** beside it. It sets the nearest value that works. Nothing changes
the setting without that button. Higher is safer for tall work and covers more in one photo; lower
shows more detail.

## When to calibrate again

- After the camera or the laser module has been knocked, dropped or taken apart.
- After fitting or removing anything that changes how the module sits on the head.
- When close-ups and burns stop agreeing. First check that the bed plate has not shifted: on one
  machine every cross read 0.7 mm out because the bed plate had moved on the frame, and the camera
  was fine.
- When you want photos from heights the calibration in use does not cover.
- After the touchscreen's "Quick Swap Kit" setting was changed. A calibration made from now on
  carries the machine travel it was made in, and is refused when the machine's differs
  ([the quick-swap kit setting](TROUBLESHOOTING.md#the-quick-swap-kit-setting-moves-the-machines-coordinates)).

Homing does not call for it: on one machine homing repeated to 0.04 mm.

### Lining up again without the board

If only the laser's position against the camera may have changed (you changed **X backlash**,
re-seated the module, or adjusted the machine's frame), the lens need not be solved again. With
no new calibration waiting (press **Discard this attempt** if there is one), burn and
photograph fresh markers or crosses ([steps 4](#step-4-burn-the-markers) and
[5](#step-5-photograph-the-markers-and-line-the-camera-up-with-the-laser)) and press **Line the
camera up with the laser**. It fits the calibration in use to the new photos: the result is a new
calibration with the same lens and a new place for the camera, shown with how far that place
moved, and nothing changes until you press **Use this calibration**. The calibration it replaces
is kept, as always.

With burned markers this fits where the camera sits from the beam and which way it looks
([step 5](#step-5-photograph-the-markers-and-line-the-camera-up-with-the-laser)): what a moved
module or an adjusted frame changes. The row **Camera's direction** says by how much it changed
and how far out high photos were before. With crosses only the camera's place is fitted, at the
heights of the photos (Z50 and Z60), and the row says the direction was not checked: a camera
that now looks in a slightly different direction then shows as an error that grows with the
head's height. Use markers after the module or the frame was moved.

Photos taken by an earlier build are read again by the build that lines them up, when they are
still on the disk: marks made by an older detector are not reused.

A lens and photos from different machine coordinates are never put together. Lining up is
refused when the photos and the calibration say the machine's travel ended at different places,
and when the bed surface under them differs by more than 1 mm in a way that cannot be explained
(a new calibration is always made on the surface it is lined up on; photos from before the
travel was kept with them may be from before the quick-swap kit setting moved every height). A
bed height changed by less since the calibration is allowed for.

## Messages, and what to do

Search this section for the words you see. Messages appear under the card's buttons, in the result
box, and in the Activity log at the foot of the tab.

### Before and during the photos

| Message | Cause | What to do |
|---|---|---|
| "numpy is not installed in OctoPrint's Python ..." (or "OpenCV is not installed ...") | The two libraries are missing | [INSTALL.md](INSTALL.md#for-the-camera-features-numpy-and-opencv) |
| "the head's position is not known since the printer connected: home it first (G28)" | Not homed since OctoPrint connected | Send `G28` from OctoPrint's Terminal |
| "the printer has a work origin set (...): home the machine from OctoPrint (G28) to clear it, then try again" | A work origin is active, often left by the touchscreen | Home from OctoPrint, not from the touchscreen |
| "set the touchscreen's address in the settings first ..." | Touchscreen address is empty | Settings, OctoBurn, Head camera and close-ups (10W) |
| "the ... has no camera: the close-up camera is the 10W laser's" | Another head is fitted | Fit the 10W |
| "the rotary is fitted: close-ups go down to about Z..., which is not safe above the rotary" | The rotary is plugged in | Unplug it and take it off the bed |
| "The bed height is not set. Type it in Settings > OctoBurn > The bed and the laser module > Bed height, ..." | No bed height | [First-time setup, step 3](FIRST_SETUP.md#step-3-tell-octoburn-where-the-laser-is-in-focus-on-the-bare-bed) |
| "the 10W focus offset is not set" | No focus offset for the 10W | The same step |
| "LightBurn is running a job or a jog: wait until it is idle" | LightBurn is moving the head | Wait |
| "tick \"The bed holds nothing but the board (or the markers' or crosses' sheet)\" first ..." | The box of step 2 is not ticked | Tick it (it clears itself after each start) |
| "the enclosure door is open, and the calibration photos moves the head by itself: shut the door first" | Door open | Shut it |
| "the enclosure door could not be read (M1010: ...), and the calibration photos moves the head by itself: ..." | The printer did not answer about the door | Press **Detect**, then try again |
| "the large board needs photos from at least 5 heights, and only ... fit between Z80 and the machine's Z limit (Z...): use the A4 board" | Not enough Z travel. With a Z limit below Z334 the highest photos are taken 4 mm under the limit, so this only appears when fewer than five photo heights fit | Use the A4 board |
| "The machine's travel now ends at Y... Z...; the bed height and calibrations were set when it ended at Y... Z... ..." | The machine's travel changed since the heights were set, usually because the touchscreen's "Quick Swap Kit" setting was changed | [The quick-swap kit setting](TROUBLESHOOTING.md#the-quick-swap-kit-setting-moves-the-machines-coordinates) |
| A warning that the quick-swap kit answer and the touchscreen's setting disagree, and the board photos are refused | **Quick-swap kit fitted** in the settings says one thing and the touchscreen's "Quick Swap Kit" setting the other | The same section. Make the two agree before you calibrate |
| "with ... mm on the bed the board would be photographed from up to Z..., above the machine's Z limit ...: calibrate on the bare laser platform" | **What is on the bed** raises every photo | Take it off and set the bare platform |
| "a calibration photo needs the head at X... Y..., outside the machine's limits: put the board nearer the middle" | The board is off-centre | Move it to the middle of the bed |
| "the 10W's hood would come within ... mm of the bed" | The lowest photos come too close for the **Module gap** set | With a nozzle, use the large board or the two sheets. Check the bed height, focus offset and Module gap |
| "the board's thickness ... mm is outside 0..10 mm" | A typing slip | Enter the thickness in millimetres |

### From Solve the lens

| Message | Cause | What to do |
|---|---|---|
| "only ... calibration photos found the board: need at least 6" | The board was not seen in most photos | Better, even light. Check you picked the board you printed |
| "only ... calibration photos found sheet B of the board: need at least 6" / "no photo found sheet B of the board" | One of the two sheets was not seen | Is sheet B on the bed, face up, beside sheet A? |
| "the head moved only ... mm sideways across the photos: it needs 20 mm both ways to measure the board" | Too few photos found the board to measure the print | Photograph again |
| "focal length and board scale are tangled (...): the photos need sideways head moves" | The same, as a warning | Photograph again |
| "the board is taken as printed true and the bed as level: ..." | The third box is off, or the head's moves could not be used | Tick "Measure the print's real size ..." and solve again |
| "... is printed ... % long along its ... (taken into account)" | Your printer scales by more than 0.2 % | Nothing: it is allowed for |
| "the bed under the board slopes ... / ... mm per 100 mm in X / Y, more than 0.6: is the board lying flat?" | A steep slope | Check the board is flat on the bare bed, with nothing under it |
| "sheet B is not down on the same bed as sheet A: it stands up to ... mm above it ..." | Something under a sheet, or an edge up | Press it down or tape it again. It is allowed for |
| "the board does not lie flat: its corners stand up to ... mm apart in height ..." / "sheet A does not lie flat: ..." | Ripples or curl | Allowed for. Card, heavier paper or taping again gives a better result |
| "the corners' heights were not fitted: the photos see them from directions too close together ..." | Too few viewing directions | Photograph again with the whole board in view |
| "no photos found the board from the close (below Z120) heights: the camera is not checked there" (also "middle", "high") | The board was not seen at those heights | Better light, or accept that range as unchecked |
| "the board looks about ... mm thick to the camera (going by the calibration in use), but you entered ... mm" | Entered and seen thickness differ by more than 0.5 mm | Measure the board, correct **Its thickness**, solve again |
| "the camera looks ... mm further from the board than the calibration in use says it is, with the board entered as ... mm thick" | The same, the other way: often a board that is not down on the bed | Tape it flat, or correct the thickness |

### From Line the camera up with the laser, and Use this calibration

| Message | Cause | What to do |
|---|---|---|
| "the camera can reach only ... of the burned markers: need 2" (or "crosses") | The camera sits left of the beam and cannot get over marks far right | Burn them more than 60 mm from the work area's right edge |
| "the burned markers were read in the photos of only ... of the ... markers, and 2 are needed: ..." | The burn is too pale for the camera, or the sheet was changed after the burn | Burn darker, or on paler material; or burn crosses |
| "the board was photographed with the bed surface at Z... and it is at Z... now (what is on the bed was changed): ..." | **What is on the bed** changed between the board and the crosses | Put it back as it was, or photograph the board again |
| "there is no camera calibration to line up: photograph the board and press Solve the lens first" | Neither a new calibration nor one in use | Steps 2 and 3 |
| "the board was photographed with the bed surface at Z... and the markers with it at Z..., so the two do not belong together: ..." | The new calibration waiting is from another setup (or from before the machine's coordinates changed) | **Discard this attempt** to line up the one in use, or photograph the board again |
| "these photos were taken with the bed surface at Z... and the calibration in use was made with it at Z..., and the photos do not say where the machine's travel ended then ..." | Old photos, perhaps from before the quick-swap kit setting was changed | Photograph the markers or crosses again |
| "these markers or crosses were photographed when the machine's travel ended at ..., and it now ends at ..." | The photos are from other machine coordinates than the calibration in use | Photograph them again |
| "too few photos are left to tie the camera to the beam: ..." | Too few markers were read, and their heights could not be told | Darker markers on paler material, then photograph again |
| "no cross marks in session ..." / "need at least 3 cross photos to tie the camera to the beam" | The markers or crosses were not found | Darker ones on white paper, then photograph again |
| "there is no new calibration to use: photograph the board and press Solve the lens first" | Nothing to accept | Steps 2 and 3 |
| "the new calibration is not lined up with the laser yet, ...: burn the markers (or crosses), photograph them and press Line the camera up with the laser first" | The markers are not done | Steps 4 and 5 |
| "this calibration cannot be right and was not put in use: ... Photograph the board and solve again" | The solve gave numbers no camera could have | Photograph the board again in better light |
| "The board looks about ... mm thick ... Correct the thickness and press Solve the lens again. If the camera really was moved on the head, confirm that when asked ..." | More than 1 mm between the thickness entered and what the camera sees | Correct the thickness. Only if the camera itself was moved, press **Use this calibration** and answer OK to the second question |
| "could not keep a copy of the calibration in use (...): nothing was changed" | The disk is full or read-only | Free space on the OctoPrint computer |
| "there is no earlier calibration to go back to" | Nothing is kept | Nothing to do |
| "the kept calibration ... cannot be used (...): nothing was changed" | The kept file is damaged | Calibrate again |

For close-ups refused after a calibration, see
[troubleshooting](TROUBLESHOOTING.md#a-close-up-is-refused). The engineering background is in
[`photogrammetry/CALIBRATION_PLAN.md`](photogrammetry/CALIBRATION_PLAN.md) and
[`photogrammetry/PLAN.md`](photogrammetry/PLAN.md), written for developers.

## Focus ladder: finding the focus with a burn

The height OctoBurn focuses at is a sum: the **Bed height**, plus **What is on the bed**, plus the
material's thickness, plus the fitted module's **focus offset**. A focus ladder checks that sum on
real material. It is a test burn of short lines, each burned with the head at a slightly different
height. The thinnest line shows where the focus really is, and one button then corrects the focus
offset by the difference.

LightBurn's own Focus Test cannot be used through OctoBurn: it moves Z, and Flat mode accepts X and
Y only. So the ladder is a G-code file, made by the card **Focus ladder** on the **Calibrate**
pane, that you print from OctoPrint's file list.

> **Safety.** The file fires the laser, and it does **not** go through OctoBurn's arm: while it
> prints, nothing checks the door, the fitted module or an arm timer. OctoBurn only makes the file.
> It never uploads it, selects it or starts it: you do, with the enclosure shut and your goggles
> on, and you stay with the machine. The file's first lines say all this again, with the heights,
> the place and the power it was made for. Read them before you print it.

### What you need

- The **Bed height** and the fitted module's **focus offset** set, even roughly (the README's
  "Without the probe" says how to find a first value). The ladder looks from 2 mm above that focus
  to 1 mm below it.
- The printer connected, so that OctoBurn has read how far the machine travels.
- A piece of **brown card**: a parcel box, the back of a notepad. Not white paper. White paper
  has to start charring before a line shows at all, so its lines start late or stay invisible:
  on a 10W, plain white paper showed nothing at 25 % and 3000 mm/min, and was cut through at 30 %
  and 1200 mm/min, with up to 6 mm missing from the start of a line.
- The card's thickness, measured. A wrong thickness moves every line of the ladder by that much,
  and the error ends up in the focus offset.

### The steps

1. Tape the card flat on the bed. The ladder needs a patch about 25 mm wide and 40 mm deep. Take
   everything else off the bed: the file brings the head down where it stands and then crosses
   the bed with the module only a few millimetres above the card (the file's first lines say how
   many).
2. On the **Focus ladder** card, type the material's thickness and where line 1 starts, in
   LightBurn's X and Y (to see the place, draw a small box there in LightBurn and press Frame).
   Line 1 is the line furthest from the front of the machine; the others follow towards the
   front, 3 mm apart.
3. Power and speed start at 30 % and 1200 mm/min, the setting at which a 10W cut plain white
   paper. Brown card takes a mark more readily than white paper, so expect to come down from
   there: if every line comes out wide and burnt, or the card is cut apart, lower the power and
   burn again on a fresh place. If nothing shows, raise it. Other modules need their own values.
4. Press **Show the ladder**. The table lists every line: how far from the expected focus it is
   burned, the head's height, where it lands and how long it is. A ladder that cannot be made
   safely is refused here, with the reason.
5. Shut the door and home the machine from OctoPrint's Control tab. The file's heights are
   machine heights: they are right only after a home.
6. Press **Download the G-code**. OctoBurn hands the file out only once it has seen a home since
   the printer connected.
7. Upload the file to OctoPrint's file list and press its Print button yourself. It burns for
   under a minute and leaves the head raised, with the beam off.
8. Read the lines (below), pick the thinnest in **The thinnest line is number**, and press **Use
   this focus**.

### Reading the lines

Count from the back of the machine: line 1 is the furthest from you and was burned highest, 2 mm
above the expected focus. Each next line was burned 0.25 mm lower; the last, line 13, 1 mm below.

All the lines start at the same place on the left, 5 mm before the X you gave. That run-in gives
the material time to start burning and is not counted. Look at where the lines end on the right:

- the line that reaches furthest (16 mm) was burned at the **expected focus**, the one in use now;
- a line a little longer than its neighbours (13 mm) is a whole millimetre above or below it;
- the others are 10 mm.

The thinnest, sharpest line is the best focus. A line burned too high is wide, scorched along its
edges, and starts late: its first millimetres are missing. Towards the focus the lines get
narrower and start on time.

The 10W is forgiving: over about 0.4 mm either side of its best focus the lines look the same by
eye. When several neighbours look equally thin, take the middle one.

**If the lines cut through the material, read them against a light.** Hold the card up to a small
light (a phone's torch across the room) and look at the light through each slit. The light
spreads into a band across the slit. The **widest** band comes from the **thinnest** cut, and the
thinnest cut is the best focus. It is easy to take a wider band as a worse line: here it is the
other way round. This reading separates lines that look identical by eye, and it is sharper than
a close-up photo from the head camera.

### Use this focus

**Use this focus** sets the fitted module's focus offset to the old offset plus the offset of the
line you picked (line 10 of the first ladder was burned 0.25 mm below the expected focus, so
picking it lowers the focus by 0.25 mm). It asks first and says the old and the new value. Then:

- The old value is kept. **Go back to the previous focus** brings it back, and pressing that
  button again undoes the going back.
- A mode that is set is withdrawn, so that nothing goes on burning at the old focus. Press **Flat
  mode** on the Burn pane again (the automatic mode does it by itself).
- It is refused while the laser is armed, while a job runs or a file prints, and when the focus
  offset is no longer the one the ladder was made with (so pressing twice cannot move the focus
  twice). Picking the long line changes nothing.
- It notes where the focus was proven: the middle of the line you picked. A stored
  [bed slope](#where-the-focus-is-taken-as-right) is followed from that place.

### A finer ladder

For a closer answer, pick **Finer: 9 lines, 0.125 mm apart** in the card's **Ladder** list, move
line 1 to a fresh place, and repeat from step 4. The finer ladder runs from 0.5 mm above the
focus in use to 0.5 mm below it, so use the first ladder's answer before you burn it.

It is optional. It is worth doing when you read the cuts against a light, which tells lines
0.125 mm apart from each other. Read by eye alone, its lines look the same, because the 10W
forgives about 0.4 mm either side.

Other ladders can be asked for by address, with the same arguments the card sends:
`/plugin/laserheightprobe/focus_ladder.gcode?x=120&y=196&thickness=0.5&power=30&feed=1200&top=2&step=0.25&count=13`.
`top` is how far above the expected focus line 1 is burned (0 to 5 mm), `step` the height between
two lines (0.05 to 1 mm), `count` the number of lines (3 to 41). `top` must be a whole number of
steps, so that one line is burned at the expected focus itself.

### What the ladder refuses

| Message | Cause | What to do |
|---|---|---|
| "The bed height is not set. ..." | No Bed height | Set it (Settings > OctoBurn > The bed and the laser module) |
| "The ...'s focus offset is not set: set it first ..." | The fitted module has no focus offset | Calibrate pane, Focus offset |
| "The machine's travel has not been read yet ..." | The printer has not been connected since OctoPrint started, or was reconnected a moment ago | Connect the printer, or press Detect |
| "The printer has a work origin set ..." | OctoBurn knows a work origin is in force | Home the machine from OctoPrint |
| "OctoBurn has not seen a home since the printer connected, ..." (the download only; the table still shows) | No home has gone through OctoPrint since the printer connected, so the head's height cannot be trusted | Shut the door, home from OctoPrint's Control tab, download again |
| "The lowest line would be burned ... mm under the expected focus: ..." | A line more than 1 mm under the expected focus, or one that would bring the module's lowest point (the **Module gap** under its focus) within 0.5 mm of the material | Fewer lines or a smaller step |
| "The ladder would cover LightBurn X... to X..., Y... to Y..., outside what the laser can reach ..." | Line 1 is too near an edge | Move line 1 |
| "The ladder needs the head at Z..., above the machine's Z limit ..." | The material and what is on the bed are too tall for this ladder | A lower top line |
| "A height map is loaded into the printer ..." | The printer would add the map's shape to every height | **Restore print mesh** first |
| "The rotary is plugged in ..." / "No laser is fitted ..." | The ladder is for a laser over the flat bed | Fit the laser, unplug the rotary |
| "The top line (...) must be a whole number of ... mm steps above the expected focus ..." | No line would be at the expected focus | Change `top` or `step` |
| "the ...'s focus offset is ... mm now and the ladder was made with ... mm ..." | **Use this focus** was pressed for a ladder made before the offset changed | Download and burn a new ladder |
| "the laser is armed: disarm it first" | **Use this focus** while armed | Disarm, then press it again |
| "\"Follow the bed slope\" is switched on, but ..." | The box on the Bed slope card is ticked and the stored slope cannot be used | See [the bed slope](#when-flat-mode-refuses-a-slope) |
| "the ladder was made on the bed slope and \"Follow the bed slope\" is off now ..." (or the other way round) | **Use this focus** for a ladder made before the box was changed | Download and burn a new ladder |

## Bed slope: keeping a large job in focus

Few beds are parallel to the head's travel. On one A350 the bed drops 0.25 mm for every 100 mm
towards the right and rises 0.25 mm for every 100 mm towards the back: 1.7 mm between two opposite
corners. The 10W is in focus over about 0.4 mm either side of its focus height. Flat mode burns at
one height, so a job is in focus where the focus was set and out of focus about 150 mm away.

With the bed's slope stored, Flat mode can follow it: the head's height then changes by tenths of
a millimetre as it crosses the bed. Everything is on the card **Bed slope** on the **Calibrate**
pane, below the Focus ladder.

Only the slope comes from the measurement. It is two numbers: how much the bed rises for every
100 mm in X, and in Y. The focus height stays the one you have proven (the Bed height, what is on
the bed, the material's thickness and the focus offset), and it is taken as right at one place:
see [Where the focus is taken as right](#where-the-focus-is-taken-as-right). A bed that is twisted
or bowed is followed only as far as its overall slope goes. The readings are kept with the result,
and the result says how far they are off the slope.

> **Safety.** Measuring moves the head by itself for a few minutes. No laser is used: the red dot
> is a pointer, and the beam is switched off before every move. The head reads from Z100 (higher by
> what is set as fitted on the bed) and goes no lower. Shut the door (the measurement stops if it
> opens) and take everything but the sheet off the bed.

### What you need for the slope

- The 10W, with its camera and red dot calibrated (the card **Close-up camera and red dot**).
- A flat sheet of even thickness: card, plywood, a board. At least 100 mm each way, and as large
  as you have. It must be matt: the red dot cannot be read on shiny or very dark material, and the
  bare slatted platform is a poor target for it.
- The printer homed, and the door shut.

### Measuring it

1. Lay a flat sheet of even thickness on the bed and take everything else off the bed.
2. Type the sheet's area in LightBurn's coordinates, a little inside its edges, and pick the
   number of readings: 3 by 3 (about 2 minutes), 4 by 4 or 5 by 5. The red dot lands about 40 mm
   to the left of the head, so the right-hand edge of the bed cannot be read. If the area is too
   far right, the message names the largest one, before anything moves.
3. Tick **A flat sheet covers the area and nothing else is on the bed** and press **Measure the bed
   slope**. The head goes to each point in turn and reads the red dot, about 12 seconds a reading.
   **Stop** ends it.
4. Read the result: the slope in X and in Y, how many readings were used, and how far they are off
   the slope, on average and at the worst. A reading more than 0.5 mm off the others is left out
   and named: a glint, a hole, a speck of dirt. The table shows every reading.
5. The result is a candidate, and nothing follows it yet. Press **Use this slope** to store it (it
   asks first), or **Discard**. A stored slope is replaced only by the next one you use.
6. Check the line under the box that says where the focus is right, and correct it if it is not
   where you set the focus ([Where the focus is taken as right](#where-the-focus-is-taken-as-right)).
7. Prove it with a burn (the next section). Then tick **Follow the bed slope in Flat mode**. It
   asks first, and it can only be ticked when a slope is stored.

Ticking or unticking the box, and storing a new slope while it is ticked, withdraws a Flat mode
that is set, so that the next one is worked out with (or without) the slope. Press **Flat mode**
on the Burn pane again (the automatic mode does it by itself). All three are refused while the
laser is armed or LightBurn runs a job: a job is never burned half on one slope and half on
another.

While the slope is followed, the Burn pane says so beside the mode, with the slope and the range
of heights, and so do the **Surface** chip in the status strip, Ready to burn and the Activity
log.

### Proving it: the focus ladder at three places

The [focus ladder](#focus-ladder-finding-the-focus-with-a-burn) shows where the focus is. Burned
at three places far apart, it shows whether the slope is right.

1. Pick three places: two opposite corners of the bed and the middle. Tape brown card at each.
2. With **Follow the bed slope in Flat mode** unticked, download the ladder for each place (move
   **Line 1 starts at** on the Focus ladder card) and burn it. Do not press **Use this focus**.
   On a sloping bed the thinnest line is a different one at each place.
3. Tick the box. Download the ladder again for each place: the file is now written on the slope,
   and its first lines say so. Burn the three ladders again, beside the first ones.
4. Now the same line should be the thinnest at all three. If it is, the slope is right. If the
   thinnest line still moves from place to place, by as much as before or more, untick the box and
   measure again.

A ladder made with the box ticked can only be used with the box ticked, and the other way round:
**Use this focus** refuses a ladder made the other way.

### Where the focus is taken as right

A slope says how the focus changes from place to place. It needs one place where the focus is
known. The card says it under the box, for example "The focus is right at X 127, Y 178 (given by
you). Away from there the head follows the slope."

That place comes from one of three things, the latest of them:

- **A focus ladder.** **Use this focus**, on a ladder burned with the box unticked, notes the
  middle of the line you picked.
- **You.** Type the place into **The focus is right at LightBurn X ... Y ...** on the card and
  press **Set this place** (it asks first). Do this if you set the focus before OctoBurn kept its
  place, or by other means than the ladder: give the place where you found the Bed height or
  burned the ladder.
- **The middle of the slope's readings**, when neither of the two has happened.

The place must lie inside the work area. **Near the middle of the bed is best**, for this reason:
anywhere in the work area the head may go at most the **Module gap** less 0.5 mm lower than at
that place. Then the laser module's lowest point would still be 0.5 mm above the work even if the
stored slope were entirely wrong and the bed flat. With a module gap of 1.8 mm that is 1.3 mm.
From the middle of a bed that slopes 0.25 mm per 100 mm both ways the lowest corner is about
0.9 mm down, which passes. From a corner the opposite corner is about 1.7 mm down, which is
refused.

| How the focus was set | Where it is taken as right |
|---|---|
| The material's thickness (the usual way, and the automatic mode) | The place the card names |
| A red-dot reading (**At the last Frame**, **From the red dot**) | The place the card names. The red dot gives the material's thickness where it read: its reading, less the bed's own height at that place (the bed map's if there is a probed one, else what the slope says the bed is there). So on the low side of the bed thin material is no longer taken for the bare bed |
| Probe here | Where the pin touched |
| A focus Z sent through the API | The `anchor` sent with it (inside the work area), else the place the card names |

**Use this focus** on a ladder burned with the box ticked moves the focus everywhere alike and
leaves the place as it is. **Go back to the previous focus** puts the earlier place back with the
earlier focus.

### What the measurement refuses

Nothing is stored when a measurement is refused. The message says where the head is: "the head
has not moved" when it was refused before the first move (the door, a work origin), else "the head
is where it stopped, no lower than Z...". The laser stays off either way.

| Message | Cause | What to do |
|---|---|---|
| "Lay a flat, matt sheet of even thickness on the bed ..." | The tick box is not ticked | Lay the sheet, clear the bed, tick it |
| "The area is ... by ... mm: the readings must be at least 100 mm apart both ways ..." | The area is less than 100 mm wide or deep | A larger sheet, or a larger area on it |
| "The reading at LightBurn X... Y... needs the head at X..., past its travel ..." | The red dot lands to the left of the head | Keep the area inside the one the message names |
| "Calibrate the red dot first ..." / "The red dot was calibrated with ..." | No red-dot calibration, or one made with something else on the bed | Calibrate the red dot on what is on the bed now |
| "A height map is loaded into the printer ..." | The head already follows that map | **Restore print mesh** first |
| "The bed slope measurement is refused: it goes down to Z..." | The head would pass too close over the **Tallest object** | Clear the bed, and lower **Tallest object** if nothing that tall is on it |
| "Only ... of ... red-dot readings worked ..." / "Only ... good readings ..." | There are fewer than 6 good readings: the dot was not found, or readings were left out | A matt sheet, a clean one, more readings |
| "The good readings span ... they must span at least 100 mm both ways ..." | The readings that worked cover less than 100 mm in X or in Y | A larger area |
| "The slope in X (or Y) would be ... mm per 100 mm, beyond +/-0.5 ... The sheet is probably resting on something ..." | More than 0.5 mm per 100 mm: a bed does not slope that much | Look under the sheet: a clamp, a chip, a slat. Or the sheet is not of even thickness |
| "The readings do not lie on one flat slope: they are ... mm off it on average ..." | More than 0.3 mm is left over on average | A flatter sheet. A bed bowed that much needs a height map, not a slope |

### When Flat mode refuses a slope

With the box ticked, Flat mode is never set flat in silence. It is refused, and the message names
what to do.

| Message | Cause | What to do |
|---|---|---|
| "... is switched on, but no bed slope is stored ..." | The box is ticked and no slope can be read | Measure the slope, or untick the box |
| "... the bed slope was measured when the machine's travel ended at ... Measure the bed slope again ..." | The machine's travel has changed since (the quick-swap kit setting) | Measure the bed slope again |
| "... a height map is loaded into the printer ... the slope would be counted twice" | The printer already lifts the head by that map | **Restore print mesh**, or untick the box |
| "... the focus would be Z... at LightBurn X... Y..., above the Z limit ..." | The highest corner of the work area is past the top of the travel | Thinner material, or untick the box |
| "... the place the focus was set at (LightBurn X... Y...) is outside the work area ..." | The place the slope is followed from is not on the bed | Give the place (**Set this place**), or measure the slope again |
| "... the focus would be ... mm lower at LightBurn X... Y... than where it was set. At most ... mm lower is allowed ..." | From the place the focus is right at, the slope takes the head down by more than the Module gap less 0.5 mm somewhere in the work area | Set the focus nearer the middle of the bed and give that place, or measure the slope again |
| "... the lowest corner of the work area: the module's lowest point ... would be at or below Z0" | The lowest corner would take the module to the bottom of the travel | Check the Bed height and the slope |
| "... this focus comes to Z... where the bed's own focus is known. That is lower than a focus may be there ..." | A focus Z given, carried along the slope, is more than 1 mm under the bed | Check the focus Z and where it was measured |

Obstacles marked on the Camera pane are judged from the lowest height the head will burn at, so
with the slope followed a low object in the low corner of the bed may be guarded that was not
before.

A height map and the slope are never used together. While the box is ticked, **Load into the
printer** (Height map card) is refused: untick the box first. While a map is loaded, the box
cannot be ticked: **Restore print mesh** first. The focus ladder gets the same checks as Flat mode
when it is written on the slope.

### For the API

`bed_plane_measure` (`x0`, `y0`, `x1`, `y1` in LightBurn mm, `clear: true`; optional `nx`, `ny`
from 2 to 5, `z`, and `anchor`, `[x, y]`, the place where the focus is right) measures and keeps
the result as a candidate. `bed_plane_use` with `confirm: true` stores it, and `bed_plane_discard`
drops it. `bed_plane_follow` with `on` (true or false, and `confirm: true` to switch it on) is the
box. `bed_plane_set` with `ax`, `ay` (mm per 100 mm, each within 0.5 either way), `anchor` and
`confirm: true` stores a slope known from elsewhere. `bed_plane_anchor` with `x`, `y` and
`confirm: true` is **Set this place**. The status carries `bed_plane`. The
[README](../README.md#bed-slope-flat-mode-follows-it) has the details.

## The touchscreen: what it keeps for itself

The Snapmaker touchscreen keeps calibrations of its own, apart from OctoBurn's. A job you start
from the touchscreen, or from Luban, uses the touchscreen's. A job from LightBurn through OctoBurn
uses OctoBurn's. Nothing keeps the two the same, so after a change on one side (a focus ladder, a
new camera calibration, the touchscreen's Quick Swap Kit setting) they can be millimetres apart
without either saying so.

The card **Touchscreen** on the **Calibrate** pane reads the touchscreen's values and lays them
beside OctoBurn's. It uses the address in **Touchscreen address** (Settings, OctoBurn), the same
one the head camera's photos come from.

### Reading it

Press **Read the touchscreen**. The first time, the touchscreen shows a request to connect: accept
it there within 90 seconds. After that it is read without a tap, until the touchscreen forgets
(a reset, or more than ten other programs accepted since).

Reading moves nothing, fires nothing and changes nothing. It is refused while a job runs. Each
read makes the touchscreen leave the page it was on for a few seconds:
[why](WHY_IT_DOES_THAT.md#the-touchscreen).

| Row | Touchscreen | OctoBurn | The verdict |
|---|---|---|---|
| **Laser focus on the bare bed** | Its focus height, which it keeps in whole millimetres | Bed height plus the fitted module's focus offset | They agree within 1.0 mm. Beyond that: "A laser job started from the touchscreen would focus N mm too high" (or too low). OctoBurn's own jobs are not affected. To put the touchscreen right, run **Touch Platform** on it |
| **Work origin** | The origin set on the touchscreen, if any | OctoBurn uses none | With one set, OctoBurn refuses its modes: home from OctoPrint to clear it |
| **Camera calibration** | Whether it holds one | The calibration in use | How far apart the two are at the bed. See below |
| **Homed**, **Head fitted**, **Enclosure door** | What it says | What OctoBurn last heard | For information |
| **Thickness measurement**, **Material thickness** | "not readable from the touchscreen" | | The touchscreen gives no way to read them |

With the rotary module plugged in, the focus row is not compared: the touchscreen then gives the
focus above the rotary module.

### The camera calibration, and pushing it

Luban's camera capture takes one photo from a fixed head position (on the A350: X232 Y178 Z290)
and lays it on the bed using four points the touchscreen stores: where the corners of a 100 mm
square, burned by the touchscreen's own camera calibration, are in that photo. OctoBurn's camera
calibration knows the same thing more exactly, for any head position. The card works out the same
four points from it and shows, for each corner, how far the touchscreen's point is from
OctoBurn's: in pixels of the photo, and in millimetres at the bed.

Up to 1.5 mm they agree: the touchscreen finds its corners no more exactly than that. A
calibration made on the touchscreen before its Quick Swap Kit setting was switched on is about
5 mm off afterwards, because the same photo position is 15 mm higher above the bed.

**Push OctoBurn's camera calibration to the touchscreen** replaces the touchscreen's four points
with OctoBurn's. It asks first. Then:

1. What the touchscreen holds is saved in OctoBurn's data folder, under the time
   (`screenlink/screen_camera_calibration-<time>.json`). If that fails, nothing is sent.
2. OctoBurn's points are written to the touchscreen.
3. They are read back and compared. If the touchscreen does not hold what was sent, the card says
   what it holds.

It changes where Luban's camera capture places its photo, and nothing else: not the focus, not
the work origin, not OctoBurn. OctoBurn never pushes by itself.

**Restore what the touchscreen held before** writes the newest saved calibration back, after
saving what the touchscreen holds at that moment. So a second Restore undoes the first. The last
20 are kept.

The points are worked out for thin material on the bare bed, as the touchscreen's own
calibration is. If the photo position is outside the head heights OctoBurn's camera was
calibrated at, the card says by how much; more than 50 mm outside, it refuses.

| Message | What it means | What to do |
|---|---|---|
| "the touchscreen's address is not set ..." | **Touchscreen address** is empty | Fill it in (Settings, OctoBurn) |
| "the touchscreen at ... did not answer ..." | It is off, off the network, or the address is wrong | Check both, then read again |
| "the touchscreen is busy with another connection ..." | Luban is connected, or another request waits on its screen | Close that, then read again |
| "The request was not accepted on the touchscreen ..." | Nobody tapped within 90 seconds, or it was refused there | Press **Read the touchscreen** again |
| "which Snapmaker this is has not been read from the touchscreen yet ..." | The camera calibration needs the machine's photo position, which comes with the first accepted read | Read, and accept on the touchscreen |
| "the close-up camera was calibrated ... " (with the machine's travel) | OctoBurn's camera calibration is from before the travel changed | Calibrate the camera again |
| "the touchscreen does not hold what was sent ..." | The read-back differs | Restore, or push again |

### For the API

`screen_read` answers `state` (`linked`, `waiting` while the request is on the touchscreen,
`refused`), `rows` (each `key`, `label`, `screen`, `octoburn`, `verdict`, `tone`) and `preview`.
`screen_calib_preview` answers `preview`: `screen` and `octoburn` (each `points` and `corners`),
`differences` (per corner `px`, `px_off`, `mm`, `mm_off`), `worst_px`, `worst_mm`, `note`,
`error`, `backups`. `screen_calib_push` and `screen_calib_restore` (optional `name`) need
`confirm: true`. The session token is kept in `screenlink_token.json` in the data folder, and is
in no answer, setting or log.

## Files a calibration needs, and where OctoBurn serves them

Every file is made by OctoBurn when you ask for it, from the links and buttons on the
**Calibrate** pane. Each address is under `/plugin/laserheightprobe/` on your OctoPrint and needs
a login, like the page itself.

| File | What it is for | On the Calibrate pane | Address |
|---|---|---|---|
| Calibration board, A4 | Print at 100 %, for the camera's lens ([step 1](#step-1-print-the-board-at-true-size-and-tape-it-down)) | Close-up camera and red dot, step 1: **A4 paper** | `closeup_board.pdf` |
| The same board on Letter paper | The same | step 1: **Letter paper** | `closeup_board.pdf?paper=letter` |
| Large board | The same, from a printer that takes big paper | step 1: **Tabloid (11 x 17 in) paper**, **A3 paper** | `closeup_board.pdf?board=large`, with `&paper=a3` for A3 |
| Two Letter sheets | The same, as two sheets laid side by side | step 1: **sheet A**, **sheet B** | `closeup_board.pdf?board=split&sheet=a`, `...&sheet=b` |
| Any board as a picture | The same pages as PNG images | no link | `closeup_board.png`, with the same `board` and `sheet` |
| Alignment markers (LightBurn project) | Open in LightBurn and burn, to line the camera up with the laser ([step 4](#step-4-burn-the-markers)). Its layer is set to Fill, with untested starting values | step 3: **download the markers (LightBurn project)** | `closeup_markers.lbrn2` |
| Alignment markers (SVG) | The same markers, to import into a project of your own: set the layer to Fill yourself | step 3: **download the markers (SVG)** | `closeup_markers.svg` |
| Alignment crosses (SVG) | The older way: import into LightBurn and burn ([Crosses instead of markers](#crosses-instead-of-markers)) | step 3, under **Crosses instead of markers**: **download the crosses (SVG)** | `closeup_crosses.svg` |
| Focus ladder (G-code) | Print from OctoPrint's file list, to find the focus ([above](#focus-ladder-finding-the-focus-with-a-burn)). **Fires the laser** | Focus ladder: **Download the G-code** | `focus_ladder.gcode`, with `x`, `y`, `thickness`, `power`, `feed`, `top`, `step`, `count` |
| Focus ladder, as a table | What the card shows before the download | Focus ladder: **Show the ladder** | `focus_ladder.json`, with the same arguments |

OctoBurn burns none of these and prints none of them. The boards go to your paper printer, the
markers and crosses through LightBurn with the laser armed as for any job, and the focus ladder through
OctoPrint's own Print button.
