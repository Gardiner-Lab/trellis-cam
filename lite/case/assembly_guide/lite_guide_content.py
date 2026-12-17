"""Page text and layout for make_lite_guide.py (Trellis-CAM Lite case).

Every case number comes from ctx["G"] (echoed from trellis_lite_case.scad), so a change in the
.scad shows up here on the next build.  Print times, the hardware list and the procedures follow
lite/case/README.md and lite/README.md.  Callouts: (point, text, dx_mm, dy_mm, kind), kind is
an insert/screw key ("A", "B", "M5") or "note".
"""
from __future__ import annotations

from guide_content import INK, MUTED, svg_open, t, insert_section_svg  # the Pi guide's SVG helpers

GREEN = "#2b8040"
RED = "#b42318"


# ---------------------------------------------------------------------------
#  SVG diagrams (drawn in mm)
# ---------------------------------------------------------------------------
def focus_svg(width_mm=80):
    """The lens seen from below (from the plants), with the turn directions."""
    o = [svg_open(80, 52, width_mm)]
    cx, cy = 26, 26
    o.append(f'<rect x="{cx - 14}" y="{cy - 14}" width="28" height="28" rx="1.5" fill="#6b6b6b" stroke="#444" stroke-width="0.4"/>')
    o.append(f'<circle cx="{cx}" cy="{cy}" r="10.5" fill="#2a2a2a" stroke="#111" stroke-width="0.4"/>')
    for k in range(24):                                  # knurled focus ring
        import math
        a = k * math.pi / 12
        o.append(f'<line x1="{cx + 9.2 * math.cos(a):.2f}" y1="{cy + 9.2 * math.sin(a):.2f}" '
                 f'x2="{cx + 10.5 * math.cos(a):.2f}" y2="{cy + 10.5 * math.sin(a):.2f}" stroke="#888" stroke-width="0.35"/>')
    o.append(f'<circle cx="{cx}" cy="{cy}" r="4.2" fill="#1a3550" stroke="#000" stroke-width="0.3"/>')
    o.append(f'<circle cx="{cx - 1.3}" cy="{cy - 1.3}" r="1.1" fill="#9fc3e6"/>')
    # arrows: anticlockwise (left, nearer), clockwise (right, farther)
    o.append(f'<path d="M{cx - 4},{cy - 15.5} A16,16 0 0 0 {cx - 15.5},{cy - 4}" fill="none" stroke="{GREEN}" '
             f'stroke-width="0.9" marker-end="url(#ahk)"/>')
    o.append(f'<path d="M{cx + 4},{cy - 15.5} A16,16 0 0 1 {cx + 15.5},{cy - 4}" fill="none" stroke="{RED}" '
             f'stroke-width="0.9" marker-end="url(#ah)"/>')
    o.append(t(cx - 15, 3.2, "anticlockwise", 2.4, "middle", "bold", GREEN))
    o.append(t(cx - 15, 6.2, "= focus NEARER", 2.3, "middle", fill=GREEN))
    o.append(t(cx + 15, 3.2, "clockwise", 2.4, "middle", "bold", RED))
    o.append(t(cx + 15, 6.2, "= focus FARTHER", 2.3, "middle", fill=RED))
    o.append(t(cx, 47, "lens seen from the front (from the plants)", 2.2, "middle", fill=MUTED))
    o.append(t(cx, 50.2, "hold the square holder still", 2.2, "middle", fill=MUTED))
    # sharpness bar
    bx = 50
    o.append(t(bx, 14, "Wizard step 5: Focus", 2.5, weight="bold"))
    o.append(f'<rect x="{bx}" y="17" width="28" height="4" rx="0.8" fill="#efe9df" stroke="#cfc6b8" stroke-width="0.3"/>')
    o.append(f'<rect x="{bx}" y="17" width="19" height="4" rx="0.8" fill="{GREEN}"/>')
    o.append(f'<line x1="{bx + 22.5}" y1="15.8" x2="{bx + 22.5}" y2="22.2" stroke="#8b5a2b" stroke-width="0.8"/>')
    o.append(t(bx, 25.2, "sharpness bar", 2.2, fill=MUTED))
    o.append(t(bx + 22.5, 25.2, "best so far", 2.1, "middle", fill="#8b5a2b"))
    o.append(t(bx, 31, "⅛ turn → wait 1-2 s → look", 2.3))
    o.append(t(bx, 34.4, "past the peak? turn back", 2.3))
    o.append(t(bx, 37.8, "stop where the bar is highest", 2.3))
    o.append("</svg>")
    return "".join(o)


def flash_seq_icons():
    """Small icons for the IO0 flashing sequence (one per step)."""
    def box(inner):
        return f'<svg viewBox="0 0 30 18" width="30mm" height="18mm" xmlns="http://www.w3.org/2000/svg" font-family="Segoe UI, Arial">{inner}</svg>'
    case = '<rect x="9" y="3" width="15" height="12" rx="1.5" fill="#d9d4cc" stroke="#7d7468" stroke-width="0.4"/>'
    hole = '<circle cx="16.5" cy="15" r="0.9" fill="#3b3631"/>'
    plug_in = '<rect x="24" y="7.5" width="4" height="3" fill="#888"/><line x1="28" y1="9" x2="30" y2="9" stroke="#222" stroke-width="1.2"/>'
    plug_out = '<rect x="26.5" y="7.5" width="3.5" height="3" fill="#888"/><text x="25.2" y="6.5" font-size="3" fill="#b42318">✕</text>'
    clip = ('<path d="M16.5,15.6 L16.5,17.6" stroke="#2b8040" stroke-width="0.6"/>'
            '<path d="M14.5,17.8 L18.5,17.8" stroke="#2b8040" stroke-width="0.8"/>')
    rst_clip = ('<path d="M12,17.6 L13.6,14.6" stroke="#b42318" stroke-width="0.6"/>'
                '<circle cx="13.8" cy="14.6" r="0.8" fill="#3b3631"/>')   # angled RST channel + clip
    arrow_up = '<path d="M20,16.5 L20,12.5" stroke="#b42318" stroke-width="0.5" marker-end="url(#au)"/>'
    defs = ('<defs><marker id="au" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="4" markerHeight="4" orient="auto">'
            '<path d="M0,0 L10,5 L0,10 z" fill="#b42318"/></marker></defs>')
    laptop = '<rect x="1" y="5" width="7" height="5" fill="#cfe0f2" stroke="#4a6b8c" stroke-width="0.3"/><rect x="0" y="10" width="9" height="1" fill="#4a6b8c"/>'
    return [
        box(defs + case + hole + plug_in),
        box(defs + case + hole + clip + arrow_up + plug_in),
        box(defs + case + hole + clip + rst_clip + plug_in),
        box(defs + case + hole + plug_in + laptop),
        box(defs + case + hole + rst_clip + plug_in),
    ]


def md_inline(s, E):
    """**bold** and `code` from the README table cells."""
    import re
    s = E(s)
    s = re.sub(r"See \*(.+?)\* below", r"See <i>\1</i> in lite/case/README.md", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<i>\1</i>", s)
    return re.sub(r"`(.+?)`", r"<code>\1</code>", s)


def printed_rows_html(c):
    """BOM rows for the printed parts, from the Print settings table in lite/case/README.md."""
    E = c["E"]
    rows, summary = c["prints"]
    stls = list(c["stls"])
    out = []
    for part, (orient, notes, time) in rows.items():
        words = [w.strip().lower() for w in part.replace("(optional)", "").split(",")]
        files = [s for s in stls if s[6:-4] in words]
        for f in files:
            stls.remove(f)
        opt = "(optional)" in part.lower()
        code = " ".join(f"<code>{E(f)}</code>" for f in files)
        detail = md_inline(orient, E) + (f" · {md_inline(time, E)}" if time else "")
        out.append(f'<tr><td>{"<i>opt.</i>" if opt else "1"}</td><td><b>{E(part.replace(" (optional)", ""))}</b> {code}<br>'
                   f'<span class="small">{md_inline(notes, E)}</span></td><td>{detail}</td></tr>')
    for f in stls:                       # STLs without a print row
        out.append(f'<tr><td>–</td><td><code>{E(f)}</code></td><td></td></tr>')
    if summary:
        out.append(f'<tr><td colspan="3" class="small" style="text-align:left;font-weight:normal">Whole case: {md_inline(summary, E)}</td></tr>')
    return "\n".join(out)


# ---------------------------------------------------------------------------
#  pages
# ---------------------------------------------------------------------------
def build_pages(c):
    G, K, fig, warn, f1, E = c["G"], c["KEY"], c["figure"], c["warn"], c["f1"], c["E"]
    meta = c["meta"]
    ic = c["sym_icon"]
    sc = lambda k: f'<span class="kc" style="color:{K[k]["col"]}">{ic(k, 13)}</span>'
    pages = []

    ins = f"Ø{f1(G['m3_insert_d'])} × {f1(G['m3_insert_depth'])}"
    a_enter = G["screw_cap_l"] - G["cap_t"]
    b_enter = G["screw_stem_l"] - (G["plate_t"] - G["socket_d"])
    nA = len(G["shoulders"])
    A_lbl = f"A1–A{nA}"
    usb_o = f"{f1(G['usb_open'][0])} × {f1(G['usb_open'][1])}"
    io0_from_end = G["ox1"] - G["btn_x"]

    # ---------------- 1 cover ----------------
    stl_list = "".join(f"<code>lite/case/{E(s)}</code><br>" for s in c["stls"])
    cover = f"""
<div class="cv-top">{c['logo'](30)}<div><div class="cv-brand">Trellis Tools</div>
<h1>Trellis-CAM Lite<br><span>case assembly guide</span></h1></div></div>
<div class="cv-grid">
 <div>{fig(meta, 'cover', [], 84)}</div>
 <div class="cv-info">
  <p class="lead">AI-Thinker <b>ESP32-CAM</b> (OV2640) on an <b>ESP32-CAM-MB</b> micro-USB shield, in the printed bio-style
  case that hangs lens-down over a seedling tray on the same GoPro mounts as the Pi 5 Trellis Cam.</p>
  <table class="kv">
   <tr><th>Print these</th><td>{stl_list}<span class="small">fit test first: <code>lite/case/{E(c['coupon'])}</code></span></td></tr>
   <tr><th>Outer size</th><td>{f1(G['outer_l'])} × {f1(G['outer_w'])} × {f1(G['H'])} mm (length × width at the shoulders × height;
       flat lens face, the hood is sunk into the cap) + stem {f1(G['stem_above'])} mm above</td></tr>
   <tr><th>Fixings</th><td>{nA + 2} heat-set inserts: {sc('A')} {nA} × A (cap), {sc('B')} 2 × B (stem), all ruthex M3 × 5.7 ·
       {nA + 2} × M3 × 8 button head · {sc('M5')} 1 × M5 thumb screw. No snap, press or friction fits.</td></tr>
   <tr><th>Version</th><td>{E(c['date'])} · git {E(c['version'])}</td></tr>
  </table>
  <div class="cv-toc"><b>Inside</b>
   <ol><li>Parts, tools and the insert &amp; screw key</li><li>Heat-insert map and how to press them</li>
   <li>Fit test with the coupon</li><li>Step-by-step assembly (8 steps)</li><li>Focusing the lens</li>
   <li>Flashing and reset with the case closed, first boot</li><li>Final checks and a screw &amp; insert cheat sheet</li></ol></div>
  <p class="small">All drawings are made from the real print files; numbers are read from <code>trellis_lite_case.scad</code>.
  Inserts are drawn in colour by group (real ones are brass). Details: <code>lite/case/README.md</code>, <code>lite/README.md</code>.</p>
 </div>
</div>
<div class="cv-strip two-up">
 <div>{fig(meta, 'cover_below', [], 54)}<p>lens face: sunk hood, leaflet vents, open SD slot, 4 cap screws</p></div>
 <div>{fig(meta, 'cover_x', [], 30)}<p>3 printed pieces: stem · body (boards inside) · cap</p></div>
</div>"""
    pages.append(("Cover", cover, "cover"))

    # ---------------- 2 parts & tools ----------------
    key_rows = "".join(
        f'<tr><td class="ksym">{ic(k, 30)}</td><td><b style="color:{K[k]["col"]}">{w}</b><br>'
        f'<span class="small">{s}</span></td></tr>'
        for k, w, s in (("A", f"{A_lbl} · M3 × 5.7 insert · blue circle", f"the {nA} corner shoulders of the body, pressed from below → {nA} × M3 × 8 through the cap"),
                        ("B", "B1, B2 · M3 × 5.7 insert · orange square", "top bosses of the body, pressed from above → 2 × M3 × 8 through the stem"),
                        ("M5", "M5 thumb screw · green triangle", "through the stem's GoPro fingers, no insert")))
    printed_rows = printed_rows_html(c)
    coupon_time = f" ({E(c['coupon_time'])})" if c.get('coupon_time') else ""
    bom = f"""
<div class="two">
<div>
<h2>Bill of materials</h2>
<table class="bom">
<tr><th>Qty</th><th>Part</th><th>Notes</th></tr>
<tr class="grp"><td colspan="3">Printed (PETG, trellis_petg_prusaslicer.ini, no supports)</td></tr>
{printed_rows}
<tr class="grp"><td colspan="3">Electronics</td></tr>
<tr><td>1</td><td>ESP32-CAM (AI-Thinker) with OV2640 camera</td><td>firmware: <code>lite/firmware</code></td></tr>
<tr><td>1</td><td>ESP32-CAM-MB micro-USB shield</td><td>the ESP32-CAM plugs on top</td></tr>
<tr><td>1</td><td>microSD card 4–32 GB, <b>FAT32</b>, class 10</td><td>exFAT is not supported</td></tr>
<tr><td>1</td><td>micro-USB cable with <b>data</b> lines, Ø3–4.5 mm + 5 V supply, ≥ 1 A (2 A recommended)</td><td>stays plugged in</td></tr>
<tr class="grp"><td colspan="3">Fixings (stainless A2)</td></tr>
<tr><td>{nA}</td><td>{sc('A')} ruthex <b>M3 × 5.7</b> insert (RX-M3x5.7)</td><td>{A_lbl}: corner shoulders</td></tr>
<tr><td>2</td><td>{sc('B')} ruthex <b>M3 × 5.7</b> insert (RX-M3x5.7)</td><td>B1, B2: top bosses</td></tr>
<tr><td>{nA}</td><td><b>M3 × {G['screw_cap_l']}</b> button head (ISO 7380)</td><td>cap → {A_lbl}, from below</td></tr>
<tr><td>2</td><td><b>M3 × {G['screw_stem_l']}</b> button head (ISO 7380)</td><td>stem → B1, B2, from above</td></tr>
<tr><td>1</td><td>{sc('M5')} <b>M5 GoPro thumb screw</b> (or M5 × 25 + nyloc)</td><td>stem fingers ↔ GoPro 3-prong mount</td></tr>
</table>
</div>
<div>
<h2>Insert &amp; screw key</h2>
<p class="small">Used in every drawing. Colour <b>and</b> shape, so it still works printed in black and white.
All {nA + 2} inserts are the same part; the letter tells you where it goes and which way it is pressed.</p>
<table class="key">{key_rows}</table>
<h2>Tools</h2>
<ul class="tools">
<li><b>Soldering iron</b> with an M3 heat-set insert tip, PETG <b>≈ 230 °C</b> (220–245).</li>
<li>A small flat piece of <b>cool steel</b> to press inserts flush.</li>
<li><b>2.0 mm hex key</b> (M3 ISO 7380 button heads); a small PH driver if your screws are Phillips.</li>
<li><b>Straightened paper clip</b> (IO0 pin hole).</li>
<li><b>Hobby knife</b> to clean strings from the openings (SD slot, USB opening, pin holes).</li>
<li>Tweezers, fine pliers (glued lens), lint-free cloth, calipers (fit check).</li>
<li>PC with PlatformIO (flashing) or just a phone (setup).</li>
</ul>
<div class="first"><h3>Print the fit-test coupon first</h3>
<p><code>test_coupon_lite.stl</code>{coupon_time} cuts the features where size matters out of the real parts: camera clip and
hood cone, cap joint with two A shoulders, the open SD slot, USB opening, IO0 pin hole and one B boss.
Check it (page 5) before the full case print.</p></div>
{warn("<b>ESD and power:</b> hold boards by their edges. Plug or unplug the camera ribbon only with the USB <b>unplugged</b>.")}
</div></div>"""
    pages.append(("Parts, tools and key", bom, ""))

    # ---------------- 3 insert map ----------------
    a_call = [("A1", "A1", -10, -5, "A"), ("A2", "A2", -10, 5, "A"), ("A3", "A3", 10, -5, "A"), ("A4", "A4", 10, 5, "A"),
              ("sd_slot", "SD slot (SD end)", 0.5, 16, "note"), ("usb", "USB end", 0.5, 12, "note")]
    b_call = [("B1", "B1", 10, -5, "B"), ("B2", "B2", -10, 6, "B"),
              ("sd_end", "SD end", 0.5, 12, "note"), ("usb", "USB end", -8, -6, "note")]
    c["maps"] = dict(a=a_call, b=b_call)
    ins_table = f"""
<table class="ins">
<tr><th></th><th>Label</th><th>Insert</th><th>Where</th><th>Hole in the print</th><th>Hold the body</th><th>Iron</th><th>Screw later</th></tr>
<tr><td>{ic('A', 18)}</td><td><b>{A_lbl}</b></td><td>ruthex M3 × 5.7<br><span class="small">RX-M3x5.7, OD ≈ 4.6</span></td>
<td>the {nA} round lobes (shoulders), one per corner: A1, A2 at the SD end, A3, A4 at the USB end; A1, A3 on the IO0 (vent) side, A2, A4 on the logo side</td><td>{ins} deep, open at the bottom</td>
<td><b>upside down</b> (open bottom up), press straight down</td><td>230 °C</td><td>M3 × {G['screw_cap_l']} through the cap (enters {f1(a_enter)} mm)</td></tr>
<tr><td>{ic('B', 18)}</td><td><b>B1, B2</b></td><td>ruthex M3 × 5.7<br><span class="small">RX-M3x5.7, OD ≈ 4.6</span></td>
<td>the two bosses on the top (Ø8.4 × {f1(G['boss_h'])} mm); B1 on the IO0 side, B2 on the logo side</td><td>{ins} deep, open at the top</td>
<td><b>upright</b> (top up), press straight down</td><td>230 °C</td><td>M3 × {G['screw_stem_l']} through the stem (enters {f1(b_enter)} mm)</td></tr>
</table>"""
    p3 = f"""
<h2>Heat-insert map: where the {nA + 2} inserts go</h2>
<p>Do all inserts <b>first</b>, before the boards go near the body. Only the <b>body</b> takes inserts; the cap and the stem
take none. Nothing is screwed into the boards, and no added metal comes closer than {f1(G['ant_min'])} mm to the PCB antenna
at the USB end (A3, A4 sit low, below the board level).</p>
<div class="two fig2">
<div><h3>{ic('A', 15)} {A_lbl} · body upside down</h3>
{fig(meta, 'map_A', a_call, 72, pad=(14, 4, 14, 10), caption="Body upside down, looking into the open bottom. A = the four corner shoulder lobes.")}</div>
<div><h3>{ic('B', 15)} B1, B2 · body upright</h3>
{fig(meta, 'map_B', b_call, 66, pad=(14, 4, 10, 10), caption="Body upright, top up. B = the two bosses the stem sits on.")}</div>
</div>
{ins_table}
<div class="two">
<div class="mapnote">
<p><b>Read the map like this</b></p>
<p>{ic('A', 14)} <b>A</b> = cap inserts, pressed <b>from below</b> into the shoulders.<br>
{ic('B', 14)} <b>B</b> = stem inserts, pressed <b>from above</b> into the bosses.</p>
<p>Count before you start: <b>{nA} + 2 = {nA + 2}</b> inserts, all M3 × 5.7. Hole depth {f1(G['m3_insert_depth'])} = insert length
{f1(G['m3_insert_len'])} + 1 mm, so melted plastic has room.</p>
</div>
<div>
{warn("<b>A holes are blind from below.</b> They open on the underside of the shoulders, not on the top. Don't drill through: the screws come up through the cap.")}
{warn("<b>B bosses are short.</b> The insert hole stops " + f1(G['H'] + G['boss_h'] - G['m3_insert_depth'] - G['z_ceil']) + " mm above the cavity: press slowly, stop at flush, never push deeper.")}
</div></div>
<p class="small">Sizes from <code>trellis_lite_case.scad</code> (<code>m3_insert_d</code>, <code>m3_insert_depth</code>, <code>shoulders</code>,
<code>stem_bosses</code>, <code>boss_h</code>); screw lengths are checked there by <code>assert()</code>.</p>"""
    pages.append(("Heat-insert map", p3, ""))

    # ---------------- 4 pressing ----------------
    def hold(view, calls, w, pad, title, text):
        return (f'<div class="hold"><div>{fig(meta, view, calls, w, pad=pad)}</div>'
                f'<div><h3>{title}</h3>{text}</div></div>')
    section = insert_section_svg().replace(
        "Insert cross-section (all three sizes work the same way; the hole is 1 mm deeper than the insert)",
        f"Insert cross-section (ruthex M3 × 5.7 in a {ins} hole: 1 mm deeper than the insert)")
    p4 = f"""
<h2>Pressing the inserts: how to hold the body (arrows = press direction)</h2>
{hold('ins_A', [("A1", "A1", -10, -4, "A"), ("A2", "A2", -10, 5, "A"), ("A3", "A3", 10, -4, "A"), ("A4", "A4", 10, 5, "A")], 70, (14, 2, 14, 2),
      f"{ic('A', 15)} {A_lbl} → corner shoulders, from below",
      "<p>Body <b>upside down</b>, open bottom up, standing on its top. It rocks on the two top bosses: put a scrap block under "
      "the low end so the shoulders sit level.</p><p>Iron ≈ 230 °C. Set the insert small end down, let it sink under its own "
      "weight plus light pressure, straight down, 3–5 s. Stop at flush with the shoulder's underside (the cap sits on it).</p>")}
{hold('ins_B', [("B1", "B1", -10, -4, "B"), ("B2", "B2", 10, 4, "B")], 66, (14, 2, 14, 2),
      f"{ic('B', 15)} B1, B2 → top bosses, from above",
      "<p>Body <b>upright</b> on the bench (on its open bottom).</p><p>Iron ≈ 230 °C. Hold the body by its walls, not by the boss. "
      "Press until the insert is flush with the boss top: the stem's sockets sit over the bosses, a proud insert stops them seating.</p>")}
{section}
<div class="two">
{warn("<b>Straight and flush.</b> A tilted A insert pulls the cap crooked; a tilted B insert tilts the stem and the camera view. Reheat and straighten while hot.")}
{warn("<b>Let it cool 30 s.</b> Then run an M3 × 8 in by hand to clear the thread and give a firm twist: the insert must not turn.")}
</div>"""
    pages.append(("Heat-insert map: pressing", p4, ""))

    # ---------------- 5 fit test ----------------
    cp = [("c1", "1 cap: camera clip,\nhood cone, posts", -16, -8, "note"), ("c2", "2 body SD end:\nA shoulders + SD slot", -14, 8, "note"),
          ("c3", "3 USB end: IO0 pin\nhole, USB opening", -6, 14, "note"), ("c3rst", "3: CAM RST channel", -14, 6, "note"), ("c4", "4 top boss (B)", -10, -10, "note")]
    meas = [
        ("1", "<b>Stack height</b>: CAM camera-side PCB face → MB back PCB face, boards plugged together. Model: "
              f"{f1(G['cam_t'])} + {f1(G['male_spacer'])} + {f1(G['hdr_h'])} + {f1(G['mb_t'])} = "
              f"<b>{f1(G['cam_t'] + G['male_spacer'] + G['hdr_h'] + G['mb_t'])} mm</b>.",
         "<code>male_spacer</code>, <code>hdr_h</code>, <code>mb_t</code>"),
        ("2", f"<b>Camera module</b>: holder side ({f1(G['holder'])}), barrel / focus ring Ø ({f1(G['lens_d'])}), PCB face → lens tip "
              f"(model {f1(G['sd_h'] + G['tape'] + G['mod_h'])} mm).", "<code>holder</code>, <code>lens_d</code>, <code>mod_h</code>"),
        ("3", f"<b>Lens position</b> from the SD-end edge and the IO0-side edge (model {f1(G['lens_xy'][0])} / {f1(G['lens_xy'][1])} mm); "
              "is the module square to the board?", "<code>lens_xy</code>"),
        ("4", f"<b>MB overhang and buttons</b>: MB + USB past the CAM at the USB end (model {f1(G['mb_x1'] - G['cam_l'])} + "
              f"{f1(G['usb_protr'])} mm), IO0/RST button centres from the MB's USB end (model {f1(G['btn_from_end'])} mm).",
         "<code>mb_x0</code>, <code>btn_from_end</code>"),
        ("5", f"<b>ESP32-CAM RST button</b> (back of the CAM, by the 5V pin): centre from the SD-end edge and the IO0-side edge "
              f"(model {f1(G['cam_rst_pos'][0])} / {f1(G['cam_rst_pos'][1])} mm) and its height above the PCB.", "<code>cam_rst_pos</code>, <code>cam_rst_h</code>"),
    ]
    mrows = "".join(f"<tr><td>{n}</td><td>{a}</td><td class='small'>{p}</td></tr>" for n, a, p in meas)
    p5 = f"""
<h2>Fit test with the coupon (before the full print)</h2>
<div class="two" style="grid-template-columns: 106mm 1fr">
<div>{fig(meta, 'coupon', cp, 64, pad=(32, 10, 8, 14), caption="test_coupon_lite.stl as printed: every piece in its real print orientation.")}</div>
<div>
<h3>Check</h3>
<table class="checks fitchk">
<tr><td class="cb">☐</td><td><b>Camera clip</b> (1)</td><td>the OV2640's square holder drops into the clip without force and sits flat ({f1(G['clip_clr'])} mm play per side is intended); the lens barrel is free in the bore.</td></tr>
<tr><td class="cb">☐</td><td><b>Board stack</b> (1, 3)</td><td>the CAM's SD-end corners rest on the two posts; the MB edge slides under the ledge on piece 3.</td></tr>
<tr><td class="cb">☐</td><td><b>CAM RST click</b> (3)</td><td>hold the plugged-together boards in piece 3 (IO0 button in its slot, MB edge under the ledge) and push a paper clip down the angled channel: it must land on the ESP32-CAM's own RST button (by the 5V pin) and <b>click</b>. Misses? Measure the button (item 5) and set <code>cam_rst_pos</code>.</td></tr>
<tr><td class="cb">☐</td><td><b>IO0 click</b> (3)</td><td>hold the MB's IO0 button behind the slot: a straightened paper clip through the Ø{f1(G['pin_hole_d'])} pin hole gives a clear <b>click</b>.</td></tr>
<tr><td class="cb">☐</td><td><b>SD slot</b> (2)</td><td>the slot is open and clean (no strings across it); a microSD card slides through it freely.</td></tr>
<tr><td class="cb">☐</td><td><b>Cap joint</b> (1 + 2)</td><td>the cap's lip drops between the body walls without force ({f1(G['tol'])} mm clear per side).</td></tr>
<tr><td class="cb">☐</td><td><b>USB plug</b> (3)</td><td>your cable's overmold reaches the receptacle through the {usb_o} mm opening.</td></tr>
<tr><td class="cb">☐</td><td><b>Inserts, screws</b> (2, 4)</td><td>inserts go in straight and flush; 2 × M3 × 8 pull piece 1 tight onto piece 2 (the real cap joint).</td></tr>
</table>
</div></div>
<h3>Doesn't fit? Measure these with calipers, set the parameter, re-export</h3>
<table class="meas"><tr><th></th><th>Measure</th><th>Parameter</th></tr>{mrows}</table>
{warn("<b>The board heights and the MB offset are assumed</b>, not measured (lite/case/README.md, <i>Board dimensions</i>). If the cap won't sit flush in step 4, item 1 is the usual cause.")}
<p class="small">The GoPro fingers are identical to the Pi case's (coupon F there); or print the stem to test your mount.</p>"""
    pages.append(("Fit test", p5, ""))

    # ---------------- steps ----------------
    def panel(n, title, body, figs="", parts="", warns=(), cls=""):
        w = "".join(warn(x) for x in warns)
        pp = f'<div class="pp"><b>You need:</b> {parts}</div>' if parts else ""
        return (f'<div class="panel {cls}"><div class="ph"><span class="sn">{n}</span><h3>{title}</h3></div>'
                f'<div class="pb"><div class="pf">{figs}</div><div class="pt">{pp}{body}{w}</div></div></div>')

    s1 = panel(1, "Boards: ribbon seated and latched, stack plugged together",
               "<ol><li>On the ESP32-CAM, check the camera ribbon: fully in the connector, square, <b>latch closed</b> (flipped down flat). "
               "If unsure: open the latch, push the ribbon in until it stops (contacts toward the board), close the latch.</li>"
               "<li>Check the camera module is stuck down <b>square and centred</b> over the microSD socket (foam tape). The case's clip will hold it there.</li>"
               "<li>Plug the ESP32-CAM fully onto the MB: <b>micro-USB at the antenna end</b>, all 16 pins in the female headers.</li>"
               "<li>Insert the <b>FAT32 microSD</b> card (contacts toward the board) until it clicks.</li></ol>",
               fig(meta, 's_boards', [("b_lens", "lens (looks DOWN\nin the case)", -22, 10, "note"), ("b_ribbon", "camera ribbon", -14, 16, "note"),
                                       ("b_fpc", "ribbon latch: closed", 30, 6, "note"), ("b_card", "microSD card\n(SD end)", -14, -14, "note"),
                                       ("b_usb", "micro-USB (USB end)", 22, 6, "note"), ("b_io0", "IO0 button (MB)", 20, -6, "note"),
                                       ("b_flash", "flash LED", 18, 10, "note")], 92, pad=(30, 10, 46, 10),
                   caption="Stack seen from below (camera side), as it hangs."),
               "ESP32-CAM, ESP32-CAM-MB, microSD (FAT32, ≤ 32 GB)",
               ["Ribbon in or out only with the USB unplugged. The connector is tiny: open the latch with a fingernail, never pull the ribbon."],
               cls="tall")
    s2 = (f"""<div class="panel test"><div class="ph"><span class="sn">2</span><h3>Test boot BEFORE closing the case</h3></div><div class="pb1">
<p>Flash the firmware first if the board is new (page 10, or <code>lite/README.md</code> <i>Build and flash</i>; the stack is still open,
so the buttons are easy to reach). Then plug the micro-USB in, <b>press the ESP32-CAM's RST button once</b> (on its back, by the 5V pin: most boards don't start by themselves at power-up) and check the camera <b>one</b> of two ways:</p>
<div class="two"><div><p><b>Serial</b> (115200 baud): <code>pio device monitor</code>, type <code>status</code>:</p>
<pre>  camera     : OV2640 PID 0x2642 ok
  microSD    : mounted ...</pre></div>
<div><p><b>Phone</b>: join the hotspot <b>Trellis-LITE&lt;n&gt;</b> and open <b>http://trellis-lite&lt;n&gt;.local/</b>
(or http://192.168.4.1/). The Status page / wizard checklist shows <b>Camera: OV2640</b> and the card.</p></div></div>
{warn("<b>“Camera not found (…) – check the ribbon cable”?</b> Unplug the USB, open the ribbon latch, reseat the ribbon fully and square, close the latch, plug in again. Only close the case once the camera is found.")}
</div></div>""")
    pages.append(("Steps 1–2: boards and test", s1 + s2, ""))

    s3 = panel(3, "Board stack into the body",
               "<ol><li>Turn the body <b>upside down</b> (open bottom up).</li>"
               "<li>Hold the stack <b>MB first, camera side up</b> (the lens will look down when the case hangs).</li>"
               "<li>Line it up: <b>micro-USB → USB end</b> (big opening, cable clip), <b>microSD → SD end</b> (open SD slot), "
               "<b>IO0 button → IO0 wall</b> (leaf vents; the RST button goes to the logo wall).</li>"
               "<li>Lower it in: the side buttons slide down the two wall slots. Push until the MB touches the ledges under the top.</li></ol>",
               fig(meta, 's_stack', [("s_usb", "micro-USB →\nUSB end", 14, -8, "note"), ("usb", "USB opening", 14, 4, "note"),
                                      ("sd_slot", "SD end\n(SD slot)", -14, 0, "note"), ("io0", "IO0 slot\n(vent wall)", 14, -2, "note"),
                                      ("s_lens", "lens UP\n(= down in use)", -14, 2, "note")], 56, pad=(26, 4, 28, 4),
                   caption="Body upside down, stack coming in from above."),
               "body with inserts, board stack from step 1",
               ["Doesn't go in? Check the orientation, never force: a wrong-way stack hits the USB opening and the button slots."])
    s4 = panel(4, f"Cap on · {nA} × M3 × {G['screw_cap_l']} into {A_lbl}",
               "<ol><li>Body still upside down. Hold the cap <b>inner side down</b>, lens boss over the SD end.</li>"
               "<li><b>Lower it straight on</b>: the lip goes inside the walls, the camera holder drops into the square clip on the lens boss, "
               "the posts meet the board. Nothing clicks or snaps: it just sits there.</li>"
               f"<li>Drive {nA} × M3 × {G['screw_cap_l']} button heads through the cap's corner lobes into <b>{A_lbl}</b> with the 2.0 mm hex key, "
               "crosswise. <b>Snug only.</b></li>"
               "<li>The flash LED needs nothing: the cap has a closed baffle box over it and no hole.</li></ol>",
               fig(meta, 's_cap', [("A1s", f"{nA} × M3 × {G['screw_cap_l']}\n→ {A_lbl}", -14, -6, "A"), ("A2", "A2", -12, 6, "A"),
                                    ("A4", "A4", 12, 6, "A"), ("hood", "sunk hood\n(lens face)", 12, -8, "note")], 54, pad=(28, 10, 26, 4)),
               f"cap, {sc('A')} {nA} × M3 × {G['screw_cap_l']}, 2.0 mm hex key",
               ["Cap won't sit flush? The stack is taller than the model assumes: don't force the screws, see page 5, item 1."])
    s5 = panel(5, "microSD card: through the open slot",
               "<ol><li>The card goes in and out through the <b>open slot</b> in the SD-end wall, under its drip brow. There is no door.</li>"
               "<li><b>Insert:</b> contacts toward the board (up when the case hangs), push it in with a pen tip until it clicks.</li>"
               "<li><b>Remove:</b> push the card in with a pen tip or the paper clip until it clicks; it springs out into the flared slot. "
               "Pull it out with a fingernail or tweezers.</li></ol>",
               fig(meta, 's_sd', [("sd_slot", "open SD slot\n(45° flare)", -14, 6, "note"), ("brow", "drip brow", 12, -6, "note")],
                   50, pad=(22, 4, 18, 4)),
               "microSD card, FAT32", ["Pause photos on the Live tab before pulling the card. Keep the SD end facing sideways or down, never up."])
    pages.append(("Steps 3–5: stack, cap, microSD", s3 + s4 + s5, ""))

    s6 = panel(6, f"Stem · 2 × M3 × {G['screw_stem_l']} into B1, B2",
               "<ol><li>Turn the case <b>upright</b>.</li>"
               "<li>Set the leaf stem on the top: its two sockets go over the bosses, fingers across the case, the petiole collar (its print foot) toward the SD end.</li>"
               f"<li>Drive 2 × M3 × {G['screw_stem_l']} button heads down through the stem into <b>B1, B2</b>. <b>Snug only.</b></li></ol>",
               fig(meta, 's_stem', [("B2s", f"2 × M3 × {G['screw_stem_l']}", -14, -4, "B"), ("B1", "B1", 12, -2, "B"), ("B2", "B2", -12, 4, "B")],
                   46, pad=(26, 2, 16, 2)),
               f"<code>lite_stem.stl</code>, {sc('B')} 2 × M3 × {G['screw_stem_l']}")
    s7 = panel(7, "GoPro mount + M5 thumb screw",
                "<ol><li>Slide a GoPro 3-prong buckle/arm onto the stem's 2 fingers (same mounts as the Pi case).</li>"
                "<li>Push the M5 thumb screw through and tighten <b>finger-tight + ¼ turn</b>. Never pliers.</li>"
                f"<li>The bolt is {f1(G['bolt_above'])} mm above the top, over the centre of mass: the case hangs plumb, lens down; the hinge aims it.</li></ol>",
                fig(meta, 's_mount', [("bolt", "M5 thumb screw", -14, 6, "M5"), ("mount", f"2 fingers, Ø{f1(G['mount_hole_d'])}", 12, 2, "note")],
                    42, pad=(26, 2, 24, 2)),
                f"{sc('M5')} M5 thumb screw, GoPro 3-prong mount")
    s8 = panel(8, "Cable clip and drip loop",
                "<ol><li>Plug the micro-USB in through the USB-end opening, then <b>press RST once</b> (paper clip in the hole marked RST on the vent wall): the hotspot appears ~10 s later.</li>"
                "<li>Lead the cable out ~2 cm, then turn it <b>down</b> and press it into the clip under the opening.</li>"
                "<li>Let it hang in a <b>drip loop</b> (a U well below the case) before it rises to the supply: water drips off the bottom of the U, not into the plug.</li></ol>",
                fig(meta, 's_cable', [("plug", "micro-USB plug", -14, -6, "note"), ("clip", "cable clip", 14, -4, "note"),
                                      ("loop", "drip loop: lowest\npoint below the case", 10, -8, "note")], 38, pad=(24, 2, 38, 2)),
                "micro-USB data cable Ø3–4.5 mm, 5 V ≥ 1 A supply (2 A recommended)",
                ["Keep the vents and the USB end facing sideways or down, never up; not under a mister nozzle."])
    pages.append(("Steps 6–8: stem, mount, cable", s6 + s7 + s8, ""))

    # ---------------- focus ----------------
    focus_fig = fig(meta, 's_focus', [("lens", "lens + focus ring", 14, 6, "note"), ("holder", "square holder:\nhold it still", -14, 6, "note"),
                                       ("capoff", f"cap off: {nA} screws (A)\nout, lift straight off", 10, -8, "note")], 62, pad=(24, 10, 22, 4),
                    caption="Case lens-up, cap lifted off: the stack stays in the body.")
    pf = f"""
<h2>Focusing the lens (manual focus, once per camera)</h2>
<p>The OV2640 focuses by screwing the lens barrel in or out. It usually comes set for 30–50 cm, often with a dot of glue.
Focus at the real working distance (0.3–1 m) with the <b>setup wizard's sharpness meter</b> (step 5 <i>Focus</i>).</p>
<div class="two" style="grid-template-columns: 108mm 1fr; align-items: center">
<div>{focus_fig}</div>
<div>{focus_svg(76)}</div>
</div>
<ol>
<li><b>Prepare:</b> take the case off its mount, power it from USB and press RST once, open the wizard (or the Live tab) on the phone. Put a printed
target (text, or the seedling tray) at the working distance.</li>
<li><b>Open:</b> case <b>lens-up</b> on the bench, take out the {nA} cap screws ({A_lbl}) and lift the cap straight off (the hood is part
of it). The stack stays in the body, resting on the ledges.</li>
<li><b>Free the lens:</b> hold the square holder still. If the barrel is glued, break the glue with a small firm twist using fine pliers
on the knurled ring (gently, it is plastic).</li>
<li><b>Adjust:</b> ⅛-turn steps, watching the sharpness bar; stop where it is highest (the brown mark shows the best so far). From
the factory setting you are usually within half a turn.</li>
<li><b>Lock:</b> a tiny dot of nail varnish or silicone at the thread. <b>No CA</b>: its fumes fog the lens.</li>
<li><b>Close:</b> lower the cap straight back on and refit the {nA} × M3 × {G['screw_cap_l']}. The clip puts the module back in the same place,
so the focus is kept.</li>
</ol>
{warn("Turning the lens while the cap is on is not possible: the barrel sits in the cap's bore. Always focus with the cap off, then re-check the sharpness once it is closed.")}"""
    pages.append(("Focus", pf, ""))

    # ---------------- flashing & first boot ----------------
    icons = flash_seq_icons()
    seq_txt = ["Leave the USB <b>plugged in</b>.",
               "<b>Hold IO0</b>: straightened paper clip straight into the pin hole on the vent wall.",
               "<b>Press RST</b> with a second clip down the angled channel while still holding IO0, then <b>release</b> both: download mode. (Replugging instead only works on boards that start by themselves.)",
               "<b>Upload</b>: <code>pio run -t upload</code>.",
               "<b>Press RST</b> (angled channel): the new firmware runs."]
    seq = "".join(f'<div><span class="n">{i + 1}</span>{icons[i]}{s}</div>' for i, s in enumerate(seq_txt))
    io0_fig = fig(meta, 's_io0', [("io0", f"IO0 pin hole Ø{f1(G['pin_hole_d'])}\n(countersunk ridge)", -14, -10, "note"),
                                  ("cam_rst", f"CAM RST channel\n(angled, {f1(G['rst_len'])} mm deep)", -16, 8, "note"),
                                  ("usb", "micro-USB", 12, -8, "note"), ("sd_slot", "SD end", -10, 8, "note")], 74, pad=(26, 10, 18, 6),
                  caption=f"IO0 / vent wall, {f1(io0_from_end)} mm from the USB-end face.")
    pfl = f"""
<h2>Flashing and reset with the case closed</h2>
<div class="two">
<div>{io0_fig}</div>
<div>
<p>The MB's automatic reset into download mode does not work on these boards, and the MB's <b>RST button does nothing</b> (Tinytronics).
The ESP32-CAM's <b>own RST button</b> (on its back, by the 5V pin, between the boards) is reached through an <b>angled channel</b>
in the vent wall, next to the IO0 hole: push a straightened paper clip all the way down it ({f1(G['rst_len'])} mm) until it clicks.</p>
<p><b>Start-up = plug in, then press RST once.</b> Most of these boards don't start by themselves at power-up (no hotspot, no serial output) until RST is pressed: push a paper clip down the hole marked <b>RST</b> until it clicks; the hotspot appears about 10 s later. Do the same after a power cut, and to restart the camera.</p>
<p>The <b>IO0</b> button on the MB works through its straight pin hole. The pin hole on the opposite (logo) wall presses the MB's RST
and is only kept for MB versions where RST is wired.</p>
</div></div>
<h3>Enter download mode (first flash, or when an update from the phone is not possible)</h3>
<div class="seq">{seq}</div>
<pre>cd lite/firmware
pio run -t upload --upload-port COMx      # COMx = the MB's CH340 port
pio device monitor -p COMx                # 115200 baud, Ctrl+C to quit</pre>
<p class="small">The side-push IO0 button needs a straight push. After the first flash, updates can come from the phone:
Settings → <i>Firmware update</i> with <code>firmware.bin</code>, no paper clip needed.</p>
<h3>First boot and naming</h3>
<ul>
<li><b>Every start:</b> plug in the USB, then press <b>RST</b> once (hole marked RST). The hotspot appears about 10 s later. Do the same after a power cut.</li>
<li>On its first boot each board makes a random <b>hotspot password</b> and prints it <b>once</b> on the serial log. Forgot it? Serial: <code>show setup</code>.</li>
<li><b>Name</b> the camera in the wizard (step 2) or over serial: <code>set id Trellis-LITE2</code>. The hotspot becomes
<b>Trellis-LITE2</b> and the page <b>http://trellis-lite2.local/</b> (always also <b>http://192.168.4.1/</b>). Put the name on a label on the case.</li>
<li><b>Phone setup:</b> join the hotspot, the sign-in page opens the 8-step wizard: clock, name, storage (card test), framing, <b>focus</b>,
exposure &amp; colour, schedule, start. Details: <code>lite/README.md</code> <i>Set up a camera (phone)</i>.</li>
</ul>
{warn("No clock battery: after a power cut, photos carry an estimated time until a phone sets the clock again (open the camera page once).")}"""
    pages.append(("Flashing, reset, first boot", pfl, ""))

    # ---------------- final checks ----------------
    checks = [
        ("Inserts", f"All {nA + 2} flush and square ({A_lbl} under the shoulders; B1, B2 in the bosses); screws thread in by hand first."),
        ("Ribbon", "Camera ribbon latch closed; <code>status</code> / Status page shows <b>OV2640 … ok</b> with the case closed."),
        ("Stack orientation", "micro-USB in the USB opening; IO0 behind the vent-wall pin hole; microSD card at the open SD slot."),
        ("Cap", f"Flush all round; {nA} × M3 × {G['screw_cap_l']} in {A_lbl}, snug. Lens clean, the sunk hood free of strings."),
        ("microSD", "Card mounted (Status page); the slot is clear and faces sideways."),
        ("Flash LED", "Boxed in by the cap's baffle (no hole). Leave <i>Fill light</i> off in Settings: it can't light the plants in this case."),
        ("Stem", f"2 × M3 × {G['screw_stem_l']} in B1, B2, snug; stem sits flat on both bosses."),
        ("Mount", "M5 thumb screw finger-tight + ¼ turn; case hangs plumb, lens down."),
        ("Cable", "In the clip; drip loop lower than the plug; vents and USB end not facing up."),
        ("IO0 / RST", "A paper clip clicks IO0 (straight hole) and the CAM's RST (angled channel next to it): RST restarts the camera."),
        ("Start-up", "Unplug, plug in, press RST once (paper clip in the hole marked RST): the hotspot appears about 10 s later. Do this after every plug-in and power cut."),
        ("Focus + setup", "Sharpness peak found and locked; wizard finished, <i>Start photos</i> pressed; clock set."),
        ("Monthly", "Finger roots: no whitening or cracks. Drip loop still below the plug."),
    ]
    rows = "".join(f'<tr><td class="cb">☐</td><td><b>{a}</b></td><td>{b}</td></tr>' for a, b in checks)
    pchk = f"""<h2>Final checks</h2><table class="checks">{rows}</table>
<div class="two">{warn(f"<b>Camera not found</b> after closing? Unplug, take the cap off ({nA} screws), lift the stack out, reseat the ribbon and latch, test, close again.")}
{warn("<b>Image the wrong way round?</b> Set flip/mirror in the wizard (Framing) or Settings to match how the case hangs.")}</div>
<p class="small">Sources: <code>lite/case/README.md</code> (Parts list, Insert map, Assembly, Focusing, microSD/USB/IO0/reset),
<code>lite/README.md</code> (Build and flash, Serial commands, Set up a camera), <code>lite/firmware/src/main.cpp</code> (<code>set id</code>).</p>"""
    pages.append(("Final checks", pchk, ""))

    # ---------------- cheat sheet ----------------
    def cs_row(k, lbl, where, hole, press, iron, screw, n=2):
        return (f'<tr><td class="ksym">{ic(k, 26)}</td><td><b style="font-size:13pt">{lbl}</b></td>'
                f'<td><b>{n} × {K[k]["name"]}</b><br><span class="small">{K[k]["long"]}</span></td><td>{where}</td>'
                f'<td>{hole}</td><td>{press}</td><td>{iron}</td><td><b>{screw}</b></td></tr>')
    row_a = cs_row('A', A_lbl, 'corner shoulder lobes (A1, A2 SD end; A3, A4 USB end; A1, A3 vent side)', ins, 'body upside down, from below', '230 °C', f'{nA} × M3 × {G["screw_cap_l"]} button head, through the cap from below', nA)
    row_b = cs_row('B', 'B1, B2', 'top bosses (B1 vent side, B2 logo side)', ins, 'body upright, from above', '230 °C', f'2 × M3 × {G["screw_stem_l"]} button head, through the stem from above')
    pcs = f"""<h2 class="cs-h">Screw &amp; insert cheat sheet · Trellis-CAM Lite case</h2>
<p class="small">For <code>lite/case/lite_*.stl</code>. Stainless A2 screws, 2.0 mm hex key. Snug only: everything goes into brass inserts in PETG.</p>
<table class="ins cs">
<tr><th></th><th>Label</th><th>Insert</th><th>Where</th><th>Hole</th><th>Press insert</th><th>Iron</th><th>Screw</th></tr>
{row_a}
{row_b}
<tr><td class="ksym">{ic('M5', 26)}</td><td><b style="font-size:13pt">Mount</b></td><td>no insert</td><td>2 GoPro fingers on the stem</td>
<td>Ø{f1(G['mount_hole_d'])} through</td><td>–</td><td>–</td><td><b>1 × M5 thumb screw</b>, finger-tight + ¼ turn</td></tr>
</table>
<div class="two cs-figs">
{fig(meta, 'map_A', c['maps']['a'], 72, pad=(14, 4, 14, 10))}
{fig(meta, 'map_B', c['maps']['b'], 66, pad=(14, 4, 10, 10))}
</div>
<p class="small" style="text-align:center">Body upside down (A, cap inserts) · body upright (B, stem inserts)</p>
<table class="cs2">
<tr><td><b>Order</b></td><td>coupon → inserts → ribbon + stack + card → <b>test boot</b> → stack into body → cap ({nA} × A) → stem (2 × B) → M5 mount → cable clip + drip loop → focus → wizard</td></tr>
<tr><td><b>Stack</b></td><td>body upside down · MB first, camera side up · micro-USB → USB end · microSD → SD end · IO0 → vent wall</td></tr>
<tr><td><b>Flash</b></td><td>hold IO0 (paper clip, straight hole, vent wall) · press RST (2nd clip, angled channel) · release both · upload · press RST. <b>Start-up and reset = press RST once</b> (hole marked RST)</td></tr>
<tr><td><b>Focus</b></td><td>cap off ({nA} × A) · hold the holder · ⅛ turns, anticlockwise = nearer · peak on the wizard's bar · dot of varnish (no CA) · cap back</td></tr>
<tr><td><b>Name</b></td><td>wizard step 2 or serial <code>set id Trellis-LITE&lt;n&gt;</code> → hotspot Trellis-LITE&lt;n&gt;, http://trellis-lite&lt;n&gt;.local/</td></tr>
<tr><td><b>microSD</b></td><td>open slot in the SD-end wall · push to click in / click out · no door</td></tr>
<tr><td><b>Tools</b></td><td>insert iron (M3 tip) · 2.0 mm hex key · 2 paper clips · hobby knife · fine pliers</td></tr>
</table>
<p class="small">git {E(c['version'])} · {E(c['date'])} · lite/case/assembly_guide/make_lite_guide.py</p>"""
    pages.append(("Cheat sheet", pcs, "cheat"))
    return pages
