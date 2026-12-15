/* Trellis Cam: "Detect pots" (optional on-device pot identification, pots.py).
 * TrellisPots.mount(el) renders into el: Detect pots (on the last photo) -> overlay with ids ->
 * "Use as reference layout". Uses the page's CSS classes (.btn, .notice, .thumb, .small). */
(function () {
  "use strict";
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function api(path, method, body) {
    var opts = { method: method || "GET", headers: { "Accept": "application/json" }, cache: "no-store" };
    if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
    return fetch(path, opts).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (!r.ok || j.ok === false) { throw new Error(j.error || ("HTTP " + r.status)); }
        return j;
      });
    });
  }
  function refText(ref) {
    return ref ? "Reference layout: " + ref.n + " pots (" + (ref.created_utc || "") + ")." : "No reference layout saved yet.";
  }
  function mount(el) {
    if (!el) { return; }
    api("/api/pots").then(function (st) {
      el.innerHTML = "<h3>Pot identification (optional)</h3>" +
        "<p class='small muted' id='pots-st'>" + esc(refText(st.reference)) +
        (st.enabled ? "" : " Per-photo detection is off (pots.enabled in the config).") + "</p>" +
        "<button class='btn' type='button' id='pots-detect'>Detect pots on the last photo</button>" +
        "<div id='pots-res'></div>";
      var res = el.querySelector("#pots-res");
      el.querySelector("#pots-detect").addEventListener("click", function () {
        var b = this; b.disabled = true; res.innerHTML = "<p class='small'>Detecting…</p>";
        api("/api/pots/detect", "POST", {}).then(function (r) {
          var cmp = r.compare ? " Compared with the saved layout: " + r.compare.matched + " matched, " +
            (r.compare.missing.length ? "missing " + r.compare.missing.join(", ") : "none missing") + ", " + r.compare.extra + " extra." : "";
          res.innerHTML = "<img class='thumb' alt='Last photo with numbered pot boxes' src='" + esc(r.overlay_url) + "'>" +
            "<p class='small'>Found " + r.n + " pots (" + esc(r.backend) + ", " + r.inference_ms + " ms)." + esc(cmp) + "</p>" +
            (r.n ? "<button class='btn primary' type='button' id='pots-accept'>Use as reference layout</button>" : "");
          var a = res.querySelector("#pots-accept");
          if (a) {
            a.addEventListener("click", function () {
              if (r.has_reference && !confirm("Replace the saved reference layout? Pot ids are re-numbered.")) { return; }
              a.disabled = true;
              api("/api/pots/reference", "POST", { token: r.token }).then(function (x) {
                el.querySelector("#pots-st").textContent = refText(x.reference);
                res.insertAdjacentHTML("beforeend", "<div class='notice ok'>Saved: " + x.reference.n + " pots, ids " + esc(x.reference.ids.join(", ")) + ".</div>");
              }).catch(function (e) { a.disabled = false; res.insertAdjacentHTML("beforeend", "<div class='notice err'>" + esc(e.message) + "</div>"); });
            });
          }
        }).catch(function (e) { res.innerHTML = "<div class='notice warn'>" + esc(e.message) + "</div>"; })
          .then(function () { b.disabled = false; });
      });
    }).catch(function () { el.innerHTML = ""; });  /* not available in this build: show nothing */
  }
  window.TrellisPots = { mount: mount };
})();
