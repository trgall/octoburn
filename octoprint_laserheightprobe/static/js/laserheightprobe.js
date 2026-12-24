$(function () {
    var PLUGIN = "laserheightprobe";

    function errorText(response) {
        if (response && response.responseJSON && response.responseJSON.error) {
            return response.responseJSON.error;
        }
        return (response && response.statusText) || "failed";
    }

    // Pop-ups show their title and text as HTML, and both can carry text that came from the
    // printer, a G-code file or the server (a refused line is quoted in full). Every pop-up goes
    // through notify(), which escapes them: nothing in a message is ever markup.
    function escapeHtml(text) {
        return String(text === null || text === undefined ? "" : text)
            .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
    }

    function notify(title, text, type, hide) {
        return new PNotify({title: escapeHtml(title || "OctoBurn"), text: escapeHtml(text), type: type, hide: !!hide});
    }

    function stamp(text) {
        var now = new Date();
        function two(v) { return (v < 10 ? "0" : "") + v; }
        return two(now.getHours()) + ":" + two(now.getMinutes()) + ":" +
               two(now.getSeconds()) + "  " + text;
    }

    function number(value) {
        if (value === null || value === undefined || value === "") return null;
        var n = parseFloat(value);
        return isNaN(n) ? null : n;
    }

    function LaserHeightProbeViewModel(parameters) {
        var self = this;

        self.loginState = parameters[0];
        self.access = parameters[1];
        self.printerState = parameters[2];
        self.settingsVM = parameters[3];            // OctoPrint's settings dialog: the Setup page's "Go there" opens it

        self.running = ko.observable(false);
        self.mode = ko.observable("");
        self.message = ko.observable("");
        self.done = ko.observable(0);
        self.total = ko.observable(0);
        self.log = ko.observable("");
        self.error = ko.observable("");
        self.settingsError = ko.observable("");
        self.damagedText = ko.observable("");       // stored files the server could not read, from the status
        self.frameInfo = ko.observable({});         // the status' "frame": the machine's travel against the recorded one
        self.kitInfo = ko.observable({});           // the status' "kit": the touchscreen's kit setting against the owner's answer
        self.espUrl = ko.observable("");
        self.setupConfirmed = ko.observable(false);
        self.heightsMissing = ko.observableArray([]);
        self.safeZInput = ko.observable("");
        self.zFloorInput = ko.observable("");
        self.tapTestEnabled = ko.observable(true);
        self.waitingForTap = ko.observable(false);
        self.dxInput = ko.observable("");
        self.dyInput = ko.observable("");

        // Probe here (the panel in the Control tab)
        self.sessionOk = ko.observable(false);
        self.sessionReason = ko.observable("");
        self.panelError = ko.observable("");
        self.hereRows = ko.observableArray([]);
        self.hereText = ko.observable("");
        self.hereLast = ko.observable(null);
        self.hereCopyMessage = ko.observable("");
        self.hereMaxDescent = ko.observable(10);
        self.hereArea = ko.observable("point");
        self.hereRepeatN = ko.observable(5);
        // Flat bed: start Probe here from an object's height above the bed (like the rotary's
        // known diameter). Empty: probe from where the head was jogged.
        self.hereHeight = ko.observable("");
        self.flatBedZ = ko.observable(null);
        self.hereBedText = ko.pureComputed(function () {
            if (self.flatBedZ() === null) return "(no bed yet)";
            var p = self.uiPlatform();
            return "(bed Z" + (Number(self.flatBedZ()) + p).toFixed(3) + (p ? ", the top of the " + p + " mm fitted on it" : "") + ")";
        });
        self.hereSquareSize = ko.observable(3);
        self.hereSquareN = ko.observable(3);
        var hereSquareLoaded = false;
        self.panelPlace = "";
        self.uiPanelInSidebar = ko.observable(false);   // the panel fell back to the sidebar, under the state line
        var controlTabActive = false;

        self.probeStatus = ko.observable({});
        // Is a probe board set up (its address in the settings)? The probe is a home-made part: an
        // owner without one clears the address, and everything that needs the probe says so and is
        // switched off, instead of failing with "not reachable". Nothing is hidden from an owner
        // who has one. True until the settings have been read, so nothing flickers on load.
        self.probeConfigured = ko.observable(true);
        self.probeBoardText = ko.pureComputed(function () {
            var s = self.probeStatus() || {};
            if (!self.probeConfigured()) return "No probe board set up";
            return s.reachable === false ? "Probe board not answering" : (s.reachable ? "Probe board ok" : "Probe board: not asked yet");
        });
        self.probeNeedText = ko.pureComputed(function () {
            return self.probeConfigured() ? "The probe buttons need a tap test this session (Control tab panel)."
                : "These buttons need the probe board, and none is set up (Settings > OctoBurn > Probe board).";
        });
        self.checking = ko.observable(false);
        self.checkResult = ko.observable("");

        self.pointsText = ko.observable("");
        self.gridX0 = ko.observable(50);
        self.gridY0 = ko.observable(50);
        self.gridX1 = ko.observable(150);
        self.gridY1 = ko.observable(150);
        self.gridNx = ko.observable(3);
        self.gridNy = ko.observable(3);

        self.modules = ko.observableArray([]);
        self.selectedModule = ko.observable();
        self.calibration = ko.observable({});
        self.calibX = ko.observable(160);
        self.calibY = ko.observable(160);
        self.laserFocusZ = ko.observable("");
        self.laserMachineZ = null;
        self.touchZ = ko.observable("");
        self.focalDistance = ko.observable("");
        self.touchMachineZ = null;
        self.cardThickness = ko.observable(loadCard());
        self.calibrationReport = ko.observable(null);
        self.typedOffset = ko.observable("");
        self.offsetMessage = ko.observable("");
        self.offsetWarning = ko.observable(false);

        self.last = ko.observable(null);
        self.rows = ko.observableArray([]);
        self.tableText = ko.observable("");
        self.tableModule = ko.observable(null);
        self.datumText = ko.observable("");
        self.copyMessage = ko.observable("");
        self.heightMap = ko.observable(null);
        self.meshState = ko.observable({});

        // What the printer says is fitted (M1006, M114 B, M2002 S1), the bridge and the rotary.
        self.detected = ko.observable(null);
        self.bridge = ko.observable({});
        // the close-up camera
        self.closeupInfo = ko.observable({});
        self.purifierInfo = ko.observable({});
        self.dotInfo = ko.observable({});
        self.headSwapInfo = ko.observable({});
        self.obstacles = ko.observableArray([]);
        self.obstaclesText = ko.pureComputed(function () {
            var o = self.obstacles();
            if (!o.length) return "No obstacles marked.";
            return o.length + " obstacle" + (o.length === 1 ? "" : "s") + ": " + o.map(function (b) {
                return (b.name || "object") + " " + b.top + " mm at X" + Math.round(b.box[0]) + "-" + Math.round(b.box[2]) +
                    " Y" + Math.round(b.box[1]) + "-" + Math.round(b.box[3]);
            }).join("; ");
        });
        self.headSwapMessage = ko.observable("");
        self.headSwapReady = ko.pureComputed(function () {
            var w = self.headSwapInfo() || {};
            return !(w.mesh_loaded || w.thermal === "disabled");
        });
        self.headSwapText = ko.pureComputed(function () {
            var w = self.headSwapInfo() || {}, parts = [];
            if (w.mesh_loaded) parts.push("the laser height map is still loaded instead of the print mesh");
            if (w.thermal === "disabled") parts.push("ThermalRunaway is off (it was turned off for the laser)");
            var text = parts.join("; ") + ". Heating is refused until both are fixed.";
            return text.charAt(0).toUpperCase() + text.slice(1);
        });
        self.doorInfo = ko.observable(null);
        self.doorOpen = ko.pureComputed(function () { var d = self.doorInfo(); return !!(d && d.state === "open"); });
        // The red dot is used from four panes: each says what it did on its own pane (one message
        // used to show on the Burn and Camera panes at once, and not at all on the other two).
        self.dotMessage = ko.observable("");            // Camera: the height at the box
        self.focusMessage = ko.observable("");          // Burn: focusing
        self.mapMessage = ko.observable("");            // Surface: making and changing the map
        self.obstacleMessage = ko.observable("");       // Camera: marking and clearing obstacles
        self.dotBusy = ko.observable(false);
        self.purifierMessage = ko.observable("");
        self.closeupBox = ko.observable(null);          // {x0, y0, x1, y1} in LightBurn mm
        self.closeupHeight = ko.observable("0");
        self.closeupStandoff = ko.observable("");
        self.closeupPlanData = ko.observable(null);
        self.closeupT = ko.observable(Date.now());
        self.closeupImage = ko.observable(null);        // is there a photo to show? null: not known yet
        self.closeupMessage = ko.observable("");
        self.closeupCalibClear = ko.observable(false);
        self.closeupCalibMessage = ko.observable("");
        self.closeupCalibBoard = ko.observable("a4");      // or "large": 13 x 17 squares of 20 mm, fills the bed; or "split": two Letter sheets
        self.closeupCalibPaper = ko.observable(0.1);       // mm: the board's thickness
        // How the newest board photos are solved. Filled from the status (calibSeed): the server's
        // way for that board, or what the last solve of those photos used.
        self.closeupCalibRefine = ko.observable(false);    // an uneven or stretched print: place every corner from the photos
        self.closeupCalibHeights = ko.observable(true);    // with it: each corner's height too (a board that does not lie flat)
        self.closeupCalibRuler = ko.observable(true);      // the head's moves measure the print's size and the bed's slope
        self.closeupCalibLarge = ko.pureComputed(function () { return self.closeupCalibBoard() !== "a4"; });   // photographed from Z80 to the top of the travel
        self.markersMessage = ko.observable("");
        self.markersSize = ko.observable(16);              // mm: the printed markers' side
        self.markersPaper = ko.observable(0.1);            // mm: the sheet's thickness
        self.markersZ = ko.observable(150);                // head Z for the photo over each marker
        var closeupDrag = null;
        self.rotary = ko.observable(null);
        self.handPointer = ko.observable(null);
        self.offsetPin = ko.observable(null);
        self.offsetResult = ko.observable(null);
        self.laserMessage = ko.observable("");
        var rotaryGuessed = false;                       // prefilled once from the last measurement
        self.rotaryFrom = ko.observable(30);          // guesses: the walks find the real ends
        self.rotaryTo = ko.observable(215);
        self.rotaryChuckLimit = ko.observable("");     // blank: the rotary body (rotary_head_y_limit)
        self.rotaryKnown = ko.observable("");

        var refreshing = false;      // set while the server's state is copied in
        var positionZ = null;        // the focus Z text that came from "Use current Z"

        // The buttons that move the machine need the PROBE permission. The server refuses
        // without it either way; hiding them keeps the page honest about what this user may do.
        self.canProbe = ko.pureComputed(function () {
            return self.loginState.hasPermission(
                self.access.permissions.PLUGIN_LASERHEIGHTPROBE_PROBE);
        });

        self.readyText = ko.pureComputed(function () {
            if (!self.printerState.isOperational()) return "The printer is not connected.";
            if (self.printerState.isPrinting() || self.printerState.isPaused()) {
                return "The printer is busy with a job.";
            }
            if (!self.canProbe()) return "You do not have permission to run this.";
            if (!self.probeConfigured()) return "This needs the probe board, and none is set up (Settings > OctoBurn > Probe board).";
            if (self.settingsError()) return "Fix the settings first.";
            if (self.heightsMissing().length) return "Set Safe Z and Z floor first (Heights, further down this page).";
            return "";
        });

        self.printerReady = ko.pureComputed(function () {
            return self.printerState.isOperational() && !self.printerState.isPrinting() &&
                   !self.printerState.isPaused();
        });

        // square, diamond, a line along X or Y: the head moves between points
        self.patternArea = ko.pureComputed(function () {
            return ["square", "diamond", "x", "y"].indexOf(self.hereArea()) >= 0;
        });
        self.patternCount = ko.pureComputed(function () {
            var n = parseInt(self.hereSquareN(), 10) || 0;
            return (self.hereArea() === "x" || self.hereArea() === "y") ? n : n * n;
        });
        self.probeButtonText = ko.pureComputed(function () {
            var area = self.hereArea();
            return {square: "Probe square", diamond: "Probe diamond", x: "Probe X line", y: "Probe Y line",
                    repeat: "Probe " + self.hereRepeatN() + " times"}[area] || "Probe here";
        });

        self.canProbeHere = ko.pureComputed(function () {
            return self.canProbe() && !self.running() && self.printerReady() && self.sessionOk() && self.probeConfigured();
        });

        self.canStart = ko.pureComputed(function () {
            return !self.running() && self.setupConfirmed() && self.readyText() === "";
        });

        self.percent = ko.pureComputed(function () {
            return self.total() ? Math.round(100 * self.done() / self.total()) : 0;
        });

        self.yesNo = function (value) {
            return value === true ? "yes" : (value === false ? "no" : "?");
        };

        self.num = function (value, signed) {
            if (value === null || value === undefined) return "-";
            return (signed && value >= 0 ? "+" : "") + value.toFixed(3);
        };

        self.moduleLabel = function (m) {
            return m.name + (m.focus_offset === null || m.focus_offset === undefined
                ? " (not calibrated)" : " (" + self.num(m.focus_offset, true) + " mm)");
        };

        self.selectedOffsetText = ko.pureComputed(function () {
            var name = self.selectedModule(), found = null;
            self.modules().forEach(function (m) { if (m.name === name) found = m; });
            if (!found) return "";
            return found.focus_offset === null || found.focus_offset === undefined
                ? "Not calibrated yet: focus Z stays blank, LightBurn offsets still work."
                : "Focus offset " + self.num(found.focus_offset, true) + " mm.";
        });

        self.heightsText = ko.pureComputed(function () {
            // by the fields' own labels, never the settings' keys
            var missing = self.heightsMissing().map(function (key) { return {safe_z: "Safe Z", z_floor: "Z floor"}[key] || key; });
            if (!missing.length) return "";
            return missing.join(" and ") + (missing.length === 1 ? " is not set yet. Set it" : " are not set yet. Set both") +
                " here before measuring the points.";
        });

        function selected() {
            var name = self.selectedModule(), found = null;
            self.modules().forEach(function (m) { if (m.name === name) found = m; });
            return found;
        }

        self.xyMissing = ko.pureComputed(function () {
            var m = selected();
            return !!m && (m.dx === null || m.dx === undefined);
        });

        self.hasReference = ko.pureComputed(function () {
            var c = self.calibration();
            return c && c.z_ref !== null && c.z_ref !== undefined;
        });

        self.calibrationText = ko.pureComputed(function () {
            var c = self.calibration();
            if (!self.hasReference()) return "No reference touch yet.";
            return "Reference: X" + c.x.toFixed(2) + " Y" + c.y.toFixed(2) + ", probe trigger Z" +
                   c.z_ref.toFixed(3) + (c.time ? ", " + new Date(c.time * 1000).toLocaleString() : "") + ".";
        });

        self.resultCaption = ko.pureComputed(function () {
            var r = self.last();
            if (!r) return "";
            var text = new Date(r.finished * 1000).toLocaleString() + ". ";
            if (!r.complete) text += "Incomplete: the job stopped before the last point. ";
            text += "Trigger Z is the height of the step at which the probe touched; the true touch is within one " +
                    "fine step (" + r.fine_step + " mm) above it. ";
            text += self.tableModule() ? "Focus Z for " + self.tableModule() + ". " : "";
            text += "LightBurn Z offset: focus here minus focus at the datum; positive = higher.";
            return text;
        });

        // -- helpers --------------------------------------------------------

        function command(name, data) {
            return OctoPrint.simpleApiCommand(PLUGIN, name, data || {});
        }

        function fail(target) {
            return function (response) { (target || self.error)(errorText(response)); };
        }

        self.append = function (line) {
            self.log(self.log() + line + "\n");
            var pane = document.getElementById("laserheightprobe_log");
            if (pane) {
                window.setTimeout(function () { pane.scrollTop = pane.scrollHeight; }, 0);
            }
        };

        function showTable(table) {
            self.rows((table && table.rows) || []);
            self.tableText((table && table.text) || "");
            self.tableModule((table && table.module) || null);
            var datum = "";
            ((table && table.rows) || []).forEach(function (r) { if (r.is_datum) datum = String(r.index); });
            refreshing = true;
            self.datumText(datum);
            refreshing = false;
        }

        // -- the probe by hand ------------------------------------------------

        self.readProbe = function () {
            if (!self.probeConfigured()) { self.probeStatus({configured: false}); return; }   // nothing to ask
            command("probe_status").done(function (status) { self.probeStatus(status || {}); })
                .fail(function (response) { self.probeStatus({error: errorText(response)}); });
        };

        self.probeButton = function (name) {
            command(name).done(self.readProbe).fail(fail());
        };

        self.checkWiring = function () {
            self.checking(true);
            self.checkResult("Testing...");
            command("check").done(function (data) {
                self.checkResult(data.ok ? "Wiring test passed." : "Wiring test failed.");
            }).fail(function (response) {
                self.checkResult("Wiring test could not run: " + errorText(response));
            }).always(function () { self.checking(false); self.readProbe(); });
        };

        // -- points -----------------------------------------------------------

        self.savePoints = function () {
            command("save_points", {text: self.pointsText()}).done(function (data) {
                self.error("");
                self.append(stamp("Saved " + data.count + " points."));
            }).fail(fail());
        };

        self.addPosition = function () {
            command("position").done(function (pos) {
                var line = pos.pin_x.toFixed(2) + " " + pos.pin_y.toFixed(2);
                var text = self.pointsText().replace(/\s+$/, "");
                self.pointsText((text ? text + "\n" : "") + line);
            }).fail(fail());
        };

        self.captureHeight = function (which) {
            command("set_height", {which: which}).done(function () { self.error(""); self.refresh(); })
                .fail(fail());
        };

        self.saveHeight = function (which, value) {
            if (number(value) === null) { self.error("Type a number, or use the current Z."); return; }
            command("set_height", {which: which, value: number(value)})
                .done(function () { self.error(""); self.refresh(); }).fail(fail());
        };

        self.saveXy = function () {
            command("set_xy_offset", {module: self.selectedModule(), dx: number(self.dxInput()),
                                      dy: number(self.dyInput())})
                .done(function () { self.error(""); self.refresh(); }).fail(fail());
        };

        self.clearXy = function () {
            command("set_xy_offset", {module: self.selectedModule(), clear: true})
                .done(function () { self.refresh(); }).fail(fail());
        };

        self.setOdMode = function () {
            if (!window.confirm("Set the probe output to open drain? This is stored in the probe. " +
                                "Only needed if the white wire measured 5 V.")) return;
            command("set_od_mode").done(function () {
                self.checkResult("Open-drain mode sent.");
            }).fail(fail());
        };

        function showModuleXy() {
            var m = selected();
            self.dxInput(m && m.dx !== null && m.dx !== undefined ? m.dx : "");
            self.dyInput(m && m.dy !== null && m.dy !== undefined ? m.dy : "");
        }

        self.makeGrid = function () {
            command("grid", {x0: self.gridX0(), y0: self.gridY0(), x1: self.gridX1(),
                             y1: self.gridY1(), nx: self.gridNx(), ny: self.gridNy()})
                .done(function (data) { self.pointsText(data.text); self.error(""); })
                .fail(fail());
        };

        self.selectedModule.subscribe(function (name) {
            showModuleXy();
            if (refreshing || !name) return;
            command("select_module", {name: name}).done(function () { self.loadTable(); })
                .fail(fail());
        });

        // -- height map -----------------------------------------------------------

        // The mesh as rows for the table: back row (highest Y index) first, shaded by height.
        self.meshRows = ko.pureComputed(function () {
            var m = self.heightMap();
            if (!m || !m.nodes) return [];
            var n = m.nodes.length, top = m.range || 1, rows = [];
            for (var j = n - 1; j >= 0; j--) {
                var row = [];
                for (var i = 0; i < n; i++) {
                    var v = m.nodes[i][j], t = Math.max(0, Math.min(1, v / top));
                    row.push({
                        text: v.toFixed(1),
                        colour: "hsl(" + Math.round(220 - 200 * t) + ", 70%, " + (v < 0 ? 92 : 80) + "%)",
                        title: "machine X" + (m.start[0] + i * m.spacing[0]) + " Y" +
                               (m.start[1] + j * m.spacing[1]) + ": " + v.toFixed(3) + " mm"
                    });
                }
                rows.push(row);
            }
            return rows;
        });

        self.meshLoadedText = ko.pureComputed(function () {
            var at = self.meshState().at;
            return at ? "since " + new Date(at * 1000).toLocaleTimeString() : "";
        });

        self.buildMap = function () {
            command("map_build").done(function (data) {
                self.error("");
                self.heightMap(data.height_map || null);
                self.refresh();
            }).fail(fail());
        };

        self.loadMap = function () {
            if (!window.confirm("Load the height map into the printer's bed mesh and turn levelling " +
                                "on?\n\nNothing moves. The print mesh is kept by the plugin and put back " +
                                "with Restore print mesh (a power cycle also brings it back). Focus " +
                                "LightBurn on the lowest point.")) return;
            command("map_load").done(function () { self.error(""); self.refresh(); }).fail(fail());
        };

        self.restoreMap = function () {
            command("map_restore").done(function () { self.error(""); self.refresh(); }).fail(fail());
        };

        // -- run ----------------------------------------------------------------

        self.start = function () {
            self.error("");
            command("start", {points: self.pointsText()}).done(function () {
                self.running(true);
                self.setupConfirmed(false);
            }).fail(fail());
        };

        // Stop is never greyed out; if it does not get through, say so
        self.abort = function () {
            command("abort").fail(function (response) {
                var text = "Stop did not get through: " + errorText(response);
                self.error(text);
                notify("OctoBurn", text, "error", false);
            });
        };

        // -- results --------------------------------------------------------------

        self.loadTable = function () {
            var data = {module: self.selectedModule()};
            if (self.datumText() !== "") data.datum = parseInt(self.datumText(), 10);
            command("table", data).done(showTable).fail(fail());
        };

        self.datumText.subscribe(function () {
            if (!refreshing) self.loadTable();
        });

        function copy(text, areaId, message) {
            function fallback() {
                var area = document.getElementById(areaId);
                if (!area) return;
                area.focus();
                area.select();
                var ok = false;
                try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
                message(ok ? "Copied." : "Selected: press Ctrl+C (Cmd+C) to copy.");
            }
            // navigator.clipboard exists only on HTTPS or localhost; OctoPrint is often plain HTTP.
            if (navigator.clipboard && window.isSecureContext) {
                navigator.clipboard.writeText(text).then(function () { message("Copied."); }, fallback);
            } else {
                fallback();
            }
        }

        self.copyText = function () { copy(self.tableText(), "laserheightprobe_text", self.copyMessage); };
        self.copyHereText = function () {
            copy(self.hereText(), "laserheightprobe_here_text", self.hereCopyMessage);
        };

        // -- Probe here -----------------------------------------------------------

        function showHere(here) {
            self.hereRows((here && here.rows) || []);
            self.hereText((here && here.text) || "");
            self.hereLast((here && here.last) || null);
        }

        self.probeHere = function () {
            self.panelError("");
            var area = self.hereArea(), args = {};
            if (self.patternArea()) {
                args = {square: true, shape: area, size: parseFloat(self.hereSquareSize()),
                        n: parseInt(self.hereSquareN(), 10)};
            } else if (area === "repeat") {
                args = {repeat: parseInt(self.hereRepeatN(), 10)};
            }
            var height = String(self.hereHeight() === null || self.hereHeight() === undefined ? "" : self.hereHeight()).trim();
            if (area !== "repeat" && height !== "") {
                args.height = parseFloat(height);
            }
            command("here", args).done(function () { self.running(true); })
                .fail(fail(self.panelError));
        };

        self.tapTest = function () {
            self.panelError("");
            command("tap_test").done(function () { self.running(true); })
                .fail(fail(self.panelError));
        };

        self.setHereDatum = function (index) {
            command("here_datum", {index: index}).done(self.refresh).fail(fail(self.panelError));
        };

        self.clearHere = function () {
            if (!window.confirm("Clear all Probe here results?")) return;
            command("here_clear").done(self.refresh).fail(fail(self.panelError));
        };

        self.useHereAsBed = function () {
            self.panelError("");
            command("here_as_bed", {}).done(self.refresh).fail(fail(self.panelError));
        };

        self.useHereReference = function () {
            command("here_as_reference", {}).done(function (out) {
                self.offsetMessage("Reference set from the last Probe here result: trigger Z" +
                                   out.z_ref.toFixed(3) + ".");
                self.offsetWarning(false);
                self.refresh();
            }).fail(function (response) {
                self.offsetWarning(true);
                self.offsetMessage(errorText(response));
            });
        };

        // OctoPrint has no Control-tab template type: the panel is a generic template, moved
        // into the Control tab after binding (moving a bound node keeps its bindings; moving it
        // before binding would let the control view model try to bind it). The places are
        // OctoPrint 1.11's: after #control-jog-general, before #control-jog-custom. If neither
        // is there, the plugin's sidebar slot takes it instead.
        self.placePanel = function () {
            var panel = document.getElementById("laserheightprobe_control");
            if (!panel) return;
            var control = document.getElementById("control");
            var general = document.getElementById("control-jog-general");
            var custom = document.getElementById("control-jog-custom");
            var wrapper = document.getElementById("sidebar_plugin_laserheightprobe_wrapper");
            if (control && custom && custom.parentNode) {
                custom.parentNode.insertBefore(panel, custom);
                self.panelPlace = "control";
            } else if (control && general && general.parentNode) {
                general.parentNode.insertBefore(panel, general.nextSibling);
                self.panelPlace = "control";
            } else {
                var slot = document.getElementById("laserheightprobe_sidebar_slot");
                if (slot) {
                    slot.appendChild(panel);
                    self.panelPlace = "sidebar";
                }
            }
            // the sidebar entry always shows: it carries the laser's state on every OctoPrint tab
            if (wrapper) wrapper.style.display = "";
            self.uiPanelInSidebar(self.panelPlace === "sidebar");
            panel.style.display = "";
        };

        // Light polling of the probe state while the panel can be seen.
        function poll() {
            var visible = !document.hidden &&
                (self.panelPlace === "sidebar" || (self.panelPlace === "control" && controlTabActive));
            if (visible && !self.running() && self.loginState.isUser()) self.readProbe();
        }

        // -- calibration ------------------------------------------------------------

        self.calibrateProbe = function () {
            self.error("");
            command("calibrate_probe", {x: number(self.calibX()), y: number(self.calibY())})
                .done(function () { self.running(true); self.setupConfirmed(false); })
                .fail(fail());
        };

        self.useCurrentZ = function () {
            command("position").done(function (pos) {
                positionZ = pos.z.toFixed(3);
                self.laserFocusZ(positionZ);
                self.laserMachineZ = pos.machine_z;
            }).fail(fail(self.offsetMessage));
        };

        function saveOffset(data) {
            data.module = self.selectedModule();
            self.offsetWarning(false);
            command("set_offset", data).done(function (out) {
                var check = offsetCheck(out.module, out.offset);
                self.offsetWarning(!!out.warning || !!check);
                self.offsetMessage(out.warning || (out.offset === null
                    ? "Cleared the offset for " + out.module + "."
                    : "Saved: " + out.module + " focus offset " + self.num(out.offset, true) + " mm." +
                      (check ? " " + check : "")));
                self.refresh();
            }).fail(function (response) {
                self.offsetWarning(true);
                self.offsetMessage(errorText(response));
            });
        }

        self.saveFromFocus = function () {
            saveOffset({laser_focus_z: number(self.laserFocusZ()), laser_machine_z: self.laserMachineZ});
        };
        // A Z typed by hand has no machine Z to compare against: drop the one M114 gave.
        self.laserFocusZ.subscribe(function (value) {
            if (value !== positionZ) self.laserMachineZ = null;
        });
        self.saveFromTouch = function () {
            var touch = cardTouchZ();
            if (touch === null) {
                self.offsetWarning(true);
                self.offsetMessage("Enter the Z where the card drags and the card thickness (0 if the hood touches the bare surface).");
                return;
            }
            var data = {touch_z: touch, focal_distance: number(self.focalDistance())};
            // machine Z of the same focus height, so the server can spot an origin change
            if (self.touchMachineZ !== null && self.touchMachineZ !== undefined) {
                data.laser_machine_z = self.touchMachineZ - parseFloat(self.cardThickness()) + data.focal_distance;
            }
            saveOffset(data);
        };
        self.saveTyped = function () { saveOffset({offset: number(self.typedOffset())}); };
        self.clearOffset = function () { saveOffset({clear: true}); };

        // -- the bed slope (Calibrate tab) ------------------------------------------------------
        // One stored slope that Flat mode follows while its box is ticked. The server measures it
        // (the red dot, no laser), keeps the result as a candidate and decides what may be
        // switched; this only shows the status' bed_plane and sends what was typed.
        self.slopeInfo = ko.observable({});             // the status' bed_plane
        self.slopeX0 = ko.observable("");               // the sheet's area: typed, never guessed
        self.slopeX1 = ko.observable("");
        self.slopeY0 = ko.observable("");
        self.slopeY1 = ko.observable("");
        self.slopeGrid = ko.observable(3);
        self.slopeClear = ko.observable(false);
        self.slopeMessage = ko.observable("");
        self.slopeGrids = [{n: 3, label: "3 by 3 (about 2 minutes)"}, {n: 4, label: "4 by 4 (about 3 minutes)"},
                           {n: 5, label: "5 by 5 (about 5 minutes)"}];
        function slopeWhen(seconds) { return seconds ? new Date(seconds * 1000).toLocaleString() : "at an unknown time"; }
        function slopePlace(s) {
            return s.anchor ? "LightBurn X" + mm(s.anchor[0]) + ", Y" + mm(s.anchor[1]) + " (" + s.anchor_source + ")" : "a place that is not known";
        }
        function slopeFit(s) {
            if (s.source === "typed") return "typed in " + slopeWhen(s.time);
            return "measured " + slopeWhen(s.time) + " from " + s.n + " of " + s.n_read + " readings, which miss it by " +
                mm(s.rms) + " mm on average and " + mm(s.worst) + " mm at the worst";
        }
        self.slopeFollow = ko.pureComputed(function () { return !!self.slopeInfo().follow; });
        self.slopeCandidate = ko.pureComputed(function () { return self.slopeInfo().candidate || null; });
        self.slopeState = ko.pureComputed(function () {
            var info = self.slopeInfo(), s = info.stored;
            if (!s) return info.candidate ? "(measured, not used yet)" : "(not measured)";
            return "(" + s.text + (info.follow ? ", followed" : ", not followed") + ")";
        });
        self.slopeStoredText = ko.pureComputed(function () {
            var s = self.slopeInfo().stored;
            if (!s) return "No bed slope is stored. Flat mode keeps one focus height over the whole bed.";
            return "Stored: " + s.text + " (X, then Y), " + slopeFit(s) + "." +
                (s.across !== null && s.across !== undefined ? " That is " + mm(s.across) + " mm from the lowest corner of the work area to the highest." : "") +
                (self.slopeInfo().follow ? " Flat mode follows it." : " Flat mode does not follow it: the box below is not ticked.");
        });
        // Where the focus is taken as right (the slope's anchor), and the two fields that change it.
        self.slopeAtX = ko.observable("");
        self.slopeAtY = ko.observable("");
        self.slopePlaceText = ko.pureComputed(function () {
            var info = self.slopeInfo(), s = info.stored, a = info.anchor;
            if (s && s.anchor) {
                return "The focus is right at X " + mm(s.anchor[0]) + ", Y " + mm(s.anchor[1]) + " (" + s.anchor_source +
                    "). Away from there the head follows the slope.";
            }
            if (a) {
                return "The focus is taken as right at X " + mm(a.at[0]) + ", Y " + mm(a.at[1]) + " (" + a.source +
                    "). A slope that is stored next is followed from there.";
            }
            return "No place is on record yet. A measured slope is followed from the middle of its readings, unless you give " +
                "the place here or burn a focus ladder.";
        });
        self.slopeDropText = ko.pureComputed(function () {
            var drop = (self.slopeInfo().limits || {}).drop;
            return drop === null || drop === undefined ? "" : "From that place the head may go at most " + mm(drop) +
                " mm lower anywhere on the bed (the Module gap less " + mm(self.slopeInfo().limits.gap_margin) +
                " mm): then the laser module stays clear of the work even if the slope were wrong.";
        });
        self.slopeSetPlace = function () {
            var x = number(self.slopeAtX()), y = number(self.slopeAtY());
            if (x === null || y === null) {
                self.slopeMessage("Type the place first: X and Y in LightBurn's coordinates, where you set or proved the focus.");
                return;
            }
            if (!window.confirm("Set the place where the focus is right?\n\nX " + mm(x) + ", Y " + mm(y) + " in LightBurn's " +
                    "coordinates. The focus you have set is used at that place, and the head follows the bed slope away " +
                    "from it.\nA wrong place puts every Flat job that follows the slope a little out of focus.\n" +
                    "A Flat mode that follows the slope now is withdrawn.")) return;
            command("bed_plane_anchor", {x: x, y: y, confirm: true}).done(function (out) {
                put(self.slopeInfo, out.bed_plane || {});
                self.slopeMessage("The focus is taken as right at X " + mm(x) + ", Y " + mm(y) + "." +
                    (out.withdrawn ? " Flat mode was withdrawn: press Flat mode on the Burn tab (the automatic mode does it by itself)." : ""));
                self.refresh();
            }).fail(fail(self.slopeMessage));
        };
        // why the stored slope cannot be followed: only said when there is one, or the box is ticked
        self.slopeWhy = ko.pureComputed(function () {
            var info = self.slopeInfo();
            if (info.stored && info.stored.stale) return info.stored.stale;
            return info.follow && !info.usable ? "\"Follow the bed slope\" is ticked, but it cannot be followed. " +
                (info.why || "") + " Flat mode is refused until this is put right or the box is unticked." : "";
        });
        self.slopeReachText = ko.pureComputed(function () {
            var b = self.slopeInfo().bounds;
            return b ? "The laser reaches LightBurn X" + mm(b[0]) + " to X" + mm(b[2]) + ", Y" + mm(b[1]) + " to Y" + mm(b[3]) +
                ". The red dot lands to the left of the head, so the right-hand 50 mm or so of that cannot be read: OctoBurn says so before it moves." : "";
        });
        self.slopeMoveText = ko.pureComputed(function () {
            var z = (self.slopeInfo().limits || {}).z;
            return "The head goes to each point in turn and reads the red dot from Z" + (z ? mm(z) : "100") + " (higher by what is " +
                "set as fitted on the bed). It goes no lower. About 12 seconds a reading. Stop ends it.";
        });
        self.slopeCandidateText = ko.pureComputed(function () {
            var c = self.slopeCandidate();
            if (!c) return "";
            var out = (c.left_out || []).map(function (r) { return "X" + mm(r.lb[0]) + " Y" + mm(r.lb[1]) + " (" + signedMm(r.miss) + " mm)"; });
            return "Measured, not used yet: " + c.text + " (X, then Y), " + slopeFit(c) + "." +
                (out.length ? " Left out, more than " + mm(self.slopeInfo().limits.reject) + " mm off the others: " + out.join(", ") + "." : "") +
                ((c.failed || []).length ? " " + c.failed.length + " could not be read." : "") +
                (c.across !== null && c.across !== undefined ? " That is " + mm(c.across) + " mm across the work area." : "") +
                " The focus would be taken as right at " + slopePlace(c) + ".";
        });
        self.slopeRows = ko.pureComputed(function () {
            var c = self.slopeCandidate();
            return ((c && c.readings) || []).map(function (r) {
                return {xText: mm(r.lb[0]), yText: mm(r.lb[1]), missText: signedMm(r.miss) + " mm", used: !!r.used,
                        usedText: r.used ? "yes" : "no, left out"};
            });
        });
        self.slopeMeasure = function () {
            var box = {x0: number(self.slopeX0()), y0: number(self.slopeY0()), x1: number(self.slopeX1()), y1: number(self.slopeY1())};
            if (box.x0 === null || box.y0 === null || box.x1 === null || box.y1 === null) {
                self.slopeMessage("Type the sheet's area first: X from and to, Y from and to, in LightBurn's coordinates.");
                return;
            }
            if (!self.slopeClear()) {
                self.slopeMessage("Tick \"A flat sheet covers the area and nothing else is on the bed\" first: the head crosses the " +
                    "whole area, and the red dot needs a flat, matt sheet to read.");
                return;
            }
            var n = number(self.slopeGrid()) || 3;
            self.dotBusy(true);
            self.slopeMessage("Measuring the bed slope with the red dot: " + (n * n) + " readings, about 12 seconds each. No laser.");
            command("bed_plane_measure", $.extend(box, {nx: n, ny: n, clear: true})).done(function (out) {
                put(self.slopeInfo, out.bed_plane || {});
                self.slopeClear(false);
                self.slopeMessage("Measured: " + out.candidate.text + ". It is not used yet: check the numbers in step 4, then " +
                    "press Use this slope.");
            }).fail(fail(self.slopeMessage)).always(function () { self.dotBusy(false); self.refresh(); });
        };
        self.slopeUse = function () {
            var c = self.slopeCandidate(), follow = self.slopeFollow();
            if (!c) return;
            if (!window.confirm("Use this bed slope?\n\n" + c.text + " (X, then Y) becomes the stored bed slope" +
                    (self.slopeInfo().stored ? ", in place of " + self.slopeInfo().stored.text : "") + ".\n" +
                    (follow ? "\"Follow the bed slope\" is ticked: Flat mode follows the new slope from the next time the mode is set. " +
                              "A Flat mode that is set now is withdrawn."
                            : "Flat mode does not follow it until you tick \"Follow the bed slope\"."))) return;
            command("bed_plane_use", {confirm: true}).done(function (out) {
                put(self.slopeInfo, out.bed_plane || {});
                self.slopeMessage("The bed slope is stored." + (out.withdrawn ? " Flat mode was withdrawn: press Flat mode on the Burn " +
                    "tab (the automatic mode does it by itself)." : ""));
                self.refresh();
            }).fail(fail(self.slopeMessage));
        };
        self.slopeDiscard = function () {
            command("bed_plane_discard", {}).done(function (out) {
                put(self.slopeInfo, out.bed_plane || {});
                self.slopeMessage("The measured slope was dropped. The stored one, if any, is as it was.");
            }).fail(fail(self.slopeMessage));
        };
        // The box shows what the server says, never the click itself: ticking it asks first, and the
        // server refuses it with nothing stored, while LightBurn runs a job or while the laser is armed.
        self.slopeSetFollow = function () {
            var on = !self.slopeFollow(), s = self.slopeInfo().stored;
            if (on && !window.confirm("Follow the bed slope in Flat mode?\n\n" + (s ? "The stored slope is " + s.text + " (X, then Y)" +
                    (s.across !== null && s.across !== undefined ? ", " + mm(s.across) + " mm across the work area" : "") + ". " : "") +
                    "With this on the head's height changes by tenths of a millimetre during every Flat job, to stay in focus " +
                    "on a bed that is not level with the head's travel.\nA wrong slope puts the laser out of focus and can bring " +
                    "the laser module down onto the work: prove it first with the focus ladder at three places.\n" +
                    "A Flat mode that is set now is withdrawn, so that the next one follows the slope.")) return false;
            self.slopeMessage("");
            command("bed_plane_follow", {on: on, confirm: on}).done(function (out) {
                put(self.slopeInfo, out.bed_plane || {});
                self.slopeMessage((out.follow ? "Flat mode follows the bed slope from the next time the mode is set."
                                              : "Flat mode keeps one focus height over the whole bed again.") +
                    (out.withdrawn ? " Flat mode was withdrawn: press Flat mode on the Burn tab (the automatic mode does it by itself)." : ""));
                self.refresh();
            }).fail(fail(self.slopeMessage));
            return false;
        };
        // On the Burn tab, beside the mode: the slope the flat mode that is set follows (the bridge's status)
        self.uiSlope = ko.pureComputed(function () {
            var b = self.bridge() || {};
            return b.mode === "flat" && b.slope ? b.slope : null;
        });
        self.uiSlopeText = ko.pureComputed(function () {
            var s = self.uiSlope();
            return s ? "Following the bed slope: " + s.text + ". The head's height changes between Z" + s.low.toFixed(2) + " and Z" +
                s.high.toFixed(2) + " over the work area. To change it: Calibrate tab, Bed slope." : "";
        });

        // -- the focus ladder (Calibrate tab) -------------------------------------------------
        // A G-code FILE that fires the laser when it is printed, outside the bridge's arm. The
        // page only asks the server for the table and the file: it never uploads the file to
        // OctoPrint's files, never selects it and never starts it. The owner does all three.
        // Where line 1 goes, the power, the feed and the two ladders come from the status
        // (focus_ladder), once; after that the fields keep what was typed.
        self.ladderInfo = ko.observable({});            // the status' focus_ladder
        self.ladderThickness = ko.observable("");       // typed, never guessed: an error here goes straight into the focus
        self.ladderX = ko.observable("");
        self.ladderY = ko.observable("");
        self.ladderPower = ko.observable("");
        self.ladderFeed = ko.observable("");
        self.ladderKind = ko.observable("coarse");
        self.ladderTable = ko.observable(null);         // the server's table for the ladder last shown or downloaded
        self.ladderLine = ko.observable(null);
        self.ladderMessage = ko.observable("");
        var ladderSeeded = false;
        function ladderSeed(info) {
            put(self.ladderInfo, info || {});
            if (ladderSeeded || !info) return;
            ladderSeeded = true;
            self.ladderX(String(info.x));
            self.ladderY(String(info.y));
            self.ladderPower(String(info.power));
            self.ladderFeed(String(info.feed));
        }
        function mm(value) { return String(Math.round(value * 1000) / 1000); }
        function signedMm(value) { return (value > 0 ? "+" : "") + mm(value); }
        self.ladderKinds = ko.pureComputed(function () {
            return (self.ladderInfo().ladders || []).map(function (k) {
                var low = (k.count - 1) * k.step - k.top;
                return {key: k.key, count: k.count, top: k.top, step: k.step,
                        label: (k.key === "fine" ? "Finer: " : "") + k.count + " lines, " + mm(k.step) + " mm apart (" +
                               signedMm(k.top) + " to " + signedMm(-low) + " mm)"};
            });
        });
        function ladderChosen() {
            var found = null;
            self.ladderKinds().forEach(function (k) { if (k.key === self.ladderKind()) found = k; });
            return found;
        }
        // What the server is asked for, or null with the reason shown: the thickness must be typed.
        function ladderQuery() {
            var kind = ladderChosen(), t = number(self.ladderThickness());
            if (t === null || t < 0) {
                self.ladderMessage("Type the material's thickness first, measured (callipers, or a ruler across a stack " +
                    "of ten sheets). A wrong thickness moves every line of the ladder by that much.");
                return null;
            }
            if (!kind) { self.ladderMessage("The page has not heard from OctoPrint yet: try again in a moment."); return null; }
            return {x: number(self.ladderX()), y: number(self.ladderY()), thickness: t, power: number(self.ladderPower()),
                    feed: number(self.ladderFeed()), top: kind.top, step: kind.step, count: kind.count};
        }
        function ladderAsk(then) {
            var query = ladderQuery();
            if (!query) return;
            Object.keys(query).forEach(function (key) { if (query[key] === null) delete query[key]; });
            self.ladderMessage("");
            OctoPrint.get("plugin/laserheightprobe/focus_ladder.json?" + $.param(query)).done(function (table) {
                self.ladderTable(table);
                self.ladderLine(null);
                then(table, query);
            }).fail(function (response) {
                self.ladderTable(null);
                self.ladderMessage(errorText(response));
            });
        }
        self.ladderRows = ko.pureComputed(function () {
            var table = self.ladderTable();
            return ((table && table.rows) || []).map(function (r) {
                return {n: r.n, offsetText: r.expected ? "the expected focus" : signedMm(r.offset) + " mm",
                        zText: "Z" + r.z.toFixed(3), yText: mm(r.y), lengthText: mm(r.length) + " mm", expected: !!r.expected};
            });
        });
        self.ladderLines = ko.pureComputed(function () {
            var table = self.ladderTable();
            return ((table && table.rows) || []).map(function (r) {
                return {n: r.n, label: r.n + (r.expected ? " (the long line: the expected focus)" : " (" + signedMm(r.offset) + " mm)")};
            });
        });
        self.ladderSummary = ko.pureComputed(function () {
            var t = self.ladderTable();
            if (!t) return "";
            return "For the " + t.module + ": expected focus Z" + t.focus_z.toFixed(3) + " (" + t.source + "). " +
                t.count + " lines at " + mm(t.power) + " % and " + mm(t.feed) + " mm/min, covering LightBurn X" + mm(t.span[0]) +
                " to X" + mm(t.span[2]) + ", Y" + mm(t.span[1]) + " to Y" + mm(t.span[3]) + ". The head goes no lower than Z" +
                t.z_low.toFixed(3) + " and travels at Z" + t.travel_z.toFixed(3) + "." +
                (t.followed ? " The lines are written on the bed slope (" + t.slope + "): each height in the table is the one at the middle of its line." : "") +
                (t.homed ? "" : " OctoBurn has not seen a home since the printer connected: home the machine before you download the file.");
        });
        // How to tell the lines apart, with the lengths the server burns them at.
        self.ladderReadText = ko.pureComputed(function () {
            var info = self.ladderInfo(), l = info.lengths;
            if (!l) return "";
            return "All the lines start at the same place on the left, " + mm(info.lead_in) + " mm before the X above (that " +
                "run-in is not counted). The line that reaches furthest to the right (" + mm(l[0]) + " mm) is the expected " +
                "focus, the one in use now. A line a little longer than its neighbours (" + mm(l[1]) + " mm) is a whole " +
                "millimetre above or below it. The others are " + mm(l[2]) + " mm.";
        });
        self.ladderPreview = function () {
            ladderAsk(function () {});
        };
        // The table first (it is what "Use this focus" is checked against), then the same ladder as a file.
        self.ladderDownload = function () {
            ladderAsk(function (table, query) {
                if (!table.homed) {
                    self.ladderMessage("Home the machine first (step 2). OctoBurn has not seen a home since the printer " +
                        "connected, and it does not hand out the file before one: the file's heights are right only after a home.");
                    return;
                }
                var link = document.createElement("a");
                link.href = "plugin/laserheightprobe/focus_ladder.gcode?" + $.param(query);
                link.download = "octoburn-focus-ladder.gcode";
                document.body.appendChild(link);
                link.click();
                window.setTimeout(function () { link.remove(); }, 1000);
                self.ladderMessage("Downloaded octoburn-focus-ladder.gcode. It fires the laser when it is printed: upload it to " +
                    "OctoPrint's files and press Print yourself, with the door shut. OctoBurn does not start it.");
            });
        };
        self.ladderPreviousText = ko.pureComputed(function () {
            var p = self.ladderInfo().previous;
            if (!p) return "No earlier focus is kept.";
            return "Kept: the " + p.module + "'s focus offset " + self.num(p.offset, true) + " mm, replaced " +
                new Date(p.time * 1000).toLocaleString() + ".";
        });
        self.ladderCanUse = ko.pureComputed(function () {
            return !!self.ladderTable() && self.ladderLine() !== null && self.ladderLine() !== undefined;
        });
        self.ladderUse = function () {
            var t = self.ladderTable(), line = number(self.ladderLine()), row = null;
            if (!t || line === null) return;
            t.rows.forEach(function (r) { if (r.n === line) row = r; });
            if (!row) return;
            var now = t.focus_offset + row.offset, coarse = t.step > 0.2;
            // says what changes, by how much and for what, and that it can be brought back
            if (!window.confirm(row.expected
                    ? "Line " + line + " is the expected focus, so the " + t.module + "'s focus offset stays " +
                      self.num(t.focus_offset, true) + " mm. Nothing is changed. OK?"
                    : "Use line " + line + " as the focus?\n\nThe " + t.module + "'s focus offset becomes " + self.num(now, true) +
                      " mm (it is " + self.num(t.focus_offset, true) + "): every burn with the " + t.module + " is focused " +
                      mm(Math.abs(row.offset)) + " mm " + (row.offset > 0 ? "higher" : "lower") + " from now on.\n" +
                      "The focus in use now is kept: \"Go back to the previous focus\" brings it back.\n" +
                      "A mode that is set is withdrawn, so that the next one uses the new focus.")) return;
            // x, y and followed: where the ladder lay and whether it was written on the bed slope (the bed slope's anchor)
            command("focus_ladder_use", {line: line, top: t.top, step: t.step, count: t.count, module: t.module,
                                         was: t.focus_offset, x: t.x, y: t.y, followed: !!t.followed,
                                         confirm: true}).done(function (out) {
                self.ladderTable(null);                 // that ladder is used up: its lines belong to the old focus
                self.ladderLine(null);
                self.ladderMessage(out.changed
                    ? "The " + out.module + "'s focus offset is " + self.num(out.offset, true) + " mm now (it was " +
                      self.num(out.before, true) + ", which is kept). The mode was withdrawn: press Flat mode on the Burn " +
                      "tab (the automatic mode does it by itself)." +
                      (coarse ? " For a closer answer, burn the finer ladder next: it is centred on the new focus." : "")
                    : "Line " + out.line + " is the expected focus: the " + out.module + "'s focus offset stays " +
                      self.num(out.offset, true) + " mm.");
                self.refresh();
            }).fail(fail(self.ladderMessage));
        };
        self.ladderBack = function () {
            var p = self.ladderInfo().previous;
            if (!p) return;
            if (!window.confirm("Go back to the previous focus?\n\nThe " + p.module + "'s focus offset becomes " +
                                self.num(p.offset, true) + " mm again. The one in use now is kept in its turn: pressing " +
                                "this button again brings it back. A mode that is set is withdrawn.")) return;
            command("focus_ladder_back", {confirm: true}).done(function (out) {
                self.ladderTable(null);
                self.ladderLine(null);
                self.ladderMessage("The " + out.module + "'s focus offset is back to " + self.num(out.offset, true) + " mm. " +
                    "The mode was withdrawn: press Flat mode on the Burn tab (the automatic mode does it by itself).");
                self.refresh();
            }).fail(fail(self.ladderMessage));
        };

        // -- calibration checks: card thickness, CAD comparison, re-touch -------------------
        // Kept apart from the rest so the LightBurn bridge UI can grow without touching it.
        // The same numbers and limits as calibration.py (CAD_OFFSET_10W, RETOUCH_*).

        var CAD_OFFSET_10W = 5.75, PRETRAVEL_LOW = -0.5, PRETRAVEL_HIGH = 2.5;
        var RETOUCH_WARN = 0.05, RETOUCH_REHOME = 0.5, RETOUCH_XY = 1.0;

        function loadCard() {
            try { return window.localStorage.getItem("laserheightprobe.card") || ""; }
            catch (e) { return ""; }
        }
        self.cardThickness.subscribe(function (value) {
            try { window.localStorage.setItem("laserheightprobe.card", value); } catch (e) { /* private window */ }
        });

        function given(value) {
            return value !== null && value !== undefined && String(value).trim() !== "" && !isNaN(parseFloat(value));
        }

        // The Z where the hood would touch the bare surface: card-drag Z minus the card.
        function cardTouchZ() {
            if (!given(self.touchZ()) || !given(self.cardThickness())) return null;
            var t = parseFloat(self.cardThickness());
            if (t < 0 || t > 2) return null;
            return Math.round((parseFloat(self.touchZ()) - t) * 10000) / 10000;
        }

        var touchPositionZ = null;   // the card Z text that came from "Use current Z"
        self.useCurrentTouchZ = function () {
            command("position").done(function (pos) {
                touchPositionZ = pos.z.toFixed(3);
                self.touchZ(touchPositionZ);
                self.touchMachineZ = pos.machine_z;
            }).fail(fail(self.offsetMessage));
        };
        // A Z typed by hand has no machine Z to compare against.
        self.touchZ.subscribe(function (value) {
            if (value !== touchPositionZ) self.touchMachineZ = null;
        });

        // The focal distance: 10 for a 10W (hood to focus), blank for anything else, so the
        // 10W constant is never applied to a module without one. A typed value is kept.
        var autoFocal = true;
        function defaultFocal() {
            var m = selected();
            if (!autoFocal) return;
            refreshingFocal = true;
            self.focalDistance(m && /10W/i.test(m.name) ? "10" : "");
            refreshingFocal = false;
        }
        var refreshingFocal = false;
        self.focalDistance.subscribe(function () { if (!refreshingFocal) autoFocal = false; });
        self.selectedModule.subscribe(defaultFocal);
        self.modules.subscribe(defaultFocal);

        // Any saved offset, however it was found: a negative one is the sign slip (the hood in
        // the work), and a 10W one far from the CAD is suspect (calibration.py's docstring has the geometry).
        function offsetCheck(name, offset) {
            if (offset === null || offset === undefined) return "";
            if (offset <= 0) return "NEGATIVE: focus Z must be ABOVE the trigger Z, or the hood goes into the work. Check the sign.";
            if (/10W/i.test(name || "")) {
                var p = offset - CAD_OFFSET_10W;
                if (p < PRETRAVEL_LOW || p > PRETRAVEL_HIGH) {
                    return "That implies " + self.num(p, true) + " mm of pin pre-travel against the CAD +5.75 (expected " +
                        PRETRAVEL_LOW + " to " + PRETRAVEL_HIGH + "): re-check it, then confirm with a focus ladder.";
                }
            }
            return "";
        }

        self.touchPreview = ko.pureComputed(function () {
            var c = self.calibration(), touch = cardTouchZ();
            if (!self.hasReference() || touch === null || !given(self.focalDistance())) return "";
            var offset = touch + parseFloat(self.focalDistance()) - c.z_ref;
            var text = "Offset " + self.num(offset, true) + " mm (hood on the surface at Z" + touch.toFixed(3) +
                       ", focus Z" + (touch + parseFloat(self.focalDistance())).toFixed(3) + ").";
            var m = selected();
            if (m && /10W/i.test(m.name)) {
                var p = offset - CAD_OFFSET_10W;
                text += " CAD says +5.75 plus the pin pre-travel, so this implies " + self.num(p, true) + " mm of pre-travel";
                text += offset <= 0 ? ". NEGATIVE: focus is above the trigger, check the sign."
                    : (p < PRETRAVEL_LOW || p > PRETRAVEL_HIGH ? ": outside " + PRETRAVEL_LOW + " to " + PRETRAVEL_HIGH +
                       ", re-check the card and the reference, then confirm with a focus ladder." : " (plausible).");
            }
            return text;
        });

        self.touchPreviewWarning = ko.pureComputed(function () {
            return /NEGATIVE|outside/.test(self.touchPreview());
        });

        // Step 3: the probe back in the bay, Probe here over the reference spot again.
        function localRetouch() {
            var c = self.calibration(), last = self.hereLast();
            if (!self.hasReference() || !last || last.failed) return null;
            // only a result taken after the reference was set (not the reference itself)
            if (!last.time || !c.time || last.time <= c.time) return null;
            if (last.x !== undefined && c.x !== null && c.x !== undefined &&
                Math.sqrt(Math.pow(last.x - c.x, 2) + Math.pow(last.y - c.y, 2)) > RETOUCH_XY) return null;
            var d = last.z - c.z_ref;
            if (last.machine_z !== null && last.machine_z !== undefined && c.machine_z !== null &&
                c.machine_z !== undefined && Math.abs((last.machine_z - c.machine_z) - d) > 0.05) {
                return {level: "origin", message: "G-code and machine Z disagree: the work origin changed between the touches. Home (G28) without a G92 and redo the calibration."};
            }
            if (Math.abs(d) > RETOUCH_REHOME) {
                return {level: "rehome", message: "The re-touch is " + self.num(d, true) + " mm from the reference: Z steps were probably lost. Re-home with G28 X Y Z and redo the calibration from step 1."};
            }
            if (Math.abs(d) > RETOUCH_WARN) {
                return {level: "warn", message: "The re-touch is " + self.num(d, true) + " mm from the reference: the head seats differently after a swap, or the surface moved. Repeat the swap to see which."};
            }
            return {level: "ok", message: "The re-touch agrees with the reference within " + Math.abs(d).toFixed(3) + " mm."};
        }

        self.retouch = ko.pureComputed(function () {
            var r = self.calibrationReport();
            return (r && r.retouch) || localRetouch();
        });

        self.retouchText = ko.pureComputed(function () {
            var r = self.retouch();
            return r ? r.message : "No Probe here result over the reference spot since it was set.";
        });

        self.retouchBad = ko.pureComputed(function () {
            var r = self.retouch();
            return !!r && r.level !== "ok";
        });

        // The last Probe here result's own touches (a Repeat run keeps them all).
        self.repeatText = ko.pureComputed(function () {
            var r = self.calibrationReport(), s = r && r.last;
            if (!s || s.n < 3) return "";
            return "Last result: " + s.n + " touches, SD " + s.sd.toFixed(3) + " mm, range " + s.range.toFixed(3) +
                " mm, trend " + (s.slope >= 0 ? "+" : "") + s.slope.toFixed(4) + " mm per touch.";
        });

        self.swapText = ko.pureComputed(function () {
            var r = self.calibrationReport(), s = r && r.swaps;
            if (!s) return "";
            return s.seatings + " Probe here results over the reference spot (" + s.touches + " touches; swap the head " +
                "between them for a swap figure): between results SD " +
                (s.between_sd === null ? "-" : s.between_sd.toFixed(3)) + " mm, range " + s.between_range.toFixed(3) +
                " mm; within a result SD " + (s.within_sd === null ? "-" : s.within_sd.toFixed(3)) + " mm.";
        });

        // -- the job queue (Job pane): a list of LightBurn files burned in order ------------
        self.job = ko.observable(null);
        self.jobMessage = ko.observable("");
        self.jobHoldAt = ko.observable("");          // "23:00": no band is started that would end after it
        self.jobStartAt = ko.observable("");         // "06:05": wait until then
        self.jobRehearse = ko.observable(false);
        self.jobFolder = ko.observable("");
        self.jobStopPending = ko.observable(false);
        self.jobClearPending = ko.observable(false);
        self.jobRetryPending = ko.observable("");
        self.jobTick = ko.observable(0);             // moves every second, so countdowns run between refreshes
        var jobFetched = 0;                          // when the status shown was read (ms)

        function two(v) { return (v < 10 ? "0" : "") + v; }
        function jobHm(t) { var d = new Date(t * 1000); return two(d.getHours()) + ":" + two(d.getMinutes()); }
        function jobDur(seconds) {
            var s = Math.max(0, Math.round(seconds || 0));
            var h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60);
            if (m === 60) { h += 1; m = 0; }
            if (h) return h + " h " + two(m) + " min";
            return m ? m + " min" : "under a minute";
        }
        var JOB_BAND = {
            pending: "to burn", running: "burning", done: "done", failed: "does not match its plan",
            partial: "part burned", interrupted: "interrupted", skipped: "skipped", rehearsed: "rehearsed"
        };
        self.jobState = ko.pureComputed(function () { return (self.job() || {}).state || "empty"; });
        self.jobBusy = ko.pureComputed(function () { var st = self.jobState(); return st === "running" || st === "waiting"; });
        self.jobReport = ko.pureComputed(function () { return (self.job() || {}).report || {}; });
        self.jobAge = function () { self.jobTick(); return jobFetched ? (Date.now() - jobFetched) / 1000 : 0; };
        self.jobBanner = ko.pureComputed(function () {
            var j = self.job() || {}, r = j.report || {}, st = self.jobState();
            var left = j.remaining_seconds || 0;
            if (st === "running") {
                var c = j.current || {};
                var phase = {checking: "Checking the machine and LightBurn", loading: "Loading the file in LightBurn",
                             starting: "Starting it", verifying: "Checking the burn against the plan"}[c.phase];
                if (c.phase === "burning" && c.elapsed != null) {
                    phase = uiClock(c.elapsed + self.jobAge()) + " of about " + uiClock(c.seconds);
                }
                return {css: "lhp-job-run", icon: "fas fa-fire", title: (j.dry_run ? "Rehearsing " : "Burning ") + (c.id || ""),
                        text: phase || "Working"};
            }
            if (st === "waiting") {
                return {css: "lhp-job-wait", icon: "far fa-clock", title: "Waiting until " + jobHm(j.start_at),
                        text: "Then burning " + (j.hold_at ? "until " + jobHm(j.hold_at) : "to the end") +
                              ". Nothing moves until then."};
            }
            if (st === "needs_you") return {css: "lhp-job-need", icon: "fas fa-hand-paper", title: "Needs you", text: j.reason};
            if (st === "held") return {css: "lhp-job-held", icon: "fas fa-pause-circle", title: "Held", text: j.reason};
            if (st === "ready") {
                return {css: "lhp-job-held", icon: "fas fa-play-circle", title: "Ready",
                        text: (r.pending || 0) + " band" + (r.pending === 1 ? "" : "s") + " to burn, about " + jobDur(left) + "."};
            }
            if (st === "finished") {
                return {css: "lhp-job-done", icon: "fas fa-check-circle", title: "Finished",
                        text: (r.done || 0) + " bands, " + jobDur(r.beam_seconds) + " of beam, every band checked against " +
                              "its plan. Look at the work before you unclamp it."};
            }
            return {css: "lhp-job-empty", icon: "fas fa-layer-group", title: "No job loaded",
                    text: "Load a plan: its bands are burned in order, each one checked against the plan."};
        });
        self.jobSafe = ko.pureComputed(function () { var j = self.job(); return !j || !!j.safe_to_open; });
        self.jobSafeText = ko.pureComputed(function () {
            if (self.jobSafe()) return "Safe to open the door: the laser is off";
            return self.uiArmed() ? "Laser armed: keep the door shut" : "The machine is moving";
        });
        self.jobSummary = ko.pureComputed(function () {
            var j = self.job() || {}, r = j.report || {};
            if (!r.total) return "";
            var parts = [(r.done || 0) + " of " + r.total + " bands"];
            if (r.beam_seconds) parts.push(jobDur(r.beam_seconds) + " of beam");
            if (r.pending) {
                var left = Math.max(0, (j.remaining_seconds || 0) - (self.jobState() === "running" ? self.jobAge() : 0));
                parts.push("about " + jobDur(left) + " left");
                if (self.jobState() === "running") parts.push("ends about " + jobHm(Date.now() / 1000 + left));
            }
            return parts.join(" · ");
        });
        self.jobPercent = ko.pureComputed(function () {
            var r = self.jobReport();
            return r.total ? Math.round(100 * (r.done || 0) / r.total) : 0;
        });
        self.jobStrip = ko.pureComputed(function () {
            var groups = [], last = null;
            ((self.job() || {}).bands || []).forEach(function (b) {
                if (!last || last.name !== b.plan) { last = {name: b.plan, done: 0, total: 0, bands: []}; groups.push(last); }
                last.total += 1;
                if (b.state === "done") last.done += 1;
                last.bands.push({id: b.id, css: "lhp-band lhp-band-" + b.state,
                                 title: b.id + ": " + (JOB_BAND[b.state] || b.state) + (b.note ? " (" + b.note + ")" : "")});
            });
            return groups;
        });
        self.jobOpen = ko.pureComputed(function () {
            return ((self.job() || {}).bands || []).filter(function (b) {
                return ["failed", "partial", "interrupted"].indexOf(b.state) >= 0;
            }).map(function (b) { return {id: b.id, state: JOB_BAND[b.state] || b.state, note: b.note || ""}; });
        });
        self.jobLast = ko.pureComputed(function () {
            var l = (self.job() || {}).last;
            if (!l) return null;
            var ok = l.state === "done";
            return {ok: ok, icon: ok ? "fas fa-check-circle" : "fas fa-exclamation-circle",
                    text: l.id + ": " + Math.round(l.burn_mm || 0) + " mm burned (plan " + Math.round(l.expect_mm) + ")" +
                          (ok ? ", in its place" : "") + ((l.problems || []).length ? ". " + l.problems.join("; ") : "") +
                          ((l.notes || []).length ? ". Note: " + l.notes.join("; ") : "")};
        });
        self.jobHolds = ko.pureComputed(function () {
            var j = self.job() || {}, out = [];
            if (j.hold_requested) out.push("Holding after this band.");
            if (j.hold_at && self.jobBusy()) out.push("Holds at " + jobHm(j.hold_at) + ": no band is started that would end after it.");
            return out.join(" ");
        });
        self.jobJoins = ko.pureComputed(function () {
            return (self.jobReport().joins || []).map(function (x) {
                return "After " + x.after + (x.y_deg != null ? ", at " + x.y_deg.toFixed(1) + " deg round the object" : "") +
                       (x.at ? " (stopped " + jobHm(x.at) + ")" : "");
            });
        });
        self.jobNotes = ko.pureComputed(function () {
            return (self.jobReport().notes || []).map(function (n) { return n.band + ": " + n.note; });
        });
        self.jobReportLine = ko.pureComputed(function () {
            var r = self.jobReport();
            function m(mm) { return (Math.round((mm || 0) / 100) / 10).toFixed(1) + " m"; }
            return (r.done || 0) + " bands, " + m(r.burn_mm) + " burned (plan " + m(r.plan_mm) + ")" +
                   (r.energy_j ? ", " + (Math.round(r.energy_j / 100) / 10).toFixed(1) + " kJ" : "") + ".";
        });
        self.jobPlans = ko.pureComputed(function () {
            return ((self.job() || {}).plans || []).map(function (p) {
                return {name: p.name, detail: p.bands + " bands, " + p.mode + ", in " + p.folder};
            });
        });
        self.jobLightBurn = ko.pureComputed(function () {
            var host = (self.job() || {}).lightburn;
            return host ? " (" + host + ")" : "";
        });
        self.rotaryStale = ko.pureComputed(function () {
            var r = self.rotary();
            return r && r.stale ? (r.stale.reason || "no reason given") : "";
        });
        self.jobEvents = ko.pureComputed(function () {
            return ((self.job() || {}).events || []).slice().reverse().map(function (e) { return jobHm(e[0]) + "  " + e[1]; });
        });
        self.jobNeedsRebind = ko.pureComputed(function () {
            var j = self.job() || {};
            return j.state === "needs_you" && /measurement or the rotary's angle frame has changed/.test(j.reason || "");
        });
        self.jobCanStart = ko.pureComputed(function () {
            var st = self.jobState();
            return self.canProbe() && (self.jobReport().pending || 0) > 0 && !self.running() &&
                   (st === "ready" || st === "held" || st === "needs_you");
        });
        self.jobShowRun = ko.pureComputed(function () {
            return self.jobBusy() || (self.jobReport().pending || 0) > 0;
        });
        self.jobStartLabel = ko.pureComputed(function () {
            if (self.jobStartAt()) return "Start at " + self.jobStartAt();
            if (self.jobRehearse()) return "Rehearse (beam off)";
            return (self.jobReport().done || 0) > 0 || self.jobState() === "held" ? "Resume" : "Start";
        });
        function jobDone(out) {
            if (out && out.job) { self.job(out.job); jobFetched = Date.now(); }
            self.refresh();
        }
        function jobFail(response) { self.jobMessage(errorText(response)); }
        self.jobStart = function () {
            self.jobMessage("");
            command("job_start", {hold_at: self.jobHoldAt() || null, start_at: self.jobStartAt() || null,
                                  dry_run: !!self.jobRehearse()}).done(jobDone).fail(jobFail);
        };
        self.jobHold = function () { self.jobMessage(""); command("job_hold", {}).done(jobDone).fail(jobFail); };
        self.jobHoldSet = function () {
            self.jobMessage("");
            command("job_hold", self.jobHoldAt() ? {at: self.jobHoldAt()} : {clear: true}).done(jobDone).fail(jobFail);
        };
        var jobTimer = null;
        function twice(flag, value, run) {
            if (flag() !== value) {
                flag(value);
                window.clearTimeout(jobTimer);
                jobTimer = window.setTimeout(function () { flag(typeof value === "string" ? "" : false); }, 5000);
                return;
            }
            flag(typeof value === "string" ? "" : false);
            run();
        }
        self.jobStop = function () {
            twice(self.jobStopPending, true, function () { command("job_stop", {}).done(jobDone).fail(jobFail); });
        };
        self.jobClear = function () {
            twice(self.jobClearPending, true, function () { command("job_clear", {}).done(jobDone).fail(jobFail); });
        };
        self.jobBand = function (id, action) {
            self.jobMessage("");
            var run = function () { command("job_band", {id: id, action: action}).done(jobDone).fail(jobFail); };
            if (action === "retry") twice(self.jobRetryPending, id, run); else run();
        };
        self.jobRebind = function () { command("job_rebind", {}).done(jobDone).fail(jobFail); };
        self.jobHang = ko.pureComputed(function () {
            var h = (self.job() || {}).hang;
            if (!h) return "";
            return "The printer stopped answering mid-burn at " + jobHm(h.wall) + ", and its power was cut or must be" +
                   (h.angle ? ": " + h.angle : "") + ". The home marks the measurement stale: clear that on the Rotary tab first.";
        });
        self.jobHangPending = ko.observable(false);
        self.jobHangAck = function () {
            twice(self.jobHangPending, true, function () {
                command("job_hang_ack", {angle_restored: true}).done(jobDone).fail(jobFail);
            });
        };
        self.jobLoadFiles = function (vm, event) {
            var files = Array.prototype.slice.call(event.target.files || []);
            if (!files.length) return;
            self.jobMessage("");
            var plans = [], left = files.length;
            files.sort(function (a, b) { return a.name < b.name ? -1 : 1; }).forEach(function (file, i) {
                var reader = new FileReader();
                reader.onload = function () {
                    try { plans[i] = JSON.parse(reader.result); }
                    catch (e) { self.jobMessage(file.name + " is not a plan file (" + e.message + ")."); plans[i] = null; }
                    left -= 1;
                    if (left === 0 && plans.every(function (p) { return p; })) {
                        command("job_load", {plans: plans, folder: self.jobFolder() || null}).done(jobDone).fail(jobFail);
                    }
                };
                reader.readAsText(file);
            });
            event.target.value = "";
        };
        function saveJson(name, value) {
            var blob = new Blob([JSON.stringify(value, null, 1)], {type: "application/json"});
            var link = document.createElement("a");
            link.href = window.URL.createObjectURL(blob);
            link.download = name;
            document.body.appendChild(link);
            link.click();
            document.body.removeChild(link);
            window.setTimeout(function () { window.URL.revokeObjectURL(link.href); }, 1000);
        }
        self.jobDownload = function () {
            command("job_report", {}).done(function (out) {
                var d = new Date();
                saveJson("octoburn-job-" + d.getFullYear() + two(d.getMonth() + 1) + two(d.getDate()) + "-" +
                         two(d.getHours()) + two(d.getMinutes()) + ".json",
                         {octoburn_ledger: out.octoburn_ledger, saved: out.saved, report: out.report, plans: out.plans});
            }).fail(jobFail);
        };

        // -- saved objects (Rotary pane): rotary measurements kept by name ------------------
        self.objLibrary = ko.observableArray([]);
        self.objName = ko.observable("");
        self.objNote = ko.observable("");
        self.objMessage = ko.observable("");
        self.objMessageBad = ko.observable(false);
        self.objTrusted = ko.observable(false);
        self.objTrustReason = ko.observable("");
        self.objForgetPending = ko.observable("");
        function objSay(text, bad) { self.objMessage(text); self.objMessageBad(!!bad); }
        function objFail(response) { objSay(errorText(response), true); }
        function objRows(list) {
            self.objLibrary((list || []).map(function (o) {
                var bits = [];
                if (o.diameter) bits.push(o.diameter.toFixed(1) + " mm");
                if (o.body_length) bits.push(o.body_length + " mm long");
                if (o.profile) bits.push("shaped");
                if (o.saved) bits.push("saved " + new Date(o.saved * 1000).toLocaleDateString());
                return {name: o.name, detail: bits.join(", ") + (o.note ? ". " + o.note : "")};
            }));
        }
        self.objRefresh = function () { command("rotary_library", {}).done(function (out) { objRows(out.library); }); };
        self.objSave = function () {
            command("rotary_save", {name: self.objName(), note: self.objNote()}).done(function (out) {
                objRows(out.library); objSay("Saved as \"" + out.name + "\"."); self.objName(""); self.objNote("");
            }).fail(objFail);
        };
        self.objLoad = function (name, same) {
            command("rotary_load", {name: name, same_clamping: !!same}).done(function (out) {
                objSay("\"" + name + "\" is the measurement now" + (out.complete ? "." :
                       ", marked stale: look at it on this clamping, then press Use it as it is with a reason, or measure again."));
                self.refresh();
            }).fail(objFail);
        };
        self.objForget = function (name) {
            twice(self.objForgetPending, name, function () {
                command("rotary_forget", {name: name}).done(function (out) { objRows(out.library); }).fail(objFail);
            });
        };
        self.objExport = function () {
            command("rotary_export", {}).done(function (out) { saveJson(out.filename, out.record); }).fail(objFail);
        };
        self.objImportFile = function (vm, event) {
            var file = (event.target.files || [])[0];
            if (!file) return;
            var reader = new FileReader();
            reader.onload = function () {
                var record;
                try { record = JSON.parse(reader.result); }
                catch (e) { objSay(file.name + " is not a record (" + e.message + ").", true); return; }
                command("rotary_import", {record: record, trusted: !!self.objTrusted(), note: "from the file " + file.name})
                    .done(function (out) {
                        objSay("Brought in: " + out.summary.diameter.toFixed(2) + " mm, body Y" + out.summary.body_from_y +
                               " to Y" + out.summary.body_to_y + (out.complete ? "." : ". Marked stale: look at it on this " +
                               "clamping, then press Use it as it is with a reason, or measure again."));
                        self.refresh();
                    }).fail(objFail);
            };
            reader.readAsText(file);
            event.target.value = "";
        };
        self.objTrust = function () {
            command("rotary_trust", {reason: self.objTrustReason()}).done(function () {
                objSay("The measurement is in force again."); self.objTrustReason(""); self.refresh();
            }).fail(objFail);
        };

        // -- the touchscreen link (Calibrate tab) ------------------------------------------------
        // What the touchscreen keeps for itself, beside OctoBurn's own. The server asks the
        // touchscreen and decides every verdict; this shows its rows and sends the buttons. Nothing
        // is asked until a button is pressed, and the two that write ask first.
        self.screenInfo = ko.observable({});            // the last answer: state, rows, preview
        self.screenBusy = ko.observable(false);
        self.screenMessage = ko.observable("");
        var screenTimer = null, screenAsked = 0;
        function px(point) { return point ? "(" + point[0].toFixed(1) + ", " + point[1].toFixed(1) + ")" : "none"; }
        function screenTake(out, said) {
            put(self.screenInfo, {state: out.state || self.screenInfo().state, rows: out.rows || self.screenInfo().rows || [],
                                  preview: out.preview || null});
            self.screenMessage(said || out.message || "");
        }
        self.screenRows = ko.pureComputed(function () { return self.screenInfo().rows || []; });
        self.screenPreview = ko.pureComputed(function () { return self.screenInfo().preview || null; });
        self.screenState = ko.pureComputed(function () {
            var info = self.screenInfo(), warn = (info.rows || []).filter(function (r) { return r.tone === "check"; }).length;
            if (info.state === "waiting") return "(waiting for you at the touchscreen)";
            if (info.state !== "linked") return "(not read)";
            return warn ? "(" + warn + " to look at)" : "(read, nothing to look at)";
        });
        self.screenPreviewText = ko.pureComputed(function () {
            var p = self.screenPreview();
            if (!p) return "";
            if (p.error) return "OctoBurn's side cannot be worked out: " + p.error;
            var where = "From the " + p.machine + "'s photo position (X" + p.pose[0] + " Y" + p.pose[1] + " Z" + p.pose[2] +
                "), in pixels of the 1024 x 1280 photo. ";
            if (!p.screen) return where + "The touchscreen has no camera calibration stored.";
            if (p.worst_mm === null) return where + "The two cannot be compared corner by corner.";
            return where + "At the worst corner the two are " + p.worst_px.toFixed(1) + " pixels apart, which is " +
                p.worst_mm.toFixed(1) + " mm at the bed" + (p.worst_mm <= p.tolerance_mm ? ": they agree." : ".");
        });
        self.screenPoints = ko.pureComputed(function () {
            var p = self.screenPreview();
            if (!p || !p.octoburn) return [];
            return p.octoburn.corners.map(function (c, i) {
                var d = p.differences ? p.differences[i] : null;
                return {corner: "X" + c[0] + " Y" + c[1], theirs: p.differences ? px(p.screen.points[i]) : "none",
                        ours: px(p.octoburn.points[i]), px: d ? d.px_off.toFixed(1) + " px" : "",
                        mm: d ? d.mm_off.toFixed(1) + " mm" : ""};
            });
        });
        self.screenNote = ko.pureComputed(function () { return (self.screenPreview() || {}).note || ""; });
        self.screenCanPush = ko.pureComputed(function () { var p = self.screenPreview(); return !!(p && p.octoburn && !p.error); });
        function screenSaved() {
            return ((self.screenPreview() || {}).backups || []).filter(function (b) { return b.restorable; })[0] || null;
        }
        self.screenCanRestore = ko.pureComputed(function () { return !!screenSaved(); });
        self.screenBackupText = ko.pureComputed(function () {
            var b = screenSaved();
            return b ? "Saved from the touchscreen " + new Date(b.time * 1000).toLocaleString() + " (" + b.why + "): " + b.name + "."
                     : "Nothing has been saved from the touchscreen yet.";
        });
        // The first read puts a request on the touchscreen; the server holds it open for 90 s, and
        // this asks again every 2 s until it is accepted or given up (at most 60 times).
        self.screenRead = function () {
            if (screenTimer) { window.clearTimeout(screenTimer); screenTimer = null; }
            screenAsked = 0;
            self.screenMessage("Asking the touchscreen...");
            screenAsk();
        };
        function screenAsk() {
            self.screenBusy(true);
            command("screen_read", {}).done(function (out) {
                screenTake(out);
                if (out.state === "waiting" && ++screenAsked < 60) {
                    screenTimer = window.setTimeout(screenAsk, 2000);
                    return;
                }
                self.screenBusy(false);
            }).fail(function (response) { self.screenBusy(false); fail(self.screenMessage)(response); });
        }
        self.screenPush = function () {
            var p = self.screenPreview();
            if (!p || !p.octoburn) return;
            if (!window.confirm("Push OctoBurn's camera calibration to the touchscreen?\n\n" +
                    "The touchscreen's own camera calibration is replaced" +
                    (p.worst_mm !== null ? " (the two are up to " + p.worst_mm.toFixed(1) + " mm apart at the bed)" : "") +
                    ". Luban's camera capture uses it from then on. " +
                    (p.screen ? "What the touchscreen holds now is saved first, and Restore puts it back."
                              : "The touchscreen holds none now, so there will be nothing to restore.") +
                    (p.note ? "\n\n" + p.note : ""))) return;
            self.screenBusy(true);
            command("screen_calib_push", {confirm: true}).done(function (out) {
                screenTake(out, "Written to the touchscreen and read back: it holds OctoBurn's camera calibration now." +
                    (out.restorable ? " What it held before is saved as " + out.backup + "." : "") +
                    " Press Read the touchscreen to see the table again.");
            }).fail(fail(self.screenMessage)).always(function () { self.screenBusy(false); });
        };
        self.screenRestore = function () {
            var b = screenSaved();
            if (!b) return;
            if (!window.confirm("Restore the touchscreen's camera calibration?\n\n" +
                    "The calibration saved " + new Date(b.time * 1000).toLocaleString() + " (" + b.why + ") is written back to " +
                    "the touchscreen. What the touchscreen holds now is saved first.")) return;
            self.screenBusy(true);
            command("screen_calib_restore", {name: b.name, confirm: true}).done(function (out) {
                screenTake(out, out.changed ? "Written back to the touchscreen and read back: it holds the saved camera " +
                    "calibration (" + out.restored + ") again." : "The touchscreen already holds that calibration: nothing was sent.");
            }).fail(fail(self.screenMessage)).always(function () { self.screenBusy(false); });
        };

        // -- state from the server ------------------------------------------------------

        // Asked for every few seconds: only a real change redraws (a list drawn again under the
        // mouse would lose the click on a button in it).
        function put(target, value) {
            if (JSON.stringify(target()) !== JSON.stringify(value)) target(value);
        }

        // The safety display: the status strip, the armed, alarm and running bars, the sidebar and
        // what the buttons' guards read. refreshStatus copies this in every few seconds, so
        // nothing here may touch a field the user types in.
        function applyState(data) {
            self.damagedText((data.damaged || []).map(function (d) { return d.what + ": " + d.why; }).join("; "));
            put(self.frameInfo, data.frame || {});
            put(self.kitInfo, data.kit || {});
            self.running(!!data.running);
            self.mode(data.mode || "");
            var p = data.progress;
            self.waitingForTap(!!(p && p.waiting_for_tap) && !!data.running);
            self.message(p ? p.message : "");
            self.done(p && p.done ? p.done : 0);
            self.total(p && p.total ? p.total : 0);
            put(self.heightMap, data.height_map || null);
            put(self.meshState, data.mesh || {});
            bedApplyLight(data);
            put(self.detected, data.detected || null);
            put(self.filament, data.filament || null);             // filament: the Filament card
            put(self.bridge, data.bridge || {});
            armSync((data.bridge || {}).laser_seconds_left);
            self.job(data.job || null);                     // the job queue (Job tab)
            jobFetched = Date.now();
            put(self.purifierInfo, data.purifier || {});
            put(self.headSwapInfo, data.swap || {});
            put(self.flatFocus, data.flat_focus || {});
            platformSeen(data.platform_height);
            put(self.uiReady, data.ready || []);
            self.guideLeft(data.setup_left === undefined ? null : data.setup_left);
            self.uiAutoFrame(!!data.focus_after_frame);
            self.uiFlatHop(data.flat_hop !== false);
            put(self.uiAutoMode, data.auto_mode || {});
            self.uiHomedHead(data.homed_head || null);
            if (!autoHeightLoaded && data.auto_mode && data.auto_mode.flat_height != null) {
                self.uiFocusHeight(String(data.auto_mode.flat_height));
                autoHeightLoaded = true;
            }
            put(self.doorInfo, data.door || null);
            self.closeupImage(data.closeup_image === undefined ? null : !!data.closeup_image);
            put(self.rotary, data.rotary || null);
            var rs = data.rotary || {};
            if (!rotaryGuessed && rs.body_from_y != null && rs.body_to_y != null) {
                self.rotaryFrom(Math.round(rs.body_from_y));
                self.rotaryTo(Math.round(rs.body_to_y));
                rotaryGuessed = true;
            }
            self.uiStatusKnown(true);
        }

        self.refresh = function () {
            var seq = ++statusSeq;
            OctoPrint.simpleApiGet(PLUGIN).done(function (data) {
                statusAnswered();
                refreshing = true;
                try {
                    if (statusNewer(seq)) applyState(data);
                    self.log((data.log || []).join("\n") + (data.log && data.log.length ? "\n" : ""));
                    self.error(data.error ? "Failed: " + data.error : "");
                    self.settingsError(data.settings_error || "");
                    self.espUrl(data.esp_url || "");
                    put(self.quoted, data.quoted || {});
                    self.probeConfigured(!!String(data.esp_url || "").trim());
                    if (!self.running()) self.pointsText(data.points || "");
                    self.modules(data.modules || []);
                    self.selectedModule(data.selected_module);
                    self.calibration(data.calibration || {});
                    self.calibrationReport(data.calibration_report || null);
                    var h = data.heights || {};
                    self.heightsMissing(h.missing || []);
                    self.safeZInput(h.safe_z === null || h.safe_z === undefined ? "" : h.safe_z);
                    self.zFloorInput(h.z_floor === null || h.z_floor === undefined ? "" : h.z_floor);
                    self.tapTestEnabled(data.tap_test !== false);
                    showModuleXy();
                    var session = data.session || {};
                    self.sessionOk(!!session.ok);
                    self.sessionReason(session.reason || "");
                    self.flatBedZ(data.flat_bed_z === undefined ? null : data.flat_bed_z);
                    if (data.here_max_descent !== undefined && data.here_max_descent !== null) {
                        self.hereMaxDescent(data.here_max_descent);
                    }
                    // the saved defaults, once; after that the panel keeps what the user typed
                    if (!hereSquareLoaded && data.here_square_size !== undefined && data.here_square_size !== null) {
                        self.hereSquareSize(data.here_square_size);
                        self.hereSquareN(data.here_square_n);
                        hereSquareLoaded = true;
                    }
                    if (data.calibration && data.calibration.x !== null && data.calibration.x !== undefined) {
                        self.calibX(data.calibration.x);
                        self.calibY(data.calibration.y);
                    }
                    self.last(data.last || null);
                    var before = (self.closeupInfo().last || {}).time;
                    self.closeupInfo(data.closeup || {});
                    calibSeed((data.closeup || {}).calib);
                    ladderSeed(data.focus_ladder);
                    put(self.slopeInfo, data.bed_plane || {});
                    self.dotInfo(data.dot || {});
                    self.obstacles(data.obstacles || []);
                    self.burnHistory(data.burns || {});
                    put(self.bedInfo, data.printing || {});
                    put(self.guideInfo, data.setup || null);
                    if (data.closeup && data.closeup.last && data.closeup.last.time !== before) self.closeupT(Date.now());
                } finally {
                    refreshing = false;
                }
                showTable(data.table);
                showHere(data.here);
            });
        };

        // -- the status keeps itself up to date -----------------------------------------
        // The strip and the armed bar are the safety display. While the tab, the Control tab's
        // panel or the sidebar entry can be seen (and the browser tab is not hidden) the page asks
        // for the light status every few seconds, counts the arm time down itself in between, and
        // shows "status unknown" instead of the last answer once OctoPrint has stopped answering.
        var STATUS_POLL_MS = 2500, STATUS_UNKNOWN_MS = 10000, STATUS_TIMEOUT_MS = 8000;
        var statusBusy = false;                   // a request is out: the next one waits for it
        var statusFresh = Date.now();             // the last answer (or when the display came back into view)
        var statusWasShown = false;
        var statusSeq = 0, statusApplied = 0;     // requests in the order sent, and the newest one shown
        self.uiNow = ko.observable(Date.now());
        self.uiArmUntil = ko.observable(null);    // this browser's clock, ms: when the arm runs out
        self.uiStatusKnown = ko.observable(false);       // a first answer has come
        self.uiStatusUnknown = ko.observable(false);     // no answer for STATUS_UNKNOWN_MS

        function statusAnswered() {
            statusFresh = Date.now();
            self.uiStatusUnknown(false);
        }
        // Answers can come back out of order (a poll sent just before Arm, answered just after the
        // refresh that followed it): an older one never replaces a newer one, or "armed" would
        // flick back to "safe" until the next poll.
        function statusNewer(seq) {
            if (seq < statusApplied) return false;
            statusApplied = seq;
            return true;
        }
        // The server sends whole seconds left: keep our own count unless the two have drifted apart.
        function armSync(left) {
            if (!left) { self.uiArmUntil(null); return; }
            var until = Date.now() + left * 1000, had = self.uiArmUntil();
            if (had === null || Math.abs(until - had) > 1500) self.uiArmUntil(until);
        }
        self.uiArmLeft = ko.pureComputed(function () {
            var until = self.uiArmUntil();
            return until === null ? 0 : Math.max(0, Math.ceil((until - self.uiNow()) / 1000));
        });
        function statusShown() {
            if (document.hidden || !self.loginState.isUser()) return false;
            return $("#laserheightprobe_tab, #laserheightprobe_control, #laserheightprobe_state").filter(":visible").length > 0;
        }
        self.refreshStatus = function () {
            if (statusBusy) return;               // never two at once: a slow answer is waited for, not stacked
            statusBusy = true;
            var seq = ++statusSeq;
            OctoPrint.simpleApiGet(PLUGIN, {data: {light: 1}, timeout: STATUS_TIMEOUT_MS}).done(function (data) {
                var was = self.running();
                statusAnswered();
                if (!statusNewer(seq)) return;
                applyState(data);
                if (was && !self.running()) self.refresh();     // a job ended unseen: fetch its results
            }).always(function () { statusBusy = false; });
        };
        function statusPoll() {
            if (statusShown()) self.refreshStatus();
        }
        // Once a second: the arm time, the "status unknown" flag, and a refresh at once when the
        // display comes back into view or the arm time has run out.
        function statusClock() {
            var now = Date.now(), shown = statusShown();
            var back = shown && !statusWasShown;
            statusWasShown = shown;
            if (!shown) return;                   // hidden: nothing is asked, nothing counts
            if (back) statusFresh = now;          // the first answer gets its ten seconds
            self.uiNow(now);
            self.uiStatusUnknown(now - statusFresh > STATUS_UNKNOWN_MS);
            var until = self.uiArmUntil();
            if (back || (until !== null && now >= until)) self.refreshStatus();
        }

        // -- what is fitted -----------------------------------------------------------

        // Unknown (not read yet) counts as a laser, so nothing hides before the first read.
        self.isLaser = ko.pureComputed(function () {
            var d = self.detected();
            return !d || !!d.laser;
        });
        self.rotaryOn = ko.pureComputed(function () {
            var d = self.detected();
            return !!(d && d.rotary);
        });
        self.pickModule = ko.pureComputed(function () {
            var d = self.detected();
            return !d || !d.module_known;
        });
        self.detectedText = ko.pureComputed(function () {
            var d = self.detected();
            if (!d) return "What is fitted has not been read from the printer yet.";
            var parts = [(d.toolhead || "a head it does not name") + (d.laser && d.module ? " (the " + d.module + ")" : "")];
            if (d.laser && !d.module) parts.push("a laser the printer cannot name (pick it below)");
            parts.push(d.rotary ? (d.rotary_unusable ? "the rotary plugged in but unusable" : "the rotary plugged in") : "no rotary");
            if (d.problem) {
                parts.push(d.problem);
            } else if (d.security) {
                parts.push(d.security.state === 0 ? "the laser clipped onto the head"
                    : "the laser will not fire: " + securityWords(d.security));
            }
            return "The printer reports: " + parts.join(", ") + ".";
        });
        // The laser module's own safety report (M2002 S1) in words; the code stays for a bug report.
        function securityWords(sec) {
            var why = {4: "it is not clipped onto the head", 2: "it is too hot"}[sec.state] || "it reports a fault";
            return why + " (code 0x" + sec.state.toString(16) + ")";
        }
        self.detectedWarning = ko.pureComputed(function () {
            var d = self.detected();
            return !!(d && d.security && d.security.state !== 0);
        });

        // Detect sits in the status strip and on the Control tab's panel: a failure shows under the
        // strip and in the panel (it used to go to the Laser card, three cards down the Burn pane)
        self.detect = function () {
            self.panelError("");
            command("detect").done(function (out) { self.error(""); self.detected(out.detected); self.refresh(); })
                .fail(function (response) {
                    var text = "Detect failed: " + errorText(response);
                    self.error(text);
                    self.panelError(text);
                });
        };

        // -- pointer and beam offset (by hand, from the Control tab) ---------------------

        self.togglePointer = function () {
            self.laserMessage("");
            command("pointer", {on: !self.handPointer()}).done(function (out) { self.handPointer(out.pointer); })
                .fail(fail(self.laserMessage));
        };
        self.markPin = function () {
            self.laserMessage("");
            command("beam_offset", {step: "pin"}).done(function (out) {
                self.offsetPin(out.pin);
                self.offsetResult(null);
            }).fail(fail(self.laserMessage));
        };
        self.markBeam = function () {
            self.laserMessage("");
            command("beam_offset", {step: "beam"}).done(function (out) { self.offsetResult(out); })
                .fail(fail(self.laserMessage));
        };
        self.saveBeamOffset = function () {
            var r = self.offsetResult();
            if (!r) return;
            if (!window.confirm("Save dx " + r.dx.toFixed(3) + ", dy " + r.dy.toFixed(3) + " mm as the " +
                                r.module + "'s beam offset?")) return;
            command("set_xy_offset", {module: r.module, dx: r.dx, dy: r.dy}).done(function () {
                self.laserMessage("Saved the " + r.module + " beam offset.");
                self.refresh();
            }).fail(fail(self.laserMessage));
        };

        // -- rotary and the LightBurn bridge (tab) ------------------------------------------

        self.rotaryDiameterText = ko.pureComputed(function () {
            var r = self.rotary();
            if (!r || !r.diameter) return "";
            return r.diameter.toFixed(2) + " mm" + (r.diameter_measured ? " (measured)" : " (typed in)");
        });
        self.rotaryRunoutText = ko.pureComputed(function () {
            var r = self.rotary();
            if (!r || r.runout_swing === null || r.runout_swing === undefined) return "";
            var where = (r.runout_swing_by_y || []).map(function (t) {
                return "Y" + Math.round(t[0]) + " " + t[1].toFixed(1);
            }).join(", ");
            var tol = (r.runout_tolerance || 3).toFixed(1);
            return "Runout: the top swings " + r.runout_swing.toFixed(1) + " mm per turn (" + where + "). " +
                (r.runout_within ? "Within the " + tol + " mm tolerance: accepted, and rotary mode follows it in Z."
                                 : "Over the " + tol + " mm tolerance: reseat the object truer in the chuck, or focus drifts by up to " +
                                   (r.runout_swing / 2).toFixed(1) + " mm either way.");
        });
        self.measureRotary = function () {
            var last = self.hereLast();
            if (!last) { self.uiRotaryMeasure("Probe here on the top of the object first (Control tab)."); return; }
            var from = number(self.rotaryFrom()), to = number(self.rotaryTo());
            if (from === null || to === null || to - from < 20) {
                self.uiRotaryMeasure("Guess where the body runs (free end and chuck end), at least 20 mm apart.");
                return;
            }
            var params = {axis_x: last.x, crown: last.z, free_end_guess: from, chuck_end_guess: to,
                          y_chuck_limit: number(self.rotaryChuckLimit())};
            if (number(self.rotaryKnown()) !== null) params.known_diameter = number(self.rotaryKnown());
            if (!window.confirm("Measure the object in the chuck? The head touches the rotary housing past " +
                                "the soft Y limit first, then the object inside Y" + from + " to Y" + to + ", walking out to find its ends.")) return;
            self.uiRotaryMeasure("");
            command("rotary", {params: params}).done(function () { self.running(true); })
                .fail(fail(self.uiRotaryMeasure));
        };
        self.downloadTemplate = function () {
            command("rotary_template").done(function (out) {
                var blob = new Blob([out.content], {type: "application/xml"});
                var link = document.createElement("a");
                link.href = URL.createObjectURL(blob);
                link.download = out.filename;
                document.body.appendChild(link);
                link.click();
                window.setTimeout(function () { URL.revokeObjectURL(link.href); link.remove(); }, 1000);
                self.uiRotaryCheck("Saved " + out.filename + ": rotary diameter " + out.summary.diameter.toFixed(2) +
                                   ", " + out.summary.touches + " touches.");
            }).fail(fail(self.uiRotaryCheck));
        };
        self.rotaryTurnText = ko.observable("");
        self.rotaryTurn = function (how) {
            self.rotaryTurnText("Turning...");
            command("rotary_turn", how).done(function (out) {
                self.rotaryTurnText("B" + out.b.toFixed(1) + ", head at Z" + out.z.toFixed(1) + ".");
            }).fail(fail(self.rotaryTurnText));
        };
        // -- the close-up camera --------------------------------------------
        self.closeupSrc = ko.pureComputed(function () {
            return "plugin/laserheightprobe/closeup_preview.jpg?t=" + self.closeupT();
        });
        self.closeupUrl = ko.pureComputed(function () {
            return window.location.protocol + "//" + window.location.host + "/plugin/laserheightprobe/closeup.mjpg";
        });
        self.closeupText = ko.pureComputed(function () {
            var c = self.closeupInfo() || {};
            if (c.available === false) return "numpy and OpenCV are not installed in OctoPrint's Python.";
            if (!c.model) return "Not calibrated yet.";
            var text = "Calibrated (camera " + c.model.t.map(function (v) { return v.toFixed(1); }).join(", ") + " mm from the beam).";
            var last = c.last;
            if (last && last.tiles) {
                text += " Last close-up: " + last.tiles + " tile" + (last.tiles === 1 ? "" : "s") + " at height " + last.height + " mm";
                text += last.seam_mm !== null && last.seam_mm !== undefined ? ", tiles agree within " + last.seam_mm.toFixed(2) + " mm." : ".";
                if (last.photos_time) {
                    var mins = Math.round((Date.now() / 1000 - last.photos_time) / 60);
                    text += " Photos taken " + (mins < 1 ? "just now" : mins + " min ago") + ".";
                    if (last.overview_time && last.overview_time > last.photos_time + 5)
                        text += " The overview is newer than the close-up photos: take the close-up again if anything under the box moved.";
                }
            }
            return text;
        });
        // The Stand-off setting against the calibration in use (from the server, for flat work). A
        // calibration from the large board starts at Z80 and the setting's default is 50: every
        // close-up was then refused. The page says so and offers the change; it never makes it itself.
        self.closeupStandoffInfo = ko.pureComputed(function () {
            return (self.closeupInfo() || {}).standoff || null;
        });
        self.closeupStandoffBad = ko.pureComputed(function () {
            var s = self.closeupStandoffInfo();
            return !!s && !s.ok;
        });
        self.closeupStandoffSuggest = ko.pureComputed(function () {
            var s = self.closeupStandoffInfo();
            return s && !s.ok && s.suggest !== null && s.suggest !== undefined ? s.suggest : null;
        });
        self.closeupStandoffHint = ko.pureComputed(function () {
            var s = self.closeupStandoffInfo();
            if (!s) return "";
            return "Empty: the setting, " + s.value + " mm." + (s.lo === null ? "" :
                " The camera calibration covers a Stand-off of " + s.lo + " to " + s.hi + " mm (the head's Z over the bare bed" +
                (self.uiPlatform() ? "; the head goes higher by what is fitted on it)." : ")."));
        });
        self.closeupStandoffWarning = ko.pureComputed(function () {
            var s = self.closeupStandoffInfo();
            if (!s || s.ok) return "";
            if (s.lo === null) return "The Stand-off setting cannot reach the heights the camera calibration in use covers: " +
                "close-ups are refused. Calibrate with a board that is photographed from the height you work at.";
            return "The Stand-off setting is " + s.value + " mm, but the camera calibration in use covers a Stand-off of " +
                s.lo + " to " + s.hi + " mm: close-ups are refused until the setting is changed.";
        });
        self.closeupStandoffFix = function () {
            var to = self.closeupStandoffSuggest();
            if (to === null) return;
            command("closeup_standoff", {value: to}).done(function (out) {
                self.closeupMessage("The Stand-off setting is now " + out.value + " mm.");
                self.refresh();
            }).fail(fail(self.closeupMessage));
        };
        self.closeupStartText = ko.pureComputed(function () {
            var h = parseFloat(self.closeupHeight());
            return "Take close-up at height " + (isNaN(h) ? "?" : h.toFixed(1)) + " mm" + (h === 0 ? " (flat)" : "");
        });
        self.closeupRectAttr = function (r) {
            if (!r) return {};
            var x0 = Math.min(r[0], r[2]), x1 = Math.max(r[0], r[2]);
            var y0 = Math.min(r[1], r[3]), y1 = Math.max(r[1], r[3]);
            return {x: x0, y: 350 - y1, width: x1 - x0, height: y1 - y0};
        };
        function closeupPoint(event) {
            var box = event.currentTarget.getBoundingClientRect();
            return {x: Math.max(0, Math.min(320, (event.clientX - box.left) / box.width * 320)),
                    y: Math.max(0, Math.min(350, 350 - (event.clientY - box.top) / box.height * 350))};
        }
        self.closeupDragStart = function (data, event) {
            var p = closeupPoint(event);
            closeupDrag = p;
            self.closeupPlanData(null);
            self.closeupBox({x0: p.x, y0: p.y, x1: p.x, y1: p.y});
            return false;
        };
        self.closeupDragMove = function (data, event) {
            if (!closeupDrag) return true;
            var p = closeupPoint(event);
            self.closeupBox({x0: closeupDrag.x, y0: closeupDrag.y, x1: p.x, y1: p.y});
            return false;
        };
        self.closeupDragEnd = function () {
            if (!closeupDrag) return true;
            closeupDrag = null;
            var b = self.closeupBox();
            if (b && (Math.abs(b.x1 - b.x0) < 2 || Math.abs(b.y1 - b.y0) < 2)) self.closeupBox(null);
            return true;
        };
        function closeupArgs() {
            var b = self.closeupBox();
            var args = {box: [Math.min(b.x0, b.x1), Math.min(b.y0, b.y1), Math.max(b.x0, b.x1), Math.max(b.y0, b.y1)],
                        height: self.closeupHeight()};
            if (self.closeupStandoff() !== "") args.standoff = self.closeupStandoff();
            return args;
        }
        self.closeupOverview = function () {
            self.closeupMessage("Taking the overview photo...");
            command("head_photo").done(function () {
                command("closeup_clear").done(function () {
                    self.closeupMessage("Overview taken.");
                    self.closeupT(Date.now());
                    self.refreshStatus();                  // the first photo: the drawing area appears
                }).fail(function (r) {
                    self.closeupMessage("Overview taken (" + errorText(r) + ").");
                });
            }).fail(fail(self.closeupMessage));
        };
        self.closeupPlan = function () {
            command("closeup_plan", closeupArgs()).done(function (plan) {
                self.closeupPlanData(plan);
                self.closeupMessage(plan.tiles.length + " tile" + (plan.tiles.length === 1 ? "" : "s") + " at Z" +
                                    plan.head_z.toFixed(1) + ", about " + Math.round(plan.seconds) + " s. The hood stays " +
                                    plan.clearance.toFixed(0) + " mm above the height you gave.");
            }).fail(fail(self.closeupMessage));
        };
        self.closeupStart = function () {
            command("closeup", closeupArgs()).done(function (out) {
                self.closeupMessage("Close-up started: " + out.tiles + " tile" + (out.tiles === 1 ? "" : "s") +
                                    ", about " + Math.round(out.seconds) + " s.");
            }).fail(fail(self.closeupMessage));
        };
        self.closeupClear = function () {
            command("closeup_clear").done(function () {
                self.closeupPlanData(null);
                self.closeupT(Date.now());
            }).fail(fail(self.closeupMessage));
        };

        self.purifierText = ko.pureComputed(function () {
            var p = self.purifierInfo() || {};
            if (p.enabled === undefined) return "";
            if (!p.enabled) return "Off in the settings.";
            var air = "";
            if (p.pm25 !== null && p.pm25 !== undefined) {
                air = " Air: PM2.5 " + Math.round(p.pm25) + " \u00b5g/m\u00b3" +
                    (p.hcho !== null && p.hcho !== undefined ? ", formaldehyde " + Math.round(p.hcho) : "") +
                    (p.air_age_s !== null && p.air_age_s !== undefined ? " (" + Math.round(p.air_age_s) + " s ago)." : ".");
            }
            var text = p.power ? "Running at gear " + p.gear + ": " + p.reason + "." :
                (p.phase === "idle" ? "Idle" + (p.reason ? ". It last stopped because: " + p.reason : "") + "." : p.reason + ".");
            if (p.dose_j) text += " This job: " + Math.round(p.dose_j) + " J.";
            if (!p.ha) text += " No Home Assistant token: no socket or air readings, so the fan runs on a timer.";
            var f = p.filter || {};
            if (f.lifetime) text += " Filter: " + f.lifetime + (f.lifetime === "low" ? " (replace it soon)" : "") + ".";
            var r = p.run || {};
            if (r.run_s) {
                var mins = Math.round(r.run_s / 60), g = r.by_gear || {};
                text += " Fan time " + (mins >= 60 ? Math.floor(mins / 60) + " h " + (mins % 60) + " min" : mins + " min") +
                    " (gear 1/2/3: " + [1, 2, 3].map(function (k) { return Math.round((g[k] || 0) / 60); }).join("/") + " min)" +
                    (r.since ? " since " + new Date(r.since * 1000).toLocaleDateString() : "") + ".";
            }
            if (p.error) text += " Problem: " + p.error + ".";
            return text + air;
        });
        self.dotText = ko.pureComputed(function () {
            var d = self.dotInfo() || {};
            if (!d.calibrated) return "Calibrate the red dot first: Calibrate tab, Close-up camera and red dot, step 4.";
            if (!d.last) return "";
            return "Last: " + d.last.height.toFixed(2) + " mm at LightBurn (" + d.last.lb[0] + ", " + d.last.lb[1] +
                "), good to about " + (d.last.accuracy || 0.3).toFixed(1) + " mm" +
                (d.last.mapped ? "." : " (outside the probed bed map).");
        });
        self.dotCentre = function () {
            var b = self.closeupBox();
            return {x: (b.x0 + b.x1) / 2, y: (b.y0 + b.y1) / 2};
        };
        self.dotMeasure = function () {
            var c = self.dotCentre();
            self.dotBusy(true);
            self.dotMessage("Measuring with the red dot (about a minute)...");
            command("dot_measure", c).done(function (r) {
                // one point only: the Height field means the tallest thing under the dashed area
                self.closeupHeight(Math.max(0, Math.ceil(r.height * 10) / 10).toFixed(1));
                self.dotMessage("Red dot: " + r.height.toFixed(2) + " mm at the box centre, put in Height. " +
                    "It is one point: if anything under the dashed area is taller, use that instead.");
            }).fail(fail(self.dotMessage)).always(function () { self.dotBusy(false); });
        };
        self.dotMapStep = ko.observable("40");
        self.dotFocus = function () {
            var c = self.dotCentre();
            self.dotBusy(true);
            self.laserMessage("");
            self.focusMessage("Focusing from the red dot (about a minute)...");
            command("dot_focus", c).done(function (r) {
                self.focusMessage("Flat mode, focus Z" + r.focus_z.toFixed(2) + ": the work is " + r.height.toFixed(2) +
                    " mm above the bed at the box centre. Arm the laser to burn.");
            }).fail(fail(self.focusMessage)).always(function () { self.dotBusy(false); });
        };
        self.dotMap = function () {
            var b = self.closeupBox();
            self.dotBusy(true);
            self.mapMessage("Mapping with the red dot (about 12 s a point)...");
            command("dot_map", {x0: b.x0, y0: b.y0, x1: b.x1, y1: b.y1, step: parseFloat(self.dotMapStep())}).done(function (r) {
                var c = r.compare || [];
                self.mapMessage("Red-dot map: " + r.points + " points" + (r.failed.length ? " (" + r.failed.length + " failed)" : "") +
                    (c.length ? ", against the old map " + Math.min.apply(null, c).toFixed(2) + " to +" + Math.max.apply(null, c).toFixed(2) + " mm" : "") +
                    " (loaded in the printer if a map was loaded; otherwise press Load into the printer).");
            }).fail(fail(self.mapMessage)).always(function () { self.dotBusy(false); });
        };
        // Surface mode: the bridge writes the head's Z from this map on every move (#87)
        self.surfaceLift = ko.observable("20");          // a dry run's first passes trace the job this far above
        self.surfaceFollow = function (dry) {
            self.mapMessage("");
            command("bridge_mode", {mode: "surface", dry_run: !!dry, lift: dry ? (number(self.surfaceLift()) || 0) : 0}).done(function (out) {
                self.mapMessage(out.describe || "Surface mode is set.");
                self.refresh();
            }).fail(fail(self.mapMessage));
        };
        self.mapBed = function () {
            command("map_bed").done(function (r) {
                self.heightMap(r.height_map || null);
                self.mapMessage("Back to the bed map.");
            }).fail(fail(self.mapMessage));
        };
        self.dotCalibrate = function () {
            var c = self.dotCentre();
            self.dotBusy(true);
            self.closeupCalibMessage("Calibrating the red dot (about 3 minutes)...");
            command("dot_calibrate", {x: c.x, y: c.y, clear: true}).done(function (r) {
                self.closeupCalibMessage("Red dot calibrated: fit within " + r.model.residual_px.toFixed(2) + " px, " +
                    r.mm_per_px_z100.toFixed(3) + " mm per px at Z100.");
                self.refresh();
            }).fail(fail(self.closeupCalibMessage)).always(function () { self.dotBusy(false); });
        };
        self.obstacleMark = function () {
            var b = self.closeupBox();
            command("obstacle_add", {box: [b.x0, b.y0, b.x1, b.y1], height: parseFloat(self.closeupHeight())})
                .done(function (r) { self.obstacleMessage(""); self.obstacles(r.obstacles || []); })
                .fail(fail(self.obstacleMessage));
        };
        self.obstacleClear = function () {
            command("obstacle_clear").done(function (r) { self.obstacleMessage(""); self.obstacles(r.obstacles || []); })
                .fail(fail(self.obstacleMessage));
        };
        self.readyToPrint = function () {
            command("ready_to_print").done(function (r) {
                self.headSwapMessage((r.done.length ? r.done.join("; ") : "Nothing to change") + "." +
                    (r.restart ? " Restart OctoPrint to apply." : ""));
            }).fail(fail(self.headSwapMessage));
        };
        self.readyForLaser = function () {
            command("ready_for_laser").done(function (r) {
                self.headSwapMessage((r.done.length ? r.done.join("; ") : "Nothing to change") + "." +
                    (r.restart ? " Restart OctoPrint to apply." : ""));
            }).fail(fail(self.headSwapMessage));
        };
        self.purifierStop = function () {
            command("purifier_stop").done(function () { self.purifierMessage(""); })
                .fail(fail(self.purifierMessage));
        };
        self.purifierTest = function () {
            self.purifierMessage("Testing for 5 s...");
            command("purifier_test", {seconds: 5}).done(function (r) {
                self.purifierMessage((r.report || []).join(" | ") || "No report from the purifier.");
            }).fail(fail(self.purifierMessage));
        };

        // -- recent burns (Burn pane) ---------------------------------------------------
        self.burnHistory = ko.observable({});
        self.burnMessage = ko.observable("");
        function burnDuration(s) {
            s = Math.round(s || 0);
            if (s < 60) return s + " s";
            var m = Math.floor(s / 60);
            return m < 60 ? m + " min " + (s % 60) + " s" : Math.floor(m / 60) + " h " + (m % 60) + " min";
        }
        function burnEnergy(j) {
            return j >= 1000 ? (j / 1000).toFixed(1) + " kJ" : Math.round(j) + " J";
        }
        function burnWhen(t) {
            if (!t) return "";
            var d = new Date(t * 1000), now = new Date();
            var time = d.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
            return d.toDateString() === now.toDateString() ? time
                : d.toLocaleDateString([], {day: "numeric", month: "short"}) + " " + time;
        }
        self.burnRows = ko.pureComputed(function () {
            return ((self.burnHistory() || {}).entries || []).map(function (e) {
                var c = e.closeup || {}, b = e.bounds;
                var parts = [burnDuration(e.duration_s)];
                if (e.energy_j !== null && e.energy_j !== undefined) parts.push(burnEnergy(e.energy_j));
                if (e.max_power_pct) parts.push("up to " + Math.round(e.max_power_pct) + " % power");
                if (e.mode === "rotary") parts.push("rotary");
                return {
                    id: e.id,
                    rotary: e.mode === "rotary",
                    src: e.image_url || "",
                    when: burnWhen(e.time) || e.id,
                    detail: parts.join(", "),
                    status: c.message || c.status || "",
                    failed: c.status === "refused" || c.status === "failed",
                    title: b ? "LightBurn X" + b[0].toFixed(1) + " to " + b[2].toFixed(1) + ", Y" + b[1].toFixed(1) +
                        " to " + b[3].toFixed(1) + (e.focus_z !== null && e.focus_z !== undefined
                        ? ", focus Z" + Number(e.focus_z).toFixed(2) : "") : ""
                };
            });
        });
        self.burnClear = function () {
            if (!window.confirm("Clear the list of recent burns and their close-up photos?")) return;
            command("burns_clear").done(function () { self.burnMessage(""); self.refresh(); })
                .fail(fail(self.burnMessage));
        };

        // -- printed markers on a sheet (markers_find) ------------------------------
        self.markersInfo = ko.pureComputed(function () {
            return (self.closeupInfo() || {}).markers || null;
        });
        // The last search in plain words (the server's: markers_job.quality), and when it was.
        self.markersText = ko.pureComputed(function () {
            var m = self.markersInfo();
            if (!m) return "No search yet.";
            return (m.time ? new Date(m.time * 1000).toLocaleString() + ". " : "") + ((m.quality || {}).text || m.message || "");
        });
        self.markersBad = ko.pureComputed(function () {
            var m = self.markersInfo();
            return !!m && !m.ok;
        });
        self.markersHasFit = ko.pureComputed(function () {
            var m = self.markersInfo();
            return !!m && m.rms !== null && m.rms !== undefined;
        });
        self.markersRows = ko.pureComputed(function () {
            var m = self.markersInfo();
            return ((m && m.rows) || []).map(function (r) {
                return {id: r.id, x: r.x.toFixed(2), y: r.y.toFixed(2), value: r.side.toFixed(2),
                        detail: r.miss === null || r.miss === undefined ? "" : r.miss.toFixed(2)};
            });
        });
        self.markersSeenUrl = ko.pureComputed(function () {
            var m = self.markersInfo();
            return m && m.seen && m.session ? "plugin/laserheightprobe/markers/" + encodeURIComponent(m.session) + "/seen.json" : "";
        });
        self.markersSeenName = ko.pureComputed(function () {
            var m = self.markersInfo();
            return "marker-positions-" + ((m && m.session) || "") + ".json";
        });
        self.markersFind = function () {
            self.markersMessage("");
            // an empty field is left out: the server then uses 16 mm markers, 0.1 mm paper, Z150
            var ask = {}, typed = {size: self.markersSize(), paper_h: self.markersPaper(), z: self.markersZ()};
            $.each(typed, function (name, value) { if (number(value) !== null) ask[name] = number(value); });
            command("markers_find", $.extend({dry: true}, ask)).done(function (plan) {
                if (!window.confirm("Find the sheet's markers? The head takes a photo from Z" + plan.overview[2].toFixed(0) +
                                    ", then crosses the bed at Z" + plan.z.toFixed(0) + " for a photo over each marker (laser off). " +
                                    "It takes about a minute and a half for four markers and longer for more. " +
                                    "Is the bed clear, with nothing on it more than " + plan.clear_height + " mm high?")) return;
                command("markers_find", $.extend({clear: true}, ask)).done(function () {
                    self.markersMessage("Started; the head comes back up at the end.");
                }).fail(fail(self.markersMessage));
            }).fail(fail(self.markersMessage));
        };

        self.closeupCalibInfo = ko.pureComputed(function () {
            return (self.closeupInfo() || {}).calib || {};
        });
        self.closeupCalibReady = ko.pureComputed(function () {
            var c = self.closeupCalibInfo().candidate;
            return !!(c && c.board && c.cross);
        });
        // What the card says first: which calibration is IN USE, and whether a new one is waiting
        // (solved but not in use until its last button). The words and verdicts about the new one
        // come from the server (calib_solve.summary); closeupCalibText's numbers sit under Details.
        function calibHeights(z) {
            return z && z.length === 2 ? "head heights Z" + z[0].toFixed(0) + " to Z" + z[1].toFixed(0) : "";
        }
        function calibDay(seconds) {
            return seconds ? new Date(seconds * 1000).toLocaleDateString() : "an unknown date";
        }
        self.closeupCalibSummary = ko.pureComputed(function () {
            var c = self.closeupCalibInfo().candidate;
            return (c && c.summary) || null;
        });
        self.closeupCalibState = ko.pureComputed(function () {
            var m = (self.closeupInfo() || {}).model, covers = m ? calibHeights(m.z_range) : "";
            var text = m ? "In use since " + calibDay(m.since || m.created) + (covers ? " (" + covers + ")" : "") : "Not calibrated yet";
            return text + (self.closeupCalibInfo().candidate ? " · a new calibration is waiting, not in use yet" : "");
        });
        self.closeupCalibInUse = ko.pureComputed(function () {
            var m = (self.closeupInfo() || {}).model;
            if (!m) return "In use: no calibration yet. Close-ups, the red dot and sheet markers need one.";
            var covers = calibHeights(m.z_range);
            return "In use: the calibration made on " + calibDay(m.created) + ", in use since " + calibDay(m.since || m.created) +
                (covers ? ". It covers " + covers : "") + "; it puts the camera " +
                m.t.map(function (v) { return v.toFixed(2); }).join(", ") + " mm (X, Y) from the laser beam.";
        });
        self.closeupCalibText = ko.pureComputed(function () {
            var c = self.closeupCalibInfo().candidate;
            if (!c) return "";
            var t = "";
            if (c.board) t += "Lens: fits the board photos within " + c.board.fit_rms_px.toFixed(2) + " px; held-back photos within " +
                (c.board.holdout_rms_mm === null ? "?" : c.board.holdout_rms_mm.toFixed(2)) + " mm. ";
            if (c.board && c.board.mode === "ruler") {
                if (c.board.sheets) {
                    t += c.board.sheets.map(function (s) {
                        return "Sheet " + s.name + " as printed: " + s.size_x_mm.toFixed(2) + " x " + s.size_y_mm.toFixed(2) + " mm" +
                            (s.offset_mm ? " (found " + s.offset_mm[0].toFixed(1) + " mm along and " + s.offset_mm[1].toFixed(1) +
                                " mm down from sheet A's top-left corner, turned " + s.turn_deg.toFixed(2) + " deg, " +
                                s.step_mm.toFixed(2) + " mm above its bed)" : "");
                    }).join("; ");
                } else
                t += "Board as printed: " + c.board.size_x_mm.toFixed(2) + " x " + c.board.size_y_mm.toFixed(2) + " mm";
                if (c.board.tilt_x_per_100 !== null && c.board.tilt_x_per_100 !== undefined)
                    t += "; bed slope " + c.board.tilt_x_per_100.toFixed(2) + " / " + c.board.tilt_y_per_100.toFixed(2) + " mm per 100 mm (X / Y)";
                t += ". ";
            }
            if (c.board && c.board.flatness)
                t += "Board off flat: " + c.board.flatness.rms_mm.toFixed(2) + " mm rms, " + c.board.flatness.peak_to_peak_mm.toFixed(1) + " mm lowest to highest. ";
            if (c.board && c.board.warning) t += "Note: " + c.board.warning + ". ";
            if (c.cross) t += "Beam: " + (c.cross.targets === "markers" ? "marker corners" : "crosses") + " within " +
                c.cross.rms_mm.toFixed(2) + " mm (each left out in turn: " +
                (c.cross.loo_max_mm === null ? "?" : c.cross.loo_max_mm.toFixed(2)) + " mm at worst). ";
            if (c.cross && c.cross.markers && c.cross.markers.length)
                t += "Markers as burned / as the camera reads them: " + c.cross.markers.map(function (m) {
                    return m.id + ": " + m.side_burned.toFixed(2) + " / " + m.side_seen.toFixed(2) + " mm";
                }).join("; ") + ". ";
            if (c.cross && c.cross.lifts && c.cross.lifts.length)
                t += "Height above the bed: " + c.cross.lifts.map(function (r) {
                    return "X" + r.lb[0] + " Y" + r.lb[1] + ": " + (r.lift_from === "fitted" ?
                        r.lift_mm.toFixed(1) + " mm (give or take " + (r.lift_sd_mm || 0).toFixed(1) + ")" :
                        r.lift_from === "centred" ? "taken as on the bed, centred photos only" : "taken as on the bed");
                }).join("; ") + ". ";
            if (c.cross && c.cross.direction && c.cross.direction.fitted) {
                var aim = c.cross.direction, sign = function (v, n) { return (v < 0 ? "" : "+") + v.toFixed(n); };
                t += "Camera's direction: " + sign(aim.lean_mrad[0], 2) + " / " + sign(aim.lean_mrad[1], 2) + " mrad along X / Y (give or take " +
                    Math.max(aim.lean_sd_mrad[0], aim.lean_sd_mrad[1]).toFixed(2) + "). Straight under the camera, before and now: " +
                    aim.by_height.map(function (r) {
                        return "Z" + r.z.toFixed(0) + ": " + sign(r.before[0], 2) + ", " + sign(r.before[1], 2) + " and " +
                            sign(r.after[0], 2) + ", " + sign(r.after[1], 2) + " mm";
                    }).join("; ") + ". ";
            } else if (c.cross && c.cross.direction)
                t += "Camera's direction: kept as it was (" + c.cross.direction.why + "). ";
            if (c.cross && c.cross.tied_to === "in_use")
                t += "This is the calibration in use with the camera's place fitted again" + (c.cross.moved ?
                    " (" + c.cross.moved.map(function (v) { return (v < 0 ? "" : "+") + v.toFixed(2); }).join(", ") +
                    " mm in X, Y)" : "") + "; its lens is unchanged. ";
            if (c.board && c.cross) t += "Good if both are under about 0.3 mm.";
            return t;
        });
        // Which calibration "Line the camera up with the laser" would fit: the new attempt's lens, else the one in use.
        self.closeupCalibTieWhat = ko.pureComputed(function () {
            var c = self.closeupCalibInfo().candidate, m = (self.closeupInfo() || {}).model;
            if (c && !(c.cross && c.cross.tied_to === "in_use"))
                return "Line the camera up with the laser fits the new calibration's lens (step 2) to these photos.";
            if (m) return "No new lens is solved, so Line the camera up with the laser fits the calibration in use to these " +
                "photos: the board need not be photographed again. The result is a new calibration to look at; nothing " +
                "changes until you press Use this calibration.";
            return "Solve the lens first (step 2): there is no calibration to line up yet.";
        });
        // The form shows the newest board photos' own board and thickness, and how they are solved:
        // filled in when the page loads and again when new photos arrive, never over what the user
        // has typed since. (A reloaded page used to show A4, 0.1 mm and an empty box, and Solve the
        // lens sent those instead of what the photos were taken with.)
        var calibSeeded = null;
        var calibOptions = {refine: self.closeupCalibRefine, heights: self.closeupCalibHeights, ruler: self.closeupCalibRuler};
        function calibSeed(calib) {
            var p = calib && calib.photos;
            if (!p || p.session === calibSeeded) return;
            calibSeeded = p.session;
            var solved = calib.candidate && calib.candidate.board, same = solved && solved.session === p.session;
            var options = $.extend({}, p.defaults, same ? solved.options : {});
            self.closeupCalibBoard(p.board);
            self.closeupCalibPaper(same && solved.paper_h !== undefined ? solved.paper_h : p.paper_h);
            $.each(calibOptions, function (name, box) { box(!!options[name]); });
        }
        var CALIB_BOARDS = {a4: "the A4 board", large: "the large board", split: "the two Letter sheets"};
        self.closeupCalibPhotosText = ko.pureComputed(function () {
            var p = self.closeupCalibInfo().photos;
            if (!p) return "No board photos yet.";
            return "Photos to solve: " + (CALIB_BOARDS[p.board] || p.board) + ", given as " + p.paper_h + " mm thick, " +
                p.photos + " photos" + (p.time ? " taken " + new Date(p.time * 1000).toLocaleString() : "") + ".";
        });
        self.closeupCalibCapture = function (stage) {
            self.closeupCalibMessage("");
            var ask = {stage: stage, clear: true};
            if (stage === "board") {
                ask.board = self.closeupCalibBoard();
                ask.paper_h = number(self.closeupCalibPaper());
            }
            command("closeup_calib_capture", ask).done(function (out) {
                self.closeupCalibClear(false);
                self.closeupCalibMessage(out.photos + " photos started; the head comes back up at the end." + (out.note ? " " + out.note : ""));
            }).fail(fail(self.closeupCalibMessage));
        };
        // The markers (or crosses) may be burned anywhere on the sheet: the plugin finds them in the last burn
        // LightBurn sent (closeupCalibInfo().burn, from the server: its text says which were found, or why the burn
        // cannot be used). Before burning, the paper check says where the sheet is.
        self.closeupCalibBurnText = ko.pureComputed(function () {
            var b = self.closeupCalibInfo().burn;
            if (!b) return "No burn from LightBurn has been recorded yet: until one is, the photos are taken at the crosses file's fixed places.";
            return "Last burn" + (b.time ? " (" + new Date(b.time * 1000).toLocaleString() + ")" : "") + ": " + b.text +
                (b.notes && b.notes.length ? " " + b.notes.join(" ") : "");
        });
        self.closeupCalibPaperText = ko.observable("");
        self.closeupCalibFindPaper = function () {
            self.closeupCalibPaperText("Looking for the paper (an overview photo is taken first if the last one is older than 15 minutes)...");
            command("closeup_calib_paper", {photo: true}).done(function (out) {
                self.closeupCalibPaperText(out.text);
                self.refreshStatus();
            }).fail(fail(self.closeupCalibPaperText));
        };
        self.closeupCalibSolve = function () {
            self.closeupCalibMessage("Solving...");
            // only what the user changed is sent: the server solves the photos with the thickness
            // they were taken with and that board's own way unless told otherwise
            var p = self.closeupCalibInfo().photos || {}, defaults = p.defaults || {}, ask = {};
            var paper = number(self.closeupCalibPaper());
            if (paper !== null && paper !== p.paper_h) ask.paper_h = paper;
            $.each(calibOptions, function (name, box) {
                if (!!box() !== !!defaults[name]) ask[name] = !!box();
            });
            command("closeup_calib_solve", ask).done(function (out) {
                self.closeupCalibMessage("Lens solved. " + ((out.summary || {}).verdict || ""));
                self.refresh();
            }).fail(fail(self.closeupCalibMessage));
        };
        self.closeupCalibTie = function () {
            self.closeupCalibMessage("Lining the camera up with the laser...");
            command("closeup_calib_tie", {}).done(function (out) {
                var sized = out.report.markers || [];
                self.closeupCalibMessage((out.report.tied_to === "in_use" ? "The calibration in use was lined up" : "Camera lined up") +
                                         " with the laser to within " + out.report.rms_mm.toFixed(2) + " mm" +
                                         (sized.length ? " on the corners of " + sized.length + " burned markers" : "") + ". " +
                                         ((out.summary || {}).verdict || ""));
                self.refresh();
            }).fail(fail(self.closeupCalibMessage));
        };
        self.closeupCalibDiscard = function () {
            if (!window.confirm("Discard the new calibration? The calibration in use and the photos stay as they are; " +
                                "Solve the lens makes a new one from the photos.")) return;
            command("closeup_calib_discard", {}).done(function () {
                self.closeupCalibMessage("The new calibration was discarded. Nothing in use has changed.");
                self.refresh();
            }).fail(fail(self.closeupCalibMessage));
        };
        // One calibration in plain words, for the questions below: what it covers and where it puts the camera.
        function calibWhat(z_range, t) {
            var covers = calibHeights(z_range);
            return (covers ? covers + ", " : "") + "camera " +
                (t || []).map(function (v) { return v.toFixed(2); }).join(", ") + " mm (X, Y) from the laser beam";
        }
        self.closeupCalibPreviousText = ko.pureComputed(function () {
            var p = self.closeupCalibInfo().previous;
            if (!p) return "No earlier calibration is kept.";
            return "Kept: the calibration made on " + calibDay(p.created) + ", replaced " +
                new Date(p.replaced * 1000).toLocaleString() + " (" + calibWhat(p.z_range, p.t) + ").";
        });
        self.closeupCalibAccept = function () {
            var c = self.closeupCalibInfo().candidate || {}, board = c.board || {}, ask = {};
            var m = (self.closeupInfo() || {}).model;
            // says what is replaced, and that it can be brought back: this changes where every
            // close-up, red-dot reading and sheet marker is placed
            var text = "Use the new calibration?\n\nNew: " + calibWhat(c.z_range, c.t) + ".\n" +
                (m ? "It replaces the one in use since " + calibDay(m.since || m.created) + ": " + calibWhat(m.z_range, m.t) +
                     ".\nThe one in use now is kept: \"Go back to the previous calibration\" brings it back."
                   : "There is no calibration in use yet.");
            if (c.summary && c.summary.tone !== "good") text += "\n\nNote: " + c.summary.verdict;
            if (c.crosses_older) text += "\n\nNote: the crosses were photographed before the board. If the camera or the " +
                "laser module was moved in between, the camera is lined up with the laser as it was then, and burns " +
                "would land with the old offset: cancel and photograph fresh crosses.";
            if (!window.confirm(text)) return;
            if (board.thickness_refused) {
                // far from the stated thickness: only a camera moved on the head explains it
                if (!window.confirm("The board looks about " + board.apparent_thickness.toFixed(1) + " mm thick against the " +
                                    "calibration in use; you said " + board.thickness_stated + ". If the thickness is wrong, " +
                                    "cancel, correct it and solve again. Use this calibration anyway (the camera was moved on the head)?")) return;
                ask.thickness_ok = true;
            }
            command("closeup_calib_accept", ask).done(function (out) {
                self.closeupCalibMessage("The new calibration is in use." + (out.kept ? " The one before is kept: " +
                    "\"Go back to the previous calibration\" brings it back." : "") +
                    (out.standoff && !out.standoff.ok ? " The Stand-off setting (" + out.standoff.value + " mm) is outside " +
                        "what it covers: see the note at the top of this card." : ""));
                self.refresh();
            }).fail(fail(self.closeupCalibMessage));
        };
        self.closeupCalibRestore = function () {
            var p = self.closeupCalibInfo().previous, m = (self.closeupInfo() || {}).model;
            if (!p) return;
            if (!window.confirm("Go back to the previous calibration?\n\nIt was made on " + calibDay(p.created) + ": " +
                                calibWhat(p.z_range, p.t) + ".\n" +
                                (m ? "It replaces the one in use now (" + calibWhat(m.z_range, m.t) + "), which is kept: " +
                                     "pressing this button again brings that one back." : ""))) return;
            command("closeup_calib_restore", {}).done(function () {
                self.closeupCalibMessage("The previous calibration is in use again.");
                self.refresh();
            }).fail(fail(self.closeupCalibMessage));
        };

        self.bridgeMode = function (mode, extra) {
            self.laserMessage("");
            command("bridge_mode", $.extend({mode: mode}, extra || {})).done(function (out) {
                self.laserMessage(out.describe || (mode === "off" ? "Bridge off." : ""));
                self.refresh();
            }).fail(fail(self.laserMessage));
        };
        self.bridgeLaser = function (on, confirmed) {
            if (on && !confirmed && !window.confirm("ARM THE LASER for LightBurn? Burns from LightBurn will fire until it " +
                                                    "expires or you disarm it.")) return;
            command("bridge_laser", {laser: on}).done(self.refresh).fail(fail(self.laserMessage));
        };
        self.bridgePointer = function (on) {
            command("bridge_pointer", {on: on}).done(self.refresh).fail(fail(self.laserMessage));
        };
        var BRIDGE_MODES = {flat: "Flat mode", rotary: "Rotary mode", surface: "Surface mode"};
        // The mode in words. The server's line is a terse one ("flat: focus Z37.700 (bed Z31.95 + 10W
        // offset 5.75), beam offset X+5.6 Y+5.7, LightBurn X-24.6..320.4 Y-15.7..341.3"): the flat
        // one is taken apart and said in sentences, anything else is shown as it came.
        var FLAT_LINE = /^flat: focus Z(-?[\d.]+) \((.*?)\), beam offset X([+-]?[\d.]+) Y([+-]?[\d.]+), LightBurn X(-?[\d.]+)\.\.(-?[\d.]+) Y(-?[\d.]+)\.\.(-?[\d.]+)(.*)$/;
        function sentence(text) {
            text = String(text || "").replace(/^[,\s]+/, "");
            return text ? text.charAt(0).toUpperCase() + text.slice(1) + (/[.)?!]$/.test(text) ? "" : ".") : "";
        }
        self.bridgeDescribeText = ko.pureComputed(function () {
            var line = (self.bridge() || {}).describe || "", m = FLAT_LINE.exec(line);
            if (!m) return sentence(line);
            return "Flat mode: the laser is in focus with the head at Z" + parseFloat(m[1]).toFixed(2) + " (" + m[2] + "). " +
                "LightBurn's X 0, Y 0 is the machine's X " + parseFloat(m[3]) + ", Y " + parseFloat(m[4]) +
                ", and LightBurn can reach X " + m[5] + " to " + m[6] + " and Y " + m[7] + " to " + m[8] + " mm." + (sentence(m[9]) ? " " + sentence(m[9]) : "");
        });
        // Sentences that quote a setting take it from the status, never from a number written here:
        // the port, how long an arm lasts, where the overview is taken, the rotary body's limit.
        self.quoted = ko.observable({});
        function quote(value, otherwise) { return value === undefined || value === null ? otherwise : value; }
        self.bridgeHowText = ko.pureComputed(function () {
            return "LightBurn connects as a GRBL laser over TCP (port " + quote((self.bridge() || {}).port, "set in the settings") +
                "). Pick a mode here, then frame and start from LightBurn.";
        });
        self.uiArmNote = ko.pureComputed(function () {
            var minutes = (self.bridge() || {}).arm_minutes;
            return "Armed for " + (minutes ? minutes + (minutes === 1 ? " minute" : " minutes") : "the Arm time in the settings") +
                " at most. Opening the door disarms it.";
        });
        self.overviewTitle = ko.pureComputed(function () {
            var at = (self.quoted() || {}).overview;
            return "The 10W's whole-bed photo" + (at ? " from X" + at[0] + " Y" + at[1] + " Z" + at[2] : "") +
                ": the image the box is drawn on";
        });
        self.rotaryLimitTitle = ko.pureComputed(function () {
            var y = (self.quoted() || {}).rotary_head_y_limit;
            return "Blank: the rotary body" + (y ? " (the head never passes Y" + y + ")" : "") + ". Objects can sit over the chuck.";
        });
        self.obstacleRuleText = ko.pureComputed(function () {
            var r = (self.quoted() || {}).module_reach;
            if (!r) return "Flat burns stop before the laser module would come down over one.";
            return "Flat burns stop before the laser module would come down over one. The module is taken to reach " + r.left +
                " mm left, " + r.right + " mm right, " + r.front + " mm in front and " + r.back + " mm behind the beam (the bare 10W), plus " +
                r.margin + " mm. A nozzle or hose that sticks out further is not counted: mark a bigger box round the object.";
        });
        // the lowest the head goes for the calibration photos: the board's own lowest height, on top of what is on the bed
        self.closeupCalibLowestText = ko.pureComputed(function () {
            var p = self.uiPlatform();
            return "Z" + ((self.closeupCalibLarge() ? 80 : 40) + p) + (self.closeupCalibLarge() ? " for the large board or the two sheets" : "") +
                (p ? " (with the " + p + " mm that is on the bed)" : "");
        });
        self.bridgeText = ko.pureComputed(function () {
            var b = self.bridge() || {};
            if (!b.enabled) return "The LightBurn bridge is off in the settings.";
            if (!b.mode) return "No mode: LightBurn can connect, but nothing moves.";
            var t = (BRIDGE_MODES[b.mode] || b.mode) + " · " + (b.client ? "LightBurn connected" : "LightBurn not connected");
            if (b.laser_seconds_left) t += " · LASER ARMED " + Math.ceil(b.laser_seconds_left / 60) + " min";
            if (b.pointer) t += " · pointer " + (b.pointer.kind === "cross" ? "crosshair" : "beam S" + b.pointer.s_max);
            return t;
        });

        // -- the tab's layout: panes, the status strip, the safety bar ---------------------

        var UI_TAB_KEY = "laserheightprobe.tab";
        function uiStored() {
            try { return window.localStorage.getItem(UI_TAB_KEY) || ""; } catch (e) { return ""; }
        }
        self.uiTab = ko.observable(uiStored());
        self.uiLogOpen = ko.observable(false);
        self.uiMoreOpen = ko.observable(false);
        self.flatFocus = ko.observable({});
        var autoHeightLoaded = false;                   // the material thickness the automatic mode uses, once
        self.uiFocusMode = ko.observable("bed");        // bed (+ height), here, dot
        self.uiFocusHeight = ko.observable("0");
        // What is on the bed (the platform_height setting): the bare laser platform, or something
        // fitted on it whose top is the working surface. The server adds its height to the focus and
        // to every clearance. Saved with its own button, never while typing; the fields follow the
        // saved value only when that changes, so a poll never overwrites what is being typed.
        self.uiPlatform = ko.observable(0);             // as saved, mm
        self.uiPlatformMode = ko.observable("bare");    // bare, fitted
        self.uiPlatformHeight = ko.observable("");
        self.uiPlatformMessage = ko.observable("");
        var platformShown = null;
        var PLATFORM_MAX = 150;                         // the server's limit (settings.RANGES.platform_height)
        function platformSeen(value) {
            var saved = number(value) || 0;
            if (saved === platformShown) return;
            platformShown = saved;
            self.uiPlatform(saved);
            self.uiPlatformMode(saved ? "fitted" : "bare");
            if (saved) self.uiPlatformHeight(String(saved));
        }
        self.uiPlatformWanted = ko.pureComputed(function () {
            return self.uiPlatformMode() === "bare" ? 0 : number(self.uiPlatformHeight());
        });
        self.uiPlatformChanged = ko.pureComputed(function () {
            var want = self.uiPlatformWanted();
            return want === null || Math.abs(want - self.uiPlatform()) > 1e-9;
        });
        self.uiPlatformText = ko.pureComputed(function () {
            var p = self.uiPlatform();
            return p ? "Saved: something " + p + " mm tall is fitted. The focus and every clearance are measured from its top."
                     : "Saved: the bare laser platform.";
        });
        self.uiPlatformSave = function () {
            var want = self.uiPlatformWanted(), had = self.uiPlatform();
            if (want === null || want < 0 || want > PLATFORM_MAX) {
                self.uiPlatformMessage("Type how tall it is: 0 to " + PLATFORM_MAX + " mm.");
                return;
            }
            // lower is the dangerous way: the head will work that much nearer the bed
            if (want < had && !window.confirm("The focus and every clearance will be worked out " + (had - want).toFixed(1) +
                    " mm lower than now. Has what was on the bed really been taken off or made lower?")) return;
            self.uiPlatformMessage("");
            command("set_platform", {height: want}).done(function (out) {
                platformSeen(out.platform_height);
                self.uiPlatformMessage("Saved. The mode was withdrawn, so that the focus is worked out again: press Flat mode " +
                    "(the automatic mode does it by itself).");
                self.refresh();
            }).fail(fail(self.uiPlatformMessage));
        };
        // -- the machine's travel (frame.py on the server) and the quick-swap kit ----------------
        // The line on the tab and the settings page's read-only line and button. The texts come
        // from the server and are shown with text bindings: nothing in them is ever markup.
        function travelText(pair) {
            return pair ? "Y" + pair[0] + " Z" + pair[1] : "";
        }
        self.frameText = ko.pureComputed(function () {
            var f = self.frameInfo();
            return f.changed ? (f.message || "The machine's travel is not the recorded one.") : "";
        });
        self.kitText = ko.pureComputed(function () {
            var k = self.kitInfo();
            return k.mismatch ? (k.why || "The touchscreen's Quick Swap Kit setting and your answer disagree.") : "";
        });
        self.frameRecordedText = ko.pureComputed(function () {
            var f = self.frameInfo();
            return f.recorded ? travelText(f.recorded) + "." : "not read yet (it is recorded the first time the printer is asked).";
        });
        self.frameMachineText = ko.pureComputed(function () {
            var f = self.frameInfo();
            return f.machine ? "The machine reports " + travelText(f.machine) + " now." :
                "The machine's travel has not been read since the printer connected (press Detect).";
        });
        self.frameAcceptMessage = ko.observable("");
        self.frameCanAccept = ko.pureComputed(function () {
            return !!self.frameInfo().machine && !self.running();
        });
        self.frameAccept = function () {
            var f = self.frameInfo();
            if (!window.confirm("Confirm that the machine's travel now ends at " + travelText(f.machine) +
                    (f.recorded ? " (the heights were set when it ended at " + travelText(f.recorded) + ")" : "") +
                    "?\n\nOnly answer OK when the bed height, the beam offset's Y and the overview pose have been set " +
                    "again with the machine as it is now. This changes no height: OctoBurn will use those three as they " +
                    "are stored. The camera calibration, the red dot, stored meshes and height maps made with the old " +
                    "travel stay refused until each is made again.")) return;
            self.frameAcceptMessage("");
            command("frame_accept", {confirm: true}).done(function (out) {
                if (out && out.frame) self.frameInfo(out.frame);
                self.frameAcceptMessage("Confirmed: the machine's travel is recorded as " + travelText((out.frame || {}).recorded) + ".");
                self.refresh();
            }).fail(fail(self.frameAcceptMessage));
        };

        function platformNote() {
            var p = self.uiPlatform();
            return p ? " \u00b7 bed +" + p + " mm" : "";
        }
        self.uiArmPending = ko.observable(false);
        self.uiCopied = ko.observable("");
        self.uiRotaryCheck = ko.observable("");       // the Rotary pane's messages, one per card
        self.uiRotaryMeasure = ko.observable("");
        self.uiRotaryDot = ko.observable("");
        self.uiReady = ko.observableArray([]);
        self.uiAutoFrame = ko.observable(false);
        self.uiReadyBad = ko.pureComputed(function () {
            return self.uiReady().filter(function (c) { return c.level === "bad"; }).length;
        });
        self.uiReadySummary = ko.pureComputed(function () {
            var bad = self.uiReadyBad(), warn = self.uiReady().filter(function (c) { return c.level === "warn"; }).length;
            if (!self.uiReady().length) return "";
            return bad ? bad + " to fix" : (warn ? "ready, " + warn + " to check" : "ready");
        });
        self.uiCheckIcon = function (level) {
            return {ok: "fas fa-check-circle text-success", warn: "fas fa-exclamation-circle text-warning",
                    bad: "fas fa-times-circle text-error", info: "fas fa-info-circle text-info"}[level] || "far fa-circle";
        };
        self.uiFixLabel = function (fix) {
            return {detect: "Detect", ready_for_laser: "Set up for the laser", map_bed: "Back to the bed map",
                    "tab:rotary": "Open Rotary", "tab:surface": "Open Surface", "tab:job": "Open Job"}[fix] || "";
        };
        self.uiFix = function (fix) {
            if (fix === "detect") self.detect();
            else if (fix === "ready_for_laser") self.readyForLaser();
            else if (fix === "map_bed") self.mapBed();
            else if (fix && fix.indexOf("tab:") === 0) self.uiSelect(fix.slice(4));
        };
        // X homes ~12 mm differently with the probe on: a measurement holds for the home it was made in
        self.uiHomedHead = ko.observable(null);
        self.uiHomedHeadText = ko.pureComputed(function () {
            var h = self.uiHomedHead();
            if (h === "laser") return "X was homed with the 10W seated: swap to the probe now without homing, measure, then swap back.";
            if (h === "probe") return "X was homed with the probe on: measure, then swap to the laser without homing. Homing X again makes the measurement stale until the housing check clears it.";
            return "Home once, then measure and burn without homing in between (X homes about 12 mm differently with the probe on).";
        });
        self.uiAutoMode = ko.observable({});
        self.uiAutoNote = ko.pureComputed(function () {
            var a = self.uiAutoMode() || {}, b = self.bridge() || {};
            if (!a.enabled) return "";
            if (a.paused) return "(automatic: off until you pick a mode, also after a restart)";
            return self.rotaryOn() ? "(set automatically: the rotary is plugged in)" : "(set automatically: no rotary)";
        });
        self.uiSetAutoFrame = function () {
            var value = !self.uiAutoFrame();
            command("set_option", {key: "focus_after_frame", value: value}).done(function () { self.uiAutoFrame(value); })
                .fail(fail(self.laserMessage));
            return true;
        };
        self.guideInfo = ko.observable(null);       // the full status' "setup"
        self.guideLeft = ko.observable(null);       // the polled status' "setup_left": Minimum steps not done
        var UI_TABS = {
            burn: {label: "Burn", icon: "fas fa-fire"},
            job: {label: "Job", icon: "fas fa-layer-group"},
            camera: {label: "Camera", icon: "fas fa-camera"},
            surface: {label: "Surface", icon: "fas fa-mountain"},
            rotary: {label: "Rotary", icon: "fas fa-sync-alt"},
            probe: {label: "Probe", icon: "fas fa-crosshairs"},
            setup: {label: "Calibrate", icon: "fas fa-sliders-h"},
            printing: {label: "Printing", icon: "fas fa-cube"},
            guide: {label: "Setup", icon: "fas fa-list-ol"}
        };
        self.uiTabs = ko.pureComputed(function () {
            if (!self.isLaser()) return [];
            var ids = self.rotaryOn() ? ["burn", "job", "rotary", "setup", "printing"]
                                      : ["burn", "job", "camera", "surface", "probe", "setup", "printing"];
            if (!(self.bridge() || {}).enabled || !(self.job() || {}).enabled) ids = ids.filter(function (id) { return id !== "job"; });
            if (!self.uiHasCamera()) ids = ids.filter(function (id) { return id !== "camera"; });
            // the guided setup: first while a first burn still needs a step, last after that
            if (self.guideLeft() > 0) ids.unshift("guide"); else ids.push("guide");
            return ids.map(function (id) { return {id: id, label: UI_TABS[id].label, icon: UI_TABS[id].icon}; });
        });
        self.uiActive = ko.pureComputed(function () {
            var ids = self.uiTabs().map(function (t) { return t.id; });
            return ids.indexOf(self.uiTab()) >= 0 ? self.uiTab() : (ids[0] || "");
        });
        self.uiShow = function (id) { return self.uiActive() === id; };
        self.uiSelect = function (id) {
            if (id === "rotary") self.objRefresh();
            self.uiTab(id);
            try { window.localStorage.setItem(UI_TAB_KEY, id); } catch (e) { /* private window */ }
        };

        // -- the Setup page (setup_guide.py on the server) ---------------------------------
        // What OctoBurn knows of the setup, step by step. It only shows where to go: nothing here moves
        // the machine, sets a mode or arms the laser. The ticks are what OctoBurn cannot see for itself.
        self.guideMessage = ko.observable("");
        var GUIDE_STATES = {
            done: {word: "Done", icon: "fas fa-check-circle text-success"},
            todo: {word: "To do", icon: "far fa-circle"},
            attention: {word: "Needs attention", icon: "fas fa-exclamation-triangle text-warning"},
            optional: {word: "Optional", icon: "far fa-dot-circle muted"},
            not_applicable: {word: "Does not apply", icon: "fas fa-minus-circle muted"}
        };
        function guideItem(step, titles) {
            var st = GUIDE_STATES[step.state] || GUIDE_STATES.todo, t = step.tick || null;
            var waiting = (step.needs || []).filter(function (id) { return titles[id] && titles[id].state !== "done"; });
            return {
                id: step.id, state: step.state, title: step.title, why: step.why, detail: step.detail,
                word: st.word, icon: st.icon, go: step.go || null, hasGo: !!step.go,
                where: step.go ? step.go.where : "",
                needsText: (step.state === "done" || step.state === "not_applicable" || !waiting.length) ? "" :
                    "First: " + waiting.map(function (id) { return titles[id].title; }).join("; ") + ".",
                tickId: t ? t.id : "", tickLabel: t ? t.label : "", tickDone: !!(t && t.done),
                tickDate: t && t.done && t.date ? "(ticked " + t.date + ")" : ""
            };
        }
        self.guideLevels = ko.pureComputed(function () {
            var info = self.guideInfo();
            if (!info) return [];
            var titles = {};
            (info.steps || []).forEach(function (s) { titles[s.id] = s; });
            return (info.levels || []).map(function (lv) {
                return {
                    id: lv.id, name: lv.name, what: "For " + lv.what + ".",
                    progress: lv.total ? lv.done + " of " + lv.total + " done" : "nothing to do on this machine",
                    steps: (info.steps || []).filter(function (s) { return s.level === lv.id; })
                        .map(function (s) { return guideItem(s, titles); })
                };
            });
        });
        self.guideSummary = ko.pureComputed(function () {
            var info = self.guideInfo();
            if (!info) return "";
            return (info.levels || []).map(function (lv) { return lv.name + ": " + lv.done + " of " + lv.total; }).join(", ");
        });
        self.guideNextStep = ko.pureComputed(function () {
            var info = self.guideInfo(), next = info && info.next;
            if (!next) return null;
            var found = null;
            self.guideLevels().forEach(function (lv) {
                lv.steps.forEach(function (s) { if (s.id === next.id) found = s; });
            });
            return found;
        });
        self.guideNextText = ko.pureComputed(function () {
            var info = self.guideInfo();
            if (!info) return "";
            var next = self.guideNextStep();
            if (next) return "Next: " + next.title + ".";
            return "Every step that applies to this machine is done.";
        });
        // one line under the status strip while a first burn still needs a step (no pop-up)
        self.guideLineText = ko.pureComputed(function () {
            var n = self.guideLeft();
            if (!self.isLaser() || !n) return "";
            return "Setup: " + n + " step" + (n === 1 ? "" : "s") + " left for a first burn";
        });
        self.guideOpen = function () { self.uiSelect("guide"); };
        // The Ready to burn line whose fix is a setup step not yet done: that step, or null
        self.guideReadyStep = function (key) {
            var info = self.guideInfo();
            if (!info) return null;
            var steps = (info.steps || []).filter(function (s) {
                return (s.ready || []).indexOf(key) >= 0 && (s.state === "todo" || s.state === "attention");
            });
            return steps.length ? steps[0].id : null;
        };
        self.guideOpenStep = function (id) {
            self.uiSelect("guide");
            guideShowCard("lhp-step-" + id);
        };
        function guideShowCard(id) {
            window.setTimeout(function () {
                var el = id ? document.getElementById(id) : null;
                if (!el) return;
                if (el.tagName === "DETAILS") el.open = true;
                el.scrollIntoView({block: "start"});
                if (!el.hasAttribute("tabindex")) el.setAttribute("tabindex", "-1");
                try { el.focus({preventScroll: true}); } catch (e) { el.focus(); }
                $(el).addClass("lhp-go-here");
                window.setTimeout(function () { $(el).removeClass("lhp-go-here"); }, 2500);
            }, 50);
        }
        function guideOpenSettings(field) {
            var settings = self.settingsVM;
            if (settings && typeof settings.show === "function") settings.show("#settings_plugin_laserheightprobe");
            else $("#navbar_show_settings").click();
            var tries = 0, timer = window.setInterval(function () {
                var el = document.getElementById(field);
                if (el) $(el).closest("details").prop("open", true);    // a field under Advanced: open its block
                var shown = !!el && $(el).is(":visible");
                if (shown || ++tries > 50) {
                    window.clearInterval(timer);
                    if (shown) { el.scrollIntoView({block: "center"}); el.focus(); }
                }
            }, 100);
        }
        // "Go there": switch to the page and show the card, or open the settings at the field. Only navigates.
        self.guideGo = function (item) {
            var go = (item && item.go) || {};
            self.guideMessage("");
            if (go.tab) {
                var shown = self.uiTabs().map(function (t) { return t.id; });
                if (shown.indexOf(go.tab) < 0) {
                    self.guideMessage("That page is not shown just now (" + go.where + "): it needs the laser with a camera, " +
                                      "or the rotary unplugged.");
                    return;
                }
                self.uiSelect(go.tab);
                guideShowCard(go.card);
            } else if (go.settings) {
                guideOpenSettings(go.settings);
            } else if (go.octoprint === "control") {
                $("#tabs a[href='#control']").tab("show");
            }
        };
        self.guideGoNext = function () { self.guideGo(self.guideNextStep()); };
        function guideSendTick(id, done) {
            self.guideMessage("");
            command("setup_tick", {id: id, done: done}).done(function (data) {
                if (data && data.setup) self.guideInfo(data.setup);
                self.refreshStatus();
            }).fail(function (response) {
                self.guideMessage("The tick was not saved: " + errorText(response));
                self.refresh();
            });
        }
        // a tick box: the box's new state is what is sent (the click has already changed it)
        self.guideTick = function (item, event) {
            guideSendTick(item.tickId, !!(event && event.target && event.target.checked));
            return true;
        };
        self.guidePrinting = ko.pureComputed(function () {
            var info = self.guideInfo();
            return (info && info.printing) || {label: "", done: false, date: null};
        });
        self.guidePrintingDate = ko.pureComputed(function () {
            var p = self.guidePrinting();
            return p.done && p.date ? "(ticked " + p.date + ")" : "";
        });
        self.guidePrintingTick = function (data, event) {
            guideSendTick("printing", !!(event && event.target && event.target.checked));
            return true;
        };

        function uiClock(seconds) {
            var s = Math.max(0, Math.round(seconds || 0));
            return Math.floor(s / 60) + ":" + (s % 60 < 10 ? "0" : "") + (s % 60);
        }
        self.uiRunTitle = ko.pureComputed(function () {
            var names = {calibrate: "Calibration touch", closeup: "Close-up", rotary: "Measuring the rotary object",
                         probe: "Measuring the points", job: "Measuring the points", here: "Probe here",
                         tap: "Tap test", dot: "Red dot", photo: "Taking a photo", markers: "Finding the markers",
                         closeup_calib: "Taking the calibration photos"};
            return names[self.mode()] || "Working";
        });
        self.uiArmed = ko.pureComputed(function () { return !!(self.bridge() || {}).laser_seconds_left; });
        self.uiArmClock = ko.pureComputed(function () { return uiClock(self.uiArmLeft()); });
        // The bridge's latched alarm: why LightBurn is refused. "" when there is none.
        self.uiAlarm = ko.pureComputed(function () {
            var b = self.bridge() || {};
            if (b.state !== "Alarm") return "";
            var why = String(b.alarm || "no reason was given").replace(/\.\s*$/, "");
            return why.charAt(0).toUpperCase() + why.slice(1) + ".";
        });
        // One line for the sidebar and the Control tab's panel, while the laser is not armed
        self.uiState = ko.pureComputed(function () {
            var b = self.bridge() || {}, d = self.detected();
            if (self.uiStatusUnknown()) {
                return {text: "Laser: status unknown (OctoPrint is not answering)", icon: "fas fa-question-circle", tone: "text-warning"};
            }
            if (!self.uiStatusKnown()) return {text: "Laser: reading the status...", icon: "fas fa-circle-notch fa-spin", tone: "muted"};
            if (d && !d.laser) return {text: "No laser fitted", icon: "fas fa-cube", tone: "muted"};
            if (!b.enabled) return {text: "Laser safe: the LightBurn bridge is off", icon: "fas fa-shield-alt", tone: "muted"};
            return {text: "Laser safe: not armed" + (self.uiModeName() ? " (" + self.uiModeName() + " mode)" : ""),
                    icon: "fas fa-shield-alt", tone: "text-success"};
        });
        self.uiDoorText = ko.pureComputed(function () {
            var door = self.doorInfo();
            return !door ? "not read yet" : (door.state === "open" ? "open" : "shut");
        });
        self.uiDryRun = ko.pureComputed(function () { return /DRY RUN/.test((self.bridge() || {}).describe || ""); });
        self.uiModeName = ko.pureComputed(function () {
            var m = (self.bridge() || {}).mode;
            return m === "flat" ? "Flat" : (m === "rotary" ? "Rotary" : (m === "surface" ? "Surface" : ""));
        });
        self.uiArmedText = ko.pureComputed(function () {
            var b = self.bridge() || {};
            return "Laser armed: " + (self.uiModeName() || "?") + " mode, " + self.uiArmClock() + " left";
        });
        // Flat mode's lift on long moves (the setting flat_hop, in the status as flat_hop): the box
        // beside Arm the laser. While it is off the warning stays up beside the box, in the armed
        // bar, in the sidebar and in the Control tab's panel.
        self.uiFlatHop = ko.observable(true);
        self.uiNoLift = ko.pureComputed(function () { return !self.uiFlatHop() && (self.bridge() || {}).mode === "flat"; });
        self.uiNoLiftText = "No lift on long moves: keep the bed clear of anything taller than the work.";
        // The box shows what the server says, never the click itself: switching the lift off asks
        // first, and the server refuses a change while LightBurn runs a job.
        self.uiSetFlatHop = function () {
            var on = !self.uiFlatHop();
            if (!on && !window.confirm("With this off the head stays at burning height for every move, a few millimetres " +
                    "above the work. Anything on the bed taller than the work (clamps, weights, a tape roll, the edge of " +
                    "a fixture) will be hit. Keep the bed clear.")) return false;
            self.laserMessage("");
            command("flat_hop", {on: on, confirm: !on}).done(function (out) {
                self.uiFlatHop(out.flat_hop !== false);
                self.refresh();
            }).fail(fail(self.laserMessage));
            return false;
        };
        // For a screen reader: the laser's state in one line that changes only when the state does.
        // The chips are worked out again every second while armed (the clock), so they are not a
        // live region; this hidden line beside them is. No time in it, on purpose.
        self.uiSafetySpoken = ko.pureComputed(function () {
            if (self.uiStatusUnknown()) return "Status unknown: OctoPrint is not answering. The laser may be armed.";
            if (!self.uiStatusKnown()) return "";
            if (self.uiAlarm()) return "Alarm: LightBurn's job was stopped. " + self.uiAlarm();
            if (self.uiArmed()) return "The laser is armed: " + (self.uiModeName() || "no") + " mode. LightBurn can fire the laser now.";
            return self.uiState().text + ".";
        });
        self.uiChips = ko.pureComputed(function () {
            var chips = [];
            if (self.uiStatusUnknown()) {
                // not the last answer: it may say "safe" while the laser has been armed since
                return [{label: "Status", icon: "fas fa-question-circle", value: "Unknown: OctoPrint is not answering",
                         level: "warn", title: "No answer for more than 10 seconds. The laser may be armed."}];
            }
            if (self.uiReady().length) {
                // the same words as the Ready to burn card's heading, so the two never disagree
                var toCheck = self.uiReady().filter(function (c) { return c.level === "warn"; }).length;
                chips.push({label: "Ready", icon: "fas fa-clipboard-check",
                            value: self.uiReadyBad() ? self.uiReadyBad() + " to fix" : (toCheck ? "Yes, " + toCheck + " to check" : "Yes"),
                            level: self.uiReadyBad() ? "bad" : (toCheck ? "warn" : "ok"), title: "See Ready to burn on the Burn tab"});
            }
            var d = self.detected();
            var head = !d ? {value: "Reading", level: "off"} :
                (d.laser ? (d.problem || (d.security && d.security.state !== 0) ?
                    {value: (d.module || "Laser") + (d.on_head === false ? ", NOT on the head" :
                                                     d.security && d.security.state === 4 ? ", not clipped on" : ", will not fire"),
                     level: "warn",
                     title: d.problem || ("The laser will not fire: " + securityWords(d.security) +
                                          ". Seat it on the head, then press Detect.")} :
                    {value: d.module || d.toolhead || "Laser", level: "ok",
                     title: "The printer reports " + (d.toolhead || "a laser") + ", clipped onto the head"})
                 : {value: d.toolhead || "3D print head", level: "info"});
            chips.push($.extend({label: "Head", icon: "fas fa-microchip"}, head));
            var b = self.bridge() || {};
            var laser = !b.enabled ? {value: "Bridge off", level: "off", title: "Turn the LightBurn bridge on in the settings"} :
                (b.laser_seconds_left ? {value: self.uiArmedChip, level: "bad"} :      // counts down by itself
                 (self.uiAlarm() ? {value: "Alarm", level: "bad", title: self.uiAlarm() + " Press Stop in LightBurn, " +
                                    "reconnect it, or set the mode again to clear it."} :
                 (b.mode ? {value: self.uiModeName() + " mode, " + (self.uiDryRun() ? "dry run, " : "") + "not armed", level: "info",
                            title: (b.mode === "surface" ? (b.describe || "Surface mode") + ". " : "") +
                                   "LightBurn can move the head. Nothing burns until you arm the laser."} :
                  {value: "No mode, not armed", level: "ok", title: "No mode picked: nothing LightBurn sends moves the head"})));
            if (b.enabled && self.uiPlatform()) {
                // what is fitted on the bed raises the focus: said on the chip that says what can fire
                if (!b.laser_seconds_left) laser.value += platformNote();
                laser.title = (laser.title ? laser.title + " " : "") + "Something " + self.uiPlatform() +
                    " mm tall is set as fitted on the bed (Burn tab, What is on the bed).";
            }
            chips.push($.extend({label: "Laser", icon: "fas fa-bolt"}, laser));
            chips.push({label: "LightBurn", icon: "fas fa-link", value: b.client ? "Connected" : "Not connected",
                        level: b.client ? "ok" : "off", title: b.client ? "LightBurn is connected" : "No LightBurn connection"});
            var jst = self.jobState(), jr = self.jobReport();
            if (jst !== "empty") {
                chips.push({label: "Job", icon: "fas fa-layer-group",
                            value: (jr.done || 0) + "/" + (jr.total || 0) + " " +
                                   ({running: "burning", waiting: "waiting", held: "held", ready: "ready",
                                     needs_you: "needs you", finished: "finished"}[jst] || jst),
                            level: {running: "info", waiting: "info", held: "warn", ready: "off", needs_you: "bad",
                                    finished: "ok"}[jst] || "off",
                            title: (self.job() || {}).reason || "The job queue (Job tab)"});
            }
            var door = self.doorInfo();
            chips.push({label: "Door", icon: "fas fa-door-closed",
                        value: !door ? "Unknown" : (door.state === "open" ? "Open" : "Closed"),
                        level: !door ? "off" : (door.state === "open" ? (b.laser_seconds_left ? "bad" : "warn") : "ok")});
            var m = self.meshState() || {}, hm = self.heightMap() || {};
            // not loaded: no laser height map is in the printer, so the head keeps one focus height over
            // the whole bed (it used to name the printer's own mesh, which is not in use with a laser on)
            var surface = {label: "Surface", icon: "fas fa-mountain",
                        value: m.loaded ? (hm.source === "red dot" ? "Follows the object map" : "Follows the bed map") : "Flat (no height map)",
                        level: m.loaded ? (hm.source === "red dot" ? "info" : "ok") : "off",
                        title: m.loaded ? "A height map is loaded in the printer: every move follows it"
                                        : "No height map is loaded in the printer: the head keeps one focus height over the whole bed"};
            if (!m.loaded && self.uiSlope()) {
                // Flat mode follows the stored bed slope (Calibrate tab, Bed slope): not one height any more
                surface.value = "Follows the bed slope";
                surface.level = "info";
                surface.title = "Flat mode follows the stored bed slope: " + self.uiSlope().text + ". The head's height changes a little during a job";
            }
            chips.push(surface);
            if (self.rotaryOn()) {
                var r = self.rotary();
                chips.push({label: "Rotary", icon: "fas fa-sync-alt",
                            value: r && r.stale ? "Stale" : (r && r.complete ? "\u00d8 " + (r.diameter || 0).toFixed(1) + " mm" : "Not measured"),
                            level: r && r.complete && !r.stale ? "ok" : (r && r.stale ? "bad" : "warn"),
                            title: r && r.stale ? r.stale.reason : ""});
            }
            var p = self.purifierInfo() || {};
            chips.push({label: "Air", icon: "fas fa-wind",
                        value: p.enabled === false ? "Off" : (p.power ? "Gear " + p.gear : "Idle"),
                        level: p.enabled === false ? "off" : (p.power ? "info" : "ok"),
                        // idle: not the reason it last stopped, which may be hours old
                        title: p.enabled !== false && !p.power && p.phase === "idle"
                            ? "The air purifier is idle. It starts by itself during a burn." : self.purifierText()});
            return chips.map(function (c) { return $.extend({title: ""}, c); });
        });
        // The strip is worked out again at every answer: draw it again only when it has changed
        self.uiChips.equalityComparer = function (a, b) { return JSON.stringify(a) === JSON.stringify(b); };
        self.uiArmedChip = ko.pureComputed(function () { return "ARMED " + self.uiArmClock() + platformNote(); });
        // the probe board answers: the probe head is (probably) in the bay
        self.uiProbeOnline = ko.pureComputed(function () {
            var p = self.probeStatus() || {};
            return p.latched !== undefined && p.latched !== null && !p.error;
        });
        self.uiChipCss = function (level) {
            return "lhp-chip lhp-chip-" + level;
        };

        // Arming: what stops it, shown on the button instead of a refusal after the click
        self.uiArmBlock = ko.pureComputed(function () {
            var b = self.bridge() || {}, d = self.detected() || {};
            if (!self.canProbe()) return "You do not have permission to arm the laser.";
            if (!b.enabled) return "The LightBurn bridge is off in the settings.";
            if (!self.printerReady()) return "The printer is not connected, or busy.";
            if (!b.mode) return "Pick a mode first.";
            if (self.doorOpen()) return "The enclosure door is open.";
            if (d.laser === false) return "No laser is fitted.";
            if (d.problem) return d.problem.charAt(0).toUpperCase() + d.problem.slice(1) + ".";
            if (d.security && d.security.state !== 0) return "The laser will not fire: " + securityWords(d.security) + ".";
            if (self.running()) return "A job is running.";
            return "";
        });
        var armTimer = null;
        self.uiArm = function () {
            if (self.uiArmBlock()) return;
            if (!self.uiArmPending()) {
                self.uiArmPending(true);
                window.clearTimeout(armTimer);
                armTimer = window.setTimeout(function () { self.uiArmPending(false); }, 5000);
                return;
            }
            self.uiArmPending(false);
            self.bridgeLaser(true, true);
        };
        // Disarm is never greyed out, and a Disarm that did not get through must not pass unseen
        // (it can be pressed from the sidebar, far from the tab's own message line)
        self.uiDisarm = function () {
            self.uiArmPending(false);
            command("bridge_laser", {laser: false}).done(self.refresh).fail(function (response) {
                var text = "The laser was NOT disarmed: " + errorText(response);
                self.laserMessage(text);
                notify("OctoBurn", text, "error", false);
            });
        };

        // Flat mode: where the focus comes from
        // the red dot and the camera are the 10W's: the 2W IR has neither
        self.uiHasCamera = ko.pureComputed(function () {
            var d = self.detected() || {};
            return !d.module || /10W/i.test(d.module);
        });
        self.uiFocusPreview = ko.pureComputed(function () {
            var mode = self.uiFocusMode();
            if ((mode === "frame" || mode === "dot") && !self.uiHasCamera()) {
                return {text: "The red dot is on the 10W only: with the " + ((self.detected() || {}).module || "this laser") +
                        " pick the bed height or Probe here.", bad: true};
            }
            if (mode === "bed") {
                var f = self.flatFocus() || {};
                if (f.error) return {text: f.error, bad: true};
                if (f.bed_z === undefined || f.bed_z === null) return {text: "Reading the bed's focus...", bad: false};
                var h = number(self.uiFocusHeight()) || 0;
                return {text: "Focus Z " + (f.bed_z + h).toFixed(2) + " = " + f.source + (h ? " + " + h.toFixed(1) + " mm" : ""), bad: false};
            }
            if (mode === "here" && !self.probeConfigured()) {
                return {text: "Probe here needs the probe board, and none is set up: pick another way to focus.", bad: true};
            }
            if (mode === "here") {
                var last = (self.hereRows() || []).slice(-1)[0];
                return last ? {text: "Focus from the last Probe here (it must be under an hour old).", bad: false}
                            : {text: "No Probe here result yet: use the OctoBurn panel in the Control tab.", bad: true};
            }
            if (mode === "frame") {
                var fr = (self.bridge() || {}).frame;
                if (!fr) return {text: "Press Frame in LightBurn: its outline shows up here, then OctoBurn measures its centre.", bad: true};
                if (!(self.dotInfo() || {}).calibrated) return {text: "Calibrate the red dot first (Calibrate tab).", bad: true};
                var fb = fr.bounds;
                return {text: "Frame X" + Math.round(fb[0]) + "-" + Math.round(fb[2]) + " Y" + Math.round(fb[1]) + "-" + Math.round(fb[3]) +
                        " (" + Math.round(fr.age_s / 60) + " min ago): measures its centre with the red dot (about a minute, laser off), then focuses there.", bad: false};
            }
            if (!self.closeupBox()) return {text: "Draw a box round the work on the Camera tab first.", bad: true};
            if (!(self.dotInfo() || {}).calibrated) return {text: "Calibrate the red dot first (Calibrate tab).", bad: true};
            return {text: "Measures the work at the box's centre with the red dot (about a minute, laser off), then focuses there.", bad: false};
        });
        self.uiFlatStart = function (dry) {
            var mode = self.uiFocusMode();
            if (mode === "dot") { self.dotFocus(); return; }
            if (mode === "frame") {
                self.dotBusy(true);
                self.focusMessage("Measuring the Frame's centre with the red dot (about a minute)...");
                command("focus_frame").done(function (r) {
                    self.focusMessage("Flat mode, focus Z" + r.focus_z.toFixed(2) + " from the Frame's centre. Arm the laser to burn.");
                    self.refresh();
                }).fail(fail(self.focusMessage)).always(function () { self.dotBusy(false); });
                return;
            }
            var extra = {dry_run: !!dry};
            if (mode === "bed") extra.height = number(self.uiFocusHeight()) || 0;
            self.bridgeMode("flat", extra);
        };

        self.uiOpenTab = function () {
            var link = $('#tabs a[href="#tab_plugin_laserheightprobe"]');
            if (link.length && link.tab) link.tab("show");
        };
        self.uiCopyUrl = function () {
            var text = self.closeupUrl();
            var done = function () { self.uiCopied("Copied."); window.setTimeout(function () { self.uiCopied(""); }, 2500); };
            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(text).then(done, function () { self.uiCopied("Select and copy it by hand."); });
            } else {
                self.uiCopied("Select and copy it by hand.");
            }
        };

        function uiAgo(t) {
            if (!t) return "";
            var m = Math.max(0, Math.round((Date.now() / 1000 - t) / 60));
            return m < 1 ? "just now" : (m < 90 ? m + " min ago" : (m < 2880 ? Math.round(m / 60) + " h ago" : Math.round(m / 1440) + " days ago"));
        }
        self.uiRotaryState = ko.pureComputed(function () {
            var r = self.rotary() || {}, lines = [];
            if (r.stale) lines.push({text: "Stale: " + r.stale.reason + ". Measure it again before a rotary burn.", tone: "text-error"});
            else if (r.complete) lines.push({text: "Measured " + uiAgo(r.finished) + ".", tone: ""});
            if (r.partial) lines.push({text: "A run stopped part way: Resume picks up from it.", tone: "muted"});
            var c = r.last_check;
            if (c && c.time) lines.push({text: "Housing checked " + uiAgo(c.time) + ": " + (c.moved ? "the rotary had moved X" + (c.dx >= 0 ? "+" : "") + c.dx.toFixed(2) + " mm." : "not moved (X" + (c.dx >= 0 ? "+" : "") + c.dx.toFixed(2) + " mm)."), tone: c.moved ? "text-error" : "text-success"});
            var v = r.last_verify;
            if (v && v.time && !r.stale) lines.push({text: "Verified " + uiAgo(v.time) + ": the top within " + v.rms.toFixed(2) + " mm rms (worst " + (v.worst.miss >= 0 ? "+" : "") + v.worst.miss.toFixed(2) + ")" + (v.sideways_worst != null ? ", crest " + (v.sideways_worst >= 0 ? "+" : "") + v.sideways_worst.toFixed(2) + " mm sideways" : "") + ".", tone: Math.abs(v.worst.miss) > 0.5 || Math.abs(v.sideways_worst || 0) > 1.0 ? "text-warning" : "text-success"});
            return lines;
        });
        // each message under the buttons of its own card: the measurement's, the measuring's, the red dot's
        function rotaryJob(name, data, what, target) {
            target = target || self.uiRotaryCheck;
            target("");
            command(name, data || {}).done(function () { self.running(true); target(what); })
                .fail(fail(target));
        }
        self.uiRotaryHousing = function () {
            rotaryJob("rotary_check", {}, "Checking the housing (about a minute)...");
        };
        self.uiRotaryVerify = function () {
            rotaryJob("rotary_verify", {}, "Touching the top where the measurement says it is (about 10 minutes)...");
        };
        self.uiRotaryRemeasure = function () {
            var from = number(self.rotaryFrom()), to = number(self.rotaryTo());
            var params = {seed: "last", y_chuck_limit: number(self.rotaryChuckLimit())};
            if (from !== null) params.free_end_guess = from;
            if (to !== null) params.chuck_end_guess = to;
            if (!window.confirm("Measure the object again, starting from the last measurement? The head touches the rotary " +
                                "housing past the soft Y limit first and follows it if the rotary has moved.")) return;
            rotaryJob("rotary", {params: params}, "Measuring from the last measurement (about 20 minutes)...", self.uiRotaryMeasure);
        };
        self.uiRotaryResume = function () {
            rotaryJob("rotary", {params: {resume: true, seed: "last"}}, "Resuming the measurement...", self.uiRotaryMeasure);
        };

        self.uiRotaryDotCheck = function () {
            self.dotBusy(true);
            self.uiRotaryDot("Reading the object's top with the red dot at six points (about 3 minutes, laser off)...");
            command("dot_rotary_check", {points: 6}).done(function (r) {
                self.uiRotaryDot("Red dot minus the measurement: " + (r.mean_diff >= 0 ? "+" : "") + r.mean_diff.toFixed(2) +
                    " mm on average (spread " + r.spread.toFixed(2) + " mm). Height only: it cannot see the object shifted sideways.");
            }).fail(fail(self.uiRotaryDot)).always(function () { self.dotBusy(false); });
        };

        // -- 3D printing: the bed mesh (the Printing pane) ----------------------------------
        // The printer's bed mesh as a heat map with its tilt, twist and bow in words, the named
        // meshes kept outside the machine, and what the guard did at the last print's start. The
        // pane shows with any head fitted; what needs the print head says so instead of hiding.
        self.bedLight = ko.observable({});          // the polled one-line state (status.bed_mesh)
        self.bedInfo = ko.observable({});           // status.printing
        self.bedMessage = ko.observable("");
        self.bedBusy = ko.observable(false);
        self.bedView = ko.observable("flat");       // "measured" or "flat" (the tilt removed)
        self.bedShownId = ko.observable("");        // "": the printer's mesh; "s:<name>": a stored one; "d": the comparison
        self.bedCompare = ko.observable(null);      // the last mesh_compare answer
        self.bedCompareWith = ko.observable("");    // "": the printer's mesh, else a stored mesh's name
        self.bedSaveOpen = ko.observable(false);
        self.bedSaveName = ko.observable("");
        self.bedSavePlate = ko.observable("");
        self.bedSaveTemp = ko.observable("");
        self.bedSaveNotes = ko.observable("");
        self.bedImportText = ko.observable("");     // a pasted M420 V reply, kept as a stored mesh
        self.bedImportName = ko.observable("");
        self.bedImportPlate = ko.observable("");
        self.bedImportTemp = ko.observable("");
        self.bedImportNotes = ko.observable("");

        // The polled status carries one line; when it shows a new reading or a new guard action
        // (a print held while this page was open), fetch the rest.
        function bedApplyLight(data) {
            var now = data.bed_mesh || {}, had = self.bedLight();
            var changed = had.summary !== undefined && (had.at !== now.at || had.guard_at !== now.guard_at);
            put(self.bedLight, now);
            if (changed && data.printing === undefined) self.refresh();
        }

        self.bedShow = ko.pureComputed(function () {
            return !self.isLaser() || self.uiActive() === "printing";
        });
        self.bedMachine = ko.pureComputed(function () { return self.bedInfo().machine || null; });
        self.bedStored = ko.pureComputed(function () { return self.bedInfo().stored || []; });
        self.bedPrintHead = ko.pureComputed(function () { return self.bedInfo().head_kind === "print"; });
        self.bedStateText = ko.pureComputed(function () {
            var m = self.bedMachine();
            if (m) return m.line;
            return self.bedLight().summary || "The printer's bed mesh has not been read.";
        });
        // what the mesh's height says about the quick-swap kit (a hint from the server, never a decision)
        self.bedKitHint = ko.pureComputed(function () {
            var m = self.bedMachine();
            return m && m.kit_hint ? m.kit_hint + "." : "";
        });
        self.bedStateAdvice = ko.pureComputed(function () {
            var m = self.bedMachine();
            if (!m) return "Read the mesh asks the printer for it (M420 V). Nothing moves and nothing is written.";
            if (m.kind === "placeholder" && !self.bedPrintHead()) {
                return "That is expected with this head fitted: the firmware erases the print mesh whenever a laser or CNC " +
                    "head goes on. When the print head is back, level the bed at the touchscreen or put a stored mesh " +
                    "back below; a print started from OctoPrint on a mesh like this is held.";
            }
            if (m.kind === "placeholder") {
                return "This is not a levelled bed. Fitting a laser or CNC head makes the firmware erase the print mesh. " +
                    "Level the bed at the touchscreen with the print head on, or put a stored mesh back below. " +
                    "A print started from OctoPrint on this mesh is held.";
            }
            if (m.kind === "suspect") return "This mesh cannot be right (" + m.why + "). Level the bed again at the touchscreen.";
            if (m.kind === "none") return "The printer reported no mesh. Level the bed at the touchscreen.";
            if (m.fade) return "A fade height is set. On this firmware that puts the first layers at the wrong height: send M420 Z0.";
            if (m.levelling === false) {
                return "Levelling is off now. The firmware switches it on at the next home (G28) with the print head; " +
                    "a print is checked again after its own home.";
            }
            return "";
        });
        self.bedStateBad = ko.pureComputed(function () {
            var m = self.bedMachine();
            // With a laser or CNC head on, the erased mesh is how things are, not a fault to fix now.
            if (m && m.kind === "placeholder" && !self.bedPrintHead()) return false;
            return !!m && (m.kind !== "real" || !!m.fade);
        });
        self.bedReadAt = ko.pureComputed(function () {
            var m = self.bedMachine();
            return m && m.at ? "Read " + new Date(m.at * 1000).toLocaleString() + "." : "";
        });
        self.bedCanRead = ko.pureComputed(function () {
            return self.canProbe() && self.printerReady() && !self.running() && !self.bedBusy();
        });
        self.bedCanRestore = ko.pureComputed(function () { return self.bedCanRead() && self.bedPrintHead(); });
        // Why the machine buttons are greyed out, in words.
        self.bedWhyNot = ko.pureComputed(function () {
            if (!self.canProbe()) return "You do not have permission to read or write the printer's mesh.";
            if (!self.printerReady()) return "The printer is not connected, or is printing: Read the mesh, Save as and Put back wait for it.";
            if (self.running()) return "A routine is running: Read the mesh, Save as and Put back wait for it.";
            if (!self.bedPrintHead()) {
                var head = self.bedInfo().head;
                return "Put back needs the 3D print head" + (head ? ": the printer reports " + head : " (press Read the mesh or Detect to see what is fitted)") +
                    ". Stored meshes can still be looked at and compared.";
            }
            return "";
        });

        // which mesh the map shows
        self.bedShowOptions = ko.pureComputed(function () {
            var options = [{id: "", label: "The printer's mesh"}];
            self.bedStored().forEach(function (m) { options.push({id: "s:" + m.name, label: "Stored: " + m.name}); });
            var c = self.bedCompare();
            if (c) options.push({id: "d", label: "Difference: " + c.a + " minus " + (c.b || "the printer's mesh")});
            return options;
        });
        self.bedShown = ko.pureComputed(function () {
            var id = self.bedShownId(), c = self.bedCompare();
            if (id === "d" && c) {
                return {title: "\"" + c.a + "\" minus " + (c.b ? "\"" + c.b + "\"" : "the printer's mesh"), kind: "difference",
                        grid: c.difference.grid, flat: null, stats: null, words: c.difference.words, why: ""};
            }
            if (id.indexOf("s:") === 0) {
                var found = self.bedStored().filter(function (m) { return m.name === id.slice(2); })[0];
                if (found) {
                    return {title: "Stored mesh \"" + found.name + "\"", kind: found.summary.kind, grid: found.summary.grid,
                            flat: found.summary.stats && found.summary.stats.flat, stats: found.summary.stats,
                            words: found.summary.words, why: found.summary.why};
                }
            }
            var m = self.bedMachine();
            if (!m) return null;
            return {title: "The printer's mesh", kind: m.kind, grid: m.grid, flat: m.stats && m.stats.flat, stats: m.stats,
                    words: m.words, why: m.why};
        });
        self.bedShownTitle = ko.pureComputed(function () { return (self.bedShown() || {}).title || "Bed mesh"; });
        self.bedIsDifference = ko.pureComputed(function () { return (self.bedShown() || {}).kind === "difference"; });
        self.bedWords = ko.pureComputed(function () { return (self.bedShown() || {}).words || []; });
        // A placeholder is named, not drawn: a flat grid of one number shows nothing.
        self.bedNotDrawn = ko.pureComputed(function () {
            var s = self.bedShown();
            if (!s) return "Nothing to show yet: read the printer's mesh, or pick a stored one.";
            if (s.kind === "placeholder") return "Not drawn: this is a placeholder, not a measured bed (" + s.why + ").";
            if (s.kind === "none" || !s.grid) return "Not drawn: there is no mesh.";
            return "";
        });
        self.bedNumbers = ko.pureComputed(function () {
            var s = (self.bedShown() || {}).stats;
            if (!s) return "";
            function mm(v) { return v === null || v === undefined ? "-" : (v >= 0 ? "+" : "") + v.toFixed(2); }
            return s.nx + " x " + s.ny + " nodes, " + s.spacing[0] + " x " + s.spacing[1] + " mm apart (from the firmware's " +
                "source for an A350). Lowest " + s.min.toFixed(3) + ", highest " + s.max.toFixed(3) + " mm (range " +
                s.range.toFixed(2) + "). Tilt " + mm(s.tilt_x) + " mm per 100 mm left to right, " + mm(s.tilt_y) +
                " front to back. After the tilt: " + s.rms_plane.toFixed(3) + " mm rms. Twist " + mm(s.twist) +
                " mm, bow " + mm(s.bow_x) + " left to right and " + mm(s.bow_y) + " front to back (+ is high in the middle). " +
                "After those: " + s.rms_shape.toFixed(3) + " mm rms.";
        });

        // The heat map. Two-ended scale: blue below the centre, red above, neutral grey at it, with
        // matched lightness steps on both arms (so it reads without colour too: darker is further
        // from the centre, and every cell carries its number and sign).
        var BED_LOW = [[239, 239, 239], [182, 213, 248], [106, 171, 241], [37, 125, 224], [15, 74, 150]];
        var BED_HIGH = [[239, 239, 239], [248, 201, 196], [240, 138, 128], [220, 60, 61], [156, 31, 34]];
        var BED_CELL = {w: 58, h: 34, gap: 2, left: 44, top: 18};
        function bedColour(t) {
            var arm = t < 0 ? BED_LOW : BED_HIGH, at = Math.min(1, Math.abs(t)) * (arm.length - 1);
            var k = Math.min(arm.length - 2, Math.floor(at)), f = at - k;
            return "rgb(" + [0, 1, 2].map(function (c) {
                return Math.round(arm[k][c] + (arm[k + 1][c] - arm[k][c]) * f);
            }).join(",") + ")";
        }
        // What each cell is coloured by (mm from the centre of the scale) and what it says.
        self.bedField = ko.pureComputed(function () {
            var s = self.bedShown();
            if (!s || !s.grid || self.bedNotDrawn()) return null;
            var nx = s.grid.length, ny = s.grid[0].length, flat = self.bedView() === "flat" && s.flat;
            var mean = 0, count = 0, i, j;
            for (i = 0; i < nx; i++) for (j = 0; j < ny; j++) if (s.grid[i][j] !== null) { mean += s.grid[i][j]; count++; }
            mean = count ? mean / count : 0;
            var cells = [], top = 0;
            for (j = ny - 1; j >= 0; j--) {
                for (i = 0; i < nx; i++) {
                    var v = s.grid[i][j], d = null, text = "?";
                    if (v !== null) {
                        if (s.kind === "difference") { d = v; text = (v >= 0 ? "+" : "") + v.toFixed(3); }
                        else if (flat) { d = flat[i][j]; text = (d >= 0 ? "+" : "") + d.toFixed(2); }
                        else { d = v - mean; text = v.toFixed(2); }
                        top = Math.max(top, Math.abs(d));
                    }
                    cells.push({i: i, j: j, v: v, d: d, text: text});
                }
            }
            return {nx: nx, ny: ny, cells: cells, top: top || 1, flat: !!flat, difference: s.kind === "difference", mean: mean};
        });
        self.bedCells = ko.pureComputed(function () {
            var f = self.bedField();
            if (!f) return [];
            var dx = Math.floor(274 / (f.nx - 1)), dy = Math.floor(304 / (f.ny - 1));
            return f.cells.map(function (c) {
                var t = c.d === null ? 0 : c.d / f.top;
                var where = "Column " + (c.i + 1) + " from the left, row " + (c.j + 1) + " from the front (probe at X" +
                    (23 + dx * c.i) + " Y" + (24 + dy * c.j) + "): ";
                var what = c.v === null ? "not a number" : f.difference
                    ? (c.v >= 0 ? "+" : "") + c.v.toFixed(3) + " mm"
                    : c.v.toFixed(3) + " mm, " + (c.d >= 0 ? "+" : "") + c.d.toFixed(3) + " mm from " +
                      (f.flat ? "the fitted plane" : "the mesh's mean");
                return {
                    x: BED_CELL.left + c.i * (BED_CELL.w + BED_CELL.gap),
                    y: BED_CELL.top + (f.ny - 1 - c.j) * (BED_CELL.h + BED_CELL.gap),
                    colour: c.d === null ? "rgb(255,255,255)" : bedColour(t),
                    tone: Math.abs(t) > 0.62 ? "lhp-bed-ink-light" : "lhp-bed-ink-dark",
                    text: c.text, title: where + what
                };
            });
        });
        self.bedViewBox = ko.pureComputed(function () {
            var f = self.bedField() || {nx: 5, ny: 5};
            return "0 0 " + (BED_CELL.left + f.nx * (BED_CELL.w + BED_CELL.gap) + 44) + " " +
                (BED_CELL.top + f.ny * (BED_CELL.h + BED_CELL.gap) + 18);
        });
        self.bedMapWidth = ko.pureComputed(function () {
            return self.bedViewBox().split(" ")[2] + "px";
        });
        self.bedMapMiddle = ko.pureComputed(function () {        // where the "front" and "back" words sit
            var f = self.bedField() || {nx: 5, ny: 5};
            return BED_CELL.left + f.nx * (BED_CELL.w + BED_CELL.gap) / 2;
        });
        self.bedMapBottom = ko.pureComputed(function () {
            var f = self.bedField() || {nx: 5, ny: 5};
            return BED_CELL.top + f.ny * (BED_CELL.h + BED_CELL.gap) + 12;
        });
        self.bedMapSide = ko.pureComputed(function () {          // the "right" word's x and the side words' y
            var f = self.bedField() || {nx: 5, ny: 5};
            return {x: BED_CELL.left + f.nx * (BED_CELL.w + BED_CELL.gap) + 4,
                    y: BED_CELL.top + f.ny * (BED_CELL.h + BED_CELL.gap) / 2 + 4};
        });
        self.bedLegend = ko.pureComputed(function () {
            var f = self.bedField();
            if (!f) return {low: "", high: "", note: ""};
            var digits = f.top < 0.1 ? 3 : 2;
            return {low: "-" + f.top.toFixed(digits) + " mm (lower)", high: "+" + f.top.toFixed(digits) + " mm (higher)",
                    note: f.difference ? "0 = no difference; the first mesh minus the second"
                        : f.flat ? "0 = the fitted plane (the tilt removed)"
                        : "0 = the mesh's mean height, " + f.mean.toFixed(3) + " mm"};
        });

        // the stored meshes
        // "Saved", in this browser's own time, from the moment itself: the text kept with the mesh was
        // written by the server's clock (UTC in a container), hours off for the person reading it. An
        // entry with no moment (none is written so) keeps its text.
        function bedSaved(m) {
            if (!m.saved) return m.date || "";
            var d = new Date(m.saved * 1000);
            return d.toLocaleDateString([], {year: "numeric", month: "short", day: "numeric"}) + ", " +
                d.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
        }
        self.bedStoredRows = ko.pureComputed(function () {
            return self.bedStored().map(function (m) {
                var s = m.summary || {}, st = s.stats;
                return {
                    id: m.name, label: m.name,
                    value: m.bed_temp === null || m.bed_temp === undefined ? "?" : m.bed_temp + " C",
                    text: m.plate || "-",
                    when: bedSaved(m),
                    detail: m.n[0] + " x " + m.n[1] + (st ? ", " + st.min.toFixed(2) + " to " + st.max.toFixed(2) + " mm, flat to " +
                        st.rms_plane.toFixed(2) + " mm" : ", " + (s.kind === "placeholder" ? "a placeholder" : "not a levelled bed")),
                    status: m.in_use ? "the one last saved or put back" : (m.auto ? "kept automatically" : ""),
                    title: (m.notes ? m.notes + " " : "") + "Head " + (m.head || "?") + ", bed " +
                        (m.bed_actual === null ? "?" : m.bed_actual) + " C (target " + (m.bed_target === null ? "?" : m.bed_target) +
                        "), nozzle " + (m.nozzle_actual === null ? "?" : m.nozzle_actual) + " C, " + (m.firmware || "firmware unknown")
                };
            });
        });
        self.bedCompareOptions = ko.pureComputed(function () {
            var options = [{id: "", label: "the printer's mesh"}];
            self.bedStored().forEach(function (m) { options.push({id: m.name, label: "\"" + m.name + "\""}); });
            return options;
        });

        function bedDone(text) {
            return function (out) {
                if (out && out.printing) self.bedInfo(out.printing);
                self.bedMessage(typeof text === "function" ? text(out) : text);
                self.refreshStatus();
            };
        }
        function bedAsk(name, data, text) {
            self.bedMessage("");
            self.bedBusy(true);
            return command(name, data).done(bedDone(text)).fail(fail(self.bedMessage))
                .always(function () { self.bedBusy(false); });
        }
        self.bedRead = function () {
            bedAsk("mesh_read", {}, "").done(function () { self.bedShownId(""); });
        };
        self.bedSaveStart = function () {
            var t = self.bedInfo().temperatures || {}, last = self.bedInfo().last_used;
            var used = self.bedStored().filter(function (m) { return m.name === last; })[0];
            var temp = t.bed_target ? t.bed_target : t.bed_actual;
            self.bedSaveName("");
            self.bedSavePlate(used ? used.plate : "");
            self.bedSaveTemp(temp === null || temp === undefined ? "" : Math.round(temp));
            self.bedSaveNotes("");
            self.bedSaveOpen(true);
        };
        self.bedSaveCancel = function () { self.bedSaveOpen(false); };
        self.bedSave = function () {
            var name = $.trim(self.bedSaveName());
            if (!name) { self.bedMessage("Give the mesh a name."); return; }
            bedAsk("mesh_save", {name: name, plate: self.bedSavePlate(), notes: self.bedSaveNotes(),
                                 bed_temp: number(self.bedSaveTemp())},
                   function (out) { return "Saved as \"" + out.saved + "\"."; })
                .done(function () { self.bedSaveOpen(false); });
        };
        self.bedImport = function () {
            var name = $.trim(self.bedImportName());
            if (!name) { self.bedMessage("Give the mesh a name."); return; }
            if (self.bedImportTemp() === "" || self.bedImportTemp() === null) {
                self.bedMessage("Give the bed temperature the mesh was measured at."); return;
            }
            bedAsk("mesh_import", {name: name, text: self.bedImportText(), plate: self.bedImportPlate(),
                                   notes: self.bedImportNotes(), bed_temp: number(self.bedImportTemp())},
                   function (out) { return "Stored as \"" + out.saved + "\"."; })
                .done(function () { self.bedImportText(""); self.bedImportName(""); self.bedImportNotes(""); });
        };
        self.bedShowStored = function (id) { self.bedShownId("s:" + id); };
        self.bedCompareRow = function (id) {
            var other = self.bedCompareWith();
            self.bedMessage("");
            command("mesh_compare", {a: id, b: other || null}).done(function (out) {
                self.bedCompare(out);
                self.bedShownId("d");
            }).fail(fail(self.bedMessage));
        };
        self.bedRestore = function (id) {
            var m = self.bedStored().filter(function (s) { return s.name === id; })[0];
            if (!m) return;
            var now = self.bedMachine(), save = (self.bedInfo().guard || {}).save;
            if (!window.confirm("Put the stored mesh \"" + id + "\" back into the printer?\n\n" +
                    "It replaces the printer's bed mesh" + (now ? " (now: " + now.line + ")" : "") + ". " +
                    (m.n[0] * m.n[1]) + " heights from " + m.range[0].toFixed(3) + " to " + m.range[1].toFixed(3) +
                    " mm are written (M421), read back and checked, and levelling is switched on. Nothing moves.\n\n" +
                    "It was measured at a bed temperature of " + (m.bed_temp === null ? "?" : m.bed_temp) + " C" +
                    (m.plate ? " on the plate \"" + m.plate + "\"" : "") + ", saved " + bedSaved(m) + ". " +
                    "A head that was taken off and refitted may sit at a slightly different height: check the first layer.\n\n" +
                    (save ? "It is then saved to the printer's flash (M500)."
                          : "It is not saved to the printer's flash: after a power cycle the printer has its old mesh again."))) return;
            bedAsk("mesh_restore", {name: id, confirm: true}, function (out) { return out.restored.message; })
                .done(function () { self.bedShownId(""); });
        };
        self.bedDelete = function (id) {
            if (!window.confirm("Delete the stored mesh \"" + id + "\"? The printer's own mesh is not touched.")) return;
            if (self.bedShownId() === "s:" + id) self.bedShownId("");
            bedAsk("mesh_delete", {name: id}, "Deleted \"" + id + "\".");
        };

        // what the guard did at the last print's start
        self.bedGuard = ko.pureComputed(function () { return self.bedInfo().guard || {}; });
        self.bedGuardLast = ko.pureComputed(function () { return self.bedGuard().last || null; });
        self.bedHeld = ko.pureComputed(function () {
            var last = self.bedGuardLast();
            return !!last && last.action === "held";
        });
        self.bedGuardTitle = ko.pureComputed(function () {
            var last = self.bedGuardLast();
            return last ? new Date(last.at * 1000).toLocaleTimeString() + ": " + last.title + "." : "";
        });
        self.bedGuardMessage = ko.pureComputed(function () { return (self.bedGuardLast() || {}).message || ""; });
        self.bedGuardAsk = ko.pureComputed(function () { return (self.bedGuardLast() || {}).ask || ""; });
        self.bedAllowedText = ko.pureComputed(function () {
            var left = self.bedGuard().allowed_s || 0;
            return left > 0 ? "\"Print anyway\" is set: the next print started within " + Math.ceil(left / 60) +
                " min is not held for its bed mesh." : "";
        });
        self.bedAllow = function () {
            if (!window.confirm("Print anyway?\n\nThe next print started within 10 minutes is not held for its bed mesh, " +
                                "whatever state the mesh is in. On a placeholder mesh the nozzle prints far from the bed.")) return;
            bedAsk("mesh_allow", {}, "Start the print again within 10 minutes.");
        };
        self.bedAllowCancel = function () { bedAsk("mesh_allow", {allow: false}, ""); };
        self.bedRestoreAsked = function () { self.bedRestore(self.bedGuardAsk()); };
        self.bedSettingsText = ko.pureComputed(function () {
            var g = self.bedGuard();
            var guard = {hold: "a print on a mesh that cannot be right is cancelled before its first move",
                         warn: "a print on a mesh that cannot be right only gets a warning",
                         off: "the mesh is not checked when a print starts"}[g.mode] || "";
            var auto = {off: "The mesh is not changed by itself.",
                        ask: "If a stored mesh fits the print's bed temperature better (within " + g.window + " C), the print is cancelled and you are asked.",
                        load: "The stored mesh for the print's bed temperature (within " + g.window + " C) is put back by itself before the print."}[g.auto] || "";
            return "When a print starts with the print head: " + guard + ". " + auto + " G-code that is harmful on this firmware (M420 Z or C, " +
                "plain G29, G1029 W, G27) is " + (g.block ? "stopped" : "NOT stopped") + ". Change these in OctoPrint's Settings, under OctoBurn.";
        });

        // ====================================================================================
        // -- 3D printing: filament run-out (filament.py) ---------------------------------------
        // The Filament card on the Printing pane. Everything for it is in this block, except three
        // marked lines ("filament:") in UI_TABS / uiTabs, applyState and onDataUpdaterPluginMessage.
        // The server decides what may be pressed (status.filament.why); this only shows it.
        self.filament = ko.observable(null);                 // status.filament, every few seconds
        self.filBusy = ko.observable(false);                 // a request from this page is out
        self.filNote = ko.observable("");                    // the last answer or refusal, for this page
        self.filOverrideEmpty = ko.observable(false);
        self.filMovedOk = ko.observable(false);
        self.filLengthsMeasured = ko.observable(false);
        var FIL_NUMBERS = ["filament_poll_s", "filament_confirm", "filament_retract_mm", "filament_retract_feed",
                           "filament_lift_mm", "filament_z_feed", "filament_park_x", "filament_park_y",
                           "filament_travel_feed", "filament_standby_temp", "filament_standby_min",
                           "filament_unload_mm", "filament_unload_feed", "filament_load_mm", "filament_load_feed",
                           "filament_purge_mm", "filament_purge_feed", "filament_min_temp"];
        self.filForm = {filament_empty_word: ko.observable("TRIGGERED"), filament_guard_codes: ko.observable(true)};
        FIL_NUMBERS.forEach(function (key) { self.filForm[key] = ko.observable(""); });
        var filFormLoaded = false;

        function fil() { return self.filament() || {}; }
        function filSet() { return fil().settings || {}; }
        function filAgo(seconds) {
            if (seconds === null || seconds === undefined) return "";
            if (seconds < 90) return seconds + " s ago";
            if (seconds < 5400) return Math.round(seconds / 60) + " min ago";
            return Math.round(seconds / 3600) + " h ago";
        }
        function filDate(seconds) { return "on " + new Date(seconds * 1000).toLocaleDateString(); }
        function filMs(value) { return value === null || value === undefined ? "-" : Math.round(value) + " ms"; }
        function filXyz(p) { return p ? "X" + (+p.x).toFixed(1) + " Y" + (+p.y).toFixed(1) + " Z" + (+p.z).toFixed(1) : "?"; }

        // The form shows the saved settings once, and again after a save: never while the user types.
        self.filament.subscribe(function (f) {
            if (!f || !f.settings || filFormLoaded) return;
            Object.keys(self.filForm).forEach(function (key) {
                if (f.settings[key] !== undefined && f.settings[key] !== null) self.filForm[key](f.settings[key]);
            });
            self.filLengthsMeasured(!!f.settings.filament_lengths_set);
            filFormLoaded = true;
        });

        self.filKnown = ko.pureComputed(function () { return !!self.filament(); });
        self.filHeld = ko.pureComputed(function () { return !!fil().hold; });
        self.filMonitorOn = ko.pureComputed(function () { return !!fil().monitor; });
        self.filMonitorText = ko.pureComputed(function () {
            var f = fil();
            if (!self.filament()) return "";
            if (!f.monitor) return "Run-out monitor: off";
            if (f.hold) return "Run-out monitor: on, the print is paused";
            if (f.active) return "Run-out monitor: on, watching this print";
            if (!f.print_head) return "Run-out monitor: on, waiting for the print head";
            return "Run-out monitor: on, waiting for a print";
        });
        self.filSensorText = ko.pureComputed(function () {
            var s = fil().sensor || {};
            if (s.state === "loaded") return "Filament: loaded";
            if (s.state === "empty") return "Filament: EMPTY";
            return "Filament: not read yet";
        });
        self.filSensorBad = ko.pureComputed(function () { return (fil().sensor || {}).state === "empty"; });
        self.filSensorDetail = ko.pureComputed(function () {
            var f = fil(), s = f.sensor || {};
            if (!self.filament()) return "";
            if (s.state !== "loaded" && s.state !== "empty") {
                return f.capability ? "The firmware reports changes by itself; none has come yet."
                    : "The sensor is read while a print runs with the monitor on, or with \"Read the sensor now\".";
            }
            if (s.how === "pushed") return "Reported by the firmware " + filAgo(s.age_s) + ".";
            return "Read " + filAgo(s.age_s) + " with M119, which said \"" + (s.word || "?") + "\".";
        });
        self.filHeadText = ko.pureComputed(function () {
            var f = fil();
            if (!self.filament() || f.print_head) return "";
            return f.head ? "The print head is not fitted (the printer reports \"" + f.head + "\"): the filament buttons are off."
                : "Not known yet what is fitted: press Detect while nothing is printing.";
        });
        self.filUnmeasured = ko.pureComputed(function () { return fil().unmeasured || []; });
        function filNotMeasured(what) { return self.filUnmeasured().indexOf(what) >= 0; }
        self.filCheckCss = function (what) { return filNotMeasured(what) ? "lhp-check-warn" : "lhp-check-ok"; };
        self.filCheckIcon = function (what) {
            return filNotMeasured(what) ? "fas fa-exclamation-triangle text-warning" : "fas fa-check text-success";
        };
        self.filPolarityText = ko.pureComputed(function () {
            var s = filSet();
            if (fil().capability) return "Not needed: this firmware says OUT or IN itself.";
            if (!s.filament_polarity_learned) {
                return "Not confirmed. Assumed from the firmware's source: \"" + (s.filament_empty_word || "TRIGGERED") +
                    "\" means empty. With filament loaded in the print head, press the button: the word M119 gives then is \"loaded\".";
            }
            return "\"" + s.filament_empty_word + "\" means empty (learned " +
                filDate(s.filament_polarity_learned) + ").";
        });
        self.filPollsText = ko.pureComputed(function () {
            var s = filSet();
            if (fil().capability) return "Not needed: this firmware reports changes by itself, nothing is polled.";
            if (!s.filament_poll_timed) {
                return "Not measured. Each reading is an M119 with a 13-line answer; one user reports stutter from it. " +
                    "The button times 20 readings while nothing prints. Whether a print stutters has to be watched on a test print.";
            }
            return "An idle reading takes " + filMs(s.filament_poll_ms) + " (timed " + filDate(s.filament_poll_timed) +
                "). Watch and listen for stutter on a test print before trusting it.";
        });
        self.filLengthsText = ko.pureComputed(function () {
            var s = filSet();
            if (!s.filament_lengths_set) {
                return "Not set. Load and Unload stay off until you have measured them (marked filament or a ruler: " +
                    "sensor to drive gear, drive gear to nozzle), typed them under Settings below and ticked the box there.";
            }
            return "Load " + s.filament_load_mm + " mm, unload " + s.filament_unload_mm + " mm.";
        });
        self.filPollStats = ko.pureComputed(function () {
            var p = fil().polls || {};
            if (!p.n && !p.missed) return "";
            return "Readings since this print started: " + (p.n || 0) + ", answered in " + filMs(p.mean_ms) +
                " on average (longest " + filMs(p.max_ms) + ", longest wait in OctoPrint's queue " + filMs(p.wait_max_ms) +
                "), " + (p.missed || 0) + " without an answer.";
        });
        self.filScriptsText = ko.pureComputed(function () {
            var names = fil().scripts || [];
            if (!names.length) return "";
            return "OctoPrint's own GCODE script" + (names.length > 1 ? "s " : " ") + names.join(" and ") +
                (names.length > 1 ? " are" : " is") + " not empty and would run as well as the moves made here. " +
                "Empty them (Settings, GCODE Scripts) while this monitor is in use.";
        });
        self.filHoldTitle = ko.pureComputed(function () {
            var h = fil().hold;
            if (!h) return "";
            return "Paused for a filament change: " + h.why + " (" + filAgo(h.for_s) + ")";
        });
        self.filHoldText = ko.pureComputed(function () {
            var h = fil().hold;
            if (!h) return "";
            if (h.phase !== "parked") return "The head is being retracted, lifted and parked.";
            var text = (h.is_parked ? "The head is parked at " : "The head is lifted at ") + filXyz(h.parked) +
                "; the print stopped at " + filXyz(h.origin) + ".";
            if (h.notes && h.notes.length) text += " Note: " + h.notes.join("; ") + ".";
            if (h.error) text += " Problem: " + h.error + ".";
            return text;
        });
        self.filNozzleText = ko.pureComputed(function () {
            var f = fil(), h = f.hold, n = f.nozzle || {};
            if (!h) return "";
            var text = "Nozzle " + (n.actual === null || n.actual === undefined ? "?" : Math.round(n.actual)) + " C";
            if (h.target === null || h.target === undefined) return text + ". This job's nozzle target is not known, so the nozzle is left as it is and filament is not moved.";
            text += ", the job's target " + Math.round(h.target) + " C.";
            if (h.cooled) return text + " It is at its standby temperature (" + h.standby_temp + " C): any filament button, and Resume, reheat it first.";
            if (h.standby_left_s !== null && h.standby_left_s !== undefined) {
                return text + " It goes to " + h.standby_temp + " C in " + uiClock(h.standby_left_s) + " (min:s) unless a button is pressed. The bed stays as it is.";
            }
            return text;
        });
        self.filWhy = function (what) {
            if (!self.filament()) return "Waiting for OctoPrint's answer.";
            if (!self.canProbe()) return "You do not have permission to run this.";
            return (fil().why || {})[what] || "";
        };
        self.filCan = function (what) { return !self.filBusy() && self.filWhy(what) === ""; };
        self.filServerNote = ko.pureComputed(function () {
            var f = fil();
            return f.error || f.message || "";
        });
        self.filChangeHelp = ko.pureComputed(function () {
            var s = filSet();
            return "Pauses the print, then retracts " + s.filament_retract_mm + " mm, lifts " + s.filament_lift_mm +
                " mm and moves the head to X" + s.filament_park_x + " Y" + s.filament_park_y + ". The bed stays hot.";
        });
        self.filUnloadHelp = ko.pureComputed(function () {
            var s = filSet();
            return "Heats the nozzle to the job's temperature, pushes 5 mm, then pulls " + s.filament_unload_mm + " mm out. The head does not move.";
        });
        self.filLoadHelp = ko.pureComputed(function () {
            return "Heats the nozzle to the job's temperature, then pushes " + filSet().filament_load_mm + " mm in. The head does not move.";
        });
        self.filPurgeHelp = ko.pureComputed(function () {
            return "Heats the nozzle to the job's temperature, then pushes " + filSet().filament_purge_mm + " mm through. Press it again until the colour is clean.";
        });
        self.filResumeHelp = "Reads the sensor and the head's position, reheats the nozzle, takes the head back up, across and down " +
            "to where the print stopped, and lets OctoPrint go on. Use this button, not OctoPrint's own Resume.";

        function filDo(name, data, done) {
            self.filBusy(true);
            self.filNote("");
            return command(name, data).done(function (result) {
                if (done) done(result || {});
            }).fail(function (response) {
                self.filNote(errorText(response));
            }).always(function () {
                self.filBusy(false);
                self.refreshStatus();
            });
        }
        self.filChange = function () {
            if (!window.confirm("Pause the print for a filament change? " + self.filChangeHelp())) return;
            filDo("filament_change");
        };
        self.filUnload = function () { filDo("filament_unload"); };
        self.filLoad = function () { filDo("filament_load"); };
        self.filPurge = function () { filDo("filament_purge"); };
        self.filResume = function () {
            filDo("filament_resume", {override_empty: self.filOverrideEmpty(), moved_ok: self.filMovedOk()}, function () {
                self.filOverrideEmpty(false);
                self.filMovedOk(false);
            });
        };
        self.filLearn = function () {
            if (!window.confirm("Is filament loaded in the print head right now, past the sensor? " +
                                "The word M119 gives at this moment is saved as \"loaded\".")) return;
            filDo("filament_learn", {}, function (r) {
                self.filNote("With filament loaded M119 says \"" + r.loaded_word + "\", so \"" + r.empty_word + "\" means empty. Saved.");
                filFormLoaded = false;
            });
        };
        self.filTime = function () {
            filDo("filament_time_polls", {count: 20}, function (r) {
                self.filNote(r.n + " readings: " + filMs(r.mean_ms) + " on average, " + filMs(r.min_ms) + " to " + filMs(r.max_ms) +
                    ", " + r.missed + " without an answer.");
            });
        };
        self.filRead = function () {
            filDo("filament_read", {}, function (r) {
                self.filNote("M119 says \"" + r.word + "\", taken as " + r.state + " (answered in " + filMs(r.ms) + ").");
            });
        };
        self.filToggle = function () {
            filDo("filament_settings", {values: {filament_monitor: !self.filMonitorOn()}});
        };
        self.filSave = function () {
            var values = {};
            Object.keys(self.filForm).forEach(function (key) { values[key] = self.filForm[key](); });
            filDo("filament_settings", {values: values, lengths_measured: self.filLengthsMeasured()}, function () {
                self.filNote("Settings saved.");
                filFormLoaded = false;
            });
        };
        // A run-out, a refusal or a finished button, pushed by the server.
        self.filMessage = function (data) {
            notify(data.title, data.message, data.level || "notice", data.level === "success");
            self.append(stamp(data.message));
            self.refreshStatus();
        };
        // -- end of the filament block ---------------------------------------------------------

        self.onDataUpdaterPluginMessage = function (plugin, data) {
            if (plugin !== PLUGIN || !data) return;
            if (data.type === "bed_mesh") {
                // the guard at a print's start: a print held, a warning, or a stored mesh put back
                notify(data.title, data.message,
                       data.level === "error" ? "error" : (data.level === "info" ? "success" : "notice"),
                       data.level === "info");
                self.append(stamp(data.title + ". " + data.message));
                self.refresh();
                return;
            }
            if (data.type === "detected") {
                self.detected(data.detected);
                self.refreshStatus();
                return;
            }
            if (data.type === "filament") {                    // filament: a run-out, a refusal, a finished button
                self.filMessage(data);
                return;
            }
            if (data.type === "burns" || data.type === "job") {    // Recent burns or the job queue changed
                self.refresh();
                return;
            }
            if (data.type === "refused") {
                // the door opening, or a heater command refused: the server says which
                notify(data.title, data.message, "error", false);
                self.append(stamp(data.message));
                self.refreshStatus();                              // the door opening disarms
                return;
            }
            if (data.type === "started") {
                self.running(true);
                self.mode(data.mode || "job");
                self.error("");
                self.log("");
                self.done(0);
                self.total(0);
                self.append(stamp(data.message));
            } else if (data.type === "progress") {
                self.running(true);
                self.message(data.message);
                if (data.waiting_for_tap !== undefined) self.waitingForTap(!!data.waiting_for_tap);
                if (data.waiting_for_tap) {
                    notify("OctoBurn", "Tap the probe pin with a finger now.", "info", true);
                }
                if (data.total) {
                    self.done(data.done);
                    self.total(data.total);
                }
                self.append(stamp(data.message));
            } else if (data.type === "done" || data.type === "failed" || data.type === "aborted") {
                self.running(false);
                self.waitingForTap(false);
                if (data.mode === "here" || data.mode === "tap") {
                    self.panelError(data.type === "done" ? "" : data.message);
                    if (data.here) showHere(data.here);
                }
                if (data.type === "failed") self.error("Failed: " + data.message);
                self.append(stamp(data.type === "done" ? "Done." : (data.type === "failed"
                    ? "Failed: " + data.message : data.message)));
                notify("OctoBurn", data.type === "done" ? "Done." : data.message,
                       data.type === "done" ? "success" : (data.type === "failed" ? "error" : "notice"),
                       data.type !== "failed");
                self.refresh();
            }
        };

        self.onBeforeBinding = function () { self.refresh(); };
        self.onUserLoggedIn = function () { self.refresh(); };
        self.onEventSettingsUpdated = function () { if (!self.running()) self.refresh(); };
        self.onTabChange = function (current) {
            controlTabActive = current === "#control";
            if (current === "#tab_plugin_laserheightprobe" || controlTabActive) self.readProbe();
        };

        // The settings page: beside each "Advanced" heading, how many of its fields differ from their defaults, so
        // that a changed value in a closed block is not missed. The defaults are in each block's data-defaults (a
        // test keeps them equal to settings.py). A setting with no default (null: learnt, or not set) is not counted.
        self.advancedChanged = function () {
            var values = (((self.settingsVM || {}).settings || {}).plugins || {}).laserheightprobe || {};
            $("details.lhp-settings-advanced").each(function () {
                var changed = 0;
                $.each($(this).data("defaults") || {}, function (key, standard) {
                    var now = ko.unwrap(values[key]);
                    if (standard === null || now === undefined) return;
                    if (typeof standard === "number" ? (now === "" || now === null || Number(now) !== standard)
                        : String(now).trim() !== String(standard)) changed += 1;
                });
                $(this).find(".lhp-advanced-changed").text(changed ? " (" + changed + " changed)" : "");
            });
        };

        self.onAllBound = function () {
            self.placePanel();
            controlTabActive = !!document.querySelector("#control.active");
            window.setInterval(poll, 3000);
            window.setInterval(statusPoll, STATUS_POLL_MS);
            window.setInterval(statusClock, 1000);
            ko.computed(self.advancedChanged);          // runs now, and again whenever one of those settings changes
            // the job queue: countdowns run every second; a busy queue is read again every 5 s
            window.setInterval(function () {
                if (document.hidden || !self.job() || self.jobState() === "empty") return;
                self.jobTick(self.jobTick() + 1);
                if (self.jobBusy() && Date.now() - jobFetched > 5000) self.refresh();
            }, 1000);
        };
    }

    OCTOPRINT_VIEWMODELS.push({
        construct: LaserHeightProbeViewModel,
        dependencies: ["loginStateViewModel", "accessViewModel", "printerStateViewModel", "settingsViewModel"],
        // #laserheightprobe_frame: the machine-travel line and button on the settings page (the page itself is
        // bound by OctoPrint's settings view model; that one block is fenced off with allowBindings: false)
        elements: ["#laserheightprobe_tab", "#laserheightprobe_control", "#laserheightprobe_state",
                   "#laserheightprobe_frame"]
    });
});
