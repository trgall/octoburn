# 3D printing with OctoBurn installed

OctoBurn is a laser plugin, but swapping between the laser and the 3D print head causes two
problems for prints sent from OctoPrint. The **Printing** pane of the OctoBurn tab deals with
both:

1. **The bed mesh.** Fitting a laser erases the print bed's levelling.
2. **Filament run-out.** The printer does not pause an OctoPrint print when the filament ends.

The Printing pane is one of the tab's pages while a laser is fitted. With the print head fitted
the laser pages are hidden and it is shown by itself. Words you do not know are in the
[glossary](GLOSSARY.md).

## What has been tried, and what has not

Read this first. As of build 2026.12.07.2:

| Part | Status |
|---|---|
| **Read the mesh**, and showing a mesh as a map and in words, **with the laser head fitted** | **Tried on a real machine.** That is the only part |
| Everything else on this page, which all needs **the print head fitted**: Read the mesh with it, Save as, Put back, Compare against the printer, the check when a print starts, "Mesh for the bed temperature", the stopped G-code, the whole Filament card | **Not yet tried on a machine.** Tested only against recorded printer replies and a simulated printer |
| The optional patched firmware | Written and built. **Not yet installed on any machine** |

So treat the first use of each button as a test. Stand at the machine, and watch the first layer.
Nothing on the bed mesh part of the pane moves the head or heats anything. The Filament card moves
the head and changes the nozzle temperature, and only during a print you started.

---

## Part 1: the bed mesh

### Why the print mesh disappears

The Snapmaker 2.0 keeps one bed mesh: a small grid of heights that it adds to every move so that
the nozzle follows the bed. Levelling the bed at the touchscreen makes it.

On controller firmware 4.7.2, **when the printer starts with a laser or CNC head fitted it
overwrites every height in that mesh with 50.0 and saves that.** The levelled mesh is gone. A
power cycle does not bring it back: the placeholder is what was saved.

Back on the print head, the touchscreen asks for a new levelling. A print started from OctoPrint
is not asked anything. Its own `G28` switches levelling on with the flat placeholder. On an A350
with the quick-swap kit the bed is at about 23 mm when the touchscreen's "Quick Swap Kit" setting
is off, and at about 8 mm when it is on
([why](TROUBLESHOOTING.md#the-quick-swap-kit-setting-moves-the-machines-coordinates)). The nozzle
would then print about 27 mm or 42 mm above the bed. Those figures are worked out from the
numbers. They have not been tried.

![A stored 5 x 5 mesh drawn as a map with the tilt removed, and its summary in words](img/ui_printing_mesh.png)

### Read the mesh

**You press:** **Read the mesh**, on the card **Bed mesh in the printer**.

**What moves:** nothing. OctoBurn asks the printer for its mesh and which head is fitted. Nothing
is written.

**You should see** one of:

- A **levelled mesh**: a line with the difference between the highest and lowest point, and how
  flat the bed is once its tilt is taken out. The card below draws it.
- A **placeholder**: "... placeholder, not a levelled bed (...)". It is not drawn. With a laser
  fitted that is expected. Back on the print head, level the bed at the touchscreen, or put a
  stored mesh back.
- A **mesh that cannot be right**: a height outside 0 to 60 mm, or more than 3 mm between the
  lowest and the highest point of the whole mesh. Level the bed again.

The card may add "The kit looks fitted but the touchscreen setting is off: ...". It says so when
you have not yet answered **Quick-swap kit fitted** in the settings, the touchscreen's "Quick
Swap Kit" setting is off, and the levelled mesh reads far above the 9 mm of a machine without the
kit (about 23 mm). Put that right before you calibrate anything:
[the quick-swap kit setting](TROUBLESHOOTING.md#the-quick-swap-kit-setting-moves-the-machines-coordinates).

### The map

The second card draws the mesh you choose under **Show**: the printer's, or a stored one.

- The back of the bed is at the top, the front at the bottom, left and right as you stand in
  front of the machine.
- Blue cells are low, red cells are high, grey is in between. Each cell shows its height.
- **as measured** shows the heights as the printer holds them. **with the tilt removed** takes out
  the overall slope, so you see the bed's own shape.

Under the map, in words: which corner is high and by how much, how flat the bed is with the tilt
removed, and how much of the rest is a twist (two opposite corners high) or a bow (the middle high
or low). The grey line under that has every number.

### Store a mesh before you fit the laser

Do this with the **print head fitted and the bed freshly levelled**, before you swap to the laser.

**You press:** **Save as...**. Fill in:

- **Name**: for example "PEI, 60 C".
- **Plate or bed**: which plate, and which side. OctoBurn uses this label to keep meshes of
  different plates apart.
- **Levelled at**: the bed temperature the bed was levelled at. A bed changes shape as it heats,
  so a mesh made cold is not the bed at 60 C. If you levelled hot and the bed has cooled since,
  type the levelling temperature.
- **Notes**: anything you want to remember.

Then **Save**. **What happens:** OctoBurn reads the mesh from the printer and keeps a copy in OctoPrint, outside
the printer, with the temperatures of that moment, the head and the firmware version. A
placeholder is refused: "not saved: this is not a levelled bed".

Save one mesh for each plate and each bed temperature you print at.

**If you wrote a mesh down earlier.** Open **Add a mesh you wrote down earlier (the printer's reply
to M420 V)**, paste the printer's reply, give it a name, a plate and the bed temperature, and press
**Store this mesh**. Nothing is sent to the printer. This is for a mesh you copied from OctoPrint's
terminal before the laser went on.

### Put a stored mesh back

After laser work, with the **print head fitted again**:

**You press:** **Put back** in the row of the stored mesh. A question says what will be written.

**What moves:** nothing. OctoBurn switches levelling off, writes each height into the printer,
reads the whole mesh back and compares it, and switches levelling on. If any step fails it writes
back the mesh that was there before, and the message says whether that worked.

**You should see:** "Stored bed mesh "..." (...) written to the printer and read back: largest
difference 0.000 mm, levelling ON." and whether it was saved to the printer's flash.

**Caveats. Read them.**

- **This has not yet been checked against a real first layer.** A head that was taken off and put
  back may sit a little higher or lower than before. A stored mesh cannot know that. **Watch the
  first layer** after every Put back, with a hand near the stop button, and adjust the Z offset at
  the touchscreen if it is off. If in doubt, level at the touchscreen instead.
- **It is in the printer's memory only.** After a power cycle the printer has its old mesh again,
  and the check at the start of a print then stops the next print. The setting **Save to the
  printer's flash (M500) after a stored mesh is put back** makes it permanent, but that command
  also saves every other setting the printer holds in memory at that moment, and it has not been
  tried on enough machines. It is off unless you turn it on.
- Put back only works with the print head fitted, with no job running. With a laser fitted the
  card says "Put back needs the 3D print head".
- If the printer held a levelled mesh that is stored nowhere, OctoBurn keeps a copy of it first,
  named "replaced" with the date and time.
- A stored mesh belongs to the machine travel it was levelled in. If the touchscreen's "Quick
  Swap Kit" setting was changed since, every machine Z has moved by 15 mm: the mesh is not put
  back and not picked for a print's bed temperature. Level again and store the new mesh. See
  [the quick-swap kit setting](TROUBLESHOOTING.md#the-quick-swap-kit-setting-moves-the-machines-coordinates).

**Compare** shows one mesh minus another: a stored one against the one chosen under **Compare
with**, which can be the printer's (press **Read the mesh** first). It says how much of the
difference is the whole bed shifted or tilted, such as a head refitted at a slightly different
height, and how much is a change in the bed's shape.

Not built: starting a levelling from OctoPrint. Level at the touchscreen, then **Save as...**.

### The check when a print starts

With the print head fitted, OctoBurn looks at the mesh every time a print starts, before the first
line of the job is sent.

**What it stops:**

| The mesh is | Why it matters |
|---|---|
| A placeholder (one number everywhere) | The nozzle would print in the air, or into the bed |
| Absurd (a height outside 0 to 60 mm, or more than 3 mm between the lowest and the highest point of the whole mesh) | Not a bed |
| Levelled, but a fade height is set | On this firmware a fade shifts the first layers |
| Levelling still off after the job's own homing | The print would ignore the mesh |

**What you see:** the print is cancelled before its first move. A red box on the Printing pane
says "Print cancelled: the bed mesh cannot be right", why, and what to do. It also says whether a
heater was on, because it is OctoPrint's own cancel script that switches heaters off: check that
they went off.

**What you can do:**

- Level at the touchscreen, or **Put back** a stored mesh, and start the print again.
- **Print anyway (the next print only)** lets the next print through, once, if you start it
  within ten minutes. **Take that back** withdraws it. Use it only when you know the mesh is right
  and the check is wrong.

If the mesh cannot be read, or the check itself fails inside OctoBurn, the print is cancelled as
well ("Print cancelled: the bed mesh could not be checked"): a check that did not happen is not a
check that passed. With **Warn only** you get a warning instead and the print goes on.

With a laser or CNC head fitted the check does nothing.

### Its settings

In OctoPrint's **Settings**, **OctoBurn**, under **3D printing: the bed mesh**:

| Setting | Choices | What it does |
|---|---|---|
| **When a print starts** | **Hold** (as delivered): cancel the print if the bed mesh cannot be right. **Warn only, and print.** **Off**: do not look at the mesh | The check described above |
| **Mesh for the bed temperature**, with a "within ... C" box | **Off** (as delivered). **Ask**: cancel the print and say which stored mesh fits. **Load**: put the stored mesh back by itself, then print | At a print's start OctoBurn finds the job's bed temperature and looks for the stored mesh, for the same plate as the one last saved or put back, that is nearest in temperature (within 10 C unless you change the box). It is off as delivered, for the reason under Put back: not yet checked against a first layer. **Load writes to the printer without asking.** |
| **Save to the printer's flash (M500) after a stored mesh is put back** | off as delivered | See the caveats under Put back |
| **Stop G-code that is harmful on this firmware** | on as delivered | The next section |

### G-code that is stopped, and why

Start G-code written for other printers often contains bed-levelling commands. On the Snapmaker
2.0 some of them do damage, because its mesh holds absolute heights (about 23 mm on a kit bed
with the touchscreen's kit setting off, about 8 mm with it on), not small corrections. With the print head fitted, or while OctoBurn does not yet know which head is fitted,
these lines are not sent, whether they come from a job or from the terminal. A notice says which
line was stopped and why.

| Line | What it would do |
|---|---|
| `M420 Z` with a number above 0 | Set a fade height. The first layers move: at a 0.2 mm layer with a 10 mm fade by an estimated 0.46 mm for a bed at 23 mm, 0.16 mm for one at 8 mm |
| `M420 C` | Subtract the middle of the mesh, which is about the bed's whole height, from every point |
| `G29` without `W` | Ordinary bed probing. On this firmware it throws the Snapmaker's levelled mesh away |
| `G1029 W` | Move the nozzle to absolute Z 13, which can be below the bed's surface (a bed on the quick-swap kit reads about 23 with the kit setting off) |
| `G27` | Park at a position outside the machine's travel |

From an `M420` line only the `Z` or `C` word is cut out: the rest, such as `M420 S1`, is sent.
`M420 S`, `M420 V`, `M420 Z0` (or a negative `Z`: the firmware takes both as fade off), `G29 W` and the other forms of `G1029` are not touched. If your
slicer's start G-code has one of these lines, take it out there. Then no notice appears.

### A laser height map left in the printer

A different case: you used OctoBurn's own **height map** for laser work (Surface pane, **Load into
the printer**) and then fitted the print head without pressing **Restore print mesh**. The tab
shows a red card, **Not ready to 3D print**, with a button **Get ready to 3D print** that puts the
printer's mesh back and switches the ThermalRunaway plugin on again. Heating is refused until it
is done. What it puts back is what the printer held when the map was loaded: with a laser fitted
that was the placeholder, so level or **Put back** afterwards.

A print started while the map is still marked as loaded is cancelled unless the printer says a
laser is fitted, or its mesh is read and is the print mesh again. If the printer does not answer
either question, the print is cancelled too, and the message says what could not be read.

---

## Part 2: filament

![The Filament card with a laser fitted: every button is off and says why, then the run-out monitor and its settings](img/ui_printing_filament.png)

### What the printer does, and does not do, over USB

The Snapmaker's firmware looks at the print head's filament sensor **only for jobs started at the
touchscreen**. For a print sent from OctoPrint over USB it does nothing when the filament ends: no
pause, no message. The nozzle goes on printing air.

The sensor can still be read from OctoPrint. OctoBurn's **run-out monitor** reads it during a
print and pauses the print when the filament ends. **It is off until you switch it on**, because
three things about your machine have to be measured first.

### Before you switch it on: three things to measure

All with the **print head fitted**. The card lists them and marks each one as done.

1. **Which word means "empty".** The sensor answers with one of two words, `open` or `TRIGGERED`.
   From the firmware's source `TRIGGERED` should mean "no filament", but nobody has yet seen that
   on a real print head. Load filament, then press **Filament is loaded now**. OctoBurn saves the
   word the sensor gives at that moment as "loaded". The monitor cannot be switched on before
   this. **Read the sensor now** shows the word at any time: pull the filament out and press it
   again to see it change.
2. **What a reading costs.** Each reading is a question to the printer with a 13-line answer, and
   one user has reported that reading during a print made it stutter. Press **Time 20 readings**
   while nothing prints. Then make a short test print with the monitor on, and watch and listen.
   If it stutters, raise **Read the sensor every ... s** under Settings on the card.
3. **How long the filament path is.** With marked filament or a ruler, measure from the sensor to
   the drive gear and from the drive gear to the nozzle. Under **Settings** on the card, type the
   **Load** and **Unload** lengths and tick **I have measured the load and unload lengths on this
   machine**, then **Save these settings**. Load and Unload stay off until then. The lengths that
   are filled in are starting values, not measurements of any machine.

Also, once, with the door shut: jog the head by hand to the park position (X 0, Y 0 unless you
change it) and see that nothing is in the way.

Then press **Switch the monitor on**.

### What happens when the filament runs out

In plain words, in order:

1. **Detect.** During a print OctoBurn reads the sensor every 5 seconds. Two "empty" readings in a
   row count as a run-out. One "empty" between two "loaded" is ignored. If the sensor reads "empty"
   from the very first reading of a print, OctoBurn only warns: the word may be set the wrong way
   round.
2. **Pause.** OctoBurn asks OctoPrint to pause the print and waits for the moves already sent to
   finish.
3. **Retract and lift.** The filament is pulled back 4 mm (only if the nozzle is at 170 C or
   more). **The head lifts 10 mm**, kept 1 mm below the top of the Z travel.
4. **Park.** **The head moves to the park position**, X 0, Y 0. The move is refused if that
   position is outside the printer's travel limits.
5. **Wait.** The bed keeps its temperature, so the part stays stuck. After 5 minutes the nozzle is
   lowered to a **standby** temperature of 150 C, so the filament in it does not cook. The standby
   is never above the print's own nozzle temperature.
6. **You change the filament.** On the card:
   - **Unload** heats the nozzle back to the print's temperature, pushes 5 mm, then pulls the
     filament out. After a run-out there is often only a short piece left and nothing to pull:
     then push the new filament in behind it and use Load.
   - **Load** heats the nozzle and pushes the new filament to it.
   - **Purge** pushes 10 mm through. Press it again until the colour is clean. Wipe the nozzle.

   The head does not move for these. None of them works below 170 C.
7. **Resume**, on the card. OctoBurn reads the sensor and refuses while it reads "empty". It reads
   the head's position and refuses if the head is not where it was parked. It reheats the nozzle.
   Then **the head goes up to the parked height, across to above the print, and down** to where it
   stopped, the filament is pushed back, and the print carries on.

**Change filament** on the card starts the same pause at any time during a print, for a colour
change.

Two tick boxes appear during a pause, for when a check is wrong:

- **Resume although the sensor reads empty**: for a sensor that is wrong while filament is loaded.
  The monitor then stays quiet until the sensor has read "loaded" again.
- **The head was moved by hand during the pause (jogged, not homed)**: the head then goes up to
  the parked height first, then across and down.

If you **cancel** during the pause, the heaters are switched off and the head stays parked. Nothing
travels over the part.

### OctoPrint's own Resume button, and its pause and resume scripts

- **OctoPrint's own Resume.** A plugin cannot stop you pressing it. If you do, the head still goes
  back the safe way (up, across, down) and the nozzle is reheated first. What is skipped is the two
  checks: the sensor and the head's position. If the sensor still reads "empty", the print pauses
  again a few readings later. **Use the card's Resume.**
- **OctoPrint's GCODE scripts.** OctoPrint has its own scripts "After print job is paused" and
  "Before print job is resumed" (Settings, GCODE Scripts). If either is not empty it runs as well
  as OctoBurn's moves, and the two may fight: a script that parks the head would move it a second
  time. OctoBurn does not edit your scripts. The card tells you when one is not empty: "OctoPrint's
  own GCODE script ... is not empty and would run as well as the moves made here." Empty them
  while you use the monitor.

### `M600`, `M25` and `M76` in a job

On this firmware these three commands are meant for touchscreen jobs. `M600` in particular is not
a filament change: it only makes the firmware believe the filament has run out. With the print
head fitted, OctoBurn does not send them from a job:

- `M600` starts the filament change described above.
- `M25` pauses the print in OctoPrint.
- `M76` is dropped.

Each gives one notice per job. Lines you type in the terminal are not touched. A tick box under
Settings on the card switches this off.

### Using the touchscreen's Load and Unload during the pause

The touchscreen shows "idle" during an OctoPrint print and accepts its own filament buttons at any
time. So you can probably load and unload there while the print waits. **This has not been tried
on a machine.**

If you do: press **Resume** on the card afterwards. It puts the extruder's position value back and
checks where the head is. **Do not home or jog from the touchscreen during the pause.** If the
machine was homed or its origin changed, cancel the print.

### The risks

- **A blob and a weak layer where the print waited.** The head stops wherever the moves already
  sent end, possibly in the middle of a wall. The shorter the wait, the better the layer bonds.
- **A hot nozzle standing still** oozes, can clog, and cooks the filament. The standby temperature
  and a purge before you resume reduce that.
- **Too late.** If readings are too far apart for a fast print, the end of the filament passes the
  nozzle before the pause, and the print has a gap. At a high flow rate, two readings 5 seconds
  apart use up to 42 mm of filament.
- **Two sets of hands.** The touchscreen accepts jog, home, heat and filament actions during an
  OctoPrint print. OctoBurn checks the head's position before the card's Resume, but it cannot
  stop anyone pressing things.
- **Lost steps cannot be seen.** Nothing is homed during the pause, so the head comes back exactly,
  unless it was pushed hard enough to lose steps.
- **A different material.** Resume goes back to the print's own nozzle temperature. Set another
  temperature by hand after the resume.
- **OctoPrint restarts during the pause.** The nozzle is sent to standby as OctoPrint stops. The
  pause is forgotten, and the print has to be cancelled.
- **Dual extruder heads** are not handled. Only the first extruder's sensor is used.

### Settings on the card

Open **Settings** at the foot of the Filament card. Every field shows its allowed range. **Save
these settings** moves nothing, and each value is checked again before it is used.

| Field | As delivered |
|---|---|
| Retract | 4 mm at 1800 mm/min |
| Lift | 10 mm at 600 mm/min |
| Park at | X 0, Y 0, at 6000 mm/min |
| Nozzle standby | 150 C after 5 minutes of waiting (0 switches it off) |
| Unload | 80 mm at 1500 mm/min |
| Load | 60 mm at 300 mm/min |
| Purge | 10 mm at 150 mm/min |
| No filament move below | 170 C |
| Read the sensor every | 5 s, run-out after 2 "empty" readings in a row |
| M119 word that means "empty" | `TRIGGERED`, until "Filament is loaded now" sets it |
| Never send a job's M600, M25 or M76 ... | on |

The README has the exact G-code OctoBurn sends at the pause and at the resume:
[3D printing: filament](../README.md#3d-printing-filament).

### The optional patched firmware

There is an optional patched controller firmware that announces a filament change on the USB link
by itself, so that OctoBurn does not have to ask every few seconds. OctoBurn works without it.
**It has not yet been installed on any machine.** If you are thinking about it, read
[`firmware/README.md`](firmware/README.md) first: it says what is changed, how to install it, how
to go back, and what is still to be confirmed.

---

## When something goes wrong

Messages from this pane are listed in [troubleshooting](TROUBLESHOOTING.md#3d-printing-the-bed-mesh).
