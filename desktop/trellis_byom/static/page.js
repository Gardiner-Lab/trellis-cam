/* My models: add a model you trained yourself (checked, tried on a picture), and the models added. */
"use strict";

(function () {
  const B = window.TrellisByom;
  const { el, api, toast, plural, fmtBytes, fmtWhen, fmtMs, TASK_WORDS, RUN_ON_WORDS } = B;
  const app = document.getElementById("app");
  const S = { info: null, check: null, removed: null, rechecks: {} };
  const DOCS = "docs/BRING_YOUR_OWN_MODEL.md";

  B.applyTheme();
  B.themeButton(document.getElementById("themeBtn"), () => { if (S.viewer) S.viewer.redraw(); });

  // -- the page --------------------------------------------------------------------------------

  async function load() {
    try {
      S.info = await api("/api/my-models");
    } catch (e) {
      B.fill(app, el("p", { class: "err pad" }, e.message));
      return;
    }
    render();
  }

  function render() {
    const head = el("div", { class: "page-head" }, el("h1", null, "My models"),
      el("span", { class: "muted", id: "modelCount" }, countText()));
    const intro = el("p", { class: "byom-intro muted" },
      "Add a model that you or your colleagues trained, and run it on your photos: YOLO (detect or segment), ",
      "Mask R-CNN, U-Net and other segmentation models, and picture classifiers, exported to ONNX. ",
      "A model comes as a folder (or a .zip of it) with model.onnx and model.json (a SAM model: encoder.onnx and decoder.onnx). How to prepare one is in ",
      el("span", { class: "mono" }, DOCS), " of Trellis Cam.");
    const parts = [head, intro];
    if (!S.info.onnxruntime) parts.push(el("p", { class: "err" }, "This copy of the app cannot run models: onnxruntime is missing."));
    parts.push(el("div", { class: "byom-grid" }, addCard(), listCard()));
    B.fill(app, ...parts);
    if (window.TrellisTopNav) TrellisTopNav.markCurrent();
  }

  function countText() { return S.info.models.length ? plural(S.info.models.length, "model") + " added" : ""; }

  function renderList() {
    const n = document.getElementById("modelCount");
    if (n) n.textContent = countText();
    const old = document.getElementById("listCard");
    if (old) old.replaceWith(listCard()); else render();
  }

  // -- adding a model ----------------------------------------------------------------------------

  function addCard() {
    const card = el("section", { class: "card byom-card", id: "addCard", "aria-labelledby": "addTitle" });
    const path = el("input", { type: "text", id: "modelPath", placeholder: "/path/to/the/model folder (or its .zip)", "aria-label": "The model folder's path", spellcheck: "false" });
    const zipInput = el("input", { type: "file", accept: ".zip,application/zip", class: "byom-file", id: "zipInput", tabindex: "-1", "aria-hidden": "true" });
    zipInput.addEventListener("change", () => { if (zipInput.files[0]) uploadZip(zipInput.files[0]); zipInput.value = ""; });
    const choose = el("div", { class: "byom-choose" },
      S.info.can_choose ? el("button", { class: "primary", id: "chooseFolder", type: "button", onclick: () => checkPath(null, "folder") }, "Choose the model's folder…") : null,
      el("button", { type: "button", id: "chooseZip", class: S.info.can_choose ? "" : "primary",
        onclick: () => (S.info.can_choose_file ? checkPath(null, "zip") : zipInput.click()) }, "Choose a .zip…"),
      zipInput,
      el("span", { class: "byom-or" }, "or type its path"), path,
      el("button", { type: "button", id: "checkPath", onclick: () => (path.value.trim() ? checkPath(path.value.trim()) : (toast("Type the folder's path first", true), path.focus())) }, "Check"));
    path.addEventListener("keydown", (e) => { if (e.key === "Enter" && path.value.trim()) checkPath(path.value.trim()); });
    card.append(el("h2", { id: "addTitle" }, "Add a model"),
      el("p", { class: "muted", style: "margin:0" }, "The app checks the model, runs it on its sample picture (or one of yours) and shows what it finds. ",
        "Nothing is added until you click Add. Only model.onnx (for SAM: encoder.onnx and decoder.onnx) is ever run, by the app's own ONNX runtime; nothing else in the folder is."),
      choose, el("div", { id: "checkResult" }));
    if (S.check) setTimeout(() => showCheck(S.check), 0);
    return card;
  }

  function busy(text) {
    const box = document.getElementById("checkResult");
    B.fill(box, el("p", { class: "muted" }, text));
  }

  async function checkPath(path, choose) {
    busy(path ? "Checking the model…" : "Waiting for you to choose…");
    try {
      const r = await api("/api/my-models/check", { json: path ? { path } : { choose } });
      if (r.cancelled) { B.fill(document.getElementById("checkResult"), ); return; }
      S.check = r;
      showCheck(r);
    } catch (e) {
      B.fill(document.getElementById("checkResult"), el("p", { class: "err" }, e.message));
    }
  }

  async function uploadZip(file) {
    busy(`Unpacking and checking ${file.name}…`);
    try {
      const r = await api(`/api/my-models/upload?kind=zip&name=${encodeURIComponent(file.name)}`, { raw: file, type: "application/zip" });
      S.check = r;
      showCheck(r);
    } catch (e) {
      B.fill(document.getElementById("checkResult"), el("p", { class: "err" }, e.message));
    }
  }

  function facts(m, rep) {
    const dl = el("dl", { class: "byom-facts" });
    const add = (k, v) => { if (v != null && v !== "") dl.append(el("dt", null, k), el("dd", null, v)); };
    const inp = m.input || {};
    add("What it does", m.task ? `${TASK_WORDS[m.task] || m.task} (reader ${m.reader})` : "");
    add("Classes", (m.classes || []).length ? el("span", { class: "row", style: "gap:4px 12px" }, m.classes.map((c) =>
      el("span", { class: "legend-item" }, B.swatch(B.colourOf(m.classes, c, m.colours)), c))) : "");
    add("Run it on", RUN_ON_WORDS[m.run_on] || "");
    add("Picture given to it", inp.size ? `${inp.size[0]}×${inp.size[1]} px, ${inp.resize === "letterbox" ? "shape kept, sides padded" : inp.resize === "pad" ? "shape kept, padded" : "stretched"}`
      : inp.resize === "keep" ? `its own shape, longest side up to ${inp.max_side} px` : "");
    add("Colours", inp.channels ? `${inp.channels}, values ${inp.scale}${inp.mean ? `, mean ${inp.mean.join(" ")} / std ${inp.std ? inp.std.join(" ") : "1"}` : ""}` : "");
    add("Made by", (m.authors || []).join(", ") || el("span", { class: "muted" }, "not given"));
    add("Trained on", m.trained_on);
    add("Licence", m.licence || el("span", { class: "muted" }, "not given"));
    if (m.link) add("More about it", el("a", { href: m.link, target: "_blank", rel: "noopener noreferrer" }, m.link));
    add("About", m.description);
    if (rep) {
      add("Size", fmtBytes(rep.size));
      if (rep.sha256) add("Fingerprint (sha256)", el("span", { class: "mono", title: rep.sha256 }, rep.sha256.slice(0, 16) + "…"));
      add("Files", rep.files.map((f) => f.name).join(", "));
    }
    return dl;
  }

  function lists(rep) {
    const out = [];
    if (rep.problems.length) out.push(el("h3", null, "To fix before it can be added"), el("ul", { class: "byom-list problems" }, rep.problems.map((p) => el("li", null, p))));
    if (rep.warnings.length) out.push(el("h3", null, "Good to know"), el("ul", { class: "byom-list warnings" }, rep.warnings.map((p) => el("li", null, p))));
    if (rep.guessed.length) out.push(el("h3", null, "Worked out by the app (not in model.json)"), el("ul", { class: "byom-list guessed" }, rep.guessed.map((p) => el("li", null, p))));
    return out;
  }

  function showCheck(r) {
    const box = document.getElementById("checkResult");
    const rep = r.report, m = rep.meta || {};
    const title = m.name ? `${m.name} ${m.version || ""}` : "This folder";
    const status = el("div", { class: "byom-status " + (rep.ok ? "ok" : "bad"), role: "status" }, el("span", { class: "dot", "aria-hidden": "true" }),
      rep.ok ? `${title}: ready to try and add` : `${title}: ${plural(rep.problems.length, "problem")} to fix`);
    const parts = [el("hr", { style: "border:0;border-top:1px solid var(--border);margin:4px 0" }), status,
      el("div", { class: "muted mono" }, r.source)];
    parts.push(...lists(rep));
    if (m.name || m.reader) parts.push(facts(m, rep));
    if (rep.licence_text) parts.push(el("details", null, el("summary", null, "Licence text (from the folder)"), el("pre", { class: "byom-licence" }, rep.licence_text)));
    if (rep.ok) parts.push(tryBox(r));
    const addBtn = el("button", { class: "primary", id: "addModel", disabled: !rep.ok, onclick: () => addModel(r, addBtn) }, r.exists ? "Replace the one added" : "Add to Trellis Cam");
    if (r.exists) parts.push(el("p", { class: "muted", style: "margin:0" }, `${m.name} ${m.version} is added already. Adding it again replaces it.`));
    parts.push(el("div", { class: "byom-actions" }, addBtn,
      el("button", { type: "button", onclick: () => { S.check = null; B.fill(box, ); } }, "Cancel"),
      m.licence ? el("span", { class: "muted" }, `By adding it you accept its licence: ${m.licence}.`) : null));
    B.fill(box, ...parts);
    if (rep.ok && r.sample_url) runTry(r, "sample");
  }

  function tryBox(r) {
    const m = r.report.meta;
    S.hidden = new Set();
    S.viewer = B.viewer({ placeholder: r.sample_url ? "Running the model on its sample picture…" : "This model has no sample picture: try it on one of yours.",
      hidden: S.hidden, colours: m.colours, alt: "the picture the model was tried on" });
    const photo = el("input", { type: "file", accept: "image/jpeg,image/png", class: "byom-file", id: "photoInput", tabindex: "-1", "aria-hidden": "true" });
    photo.addEventListener("change", async () => {
      const f = photo.files[0];
      photo.value = "";
      if (!f) return;
      try {
        await api(`/api/my-models/upload?kind=photo&token=${r.token}`, { raw: f, type: f.type === "image/png" ? "image/png" : "image/jpeg" });
        runTry(r, "own");
      } catch (e) { toast(e.message, true); }
    });
    const side = el("div", { class: "byom-legend-box", id: "tryInfo" }, el("p", { class: "muted" }, "The result shows here."));
    return el("div", null,
      el("h3", { style: "margin:6px 0" }, "Try it"),
      el("div", { class: "byom-actions", style: "margin-bottom:8px" },
        r.sample_url ? el("button", { type: "button", id: "trySample", onclick: () => runTry(r, "sample") }, "On its sample picture") : null,
        el("button", { type: "button", id: "tryOwn", onclick: () => photo.click() }, "On a picture of yours…"), photo),
      el("div", { class: "byom-try" }, S.viewer.root, side));
  }

  async function runTry(r, which) {
    const info = document.getElementById("tryInfo");
    if (!info) return;
    B.fill(info, el("p", { class: "muted" }, "Running the model…"));
    try {
      const out = await api(`/api/my-models/check/${r.token}/run`, { json: { photo: which } });
      const res = out.result;
      const draw = () => {
        S.viewer.redraw();
        B.fill(info, 
          el("h3", null, which === "own" ? "On your picture" : "On its sample picture"),
          B.legend(res, { hidden: S.hidden, colours: r.report.meta.colours, onchange: draw }),
          B.numbers(res, out.ms),
          el("div", { class: "muted", style: "font-size:12px" }, `The first run took ${fmtMs(out.first_ms)}, loading the model included.`),
          out.expected ? (out.differences.length
            ? el("div", null, el("b", { class: "err" }, "Not what its makers expected (sample_expected.json):"), el("ul", { class: "byom-list problems" }, out.differences.map((d) => el("li", null, d))))
            : el("div", { class: "byom-status ok" }, el("span", { class: "dot" }), "As its makers expected")) : null);
      };
      S.viewer.set(out.image + `&t=${Date.now()}`, res, which === "own" ? "your picture" : "sample picture");
      draw();
    } catch (e) {
      B.fill(info, el("p", { class: "err" }, e.message));
    }
  }

  async function addModel(r, btn) {
    btn.disabled = true;
    try {
      const out = await api(`/api/my-models/check/${r.token}/add`, { json: { replace: !!r.exists } });
      toast(`${out.model.name} ${out.model.version} was added.`);
      S.check = null;
      S.info = await api("/api/my-models");
      render();
      const row = document.querySelector(`[data-key="${CSS.escape(out.model.key)}"]`);
      if (row) row.scrollIntoView({ block: "center" });
    } catch (e) {
      btn.disabled = false;
      toast(e.message, true);
    }
  }

  // -- the models added --------------------------------------------------------------------------

  function listCard() {
    const card = el("section", { class: "card byom-card", id: "listCard", "aria-labelledby": "listTitle" });
    card.append(el("h2", { id: "listTitle" }, "Models added"));
    if (S.removed) {
      card.append(el("div", { class: "byom-undo", role: "status" }, `${S.removed.name} was removed.`,
        el("button", { type: "button", id: "undoRemove", onclick: undoRemove }, "Undo")));
    }
    const models = S.info.models;
    if (!models.length) {
      card.append(el("p", { class: "byom-empty" }, "No models added yet."));
    } else {
      const tb = el("tbody");
      for (const m of models) {
        tb.append(el("tr", { "data-key": m.key },
          el("td", null, el("b", null, m.name), el("span", { class: "sub" }, `version ${m.version}`),
            m.ok ? null : el("span", { class: "sub err" }, m.problems[0] || "cannot be used")),
          el("td", null, TASK_WORDS[m.task] || m.task || "-", el("span", { class: "sub" }, `on ${RUN_ON_WORDS[m.run_on] || "photos"}`)),
          el("td", null, el("span", { class: "row", style: "gap:2px 10px" }, m.classes.slice(0, 8).map((c) =>
            el("span", { class: "legend-item" }, B.swatch(B.colourOf(m.classes, c)), c)), m.classes.length > 8 ? `+${m.classes.length - 8}` : null)),
          el("td", null, m.licence || el("span", { class: "muted" }, "not given"), el("span", { class: "sub" }, m.authors.join(", "))),
          el("td", { class: "num" }, fmtBytes(m.size), el("span", { class: "sub mono", title: m.sha256 }, m.sha256 ? m.sha256.slice(0, 12) + "…" : "")),
          el("td", null, el("span", { class: "sub" }, fmtWhen(m.added))),
          el("td", null, el("div", { class: "byom-actions" },
            el("button", { type: "button", "data-act": "check", onclick: () => recheck(m) }, "Check again"),
            el("button", { type: "button", class: "danger", "data-act": "remove", onclick: () => removeModel(m) }, "Remove")))));
        if (S.rechecks[m.key]) tb.append(recheckRow(m, S.rechecks[m.key]));
      }
      card.append(el("div", { style: "overflow-x:auto" }, el("table", { class: "byom-table byom-models" },
        el("thead", null, el("tr", null, ["Model", "Does", "Classes", "Licence and makers", "Size", "Added", ""].map((t, i) => el("th", { class: i === 4 ? "num" : null }, t)))), tb)));
    }
    card.append(el("p", { class: "muted", style: "margin:0;font-size:12px" }, "Kept in ", el("span", { class: "mono" }, S.info.folder),
      ". To run a model on photos, open an entry in the library and choose its Models tab."));
    return card;
  }

  async function recheck(m) {
    S.rechecks[m.key] = { busy: true };
    renderList();
    try {
      S.rechecks[m.key] = await api(`/api/my-models/${encodeURIComponent(m.key)}/check`, { method: "POST" });
    } catch (e) {
      S.rechecks[m.key] = { error: e.message };
    }
    renderList();
  }

  function recheckRow(m, r) {
    let body;
    if (r.busy) body = el("p", { class: "muted" }, `Checking ${m.name}…`);
    else if (r.error) body = el("p", { class: "err" }, r.error);
    else {
      const rep = r.report;
      const ok = rep.ok && !r.differences.length;
      const parts = [el("div", { class: "byom-status " + (ok ? "ok" : "bad") }, el("span", { class: "dot" }),
        ok ? "Checked: the files are as they were added, and the model runs" : (rep.problems.length ? plural(rep.problems.length, "problem") : "Not what its makers expected"))];
      parts.push(...lists(rep));
      if (r.differences.length) parts.push(el("ul", { class: "byom-list problems" }, r.differences.map((d) => el("li", null, d))));
      if (rep.meta && rep.meta.name) parts.push(el("details", null, el("summary", null, "About this model"), facts(rep.meta, rep)));
      if (rep.licence_text) parts.push(el("details", null, el("summary", null, "Licence text"), el("pre", { class: "byom-licence" }, rep.licence_text)));
      if (r.result) {
        const hidden = new Set();
        const v = B.viewer({ hidden, colours: rep.meta.colours, alt: `the sample picture of ${m.name}` });
        const side = el("div");
        const draw = () => { v.redraw(); B.fill(side, B.legend(r.result, { hidden, colours: rep.meta.colours, onchange: draw }), B.numbers(r.result, r.result.ms)); };
        v.set(`/api/my-models/${encodeURIComponent(m.key)}/sample?t=${Date.now()}`, r.result, "sample picture");
        draw();
        parts.push(el("div", { class: "byom-try" }, v.root, side));
      }
      parts.push(el("div", null, el("button", { type: "button", onclick: () => { delete S.rechecks[m.key]; renderList(); } }, "Close")));
      body = el("div", { class: "byom-card", style: "padding:6px 0" }, parts);
    }
    return el("tr", { class: "byom-row-detail" }, el("td", { colspan: 7 }, body));
  }

  async function removeModel(m) {
    try {
      const r = await api(`/api/my-models/${encodeURIComponent(m.key)}/remove`, { method: "POST" });
      S.removed = { name: `${m.name} ${m.version}`, undo: r.undo };
      delete S.rechecks[m.key];
      S.info = await api("/api/my-models");
      renderList();
    } catch (e) { toast(e.message, true); }
  }

  async function undoRemove() {
    if (!S.removed) return;
    try {
      await api("/api/my-models/undo", { json: { undo: S.removed.undo } });
      toast(`${S.removed.name} is back.`);
      S.removed = null;
      S.info = await api("/api/my-models");
      renderList();
    } catch (e) { toast(e.message, true); }
  }

  load();
})();
