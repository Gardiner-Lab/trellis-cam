"""Self-contained report.html (inline JPEG figures, no scripts) for a computed calibration profile."""
from __future__ import annotations

import base64
import html
import json
from pathlib import Path

import cv2
import numpy as np

from .common import read_image
from .profile import Profile, apply

FIG_W = 900
STATUS_COL = {"pass": "#2f6b45", "warn": "#8a5a00", "fail": "#a12020", "skipped": "#777", "valid": "#2f6b45",
              "invalid": "#a12020"}


def _b64(img: np.ndarray, w: int = FIG_W, q: int = 82) -> str:
    if img.shape[1] > w:
        img = cv2.resize(img, (w, round(img.shape[0] * w / img.shape[1])), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])
    return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")


def _fig(img, caption: str, w: int = FIG_W) -> str:
    return (f'<figure><img src="{_b64(img, w)}" alt="{html.escape(caption)}">'
            f'<figcaption>{html.escape(caption)}</figcaption></figure>')


def _badge(status: str) -> str:
    return f'<span class="badge" style="background:{STATUS_COL.get(status, "#555")}">{html.escape(status)}</span>'


def _thick(img) -> int:
    return max(1, round(img.shape[1] / 900))


def _text(img, s, org, scale=None, col=(255, 255, 255)):
    scale = scale or img.shape[1] / 1400
    t = _thick(img)
    cv2.putText(img, s, org, cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), t * 3, cv2.LINE_AA)
    cv2.putText(img, s, org, cv2.FONT_HERSHEY_SIMPLEX, scale, col, t, cv2.LINE_AA)


def _coverage_fig(cov: dict, size, corners: dict) -> np.ndarray:
    w, h = size
    s = 900 / w
    img = np.full((round(h * s), 900, 3), 40, np.uint8)
    g = np.array(cov["grid"])
    gy, gx = g.shape
    mx = max(1, g.max())
    for y in range(gy):
        for x in range(gx):
            v = g[y, x] / mx
            col = (int(60 + 80 * v), int(60 + 160 * v), int(60 + 60 * v)) if g[y, x] else (40, 40, 110)
            x0, y0 = round(x * 900 / gx), round(y * img.shape[0] / gy)
            x1, y1 = round((x + 1) * 900 / gx), round((y + 1) * img.shape[0] / gy)
            cv2.rectangle(img, (x0, y0), (x1 - 1, y1 - 1), col, -1)
    for c in corners.values():
        for p in c.reshape(-1, 2):
            cv2.circle(img, (int(p[0] * s), int(p[1] * s)), 2, (255, 255, 255), -1)
    for k in range(1, 3):
        cv2.line(img, (k * 300, 0), (k * 300, img.shape[0]), (200, 200, 200), 1)
        cv2.line(img, (0, round(k * img.shape[0] / 3)), (900, round(k * img.shape[0] / 3)), (200, 200, 200), 1)
    return img


def _pair(a, b):
    gap = np.full((a.shape[0], max(8, a.shape[1] // 100), 3), 255, np.uint8)
    return np.hstack([a, gap, b])


def _grid_lines(img, n=12, col=(0, 220, 255)):
    h, w = img.shape[:2]
    t = _thick(img)
    for k in range(1, n):
        cv2.line(img, (round(k * w / n), 0), (round(k * w / n), h), col, t)
        cv2.line(img, (0, round(k * h / n)), (w, round(k * h / n)), col, t)
    return img


def write_report(sess, prof: Profile, dist_arrays: dict, flat: dict, path: Path) -> Path:
    d = prof.data
    parts = []
    st = d.get("steps", {})
    v = d.get("validity_check") or {}
    rows = "".join(f"<tr><td>{html.escape(k)}</td><td>{_badge(s)}</td></tr>" for k, s in st.items())
    parts.append(f"""<h2>Summary</h2>
<table class="kv"><tr><th>Camera</th><td>{html.escape(str(d.get('camera_id')))} ({html.escape(str(d.get('sensor_model')))})</td></tr>
<tr><th>Session</th><td>{html.escape(d['session']['id'])} &middot; {d['session']['n_shots']} shots &middot; {html.escape(str(d['session']['started_utc']))} &rarr; {html.escape(str(d['session']['finished_utc']))}</td></tr>
<tr><th>Resolution</th><td>{html.escape(str(d.get('resolution')))} &middot; lens position {html.escape(str(d.get('lens_position')))} dpt</td></tr>
<tr><th>Validity</th><td>{_badge(v.get('status', 'valid'))} {html.escape('; '.join(v.get('warnings') or []) or 'no camera move / refocus logged after the session')}</td></tr></table>
<table class="steps"><tr><th>Step</th><th>Result</th></tr>{rows}</table>""")
    if d.get("warnings"):
        parts.append("<div class='warn'><b>Warnings</b><ul>" + "".join(f"<li>{html.escape(w)}</li>" for w in d["warnings"])
                     + "</ul></div>")

    # -- distortion
    dist = d.get("distortion") or {}
    parts.append(f"<h2>1. Lens distortion {_badge(dist.get('status', 'skipped'))}</h2>")
    if dist.get("status") in ("pass", "warn"):
        mc = "".join(f"<tr><td>{m}</td><td>{x.get('rms_px', '')}</td><td>{x.get('cv_rms_px', '') or ''}</td>"
                     f"<td>{html.escape(x.get('error', ''))}</td></tr>" for m, x in dist["models_compared"].items())
        stg = dist.get("straightness", {})
        parts.append(f"""<p>Model <b>{dist['model']}</b> (lowest cross-validated reprojection error).
RMS reprojection error <b>{dist['rms_px']:.3f} px</b> (cross-validated {dist.get('cv_rms_px')}), {dist['n_used']}/{dist['n_views']} views,
coverage {dist['coverage']['fraction']:.0%} of the frame ({dist['coverage']['zones_covered']}/9 zones).
Board lines bow up to {stg.get('raw_max_px')} px in the raw images and {stg.get('undistorted_max_px')} px after undistortion.
Focal length {dist['focal_px'][0]:.1f} px, square {dist.get('square_mm_used')} mm, alpha {dist.get('alpha')}.</p>
<table><tr><th>Model</th><th>RMS px</th><th>Cross-validated RMS px</th><th></th></tr>{mc}</table>""")
        corners = dist_arrays.get("corners", {})
        parts.append(_fig(_coverage_fig(dist["coverage"], dist["image_size"], corners),
                          "Coverage: where board corners were seen (white dots); red cells were never covered (green = more corners)."))
        shots = {s.name: s for s in sess.by_step("distortion")}
        worst = max(dist["per_view"], key=lambda p: p["rms_px"]) if dist["per_view"] else None
        name = None
        if dist["per_view"]:  # the view closest to a frame corner shows distortion best
            def corner_dist(n):
                c = corners[n].reshape(-1, 2).mean(axis=0)
                w, h = dist["image_size"]
                return min(np.hypot(c[0] - x, c[1] - y) for x in (0, w) for y in (0, h))
            name = min((p["shot"] for p in dist["per_view"]), key=corner_dist)
        if name and name in shots:
            img = read_image(shots[name].path)
            if img is not None:
                raw = img.copy()
                cv2.drawChessboardCorners(raw, tuple(dist["pattern"]), corners[name], True)
                und = apply(img, prof, steps=("undistort",))
                pts = prof.undistort_points(corners[name])
                for p in pts:
                    cv2.circle(und, (int(p[0]), int(p[1])), 3 * _thick(und), (0, 0, 255), -1)
                both = _pair(_grid_lines(raw), _grid_lines(und))
                parts.append(_fig(both, f"{name}: original with detected corners (left) and undistorted (right). "
                                        "The yellow grid is straight in both: board edges should follow it on the right.", 1400))
        rows = "".join(f"<tr><td>{html.escape(p['shot'])}</td><td>{p['rms_px']:.3f}</td></tr>" for p in dist["per_view"])
        extra = ""
        if dist.get("dropped_views"):
            extra += "<p>Dropped as outliers: " + html.escape(", ".join(dist["dropped_views"])) + "</p>"
        if dist.get("not_detected"):
            extra += "<p>Board not found in: " + html.escape(", ".join(dist["not_detected"])) + "</p>"
        parts.append(f"<details><summary>Per-view error{' (worst ' + html.escape(worst['shot']) + ')' if worst else ''}</summary>"
                     f"<table><tr><th>Shot</th><th>RMS px</th></tr>{rows}</table></details>{extra}")
    else:
        parts.append(f"<p>{html.escape(dist.get('error') or dist.get('reason') or '')}</p>")

    # -- scale
    sc = d.get("scale") or {}
    parts.append(f"<h2>2. Scale {_badge(sc.get('status', 'skipped'))}</h2>")
    if sc.get("status") in ("pass", "warn"):
        hm = sc.get("height_model")
        hm_txt = (f"Height model: lens {hm['lens_to_soil_mm']:.0f} mm above the soil; px/mm(h) = 1 / ({hm['a']:.5g} + {hm['b']:.5g} h)."
                  if hm and hm.get("valid") else "Only one height measured: no parallax model (objects above / below the bar "
                                                 "appear larger / smaller).")
        parts.append(f"<p><b>{sc['px_per_mm']:.4f} px/mm</b> ({sc['mm_per_px'] * 1000:.1f} &micro;m/px, {sc['space']} image) at "
                     f"{html.escape(str(sc.get('height_mm')))} mm above the soil; {sc['n_shots']} shot(s), spread "
                     f"{sc['spread']:.2%}. {hm_txt}</p>")
        rows = "".join(f"<tr><td>{html.escape(m['shot'])}</td><td>{m.get('label') or ''}</td><td>{m.get('height_mm')}</td>"
                       f"<td>{m['method']}</td><td>{m['px_per_mm']:.4f}</td><td>{'' if m.get('px_per_mm_original') is None else round(m['px_per_mm_original'], 4)}</td>"
                       f"<td>{m.get('square_px_per_mm') or ''}</td></tr>" for m in sc["measurements"])
        parts.append("<table><tr><th>Shot</th><th>Label</th><th>Height mm</th><th>Method</th><th>px/mm (undistorted)</th>"
                     f"<th>px/mm (raw)</th><th>20 mm square check</th></tr>{rows}</table>")
        shots = {s.name: s for s in sess.by_step("scale")}
        m0 = sc["measurements"][0]
        if m0["shot"] in shots:
            img = read_image(shots[m0["shot"]].path)
            if img is not None:
                p = np.array(m0["points"])
                c = p.mean(axis=0)
                half = max(60, int(np.hypot(*(p[1] - p[0])) * 0.75))
                x0, y0 = int(max(0, c[0] - half)), int(max(0, c[1] - half * 0.6))
                x1, y1 = int(min(img.shape[1], c[0] + half)), int(min(img.shape[0], c[1] + half * 0.6))
                crop = img[y0:y1, x0:x1].copy()
                t = _thick(crop) + 1
                cv2.line(crop, tuple(int(v) for v in p[0] - (x0, y0)), tuple(int(v) for v in p[1] - (x0, y0)), (0, 0, 255), t)
                for q in p:
                    cv2.circle(crop, tuple(int(v) for v in q - (x0, y0)), 4 * t, (0, 255, 255), t)
                parts.append(_fig(crop, f"{m0['shot']}: measured line ({m0['method']})."))
    else:
        parts.append(f"<p>{html.escape(sc.get('error') or sc.get('reason') or '')}</p>")

    # -- colour
    col = d.get("colour") or {}
    parts.append(f"<h2>3. Colour {_badge(col.get('status', 'skipped'))}</h2>")
    if col.get("status") in ("pass", "warn"):
        parts.append(f"<p>Model <b>{col['model']}</b> on {col['source'].upper()} values. Mean CIEDE2000 "
                     f"<b>{col['delta_e_before']['mean']:.2f} &rarr; {col['delta_e_after']['mean']:.2f}</b> "
                     f"(max {col['delta_e_before']['max']:.1f} &rarr; {col['delta_e_after']['max']:.1f}; leave-one-out mean "
                     f"{col['delta_e_loo']['mean']:.2f}). Grey-patch cast {col.get('white_balance_error_before')} &rarr; "
                     f"{col.get('white_balance_error_after')}.</p><p class='note'>{html.escape(col.get('note', ''))}</p>")
        sw = 60
        chart = np.zeros((4 * (sw + 26) + 8, 6 * (sw * 3 + 14) + 8, 3), np.uint8)
        chart[:] = 35
        for p in col["patches"]:
            k = p["n"] - 1
            r, c = divmod(k, 6)
            x, y = 8 + c * (sw * 3 + 14), 8 + r * (sw + 26)
            for j, key in enumerate(("measured", "corrected", "reference")):
                v = p.get(key)
                if v:
                    chart[y:y + sw, x + j * sw:x + (j + 1) * sw] = np.clip(np.array(v[::-1]), 0, 255)
            cv2.putText(chart, f"{p['de_before']:.1f}>{p['de_after']:.1f}", (x + 4, y + sw + 18), cv2.FONT_HERSHEY_SIMPLEX,
                        0.5, (230, 230, 230) if p["used"] else (90, 90, 255), 1, cv2.LINE_AA)
        parts.append(_fig(chart, "Each patch: measured | corrected | reference, with dE2000 before > after "
                                 "(red text = left out of the fit).", 1100))
        shot = next((s for s in sess.by_step("colour") if s.name == col.get("shot")), None)
        det = col.get("detection") or {}
        if shot and det.get("centres"):
            img = read_image(shot.path)
            if img is not None:
                half = 0.18 * det["pitch_px"]
                for k, (x, y) in enumerate(det["centres"]):
                    cv2.rectangle(img, (int(x - half), int(y - half)), (int(x + half), int(y + half)), (255, 255, 255),
                                  _thick(img))
                    _text(img, str(k + 1), (int(x - half), int(y - half) - 4), scale=max(0.4, half / 40))
                pts = np.array(det["centres"])
                x0, y0 = pts.min(axis=0) - det["pitch_px"]
                x1, y1 = pts.max(axis=0) + det["pitch_px"]
                crop = img[int(max(0, y0)):int(y1), int(max(0, x0)):int(x1)]
                parts.append(_fig(crop, f"{shot.name}: sampled patches ({det.get('method')} detection, "
                                        f"{det.get('n_found')} patches found directly)."))
    else:
        parts.append(f"<p>{html.escape(col.get('error') or col.get('reason') or '')}</p>")

    # -- flat field
    ff = d.get("flat_field") or {}
    parts.append(f"<h2>4. Flat field {_badge(ff.get('status', 'skipped'))}</h2>")
    if ff.get("status") in ("pass", "warn") and "gain" in flat:
        ctc = ff.get("corner_to_centre") or []
        parts.append(f"<p>Non-uniformity (std/mean of the sheet) <b>{ff['nonuniformity_before']:.1%} &rarr; "
                     f"{ff['nonuniformity_after']:.1%}</b>; corners reach {', '.join(f'{c:.0%}' for c in ctc)} of the centre; "
                     f"gain {ff['gain_range'][0]}-{ff['gain_range'][1]}; {ff['valid_fraction']:.0%} of the frame was usable sheet; "
                     f"fit residual {ff['fit_residual']:.1%}.</p>")
        g = flat["gain"].astype(np.float32).mean(axis=2)
        norm = np.clip((g - g.min()) / max(1e-6, g.max() - g.min()) * 255, 0, 255).astype(np.uint8)
        vis = cv2.applyColorMap(cv2.resize(norm, (900, round(900 * g.shape[0] / g.shape[1])), interpolation=cv2.INTER_CUBIC),
                                cv2.COLORMAP_VIRIDIS)
        _text(vis, f"gain {g.min():.2f} (dark) .. {g.max():.2f} (yellow)", (12, 30), 0.8)
        parts.append(_fig(vis, "Gain map (what each pixel is multiplied by, in linear light)."))
        shot = next(iter(sess.by_step("flat")), None)
        if shot is not None:
            img = read_image(shot.path)
            if img is not None:
                cor = apply(img, prof, steps=("flat_field",))
                parts.append(_fig(_pair(img, cor), f"{shot.name}: before (left) and after (right) the flat-field "
                                                         "correction.", 1400))
        if ff.get("dark"):
            dk = ff["dark"]
            parts.append(f"<p>Dark frame: mean B,G,R {dk['mean_bgr']}, noise {dk['std_bgr']}, {dk['hot_pixels']} hot pixels "
                         f"{_badge(dk['status'])}</p>")
    else:
        parts.append(f"<p>{html.escape(ff.get('error') or ff.get('reason') or '')}</p>")

    # -- reference
    ref = d.get("reference") or {}
    parts.append(f"<h2>5. Reference patch {_badge(ref.get('status', 'skipped'))}</h2>")
    if ref.get("mean_rgb"):
        parts.append(f"<p>Patch ROI {ref['roi']} mean RGB <b>{ref['mean_rgb']}</b>. {html.escape(ref.get('note', ''))}</p>")
    else:
        parts.append(f"<p>{html.escape(ref.get('reason') or '; '.join(ref.get('warnings', [])))}</p>")

    parts.append("<h2>Using the profile</h2><pre>from trellis_calib import load_profile, apply\n"
                 f"prof = load_profile(r\"{html.escape(str(prof.path))}\")\n"
                 "img = apply(img_bgr, prof, steps=(\"flat_field\", \"colour\", \"undistort\"))\n"
                 "area_mm2 = area_px * prof.mm2_per_px2()   # in the undistorted image\n\n"
                 "python -m trellis_render DATA --calibration PROFILE --undistort --colour-correct --flat-field</pre>")
    parts.append("<details><summary>Profile JSON</summary><pre>" + html.escape(json.dumps(
        {k: v for k, v in d.items() if k not in ("colour",)}, indent=1, default=str)[:60000]) + "</pre></details>")
    title = f"Calibration report {d.get('camera_id')} {d['session']['id']}"
    doc = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title><style>
body{{font:15px/1.45 -apple-system,"Segoe UI",Roboto,Arial,sans-serif;max-width:1180px;margin:0 auto;padding:1rem 1.2rem 4rem;color:#1b241e;background:#f4f6f3}}
h1{{font-size:1.4rem}}h2{{font-size:1.15rem;margin-top:2rem;border-bottom:1px solid #dfe5e0;padding-bottom:.3rem}}
table{{border-collapse:collapse;margin:.5rem 0;background:#fff}}td,th{{border:1px solid #dfe5e0;padding:.25rem .55rem;text-align:left;font-size:.9rem}}
.badge{{color:#fff;border-radius:4px;padding:0 .45rem;font-size:.8rem;font-weight:600;vertical-align:middle}}
figure{{margin:.7rem 0}}figure img{{max-width:100%;border-radius:6px;display:block}}figcaption{{font-size:.85rem;color:#5d6b62}}
.warn{{background:#fff4d6;color:#6a4500;border-radius:8px;padding:.5rem .9rem}}.note{{font-size:.88rem;color:#5d6b62}}
pre{{background:#fff;border:1px solid #dfe5e0;padding:.6rem;overflow:auto;font-size:.8rem}}
</style></head><body><h1>{html.escape(title)}</h1>
<p class="note">Generated by {html.escape(d.get('software', ''))} on {html.escape(d.get('created_utc', ''))} from {html.escape(str(sess.dir))}</p>
{''.join(parts)}</body></html>"""
    path.write_text(doc, encoding="utf-8")
    return path


__all__ = ["write_report"]
