/* Trellis dashboard: measurement-calibration page (/calib/). Lists calibration sessions per
   dataset, lets the user click scale-bar ends / colour-chart corners on calibration shots
   (saved to the session's manual.json), computes the profile and links the report. */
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
  const init = { method: opts.method || "GET", headers: {} };
  if (opts.json !== undefined) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(opts.json); }
  const r = await fetch(path, init);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}

const STATE_TEXT = { calibrated: "calibrated", warn: "calibrated (check warnings)", invalid: "invalid: camera moved / refocused",
  not_computed: "shots taken, profile not computed", none: "no calibration", error: "error" };
const app = document.getElementById("app");
const S = { lib: null, ds: null, sid: null, sess: null, shot: null, tool: null, pts: [], poll: null };

function badge(st, text) { return h("span", { class: `cbadge ${st}` }, text || st); }

async function loadLibrary(refresh) {
  S.lib = await api(`/api/calib/library${refresh ? "?refresh=1" : ""}`);
  renderLibrary();
}

function renderLibrary() {
  document.getElementById("crumb").textContent = "";
  const rows = S.lib.datasets.map(d => h("tr", {},
    h("td", {}, h("a", { href: `#${d.id}` }, d.name)),
    h("td", {}, badge(d.state, STATE_TEXT[d.state] || d.state)),
    h("td", {}, String(d.sessions.length)),
    h("td", {}, (() => {
      const a = d.sessions.find(s => s.session_id === d.active);
      if (!a) return "";
      const p = a.profile || {};
      return [p.px_per_mm ? `${p.px_per_mm.toFixed(3)} px/mm` : "", p.rms_px != null ? ` · RMS ${p.rms_px.toFixed(2)} px` : "",
        p.delta_e_after != null ? ` · ΔE ${p.delta_e_before.toFixed(1)}→${p.delta_e_after.toFixed(1)}` : "",
        a.frames_covered != null ? ` · covers ${a.frames_covered}/${d.count} frames` : ""].join("");
    })())));
  app.replaceChildren(
    h("h2", {}, "Measurement calibration"),
    h("p", { class: "muted" }, "Sessions taken with the camera's /calibrate wizard live in <dataset>/_calibration/<session>/. ",
      "A profile turns them into lens undistortion, px/mm, colour correction and a flat field (python -m trellis_calib)."),
    h("div", { class: "crow" }, h("button", { onclick: () => loadLibrary(true) }, "Rescan")),
    h("table", {}, h("tr", {}, h("th", {}, "Dataset"), h("th", {}, "Status"), h("th", {}, "Sessions"), h("th", {}, "Active profile")), rows));
}

async function openDataset(id) {
  if (!S.lib) await loadLibrary();
  S.ds = S.lib.datasets.find(d => d.id === id);
  if (!S.ds) { renderLibrary(); return; }
  const st = await api(`/api/ds/${id}/calibration`);
  document.getElementById("crumb").textContent = `› ${S.ds.name}`;
  const list = st.sessions.map(s => h("tr", {},
    h("td", {}, h("a", { href: `#${id}/${s.session_id}` }, s.session_id), s.note ? h("div", { class: "muted" }, s.note) : null),
    h("td", {}, Object.entries(s.counts).filter(([, n]) => n).map(([k, n]) => `${k} ${n}`).join(", ")),
    h("td", {}, s.has_profile ? [badge(s.validity.status), " ", Object.entries(s.profile.steps || {}).map(([k, v]) => badge(v, k))] : badge("not_computed", "no profile")),
    h("td", {}, (s.validity && s.validity.warnings.length) ? s.validity.warnings.join(" · ") : "")));
  app.replaceChildren(h("h2", {}, `${S.ds.name}: `, badge(st.state, STATE_TEXT[st.state])),
    st.sessions.length ? h("table", {}, h("tr", {}, h("th", {}, "Session"), h("th", {}, "Shots"), h("th", {}, "Profile"), h("th", {}, "Validity")), list)
      : h("p", {}, "No calibration sessions. Copy <camera data>/_calibration/ into this dataset folder."));
}

async function openSession(id, sid) {
  if (!S.lib) await loadLibrary();
  S.ds = S.lib.datasets.find(d => d.id === id);
  S.sid = sid;
  S.sess = await api(`/api/ds/${id}/calibration/${sid}`);
  document.getElementById("crumb").textContent = `› ${S.ds ? S.ds.name : id} › ${sid}`;
  renderSession();
  if (S.sess.job && S.sess.job.running) pollJob();
}

function renderSession() {
  const s = S.sess, base = `/api/ds/${S.ds.id}/calibration/${S.sid}`;
  const shots = s.shots.map(x => {
    const man = (x.step === "scale" && (s.manual.scale || {})[x.name]) || (x.step === "colour" && (s.manual.chart || {})[x.name]);
    return h("figure", { class: `${S.shot && S.shot.name === x.name ? "sel" : ""} ${x.excluded ? "ex" : ""}`, onclick: () => selectShot(x) },
      h("img", { src: `${base}/shot/${encodeURIComponent(x.name)}?w=320`, loading: "lazy", alt: "" }),
      h("figcaption", {}, `${x.step} #${x.index}`, x.params && x.params.height_mm != null ? ` · ${x.params.height_mm} mm` : "",
        man ? " · manual" : "", x.excluded ? " · excluded" : ""));
  });
  const job = s.job;
  app.replaceChildren(
    h("h2", {}, `Session ${S.sid}`),
    h("div", { class: "crow" },
      h("button", { onclick: compute, disabled: job && job.running }, s.has_profile ? "Recompute profile" : "Compute profile"),
      s.has_report ? h("a", { href: `${base}/report`, target: "_blank" }, "Open report") : null,
      s.has_profile ? h("a", { href: `${base}/profile?download=1`, download: "" }, "Download profile JSON") : null,
      h("a", { href: `#${S.ds.id}` }, "All sessions of this dataset")),
    job ? h("div", { class: "clog", id: "clog" }, (job.log || []).join("\n") + (job.error ? `\nERROR: ${job.error}` : "") + (job.running ? "\n..." : "")) : "",
    h("p", { class: "muted" }, "Click a scale shot to mark the bar ends by hand (if auto-detection failed or you used a ruler), ",
      "or a colour shot to click the centres of patches 1 (dark skin), 6 (bluish green), 24 (black) and 19 (white). ",
      "Then recompute."),
    h("div", { class: "cshots" }, shots),
    h("div", { id: "tool" }));
  if (S.shot) renderTool();
}

function selectShot(x) {
  S.shot = x;
  S.tool = x.step === "scale" ? "scale" : x.step === "colour" ? "chart" : null;
  const m = S.sess.manual || {};
  S.pts = (S.tool === "scale" && m.scale && m.scale[x.name] ? m.scale[x.name].points : null)
    || (S.tool === "chart" && m.chart && m.chart[x.name]) || [];
  S.pts = S.pts.slice();
  renderSession();
}

function renderTool() {
  const x = S.shot, base = `/api/ds/${S.ds.id}/calibration/${S.sid}`;
  const [W, H] = x.resolution || [4608, 2592];
  const need = S.tool === "scale" ? 2 : S.tool === "chart" ? 4 : 0;
  const img = h("img", { src: `${base}/shot/${encodeURIComponent(x.name)}?w=1600`, alt: x.name });
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("preserveAspectRatio", "none");
  const r = Math.max(W, H) / 150;
  const pts = S.pts;
  if (S.tool === "scale" && pts.length === 2) {
    const l = document.createElementNS(svg.namespaceURI, "line");
    Object.entries({ x1: pts[0][0], y1: pts[0][1], x2: pts[1][0], y2: pts[1][1], stroke: "#ff3030", "stroke-width": r / 2 }).forEach(([k, v]) => l.setAttribute(k, v));
    svg.append(l);
  }
  if (S.tool === "chart" && pts.length >= 2) {
    const pl = document.createElementNS(svg.namespaceURI, "polygon");
    pl.setAttribute("points", pts.map(p => p.join(",")).join(" "));
    pl.setAttribute("fill", "none"); pl.setAttribute("stroke", "#ffe600"); pl.setAttribute("stroke-width", r / 3);
    svg.append(pl);
  }
  pts.forEach((p, i) => {
    const c = document.createElementNS(svg.namespaceURI, "circle");
    c.setAttribute("cx", p[0]); c.setAttribute("cy", p[1]); c.setAttribute("r", r);
    c.setAttribute("fill", "none"); c.setAttribute("stroke", "#ffe600"); c.setAttribute("stroke-width", r / 3);
    svg.append(c);
    const t = document.createElementNS(svg.namespaceURI, "text");
    t.setAttribute("x", p[0] + r * 1.3); t.setAttribute("y", p[1] - r * 1.3); t.setAttribute("fill", "#ffe600");
    t.setAttribute("font-size", r * 2.2);
    t.textContent = S.tool === "chart" ? ["1", "6", "24", "19"][i] : String(i + 1);
    svg.append(t);
  });
  img.addEventListener("click", ev => {
    if (!need) return;
    const b = img.getBoundingClientRect();
    const p = [Math.round((ev.clientX - b.left) / b.width * W * 10) / 10, Math.round((ev.clientY - b.top) / b.height * H * 10) / 10];
    S.pts = S.pts.length >= need ? [p] : S.pts.concat([p]);
    renderTool();
  });
  const excluded = S.sess.manual.exclude || [];
  const isEx = excluded.includes(x.name);
  const lenInput = h("input", { type: "number", step: "0.1", value: (S.sess.manual.scale || {})[x.name] ? S.sess.manual.scale[x.name].length_mm : 120, style: "width:7rem" });
  const tool = document.getElementById("tool");
  tool.replaceChildren(...[  // replaceChildren writes null as the text "null": leave those out
    h("h2", {}, x.name),
    h("div", { class: "crow" },
      need ? h("span", {}, S.tool === "scale" ? `Click both ends of a known length (${pts.length}/2).` : `Click patch centres 1, 6, 24, 19 in that order (${pts.length}/4).`) : h("span", { class: "muted" }, "No manual tool for this step."),
      S.tool === "scale" ? h("label", {}, "Length (mm) ", lenInput) : null,
      need ? h("button", { disabled: pts.length !== need, onclick: () => saveManual(S.tool === "scale" ? { scale: { [x.name]: { points: S.pts, length_mm: +lenInput.value } } } : { chart: { [x.name]: S.pts } }) }, "Save") : null,
      need ? h("button", { onclick: () => { S.pts = []; saveManual(S.tool === "scale" ? { scale: { [x.name]: null } } : { chart: { [x.name]: null } }); } }, "Use auto-detection") : null,
      h("button", { onclick: () => saveManual({ exclude: isEx ? excluded.filter(n => n !== x.name) : excluded.concat([x.name]) }) }, isEx ? "Include shot" : "Exclude shot")),
    x.sanity && x.sanity.checks ? h("ul", { class: "muted" }, x.sanity.checks.map(c => h("li", {}, `${c.level}: ${c.msg}`))) : null,
    h("div", { class: "ctool" }, img, svg)].filter(Boolean));
}

async function saveManual(patch) {
  try {
    const r = await api(`/api/ds/${S.ds.id}/calibration/${S.sid}/manual`, { method: "PUT", json: patch });
    S.sess.manual = r.manual;
    S.sess.shots.forEach(s => { s.excluded = (r.manual.exclude || []).includes(s.name); });
    renderSession();
  } catch (e) { alert(e.message); }
}

async function compute() {
  try {
    await api(`/api/ds/${S.ds.id}/calibration/${S.sid}/compute`, { method: "POST", json: { alpha: 0.5 } });
    pollJob();
  } catch (e) { alert(e.message); }
}

function pollJob() {
  clearTimeout(S.poll);
  S.poll = setTimeout(async () => {
    const r = await api(`/api/ds/${S.ds.id}/calibration/${S.sid}/compute`).catch(() => null);
    if (!r || !r.job) return;
    S.sess.job = r.job;
    if (!r.job.running) {
      S.lib = null;
      await openSession(S.ds.id, S.sid);
      return;
    }
    const log = document.getElementById("clog");
    if (log) log.textContent = r.job.log.join("\n") + "\n...";
    else renderSession();
    pollJob();
  }, 1000);
}

async function route() {
  const [id, sid] = location.hash.replace(/^#/, "").split("/");
  S.shot = null;
  try {
    if (id && sid) await openSession(id, sid);
    else if (id) await openDataset(id);
    else await loadLibrary();
  } catch (e) {
    app.replaceChildren(h("p", { class: "pad" }, `Error: ${e.message}`));
  }
}
window.addEventListener("hashchange", route);
route();
