// =====================================================================
//  Trellis-CAM Light assembly guide -- scene parts for the OpenSCAD renders.
//  Included by the view files that make_light_guide.py writes to cache/,
//  AFTER cache/light_lib_case.scad (trellis_light_case.scad without its
//  OUTPUT block), so every case variable (shoulders, stem_bosses, H, ...)
//  is visible here.  In-use coordinates of the case:
//  X along the boards (0 = SD end, + toward the USB end), Y across
//  (0 = IO0 side), Z up (0 = cap outer face, the lens looks down).
//  Generic pieces (insert_shape, button_screw, arrow_to) come from the Pi
//  guide's library.
// =====================================================================
use <../../../docs/assembly_guide/guide_lib.scad>

STL_DIR = "";       // set by the view file (absolute path of light/case/)

// insert & screw key colours (kept in step with KEY in make_light_guide.py)
C_A  = "#2f6fd0";   // blue   - A: cap inserts (SD-end shoulders, pressed from below)
C_B  = "#e08a00";   // orange - B: stem inserts (top bosses, pressed from above)
C_M5 = "#2b8040";   // green  - M5 thumb screw
C_GREY = "#d4d0ca";
C_SCREW = "#8c8f94";
INS_M3 = [4.6, 5.7];  // ruthex RX-M3x5.7 [OD, length]

// ---- the parts, in the in-use orientation ----
// The body is the committed print STL (light_body.stl), placed by the case's own body_g() (body_stl is
// set by the view file); its CGAL render takes 10-20 min, the STL is what gets printed anyway.  The small
// parts come straight from the case modules, i.e. the same geometry the STLs are exported from, so a
// change of print orientation (print_orient transforms in the OUTPUT block) never breaks the guide.
module L_body(c=C_GREY, a=1)   color(c, a) body_g();
module L_cap(c=C_GREY, a=1)    color(c, a) cap();
module L_hood(c=C_GREY)        color(c) hood();
module L_stem(c=C_GREY)        color(c) stem();
module L_door(c=C_GREY)        color(c) door();
module L_plug(c=C_GREY)        color(c) plug();
module L_window(c="LightCyan") color(c, 0.9) window_disc();
module L_coupon(c=C_GREY)      color(c) import(str(STL_DIR, "test_coupon_light.stl"), convexity=6);   // as printed

// ---- inserts (open end flush with the hole mouth; off = distance before pressing) ----
// A: in the SD-end shoulders, hole mouth at z = cap_t (the body's open bottom), pressed toward +Z
module insert_LA(i, off=0, c=C_A) let(s = shoulders[i])
    color(c) translate([s[0], s[1], cap_t - off]) insert_shape(INS_M3[0], INS_M3[1], 2.5);
// B: in the top bosses, hole mouth at the boss top, pressed toward -Z
module insert_LB(i, off=0, c=C_B) let(b = stem_bosses[i])
    color(c) translate([b[0], b[1], H + boss_h + off]) mirror([0, 0, 1]) insert_shape(INS_M3[0], INS_M3[1], 2.5);
module inserts_LA(off=0, c=C_A) for (i = [0:1]) insert_LA(i, off, c);
module inserts_LB(off=0, c=C_B) for (i = [0:1]) insert_LB(i, off, c);

// ---- M3 x 8 button heads (ISO 7380) ----
// A: from below through the cap (head under the cap face, z = 0)
module screw_LA(i, off=0, c=C_SCREW) let(s = shoulders[i])
    color(c) translate([s[0], s[1], -off]) button_screw(3, screw_cap_l, 5.7, 1.65);
// B: from above through the stem plate (head on the plate top, z = z_plt)
module screw_LB(i, off=0, c=C_SCREW) let(b = stem_bosses[i])
    color(c) translate([b[0], b[1], z_plt + off]) mirror([0, 0, 1]) button_screw(3, screw_stem_l, 5.7, 1.65);
module screws_LA(off=0, c=C_SCREW) for (i = [0:1]) screw_LA(i, off, c);
module screws_LB(off=0, c=C_SCREW) for (i = [0:1]) screw_LB(i, off, c);

// M5 thumb screw through the GoPro fingers (bolt axis along Y)
module m5_thumb(off=0, c=C_M5) color(c) translate([bolt_x, yc - prong_tot/2 - 6 - off, z_bolt]) rotate([-90, 0, 0]) {
    translate([0, 0, -4]) cylinder(d=14, h=4, $fn=8);           // thumb head
    cylinder(d=4.8, h=prong_tot + 12, $fn=20);
}

// ---- boards: the case's own placeholders without the plug, cable and keep-out ----
module L_boards(plug_cable=false) {
    // ESP32-CAM
    bx(0, 0, z_pf, cam_l, cam_w, z_pb, "ForestGreen");
    bx(cam_l - ant_l - 17.5, 4.5, z_pb, cam_l - ant_l, 22.5, z_pb + 3.1, "Silver");
    bx(cam_l - ant_l, 4.5, z_pb, cam_l - 0.5, 22.5, z_pb + 0.8, "DarkGreen");
    for (y = [pin_y, cam_w - pin_y]) {
        bx(pin_x0 - 1.27, y - 1.27, z_pb, pin_x0 + (pin_n - 0.5)*pin_p, y + 1.27, z_pb + male_spacer, "Black");
        bx(pin_x0 - 1.27, y - 1.27, z_pb + male_spacer, pin_x0 + (pin_n - 0.5)*pin_p, y + 1.27, z_mbf, "DimGray");
        for (i = [0:pin_n - 1]) bx(pin_x0 + i*pin_p - 0.32, y - 0.32, z_pf - tail_front, pin_x0 + i*pin_p + 0.32, y + 0.32, z_pf, "Gold");
    }
    bx(0, sd_y[0], z_pf - sd_h, sd_x1, sd_y[1], z_pf, "Silver");
    bx(-0.2, sd_c[0] - card_w/2, sd_c[1] - 0.4, 15, sd_c[0] + card_w/2, sd_c[1] + 0.4, "RoyalBlue");
    bx(fpc_conn[0], fpc_conn[2], z_pf - 1.2, fpc_conn[1], fpc_conn[3], z_pf, "Beige");
    bx(fpc_conn[0] - 0.6, fpc_conn[2], z_pf - 1.6, fpc_conn[0] + 0.9, fpc_conn[3], z_pf - 1.2, "#333");   // latch bar
    bx(lens_xy[0] + holder/2 - 0.5, lens_xy[1] - 4, z_seat + holder_h, fpc_conn[0] + 1, lens_xy[1] + 4, z_seat + holder_h + 0.2, "Orange");
    bx(flash_xy[0] - flash_sz/2, flash_xy[1] - flash_sz/2, z_pf - 1.0, flash_xy[0] + flash_sz/2, flash_xy[1] + flash_sz/2, z_pf, "Yellow");
    color("DimGray") translate([lens_xy[0] - holder/2, lens_xy[1] - holder/2, z_seat]) cube([holder, holder, holder_h]);
    color("#222") translate([lens_xy[0], lens_xy[1], z_tip]) cylinder(d=lens_d, h=barrel);
    color("Black") translate([lens_xy[0] - holder/2, lens_xy[1] - holder/2, z_seat + holder_h]) cube([holder, holder, tape]);
    // MB shield
    bx(mb_x0, 0, z_mbf, mb_x1, mb_w, z_mbb, "SteelBlue");
    bx(mb_x1 - 5.5, yc - usb_hw[0]/2, z_mbf - usb_hw[1], mb_x1 + usb_protr, yc + usb_hw[0]/2, z_mbf, "Silver");
    bx(btn_x - 2, -btn_protr, z_mbf - btn_h, btn_x + 2, 2.5, z_mbf, "White");
    bx(btn_x - 2, mb_w - 2.5, z_mbf - btn_h, btn_x + 2, mb_w + btn_protr, z_mbf, "White");
    if (plug_cable) usb_plug();
}
module usb_plug(off=0) {
    color("Gray") translate([ox1 + off, yc - 5.25, usb_z - 3.5]) cube([16, 10.5, 7]);
}
// cable: out of the plug, back and down through the clip, then a drip loop (polyline of [x, z] at y = yc)
module usb_cable(pts, d=cable_d, c="#222") color(c)
    for (k = [0:len(pts) - 2]) hull() {
        translate([pts[k][0], yc, pts[k][1]]) sphere(d=d, $fn=16);
        translate([pts[k+1][0], yc, pts[k+1][1]]) sphere(d=d, $fn=16);
    }

// cap swung open about the hook (USB end): the SD end drops by angle a
module cap_hinged(a=18, c=C_GREY) let(hx = cav[2] + 0.8, hz = cap_t)
    translate([hx, 0, hz]) rotate([0, -a, 0]) translate([-hx, 0, -hz]) children();
