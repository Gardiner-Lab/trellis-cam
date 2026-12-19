/* Trellis Cam: "Lab notebook". Connect this computer to your lab's Trellis Tools, then send timelapses,
   graphs and statistics, with the code behind them, to your notebook (trellis_notebook/__init__.py).
   Loaded by the dashboard as an add-on script; uses its helpers ($, h, api, toast, fmtBytes). */
"use strict";

(function () {
  const css = `
  .nb-box { border: 1px solid var(--border, #8884); border-radius: 12px; padding: 14px 16px; margin: 16px 0; background: var(--surface, #fff); }
  .nb-box h3 { margin: 0 0 6px; font-size: 15px; }
  .nb-note { font-size: 12px; color: var(--text-2, #666); overflow-wrap: anywhere; }
  .nb-code { font: 600 22px/1.2 ui-monospace, Menlo, Consolas, monospace; letter-spacing: .08em; margin: 8px 0; }
  .nb-fp { font: 12px/1.4 ui-monospace, Menlo, Consolas, monospace; overflow-wrap: anywhere; background: var(--surface-2, #8881); padding: 6px 8px; border-radius: 6px; }
  .nb-row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 8px; }
  .nb-row input[type=text], .nb-row input:not([type]) { flex: 1 1 18rem; min-width: 0; }
  .nb-item { display: flex; gap: 12px; align-items: flex-start; padding: 10px 0; border-bottom: 1px solid var(--border, #8884); }
  .nb-item:last-child { border-bottom: 0; }
  .nb-item .what { flex: 1; min-width: 0; }
  .nb-item .what b { display: block; overflow-wrap: anywhere; }
  .nb-kind { display: inline-block; font-size: 11px; padding: 1px 7px; border-radius: 99px; background: var(--surface-2, #8882); margin-right: 6px; }
  .nb-form { display: grid; gap: 8px; margin-top: 10px; }
  .nb-form label { display: grid; gap: 3px; font-size: 12px; color: var(--text-2, #666); }
  .nb-form textarea { min-height: 3.5em; resize: vertical; }
  .nb-err { color: var(--crit, #c33); }
  .addon-section > .nb-box { margin: 16px 20px; }
  .nb-box [hidden] { display: none !important; }
  .nb-ok { color: var(--ok, #2a7); }`;
  document.head.append(h("style", null, css));

  const KINDS = { video: "Timelapse", graph: "Graph", statistics: "Statistics" };
  let status = null;
  let poll = null;
  const boxes = new Set();          // every place showing the connection, redrawn together

  async function refresh() {
    try { status = await api("/api/notebook/status"); } catch (e) { return; }
    for (const box of [...boxes]) {
      if (!box.isConnected) { boxes.delete(box); continue; }
      drawConnection(box);
    }
    const waiting = status.pairing && status.pairing.status === "waiting";
    if (waiting && !poll) poll = setInterval(refresh, 2000);
    if (!waiting && poll) { clearInterval(poll); poll = null; }
    if (status.connected) { typed = null; for (const fn of afterConnect.splice(0)) fn(); }
    // A dataset tab drawn while connected, when the connection has gone: show it how to connect again.
    if (!status.connected) {
      for (const t of [...openTabs]) {
        openTabs.delete(t);
        if (t.body.isConnected) tab.render(t.body, t.dataset);
      }
    }
  }
  const afterConnect = [];
  const openTabs = new Set();        // dataset tabs showing what can be sent
  let typed = null;                 // the address as typed, kept when connecting fails
  let lastError = null;             // why connecting failed, shown in the box

  async function act(path, json) {
    lastError = null;
    try { status = await api(path, { json: json || {} }); } catch (e) { lastError = e.message; }
    await refresh();
  }

  /** The connection: connect, confirm the code, trust the lab's certificate, or who it is connected as. */
  function drawConnection(box) {
    const s = status || {};
    const p = s.pairing;
    let body;
    if (s.connected) {
      body = h("div", null,
        h("p", null, "Connected as ", h("b", null, s.username), " to ", h("b", null, s.suite), "."),
        h("p", { class: "nb-note" }, `This computer (${s.device}) can add entries to your notebook; it cannot read it. `
          + (s.token_kept_in === "keychain" ? "Its key is kept in this computer's keychain." : "Its key is kept in the app's settings folder, readable by your account only.")),
        h("div", { class: "nb-row" }, h("button", { onclick: () => { if (confirm("Disconnect this computer from your notebook? You can connect again at any time. To stop its key on the suite as well, disconnect it there too, under Add-ons.")) act("/api/notebook/disconnect"); } }, "Disconnect")));
    } else if (s.untrusted) {
      body = h("div", null,
        h("p", null, `${s.untrusted.suite} uses your lab's own certificate authority, which this computer does not know yet.`),
        h("p", { class: "nb-note" }, "Its fingerprint (SHA-256). If your administrator gave you one, check they match:"),
        h("div", { class: "nb-fp" }, s.untrusted.fingerprint),
        h("div", { class: "nb-row" },
          h("button", { class: "primary", onclick: () => act("/api/notebook/trust", { fingerprint: s.untrusted.fingerprint }) }, "Trust it and connect"),
          h("button", { onclick: () => act("/api/notebook/cancel") }, "Cancel")));
    } else if (p && p.status === "waiting") {
      body = h("div", null,
        h("p", null, "Confirm this code on ", h("b", null, p.suite), ", signed in:"),
        h("div", { class: "nb-code" }, p.code),
        h("div", { class: "nb-row" },
          h("button", { class: "primary", onclick: () => act("/api/notebook/open-connect-page") }, "Open the page to confirm it"),
          h("button", { onclick: () => act("/api/notebook/cancel") }, "Cancel")),
        h("p", { class: "nb-note" }, "Or open ", p.connect_url, " in your browser. This carries on by itself once you have confirmed it."));
    } else {
      const input = h("input", { value: typed !== null ? typed : (s.suite || ""), placeholder: "https://trellis.your-lab.example", "aria-label": "Address of your lab's Trellis Tools" });
      input.addEventListener("input", () => { typed = input.value; });
      const go = () => { typed = input.value; act("/api/notebook/connect", { suite: input.value }); };
      input.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
      body = h("div", null,
        lastError || (p && p.error) || s.lost ? h("p", { class: "nb-err" }, lastError || (p && p.error) || s.lost) : null,
        h("p", { class: "nb-note" }, "Send timelapses, graphs and statistics, with the code behind them and where the full data is, "
          + "to your notebook in your lab's Trellis Tools. Type its address, as in your browser:"),
        h("div", { class: "nb-row" }, input, h("button", { class: "primary", onclick: go }, "Connect")));
    }
    box.replaceChildren(h("h3", null, "Lab notebook"), body);
  }

  function connectionBox() {
    const box = h("div", { class: "nb-box" });
    boxes.add(box);
    drawConnection(box);
    return box;
  }

  /* --- the library: the connection --------------------------------------------------- */
  TrellisDashboard.addLibrarySection((box) => { box.append(connectionBox()); });

  /* --- each dataset: what can be sent ------------------------------------------------ */
  const tab = {
    id: "notebook", label: "Lab notebook", title: "Send to your lab notebook",
    async render(body, dataset) {
      if (!status) await refresh();
      if (!status.connected) {
        body.replaceChildren(connectionBox());
        afterConnect.push(() => { if (body.isConnected) tab.render(body, dataset); });
        return;
      }
      body.replaceChildren(h("p", { class: "nb-note" }, "Looking for what can be sent…"));
      let found;
      try { found = await api(`/api/notebook/items/${encodeURIComponent(dataset.id)}`); } catch (e) {
        body.replaceChildren(h("p", { class: "nb-err" }, e.message)); return;
      }
      openTabs.add({ body, dataset });
      const list = h("div");
      for (const item of found.items) list.append(itemRow(item, dataset, found));
      body.replaceChildren(h("div", { class: "nb-box" },
        h("h3", null, "Send to your lab notebook"),
        h("p", { class: "nb-note" }, `Connected as ${status.username} to ${status.suite}. Each entry says where the full data is: `,
          h("b", null, found.path), " on ", h("b", null, found.computer), ". A timelapse goes as a small preview; the full video stays here."),
        found.items.length ? list : h("p", null, "Nothing to send yet: render a timelapse (Render), or export a graph or run statistics.")));
    },
  };
  TrellisDashboard.addDatasetTab(tab);

  function itemRow(item, dataset, found) {
    const row = h("div", { class: "nb-item" });
    const what = h("div", { class: "what" },
      h("b", null, h("span", { class: "nb-kind" }, KINDS[item.kind] || item.kind), item.title),
      h("span", { class: "nb-note" }, `${item.made ? new Date(item.made).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : ""}${item.size ? ` · ${fmtBytes(item.size)}` : ""} · ${item.id}`));
    const open = h("button", { onclick: () => { open.hidden = true; what.append(sendForm(item, dataset, () => { open.hidden = false; })); } }, "Send…");
    row.append(what, open);
    return row;
  }

  function sendForm(item, dataset, closed) {
    const title = h("input", { value: `${item.title} (${dataset.name || ""})`.replace(/ \(\)$/, ""), maxlength: 200 });
    const summary = h("textarea", { maxlength: 2000, placeholder: "What it shows, in a sentence or two (optional)" });
    const where = h("select", null, h("option", { value: "today" }, "Today's page"));
    const search = h("input", { placeholder: "Or find one of your pages…", "aria-label": "Find a page" });
    const state = h("p", { class: "nb-note" });
    const send = h("button", { class: "primary" }, "Send");
    const cancel = h("button", null, "Cancel");
    const form = h("div", { class: "nb-form" },
      h("label", null, "Title", title), h("label", null, "Summary", summary),
      h("label", null, "Where", h("div", { class: "nb-row" }, where, search)),
      h("div", { class: "nb-row" }, send, cancel), state);
    async function pages(q) {
      try {
        const t = await api(`/api/notebook/targets${q ? `?q=${encodeURIComponent(q)}` : ""}`);
        where.replaceChildren(h("option", { value: "today" }, `Today's page (${t.today.date})`),
          ...t.pages.map((p) => h("option", { value: p.id }, p.where ? `${p.title}  ·  ${p.where}` : p.title)));
        if (q && t.pages.length) where.value = t.pages[0].id;      // a search picks what it found
        state.className = "nb-note";
        state.textContent = q && !t.pages.length ? `No page of yours matches "${q}".` : "";
      } catch (e) { state.textContent = e.message; state.className = "nb-err"; }
    }
    pages("");
    search.addEventListener("input", debounce(() => pages(search.value.trim()), 300));
    cancel.addEventListener("click", () => { form.remove(); closed(); });
    send.addEventListener("click", async () => {
      send.disabled = cancel.disabled = true;
      state.className = "nb-note";
      state.textContent = item.kind === "video" ? "Making a preview of the video…" : "Sending…";
      const target = where.value === "today" ? {} : { note: where.value };
      try {
        let job = await api("/api/notebook/send", { json: { dataset: dataset.id, item: item.id, title: title.value, summary: summary.value, target } });
        while (job.status === "preparing" || job.status === "sending") {
          state.textContent = job.status === "sending" ? "Sending to your notebook…" : state.textContent;
          await new Promise((r) => setTimeout(r, 1000));
          job = await api(`/api/notebook/sends/${job.id}`);
        }
        if (job.status !== "sent") throw new Error(job.error || "It could not be sent");
        state.className = "nb-ok";
        state.replaceChildren("Sent. ", h("button", { onclick: () => api("/api/notebook/open-page", { json: { page: job.result.page } }).catch((e) => toast(e.message, true)) }, "Open it in the notebook"));
        cancel.disabled = false;
        cancel.textContent = "Close";
      } catch (e) {
        state.className = "nb-err";
        state.textContent = e.message;
        send.disabled = cancel.disabled = false;
        refresh();                       // a key the suite no longer takes: the box says so
      }
    });
    return form;
  }

  refresh();
})();
