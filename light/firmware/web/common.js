/* Trellis-CAM Light: helpers shared by the camera page (app.js) and the setup wizard (setup.js).
 * Offline: no external URLs. Talks to the JSON API of the firmware (or light/tools/mock_server.py). */
(function (root) {
  "use strict";

  function $(sel, el) { return (el || document).querySelector(sel); }
  function $$(sel, el) { return Array.prototype.slice.call((el || document).querySelectorAll(sel)); }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function ic(name) {
    return '<svg class="ic" aria-hidden="true" focusable="false"><use href="/static/icons.svg#i-' + name + '"/></svg>';
  }

  function api(path, opts) {
    opts = opts || {};
    var init = { method: opts.method || "GET", cache: "no-store", headers: {} };
    if (opts.json !== undefined) {
      init.method = opts.method || "POST";
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(opts.json);
    } else if (opts.body !== undefined) {
      init.method = opts.method || "POST";
      init.body = opts.body;
    }
    return fetch(path, init).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        j = j || {};
        j.httpStatus = r.status;
        if (!r.ok && !j.error) { j.error = "HTTP " + r.status; }
        return j;
      });
    });
  }

  function pad(n) { return (n < 10 ? "0" : "") + n; }
  /* "2026-12-16T14:45:00-08:00" -> "14:45" (the camera's local time as written) */
  function hhmmLocal(iso) {
    var m = /T(\d\d):(\d\d)/.exec(iso || "");
    return m ? m[1] + ":" + m[2] : "—";
  }
  function dayLocal(iso) { return (iso || "").slice(0, 10); }
  function fmtLeft(days) {
    if (days == null || isNaN(days)) { return "—"; }
    var h = days * 24;
    if (h < 1) { return "less than 1 h"; }
    if (days < 2) { return "about " + Math.round(h) + " h"; }
    return "about " + Math.round(days) + " days";
  }
  function fmtMB(mb) {
    mb = Number(mb);
    if (!isFinite(mb)) { return "—"; }
    return mb >= 1024 ? (mb / 1024).toFixed(1) + " GB" : Math.round(mb) + " MB";
  }
  function fmtDur(s) {
    s = Math.max(0, Math.round(s));
    if (s < 90) { return s + " s"; }
    if (s < 5400) { return Math.round(s / 60) + " min"; }
    if (s < 172800) { return (s / 3600).toFixed(1) + " h"; }
    return Math.round(s / 86400) + " days";
  }
  function fmtInterval(s) {
    if (s % 3600 === 0) { return s / 3600 + " h"; }
    if (s % 60 === 0) { return s / 60 + " min"; }
    return s + " s";
  }
  /* file name "<id>_YYYYMMDDTHHMMSSZ.jpg" -> Date (UTC) */
  function fileTime(name) {
    var m = /_(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)Z/.exec(name || "");
    return m ? new Date(Date.UTC(+m[1], m[2] - 1, +m[3], +m[4], +m[5], +m[6])) : null;
  }

  /* ---------------------------------------------------------------- time zone
   * The firmware has no time-zone database. The phone's browser knows its zone: probe the UTC
   * offset over this year and express it as a POSIX TZ rule ("STD5DST,M3.2.0/2,M11.1.0/2"), which
   * newlib's tzset() understands, so local dates and active hours follow daylight saving. */
  function posixTZ(year) {
    var y = year || new Date().getFullYear();
    function off(t) { return -new Date(t).getTimezoneOffset(); }  /* minutes east of UTC */
    function fmtOff(m) {                                           /* POSIX: west is positive */
      var s = -m, sign = s < 0 ? "-" : "";
      s = Math.abs(s);
      var h = Math.floor(s / 60), mm = s % 60;
      return sign + h + (mm ? ":" + pad(mm) : "");
    }
    var t0 = Date.UTC(y, 0, 1), jan = off(t0), jul = off(Date.UTC(y, 6, 1));
    if (jan === jul) {
      /* no DST this year: but check the whole year anyway (some zones change elsewhere) */
      var same = true;
      for (var k = 0; k < 12; k++) { if (off(Date.UTC(y, k, 15)) !== jan) { same = false; } }
      if (same) { return "STD" + fmtOff(jan); }
    }
    var trans = [], prev = off(t0);
    for (var d = 1; d <= 367; d++) {
      var t = t0 + d * 864e5, o = off(t);
      if (o !== prev) {
        var lo = t - 864e5, hi = t;
        while (hi - lo > 60000) { var mid = Math.floor((lo + hi) / 2); if (off(mid) === prev) { lo = mid; } else { hi = mid; } }
        var T = Math.ceil(lo / 60000) * 60000;
        if (off(T) === prev) { T = hi; }
        trans.push({ t: T, from: prev, to: o });
        prev = o;
      }
    }
    var std = Math.min(jan, jul), dst = Math.max(jan, jul);
    function rule(tr) {
      var lt = new Date(tr.t + tr.from * 60000);  /* wall clock before the change, read with UTC getters */
      var m = lt.getUTCMonth() + 1, dd = lt.getUTCDate(), wd = lt.getUTCDay();
      var dim = new Date(Date.UTC(lt.getUTCFullYear(), m, 0)).getUTCDate();
      var w = dd + 7 > dim ? 5 : Math.ceil(dd / 7);
      var h = lt.getUTCHours(), mi = lt.getUTCMinutes();
      return "M" + m + "." + w + "." + wd + (h === 2 && !mi ? "" : "/" + h + (mi ? ":" + pad(mi) : ""));
    }
    var start = trans.filter(function (x) { return x.to === dst; })[0];
    var end = trans.filter(function (x) { return x.to === std; })[0];
    if (!start || !end || dst === std) { return "STD" + fmtOff(-new Date().getTimezoneOffset()); }
    return "STD" + fmtOff(std) + "DST" + (dst - std === 60 ? "" : fmtOff(dst)) + "," + rule(start) + "," + rule(end);
  }
  function tzName() {
    try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch (e) { return ""; }
  }

  /* ---------------------------------------------------------------- clock (like the Pi's clock.js)
   * plan(): "auto" when the camera clock is unset / estimated / clearly wrong and the phone is ahead;
   * "ask" for anything else that differs by more than 5 s; "none" when they agree. */
  var TOL = 5;
  function fmtDrift(s) {
    var a = Math.abs(s);
    var t = a < 120 ? Math.round(a) + " s" : a < 7200 ? Math.round(a / 60) + " min" : a < 172800 ? (a / 3600).toFixed(1) + " h" : Math.round(a / 86400) + " days";
    return (s >= 0 ? "+" : "−") + t;
  }
  function clockPlan(st, phoneMs) {
    st = st || {};
    var drift = (phoneMs - st.server_epoch_ms) / 1000;
    var out = { drift: drift, driftText: fmtDrift(drift), action: "none", canSet: !st.time_synced, reason: "" };
    if (isNaN(drift)) { return out; }
    var src = st.time_source;
    if (src === "unset" || src === "estimated") { out.action = drift >= -TOL ? "auto" : "ask"; out.reason = src; return out; }
    if (Math.abs(drift) <= TOL) { out.reason = "agrees"; return out; }
    if (st.time_synced) { out.action = "ask"; out.reason = "ntp"; return out; }
    out.action = "ask";
    out.reason = drift < 0 ? "backwards" : "differs";
    return out;
  }
  /* POST /api/time with the phone's time + zone; interactive: confirm a backward / big step. */
  function setClock(interactive) {
    var body = { epoch_ms: Date.now(), tz_posix: posixTZ(), tz_name: tzName() };
    function round() {
      return api("/api/time", { json: body }).then(function (j) {
        if (j.httpStatus === 409 && j.need_confirm && interactive) {
          var d = fmtDrift(Number(j.drift_seconds) || 0);
          var q = j.need_confirm === "backwards"
            ? "This sets the camera clock BACK (" + d + ") to this phone's time. Photos taken since then may sort out of order. Set it anyway?"
            : "This phone's clock is more than a day ahead (" + d + ") of the camera's clock and its last photo. Is the phone's date and time right?";
          if (!root.confirm(q)) { return { set: false, cancelled: true, reason: "Not changed." }; }
          body["confirm_" + j.need_confirm] = true;
          body.epoch_ms = Date.now();
          return round();
        }
        if (j.httpStatus >= 400) { return { set: false, needConfirm: j.need_confirm || null, reason: j.error || j.reason }; }
        return { set: !!j.set, reason: j.reason || "" };
      });
    }
    return round();
  }

  /* ---------------------------------------------------------------- notices */
  function notice(msg, cls, key, opts) {
    var box = $("#notices");
    if (!box) { return; }
    key = key || "msg";
    var el = box.querySelector('[data-key="' + key + '"]');
    if (!msg) { if (el) { el.remove(); } return; }
    if (!el) { el = document.createElement("div"); el.setAttribute("data-key", key); box.appendChild(el); }
    el.className = "notice " + (cls || "info");
    el.setAttribute("role", cls && cls.indexOf("err") >= 0 ? "alert" : "status");
    el.innerHTML = esc(msg) + (opts && opts.html ? opts.html : "");
    if (opts && opts.timeout) {
      setTimeout(function () { if (el.parentNode) { el.remove(); } }, opts.timeout);
    }
    return el;
  }

  /* live view: MJPEG from port 81; falls back to snapshots (one per second) if the stream will not load */
  function LiveView(img, msgEl) {
    this.img = img; this.msg = msgEl; this.on = false; this.timer = null; this.fallback = false; this.watch = null;
  }
  LiveView.prototype.start = function () {
    var self = this;
    this.stop();
    this.on = true;
    this.fallback = false;
    var got = false;
    function shown() { got = true; if (self.msg) { self.msg.hidden = true; } }
    this.img.onload = shown;  /* not every browser fires load for multipart frames: also poll the size */
    this.poll = setInterval(function () { if (self.img.naturalWidth > 0 && !got) { shown(); } }, 300);
    this.img.onerror = function () { if (self.on && !self.fallback) { self.snapshots(); } };
    var host = location.hostname || "192.168.4.1";
    /* the camera streams on port 81 (its own server task); the desktop mock on its one port */
    var port = location.port && location.port !== "80" ? location.port : 81;
    this.img.src = "http://" + host + ":" + port + "/stream?t=" + Date.now();
    if (this.msg) { this.msg.hidden = false; this.msg.textContent = "Starting live view…"; }
    this.watch = setTimeout(function () { if (self.on && !got && !(self.img.naturalWidth > 0)) { self.snapshots(); } }, 6000);
  };
  LiveView.prototype.snapshots = function () {
    var self = this;
    clearInterval(this.poll);
    this.fallback = true;
    if (this.msg) { this.msg.hidden = false; this.msg.textContent = "Live view busy (someone else is watching?) – showing a picture every second."; }
    function next() {
      if (!self.on) { return; }
      var im = new Image();
      im.onload = function () { if (!self.on) { return; } self.img.src = im.src; if (self.msg) { self.msg.hidden = true; } self.timer = setTimeout(next, 800); };
      im.onerror = function () { self.timer = setTimeout(next, 2000); };
      im.src = "/api/snapshot.jpg?t=" + Date.now();
    }
    this.img.onerror = null;
    this.img.removeAttribute("src");
    next();
  };
  LiveView.prototype.stop = function () {
    this.on = false;
    clearTimeout(this.timer);
    clearTimeout(this.watch);
    clearInterval(this.poll);
    if (this.img) { this.img.onerror = null; this.img.onload = null; this.img.removeAttribute("src"); this.img.src = ""; }
  };

  /* the camera's web address: http://<hostname>.local/ (same rule as tl::hostname_from_id) */
  function hostFromId(id) {
    var h = "";
    String(id || "").toLowerCase().split("").forEach(function (c) {
      if (h.length >= 32) { return; }
      if (!/[a-z0-9]/.test(c)) { c = "-"; }
      if (c === "-" && (!h || h.charAt(h.length - 1) === "-")) { return; }
      h += c;
    });
    h = h.replace(/-+$/, "");
    return h || "trellis-light";
  }
  function localUrl(id) { return "http://" + hostFromId(id) + ".local/"; }
  /* "http://name.local/ (or http://192.168.4.1/)" from /api/status */
  function addrText(st) {
    var w = (st && st.wifi) || {};
    var ip = w.mode === "client" ? w.sta_ip : (w.ap_ip || "192.168.4.1");
    return "http://" + (w.hostname || hostFromId(st && st.camera_id) + ".local") + "/  (or http://" + ip + "/)";
  }

  root.TL = {
    hostFromId: hostFromId, localUrl: localUrl, addrText: addrText,
    $: $, $$: $$, esc: esc, ic: ic, api: api, pad: pad, hhmmLocal: hhmmLocal, dayLocal: dayLocal, fmtLeft: fmtLeft,
    fmtMB: fmtMB, fmtDur: fmtDur, fmtInterval: fmtInterval, fileTime: fileTime, posixTZ: posixTZ, tzName: tzName,
    clockPlan: clockPlan, setClock: setClock, fmtDrift: fmtDrift, notice: notice, LiveView: LiveView
  };
})(typeof window !== "undefined" ? window : this);
