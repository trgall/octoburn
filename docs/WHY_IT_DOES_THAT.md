# Why does it do that?

OctoBurn does a number of things by itself: it moves the head when you did not ask, sets or
withdraws a mode, disarms the laser, cancels a print, leaves a G-code line out. Each has a reason,
usually something that went wrong once. This page lists them by what you see, so you can search it
for a few words.

For each one: what happens, when, the number behind it, why, and whether you can change it. "Fixed"
means the number is in the code and there is no setting for it in this build. Settings are named as
the settings page names them (OctoPrint's Settings, OctoBurn, then the group in brackets). "Under
Advanced" means the closed Advanced block at the end of that group: click it to open it.

Other pages: [user guide](USER_GUIDE.md), [troubleshooting](TROUBLESHOOTING.md) (every message and
what to do), [3D printing](PRINTING.md), [glossary](GLOSSARY.md), [reference](../README.md).

Contents:

- [The head moves when I did not ask](#the-head-moves-when-i-did-not-ask)
- [A mode is set, or taken away, by itself](#a-mode-is-set-or-taken-away-by-itself)
- [The laser disarmed by itself, or burns differently](#the-laser-disarmed-by-itself-or-burns-differently)
- [The job stopped with an alarm](#the-job-stopped-with-an-alarm)
- [LightBurn is refused or ignored](#lightburn-is-refused-or-ignored)
- [Photos and close-ups](#photos-and-close-ups)
- [The red dot](#the-red-dot)
- [The touchscreen](#the-touchscreen)
- [The rotary](#the-rotary)
- [My print was cancelled, or a line was not sent](#my-print-was-cancelled-or-a-line-was-not-sent)
- [The filament pause](#the-filament-pause)
- [The air purifier](#the-air-purifier)
- [Settings and files that change by themselves](#settings-and-files-that-change-by-themselves)
- [Numbers that came from one machine](#numbers-that-came-from-one-machine)

## The head moves when I did not ask

### The head goes up between shapes

- **What:** in a flat job the head rises 80 mm, moves across, and comes down again. LightBurn sent
  no Z.
- **When:** on every move with the beam off that is 30 mm or longer: between shapes that are far
  apart, and LightBurn's last move to its finish position. Shorter moves stay at focus height.
- **The numbers:** 30 mm and 80 mm above focus. The rise stops at the top of the machine's travel,
  so high up it is less than 80 mm. Each hop adds about 12 seconds (up at 1200 mm/min, down at
  600).
- **Why:** at focus height the underside of the laser module is only a few millimetres above the
  work (the **Module gap**: 10 mm for the bare 10W, less with an air-assist nozzle). It drags
  across anything taller that lies beside the work. On 22 November 2026 LightBurn's finish move
  crossed a 50 mm roll of tape.
- **Change it:** the numbers are fixed, but the lift can be switched off: untick **Lift the head
  on long moves** under **Arm the laser** on the Burn pane, and answer the question. The head then
  stays at burning height for every move, so anything on the bed taller than the work (clamps,
  weights, a tape roll, the edge of a fixture) will be hit: keep the bed clear. The tab keeps a
  warning up for as long as it is off. It cannot be changed while LightBurn runs a job. With it
  off the head still goes up over an obstacle you marked (Camera pane), and before the first move
  (the next entry). The obstacle list is also what protects the short moves.

### The head goes up before the first move

- **What:** the first move of a job, a Frame or a jog starts with the laser off (`M5`), then up,
  then across, then down to focus height at 600 mm/min.
- **When:** after LightBurn connects, after a mode is set, after Stop or an alarm, and after
  OctoBurn has moved the head itself (a photo, a close-up, a red-dot reading).
- **The numbers:** the head never comes down where it stands. If OctoBurn could read where the
  head is, it rises only if it is below focus height. If it could not, it goes to Z 200 first.
- **Why:** the head may be anywhere, also over something tall. Z 200 is above the rotary's chuck
  and an object in it.
- **Change it:** fixed.

### LightBurn's job waits at its start, and shows Busy while the head comes down

- **What:** while the head travels to the job's start with the laser off, OctoBurn keeps the
  job's next lines to itself and hands them to the printer only when the travel is about half a
  second from its end. LightBurn meanwhile gets an answer for one more line about once a second,
  and its status shows the machine as running.
- **When:** from a laser-off (`M5`) until the first burning line: the first move of a job after a
  connect or a Stop (from the home height the way down alone takes 30 seconds), and the travel to
  a later job's start from where the last one parked. Not between the shapes of one job.
- **The numbers:** at most 90 of LightBurn's lines are taken ahead like this, on top of the usual
  24 printer lines; when burning starts the queue goes back to 24 within a few lines. The travel's
  length is worked out from its distance and speed, which is always a little short of the truth.
- **Why:** the printer answers nothing while it waits for a travel to end before switching the
  laser on (`M3`). On 22 December 2026 a fill job started from the home height left LightBurn
  without an answer for 35 seconds, and LightBurn gave the connection up. Kept back, the lines
  also leave the printer free to hear a Stop: the head now stops at once on its way down, where
  before it finished the descent first.
- **Change it:** fixed. Pressing **Frame** first brings the head down before the job, as before.

### The head goes up to Z 200 for a photo, and stays there

- **What:** a close-up, calibration photos, a marker search and the bed-camera photo take the head
  up to at least Z 200 before any sideways move, and leave it there when they finish. The head is
  not brought back to where it was. The overview photo is taken from Z 290 and the head stays at
  the photo spot.
- **Why:** sideways moves happen above anything that may stand on the bed. The height was chosen
  to clear the rotary.
- **Change it:** Z 200 is fixed. The overview spot is **Overview photo from** (Head camera and
  close-ups); it may not be set below Z 200.
- **Also:** with something tall fitted on the bed (**What is on the bed**), these routines are
  refused instead of going higher.

### A close-up starts after my burn

- **What:** the head moves by itself and photographs the area that was burned. It can be many
  photos and take minutes. Like any close-up it takes the mode away and disarms the laser, and
  LightBurn is refused until it is done.
- **When:** 10 seconds after a flat burn has finished (the bridge idle, at least one move with the
  beam on). The photographed area is the burned area plus 5 mm all round. Not after a dry run, a
  Frame, a rotary job, a job that was stopped (Stop in LightBurn, a disconnect, a disarm) or
  ended in an alarm, with the door open or not known to be shut
  (so never on a machine with no enclosure door to read), or when an obstacle on your list is under
  the path. Recent burns says which.
- **Why:** to keep a picture of each burn in **Recent burns**.
- **Change it:** **Take a close-up of the burned area after each LightBurn burn** (What OctoBurn
  does by itself), on by default. The 10 seconds and the 5 mm are fixed. If you send a second job
  soon after the first, switch it off, or the second job meets the close-up.

### A close-up first flies to the middle of the bed

- **What:** before its own photos, a close-up takes a new whole-bed photo from the overview spot
  (Z 290).
- **Why:** the close-up is laid over that photo, which must show the bed as it is now.
- **Change it:** **Take a fresh overview at the start of every close-up** (Head camera and
  close-ups), on by default.

### Each photo position is reached with a small extra move

- **What:** before each photo the head goes 2 mm to the left and front of the spot, then to the
  spot.
- **Why:** so the head always arrives from the same side. On the machine this was written on, the
  X axis stopped 0.4 mm short when it came from the other side.
- **Change it:** **Approach** (Head camera and close-ups, under Advanced), 0 to 5 mm. 0 switches it off.

### A small extra move at the start of a flat job, and where a line turns back

- **What:** the head stops 2 mm short in X before the first point and then moves onto it. Where a
  burned line reverses in X, a tiny extra move is made on the spot.
- **When:** only when **X backlash** (LightBurn bridge) is not 0.
- **Why:** it takes up the slack in the X axis so that lines burned in both directions meet.
- **Change it:** **X backlash**. It is 0 as delivered: measure your machine before setting it. The
  2 mm is fixed.

### The head's height changes by tenths of a millimetre during a Flat job

- **What:** during a flat job the Z in the terminal is not one number. It rises and falls a little
  with every move, and a ladder file from the Focus ladder card has a Z on its burn lines.
- **When:** only while **Follow the bed slope in Flat mode** is ticked (Calibrate pane, Bed slope).
  As delivered it is not, and Flat mode keeps one height.
- **The numbers:** the stored slope, in mm per 100 mm in X and in Y, at most 0.5 either way. The
  Burn pane shows it beside the mode with the lowest and the highest height over the work area.
  The head never goes more than the **Module gap** less 0.5 mm lower than at the place where the
  focus was set: a slope that would ask for more is refused, so that a wrong slope cannot bring
  the laser module down onto the work.
- **Why:** few beds are level with the head's travel. One A350 is 1.7 mm out between opposite
  corners, and the 10W is in focus over about 0.4 mm either side. Following the slope keeps a
  large job in focus. The height is the focus you set, at the place where it was proven, plus the
  slope's rise from there to where the head is.
- **Change it:** untick the box. Measure the slope again on the same card when the bed has been
  refitted or the machine's travel has changed. See
  [the bed slope](CALIBRATION.md#bed-slope-keeping-a-large-job-in-focus).

A lift on a long move goes 80 mm above the higher of its two ends, never lower than without the
slope. The first move after a mode change or a stop crosses no lower than the highest focus in
the work area.

### The head homes by itself

- **What:** Z goes up, then X and Y go to the home corner.
- **When:** only with **Home by itself after connecting, and to clear a work origin** switched on
  (off as delivered). Then: once after each connection to the printer, and once more when a work
  origin stops a mode being set. Not with the door open or unread, the rotary plugged in, a mode
  set, something running, or after you pressed **Off**.
- **Why:** most routines need a home since the printer connected, and the touchscreen's work
  origin makes OctoBurn refuse a mode.
- **What counts as a home:** a `G28` of all three axes (a plain `G28`, or `G28 X Y Z`). A `G28 Z`
  or a `G28 X Y` leaves an axis unhomed and does not count, also not one after the other.
- **Change it:** that setting (What OctoBurn does by itself).

### The head moves after I press Frame in LightBurn

- **What:** within a few seconds of a Frame, the head goes to the frame's centre, measures the
  height there with the red dot, and flat mode is set again at that focus.
- **When:** only with **Focus by itself after each Frame from LightBurn** switched on (off as
  delivered), in flat mode, with the laser not armed.
- **Change it:** that setting, or the same switch on the Burn pane.

### The head goes up and over the bed before a photo or a red-dot reading

- **What:** the head rises and moves to the overview spot before the routine starts.
- **When:** a height map is loaded in the printer and the head stands outside the map's area.
- **Why:** outside the map the printer and OctoBurn work the height out differently.
- **Change it:** fixed. The Activity log says so before the move: "A height map is loaded in the
  printer and the head ... is outside its area: moving the head up to Z... and over the bed ...
  first."

### Other moves you may not expect

| What | When | Why | Change it |
|---|---|---|---|
| LightBurn's Home button homes X, Y and Z | You press it | It is LightBurn's `$H` | Fixed |
| The head shifts sideways when the pointer comes on | A module with a crosshair (2W IR, 20W, 40W) | So the cross lands where the beam would. The firmware only does this in touchscreen jobs | Fixed |
| A long line is sent as many short ones | Always through the bridge | So that Stop, a disarm or the door has little left to wait for | **Segment length** (LightBurn bridge, under Advanced), 5 mm, 1 to 20 |
| In surface mode a line becomes pieces of 1 to 2.5 mm, each with its own Z | Surface mode | So the focus follows the height map | Fixed |
| Travels run at 3000 mm/min | Every move with the beam off | LightBurn sends no speed for them, and its own rapid speed is not used | Fixed |

## A mode is set, or taken away, by itself

### Flat mode (or rotary mode) is set by itself

- **What:** a mode appears without a click. LightBurn can then move the head at focus height. The
  laser is never armed by this.
- **When:** the printer is connected and homed, a laser is detected, and no mode is set. Flat with
  no rotary plugged in, rotary with it. It waits 45 seconds after a home was sent. If it is
  refused, it tries again every minute, and the Ready list says why.
- **The focus it uses:** the bed, plus **What is on the bed**, plus the material thickness you
  last typed on the Burn pane. That thickness is kept across restarts, so yesterday's 10 mm comes
  back. The Activity log line names it ("the material thickness last used, 10 mm, is used again").
  Check it before you burn.
- **Change it:** **Set the mode by itself** (What OctoBurn does by itself), on as delivered.
  Pressing **Off** on the Burn pane also stops it, and that survives a restart, until you pick a
  mode again.

### The mode disappeared

The Activity log says "LightBurn bridge disarmed and the mode withdrawn: ..." with the cause. It
is more than the laser: the **mode** is withdrawn, and LightBurn can move nothing until a mode is
set again. With **Set the mode by itself** on, it comes back by itself, not armed.

| Cause | Why |
|---|---|
| A close-up, calibration photos, a marker search or a probe job started | OctoBurn is about to move the head itself, away from where LightBurn left it |
| The printer disconnected, or reported an error | Its position can no longer be trusted (it may have been switched off) |
| You pressed **Off** | You asked |
| **What is on the bed** changed | The mode's focus height was worked out for the old height |
| The machine's travel changed (the touchscreen's quick-swap kit setting) | Every stored height moves by 15 mm with it. See [troubleshooting](TROUBLESHOOTING.md#the-quick-swap-kit-setting-moves-the-machines-coordinates) |
| The rotary measurement was marked stale (the rotary was found moved) | Rotary mode rests on that measurement |
| Focusing from the red dot | The mode is set again at the new focus, not armed |

All fixed.

### The selected laser module changed

- **What:** the module named on the Calibrate pane changes, and with it the focus offset and the
  beam offset in use.
- **When:** each time the printer is asked what is fitted (two seconds after it connects, on
  **Detect**, and when a mode is set), if it names a module other than the one selected.
- **Change it:** fixed.

## The laser disarmed by itself, or burns differently

### The arm ran out, or was withdrawn

| What | The number | Why | Change it |
|---|---|---|---|
| The arm ends after a time | 30 minutes. A job that started in time is not cut off: the arm is held until that job ends | An armed laser should not wait for hours | **Arm time** (LightBurn bridge), 1 to 240 minutes |
| The door opened | At once. A job in progress ends in an alarm, and a job started afterwards is refused at its first burn | The firmware only pauses its own jobs when the door opens. On 2 December 2026 a job started after the door had disarmed the laser burned for 29 seconds before the bridge noticed | Fixed |
| LightBurn disconnected | At once. A computer that went to sleep is noticed after about 25 seconds | The arm was given for the job about to be sent. Whatever connects next must not find the laser armed | Fixed |
| The mode was withdrawn | See [the mode disappeared](#the-mode-disappeared) | | |
| OctoPrint is stopped or restarted | At once: stop, laser off, alarm | The firmware leaves the beam at its last power when lines stop coming | Fixed |

Arming is refused while the door is open and while the module reports that it is not clipped on.

### A burn is refused although the laser is armed

- **What:** "this job does not say which laser and mode it is for".
- **Why:** each LightBurn device sends a marker at the start of a job, naming the laser and the
  mode. A burn without it could be meant for another laser or for the rotary. Frame and jog need no
  marker.
- **For the rotary also:** LightBurn's diameter (`dia=` in the marker) may differ from the measured
  one by 0.5 mm at most. More would stretch the art round the object.
- **Change it:** fixed.

### The pointer is weak, and goes off

- **What:** with the pointer on, LightBurn's Fire button and laser-on framing use the 10W's own
  beam at a low power, without arming.
- **The numbers:** capped at 10 of 255. Off after 5 minutes.
- **Change it:** **Pointer power** (LightBurn bridge): 1 to 25 of 255, 1 to 30 minutes.

### The beam goes off for a moment between burns

- **What:** an `M5` (laser off) is sent in the middle of a job, and the laser is switched on again
  before the next burn.
- **When:** LightBurn has sent nothing for 0.3 seconds after a burn and less than 0.6 seconds of
  motion is left. Also at once on Pause.
- **Why:** this firmware leaves the laser at the last line's power when it runs out of lines. A
  slow network would otherwise leave the beam on, standing on one spot.
- **Change it:** fixed.

### On the rotary, a burn is slower and weaker than I set

- **What:** a move that would turn the rotary too fast is slowed, and its power is lowered by the
  same share, so the mark comes out as dark as you asked.
- **The number:** 1500 degrees a minute.
- **Why:** on 23 November 2026 this firmware stopped answering five times, each time on fast
  rotary moves at 2000 to 2400 degrees a minute.
- **Change it:** **Fastest rotary turn** (Rotary, under Advanced), 300 to 2400.

### On the rotary, some tiny marks are missing

- **What:** burn moves shorter than 0.1 mm are left out, unless they carry straight on from the
  move before (the dots of an image are kept).
- **Why:** tiny back-and-forth moves, as in the centre of an offset fill, made the firmware stop
  answering (23 November 2026).
- **Change it:** fixed.

### In surface mode, a burn is slower and weaker on a slope

- **What:** where Z cannot keep up with the surface, the speed and the power are lowered together.
  Below a tenth of the speed asked the burn is refused instead, and the job ends in an alarm.
- **Change it:** fixed. Nothing says how many moves were slowed.

### LightBurn's speed and power override sliders do nothing

They are not supported. The job keeps the speed and power it was sent with. The first time a
slider is moved after LightBurn connects, its Console shows "Speed and power overrides are
ignored: ..." once.

## The job stopped with an alarm

An alarm means the bridge stopped the job on purpose: lines dropped, moves stopped, laser off.
After that it refuses everything LightBurn sends. **Stop** in LightBurn, a reconnect, or setting
the mode again clears it. Arming does not. [Troubleshooting](TROUBLESHOOTING.md#the-alarm-bar)
lists the messages.

| What stopped it | Why it does not just carry on | Change it |
|---|---|---|
| Any line of the job was refused (outside the work area, over an obstacle, a Z word, an arc) | What follows would be drawn from a place LightBurn did not mean | Fixed |
| You pressed **Disarm**, or the door opened, in the middle of a job | LightBurn keeps sending, and the rest of the job would run as moves with the beam off | Fixed |
| The printer stopped answering a burn line | See the next entry | Settings |
| In surface mode: the machine was homed, reconnected, or the height map replaced, after the map was made | The map was measured from where the head counted then | Fixed |
| An error inside OctoBurn | It stops rather than guess | Fixed |

### The printer stopped answering (the link guard)

- **What:** a burn line gets no answer for 2 seconds. Once, the answer is taken as lost and the job
  carries on. A second time, or a printer that has gone silent, stops the burn. If no answer comes
  within 3 more seconds and you have set a power switch, the printer's power is cut. A cut that
  fails is tried again every 5 seconds, later every minute.
- **Why:** on 23 November 2026 the printer stopped answering three times during rotary burns. It
  then finished the moves it held and left the laser on, on one spot, for 28 minutes the first
  time.
- **Change it:** **Wait for an answer**, **Then cut the power after** and **Printer power switch**
  (Safety: when the printer stops answering during a burn).

## LightBurn is refused or ignored

| What you see | The rule | Why | Change it |
|---|---|---|---|
| LightBurn connects and is dropped at once | Only the addresses in **Allowed addresses** may connect. As delivered that is this computer only | The link has no password | **Allowed addresses** (LightBurn bridge) |
| A second LightBurn is refused. The same one connecting again stops its old session | One connection at a time. A new one from the same address waits up to 20 seconds for the old one to end | The old one may be a computer that went to sleep | Fixed |
| A Z jog is refused | Z comes from the focus height, never from LightBurn | A wrong Z drives the module into the work | Fixed |
| "the OctoPrint plugin is ...: wait for it to finish" | LightBurn's moves are refused while OctoBurn moves the head itself, and for about 80 seconds after LightBurn's camera macro while the image is rebuilt (the Activity log says when that starts and when it is over) | Two masters for one head. Rebuilding the image loads the computer, and a burn must not stall | Fixed |
| A mode is refused: "the printer has a work origin set" | Any work origin above 0.02 mm (0.1 mm in Z with a height map loaded) | Every stored position would be off by it. The touchscreen puts its own origin back after its Home | Fixed. **Home by itself** clears it |
| "the last Probe here is too old" | A touch older than one hour is not used for the focus | It is probably another piece of work | Fixed |
| A focus height is refused as too low | More than 1 mm under the bed's own focus | Nothing is burned below the bed | Fixed |
| "Focus at the last Frame" finds no frame | A Frame older than 30 minutes is ignored | It is not the job about to run | Fixed |
| A move is refused: "the laser module would come down over ..." | The module's outline (the 10W's, 74 mm to the left of the beam, 40 to the right, 37 front and back) plus 5 mm may not pass over a listed obstacle | On 22 November 2026 the module came down onto a box beside a burn | The list is yours (Camera pane). The outline and 5 mm are fixed |

## Photos and close-ups

| What you see | The rule | Why | Change it |
|---|---|---|---|
| A close-up fails: "the head ... is at ..., not ..." | The head must be within 0.05 mm of each photo position, before and after the photo | The touchscreen moves the head itself if it is asked for a photo anywhere else, and the photo would be laid in the wrong place | Fixed |
| A photo is tried again | Three tries, 2 seconds apart, then the close-up fails | The touchscreen fetches each picture from the module slowly | Fixed |
| More and narrower photos than the box seems to need | The right-hand part of each photo is not used | The head shades it in room light (seen 21 November 2026) | **Head shadow band** (under Advanced) moves the share. It cannot be switched off |
| A close-up is refused after a new camera calibration | The **Stand-off** must lie inside the heights the calibration covered. The large board covers Z 80 and up, the Stand-off as delivered is 50 | Outside those heights the camera's model is not known | **Stand-off** (Camera pane, or Head camera and close-ups) |
| A close-up is refused as too big | At most 25 photos | Time | **Most tiles** (under Advanced) |
| A close-up is refused as too close | The module's lowest point stays 10 mm above the object, and the object may be 60 mm tall at most | A crash | **Hood clearance**, **Tallest object** |
| LightBurn's "close-up again" is refused | The last request is older than 30 minutes, or a new overview was taken since | The bed may have changed | **Repeat a close-up within** (under Advanced) |
| No photo routine starts with the door open, or when the printer does not say | The door is asked each time | The head moves by itself while someone may be reaching in | Fixed |
| Calibration photos from the lowest heights are taken from higher up | Never lower than the module's safe height over the board | A crash. The start message says which | Fixed |
| A calibration cross, or a board photo, is left out | A cross the camera cannot reach. A board photo with fewer than 6 corners found | Nothing can be measured from it | Fixed. Only the counts show it |
| An old camera calibration is gone | Only the last 5 replaced ones are kept | Space | Fixed |
| An old entry in Recent burns is gone | The last 50 jobs are kept, 8 are shown | Space | Fixed |
| A marker search takes a second high photo, 70 mm to the side | Fewer than 3 markers were seen in the first | The first view may miss part of the sheet | Fixed |

## The red dot

| What you see | The rule | Why | Change it |
|---|---|---|---|
| Two photos for one reading | A first reading from Z 170, a second from 100 mm above the surface found, if that is more than 15 mm lower | The lower reading is finer | Fixed |
| "the two red-dot readings disagree" | They must agree within 0.5 mm plus 2 % of the height | A shiny, dark or uneven spot gives a wrong reading, and a wrong focus is worse than no focus | Fixed |
| "no red dot in the photo" on a glossy or dark surface | The dot must stand out clearly, in the part of the photo where it is expected | Reflections look like dots | Fixed |
| A reading a little below 0 is shown as 0. One below -1 mm is refused | | The stated accuracy is about half a millimetre | Fixed |
| No reading from below Z 90 | The lowest height the red dot's calibration covers | | Fixed |
| A red-dot map replaces the stored height map | The old one is kept as the previous map. If a map was loaded in the printer, the new one is loaded in its place | The stored and the loaded map must be the same | Fixed |
| Points of a red-dot map are missing | A point that fails is left out. A map is made if at least half of them worked | | Fixed. A warning in the map says how many |
| An obstacle appears on the list after a red-dot map | An object taller than the **Module gap** less a margin is added by itself, with 10 mm added all round. The margin is 2 mm, or half the gap when that is less: taller than 8 mm with a gap of 10, taller than 1 mm with a gap of 2 | The module cannot pass over it at focus height | Fixed. **Clear obstacles** removes it, and the Activity log says so when it adds one |

**These heights are machine heights, not heights above the work.** A red-dot map reads every point
from Z 100 and crosses the bed at that height. How much clears under the module there depends on
your bed's height and your **Module gap**: 88 mm on the first machine (focus at Z 22, a bare hood),
64 mm on one whose focus is at Z 37.7 with an air-assist nozzle.

### A red-dot routine is refused as too close

- **What:** "... is refused: it goes down to Z..., where the laser module's lowest point would be
  ... mm above the bed". Nothing has moved.
- **When:** before a red-dot measurement, a focus from the red dot, a red-dot map or the red dot's
  calibration, OctoBurn works out how far the module's lowest point would be above the bed at the
  routine's lowest height. It must clear the tallest thing that may stand on the bed by the
  **Hood clearance** (10 mm). The tallest thing is the **Tallest object** setting (60 mm). For the
  calibration it is flat paper, as its tick box says.
- **Why:** the heights were chosen on one machine. On another bed the same Z can bring the module
  down onto an object.
- **Change it:** the heights are fixed. If nothing as tall as **Tallest object** is on the bed,
  lower that setting to the height the message names. It does not know what is really on the bed:
  the setting is your word for it.

## The touchscreen

| What you see | The rule | Why | Change it |
|---|---|---|---|
| The touchscreen asks whether to accept a connection when I press **Read the touchscreen** | The first read asks the touchscreen for a session, and someone must accept it there within 90 seconds | The touchscreen gives its focus height and work origin only to a program it has accepted. The camera calibration needs no acceptance | Fixed. Accepted once, it is not asked again |
| The touchscreen leaves the page it was on for a few seconds at each read | A session shows the touchscreen's remote page. OctoBurn ends the session as soon as it has the answer | That is how the touchscreen shows any program that is connected to it | Fixed. Do not read while you are in the middle of something on the touchscreen |
| **Read the touchscreen** is refused during a job | Not while a routine, a print or a LightBurn job runs | The touchscreen changes page, and a job is no time to change what Luban will use | Fixed |
| "the touchscreen is busy with another connection" | The touchscreen holds one session at a time | Luban is connected, or a request still waits on its screen | Close Luban's connection |
| A focus 0.6 mm apart is called "They agree" | Within 1.0 mm | The touchscreen keeps its focus height in whole millimetres | Fixed |
| The camera row says the two differ by about 5 mm, and nothing was changed | The touchscreen's photo position is machine X, Y, Z as numbers. With its Quick Swap Kit setting on, the same numbers are a place 15 mm higher | A calibration made before the setting no longer fits the photo | **Push OctoBurn's camera calibration to the touchscreen**, or run the touchscreen's own camera calibration again |
| A file appears in the data folder at each push or restore | What the touchscreen held is saved first, the last 20 | The touchscreen keeps one calibration and no history | Fixed |
| Pressing **Restore** twice brings the pushed calibration back | A restore saves what it replaces, and the newest saved one is what Restore writes | So a restore can be undone | Fixed |
| OctoBurn never changes the touchscreen's focus height | Only the camera calibration can be written | The touchscreen as delivered takes nothing else from another program. Use **Touch Platform** on it | Fixed |

## The rotary

| What you see | The rule | Why | Change it |
|---|---|---|---|
| **Turn** raises the head first | To Z 160, or 10 mm above the highest point measured, never down | Above the chuck's jaws and the object while it turns | Fixed |
| The head travels above the object | 10 mm above the highest focus anywhere on it | A bent or off-centre object | Fixed |
| A move past the end of the measured body stops at its end | Beam-off moves only. A burn there is refused | Nothing beyond it was measured | Fixed |
| The object turns by itself during a measurement | To 0, 90, 180 and 270 degrees, and back to 0 | To measure how far off centre it runs | Fixed from the tab |
| The measured diameter replaces the one you typed | With a warning above 0.5 mm of difference | The measurement is what the burn will meet | Fixed |
| The measurement is marked stale | The housing was found more than 0.5 mm to the side of where it was | The rotary was moved | Fixed |
| The measurement is refused for 40 seconds after a home | OctoBurn checks which head the home was made with | With the home-made probe on the head, X homes about 12 mm differently | Fixed |
| After a power cycle the angles still fit | The angle the rotary stood at is remembered and added | The printer calls wherever it stands "0" when it starts | Fixed. Wrong if the chuck was turned by hand while off |

## My print was cancelled, or a line was not sent

More on each in [3D printing](PRINTING.md).

| What you see | The rule | Why | Change it |
|---|---|---|---|
| "Heating refused: a laser is fitted". The line is dropped and a running print cancelled | Any command that heats the nozzle or the bed, from a job, the terminal or OctoPrint's controls, while a laser is detected | A 3D print would drive the laser head round the bed | Fixed |
| "Heating refused: ThermalRunaway is off" | The same, with no laser detected, while OctoPrint's ThermalRunaway plugin is disabled | It was switched off for the laser. Heating without it is not safe | Fixed. **Get ready to 3D print** switches it back on |
| "Print cancelled: the bed mesh cannot be right" | At every print start with the print head: no mesh, a mesh the firmware filled in itself, one that spans more than 3 mm from lowest to highest point, or a fade height | The nozzle would print in the air or dig into the bed. Cancelled, not paused: nothing has run yet, and a pause script might move on the doubtful mesh | **When a print starts** (3D printing: the bed mesh): hold, warn, off |
| **Print anyway** stops working | It covers one print, started within 10 minutes | A later print should be checked again | Fixed |
| "Print cancelled: bed levelling is off" | Levelling is off after the job's own home, or the job moves without homing | The print would ignore the mesh | The same setting |
| "G-code stopped: harmful on this firmware" | With the print head: a fade height or `C` is cut out of `M420`. `G29`, `G1029 W` and `G27` are dropped | Each does something else on this firmware than on other printers | **Stop G-code that is harmful on this firmware** |
| `M600`, `M25` or `M76` in a job is not sent | `M600` starts OctoBurn's own filament pause, `M25` pauses in OctoPrint, `M76` is dropped. This is on even while the filament monitor is off | On this firmware they do not do what a slicer expects | The Filament card's settings |
| "Bed mesh put back for this print" | A stored mesh for the print's bed temperature is written at print start | A cold and a hot bed have different shapes | **Mesh for the bed temperature**: off as delivered |
| A print is cancelled because a laser height map is still in the printer | The printer's mesh is not your print mesh. Also when the printer does not say which head is fitted, or its mesh cannot be read: what cannot be checked is not printed on | The nozzle would follow the laser's map into the plate | Fixed |
| "Print cancelled: the bed mesh could not be checked" | The printer did not answer when the mesh was asked for, or the check itself failed inside OctoBurn | A check that did not happen is not a check that passed | **When a print starts**: with warn, you are warned and the print goes on. **Print anyway** covers one print |
| A print does not start while photos or a probe job run | It is held until the head is back up. A probe job is stopped | OctoPrint lets a job start while the printer looks idle | Fixed |
| `M420 S1` appears after every home | Only while a laser height map is loaded | In laser mode a home switches levelling off (seen 21 November 2026) | Fixed |

## The filament pause

All of these are settings on the Filament card (Printing pane), unless marked fixed.

| What you see | The number | Why |
|---|---|---|
| On a pause the head retracts, lifts and goes to the front left | 4 mm, 10 mm, X 0 Y 0 | So the nozzle does not sit on the part |
| The lift is shorter, or the park is skipped | The lift stays 1 mm under the top of the travel. A park position outside the travel is left out | The machine would stop short without a word (fixed) |
| The nozzle cools while waiting | To 150 C after 5 minutes | So the filament does not cook |
| The bed stays hot for as long as the pause lasts | No time limit | So the part stays stuck (fixed). Do not leave a paused print for hours |
| Resume is refused | The head is more than 0.05 mm from where it parked | It was moved, and the print would go on in the wrong place. A tick box overrides it |
| A filament move is reported as failed while it is still going | Any filament move over 180 seconds, a heat-up over 15 minutes | A stuck move must not hang the pause (fixed). Very slow load settings can run into it |

## The air purifier

The purifier runs by rules, mostly fixed, that were tuned on one enclosure with one air sensor.

| What you see | The rule | Why | Change it |
|---|---|---|---|
| It does not start with the burn | Only after 300 joules of laser energy (10 W at full power for 30 seconds), or at once when the sensor sees a lot of smoke | Marks on paper are not worth the filter | **Start energy**, **Smoke alarm** (Air purifier, under Advanced) |
| It never starts for my laser | The energy is counted from the module's watts by its name: 10W, 20W, 40W, 2W. Any other name counts as nothing | | Fixed |
| It changes gear | From the recent laser power: gear 2 above 4 W, gear 3 above 8 W. It never drops during a job | Sized on a 10 W module | Fixed |
| It runs on after the job | Until the air is "bearable": at least 60 seconds (180 after a heavy burn), at most 20 minutes, even if the air is still bad | Char keeps smoking for a few minutes. The filter is costly | **Run-on at least**, **Run-on at most**, **Bearable PM2.5** (under Advanced) |
| With no sensor it runs on a timer | From the energy burned: about 3 minutes after a small job, under 10 after a big one | A sensor that goes quiet must never mean "keep running" | Fixed |
| A pause of 30 seconds ends "the job" | 30 seconds without a burning move starts the run-on | | Fixed |
| The enclosure fan runs flat out | Whenever the purifier runs | On the first machine it blows into the purifier's hose. **If your enclosure fan blows into the room, switch this off** | **Run the enclosure fan at full speed with it** |
| It stops when the door opens | And stays off for that job | The smoke leaves by the door anyway | Fixed |
| It is switched off when OctoPrint starts or the printer disconnects | Also if you had switched it on by hand | A restart may have left it running | Fixed |
| A purifier command (`M1011`) every 10 minutes while idle | The filter's life is read | | **Run the purifier for laser jobs** off stops it. The 10 minutes are fixed |

## Settings and files that change by themselves

| What changes | When | Why |
|---|---|---|
| The material thickness the automatic flat mode uses | Each time you set flat mode with a thickness | It is "the last one used" |
| The selected laser module | When the printer names another | See [above](#the-selected-laser-module-changed) |
| **Smoke decay time** (Air purifier, under Advanced) | After each run-on with a sensor | Learnt from how fast the smoke fell |
| The rotary's housing numbers (Rotary) | After each complete rotary measurement | They are measured by that run |
| The place where the focus is taken as right (the bed slope's anchor) | Each **Use this focus** on a ladder burned with **Follow the bed slope** unticked, and **Go back to the previous focus** | The focus was proven where that ladder's line lies |
| Flat mode is withdrawn | When **Follow the bed slope** is ticked or unticked, or a new slope is stored while it is ticked | A mode keeps the slope it was set with: the next one is worked out again |
| The machine's travel | Recorded the first time it is read. Later only by **Confirm the machine's new travel** | To notice the quick-swap kit setting changing |
| X backlash 0.52 on an install from before the setting existed | Once, at the update | That install was burning with 0.52. New installs get 0 |
| A whole settings save is refused | One value in it is outside its range | A half-saved set of heights is worse than none |
| A copy named "replaced ..." in the stored meshes | Before a stored mesh is written over a levelled one that was stored nowhere. Only 5 such copies are kept | So nothing levelled is lost |

**The probe board address is not empty as delivered.** It holds the address of the home-made probe
this plugin began with. If you have no probe board, clear **Probe board address** (Probe board).
Until you do, the tab keeps asking a host that is not there, and 40 seconds after every home
OctoBurn asks the printer which head the home was made with and writes "Homed with the ... on the
head" in the Activity log. With the address empty it does neither.

## Numbers that came from one machine

These are in the code or in the settings as delivered, and were measured on the first machine (an
A350 with a 10W). Yours may differ. Where there is a setting, measure and set it.

| Number | Value | Setting? |
|---|---|---|
| Module gap (module's lowest point to the focus) | 10 mm: the bare 10W hood. 2 mm was measured with an air-assist nozzle | **Module gap** |
| X backlash | 0 as delivered (0.52 mm on the first machine, under 0.1 on another) | **X backlash** |
| Beam offset | 2, 0 | **Beam offset** |
| Work area | 320 x 350 mm: an A350. Not read from the machine | Fixed |
| The red dot's angle before it is calibrated | 31.4 degrees (28.7 on another module) | Replaced by the red dot's calibration |
| Where in the photo the red dot is looked for | One module's | Fixed |
| The head's shadow in close-up photos | One room's light | Partly: **Head shadow band** (under Advanced) |
| The rotary's housing: position, radius, height above the axis | One rotary on one A350 | Partly (Rotary). A run on a known diameter measures them again |
| Probe dimensions, waits and retries | The home-made probe | Fixed |
| Speed and acceleration limits used by surface mode | One A350's (`M503`, 7 December 2026) | Fixed |
| Purifier thresholds and gears | One enclosure, one sensor, a 10 W module | Partly (Air purifier, under Advanced) |
| Bed mesh "suspect" above | 3 mm from lowest to highest point | Fixed |
| Photo and reading heights (Z 100, 150, 170, 200, 290) | Machine heights chosen on an A350's 334 mm of travel. The red dot's are checked against your bed before each routine ([above](#a-red-dot-routine-is-refused-as-too-close)) | Some (Head camera and close-ups) |
