/* Trellis-CAM Light: the camera page (Live / Status / Settings / Gallery). */
(function () {
  "use strict";
  var $ = TL.$, $$ = TL.$$, esc = TL.esc, api = TL.api;
  var state = { st: null, cfg: null, tab: "live", live: null, grid: false, gallery: null, clockTried: false };
  var INTERVALS = [30, 60, 120, 300, 600, 900, 1200, 1800, 3600, 7200, 10800, 21600];
  var PAUSE_Q = "Pause photos? No photos are taken until you tap Resume.";

  /* ---------------------------------------------------------------- tabs */
  function showTab(name) {
    state.tab = name;
    $$("nav.tabs button").forEach(function (b) { b.classList.toggle("on", b.getAttribute("data-tab") === name); });
    $$("main section").forEach(function (s) { s.classList.toggle("on", s.id === "tab-" + name); });
    if (name !== "live" && state.live) { stopLive(); }
    if (name === "status") { loadEvents(); }
    if (name === "settings") { loadConfig(); }
    if (name === "gallery") { loadDays(); }
    if (location.hash !== "#" + name) { history.replaceState(null, "", "#" + name); }
  }
  $$("nav.tabs button").forEach(function (b) {
    b.addEventListener("click", function () { showTab(b.getAttribute("data-tab")); });
  });

  /* ---------------------------------------------------------------- status */
  var STATE_TEXT = { running: "Running", paused: "Paused", no_card: "No card", card_full: "Card full",
                     waiting_clock: "Set clock", camera_error: "Error" };
  function kv(el, rows) {
    el.innerHTML = rows.filter(Boolean).map(function (r) {
      return "<dt>" + esc(r[0]) + "</dt><dd" + (r[2] ? ' class="' + r[2] + '"' : "") + ">" + (r[3] ? r[1] : esc(r[1])) + "</dd>";
    }).join("");
  }
  function renderStatus(st) {
    state.st = st;
    var pill = $("#st-pill");
    var s = st.state;
    pill.className = "st-pill" + (s === "running" ? "" : s === "paused" ? " paused" : " error");
    pill.textContent = STATE_TEXT[s] || s;
    $("#title").firstChild.textContent = st.camera_id || "Cam";
    document.title = (st.camera_id || "Trellis-CAM Light");
    var pb = $("#pause-btn .lbl");
    if (pb) { pb.textContent = st.enabled ? "Pause photos" : (st.setup_done ? "Resume photos" : "Start photos"); }
    // banners: alerts + paused
    var box = $("#notices");
    $$('[data-key^="alert-"]', box).forEach(function (n) { n.remove(); });
    (st.alerts || []).forEach(function (a) {
      var extra = "";
      if (a.code === "clock_unset" || a.code === "clock_estimated") {
        extra = '<div class="nbtn"><button class="btn" type="button" data-act="setclock">Set clock from this phone</button></div>';
      }
      TL.notice(a.message, a.level === "critical" ? "err" : "warn", "alert-" + a.code, { html: extra });
    });
    if (!st.enabled) {
      var msg = st.setup_done ? "Photos PAUSED: no scheduled photos are taken." : "Photos are not started yet.";
      TL.notice(msg, "warn paused", "paused", { html: '<div class="nbtn"><button class="btn primary" type="button" data-act="resume">' +
        (st.setup_done ? "Resume photos" : "Start photos") + "</button>" + (st.setup_done ? "" : ' <a class="btn" href="/setup">Setup wizard</a>') + "</div>" });
    } else {
      TL.notice("", "", "paused");
    }
    // quick status
    var next = st.next_capture_local ? "next photo at " + TL.hhmmLocal(st.next_capture_local) : (st.enabled ? (st.blocker || "waiting") : "photos paused");
    var lc = st.last_capture;
    $("#quick-status").textContent = (lc ? "Last photo " + TL.hhmmLocal(lc.timestamp_local) + (lc.skipped ? " (skipped: dark)" : "") + " · " : "") + next;
    // last photo
    if (lc && lc.file && !lc.skipped) {
      var th = "/thumbs/" + lc.file;
      if ($("#last-thumb").getAttribute("data-f") !== lc.file) {
        $("#last-thumb").setAttribute("data-f", lc.file);
        $("#last-thumb").onerror = function () { this.onerror = null; this.src = "/photos/" + lc.file; };
        $("#last-thumb").src = th;
      }
      $("#last-link").href = "/photos/" + lc.file;
    }
    kv($("#last-kv"), lc ? [
      ["Taken", lc.timestamp_local ? lc.timestamp_local.replace("T", " ").slice(0, 16) : "—"],
      lc.file ? ["File", lc.file.split("/")[1] || lc.file] : null,
      lc.brightness != null ? ["Brightness", lc.brightness + " / 255"] : null,
      lc.bytes ? ["Size", Math.round(lc.bytes / 1000) + " kB, " + lc.width + "×" + lc.height] : null,
      lc.time_source === "estimated" ? ["Clock", '<span class="badge est">estimated</span>', "", true] : null
    ] : [["Last photo", "none yet"]]);
    var sd = st.sd || {}, es = st.estimate || {};
    var clockTxt = (st.now_local || "").replace("T", " ").slice(0, 19) + "  ";
    kv($("#status-kv"), [
      ["Photos", STATE_TEXT[s] ? STATE_TEXT[s] + (st.blocker && st.enabled ? " – " + st.blocker : "") : s, s === "running" ? "okc" : (s === "paused" ? "" : "bad")],
      ["Every", TL.fmtInterval(st.interval_seconds) + (st.active_hours ? ", " + st.active_hours[0] + "–" + st.active_hours[1] : ", all day")],
      ["Next photo", st.next_capture_local ? st.next_capture_local.replace("T", " ").slice(0, 16) : "—"],
      ["Clock", esc(clockTxt) + '<span class="badge' + (st.time_valid ? "" : " est") + '">' + esc(st.time_source) + "</span>", "", true],
      ["Time zone", st.tz_name || st.tz_posix || "—"],
      ["Photos taken", st.photos_total + " (" + st.photos_boot + " since start-up, " + st.skipped_dark + " dark skipped)"]
    ]);
    kv($("#sd-kv"), sd.mounted ? [
      ["Card", (sd.card || "card") + ", " + TL.fmtMB(sd.total_mb)],
      ["Free", TL.fmtMB(sd.free_mb), sd.full ? "bad" : ""],
      ["Photos left", es.days_remaining != null ? TL.fmtLeft(es.days_remaining) + " (" + es.shots_per_day + " photos/day, ~" + es.photo_kb + " kB each)" : "—"],
      sd.error ? ["Problem", sd.error, "bad"] : null
    ] : [["Card", sd.error || "No microSD card", "bad"]]);
    var w = st.wifi || {}, c = st.camera || {}, sy = st.system || {};
    kv($("#sys-kv"), [
      ["Camera", c.ok ? c.sensor + " (0x" + Number(c.pid).toString(16) + ")" : (c.error || "not working"), c.ok ? "" : "bad"],
      ["Wi-Fi", w.mode === "hotspot" ? "Hotspot " + w.ap_ssid + " · " + w.ap_clients + " connected" : w.mode === "client" ? "Joined " + w.sta_ssid + " (" + w.rssi + " dBm) " + w.sta_ip : w.mode],
      ["Address", TL.addrText(st)],
      ["Running for", TL.fmtDur(sy.uptime_s)],
      ["Last restart", sy.reset_reason + " (start #" + sy.boot_count + ")", sy.reset_reason === "brownout" || sy.reset_reason === "crash" || /watchdog/.test(sy.reset_reason) ? "bad" : ""],
      ["Memory", Math.round(sy.heap_free / 1024) + " kB free (lowest " + Math.round(sy.heap_min / 1024) + " kB), PSRAM " + Math.round(sy.psram_free / 1024) + " / " + Math.round(sy.psram_size / 1024) + " kB"],
      ["Firmware", "light-" + st.version + " (" + st.build + ")"]
    ]);
    $("#fw-version").textContent = "light-" + st.version + " (" + st.build + ")";
    maybeSetClock(st);
  }
  function maybeSetClock(st) {
    if (state.clockTried) { return; }
    state.clockTried = true;
    var p = TL.clockPlan(st, Date.now());
    if (p.action === "auto") {
      TL.setClock(false).then(function (r) {
        if (r.set) { TL.notice("Camera clock set from this phone.", "ok", "clock", { timeout: 6000 }); refresh(); }
      });
    }
  }
  function refresh() {
    return api("/api/status").then(function (st) {
      if (st.httpStatus !== 200) { throw new Error(st.error); }
      TL.notice("", "", "offline");
      renderStatus(st);
      return st;
    }).catch(function () {
      var pill = $("#st-pill");
      pill.className = "st-pill offline";
      pill.textContent = "Offline";
      TL.notice("Cannot reach the camera. Is this phone still on its hotspot?", "err", "offline");
    });
  }

  /* ---------------------------------------------------------------- actions */
  function setSchedule(en) {
    if (!en && !confirm(PAUSE_Q)) { return; }
    api("/api/schedule", { json: { enabled: en } }).then(function (j) {
      if (j.ok) { TL.notice(en ? "Photos resumed." : "Photos paused.", "ok", "msg", { timeout: 5000 }); }
      else { TL.notice(j.error, "err", "msg"); }
      refresh();
    });
  }
  document.addEventListener("click", function (ev) {
    var b = ev.target.closest("[data-act]");
    if (!b) { return; }
    var a = b.getAttribute("data-act");
    if (a === "resume") { setSchedule(true); }
    if (a === "setclock") { clockNow(); }
  });
  $("#pause-btn").addEventListener("click", function () { setSchedule(!(state.st && state.st.enabled)); });
  $("#capture-btn").addEventListener("click", function () {
    var btn = this;
    btn.disabled = true;
    $("#quick-status").textContent = "Taking a photo…";
    api("/api/capture", { method: "POST" }).then(function (j) {
      btn.disabled = false;
      if (j.ok) { TL.notice("Photo saved: " + j.file + " (" + Math.round(j.bytes / 1000) + " kB)", "ok", "msg", { timeout: 6000 }); }
      else { TL.notice(j.error || "Photo failed", "err", "msg"); }
      refresh();
    }).catch(function () { btn.disabled = false; });
  });
  function clockNow() {
    TL.setClock(true).then(function (r) {
      TL.notice(r.reason || (r.set ? "Clock set." : "Not changed."), r.set ? "ok" : "info", "clock", { timeout: 6000 });
      refresh();
    });
  }
  $("#clock-btn").addEventListener("click", clockNow);

  /* ---------------------------------------------------------------- live */
  function stopLive() {
    if (state.live) { state.live.stop(); }
    $("#live-toggle .lbl").textContent = "Start live view";
    var m = $("#live-msg");
    m.hidden = false;
    m.innerHTML = "Live view is off.<br>Tap <b>Start live view</b> to aim the camera.";
  }
  $("#live-toggle").addEventListener("click", function () {
    if (!state.live) { state.live = new TL.LiveView($("#live-img"), $("#live-msg")); }
    if (state.live.on) { stopLive(); return; }
    state.live.start();
    $("#live-toggle .lbl").textContent = "Stop live view";
  });
  $("#grid-toggle").addEventListener("click", function () {
    state.grid = !state.grid;
    $("#grid").classList.toggle("on", state.grid);
    this.setAttribute("aria-pressed", String(state.grid));
  });
  $("#big-toggle").addEventListener("click", function () {
    var w = $("#live-wrap");
    w.classList.toggle("big");
    if (w.classList.contains("big")) { w.addEventListener("click", function once() { w.classList.remove("big"); w.removeEventListener("click", once); }); }
  });
  document.addEventListener("visibilitychange", function () { if (document.hidden && state.live && state.live.on) { stopLive(); } });

  /* ---------------------------------------------------------------- events */
  var EV = { boot: "Camera started", clock_set: "Clock set", timezone_set: "Time zone set", schedule_paused: "Photos paused",
             schedule_resumed: "Photos resumed", settings_changed: "Settings changed", sd_mounted: "microSD card found",
             sd_removed: "microSD card removed", sd_full: "microSD card full", sd_remounted: "microSD card remounted",
             camera_reinit: "Camera restarted", capture_failed: "Photo failed", photo_missed: "Photo missed",
             restart: "Restart", ota_update: "Firmware updated", ota_confirmed: "New firmware confirmed",
             setup_complete: "Setup wizard finished", wifi_client: "Joined client Wi-Fi", wifi_fallback_ap: "Back to hotspot" };
  function loadEvents() {
    api("/api/events?n=25").then(function (j) {
      var ev = (j.events || []).slice().reverse();
      $("#events").innerHTML = ev.length ? ev.map(function (e) {
        var d = e.details || "";
        try { var o = JSON.parse(d); d = Object.keys(o).map(function (k) { return k + ": " + o[k]; }).join(", "); } catch (x) { /* raw */ }
        return '<li><span class="t">' + esc((e.timestamp_local || "").replace("T", " ").slice(0, 16)) + "</span> <b>" + esc(EV[e.event] || e.event) +
          "</b><br><span class=\"small muted\">" + esc(d) + "</span></li>";
      }).join("") : '<li class="muted">No events yet (they are saved on the microSD card).</li>';
    });
  }

  /* ---------------------------------------------------------------- settings */
  function fillIntervals(cur) {
    var sel = $("#s-interval");
    var opts = INTERVALS.map(function (s) { return '<option value="' + s + '">' + TL.fmtInterval(s) + "</option>"; });
    opts.push('<option value="custom">Other…</option>');
    sel.innerHTML = opts.join("");
    if (INTERVALS.indexOf(cur) >= 0) { sel.value = String(cur); $("#s-custom-box").hidden = true; }
    else { sel.value = "custom"; $("#s-custom-box").hidden = false; $("#s-custom").value = cur; }
  }
  function bindRange(id) {
    var inp = $(id), out = inp.parentNode.querySelector("output");
    function upd() { if (out) { out.textContent = inp.value; } }
    inp.addEventListener("input", upd);
    upd();
  }
  function setRange(id, v) { var i = $(id); i.value = v; i.dispatchEvent(new Event("input")); }
  function renderConfig(cfg) {
    state.cfg = cfg;
    var s = cfg.schedule, c = cfg.camera, n = cfg.network;
    fillIntervals(s.interval_seconds);
    $("#s-ah").checked = !!s.active_hours;
    $("#s-ah-box").hidden = !s.active_hours;
    $("#s-ah-start").value = s.active_hours ? s.active_hours[0] : "06:00";
    $("#s-ah-end").value = s.active_hours ? s.active_hours[1] : "22:00";
    $("#s-dark").checked = s.skip_dark.enabled;
    $("#s-dark-box").hidden = !s.skip_dark.enabled;
    $("#s-dark-min").value = s.skip_dark.min_brightness;
    $("#s-dark-out").textContent = s.skip_dark.min_brightness;
    $("#c-res").value = c.resolution;
    $("#c-q").value = c.jpeg_quality;
    $("#c-vflip").checked = c.vflip;
    $("#c-hmirror").checked = c.hmirror;
    setRange("#c-bright", c.brightness);
    setRange("#c-contrast", c.contrast);
    setRange("#c-sat", c.saturation);
    $("#c-awb").checked = c.awb;
    $("#c-wbmode").value = c.wb_mode;
    $("#c-aec").checked = c.aec;
    setRange("#c-ae", c.ae_level);
    setRange("#c-aecv", c.aec_value);
    $("#c-agc").checked = c.agc;
    setRange("#c-gain", c.agc_gain);
    $("#c-gceil").value = c.gainceiling;
    $("#c-lenc").checked = c.lenc;
    $("#c-settle").value = c.settle_frames;
    $("#c-flash").checked = c.flash_fill;
    setRange("#c-duty", c.flash_duty);
    $("#n-id").value = cfg.camera_id;
    $("#n-addr").textContent = TL.localUrl(cfg.camera_id);
    $("#w-ssid").value = n.ap_ssid;
    $("#w-ssid").placeholder = cfg.camera_id;
    var ch = [];
    for (var i = 1; i <= 13; i++) { ch.push('<option value="' + i + '">' + i + (i === 1 || i === 6 || i === 11 ? " (common)" : "") + "</option>"); }
    $("#w-ch").innerHTML = ch.join("");
    $("#w-ch").value = n.ap_channel;
    $("#w-pw").value = "";
    $("#w-sta").value = n.sta_ssid;
    $("#w-stapw").value = "";
    $("#w-stapw").placeholder = n.sta_password_set ? "(saved)" : "";
    $("#d-led").checked = cfg.device.status_led;
    estimate();
  }
  function loadConfig() { api("/api/config").then(function (cfg) { if (cfg.schedule) { renderConfig(cfg); } }); }
  function intervalValue() {
    var v = $("#s-interval").value;
    return v === "custom" ? parseInt($("#s-custom").value, 10) : parseInt(v, 10);
  }
  function estimate() {
    var st = state.st;
    if (!st) { return; }
    var iv = intervalValue();
    var frac = 1;
    if ($("#s-ah").checked) {
      var a = $("#s-ah-start").value.split(":"), b = $("#s-ah-end").value.split(":");
      var m = ((+b[0] * 60 + +b[1]) - (+a[0] * 60 + +a[1]) + 1440) % 1440;
      frac = m === 0 ? 1 : m / 1440;
    }
    var shots = 86400 * frac / Math.max(30, iv || 600);
    var kb = (st.estimate && st.estimate.photo_kb) || 230;
    var mbday = shots * (kb + 26) / 1000;
    var free = st.sd && st.sd.mounted ? Number(st.sd.free_mb) - 20 : null;
    $("#s-estimate").textContent = Math.round(shots) + " photos a day, about " + Math.round(mbday) + " MB a day" +
      (free != null ? " – the card lasts " + TL.fmtLeft(free / mbday) + "." : ".");
  }
  ["#s-interval", "#s-custom", "#s-ah", "#s-ah-start", "#s-ah-end"].forEach(function (id) { $(id).addEventListener("change", estimate); });
  $("#s-interval").addEventListener("change", function () { $("#s-custom-box").hidden = this.value !== "custom"; if (this.value === "custom") { $("#s-custom").value = 600; } });
  $("#s-ah").addEventListener("change", function () { $("#s-ah-box").hidden = !this.checked; });
  $("#s-dark").addEventListener("change", function () { $("#s-dark-box").hidden = !this.checked; });
  $("#s-dark-min").addEventListener("input", function () { $("#s-dark-out").textContent = this.value; });
  ["#c-bright", "#c-contrast", "#c-sat", "#c-ae", "#c-aecv", "#c-gain", "#c-duty"].forEach(bindRange);
  $$("[data-show]").forEach(function (b) {
    b.addEventListener("click", function () {
      var i = document.getElementById(b.getAttribute("data-show"));
      i.type = i.type === "password" ? "text" : "password";
      b.textContent = i.type === "password" ? "Show" : "Hide";
    });
  });
  function collect() {
    var iv = intervalValue();
    var patch = {
      camera_id: $("#n-id").value.trim(),
      schedule: { interval_seconds: iv, active_hours: $("#s-ah").checked ? [$("#s-ah-start").value, $("#s-ah-end").value] : null,
                  skip_dark: { enabled: $("#s-dark").checked, min_brightness: Number($("#s-dark-min").value) } },
      camera: { resolution: $("#c-res").value, jpeg_quality: parseInt($("#c-q").value, 10), vflip: $("#c-vflip").checked,
                hmirror: $("#c-hmirror").checked, brightness: +$("#c-bright").value, contrast: +$("#c-contrast").value,
                saturation: +$("#c-sat").value, awb: $("#c-awb").checked, wb_mode: +$("#c-wbmode").value, aec: $("#c-aec").checked,
                ae_level: +$("#c-ae").value, aec_value: +$("#c-aecv").value, agc: $("#c-agc").checked, agc_gain: +$("#c-gain").value,
                gainceiling: +$("#c-gceil").value, lenc: $("#c-lenc").checked, settle_frames: parseInt($("#c-settle").value, 10),
                flash_fill: $("#c-flash").checked, flash_duty: +$("#c-duty").value },
      network: { ap_ssid: $("#w-ssid").value.trim(), ap_channel: +$("#w-ch").value, sta_ssid: $("#w-sta").value.trim() },
      device: { status_led: $("#d-led").checked }
    };
    if ($("#w-pw").value) { patch.network.ap_password = $("#w-pw").value; }
    if ($("#w-stapw").value) { patch.network.sta_password = $("#w-stapw").value; }
    return patch;
  }
  function validate(p) {
    if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$/.test(p.camera_id)) { return "Camera name: 1–32 letters, digits, . _ - (start with a letter or digit)."; }
    if (!(p.schedule.interval_seconds >= 30)) { return "Photo interval must be 30 seconds or more."; }
    if (p.network.ap_password && (p.network.ap_password.length < 8 || p.network.ap_password.length > 63)) { return "Hotspot password: 8–63 characters."; }
    if (!(p.camera.jpeg_quality >= 4 && p.camera.jpeg_quality <= 63)) { return "JPEG quality: 4–63."; }
    return "";
  }
  $("#settings-form").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var p = collect(), err = validate(p);
    if (err) { TL.notice(err, "err", "msg"); return; }
    var netChange = p.network.ap_password || p.network.ap_ssid !== state.cfg.network.ap_ssid || p.network.ap_channel !== state.cfg.network.ap_channel ||
      p.network.sta_ssid !== state.cfg.network.sta_ssid || p.network.sta_password || (!p.network.ap_ssid && p.camera_id !== state.cfg.camera_id);
    if (netChange && !confirm("The Wi-Fi restarts after saving. You may have to rejoin the camera's hotspot (new name or password). Continue?")) { return; }
    api("/api/config", { json: p }).then(function (j) {
      if (!j.ok) { TL.notice(j.error || "Saving failed", "err", "msg"); return; }
      var renamed = p.camera_id !== state.cfg.camera_id;
      TL.notice(j.changed ? "Settings saved." + (j.note ? " " + j.note : "") +
        (renamed ? " The camera page is now at " + TL.localUrl(p.camera_id) + " (or http://192.168.4.1/)." : "") : "Nothing changed.", "ok", "msg", { timeout: renamed ? 20000 : 8000 });
      if (renamed && /\.local$/i.test(location.hostname)) {
        /* this page's old .local name stops working when the Wi-Fi restarts */
        setTimeout(function () { location.href = TL.localUrl(p.camera_id); }, 6000);
      }
      renderConfig(j.config);
      refresh();
    });
  });
  $("#revert-btn").addEventListener("click", function () { if (state.cfg) { renderConfig(state.cfg); } });
  $("#scan-btn").addEventListener("click", function () {
    var b = this;
    b.disabled = true;
    b.textContent = "Searching…";
    api("/api/wifi/scan").then(function (j) {
      b.disabled = false;
      b.textContent = "Find networks";
      var nets = (j.networks || []).filter(function (n) { return n.ssid; });
      $("#w-scan").innerHTML = nets.map(function (n) { return '<option value="' + esc(n.ssid) + '">' + n.rssi + " dBm" + (n.secure ? "" : " (open)") + "</option>"; }).join("");
      TL.notice(nets.length ? nets.length + " networks found: tap the name field to pick one." : "No networks found.", "info", "msg", { timeout: 6000 });
    });
  });
  $("#forget-btn").addEventListener("click", function () {
    if (!confirm("Forget the client Wi-Fi? The camera then only uses its own hotspot.")) { return; }
    api("/api/config", { json: { network: { sta_ssid: "", sta_password: "" } } }).then(function (j) {
      TL.notice(j.ok ? "Client Wi-Fi forgotten." : j.error, j.ok ? "ok" : "err", "msg", { timeout: 6000 });
      if (j.ok) { renderConfig(j.config); }
    });
  });
  $("#lock-btn").addEventListener("click", function () {
    if (!confirm("Lock exposure and colour at their current values? Do this with the lights as they normally are.")) { return; }
    api("/api/camera/lock", { json: { lock: true } }).then(function (j) {
      TL.notice(j.ok ? "Exposure and colour locked (exposure " + j.aec_value + ", gain " + j.agc_gain + ")." : j.error, j.ok ? "ok" : "err", "msg", { timeout: 8000 });
      loadConfig();
    });
  });
  $("#unlock-btn").addEventListener("click", function () {
    api("/api/camera/lock", { json: { lock: false } }).then(function (j) {
      TL.notice(j.ok ? "Exposure and colour are automatic again." : j.error, j.ok ? "ok" : "err", "msg", { timeout: 6000 });
      loadConfig();
    });
  });
  $("#ota-file").addEventListener("change", function () { $("#ota-btn").disabled = !this.files.length; });
  $("#ota-btn").addEventListener("click", function () {
    var f = $("#ota-file").files[0];
    if (!f) { return; }
    if (!confirm("Install " + f.name + " (" + Math.round(f.size / 1024) + " kB)? The camera restarts; keep it powered and this page open.")) { return; }
    var xhr = new XMLHttpRequest(), bar = $("#ota-prog");
    bar.hidden = false;
    xhr.upload.onprogress = function (e) { if (e.lengthComputable) { bar.firstChild.style.width = (100 * e.loaded / e.total) + "%"; } };
    xhr.onload = function () {
      var j = {};
      try { j = JSON.parse(xhr.responseText); } catch (e) { /* */ }
      TL.notice(j.ok ? j.message : (j.error || "Update failed"), j.ok ? "ok" : "err", "msg");
      if (j.ok) { setTimeout(function () { location.reload(); }, 15000); }
    };
    xhr.onerror = function () { TL.notice("Upload failed.", "err", "msg"); };
    xhr.open("POST", "/api/ota");
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.send(f);
  });
  $("#restart-btn").addEventListener("click", function () {
    if (!confirm("Restart the camera? It is back in about 10 s.")) { return; }
    api("/api/restart", { method: "POST" }).then(function () { TL.notice("Restarting…", "info", "msg"); setTimeout(function () { location.reload(); }, 12000); });
  });

  /* ---------------------------------------------------------------- gallery */
  function loadDays() {
    $("#gal-day").hidden = true;
    $("#gal-days").hidden = false;
    api("/api/days").then(function (j) {
      var d = j.days || [];
      $("#days").innerHTML = d.length ? d.map(function (x) {
        return '<li><a class="day" href="#" data-day="' + esc(x.day) + '">' + esc(x.day) + '</a><span class="muted small">' + x.count + " photos</span></li>";
      }).join("") : '<li class="muted">' + esc(j.error || "No photos yet.") + "</li>";
    });
  }
  $("#days").addEventListener("click", function (ev) {
    var a = ev.target.closest("[data-day]");
    if (!a) { return; }
    ev.preventDefault();
    openDay(a.getAttribute("data-day"));
  });
  function openDay(day) {
    $("#gal-days").hidden = true;
    $("#gal-day").hidden = false;
    $("#gal-title").textContent = day;
    $("#thumbs").innerHTML = '<p class="muted">Loading…</p>';
    api("/api/day?d=" + day).then(function (j) {
      state.gallery = { day: day, files: j.files || [] };
      $("#thumbs").innerHTML = state.gallery.files.map(function (f, i) {
        var t = TL.fileTime(f);
        var label = t ? TL.pad(t.getHours()) + ":" + TL.pad(t.getMinutes()) : f;
        return '<figure data-i="' + i + '"><img loading="lazy" alt="" src="/thumbs/' + day + "/" + esc(f) + '" onerror="this.onerror=null;this.src=\'/photos/' + day + "/" + esc(f) + '\'"><figcaption>' + label + "</figcaption></figure>";
      }).join("") || '<p class="muted">No photos.</p>';
    });
  }
  $("#gal-back").addEventListener("click", loadDays);
  $("#thumbs").addEventListener("click", function (ev) {
    var f = ev.target.closest("figure");
    if (f) { view(+f.getAttribute("data-i")); }
  });
  function view(i) {
    var g = state.gallery;
    if (!g || i < 0 || i >= g.files.length) { return; }
    g.i = i;
    var f = g.files[i], url = "/photos/" + g.day + "/" + f;
    $("#vimg").src = url;
    $("#v-dl").href = url + "?dl=1";
    var t = TL.fileTime(f);
    $("#vmeta").textContent = f + (t ? " · " + t.toLocaleString() : "") + " · " + (i + 1) + "/" + g.files.length;
    $("#viewer").classList.add("on");
  }
  $("#v-close").addEventListener("click", function () { $("#viewer").classList.remove("on"); $("#vimg").removeAttribute("src"); });
  $("#v-prev").addEventListener("click", function () { view(state.gallery.i - 1); });
  $("#v-next").addEventListener("click", function () { view(state.gallery.i + 1); });

  /* ---------------------------------------------------------------- start */
  var params = new URLSearchParams(location.search);
  refresh().then(function (st) {
    if (st && !st.setup_done && !st.enabled && !params.has("nosetup")) { location.replace("/setup"); return; }
    var h = location.hash.replace("#", "");
    if (["live", "status", "settings", "gallery"].indexOf(h) >= 0) { showTab(h); }
  });
  setInterval(function () { if (!document.hidden) { refresh(); } }, 5000);
})();
