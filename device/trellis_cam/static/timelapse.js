/* Trellis Cam: the "Timelapse video" card in the Gallery (timelapse.py). Fills #tl-card / #tl-body:
 * the experiment's full-frame MP4 (play or download), the last build, and "Build video now".
 * TrellisTimelapse.load() is called when the Gallery tab opens. */
(function () {
  "use strict";
  var timer = null;
  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function api(path, method) {
    return fetch(path, { method: method || "GET", headers: { "Accept": "application/json" }, cache: "no-store" })
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (j) {
          if (!r.ok || j.ok === false) { throw new Error(j.error || ("HTTP " + r.status)); }
          return j;
        });
      });
  }
  function when(iso) {
    var d = iso ? new Date(iso) : null;
    return d && !isNaN(d) ? d.toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "";
  }
  function lastText(st) {
    var last = st.last || {};
    if (st.running) { return "Building the video now (low priority; photos are not delayed)…"; }
    if (last.error) { return "Last build failed: " + last.error; }
    if (last.cancelled) { return "Last build stopped early (USB stick ejected or camera restarted); the next build continues."; }
    if (!last.finished_utc) { return ""; }
    var t = "Last build " + when(last.finished_utc) + ": ";
    t += last.built ? last.built + " day" + (last.built === 1 ? "" : "s") + " encoded" : "nothing new";
    if (last.failed && last.failed.length) { t += ", " + last.failed.length + " failed (" + last.failed[0].error + ")"; }
    return t + ".";
  }
  function render(st) {
    var body = $("tl-body"), card = $("tl-card");
    if (!body || !card) { return; }
    var vids = st.videos || [];
    var html = "<p class='small muted'>" + (st.enabled
      ? "Built every night at " + esc(st.schedule || "–") + " (" + esc(st.full_height) + "p, " + esc(st.fps) + " fps)."
      : "The nightly build is off (Settings → Timelapse video on the camera). You can still build it now.") +
      (st.ffmpeg ? "" : " <b>ffmpeg is not installed on this camera</b> (sudo apt install ffmpeg).") + "</p>";
    var lt = lastText(st);
    if (lt) { html += "<p class='small'>" + esc(lt) + "</p>"; }
    if (vids.length) {
      html += "<ul class='days'>" + vids.map(function (v) {
        return "<li><span class='grow'><b>" + esc(v.experiment) + "</b> <span class='muted small'>· " + esc(v.size_mb) + " MB" +
          (v.frames ? " · " + esc(v.frames) + " frames" : "") + (v.segments ? " · " + esc(v.segments) + " days" : "") + "</span></span>" +
          "<a class='btn' href='" + esc(v.url) + "' target='_blank' rel='noopener'>Play</a>" +
          "<a class='btn' href='" + esc(v.url) + "?dl=1' download>Download</a></li>";
      }).join("") + "</ul>";
    } else {
      html += "<p class='small muted'>No video yet.</p>";
    }
    html += "<div class='row' style='margin-top:.6rem'><button class='btn' type='button' id='tl-build'" +
      (st.running || !st.ffmpeg ? " disabled" : "") + ">Build video now</button><span class='small' id='tl-msg' role='status' aria-live='polite'></span></div>" +
      "<p class='hint'>Only days with new photos are encoded. Each day's piece is also in that day's ZIP (timelapse/).</p>";
    body.innerHTML = html;
    card.style.display = "";
    $("tl-build").addEventListener("click", function () {
      var b = $("tl-build");
      b.disabled = true;
      api("/api/timelapse/build", "POST").then(function () { schedule(2000); })
        .catch(function (e) { b.disabled = false; $("tl-msg").textContent = e.message; });
    });
    if (st.running) { schedule(5000); }
  }
  function schedule(ms) {
    if (timer) { clearTimeout(timer); }
    timer = setTimeout(function () { timer = null; load(); }, ms);
  }
  function load() {
    api("/api/timelapse").then(render).catch(function () {
      var card = $("tl-card");
      if (card) { card.style.display = "none"; }
    });
  }
  window.TrellisTimelapse = { load: load };
})();
