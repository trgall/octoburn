# Installing OctoBurn

How to install this fork of OctoBurn into OctoPrint, update it, check which build you have, remove
it, and connect LightBurn. When it is installed, carry on with [first-time setup](FIRST_SETUP.md).

> **Safety.** OctoBurn drives a Class 4 laser. It can blind and start a fire in an instant.
> Installing the plugin moves nothing and switches nothing on. Everything after that needs you at
> the machine, with goggles for your laser's wavelength, the enclosure shut and an extinguisher in
> reach.

Words you do not know are in the [glossary](GLOSSARY.md).

## What you need

- **A Snapmaker 2.0** connected to OctoPrint by USB. OctoBurn was written for the A350 with the
  quick-swap kit, on controller firmware 4.7.2, and has only been tried on that machine. On an
  A150 or A250 the LightBurn link reads the machine's own travel limits. The camera pages are
  another matter: they draw a 320 x 350 mm bed and take photos from up to 290 mm above it, which
  is more than the smaller machines' Z travel. The camera features have not been tried on them.
- **The touchscreen's "Quick Swap Kit" setting set to match what is fitted**, before any
  calibration: on with the kit, off without it. The setting moves every machine Y and Z by 15 mm,
  so changing it later means setting every height again. See
  [the quick-swap kit setting](TROUBLESHOOTING.md#the-quick-swap-kit-setting-moves-the-machines-coordinates).
- **A Snapmaker laser module**: the 10W, or the 2W infrared. The camera and the red dot are parts
  of the 10W only.
- **OctoPrint** running under **Python 3.9 or newer**. The plugin does not state a minimum
  OctoPrint version. It is developed and used on OctoPrint 2.0.2. Versions before 1.11 have not
  been tried.
- **LightBurn** on a computer on the same network. OctoBurn looks like a GRBL laser to it, so
  LightBurn's G-code licence is the one that fits.
- Optional: the Snapmaker **enclosure** (OctoBurn reads its door), the **rotary module**, and the
  home-made **probe** in [`hardware/`](../hardware/). None of them is needed for a flat burn.

### For the camera features: numpy and OpenCV

The close-up camera, camera calibration, sheet markers and the red dot need two Python libraries
in the Python that runs OctoPrint: `numpy` (1.24 or newer) and `opencv-python-headless` (4.8 or
newer). Everything else works without them.

OctoBurn installs without them. If they are missing, the Camera pane says "numpy and OpenCV are
not installed in OctoPrint's Python."

**A normal OctoPrint install** (OctoPi, or OctoPrint in a virtual environment). Run pip from
OctoPrint's own Python. On OctoPi that is:

```bash
~/oprint/bin/pip install numpy opencv-python-headless
sudo service octoprint restart
```

On a Raspberry Pi this download is large and can take a long time. It has not been tried on one
for this guide.

**The official Docker image** (`octoprint/octoprint`). Run pip inside the container, then restart
it. With Docker Compose and a service called `octoprint`:

```bash
docker compose exec octoprint pip install numpy opencv-python-headless
docker compose restart octoprint
```

The official image is set up so that pip puts packages into the data volume, where plugins also
go, so they should survive a new image. If the Camera pane says the libraries are missing after
you update the image, run the two lines again.

## Install this fork

OctoBurn is not in OctoPrint's plugin repository, so you install it from an address.

> **Use the address below, not the original project's download.** The original project
> (`chrisns/octoburn`) publishes a file called `octoprint_laserheightprobe-0.1.0-py3-none-any.whl`.
> That is a different, older build. It has no camera calibration card, no sheet markers, no
> Printing pane and no alarm bar, and these pages do not describe it. Both builds call themselves
> version 0.1.0, which is why this fork also shows a [build number](#check-which-build-you-have).

**From OctoPrint's Plugin Manager** (works for a normal install and for Docker):

1. Open OctoPrint's **Settings**, then **Plugin Manager**, then **Get More**.
2. Under **... from URL**, paste this and press **Install**:

   ```
   https://github.com/trgall/octoburn/archive/refs/heads/photogrammetry.zip
   ```

3. Restart OctoPrint when it asks.

**Or with pip**, from OctoPrint's own Python:

```bash
~/oprint/bin/pip install "https://github.com/trgall/octoburn/archive/refs/heads/photogrammetry.zip"
sudo service octoprint restart
```

In Docker: `docker compose exec octoprint pip install "<the same address>"`, then
`docker compose restart octoprint`.

After the restart OctoPrint has a new tab, **OctoBurn**. On a narrow screen OctoPrint may put it
in the menu at the right end of the tab bar. There is also an **OctoBurn** entry in the sidebar and
a panel in the **Control** tab.

Nothing moves after an install. The LightBurn link is switched off until you turn it on
([below](#connect-lightburn)).

## Check which build you have

Scroll to the foot of the OctoBurn tab. This fork prints a line there:

```
OctoBurn fork build 2026.12.07.2
```

The number is the day the build was made and a counter within that day. OctoPrint's Plugin Manager
shows the same build as a version, here `0.1.0+fork.20261207.2`.

- **No such line, and the version is a plain `0.1.0`:** you have the original project's build, or a
  build of this fork from before 7 December 2026. Install again from the address above.
- **An older number than you expected:** the update did not take. See
  [Upgrading](#upgrading).

Quote this line when you report a problem.

## What a restart of OctoPrint does

You restart OctoPrint after an install, an update, and when you switch the LightBurn link on or
off or change its port. A restart has side effects:

- **LightBurn is disconnected.** Reconnect it afterwards (in LightBurn, right-click the Devices
  button, or pick the device again).
- **The laser is no longer armed**, and the mode (Flat or Rotary) is cleared. LightBurn cannot move
  the head until a mode is set again.
- **The printer's position is no longer trusted** until it has been homed. If the setting **Home by
  itself after connecting, and to clear a work origin** is on, **the head moves by itself after
  the restart**: Z up, then X and Y to the home corner. It only does that with the LightBurn link
  on, a laser fitted, the door read and not open, the rotary unplugged, no mode set and nothing
  running. The setting is off unless you turned it on.
- If **Set the mode by itself** is on (it is by default), Flat or Rotary mode comes back by itself
  once the printer has been homed. The laser stays disarmed. If you pressed **Off** on the Burn
  pane, that is kept across a restart: nothing sets a mode, or homes, by itself until you press a
  mode button.
- The **tap test** for the probe must be done again.
- Settings, calibrations, stored meshes and results are kept.

**Never restart OctoPrint during a burn.** An ordinary restart stops the beam first (quick stop,
laser off). A crash or a power cut of the computer OctoPrint runs on cannot do that: the printer
finishes the moves it holds and leaves the beam at its last power.

## Upgrading

Install again from the same address. Nothing needs to be removed first.

- **Plugin Manager:** paste the address under **... from URL** again. OctoPrint sees that the
  plugin is already there and reinstalls it.
- **pip:** add `--force-reinstall --no-deps`, so that pip replaces the plugin and leaves the other
  packages alone:

  ```bash
  ~/oprint/bin/pip install --force-reinstall --no-deps "https://github.com/trgall/octoburn/archive/refs/heads/photogrammetry.zip"
  ```

Then restart OctoPrint (see the section above for what that does), reload the page in your
browser, and check the build number at the foot of the tab.

Your settings and everything in the data folder survive an upgrade. Two things can change by
themselves, and the Activity log says so once when they do:

- **X backlash.** The default used to be 0.52 mm, one machine's value. It is now 0. An install that
  was using the old default keeps 0.52 until you change it.
- **Module gap.** Later builds merge the separate "Laser focus gap" setting into "Module gap" and
  keep the smaller of the two.

## Uninstalling

Before you remove the plugin, put back the two things it may have changed outside itself:

1. **The printer's bed mesh.** If a laser height map is loaded (Surface pane, "Loaded in the
   printer"), press **Restore print mesh**. With the 3D print head fitted, **Get ready to 3D
   print** does this for you.
2. **The ThermalRunaway plugin.** If you pressed **Set up for the laser**, that plugin is switched
   off. Switch it on again in the Plugin Manager before you 3D print, or press **Get ready to 3D
   print** with the print head fitted.

Then remove it in the Plugin Manager (the bin icon beside "OctoBurn"), or with pip:

```bash
~/oprint/bin/pip uninstall OctoPrint-LaserHeightProbe
```

Restart OctoPrint. In LightBurn, delete the devices that pointed at OctoPrint: nothing answers
them any more. The Plugin Manager offers to clean up the plugin's settings and data as well. Say no
if you may install it again: the camera calibration is in there.

## Where OctoBurn keeps its data

Two places, both inside OctoPrint's own folder (`~/.octoprint` on OctoPi; the `/octoprint` volume
of the official Docker image):

- **Settings** are in OctoPrint's `config.yaml`, under `plugins:` then `laserheightprobe:`.
- **Everything measured** is in the plugin's data folder, `data/laserheightprobe/`:

  | File or folder | What it is |
  |---|---|
  | `closeup/camera_model.json` | The camera calibration in use |
  | `closeup/camera_model.replaced-<date>-<time>.json` | The calibrations it replaced (the last five) |
  | `closeup/dot_model.json` | The red dot's calibration |
  | `closeup/calib/` | Calibration photos, one folder per session |
  | `closeup/markers/` | Sheet marker searches, one folder per session |
  | `bed_meshes.json` | The stored 3D print bed meshes |
  | `height_map.json`, `height_map_bed.json`, `mesh_backup.json` | The laser height map, the last bed map, and the copy of the printer's mesh taken before a map was loaded |
  | `rotary.json` | The rotary measurement |
  | `burns.json`, `burns/` | The Recent burns list and its photos |
  | `last_results.json`, `here_results.json` | Probe results |
  | `obstacles.json` | The obstacles you marked |

To back up, use OctoPrint's own **Backup & Restore** (Settings): it takes `config.yaml` and the
data folder. Or copy the `data/laserheightprobe/` folder yourself while OctoPrint is stopped. After
a restore onto a fresh OctoPrint, install OctoBurn again from the address above: it is not in the
plugin repository, so OctoPrint cannot fetch it by itself.

A file that cannot be read or saved is named in a red line at the top of the tab ("Something stored
could not be read or saved"). See [troubleshooting](TROUBLESHOOTING.md#stored-files).

## Connect LightBurn

LightBurn talks to OctoBurn over the network as if OctoBurn were a GRBL laser. OctoPrint keeps the
USB cable to the printer. This link is called the bridge.

> **The link has no password.** GRBL has none, and LightBurn cannot send one. Anything that can
> reach the port from an allowed address can move the head while a mode is set. Keep it to your
> home network, list only the LightBurn computer under "Allowed addresses", and if you can, let
> only that computer reach the port through the firewall of the computer OctoPrint runs on. Do not
> open the port to the internet. The README's
> [Access and authentication](../README.md#access-and-authentication) has the details.

### In OctoPrint

1. Open **Settings**, then **OctoBurn**, and find **LightBurn bridge**.
2. Tick **Answer as a GRBL laser for LightBurn**.
3. **TCP port**: leave 2323 unless something else uses it.
4. **Allowed addresses**: the IPv4 address of the computer LightBurn runs on, after `127.0.0.1`,
   separated by a comma. For example `127.0.0.1, 192.168.0.50`. Names do not work here, only
   numbers. If OctoPrint runs in Docker with its port passed through a proxy, every connection can
   appear to come from one gateway address: then this list cannot tell computers apart, and the
   firewall has to.
5. Save, then **restart OctoPrint**. The link is only switched on or off at a restart.

Afterwards the Burn pane's **LightBurn** card no longer says "The LightBurn bridge is off in the
settings." It says "No mode: LightBurn can connect, but nothing moves.", or it names the mode.

### In LightBurn

Make one device for each laser and each kind of work you use. For flat work with the 10W:

1. In LightBurn open **Devices** and create a device by hand (not "Find My Laser").
2. Type: **GRBL**. Connection: **Ethernet/TCP**.
3. Address: the address of the computer OctoPrint runs on. Port: the TCP port from OctoBurn's
   settings (2323). Where LightBurn asks for the port differs between LightBurn versions, and this
   page does not show LightBurn's screens.
4. Work area: 320 mm wide (X), 350 mm deep (Y) for an A350. Origin: front left.
5. Name it so you can tell it apart, for example `Snapmaker 10W flat via OctoPrint`.
6. In the device's settings: **Enable Z axis** off, jogging with `$J` on, **S-value max** 255.
7. In the device's **GCode** settings, put exactly one line in **Start GCode** and nothing in End
   GCode:

   | Device | Start GCode |
   |---|---|
   | 10W, flat work | `(lhp head=10W mode=flat)` |
   | 10W, rotary | `(lhp head=10W mode=rotary dia=78)` |
   | 2W infrared, flat work | `(lhp head=2W IR mode=flat)` |
   | 2W infrared, rotary | `(lhp head=2W IR mode=rotary dia=78)` |

   This line is the job marker. It tells OctoBurn which laser and mode a job is meant for. A burn
   from a device without it is refused. `dia=` is the object's diameter and must match the rotary
   measurement. Do not add homing, origin or Z lines: OctoBurn does the focus and the origin.
8. For the two rotary devices, switch LightBurn's rotary on in that device; leave it off for the
   flat ones.

Connect the device. In OctoPrint, the status strip's **LightBurn** chip turns to **Connected**, and
the Activity log has a line "LightBurn connected from ...".

If it does not connect, see
[troubleshooting](TROUBLESHOOTING.md#lightburn-cannot-connect). The steps to a first burn are in
[first-time setup](FIRST_SETUP.md).

For the camera overlay in LightBurn and the tool that keeps LightBurn's devices in step with
OctoBurn, see the README: [Close-up camera](../README.md#close-up-camera-10w-head-camera-for-lightburn)
and [Keep LightBurn in sync](../README.md#keep-lightburn-in-sync).
