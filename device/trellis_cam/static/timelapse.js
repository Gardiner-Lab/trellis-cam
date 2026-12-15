/* Trellis Cam: timelapse videos card (timelapse.py). Fills #tl-card on the camera page's gallery:
 * the experiment's full-frame and per-pot MP4s with download links, and "Build videos now". */
(function () {
  "use strict";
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
  function render(el, st) {
    var vids = st.videos || [], byExp = {};
    vids.forEach(function (v) { (byExp[v.experiment] = byExp[v.experiment] || []).push(v); });
    var last = st.last || {};
    var info = st.running ? "Building…" :
      (last.error ? "Last build failed: " + last.error :
        (last.finished_utc ? "Last build " + last.finished_utc + " (" + (last.built || 0) + " day segments encoded, " + (last.seconds || 0) + " s)." : ""));
    var html = "<h2>Timelapse videos</h2>" +
      "<p class='small muted'>" + (st.enabled ? "Built every night at " + esc(st.schedule || "–") + "." : "Nightly build is off (timelapse.enabled).") +
      (st.ffmpeg ? "" : " ffmpeg is not installed.") + " " + esc(info) + "</p>";
    Object.keys(byExp).sort().reverse().forEach(function (k) {
      html += "<h3>" + esc(k) + "</h3><ul class='days'>" + byExp[k].map(function (v) {
        var label = v.kind === "full" ? "Full frame" : "Pot " + v.pot_id;
        return "<li><span class='grow'>" + esc(label) + " <span class='muted small'>· " + v.size_mb + " MB" +
          (v.frames ? " · " + v.frames + " frames" : "") + "</span></span>" +
          "<a class='btn' href='" + esc(v.url) + "' target='_blank' rel='noopener'>Play</a>" +
          "<a class='btn' href='" + esc(v.url) + "' download>Download</a></li>";
      }).join("") + "</ul>";
    });
    if (!vids.length) { html += "<p class='small muted'>No videos yet.</p>"; }
    html += "<button class='btn' type='button' id='tl-build'" + (st.running || !st.ffmpeg ? " disabled" : "") + ">Build videos now</button>";
    el.innerHTML = html;
    el.style.display = "";
    var b = el.querySelector("#tl-build");
    b.addEventListener("click", function () {
      b.disabled = true;
      api("/api/timelapse/build", "POST").then(function () { setTimeout(function () { load(el); }, 2000); })
        .catch(function (e) { b.disabled = false; alert(e.message); });
    });
    if (st.running) { setTimeout(function () { load(el); }, 5000); }
  }
  function load(el) {
    if (!el) { return; }
    api("/api/timelapse").then(function (st) { render(el, st); }).catch(function () { el.style.display = "none"; });
  }
  window.TrellisTimelapse = { load: load };
  document.addEventListener("DOMContentLoaded", function () { load(document.getElementById("tl-card")); });
})();
