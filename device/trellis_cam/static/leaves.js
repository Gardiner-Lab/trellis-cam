/* Trellis Cam: leaf check card (leaves.py). Fills #leaves-card on the camera page's gallery: the
 * pots whose leaf results look unreliable, each with example crops and the predicted leaf outlines
 * drawn on top, and "Looks right" / "Wrong" buttons. Hidden until leaf results are present. */
(function () {
  "use strict";
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function api(path, method, body, raw) {
    var opts = { method: method || "GET", headers: { "Accept": "application/json" }, cache: "no-store" };
    if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = raw ? body : JSON.stringify(body); }
    return fetch(path, opts).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (!r.ok || j.ok === false) { throw new Error(j.error || ("HTTP " + r.status)); }
        return j;
      });
    });
  }
  function outline(pts) {
    var s = [];
    for (var i = 0; i + 1 < pts.length; i += 2) { s.push((pts[i] * 100).toFixed(2) + "," + (pts[i + 1] * 100).toFixed(2)); }
    return "<polygon points='" + s.join(" ") + "' fill='none' stroke='#ff3df2' stroke-width='0.9' vector-effect='non-scaling-stroke' style='stroke-width:1.5px'/>";
  }
  function example(e) {
    var pic = e.has_crop
      ? "<img src='" + esc(e.url) + "' alt='' style='display:block;width:100%;height:100%;object-fit:cover'>"
      : "<div class='small muted' style='padding:.5rem'>crop not on this camera</div>";
    return "<figure style='margin:0;width:9.5rem'>" +
      "<div style='position:relative;width:9.5rem;height:9.5rem;background:#222;border-radius:6px;overflow:hidden'>" + pic +
      "<svg viewBox='0 0 100 100' preserveAspectRatio='none' style='position:absolute;inset:0;width:100%;height:100%'>" +
      e.outlines.map(outline).join("") + "</svg></div>" +
      "<figcaption class='small muted'>" + e.leaves + (e.leaves === 1 ? " leaf" : " leaves") + " found</figcaption></figure>";
  }
  function pot(p) {
    var rv = p.review ? p.review.status : "";
    var state = rv === "ok" ? "<span class='small'>Checked: looks right</span>" :
      (rv === "wrong" ? "<span class='small'>Checked: wrong, do not trust this pot's leaf numbers</span>" : "");
    return "<div class='leaf-pot' data-pot='" + esc(p.pot) + "' style='border-top:1px solid rgba(128,128,128,.3);padding:.6rem 0'>" +
      "<div class='row'><b class='grow'>Pot " + esc(p.pot) + "</b>" + state + "</div>" +
      "<p class='small' style='margin:.2rem 0 .5rem'>" + esc(p.reason_text.join("; ")) +
      " <span class='muted'>(" + p.flagged_crops + " of " + p.crops + " photos)</span></p>" +
      "<div style='display:flex;gap:.5rem;flex-wrap:wrap'>" + p.examples.map(example).join("") + "</div>" +
      "<div class='row' style='margin-top:.5rem;gap:.4rem'>" +
      "<button class='btn" + (rv === "ok" ? " primary" : "") + "' type='button' data-status='ok'>Looks right</button>" +
      "<button class='btn" + (rv === "wrong" ? " primary" : "") + "' type='button' data-status='wrong'>Wrong</button>" +
      (rv ? "<button class='btn' type='button' data-status=''>Undo</button>" : "") + "</div></div>";
  }
  function render(el, st) {
    if (!st.available) { el.style.display = "none"; return; }
    var flagged = st.pots.filter(function (p) { return p.flagged; });
    var fine = st.pots.filter(function (p) { return !p.flagged; });
    var html = "<h2>Leaf check</h2>" +
      "<p class='small muted'>Leaf outlines from " + esc(st.model || "the leaf model") + " on " + st.crops + " pot photos" +
      (st.created_utc ? ", " + esc(st.created_utc) : "") + ". The magenta lines are the leaves it found.</p>";
    if (!flagged.length) {
      html += "<div class='notice ok'>All " + st.n_pots + " pots look consistent. Nothing to check.</div>";
    } else {
      html += "<div class='notice " + (st.n_unchecked ? "warn" : "ok") + "'>" + flagged.length + " of " + st.n_pots +
        " pots need a look" + (st.n_unchecked ? "" : " (all checked)") + ".</div>" + flagged.map(pot).join("");
    }
    if (fine.length) {
      html += "<p class='small muted' style='margin-top:.6rem'>No problem seen: " +
        esc(fine.map(function (p) { return p.pot; }).sort().join(", ")) + ".</p>";
    }
    html += "<p class='small muted'>Flags come from simple rules (few leaves compared with the tray, a very small plant, a leaf count that changes between photos). They point at pots to look at; they do not prove an error.</p>";
    el.innerHTML = html;
    el.style.display = "";
    el.querySelectorAll(".leaf-pot button").forEach(function (b) {
      b.addEventListener("click", function () {
        var id = b.closest(".leaf-pot").getAttribute("data-pot");
        b.disabled = true;
        api("/api/leaves/review", "POST", { pot: id, status: b.getAttribute("data-status") || null })
          .then(function () { load(el); }).catch(function (e) { b.disabled = false; alert(e.message); });
      });
    });
  }
  function load(el) {
    if (!el) { return; }
    api("/api/leaves").then(function (st) { render(el, st); }).catch(function () { el.style.display = "none"; });
  }
  window.TrellisLeaves = { load: load };
  document.addEventListener("DOMContentLoaded", function () { load(document.getElementById("leaves-card")); });
})();
