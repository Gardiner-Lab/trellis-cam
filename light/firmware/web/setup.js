/* Trellis-CAM Light setup wizard: 1 clock, 2 name, 3 storage, 4 framing, 5 focus, 6 exposure, 7 schedule, 8 start.
 * Each step's result goes into setup_report.json on the microSD card when photos start. */
(function () {
  "use strict";
  var $ = TL.$, esc = TL.esc, api = TL.api;
  var STEPS = ["Clock", "Camera name", "Storage", "Framing", "Focus", "Exposure", "Schedule", "Start"];
  var cur = 0, st = null, cfg = null, live = null, timers = [];
  var report = { started_utc: new Date().toISOString().slice(0, 19) + "Z", steps: {} };
  var checkEl = $("#check");

  function check(cls, html) { checkEl.className = "check" + (cls ? " " + cls : ""); checkEl.innerHTML = html || ""; }
  function stopAll() {
    timers.forEach(function (t) { clearInterval(t); clearTimeout(t); });
    timers = [];
    if (live) { live.stop(); live = null; }
  }
  function loadState() {
    return Promise.all([api("/api/status"), api("/api/config")]).then(function (r) { st = r[0]; cfg = r[1]; });
  }
  function frameHTML(withGrid) {
    return '<div class="frame"><img id="w-live" alt="Live view"><div class="grid' + (withGrid ? " on" : "") + '"></div><div class="msg" id="w-msg">Starting live view…</div></div>';
  }
  function startLive() {
    live = new TL.LiveView($("#w-live"), $("#w-msg"));
    live.start();
  }
  function setNav(nextLabel, nextEnabled, skippable) {
    $("#back").disabled = cur === 0;
    $("#skip").hidden = !skippable;
    $("#next").textContent = nextLabel || "Next";
    $("#next").disabled = nextEnabled === false;
  }

  /* ---------------------------------------------------------------- steps */
  var steps = [];

  // 1 clock
  steps.push({
    render: function (el) {
      el.innerHTML = "<h2>The camera clock</h2><p class=\"lead\">The Light has no clock battery. It takes the time and time zone from this phone, so photos get the right names and dates.</p><dl class=\"kv\" id=\"clk\"></dl>";
      function show() {
        api("/api/status").then(function (s) {
          st = s;
          var p = TL.clockPlan(s, Date.now());
          $("#clk").innerHTML = "<dt>Camera</dt><dd>" + esc((s.now_local || "").replace("T", " ").slice(0, 19)) + " (" + esc(s.time_source) + ")</dd>" +
            "<dt>This phone</dt><dd>" + esc(new Date().toLocaleString()) + "</dd><dt>Time zone</dt><dd>" + esc(TL.tzName() || TL.posixTZ()) + "</dd>" +
            "<dt>Difference</dt><dd>" + esc(p.driftText) + "</dd>";
          var ok = s.time_usable && Math.abs(p.drift) <= 5 && s.tz_posix === TL.posixTZ();
          check(ok ? "ok" : "info", ok ? "✓ The camera clock agrees with this phone." : "Tap <b>Set clock</b> to copy this phone's time and time zone to the camera.");
          setNav(ok ? "Next" : "Set clock", true, false);
          report.steps.clock = { drift_seconds: Math.round(p.drift * 10) / 10, time_source: s.time_source, tz: TL.tzName(), tz_posix: TL.posixTZ() };
        });
      }
      show();
      this.show = show;
    },
    next: function () {
      var self = this;
      if ($("#next").textContent === "Next") { return Promise.resolve(true); }
      return TL.setClock(true).then(function (r) {
        check(r.set ? "ok" : "warn", esc(r.reason || ""));
        self.show();
        return false;
      });
    }
  });

  // 2 name
  steps.push({
    render: function (el) {
      el.innerHTML = "<h2>Camera name</h2><p class=\"lead\">Photo files and the folder on the card are named after the camera, e.g. <code>" + esc(cfg.camera_id) + "_20261217T080000Z.jpg</code>. Give each camera its own name.</p>" +
        '<div class="f"><label for="w-id">Camera name</label><input id="w-id" type="text" maxlength="32" autocapitalize="off" spellcheck="false" value="' + esc(cfg.camera_id) + '"></div>' +
        '<label class="chk"><input type="checkbox" id="w-rename"> <span>Rename the hotspot too (your phone must then rejoin it)</span></label>' +
        '<p class="hint">Hotspot now: <b>' + esc(st.wifi.ap_ssid) + "</b>. Without the tick it keeps this name.</p>" +
        '<p class="hint">Camera page: <b id="w-addr"></b> (or http://192.168.4.1/)</p>';
      var addr = function () { $("#w-addr").textContent = TL.localUrl($("#w-id").value.trim() || cfg.camera_id); };
      $("#w-id").addEventListener("input", addr);
      addr();
      check("", "");
      setNav("Next", true, true);
    },
    next: function () {
      var id = $("#w-id").value.trim();
      if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$/.test(id)) { check("warn", "1–32 letters, digits, . _ - (start with a letter or digit)."); return Promise.resolve(false); }
      report.steps.name = { camera_id: id };
      if (id === cfg.camera_id) { return Promise.resolve(true); }
      var patch = { camera_id: id };
      var rename = $("#w-rename").checked;
      if (!rename && !cfg.network.ap_ssid) { patch.network = { ap_ssid: st.wifi.ap_ssid }; }
      if (rename) { patch.network = { ap_ssid: "" }; }
      return api("/api/config", { json: patch }).then(function (j) {
        if (!j.ok) { check("warn", esc(j.error)); return false; }
        cfg = j.config;
        if (rename) { TL.notice("The hotspot is now called " + id + ". Rejoin it, then open " + TL.localUrl(id) + " (or http://192.168.4.1/).", "warn", "msg"); }
        else if (/\.local$/i.test(location.hostname)) { TL.notice("The camera page is now at " + TL.localUrl(id) + " (or http://192.168.4.1/).", "info", "msg"); }
        if (/\.local$/i.test(location.hostname) && TL.hostFromId(id) + ".local" !== location.hostname.toLowerCase()) {
          setTimeout(function () { location.href = TL.localUrl(id) + "setup?step=3"; }, rename ? 15000 : 5000);
        }
        return true;
      });
    }
  });

  // 3 storage
  steps.push({
    render: function (el) {
      el.innerHTML = "<h2>microSD card</h2><p class=\"lead\">Photos are saved on the microSD card (FAT32, up to 32 GB is simplest). Insert it with the camera switched off.</p><dl class=\"kv\" id=\"sd\"></dl>" +
        '<div class="row" style="margin-top:.6rem"><button class="btn" type="button" id="sd-test">Test the card again</button></div>';
      var run = function () {
        check("info", '<span class="spin"></span>Testing the card…');
        api("/api/storage/test", { method: "POST" }).then(function (j) {
          return api("/api/status").then(function (s) {
            st = s;
            var es = s.estimate || {};
            $("#sd").innerHTML = j.mounted ? "<dt>Card</dt><dd>" + esc(j.card) + ", " + TL.fmtMB(j.total_mb) + "</dd><dt>Free</dt><dd>" + TL.fmtMB(j.free_mb) + "</dd>" +
              "<dt>Lasts</dt><dd>" + TL.fmtLeft(es.days_remaining) + " at the current schedule</dd>" : "<dt>Card</dt><dd class=\"bad\">" + esc(j.message) + "</dd>";
            check(j.ok ? "ok" : "warn", j.ok ? "✓ " + esc(j.message) : "✗ " + esc(j.message) + ". Photos cannot start without a working card.");
            report.steps.storage = { ok: j.ok, message: j.message, card: j.card, total_mb: j.total_mb, free_mb: j.free_mb };
          });
        });
      };
      $("#sd-test").addEventListener("click", run);
      run();
      setNav("Next", true, true);
    }
  });

  // 4 framing
  steps.push({
    render: function (el) {
      el.innerHTML = "<h2>Framing</h2><p class=\"lead\">Point the camera at the plants. Use the grid to centre the tray.</p>" + frameHTML(true) +
        '<label class="chk"><input type="checkbox" id="w-vflip"' + (cfg.camera.vflip ? " checked" : "") + '> <span>Flip upside down</span></label>' +
        '<label class="chk"><input type="checkbox" id="w-hm"' + (cfg.camera.hmirror ? " checked" : "") + '> <span>Mirror left–right</span></label>';
      startLive();
      ["#w-vflip", "#w-hm"].forEach(function (id) {
        $(id).addEventListener("change", function () {
          api("/api/config", { json: { camera: { vflip: $("#w-vflip").checked, hmirror: $("#w-hm").checked } } }).then(function (j) { if (j.ok) { cfg = j.config; } });
        });
      });
      check("", "");
      setNav("Next", true, true);
    },
    next: function () { report.steps.framing = { vflip: cfg.camera.vflip, hmirror: cfg.camera.hmirror }; return Promise.resolve(true); }
  });

  // 5 focus
  steps.push({
    render: function (el) {
      el.innerHTML = "<h2>Focus</h2><p class=\"lead\">The lens is focused by hand: <b>turn the lens slowly</b> (a quarter turn at a time) and <b>stop where the bar is highest</b>. The brown mark is the best so far.</p>" +
        frameHTML(false) +
        '<div class="center"><div class="focus-num" id="f-num">—</div><div class="focus-best" id="f-best">best so far: —</div></div>' +
        '<div class="meter tall" aria-hidden="true"><div class="fill" id="f-fill" style="width:0"></div><div class="best" id="f-mark" style="left:0"></div></div>' +
        '<div class="row"><button class="btn" type="button" id="f-reset">Start again</button></div>' +
        '<details class="help"><summary>Tips</summary><ul class="small"><li>New modules have a drop of glue on the lens thread: hold the board, break it carefully with small pliers or the lens tool.</li>' +
        "<li>Put something with fine detail (a plant label, text) at the plants' height under the camera.</li><li>The score compares the same scene only; it changes with light.</li></ul></details>";
      startLive();
      var best = 0, scale = 1;
      function poll() {
        api("/api/focus").then(function (j) {
          if (!j.ok) { return; }
          var s = Number(j.score);
          if (s > best) { best = s; }
          scale = Math.max(scale, best * 1.15);
          $("#f-num").textContent = Math.round(s);
          $("#f-best").textContent = "best so far: " + Math.round(best);
          var pct = Math.min(100, 100 * s / scale), bp = Math.min(100, 100 * best / scale);
          var fill = $("#f-fill");
          fill.style.width = pct + "%";
          fill.className = "fill " + (s >= best * 0.95 ? "good" : s >= best * 0.8 ? "mid" : "low");
          $("#f-mark").style.left = bp + "%";
          check(j.warning ? "warn" : (s >= best * 0.95 && best > 0 ? "ok" : "info"),
            j.warning ? esc(j.warning) : (s >= best * 0.95 && best > 0 ? "✓ At (or very near) the sharpest point – stop here." : "Keep turning slowly; come back if the number drops."));
          report.steps.focus = { best_score: Math.round(best * 10) / 10, last_score: Math.round(s * 10) / 10, brightness: Number(j.brightness) };
        });
      }
      timers.push(setInterval(poll, 350));
      $("#f-reset").addEventListener("click", function () { best = 0; scale = 1; });
      setNav("Next", true, true);
    }
  });

  // 6 exposure
  steps.push({
    render: function (el) {
      el.innerHTML = "<h2>Exposure &amp; colour</h2><p class=\"lead\">With the grow lights at their normal level, the camera adjusts brightness and colour by itself. Check the picture, then keep <b>Automatic</b> or <b>Lock</b> the current values (best when the light never changes).</p>" +
        frameHTML(false) + '<dl class="kv" id="e-kv"></dl>' +
        '<div class="row" style="margin-top:.5rem"><button class="btn" type="button" id="e-lock">Lock now</button><button class="btn" type="button" id="e-auto">Automatic</button></div>';
      startLive();
      function poll() {
        api("/api/focus").then(function (j) {
          if (!j.ok) { return; }
          $("#e-kv").innerHTML = "<dt>Brightness</dt><dd>" + j.brightness + " / 255</dd><dt>Too bright</dt><dd>" + j.clipped_high_pct + " % of pixels</dd><dt>Black</dt><dd>" + j.clipped_low_pct + " % of pixels</dd><dt>Mode</dt><dd>" + (cfg.camera.aec ? "automatic" : "locked") + "</dd>";
          check(j.warning ? "warn" : "ok", j.warning ? esc(j.warning) : "✓ Exposure looks fine.");
          report.steps.exposure = { brightness: Number(j.brightness), clipped_high_pct: Number(j.clipped_high_pct), clipped_low_pct: Number(j.clipped_low_pct), locked: !cfg.camera.aec };
        });
      }
      timers.push(setInterval(poll, 1500));
      poll();
      $("#e-lock").addEventListener("click", function () {
        api("/api/camera/lock", { json: { lock: true } }).then(function (j) { if (j.ok) { cfg.camera.aec = false; TL.notice("Locked: exposure " + j.aec_value + ", gain " + j.agc_gain + ".", "ok", "msg", { timeout: 5000 }); } });
      });
      $("#e-auto").addEventListener("click", function () {
        api("/api/camera/lock", { json: { lock: false } }).then(function (j) { if (j.ok) { cfg.camera.aec = true; TL.notice("Automatic exposure and colour.", "ok", "msg", { timeout: 5000 }); } });
      });
      setNav("Next", true, true);
    }
  });

  // 7 schedule
  steps.push({
    render: function (el) {
      var s = cfg.schedule;
      var opts = [60, 120, 300, 600, 900, 1800, 3600].map(function (v) { return '<option value="' + v + '"' + (v === s.interval_seconds ? " selected" : "") + ">" + TL.fmtInterval(v) + "</option>"; }).join("");
      el.innerHTML = "<h2>Schedule</h2><p class=\"lead\">How often should the camera take a photo?</p>" +
        '<div class="f"><label for="w-iv">Photo every</label><select id="w-iv">' + opts + "</select></div>" +
        '<label class="chk"><input type="checkbox" id="w-ah"' + (s.active_hours ? " checked" : "") + "> <span>Only during active hours (e.g. while the lights are on)</span></label>" +
        '<div class="two" id="w-ah-box"' + (s.active_hours ? "" : " hidden") + '><div class="f"><label for="w-a1">From</label><input type="time" id="w-a1" value="' + (s.active_hours ? s.active_hours[0] : "06:00") + '"></div>' +
        '<div class="f"><label for="w-a2">Until</label><input type="time" id="w-a2" value="' + (s.active_hours ? s.active_hours[1] : "22:00") + '"></div></div>' +
        '<label class="chk"><input type="checkbox" id="w-dark"' + (s.skip_dark.enabled ? " checked" : "") + "> <span>Skip photos in the dark</span></label>" +
        '<p class="small muted" id="w-est"></p>';
      if (!$("#w-iv").value) { $("#w-iv").value = "600"; }
      function est() {
        var iv = +$("#w-iv").value, frac = 1;
        if ($("#w-ah").checked) {
          var a = $("#w-a1").value.split(":"), b = $("#w-a2").value.split(":");
          var m = ((+b[0] * 60 + +b[1]) - (+a[0] * 60 + +a[1]) + 1440) % 1440;
          frac = m ? m / 1440 : 1;
        }
        var shots = 86400 * frac / iv, kb = (st.estimate && st.estimate.photo_kb) || 230, mb = shots * (kb + 26) / 1000;
        var free = st.sd && st.sd.mounted ? Number(st.sd.free_mb) - 20 : null;
        $("#w-est").textContent = Math.round(shots) + " photos a day (~" + Math.round(mb) + " MB)" + (free != null ? "; the card lasts " + TL.fmtLeft(free / mb) + "." : ".");
      }
      ["#w-iv", "#w-ah", "#w-a1", "#w-a2"].forEach(function (id) { $(id).addEventListener("change", est); });
      $("#w-ah").addEventListener("change", function () { $("#w-ah-box").hidden = !this.checked; });
      est();
      check("", "");
      setNav("Next", true, false);
    },
    next: function () {
      var sch = { interval_seconds: +$("#w-iv").value, active_hours: $("#w-ah").checked ? [$("#w-a1").value, $("#w-a2").value] : null,
                  skip_dark: { enabled: $("#w-dark").checked } };
      report.steps.schedule = sch;
      return api("/api/config", { json: { schedule: sch } }).then(function (j) {
        if (!j.ok) { check("warn", esc(j.error)); return false; }
        cfg = j.config;
        return true;
      });
    }
  });

  // 8 start
  steps.push({
    render: function (el) {
      el.innerHTML = "<h2>Start photos</h2><ul class=\"cl\" id=\"sum\"><li>Checking…</li></ul><p class=\"hint\">You can pause photos any time on the camera page. The setup report is saved on the card as <code>setup_report.json</code>.</p>";
      api("/api/status").then(function (s) {
        st = s;
        var rows = [
          [s.time_usable, "Clock: " + (s.now_local || "").replace("T", " ").slice(0, 16) + " (" + s.time_source + ")"],
          [s.sd && s.sd.mounted && !s.sd.full, "microSD card: " + (s.sd && s.sd.mounted ? TL.fmtMB(s.sd.free_mb) + " free, lasts " + TL.fmtLeft(s.estimate.days_remaining) : (s.sd.error || "missing"))],
          [s.camera && s.camera.ok, "Camera: " + (s.camera.ok ? s.camera.sensor : s.camera.error)],
          [true, "Camera page: " + TL.addrText(s)],
          [true, "Photo every " + TL.fmtInterval(s.interval_seconds) + (s.active_hours ? ", " + s.active_hours[0] + "–" + s.active_hours[1] : ", all day")],
          [!!(report.steps.focus && report.steps.focus.best_score), "Focus checked" + (report.steps.focus ? " (best score " + Math.round(report.steps.focus.best_score) + ")" : " – skipped")]
        ];
        $("#sum").innerHTML = rows.map(function (r) { return '<li><span class="i ' + (r[0] ? "ok" : "warn") + '">' + (r[0] ? "✓" : "!") + "</span><span>" + esc(r[1]) + "</span></li>"; }).join("");
        var blk = s.blocker;
        check(blk ? "warn" : "ok", blk ? "Photos cannot start yet: " + esc(blk) : "✓ Ready.");
        setNav(blk ? "Finish without starting" : "Start photos", true, false);
      });
    },
    next: function () {
      report.finished_utc = new Date().toISOString().slice(0, 19) + "Z";
      var start = $("#next").textContent === "Start photos";
      return (start ? api("/api/schedule", { json: { enabled: true } }) : Promise.resolve({ ok: true })).then(function (j) {
        if (!j.ok) { check("warn", esc(j.error)); return false; }
        report.started_photos = start;
        return api("/api/setup/report", { json: report }).then(function () { location.href = "/?nosetup=1#status"; return false; });
      });
    }
  });

  /* ---------------------------------------------------------------- navigation */
  function go(i) {
    stopAll();
    cur = Math.max(0, Math.min(steps.length - 1, i));
    var pct = 100 * (cur + 1) / steps.length;
    $("#prog-bar").style.width = pct + "%";
    $("#prog").setAttribute("aria-valuenow", String(cur + 1));
    $("#prog-text").textContent = "Step " + (cur + 1) + " of " + steps.length + ": " + STEPS[cur];
    check("", "");
    steps[cur].render($("#step"));
    try { sessionStorage.setItem("tl-step", String(cur)); } catch (e) { /* */ }
  }
  $("#back").addEventListener("click", function () { go(cur - 1); });
  $("#skip").addEventListener("click", function () { go(cur + 1); });
  $("#next").addEventListener("click", function () {
    var b = this;
    b.disabled = true;
    var p = steps[cur].next ? steps[cur].next() : Promise.resolve(true);
    p.then(function (ok) { b.disabled = false; if (ok) { go(cur + 1); } }).catch(function () { b.disabled = false; check("warn", "Cannot reach the camera."); });
  });
  /* the phone locked / another app: stop the live view and polling; re-open the step when back */
  document.addEventListener("visibilitychange", function () { if (document.hidden) { stopAll(); } else if (st) { go(cur); } });
  loadState().then(function () {
    var params = new URLSearchParams(location.search), s = parseInt(params.get("step") || "", 10);
    var saved = 0;
    try { saved = parseInt(sessionStorage.getItem("tl-step") || "0", 10) || 0; } catch (e) { /* storage blocked */ }
    go(!isNaN(s) ? s - 1 : (saved || 0));
  }).catch(function () { $("#step").innerHTML = '<p class="warnhint">Cannot reach the camera.</p>'; });
})();
