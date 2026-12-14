// =====================================================================
//  Trellis Cam -- branding for the 3D-printed cases.  OpenSCAD 2021.01+.
//  Use from a case:   use <branding/branding.scad>
// ---------------------------------------------------------------------
//  * Logo: the Trellis Tools mark (a DNA double helix as a trellis, with a
//    vine climbing it), converted to filled outlines by make_logo.py
//    -> trellis_logo.scad.  Thickened for printing at >= 28 mm tall
//    (lines >= 0.8 mm, gaps >= 0.6 mm; the leaf veins are left out).
//  * Wordmark: "Trellis Cam" in Segoe UI Bold (the Trellis Tools apps use
//    the system UI font, which is Segoe UI on Windows, at weight 650-700,
//    title case: "Trellis Tools").  If the font is missing, OpenSCAD falls
//    back to its bundled Liberation Sans; set brand_font to
//    "Liberation Sans:style=Bold" to make that explicit.
//  * Brand colours (Trellis Tools design/trellis.css): brown #8b5a2b
//    (trellis), green #2f8f46 (vine; #2b8040 for text on white).
//
//  Modules
//    trellis_logo(size, part)               2D logo, drawn height = size (mm), centred
//    trellis_wordmark(cap, layout, halign)  2D "Trellis Cam" (cap height in mm)
//    trellis_badge_2d(logo_h, cap, layout, text, part)   2D lockup, centred on its box
//    trellis_badge(logo_h, cap, layout, text, mode, depth, part)
//        3D, face at z = 0, outward normal +Z:
//          mode = "deboss": the cutter (z -depth .. +1) -> difference() it from the face
//          mode = "emboss": the raised badge (z 0 .. depth) -> union() it
//          mode = "inlay" : the inlay solid (z -depth .. 0) = the debossed volume,
//                           to print in a second colour (MMU / multi-tool)
//  Functions
//    trellis_badge_dims(logo_h, cap, layout, text) = [width, height] of the lockup (mm)
//
//  layout = "row"   logo left, "Trellis" / "Cam" in two lines on the right
//           "stack" logo on top, the two lines centred below
//           "line"  logo left, "Trellis Cam" in one line on the right
//  part   = "all" (one colour) | "trellis" (brown parts) | "vine" (green parts)
// =====================================================================
use <trellis_logo.scad>

brand_font = "Segoe UI:style=Bold";
// Segoe UI Bold in OpenSCAD 2021.01, measured at size = 10:
// cap height ("T") 9.72, so cap = 0.972 * size; advance widths below.
brand_cap_k = 0.972;
brand_w_trellis = 3.674;      // "Trellis" width / size
brand_w_cam     = 2.719;      // "Cam"
brand_w_line    = 6.836;      // "Trellis Cam"
brand_gap_k     = 0.12;       // logo-to-text gap / logo height
brand_lead_k    = 0.55;       // gap between the two text lines / cap height

function trellis_logo_w(size) = size * trellis_logo_w_u() / trellis_logo_h_u();
function brand_size(cap) = cap / brand_cap_k;
function trellis_text_dims(cap, layout) =
    layout == "line" ? [brand_w_line * brand_size(cap), cap]
                     : [brand_w_trellis * brand_size(cap), cap * (2 + brand_lead_k)];
function trellis_badge_dims(logo_h, cap, layout="row", text=true) =
    let(lw = trellis_logo_w(logo_h), t = trellis_text_dims(cap, layout), g = brand_gap_k * logo_h)
    !text ? [lw, logo_h]
          : layout == "stack" ? [max(lw, t[0]), logo_h + g + t[1]]
                              : [lw + g + t[0], max(logo_h, t[1])];

module trellis_logo(size=28, part="all") {
    if (size < trellis_logo_min_h() - 0.01)
        echo(str("BRANDING WARNING: logo ", size, " mm tall is below ", trellis_logo_min_h(),
                 " mm: some lines/gaps will be finer than 0.8/0.6 mm"));
    scale(size / trellis_logo_h_u()) {
        if (part == "all") trellis_logo_all_u();
        else if (part == "trellis") trellis_logo_trellis_u();
        else if (part == "vine") trellis_logo_vine_u();
    }
}

// Text block with its box from (0,0) to trellis_text_dims(); halign of the
// two-line layouts: "left" or "center".
module trellis_wordmark(cap=6, layout="row", halign="left") {
    sz = brand_size(cap);
    d = trellis_text_dims(cap, layout);
    if (layout == "line")
        text("Trellis Cam", size=sz, font=brand_font, halign="left", valign="baseline");
    else {
        x = halign == "center" ? d[0]/2 : 0;
        translate([x, cap * (1 + brand_lead_k)])
            text("Trellis", size=sz, font=brand_font, halign=halign, valign="baseline");
        translate([x, 0])
            text("Cam", size=sz, font=brand_font, halign=halign, valign="baseline");
    }
}

module trellis_badge_2d(logo_h=28, cap=6, layout="row", text=true, part="all") {
    d = trellis_badge_dims(logo_h, cap, layout, text);
    lw = trellis_logo_w(logo_h);
    t = trellis_text_dims(cap, layout);
    g = brand_gap_k * logo_h;
    translate(-d/2) {
        if (!text) translate([lw/2, logo_h/2]) trellis_logo(logo_h, part);
        else if (layout == "stack") {
            translate([d[0]/2, d[1] - logo_h/2]) trellis_logo(logo_h, part);
            if (part != "trellis")      // text counts as the green (accent) colour
                translate([d[0]/2 - t[0]/2, 0]) trellis_wordmark(cap, layout, "center");
        } else {
            translate([lw/2, d[1]/2]) trellis_logo(logo_h, part);
            if (part != "trellis")
                translate([lw + g, d[1]/2 - t[1]/2]) trellis_wordmark(cap, layout, "left");
        }
    }
}

module trellis_badge(logo_h=28, cap=6, layout="row", text=true, mode="deboss", depth=0.6, part="all") {
    if (mode == "deboss")
        translate([0, 0, -depth]) linear_extrude(depth + 1) trellis_badge_2d(logo_h, cap, layout, text, part);
    else if (mode == "emboss")
        translate([0, 0, -0.01]) linear_extrude(depth + 0.01) trellis_badge_2d(logo_h, cap, layout, text, part);
    else if (mode == "inlay")
        translate([0, 0, -depth]) linear_extrude(depth) trellis_badge_2d(logo_h, cap, layout, text, part);
}

// ---- demo when this file is opened on its own (ignored by `use`) ----
color([139, 90, 43]/255) trellis_badge_2d(part="trellis");
color([47, 143, 70]/255) translate([0, 0, 0.1]) trellis_badge_2d(part="vine");
