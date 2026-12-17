"""Page text and layout for make_light_guide.py (Trellis-CAM Light case).

Every case number comes from ctx["G"] (echoed from trellis_light_case.scad), so a change in the
.scad shows up here on the next build.  Print times, the hardware list and the procedures follow
light/case/README.md and light/README.md.  Callouts: (point, text, dx_mm, dy_mm, kind), kind is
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
    arrow_up = '<path d="M20,16.5 L20,12.5" stroke="#b42318" stroke-width="0.5" marker-end="url(#au)"/>'
    defs = ('<defs><marker id="au" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="4" markerHeight="4" orient="auto">'
            '<path d="M0,0 L10,5 L0,10 z" fill="#b42318"/></marker></defs>')
    laptop = '<rect x="1" y="5" width="7" height="5" fill="#cfe0f2" stroke="#4a6b8c" stroke-width="0.3"/><rect x="0" y="10" width="9" height="1" fill="#4a6b8c"/>'
    return [
        box(defs + case + hole + plug_out),
        box(defs + case + hole + clip + arrow_up + plug_out),
        box(defs + case + hole + clip + plug_in),
        box(defs + case + hole + plug_in + laptop),
        box(defs + case + hole + plug_out.replace("✕", "↻")),
    ]


def md_inline(s, E):
    """**bold** and `code` from the README table cells."""
    import re
    s = E(s)
    s = re.sub(r"See \*(.+?)\* below", r"See <i>\1</i> in light/case/README.md", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<i>\1</i>", s)
    return re.sub(r"`(.+?)`", r"<code>\1</code>", s)


def printed_rows_html(c):
    """BOM rows for the printed parts, from the Print settings table in light/case/README.md."""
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
    for f in stls:                       # STLs without a print row (e.g. the window template)
        what = "Ø15 × 1 mm template for cutting the window" if "window" in f else ""
        out.append(f'<tr><td>–</td><td><code>{E(f)}</code></td><td>{what}</td></tr>')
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
    win = f"Ø{f1(G['win_d'])} × {f1(G['win_t'])} mm"
    pocket = f"Ø{f1(G['win_d'] + 0.4)} × {f1(G['pocket_dp'])}"
    usb_o = f"{f1(G['usb_open'][0])} × {f1(G['usb_open'][1])}"
    io0_from_end = G["ox1"] - G["btn_x"]

    # ---------------- 1 cover ----------------
    stl_list = "".join(f"<code>light/case/{E(s)}</code><br>" for s in c["stls"])
    cover = f"""
<div class="cv-top">{c['logo'](30)}<div><div class="cv-brand">Trellis Tools</div>
<h1>Trellis-CAM Light<br><span>case assembly guide</span></h1></div></div>
<div class="cv-grid">
 <div>{fig(meta, 'cover', [], 84)}</div>
 <div class="cv-info">
  <p class="lead">AI-Thinker <b>ESP32-CAM</b> (OV2640) on an <b>ESP32-CAM-MB</b> micro-USB shield, in the printed bio-style
  case that hangs lens-down over a seedling tray on the same GoPro mounts as the Pi 5 Trellis Cam.</p>
  <table class="kv">
   <tr><th>Print these</th><td>{stl_list}<span class="small">fit test first: <code>light/case/{E(c['coupon'])}</code></span></td></tr>
   <tr><th>Outer size</th><td>{f1(G['outer_l'])} × {f1(G['outer_w_sd'])} × {f1(G['H'])} mm (length × width at the SD-end shoulders × height;
       {f1(G['outer_w_usb'])} mm wide at the USB end) + hood {f1(G['hood_h'])} mm below, stem {f1(G['stem_above'])} mm above</td></tr>
   <tr><th>Fixings</th><td>4 heat-set inserts: {sc('A')} 2 × A (cap), {sc('B')} 2 × B (stem), all ruthex M3 × 5.7 ·
       4 × M3 × 8 button head · {sc('M5')} 1 × M5 thumb screw</td></tr>
   <tr><th>Version</th><td>{E(c['date'])} · git {E(c['version'])}</td></tr>
  </table>
  <div class="cv-toc"><b>Inside</b>
   <ol><li>Parts, tools and the insert &amp; screw key</li><li>Heat-insert map and how to press them</li>
   <li>Fit test with the coupon</li><li>Step-by-step assembly (11 steps)</li><li>Focusing the lens</li>
   <li>Flashing and reset with the case closed, first boot</li><li>Final checks and a screw &amp; insert cheat sheet</li></ol></div>
  <p class="small">All drawings are made from the real print files; numbers are read from <code>trellis_light_case.scad</code>.
  Inserts are drawn in colour by group (real ones are brass). Details: <code>light/case/README.md</code>, <code>light/README.md</code>.</p>
 </div>
</div>
<div class="cv-strip two-up">
 <div>{fig(meta, 'cover_below', [], 54)}<p>lens face: window, calyx hood, leaflet vents, 2 cap screws</p></div>
 <div>{fig(meta, 'cover_x', [], 30)}<p>stem · body · boards · cap + plug · window · hood · SD door</p></div>
</div>"""
    pages.append(("Cover", cover, "cover"))

    # ---------------- 2 parts & tools ----------------
    key_rows = "".join(
        f'<tr><td class="ksym">{ic(k, 30)}</td><td><b style="color:{K[k]["col"]}">{w}</b><br>'
        f'<span class="small">{s}</span></td></tr>'
        for k, w, s in (("A", "A1, A2 · M3 × 5.7 insert · blue circle", "SD-end shoulders of the body, pressed from below → 2 × M3 × 8 through the cap"),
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
<tr><td>1</td><td>ESP32-CAM (AI-Thinker) with OV2640 camera</td><td>firmware: <code>light/firmware</code></td></tr>
<tr><td>1</td><td>ESP32-CAM-MB micro-USB shield</td><td>the ESP32-CAM plugs on top</td></tr>
<tr><td>1</td><td>microSD card 4–32 GB, <b>FAT32</b>, class 10</td><td>exFAT is not supported</td></tr>
<tr><td>1</td><td>micro-USB cable with <b>data</b> lines, Ø3–4.5 mm + 5 V supply, ≥ 1 A (2 A recommended)</td><td>stays plugged in</td></tr>
<tr class="grp"><td colspan="3">Fixings (stainless A2)</td></tr>
<tr><td>2</td><td>{sc('A')} ruthex <b>M3 × 5.7</b> insert (RX-M3x5.7)</td><td>A1, A2: SD-end shoulders</td></tr>
<tr><td>2</td><td>{sc('B')} ruthex <b>M3 × 5.7</b> insert (RX-M3x5.7)</td><td>B1, B2: top bosses</td></tr>
<tr><td>2</td><td><b>M3 × {G['screw_cap_l']}</b> button head (ISO 7380)</td><td>cap → A1, A2, from below</td></tr>
<tr><td>2</td><td><b>M3 × {G['screw_stem_l']}</b> button head (ISO 7380)</td><td>stem → B1, B2, from above</td></tr>
<tr><td>1</td><td>{sc('M5')} <b>M5 GoPro thumb screw</b> (or M5 × 25 + nyloc)</td><td>stem fingers ↔ GoPro 3-prong mount</td></tr>
<tr class="grp"><td colspan="3">Optional</td></tr>
<tr><td>1</td><td>Window disc <b>{win}</b>: acrylic/PMMA, PET or a cover glass</td><td>cap pocket, clamped by the hood</td></tr>
</table>
</div>
<div>
<h2>Insert &amp; screw key</h2>
<p class="small">Used in every drawing. Colour <b>and</b> shape, so it still works printed in black and white.
All four inserts are the same part; the letter tells you where it goes and which way it is pressed.</p>
<table class="key">{key_rows}</table>
<h2>Tools</h2>
<ul class="tools">
<li><b>Soldering iron</b> with an M3 heat-set insert tip, PETG <b>≈ 230 °C</b> (220–245).</li>
<li>A small flat piece of <b>cool steel</b> to press inserts flush.</li>
<li><b>2.0 mm hex key</b> (M3 ISO 7380 button heads); a small PH driver if your screws are Phillips.</li>
<li><b>Straightened paper clip</b> (IO0 pin hole).</li>
<li><b>Scissors or a hobby knife</b> to cut the window disc (trace <code>light_window.stl</code>); also to clean strings from openings.</li>
<li>Tweezers, fine pliers (glued lens), lint-free cloth, calipers (fit check).</li>
<li>PC with PlatformIO (flashing) or just a phone (setup).</li>
</ul>
<div class="first"><h3>Print the fit-test coupon first</h3>
<p><code>test_coupon_light.stl</code>{coupon_time} cuts the critical features out of the real parts: camera clip, cap joint
with both A shoulders, SD slot, USB opening, IO0 pin hole, one B boss, a logo deboss with inlay bits, plus the real hood, door and plug.
Check it (page 5) before the 4-hour case print.</p></div>
{warn("<b>ESD and power:</b> hold boards by their edges. Plug or unplug the camera ribbon only with the USB <b>unplugged</b>.")}
</div></div>"""
    pages.append(("Parts, tools and key", bom, ""))

    # ---------------- 3 insert map ----------------
    a_call = [("A1", "A1", -10, -5, "A"), ("A2", "A2", -10, 5, "A"),
              ("sd_slot", "SD slot (SD end)", 0.5, 16, "note"), ("usb", "USB end", 0.5, 12, "note")]
    b_call = [("B1", "B1", 10, -5, "B"), ("B2", "B2", -10, 6, "B"),
              ("sd_end", "SD end", 0.5, 12, "note"), ("usb", "USB end", -8, -6, "note")]
    c["maps"] = dict(a=a_call, b=b_call)
    ins_table = f"""
<table class="ins">
<tr><th></th><th>Label</th><th>Insert</th><th>Where</th><th>Hole in the print</th><th>Hold the body</th><th>Iron</th><th>Screw later</th></tr>
<tr><td>{ic('A', 18)}</td><td><b>A1, A2</b></td><td>ruthex M3 × 5.7<br><span class="small">RX-M3x5.7, OD ≈ 4.6</span></td>
<td>the two round lobes (shoulders) at the SD end; A1 on the IO0 (vent) side, A2 on the logo side</td><td>{ins} deep, open at the bottom</td>
<td><b>upside down</b> (open bottom up), press straight down</td><td>230 °C</td><td>M3 × {G['screw_cap_l']} through the cap (enters {f1(a_enter)} mm)</td></tr>
<tr><td>{ic('B', 18)}</td><td><b>B1, B2</b></td><td>ruthex M3 × 5.7<br><span class="small">RX-M3x5.7, OD ≈ 4.6</span></td>
<td>the two bosses on the top (Ø8.4 × {f1(G['boss_h'])} mm); B1 on the IO0 side, B2 on the logo side</td><td>{ins} deep, open at the top</td>
<td><b>upright</b> (top up), press straight down</td><td>230 °C</td><td>M3 × {G['screw_stem_l']} through the stem (enters {f1(b_enter)} mm)</td></tr>
</table>"""
    p3 = f"""
<h2>Heat-insert map: where the 4 inserts go</h2>
<p>Do all inserts <b>first</b>, before the boards go near the body. Only the <b>body</b> takes inserts; the cap, hood, stem,
door and plug take none. Nothing is screwed into the boards, and no metal sits near the PCB antenna at the USB end
(nearest added metal {f1(G['ant_min'])} mm away).</p>
<div class="two fig2">
<div><h3>{ic('A', 15)} A1, A2 · body upside down</h3>
{fig(meta, 'map_A', a_call, 72, pad=(14, 4, 4, 10), caption="Body upside down, looking into the open bottom. A = the two shoulder lobes at the SD end.")}</div>
<div><h3>{ic('B', 15)} B1, B2 · body upright</h3>
{fig(meta, 'map_B', b_call, 66, pad=(14, 4, 10, 10), caption="Body upright, top up. B = the two bosses the stem sits on.")}</div>
</div>
{ins_table}
<div class="two">
<div class="mapnote">
<p><b>Read the map like this</b></p>
<p>{ic('A', 14)} <b>A</b> = cap inserts, pressed <b>from below</b> into the shoulders.<br>
{ic('B', 14)} <b>B</b> = stem inserts, pressed <b>from above</b> into the bosses.</p>
<p>Count before you start: <b>2 + 2 = 4</b> inserts, all M3 × 5.7. Hole depth {f1(G['m3_insert_depth'])} = insert length
{f1(G['m3_insert_len'])} + 1 mm, so melted plastic has room.</p>
</div>
<div>
{warn("<b>A holes are blind from below.</b> They open on the underside of the shoulders, not on the top. Don't drill through: the screws come up through the cap.")}
{warn("<b>B bosses are short.</b> The insert hole stops " + f1(G['H'] + G['boss_h'] - G['m3_insert_depth'] - G['z_ceil']) + " mm above the cavity: press slowly, stop at flush, never push deeper.")}
</div></div>
<p class="small">Sizes from <code>trellis_light_case.scad</code> (<code>m3_insert_d</code>, <code>m3_insert_depth</code>, <code>shoulders</code>,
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
{hold('ins_A', [("A1", "A1", -10, -4, "A"), ("A2", "A2", -10, 5, "A")], 70, (14, 2, 6, 2),
      f"{ic('A', 15)} A1, A2 → shoulders, from below",
      "<p>Body <b>upside down</b>, open bottom up, standing on its top. It rocks on the two top bosses: put a scrap block under "
      "the SD end so the shoulders sit level.</p><p>Iron ≈ 230 °C. Set the insert small end down, let it sink under its own "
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
    cp = [("c1", "1 cap: camera clip,\nwindow pocket, posts", -16, -8, "note"), ("c2", "2 body SD end:\nA shoulders + SD slot", -14, 8, "note"),
          ("c3", "3 USB end: IO0 pin\nhole, USB opening", -12, 8, "note"), ("c4", "4 top boss (B)", 0.5, -8, "note"),
          ("c5h", "5 hood", 10, -2, "note"), ("c5d", "door", 8, -6, "note"), ("c5p", "plug", -10, -6, "note"), ("c6", "6 logo deboss", 0.5, 10, "note"), ("c6i", "6 inlay bits", 0.5, -8, "note")]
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
    ]
    mrows = "".join(f"<tr><td>{n}</td><td>{a}</td><td class='small'>{p}</td></tr>" for n, a, p in meas)
    p5 = f"""
<h2>Fit test with the coupon (before the full print)</h2>
<div class="two" style="grid-template-columns: 106mm 1fr">
<div>{fig(meta, 'coupon', cp, 66, pad=(32, 8, 6, 8), caption="test_coupon_light.stl as printed: every piece in its real print orientation.")}</div>
<div>
<h3>Check</h3>
<table class="checks fitchk">
<tr><td class="cb">☐</td><td><b>Camera clip</b> (1)</td><td>the OV2640's square holder drops into the clip without play and sits flat; the lens barrel is free in the bore.</td></tr>
<tr><td class="cb">☐</td><td><b>Board stack</b> (1, 3)</td><td>the CAM's SD-end corners rest on the two posts; the MB edge slides under the ledge on piece 3.</td></tr>
<tr><td class="cb">☐</td><td><b>IO0 click</b> (3)</td><td>hold the MB's IO0 button behind the slot: a straightened paper clip through the Ø{f1(G['pin_hole_d'])} pin hole gives a clear <b>click</b>.</td></tr>
<tr><td class="cb">☐</td><td><b>SD door</b> (2 + door)</td><td>the door pushes into the SD slot with light friction and pulls out by its tab.</td></tr>
<tr><td class="cb">☐</td><td><b>Window + hood</b> (1 + 5)</td><td>the {win} disc drops into the pocket; the hood spigot pushes in snugly and holds it.</td></tr>
<tr><td class="cb">☐</td><td><b>USB plug</b> (3)</td><td>your cable's overmold reaches the receptacle through the {usb_o} mm opening.</td></tr>
<tr><td class="cb">☐</td><td><b>Inserts, screws</b> (2, 4)</td><td>inserts go in straight and flush; 2 × M3 × 8 pull piece 1 tight onto piece 2 (the real cap joint).</td></tr>
<tr><td class="cb">☐</td><td><b>Logo inlay</b> (6)</td><td>the inlay bits drop into the deboss with a visible hairline gap; tight? raise <code>inlay_clearance</code> / <code>inlay_efoot</code>.</td></tr>
</table>
</div></div>
<h3>Doesn't fit? Measure these with calipers, set the parameter, re-export</h3>
<table class="meas"><tr><th></th><th>Measure</th><th>Parameter</th></tr>{mrows}</table>
{warn("<b>The board heights and the MB offset are assumed</b>, not measured (light/case/README.md, <i>Board dimensions</i>). If the cap won't close flush in step 6, item 1 is the usual cause.")}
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
<p>Flash the firmware first if the board is new (page 11, or <code>light/README.md</code> <i>Build and flash</i>; the stack is still open,
so the buttons are easy to reach). Then plug the micro-USB in and check the camera <b>one</b> of two ways:</p>
<div class="two"><div><p><b>Serial</b> (115200 baud): <code>pio device monitor</code>, type <code>status</code>:</p>
<pre>  camera     : OV2640 PID 0x2642 ok
  microSD    : mounted ...</pre></div>
<div><p><b>Phone</b>: join the hotspot <b>Trellis-LIGHT&lt;n&gt;</b> and open <b>http://trellis-light&lt;n&gt;.local/</b>
(or http://192.168.4.1/). The Status page / wizard checklist shows <b>Camera: OV2640</b> and the card.</p></div></div>
{warn("<b>“Camera not found (…) – check the ribbon cable”?</b> Unplug the USB, open the ribbon latch, reseat the ribbon fully and square, close the latch, plug in again. Only close the case once the camera is found.")}
</div></div>""")
    pages.append(("Steps 1–2: boards and test", s1 + s2, ""))

    s3 = panel(3, "Window disc into the cap",
               f"<ol><li>Cut a <b>{win}</b> disc (trace <code>light_window.stl</code>) or use a ready-made one. Clean both sides.</li>"
               f"<li>Hold the cap <b>outer face up</b> and drop the disc into the round pocket ({pocket} mm deep) round the lens bore.</li>"
               "<li>No glue: the hood clamps it in step 7. Keep the cap face up until then.</li></ol>",
               fig(meta, 's_window', [("win", f"window disc\n{win}", 14, -6, "note"), ("pocket", f"pocket {pocket}", 14, 6, "note")],
                   52, pad=(4, 2, 30, 2), caption="Cap outer face up."),
               f"cap, {win} clear disc", ["No window? Skip it: the hood still pushes in, the lens bore stays open."])
    s4 = panel(4, "Flash-LED plug",
               "<ol><li>From the <b>outer face</b>, push the plug's pin up into the small hole under the flash-LED cup until the head sits flat.</li>"
               "<li>Opaque plug = LED blocked (default). The flash LED (GPIO4) is also SD DATA1, so it flickers on every card write.</li>"
               "<li>Want a fill light? Print the plug in clear PETG: it becomes a light pipe, and turn on <i>Fill light</i> in Settings.</li></ol>",
               fig(meta, 's_plug', [("plug", "flash plug", 14, -6, "note"), ("flash_hole", "light-pipe hole\n(under the LED cup)", 14, 6, "note")],
                   52, pad=(4, 2, 30, 2)),
               "cap, <code>light_plug.stl</code>")

    s5 = panel(5, "Board stack into the body",
               "<ol><li>Turn the body <b>upside down</b> (open bottom up).</li>"
               "<li>Hold the stack <b>MB first, camera side up</b> (the lens will look down when the case hangs).</li>"
               "<li>Line it up: <b>micro-USB → USB end</b> (big opening, cable clip), <b>microSD → SD end</b> (SD slot, shoulder lobes), "
               "<b>IO0 button → IO0 wall</b> (leaf vents; the RST button goes to the logo wall).</li>"
               "<li>Lower it in: the side buttons slide down the two wall slots. Push until the MB touches the ledges under the top.</li></ol>",
               fig(meta, 's_stack', [("s_usb", "micro-USB →\nUSB end", 14, -8, "note"), ("usb", "USB opening", 14, 4, "note"),
                                      ("sd_slot", "SD end\n(SD slot)", -14, 0, "note"), ("io0", "IO0 slot\n(vent wall)", 14, -2, "note"),
                                      ("s_lens", "lens UP\n(= down in use)", -14, 2, "note")], 56, pad=(26, 4, 28, 4),
                   caption="Body upside down, stack coming in from above."),
               "body with inserts, board stack from step 1",
               ["Doesn't go in? Check the orientation, never force: a wrong-way stack hits the USB opening and the button slots."])
    s6 = panel(6, f"Cap on · hook first, then 2 × M3 × {G['screw_cap_l']} into A1, A2",
               "<ol><li>Body still upside down. Hold the cap (window up, plug fitted).</li>"
               "<li><b>Hook</b> the cap's tongue into the groove in the <b>USB-end wall</b> (the antenna end).</li>"
               "<li><b>Swing the SD end down</b>: the camera holder drops into the square clip, the posts meet the board.</li>"
               f"<li>Drive 2 × M3 × {G['screw_cap_l']} button heads through the cap into <b>A1, A2</b> with the 2.0 mm hex key. <b>Snug only.</b></li></ol>",
               fig(meta, 's_cap', [("hook", "hook into the\nUSB-end groove", 12, 8, "note"), ("A2s", f"2 × M3 × {G['screw_cap_l']}\n→ A1, A2", -14, -6, "A"),
                                    ("A2", "A2", -12, 6, "A")], 54, pad=(28, 4, 26, 4)),
               f"cap from steps 3–4, {sc('A')} 2 × M3 × {G['screw_cap_l']}, 2.0 mm hex key",
               ["Cap won't close flush? The stack is taller than the model assumes: don't force the screws, see page 5, item 1."])
    pages.append(("Steps 3–5: window, plug, stack", s3 + s4 + s5, ""))

    s7 = panel(7, "Hood",
               "<ol><li>Case still lens-up. Push the calyx hood's spigot into the window pocket, straight, until it seats: it clamps the window.</li>"
               "<li>Friction fit, no glue. A thin ring of silicone (or an O-ring) under the spigot makes it mist-tight.</li></ol>",
               fig(meta, 's_hood', [("hood", "calyx hood", 14, -6, "note"), ("pocket", "window pocket", 14, 6, "note")], 50, pad=(4, 2, 28, 2)),
               "<code>light_hood.stl</code>")
    s8 = panel(8, "SD door",
               "<ol><li>Card already in (step 1)? Push the SD door into the slot in the <b>SD-end wall</b>, tab down, until the head sits flat.</li>"
               "<li>To change the card later: pull the door out by its tab, push the card with a fingernail until it clicks out, refit the door.</li></ol>",
               fig(meta, 's_door', [("door", "SD door\n(pull tab)", -14, -8, "note"), ("sd_slot", "SD slot", 12, -8, "note")], 50, pad=(22, 4, 18, 4)),
               "<code>light_door.stl</code>", ["Pause photos on the Live tab before pulling the card."])
    inl = c["prints"][0].get("Inlay (optional)") or next((v for k, v in c["prints"][0].items() if k.lower().startswith("inlay")), None)
    s8b = ""
    if G.get("branding") in (True, "true") and "light_inlay.stl" in c["stls"]:
        n_pcs = c.get("inlay_pieces")
        pcs = f"{n_pcs} loose pieces" if n_pcs else "loose pieces"
        s8b = panel("+", "Optional: logo inlay (second colour)",
                    f"<ol><li>Print <code>light_inlay.stl</code> in a second colour, visible face down on the bed: {pcs}, "
                    f"{G['branding_depth']:g} mm thick. Its first layer is inset {G['inlay_efoot']:g} mm against elephant foot; every outline "
                    f"is {G['inlay_clearance']:g} mm per side smaller than the {G['branding_depth']:g} mm deep logo pocket.</li>"
                    "<li>Lay the pieces into the deboss on the logo wall with <b>tweezers</b>, visible face out; press them flush.</li>"
                    "<li>Wick in a drop of <b>thin CA</b>; wipe off any excess at once. Test the fit on coupon piece 6 first.</li></ol>",
                    fig(meta, 's_inlay', [("inlay", "inlay pieces", 12, -4, "note"), ("deboss", "logo deboss", 12, 6, "note")], 50, pad=(4, 2, 24, 2)),
                    cls="compact")
    pages.append(("Steps 6–8: cap, hood, SD door", s6 + s7 + s8, ""))

    s9 = panel(9, f"Stem · 2 × M3 × {G['screw_stem_l']} into B1, B2",
               "<ol><li>Turn the case <b>upright</b>.</li>"
               "<li>Set the leaf stem on the top: its two sockets go over the bosses, fingers across the case, the petiole collar (its print foot) toward the SD end.</li>"
               f"<li>Drive 2 × M3 × {G['screw_stem_l']} button heads down through the stem into <b>B1, B2</b>. <b>Snug only.</b></li></ol>",
               fig(meta, 's_stem', [("B2s", f"2 × M3 × {G['screw_stem_l']}", -14, -4, "B"), ("B1", "B1", 12, -2, "B"), ("B2", "B2", -12, 4, "B")],
                   46, pad=(26, 2, 16, 2)),
               f"<code>light_stem.stl</code>, {sc('B')} 2 × M3 × {G['screw_stem_l']}")
    s10 = panel(10, "GoPro mount + M5 thumb screw",
                "<ol><li>Slide a GoPro 3-prong buckle/arm onto the stem's 2 fingers (same mounts as the Pi case).</li>"
                "<li>Push the M5 thumb screw through and tighten <b>finger-tight + ¼ turn</b>. Never pliers.</li>"
                f"<li>The bolt is {f1(G['bolt_above'])} mm above the top, over the centre of mass: the case hangs plumb, lens down; the hinge aims it.</li></ol>",
                fig(meta, 's_mount', [("bolt", "M5 thumb screw", -14, 6, "M5"), ("mount", f"2 fingers, Ø{f1(G['mount_hole_d'])}", 12, 2, "note")],
                    42, pad=(26, 2, 24, 2)),
                f"{sc('M5')} M5 thumb screw, GoPro 3-prong mount")
    s11 = panel(11, "Cable clip and drip loop",
                "<ol><li>Plug the micro-USB in through the USB-end opening.</li>"
                "<li>Lead the cable out ~2 cm, then turn it <b>down</b> and press it into the clip under the opening.</li>"
                "<li>Let it hang in a <b>drip loop</b> (a U well below the case) before it rises to the supply: water drips off the bottom of the U, not into the plug.</li></ol>",
                fig(meta, 's_cable', [("plug", "micro-USB plug", -14, -6, "note"), ("clip", "cable clip", 14, -4, "note"),
                                      ("loop", "drip loop: lowest\npoint below the case", 10, -8, "note")], 38, pad=(24, 2, 38, 2)),
                "micro-USB data cable Ø3–4.5 mm, 5 V ≥ 1 A supply (2 A recommended)",
                ["Keep the vents and the USB end facing sideways or down, never up; not under a mister nozzle."])
    pages.append(("Steps 9–11: stem, mount, cable", s9 + s10 + s11, ""))

    # ---------------- focus ----------------
    focus_fig = fig(meta, 's_focus', [("lens", "lens + focus ring", 14, 6, "note"), ("holder", "square holder:\nhold it still", -14, 6, "note"),
                                       ("capoff", "cap off: 2 screws (A)\nout, lift at the SD end", 10, -8, "note")], 62, pad=(24, 10, 22, 4),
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
<li><b>Prepare:</b> take the case off its mount, power it from USB, open the wizard (or the Live tab) on the phone. Put a printed
target (text, or the seedling tray) at the working distance.</li>
<li><b>Open:</b> case <b>lens-up</b> on the bench, take out the two cap screws (A1, A2), lift the cap at the SD end and unhook it. The
hood and window stay on the cap. The stack stays in the body, resting on the ledges.</li>
<li><b>Free the lens:</b> hold the square holder still. If the barrel is glued, break the glue with a small firm twist using fine pliers
on the knurled ring (gently, it is plastic).</li>
<li><b>Adjust:</b> ⅛-turn steps, watching the sharpness bar; stop where it is highest (the brown mark shows the best so far). From
the factory setting you are usually within half a turn.</li>
<li><b>Lock:</b> a tiny dot of nail varnish or silicone at the thread. <b>No CA</b>: its fumes fog the lens.</li>
<li><b>Close:</b> hook the cap in at the USB end, swing it shut, refit the 2 × M3 × {G['screw_cap_l']}. The clip puts the module back in the same place,
so the focus is kept; the flat window doesn't shift it.</li>
</ol>
{warn("Turning the lens while the cap is on is not possible: the barrel sits in the cap's bore. Always focus with the cap off, then re-check the sharpness once it is closed.")}"""
    pages.append(("Focus", pf, ""))

    # ---------------- flashing & first boot ----------------
    icons = flash_seq_icons()
    seq_txt = ["<b>Unplug</b> the USB cable.",
               "<b>Hold IO0</b>: straightened paper clip straight into the pin hole on the vent wall.",
               "<b>Plug the USB in</b> while still holding, then <b>release</b>: download mode.",
               "<b>Upload</b>: <code>pio run -t upload</code>.",
               "<b>Unplug and replug</b> the USB: the new firmware runs."]
    seq = "".join(f'<div><span class="n">{i + 1}</span>{icons[i]}{s}</div>' for i, s in enumerate(seq_txt))
    io0_fig = fig(meta, 's_io0', [("io0", f"IO0 pin hole Ø{f1(G['pin_hole_d'])}\n(countersunk ridge)", -14, -10, "note"),
                                  ("usb", "micro-USB", 12, -8, "note"), ("sd_slot", "SD end", -10, 8, "note")], 74, pad=(26, 10, 18, 6),
                  caption=f"IO0 / vent wall, {f1(io0_from_end)} mm from the USB-end face.")
    pfl = f"""
<h2>Flashing and reset with the case closed</h2>
<div class="two">
<div>{io0_fig}</div>
<div>
<p>The MB's automatic reset into download mode does not work on these boards, and the MB's <b>RST button does nothing</b> (Tinytronics).
The ESP32-CAM's own RST button is between the boards, facing the MB: it can't be reached from outside.</p>
<p><b>Reset = unplug the USB for a second, plug it back in.</b></p>
<p>The <b>IO0</b> button on the MB does work, through the pin hole. The pin hole on the opposite (logo) wall presses the MB's RST
and is only kept for MB versions where RST is wired.</p>
</div></div>
<h3>Enter download mode (first flash, or when an update from the phone is not possible)</h3>
<div class="seq">{seq}</div>
<pre>cd light/firmware
pio run -t upload --upload-port COMx      # COMx = the MB's CH340 port
pio device monitor -p COMx                # 115200 baud, Ctrl+C to quit</pre>
<p class="small">The side-push IO0 button needs a straight push. After the first flash, updates can come from the phone:
Settings → <i>Firmware update</i> with <code>firmware.bin</code>, no paper clip needed.</p>
<h3>First boot and naming</h3>
<ul>
<li>On its first boot each board makes a random <b>hotspot password</b> and prints it <b>once</b> on the serial log. Forgot it? Serial: <code>show setup</code>.</li>
<li><b>Name</b> the camera in the wizard (step 2) or over serial: <code>set id Trellis-LIGHT2</code>. The hotspot becomes
<b>Trellis-LIGHT2</b> and the page <b>http://trellis-light2.local/</b> (always also <b>http://192.168.4.1/</b>). Put the name on a label on the case.</li>
<li><b>Phone setup:</b> join the hotspot, the sign-in page opens the 8-step wizard: clock, name, storage (card test), framing, <b>focus</b>,
exposure &amp; colour, schedule, start. Details: <code>light/README.md</code> <i>Set up a camera (phone)</i>.</li>
</ul>
{warn("No clock battery: after a power cut, photos carry an estimated time until a phone sets the clock again (open the camera page once).")}"""
    pages.append(("Flashing, reset, first boot", pfl, ""))

    # ---------------- final checks ----------------
    checks = [
        ("Inserts", "All 4 flush and square (A1, A2 under the shoulders; B1, B2 in the bosses); screws thread in by hand first."),
        ("Ribbon", "Camera ribbon latch closed; <code>status</code> / Status page shows <b>OV2640 … ok</b> with the case closed."),
        ("Stack orientation", "micro-USB in the USB opening; IO0 behind the vent-wall pin hole; microSD at the SD door."),
        ("Cap", f"Hooked at the USB end, flush all round; 2 × M3 × {G['screw_cap_l']} in A1, A2, snug."),
        ("Window / hood", "Window clean, no fingerprints; hood seated straight, holds the window (no rattle)."),
        ("Flash plug", "Head flat on the cap face; flash LED blocked (or clear light pipe on purpose)."),
        ("SD door", "Card mounted (Status page), door pushed home."),
        ("Stem", f"2 × M3 × {G['screw_stem_l']} in B1, B2, snug; stem sits flat on both bosses."),
        ("Mount", "M5 thumb screw finger-tight + ¼ turn; case hangs plumb, lens down."),
        ("Cable", "In the clip; drip loop lower than the plug; vents and USB end not facing up."),
        ("IO0 pin hole", "A paper clip clicks IO0 (test only when you need to flash)."),
        ("Focus + setup", "Sharpness peak found and locked; wizard finished, <i>Start photos</i> pressed; clock set."),
        ("Monthly", "Finger roots: no whitening or cracks. Drip loop still below the plug."),
    ]
    rows = "".join(f'<tr><td class="cb">☐</td><td><b>{a}</b></td><td>{b}</td></tr>' for a, b in checks)
    pchk = s8b + f"""<h2>Final checks</h2><table class="checks">{rows}</table>
<div class="two">{warn("<b>Camera not found</b> after closing? Unplug, take the cap off (2 screws), lift the stack out, reseat the ribbon and latch, test, close again.")}
{warn("<b>Image the wrong way round?</b> Set flip/mirror in the wizard (Framing) or Settings to match how the case hangs.")}</div>
<p class="small">Sources: <code>light/case/README.md</code> (Parts list, Insert map, Assembly, Focusing, microSD/USB/IO0/reset),
<code>light/README.md</code> (Build and flash, Serial commands, Set up a camera), <code>light/firmware/src/main.cpp</code> (<code>set id</code>).</p>"""
    pages.append(("Logo inlay, final checks" if s8b else "Final checks", pchk, ""))

    # ---------------- cheat sheet ----------------
    def cs_row(k, lbl, where, hole, press, iron, screw):
        return (f'<tr><td class="ksym">{ic(k, 26)}</td><td><b style="font-size:13pt">{lbl}</b></td>'
                f'<td><b>2 × {K[k]["name"]}</b><br><span class="small">{K[k]["long"]}</span></td><td>{where}</td>'
                f'<td>{hole}</td><td>{press}</td><td>{iron}</td><td><b>{screw}</b></td></tr>')
    row_a = cs_row('A', 'A1, A2', 'SD-end shoulder lobes (A1 vent side, A2 logo side)', ins, 'body upside down, from below', '230 °C', f'2 × M3 × {G["screw_cap_l"]} button head, through the cap from below')
    row_b = cs_row('B', 'B1, B2', 'top bosses (B1 vent side, B2 logo side)', ins, 'body upright, from above', '230 °C', f'2 × M3 × {G["screw_stem_l"]} button head, through the stem from above')
    pcs = f"""<h2 class="cs-h">Screw &amp; insert cheat sheet · Trellis-CAM Light case</h2>
<p class="small">For <code>light/case/light_*.stl</code>. Stainless A2 screws, 2.0 mm hex key. Snug only: everything goes into brass inserts in PETG.</p>
<table class="ins cs">
<tr><th></th><th>Label</th><th>Insert</th><th>Where</th><th>Hole</th><th>Press insert</th><th>Iron</th><th>Screw</th></tr>
{row_a}
{row_b}
<tr><td class="ksym">{ic('M5', 26)}</td><td><b style="font-size:13pt">Mount</b></td><td>no insert</td><td>2 GoPro fingers on the stem</td>
<td>Ø{f1(G['mount_hole_d'])} through</td><td>–</td><td>–</td><td><b>1 × M5 thumb screw</b>, finger-tight + ¼ turn</td></tr>
</table>
<div class="two cs-figs">
{fig(meta, 'map_A', c['maps']['a'], 72, pad=(14, 4, 4, 10))}
{fig(meta, 'map_B', c['maps']['b'], 66, pad=(14, 4, 10, 10))}
</div>
<p class="small" style="text-align:center">Body upside down (A, cap inserts) · body upright (B, stem inserts)</p>
<table class="cs2">
<tr><td><b>Order</b></td><td>coupon → inserts → ribbon + stack + card → <b>test boot</b> → window → plug → stack into body → cap (hook, 2 × A) → hood → SD door → stem (2 × B) → M5 mount → cable clip + drip loop → focus → wizard</td></tr>
<tr><td><b>Stack</b></td><td>body upside down · MB first, camera side up · micro-USB → USB end · microSD → SD end · IO0 → vent wall</td></tr>
<tr><td><b>Flash</b></td><td>unplug · hold IO0 (paper clip, vent wall) · plug in · release · upload · replug. <b>Reset = replug</b> (no reset pin hole that works)</td></tr>
<tr><td><b>Focus</b></td><td>cap off (2 × A) · hold the holder · ⅛ turns, anticlockwise = nearer · peak on the wizard's bar · dot of varnish (no CA) · cap back</td></tr>
<tr><td><b>Name</b></td><td>wizard step 2 or serial <code>set id Trellis-LIGHT&lt;n&gt;</code> → hotspot Trellis-LIGHT&lt;n&gt;, http://trellis-light&lt;n&gt;.local/</td></tr>
<tr><td><b>Tools</b></td><td>insert iron (M3 tip) · 2.0 mm hex key · paper clip · scissors/knife · fine pliers</td></tr>
</table>
<p class="small">git {E(c['version'])} · {E(c['date'])} · light/case/assembly_guide/make_light_guide.py</p>"""
    pages.append(("Cheat sheet", pcs, "cheat"))
    return pages
