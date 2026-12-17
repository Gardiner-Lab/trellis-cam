"""Page text and layout for make_assembly_pdf.py.

Every number comes from ctx["G"] (echoed from trellis_case.scad for the chosen variant) or from
the hardware list in hardware/case/README.md (screw lengths, insert part numbers), so a change in
the .scad shows up here on the next build.  Callouts: (point, text, dx_mm, dy_mm, kind), kind is
an insert key ("M2", "M25", "M3") or "note".
"""
from __future__ import annotations

import math

INK = "#2b2620"
MUTED = "#6f665c"
GOLD = "#c9a227"
RIB = "#e8902a"


# ---------------------------------------------------------------------------
#  SVG diagrams (drawn in mm)
# ---------------------------------------------------------------------------
def svg_open(w, h, width_mm, extra=""):
    return (f'<svg class="dia" viewBox="0 0 {w} {h}" style="width:{width_mm}mm" '
            f'xmlns="http://www.w3.org/2000/svg" font-family="Segoe UI, Arial, sans-serif" {extra}>'
            '<defs><pattern id="hatch" width="1.6" height="1.6" patternUnits="userSpaceOnUse" '
            'patternTransform="rotate(45)"><rect width="1.6" height="1.6" fill="#e9e4dc"/>'
            '<line x1="0" y1="0" x2="0" y2="1.6" stroke="#a39a8e" stroke-width="0.35"/></pattern>'
            '<marker id="ah" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto">'
            '<path d="M0,0 L10,5 L0,10 z" fill="#b42318"/></marker>'
            '<marker id="ahk" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto">'
            f'<path d="M0,0 L10,5 L0,10 z" fill="{INK}"/></marker></defs>')


def t(x, y, s, size=2.6, anchor="start", weight="normal", fill=INK, extra=""):
    from html import escape
    return (f'<text x="{x:.2f}" y="{y:.2f}" font-size="{size}" text-anchor="{anchor}" font-weight="{weight}" '
            f'fill="{fill}" {extra}>{escape(s)}</text>')


def insert_section_svg(width_mm=150):
    """Side cross-section of a boss with the insert: set, press, flush -- and three mistakes."""
    out = [svg_open(178, 70, width_mm), '<g transform="translate(0,7)">']

    def boss(x0, label, insert_y, tilt=0, ok=True, iron=False, note=""):
        # boss in section: two hatched walls around a Ø4 hole, 6.7 deep; surface at y=20
        sy = 20
        out.append(f'<rect x="{x0}" y="{sy}" width="9" height="22" fill="url(#hatch)" stroke="#7d7468" stroke-width="0.3"/>')
        out.append(f'<rect x="{x0 + 13}" y="{sy}" width="9" height="22" fill="url(#hatch)" stroke="#7d7468" stroke-width="0.3"/>')
        out.append(f'<rect x="{x0 + 9}" y="{sy + 6.7}" width="4" height="{22 - 6.7}" fill="url(#hatch)" stroke="#7d7468" stroke-width="0.3"/>')
        # insert: 4.6 OD x 5.7, knurls
        cx = x0 + 11
        g = f'<g transform="rotate({tilt} {cx} {insert_y + 2.85})">'
        g += f'<rect x="{cx - 2.3}" y="{insert_y}" width="4.6" height="5.7" fill="{GOLD}" stroke="#7a5d00" stroke-width="0.3"/>'
        for k in (1.3, 3.6):
            g += f'<rect x="{cx - 2.6}" y="{insert_y + k}" width="5.2" height="0.9" fill="{GOLD}" stroke="#7a5d00" stroke-width="0.25"/>'
        g += f'<rect x="{cx - 1.1}" y="{insert_y - 0.01}" width="2.2" height="5.72" fill="#fff8dc" stroke="none"/>'
        g += "</g>"
        out.append(g)
        if iron:
            out.append(f'<path d="M{cx - 3},{insert_y - 13} L{cx + 3},{insert_y - 13} L{cx + 1.6},{insert_y - 1} '
                       f'L{cx - 1.6},{insert_y - 1} Z" fill="#9aa0a6" stroke="#555" stroke-width="0.3"/>')
            out.append(f'<line x1="{cx + 6}" y1="{insert_y - 12}" x2="{cx + 6}" y2="{insert_y - 3}" stroke="#b42318" '
                       f'stroke-width="0.6" marker-end="url(#ah)"/>')
        out.append(f'<line x1="{x0 - 2}" y1="{sy}" x2="{x0 + 24}" y2="{sy}" stroke="{"#2b8040" if ok else "#b42318"}" '
                   f'stroke-width="0.35" stroke-dasharray="1 0.8"/>')
        out.append(t(x0 + 11, 49, label, 2.7, "middle", "bold", "#2b8040" if ok else "#b42318"))
        if note:
            for i, line in enumerate(note.split("\n")):
                out.append(t(x0 + 11, 53 + i * 3.1, line, 2.3, "middle", fill=MUTED))

    boss(2, "1  Set it on", 14.3, note="small end down,\nstraight on the hole")
    boss(31, "2  Heat & press", 17, iron=True, note="light pressure, 3-5 s,\nstraight down, no rocking")
    boss(60, "3  Flush, stop", 20, ok=True, note="top level with the surface;\npress flat with cool steel")
    # mistakes
    boss(98, "✗ Tilted", 19.5, tilt=12, ok=False, note="reheat, straighten\nwhile hot")
    boss(126, "✗ Too deep", 23.5, ok=False, note="iron too hot or\npushed too far")
    boss(154, "✗ Proud", 17.4, ok=False, note="press flush with\ncool steel")
    out.append(t(0.5, 19.2, "surface", 2.0, fill="#2b8040"))
    out.append('<line x1="93" y1="4" x2="93" y2="60" stroke="#d8d1c6" stroke-width="0.3"/>')
    out.append("</g>")
    out.append(t(2, 4, "Insert cross-section (all three sizes work the same way; the hole is 1 mm deeper than the insert)",
                 2.8, weight="bold"))
    out.append("</svg>")
    return "".join(out)


def cable_check_svg(width_mm=84):
    out = [svg_open(84, 40, width_mm)]
    # flat ribbon: 22-pin end narrow (left), 15-pin end wide (right)
    out.append(f'<path d="M6,15 L20,15 L26,12 L74,12 L74,28 L26,28 L20,25 L6,25 Z" fill="{RIB}" stroke="#a65d10" stroke-width="0.3"/>')
    out.append(f'<rect x="6" y="15.6" width="4" height="8.8" fill="{GOLD}"/>')
    for k in range(9):
        out.append(f'<line x1="6" y1="{16.2 + k}" x2="10" y2="{16.2 + k}" stroke="#7a5d00" stroke-width="0.25"/>')
    out.append(f'<rect x="69" y="12.6" width="5" height="14.8" fill="{GOLD}"/>')
    for k in range(14):
        out.append(f'<line x1="69" y1="{13.2 + k}" x2="74" y2="{13.2 + k}" stroke="#7a5d00" stroke-width="0.3"/>')
    out.append(t(8, 9, "22-pin end (narrow)", 2.5, "start", "bold"))
    out.append(t(8, 31.5, "→ Pi 5", 2.4, fill=MUTED))
    out.append(t(76, 9, "15-pin end (wide)", 2.5, "end", "bold"))
    out.append(t(76, 31.5, "→ camera", 2.4, "end", fill=MUTED))
    out.append(t(42, 37.5, "Lay it flat: both gold contact strips face UP (same side).", 2.4, "middle"))
    out.append(t(42, 21, "200 mm", 2.4, "middle", fill="#5a3206"))
    out.append("</svg>")
    return "".join(out)


def pi_conn_svg(width_mm=84):
    """Side view of the Pi CAM/DISP connector with the ribbon going in."""
    out = [svg_open(84, 44, width_mm)]
    out.append('<rect x="4" y="30" width="76" height="3" fill="#1f7a3a"/>')  # PCB
    out.append(t(6, 38, "Pi 5 board (component side up)", 2.3, fill=MUTED))
    out.append('<rect x="34" y="22" width="12" height="8" fill="#d9c08f" stroke="#8a7650" stroke-width="0.3"/>')  # connector
    # flap (opened)
    out.append('<path d="M34,22 L28,13 L30,12 L35.5,21 Z" fill="#333"/>')
    out.append(t(27, 10, "black flap (lift it)", 2.3, "end"))
    # ribbon going in from top, contacts on the side away from the flap
    out.append(f'<rect x="39" y="3" width="1.2" height="25" fill="{RIB}"/>')
    out.append(f'<rect x="40.2" y="18" width="0.7" height="10" fill="{GOLD}"/>')
    out.append(f'<line x1="44" y1="18" x2="56" y2="18" stroke="{INK}" stroke-width="0.3"/>')
    out.append(t(57, 17, "gold contacts face", 2.4, weight="bold"))
    out.append(t(57, 20.2, "AWAY from the flap", 2.4, weight="bold"))
    out.append(f'<line x1="39.6" y1="1" x2="39.6" y2="6" stroke="#b42318" stroke-width="0.6" marker-end="url(#ah)"/>')
    out.append(t(43, 6, "push in square, close flap, tug gently", 2.3))
    out.append("</svg>")
    return "".join(out)


def cam_conn_svg(width_mm=84):
    """Side view of the camera as mounted: connector at the BOTTOM, ribbon entering from below."""
    out = [svg_open(84, 46, width_mm), '<g transform="translate(14,0)">']
    out.append('<rect x="30" y="4" width="3" height="32" fill="#2c4fa8"/>')   # camera PCB, side view
    out.append(t(36, 7, "camera PCB", 2.3, fill=MUTED))
    out.append('<rect x="21" y="28" width="9" height="6" fill="#d9c08f" stroke="#8a7650" stroke-width="0.3"/>')  # connector
    out.append('<rect x="33" y="13" width="5" height="9" fill="#333"/>')  # lens housing
    out.append('<rect x="38" y="15" width="4" height="5" fill="#111"/>')
    out.append(t(44, 18.5, "lens → front", 2.3))
    out.append(f'<rect x="25.2" y="28.5" width="1.2" height="17.5" fill="{RIB}"/>')
    out.append(f'<rect x="26.4" y="28.5" width="0.7" height="5" fill="{GOLD}"/>')
    out.append(t(19, 13, "15-pin end: gold", 2.4, "end", "bold"))
    out.append(t(19, 16.2, "contacts TOWARD", 2.4, "end", "bold"))
    out.append(t(19, 19.4, "the camera PCB", 2.4, "end", "bold"))
    out.append(f'<line x1="20" y1="20" x2="26.6" y2="30" stroke="{INK}" stroke-width="0.3"/>')
    out.append(t(36, 40, "latch at the BOTTOM: connector", 2.2, fill=MUTED))
    out.append(t(36, 43, "edge DOWN, cable from below", 2.2, fill=MUTED))
    out.append("</g></svg>")
    return "".join(out)


def zfold_svg(G, width_mm=92):
    """The 200 mm Z-fold seen from the USB-C side (front/lens on the LEFT, as you see the real case
    from that side), to scale from the .scad numbers."""
    OL, H = G["OL"], G["H"]
    L, m = 34.0, 4.0                      # label column (left), margin
    W, Hh = L + OL + m + 8, H + 2 * m + 4
    X = lambda x: L + (OL - x)
    Y = lambda z: H + m - z
    o = [svg_open(W, Hh, width_mm)]
    wall, top_t, fl, fi = G["wall"], 2.0, G["floor_t"], G["front_in"]
    shell = "#d9d4cc"
    lid = "#b9cfe0"
    o.append(f'<rect x="{X(wall)}" y="{Y(H)}" width="{wall}" height="{H}" fill="{lid}"/>')           # back wall
    o.append(f'<rect x="{X(OL)}" y="{Y(H)}" width="{OL}" height="{top_t}" fill="{lid}"/>')           # top
    o.append(f'<rect x="{X(OL)}" y="{Y(fl)}" width="{OL - wall}" height="{fl}" fill="{shell}"/>')    # floor
    o.append(f'<rect x="{X(OL)}" y="{Y(G["ceil_z"] - 0.25)}" width="{OL - fi}" height="{G["ceil_z"] - 0.25}" fill="{shell}"/>')
    pz0, pz1 = G["pi_z0"], G["pi_z0"] + 85
    o.append(f'<rect x="{X(G["pcb_front"])}" y="{Y(pz1)}" width="1.6" height="85" fill="#1f7a3a"/>')
    o.append(f'<rect x="{X(G["pcb_front"] + G["hs_h"])}" y="{Y(pz0 + 46)}" width="{G["hs_h"]}" height="40" fill="none" '
             f'stroke="#7d93ad" stroke-width="0.35" stroke-dasharray="1.2 0.8"/>')
    o.append(f'<rect x="{X(G["pcb_front"] + 4.1)}" y="{Y(G["z_conn"] + 1.5)}" width="4.1" height="3" fill="#d9c08f"/>')
    o.append(f'<rect x="{X(G["cam_xf"])}" y="{Y(G["cam_zt"])}" width="1.12" height="{G["cam_zt"] - G["cam_zb"]}" fill="#2c4fa8"/>')
    o.append(f'<rect x="{X(G["cam_xb"])}" y="{Y(G["cam_zb"] + 5.7)}" width="3.2" height="5.7" fill="#d9c08f"/>')
    o.append(f'<rect x="{X(G["cam_xf"] + 4)}" y="{Y(G["lens_z"] + 5.4)}" width="4" height="10.8" fill="#444"/>')
    r1, r2, r3 = G["x_run1"], G["x_run2"], G["x_run3"]
    zb, zt, zc, cr = G["fold_zb"], G["fold_zt"], G["z_conn"], G["cable_r"]
    rc = G["fold_r"] + 0.15
    x1 = r1 - cr                          # end of the straight run out of the Pi connector
    d = (f'M{X(G["mipi_top"] - 3)},{Y(zc)} L{X(x1)},{Y(zc)} '
         f'A{cr},{cr} 0 0 1 {X(r1)},{Y(zc + cr)} L{X(r1)},{Y(zt)} '
         f'A{rc},{rc} 0 0 0 {X(r2)},{Y(zt)} L{X(r2)},{Y(zb)} '
         f'A{rc},{rc} 0 0 1 {X(r3)},{Y(zb)} L{X(r3)},{Y(G["cam_zb"] + 3)}')
    o.append(f'<path d="{d}" fill="none" stroke="{RIB}" stroke-width="1.1" stroke-linejoin="round"/>')
    for cx, cz in ((r1 + rc, zt), (r2 + rc, zb)):
        o.append(f'<circle cx="{X(cx)}" cy="{Y(cz)}" r="3" fill="none" stroke="#8b5a2b" stroke-width="0.45" stroke-dasharray="0.9 0.6"/>')

    def badge(x, z, n):
        o.append(f'<circle cx="{X(x)}" cy="{Y(z)}" r="2.6" fill="#2b8040"/>')
        o.append(t(X(x), Y(z) + 0.95, str(n), 2.7, "middle", "bold", "white"))
    badge(r3 + 3.8, (zb + G["cam_zb"]) / 2, 1)          # run 3 (down from the camera)
    badge(r2 + rc, zb + 7.5, 2)                          # bottom fold
    badge(r2 + rc, (zb + G["cam_zb"]) / 2 + 12, 3)       # run 2 (up)
    badge(r1 + rc, zt - 7.0, 4)                          # top fold
    badge(r1 + rc, (zc + cr + zt) / 2 - 6, 5)            # run 1 (down to the Pi)

    def lab(x, z, s, zl=None):
        zl = z if zl is None else zl
        o.append(f'<line x1="{X(x)}" y1="{Y(z)}" x2="{L - 1}" y2="{Y(zl)}" stroke="{MUTED}" stroke-width="0.22"/>')
        for i, line in enumerate(s.split("\n")):
            o.append(t(L - 1.6, Y(zl) - 0.6 + i * 2.7, line, 2.3, "end"))
    lab(r1 + rc, zt + 3, "Ø6 former\n(top fold)", zt + 1)
    lab(G["cam_xb"] - 1.6, G["cam_zb"] + 2, "camera,\nconnector DOWN", G["cam_zb"] - 4)
    lab(G["cam_xf"] + 6, G["lens_z"], "lens", G["lens_z"] - 2)
    lab(r2 + rc, zb - 3, "Ø6 former\n(bottom fold)", 12)
    o.append(t(X(G["pcb_back"]) + 2.2, Y(pz1) + 0.5, "Pi 5", 2.4, "start", "bold"))
    o.append(t(X(G["pcb_front"]) - 0.4, Y(zc) - 2.6, "CAM/DISP", 1.9, "end"))
    o.append(t(X(G["pcb_front"] + G["hs_h"]) + 0.6, Y(pz0 + 9), "heatsink", 1.9, fill="#5b6f88"))
    o.append(t(X(OL / 2), Y(-3.2), "front (lens)  ←   seen from the USB-C side   →  back", 2.2, "middle", fill=MUTED))
    yy = Y(zb + 18)
    o.append(f'<line x1="{X(r2)}" y1="{yy}" x2="{X(r3)}" y2="{yy}" stroke="{INK}" stroke-width="0.25"/>')
    o.append(t(X((r2 + r3) / 2), yy - 1, f"{r3 - r2:.1f}", 2.0, "middle"))
    o.append("</svg>")
    return "".join(o)


# ---------------------------------------------------------------------------
#  pages
# ---------------------------------------------------------------------------
def build_pages(c):
    G, K, fig, warn, f1, E = c["G"], c["KEY"], c["figure"], c["warn"], c["f1"], c["E"]
    ic = c["sym_icon"]
    M2, M25, M3 = K["M2"], K["M25"], K["M3"]
    sc = lambda k: f'<span class="kc" style="color:{K[k]["col"]}">{ic(k, 13)}</span>'
    pages = []
    c["insert_svg"] = insert_section_svg()

    # ---------------- 1 cover ----------------
    cover = f"""
<div class="cv-top">{c['logo'](30)}<div><div class="cv-brand">Trellis Tools</div>
<h1>Trellis Cam<br><span>case assembly guide</span></h1></div></div>
<div class="cv-grid">
 <div>{fig(c['meta'], 'cover', [], 92)}</div>
 <div class="cv-info">
  <p class="lead">Raspberry Pi 5 + Camera Module 3 <b>Wide</b> in the printed <b>bio-style</b> case,
  with the 200 mm camera cable folded inside and the USB-stick opening in the lid.</p>
  <table class="kv">
   <tr><th>Print these</th><td><code>hardware/case/{E(c['body_stl'])}</code><br><code>hardware/case/{E(c['lid_stl'])}</code></td></tr>
   <tr><th>Variant</th><td><code>style="bio"</code>, <code>cam_variant="wide"</code>, <code>cable="fold"</code>, <code>cable_len=200</code>,
       <code>usb_a_cutout=true</code>, <code>branding_face="side"</code>, back GoPro mount</td></tr>
   <tr><th>Outer size</th><td>≈ {f1(G['OL'] + G['back_off'])} × {f1(G['OW'] + 2 * G['back_off'])} × {f1(G['H'])} mm
       (depth × width × height) + back mount</td></tr>
   <tr><th>Inserts</th><td>11 heat-set inserts: {sc('M2')} 4 × M2, {sc('M25')} 4 × M2.5, {sc('M3')} 3 × M3</td></tr>
   <tr><th>Version</th><td>{E(c['date'])} · git {E(c['version'])}</td></tr>
  </table>
  <div class="cv-toc"><b>Inside</b>
   <ol><li>Parts, tools and the insert &amp; screw key</li><li>Heat-insert map (which insert goes where)</li>
   <li>Step-by-step assembly (12 steps)</li><li>Final checks</li><li>Screw &amp; insert cheat sheet (last page, print it on its own)</li></ol></div>
  <p class="small">All drawings are made from the real case model (<code>trellis_case.scad</code>); numbers are read from it.
  Inserts are drawn in colour by size (real ones are brass). Full details: <code>hardware/case/README.md</code>, <code>docs/BUILD.md</code>.</p>
 </div>
</div>
<div class="cv-strip">
 <div>{fig(c['meta'], 's_usb', [], 40)}<p>USB stick in the lid top</p></div>
 <div>{fig(c['meta'], 's_bottom', [], 48)}<p>microSD, button and LED in the floor</p></div>
 <div>{fig(c['meta'], 's_mount', [], 40)}<p>GoPro fingers on the back</p></div>
</div>"""
    pages.append(("Cover", cover, "cover"))

    # ---------------- 2 parts & tools ----------------
    key_rows = "".join(
        f'<tr><td class="ksym">{ic(k, 30)}</td><td><b style="color:{K[k]["col"]}">{K[k]["letter"]} · {K[k]["name"]} insert</b><br>'
        f'<span class="small">{w}</span></td><td>{s}</td></tr>'
        for k, w, s in (("M2", "camera bosses (body) · blue circle", "M2 × 5 pan/cheese head ×4"),
                        ("M25", "Pi standoffs (lid back wall) · orange square", "M2.5 × 6 pan head ×4"),
                        ("M3", "lid screw blocks · green triangle", "M3 × 8 button head ×3")))
    bom = f"""
<div class="two">
<div>
<h2>Bill of materials</h2>
<table class="bom">
<tr><th>Qty</th><th>Part</th><th>Goes where</th></tr>
<tr class="grp"><td colspan="3">Printed (PETG)</td></tr>
<tr><td>1</td><td><b>Body</b> <code>{E(c['body_stl'])}</code></td><td>floor + front wall, camera bosses, cable cage</td></tr>
<tr><td>1</td><td><b>Lid</b> <code>{E(c['lid_stl'])}</code></td><td>top, back, sides, Pi standoffs, GoPro fingers</td></tr>
<tr class="grp"><td colspan="3">Electronics</td></tr>
<tr><td>1</td><td>Raspberry Pi 5 (1 GB)</td><td>lid back wall</td></tr>
<tr><td>1</td><td>Camera Module 3 <b>Wide</b></td><td>body front wall</td></tr>
<tr><td>1</td><td>Camera cable Standard–Mini, <b>200 mm</b> (22-pin → 15-pin)</td><td>Z-fold in the cage</td></tr>
<tr><td>1</td><td>Heatsink 17 × 12 × 5 mm with thermal pad (≤ {f1(G['hs_h'])} mm tall)</td><td>on the Pi's SoC</td></tr>
<tr><td>1</td><td><i>opt.</i> RTC battery (official, ML-2020 rechargeable)</td><td>ring on the USB-C wall → J5</td></tr>
<tr><td>1</td><td>microSD card (flashed) · low-profile USB stick (e.g. SanDisk Ultra Fit)</td><td>floor slot · lid-top opening</td></tr>
<tr><td>1</td><td>Raspberry Pi 15 W USB-C power supply</td><td>side cutout</td></tr>
<tr class="grp"><td colspan="3">Fixings (stainless A2)</td></tr>
<tr><td>4</td><td>{sc('M2')} ruthex <b>M2 × 4</b> insert (RX-M2x4)</td><td>A1–A4 camera bosses</td></tr>
<tr><td>4</td><td>{sc('M25')} ruthex <b>M2.5 × 5.7</b> insert (RX-M2.5x5.7)</td><td>B1–B4 Pi standoffs</td></tr>
<tr><td>3</td><td>{sc('M3')} ruthex <b>M3 × 5.7</b> insert (RX-M3x5.7)</td><td>C1–C3 lid blocks</td></tr>
<tr><td>4</td><td><b>M2 × 5</b> pan/cheese-head screw</td><td>camera → A1–A4</td></tr>
<tr><td>4</td><td><b>M2.5 × 6</b> pan-head screw</td><td>Pi → B1–B4</td></tr>
<tr><td>3</td><td><b>M3 × 8</b> button-head screw (ISO 7380)</td><td>under the floor → C1–C3</td></tr>
<tr><td>1</td><td><b>M5</b> GoPro thumb screw (~20–25 mm) + nut</td><td>back fingers ↔ GoPro clamp</td></tr>
<tr class="grp"><td colspan="3">Optional</td></tr>
<tr><td>1</td><td>Ø{f1(G['window_d'])} × {f1(G['window_t'])} mm clear disc + clear neutral-cure silicone</td><td>front window pocket</td></tr>
<tr><td>1</td><td>small silica-gel sachet</td><td>behind the Pi</td></tr>
</table>
</div>
<div>
<h2>Insert &amp; screw key</h2>
<p class="small">Used in every drawing. Colour <b>and</b> shape, so it still works printed in black and white.</p>
<table class="key">{key_rows}</table>
<p class="small">Only <b>3</b> lid inserts on purpose: the 4th corner is next to the Pi's Wi-Fi antenna, so the case keeps metal out of it.</p>
<h2>Tools</h2>
<ul class="tools">
<li><b>Soldering iron</b> with heat-set insert tips (M2 / M2.5 / M3). PETG: <b>230 °C</b> (220–245); <b>≈ 220 °C for the thin M2 bosses</b>.</li>
<li>A small flat piece of <b>cool steel</b> (screwdriver shaft, small block) to press inserts flush.</li>
<li><b>PH0/PH1 screwdriver</b> (M2, M2.5) and a <b>2.0 mm hex key</b> (M3 button heads).</li>
<li><b>Round former, Ø ≈ 6 mm</b> (6 mm drill shank, pencil or dowel) for the cable folds.</li>
<li>Tweezers (to place inserts), hobby knife (clean vents and the lens bore), small torch.</li>
<li>Paper clip (power button), clean lint-free cloth (lens / window).</li>
</ul>
{warn("<b>ESD and power:</b> hold boards by their edges, touch earth first. Connect or disconnect the camera cable only with the power <b>off</b>.")}
</div></div>"""
    pages.append(("Parts, tools and key", bom, ""))

    # ---------------- 3 insert map overview ----------------
    a_call = [("A1", "A1", -10, -6, "M2"), ("A2", "A2", 10, -8, "M2"), ("A3", "A3", -10, 7, "M2"), ("A4", "A4", 10, 6, "M2")]
    b_call = [("B1", "B1", -9, -6, "M25"), ("B2", "B2", 9, -6, "M25"), ("B3", "B3", -10, 5, "M25"), ("B4", "B4", 10, 5, "M25")]
    c_call = [("C1", "C1", -9, -4, "M3"), ("C2", "C2", 9, -4, "M3"), ("C3", "C3", 9, 5, "M3")]
    c["maps"] = dict(a=a_call, b=b_call, c=c_call)
    ins_table = f"""
<table class="ins">
<tr><th></th><th>Label</th><th>Insert</th><th>Qty</th><th>Where</th><th>Hole in the print</th><th>Press</th><th>Iron</th><th>Screw later</th></tr>
<tr><td>{ic('M2', 18)}</td><td><b>A1–A4</b></td><td>M2 × 4<br><span class="small">RX-M2x4, OD ≈ 3.6</span></td><td>4</td>
<td>camera bosses on the body's front wall (Ø{f1(G['boss_d_ins'])} pins)</td><td>Ø{f1(G['m2_insert_d'])} × {f1(G['m2_insert_depth'])} deep</td>
<td>body <b>front face down</b>, press straight down</td><td><b>≈ 220 °C</b><br><span class="small">thin bosses: gentle</span></td><td>M2 × 5</td></tr>
<tr><td>{ic('M25', 18)}</td><td><b>B1–B4</b></td><td>M2.5 × 5.7<br><span class="small">RX-M2.5x5.7, OD ≈ 4.6</span></td><td>4</td>
<td>Pi standoffs on the lid's back wall (horizontal in use)</td><td>Ø{f1(G['m25_insert_d'])} × {f1(G['m25_insert_depth'])} deep</td>
<td>lid <b>on its back wall</b>, standoffs up</td><td>230 °C</td><td>M2.5 × 6</td></tr>
<tr><td>{ic('M3', 18)}</td><td><b>C1–C3</b></td><td>M3 × 5.7<br><span class="small">RX-M3x5.7, OD ≈ 4.6</span></td><td>3</td>
<td>lid screw blocks: C1 front GPIO side, C2 middle of the USB-C side, C3 back USB-C side</td><td>Ø{f1(G['m3_insert_d'])} × {f1(G['m3_insert_depth'])} deep</td>
<td>lid <b>on its top</b> (open side up)</td><td>230 °C</td><td>M3 × 8 from under the floor</td></tr>
</table>"""
    p3 = f"""
<h2>Heat-insert map: where the 11 inserts go</h2>
<p>Do all inserts <b>first</b>, before any electronics go near the case. Every hole gets exactly one insert; the
letter tells you the size. This case has no other inserts (the GoPro mount uses a through-bolt; the USB opening and the RTC ring need none).</p>
<div class="two fig2">
<div><h3>{ic('M2', 15)} Body: A1–A4 · 4 × M2 × 4</h3>
{fig(c['meta'], 'map_body', a_call, 50, pad=(12, 4, 12, 4), caption="Body from behind: the inside of the front wall. The four short pins round the lens hole are the camera bosses.")}</div>
<div><h3>{ic('M25', 15)} Lid: B1–B4 · 4 × M2.5 × 5.7</h3>
{fig(c['meta'], 'map_lid', b_call, 50, pad=(12, 4, 12, 4), caption="Lid from the open front, slightly from below. B = the four Pi standoffs on the back wall.")}</div>
</div>
<div class="two fig2">
<div><h3>{ic('M3', 15)} Lid: C1–C3 · 3 × M3 × 5.7</h3>
{fig(c['meta'], 'map_lid_C', c_call, 56, pad=(12, 4, 12, 4), caption="Lid from below, looking into the open bottom; front (lens) edge at the top. C1 front GPIO side, C2 middle of the USB-C side, C3 back USB-C side.")}</div>
<div class="mapnote">
<p><b>Read the map like this</b></p>
<p>{ic('M2', 14)} <b>A</b> = M2 (smallest) → the camera.<br>{ic('M25', 14)} <b>B</b> = M2.5 → the Pi.<br>{ic('M3', 14)} <b>C</b> = M3 → closes the lid.</p>
<p>Count before you start: <b>4 + 4 + 3 = 11</b> inserts. M2.5 and M3 inserts look alike (both OD ≈ 4.6, 5.7 long): keep them in separate dishes.
An M3 insert in a B hole won't take the Pi screws; an M2.5 in a C hole won't take the lid screws.</p>
<p>The holes for B and C are the same size (Ø{f1(G['m25_insert_d'])}), so the print won't stop you: check the letter.</p>
</div>
</div>
{ins_table}
<p class="small">Hole depth = insert length + 1 mm, so melted plastic has room. Sizes from <code>trellis_case.scad</code>
(<code>m2/m25/m3_insert_d</code>, <code>_depth</code>); camera bosses {f1(G['boss_len'])} mm long on the 3 mm front wall, Pi standoffs {f1(G['pi_standoff_h'])} mm, lid blocks {f1(G['blk_h'])} mm tall.</p>"""
    pages.append(("Heat-insert map", p3, ""))

    # ---------------- 4 how to hold ----------------
    def hold(view, calls, w, pad, title, text):
        return (f'<div class="hold"><div>{fig(c["meta"], view, calls, w, pad=pad)}</div>'
                f'<div><h3>{title}</h3>{text}</div></div>')
    p4 = f"""
<h2>Pressing the inserts: how to hold each part (arrows = press direction)</h2>
{hold('ins_A', [("A1", "A1", -9, -3, "M2"), ("A2", "A2", 9, -6, "M2"), ("A3", "A3", -9, 6, "M2"), ("A4", "A4", 9, 4, "M2")], 60, (12, 2, 12, 2),
      f"{ic('M2', 15)} A · 4 × M2 × 4 → body camera bosses",
      "<p>Body lying <b>front face down</b> (as printed): the bosses point straight up.</p><p>Iron <b>≈ 220 °C</b>. The boss wall is only ~1 mm thick: light pressure, let the heat do the work, stop at flush.</p>")}
{hold('ins_B', [("B1", "B1", -9, -4, "M25"), ("B2", "B2", 9, -4, "M25"), ("B3", "B3", -9, 4, "M25"), ("B4", "B4", 9, 4, "M25")], 46, (12, 2, 12, 2),
      f"{ic('M25', 15)} B · 4 × M2.5 × 5.7 → lid Pi standoffs",
      "<p>Lid lying <b>on its back wall</b>, standoffs pointing up. Prop it on a block so the GoPro fingers hang clear and the lid sits level.</p><p>230 °C. The hole roofs may have drooped a little in printing: the insert melts that away, go slow on the first one.</p>")}
{hold('ins_C', [("C1", "C1", 9, 3, "M3"), ("C2", "C2", -9, 3, "M3"), ("C3", "C3", 9, -5, "M3")], 36, (12, 2, 12, 2),
      f"{ic('M3', 15)} C · 3 × M3 × 5.7 → lid screw blocks",
      "<p>Lid lying <b>on its top</b> (as printed), open side up: the block holes face up.</p><p>230 °C. Only 3: the 4th corner (next to the Wi-Fi antenna) has no block.</p>")}
{c['insert_svg']}
<div class="two">
{warn("<b>Straight and flush.</b> A tilted or proud insert makes the camera or the Pi sit crooked. Reheat and straighten while hot.")}
{warn("<b>Let it cool 30 s</b> before moving the part. Then thread the matching screw in by hand to clear the thread, pull and twist firmly: it must not move. Don't torque the M2s hard.")}
</div>"""
    pages.append(("Heat-insert map: pressing", p4, ""))

    # ---------------- steps ----------------
    def panel(n, title, body, figs="", parts="", warns=(), cls=""):
        w = "".join(warn(x) for x in warns)
        pp = f'<div class="pp"><b>You need:</b> {parts}</div>' if parts else ""
        return (f'<div class="panel {cls}"><div class="ph"><span class="sn">{n}</span><h3>{title}</h3></div>'
                f'<div class="pb"><div class="pf">{figs}</div><div class="pt">{pp}{body}{w}</div></div></div>')

    p5 = panel(1, "Window (optional)",
               "<ol><li>Clean the pocket on the outer front face (hobby knife if there is a first-layer lip).</li>"
               "<li>Thin bead of clear neutral-cure silicone (or UV glue) on the pocket shoulder; press the disc in.</li>"
               "<li><b>Let it cure fully</b> before the camera goes in, so vapour can't fog the lens.</li></ol>",
               fig(c['meta'], 's_window', [("pocket", f"window pocket\nØ{f1(G['window_d'] + 0.4)} × {f1(G['pocket_dp'])} deep", -18, -24, "note")], 64, pad=(10, 6, 4, 2)),
               f"Ø{f1(G['window_d'])} × {f1(G['window_t'])} mm clear disc, silicone",
               ["No window in a dry room? Skip it: the lens bore works open."]) + panel(
        2, "Heatsink on the SoC · get to know the Pi",
        "<ol><li>Peel the thermal pad's film and stick the heatsink on the <b>SoC</b>: the large metal-lidded chip in the middle (not the RP1 or the RAM).</li>"
        "<li>Note the parts you will use: <b>CAM/DISP connector nearer the Ethernet jack</b>, <b>J5 BAT</b> (right of USB-C) and the <b>outer USB 3.0 port</b> (blue, for the stick).</li></ol>",
        fig(c['meta'], 's_pi_flat', [("soc", "SoC: heatsink here", -6, 22, "note"), ("cam_eth", "CAM/DISP nearer\nEthernet: USE THIS", -10, -20, "note"),
                                     ("cam_hdmi", "other CAM/DISP:\nnot used", 10, -20, "note"), ("j5", "J5 BAT", 10, -12, "note"),
                                     ("pi_usbc", "USB-C", 12, -4, "note"), ("eth", "Ethernet", -10, -8, "note"),
                                     ("usb3", "outer USB 3.0\n(for the stick)", -10, 10, "note"), ("pi_sd_end", "microSD end", 8, 8, "note")], 88, pad=(26, 20, 24, 16)),
        "Pi 5, heatsink 17 × 12 × 5 mm", ["Hold the board by its edges; touch earth first."])
    pages.append(("Steps 1–2", p5, ""))

    p6 = panel(3, "Check the cable, then plug the 22-pin end into the Pi",
               "<ol><li>Lay the 200 mm cable flat: <b>both</b> gold contact strips should face up (same-side cable). Handle it by the edges.</li>"
               "<li>On the CAM/DISP connector <b>nearer the Ethernet jack</b>, lift the black flap.</li>"
               "<li>Slide the <b>narrow 22-pin end</b> in, gold contacts <b>away from the flap</b>, straight and fully.</li>"
               "<li>Close the flap until it clicks; tug gently. No gold visible at the latch edge.</li></ol>",
               cable_check_svg(80) + pi_conn_svg(80), "200 mm Standard–Mini cable, Pi 5",
               ["If a contact strip faces down on one end, your cable is opposite-side: it won't fit this case. Use a same-side cable (BUILD.md 3.2)."]) + panel(
        4, "Pi into the lid · 4 × M2.5 × 6 into B1–B4",
        "<ol><li>Turn the lid upside down (or lay it on its back, propped clear of the fingers).</li>"
        "<li>Lay the Pi on the four standoffs: <b>components facing you</b>, <b>microSD end toward the open bottom</b>, "
        "<b>USB-C edge toward the wall with the USB-C cutout</b>. The cable stays attached.</li>"
        "<li>Fasten with 4 × M2.5 × 6, heads on the component side. <b>Snug</b>, don't strip.</li>"
        "<li>Don't insert the microSD card yet.</li></ol>",
        fig(c['meta'], 's_pi_lid', [("scrB", "4 × M2.5 × 6\n→ B1–B4", 12, -16, "M25"),
                                    ("usbc", "USB-C cutout", 0.5, 16, "note"), ("pi_sd_end", "microSD end\n→ open bottom", -10, 10, "note"),
                                    ("pi_top_end", "Ethernet / USB\nend → lid top", -12, -10, "note")], 54, pad=(22, 8, 30, 14)),
        f"lid with B inserts, {sc('M25')} 4 × M2.5 × 6, PH1 screwdriver",
        ["Wrong way round = the USB-C socket won't line up with the cutout. Check before screwing."])
    pages.append(("Steps 3–4", p6, ""))

    p7 = panel(5, "RTC battery on J5 (optional, recommended)",
               "<ol><li>Peel the pad and stick the cell inside the <b>ring on the inside of the USB-C side wall</b>, lead toward the bottom (through the gap in the ring).</li>"
               "<li>Plug the lead into <b>J5 \"BAT\"</b>, just right of the Pi's USB-C socket.</li>"
               "<li>Later, install the software with <code>--rtc</code> (BUILD.md 3.6) so the cell is trickle-charged.</li></ol>",
               fig(c['meta'], 's_rtc', [("bat", "RTC cell → ring\n(USB-C side wall)", 14, -14, "note"), ("usbc", "USB-C cutout", 12, 8, "note")], 46, pad=(2, 4, 26, 2),
                   caption="GPIO-side wall cut away in the drawing."),
               f"official RTC battery (ML-2020 rechargeable); ring ID Ø{f1(G['bat_d'] + 0.8)}",
               ["Never enable charging (<code>--rtc</code>) with a non-rechargeable CR2032."]) + panel(
        6, "Camera into the body · 4 × M2 × 5 into A1–A4",
        "<ol><li>Peel the lens film. Open the camera's latch and slide in the <b>wide 15-pin end</b>, contacts <b>toward the camera PCB</b>; close the latch.</li>"
        "<li>Check: hanging from the cable, lens forward, the camera's <b>connector edge points DOWN</b>. With the lid (and Pi) lying next to the body, slide the camera in <b>from behind</b>, <b>connector edge DOWN</b>, above the cage fences, lens through the bore.</li>"
        "<li>Fasten with 4 × M2 × 5. <b>Snug only</b>: the PCB is thin and the bosses are thin.</li></ol>",
        fig(c['meta'], 's_camera', [("A1", "A1", -9, -6, "M2"), ("A3", "A3", -9, 5, "M2"), ("cam_conn", "connector\nedge DOWN", 12, -6, "note"),
                                    ("cage", "cage fences", 12, 6, "note")], 50, pad=(14, 12, 22, 6))
        + cam_conn_svg(66),
        f"camera, {sc('M2')} 4 × M2 × 5, PH0 screwdriver",
        ["Connector edge goes DOWN (the camera's natural upright way; no software flip). If it comes out connector edge UP, the cable is opposite-side or a contact side is wrong: re-check step 3."])
    pages.append(("Steps 5–6", p7, ""))

    p8 = (f"""<div class="panel test"><div class="ph"><span class="sn">7</span><h3>Test before folding</h3></div><div class="pb1">
<p>Flash a microSD card (BUILD.md section 4), push it into the Pi, plug in USB-C with the case open and wait 2–3 min. Log in and run:</p>
<pre>rpicam-hello --list-cameras      # must list imx708_wide
rpicam-still -o test.jpg         # takes a photo without errors</pre>
<p>Not found? <b>Shut down and unplug first</b>, then re-seat both cable ends (contacts, latches). Only fold once the camera is found.</p></div></div>"""
          + panel(8, "Fold the 200 mm cable into a Z (around a Ø6 mm former)",
                  "<p>Work from the camera toward the back. Every fold goes <b>around the former</b>, never pinched flat.</p><ol>"
                  "<li><b>Run 3:</b> lead the cable straight <b>down</b> from the camera's connector, along its back, between the cage fences.</li>"
                  f"<li><b>Bottom fold:</b> bend it backward and up over the former (180°), near the floor (outer edge ≈ {f1(G['fold_zb'] - G['fold_r'])} mm up). Slide the former out.</li>"
                  "<li><b>Run 2:</b> <b>up</b> behind run 3, edges between the fences, in front of the lips (lips on the heatsink side), to ~3 mm below the front wall's top edge.</li>"
                  "<li><b>Top fold:</b> 180° over the former, backward and down.</li>"
                  "<li><b>Run 1:</b> down toward the Pi, in front of the Ethernet jack; its lower end curves into the Pi connector.</li></ol>"
                  f"<p>The three runs lie parallel, about {f1(G['x_run2'] - G['x_run1'])} mm apart, inside the cage's {f1(G['fpc_w'])} mm band. No kinks, no twist.</p>",
                  zfold_svg(G, 96) + fig(c['meta'], 's_fold', [], 50, pad=(2, 2, 2, 2),
                                                          caption="The real model, cut open on the USB-C side."),
                  "Ø ≈ 6 mm round former (drill shank, pencil, dowel)",
                  ["<b>Never crease the cable.</b> A sharp fold can crack it and fail weeks later. Don't run it over a sharp printed edge.",
                   "Don't re-fold the same spots more than a handful of times."], cls="tall"))
    pages.append(("Steps 7–8: test and Z-fold", p8, ""))

    p9 = panel(9, "Close the lid",
               "<ol><li>Hold the lid over the body, <b>Pi facing the camera</b>.</li>"
               "<li><b>Lower it slowly and straight.</b> The bottom fold rolls down as the lid comes down; the bend out of the Pi ends up just below the camera, curving up into run 1.</li>"
               "<li><b>If anything resists, stop</b>, lift and re-dress the folds. Never force it.</li>"
               "<li>Check the front wall's top edge sits <b>in front of the rib</b> under the lid top.</li>"
               "<li><b>Test again</b> with the lid resting on (USB-C reachable): repeat the two <code>rpicam</code> commands. "
               "Shine a torch up through the floor vents: the bottom fold should look round, not flattened.</li></ol>",
               fig(c['meta'], 's_close', [("front_top", "front wall top edge\ngoes in front of the rib", 14, -8, "note")], 42, pad=(2, 4, 34, 2)),
               "", ["Pinched cable = no camera, or a cable that fails later. Stop at the first resistance."]) + panel(
        10, "Lid screws · 3 × M3 × 8 from underneath into C1–C3",
        "<ol><li>Turn the closed case over. The three Ø3.4 holes in the floor line up with C1–C3 in the lid blocks.</li>"
        "<li>Drive the 3 × M3 × 8 button-head screws with the 2.0 mm hex key. <b>Snug, not tight</b>: they go into heat-set inserts in PETG.</li>"
        "<li>C1 is at the front corner on the GPIO side, C2 in the middle of the USB-C side (between the USB-C socket and the camera), C3 at the back corner on the USB-C side. The 4th corner has no screw on purpose.</li></ol>",
        fig(c['meta'], 's_screws', [("F1", "C1", -9, -3, "M3"), ("F2", "C2", 2, 12, "M3"), ("F3", "C3", 12, -7, "M3")], 52, pad=(12, 2, 12, 2),
            caption="Case seen from below."),
        f"{sc('M3')} 3 × M3 × 8 button head, 2.0 mm hex key")
    pages.append(("Steps 9–10", p9, ""))

    p10 = panel(11, "microSD, power, USB stick",
                "<ol><li><b>microSD:</b> push the flashed card in through the floor slot until it seats. To remove: grip its tail in the scoop with a fingernail.</li>"
                "<li><b>Power button:</b> small hole next to the slot. One press with a paper clip = clean shutdown; press again while halted = restart. Don't hold it.</li>"
                "<li><b>Status LED:</b> hole next to the button. Green flicker = running; steady red = shut down (safe to unplug).</li>"
                "<li><b>USB-C power:</b> through the cutout low on the side wall; lead the cable down to make a drip loop.</li>"
                "<li><b>USB stick:</b> push a low-profile stick through the lid-top opening into the outer USB 3.0 port. It stands ≈ 13 mm proud. "
                "Always tap <b>Eject USB stick</b> in the web UI before pulling it.</li></ol>",
                fig(c['meta'], 's_bottom', [("sd", "microSD slot", 4, 10, "note"), ("btn", "power button\n(paper clip)", -16, -12, "note"),
                                            ("led", "status LED", 12, -12, "note")], 52, pad=(6, 12, 14, 8), caption="Floor, seen from below.")
                + fig(c['meta'], 's_usb', [("usba", "USB-A opening", -10, 6, "note"), ("stick", "low-profile stick", 10, -2, "note"),
                                           ("usbc", "USB-C power", 6, 10, "note")], 40, pad=(22, 2, 24, 8)),
                "flashed microSD, USB stick, 15 W USB-C PSU, paper clip") + panel(
        12, "GoPro mount on the back",
        "<ol><li>Slide a 3-prong GoPro buckle/arm onto the 2 fingers on the lid's back.</li>"
        "<li>Push the M5 thumb screw through and tighten <b>finger-tight + ¼ turn</b>, no more. Never pliers.</li>"
        "<li>Hang it lens-down over the tray: it then hangs plumb under the bolt. Keep vents and the USB-C plug facing sideways or down in wet sites.</li></ol>",
        fig(c['meta'], 's_mount', [("mount", f"2 fingers,\nØ{f1(G['mount_hole_d'])} bolt hole", -18, -16, "note")], 44, pad=(10, 12, 6, 2)),
        "M5 thumb screw (~20–25 mm) + nut, GoPro clamp/arm",
        ["A joint that still slips means a worn or wrong-size arm: shim or replace it, don't crank it."])
    pages.append(("Steps 11–12", p10, ""))

    # ---------------- final checks ----------------
    checks = [
        ("Inserts", "All 11 flush and square; each screw threads in by hand first."),
        ("Ribbon latches", "Both latches closed and level; gentle tug at each end holds; no gold visible at a latch edge."),
        ("Contacts", "Pi end: away from the flap. Camera end: toward the camera PCB. Camera connector edge DOWN, no twist."),
        ("Nothing pinched", "Torch up through the floor vents: bottom fold round, not flattened. Lid sat down without force."),
        ("Front wall", "Top edge in front of the rib under the lid top; no gap or bow."),
        ("Screws", "4 × M2 × 5 (camera), 4 × M2.5 × 6 (Pi), 3 × M3 × 8 (lid): all snug, none stripped."),
        ("Lens / window", "Film peeled; lens and window clean (lint-free cloth); window silicone cured, no fog."),
        ("Openings clear", "USB-C plug goes fully in; microSD slot, power pin hole and LED hole free of strings."),
        ("Camera found", "<code>rpicam-hello --list-cameras</code> lists <b>imx708_wide</b> with the lid on."),
        ("First boot", "Continue with <b>docs/BUILD.md</b> sections 4–6: flash, install, then the phone <b>setup wizard</b> "
                       "(focus, picture quality, schedule). RTC fitted? Install with <code>--rtc</code>."),
        ("Thermal (first unit)", "30-min live view in the closed case: <code>vcgencmd get_throttled</code> should be <code>0x0</code>."),
        ("Mount", "Thumb screw finger-tight + ¼ turn; case hangs plumb; safety tether fitted."),
    ]
    rows = "".join(f'<tr><td class="cb">☐</td><td><b>{a}</b></td><td>{b}</td></tr>' for a, b in checks)
    p11 = f"""<h2>Final checks</h2><table class="checks">{rows}</table>
<div class="two">{warn("<b>Camera not found?</b> Power off, unplug, then re-seat: latches closed and level, cable square, contacts on the right side. Re-test before re-folding.")}
{warn("<b>Image upside down?</b> This case mounts the camera upright (connector edge down), so photos need no flip (hflip + vflip off by default). Upside down = flips switched on (an old <code>config.yaml</code>): turn both off in Settings.")}</div>
<p class="small">Sources: <code>hardware/case/README.md</code> (Long-cable variant: Assembly; Hardware list; Assembly), <code>hardware/case/PRINTING.md</code> §5,
<code>docs/BUILD.md</code> §3. Test IDs: <code>docs/prototype/TEST_PLAN.md</code>. (The assembly video in <code>docs/assembly_video/</code> still shows the old connector-up layout.)</p>"""
    pages.append(("Final checks", p11, ""))

    # ---------------- cheat sheet ----------------
    def cs_row(k, lbl, where, hole, press, iron, screw, n_ins, n_scr):
        return (f'<tr><td class="ksym">{ic(k, 26)}</td><td><b style="font-size:13pt">{lbl}</b></td>'
                f'<td><b>{n_ins} × {K[k]["name"]}</b><br><span class="small">{K[k]["long"]}</span></td><td>{where}</td>'
                f'<td>{hole}</td><td>{press}</td><td>{iron}</td><td><b>{n_scr} × {screw}</b></td></tr>')
    p12 = f"""<h2 class="cs-h">Screw &amp; insert cheat sheet · Trellis Cam bio case (Wide, 200 mm fold, USB)</h2>
<p class="small">For <code>{E(c['body_stl'])}</code> + <code>{E(c['lid_stl'])}</code>. Stainless A2 screws. Snug only: everything goes into brass inserts in PETG.</p>
<table class="ins cs">
<tr><th></th><th>Label</th><th>Insert</th><th>Where</th><th>Hole</th><th>Press insert</th><th>Iron</th><th>Screw</th></tr>
{cs_row('M2', 'A1–A4', 'camera bosses, body front wall', f"Ø{f1(G['m2_insert_d'])} × {f1(G['m2_insert_depth'])}", 'body front face down', '≈ 220 °C', 'M2 × 5 pan/cheese', 4, 4)}
{cs_row('M25', 'B1–B4', 'Pi standoffs, lid back wall', f"Ø{f1(G['m25_insert_d'])} × {f1(G['m25_insert_depth'])}", 'lid on its back', '230 °C', 'M2.5 × 6 pan', 4, 4)}
{cs_row('M3', 'C1–C3', 'lid blocks: front GPIO side, mid + back USB-C side', f"Ø{f1(G['m3_insert_d'])} × {f1(G['m3_insert_depth'])}", 'lid on its top', '230 °C', 'M3 × 8 button, from under the floor', 3, 3)}
<tr><td class="ksym"></td><td><b style="font-size:13pt">Mount</b></td><td>no insert</td><td>2 GoPro fingers, lid back</td><td>Ø{f1(G['mount_hole_d'])} through</td><td>–</td><td>–</td><td><b>1 × M5 thumb screw</b> + nut, finger-tight + ¼ turn</td></tr>
</table>
<div class="three cs-figs">
{fig(c['meta'], 'map_body', [(m, n, dx * 0.8, dy * 0.8, k) for m, n, dx, dy, k in c['maps']['a']], 40, pad=(9, 6, 9, 6))}
{fig(c['meta'], 'map_lid', [(m, n, dx * 0.8, dy * 0.8, k) for m, n, dx, dy, k in c['maps']['b']], 40, pad=(9, 6, 9, 6))}
{fig(c['meta'], 'map_lid_C', [(m, m, dx * 0.6, dy * 0.8, k) for m, n, dx, dy, k in c['maps']['c']], 40, pad=(9, 6, 9, 6))}
</div>
<p class="small" style="text-align:center">Body from behind (A) · lid from the open front (B) · lid from below, front edge up (C)</p>
<table class="cs2">
<tr><td><b>Order</b></td><td>inserts → window → heatsink → cable into Pi → Pi into lid → RTC → camera into body → <b>test</b> → Z-fold → close → <b>test</b> → lid screws → microSD / power / stick → mount</td></tr>
<tr><td><b>Cable</b></td><td>22-pin (narrow) at the Pi, CAM/DISP <b>nearer Ethernet</b>, contacts <b>away from the flap</b> · 15-pin (wide) at the camera, contacts <b>toward the PCB</b> · camera connector edge <b>DOWN</b> (cable from below)</td></tr>
<tr><td><b>Z-fold</b></td><td>from the camera: down · bottom fold (near floor) · up · top fold · down to the Pi · every fold round a Ø6 former, never creased</td></tr>
<tr><td><b>Tools</b></td><td>insert iron + tips · PH0/PH1 · 2.0 mm hex key · Ø6 former · torch · paper clip</td></tr>
</table>
<p class="small">git {E(c['version'])} · {E(c['date'])} · docs/assembly_guide/make_assembly_pdf.py</p>"""
    pages.append(("Cheat sheet", p12, "cheat"))
    return pages

