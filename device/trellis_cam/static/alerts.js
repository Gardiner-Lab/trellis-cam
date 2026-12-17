/* Trellis Cam - storage alert banner ("USB stick nearly full" / "USB stick full"), shared by the
 * camera page (all tabs), the setup wizard and the calibration wizard.
 *
 * Driven by /api/status -> storage.alerts [{level, code, message, since, ...}] (also the camera's
 * sharpness_drift warning "Pictures getting blurry", with a fix_url link to the wizard's Focus step). The camera page calls
 * TrellisAlerts.render(status) from its own status poll (TrellisAlerts.managed() switches the
 * self-poll off); the other pages poll /api/status here every 15 s.
 *  - warning (amber): can be dismissed for this browser session (per episode: a new episode shows again)
 *  - critical (red): cannot be dismissed; disappears by itself when resolved, then a short green
 *    "resolved" notice is shown once
 *  - the page title gets a "⚠ " prefix while any warning/critical alert is active; the camera page's
 *    USB card gets a red badge
 */
(function () {
  "use strict";
  var KEY = "trellisAlertsDismissed", PREFIX = "⚠ ";
  var TITLES = { usb_full: "USB stick full", all_full: "Storage full", usb_nearly_full: "USB stick nearly full",
    usb_required: "USB stick required", sd_reserve: "SD card full", sd_nearly_full: "SD card nearly full",
    sharpness_drift: "Pictures getting blurry", camera_not_responding: "Camera not responding" };
  var baseTitle = document.title.indexOf(PREFIX) === 0 ? document.title.slice(PREFIX.length) : document.title;
  var shown = {}, managed = false, timer = null;

  function dismissed() { try { return JSON.parse(sessionStorage.getItem(KEY) || "{}") || {}; } catch (e) { return {}; } }
  function saveDismissed(d) { try { sessionStorage.setItem(KEY, JSON.stringify(d)); } catch (e) { /* private mode */ } }

  function css() {
    if (document.getElementById("trellis-alerts-css")) { return; }
    var s = document.createElement("style");
    s.id = "trellis-alerts-css";
    s.textContent = "#trellis-alerts{position:sticky;top:0;z-index:50;margin:0;padding:0}" +
      ".ta{display:flex;gap:.6rem;align-items:flex-start;padding:.65rem .9rem;font:inherit;font-size:.95rem;line-height:1.35;border-bottom:1px solid rgba(0,0,0,.15)}" +
      ".ta .ic{flex:none;width:1.35em;height:1.35em;margin-top:.05em;--ic1:currentColor;--ic2:currentColor}" +
      ".ta b{display:block}.ta .ta-t{flex:1;min-width:0;overflow-wrap:anywhere}" +
      ".ta-critical{background:#b3261e;color:#fff}.ta-warning{background:#f6c343;color:#2b2100}.ta-ok{background:#1e7d32;color:#fff}" +
      ".ta button{flex:none;font:inherit;font-size:.85rem;padding:.3rem .7rem;border-radius:6px;border:1px solid currentColor;background:transparent;color:inherit;min-height:36px}" +
      ".ta a.ta-fix{display:inline-flex;align-items:center;min-height:44px;margin-top:.15rem;font-weight:700;color:inherit}" +
      ".usb-badge{display:inline-block;margin-left:.5rem;padding:.05rem .5rem;border-radius:999px;background:#b3261e;color:#fff;font-size:.75rem;vertical-align:middle}";
    document.head.appendChild(s);
  }

  function box() {
    var b = document.getElementById("trellis-alerts");
    if (!b) {
      css();
      b = document.createElement("div");
      b.id = "trellis-alerts";
      b.setAttribute("aria-live", "assertive");
      var h = document.querySelector("header");
      if (h && h.parentNode) { h.parentNode.insertBefore(b, h.nextSibling); } else { document.body.insertBefore(b, document.body.firstChild); }
    }
    return b;
  }

  function item(level, title, msg, code, since, fix) {
    var el = document.createElement("div");
    el.className = "ta ta-" + level;
    el.setAttribute("role", level === "critical" ? "alert" : "status");
    if (code) { el.setAttribute("data-code", code); }
    /* decorative icon from the sprite (static/icons.svg): alert, or a tick for "resolved" */
    el.innerHTML = "<svg class='ic' aria-hidden='true' focusable='false'><use href='/static/icons.svg?v=" + encodeURIComponent(document.body.getAttribute("data-v") || "") + "#i-" +
      (level === "ok" ? "shield" : "alert") + "'/></svg>";
    var t = document.createElement("div");
    t.className = "ta-t";
    var b = document.createElement("b");
    b.textContent = title;
    var m = document.createElement("span");
    m.textContent = msg;
    t.appendChild(b); t.appendChild(m);
    if (fix && fix.url && /^\/[A-Za-z0-9/?=&_.-]*$/.test(fix.url)) {   /* e.g. sharpness_drift: "Re-run Focus in the setup wizard" */
      var br = document.createElement("br"), a = document.createElement("a");
      a.className = "ta-fix"; a.href = fix.url; a.textContent = fix.text || "Fix";
      t.appendChild(br); t.appendChild(a);
    }
    el.appendChild(t);
    if (level === "warning" && code) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = "Dismiss";
      btn.addEventListener("click", function () {
        var d = dismissed(); d[code] = since || "1"; saveDismissed(d);
        if (el.parentNode) { el.parentNode.removeChild(el); }
      });
      el.appendChild(btn);
    }
    return el;
  }

  function badge(on, text) {
    var card = document.getElementById("usb-card");
    if (!card) { return; }
    var bd = document.getElementById("usb-badge");
    if (!bd) {
      var h = card.querySelector("h2");
      if (!h) { return; }
      bd = document.createElement("span"); bd.id = "usb-badge"; bd.className = "usb-badge"; h.appendChild(bd);
    }
    bd.style.display = on ? "" : "none";
    bd.textContent = text || "";
  }

  function render(status) {
    var sto = (status && status.storage) || {};
    /* raw_paused is in the API (BLE, diagnose) but the pages already show it as a notice */
    var all = (sto.alerts || []).filter(function (a) { return a && (a.level === "critical" || a.level === "warning") && a.code !== "raw_paused"; });
    var d = dismissed(), b = box(), now = {}, crit = 0, i;
    all.forEach(function (a) { now[a.code] = a; if (a.level === "critical") { crit++; } });
    var resolved = Object.keys(shown).filter(function (c) { return shown[c].level === "critical" && !now[c]; });
    shown = now;
    var keep = b.querySelector(".ta-ok");
    while (b.firstChild) { b.removeChild(b.firstChild); }
    all.sort(function (x, y) { return (x.level === "critical" ? 0 : 1) - (y.level === "critical" ? 0 : 1); });
    for (i = 0; i < all.length; i++) {
      var a = all[i];
      if (a.level === "warning" && d[a.code] && d[a.code] === (a.since || "1")) { continue; }
      b.appendChild(item(a.level, TITLES[a.code] || "Storage", " " + a.message, a.code, a.since,
        a.fix_url ? { url: a.fix_url, text: a.action } : null));
    }
    if (resolved.length) {
      var ok = item("ok", "Resolved", " " + resolved.map(function (c) { return TITLES[c] || c; }).join(", ") +
        ": photos are being saved normally again.", null, null);
      b.appendChild(ok);
      setTimeout(function () { if (ok.parentNode) { ok.parentNode.removeChild(ok); } }, 8000);
    } else if (keep) {
      b.appendChild(keep);
    }
    document.title = (all.length ? PREFIX : "") + baseTitle;
    badge(crit > 0 || all.some(function (a) { return a.code === "usb_nearly_full"; }),
      crit > 0 ? (TITLES[all[0].code] || "Full") : "Nearly full");
  }

  function poll() {
    if (managed) { return; }
    fetch("/api/status", { cache: "no-store" }).then(function (r) { return r.ok ? r.json() : null; })
      .then(function (st) { if (st && !managed) { render(st); } }).catch(function () { /* offline: keep */ });
  }

  /* Time left for people: under 1 h "less than 1 h", under 2 days "about N h", else "about N days"
     (the same rule as capture.fmt_left on the camera and the BLE status). */
  function fmtLeft(days) {
    if (days == null || isNaN(days)) { return "\u2014"; }
    var h = Number(days) * 24;
    return h < 1 ? "less than 1 h" : days < 2 ? "about " + Math.round(h) + " h" : "about " + Number(days).toFixed(0) + " days";
  }

  window.TrellisAlerts = {
    fmtLeft: fmtLeft,
    render: render,
    managed: function () { managed = true; if (timer) { clearInterval(timer); timer = null; } }
  };
  setTimeout(poll, 300);
  timer = setInterval(poll, 15000);
})();
