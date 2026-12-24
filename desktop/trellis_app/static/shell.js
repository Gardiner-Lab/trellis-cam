/* Trellis Cam desktop app: "Import photos" and "Library folder" in the dashboard's top bar.
   Loaded by the dashboard as an add-on script; uses its helpers ($, h, api, toast, fmtBytes). */
"use strict";

(function () {
  const css = `
  .app-dialog { border: 1px solid var(--border, #8884); border-radius: 12px; padding: 0; max-width: 720px; width: calc(100vw - 40px);
    background: var(--surface, #fff); color: var(--text, #111); }
  .app-dialog::backdrop { background: #0006; }
  .app-dialog header { display: flex; align-items: center; gap: 10px; padding: 14px 18px; border-bottom: 1px solid var(--border, #8884); }
  .app-dialog header h2 { margin: 0; font-size: 16px; flex: 1; }
  .app-dialog .body { padding: 14px 18px; max-height: 60vh; overflow: auto; }
  .app-dialog footer { display: flex; gap: 8px; justify-content: flex-end; padding: 12px 18px; border-top: 1px solid var(--border, #8884); }
  .app-source { display: flex; gap: 12px; align-items: center; padding: 10px 0; border-bottom: 1px solid var(--border, #8884); }
  .app-source:last-child { border-bottom: 0; }
  .app-source .what { flex: 1; min-width: 0; }
  .app-source .what b { display: block; }
  .app-source .what span { display: block; font-size: 12px; color: var(--text-2, #666); overflow-wrap: anywhere; }
  .app-bar { height: 8px; border-radius: 99px; background: var(--surface-2, #8882); overflow: hidden; margin: 10px 0 6px; }
  .app-bar i { display: block; height: 100%; width: 0; background: var(--accent, #2a7); transition: width .3s; }
  .app-note { font-size: 12px; color: var(--text-2, #666); }
  .app-err { color: var(--crit, #c33); }`;
  document.head.append(h("style", null, css));

  let info = { can_choose: false, can_switch: false, library: "" };
  let timer = null;     // watches a running import, also while the dialog is closed
  let shown = null;     // the Import dialog when it is open: { draw(job), reload() }

  const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

  function dialog(title, body, buttons) {
    const d = h("dialog", { class: "app-dialog" },
      h("header", null, h("h2", null, title), h("button", { class: "icon-btn", title: "Close", onclick: () => d.close() }, "✕")),
      h("div", { class: "body" }, body), h("footer", null, buttons));
    d.addEventListener("close", () => { shown = null; d.remove(); });
    document.body.append(d);
    d.showModal();
    return d;
  }

  function summary(job) {
    if (job.status === "running") {
      return job.total_files ? `Copying ${job.name}: ${job.done_files} of ${job.total_files} files (${fmtBytes(job.done_bytes)} of ${fmtBytes(job.total_bytes)})`
        : `Getting ready to copy ${job.name}…`;
    }
    if (job.status === "done") {
      return `${job.name}: ${plural(job.copied, "file")} copied, ${job.skipped} already there.`
        + (job.keep ? " Kept as separate photos: folders and names are as they were." : "")
        + (job.renamed ? ` ${plural(job.renamed, "photo")} named by capture time.` : "")
        + (job.undated ? ` ${plural(job.undated, "photo")} had no capture time and got the file's date.` : "");
    }
    if (job.status === "cancelled") return `Stopped: ${plural(job.copied, "file")} copied so far. Import again to copy the rest.`;
    return `The import did not finish: ${job.error}. ${plural(job.copied, "file")} copied so far; import again to copy the rest.`;
  }

  // Follow the running import until it ends, then show the new photos in the library.
  function watch() {
    if (timer) return;
    timer = setInterval(async () => {
      let job;
      try { job = (await api("/api/app/import")).job; } catch (e) { return; }
      if (shown) shown.draw(job);
      if (job && job.status === "running") return;
      clearInterval(timer); timer = null;
      if (shown) shown.reload();
      else if (job) toast(summary(job), job.status === "failed");
      if (typeof showOverview === "function" && !location.hash.startsWith("#/ds/")) showOverview(true);
    }, 700);
  }

  function sourceRow(s, start) {
    const where = s.volume_name ? `on ${s.volume_name}` : s.path;
    const state = s.new_files === 0 ? "everything is already in the library"
      : `${plural(s.new_files, "new file")} to copy (${fmtBytes(s.new_bytes)})${s.exists ? ", the rest is already in the library" : ""}`;
    return h("div", { class: "app-source" },
      h("div", { class: "what" }, h("b", null, s.name), h("span", null, `${plural(s.photos, "photo")} ${where} · ${state}`),
        s.rename ? h("span", null, "As a timelapse from another camera: the copies are named by the time each photo was taken. The originals are not changed.") : null,
        s.keep ? h("span", null, "As separate photos (not a timelapse): the whole folder, with its sub-folders and file names kept as they are. For flower photos, or pictures for a model of your own.") : null),
      h("button", { class: s.new_files ? "primary" : "", disabled: s.new_files === 0, onclick: () => start(s) },
        s.new_files ? "Import" : "Up to date"));
  }

  async function showImport() {
    const list = h("div", null, h("p", { class: "app-note" }, "Looking for camera photos on USB sticks…"));
    const status = h("div");
    const other = h("button", { onclick: chooseFolder }, "Choose a folder…");
    const again = h("button", { onclick: () => { reload = load; load(); } }, "Look again");
    const d = dialog("Import photos", h("div", null,
      h("p", { class: "app-note" }, `Photos are copied into the library (${info.library}). Nothing on the stick is changed, and a second import copies only what is new.`),
      list, status), [again, other, h("button", { onclick: () => d.close() }, "Close")]);

    // a chosen folder can also be used where it is: nothing is copied, and the results are written there
    function linkRow(folder) {
      const use = h("button", { id: "linkFolder", onclick: async () => {
        use.disabled = true;
        try {
          const r = await api("/api/app/link", { json: { path: folder } });
          d.close();
          toast(`${r.name} is in the library, used where it is. Results are written in that folder.`);
          if (typeof showOverview === "function") await showOverview(true);
          location.hash = `#/ds/${r.id}`;
        } catch (e) { use.disabled = false; toast(e.message, true); }
      } }, "Use it there");
      return h("div", { class: "app-source" },
        h("div", { class: "what" }, h("b", null, "Use this folder where it is"), h("span", null, folder),
          h("span", null, "Nothing is copied to this computer. The photos are read from that folder, and everything the app makes (results, thumbnails, videos) is written in it, next to the photos. For photos on a network drive that should stay there; it is slower than a copy on this computer, and the drive has to be connected.")),
        use);
    }
    function show(found, empty, skipped, folder) {
      const rows = found.length ? found.map((s) => sourceRow(s, start)) : [h("p", { class: "app-note" }, empty)];
      if (folder) rows.push(linkRow(folder));
      if (skipped && skipped.length) {
        rows.push(h("p", { class: "app-note" }, `Stopped looking because it took too long. Not looked at: ${skipped.join(", ")}. `
          + "Use “Choose a folder…” to pick the folder with the photos."));
      }
      list.replaceChildren(...rows);
    }
    async function load() {
      try {
        const r = await api("/api/app/sources");
        show(r.sources, r.skipped && r.skipped.length ? "No camera photos found in the places looked at." : r.volumes.length
          ? "No camera photos found on the USB sticks plugged in. Use “Choose a folder…” if they are somewhere else."
          : "No USB stick found. Plug in the camera's stick and press “Look again”, or use “Choose a folder…”.", r.skipped);
      } catch (e) { list.replaceChildren(h("p", { class: "app-err" }, e.message)); }
    }
    let reload = load;  // what to show again after an import: the sticks, or the folder that was chosen
    async function chooseFolder() {
      let payload = {};
      if (!info.can_choose) {
        const typed = prompt("Folder with the camera's photos (full path):");
        if (!typed) return;
        payload = { path: typed };
      }
      try {
        const r = await api("/api/app/sources/folder", { json: payload });
        if (r.cancelled) return;
        show(r.sources, "No camera photos found in that folder.", r.skipped, r.folder);
        reload = async () => {
          try {
            const again = await api("/api/app/sources/folder", { json: { path: r.folder } });
            show(again.sources, "No camera photos found in that folder.", again.skipped, r.folder);
          }
          catch (e) { load(); }
        };
      } catch (e) { toast(e.message, true); }
    }
    function draw(job) {
      if (!job) { status.replaceChildren(); return; }
      const pct = job.total_bytes ? 100 * job.done_bytes / job.total_bytes : (job.status === "running" ? 0 : 100);
      const bar = h("div", { class: "app-bar" }, h("i", { style: `width:${pct}%` }));
      const kids = [bar, h("p", { class: job.status === "failed" ? "app-err" : "" }, summary(job))];
      if (job.status === "running") kids.push(h("button", { onclick: () => api("/api/app/import/cancel", { method: "POST" }) }, "Stop"));
      if (job.n_problems) {
        kids.push(h("p", { class: "app-err" }, `${plural(job.n_problems, "file")} could not be copied:`),
          h("ul", { class: "app-note" }, job.problems.map((p) => h("li", null, p))));
      }
      status.replaceChildren(...kids);
    }
    async function start(s) {
      try {
        const r = await api("/api/app/import", { json: { path: s.path, volume: s.volume, keep: !!s.keep } });
        draw(r.job);
        watch();
      } catch (e) { toast(e.message, true); }
    }
    shown = { draw, reload: () => reload() };
    load();
    let last = null;  // the import running, or the last one: shown again when the dialog reopens
    try { last = (await api("/api/app/import")).job; } catch (e) { /* shown when it is polled */ }
    if (shown && shown.draw === draw) draw(last);
    if (last && last.status === "running") watch();
  }

  async function chooseLibrary() {
    let payload = {};
    if (!info.can_choose) {
      const typed = prompt("Library folder (full path):", info.library);
      if (!typed) return;
      payload = { path: typed };
    }
    try {
      const r = await api("/api/app/library", { json: payload });
      if (r.cancelled) return;
      toast("Opening " + r.library + "…");
    } catch (e) { toast(e.message, true); }
  }

  async function init() {
    try { info = await api("/api/app/info"); } catch (e) { return; }
    const before = $("#jobPill");
    before.before(h("a", { class: "job-pill", href: "#", title: "Copy a camera's photos from its USB stick into the library",
      onclick: (e) => { e.preventDefault(); showImport(); } }, "Import photos"));
    if (info.can_switch) {
      before.before(h("a", { class: "job-pill", href: "#", title: `The library folder: ${info.library}. Click to use another.`,
        onclick: (e) => { e.preventDefault(); chooseLibrary(); } }, "Library folder"));
    }
  }
  init();
})();
