# Security

OctoBurn drives a Class 4 laser. Please report anything that could make it move or fire when it
should not, or that exposes the printer, privately through GitHub's "Report a vulnerability"
(Security tab), not in a public issue.

These gaps are by design. The README covers them under "Access and authentication":

- The LightBurn bridge (GRBL over TCP, port 2323) has no authentication or encryption, because
  LightBurn cannot send credentials. It accepts only the addresses in `bridge_allow`, and drops a
  connection that speaks HTTP, so a web page open on an allowed computer cannot use it. Firewall
  it to the LightBurn computer and tunnel it over SSH for anything beyond the LAN.
- The job queue drives LightBurn over its UDP remote: port 19840 on the LightBurn computer, with replies to
  19841 on the OctoPrint host. LightBurn offers no authentication there. Replies are taken only from
  LightBurn's address, which can be spoofed on the LAN. Firewall both ports to those two computers.
- Four camera addresses are served without a login or an API key, because LightBurn's network
  camera cannot send one: `headcam.jpg`, `closeup.jpg`, `headcam.mjpg` and `closeup.mjpg` under
  `/plugin/laserheightprobe/`. They only show the last overview photo and the last close-up
  image of the bed, never move the head, and at most 8 streams are open at once. Anyone who
  can reach OctoPrint can see them.

Everything else the plugin serves needs a login or an API key:

- The other files under `/plugin/laserheightprobe/` (`closeup_preview.jpg`,
  `closeup_board.png`, `closeup_board.pdf`, `closeup_crosses.svg`, `closeup_markers.lbrn2`,
  `closeup_markers.svg`, `focus_ladder.gcode`,
  `focus_ladder.json`, `closeup_calib/<session>/<n>.jpg`, `markers/<session>/seen.json`,
  `burns/<id>.jpg`) need the plugin's VIEW permission. A session or burn name is checked against
  a strict pattern before any file is looked for; one that does not match is answered 404.
- `focus_ladder.gcode` is a G-code file that fires the laser when it is printed, and printing a
  file does not go through the LightBurn bridge's arm. The plugin only hands the file out: it
  never uploads it to OctoPrint's files, selects it or starts it, and asking for it sends nothing
  to the printer. Whoever may upload and print files in OctoPrint can fire the laser with any
  G-code file, this one or their own, so give OctoPrint's own file and print permissions only
  to people you would hand the machine to.
- The API (`/api/plugin/laserheightprobe`): reading the status and the commands that only read
  or stop (`abort`, `purifier_stop`, `table`, `grid`, `probe_status`, `markers_last`,
  `rotary_template`, `mesh_compare`) need VIEW; every command that moves the head, changes
  a setting or a stored result, or arms the laser needs PROBE.
- Every number a command takes is checked before anything moves; a value that is not a finite
  number, or is outside its range, is refused.
- The probe board's ESPHome web server has no authentication. Keep it on a trusted network.
