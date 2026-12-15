/* Trellis dashboard: plant heights from side-view ruler photos (/heights/).
   Click two ruler marks a known distance apart, the soil line at the ruler, and the top of each
   plant (assigned to a plant ID or tray cell). Saved to <dataset>/_analysis/heights/heights.csv;
   "Apply" rebuilds plants.csv with height-corrected areas. Photos are never modified. */
"use strict";

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat(Infinity)) {
    if (c == null || c === false) continue;
    el.append(c.nodeType ? c : String(c));
  }
  return el;
}

async function api(path, opts = {}) {
  const init = { method: opts.method || (opts.json !== undefined ? "POST" : "GET"), headers: {} };
  if (opts.json !== undefined) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(opts.json); }
  const r = await fetch(path, init);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}

function toast(msg, isError) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.classList.toggle("error", !!isError);
  t.classList.remove("hidden");
  clearTimeout(toast.tm);
  toast.tm = setTimeout(() => t.classList.add("hidden"), isError ? 6000 : 2500);
}

const app = document.getElementById("app");
const SVGNS = "http://www.w3.org/2000/svg";
const MODES = [["ruler", "1. Ruler marks (2)"], ["soil", "2. Soil line"], ["top", "3. Plant tops"], ["base", "Plant base (optional)"], ["ruler2", "Ruler 2 (optional)"]];
const S = { ds: null, data: null, photo: null, size: null, clicks: null, mode: "ruler", sel: -1, preview: null, zoom: false,
  operator: localStorage.getItem("heightsOperator") || "" };

function svgEl(tag, attrs) {
  const e = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  return e;
}

// -- library ---------------------------------------------------------------------------------

async function showLibrary() {
  document.getElementById("crumb").textContent = "";
  const j = await api("/api/heights/library");
  app.replaceChildren(
    h("h2", {}, "Plant heights from side-view photos"),
    h("p", { class: "help" }, "Twice a week, photograph the tray from the side with a ruler standing upright at the soil line beside the plants. ",
      "Copy the photos into ", h("code", {}, "<dataset>/_sideview/<YYYY-MM-DD>/"), ", then mark them here. ",
      "The heights correct the top-down leaf areas for the plants being closer to the camera."),
    h("div", { class: "card" }, h("table", { class: "notes" },
      h("thead", {}, h("tr", {}, ["Dataset", "Side-view photos", "Measurements", "Segmented"].map((c) => h("th", {}, c)))),
      h("tbody", {}, j.datasets.map((d) => h("tr", {},
        h("td", {}, h("a", { href: `#${d.id}` }, d.name)), h("td", { class: "num" }, d.n_photos),
        h("td", { class: "num" }, d.n_measurements), h("td", {}, d.has_segment ? "yes" : "no")))))));
}

// -- dataset ---------------------------------------------------------------------------------

async function openDataset(id, photo) {
  S.ds = id;
  S.data = await api(`/api/ds/${id}/heights`);
  document.getElementById("crumb").textContent = `› ${S.data.name}`;
  if (photo && S.data.photos.some((p) => p.rel === photo)) await selectPhoto(photo, false);
  else { S.photo = null; renderDataset(); }
}

function keyOptions() {
  const P = S.data.plants, out = [], seen = new Set();
  for (const pid of P.plant_ids) {
    const m = P.meta[pid] || {};
    out.push([pid, pid + (m.cell && m.cell !== pid ? ` (${m.cell})` : "") + (m.genotype ? ` · ${m.genotype}` : "")]);
    if (m.cell) seen.add(m.cell);
  }
  for (const c of P.cells) if (!seen.has(c) && !P.meta[c]) out.push([c, `cell ${c}`]);
  return out;
}

function renderDataset() {
  const d = S.data;
  const photos = d.photos.map((p) => h("figure", { class: S.photo === p.rel ? "sel" : "", onclick: () => selectPhoto(p.rel, true), title: p.rel },
    p.loadable ? h("img", { src: `/api/ds/${S.ds}/heights/photo?w=320&path=${encodeURIComponent(p.rel)}`, loading: "lazy", alt: "" }) : h("img", { alt: "HEIC: convert to JPEG" }),
    h("figcaption", {}, h("span", {}, `${p.date}${p.date_source !== "exif" ? "*" : ""}`), p.n_marked ? h("span", { class: "badge ok" }, `${p.n_marked} marked`) : h("span", { class: "badge" }, "not marked"))));
  app.replaceChildren(
    h("div", { class: "row" }, h("h2", {}, `${d.name}: plant heights`), h("div", { class: "spacer" }),
      h("button", { class: "primary", onclick: applyHeights, disabled: !d.has_segment, title: d.has_segment ? "Rebuild plants.csv / summary.csv with height-corrected areas" : "Run segmentation first (Plants tab)" }, "Apply to plant areas"),
      h("a", { class: "btn", href: `/api/ds/${S.ds}/heights/export.csv` }, "Export CSV"),
      h("a", { class: "btn", href: `/#/ds/${S.ds}/plants` }, "Plants tab")),
    h("p", { class: "help" }, "Photos: ", h("code", {}, d.folder), " (dates from EXIF; * = from the folder name). Measurements: ", h("code", {}, d.csv)),
    h("div", { class: "card" }, h("h3", {}, "Side-view photos"),
      d.photos.length ? h("div", { class: "photos" }, photos) : h("p", { class: "muted" }, "No photos yet. Put them in the folder above (one sub-folder per day), then reload.")),
    h("div", { id: "tool" }),
    measurementsCard(), manualCard(), settingsCard());
  if (S.photo) renderTool();
}

async function selectPhoto(rel, push) {
  S.photo = rel;
  if (push) history.replaceState(null, "", `#${S.ds}/${encodeURIComponent(rel)}`);
  const j = await api(`/api/ds/${S.ds}/heights/clicks?path=${encodeURIComponent(rel)}`);
  S.size = j.size; S.photoDate = j.date; S.photoDateSource = j.date_source;
  const c = j.clicks;
  S.clicks = c ? { ruler: c.ruler, ruler2: c.ruler2 || null, soil: c.soil,
    plants: c.plants.map((p) => ({ key: p.plant_id || p.cell, top: p.top, base: p.base, depth: p.depth || 0, note: p.note || "" })) }
    : { ruler: { p1: null, p2: null, mm: 100 }, ruler2: null, soil: null, plants: [] };
  if (c && c.operator && !S.operator) S.operator = c.operator;
  S.mode = !c ? "ruler" : "top"; S.sel = S.clicks.plants.length - 1; S.preview = null;
  renderDataset();
  refreshPreview();
}

// -- click tool ------------------------------------------------------------------------------

function ready() { const c = S.clicks; return c.ruler.p1 && c.ruler.p2 && c.soil && +c.ruler.mm > 0; }

function payload() {
  const c = S.clicks;
  return { ruler: c.ruler, soil: c.soil, ruler2: c.ruler2 && c.ruler2.p1 && c.ruler2.p2 ? c.ruler2 : null,
    plants: c.plants.map((p) => ({ plant_id: p.key, top: p.top, base: p.base || null, depth: +p.depth || 0, note: p.note })) };
}

let previewTimer = null;
function refreshPreview() {
  clearTimeout(previewTimer);
  previewTimer = setTimeout(async () => {
    if (!S.clicks || !ready()) { S.preview = null; drawOverlay(); renderSide(); return; }
    try { S.preview = await api(`/api/ds/${S.ds}/heights/preview`, { method: "POST", json: { clicks: payload() } }); S.previewError = null; }
    catch (e) { S.preview = null; S.previewError = e.message; }
    drawOverlay(); renderSide();
  }, 120);
}

function onClick(ev, img) {
  const b = img.getBoundingClientRect(), [W, H] = S.size;
  const p = [Math.round((ev.clientX - b.left) / b.width * W * 10) / 10, Math.round((ev.clientY - b.top) / b.height * H * 10) / 10];
  const c = S.clicks;
  if (S.mode === "ruler" || S.mode === "ruler2") {
    if (S.mode === "ruler2" && !c.ruler2) c.ruler2 = { p1: null, p2: null, mm: c.ruler.mm };
    const r = S.mode === "ruler" ? c.ruler : c.ruler2;
    if (!r.p1 || (r.p1 && r.p2)) { r.p1 = p; r.p2 = null; } else { r.p2 = p; if (S.mode === "ruler" && !c.soil) S.mode = "soil"; }
  } else if (S.mode === "soil") {
    c.soil = p; S.mode = "top";
  } else if (S.mode === "top") {
    const sel = document.getElementById("keySel");
    const key = sel ? sel.value : "";
    if (!key) { toast("Choose a plant ID or cell first", true); return; }
    const existing = c.plants.findIndex((q) => q.key === key);
    if (existing >= 0) { c.plants[existing].top = p; S.sel = existing; }
    else { c.plants.push({ key, top: p, base: null, depth: 0, note: "" }); S.sel = c.plants.length - 1; }
    if (sel && sel.selectedIndex < sel.options.length - 1) sel.selectedIndex += 1;  // next plant
  } else if (S.mode === "base") {
    if (S.sel < 0 || !c.plants[S.sel]) { toast("Select a plant in the list first", true); return; }
    c.plants[S.sel].base = p;
  }
  renderTool();
  refreshPreview();
}

function renderTool() {
  const host = document.getElementById("tool");
  if (!host || !S.photo) return;
  const ph = S.data.photos.find((p) => p.rel === S.photo) || {};
  const img = h("img", { src: `/api/ds/${S.ds}/heights/photo?w=2400&path=${encodeURIComponent(S.photo)}`, alt: S.photo, draggable: "false" });
  img.style.width = S.zoom ? "2400px" : "100%";
  const svg = svgEl("svg", { viewBox: `0 0 ${S.size[0]} ${S.size[1]}`, preserveAspectRatio: "none", id: "ovl" });
  img.addEventListener("click", (ev) => onClick(ev, img));
  const stage = h("div", { class: "stage" }, img, svg);
  stage.style.width = S.zoom ? "2400px" : "100%";
  const modes = h("div", { class: "modes" }, MODES.map(([k, label]) => h("button", { class: S.mode === k ? "on" : "", onclick: () => { S.mode = k; renderTool(); } }, label)),
    h("button", { onclick: () => { S.zoom = !S.zoom; renderTool(); }, title: "Zoom in for precise clicks (scroll the photo)" }, S.zoom ? "Fit" : "Zoom"));
  host.replaceChildren(h("div", { class: "card" },
    h("div", { class: "row" }, h("h3", { style: "margin:0" }, S.photo), h("span", { class: "muted" }, ` taken ${S.photoDate || "?"} (${S.photoDateSource})`)),
    h("p", { class: "help" }, modeHelp()), modes,
    h("div", { class: "grid2" }, h("div", { class: "tool" }, stage), h("div", { class: "side", id: "side" }))));
  drawOverlay();
  renderSide();
}

function modeHelp() {
  return {
    ruler: "Click two marks on the ruler, e.g. 0 and 100 mm (set the distance on the right). Use marks near the soil line and near plant-top height.",
    soil: "Click the soil surface where the ruler stands.",
    top: "Choose the plant on the right, then click the highest point of its leaves. The list moves on to the next plant.",
    base: "Optional: click where the selected plant's stem meets the soil. Used instead of the ruler's soil line, and warns if the plant is not in the ruler's plane.",
    ruler2: "Optional: a second ruler at another depth (e.g. behind the back row). Then set each plant's depth: 0 = ruler 1, 1 = ruler 2.",
  }[S.mode];
}

function drawOverlay() {
  const svg = document.getElementById("ovl");
  if (!svg || !S.size) return;
  svg.replaceChildren();
  const [W, H] = S.size, r = Math.max(W, H) / 220, c = S.clicks;
  const dot = (p, col, label) => {
    svg.append(svgEl("circle", { cx: p[0], cy: p[1], r, fill: "none", stroke: col, "stroke-width": r / 2.5 }));
    if (label) { const t = svgEl("text", { x: p[0] + r * 1.4, y: p[1] - r * 1.2, fill: col, "font-size": r * 2.6, "font-family": "system-ui, sans-serif", "paint-order": "stroke", stroke: "#000", "stroke-width": r / 3 }); t.textContent = label; svg.append(t); }
  };
  for (const [rr, col, nm] of [[c.ruler, "#ffd400", "R"], [c.ruler2, "#ff8a00", "R2"]]) {
    if (!rr) continue;
    if (rr.p1 && rr.p2) svg.append(svgEl("line", { x1: rr.p1[0], y1: rr.p1[1], x2: rr.p2[0], y2: rr.p2[1], stroke: col, "stroke-width": r / 2.5 }));
    if (rr.p1) dot(rr.p1, col, `${nm}1`);
    if (rr.p2) dot(rr.p2, col, `${nm}2 (${rr.mm} mm)`);
  }
  const up = S.preview ? S.preview.up : [0, -1];
  if (c.soil) {  // soil line: perpendicular to the ruler
    const dx = -up[1], dy = up[0], L = W * 2;
    svg.append(svgEl("line", { x1: c.soil[0] - dx * L, y1: c.soil[1] - dy * L, x2: c.soil[0] + dx * L, y2: c.soil[1] + dy * L, stroke: "#8b5a2b", "stroke-width": r / 2.5, "stroke-dasharray": `${r * 2} ${r}` }));
    dot(c.soil, "#d08b4a", "soil");
  }
  const res = S.preview ? S.preview.plants : [];
  c.plants.forEach((p, k) => {
    const col = k === S.sel ? "#00e5ff" : "#4dff7a";
    const ref = p.base || c.soil;
    if (ref) {  // foot of the perpendicular from the top to the soil line
      const d = (p.top[0] - ref[0]) * up[0] + (p.top[1] - ref[1]) * up[1];
      svg.append(svgEl("line", { x1: p.top[0], y1: p.top[1], x2: p.top[0] - up[0] * d, y2: p.top[1] - up[1] * d, stroke: col, "stroke-width": r / 3, "stroke-dasharray": `${r} ${r / 1.5}` }));
    }
    const hmm = res[k] ? ` ${res[k].height_mm.toFixed(1)} mm` : "";
    dot(p.top, col, `${p.key}${hmm}`);
    if (p.base) dot(p.base, col, null);
  });
}

function renderSide() {
  const side = document.getElementById("side");
  if (!side) return;
  const c = S.clicks, res = S.preview ? S.preview.plants : [];
  const opts = keyOptions();
  const prevSel = document.getElementById("keySel");
  const keep = prevSel ? prevSel.value : null;
  const sel = h("select", { id: "keySel" }, opts.map(([v, label]) => h("option", { value: v }, label)));
  if (keep && opts.some(([v]) => v === keep)) sel.value = keep;
  else { const used = new Set(c.plants.map((p) => p.key)); const nxt = opts.find(([v]) => !used.has(v)); if (nxt) sel.value = nxt[0]; }
  const mm = h("input", { type: "number", min: "1", step: "1", value: c.ruler.mm, onchange: (e) => { c.ruler.mm = +e.target.value; if (c.ruler2) c.ruler2.mm = c.ruler2.mm || c.ruler.mm; refreshPreview(); drawOverlay(); } });
  const op = h("input", { value: S.operator, maxlength: "16", placeholder: "initials", style: "width:6rem", onchange: (e) => { S.operator = e.target.value.trim(); localStorage.setItem("heightsOperator", S.operator); } });
  const rows = c.plants.map((p, k) => h("tr", { style: k === S.sel ? "background:var(--surface-2)" : "", onclick: (e) => { if (e.target.tagName !== "INPUT" && e.target.tagName !== "BUTTON" && e.target.tagName !== "SELECT") { S.sel = k; drawOverlay(); renderSide(); } } },
    h("td", {}, (() => { const s = h("select", { onchange: (e) => { p.key = e.target.value; refreshPreview(); } }, opts.map(([v, l]) => h("option", { value: v }, v))); s.value = p.key; return s; })()),
    h("td", { class: "num" }, res[k] ? res[k].height_mm.toFixed(1) : "-"),
    c.ruler2 ? h("td", {}, h("input", { type: "number", min: "0", max: "1", step: "0.1", value: p.depth || 0, style: "width:4rem", title: "depth: 0 = ruler 1, 1 = ruler 2", onchange: (e) => { p.depth = +e.target.value; refreshPreview(); } })) : null,
    h("td", {}, p.base ? h("button", { title: "Remove the base click", onclick: () => { p.base = null; renderTool(); refreshPreview(); } }, "base ×") : ""),
    h("td", {}, h("button", { class: "danger", title: "Remove this plant", onclick: () => { c.plants.splice(k, 1); S.sel = Math.min(S.sel, c.plants.length - 1); renderTool(); refreshPreview(); } }, "×"))));
  const warn = [];
  if (S.previewError) warn.push(S.previewError);
  if (S.preview) { warn.push(...S.preview.warnings); S.preview.plants.forEach((p) => p.warnings.forEach((w) => warn.push(`${p.plant_id || p.cell}: ${w}`))); }
  side.replaceChildren(
    h("div", { class: "field" }, h("label", {}, "Ruler marks are (mm) apart"), mm),
    h("div", { class: "field" }, h("label", {}, "Plant for the next top click"), sel),
    h("div", { class: "field" }, h("label", {}, "Operator (optional)"), op),
    S.preview ? h("p", { class: "help" }, `Scale ${S.preview.px_per_mm.toFixed(2)} px/mm`, S.preview.px_per_mm2 ? `, ruler 2 ${S.preview.px_per_mm2.toFixed(2)} px/mm` : "", ` · ruler tilt ${S.preview.tilt_deg.toFixed(1)}°`) : h("p", { class: "help" }, ready() ? "" : "Mark the ruler and the soil line first."),
    h("ul", { class: "warnings" }, warn.map((w) => h("li", {}, w))),
    h("table", { class: "notes" }, h("thead", {}, h("tr", {}, ["Plant", "mm", c.ruler2 ? "Depth" : null, "", ""].filter((x) => x !== null).map((x) => h("th", {}, x)))), h("tbody", {}, rows)),
    h("div", { class: "row", style: "margin-top:8px" },
      h("button", { class: "primary", disabled: !ready(), onclick: savePhoto }, "Save heights"),
      h("button", { onclick: () => { if (confirm("Clear all clicks on this photo? (saved heights stay until you save)")) { S.clicks = { ruler: { p1: null, p2: null, mm: c.ruler.mm }, ruler2: null, soil: null, plants: [] }; S.mode = "ruler"; renderTool(); refreshPreview(); } } }, "Clear")));
}

async function savePhoto() {
  try {
    const r = await api(`/api/ds/${S.ds}/heights/photo`, { method: "PUT", json: { path: S.photo, clicks: payload(), operator: S.operator } });
    toast(`Saved ${r.rows.length} height(s) for ${r.date}`);
    const keep = S.photo;
    S.data = await api(`/api/ds/${S.ds}/heights`);
    S.photo = keep;
    renderDataset();
  } catch (e) { toast(e.message, true); }
}

// -- tables & forms --------------------------------------------------------------------------

function measurementsCard() {
  const rows = S.data.rows.slice().reverse().map((r) => h("tr", {},
    h("td", { class: "t" }, r.date + (r.time_local ? " " + r.time_local.slice(0, 5) : "")), h("td", {}, r.plant_id), h("td", {}, r.cell),
    h("td", { class: "num" }, (+r.height_mm).toFixed(1)), h("td", {}, r.source),
    h("td", {}, r.image ? h("a", { href: "#", onclick: (e) => { e.preventDefault(); selectPhoto(r.image.replace(/^_sideview\//, ""), true); } }, r.image.split("/").pop()) : ""),
    h("td", {}, r.operator), h("td", {}, r.note), h("td", { class: "muted", style: "font-size:12px" }, r.warnings),
    h("td", {}, h("button", { class: "danger", title: "Delete this measurement", onclick: async () => { if (!confirm("Delete this measurement?")) return; try { await api(`/api/ds/${S.ds}/heights/row/${r.id}`, { method: "DELETE" }); await openDataset(S.ds, S.photo); } catch (e) { toast(e.message, true); } } }, "×"))));
  return h("div", { class: "card" }, h("h3", {}, `Measurements (${S.data.rows.length})`),
    S.data.rows.length ? h("div", { style: "max-height:360px;overflow:auto" }, h("table", { class: "notes" },
      h("thead", {}, h("tr", {}, ["Date", "Plant", "Cell", "Height (mm)", "Source", "Photo", "By", "Note", "Warnings", ""].map((c) => h("th", {}, c)))), h("tbody", {}, rows)))
      : h("p", { class: "muted" }, "No measurements yet."));
}

function manualCard() {
  const dl = h("datalist", { id: "keys" }, keyOptions().map(([v, l]) => h("option", { value: v }, l)));
  const el = { date: h("input", { type: "date", value: new Date().toISOString().slice(0, 10) }), key: h("input", { list: "keys", placeholder: "plant ID or cell" }),
    hmm: h("input", { type: "number", min: "0", step: "0.5", placeholder: "mm" }), note: h("input", { placeholder: "optional" }) };
  const ta = h("textarea", { placeholder: "date,plant_id,height_mm,note\n2026-12-03,A1,14.5,\n2026-12-03,WT-1,18," });
  const file = h("input", { type: "file", accept: ".csv,text/csv", onchange: () => { const f = file.files[0]; if (!f) return; const rd = new FileReader(); rd.onload = () => { ta.value = rd.result; }; rd.readAsText(f); } });
  const add = async (e) => {
    e.preventDefault();
    try { await api(`/api/ds/${S.ds}/heights/manual`, { json: { date: el.date.value, key: el.key.value, height_mm: el.hmm.value, note: el.note.value, operator: S.operator } }); toast("Added"); await openDataset(S.ds, S.photo); }
    catch (err) { toast(err.message, true); }
  };
  const imp = async () => {
    try {
      const r = await api(`/api/ds/${S.ds}/heights/import`, { json: { csv: ta.value } });
      toast(`Imported ${r.imported} row(s)` + (r.errors.length ? `; ${r.errors.length} rejected` : ""), !!r.errors.length);
      if (r.errors.length) alert("Rejected rows:\n" + r.errors.join("\n"));
      await openDataset(S.ds, S.photo);
    } catch (err) { toast(err.message, true); }
  };
  return h("div", { class: "card" }, h("h3", {}, "Measured by hand"), dl,
    h("form", { class: "row", onsubmit: add }, el.date, el.key, el.hmm, el.note, h("button", { type: "submit" }, "Add")),
    h("p", { class: "help" }, "Or paste / choose a CSV with columns date, plant_id (or cell), height_mm[, note]. A row for the same plant and date replaces an earlier hand value."),
    ta, h("div", { class: "row", style: "margin-top:6px" }, file, h("button", { onclick: imp }, "Import CSV")));
}

function settingsCard() {
  const s = S.data.settings || {};
  const f = (key, label, title) => { const i = h("input", { type: "number", min: "0", step: "any", value: s[key] != null ? s[key] : "", title }); i.dataset.key = key; return h("div", { class: "field" }, h("label", { title }, label), i); };
  const box = h("div", { class: "settings" },
    f("camera_height_mm", "Lens to soil D (mm)", "Distance from the lens to the soil, e.g. 350 (CM3 Wide), 1000 or 2000 (HQ). Not needed with a two-height calibration profile."),
    f("scale_height_mm", "Scale bar height (mm)", "Height above the soil of the scale bar used for scale.json (0 = on the soil)"),
    f("focal_mm", "Focal length (mm)", "Only when there is neither scale.json nor a calibration profile"),
    f("sensor_width_mm", "Sensor width (mm)", "With the focal length: Camera Module 3 6.451, HQ 6.287"),
    f("extrapolate_days", "Extrapolate (days)", "After a plant's last measurement: 0 = hold the last height; N = follow the recent slope for at most N days"));
  const save = async () => {
    const body = {};
    for (const i of box.querySelectorAll("input")) body[i.dataset.key] = i.value === "" ? null : +i.value;
    try { await api(`/api/ds/${S.ds}/heights/settings`, { method: "PUT", json: body }); toast("Settings saved"); } catch (e) { toast(e.message, true); }
  };
  return h("div", { class: "card" }, h("h3", {}, "Correction settings"),
    h("p", { class: "help" }, "With a trellis_calib profile calibrated at two heights, the scale comes from the profile. Otherwise the pinhole model uses D. The correction matters at every distance: a 5 cm plant reads +36 % in area at D = 35 cm, +10.8 % at 1 m and +5.1 % at 2 m."),
    box, h("div", { class: "row", style: "margin-top:8px" }, h("button", { onclick: save }, "Save settings")));
}

async function applyHeights() {
  try {
    const r = await api(`/api/ds/${S.ds}/heights/apply`, { json: {} });
    const hi = r.heights || {};
    toast(hi.status === "ok" ? (hi.scale ? `plants.csv rebuilt with height-corrected areas (${hi.scale.kind}${hi.scale.lens_to_soil_mm ? ", D " + hi.scale.lens_to_soil_mm + " mm" : ""})` : "plants.csv rebuilt with heights; areas NOT corrected: set the lens-to-soil distance") : `plants.csv rebuilt (heights: ${hi.status || hi.mode})`, hi.status === "ok" && !hi.scale);
  } catch (e) { toast(e.message, true); }
}

async function route() {
  const [id, photo] = location.hash.replace(/^#/, "").split("/");
  try {
    if (id) await openDataset(id, photo ? decodeURIComponent(photo) : null);
    else await showLibrary();
  } catch (e) { app.replaceChildren(h("p", { class: "pad err" }, `Error: ${e.message}`)); }
}
window.addEventListener("hashchange", () => { if (!S.ds || !location.hash.startsWith(`#${S.ds}`)) route(); });
route();
