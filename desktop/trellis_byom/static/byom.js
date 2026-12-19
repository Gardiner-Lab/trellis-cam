/* Bring your own model: what the My models page and the dataset tab "Models" share.
   Plain JavaScript, no libraries; window.TrellisByom. Works without the dashboard's app.js. */
"use strict";

(function () {
  if (window.TrellisByom) return;

  function el(tag, attrs, ...kids) {
    const e = tag === "svg" || tag.startsWith("svg:") ? document.createElementNS("http://www.w3.org/2000/svg", tag.replace("svg:", "")) : document.createElement(tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v == null || v === false) continue;
        if (k === "class") e.setAttribute("class", v);
        else if (k === "style") e.style.cssText = v;
        else if (k.startsWith("on") && typeof v === "function") e.addEventListener(k.slice(2), v);
        else if (k === "value") e.value = v;
        else if (k === "checked") e.checked = !!v;
        else if (v === true) e.setAttribute(k, "");
        else e.setAttribute(k, v);
      }
    }
    for (const c of kids.flat(Infinity)) {
      if (c == null || c === false) continue;
      e.append(c.nodeType ? c : String(c));
    }
    return e;
  }
  const svg = (tag, attrs, ...kids) => el("svg:" + tag, attrs, ...kids);
  // node.replaceChildren(...) without the empty ones (it would write "null" for them)
  function fill(node, ...kids) {
    node.replaceChildren(...kids.flat(Infinity).filter((c) => c != null && c !== false));
    return node;
  }

  async function api(path, opts = {}) {
    const o = { method: opts.method || "GET", headers: {} };
    if (opts.json !== undefined) {
      o.method = opts.method || "POST";
      o.headers["Content-Type"] = "application/json";
      o.body = JSON.stringify(opts.json);
    } else if (opts.raw !== undefined) {
      o.method = "POST";
      o.headers["Content-Type"] = opts.type || "application/octet-stream";
      o.body = opts.raw;
    }
    const r = await fetch(path, o);
    const ct = r.headers.get("Content-Type") || "";
    const data = ct.includes("json") ? await r.json() : await r.text();
    if (!r.ok) throw new Error((data && data.error) || `${r.status} ${r.statusText}`);
    return data;
  }

  let toastTimer = null;
  function toast(msg, isError) {
    const t = document.getElementById("toast");
    if (!t) return;
    t.textContent = msg;
    t.className = "toast" + (isError ? " error" : "");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.add("hidden"), isError ? 6000 : 2600);
  }

  const plural = (n, word, words) => `${n.toLocaleString("en-GB")} ${n === 1 ? word : (words || word + "s")}`;
  function fmtBytes(b) {
    if (b == null) return "-";
    if (b < 1024) return `${b} B`;
    if (b < 1048576) return `${(b / 1024).toFixed(0)} KB`;
    if (b < 1073741824) return `${(b / 1048576).toFixed(1)} MB`;
    return `${(b / 1073741824).toFixed(2)} GB`;
  }
  const fmtInt = (v) => (v == null || v === "" ? "-" : Math.round(v).toLocaleString("en-GB"));
  // an area in mm²: whole numbers from 100 up, else three significant digits (0.0123, 4.56, 78.9)
  function fmtArea(v) {
    if (v == null || v === "" || !isFinite(v)) return "-";
    if (Math.abs(v) >= 100) return Math.round(v).toLocaleString("en-GB");
    if (v === 0) return "0";
    return (+v.toPrecision(3)).toLocaleString("en-GB", { maximumSignificantDigits: 3 });
  }
  // "2026-12-08T15:20:35+01:00" (the local time where it was taken) -> "2026-12-08 15:20"
  const fmtWhen = (iso) => (iso ? String(iso).slice(0, 16).replace("T", " ") : "-");
  function fmtMs(ms) {
    if (ms == null) return "-";
    if (ms < 1000) return `${Math.round(ms)} ms`;
    return `${(ms / 1000).toFixed(1)} s`;
  }
  const TASK_WORDS = { "detection": "finds objects (boxes)", "instance-segmentation": "outlines objects",
    "semantic-segmentation": "marks each pixel by class", "classification": "sorts pictures into classes" };
  const RUN_ON_WORDS = { photos: "whole photos", crops: "crops or single plants" };

  // -- colours: the class's own colour (model.json "colours") or the categorical slot, in fixed order
  function cssVar(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
  // The background class of a segmentation model has no colour of its own: it is never drawn.
  const isBackground = (name) => /^_*(background|bg)_*$/i.test(name || "");
  function colourOf(classes, name, own) {
    if (own && own[classes.indexOf(name)]) return own[classes.indexOf(name)];
    if (isBackground(name)) return cssVar("--text-2") || "#888";
    const k = Math.max(0, classes.filter((c) => !isBackground(c)).indexOf(name));
    return cssVar(`--cls-${(k % 8) + 1}`) || "#257de0";
  }
  function swatch(colour) { return el("span", { class: "byom-swatch", style: `background:${colour}` }); }

  // -- drawing a result on a picture ---------------------------------------------------------
  // canvas sits over the <img> (same box); hidden: Set of class names not to draw.
  function drawResult(canvas, img, result, opts = {}) {
    const w = img.clientWidth, h = img.clientHeight, dpr = window.devicePixelRatio || 1;
    canvas.width = Math.max(1, Math.round(w * dpr)); canvas.height = Math.max(1, Math.round(h * dpr));
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    if (!result || !w) return;
    const s = w / result.width;
    const hidden = opts.hidden || new Set();
    const col = (name) => colourOf(result.classes, name, opts.colours);
    const path = (poly) => {
      ctx.beginPath();
      poly.forEach(([x, y], i) => (i ? ctx.lineTo(x * s, y * s) : ctx.moveTo(x * s, y * s)));
      ctx.closePath();
    };
    const outlined = (poly, c, fill) => {
      path(poly);
      if (fill) { ctx.globalAlpha = 0.28; ctx.fillStyle = c; ctx.fill(); ctx.globalAlpha = 1; }
      ctx.lineJoin = "round";
      ctx.strokeStyle = "rgba(0,0,0,0.55)"; ctx.lineWidth = 4; ctx.stroke();   // a dark halo: seen on any photo
      ctx.strokeStyle = c; ctx.lineWidth = 2; ctx.stroke();
    };
    if (result.kind === "segmentation") {
      for (const [name, polys] of Object.entries(result.class_polygons || {})) {
        if (hidden.has(name)) continue;
        for (const p of polys) if (p.length >= 3) outlined(p, col(name), true);
      }
    } else if (result.kind === "instances") {
      const insts = result.instances || [];
      const labels = insts.length <= 40;
      ctx.font = "600 12px system-ui, sans-serif";
      for (const i of insts) {
        if (hidden.has(i.class)) continue;
        const c = col(i.class);
        if (i.polygon && i.polygon.length >= 3) outlined(i.polygon, c, true);
        const [x0, y0, x1, y1] = i.box.map((v) => v * s);
        if (opts.boxes !== false) {
          ctx.setLineDash([4, 3]); ctx.strokeStyle = c; ctx.lineWidth = 1; ctx.strokeRect(x0, y0, x1 - x0, y1 - y0); ctx.setLineDash([]);
        }
        if (labels) {
          const t = `${i.class} ${Math.round(i.score * 100)}%`;
          const tw = ctx.measureText(t).width + 8;
          const ty = y0 > 18 ? y0 - 18 : y0 + 1;
          ctx.fillStyle = "rgba(0,0,0,0.7)"; ctx.fillRect(x0, ty, tw, 17);
          ctx.fillStyle = "#fff"; ctx.fillText(t, x0 + 4, ty + 13);
        }
      }
    } else if (result.kind === "classification" && result.top) {
      const t = `${result.top.class} · ${Math.round(result.top.score * 100)}%`;
      ctx.font = "600 15px system-ui, sans-serif";
      const tw = ctx.measureText(t).width + 16;
      ctx.fillStyle = "rgba(0,0,0,0.7)"; ctx.fillRect(w - tw - 8, 8, tw, 26);
      ctx.fillStyle = "#fff"; ctx.fillText(t, w - tw, 26);
    }
  }

  // The classes of a result with their colour, count and area; clicking one hides or shows it.
  // opts.mm2: {class: area in mm²} to show the areas in mm² instead of pixels.
  function legend(result, opts = {}) {
    const box = el("div", { class: "byom-legend", role: "group", "aria-label": "Classes" });
    const hidden = opts.hidden || new Set();
    const names = opts.classes || result.classes;
    for (const name of names) {
      if (result.kind === "segmentation" && !(name in (result.class_areas || {}))) continue;  // the background
      let num = "";
      if (result.kind === "classification") num = `${Math.round(((result.probabilities || {})[name] || 0) * 100)}%`;
      else {
        const area = opts.mm2 ? `${fmtArea(opts.mm2[name] || 0)} mm²` : `${fmtInt((result.class_areas || {})[name] || 0)} px`;
        num = result.kind === "segmentation" ? area : `${fmtInt((result.counts || {})[name] || 0)} · ${area}`;
      }
      const b = el("button", { type: "button", class: hidden.has(name) ? "off" : "", "aria-pressed": String(!hidden.has(name)),
        title: hidden.has(name) ? `Show ${name}` : `Hide ${name}`,
        onclick: () => { if (hidden.has(name)) hidden.delete(name); else hidden.add(name); if (opts.onchange) opts.onchange(); } },
        swatch(colourOf(result.classes, name, opts.colours)), el("span", { class: "name" }, name), el("span", { class: "num" }, num));
      box.append(b);
    }
    return box;
  }

  // A few plain numbers about a result (opts.scale: {mm_per_px, source} of the picture).
  function numbers(result, ms, opts = {}) {
    const rows = [];
    if (result.kind === "instances") {
      const n = (result.instances || []).length;
      rows.push(el("div", null, el("b", null, plural(n, "object")), " found"));
    } else if (result.kind === "segmentation") {
      const total = result.width * result.height;
      for (const [k, v] of Object.entries(result.class_areas || {})) {
        rows.push(el("div", null, `${k}: `, el("b", null, `${(100 * v / total).toFixed(1)}%`), ` of the picture, ${plural(result.counts[k] || 0, "patch", "patches")}`));
      }
    } else if (result.top) {
      rows.push(el("div", null, "Most likely: ", el("b", null, result.top.class), ` (${Math.round(result.top.score * 100)}%)`));
    }
    rows.push(el("div", { class: "muted" }, `Picture ${result.width}×${result.height} px` + (ms != null ? ` · ${fmtMs(ms)} per picture` : "")));
    if (opts.scale && opts.scale.mm_per_px) {
      rows.push(el("div", { class: "muted" }, `Scale ${(+opts.scale.mm_per_px.toPrecision(4))} mm per px (${opts.scale.source})`));
    }
    return el("div", { class: "byom-numbers" }, rows);
  }

  // A picture with its result drawn over it. Returns {root, set(url, result), redraw()}.
  function viewer(opts = {}) {
    const img = el("img", { alt: opts.alt || "picture", draggable: "false" });
    const cv = el("canvas", { "aria-hidden": "true" });
    const label = el("div", { class: "vlabel hidden" });
    const ph = el("div", { class: "placeholder" }, opts.placeholder || "No picture yet.");
    const pic = el("div", { class: "byom-pic hidden" }, img, cv);
    const root = el("div", { class: "byom-stage" }, label, ph, pic);
    let result = null;
    const v = {
      root, img, hidden: opts.hidden || new Set(), colours: opts.colours,
      set(url, res, text) {
        result = res;
        label.textContent = text || ""; label.classList.toggle("hidden", !text);
        if (!url) { pic.classList.add("hidden"); ph.classList.remove("hidden"); return; }
        ph.classList.add("hidden"); pic.classList.remove("hidden");
        if (img.getAttribute("src") !== url) { img.src = url; } else v.redraw();
      },
      redraw() { drawResult(cv, img, result, { hidden: v.hidden, colours: v.colours }); },
    };
    img.addEventListener("load", () => v.redraw());
    img.addEventListener("error", () => { ph.textContent = "The picture could not be shown."; ph.classList.remove("hidden"); pic.classList.add("hidden"); });
    if (window.ResizeObserver) new ResizeObserver(() => v.redraw()).observe(img);
    return v;
  }

  // -- a line chart of one value per class over time (own SVG) ---------------------------------
  // series: [{name, colour, values: [number|null per x]}]; xs: times (s) or indices; onpick(k)
  function lineChart(host, xs, series, opts = {}) {
    host.replaceChildren();
    const W = Math.max(280, host.clientWidth || 600), H = opts.height || 220;
    const m = { l: 56, r: 14, t: 10, b: 28 };
    const all = series.flatMap((s) => s.values.filter((v) => v != null));
    if (!xs.length || !all.length) { host.append(el("p", { class: "muted" }, "Nothing to show yet.")); return; }
    let ymax = Math.max(...all, opts.ymin || 0);
    if (ymax <= 0) ymax = 1;
    const ticks = niceTicks(0, ymax, 4);
    ymax = ticks[ticks.length - 1];
    const x0 = xs[0], x1 = xs[xs.length - 1] === x0 ? x0 + 1 : xs[xs.length - 1];
    const X = (x) => m.l + ((x - x0) / (x1 - x0)) * (W - m.l - m.r);
    const Y = (y) => H - m.b - (y / ymax) * (H - m.t - m.b);
    const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, height: H, role: "img", "aria-label": opts.label || "chart" });
    const grid = svg("g", { class: "grid" }), axis = svg("g", { class: "axis" });
    for (const t of ticks) {
      grid.append(svg("line", { x1: m.l, x2: W - m.r, y1: Y(t), y2: Y(t) }));
      axis.append(svg("text", { x: m.l - 6, y: Y(t) + 4, "text-anchor": "end" }, opts.yfmt ? opts.yfmt(t) : fmtInt(t)));
    }
    axis.append(svg("line", { x1: m.l, x2: W - m.r, y1: H - m.b, y2: H - m.b }));
    const lab = (i) => (opts.xfmt ? opts.xfmt(i) : String(i + 1));
    const widest = 6.5 * Math.max(lab(0).length, lab(xs.length - 1).length) + 28;     // labels never overlap
    const nx = Math.max(2, Math.min(6, xs.length, Math.floor((W - m.l) / widest)));
    for (let k = 0; k < nx; k++) {
      const i = Math.round((k / Math.max(1, nx - 1)) * (xs.length - 1));
      const anchor = k === 0 ? "start" : k === nx - 1 ? "end" : "middle";
      axis.append(svg("text", { x: X(xs[i]), y: H - 8, "text-anchor": anchor }, opts.xfmt ? opts.xfmt(i) : String(i + 1)));
    }
    root.append(grid, axis);
    for (const s of series) {
      let d = "", pen = false;
      s.values.forEach((v, i) => {
        if (v == null) { pen = false; return; }
        d += `${pen ? "L" : "M"}${X(xs[i]).toFixed(1)},${Y(v).toFixed(1)}`; pen = true;
      });
      root.append(svg("path", { d, fill: "none", style: `stroke:${s.colour};stroke-width:2;stroke-linejoin:round;stroke-linecap:round` }));
      if (xs.length <= 60) {
        s.values.forEach((v, i) => { if (v != null) root.append(svg("circle", { cx: X(xs[i]), cy: Y(v), r: 3, style: `fill:${s.colour};stroke:var(--surface);stroke-width:1.5` })); });
      }
    }
    const cross = svg("line", { class: "cross hidden", y1: m.t, y2: H - m.b });
    const hit = svg("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: H - m.t - m.b, fill: "transparent", style: "cursor:pointer" });
    root.append(cross, hit);
    const tip = document.getElementById("tooltip") || el("div", { class: "tooltip hidden", role: "tooltip" });
    if (!tip.isConnected) document.body.append(tip);
    const nearest = (ev) => {
      const r = root.getBoundingClientRect();
      const x = x0 + ((ev.clientX - r.left) * (W / r.width) - m.l) / (W - m.l - m.r) * (x1 - x0);
      let best = 0;
      for (let i = 1; i < xs.length; i++) if (Math.abs(xs[i] - x) < Math.abs(xs[best] - x)) best = i;
      return best;
    };
    hit.addEventListener("mousemove", (ev) => {
      const i = nearest(ev);
      cross.setAttribute("x1", X(xs[i])); cross.setAttribute("x2", X(xs[i])); cross.classList.remove("hidden");
      fill(tip, el("div", { class: "tt-time" }, opts.xfmt ? opts.xfmt(i) : `#${i + 1}`),
        series.map((s) => el("div", null, swatch(s.colour), " ", s.name, ": ", el("span", { class: "tt-val" }, s.values[i] == null ? "-" : (opts.yfmt ? opts.yfmt(s.values[i]) : fmtInt(s.values[i]))))));
      tip.classList.remove("hidden");
      const tw = tip.offsetWidth;
      tip.style.left = `${Math.min(window.innerWidth - tw - 8, ev.clientX + 14)}px`;
      tip.style.top = `${ev.clientY + 14}px`;
    });
    hit.addEventListener("mouseleave", () => { cross.classList.add("hidden"); tip.classList.add("hidden"); });
    hit.addEventListener("click", (ev) => { if (opts.onpick) opts.onpick(nearest(ev)); });
    host.append(root);
  }
  function niceTicks(lo, hi, count) {
    const span = hi - lo || 1, raw = span / count, mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 2.5, 5, 10].map((f) => f * mag).find((s) => span / s <= count) || 10 * mag;
    const out = [];
    for (let v = Math.floor(lo / step) * step; v <= hi + step * 0.999; v += step) out.push(+v.toFixed(10));
    return out.length > 1 ? out : [lo, hi];
  }

  // -- theme (the dashboard's own key, so the pages agree) -------------------------------------
  function applyTheme() {
    const t = localStorage.getItem("theme");
    if (t) document.documentElement.setAttribute("data-theme", t);
    else document.documentElement.removeAttribute("data-theme");
  }
  function themeButton(btn, onchange) {
    btn.addEventListener("click", () => {
      const cur = document.documentElement.getAttribute("data-theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
      localStorage.setItem("theme", cur === "dark" ? "light" : "dark");
      applyTheme();
      if (onchange) onchange();
    });
  }

  window.TrellisByom = { el, svg, fill, api, toast, plural, fmtBytes, fmtInt, fmtArea, fmtWhen, fmtMs, TASK_WORDS, RUN_ON_WORDS,
    colourOf, swatch, drawResult, legend, numbers, viewer, lineChart, applyTheme, themeButton };
})();
