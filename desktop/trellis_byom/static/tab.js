/* The dataset tab "Models": run a model you added on this entry's photos (or a folder of pictures
   in it, such as crops), and look at what it found. Shown by the dashboard (app.js) as a tab of
   its own; window.TrellisByomTab.render(body, dataset). */
"use strict";

(function () {
  const B = window.TrellisByom;
  if (!B || window.TrellisByomTab) return;
  const { el, api, toast, plural, fmtInt, fmtArea, fmtWhen, fmtMs, TASK_WORDS, RUN_ON_WORDS } = B;
  const T = { ds: null, info: null, run: null, data: null, k: 0, hidden: new Set(), metric: "count", unit: "px", timer: null, lastJob: null };
  // areas in mm² exist for this run (a scale was known for at least one of its pictures)
  const hasMm = () => !!(T.data && T.data.run.scale && T.data.run.scale.used);
  const mmOn = () => hasMm() && T.unit === "mm2";
  const areaOf = (p, c) => (mmOn() ? (p.class_areas_mm2 ? p.class_areas_mm2[c] : null) : (p.result.class_areas || {})[c]);
  const fmtA = (v) => (mmOn() ? fmtArea(v) : fmtInt(v));
  const unitWord = () => (mmOn() ? "mm²" : "px");
  const fileUrl = (rel, dl) => `/api/ds/${T.ds.id}/file?path=${encodeURIComponent(rel)}${dl ? "&download=1" : ""}`;

  async function render(body, ds) {
    T.ds = ds;
    B.fill(body, el("p", { class: "muted" }, "Loading…"));
    try {
      T.info = await api(`/api/ds/${ds.id}/my-models`);
    } catch (e) {
      B.fill(body, el("p", { class: "err" }, e.message));
      return;
    }
    if (!body.isConnected) return;
    const runs = T.info.runs;
    if (!T.run || !runs.some((r) => r.key === T.run.key)) T.run = runs[0] || null;
    B.fill(body, el("div", { class: "byom-tab" }, formCard(), el("div", { id: "byomResults", style: "display:flex;flex-direction:column;gap:14px;min-width:0" })));
    showJob(T.info.job);
    if (T.run) loadRun(T.run.key); else showNoResults();
  }

  // -- the run form -------------------------------------------------------------------------------

  function formCard() {
    const models = T.info.models;
    const f = (label, input, id) => el("div", { class: "field" }, el("label", { for: id }, label), input);
    const card = el("form", { class: "card form", id: "byomForm" }, el("h2", null, "Run a model"));
    if (!T.info.onnxruntime) card.append(el("p", { class: "err" }, "This copy of the app cannot run models: onnxruntime is missing."));
    if (!models.length) {
      card.append(el("p", { class: "muted" }, "No models added yet. Add one you trained on the ",
        el("a", { href: "/my-models/" }, "My models"), " page, then come back here."));
      card.append(jobBox());
      return card;
    }
    const sel = el("select", { id: "byomModel" });
    for (const group of ["photos", "crops"]) {
      const ms = models.filter((m) => (m.run_on || "photos") === group);
      if (ms.length) sel.append(el("optgroup", { label: `For ${RUN_ON_WORDS[group]}` }, ms.map((m) => el("option", { value: m.key }, `${m.name} ${m.version}`))));
    }
    const about = el("p", { class: "muted", style: "margin:0;font-size:12px", id: "byomAbout" });
    const folders = T.info.folders;
    const srcPhotos = el("input", { type: "radio", name: "byomSrc", value: "photos", id: "byomSrcPhotos", checked: true });
    const srcFolder = el("input", { type: "radio", name: "byomSrc", value: "folder", id: "byomSrcFolder", disabled: !folders.length });
    const folder = el("select", { id: "byomFolder", disabled: !folders.length },
      folders.length ? folders.map((x) => el("option", { value: x.rel }, `${x.rel} (${plural(x.pictures, "picture")})`)) : el("option", { value: "" }, "no folders of pictures in this entry"));
    const which = el("select", { id: "byomWhich" },
      el("option", { value: "all" }, "all of them"), el("option", { value: "hour" }, "one per hour"),
      el("option", { value: "hours" }, "one every … hours"), el("option", { value: "nth" }, "every …th photo"));
    const nInput = el("input", { type: "number", id: "byomN", min: 1, value: 6, class: "hidden", "aria-label": "how many" });
    const start = el("input", { type: "date", id: "byomStart", value: T.info.first || "", min: T.info.first, max: T.info.last });
    const end = el("input", { type: "date", id: "byomEnd", value: T.info.last || "", min: T.info.first, max: T.info.last });
    const dark = el("input", { type: "checkbox", id: "byomDark", checked: true });
    const masks = el("input", { type: "checkbox", id: "byomMasks" });
    const photoBox = el("fieldset", { id: "byomPhotoOpts" }, el("legend", null, "Which photos"),
      el("div", { class: "field row" }, which, nInput),
      el("div", { class: "row" }, f("From (local date)", start, "byomStart"), f("To", end, "byomEnd")),
      el("label", { class: "check" }, dark, "Skip dark (night) photos"));
    const sync = () => {
      const m = models.find((x) => x.key === sel.value);
      about.textContent = m ? `${TASK_WORDS[m.task] || m.task}: ${m.classes.join(", ")}. Made for ${RUN_ON_WORDS[m.run_on] || "photos"}.` +
        (m.licence ? ` Licence: ${m.licence}.` : "") : "";
      nInput.classList.toggle("hidden", !["hours", "nth"].includes(which.value));
      folder.disabled = !srcFolder.checked;
      photoBox.disabled = srcFolder.checked;
    };
    sel.addEventListener("change", () => {
      const m = models.find((x) => x.key === sel.value);   // a model for crops: offer the crops first
      if (m && m.run_on === "crops" && folders.length) srcFolder.checked = true;
      if (m && m.run_on === "photos") srcPhotos.checked = true;
      sync();
    });
    for (const x of [which, srcPhotos, srcFolder]) x.addEventListener("change", sync);
    card.addEventListener("submit", async (e) => {
      e.preventDefault();
      const opts = { model: sel.value, source: srcFolder.checked ? "folder" : "photos", folder: folder.value,
        skip_dark: dark.checked, masks: masks.checked };
      T.form = { model: sel.value, source: opts.source, folder: folder.value };   // kept when the tab is drawn again
      if (!srcFolder.checked) {
        if (which.value === "hour") opts.every_hours = 1;
        if (which.value === "hours") opts.every_hours = +nInput.value || 1;
        if (which.value === "nth") opts.every_n = +nInput.value || 1;
        if (start.value && start.value !== T.info.first) opts.start = start.value;
        if (end.value && end.value !== T.info.last) opts.end = end.value;
      }
      try {
        const job = await api(`/api/ds/${T.ds.id}/my-models/run`, { json: opts });
        toast(`${job.name}: started on ${plural(job.params.pictures, "picture")}`);
        showJob(job);
      } catch (err) { toast(err.message, true); }
    });
    card.append(f("Model", sel, "byomModel"), about,
      el("fieldset", null, el("legend", null, "Run it on"),
        el("label", { class: "radio" }, srcPhotos, el("span", null, `This entry's photos (${plural(T.info.photos, "photo")})`)),
        el("label", { class: "radio" }, srcFolder, el("span", null, "A folder of pictures in this entry, such as crops")), folder),
      photoBox,
      el("label", { class: "check" }, masks, "Also save the masks as pictures (PNG)"),
      el("button", { class: "primary", type: "submit", id: "byomStart" + "Btn" }, "Run the model"),
      el("p", { class: "muted", style: "margin:0;font-size:12px" }, "Runs in the background; one job at a time. Results go to this entry's folder, ",
        el("span", { class: "mono" }, "_analysis/models/"), ", one folder per model, so models are never mixed."),
      jobBox());
    if (T.run && models.some((m) => m.key === T.run.key)) sel.value = T.run.key;
    sel.dispatchEvent(new Event("change"));
    if (T.form && T.form.model === sel.value) {
      if (T.form.source === "folder" && folders.some((x) => x.rel === T.form.folder)) { srcFolder.checked = true; folder.value = T.form.folder; }
      if (T.form.source === "photos") srcPhotos.checked = true;
      sync();
    }
    return card;
  }

  function jobBox() {
    return el("div", { id: "byomJob", class: "hidden", style: "display:flex;flex-direction:column;gap:6px" },
      el("h3", { id: "byomJobTitle" }, "Running"), el("div", { id: "byomJobStatus", class: "muted", role: "status" }),
      el("div", { class: "progress" }, el("div", { id: "byomJobBar" })),
      el("div", null, el("button", { type: "button", class: "danger", id: "byomCancel", onclick: async () => { await api("/api/job/cancel", { method: "POST" }); poll(); } }, "Stop")));
  }

  function showJob(job) {
    if (typeof window.setJob === "function") window.setJob(job);        // the dashboard's top-bar pill
    const box = document.getElementById("byomJob");
    if (!box) return;
    const mine = job && job.kind === "model" && job.dataset === T.ds.id;
    const running = job && (job.status === "running" || job.status === "queued");
    if (running && !mine) {
      box.classList.remove("hidden");
      document.getElementById("byomJobStatus").textContent = `Another job is running (${job.name}, ${job.dataset_name}). Wait for it to finish.`;
      document.getElementById("byomCancel").classList.add("hidden");
    } else if (mine && (running || T.lastJob === job.id)) {
      box.classList.remove("hidden");
      document.getElementById("byomCancel").classList.toggle("hidden", !running);
      document.getElementById("byomJobTitle").textContent = running ? "Running" : "Last run";
      document.getElementById("byomJobBar").style.width = `${Math.round(job.progress * 100)}%`;
      const st = document.getElementById("byomJobStatus");
      st.className = job.status === "failed" ? "err" : "muted";
      st.textContent = running ? `${job.name}: ${job.phase} · ${Math.round(job.progress * 100)}% · ${Math.round(job.elapsed_s)} s`
        : job.status === "done" ? `${job.name}: finished in ${Math.round(job.elapsed_s)} s.`
          : job.status === "cancelled" ? `${job.name}: stopped. The earlier results, if any, are as they were.`
            : `${job.name}: did not finish: ${job.error || "unknown error"}`;
    } else {
      box.classList.add("hidden");
    }
    clearTimeout(T.timer);
    if (running) {
      if (mine) T.lastJob = job.id;
      T.timer = setTimeout(poll, 1000);
    } else if (mine && T.lastJob === job.id && job.status === "done" && T.doneShown !== job.id) {
      T.doneShown = job.id;
      T.run = { key: job.params.model };
      const body = document.getElementById("byomForm") && document.getElementById("byomForm").closest(".tab-body");
      if (body) render(body, T.ds);
    }
  }

  async function poll() {
    if (!document.getElementById("byomJob")) return;     // the tab was left
    try { showJob((await api("/api/job")).job); } catch (e) { /* server gone */ }
  }

  // -- results ------------------------------------------------------------------------------------

  function showNoResults() {
    const box = document.getElementById("byomResults");
    B.fill(box, el("div", { class: "card byom-card" }, el("h2", null, "Results"),
      el("p", { class: "byom-empty" }, T.info.models.length ? "No model has been run on this entry yet. Choose one and click Run the model." : "No results yet.")));
  }

  async function loadRun(key) {
    const box = document.getElementById("byomResults");
    B.fill(box, el("p", { class: "muted" }, "Loading the results…"));
    try {
      T.data = await api(`/api/ds/${T.ds.id}/my-models/${encodeURIComponent(key)}/results`);
    } catch (e) {
      B.fill(box, el("p", { class: "err" }, e.message));
      return;
    }
    T.run = { key };
    // the form's model menu follows the results shown, so the two never disagree
    const sel = document.getElementById("byomModel");
    if (sel && sel.value !== key && [...sel.options].some((o) => o.value === key)) { sel.value = key; sel.dispatchEvent(new Event("change")); }
    T.hidden = new Set();
    T.done = T.data.pictures.map((p, i) => ({ p, i })).filter((x) => x.p.result);
    T.k = Math.max(0, T.done.length - 1);
    const kind = T.done.length ? T.done[0].p.result.kind : "instances";
    T.metric = kind === "classification" ? "prob" : (kind === "segmentation" ? "area" : "count");
    T.unit = hasMm() ? "mm2" : "px";
    showResults();
  }

  function showResults() {
    const box = document.getElementById("byomResults");
    const run = T.data.run, m = run.model, st = run.settings;
    const runPicker = el("select", { id: "byomRun", "aria-label": "Results of" }, T.info.runs.map((r) =>
      el("option", { value: r.key, selected: r.key === T.run.key }, `${r.model.name} ${r.model.version} · ${fmtWhen(r.finished)}`)));
    runPicker.addEventListener("change", () => loadRun(runPicker.value));
    const dir = `_analysis/models/${T.run.key}`;
    const dl = (name, label) => el("a", { class: "btn", href: fileUrl(`${dir}/${name}`, true), download: name }, label || name);
    const head = el("section", { class: "card byom-card" },
      el("div", { class: "byom-runs" }, el("h2", null, "Results"), runPicker, el("div", { class: "spacer" }),
        dl("results.csv"), run.files.includes("instances.csv") ? dl("instances.csv") : null, dl("results.json"), dl("run.json")),
      el("p", { class: "muted", style: "margin:0" },
        `${m.name} ${m.version} (${TASK_WORDS[m.task] || m.task}) on ${st.source === "folder" ? `the pictures in ${st.folder}` : "this entry's photos"}: `,
        `${plural(run.analysed, "picture")} analysed` + (run.skipped ? `, ${plural(run.skipped, "skipped", "skipped")} (dark or unreadable)` : "") +
        `, ${fmtMs(run.ms_per_picture)} per picture. Finished ${fmtWhen(run.finished)}.` + (m.licence ? ` Licence: ${m.licence}.` : "")),
      scaleNote(run));
    if (!T.done.length) {
      B.fill(box, head, el("div", { class: "card byom-card" }, el("p", { class: "byom-empty" }, "No picture could be analysed (all were dark or unreadable).")));
      return;
    }
    T.viewer = B.viewer({ hidden: T.hidden, alt: "picture with what the model found" });
    const slider = el("input", { type: "range", min: 0, max: T.done.length - 1, value: T.k, id: "byomSlider", "aria-label": "Picture" });
    const label = el("span", { class: "frame-label", id: "byomFrameLabel" });
    const side = el("div", { id: "byomSide" });
    const go = (k) => { T.k = Math.min(T.done.length - 1, Math.max(0, k)); slider.value = T.k; showPicture(label, side); };
    slider.addEventListener("input", () => go(+slider.value));
    const viewerCard = el("section", { class: "card byom-card" },
      el("div", { class: "byom-try" }, el("div", null, T.viewer.root,
        el("div", { class: "byom-slider", style: "margin-top:8px" },
          el("button", { type: "button", title: "Previous picture", "aria-label": "Previous picture", onclick: () => go(T.k - 1) }, "◀"), slider,
          el("button", { type: "button", title: "Next picture", "aria-label": "Next picture", onclick: () => go(T.k + 1) }, "▶"), label)), side));
    const chartHost = el("div", { class: "byom-chart", id: "byomChart" });
    const chartCard = el("section", { class: "card byom-card" }, chartHead(chartHost), chartHost);
    const tableHost = el("div", { id: "byomTable" }, resultsTable(go));
    const tableCard = el("section", { class: "card byom-card" },
      el("div", { class: "byom-chart-head" }, el("h2", null, "Per picture"), unitSwitch("byomTableUnit")), tableHost);
    B.fill(box, head, viewerCard, chartCard, tableCard);
    showPicture(label, side);
    drawChart(chartHost, go);
    T.redraw = () => { drawChart(chartHost, go); T.viewer.redraw(); };
    // px <-> mm²: the chart, the table and the picture's legend follow
    T.setUnit = (u) => {
      T.unit = u;
      for (const b of document.querySelectorAll("[data-unit]")) b.setAttribute("aria-pressed", String(b.dataset.unit === u));
      B.fill(tableHost, resultsTable(go));
      showPicture(label, side);
      drawChart(chartHost, go);
    };
  }

  // Where the mm² come from, or why there are none; and whether the scale changed since the run.
  function scaleNote(run) {
    const sc = run.scale;
    if (!sc || run.model.task === "classification") return null;
    const check = (T.info.runs.find((r) => r.key === T.run.key) || {}).scale_check || {};
    const out = [];
    if (check.state && check.state !== "current") out.push(el("p", { class: "byom-note warn", role: "status", id: "byomScaleOld" }, check.message));
    if (sc.used) {
      const mm = sc.mm_per_px != null ? `${+sc.mm_per_px.toPrecision(4)} mm per px` :
        `${+sc.mm_per_px_range[0].toPrecision(4)} to ${+sc.mm_per_px_range[1].toPrecision(4)} mm per px`;
      out.push(el("p", { class: "muted byom-note", id: "byomScale" }, `Areas in mm² use the scale of each picture: ${mm}, from the ${(sc.sources || []).join(", ")}` +
        (sc.pictures < sc.of ? ` (${sc.pictures} of ${sc.of} pictures).` : ".")));
      for (const v of sc.validity || []) out.push(el("p", { class: "muted byom-note" }, v[0].toUpperCase() + v.slice(1) + "."));
      if (sc.reason) out.push(el("p", { class: "muted byom-note" }, sc.reason));
    } else if (sc.reason) {
      out.push(el("p", { class: "muted byom-note", id: "byomScale" }, sc.reason));
    }
    return out;
  }

  // "Area in px | mm²", shown when this run has areas in mm²
  function unitSwitch(id) {
    if (!hasMm() || T.done[0].p.result.kind === "classification") return null;
    return el("div", { class: "byom-seg", role: "group", "aria-label": "Areas in", id }, [["px", "Area (px)"], ["mm2", "Area (mm²)"]].map(([u, l]) =>
      el("button", { type: "button", "data-unit": u, "aria-pressed": String(T.unit === u), onclick: () => T.setUnit(u) }, l)));
  }

  function showPicture(label, side) {
    const { p } = T.done[T.k];
    const res = p.result;
    const m = T.data.run.model;
    const text = `${T.k + 1}/${T.done.length} · ${p.time ? fmtWhen(p.time) : p.rel.split("/").pop()}`;
    label.textContent = text;
    T.viewer.set(fileUrl(p.rel), res, text);
    const draw = () => {
      T.viewer.redraw();
      B.fill(side, el("h3", null, p.group ? `${p.group}` : "This picture"),
        B.legend(res, { hidden: T.hidden, classes: m.shown_classes || m.classes, onchange: draw, mm2: mmOn() ? (p.class_areas_mm2 || {}) : null }),
        mmOn() && !p.class_areas_mm2 ? el("p", { class: "muted", style: "margin:0;font-size:12px" }, "No scale for this picture: areas in mm² are not known.") : null,
        B.numbers(res, res.ms, { scale: p.mm_per_px ? { mm_per_px: p.mm_per_px, source: p.scale_source } : null }),
        el("div", { class: "muted mono", style: "font-size:11px;overflow-wrap:anywhere" }, p.rel),
        p.mask ? el("a", { class: "btn", href: fileUrl(`_analysis/models/${T.run.key}/${p.mask}`, true), download: p.mask.split("/").pop() }, "Mask (PNG)") : null);
    };
    draw();
  }

  function chartHead(host) {
    const kind = T.done[0].p.result.kind;
    const opts = kind === "classification" ? [["prob", "Probability"]] : [["count", "Count"], ["area", "Area"]];
    const seg = el("div", { class: "byom-seg", role: "group", "aria-label": "Show" }, opts.map(([k, l]) =>
      el("button", { type: "button", "aria-pressed": String(T.metric === k), onclick: (e) => {
        T.metric = k; for (const b of seg.children) b.setAttribute("aria-pressed", String(b === e.currentTarget));
        const us = document.getElementById("byomChartUnit"); if (us) us.classList.toggle("hidden", k !== "area");
        T.redraw();
      } }, l)));
    const units = unitSwitch("byomChartUnit");
    if (units && T.metric !== "area") units.classList.add("hidden");
    const groups = new Set(T.done.map((x) => x.p.group));
    const timed = T.done.every((x) => x.p.t != null);
    const what = groups.size > 1 ? `, all ${groups.size} folders added up` : "";
    const each = timed ? "each point a time" : groups.size > 1 ? "no time in the pictures' names: point N is the Nth picture of each folder"
      : "no time in the pictures' names: one point per picture";
    return el("div", { class: "byom-chart-head" }, el("h2", null, timed ? "Over time" : "Through the pictures"), seg, units,
      el("span", { class: "muted", style: "font-size:12px" }, `per class, ${each}${what}; click a point to see that picture`),
      el("div", { class: "spacer" }), el("div", { class: "byom-chart-legend", id: "byomChartLegend" }));
  }

  // One point per time (pictures taken at the same time, crops of one photo, are added up).
  function drawChart(host, go) {
    const m = T.data.run.model;
    const names = (m.shown_classes || m.classes).slice(0, 8);
    const pts = [];
    const byTime = new Map();
    const seen = {};
    const multi = new Set(T.done.map((x) => x.p.group)).size > 1;
    for (const x of T.done) {
      // pictures of one moment are added up: the same time, or (crops without a time in their
      // name) the same place in each folder: the 1st of every pot, the 2nd of every pot...
      const nth = (seen[x.p.group] = (seen[x.p.group] || 0) + 1);
      const key = x.p.t != null ? x.p.t : (multi ? `#${nth}` : x.p.rel.split("/").pop());
      let pt = byTime.get(key);
      if (!pt) { pt = { t: x.p.t, time: x.p.time, name: key, k: T.done.indexOf(x), n: 0, v: {} }; byTime.set(key, pt); pts.push(pt); }
      pt.n += 1;
      const r = x.p.result;
      for (const c of names) {
        const v = T.metric === "count" ? (r.counts || {})[c] : T.metric === "area" ? areaOf(x.p, c) : (r.probabilities || {})[c];
        if (v == null && T.metric === "area" && mmOn()) { pt.nomm = true; continue; }   // no scale for this picture
        pt.v[c] = (pt.v[c] || 0) + (v || 0);
      }
    }
    if (T.metric === "area" && mmOn()) for (const pt of pts) if (pt.nomm) for (const c of names) pt.v[c] = null;
    if (T.metric === "prob") for (const pt of pts) for (const c of names) pt.v[c] /= pt.n;   // the mean probability
    const useTime = pts.every((p) => p.t != null);
    if (useTime) pts.sort((a, b) => a.t - b.t);
    const xs = pts.map((p, i) => (useTime ? p.t : i));
    const series = names.filter((c) => !T.hidden.has(c)).map((c) => ({ name: c, colour: B.colourOf(m.classes, c), values: pts.map((p) => p.v[c]) }));
    const lg = document.getElementById("byomChartLegend");
    if (lg) B.fill(lg, ...series.map((s) => el("span", null, B.swatch(s.colour), s.name)));
    B.lineChart(host, xs, series, {
      label: `${T.metric === "count" ? "Count" : T.metric === "area" ? (mmOn() ? "Area in mm²" : "Area in pixels") : "Probability"} per class over time`,
      xfmt: (i) => (pts[i].time ? fmtWhen(pts[i].time) : multi ? `picture ${pts[i].name.slice(1)} of each folder` : String(pts[i].name)),
      yfmt: T.metric === "prob" ? (v) => `${Math.round(v * 100)}%` : T.metric === "area" && mmOn() ? (v) => `${fmtArea(v)} mm²` : T.metric === "area" ? (v) => `${fmtInt(v)} px` : undefined,
      onpick: (i) => go(pts[i].k),
    });
  }

  function resultsTable(go) {
    const m = T.data.run.model;
    const names = m.shown_classes || m.classes;
    const kind = T.done[0].p.result.kind;
    const cols = kind === "classification" ? ["class", "score"] : names.flatMap((c) => [`${c}: count`, `${c}: area (${unitWord()})`]);
    const tb = el("tbody");
    const rows = T.data.pictures;
    const shown = rows.slice(0, 500);
    for (const p of shown) {
      const r = p.result;
      const k = T.done.findIndex((x) => x.p === p);
      const cells = [];
      if (!r) cells.push(el("td", { colspan: cols.length, class: "muted" }, `skipped: ${p.skipped}`));
      else if (kind === "classification") cells.push(el("td", null, r.top.class), el("td", { class: "num" }, `${Math.round(r.top.score * 100)}%`));
      else for (const c of names) cells.push(el("td", { class: "num" }, fmtInt((r.counts || {})[c])), el("td", { class: "num" }, fmtA(areaOf(p, c))));
      tb.append(el("tr", null,
        el("td", { class: "mono", style: "white-space:nowrap" }, k >= 0 ? el("a", { href: "#", onclick: (e) => { e.preventDefault(); go(k); window.scrollTo({ top: 0, behavior: "smooth" }); } }, p.time ? fmtWhen(p.time) : `${k + 1}`) : (p.time ? fmtWhen(p.time) : "-")),
        el("td", { class: "muted", style: "overflow-wrap:anywhere" }, (p.group ? p.group + " / " : "") + p.rel.split("/").pop()), cells));
    }
    return el("div", null, el("div", { class: "byom-scroll" }, el("table", { class: "byom-table" },
      el("thead", null, el("tr", null, el("th", null, T.done.every((x) => x.p.time) ? "Time" : "Time or number"), el("th", null, "Picture"), cols.map((c) => el("th", { class: "num" }, c)))), tb)),
      rows.length > shown.length ? el("p", { class: "muted" }, `The first 500 of ${rows.length.toLocaleString("en-GB")} pictures; all are in results.csv.`) : null);
  }

  window.addEventListener("resize", () => { if (T.redraw && document.getElementById("byomChart")) T.redraw(); });
  document.addEventListener("click", (e) => {   // the theme button: the chart's colours follow
    if (e.target.closest && e.target.closest("#themeBtn") && T.redraw && document.getElementById("byomChart")) setTimeout(T.redraw, 0);
  });
  window.TrellisByomTab = { render };
})();
