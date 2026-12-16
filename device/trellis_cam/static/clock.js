/* Trellis Cam: the camera clock against this phone's clock (index.html and the setup wizard).
 *
 * TrellisClock.plan(status, phoneMs) decides what to do when the two differ:
 *   "none" - they agree within 5 s (nothing to show but a neutral status row);
 *   "auto" - the camera clock is clearly wrong (year before 2025, or behind its own last photo)
 *            and the phone is ahead: set it without asking (a forward step only);
 *   "ask"  - anything else: show the difference and a "Set camera clock from this phone" button.
 *            Never automatic when the camera is NTP-synced or has a real-time clock, and never
 *            for a backward step. canSet is false when NTP-synced (the camera refuses then).
 * TrellisClock.set(interactive) POSTs /api/time; the server refuses a backward step over 5 s and
 * a jump over a day past the last photo unless confirmed: interactive asks the person, then resends. */
(function (root) {
  "use strict";
  var TOLERANCE_S = 5;

  function lastCaptureMs(st) {
    var lc = st && st.last_capture, t = lc && lc.timestamp_utc ? Date.parse(lc.timestamp_utc) : NaN;
    return isNaN(t) ? null : t;
  }
  function fmtDrift(s) {
    var a = Math.abs(s);
    var t = a < 120 ? Math.round(a) + " s" : a < 7200 ? Math.round(a / 60) + " min" : a < 172800 ? (a / 3600).toFixed(1) + " h" : Math.round(a / 86400) + " days";
    return (s >= 0 ? "+" : "−") + t;
  }
  function plan(st, phoneMs) {
    st = st || {};
    var serverMs = st.server_epoch_ms || Date.parse(st.now_utc);
    var drift = (phoneMs - serverMs) / 1000;   /* > 0: the phone is ahead, the camera clock would step forward */
    var out = { drift: drift, driftText: fmtDrift(drift), action: "none", canSet: !st.time_synced, reason: "" };
    if (isNaN(drift)) { out.action = "none"; out.reason = "unknown"; return out; }
    if (Math.abs(drift) <= TOLERANCE_S) { out.reason = "agrees"; return out; }
    var last = lastCaptureMs(st);
    var wrong = new Date(serverMs).getUTCFullYear() < 2025 || (last != null && serverMs < last);
    if (st.time_synced) { out.action = "ask"; out.reason = "ntp"; return out; }
    if (st.rtc_present) { out.action = "ask"; out.reason = "rtc"; return out; }
    if (drift < 0) { out.action = "ask"; out.reason = "backwards"; return out; }
    out.action = wrong ? "auto" : "ask";
    out.reason = wrong ? "clock_wrong" : "differs";
    return out;
  }

  function post(body) {
    return fetch("/api/time", { method: "POST", cache: "no-store", headers: { "Content-Type": "application/json" },
                                body: JSON.stringify(body) }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) { j = j || {}; j.httpStatus = r.status; return j; });
    });
  }
  /* -> Promise<{set, reason, needConfirm?, cancelled?}>; rejects only on network errors. */
  function set(interactive, ask) {
    ask = ask || function (q) { return root.confirm(q); };
    var body = { epoch_ms: Date.now() };
    function round() {
      return post(body).then(function (j) {
        if (j.httpStatus === 409 && j.need_confirm && interactive) {
          var d = fmtDrift(Number(j.drift_seconds) || 0);
          var q = j.need_confirm === "backwards"
            ? "This sets the camera clock BACK (" + d + ") to this phone's time. Photos taken since then may sort out of order. Set it anyway?"
            : "This phone's clock is more than a day ahead (" + d + ") of the camera's clock and its last photo. Is the phone's date and time right?";
          if (!ask(q)) { return { set: false, cancelled: true, reason: "Not changed." }; }
          body["confirm_" + j.need_confirm] = true;
          body.epoch_ms = Date.now();
          return round();
        }
        if (j.httpStatus >= 400) {
          return { set: false, needConfirm: j.need_confirm || null, reason: j.error || j.reason || ("HTTP " + j.httpStatus) };
        }
        return { set: !!j.set, reason: j.reason || "" };
      });
    }
    return round();
  }

  root.TrellisClock = { plan: plan, set: set, fmtDrift: fmtDrift, TOLERANCE_S: TOLERANCE_S };
})(typeof window !== "undefined" ? window : this);
