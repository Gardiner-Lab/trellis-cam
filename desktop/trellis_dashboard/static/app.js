/* Trellis timelapse review dashboard - vanilla JS, no dependencies, works offline. */
"use strict";

// ---------------------------------------------------------------------------------------------
// helpers

const $ = (s, el = document) => el.querySelector(s);
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "style") el.style.cssText = v;
      else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
      else if (k === "value") el.value = v;
      else if (k === "checked") el.checked = !!v;
      else if (v === true) el.setAttribute(k, "");
      else el.setAttribute(k, v);
    }
  }
  for (const c of kids.flat(Infinity)) {
    if (c == null || c === false) continue;
    el.append(c.nodeType ? c : String(c));
  }
  return el;
}

async function api(path, opts = {}) {
  const o = { method: opts.method || "GET", headers: {} };
  if (opts.json !== undefined) {
    o.method = opts.method || "POST";
    o.headers["Content-Type"] = "application/json";
    o.body = JSON.stringify(opts.json);
  }
  const r = await fetch(path, o);
  const ct = r.headers.get("Content-Type") || "";
  const data = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error((data && data.error) || `${r.status} ${r.statusText}`);
  return data;
}

let toastTimer = null;
function toast(msg, isError) {
  const el = $("#toast");
  el.textContent = msg;
  el.className = "toast" + (isError ? " error" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), isError ? 6000 : 2500);
}

const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const fmtLocal = (iso) => (iso ? iso.slice(0, 16).replace("T", " ") : "-");
const fmtDate = (iso) => (iso ? iso.slice(0, 10) : "-");
function fmtDur(s) {
  if (s == null) return "-";
  if (s < 90) return `${Math.round(s)} s`;
  if (s < 5400) return `${+(s / 60).toFixed(1)} min`;
  if (s < 172800) return `${+(s / 3600).toFixed(1)} h`;
  return `${+(s / 86400).toFixed(1)} d`;
}
function fmtNum(v) {
  if (v == null || !isFinite(v)) return "-";
  if (v === 0) return "0";
  const a = Math.abs(v);
  if (a >= 1000) return v.toFixed(0);
  if (a >= 100) return v.toFixed(1);
  if (a >= 1) return v.toFixed(2);
  return v.toFixed(3);
}
function fmtBytes(b) {
  if (b == null) return "-";
  if (b < 1024) return `${b} B`;
  if (b < 1048576) return `${(b / 1024).toFixed(0)} KB`;
  if (b < 1073741824) return `${(b / 1048576).toFixed(1)} MB`;
  return `${(b / 1073741824).toFixed(2)} GB`;
}
function debounce(fn, ms) {
  let t = null;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}
function lowerBound(arr, v) {
  let lo = 0, hi = arr.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (arr[m] < v) lo = m + 1; else hi = m; }
  return lo;
}
function localParts(t, offMin) {
  const d = new Date((t + offMin * 60) * 1000);
  const p = (n) => String(n).padStart(2, "0");
  return { date: `${d.getUTCFullYear()}-${p(d.getUTCMonth() + 1)}-${p(d.getUTCDate())}`,
    md: `${p(d.getUTCMonth() + 1)}-${p(d.getUTCDate())}`, hm: `${p(d.getUTCHours())}:${p(d.getUTCMinutes())}`,
    tod: d.getUTCHours() * 60 + d.getUTCMinutes() };
}

// ---------------------------------------------------------------------------------------------
// state

const S = {
  ds: null, data: null, cur: 0, hover: null, view: null, anns: [], tab: "review",
  fullres: localStorage.getItem("fullres") !== "0", play: null, metaCache: new Map(),
  hidden: new Set(JSON.parse(localStorage.getItem("hiddenCharts") || "[]")), charts: null,
  cmp: null, job: null, crop: null, reportWanted: null,
  scale: null, measure: { mode: null, pts: [], result: null }, viewDims: null,
  plants: null, showMasks: localStorage.getItem("showMasks") === "1",
};
const thumbUrl = (i) => `/api/ds/${S.ds.id}/thumb/${i}`;
const imageUrl = (i) => `/api/ds/${S.ds.id}/image/${i}`;
const fileUrl = (rel, dl) => `/api/ds/${S.ds.id}/file?path=${encodeURIComponent(rel)}${dl ? "&download=1" : ""}`;

// ---------------------------------------------------------------------------------------------
// theme

function applyTheme() {
  const t = localStorage.getItem("theme");
  if (t) document.documentElement.setAttribute("data-theme", t);
  else document.documentElement.removeAttribute("data-theme");
}
$("#themeBtn").addEventListener("click", () => {
  const cur = document.documentElement.getAttribute("data-theme") ||
    (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  localStorage.setItem("theme", cur === "dark" ? "light" : "dark");
  applyTheme();
  if (S.charts) S.charts.redraw();
});
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => S.charts && S.charts.redraw());
applyTheme();

// ---------------------------------------------------------------------------------------------
// routing

function setCrumbs(items) {
  const c = $("#crumbs");
  c.replaceChildren();
  items.forEach((it, k) => {
    if (k) c.append(" / ");
    c.append(it.href ? h("a", { href: it.href }, it.text) : h("span", null, it.text));
  });
}

async function route() {
  const parts = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean).map(decodeURIComponent);
  try {
    if (parts[0] === "ds" && parts[1]) await openDataset(parts[1], parts[2] || "review", parts[3]);
    else await showOverview(false);
  } catch (e) {
    $("#app").replaceChildren(h("div", { class: "empty" }, h("p", { class: "err" }, String(e.message || e)),
      h("a", { href: "#/" }, "Back to library")));
  }
}
window.addEventListener("hashchange", route);

function setHashFrame() {
  if (!S.ds) return;
  history.replaceState(null, "", `#/ds/${S.ds.id}/${S.tab}/${S.cur}`);
}
const setHashFrameLater = debounce(setHashFrame, 400);

// ---------------------------------------------------------------------------------------------
// overview

async function showOverview(refresh) {
  stopPlay();
  S.ds = null; S.charts = null;
  setCrumbs([{ text: "Library" }]);
  const lib = await api("/api/library" + (refresh ? "?refresh=1" : ""));
  setCrumbs([{ text: `Library: ${lib.root}` }]);
  if (lib.job) setJob(lib.job);
  const app = $("#app");
  const head = h("div", { class: "page-head" },
    h("h1", null, `${lib.datasets.length} dataset${lib.datasets.length === 1 ? "" : "s"}`),
    h("span", { class: "muted mono" }, lib.root_path),
    h("div", { class: "spacer" }),
    h("button", { onclick: () => showOverview(true), title: "Rescan the library folder" }, "Rescan"));
  if (!lib.datasets.length) {
    app.replaceChildren(head, h("div", { class: "empty" },
      h("p", null, "No datasets found."),
      h("p", { class: "muted" }, "Copy each camera's data folder (with its <camera>_<time>Z.jpg photos, older YYYY-MM-DD/ subfolders or captures.csv) into the library directory.")));
    return;
  }
  const grid = h("div", { class: "grid" });
  for (const d of lib.datasets) grid.append(datasetCard(d));
  app.replaceChildren(head, grid);
}

function gapBadges(d) {
  const out = [];
  if (d.n_flagged_gaps > 0) {
    out.push(h("span", { class: "badge warn", title: "Unexpected intervals longer than 1.5x the median capture interval" },
      `! ${d.n_flagged_gaps} gap${d.n_flagged_gaps === 1 ? "" : "s"} · ${d.missed} missed`));
  } else if (d.count > 2) {
    out.push(h("span", { class: "badge ok" }, "no gaps"));
  }
  if (d.n_dark_gaps > 0) out.push(h("span", { class: "badge", title: `Gaps explained by ${d.n_skipped} slot(s) the camera skipped because the scene was dark (skipped.csv)` }, `${d.n_dark_gaps} lights-off period${d.n_dark_gaps === 1 ? "" : "s"}`));
  const sched = d.n_scheduled_gaps != null ? d.n_scheduled_gaps : (d.n_gaps || 0) - (d.n_flagged_gaps || 0);
  if (sched > 0) out.push(h("span", { class: "badge", title: "Gaps that recur at the same time of day (e.g. active-hours schedule)" }, `${sched} scheduled off-period${sched === 1 ? "" : "s"}`));
  if (d.n_dark) out.push(h("span", { class: "badge", title: "Frames with mean luma below 10" }, `${d.n_dark} dark`));
  if (d.n_raw) out.push(h("span", { class: "badge", title: "Frames with a RAW .dng saved next to the JPEG (sidecar raw_file)" }, `${d.n_raw} RAW`));
  if (d.n_averaged) out.push(h("span", { class: "badge", title: "Frames averaged from several exposures on the camera (noise reduction)" }, `${d.n_averaged} averaged`));
  return out;
}

function datasetCard(d) {
  if (d.error) return h("div", { class: "card ds-card" }, h("div", { class: "body" }, h("div", { class: "title" }, d.name), h("div", { class: "err" }, d.error)));
  return h("a", { class: "card ds-card", href: `#/ds/${d.id}` },
    d.latest_thumb ? h("img", { class: "thumb", src: d.latest_thumb, loading: "lazy", alt: `latest frame of ${d.name}` }) : h("div", { class: "thumb" }),
    h("div", { class: "body" },
      h("div", { class: "title" }, d.name),
      h("dl", { class: "kv" },
        h("dt", null, "Camera"), h("dd", null, d.camera_id || "-"),
        h("dt", null, "Range"), h("dd", null, `${fmtLocal(d.first)} → ${fmtLocal(d.last)}`),
        h("dt", null, "Frames"), h("dd", null, d.count.toLocaleString()),
        h("dt", null, "Interval"), h("dd", null, fmtDur(d.interval_s)),
        h("dt", null, "Videos"), h("dd", null, d.n_videos ? `${d.n_videos} rendered` : "none"),
        d.n_raw ? [h("dt", null, "RAW"), h("dd", null, `${d.n_raw.toLocaleString()} DNG`)] : null),
      h("div", { class: "badges" }, gapBadges(d))));
}

// ---------------------------------------------------------------------------------------------
// dataset

async function loadFrames(report) {
  const q = report ? `?report=${encodeURIComponent(report)}` : "";
  const data = await api(`/api/ds/${S.ds.id}/frames${q}`);
  data.gapAfter = new Set((data.gaps.gaps || []).map((g) => g.after));
  data.luma = data.series.find((s) => s.key === "luma").values;
  data.offMain = data.off.length ? data.off[Math.floor(data.off.length / 2)] : 0;
  data.dates = [];
  for (let i = 0; i < data.n; i++) {
    const dt = data.date ? data.date[i] : data.local[i].slice(0, 10);  // local date of the frame (not a folder)
    if (!data.dates.length || data.dates[data.dates.length - 1].date !== dt) data.dates.push({ date: dt, first: i });
  }
  S.data = data;
  return data;
}

function isDark(i) { const v = S.data.luma[i]; return v != null && v < S.data.dark_threshold; }
function isManual(i) { return !!(S.data.trigger && S.data.trigger[i] === "manual"); }
const EVENT_LABELS = { service_start: "service started", service_stop: "service stopped", calibrate: "calibrated & locked",
  config_change: "settings changed", config_import: "settings imported", schedule_paused: "schedule paused",
  schedule_resumed: "schedule resumed", clock_set: "clock set from phone", capture_delayed: "photo delayed",
  usb_detected: "USB stick detected", usb_removed: "USB stick removed", usb_selected: "USB stick selected",
  usb_switched: "switched to another USB stick", usb_ready: "USB stick ready", usb_lost: "USB stick lost",
  usb_unavailable: "no usable USB stick", usb_io_error: "USB stick write error",
  usb_nearly_full: "USB stick nearly full", usb_full: "USB stick full", all_full: "all storage full",
  usb_full_resolved: "storage full: resolved", usb_eject: "USB stick ejected", usb_eject_failed: "USB eject failed",
  usb_migrate_start: "moving photos SD → USB", usb_migrate_partial: "moving photos SD → USB (partial)",
  usb_migrate_done: "photos moved SD → USB", usb_migrate_failed: "moving photos SD → USB failed",
  auto_adjust: "auto-adjust", auto_adjust_roi: "auto-adjust reference patch set",
  auto_adjust_daily: "daily auto-adjust", auto_adjust_daily_failed: "daily auto-adjust failed",
  auto_adjust_failed: "auto-adjust failed", auto_adjust_recalibrate: "auto-adjust restarted",
  focus_drift: "focus drift detected", set_colour_lock: "colour set & locked", setup: "setup wizard",
  calibration_session_start: "calibration session started", calibration_session: "calibration session finished",
  calibration_focus_lock: "focus locked for measurement" }; // friendly names; the raw name is kept in a tooltip
function eventText(e) {
  const d = e.details && typeof e.details === "object" ? e.details : {};
  let t = EVENT_LABELS[e.event] || e.event, extra = "";
  if (e.event === "calibrate" || e.event === "auto_adjust_daily") extra = (d.parts || []).join(", ").replace(/_/g, " ") + (d.settled === false ? " (NOT settled)" : "");
  else if (e.event === "config_change" || e.event === "config_import") {
    extra = Object.entries(d.changes || {}).map(([k, v]) => `${k}: ${JSON.stringify(v[0])} → ${JSON.stringify(v[1])}`).join("; ");
    if (d.source_camera_id) extra = `from ${d.source_camera_id}${extra ? "; " + extra : ""}`;
  } else if (e.event === "clock_set" && d.drift_seconds != null) extra = `was off by ${Math.round(d.drift_seconds)} s`;
  else if (e.event === "setup" && d.step) extra = String(d.step).replace(/_/g, " ") + (d.result ? ` (${d.result})` : "");
  else if (typeof e.details === "string") extra = e.details;
  return t + (extra ? ": " + extra : "");
}
function reportStatus(i) { return S.data.report ? S.data.report.status[i] : null; }

async function openDataset(id, tab, frame) {
  if (!S.ds || S.ds.id !== id) {
    stopPlay();
    $("#app").replaceChildren(h("p", { class: "muted pad" }, "Loading dataset..."));
    S.ds = await api(`/api/ds/${id}`);
    S.metaCache.clear();
    S.cmp = null; S.crop = null;
    await loadFrames(S.reportWanted);
    S.anns = (await api(`/api/ds/${id}/annotations`)).annotations;
    S.scale = S.ds.scale || null;
    S.measure = { mode: null, pts: [], result: null };
    S.viewDims = null;
    S.view = null;
    S.cur = Math.max(0, S.data.n - 1);
    renderDatasetShell();
    watchLuma();
  }
  if (frame != null && isFinite(+frame)) S.cur = Math.min(Math.max(0, +frame), Math.max(0, S.data.n - 1));
  S.tab = ["review", "compare", "videos", "render", "notes", "plants"].includes(tab) ? tab : "review";
  renderTab();
}

let lumaTimer = null;
function watchLuma() {
  clearTimeout(lumaTimer);
  if (!S.data || !S.data.luma_pending) return;
  const id = S.ds.id;
  lumaTimer = setTimeout(async () => {
    if (!S.ds || S.ds.id !== id) return;
    try {
      const old = S.data;
      const d = await loadFrames(old.report ? old.report.name : S.reportWanted);
      if (d.n !== old.n) S.view = null;
      if (S.charts) S.charts.rebuild();
    } catch (e) { /* ignore */ }
    watchLuma();
  }, 2500);
}

function renderDatasetShell() {
  const d = S.ds;
  setCrumbs([{ text: "Library", href: "#/" }, { text: d.name }]);
  const tabs = h("nav", { class: "tabs", id: "tabs" });
  for (const [k, label] of [["review", "Review"], ["compare", "Compare"], ["videos", "Videos"], ["render", "Render"], ["notes", "Notes"], ["plants", "Plants"]]) {
    tabs.append(h("a", { href: `#/ds/${d.id}/${k}`, "data-tab": k }, label));
  }
  $("#app").replaceChildren(
    h("div", { class: "ds-head" },
      h("h1", null, d.name),
      h("span", { class: "muted" }, `${d.camera_id || "unknown camera"} · ${fmtLocal(d.first)} → ${fmtLocal(d.last)} · ${d.count.toLocaleString()} frames · every ${fmtDur(d.interval_s)}`),
      h("div", { class: "badges" }, gapBadges(d)),
      h("div", { class: "spacer" }),
      d.has_captures_csv ? h("a", { class: "btn", href: fileUrl("captures.csv", true) }, "captures.csv") : null,
      ["skipped.csv", "events.csv"].map((n) => (d.logs && d.logs[n] ? h("a", { class: "btn", href: fileUrl(d.logs[n], true) }, n) : null)),
      h("button", { onclick: async () => { S.ds = null; await openDataset(d.id, S.tab, S.cur); toast("Dataset reloaded"); }, title: "Re-read frames from disk" }, "Reload")),
    tabs,
    h("div", { class: "tab-body", id: "tabBody" }));
}

function renderTab() {
  stopPlay();
  for (const a of document.querySelectorAll("#tabs a")) {
    a.classList.toggle("on", a.dataset.tab === S.tab);
    a.href = `#/ds/${S.ds.id}/${a.dataset.tab}/${S.cur}`;
  }
  const body = $("#tabBody");
  body.replaceChildren();
  S.charts = null;
  if (!S.data.n) { body.append(h("div", { class: "empty" }, "This dataset has no frames.")); return; }
  ({ review: renderReview, compare: renderCompare, videos: renderVideos, render: renderRender, notes: renderNotes, plants: renderPlants })[S.tab](body);
}

// ---------------------------------------------------------------------------------------------
// review tab: viewer + metadata + charts

function renderReview(body) {
  const img = h("img", { id: "view", alt: "frame" });
  const maskImg = h("img", { id: "maskOverlay", class: "mask-overlay hidden", alt: "" });
  maskImg.addEventListener("error", () => { maskImg.dataset.missing = "1"; syncMaskOverlay(); });
  maskImg.addEventListener("load", () => { maskImg.dataset.missing = "0"; syncMaskOverlay(); });
  const viewer = h("div", { class: "viewer" }, img, maskImg, h("canvas", { id: "measureCanvas", class: "measure" }),
    h("canvas", { id: "loupe", class: "loupe hidden", width: 160, height: 160 }),
    h("div", { class: "vlabel", id: "vlabel" }), h("div", { class: "vbadge hidden", id: "vbadge" }));
  img.addEventListener("load", () => { drawMeasure(); syncMaskOverlay(); });
  const speed = h("select", { id: "speed", title: "Playback speed (thumbnails)" },
    [5, 10, 20, 30].map((f) => h("option", { value: f }, `${f} fps`)));
  speed.value = "10";
  const controls = h("div", { class: "controls" },
    h("button", { title: "First frame (Home)", onclick: () => setFrame(0) }, "|◀"),
    h("button", { title: "Previous day (Ctrl+←)", onclick: () => stepDay(-1) }, "◀◀"),
    h("button", { title: "Previous frame (←)", onclick: () => setFrame(S.cur - 1) }, "◀"),
    h("button", { id: "playBtn", title: "Play/pause (Space)", onclick: togglePlay }, "Play"),
    h("button", { title: "Next frame (→)", onclick: () => setFrame(S.cur + 1) }, "▶"),
    h("button", { title: "Next day (Ctrl+→)", onclick: () => stepDay(1) }, "▶▶"),
    h("button", { title: "Last frame (End)", onclick: () => setFrame(S.data.n - 1) }, "▶|"),
    speed,
    h("label", { class: "check" }, h("input", { type: "checkbox", id: "skipDark", checked: true }), "skip dark"),
    S.ds.has_segment ? h("label", { class: "check", title: "Show the plant masks from trellis_segment (_analysis/segment) on the frame" },
      h("input", { type: "checkbox", id: "showMasks", checked: S.showMasks, onchange: (e) => { S.showMasks = e.target.checked; localStorage.setItem("showMasks", S.showMasks ? "1" : "0"); loadMaskOverlay(); } }), "plant masks") : null,
    h("span", { class: "frame-label", id: "frameLabel" }),
    h("div", { class: "spacer" }),
    h("label", { class: "check", title: "Load the full-resolution image when the scrubber stops (F)" },
      h("input", { type: "checkbox", id: "fullres", checked: S.fullres, onchange: (e) => { S.fullres = e.target.checked; localStorage.setItem("fullres", S.fullres ? "1" : "0"); showFrame(); } }), "full-res"),
    h("a", { class: "btn", id: "openFull", target: "_blank", rel: "noopener", title: "Open the original image in a new tab" }, "Open original"));
  const side = h("aside", { class: "side" },
    h("div", { class: "card" }, h("h3", null, "Frame"), h("div", { id: "meta", class: "meta-scroll" }, h("p", { class: "muted" }, "..."))),
    h("div", { class: "card" }, h("h3", null, "Notes"), h("div", { id: "frameNotes" }),
      h("textarea", { id: "noteText", placeholder: "Add a note at this frame (Ctrl+Enter to save)", rows: 2 }),
      h("div", { class: "row", style: "margin-top:6px" },
        h("input", { id: "noteTags", placeholder: "tags, comma separated", style: "flex:1;min-width:0" }),
        h("button", { class: "primary", onclick: addNote }, "Add note"))));
  const chartsCard = h("div", { class: "card charts-card" }, h("div", { class: "chart-toolbar", id: "chartToolbar" }), h("div", { id: "charts" }));
  const measureBar = h("div", { class: "controls measure-bar" },
    h("button", { id: "mScale", title: "Click both ends of a scale bar (or ruler) on the frame, then enter its real length", onclick: () => startMeasure("scale") }, "Measure scale"),
    h("button", { id: "mDist", title: "Click two points to measure their distance in mm (needs a scale)", onclick: () => startMeasure("dist") }, "Measure distance"),
    h("span", { id: "mInfo", class: "muted" }),
    h("div", { class: "spacer" }),
    h("button", { id: "mDel", class: "danger", title: "Delete the stored scale (scale.json)", onclick: deleteScale }, "Delete scale"));
  body.append(h("div", { class: "review" }, h("div", null, viewer, controls, measureBar), side), chartsCard);
  initMeasure($("#measureCanvas"));
  updateMeasureInfo();
  $("#noteText").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) addNote(); });
  S.charts = new ChartPanel($("#charts"), $("#chartToolbar"));
  S.charts.rebuild();
  showFrame();
}

function setFrame(i, opts = {}) {
  if (!S.data || !S.data.n) return;
  i = Math.min(Math.max(0, i | 0), S.data.n - 1);
  S.cur = i;
  if (S.tab === "review") {
    showFrame();
    if (S.charts) S.charts.overlay();
  } else if (S.tab === "render" && opts.render !== false) {
    loadCropImage();
  }
  setHashFrameLater();
}

function stepDay(dir) {
  const t = S.data.t[S.cur] + dir * 86400;
  const i = Math.min(S.data.n - 1, Math.max(0, lowerBound(S.data.t, t)));
  setFrame(i === S.cur ? S.cur + dir : i);
}

let fullTimer = null;
function showFrame(previewIdx) {
  const img = $("#view");
  if (!img) return;
  const d = S.data;
  const i = previewIdx != null ? previewIdx : S.cur;
  const preview = previewIdx != null && previewIdx !== S.cur;
  img.src = thumbUrl(i);
  const flags = [];
  if (isDark(i)) flags.push("dark");
  if (isManual(i)) flags.push("manual shot");
  const rs = reportStatus(i);
  if (rs && rs !== "kept") flags.push(rs.replace("dropped:", "dropped: "));
  if (!preview && S.measure.result && S.measure.result.frame !== S.cur) S.measure.result = null;
  $("#vlabel").textContent = `#${i + 1}/${d.n}  ${fmtLocal(d.local[i])}${flags.length ? "  [" + flags.join(", ") + "]" : ""}`;
  const badge = $("#vbadge");
  badge.classList.toggle("hidden", !preview);
  badge.textContent = "preview";
  $("#frameLabel").textContent = `${i + 1} / ${d.n}`;
  $("#openFull").href = imageUrl(S.cur);
  clearTimeout(fullTimer);
  if (!preview) {
    for (let k = 1; k <= 3; k++) if (S.cur + k < d.n) new Image().src = thumbUrl(S.cur + k);
    if (S.fullres && !S.play) {
      const want = S.cur;
      fullTimer = setTimeout(() => {
        const im = new Image();
        im.onload = () => {
          if (S.cur === want && S.hover == null && $("#view")) {
            $("#view").src = im.src;
            badge.textContent = "full res";
            badge.classList.remove("hidden");
          }
        };
        im.src = imageUrl(want);
      }, 300);
    }
    loadMetaLater();
    renderFrameNotes();
    loadMaskOverlay();
  }
}

const loadMetaLater = debounce(loadMeta, 150);
async function loadMeta() {
  const i = S.cur, box = $("#meta");
  if (!box || !S.ds) return;
  let m = S.metaCache.get(i);
  if (!m) {
    try { m = await api(`/api/ds/${S.ds.id}/frame/${i}`); } catch (e) { box.replaceChildren(h("p", { class: "err" }, e.message)); return; }
    S.metaCache.set(i, m);
    if (S.metaCache.size > 300) S.metaCache.delete(S.metaCache.keys().next().value);
  }
  if (i !== S.cur || !$("#meta")) return;
  if (m.w && m.h) { S.viewDims = [m.w, m.h]; drawMeasure(); }
  const side = m.sidecar || {};
  const rows = [["Local", fmtLocal(m.local) + m.local.slice(16, 19)], ["UTC", new Date(m.t * 1000).toISOString().slice(0, 19).replace("T", " ")],
    ["File", h("a", { href: imageUrl(i), target: "_blank", rel: "noopener" }, m.rel)], ["Time source", m.src],
    ["Trigger", m.trigger || "-"], ["Luma", m.luma != null ? fmtNum(m.luma) + (m.luma < S.data.dark_threshold ? "  (dark)" : "") : "pending"],
    ["Resolution", m.w ? `${m.w} × ${m.h}` : "-"], ["Size", fmtBytes(m.size_bytes)]];
  if (m.averaged_frames != null) {
    const md = side.metadata || {};
    rows.push(["Averaged frames", String(m.averaged_frames) + (md.AveragingSpanS != null ? ` over ${fmtNum(md.AveragingSpanS)} s` : "") +
      (md.AveragingWithAutoExposure ? "  (auto exposure!)" : "")]);
  }
  if (m.raw) {
    rows.push(["RAW", h("span", null, h("span", { class: "badge" }, side.mock_raw ? "RAW (mock)" : "RAW"), " ",
      h("a", { href: fileUrl(m.raw, true), title: "Download the DNG (first frame of the capture, not averaged)" }, m.raw.split("/").pop()),
      m.raw_size_bytes != null ? `  ${fmtBytes(m.raw_size_bytes)}` : "")]);
  }
  const rs = reportStatus(i);
  if (rs) rows.push(["Render status", rs]);
  if (S.data.report) {
    const sr = S.data.report.series;
    if (sr.dx[i] != null) rows.push(["Offset dx/dy", `${fmtNum(sr.dx[i])} / ${fmtNum(sr.dy[i])} px`]);
    if (sr.ecc[i] != null) rows.push(["ECC", fmtNum(sr.ecc[i])]);
  }
  const table = (pairs) => h("table", { class: "meta-table" }, pairs.map(([k, v]) => h("tr", null, h("td", null, k), h("td", null, v))));
  const fmtVal = (v) => (v !== null && typeof v === "object" ? JSON.stringify(v) : String(v));
  const parts = [table(rows)];
  if (side.metadata && typeof side.metadata === "object") {
    parts.push(h("details", { open: true }, h("summary", null, "Camera metadata"),
      table(Object.keys(side.metadata).sort().map((k) => [k, fmtVal(side.metadata[k])]))));
  }
  if (side.settings && typeof side.settings === "object") {
    parts.push(h("details", null, h("summary", null, "Capture settings"),
      table(Object.keys(side.settings).sort().map((k) => [k, fmtVal(side.settings[k])]))));
  }
  const other = Object.keys(side).filter((k) => !["metadata", "settings"].includes(k)).sort();
  if (other.length) parts.push(h("details", null, h("summary", null, "Other sidecar fields"), table(other.map((k) => [k, fmtVal(side[k])]))));
  if (m.sidecar) parts.push(h("p", null, h("a", { href: fileUrl(m.rel.replace(/\.[^.]+$/, ".json")), target: "_blank", rel: "noopener" }, "Raw sidecar JSON")));
  else parts.push(h("p", { class: "muted" }, "No sidecar JSON for this frame."));
  box.replaceChildren(...parts);
}

// ---------------------------------------------------------------------------------------------
// scale & distance measurement (mm per pixel, stored in <dataset>/scale.json)

function measureDims() {
  const img = $("#view");
  return S.viewDims || (img && img.naturalWidth ? [img.naturalWidth, img.naturalHeight] : null);
}

function updateMeasureInfo() {
  const info = $("#mInfo");
  if (!info) return;
  const M = S.measure, sc = S.scale;
  $("#mDist").disabled = !sc;
  $("#mDel").classList.toggle("hidden", !sc);
  for (const [id, mode] of [["#mScale", "scale"], ["#mDist", "dist"]]) $(id).classList.toggle("active", M.mode === mode);
  if (M.mode) {
    info.textContent = `${M.mode === "scale" ? "Scale" : "Distance"}: click point ${M.pts.length + 1} of 2 on the frame (Esc cancels)` +
      (S.fullres ? "" : " · tip: enable full-res for precise clicks");
  } else if (M.result) {
    info.textContent = `Distance: ${M.result.mm.toFixed(2)} mm (${M.result.px.toFixed(1)} px)`;
  } else if (sc) {
    info.textContent = `Scale: ${sc.mm_per_px.toPrecision(4)} mm/px (${sc.px_per_mm.toFixed(2)} px/mm, ${sc.length_mm} mm over ${Math.round(sc.length_px)} px` +
      `${sc.frame != null ? ", frame #" + (sc.frame + 1) : ""})${sc.note ? " · " + sc.note : ""}. Valid only in the plane of the scale bar.`;
  } else {
    info.textContent = "No scale yet: put a ruler / scale bar in the plant's plane and use Measure scale.";
  }
}

async function startMeasure(mode) {
  stopPlay();
  if (S.measure.mode === mode) { S.measure = { mode: null, pts: [], result: null }; updateMeasureInfo(); drawMeasure(); return; }
  if (!S.viewDims) { try { const m = await api(`/api/ds/${S.ds.id}/frame/${S.cur}`); if (m.w) S.viewDims = [m.w, m.h]; } catch (e) { /* use natural size */ } }
  S.measure = { mode, pts: [], result: null };
  updateMeasureInfo();
  drawMeasure();
}

async function finishMeasure() {
  const M = S.measure, [a, b] = M.pts;
  const px = Math.hypot(b[0] - a[0], b[1] - a[1]);
  if (M.mode === "dist") {
    S.measure = { mode: null, pts: [a, b], result: { px, mm: px * S.scale.mm_per_px, frame: S.cur } };
  } else {
    const len = prompt(`Real length between the two points, in mm (${px.toFixed(1)} px):`, "100");
    if (len == null || !(+len > 0)) { S.measure = { mode: null, pts: [], result: null }; updateMeasureInfo(); drawMeasure(); return; }
    const note = prompt("Optional note (e.g. which scale bar, distance from the lens):", "") || "";
    try {
      S.scale = (await api(`/api/ds/${S.ds.id}/scale`, { method: "PUT", json: { points: [a, b], length_mm: +len, frame: S.cur, note } })).scale;
      toast(`Scale saved: ${S.scale.mm_per_px.toPrecision(4)} mm/px`);
    } catch (e) { toast(e.message, true); }
    S.measure = { mode: null, pts: [], result: null };
  }
  updateMeasureInfo();
  drawMeasure();
}

async function deleteScale() {
  if (!S.scale || !confirm("Delete the stored scale (scale.json)?")) return;
  try { await api(`/api/ds/${S.ds.id}/scale`, { method: "DELETE" }); S.scale = null; toast("Scale deleted"); } catch (e) { toast(e.message, true); }
  updateMeasureInfo();
  drawMeasure();
}

function initMeasure(cv) {
  const toFull = (e) => {
    const r = cv.getBoundingClientRect(), dims = measureDims();
    return [Math.min(dims[0], Math.max(0, ((e.clientX - r.left) / r.width) * dims[0])),
      Math.min(dims[1], Math.max(0, ((e.clientY - r.top) / r.height) * dims[1]))];
  };
  cv.addEventListener("click", (e) => {
    if (!S.measure.mode || !measureDims()) return;
    S.measure.pts.push(toFull(e));
    if (S.measure.pts.length >= 2) finishMeasure(); else { updateMeasureInfo(); drawMeasure(); }
  });
  cv.addEventListener("mousemove", (e) => {
    const lp = $("#loupe"), img = $("#view"), dims = measureDims();
    if (!S.measure.mode || !lp || !img || !dims || !img.naturalWidth) return;
    const [x, y] = toFull(e), k = img.naturalWidth / dims[0], half = 20;  // 40x40 full-res px -> 160 px loupe
    const ctx = lp.getContext("2d");
    ctx.imageSmoothingEnabled = false;
    ctx.fillStyle = "#000"; ctx.fillRect(0, 0, 160, 160);
    ctx.drawImage(img, (x - half) * k, (y - half) * k, 2 * half * k, 2 * half * k, 0, 0, 160, 160);
    ctx.strokeStyle = "#ffd34d"; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(80.5, 0); ctx.lineTo(80.5, 160); ctx.moveTo(0, 80.5); ctx.lineTo(160, 80.5); ctx.stroke();
    lp.classList.remove("hidden");
  });
  cv.addEventListener("mouseleave", () => { const lp = $("#loupe"); if (lp) lp.classList.add("hidden"); });
  if (initMeasure.bound) return;  // document/window listeners only once
  initMeasure.bound = true;
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && S.measure.mode) { S.measure = { mode: null, pts: [], result: null }; updateMeasureInfo(); drawMeasure(); }
  });
  window.addEventListener("resize", debounce(drawMeasure, 100));
}

function drawMeasure() {
  const cv = $("#measureCanvas"), img = $("#view");
  if (!cv || !img) return;
  const w = img.clientWidth, hh = img.clientHeight, dpr = window.devicePixelRatio || 1;
  cv.style.left = img.offsetLeft + "px"; cv.style.top = img.offsetTop + "px";
  cv.style.width = w + "px"; cv.style.height = hh + "px";
  cv.width = Math.round(w * dpr); cv.height = Math.round(hh * dpr);
  cv.classList.toggle("active", !!S.measure.mode);
  const ctx = cv.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, hh);
  const dims = measureDims();
  if (!dims || !w) return;
  const k = w / dims[0];
  const line = (a, b, color, dash) => {
    ctx.save(); ctx.setLineDash(dash || []); ctx.lineWidth = 2; ctx.strokeStyle = "rgba(0,0,0,.7)";
    ctx.beginPath(); ctx.moveTo(a[0] * k, a[1] * k); ctx.lineTo(b[0] * k, b[1] * k); ctx.stroke();
    ctx.lineWidth = 1.2; ctx.strokeStyle = color; ctx.stroke(); ctx.restore();
    for (const p of [a, b]) { ctx.fillStyle = color; ctx.beginPath(); ctx.arc(p[0] * k, p[1] * k, 3, 0, 7); ctx.fill(); }
  };
  const label = (text, x, y) => {
    ctx.font = "12px system-ui, sans-serif";
    const tw = ctx.measureText(text).width;
    ctx.fillStyle = "rgba(0,0,0,.65)"; ctx.fillRect(x - 3, y - 13, tw + 6, 17);
    ctx.fillStyle = "#fff"; ctx.fillText(text, x, y);
  };
  const sc = S.scale;
  if (sc && sc.points && sc.frame === S.cur && !S.measure.mode) line(sc.points[0], sc.points[1], "#ffd34d", [5, 4]);
  if (sc && sc.mm_per_px > 0) {  // scale bar: the largest "nice" length that fits in ~25% of the width
    const pxPerMm = k / sc.mm_per_px;
    const mm = [0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000].filter((v) => v * pxPerMm <= w * 0.25).pop();
    if (mm) {
      const bw = mm * pxPerMm, x0 = 12, y0 = hh - 14;
      ctx.fillStyle = "rgba(0,0,0,.65)"; ctx.fillRect(x0 - 4, y0 - 20, bw + 8, 28);
      ctx.fillStyle = "#fff"; ctx.fillRect(x0, y0 - 3, bw, 5);
      ctx.font = "12px system-ui, sans-serif"; ctx.fillText(`${mm} mm`, x0, y0 - 7);
    }
  }
  const M = S.measure;
  if (M.mode && M.pts.length === 1) { ctx.fillStyle = "#3ce0ff"; ctx.beginPath(); ctx.arc(M.pts[0][0] * k, M.pts[0][1] * k, 4, 0, 7); ctx.fill(); }
  if (M.result && M.result.frame === S.cur && M.pts.length === 2) {
    line(M.pts[0], M.pts[1], "#3ce0ff");
    label(`${M.result.mm.toFixed(2)} mm`, (M.pts[0][0] + M.pts[1][0]) / 2 * k + 6, (M.pts[0][1] + M.pts[1][1]) / 2 * k - 6);
  }
}

function togglePlay() { if (S.play) stopPlay(); else startPlay(); }
function startPlay() {
  if (S.tab !== "review") return;
  if (S.cur >= S.data.n - 1) setFrame(0);
  const fps = +($("#speed") ? $("#speed").value : 10);
  S.play = setInterval(() => {
    let i = S.cur + 1;
    const skip = $("#skipDark") && $("#skipDark").checked;
    while (skip && i < S.data.n - 1 && isDark(i)) i++;
    if (i >= S.data.n) { stopPlay(); return; }
    setFrame(i);
    if (i >= S.data.n - 1) stopPlay();
  }, 1000 / fps);
  if ($("#playBtn")) $("#playBtn").textContent = "Pause";
}
function stopPlay() {
  if (S.play) { clearInterval(S.play); S.play = null; }
  if ($("#playBtn")) { $("#playBtn").textContent = "Play"; showFrame(); }
}

document.addEventListener("keydown", (e) => {
  if (!S.ds || !S.data || !["review", "compare"].includes(S.tab)) return;
  const tag = (e.target.tagName || "").toLowerCase();
  if (["input", "textarea", "select"].includes(tag) && !(tag === "input" && ["range", "checkbox"].includes(e.target.type))) return;
  if (S.tab === "compare") {
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") { /* let range inputs handle */ }
    return;
  }
  const big = e.shiftKey ? 10 : 1;
  if (e.key === "ArrowRight") { e.preventDefault(); if (e.ctrlKey || e.altKey) stepDay(1); else setFrame(S.cur + big); }
  else if (e.key === "ArrowLeft") { e.preventDefault(); if (e.ctrlKey || e.altKey) stepDay(-1); else setFrame(S.cur - big); }
  else if (e.key === "Home") { e.preventDefault(); setFrame(0); }
  else if (e.key === "End") { e.preventDefault(); setFrame(S.data.n - 1); }
  else if (e.key === "PageDown") { e.preventDefault(); stepDay(1); }
  else if (e.key === "PageUp") { e.preventDefault(); stepDay(-1); }
  else if (e.key === " ") { e.preventDefault(); togglePlay(); }
  else if (e.key === "f" || e.key === "F") { const c = $("#fullres"); if (c) { c.checked = !c.checked; c.dispatchEvent(new Event("change")); } }
  else if (e.key === "n" || e.key === "N") { e.preventDefault(); const t = $("#noteText"); if (t) t.focus(); }
});

// ---------------------------------------------------------------------------------------------
// notes

function notesNear(i) {
  const d = S.data, t = d.t[i];
  const tol = (d.gaps.interval_s || 600) / 2;
  return S.anns.filter((a) => a.file === d.rel[i] || Math.abs(a.t - t) <= tol);
}

function renderFrameNotes() {
  const box = $("#frameNotes");
  if (!box) return;
  const items = notesNear(S.cur);
  box.replaceChildren(...items.map((a) => h("div", { class: "note-chip" }, a.text,
    a.tags && a.tags.length ? h("span", { class: "muted" }, "  #" + a.tags.join(" #")) : null)));
}

async function addNote() {
  const text = $("#noteText").value.trim();
  if (!text) { $("#noteText").focus(); return; }
  try {
    const a = await api(`/api/ds/${S.ds.id}/annotations`, { json: { frame: S.cur, text, tags: $("#noteTags").value } });
    S.anns.push(a);
    S.anns.sort((x, y) => x.t - y.t);
    $("#noteText").value = "";
    renderFrameNotes();
    if (S.charts) S.charts.redraw();
    toast("Note saved");
  } catch (e) { toast(e.message, true); }
}

function renderNotes(body) {
  const tbody = h("tbody");
  const draw = () => {
    tbody.replaceChildren();
    if (!S.anns.length) tbody.append(h("tr", null, h("td", { colspan: 5, class: "muted" }, "No notes yet. Add them from the Review tab (press N).")));
    for (const a of S.anns) {
      const i = Math.min(S.data.n - 1, Math.max(0, lowerBound(S.data.t, a.t - 0.5)));
      const textCell = h("td", null, a.text);
      const tagsCell = h("td", null, (a.tags || []).join(", "));
      const edit = () => {
        const ta = h("textarea", { rows: 3 }); ta.value = a.text;
        const tg = h("input", { style: "width:100%" }); tg.value = (a.tags || []).join(", ");
        textCell.replaceChildren(ta);
        tagsCell.replaceChildren(tg);
        actions.replaceChildren(h("button", { class: "primary", onclick: async () => {
          try {
            Object.assign(a, await api(`/api/ds/${S.ds.id}/annotations/${a.id}`, { method: "PUT", json: { text: ta.value, tags: tg.value } }));
            draw();
          } catch (e) { toast(e.message, true); }
        } }, "Save"), h("button", { onclick: draw }, "Cancel"));
      };
      const actions = h("td", { style: "white-space:nowrap" },
        h("a", { class: "btn", href: `#/ds/${S.ds.id}/review/${i}` }, "Go"), " ",
        h("button", { onclick: edit }, "Edit"), " ",
        h("button", { class: "danger", onclick: async () => {
          if (!confirm("Delete this note?")) return;
          try {
            await api(`/api/ds/${S.ds.id}/annotations/${a.id}`, { method: "DELETE" });
            S.anns = S.anns.filter((x) => x.id !== a.id);
            draw();
          } catch (e) { toast(e.message, true); }
        } }, "Delete"));
      tbody.append(h("tr", null, h("td", { class: "t" }, fmtLocal(a.local || S.data.local[i]), h("div", { class: "muted" }, a.file || "")),
        textCell, tagsCell, h("td", { class: "muted" }, (a.updated || "").replace("T", " ").replace("Z", " UTC")), actions));
    }
  };
  draw();
  body.append(h("div", { class: "row", style: "margin-bottom:10px" },
    h("h2", null, `${S.anns.length} note${S.anns.length === 1 ? "" : "s"}`),
    h("span", { class: "muted" }, "stored in annotations.json inside the dataset"),
    h("div", { class: "spacer" }),
    h("a", { class: "btn", href: `/api/ds/${S.ds.id}/annotations.csv` }, "Export CSV")),
    h("div", { class: "card", style: "padding:4px 8px" }, h("table", { class: "notes" },
      h("thead", null, h("tr", null, ["Time (local)", "Note", "Tags", "Updated", ""].map((x) => h("th", null, x)))), tbody)));
  const ev = S.data.events || [];
  body.append(h("div", { class: "row", style: "margin:18px 0 10px" },
    h("h2", null, `${ev.length} device event${ev.length === 1 ? "" : "s"}`),
    h("span", { class: "muted" }, "from the camera's events.csv: calibrations, settings changes, pauses, clock sets, restarts")),
  h("div", { class: "card", style: "padding:4px 8px" }, h("table", { class: "notes" },
    h("thead", null, h("tr", null, ["Time (camera local)", "Event", ""].map((x) => h("th", null, x)))),
    h("tbody", null, ev.length ? ev.map((e) => {
      const i = Math.min(S.data.n - 1, Math.max(0, lowerBound(S.data.t, e.t)));
      return h("tr", null, h("td", { class: "t" }, fmtLocal(e.local || e.utc)), h("td", null, h("span", { class: "event-chip", title: e.event }, eventText(e))),
        h("td", null, h("a", { class: "btn", href: `#/ds/${S.ds.id}/review/${i}`, title: "First frame after the event" }, "Go")));
    }) : h("tr", null, h("td", { colspan: 3, class: "muted" }, "No events.csv in this dataset (older firmware, or not copied)."))))));
}

// ---------------------------------------------------------------------------------------------
// charts (canvas, shared time axis)

const PADL = 58, PADR = 14;
function niceTicks(lo, hi, count) {  // "nice" round tick values inside [lo, hi]
  const raw = (hi - lo) / count, mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) || 10 * mag;
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toPrecision(12));
  return out;
}
const TIME_STEPS = [60, 300, 600, 1800, 3600, 7200, 3 * 3600, 6 * 3600, 12 * 3600, 86400, 2 * 86400, 7 * 86400, 14 * 86400, 30 * 86400, 91 * 86400];

class ChartPanel {
  constructor(host, toolbar) {
    this.host = host;
    this.toolbar = toolbar;
    this.charts = [];
    this.drag = null;
    this.ro = new ResizeObserver(debounce(() => this.redraw(), 60));
    this.ro.observe(host);
  }

  get view() {
    const d = S.data;
    if (!S.view) {
      const t0 = d.t[0], t1 = d.t[d.n - 1];
      const pad = Math.max(1, (t1 - t0) * 0.01);
      return { t0: t0 - pad, t1: t1 + pad, full: true };
    }
    return S.view;
  }
  x(t, w) { const v = this.view; return PADL + ((t - v.t0) / (v.t1 - v.t0)) * (w - PADL - PADR); }
  tAt(px, w) { const v = this.view; return v.t0 + ((px - PADL) / (w - PADL - PADR)) * (v.t1 - v.t0); }
  nearest(t) {
    const a = S.data.t;
    const k = lowerBound(a, t);
    if (k <= 0) return 0;
    if (k >= a.length) return a.length - 1;
    return t - a[k - 1] < a[k] - t ? k - 1 : k;
  }

  specs() {
    const d = S.data;
    const out = [{ kind: "timeline", key: "timeline", label: null, height: 52 }];
    for (const s of d.series) {
      if (!s.values.some((v) => v != null)) continue;
      out.push({ kind: "line", key: s.key, label: `${s.label} (${s.unit})`, unit: s.unit,
        lines: [{ name: s.label, values: s.values, color: "--series-1" }], threshold: s.key === "luma" ? d.dark_threshold : null });
    }
    if (d.report && d.report.series.dx.some((v) => v != null)) {
      out.push({ kind: "line", key: "offset", label: "Stabilization offset (px)", unit: "px",
        lines: [{ name: "dx", values: d.report.series.dx, color: "--series-1" }, { name: "dy", values: d.report.series.dy, color: "--series-2" }] });
    }
    return out;
  }

  rebuild() {
    this.host.replaceChildren();
    this.charts = [];
    const all = this.specs();
    this.renderToolbar(all);
    for (const spec of all) {
      if (spec.kind !== "timeline" && S.hidden.has(spec.key)) continue;
      this.charts.push(this.makeChart(spec));
    }
    this.redraw();
  }

  renderToolbar(all) {
    const d = S.data;
    const tb = this.toolbar;
    const repSel = h("select", { title: "Render report CSV used for dx/dy and dropped-frame marks", onchange: async (e) => {
      S.reportWanted = e.target.value;
      await loadFrames(S.reportWanted);
      this.rebuild();
    } }, h("option", { value: "none" }, "no render report"), (d.reports || []).map((r) => h("option", { value: r }, r)));
    repSel.value = d.report ? d.report.name : "none";
    const chips = all.filter((s) => s.kind !== "timeline").map((s) => h("label", { class: "check", style: "font-size:12px" },
      h("input", { type: "checkbox", checked: !S.hidden.has(s.key), onchange: (e) => {
        if (e.target.checked) S.hidden.delete(s.key); else S.hidden.add(s.key);
        localStorage.setItem("hiddenCharts", JSON.stringify([...S.hidden]));
        this.rebuild();
      } }), s.label.replace(/ \(.*\)$/, "")));
    tb.replaceChildren(...[
      h("button", { id: "zoomReset", class: S.view ? "" : "hidden", onclick: () => { S.view = null; this.redraw(); } }, "Reset zoom"),
      h("span", { class: "muted" }, "Drag on a chart to zoom · double-click to reset · click to select"),
      h("div", { class: "spacer" }),
      h("span", { class: "legend-item" }, h("span", { class: "swatch", style: `background:${cssVar("--gap-flag")}` }), "gap"),
      h("span", { class: "legend-item" }, h("span", { class: "swatch", style: `background:${cssVar("--gap-sched")}` }), "scheduled off"),
      (d.gaps.n_dark_gaps || (d.skipped || []).length) ? h("span", { class: "legend-item" }, h("span", { class: "swatch", style: `background:${cssVar("--gap-dark")}` }), "lights off (skipped)") : null,
      h("span", { class: "legend-item" }, h("span", { class: "swatch", style: `background:${cssVar("--dark-frame")}` }), "dark"),
      d.report ? h("span", { class: "legend-item" }, h("span", { class: "swatch", style: `background:${cssVar("--crit")}` }), "dropped") : null,
      h("span", { class: "legend-item" }, h("span", { class: "swatch", style: `background:${cssVar("--note")}` }), "note"),
      (d.events || []).length ? h("span", { class: "legend-item", title: "Calibrations, settings changes, pauses, clock sets, restarts (events.csv)" }, h("span", { class: "swatch", style: `background:${cssVar("--event")}` }), "device event") : null,
      (d.trigger || []).includes("manual") ? h("span", { class: "legend-item" }, h("span", { class: "swatch", style: `background:${cssVar("--manual")}` }), "manual shot") : null,
      repSel,
      h("details", { style: "width:100%" }, h("summary", null, "Charts shown"), h("div", { class: "row" }, chips)),
      d.luma_pending ? h("span", { class: "muted", style: "width:100%" }, `Computing thumbnails/brightness: ${d.n - d.luma_pending}/${d.n}...`) : null,
    ].filter(Boolean));
  }

  makeChart(spec) {
    const c = { spec, h: spec.height || 86 };
    const title = spec.label ? h("div", { class: "ctitle" }, spec.label,
      spec.lines && spec.lines.length > 1 ? spec.lines.map((l) => h("span", { class: "legend-item", style: "margin-left:10px" },
        h("span", { class: "swatch line", style: `background:${cssVar(l.color)}` }), l.name)) : null) : null;
    c.base = h("canvas");
    c.over = h("canvas", { class: "overlay", "aria-label": spec.label || "timeline" });
    c.el = h("div", { class: "chart" + (spec.kind === "timeline" ? " timeline" : "") }, title, c.base, c.over);
    this.host.append(c.el);
    const pos = (e) => { const r = c.over.getBoundingClientRect(); return { px: e.clientX - r.left, py: e.clientY - r.top, w: r.width }; };
    c.over.addEventListener("mousemove", (e) => {
      const { px, w } = pos(e);
      if (this.drag && this.drag.chart === c) {
        this.drag.x1 = px;
        if (spec.kind === "timeline") { setFrame(this.nearest(this.tAt(px, w))); return; }
        this.overlay();
        return;
      }
      const i = this.nearest(this.tAt(px, w));
      S.hover = i;
      showFrame(i);
      this.tooltip(c, i, e, px, w);
      this.overlay();
    });
    c.over.addEventListener("mouseleave", () => {
      S.hover = null;
      $("#tooltip").classList.add("hidden");
      if (!this.drag) { showFrame(); this.overlay(); }
    });
    c.over.addEventListener("mousedown", (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      const { px, w } = pos(e);
      this.drag = { chart: c, x0: px, x1: px, w };
      if (spec.kind === "timeline") { S.hover = null; setFrame(this.nearest(this.tAt(px, w))); }
      const up = (ev) => {
        window.removeEventListener("mouseup", up);
        const dr = this.drag; this.drag = null;
        if (!dr) return;
        if (spec.kind !== "timeline") {
          if (Math.abs(dr.x1 - dr.x0) > 5) {
            const a = this.tAt(Math.min(dr.x0, dr.x1), dr.w), b = this.tAt(Math.max(dr.x0, dr.x1), dr.w);
            if (b - a > 1) { S.view = { t0: a, t1: b }; this.redraw(); }
          } else {
            S.hover = null;
            setFrame(this.nearest(this.tAt(dr.x0, dr.w)));
          }
        }
        this.overlay();
      };
      window.addEventListener("mouseup", up);
    });
    c.over.addEventListener("dblclick", () => { S.view = null; this.redraw(); });
    c.over.addEventListener("wheel", (e) => {
      if (!e.ctrlKey) return;  // ctrl+wheel zooms around the cursor
      e.preventDefault();
      const { px, w } = pos(e);
      const v = this.view, t = this.tAt(px, w), k = e.deltaY > 0 ? 1.25 : 0.8;
      S.view = { t0: t - (t - v.t0) * k, t1: t + (v.t1 - t) * k };
      this.redraw();
    }, { passive: false });
    return c;
  }

  redraw() {
    if (!this.host.isConnected) return;
    const zr = $("#zoomReset");
    if (zr) zr.classList.toggle("hidden", !S.view);
    for (const c of this.charts) this.drawBase(c);
    this.overlay();
  }

  size(c, canvas) {
    const w = this.host.clientWidth, dpr = window.devicePixelRatio || 1;
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(c.h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(c.h * dpr);
      canvas.style.height = c.h + "px";
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, c.h);
    return { ctx, w };
  }

  plotBox(c) {
    return c.spec.kind === "timeline" ? { top: 20, bottom: c.h - 6 } : { top: 18, bottom: c.h - 6 };
  }

  drawBands(ctx, w, top, bottom) {
    const d = S.data;
    for (const g of d.gaps.gaps || []) {
      const x0 = Math.max(PADL, this.x(g.start, w)), x1 = Math.min(w - PADR, this.x(g.end, w));
      if (x1 <= x0) continue;
      ctx.fillStyle = cssVar(g.kind === "dark" ? "--gap-dark" : g.kind === "scheduled" || (!g.kind && g.scheduled) ? "--gap-sched" : "--gap-flag");
      ctx.fillRect(x0, top, x1 - x0, bottom - top);
    }
    ctx.save();
    ctx.setLineDash([4, 3]);
    ctx.strokeStyle = cssVar("--note");
    ctx.lineWidth = 1;
    for (const a of S.anns) {
      const x = this.x(a.t, w);
      if (x < PADL || x > w - PADR) continue;
      ctx.beginPath(); ctx.moveTo(Math.round(x) + 0.5, top); ctx.lineTo(Math.round(x) + 0.5, bottom); ctx.stroke();
    }
    ctx.restore();
    // device events (events.csv): solid lines, distinct from the dashed note lines
    ctx.save();
    ctx.strokeStyle = cssVar("--event");
    ctx.globalAlpha = 0.7;
    ctx.lineWidth = 1.5;
    for (const e of d.events || []) {
      const x = this.x(e.t, w);
      if (x < PADL || x > w - PADR) continue;
      ctx.beginPath(); ctx.moveTo(Math.round(x) + 0.5, top); ctx.lineTo(Math.round(x) + 0.5, bottom); ctx.stroke();
    }
    ctx.restore();
  }

  timeTicks(w) {
    const v = this.view, span = v.t1 - v.t0;
    const target = Math.max(2, (w - PADL - PADR) / 95);
    const step = TIME_STEPS.find((s) => span / s <= target) || TIME_STEPS[TIME_STEPS.length - 1];
    const o = S.data.offMain * 60;
    const ticks = [];
    for (let t = Math.ceil((v.t0 + o) / step) * step - o; t <= v.t1; t += step) {
      const p = localParts(t, S.data.offMain);
      ticks.push({ t, label: step >= 86400 || p.tod === 0 ? p.md : p.hm, major: p.tod === 0 });
    }
    return ticks;
  }

  drawBase(c) {
    const { ctx, w } = this.size(c, c.base);
    const { top, bottom } = this.plotBox(c);
    const d = S.data;
    const text2 = cssVar("--text-2");
    ctx.font = "11px system-ui, sans-serif";
    // vertical time grid
    const ticks = this.timeTicks(w);
    ctx.strokeStyle = cssVar("--grid");
    ctx.lineWidth = 1;
    for (const tk of ticks) {
      const x = Math.round(this.x(tk.t, w)) + 0.5;
      ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, bottom); ctx.stroke();
    }
    this.drawBands(ctx, w, top, bottom);
    const v = this.view;
    const i0 = Math.max(0, lowerBound(d.t, v.t0) - 1), i1 = Math.min(d.n - 1, lowerBound(d.t, v.t1));
    if (c.spec.kind === "timeline") {
      ctx.fillStyle = text2;
      ctx.textBaseline = "top";
      ctx.textAlign = "center";
      for (const tk of ticks) {
        const x = this.x(tk.t, w);
        if (x < PADL + 12 || x > w - PADR - 12) continue;
        ctx.fillText(tk.label, x, 2);
      }
      ctx.textAlign = "left";
      ctx.fillText("local", 4, 2);
      ctx.fillText(`${d.n} frames`, 4, top + 8);
      const s1 = cssVar("--series-1"), dk = cssVar("--dark-frame"), cr = cssVar("--crit"), mn = cssVar("--manual");
      ctx.globalAlpha = 0.65;
      for (let i = i0; i <= i1; i++) {
        const x = Math.round(this.x(d.t[i], w)) + 0.5;
        const rs = reportStatus(i);
        ctx.strokeStyle = rs && rs !== "kept" && rs !== "dropped:dark" ? cr : isDark(i) || rs === "dropped:dark" ? dk : isManual(i) ? mn : s1;
        ctx.beginPath(); ctx.moveTo(x, top + 4); ctx.lineTo(x, bottom - 4); ctx.stroke();
      }
      // manual (test) shots also get a dot below the strip
      ctx.fillStyle = mn;
      for (let i = i0; i <= i1; i++) {
        if (!isManual(i)) continue;
        ctx.beginPath(); ctx.arc(this.x(d.t[i], w), bottom - 1, 2, 0, 7); ctx.fill();
      }
      // slots the camera skipped because it was dark (skipped.csv): short ticks
      ctx.strokeStyle = dk;
      for (const sk of d.skipped || []) {
        if (sk.t < v.t0 || sk.t > v.t1) continue;
        const x = Math.round(this.x(sk.t, w)) + 0.5;
        ctx.beginPath(); ctx.moveTo(x, bottom - 9); ctx.lineTo(x, bottom - 4); ctx.stroke();
      }
      ctx.globalAlpha = 1;
      ctx.fillStyle = cssVar("--note");
      for (const a of S.anns) {
        const x = this.x(a.t, w);
        if (x < PADL || x > w - PADR) continue;
        ctx.beginPath(); ctx.moveTo(x - 5, top - 1); ctx.lineTo(x + 5, top - 1); ctx.lineTo(x, top + 6); ctx.closePath(); ctx.fill();
      }
      ctx.fillStyle = cssVar("--event");  // device events: diamonds (notes are triangles)
      for (const e of d.events || []) {
        const x = this.x(e.t, w), yc = (top + bottom) / 2;
        if (x < PADL || x > w - PADR) continue;
        ctx.beginPath(); ctx.moveTo(x, yc - 6); ctx.lineTo(x + 5, yc); ctx.lineTo(x, yc + 6); ctx.lineTo(x - 5, yc); ctx.closePath(); ctx.fill();
      }
      return;
    }
    // value domain over the visible range
    let lo = Infinity, hi = -Infinity;
    for (const ln of c.spec.lines) for (let i = i0; i <= i1; i++) { const y = ln.values[i]; if (y != null) { if (y < lo) lo = y; if (y > hi) hi = y; } }
    if (c.spec.threshold != null && lo !== Infinity) { lo = Math.min(lo, c.spec.threshold); }
    if (lo === Infinity) {
      ctx.fillStyle = text2;
      ctx.fillText("no data in view", PADL + 8, (top + bottom) / 2);
      return;
    }
    if (hi - lo < 1e-9) { const p = Math.abs(hi) * 0.05 || 1; lo -= p; hi += p; }
    const pad = (hi - lo) * 0.08; lo -= pad; hi += pad;
    const yTicks = niceTicks(lo, hi, 3);
    const y = (val) => bottom - ((val - lo) / (hi - lo)) * (bottom - top);
    c.y = y;
    // horizontal grid + labels
    ctx.fillStyle = text2;
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (const val of yTicks) {
      const yy = Math.round(y(val)) + 0.5;
      ctx.strokeStyle = cssVar("--grid");
      ctx.beginPath(); ctx.moveTo(PADL, yy); ctx.lineTo(w - PADR, yy); ctx.stroke();
      ctx.fillText(fmtNum(val), PADL - 6, yy);
    }
    ctx.textAlign = "left";
    if (c.spec.threshold != null) {
      ctx.save(); ctx.setLineDash([2, 3]); ctx.strokeStyle = cssVar("--dark-frame");
      const yy = Math.round(y(c.spec.threshold)) + 0.5;
      ctx.beginPath(); ctx.moveTo(PADL, yy); ctx.lineTo(w - PADR, yy); ctx.stroke(); ctx.restore();
    }
    ctx.save();
    ctx.beginPath(); ctx.rect(PADL, top - 2, w - PADL - PADR, bottom - top + 4); ctx.clip();
    for (const ln of c.spec.lines) {
      ctx.strokeStyle = cssVar(ln.color);
      ctx.lineWidth = 1.6;
      ctx.lineJoin = "round";
      ctx.beginPath();
      let pen = false, bx = null, bmin = 0, bmax = 0, blast = 0;
      const flush = () => { if (bx != null) { ctx.lineTo(bx, bmin); ctx.lineTo(bx, bmax); ctx.lineTo(bx, blast); } bx = null; };
      for (let i = i0; i <= i1; i++) {
        const val = ln.values[i];
        if (val == null) { flush(); pen = false; continue; }
        const px = Math.round(this.x(d.t[i], w)), py = y(val);
        if (!pen) { flush(); ctx.moveTo(px, py); pen = true; bx = px; bmin = bmax = blast = py; }
        else if (px === bx) { bmin = Math.min(bmin, py); bmax = Math.max(bmax, py); blast = py; }
        else { flush(); ctx.lineTo(px, py); bx = px; bmin = bmax = blast = py; }
        if (d.gapAfter.has(i)) { flush(); pen = false; }
      }
      flush();
      ctx.stroke();
      // isolated points (no neighbours) get a dot so they stay visible
      ctx.fillStyle = cssVar(ln.color);
      for (let i = i0; i <= i1; i++) {
        const val = ln.values[i];
        if (val == null) continue;
        const prevOk = i > 0 && ln.values[i - 1] != null && !d.gapAfter.has(i - 1);
        const nextOk = i < d.n - 1 && ln.values[i + 1] != null && !d.gapAfter.has(i);
        if (!prevOk && !nextOk) { ctx.beginPath(); ctx.arc(this.x(d.t[i], w), y(val), 2.5, 0, 7); ctx.fill(); }
      }
    }
    // dark / dropped markers along the bottom edge
    const dk = cssVar("--dark-frame"), cr = cssVar("--crit");
    for (let i = i0; i <= i1; i++) {
      const rs = reportStatus(i);
      const dropped = rs && rs !== "kept" && rs !== "dropped:dark";
      if (!dropped && !isDark(i) && rs !== "dropped:dark") continue;
      ctx.fillStyle = dropped ? cr : dk;
      ctx.fillRect(Math.round(this.x(d.t[i], w)) - 1, bottom - 3, 3, 3);
    }
    ctx.restore();
  }

  overlay() {
    if (!this.host.isConnected) return;
    const d = S.data;
    for (const c of this.charts) {
      const { ctx, w } = this.size(c, c.over);
      const { top, bottom } = this.plotBox(c);
      const xc = this.x(d.t[S.cur], w);
      if (this.drag && this.drag.chart === c && c.spec.kind !== "timeline") {
        ctx.fillStyle = cssVar("--accent");
        ctx.globalAlpha = 0.15;
        ctx.fillRect(Math.min(this.drag.x0, this.drag.x1), top, Math.abs(this.drag.x1 - this.drag.x0), bottom - top);
        ctx.globalAlpha = 1;
      }
      if (S.hover != null && S.hover !== S.cur) {
        const xh = Math.round(this.x(d.t[S.hover], w)) + 0.5;
        ctx.save(); ctx.setLineDash([3, 3]); ctx.strokeStyle = cssVar("--text-2"); ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(xh, top); ctx.lineTo(xh, bottom); ctx.stroke(); ctx.restore();
        this.dots(c, ctx, S.hover, w, 3.5);
      }
      if (xc >= PADL - 1 && xc <= w - PADR + 1) {
        ctx.strokeStyle = cssVar("--cursor");
        ctx.lineWidth = 1.5;
        ctx.beginPath(); ctx.moveTo(xc, top - (c.spec.kind === "timeline" ? 4 : 0)); ctx.lineTo(xc, bottom); ctx.stroke();
        if (c.spec.kind === "timeline") {
          ctx.fillStyle = cssVar("--cursor");
          ctx.beginPath(); ctx.arc(xc, (top + bottom) / 2, 5, 0, 7); ctx.fill();
          ctx.strokeStyle = cssVar("--surface"); ctx.lineWidth = 2; ctx.stroke();
        } else this.dots(c, ctx, S.cur, w, 4);
      }
    }
  }

  dots(c, ctx, i, w, r) {
    if (!c.y || !c.spec.lines) return;
    for (const ln of c.spec.lines) {
      const val = ln.values[i];
      if (val == null) continue;
      ctx.fillStyle = cssVar(ln.color);
      ctx.strokeStyle = cssVar("--surface");
      ctx.lineWidth = 2;
      ctx.beginPath(); ctx.arc(this.x(S.data.t[i], w), c.y(val), r, 0, 7); ctx.fill(); ctx.stroke();
    }
  }

  tooltip(c, i, e, px, w) {
    const d = S.data, tt = $("#tooltip");
    const kids = [h("div", { class: "tt-time" }, `#${i + 1}  ${fmtLocal(d.local[i])}`)];
    if (c.spec.lines) {
      for (const ln of c.spec.lines) {
        kids.push(h("div", null, c.spec.lines.length > 1 ? `${ln.name}: ` : "", h("span", { class: "tt-val" }, fmtNum(ln.values[i])), ` ${c.spec.unit || ""}`));
      }
    }
    const flags = [];
    if (isDark(i)) flags.push("dark frame");
    if (isManual(i)) flags.push("manual shot (not scheduled)");
    const rs = reportStatus(i);
    if (rs && rs !== "kept") flags.push(rs);
    const g = (d.gaps.gaps || []).find((g) => g.after === i || g.after === i - 1);
    if (g) {
      const kind = g.kind === "dark" ? `lights off (${g.skipped} skipped slot${g.skipped === 1 ? "" : "s"} in skipped.csv)` : g.kind === "scheduled" || (!g.kind && g.scheduled) ? "scheduled off-period" : `gap, ${g.missed} missed`;
      flags.push(`${fmtDur(g.duration_s)} ${g.after === i ? "after" : "before"}: ${kind}`);
    }
    for (const f of flags) kids.push(h("div", { class: "muted" }, f));
    for (const a of S.anns) {
      if (Math.abs(this.x(a.t, w) - px) <= 6) kids.push(h("div", { class: "note-chip" }, a.text));
    }
    for (const ev of d.events || []) {
      if (Math.abs(this.x(ev.t, w) - px) <= 6) kids.push(h("div", { class: "event-chip", title: ev.event }, `${fmtLocal(ev.local || ev.utc)}  ${eventText(ev)}`));
    }
    tt.replaceChildren(...kids);
    tt.classList.remove("hidden");
    const r = tt.getBoundingClientRect();
    let left = e.clientX + 14, top = e.clientY + 14;
    if (left + r.width > window.innerWidth - 8) left = e.clientX - r.width - 14;
    if (top + r.height > window.innerHeight - 8) top = e.clientY - r.height - 14;
    tt.style.left = left + "px";
    tt.style.top = top + "px";
  }
}

// ---------------------------------------------------------------------------------------------
// compare tab

function closestOnDate(date, tod) {
  const d = S.data;
  let best = null, bestDiff = Infinity;
  for (let i = 0; i < d.n; i++) {
    if (d.local[i].slice(0, 10) !== date) continue;
    if (isDark(i)) continue;
    const t = +d.local[i].slice(11, 13) * 60 + +d.local[i].slice(14, 16);
    const diff = Math.abs(t - tod);
    if (diff < bestDiff) { bestDiff = diff; best = i; }
  }
  if (best == null) { const k = d.dates.find((x) => x.date === date); best = k ? k.first : 0; }
  return best;
}
const todOf = (i) => +S.data.local[i].slice(11, 13) * 60 + +S.data.local[i].slice(14, 16);

function renderCompare(body) {
  const d = S.data;
  if (!S.cmp) {
    let a = 0;
    while (a < d.n - 1 && isDark(a)) a++;
    S.cmp = { a, b: S.cur, mode: "side", pos: 50, opacity: 50 };
    if (S.cmp.b === a) S.cmp.b = d.n - 1;
  }
  const C = S.cmp;
  const side = (key, label) => {
    const range = h("input", { type: "range", min: 0, max: d.n - 1, value: C[key] });
    const dateSel = h("select", null, d.dates.map((x) => h("option", { value: x.date }, x.date)));
    const lab = h("span", { class: "mono" });
    const sync = () => { range.value = C[key]; dateSel.value = d.local[C[key]].slice(0, 10); lab.textContent = `#${C[key] + 1}  ${fmtLocal(d.local[C[key]])}`; };
    range.addEventListener("input", () => { C[key] = +range.value; sync(); update(true); });
    range.addEventListener("change", () => update(false));
    dateSel.addEventListener("change", () => { C[key] = closestOnDate(dateSel.value, todOf(C[key === "a" ? "b" : "a"])); sync(); update(false); });
    const card = h("div", { class: "card" },
      h("div", { class: "row" }, h("strong", null, label), lab, h("div", { class: "spacer" }),
        h("label", null, "day"), dateSel,
        h("button", { title: "Use the frame selected in Review", onclick: () => { C[key] = S.cur; sync(); update(false); } }, "current"),
        h("button", { onclick: () => { C[key] = Math.max(0, C[key] - 1); sync(); update(false); } }, "◀"),
        h("button", { onclick: () => { C[key] = Math.min(d.n - 1, C[key] + 1); sync(); update(false); } }, "▶")),
      range);
    card.sync = sync;
    return card;
  };
  const A = side("a", "A"), B = side("b", "B");
  const modeBtns = h("div", { class: "row" });
  const modes = [["side", "Side by side"], ["swipe", "Swipe"], ["blend", "Blend"], ["diff", "Difference"]];
  const slider = h("input", { type: "range", min: 0, max: 100, value: 50, style: "width:220px" });
  const sliderLab = h("label");
  const drawModes = () => {
    modeBtns.replaceChildren(...modes.map(([k, l]) => h("button", { class: C.mode === k ? "active" : "", onclick: () => { C.mode = k; drawModes(); buildStage(); } }, l)),
      h("div", { class: "spacer" }), sliderLab, slider,
      h("button", { title: "B = same time of day as A on the last day", onclick: () => { C.b = closestOnDate(d.dates[d.dates.length - 1].date, todOf(C.a)); B.sync(); update(false); } }, "B = last day, same time as A"));
    const show = C.mode === "swipe" || C.mode === "blend";
    slider.classList.toggle("hidden", !show); sliderLab.classList.toggle("hidden", !show);
    sliderLab.textContent = C.mode === "blend" ? "B opacity" : "split";
    slider.value = C.mode === "blend" ? C.opacity : C.pos;
  };
  slider.addEventListener("input", () => { if (C.mode === "blend") C.opacity = +slider.value; else C.pos = +slider.value; applyStage(); });
  const stage = h("div", { class: "stage" });
  let imgA, imgB, over, line;
  const buildStage = () => {
    imgA = h("img", { alt: "frame A", draggable: "false" });
    imgB = h("img", { alt: "frame B", draggable: "false" });
    stage.className = "stage" + (C.mode === "side" ? " side-by-side" : "");
    if (C.mode === "side") {
      stage.replaceChildren(h("div", { class: "pane" }, imgA, h("div", { class: "tag", style: "left:8px", id: "tagA" })),
        h("div", { class: "pane" }, imgB, h("div", { class: "tag", style: "left:8px", id: "tagB" })));
      over = line = null;
    } else {
      over = h("div", { class: "over" }, imgB);
      line = C.mode === "swipe" ? h("div", { class: "swipe-line" }) : null;
      stage.replaceChildren(imgA, over, line, h("div", { class: "tag", style: "left:8px", id: "tagA" }), h("div", { class: "tag", style: "right:8px", id: "tagB" }));
    }
    update(false);
  };
  const applyStage = () => {
    if (!over) return;
    over.style.clipPath = C.mode === "swipe" ? `inset(0 0 0 ${C.pos}%)` : "";
    over.style.opacity = C.mode === "blend" ? C.opacity / 100 : 1;
    over.style.mixBlendMode = C.mode === "diff" ? "difference" : "normal";
    if (line) line.style.left = `calc(${C.pos}% - 1px)`;
  };
  const setImg = (img, i, fast) => {
    img.src = thumbUrl(i);
    if (!fast) {
      const im = new Image();
      im.onload = () => { if (img.isConnected && img.dataset.want === String(i)) img.src = im.src; };
      img.dataset.want = String(i);
      im.src = imageUrl(i);
    }
  };
  const update = (fast) => {
    if (!imgA) return;
    setImg(imgA, C.a, fast);
    setImg(imgB, C.b, fast);
    const ta = $("#tagA"), tb = $("#tagB");
    if (ta) ta.textContent = `A  ${fmtLocal(d.local[C.a])}`;
    if (tb) tb.textContent = `B  ${fmtLocal(d.local[C.b])}`;
    applyStage();
  };
  let dragging = false;
  const swipeTo = (e) => { const r = stage.getBoundingClientRect(); C.pos = Math.min(100, Math.max(0, ((e.clientX - r.left) / r.width) * 100)); slider.value = C.pos; applyStage(); };
  stage.addEventListener("mousedown", (e) => { if (C.mode === "swipe") { dragging = true; swipeTo(e); } });
  window.addEventListener("mousemove", (e) => { if (dragging) swipeTo(e); });
  window.addEventListener("mouseup", () => { dragging = false; });
  body.append(h("div", { class: "compare-ctl" }, A, B), modeBtns, h("div", { style: "height:8px" }), stage,
    h("p", { class: "muted" }, "Images load as thumbnails while dragging, then at full resolution. Swipe: drag on the image."));
  A.sync(); B.sync(); drawModes(); buildStage();
}

// ---------------------------------------------------------------------------------------------
// videos tab

async function renderVideos(body) {
  body.append(h("p", { class: "muted" }, "Loading renders..."));
  let vids;
  try { vids = (await api(`/api/ds/${S.ds.id}/videos`)).videos; } catch (e) { body.replaceChildren(h("p", { class: "err" }, e.message)); return; }
  if (S.tab !== "videos") return;
  if (!vids.length) {
    body.replaceChildren(h("div", { class: "empty" }, h("p", null, "No rendered videos in renders/ yet."),
      h("a", { class: "btn", href: `#/ds/${S.ds.id}/render/${S.cur}` }, "Render one")));
    return;
  }
  const list = h("div", { class: "vlist" });
  const player = h("div");
  const select = (v, item) => {
    for (const el of list.children) el.classList.remove("on");
    item.classList.add("on");
    showPlayer(player, v);
  };
  vids.forEach((v, k) => {
    const item = h("div", { class: "card vitem" }, h("div", { class: "n" }, v.name),
      h("div", { class: "muted" }, `${v.width || "?"}×${v.height || "?"} · ${v.fps ? v.fps + " fps" : ""} · ${fmtDur(v.duration_s)} · ${fmtBytes(v.size)}`),
      h("div", { class: "muted" }, v.mtime.replace("T", " ").replace("Z", " UTC")));
    item.addEventListener("click", () => select(v, item));
    list.append(item);
    if (k === 0) setTimeout(() => select(v, item));
  });
  body.replaceChildren(h("div", { class: "videos" }, list, player));
}

function showPlayer(host, v) {
  const fps = v.fps || (v.params && v.params.options && v.params.options.fps) || 30;
  const src = `/api/ds/${S.ds.id}/video/${encodeURIComponent(v.name)}`;
  const video = h("video", { controls: true, preload: "auto", src });
  const counter = h("span", { class: "mono" });
  const frameOf = () => Math.floor(video.currentTime * fps + 1e-3);
  const upd = () => { counter.textContent = `frame ${frameOf()} / ${Math.round((v.duration_s || 0) * fps)}  ·  ${video.currentTime.toFixed(3)} s`; };
  video.addEventListener("timeupdate", upd);
  video.addEventListener("seeked", upd);
  const step = (n) => { video.pause(); video.currentTime = Math.max(0, (frameOf() + n + 0.5) / fps); };
  const rate = h("select", { onchange: (e) => { video.playbackRate = +e.target.value; } },
    [0.1, 0.25, 0.5, 1, 2, 4].map((r) => h("option", { value: r }, `${r}×`)));
  rate.value = "1";
  const p = v.params;
  const opts = p && p.options ? Object.entries(p.options).map(([k, val]) => h("tr", null, h("td", null, k), h("td", null, Array.isArray(val) ? val.join(",") : String(val)))) : [];
  const useReport = async () => {
    S.reportWanted = v.report;
    await loadFrames(v.report);
    toast(`Charts now use ${v.report}`);
  };
  host.replaceChildren(video,
    h("div", { class: "controls" },
      h("button", { title: "Previous frame", onclick: () => step(-1) }, "◀ 1 frame"),
      h("button", { onclick: () => (video.paused ? video.play() : video.pause()) }, "Play/Pause"),
      h("button", { title: "Next frame", onclick: () => step(1) }, "1 frame ▶"),
      h("label", null, "speed"), rate, counter,
      h("div", { class: "spacer" }),
      h("a", { class: "btn", href: src, download: v.name }, "Download"),
      v.report ? h("a", { class: "btn", href: fileUrl("renders/" + v.report, true) }, "Report CSV") : null,
      v.report ? h("button", { onclick: useReport, title: "Show this render's dx/dy and dropped frames on the Review charts" }, "Use report in charts") : null),
    h("div", { class: "card", style: "padding:10px 12px" },
      h("h3", null, "Render parameters"),
      p ? h("table", { class: "meta-table" }, h("tr", null, h("td", null, "created"), h("td", null, p.created || "-")),
        h("tr", null, h("td", null, "duration"), h("td", null, p.duration_s != null ? fmtDur(p.duration_s) : "-")), opts) : h("p", { class: "muted" }, "No params JSON next to this video (rendered outside the dashboard)."),
      p && p.command ? h("pre", null, p.command) : null,
      v.comment ? h("div", null, h("div", { class: "muted", style: "margin-top:6px" }, "Embedded comment (mp4 metadata):"), h("pre", null, v.comment)) : null));
  upd();
}

// ---------------------------------------------------------------------------------------------
// render tab

function regionFor(W, H, crop, aspect) {  // mirror of trellis_render.cli._region
  let [x, y, cw, ch] = crop || [0, 0, W, H];
  x = Math.min(x, W - 1); y = Math.min(y, H - 1);
  cw = Math.min(cw, W - x); ch = Math.min(ch, H - y);
  if (cw / ch > aspect) { const nw = Math.max(1, Math.round(ch * aspect)); x += Math.floor((cw - nw) / 2); cw = nw; }
  else { const nh = Math.max(1, Math.round(cw / aspect)); y += Math.floor((ch - nh) / 2); ch = nh; }
  return [x, y, cw, ch];
}

function renderRender(body) {
  const d = S.data, ds = S.ds;
  const first = d.local[0].slice(0, 10), last = d.local[d.n - 1].slice(0, 10);
  const now = new Date();
  const p2 = (n) => String(n).padStart(2, "0");
  const defName = `render_${now.getFullYear()}${p2(now.getMonth() + 1)}${p2(now.getDate())}_${p2(now.getHours())}${p2(now.getMinutes())}`;
  const f = (label, input, full) => h("div", { class: "field" + (full ? " full" : "") }, h("label", null, label), input);
  const el = {
    name: h("input", { value: defName, pattern: "[A-Za-z0-9][A-Za-z0-9_.-]*" }),
    size: h("select", null, [["3840x2160", "3840×2160 (4K)"], ["2560x1440", "2560×1440"], ["1920x1080", "1920×1080"], ["1280x720", "1280×720"], ["640x360", "640×360 (preview)"], ["custom", "custom..."]].map(([v, l]) => h("option", { value: v }, l))),
    customSize: h("input", { placeholder: "WxH (even)", class: "hidden" }),
    fps: h("input", { type: "number", value: 30, min: 1, max: 240, step: "any" }),
    interpolate: h("select", null, [1, 2, 3, 4].map((n) => h("option", { value: n }, n === 1 ? "off" : `${n}× (minterpolate)`))),
    codec: h("select", null, h("option", { value: "h264" }, "H.264"), h("option", { value: "h265" }, "H.265 / HEVC")),
    crf: h("input", { type: "number", value: 18, min: 0, max: 51 }),
    start: h("input", { type: "date", value: first, min: first, max: last }),
    end: h("input", { type: "date", value: last, min: first, max: last }),
    useHours: h("input", { type: "checkbox" }),
    h0: h("input", { type: "time", value: "07:00" }),
    h1: h("input", { type: "time", value: "21:00" }),
    every: h("input", { type: "number", value: 1, min: 1 }),
    minb: h("input", { type: "number", value: 10, min: 0, max: 255, step: "any" }),
    deflicker: h("select", null, ["smooth", "flat", "off"].map((v) => h("option", { value: v }, v))),
    window: h("input", { type: "number", value: 15, min: 1, max: 999 }),
    stabilize: h("input", { type: "checkbox", checked: true }),
    scheduledOnly: h("input", { type: "checkbox", checked: true }),
    overlay: h("input", { type: "checkbox" }),
    overwrite: h("input", { type: "checkbox" }),
    cx: h("input", { type: "number", min: 0 }), cy: h("input", { type: "number", min: 0 }),
    cw: h("input", { type: "number", min: 2 }), ch: h("input", { type: "number", min: 2 }),
    lockAspect: h("input", { type: "checkbox", checked: true }),
  };
  el.size.value = "3840x2160";
  el.size.addEventListener("change", () => { el.customSize.classList.toggle("hidden", el.size.value !== "custom"); drawCrop(); });
  el.customSize.addEventListener("input", drawCrop);
  const sizeVal = () => (el.size.value === "custom" ? el.customSize.value.trim() : el.size.value);
  const aspect = () => { const m = /^(\d+)x(\d+)$/i.exec(sizeVal()); return m ? +m[1] / +m[2] : 16 / 9; };
  S.renderForm = { el, aspect };
  for (const k of ["cx", "cy", "cw", "ch"]) el[k].addEventListener("input", () => {
    const v = [el.cx, el.cy, el.cw, el.ch].map((x) => +x.value);
    S.crop = v.every((n, j) => isFinite(n) && (j < 2 ? n >= 0 : n > 1)) && el.cw.value !== "" ? v : null;
    drawCrop();
  });

  const progress = h("div", { class: "progress" }, h("div", { id: "jobBar" }));
  const jobBox = h("div", { class: "card", id: "jobBox", style: "padding:10px 12px" }, h("h3", null, "Job"),
    h("div", { id: "jobStatus", class: "muted" }, "No render running."), progress,
    h("div", { class: "row", style: "margin-top:6px" }, h("button", { class: "danger", id: "cancelBtn", onclick: async () => { await api("/api/job/cancel", { method: "POST" }); pollJob(); } }, "Cancel")),
    h("pre", { class: "job-log", id: "jobLog" }));

  const submit = async (e) => {
    e.preventDefault();
    const opts = {
      name: el.name.value.trim(), size: sizeVal(), fps: el.fps.value, interpolate: +el.interpolate.value, codec: el.codec.value,
      crf: el.crf.value, start: el.start.value !== first ? el.start.value : "", end: el.end.value !== last ? el.end.value : "",
      hours: el.useHours.checked ? `${el.h0.value}-${el.h1.value}` : "", every: el.every.value, min_brightness: el.minb.value,
      deflicker: el.deflicker.value, deflicker_window: el.window.value, stabilize: el.stabilize.checked, overlay: el.overlay.checked,
      crop: S.crop, overwrite: el.overwrite.checked, triggers: el.scheduledOnly.checked ? "schedule" : "",
    };
    try {
      const job = await api(`/api/ds/${ds.id}/render`, { json: opts });
      setJob(job);
      toast("Render started");
    } catch (err) { toast(err.message, true); }
  };

  const form = h("form", { class: "card form" },
    h("h2", null, "New render"),
    h("fieldset", null, h("legend", null, "Output"),
      f("Name (renders/NAME.mp4)", el.name, true), f("Size", el.size), f("Custom size", el.customSize),
      f("FPS", el.fps), f("Interpolate", el.interpolate), f("Codec", el.codec), f("CRF (quality, lower = better)", el.crf)),
    h("fieldset", null, h("legend", null, "Frames"),
      f("From (local date)", el.start), f("To (local date)", el.end),
      h("label", { class: "check field full" }, el.useHours, "Only hours", el.h0, "–", el.h1),
      f("Every Nth frame", el.every), f("Drop darker than (luma)", el.minb),
      h("label", { class: "check field full", title: "Leave out manual 'Capture now' test shots (sidecar trigger = manual). Frames without a trigger are kept." },
        el.scheduledOnly, `Scheduled photos only (${(d.trigger || []).filter((t) => t === "manual").length} manual shots in this dataset)`)),
    h("fieldset", null, h("legend", null, "Processing"),
      f("Deflicker", el.deflicker), f("Deflicker window", el.window),
      h("label", { class: "check" }, el.stabilize, "Stabilize"), h("label", { class: "check" }, el.overlay, "Timestamp overlay")),
    h("fieldset", null, h("legend", null, "Crop (full-res px) — draw on the image"),
      f("x", el.cx), f("y", el.cy), f("width", el.cw), f("height", el.ch),
      h("label", { class: "check field full" }, el.lockAspect, "Lock to output aspect"),
      h("div", { class: "field full row" }, h("button", { type: "button", onclick: () => { S.crop = null; syncCropFields(); drawCrop(); } }, "Clear crop"))),
    h("label", { class: "check" }, el.overwrite, "Overwrite if the name exists"),
    h("button", { class: "primary", type: "submit" }, "Start render"),
    h("p", { class: "muted", style: "margin:0" }, "Runs python -m trellis_render in the background; output, per-frame report CSV and a params JSON go to the dataset's renders/ folder. One job at a time."));
  form.addEventListener("submit", submit);

  const cropImg = h("img", { id: "cropImg", alt: "current frame", draggable: "false" });
  const cropCanvas = h("canvas", { id: "cropCanvas" });
  const right = h("div", { style: "display:flex;flex-direction:column;gap:12px;min-width:0" },
    h("div", { class: "card", style: "padding:10px 12px" },
      h("div", { class: "row", style: "margin-bottom:6px" }, h("h3", null, "Crop on current frame"), h("span", { class: "muted", id: "cropInfo" }), h("div", { class: "spacer" }),
        h("button", { type: "button", onclick: () => setFrame(S.cur - 1) }, "◀"), h("button", { type: "button", onclick: () => setFrame(S.cur + 1) }, "▶")),
      h("div", { class: "crop-wrap" }, cropImg, cropCanvas),
      h("p", { class: "muted", style: "margin:6px 0 0" }, "Drag to draw a crop box; drag inside it to move. The dashed box is the region actually used after centre-cropping to the output aspect ratio.")),
    jobBox);
  body.append(h("div", { class: "render" }, form, right));
  cropImg.addEventListener("load", drawCrop);
  initCropDrag(cropCanvas);
  loadCropImage();
  pollJob();
}

async function loadCropImage() {
  const img = $("#cropImg");
  if (!img) return;
  img.src = thumbUrl(S.cur);
  try {
    let m = S.metaCache.get(S.cur);
    if (!m) { m = await api(`/api/ds/${S.ds.id}/frame/${S.cur}`); S.metaCache.set(S.cur, m); }
    S.frameDims = m.w ? [m.w, m.h] : null;
    $("#cropInfo").textContent = `#${S.cur + 1} ${fmtLocal(m.local)} · ${m.w}×${m.h}`;
  } catch (e) { S.frameDims = null; }
  syncCropFields();
  drawCrop();
}

function syncCropFields() {
  if (!S.renderForm) return;
  const el = S.renderForm.el;
  const c = S.crop;
  [el.cx, el.cy, el.cw, el.ch].forEach((inp, k) => { inp.value = c ? Math.round(c[k]) : ""; });
}

function drawCrop() {
  const cv = $("#cropCanvas"), img = $("#cropImg");
  if (!cv || !img || !img.clientWidth) return;
  const w = img.clientWidth, hh = img.clientHeight, dpr = window.devicePixelRatio || 1;
  cv.width = w * dpr; cv.height = hh * dpr;
  const ctx = cv.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, hh);
  const dims = S.frameDims || [img.naturalWidth, img.naturalHeight];
  const sx = w / dims[0], sy = hh / dims[1];
  const aspect = S.renderForm ? S.renderForm.aspect() : 16 / 9;
  const reg = regionFor(dims[0], dims[1], S.crop, aspect);
  ctx.fillStyle = "rgba(0,0,0,0.5)";
  ctx.beginPath(); ctx.rect(0, 0, w, hh); ctx.rect(reg[0] * sx, reg[1] * sy, reg[2] * sx, reg[3] * sy); ctx.fill("evenodd");
  if (S.crop) {
    ctx.strokeStyle = "#fff"; ctx.lineWidth = 1.5;
    ctx.strokeRect(S.crop[0] * sx, S.crop[1] * sy, S.crop[2] * sx, S.crop[3] * sy);
  }
  ctx.save(); ctx.setLineDash([6, 4]); ctx.strokeStyle = "#ffd34d"; ctx.lineWidth = 1.5;
  ctx.strokeRect(reg[0] * sx, reg[1] * sy, reg[2] * sx, reg[3] * sy); ctx.restore();
}

function initCropDrag(cv) {
  let drag = null;
  const toImg = (e) => {
    const r = cv.getBoundingClientRect(), img = $("#cropImg");
    const dims = S.frameDims || [img.naturalWidth, img.naturalHeight];
    return [Math.min(dims[0], Math.max(0, ((e.clientX - r.left) / r.width) * dims[0])), Math.min(dims[1], Math.max(0, ((e.clientY - r.top) / r.height) * dims[1])), dims];
  };
  cv.addEventListener("mousedown", (e) => {
    e.preventDefault();
    const [x, y] = toImg(e);
    const c = S.crop;
    drag = c && x > c[0] && x < c[0] + c[2] && y > c[1] && y < c[1] + c[3] ? { move: true, x, y, orig: c.slice() } : { move: false, x, y };
  });
  window.addEventListener("mousemove", (e) => {
    if (!drag || !$("#cropCanvas")) return;
    const [x, y, dims] = toImg(e);
    if (drag.move) {
      const o = drag.orig;
      const nx = Math.min(dims[0] - o[2], Math.max(0, o[0] + x - drag.x)), ny = Math.min(dims[1] - o[3], Math.max(0, o[1] + y - drag.y));
      S.crop = [nx, ny, o[2], o[3]];
    } else {
      let w = Math.abs(x - drag.x), hh = Math.abs(y - drag.y);
      if (S.renderForm && S.renderForm.el.lockAspect.checked) {
        const a = S.renderForm.aspect();
        if (w / Math.max(hh, 1) > a) hh = w / a; else w = hh * a;
      }
      let x0 = x < drag.x ? drag.x - w : drag.x, y0 = y < drag.y ? drag.y - hh : drag.y;
      x0 = Math.max(0, x0); y0 = Math.max(0, y0);
      w = Math.min(w, dims[0] - x0); hh = Math.min(hh, dims[1] - y0);
      S.crop = w > 8 && hh > 8 ? [x0, y0, w, hh].map(Math.round) : null;
    }
    syncCropFields();
    drawCrop();
  });
  window.addEventListener("mouseup", () => { drag = null; });
  window.addEventListener("resize", debounce(drawCrop, 100));
}

// ---------------------------------------------------------------------------------------------
// plants tab (trellis_segment results: _analysis/segment/)

function labelColor(label, alpha) {  // same golden-ratio hue as trellis_segment overlays & mask PNGs
  const hue = ((label * 0.6180339887) % 1) * 360;
  return `hsla(${hue.toFixed(1)}, 100%, ${alpha != null ? 50 : 46}%, ${alpha != null ? alpha : 1})`;
}
const GENO_COLORS = ["#257de0", "#e0592a", "#2ca05a", "#9b59b6", "#d4a017", "#17a2b8", "#e83e8c", "#6c757d"];

async function loadPlants(force) {
  if (!force && S.plants && S.plants.ds === S.ds.id) return S.plants.data;
  const data = await api(`/api/ds/${S.ds.id}/plants`);
  S.plants = { ds: S.ds.id, data, hidden: (S.plants && S.plants.ds === S.ds.id) ? S.plants.hidden : new Set() };
  return data;
}

async function renderPlants(body) {
  body.append(h("p", { class: "muted pad" }, "Loading plant results..."));
  let P;
  try { P = await loadPlants(true); } catch (e) { body.replaceChildren(h("p", { class: "err" }, e.message)); return; }
  if (S.tab !== "plants") return;
  body.replaceChildren();
  const unit = P.unit === "mm2" ? "mm²" : "px";
  if (P.available) {
    const m = P.model || {}, r = P.run || {};
    const desc = [m.backend === "sam3" ? `SAM backend (${m.model || "?"}, prompts: ${(m.prompts || []).join(", ")})` : `colour backend (${m.method || "exg"})`,
      `${(P.plants || []).length} plants`, `${r.n_frames_total || 0} frames`, r.finished ? `run ${fmtLocal(r.finished)}` : (r.status || ""),
      P.unit === "mm2" ? `areas in mm² (${(r.resolution && r.resolution.scale_source) || (r.scale && r.scale.source) || "scale.json"})` : "areas in pixels (no scale.json: use Measure scale on the Review tab)",
      r.resolution && r.resolution.px_per_cm_effective != null ? `1 cm seedling ≈ ${Math.round(r.resolution.px_per_cm_effective)} px` : null,
      P.has_corrected ? "height-corrected areas available" : (P.has_heights ? "heights measured; areas not corrected (set the lens-to-soil distance on the Heights page)" : null)].filter(Boolean);
    const files = P.files || {};
    body.append(h("div", { class: "row plants-head" }, h("span", { class: "muted" }, desc.join(" · ")), h("div", { class: "spacer" }),
      h("a", { class: "btn", href: `/heights/#${S.ds.id}`, title: "Measure plant heights on side-view ruler photos" }, "Heights"),
      Object.entries(files).filter(([n]) => n.endsWith(".csv") || n.endsWith(".mp4")).map(([n, rel]) => h("a", { class: "btn", href: fileUrl(rel, true) }, n))));
    const res = r.resolution || {};
    if (res.warning) {
      // low-resolution guard (trellis_segment resolution.py): seedlings too small at this height/lens
      body.append(h("div", { class: "card pad plants-res-warn", style: "background: var(--warn-bg); color: var(--warn); font-weight: 600;" },
        "Resolution: " + res.warning,
        res.px_per_cm_effective != null ? h("span", { class: "muted", style: "font-weight: normal;" },
          ` (${res.px_per_cm_effective} px per 1 cm seedling; plants.csv column resolution_flag marks each plant)`) : null));
    }
    const chartCard = h("div", { class: "card plants-chart" });
    body.append(chartCard);
    const pc = new PlantChart(chartCard, P, unit);
    body.append(h("div", { class: "plants-tables" }, plantTable(P, unit, pc), genotypeTable(P, unit)));
  } else {
    body.append(h("div", { class: "card pad" }, h("h3", null, "No plant segmentation yet"),
      h("p", { class: "muted" }, "Run trellis_segment on this dataset (below, or from a terminal: ",
        h("code", null, "python -m trellis_segment <dataset>"), "). Results are written to ", h("code", null, "_analysis/segment/"), ".")));
  }
  body.append(segmentForm(P));
  pollJob();
}

function plantTable(P, unit, pc) {
  const hidden = S.plants.hidden;
  const corr = P.has_corrected && plantsCorrected();
  const rows = (P.plants || []).map((p) => h("tr", null,
    h("td", null, h("input", { type: "checkbox", checked: !hidden.has(p.plant_id), title: "show in chart",
      onchange: (e) => { if (e.target.checked) hidden.delete(p.plant_id); else hidden.add(p.plant_id); pc.draw(); } })),
    h("td", null, h("span", { class: "swatch", style: `background:${labelColor(p.label)}` }), " ", p.plant_id),
    h("td", null, p.cell || ""), h("td", null, p.genotype || ""), h("td", null, p.treatment || ""),
    h("td", { class: "num" }, p.n),
    h("td", { class: "t" }, p.emergence_utc ? (p.emerged_before_start ? "≤ " : "") + fmtLocal(new Date(p.emergence_utc).toISOString()) : "-"),
    h("td", { class: "num" }, (corr ? p.last_area_corrected : p.last_area) != null ? fmtNum(corr ? p.last_area_corrected : p.last_area) : "-"),
    P.has_heights ? h("td", { class: "num" }, p.last_height != null ? p.last_height.toFixed(1) : "-") : null,
    h("td", { class: "num" }, p.rgr_last != null ? p.rgr_last.toFixed(3) : "-"),
    h("td", { class: "num" + (p.n_flagged ? " warn" : "") }, p.n_flagged || ""),
    h("td", null, p.notes || "")));
  return h("div", { class: "card" }, h("h3", null, "Plants"),
    h("div", { class: "row", style: "gap:6px;margin-bottom:6px" },
      h("button", { onclick: () => { hidden.clear(); pc.draw(); renderTab(); } }, "Show all"),
      h("button", { onclick: () => { for (const p of P.plants) hidden.add(p.plant_id); pc.draw(); renderTab(); } }, "Hide all")),
    h("div", { class: "tbl-scroll" }, h("table", { class: "notes plants" },
      h("thead", null, h("tr", null, ["", "Plant", "Cell", "Genotype", "Treatment", "Frames", "Emergence (UTC)", `Last area (${unit})${corr ? " corrected" : ""}`, P.has_heights ? "Height (mm)" : null, "RGR /day (last)", "Flagged", "Notes"].filter((c) => c !== null).map((c) => h("th", null, c)))),
      h("tbody", null, rows))));
}

function genotypeTable(P, unit) {
  const groups = new Map();
  for (const p of P.plants || []) {
    const k = `${p.genotype || "-"}\u0000${p.treatment || ""}`;
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(p);
  }
  const mean = (a) => (a.length ? a.reduce((s, v) => s + v, 0) / a.length : null);
  const sd = (a) => { const m = mean(a); return a.length > 1 ? Math.sqrt(a.reduce((s, v) => s + (v - m) ** 2, 0) / (a.length - 1)) : null; };
  const rows = [...groups.entries()].sort().map(([k, ps]) => {
    const [g, t] = k.split("\u0000");
    const corr = P.has_corrected && plantsCorrected();
    const areas = ps.map((p) => (corr ? p.last_area_corrected : p.last_area)).filter((v) => v != null), rgr = ps.map((p) => p.rgr_last).filter((v) => v != null);
    const ma = mean(areas), sa = sd(areas), mr = mean(rgr);
    return h("tr", null, h("td", null, g), h("td", null, t), h("td", { class: "num" }, ps.length),
      h("td", { class: "num" }, ma != null ? fmtNum(ma) + (sa != null ? ` ± ${fmtNum(sa)}` : "") : "-"),
      h("td", { class: "num" }, mr != null ? mr.toFixed(3) : "-"));
  });
  return h("div", { class: "card" }, h("h3", null, "By genotype / treatment"),
    h("table", { class: "notes plants" }, h("thead", null, h("tr", null, ["Genotype", "Treatment", "Plants", `Last area (${unit}) mean ± sd`, "RGR /day mean"].map((c) => h("th", null, c)))),
      h("tbody", null, rows)));
}

function plantsCorrected() { return localStorage.getItem("plantsCorrected") !== "0"; }

class PlantChart {
  constructor(host, P, unit) {
    this.P = P; this.areaUnit = unit; this.log = localStorage.getItem("plantsLog") === "1";
    this.metric = P.has_heights && localStorage.getItem("plantsMetric") === "height" ? "height" : "area";
    this.corrected = !!P.has_corrected && plantsCorrected();
    this.by = localStorage.getItem("plantsColorBy") || "plant";
    this.canvas = h("canvas", { class: "plant-canvas" });
    this.info = h("span", { class: "muted plant-info" }, "Hover a point; click to open that frame with masks.");
    const logBox = h("input", { type: "checkbox", checked: this.log, onchange: (e) => { this.log = e.target.checked; localStorage.setItem("plantsLog", this.log ? "1" : "0"); this.draw(); } });
    const by = h("select", { onchange: (e) => { this.by = e.target.value; localStorage.setItem("plantsColorBy", this.by); this.draw(); } },
      h("option", { value: "plant" }, "colour by plant"), h("option", { value: "genotype" }, "colour by genotype"));
    by.value = this.by;
    this.title = h("h3", { style: "margin:0" });
    const metric = P.has_heights ? h("select", { title: "What to plot", onchange: (e) => { this.metric = e.target.value; localStorage.setItem("plantsMetric", this.metric); this.draw(); } },
      h("option", { value: "area" }, "area"), h("option", { value: "height" }, "height (side view)")) : null;
    if (metric) metric.value = this.metric;
    const corrBox = P.has_corrected ? h("label", { class: "check", title: "Areas corrected for each plant's canopy height (closer to the lens = looks bigger). Raw soil-scale areas are drawn dashed." },
      h("input", { type: "checkbox", checked: this.corrected, onchange: (e) => { this.corrected = e.target.checked; localStorage.setItem("plantsCorrected", this.corrected ? "1" : "0"); this.draw(); renderTab(); } }), "height-corrected area") : null;
    host.append(h("div", { class: "row", style: "gap:10px" }, this.title, metric, by, corrBox,
      h("label", { class: "check" }, logBox, "log scale"), h("div", { class: "spacer" }), this.info), this.canvas);
    this.canvas.addEventListener("mousemove", (e) => this.hover(e));
    this.canvas.addEventListener("mouseleave", () => { $("#tooltip").classList.add("hidden"); this.hot = null; });
    this.canvas.addEventListener("click", () => {
      if (this.hot && this.hot.i != null) { S.showMasks = true; localStorage.setItem("showMasks", "1"); location.hash = `#/ds/${S.ds.id}/review/${this.hot.i}`; }
    });
    this.ro = new ResizeObserver(debounce(() => this.draw(), 60));
    this.ro.observe(host);
    const genos = [...new Set((P.plants || []).map((p) => p.genotype || "-"))].sort();
    this.genoColor = new Map(genos.map((g, k) => [g, GENO_COLORS[k % GENO_COLORS.length]]));
  }
  get unit() { return this.metric === "height" ? "mm" : (this.corrected ? "mm²" : this.areaUnit); }
  vals(p) {
    if (this.metric === "height") return p.height_mm || [];
    if (this.corrected && p.area_mm2_corrected) return p.area_mm2_corrected;
    return this.areaUnit === "mm²" ? p.area_mm2 : p.area_px;
  }
  rawVals(p) {  // the uncorrected curve drawn dashed under the corrected one
    if (this.metric !== "area" || !this.corrected || !p.area_mm2_corrected) return null;
    return this.areaUnit === "mm²" ? p.area_mm2 : null;
  }
  heightPoints(p) {
    const H = this.P.heights && this.P.heights.points;
    if (!H) return [];
    return (H[p.plant_id] || []).concat(p.cell ? (H["cell:" + p.cell] || []) : []);
  }
  color(p) { return this.by === "genotype" ? this.genoColor.get(p.genotype || "-") : labelColor(p.label); }
  draw() {
    const cv = this.canvas, dpr = window.devicePixelRatio || 1;
    const w = cv.clientWidth, H = 320;
    if (!w) return;
    cv.style.height = H + "px"; cv.width = Math.round(w * dpr); cv.height = Math.round(H * dpr);
    const ctx = cv.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, H);
    const shown = (this.P.plants || []).filter((p) => !S.plants.hidden.has(p.plant_id));
    this.title.textContent = this.metric === "height" ? "Plant height above soil (mm)" : `Plant area (${this.unit})${this.corrected ? ", height-corrected" : ""}`;
    let t0 = Infinity, t1 = -Infinity, vmax = 0, vmin = Infinity;
    const acc = (t, v) => { if (v == null || t == null) return; t0 = Math.min(t0, t); t1 = Math.max(t1, t); vmax = Math.max(vmax, v); if (v > 0) vmin = Math.min(vmin, v); };
    for (const p of shown) {
      const vs = this.vals(p), raw = this.rawVals(p);
      p.t.forEach((t, k) => { acc(t, vs[k]); if (raw) acc(t, raw[k]); });
      if (this.metric === "height") for (const [t, v] of this.heightPoints(p)) acc(t, v);
    }
    const top = 10, bottom = H - 26, text2 = cssVar("--text-2");
    ctx.font = "11px system-ui, sans-serif";
    if (!isFinite(t0)) { ctx.fillStyle = text2; ctx.fillText("No plants to show.", PADL, 40); this.pts = []; return; }
    if (t1 === t0) { t0 -= 3600; t1 += 3600; }
    const lo = this.log ? Math.log10(Math.max(vmin, 1e-6)) : 0, hi = this.log ? Math.log10(vmax || 1) + 0.05 : (vmax || 1) * 1.05;
    const X = (t) => PADL + ((t - t0) / (t1 - t0)) * (w - PADL - PADR);
    const Y = (v) => bottom - (((this.log ? Math.log10(Math.max(v, 1e-6)) : v) - lo) / (hi - lo || 1)) * (bottom - top);
    ctx.strokeStyle = cssVar("--grid"); ctx.fillStyle = text2; ctx.lineWidth = 1;
    const yt = this.log ? niceTicks(lo, hi, 4).filter((v) => Number.isInteger(v)).map((v) => 10 ** v) : niceTicks(0, hi, 5);
    for (const v of yt) {
      const y = Math.round(Y(v)) + 0.5;
      ctx.beginPath(); ctx.moveTo(PADL, y); ctx.lineTo(w - PADR, y); ctx.stroke();
      ctx.textAlign = "right"; ctx.fillText(fmtNum(v), PADL - 6, y + 3);
    }
    const day = 86400, step = TIME_STEPS.find((s) => (t1 - t0) / s <= Math.max(2, (w - PADL) / 90)) || 91 * day;
    const off = (S.data.off && S.data.off[0]) || 0;
    ctx.textAlign = "center";
    for (let t = Math.ceil((t0 + off * 60) / step) * step - off * 60; t <= t1; t += step) {
      const x = Math.round(X(t)) + 0.5;
      ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, bottom); ctx.stroke();
      const d = new Date((t + off * 60) * 1000).toISOString();
      ctx.fillText(step >= day ? d.slice(5, 10) : d.slice(5, 16).replace("T", " "), x, H - 8);
    }
    const days = (this.P.heights && this.P.heights.days) || [];
    if (days.length) {  // side-view measurement days
      ctx.save(); ctx.setLineDash([3, 4]); ctx.strokeStyle = text2; ctx.globalAlpha = 0.55;
      for (const d of days) {
        const t = Date.parse(d + "T12:00:00Z") / 1000 - off * 60;
        if (t < t0 || t > t1) continue;
        const x = Math.round(X(t)) + 0.5;
        ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, bottom); ctx.stroke();
      }
      ctx.restore();
      ctx.fillStyle = text2; ctx.textAlign = "left"; ctx.fillText("┆ side-view measurement day", PADL + 4, top + 10);
    }
    this.pts = [];
    for (const p of shown) {
      const raw = this.rawVals(p);
      if (!raw) continue;
      ctx.save(); ctx.setLineDash([5, 4]); ctx.globalAlpha = 0.5; ctx.strokeStyle = this.color(p); ctx.lineWidth = 1.2;
      ctx.beginPath();
      let pen = false;
      p.t.forEach((t, k) => {
        const v = raw[k];
        if (v == null || t == null || (this.log && v <= 0)) { pen = false; return; }
        if (pen) ctx.lineTo(X(t), Y(v)); else ctx.moveTo(X(t), Y(v));
        pen = true;
      });
      ctx.stroke(); ctx.restore();
    }
    for (const p of shown) {
      const vs = this.vals(p), col = this.color(p);
      ctx.strokeStyle = col; ctx.fillStyle = col; ctx.lineWidth = 1.6;
      ctx.beginPath();
      let pen = false;
      p.t.forEach((t, k) => {
        const v = vs[k];
        if (v == null || t == null || (this.log && v <= 0)) { pen = false; return; }
        const x = X(t), y = Y(v);
        if (pen) ctx.lineTo(x, y); else ctx.moveTo(x, y);
        pen = true;
        this.pts.push({ x, y, p, k });
      });
      ctx.stroke();
      if (p.t.length < 200) for (const q of this.pts) if (q.p === p) { ctx.beginPath(); ctx.arc(q.x, q.y, 2, 0, 7); ctx.fill(); }
      if (this.metric === "height") {
        for (const [t, v] of this.heightPoints(p)) {  // the measurements themselves
          ctx.beginPath(); ctx.arc(X(t), Y(v), 4.5, 0, 7); ctx.fillStyle = col; ctx.fill();
          ctx.lineWidth = 2; ctx.strokeStyle = cssVar("--surface"); ctx.stroke();
          this.pts.push({ x: X(t), y: Y(v), p, k: null, meas: v, mt: t });
        }
      }
    }
    if (this.corrected && this.metric === "area") { ctx.fillStyle = text2; ctx.textAlign = "right"; ctx.fillText("solid = height-corrected, dashed = raw", w - PADR - 4, top + 10); }
  }
  hover(e) {
    const r = this.canvas.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
    let best = null, bd = 100;
    for (const q of this.pts || []) { const d = (q.x - mx) ** 2 + (q.y - my) ** 2; if (d < bd) { bd = d; best = q; } }
    const tt = $("#tooltip");
    if (!best) { tt.classList.add("hidden"); this.hot = null; this.canvas.style.cursor = ""; return; }
    const p = best.p, k = best.k, i = k != null ? p.i[k] : null;
    this.hot = { i };
    if (best.meas != null) {
      const tt2 = $("#tooltip");
      tt2.replaceChildren(h("div", { class: "tt-time" }, new Date(best.mt * 1000).toISOString().slice(0, 10)),
        h("div", null, `${p.plant_id}${p.cell ? " · " + p.cell : ""}`), h("div", null, h("span", { class: "tt-val" }, fmtNum(best.meas)), " mm measured (side view)"));
      tt2.classList.remove("hidden");
      tt2.style.left = (e.clientX + 14) + "px"; tt2.style.top = (e.clientY + 14) + "px";
      this.canvas.style.cursor = "";
      return;
    }
    this.canvas.style.cursor = i != null ? "pointer" : "";
    tt.replaceChildren(h("div", { class: "tt-time" }, i != null ? `#${i + 1}  ${fmtLocal(S.data.local[i])}` : new Date(p.t[k] * 1000).toISOString()),
      h("div", null, `${p.plant_id}${p.cell ? " · " + p.cell : ""}${p.genotype ? " · " + p.genotype : ""}`),
      h("div", null, h("span", { class: "tt-val" }, fmtNum(this.vals(p)[k])), ` ${this.unit}`),
      this.metric === "area" && this.rawVals(p) && this.rawVals(p)[k] != null ? h("div", { class: "muted" }, `raw ${fmtNum(this.rawVals(p)[k])} mm² · height ${p.height_mm && p.height_mm[k] != null ? p.height_mm[k].toFixed(1) : "?"} mm`) : null,
      this.metric === "height" && p.height_source ? h("div", { class: "muted" }, p.height_source[k]) : null);
    tt.classList.remove("hidden");
    const b = tt.getBoundingClientRect();
    let left = e.clientX + 14, tp = e.clientY + 14;
    if (left + b.width > window.innerWidth - 8) left = e.clientX - b.width - 14;
    if (tp + b.height > window.innerHeight - 8) tp = e.clientY - b.height - 14;
    tt.style.left = left + "px"; tt.style.top = tp + "px";
  }
}

function segmentForm(P) {
  const ds = S.ds;
  const f = (label, input) => h("div", { class: "field" }, h("label", null, label), input);
  const el = {
    backend: h("select", null, h("option", { value: "color" }, "color (fast, no GPU)"),
      h("option", { value: "sam3", disabled: !P.sam3_available }, P.sam3_available ? "sam3 (SAM 3 / 3.1, .venv-sam)" : "sam3 (needs .venv-sam)")),
    prompts: h("input", { value: "seedling,plant", placeholder: "seedling,plant" }),
    every: h("input", { type: "number", min: 1, value: 1 }),
    overlays: h("input", { type: "number", min: 0, value: 0, title: "write a QC overlay JPEG every N frames (0 = none)" }),
    force: h("input", { type: "checkbox" }),
  };
  const submit = async (e) => {
    e.preventDefault();
    const opts = { backend: el.backend.value, every: el.every.value, overlays: el.overlays.value, force: el.force.checked };
    if (opts.backend === "sam3") opts.prompts = el.prompts.value.trim();
    if (opts.force && !confirm("Discard the existing segmentation results and start over?")) return;
    try { setJob(await api(`/api/ds/${ds.id}/segment`, { json: opts })); toast("Segmentation started"); } catch (err) { toast(err.message, true); }
  };
  const progress = h("div", { class: "progress" }, h("div", { id: "jobBar" }));
  return h("form", { class: "card form", onsubmit: submit },
    h("h2", null, "Run segmentation"),
    h("p", { class: "muted" }, "Runs python -m trellis_segment on this dataset in the background. Frames already processed are skipped (resumable)."),
    h("fieldset", null, h("legend", null, "Options"),
      f("Backend", el.backend), f("Prompts (sam3)", el.prompts), f("Every Nth frame", el.every), f("Overlay every N", el.overlays),
      h("label", { class: "check" }, el.force, "start over (--force)")),
    h("div", { class: "row" }, h("button", { class: "primary", type: "submit" }, "Run segmentation")),
    h("div", { id: "jobBox", style: "margin-top:10px" },
      h("div", { id: "jobStatus", class: "muted" }, "No job running."), progress,
      h("div", { class: "row", style: "margin-top:6px" }, h("button", { type: "button", class: "danger", id: "cancelBtn", onclick: async () => { await api("/api/job/cancel", { method: "POST" }); pollJob(); } }, "Cancel")),
      h("pre", { class: "job-log", id: "jobLog" })));
}

// mask overlay on the review viewer
function syncMaskOverlay() {
  const ov = $("#maskOverlay"), img = $("#view");
  if (!ov || !img) return;
  const on = S.showMasks && S.ds.has_segment;
  ov.classList.toggle("hidden", !on || ov.dataset.missing === "1");
  if (!on) return;
  ov.style.left = img.offsetLeft + "px"; ov.style.top = img.offsetTop + "px";
  ov.style.width = img.clientWidth + "px"; ov.style.height = img.clientHeight + "px";
}
function loadMaskOverlay() {
  const ov = $("#maskOverlay");
  if (!ov || !(S.showMasks && S.ds.has_segment)) { syncMaskOverlay(); return; }
  const want = `/api/ds/${S.ds.id}/plants/mask/${S.cur}?w=1280`;
  if (ov.dataset.src !== want) {
    ov.dataset.src = want;
    ov.dataset.missing = "0";
    ov.src = want;
  }
  syncMaskOverlay();
}

// ---------------------------------------------------------------------------------------------
// render job polling

let jobTimer = null;
function setJob(job) {
  S.job = job;
  const pill = $("#jobPill");
  if (job && (job.status === "running" || job.status === "queued")) {
    pill.classList.remove("hidden");
    const seg = job.kind === "segment";
    pill.textContent = `${seg ? "Segmenting" : "Rendering " + job.name}: ${Math.round(job.progress * 100)}%`;
    pill.href = `#/ds/${job.dataset}/${seg ? "plants" : "render"}`;
    clearTimeout(jobTimer);
    jobTimer = setTimeout(pollJob, 1000);
  } else {
    pill.classList.add("hidden");
  }
  const st = $("#jobStatus");
  if (st && job) {
    st.className = job.status === "failed" ? "err" : "muted";
    st.textContent = `${job.name} (${job.dataset_name}): ${job.status}${job.status === "running" ? " · " + job.phase : ""} · ${Math.round(job.progress * 100)}% · ${fmtDur(job.elapsed_s)}${job.error ? " · " + job.error : ""}`;
    $("#jobBar").style.width = `${job.progress * 100}%`;
    $("#jobLog").textContent = (job.log || []).join("\n");
    $("#cancelBtn").disabled = !(job.status === "running" || job.status === "queued");
    if (job.status === "done" && S.lastDone !== job.id) {
      S.lastDone = job.id;
      if (job.kind === "segment") {
        $("#jobStatus").append(" ", h("a", { href: "#", onclick: async (e) => { e.preventDefault(); if (S.ds && S.ds.id === job.dataset) { S.ds = await api(`/api/ds/${job.dataset}`); renderDatasetShell(); renderTab(); } } }, "Show results"));
      } else {
        $("#jobStatus").append(" ", h("a", { href: `#/ds/${job.dataset}/videos` }, "View video"));
      }
    }
  } else if (st) {
    $("#cancelBtn").disabled = true;
  }
}
async function pollJob() {
  try { setJob((await api("/api/job")).job); } catch (e) { /* server gone */ }
}

// ---------------------------------------------------------------------------------------------

window.addEventListener("resize", debounce(() => { if (S.charts) S.charts.redraw(); }, 80));
route();
pollJob();
