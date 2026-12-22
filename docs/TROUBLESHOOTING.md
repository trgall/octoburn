# OctoBurn troubleshooting

What you see, why, and what to do. Messages are quoted as build 2026.12.07.2 writes them, with
"..." for a number or a name, so you can search this page for a few words of yours. An older build
may word them differently.

**First, always:** open the **Activity log** at the foot of the tab: what OctoBurn did and why it
refused something. To report a problem, quote it and the "OctoBurn fork build ..." line under it.

Other pages: [install](INSTALL.md), [first-time setup](FIRST_SETUP.md), [calibration](CALIBRATION.md),
[3D printing](PRINTING.md), [glossary](GLOSSARY.md), [user guide](USER_GUIDE.md).
When OctoBurn did something by itself and you want the reason: [why does it do that?](WHY_IT_DOES_THAT.md)

Contents:

- [The page itself](#the-page-itself)
- [The head is not detected, or the wrong one](#the-head-is-not-detected-or-the-wrong-one)
- [LightBurn cannot connect](#lightburn-cannot-connect)
- [A mode cannot be set](#a-mode-cannot-be-set)
- [The touchscreen's work origin](#the-touchscreens-work-origin)
- [The quick-swap kit setting moves the machine's coordinates](#the-quick-swap-kit-setting-moves-the-machines-coordinates)
- [The laser cannot be armed](#the-laser-cannot-be-armed)
- [LightBurn's job is refused](#lightburns-job-is-refused)
- [The Alarm bar](#the-alarm-bar)
- [The door](#the-door)
- [The camera: overview and close-ups](#the-camera-overview-and-close-ups)
- [A close-up is refused](#a-close-up-is-refused)
- [Camera calibration](#camera-calibration)
- [The red dot](#the-red-dot)
- [Sheet markers](#sheet-markers)
- [3D printing: the bed mesh](#3d-printing-the-bed-mesh)
- [3D printing: filament](#3d-printing-filament)
- [Settings](#settings)
- [Stored files](#stored-files)
- [The probe and the rotary](#the-probe-and-the-rotary)

## The page itself

| What you see | Cause | What to do |
|---|---|---|
| A bar "**Status unknown.** OctoPrint has not answered for more than 10 seconds, so what this page shows may be out of date: the laser may be armed." | The browser has lost OctoPrint: the network, a sleeping computer, or OctoPrint restarting | Treat the laser as armed until the bar goes. Check that OctoPrint is running and reachable. The page keeps asking by itself |
| There is no OctoBurn tab | It may be in the menu at the right end of OctoPrint's tab bar. Or the plugin did not load | Look in that menu. Then Settings, Plugin Manager: is OctoBurn listed and enabled? |
| The foot of the tab has no "OctoBurn fork build ..." line | You have the original project's build, or an old build of this fork | [Install this fork](INSTALL.md#install-this-fork) |
| Buttons are grey and nothing says why | You are not logged in to OctoPrint, or your user does not have OctoBurn's permission to act | Log in. An administrator can give the permission in OctoPrint's Access Control |
| The tab looks unchanged after an update | The browser kept the old page | Reload the page (Ctrl+F5, or Cmd+Shift+R) |

## The head is not detected, or the wrong one

Press **Detect** first. It asks the printer what is fitted and moves nothing.

| What you see | Cause | What to do |
|---|---|---|
| Ready list: "No laser is fitted (or not detected yet)." | OctoBurn has not asked yet, or the printer reports another head | Press **Detect**. Check the laser's cable. The printer only notices a new head after a power cycle |
| A card "**No laser fitted**" ending "Heating and 3D prints are allowed, so the laser tools are hidden." | The print head (or no head) is fitted | This is right for 3D printing. Only the Printing pane is shown |
| Head chip "10W, not clipped on". Ready list: "The 10W is not clipped onto the head (code 0x4): it will not fire. Seat it, then press Detect." | The laser module is not clipped onto the head, or lies on its side | Seat it, then press **Detect** |
| "The 10W is too hot (code 0x2): it will not fire." Or "the laser module will not fire: it is too hot (... C). Let it cool, then press Detect (code 0x2)" | The module is too hot | Let it cool, then **Detect** |
| Head chip "10W, will not fire", or "... reports a fault (code 0x...)" | The module reports another fault | Reseat the module and its cable. Power-cycle the printer |
| "OctoPrint has the ... selected but the printer has the ... plugged in (M1006)" | The module picked in OctoBurn is not the one fitted | Press **Detect**. If a list is shown on the Calibrate pane, pick the right module |
| "the printer says the ... toolhead is fitted, not a laser (M1006)" | A mode was asked for with no laser | Fit the laser and power-cycle |
| "the printer did not say which toolhead is fitted (M1006)" | The printer did not answer | Is it connected in OctoPrint, and not busy? Try again |
| A yellow bar "ThermalRunaway is on. With the laser fitted the bed reads about -14 C, and it would stop the printer." | The ThermalRunaway plugin is enabled | Press **Set up for the laser**, then restart OctoPrint |
| A red card "**Not ready to 3D print**" | The print head is on, but a laser height map is still loaded or ThermalRunaway is still off | Press **Get ready to 3D print** |
| A notice "**Heating refused: a laser is fitted**" and a print was cancelled | A print or a heat command was sent with a laser fitted | Fit the print head and power-cycle before printing |
| A notice "**Heating refused: ThermalRunaway is off**" | The print head is on, but ThermalRunaway is still off from laser work | Press **Get ready to 3D print** |

## LightBurn cannot connect

| What you see | Cause | What to do |
|---|---|---|
| Burn pane: "The LightBurn bridge is off in the settings." Or "the LightBurn link is switched off: turn on "Answer as a GRBL laser for LightBurn" in OctoBurn's settings (LightBurn bridge) and restart OctoPrint" | The link is switched off, or OctoPrint was not restarted after you switched it on | Settings, OctoBurn, LightBurn bridge: tick **Answer as a GRBL laser for LightBurn**. Save. **Restart OctoPrint** |
| LightBurn connects and is dropped at once. OctoPrint's log file (`octoprint.log`) has "LightBurn bridge: refused ... (not in bridge_allow)" | The LightBurn computer's address is not under **Allowed addresses** | Add its IPv4 address there, save, restart OctoPrint. If the computer's address changes from day to day, give it a fixed one in your router |
| The same, and the refused address is not your LightBurn computer's | OctoPrint runs in Docker behind a proxy, so every connection seems to come from one gateway address | Allow that gateway address, and restrict the port with the host's firewall instead |
| `octoprint.log`: "LightBurn bridge: refused ... (... is connected)" | Another computer is already connected. Only one LightBurn at a time | Disconnect the other one |
| `octoprint.log`: "LightBurn bridge: refused ... (its old connection has not closed yet)" | LightBurn reconnected while its old connection was still being stopped | Wait 20 seconds and connect again |
| `octoprint.log`: "LightBurn bridge: cannot listen on port ..." | Another program uses that port | Choose another **TCP port**, restart OctoPrint, and set the same port in LightBurn |
| LightBurn says it cannot reach the device, and OctoPrint logs nothing | The network: wrong address, wrong port, or a firewall between the two computers. In Docker, the port is not published | Check the address and port in LightBurn's device. Publish the port in your Docker setup. Allow it through the firewall for the LightBurn computer only |
| Activity log: "LightBurn connected again from ...: its old connection is closed first (stopped, laser off)." | LightBurn reconnected, for example after its computer slept | Nothing. Arm again if you were armed |
| Activity log: "LightBurn disconnected (...): stopped, laser off, and the laser disarmed: arm it again when LightBurn is back." | The connection ended while the laser was armed | Reconnect LightBurn, arm again, start the job from the beginning |
| LightBurn moves the head, but the boxes of its "Get Position" stay at 0 | **A known problem, not solved.** The cause is not known | None yet. LightBurn's status line shows the right position, and jogs, Frame and jobs work |

A LightBurn computer that sleeps or drops off the network is noticed after about 25 seconds. The
laser is switched off sooner than that: it goes off as soon as the moves already sent run out.

## A mode cannot be set

The **Ready to burn** list says "The mode cannot be set: ..." followed by one of these, or the
message appears under the mode buttons.

| What you see | Cause | What to do |
|---|---|---|
| "Flat mode is set automatically once the printer has been homed (G28) since it connected." | Not homed since OctoPrint connected. Only a home of all three axes counts: a `G28 Z` or a `G28 X Y` does not | Send `G28` from OctoPrint's Terminal tab. **The head moves:** Z up, then X and Y to the home corner |
| "the printer has a work origin set (a work offset of X... Y... Z...; the touchscreen often leaves one): home the machine from OctoPrint (G28) to clear it, then try again" | A work origin is active | See [the touchscreen's work origin](#the-touchscreens-work-origin) |
| "a work origin survived an automatic home (X... Y... Z...): clear it at the touchscreen" | "Home by itself" homed once and the origin is still there | Remove the work origin at the touchscreen |
| "Homing automatically after connecting once it can: ..." | "Home by itself" is on and waits for the reason given: the door open or not read yet, the rotary plugged in, a routine running | Put that right. With the rotary plugged in the head never homes by itself: send `G28` yourself |
| "Off was pressed: pick a mode (press Flat mode) before LightBurn can move the head. Nothing sets it by itself until then, also after OctoPrint restarts." | You pressed **Off**. It stays off across a restart | Press **Flat mode** or **Rotary mode** |
| "No mode set: press Flat mode." | "Set the mode by itself" is off | Press the mode button |
| "the 10W focus offset is not set" | No focus offset for that module | Calibrate pane, **Focus offset**. Without the probe: type 0 at "Or type it" ([first-time setup](FIRST_SETUP.md#step-3-tell-octoburn-where-the-laser-is-in-focus-on-the-bare-bed)) |
| "the bed's focus is not known yet: set the Bed height (Settings > OctoBurn > The bed and the laser module) and the 10W's focus offset (Calibrate tab, Focus offset), or load a height map" (with the fitted module's name in place of 10W) | No bed height, or no focus offset for the fitted module | The same step of first-time setup. With the 2W infrared fitted, flat mode uses the 2W's own focus offset, so it needs one too |
| "the ... beam offset (dx, dy) is not measured: the bridge cannot put its beam where the probe measured" | That module has no dx, dy in the **Modules** setting | Without the probe, enter 0, 0 for it, as in `10W = , 0, 0`. With the probe, measure it (README, "The probe XY offset, for each module") |
| "the rotary module is attached (M114 reports B): take it off the bed for a flat job, or pick rotary" / "the printer does not report the rotary module (no B in M114): plug it in and power-cycle, or pick flat" | The mode does not match whether the rotary is plugged in | As it says |
| "the rotary is plugged in but its measurement is stale: measure the object on the Rotary tab" (or "missing") | Rotary mode needs a current measurement of the object | Rotary pane: **Measure again**, or **Measure a new object** |
| "no Probe here result: probe the top of the work first" / "the last Probe here is too old: probe the top of the work again" | Focus "From the last Probe here" needs a touch less than an hour old | Probe again, or choose "On the bed, or on material" |
| "... (1 mm under the bare bed's focus Z...; the top is the Z limit)" | A focus below the bed, or above the Z travel | Check the material thickness you typed, the bed height and **What is on the bed** |
| "a red-dot map of an object is loaded, so the bed's focus is not known here: press Back to the bed map, or focus from Probe here or the red dot" | An object's height map is loaded in the printer | Surface pane: **Back to the bed map**, or **Restore print mesh** |
| "the top of the machine's Z travel is not known: the printer's answer to M211 names no Z limit, and OctoBurn has none on record" | The printer did not say where its Z travel ends, now or earlier. OctoBurn does not assume a height for it | Press **Detect** and try again. A Snapmaker 2.0 names the limit in every `M211` answer: send `M211` in the Terminal tab and look for `Max: ... Z...` |
| "the height map was not loaded: \"Follow the bed slope\" is ticked ..." | A height map loaded into the printer and the bed slope would both lift the head: the slope would be counted twice | Untick **Follow the bed slope in Flat mode** (Calibrate pane, Bed slope), then load the map |
| "\"Follow the bed slope\" is switched on, but no bed slope is stored ..." / "... but the bed slope was measured when the machine's travel ended at ..." / "the place the focus was set at (...) is outside the work area ..." / "following the bed slope (...), the focus would be ... mm lower at LightBurn X... Y... than where it was set ..." / "following the bed slope (...), the focus would be Z... ..." | **Follow the bed slope in Flat mode** is ticked (Calibrate pane, Bed slope) and the stored slope cannot be used, or it would take the head past a limit somewhere in the work area. Flat mode is not set flat in silence | Measure the bed slope again, or untick the box: [the bed slope](CALIBRATION.md#when-flat-mode-refuses-a-slope) |
| "cannot read the soft endstop limits (M211)" / "the printer is busy with a job" / "a probe job is running" | The printer did not answer in time, or something else is running | Wait for it (or stop it) and try again |
| "the machine's travel now ends at Y... Z...; the bed height and calibrations were set when it ended at Y... Z... ..." | The machine's travel changed since the heights were set, usually because the touchscreen's "Quick Swap Kit" setting was changed | See [the quick-swap kit setting](#the-quick-swap-kit-setting-moves-the-machines-coordinates) |

After you change any setting under **LightBurn bridge** (beam offset, X backlash, segment
length), set the mode again: press **Off**, then the mode button. The mode keeps the values it was
set with.

## The touchscreen's work origin

OctoBurn works in machine coordinates and refuses a mode, a photo or a close-up while a work
origin is active. The touchscreen sets one when you set an origin there, and puts it back after
its own Home. To clear it, send `G28` from OctoPrint's Terminal tab (**the head moves:** Z up, then
X and Y to the home corner), and do not home from the touchscreen afterwards. With "Home by itself
after connecting, and to clear a work origin" ticked in the settings, OctoBurn sends that `G28`
once by itself. If the origin survives it, remove it at the touchscreen.

## The quick-swap kit setting moves the machine's coordinates

The touchscreen has a setting called "Quick Swap Kit". When it is on, the printer takes 15 mm off
the end of its Y travel and off the top of its Z travel. The printer homes to those ends and
counts every other point back from them. So switching the setting on or off renumbers every point
of the machine by 15 mm in machine Y and in machine Z. X does not change.

OctoBurn stores machine Y and Z values: the bed height, the beam offset Y, where the overview
photo is taken from, the camera calibration, the red-dot calibration, stored bed meshes and
height maps. After the setting is changed, every one of them is 15 mm off. **If the setting was
switched off after they were set, the head would go 15 mm too low, into the work or the bed.**
The usual way into this: the kit is fitted, the machine is calibrated, and only later is the
setting switched on at the touchscreen.

**Set the touchscreen's "Quick Swap Kit" setting to match what is fitted before you calibrate
anything, and then leave it alone.**

### How to see how it is set

Send these from OctoPrint's Terminal tab. Both only report: nothing moves.

| Send | With the setting off | With the setting on |
|---|---|---|
| `M211` | `Max: X326 Y347 Z334` (an A350 with a laser) | `Max: X326 Y332 Z319` |
| `M1005` | no line that starts `kits:` | a line `kits: quick_change_kit` |

The bracing kit is named on the same `kits:` line, as `reinforcement_kit`.

OctoBurn reads both when OctoPrint connects and when you press **Detect**, and reads the travel
again whenever a mode is set, before each camera or red-dot routine and before each arm. The
touchscreen's setting takes effect at once, without a restart, and leaves the machine unhomed. A
mode that was set before the change still holds the old numbers until one of those readings: after
changing the setting, home from OctoPrint (`G28`) and press **Detect** before LightBurn moves the
head. The settings page shows what the stored heights belong to: "Machine
travel when the heights were set: Y... Z..." (group "The bed and the laser module").

### What OctoBurn does when the travel has changed

OctoBurn records the machine's travel (Y max and Z max) the first time it reads it. When the
machine later reports a travel that differs by more than 0.5 mm, OctoBurn changes no height
itself. It stops using them:

| What you see | Cause | What to do |
|---|---|---|
| A notice "**The machine's coordinates have moved**", and one line on the tab: "The machine's travel now ends at Y... Z...; the bed height and calibrations were set when it ended at Y... Z... (was the quick-swap kit setting changed on the touchscreen?). Heights stored before the change are ... mm off. Re-set them, then confirm the new travel in OctoBurn's settings (The bed and the laser module, Confirm the machine's new travel)." | The travel is not the one the heights were set in | If the setting was changed by mistake, change it back, home from OctoPrint (`G28`) and press **Detect**: the line goes. If the new setting is the right one, [set the heights again](#what-to-set-again-and-in-what-order) |
| A mode that was set is withdrawn, and the laser is disarmed | The same | The same |
| The same message when you press a button: Flat mode, surface mode, a close-up, **Find sheet markers**, a red-dot reading or calibration, the calibration photos, **Overview**, **Put back** | Every routine that uses a stored height is refused until the travel is confirmed | The same |
| "... when the machine's travel ended at Y... Z..., and it now ends at Y... Z... (was the quick-swap kit setting changed on the touchscreen?): its heights are ... mm off. ..." | One stored thing (a camera calibration, a red-dot calibration, a stored mesh) was made in another travel than the machine's. Each made from now on carries the travel it was made in | Make that one again: calibrate again, or level the bed and store the new mesh. A stored mesh from another travel is not put back, and not picked by itself for a print |

### What to set again, and in what order

First decide how the touchscreen's setting is to stay, set it, home from OctoPrint (`G28`) and
press **Detect**. Then, with nothing on the bed that the head could reach:

1. **Bed height** (Settings > OctoBurn > The bed and the laser module). Find it again as in
   [first-time setup, step 3](FIRST_SETUP.md#step-3-tell-octoburn-where-the-laser-is-in-focus-on-the-bare-bed).
   It should come out 15 mm lower than before if the setting was switched on, and 15 mm higher if
   it was switched off. If it does not, stop and find out why before anything else.
2. **Beam offset**, the Y value (Settings > OctoBurn > LightBurn bridge):
   [first-time setup, step 4](FIRST_SETUP.md#step-4-check-where-lightburns-0-0-is). X stays.
3. **Overview photo from**, the Y and Z values (Settings > OctoBurn > Head camera and close-ups
   (10W); for API users `headcam_y` and `headcam_z`).
4. Press **Confirm the machine's new travel** on the settings page (group "The bed and the laser
   module") and answer OK. It is refused while a job or a routine runs or the laser is armed.
   This tells OctoBurn that the three values above are now in the machine's new numbers, so
   Flat mode and the calibration photos work again. It changes no height. The camera calibration,
   the red-dot calibration, the bed slope, stored meshes and height maps made with the old travel
   are marked with it, and each stays refused until the next four steps have made it again.
5. **The camera calibration**, from the board photos on: [CALIBRATION.md](CALIBRATION.md).
6. **The red dot**: [first-time setup, step 10](FIRST_SETUP.md#step-10-calibrate-the-red-dot).
7. **The bed slope**, if Flat mode follows one: measure it again
   ([CALIBRATION.md](CALIBRATION.md#bed-slope-keeping-a-large-job-in-focus)). Until then Flat mode is
   refused while **Follow the bed slope in Flat mode** is ticked.
8. **Stored bed meshes and height maps** cannot be moved. Level the bed again and store the new
   mesh ([PRINTING.md](PRINTING.md#store-a-mesh-before-you-fit-the-laser)), delete the old ones,
   and make height maps again.

Then set the mode again and do a dry run high above the bed before the first burn.

For API users: step 4 is the command `frame_accept` with `confirm: true`. The status carries the
state as `frame` (what is recorded, what the machine reports, whether they differ, and the
message).

### The question "Quick-swap kit fitted", and its warning

OctoBurn cannot sense whether the kit is on the machine. It asks once: **Quick-swap kit fitted**
(not answered, yes or no) on the settings page, group "The bed and the laser module", and as a
step of the **Setup** pane's Minimum level: "Is the quick-swap kit fitted? The touchscreen must
say the same."

| What you see | Cause | What to do |
|---|---|---|
| "The quick-swap kit is fitted (your answer in OctoBurn's settings), but the touchscreen's Quick Swap Kit setting is off: switch 'Quick Swap Kit' on at the touchscreen BEFORE calibrating anything. The machine's Y and Z numbers move by 15 mm when you do, so heights set before must be set again." | Your answer and the touchscreen disagree | Switch the setting on at the touchscreen now, before any calibration. If heights were already set, [set them again](#what-to-set-again-and-in-what-order) |
| "The quick-swap kit is not fitted (your answer in OctoBurn's settings), but the touchscreen's Quick Swap Kit setting is on: ..." | The same, the other way round | Switch the setting off at the touchscreen, or correct the answer if the kit is fitted |
| "The kit looks fitted but the touchscreen setting is off: the levelled print mesh reads Z... on average, far above the 9 a bed without the kit reads. Answer "Quick-swap kit fitted" in OctoBurn's settings (The bed and the laser module)." | The question is not answered, the touchscreen's setting is off, and a levelled print mesh reads like a bed on the kit (about 23 mm; without the kit about 9) | Answer the question. If the kit is fitted, switch the setting on at the touchscreen before you calibrate |
| "... is not started: ... To go on anyway, send kit_mismatch_ok: true (the heights it stores are in the machine's numbers as they are now)" | The answer and the touchscreen disagree, and you started something that stores machine heights: the camera's board photos, the red-dot calibration, saving a named mesh, or setting the bed height from a probe result | Make the answer and the touchscreen agree first. Whatever is calibrated before that has to be done again after the setting is changed |

A disagreement does not stop a burn by itself. For API users, a request that carries
`kit_mismatch_ok: true` starts the calibration anyway. The status carries the state as `kit` (the
touchscreen's setting as read, your answer, whether they disagree, and why).

## The laser cannot be armed

The **Arm the laser** button is grey, and the line under it says why.

| The line says | What to do |
|---|---|
| "Pick a mode first." | Press **Flat mode** or **Rotary mode** |
| "The enclosure door is open." Or the message "the enclosure door is open: shut it before the laser is armed" | Shut the door |
| "No laser is fitted." | See [the head is not detected](#the-head-is-not-detected-or-the-wrong-one) |
| "The laser will not fire: it is not clipped onto the head (code 0x4)." | Clip the module on, then **Detect** |
| "The printer is not connected, or busy." | Connect it in OctoPrint. Wait for a print or a job to end |
| "The LightBurn bridge is off in the settings." | See [LightBurn cannot connect](#lightburn-cannot-connect) |
| "A job is running." | Wait for the routine to finish, or press **Stop** |
| "You do not have permission to arm the laser." | Log in as a user with OctoBurn's permission to act |

The arm is withdrawn when the door opens, LightBurn or the printer disconnects, you press **Off**,
**What is on the bed** changes, a close-up, calibration, marker search or probe job starts, or the
arm time runs out. The Activity log says which.

"The laser was NOT disarmed: ..." in a red notice: the Disarm click did not reach OctoPrint. Press
it again. If it still fails, open the door or switch the printer off.

## LightBurn's job is refused

LightBurn shows these in its console, and they are in the Activity log. Most of them also raise
the [Alarm bar](#the-alarm-bar).

| Message | Cause | What to do |
|---|---|---|
| "pick rotary or flat in OctoPrint first (OctoBurn tab, ..." | No mode is set | Set a mode |
| "the laser is not armed: arm it in OctoPrint (LightBurn bridge) once the ..." | A burn was sent while not armed | Arm, then start the job again |
| "the laser arm has expired: arm it again in OctoPrint" | The arm time ran out before the job's first burn | Arm again |
| "a burn move arrived outside a job (no Start GCode marker). If you pressed Frame, LightBurn is framing with the laser on: set its frame (Fire) power to 0 % or switch its Fire button off, and frame again. Otherwise send the job from the LightBurn device "..."" | A move with the laser on came with no job around it. Most often: **Frame** was pressed while LightBurn frames with the laser on (its frame power is above 0 %, or its **Fire** button is on), which sends moves with power and no Start GCode. Otherwise the LightBurn device has no job marker in its Start GCode | In LightBurn's Move window set the frame (Fire) power to 0 %, or switch the **Fire** button off if yours shows one, and frame again (nothing was burned). For a real job: [INSTALL.md, In LightBurn](INSTALL.md#in-lightburn) |
| "this job does not say which laser and mode it is for: send it from the LightBurn device "..."" | The device's Start GCode has a job marker, but it lacks `head=` or `mode=` | [INSTALL.md, In LightBurn](INSTALL.md#in-lightburn) |
| "this job is for the ... but OctoPrint has the ... selected: fit the ... and pick it in OctoPrint, or switch the LightBurn device" | The job came from the LightBurn device for another laser | Switch the LightBurn device, or fit that laser |
| "this job is for ... but OctoPrint has ... picked: ..." | The job came from the device for the other mode | Switch the LightBurn device or the mode |
| "LightBurn's rotary diameter is ... but the object measures ... mm: set the rotary diameter in LightBurn and dia= in the Start GCode of "..." to ..." | The diameter in LightBurn is more than 0.5 mm off the measurement | Set both to the number given, or run the sync tool (README) |
| "X... Y... is outside X... Y..." | A move would leave the area the beam can reach | Move the design. The Burn pane says what LightBurn can reach |
| "the laser module would come down over ... (LightBurn X... Y..., ..." | The module's outline would pass over an obstacle you marked | Move the design, or take the object off the bed and press **Clear obstacles** on the Camera pane |
| "the OctoPrint plugin is ...: wait for it to finish" | OctoBurn is moving the head itself (a photo, a close-up, a red-dot reading) | Wait |
| "Z is set by the probe measurement, not jogged" | LightBurn tried to jog Z | Switch "Enable Z axis" off in the LightBurn device. OctoBurn sets the height |
| "no rotary in flat mode" | A rotary move in flat mode | Use the flat device in LightBurn |
| "alarm: .... Press Stop in LightBurn to clear it" | An alarm is held | See the next section |
| The head goes up between shapes, and the job takes longer than LightBurn says | In flat mode the head goes up 80 mm before every move of 30 mm or more with the beam off, then across and down, so that the laser module clears whatever stands beside the work. Each lift takes about 12 seconds | Nothing is wrong. To switch it off, untick **Lift the head on long moves** under **Arm the laser** on the Burn pane and answer the question. The head then stays at burning height for every move: keep the bed clear of anything taller than the work ([User guide, section 3](USER_GUIDE.md#3-a-flat-burn-start-to-finish)) |
| "LightBurn is running a job or a jog: change the lift on long moves when it is idle" | **Lift the head on long moves** was clicked during a job | Change it before the job starts or after it has finished |
| The job runs but nothing burns | A **Dry run** is still set (the Laser chip says "dry run"), or the power is too low, or the material does not mark | Press **Apply this focus** (or **Rotary mode**) to leave the dry run. Blue tape barely marks with the 10W |

## The Alarm bar

A red bar: "**Alarm: LightBurn's job was stopped, and LightBurn is refused until the alarm is
cleared.**" with the reason. The Laser chip says "Alarm", and the sidebar and the Control tab
show it too.

An alarm means the bridge stopped the job on purpose: it dropped the lines it held, stopped the
moves and switched the laser off. It then refuses everything LightBurn sends, so that the rest of
the job is not traced with the laser off.

| The reason | What happened |
|---|---|
| "The laser was disarmed in OctoPrint in the middle of the job: it was stopped, beam off. Arm again and start the job from the beginning." | You pressed **Disarm** during a job |
| "The enclosure door opened in the middle of the job: it was stopped, beam off. Shut the door, arm again and start the job from the beginning." | The door was opened during a job |
| "The printer stopped answering mid-burn: the link guard stopped it, beam off. ..." | The USB link to the printer stalled. If the printer does not come back, switch it off at the mains |
| One of the messages in [LightBurn's job is refused](#lightburns-job-is-refused) | A line of the job was refused |
| "Internal error on ...: stopped, laser off." | A fault in OctoBurn. Please report it with the Activity log |

**To clear an alarm**, any one of:

1. Press **Stop** in LightBurn.
2. Disconnect and reconnect LightBurn.
3. Set the mode again on the Burn pane.

**Arming does not clear it.** Then put right what caused it, arm again, and **start the job from
the beginning**. A stopped job cannot be resumed.

## The door

OctoBurn reads the enclosure door from the printer. A printer with no enclosure reports no door,
and nothing is held back for it.

| What you see | Cause | What to do |
|---|---|---|
| A notice "**Enclosure door opened**": "The enclosure door opened: the laser is disarmed. Shut it and arm again." | The door was opened while armed | Shut it, arm again |
| The same with "the job was stopped and the laser is disarmed", and the Alarm bar | The door was opened during a job | Clear the alarm (above), shut the door, arm, start again |
| "the enclosure door is open, and ... moves the head by itself: shut the door first" | A routine that moves the head by itself (head photo, close-up, calibration photos, marker search, red dot) was started with the door open | Shut the door |
| "the enclosure door could not be read (M1010: ...), and ... moves the head by itself: ..." / "the printer did not say whether the enclosure door is open (M1010)" | The printer did not answer the question about the door | Press **Detect** and try again |
| Activity log: "The enclosure door opened: stopping ..." | The door was opened while a routine was moving the head. It stops before its next move | Shut the door and start the routine again |
| Ready list: "The enclosure door has not been read yet." | Nothing has asked the printer since it connected | Press **Detect** |
| Door chip "Open" although the door is shut | The door's switch or cable | Check the enclosure's cable to the controller. The touchscreen has its own door detection setting, which OctoBurn does not change |
| The head does not home by itself although "Home by itself" is on | It waits while the door is open, or has not been read since the printer connected | Shut the door, press **Detect** |

Jogging by hand in OctoPrint and LightBurn's own moves are not stopped by the door. Only arming,
burns and OctoBurn's own routines are.

## The camera: overview and close-ups

| What you see | Cause | What to do |
|---|---|---|
| Camera pane: "numpy and OpenCV are not installed in OctoPrint's Python." Or "numpy is not installed in OctoPrint's Python: the close-up camera needs it ..." | The two libraries are missing | [INSTALL.md](INSTALL.md#for-the-camera-features-numpy-and-opencv) |
| There is no Camera pane | The 2W infrared is fitted (it has no camera), or the rotary is plugged in | The camera is the 10W's, for flat work |
| "set the touchscreen's address in the settings first (headcam_url, ..." | **Touchscreen address** is empty | Settings, Head camera and close-ups |
| "the touchscreen at ... did not answer: ..." / "no new photo from the touchscreen after ... s" / "the touchscreen refused the photo (HTTP ...: ...)" | The camera is not found: the touchscreen is asleep, slow, off the network, or the address is wrong | Wake it. Try again: it is sometimes slow. Check the address and that port 8080 is in it |
| "the head's position is not known since the printer connected: home it first (G28)" | Not homed since OctoPrint connected | Send `G28` (**the head moves** up, then to the home corner) |
| "LightBurn is running a job or a jog: take the photo when it is idle" | LightBurn is moving the head | Wait |
| "the head did not reach the photo spot X... Y... Z... (M114: ...)" | The head was stopped or lost its way | Home and try again |
| "Not calibrated yet." | No camera calibration | [CALIBRATION.md](CALIBRATION.md) |
| "**No overview yet.** Press **Overview** to take one: ..." | No photo has been taken since the install | Press **Overview** |
| The close-up in LightBurn is in the wrong place by a constant amount | The bed plate has moved on the machine, or the beam offset or X backlash was changed after the calibration | Check the bed plate's clamps. Burn and photograph fresh crosses ([CALIBRATION.md](CALIBRATION.md#when-to-calibrate-again)) |
| "The overview is newer than the close-up photos: take the close-up again if anything under the box moved." | A new overview was taken after the close-up | Take the close-up again |
| Recent burns: "No close-up: ..." | The photo after a burn was refused, for the reason given | Look the reason up in the next section. To switch the photo off: Settings, **Take a close-up of the burned area after each LightBurn burn** |

## A close-up is refused

| Message | Cause | What to do |
|---|---|---|
| Orange line: "The Stand-off setting is ... mm, but the camera calibration in use covers a Stand-off of ... to ... mm: close-ups are refused until the setting is changed." | The **Stand-off** is outside the heights the calibration was photographed from. The usual case: Stand-off 50 mm after a calibration with the large board or the two Letter sheets, which starts at 80 mm | Press **Set Stand-off to ... mm** beside the line |
| "the camera is calibrated for the head from Z... to Z..., and this close-up would put it at Z... (Stand-off ... + the object's ... mm): set Stand-off to ... mm or more (...)" | The same, said when a close-up was tried | Set the Stand-off as it says |
| "...: no Stand-off from ... to ... mm fits this height with this calibration" | No Stand-off the setting allows puts the head inside the heights the calibration covers, for an object this tall | Calibrate with a board that is photographed from the heights you work at |
| "The Stand-off setting cannot reach the heights the camera calibration in use covers: close-ups are refused. ..." | The same, for flat work | The same |
| "the 10W's hood would be ... mm above the object (minimum clearance ... mm): ..." | The module would come too close to the height you typed | Raise the Stand-off, or correct the height |
| "say the object's height (the tallest thing under the dashed area, 0 = flat)" / "the object height ... mm is outside 0..... mm" | The height field is empty, or taller than the "Tallest object" setting allows | Type it. A lower object, or raise that setting |
| "the box must be inside the bed (LightBurn 0..... x 0..... mm)" / "the box must be at least 2 mm each way" | The box you drew | Draw it again |
| "the box needs ... tiles at this stand-off (maximum ...): make it smaller or ..." | Too many photos | A smaller box, a higher Stand-off, or raise "Most tiles" (in the settings, under Advanced) |
| "a tile needs head X ..., beyond the machine's X limit (...): the ..." | The camera sits about 60 mm left of the beam, so it cannot see a strip down the right of the bed | Move the work left |
| "the rotary is fitted: close-ups go down to about Z..., which is not safe above the rotary" | The rotary is plugged in | Close-ups are for flat work |
| "The bed height is not set. Type it in Settings > OctoBurn > The bed and the laser module > Bed height, or, with the probe board, ..." | No bed height | [First-time setup, step 3](FIRST_SETUP.md#step-3-tell-octoburn-where-the-laser-is-in-focus-on-the-bare-bed) |
| "the printer has a work origin set (...): home the machine from OctoPrint (G28) to clear it, then try again" | A work origin is active | See [the touchscreen's work origin](#the-touchscreens-work-origin) |
| "the red-dot map puts the object's top at up to ... mm under this box: state a ..." | A height map says the object is taller than the height you typed | Type the real height |
| "... (... mm tall) is under the close-up's path: take the close-up by hand ..." | An obstacle you marked lies under the automatic close-up after a burn | Take the close-up yourself with the right height, or clear the obstacle |
| "the printer would not keep the height map on with no fade (M420 S1 Z0): ..." | The printer's levelling state is not what the loaded height map needs | Surface pane: **Restore print mesh**, then **Load into the printer** again |
| "no close-up to repeat: draw a box on the Close-up camera section in OctoPrint" / "the last close-up request is older than ... min: draw the box again in OctoPrint" | LightBurn's "Close-up again" macro had nothing recent to repeat | Draw the box on the Camera pane |

## Camera calibration

The messages of the calibration card, with causes and what to do, are in
[CALIBRATION.md](CALIBRATION.md#messages-and-what-to-do). The ones asked about most:

| Message | What to do |
|---|---|
| "tick \"The bed holds nothing but the board (or the markers' or crosses' sheet)\" first (Calibrate tab, Close-up camera and red dot): the head goes down to Z..." | Tick the box at step 2 of the card. It clears itself after every run |
| "only ... calibration photos found the board: need at least 6" (or "... found sheet ... of the board: need at least ...") | The board was not found in the photos. Use better, even light, with no glare. Check you picked the board you printed, and that it is taped flat |
| "the new calibration is not lined up with the laser yet ..." | Burn the crosses, photograph them, press **Line the camera up with the laser** |
| "... Correct the thickness and press Solve the lens again. ..." | Measure the board's thickness and correct the field |
| A calibration you accepted is worse than the old one | **Go back to the previous calibration** on the same card |

## The red dot

| Message | Cause | What to do |
|---|---|---|
| "calibrate the red dot first: Calibrate tab, Close-up camera and red dot, step 4" | The red dot has no calibration | [First-time setup, step 10](FIRST_SETUP.md#step-10-calibrate-the-red-dot) |
| "the red dot moved ... mm across the heights (X.....): something taller is catching the light on its way in from the +X side. ..." / "the red dot's path bends by ... mm across the heights: ..." | Something tall stands to the right of the spot | Move it, or calibrate somewhere else on the paper |
| "The red-dot ... is refused: it goes down to Z..., where the laser module's lowest point would be ... mm above the bed. That is ... mm above an object ... mm tall (Tallest object), and the least allowed is ... mm (Hood clearance)" | The red dot reads from fixed machine heights. On your bed, the module would pass too close over the tallest object the settings allow for. Nothing has moved | If nothing that tall is on the bed, lower **Tallest object** (Settings, OctoBurn, Head camera and close-ups) to the height the message names. [Why](WHY_IT_DOES_THAT.md#a-red-dot-routine-is-refused-as-too-close) |
| "The red-dot ... is refused: ... (it meets the surface at Z...: the focus height less the Module gap). The least allowed is ... mm (Hood clearance)" | The module would be too close to the bed itself at the red dot's lowest reading height. The fixed heights do not fit this machine's bed height | Check the **Bed height**, **What is on the bed** and the **Module gap**. If they are right, the red dot cannot be used on this bed |
| "the two red-dot readings disagree (... mm from Z..., ... mm from Z...): something shiny, dark or uneven under the dot?" | The dot does not show well on polished, very dark or see-through surfaces | Put masking tape or paper on the spot. Or type the height |
| "the bright spot at px (..., ...) is off the red dot's line: not the dot" | Something else in the photo is brighter than the dot | Dim the room light, or cover reflections |
| "the red dot read ... mm, below the bed: not trusted for focus" | A reading that cannot be true | Calibrate the red dot again. Check the bed height and **What is on the bed** |
| "focusing from the Frame uses the red dot, which only the 10W has" / "The red dot is on the 10W only: ..." | The 2W infrared is fitted | Choose "On the bed, or on material" |
| "no Frame from LightBurn in the last 30 minutes: press Frame in LightBurn first" | Focus "At the last Frame" needs a recent Frame | Press Frame in LightBurn |
| "a red-dot reading from Z... is refused: the head reads from Z... or higher" | A reading was asked for from too low | Leave the height field alone |
| "only ... of ... red-dot readings worked: no map made (...)" | Too many points of a red-dot map failed | A surface the dot shows on. A smaller box |
| "calibrate the red dot where the bed map was probed ..." | A probed bed map is loaded, and the spot is outside it | Calibrate inside the mapped area |
| "the red dot was calibrated ..., and now there is ...: calibrate the red dot again on what is on the bed now" | **What is on the bed** changed since the red dot was calibrated | Calibrate the red dot again |

## Sheet markers

| Message | Cause | What to do |
|---|---|---|
| "no marker was found in the overview photo: is the sheet on the bed, face up, and are its markers DICT_4X4_250?" | No marker seen from high up | The sheet face up, flat, inside the area the camera sees. Even light, no glare. The markers must be of the ArUco 4x4 kind, printed black on white with a white border |
| "Not usable: ... (... markers found.)" in red | The result was refused, for the reason before the brackets | See the rows below |
| A marker's side is more than 2 % from the size you entered | The print is not at true size, or **Marker size** is wrong | Measure a marker's black square with a ruler and enter that. Print at 100 % |
| The sheet is more than 0.3 mm rms from the layout it was compared with | The paper stretched, moved during the search, or does not lie flat | Tape it flat and search again. Check **Paper thickness** |
| A note that a marker "was seen ... mm off the photo's centre" | The marker is near the right-hand edge of the bed, where the camera cannot be centred over it | Not an error. Move the sheet left if you want it better |
| "the head crosses the bed at Z...: press Find sheet markers and answer OK when it asks whether the bed is clear, ..." | The question before the search was not answered with OK | Press **Find sheet markers** again and answer the question |
| "at Z... the 10W's hood would be ... mm above the bed (minimum clearance ... mm)" | The photo height is too low for your module | Raise "Advanced: photo height Z" |
| The **Find sheet markers** button is grey | No camera calibration is in use, or a routine is running | [CALIBRATION.md](CALIBRATION.md) |

## 3D printing: the bed mesh

See [PRINTING.md](PRINTING.md) for what the check does.

| What you see | Cause | What to do |
|---|---|---|
| A red box "**Print cancelled: the bed mesh cannot be right**" with "the bed mesh is a placeholder, not a levelled bed (...)" | The laser was fitted since the bed was levelled: the firmware erased the mesh | Level at the touchscreen, or **Put back** a stored mesh. Start the print again |
| The same with "the bed mesh cannot be right: ..." | A height outside 0 to 60 mm, or neighbours more than 3 mm apart | Level the bed again |
| The same with "a fade height of ... mm is set; this firmware's mesh values are absolute heights, so a fade puts the first layers at the wrong height (send M420 Z0 to switch it off)" | A fade height is set in the printer | Send `M420 Z0` from the Terminal. Take `M420 Z...` out of your slicer's start G-code |
| The same with "bed levelling is OFF after homing: the print would ignore the mesh (send M420 S1, or level again)" | Levelling is off after the job's own homing | Send `M420 S1`, or level again |
| "**Print cancelled: the bed mesh could not be checked**" | The printer did not answer when the mesh was asked for. Or, with "The bed mesh guard failed before it could check the mesh (...)", the check itself failed inside OctoBurn | Start the print again. Or press **Print anyway** first. If the guard itself failed again, report it with `octoprint.log` |
| "**Print cancelled: another bed mesh is stored for this bed temperature**" | "Mesh for the bed temperature" is set to Ask, and a stored mesh fits the print better than the printer's | Press **Put "..." back** in the red box and start again, or **Print anyway** |
| "**Print cancelled: the stored bed mesh could not be put back**" | "Mesh for the bed temperature" is set to Load, and writing failed | **Read the mesh** and look at it before printing |
| "... CANCELLING FAILED (...): stop the print yourself." | OctoPrint did not cancel | Stop the print in OctoPrint at once |
| The box says a heater was on | The print was cancelled before it ran. OctoPrint's own cancel script switches heaters off | Check that the heaters went off |
| A notice "**G-code stopped: harmful on this firmware**" | A line such as `M420 Z10`, `M420 C`, `G29`, `G1029 W` or `G27` came from a job or the terminal | Take the line out of your slicer's start G-code. [Why each is stopped](PRINTING.md#g-code-that-is-stopped-and-why) |
| "not saved: this is not a levelled bed (...)" / "not saved: the printer reported no bed mesh" | **Save as...** on a placeholder, or no answer | Level first, or **Read the mesh** and try again |
| "there is already a stored mesh called "...": pick another name, or delete that one first" | The name is taken | Another name |
| "no bed mesh found in that text: it needs the lines of an M420 V reply ..." | The pasted text is not a mesh | Paste the whole reply, with the rows of numbers |
| "the printer reports a ... toolhead: a stored mesh is only put back with the 3D print head fitted" / "Put back needs the 3D print head" | A laser is fitted | Fit the print head and power-cycle |
| "a laser height map is still marked as loaded: press "Get ready to 3D print" first" | A laser height map is still loaded | Press that button |
| "the mesh read back ... mm different from what was written" / "the printer refused a mesh value: ..." / "the mesh did not read back as written", ending "The mesh that was there before is back" | Put back failed and was undone | Try again. If it repeats, level at the touchscreen |
| "..., and the mesh that was there before cannot be written back. Level the bed again before printing" | Put back failed and could not be undone | Level the bed at the touchscreen before printing |
| "the mesh is in the printer, but M500 did not save it: .... It will be gone after a power cycle" | Saving to the printer's flash failed | Put back again after the next power cycle, or level |
| "the stored mesh has a node at ... mm, outside the ... to ... mm it had when it was saved: the file was changed" | The file of stored meshes was edited or damaged | Delete that stored mesh and save a new one |
| After a power cycle the printer has its old mesh again | Put back writes to the printer's memory only | Put back again. Or tick "Save to the printer's flash (M500) after a stored mesh is put back", after reading the [caveats](PRINTING.md#put-a-stored-mesh-back) |
| After laser work: "Print cancelled: a laser height map is still loaded in the printer, and which head is fitted could not be read (...)" / "... and the printer's mesh could not be read to see whether it is the print mesh again (...)" | A laser height map was left loaded, and the printer did not answer when OctoBurn asked which head is on or what its mesh is. The print is not started on a guess | Check that the printer is connected and not busy. With the print head on: press **Get ready to 3D print**, then start the print again |
| After laser work: "Print cancelled: the toolhead is ... but the printer's mesh is not the print mesh the plugin copied. Power-cycle the printer ..." | A laser height map was left loaded | Press **Get ready to 3D print**. A power cycle alone does not bring a levelled mesh back if the laser was fitted: level, or **Put back** |

## 3D printing: filament

| What you see | Cause | What to do |
|---|---|---|
| Every button on the Filament card is grey: "The print head is not fitted (the printer reports "..."): the filament buttons are off." | A laser is fitted | These buttons are for the print head |
| "it is not known what is fitted: press Detect while nothing is printing" | OctoBurn has not asked the printer | Press **Detect** |
| "the monitor cannot be switched on yet: it is not known which M119 word means "empty" on this ..." | The first of the three things to measure | Load filament, press **Filament is loaded now** |
| "the load and unload lengths have not been set for this machine yet: ..." | The third of the three things to measure | [PRINTING.md](PRINTING.md#before-you-switch-it-on-three-things-to-measure) |
| "the printer did not answer M119 with a filament line" / "the printer answered none of ... M119 polls" | The printer is busy, or the head has no filament sensor | Try again when nothing prints |
| Resume refuses: "the filament sensor reads empty... Load filament first. ..." | No filament at the sensor | Load. If filament is loaded and the sensor is wrong, tick **Resume although the sensor reads empty** |
| Resume refuses: "the head is at X... Y... Z..., not where it was parked (X... Y... Z...). ..." | The head was moved during the pause | If you jogged it, tick **The head was moved by hand during the pause**. If the machine was homed or its origin changed, cancel the print |
| "the job's nozzle target is ... C, below the ... C needed to move filament" / "the nozzle target of this job is not known, so the nozzle cannot be reheated" | The print's nozzle temperature is too low or unknown | Set the nozzle temperature in OctoPrint, then press the button again |
| "... is outside the printer's travel (... to ..., from M211)" | The park position is outside the machine's limits | Change **Park at** under Settings on the card |
| "the printer's soft limits are not known (M211), so no move is planned" | The printer did not report its limits | Press **Detect**, try again |
| "OctoPrint did not report the print as paused within ... s" / "the print ended before it could be paused" | OctoPrint did not pause, or the print ended first | Nothing was moved. Look at OctoPrint's own state |
| An orange line: "OctoPrint's own GCODE script ... is not empty and would run as well as the moves made here. Empty them (Settings, GCODE Scripts) while this monitor is in use." | OctoPrint's own pause or resume script has lines in it | Empty those scripts |
| The print pauses again a few seconds after OctoPrint's own Resume | The sensor still reads "empty" | Load filament, then use the card's **Resume** |
| The print stutters with the monitor on | Reading the sensor costs time on this printer | Raise **Read the sensor every ... s** |
| A notice that `M600`, `M25` or `M76` from the job was not sent | They are not sent with the print head fitted | Nothing. [Why](PRINTING.md#m600-m25-and-m76-in-a-job) |

## Settings

| What you see | Cause | What to do |
|---|---|---|
| A notice "**OctoBurn settings not saved**": "The OctoBurn settings were NOT saved: .... Nothing in OctoBurn's settings was changed: open the settings again, correct that value and save." | One value was outside its allowed range, so the whole save was refused. OctoPrint's own dialog closes as if it had worked | Open the settings again and correct the value named in the message |
| "... is ..., which is not a number: ..." / "... is .... It must be from ... to ..." | The same, naming the setting by its internal name, such as `closeup_standoff` | The name is close to the field's label. The README's Settings section lists them |
| A red line at the top of the tab: "**The settings are not safe to use:** ..." | A stored setting is outside its range, for example after editing `config.yaml` by hand | Correct it on the settings page |
| Probe pane: "Safe Z and Z floor are not set yet. Set both here before measuring the points." | The probe's two heights have no value. They only matter for the probe's point-by-point job | Probe pane, **Heights** |
| A change under LightBurn bridge has no effect | The mode keeps the values it was set with. The link itself only changes at a restart | Press **Off**, then the mode button. For "Answer as a GRBL laser", the port and the allowed addresses: restart OctoPrint |
| Activity log: "Settings updated: X backlash compensation kept at 0.52 mm, ..." after an update | The default X backlash changed from 0.52 mm to 0. An install that used the old default keeps 0.52 | Measure your machine's backlash and set it, 0 if it has none ([first-time setup, step 11](FIRST_SETUP.md#step-11-measure-x-backlash)) |
| Activity log: "Settings updated: the Laser focus gap and the Module gap are one setting now, the Module gap: ... mm (the smaller of the two that were set)." | The two gap settings were merged | Check **Module gap** against your module (with an air-assist nozzle it is a few mm) |

## Stored files

| What you see | Cause | What to do |
|---|---|---|
| A red line at the top of the tab: "**Something stored could not be read or saved:** ...: it could not be saved (...): what is on disk is older than what is in use, and a restart of OctoPrint would bring that back" | A file in the data folder could not be written: the disk is full or read-only, or the folder's permissions are wrong | Free space on the OctoPrint computer and check the folder ([where it is](INSTALL.md#where-octoburn-keeps-its-data)). Do not restart OctoPrint until the line has gone: it goes when the file is next saved |
| "... the close-up camera's calibration cannot be read (...): bring back the one before (Calibrate tab) or calibrate again" | `camera_model.json` is damaged | Calibrate pane: **Go back to the previous calibration**. If none is kept, calibrate again |
| "... the red dot's calibration cannot be read (...): calibrate the red dot again" | `dot_model.json` is damaged | Calibrate the red dot again |
| "... the file cannot be read (...)" or "status: ...: this part of the status could not be made (...)" | A stored file is damaged or comes from another version | The rest of the page still works, and the armed state and the door are still shown. Report it with the Activity log |
| Ready list: "The checklist could not be made: a stored file is damaged ..." | The same | The same |
| "could not write ... (...)" when you press a button | That step needs its file on disk before it goes on, and the write failed | Free disk space, try again |

Every file is written whole or not at all, so a power cut leaves the old file, not half a new one.

## The probe and the rotary

More in the user guide's [When something goes wrong](USER_GUIDE.md#10-when-something-goes-wrong)
and the README's [Probe here](../README.md#probe-here-the-everyday-workflow),
[The limits](../README.md#the-limits) and [Rotary](../README.md#rotary-measure-a-round-object-in-the-chuck).

| What you see | What to do |
|---|---|
| Control tab panel: "Probe board not answering" and you have no probe | Nothing is wrong. The probe is an optional home-made part. Clear **Probe board address** in the settings, and the panel says "No probe board set up" |
| "Tap test needed before Probe here" / "do the tap test first (...)" | Press **Tap test** in the Control tab panel and tap the pin when asked |
| "X was last homed with the probe on, so measuring is refused: ..." | Fit the 10W, home, swap to the probe without homing again, then measure |
| "there is no complete rotary measurement: measure the object first (Rotary tab, "Measure a new object")" / "the rotary measurement is stale (...): measure the object again (Rotary tab, "Measure again")" | As it says |
