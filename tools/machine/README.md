# Machine tools (fork-only, development)

Small scripts used to collect photogrammetry data from a real Snapmaker 2.0 A350 through OctoPrint
and the touchscreen. They are not part of the plugin.

- `m114.py`: read-only. Work position, step counters, machine position and the active work offset.
- `cam.py OUTDIR x,y,z ...`: head-camera photos at machine poses. Sends only `G90`/`G0`; refuses any
  pose below machine Z 100 or outside the bed; works in machine coordinates whatever work origin is set.
- `thick.py OUT.csv x,y ...`: touchscreen red-dot thickness readings at head positions. The
  touchscreen moves the head itself (to machine Z 170 on the test machine) and leaves its stored
  work origin active afterwards.

Configuration by environment: `OCTOPRINT_HOST` (host:port), `OCTOPRINT_KEY_FILE` (file holding an
OctoPrint API key), `SNAPMAKER_TOUCHSCREEN` (base URL). Needs `websocket-client`.
The machine constants in `m114.py` (steps/mm, counter zero) were measured on one machine.
