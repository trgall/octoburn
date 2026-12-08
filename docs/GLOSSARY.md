# OctoBurn glossary

The words the OctoBurn tab, its settings and its documents use, in plain language. Words in
**bold** inside an entry have their own entry.

Other pages: [install](INSTALL.md), [first-time setup](FIRST_SETUP.md), [user guide](USER_GUIDE.md),
[calibration](CALIBRATION.md), [3D printing](PRINTING.md), [troubleshooting](TROUBLESHOOTING.md), [README](../README.md).

## The machine and its coordinates

**Bed, laser platform.** The flat plate the work lies on when the laser is fitted. "The bare bed"
means that plate with nothing on it.

**Machine coordinates (machine X, Y, Z).** Where the head is, counted from the place the printer
finds when it homes. Machine Z 0 is the bottom of the travel. A bigger Z is higher. The bed height,
a trigger Z and a focus Z are machine Z values. The stand-off and what is on the bed are not: they
are heights above something.

**Home, homing (G28).** The printer drives the head up, then to its corner switches, to find where
it is. After OctoPrint connects, the position is not trusted until the printer has been homed once.
OctoBurn's camera routines and the automatic mode wait for that.

**Work origin, work offset.** A shift of the coordinates so that "0, 0, 0" is somewhere you chose.
The Snapmaker touchscreen sets one when you set an origin there, and puts it back after its own
Home. OctoBurn works in machine coordinates and refuses to set a **mode**, take a photo or run a
close-up while a work origin is active. Homing from OctoPrint (G28) clears it.

**LightBurn coordinates.** The X and Y you see in LightBurn, in millimetres. OctoBurn adds the
**beam offset** to turn them into machine coordinates. Set the beam offset so that LightBurn's 0, 0
is the front-left corner of the bed.

**Beam offset.** Two numbers, X and Y, in the settings (LightBurn bridge). They say where
LightBurn's 0, 0 is in machine coordinates. They differ from machine to machine.

**Soft limits.** The travel limits the printer itself enforces. OctoBurn reads them (M211) and
refuses a LightBurn move that would go outside them, because the printer would otherwise shorten
the move without saying so.

**Machine travel, Quick Swap Kit setting.** The machine's travel is where its Y and Z end (the
soft limits' Y max and Z max). The printer homes to those ends, so they fix what every machine Y
and Z means. The touchscreen's "Quick Swap Kit" setting takes 15 mm off both, so every bed
height, calibration and mesh stored before the change is 15 mm off. OctoBurn remembers the travel
the heights were set in and refuses to use them when it changes: see
[troubleshooting](TROUBLESHOOTING.md#the-quick-swap-kit-setting-moves-the-machines-coordinates).

**Backlash (X backlash).** Slack in an axis: the head stops a little short when it arrives from one
side. The setting adds that distance back for flat jobs. The default is 0 (no correction). Measure
your machine before setting it.

**Toolhead, head, module.** What is clipped onto the machine: the 10W laser, the 2W infrared laser,
the 3D print head, or the OctoBurn probe. OctoBurn asks the printer which one it is (**Detect**).

**Rotary.** Snapmaker's rotary module, which turns a round object under the laser. OctoBurn calls
its angle "B".

**Enclosure door.** The printer reports whether it is open. With it open OctoBurn does not arm the
laser or start a routine that moves the head, and opening it disarms the laser.

## Focus and heights

**Focus, focus Z.** A laser burns a fine line only at one distance from its lens. Focus Z is the
machine Z at which the laser is in focus on a given surface.

**Bed height.** The machine Z of the bare laser platform, as OctoBurn stores it (settings page,
"The bed and the laser module"). With the probe it is the Z at which the probe touched the bare
bed. Flat mode focuses at the bed height plus the module's **focus offset**, plus **what is on the
bed**, plus the material thickness you type.

**Focus offset.** One number per laser module: how far above the probe's touch height that module
is in focus. Without the probe you can set it to 0 and store the focus Z itself as the bed height:
only the sum matters.

**Module gap.** A setting: how far the lowest point of the laser module is above the work when the
laser is in focus. 10 mm (the default) for the bare 10W. A few mm with an air-assist nozzle fitted:
measure it. OctoBurn uses this number to keep the module off the work, so a value that is too big
is unsafe. It replaced the older "Laser focus gap".

**What is on the bed (platform height).** How tall the thing is that stays on the bare laser
platform under the work: the 3D print bed, a spoil board, a jig. 0 for the bare platform. Set on
the Burn pane's Focus card ("Something ... mm tall fitted") or on the settings page. It raises the
focus and every working height: close-ups, the marker search, the red dot and the module's
clearance. Changing it takes the mode away and disarms the laser. Not used with the rotary plugged in.

**Material thickness.** The "mm thick" box next to "On the bed, or on material" on the Burn pane:
the piece you burn this time. The focus is raised by this much above the bed (or above what is on
the bed), and nothing else is: the camera's, the red dot's and the clearance heights stay where
**what is on the bed** puts them. Something that stays fitted, job after job, belongs under **What
is on the bed** instead.

**Stand-off.** A setting: the head's Z (as OctoPrint shows it) for a close-up photo of the bare
bed (50 by default). Over an object, or with something fitted on the bed, the head goes up by that
height. It is a head height, not the distance from the camera to the work. It must be a height the camera **calibration** covers.

**Safe Z, Z floor.** Two machine Z heights for the probe's automatic job. Safe Z: the head travels
at this height or higher. Z floor: no probing step goes below it (Probe here also keeps above it,
if it is set). Neither has a default.

**Datum.** The spot the other probed spots are compared with. Its LightBurn Z offset is 0. The
first spot measured is the datum unless you choose another ("Set as datum").

**Trigger Z.** The machine Z at which the probe felt the surface.

**LightBurn Z offset.** For a probed spot: how much higher (positive) or lower its focus is than
the datum's. You type it into a LightBurn layer's "Z Offset".

**Focus ladder.** A test burn: short lines, each at a slightly different height. The thinnest,
sharpest line shows the true focus height. The **Focus ladder** card on the Calibrate pane makes
one as a G-code file that you print from OctoPrint's file list yourself (it fires the laser, and
not through OctoBurn's arm); **Use this focus** then corrects the module's focus offset. See
[the focus ladder](CALIBRATION.md#focus-ladder-finding-the-focus-with-a-burn).

**Expected focus.** In a focus ladder: the height OctoBurn would focus at now, which is the bed
height + what is on the bed + the material thickness + the module's focus offset. The ladder's
longest line is burned there.

**Bed slope.** How much the bed rises for every 100 mm in X and in Y, measured against the head's
travel. Few beds are level with it: a quarter of a millimetre per 100 mm is usual, which is more
than the laser's focus forgives across a large job. The **Bed slope** card on the Calibrate pane
measures it with the red dot (no laser) and stores it. See
[the bed slope](CALIBRATION.md#bed-slope-keeping-a-large-job-in-focus).

**Follow the bed slope** (in Flat mode). The box on the Bed slope card. Ticked, Flat mode changes
the head's height by tenths of a millimetre as it crosses the bed, so that the laser stays in
focus on the stored slope. The focus itself stays the one you set: the slope only says how it
changes away from the place where it was proven.

**Card method.** Snapmaker's way of setting focus by hand: lower the module until a card just drags
under it, then go up by a known distance.

## Surfaces

**Mesh, bed mesh.** A small grid of heights that the printer keeps for the bed. With "levelling" on,
the printer adjusts every move to the height under the head, so the head follows the surface. On
the Snapmaker each value is the machine Z at which the nozzle touches the bed there (on an A350
with the quick-swap kit about 23 mm when the touchscreen's kit setting is off and about 8 mm when
it is on; about 9 mm without the kit), and the printer keeps only one mesh.

**Print mesh.** The bed mesh made by levelling the bed for 3D printing.

**Placeholder mesh.** A mesh with the same number at every point. The firmware writes one (50.0
everywhere) over the print mesh when it starts with a laser or CNC head fitted. A machine never
levelled since a settings reset has 9.0 everywhere.

**Stored mesh.** A copy of a print mesh that OctoBurn keeps in OctoPrint, with a name, a plate and
a bed temperature, so it can be put back later.

**Height map.** OctoBurn's own map of an uneven surface for laser work, made with the probe or the
**red dot**. "Load into the printer" writes it into the printer's bed mesh so that burns follow the
surface. With none loaded the Surface chip says "Flat (no height map)".

**Bed map, object map.** A height map of the bare bed, or of an object lying on it.

**Fade height.** A printer setting that makes the mesh correction fade away with height. On the
Snapmaker it shifts the first layers, so OctoBurn stops it for prints.

**Obstacle.** A box on the bed, with a height, that the laser module must not come down over.
Flat burns refuse moves that would. You mark obstacles on the Camera pane, and a red-dot map of an
object records one.

## The LightBurn link and the laser

**Bridge (LightBurn bridge).** The part of OctoBurn that LightBurn connects to over the network.
To LightBurn it looks like a GRBL laser. OctoBurn checks every line LightBurn sends and passes on
what is safe.

**GRBL.** A common laser controller language. LightBurn speaks it. The Snapmaker does not, which is
why the bridge exists.

**Mode.** What LightBurn's moves are turned into: **Flat mode** (work lying on the bed, one focus
height) or **Rotary mode** (work in the rotary). **Off** sets no mode: nothing LightBurn sends
moves anything, and no mode is set by itself until you pick one, also after OctoPrint restarts.
The Laser chip says, for example, "Flat mode, not armed" or "No mode, not armed".

**Dry run.** A mode in which the whole job runs with every burn at power 0, so you can watch the
moves. The Laser chip then says "dry run".

**Frame.** LightBurn's button that traces the outline of the job with the laser off. OctoBurn
remembers the last frame and checks it against obstacles.

**Armed, arm, disarm.** The laser can fire only while it is armed. You arm it with two clicks on
**Arm the laser** on the Burn pane. It disarms by itself after the arm time (30 minutes unless you
change the setting), when the door opens, when LightBurn disconnects, and when a camera or probe
routine starts.

**Alarm.** The bridge has stopped a LightBurn job and refuses everything LightBurn sends until the
alarm is cleared. It happens when the laser is disarmed or the door opens in the middle of a job,
when a line is refused, or when the printer stops answering. Clear it with Stop in LightBurn, by
reconnecting LightBurn, or by setting the mode again. Arming does not clear it.

**Pointer.** A light to show where the beam will land without arming. On the 10W it is the laser
itself at very low power, so treat it as a laser. On the 2W infrared it is a red crosshair.

**Job marker.** A short line in the LightBurn device's "Start GCode", such as
`(lhp head=10W mode=flat)`. It tells OctoBurn which laser and mode the job is for. A burn without
it is refused.

**Seated, safety state.** The laser module reports whether it can fire, as a code. 0 is fine; 0x4
means it is not clipped onto the head (or lies on its side); 0x2 means it is too hot. OctoBurn
refuses to arm unless the code is 0.

**Link guard.** A watchdog for the USB link. If the printer stops answering during a burn, it stops
the job and turns the laser off.

**ThermalRunaway.** A separate OctoPrint plugin that stops the printer when a heater misbehaves.
With a laser fitted the bed sensor reads about -14 C, which would trigger it, so it must be off for
laser work and on for 3D printing. OctoBurn offers a button for each.

## Camera and calibration

**Head camera.** The camera inside the 10W laser module. Its photos reach OctoBurn through the
Snapmaker touchscreen.

**Overview, close-up.** An overview is one photo of the whole bed from high up. A close-up is
photos taken from low over a box you drew on it, corrected and joined into one sharp image that
LightBurn can show under your design.

**Tile.** One of the photos a close-up is made of. **Seam**: where two tiles meet.

**Calibration (camera calibration).** The set of numbers that says how a pixel in a photo maps to a
place on the bed. Without it a photo is only a picture.

**Board (calibration board).** A printed chequered pattern with small coded squares (the technical
name is ChArUco). The camera is calibrated by photographing it from many positions.

**Solve ("Solve the lens").** Working the camera's numbers out from the board photos.

**Held-back photos.** Photos left out of the solve and then used to test it. "held-back photos within
0.18 mm" is the size of the error on photos the solve never saw.

**Candidate ("New calibration, not in use yet").** The result of a solve. Nothing uses it until you
press "Use this calibration".

**Cross (alignment crosses).** Four small crosses you burn at known LightBurn positions. Photographs
of them tell OctoBurn where the camera is relative to the laser beam.

**Line the camera up with the laser (tie, stage B).** The step that uses the cross photos. Until it
is done, the calibration knows the lens but not where the beam is. Solving the lens is stage A.

**rms.** A kind of average size of an error. "0.2 mm rms" means errors are typically about 0.2 mm,
and single points can be about twice that.

**Red dot.** A small red light in the 10W module, aimed at an angle. The camera sees where it
lands, and from that OctoBurn works out the height of the surface. It needs its own short
calibration.

**Marker (sheet marker).** A small black printed square with a coded pattern (the technical name is
ArUco). OctoBurn finds markers on a printed sheet and reports where they are in LightBurn
coordinates, so that a cut or a burn can be lined up with the print.

## The probe

**Probe, probe head.** A home-made part: a BLTouch-style touch sensor on a printed plate that takes
the laser's place on the head. Optional. Its **pin** is the small plunger: Deploy lowers it, Stow
raises it.

**Probe board.** The small Wi-Fi board on the probe head that reports touches to OctoBurn (an ESP32,
so older text calls it "the ESP"). No probe? Leave **Probe board address** empty.

**Probe here.** The button in OctoPrint's Control tab that measures the height of the spot under
the probe.

**Tap test.** A check that a touch on the probe's pin really reaches OctoBurn: you tap the pin with
a finger when asked.

**Latched.** The probe board has recorded a touch and holds it until OctoBurn has read it.

## Rotary words

**Runout.** How far the top of a round object rises and falls as it turns, because nothing is
clamped perfectly centred.

**Crest.** The highest line along the top of the object, where the beam should land.

**Housing.** The body of the rotary module. The probe touches it as a fixed reference.

**Stale (measurement).** A rotary measurement that can no longer be trusted, as after the rotary moved.

## 3D printing words

**Run-out.** The filament has come to its end. The print head's filament sensor tells whether
filament is present.

**Park.** Moving the head away from the print to a fixed place while the print waits.

**Standby temperature.** A lower nozzle temperature used while a paused print waits, so the
filament does not cook.

**Guard.** OctoBurn's check of the bed mesh when a 3D print starts ("When a print starts").

## Other

**Build number.** A line at the foot of the OctoBurn tab, such as "OctoBurn fork build
2026.12.07.2". It tells this fork's builds apart from each other and from the original project.

**Activity log.** The drawer at the bottom of the tab. It lists what OctoBurn did and why it
refused something, with times.

**Data folder.** The folder in which OctoPrint lets the plugin keep its files (calibrations, stored
meshes, results). See [INSTALL.md](INSTALL.md#where-octoburn-keeps-its-data).

**API command.** A request a program can send to OctoBurn instead of a click. The README lists
them. Names such as `markers_find` in the documents are API commands.
