/* Trellis top bar: the drop-down menu of pages ("Analysis ▾") and the current-page mark.
 *
 * Works on any page that loads /static/style.css and this script, including add-on pages, with
 * this markup inside <header class="topbar"> (menus added later by a script work too: the
 * behaviour is attached to the document, not to each menu):
 *
 *   <nav class="top-nav" aria-label="Pages">
 *     <a class="nav-link" href="/calib/">Calibration</a>
 *     <div class="nav-menu">
 *       <button type="button" class="nav-link nav-menu-btn" aria-expanded="false" aria-controls="navMenu">Analysis</button>
 *       <div class="nav-menu-list" id="navMenu" hidden>
 *         <a href="/models/pots/" title="...">Crop pots</a> ...
 *       </div>
 *     </div>
 *   </nav>
 *
 * Keyboard: Enter, Space or Arrow Down on the button opens the menu on its first item (Arrow Up:
 * last item); Arrow Up/Down, Home and End move; Escape closes and returns focus to the button;
 * Tab out of the menu or a click outside closes it. Links whose path is the page's own get
 * aria-current="page", and a menu holding one is marked too.
 */
(function () {
  "use strict";
  if (window.TrellisTopNav) return;

  const items = (menu) => Array.from(menu.querySelectorAll(".nav-menu-list a[href]"));
  const button = (menu) => menu.querySelector(".nav-menu-btn");
  const list = (menu) => menu.querySelector(".nav-menu-list");

  function open(menu, focus) {
    for (const m of document.querySelectorAll(".nav-menu.open")) if (m !== menu) close(m);
    menu.classList.add("open");
    button(menu).setAttribute("aria-expanded", "true");
    list(menu).hidden = false;
    const all = items(menu);
    if (focus === "first" && all.length) all[0].focus();
    else if (focus === "last" && all.length) all[all.length - 1].focus();
  }
  function close(menu, refocus) {
    if (!menu.classList.contains("open")) return;
    menu.classList.remove("open");
    button(menu).setAttribute("aria-expanded", "false");
    list(menu).hidden = true;
    if (refocus) button(menu).focus();
  }

  document.addEventListener("click", (e) => {
    const btn = e.target.closest && e.target.closest(".nav-menu-btn");
    if (btn) {
      const menu = btn.closest(".nav-menu");
      if (menu.classList.contains("open")) close(menu);
      else open(menu, e.detail === 0 ? "first" : null);   // detail 0: Enter or Space, not a mouse click
      return;
    }
    for (const m of document.querySelectorAll(".nav-menu.open")) {
      if (!m.contains(e.target)) close(m);
      else if (e.target.closest("a[href]")) close(m);
    }
  });

  document.addEventListener("keydown", (e) => {
    const menu = e.target.closest && e.target.closest(".nav-menu");
    if (!menu) return;
    const all = items(menu);
    const onButton = e.target === button(menu);
    if (onButton) {
      if (e.key === "ArrowDown") { e.preventDefault(); open(menu, "first"); }
      else if (e.key === "ArrowUp") { e.preventDefault(); open(menu, "last"); }
      else if (e.key === "Escape") close(menu, true);
      return;
    }
    const k = all.indexOf(e.target);
    if (k < 0) return;
    let next = null;
    if (e.key === "ArrowDown") next = (k + 1) % all.length;
    else if (e.key === "ArrowUp") next = (k - 1 + all.length) % all.length;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = all.length - 1;
    else if (e.key === "Escape") { e.preventDefault(); close(menu, true); return; }
    else if (e.key === " ") { e.preventDefault(); e.target.click(); return; }   // Space follows the link, like Enter
    if (next != null) { e.preventDefault(); all[next].focus(); }
  });

  document.addEventListener("focusout", (e) => {
    const menu = e.target.closest && e.target.closest(".nav-menu.open");
    if (menu && e.relatedTarget && !menu.contains(e.relatedTarget)) close(menu);
  });

  function samePage(a) {
    try {
      const u = new URL(a.getAttribute("href"), location.href);
      return u.origin === location.origin && u.pathname === location.pathname && u.pathname !== "/";
    } catch (err) { return false; }
  }
  function markCurrent(root) {
    for (const a of (root || document).querySelectorAll(".top-nav a[href]")) {
      if (samePage(a)) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
    }
    for (const m of (root || document).querySelectorAll(".nav-menu")) {
      m.classList.toggle("has-current", !!m.querySelector(".nav-menu-list a[aria-current]"));
    }
  }

  window.TrellisTopNav = { open, close, markCurrent };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => markCurrent());
  else markCurrent();
})();
