"""A Snapmaker 2.0 with the 3D print head, and an OctoPrint that streams a job to it through the
plugin's hooks: for the filament run-out tests.

FakePrintHead is the bed mesh tests' print head (fakes.FakePrintHead: M1006, M420 V with the
levelled mesh recorded from the real printer, a home that turns levelling on) with what a print
needs: an extruder (position, M82 / M83, G92, the firmware's cold-extrusion guard), heaters that
take time on the fake clock, M119 with the filament sensor lines as firmware 4.7.2 prints them, a
spool that can end after so many millimetres, and, when `patched`, the patched firmware's pushed
"Filament OUT T0" lines and its M115 capability. It records every command the plugin must never
send.

FilamentPrinter is the part of OctoPrint the plugin sees: the printer interface (pause, resume,
cancel, commands, temperatures, the counted job hold) and the serial side (every line goes through
the plugin's queuing, sending and sent hooks, every reply through the received hook; a start and a
resume ask the plugin's script hook, as OctoPrint's "beforePrintStarted" and "beforePrintResumed"
do). One line is on the wire at a time, with its replies, as on the real serial port. The job is
streamed in the caller's thread and time passes only on the fake clock. The bed mesh guard works
in threads of its own, as in OctoPrint: the job waits (settle) while one of them is at work, and
no job line goes out while the job is on hold.
"""
import logging
import threading

from fakes import FakeClock
from fakes import FakePrintHead as MeshPrintHead
from lhp_pkg.gcode import TAG as BRIDGE_TAG
from lhp_pkg.gcode import GcodeBridge

UNSAFE = ("G27", "M600", "M25", "M76")
GUARD_THREAD = "laserheightprobe-bedmesh"    # the bed mesh guard's threads (__init__.py)
GUARD_READS = ("M1006", "M420")              # what the guard asks the printer
M119_HEAD = ["Reporting endstop status", "x_min: open", "x_max: open", "y_min: open", "y_max: open",
             "z_min: open", "z_max: open", "z_probe_proximity_switch: open",
             "z_probe_left_optocoupler: open", "z_probe_right_optocoupler: open"]


class FakePrintHead(MeshPrintHead):

    def __init__(self, clock=None, patched=False, mesh="levelled", **kwargs):
        MeshPrintHead.__init__(self, mesh=mesh, **kwargs)
        self.clock = clock or FakeClock()
        self.patched = patched              # the firmware that pushes "Filament OUT T0" lines
        self.rotary = False
        self.z = 0.3
        self.e = 0.0
        self.e_relative = False             # M83
        self.feed = 1500.0
        self.nozzle, self.nozzle_target = 25.0, 0.0
        self.bed, self.bed_target = 25.0, 0.0
        self.filament = True                # filament at the switch
        self.empty_word = "TRIGGERED"       # what M119 prints with no filament
        self.fed = 0.0                      # net filament pushed through, mm
        self.ends_after = None              # the spool ends when `fed` reaches this
        self.unsafe = []                    # commands that must never arrive
        self.cold = []                      # extruder moves the firmware refused as too cold
        self.m119_s = 0.03                  # how long an M119 reply takes
        self.silent_m119 = 0                # this many M119s get no filament lines (a lost reply)
        self._thermal_at = self.clock.time()

    # -- heat: 3 C/s up, 1 C/s down, on the fake clock ------------------------------

    def _thermal(self):
        now = self.clock.time()
        dt, self._thermal_at = now - self._thermal_at, now
        for name in ("nozzle", "bed"):
            value, target = getattr(self, name), getattr(self, name + "_target") or 25.0
            if value < target:
                value = min(target, value + 3.0 * dt)
            else:
                value = max(target, value - 1.0 * dt)
            setattr(self, name, value)

    def set_filament(self, present):
        """Pull the filament out or push new filament in by hand."""
        changed = present != self.filament
        self.filament = present
        if present:
            self.ends_after = None
        return ["Filament %s T0" % ("IN" if present else "OUT")] if (changed and self.patched) else []

    def _sensor_word(self):
        other = "open" if self.empty_word == "TRIGGERED" else "TRIGGERED"
        return other if self.filament else self.empty_word

    def execute(self, command):
        self._thermal()
        words = command.split()
        code = words[0].upper() if words else ""
        params = {}
        for word in words[1:]:
            try:
                params[word[0].upper()] = float(word[1:])
            except ValueError:
                pass
        extra = []
        if code in ("M105", "M119", "M114", "M115", "M412"):    # answered here: the base class runs the hooks for the rest
            for hook in list(self.hooks):
                hook(self, command)
        if code in UNSAFE:
            self.unsafe.append(command)
        if code in ("G0", "G1"):
            if "F" in params:
                self.feed = params["F"]
            if "E" in params:
                relative = self.e_relative or self.relative
                target = self.e + params["E"] if relative else params["E"]
                if self.nozzle < 170.0:
                    self.cold.append(command)
                    extra.append("echo: cold extrusion prevented")
                else:
                    self.fed += target - self.e
                    if self.filament and self.ends_after is not None and self.fed >= self.ends_after:
                        extra += self.set_filament(False)
                self.e = target                     # the firmware behaves as if the move took place
        elif code == "M82":
            self.e_relative = False
        elif code == "M83":
            self.e_relative = True
        elif code == "G92":
            if "E" in params:
                self.e = params["E"]
        elif code in ("M104", "M109"):
            if "S" in params:
                self.nozzle_target = params["S"]
            if code == "M109" and self.nozzle < self.nozzle_target:
                self.clock.sleep((self.nozzle_target - self.nozzle) / 3.0)
                self._thermal()
        elif code in ("M140", "M190"):
            if "S" in params:
                self.bed_target = params["S"]
        if code == "M105":
            self.sent.append(command)
            return ["ok T:%.1f /%.1f B:%.1f /%.1f @:0 B@:0" % (self.nozzle, self.nozzle_target, self.bed,
                                                               self.bed_target)]
        if code == "M119":
            self.sent.append(command)
            self.clock.sleep(self.m119_s)
            if self.silent_m119:
                self.silent_m119 -= 1
                return ["ok"]
            word = self._sensor_word()
            return M119_HEAD + ["filament_extruder0: %s" % word, "filament_extruder1: %s" % word, "ok"]
        if code == "M114":
            self.sent.append(command)
            return ["X:%.2f Y:%.2f Z:%.2f E:%.2f Count X:%d Y:%d Z:%d B:0"
                    % (self.x, self.y, self.z, self.e, int(round(self.x * 400)), int(round(self.y * 400)),
                       int(round(self.z * self.steps))), "ok"]
        if code == "M115":
            self.sent.append(command)
            name = "SM2-4.7.2-ob1" if self.patched else "SM2-4.7.2"
            return ["FIRMWARE_NAME:Marlin %s (Github) SOURCE_CODE_URL:... PROTOCOL_VERSION:1.0" % name,
                    "Cap:EEPROM:1"] + (["Cap:FILAMENT_SENSOR_REPORT:1"] if self.patched else []) + ["ok"]
        if code == "M412":
            self.sent.append(command)
            return ["echo:Filament runout ON"] + (
                ["echo:Filament %s T0" % ("IN" if self.filament else "OUT")] if self.patched else []) + ["ok"]
        replies = MeshPrintHead.execute(self, command)
        return replies[:-1] + extra + replies[-1:]


class Bus(object):
    def __init__(self):
        self.fired = []

    def fire(self, event, payload=None):
        self.fired.append((event, payload))


class Messages(object):
    def __init__(self):
        self.sent = []

    def send_plugin_message(self, identifier, payload):
        self.sent.append(payload)

    def of(self, kind="filament"):
        return [m for m in self.sent if m.get("type") == kind]


class GlobalSettings(object):
    """OctoPrint's own settings object, as far as the plugin looks: the GCODE scripts."""

    def __init__(self, printer):
        self.printer = printer

    def loadScript(self, kind, name, source=False):
        return "\n".join(self.printer.scripts.get(name) or []) or None


class FilamentPrinter(object):

    def __init__(self, machine, folder=None):
        self.machine = machine
        self.plugin = None
        self.state = "operational"
        self.job, self.cursor = [], 0
        self.wire = []                      # (command, tags) of every line that reached the printer
        self.dropped = []                   # lines a hook kept back
        self.events = []
        self.holds = []                     # every set_job_on_hold, in the order asked
        self.held = 0                       # OctoPrint counts them: the job streams only at 0
        self.folder = folder                # where the job's file is written (the guard may read its start)
        self.file = None
        self.start_scripts = []             # what the plugin's script hook gave for "beforePrintStarted"
        self._port = threading.RLock()      # the serial line: one command and its replies at a time
        self.scripts = dict(afterPrintPaused=[], beforePrintResumed=[],
                            afterPrintCancelled=["M84", "M104 S0", "M140 S0", "M106 S0"])
        self.between = None                 # called after every job line (the tests' clock and tick)

    # -- OctoPrint's printer interface ------------------------------------------------

    def is_operational(self):
        return self.state != "offline"

    def is_printing(self):
        return self.state in ("printing", "resuming")

    def is_paused(self):
        return self.state == "paused"

    def is_pausing(self):
        return False

    def is_cancelling(self):
        return False

    def get_current_temperatures(self):
        m = self.machine
        m._thermal()
        return dict(tool0=dict(actual=round(m.nozzle, 1), target=m.nozzle_target, offset=0),
                    bed=dict(actual=round(m.bed, 1), target=m.bed_target, offset=0))

    def set_job_on_hold(self, value, blocking=True):
        self.holds.append(value)
        self.held += 1 if value else -1
        assert self.held >= 0, "a job hold was released that had not been taken"
        return True

    def get_current_job(self):
        return dict(file=self.file or {})

    def commands(self, commands, tags=None, force=False):
        if isinstance(commands, str):
            commands = [commands]
        for command in commands:
            self._send(command, set(tags or ()))

    def pause_print(self, *args, **kwargs):
        if self.state != "printing":
            return
        self.state = "paused"
        for line in ["M400", "M114"]:       # "log position on pause"
            self._send(line, {"trigger:pause"})
        for line in self.scripts["afterPrintPaused"]:
            self._send(line, {"source:script", "script:afterPrintPaused"})
        self._event("PrintPaused")

    def resume_print(self, *args, **kwargs):
        if self.state != "paused":
            return
        self.state = "resuming"
        lines = list(self.scripts["beforePrintResumed"])
        extra = self.plugin.gcode_script(self, "gcode", "beforePrintResumed")
        if extra:
            lines = list(extra[0] or []) + lines + list(extra[1] or [])
        for line in lines:
            self._send(line, {"source:script", "script:beforePrintResumed"})
        if self.state == "resuming":
            self.state = "printing"
        self._event("PrintResumed")

    def cancel_print(self, *args, **kwargs):
        if self.state not in ("printing", "paused"):
            return
        self.state = "operational"
        for line in self.scripts["afterPrintCancelled"]:
            self._send(line, {"source:script", "script:afterPrintCancelled"})
        self._event("PrintCancelled")
        self._event("PrintFailed")

    # -- the job and the serial side ---------------------------------------------------

    def _event(self, name):
        self.events.append(name)
        self.plugin.on_event(name, {})

    def start(self, lines):
        """As OctoPrint starts a print: the plugin's script hook is asked for "beforePrintStarted"
        from inside the start, before any line of the job, then the PrintStarted event fires."""
        self.job, self.cursor = list(lines), 0
        if self.folder is not None:
            with open(str(self.folder / "job.gcode"), "w") as handle:
                handle.write("\n".join(self.job) + "\n")
            self.file = dict(path="job.gcode", origin="local", name="job.gcode")
        self.state = "printing"
        with self._port:
            # OctoPrint queues the PrintStarted event before it asks for the script, and its events
            # arrive in order: the printer has answered nothing of the guard's before this one is in
            self.start_scripts.append(self.plugin.gcode_script(self, "gcode", "beforePrintStarted"))
            self._event("PrintStarted")
        self.settle()

    def settle(self, timeout=20.0):
        """Wait until the bed mesh guard's threads have finished what they are doing: in OctoPrint
        the job is on hold meanwhile, so nothing of the job happens before they are done."""
        me = threading.current_thread()
        for thread in threading.enumerate():
            if thread.name == GUARD_THREAD and thread is not me:
                thread.join(timeout)
                assert not thread.is_alive(), "the bed mesh guard did not finish"

    def run(self, lines=None):
        """Send job lines until the job pauses or ends. Returns True when it ended."""
        while self.state == "printing" and self.cursor < len(self.job) and (lines is None or lines > 0):
            self.settle()
            if self.state != "printing":
                break                                            # the guard cancelled the print
            assert self.held == 0, "the job is on hold (%d) with nothing at work: it would never go on" % self.held
            line = self.job[self.cursor]
            self.cursor += 1
            self._send(line, {"source:file", "fileline:%d" % self.cursor})
            self.settle()
            if lines is not None:
                lines -= 1
            if self.between is not None and self.state == "printing":
                self.between(self)
        if self.state == "printing" and self.cursor >= len(self.job):
            self.state = "operational"
            self._event("PrintDone")
            return True
        return False

    def _send(self, command, tags):
        p = self.plugin
        gcode = command.split()[0].upper() if command.split() else None
        result = p.gcode_queuing(self, "queuing", command, None, gcode, tags=tags)
        if result is None:
            entries = [(command, tags)]
        elif isinstance(result, tuple) and result and result[0] is None:
            self.dropped.append(command)
            return
        else:
            entries = []
            for entry in (result if isinstance(result, list) else [result]):
                entry = entry if isinstance(entry, tuple) else (entry,)
                entries.append((entry[0], set(entry[2]) if len(entry) > 2 and entry[2] else tags))
        for line, line_tags in entries:
            code = line.split()[0].upper() if line.split() else None
            if p.gcode_sending(self, "sending", line, None, code, tags=line_tags) is not None:
                self.dropped.append(line)
                continue
            with self._port:
                self.wire.append((line, line_tags))
                p.gcode_sent(self, "sent", line, None, code, tags=line_tags)   # written to the port ...
                replies = self.machine.execute(line)                           # ... then the printer acts on it
                for reply in replies:
                    p.gcode_received(self, reply)

    def push(self, lines):
        """Lines the firmware sends unasked."""
        for line in lines:
            self.plugin.gcode_received(self, line)

    def lines(self, since=0):
        return [command for command, _ in self.wire[since:]]

    def job_lines(self, since=0):
        return [command for command, tags in self.wire[since:] if "source:file" in tags]

    def guard_reads(self, since=0):
        """The bed mesh guard's readings of the mesh: each is the bridge's M1006, M420 V, M400, M114
        and its marker, in one piece. Returns the index in the wire where each began."""
        return [since + i for i, (command, tags) in enumerate(self.wire[since:])
                if command == "M420 V" and BRIDGE_TAG in tags]

    def others(self, since=0):
        """What reached the printer that was neither a line of the job nor one of the guard's
        readings of the mesh."""
        skip = set()
        for at in self.guard_reads():
            skip.update(range(at - 1, at + 4))
        return [command for i, (command, tags) in enumerate(self.wire) if i >= since and i not in skip
                and "source:file" not in tags]


class Files(object):
    """OctoPrint's file manager, as far as the plugin looks: where a job's file is on disk."""

    def __init__(self, folder):
        self.folder = folder

    def path_on_disk(self, origin, path):
        return str(self.folder / path)


class FilamentRig(object):
    """The plugin on a FilamentPrinter on a FakePrintHead, with the monitor ready to use: polarity
    learned, lengths set, the print head detected. Spawned work runs at once.

    Everything else is as shipped, the bed mesh guard included (mesh_guard "hold"): the printer has
    a levelled bed mesh and, as after every power-up, levelling is off until the job's own G28. A
    job therefore has to home before it moves, as a sliced file does. `detected` naming a laser
    fits that laser (and the firmware's placeholder mesh that comes with it)."""

    def __init__(self, module, tmp_path, patched=False, settings=None, detected="3DP", mesh="levelled"):
        from test_plugin import FakeSettings
        self.clock = FakeClock()
        self.machine = FakePrintHead(clock=self.clock, patched=patched, mesh=mesh)
        self.machine.power_cycle()                              # levelling is off until a home
        if detected and "LASER" in detected:
            self.machine.fit_laser(detected)
        self.printer = FilamentPrinter(self.machine, folder=tmp_path)
        self.messages, self.bus = Messages(), Bus()
        p = self.plugin = module.LaserHeightProbePlugin()
        p._settings = FakeSettings(p.get_settings_defaults())
        p._settings.values.update(esp_url="http://laserprobe.test", filament_monitor=True,
                                  filament_polarity_learned=1.0, filament_lengths_set=True,
                                  filament_poll_timed=1.0, filament_poll_ms=30.0)
        p._settings.values.update(settings or {})
        p._settings.settings = GlobalSettings(self.printer)
        p._printer = self.printer
        p._plugin_manager = self.messages
        p._event_bus = self.bus
        p._logger = logging.getLogger("plugin")
        p._identifier = "laserheightprobe"
        p.get_plugin_data_folder = lambda: str(tmp_path)
        p._clock = self.clock
        p._bridge = GcodeBridge(self.printer, logging.getLogger("bridge"))
        p._file_manager = Files(tmp_path)
        p._note_homed_head = lambda wait=40.0: None             # the sent hook's 40 s look at the laser after a G28
        if detected:
            p._detected = dict(toolhead=detected, laser="LASER" in detected, module=None, rotary=False)
        self.printer.plugin = p
        self.fil = p._fil()
        self.fil.spawn = lambda target, name: target()
        self.printer.between = self.step

    def threaded(self):
        """Spawned work in threads of its own, as in OctoPrint; join() waits for it. The fakes are
        not made for two threads at once, so the tests join before they go on."""
        import threading
        self.threads = []

        def spawn(target, name):
            thread = threading.Thread(target=target, name=name, daemon=True)
            self.threads.append(thread)
            thread.start()
        self.fil.spawn = spawn
        return self

    def join(self):
        for thread in list(getattr(self, "threads", [])):
            thread.join(20)
            assert not thread.is_alive(), thread.name
            self.threads.remove(thread)

    def step(self, printer=None):
        """Between two lines of the job: a second passes and the monitor's clock ticks."""
        self.clock.sleep(1.0)
        self.fil.tick()
        self.join()

    def wait(self, seconds, step=1.0):
        """Time passes while nothing is sent by the job (a pause): the clock ticks every second."""
        left = seconds
        while left > 0:
            self.clock.sleep(min(step, left))
            left -= step
            self.fil.tick()

    def api(self, command, **data):
        try:
            return getattr(self.plugin, "_api_" + command)(data)
        finally:
            self.join()

    def notices(self, level=None):
        return [m for m in self.messages.of("filament") if level is None or m["level"] == level]
